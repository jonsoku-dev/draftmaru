"""Run require against separate catalog, plugin and canonical Git repositories."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests.test_plugin_startup import package, startup
from tools import snapshot_provenance as provenance


class SplitMarketplaceTests(unittest.TestCase):
    catalog_url = 'https://example.invalid/team/example-catalog'
    plugin_url = 'https://example.invalid/team/plugins/figma-flow'
    approval_tag = 'figma-flow-approvals/v1.0.0'

    def git(self, root, *args):
        return subprocess.check_output(['git', '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                                        '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false', *args],
                                       cwd=root, stderr=subprocess.PIPE).decode().strip()

    def commit(self, root):
        self.git(root, 'add', '.')
        self.git(root, 'commit', '-qm', 'fixture')
        return self.git(root, 'rev-parse', 'HEAD')

    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.public = package(self.work / 'canonical')
        self.catalog = self.work / 'catalog'
        self.plugin = self.work / 'plugin'
        self.installed = self.work / 'home/plugins/cache/example-catalog/figma-flow/1.0.0'
        public_url = startup.fork_release_policy.CANONICAL_AUTHORITY
        env = {'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
               'GIT_CONFIG_COUNT': '3', 'GIT_ALLOW_PROTOCOL': 'file', 'CODEX_HOME': str(self.work / 'home')}
        for index, (url, path) in enumerate(((public_url, self.public), (self.plugin_url, self.plugin),
                                               (self.catalog_url, self.catalog))):
            env[f'GIT_CONFIG_KEY_{index}'] = 'url.' + path.as_uri() + '.insteadOf'
            env[f'GIT_CONFIG_VALUE_{index}'] = url
        self.enterContext(patch.dict(os.environ, env))
        self.git(self.public, 'init', '-q')
        self.public_sha = self.commit(self.public)
        self.git(self.public, 'tag', 'v1.0.0')
        archive = self.work / 'canonical.zip'
        self.git(self.public, 'archive', '--format=zip', '--prefix=figma-flow-plugin/',
                 '--output=' + str(archive), 'HEAD')
        manifest = provenance.archive_manifest(archive, '1.0.0', self.public_sha)
        self.enterContext(patch.object(startup.fork_release_policy, 'snapshot_verifier', return_value=provenance))
        self.enterContext(patch.object(provenance, 'official_manifest', return_value=manifest))

        shutil.copytree(self.public, self.plugin, ignore=shutil.ignore_patterns('.git'))
        (self.plugin / 'company.txt').write_text('company-approved patch')
        approved_hash = provenance.digest(provenance.encoded(provenance.tree_inventory(self.plugin)))
        provenance.main(['prepare', '--root', str(self.plugin), '--version', '1.0.0', '--organization', self.plugin_url,
                         '--canonical-commit', self.public_sha, '--approved-tree-sha256', approved_hash])
        shutil.copytree(self.plugin, self.installed)
        self.git(self.plugin, 'init', '-q')
        self.release_sha = self.commit(self.plugin)
        self.git(self.plugin, 'tag', '-am', 'plugin release', 'v1.0.0')
        self.receipt = (self.plugin / provenance.META / provenance.RECEIPT).read_bytes()
        (self.plugin / 'snapshot.json').write_bytes(self.receipt)
        self.approval_sha = self.commit(self.plugin)
        self.git(self.plugin, 'tag', self.approval_tag)

        self.entry = {'name': 'figma-flow', 'version': '1.0.0',
                      'source': {'source': 'url', 'url': self.plugin_url, 'ref': 'v1.0.0', 'sha': self.release_sha}}
        self.descriptor = self.catalog / '.agents/plugins/marketplace.json'
        self.descriptor.parent.mkdir(parents=True)
        self.git(self.catalog, 'init', '-q', '-b', 'main')
        self.git(self.catalog, 'remote', 'add', 'origin', self.catalog_url)
        self.publish_entry()

    def write_entry(self):
        self.descriptor.write_text(json.dumps({'name': 'example-catalog', 'plugins': [self.entry]}))

    def publish_entry(self):
        self.write_entry()
        self.commit(self.catalog)

    def run_require(self):
        def runner(args, **kwargs):
            if args[0] != 'codex':
                return subprocess.run(args, **kwargs)
            if args == ['codex', 'plugin', 'list', '--json']:
                value = {'installed': [{'name': 'figma-flow', 'pluginId': 'figma-flow@example-catalog',
                                        'marketplaceName': 'example-catalog', 'enabled': True,
                                        'version': '1.0.0', 'installed': True}]}
            elif args == ['codex', 'plugin', 'marketplace', 'list', '--json']:
                value = {'marketplaces': [{'name': 'example-catalog', 'root': str(self.catalog),
                                           'marketplaceSource': {'sourceType': 'git', 'source': self.catalog_url}}]}
            else:
                self.fail(f'require changed the host instead of verifying the organization install: {args[:4]}')
            return subprocess.CompletedProcess(args, 0, json.dumps(value).encode(), b'')

        host = startup.HostAdapter(runner=runner, installed_root=self.installed)
        native = {'status': 'files-current', 'loaded': 'current-self-reported', 'server_online': True,
                  'runtime': {'version': '1.0.0', 'implementation': 'a' * 64, 'generation': 'b' * 32}}
        with patch.object(host, 'native', return_value=native), patch.object(startup, 'HostAdapter', return_value=host):
            with contextlib.redirect_stdout(io.StringIO()) as stream:
                code = startup.main(['require', '--read-only', '--workspace', str(self.work), '--figma-access', 'allowed'])
        return code, json.loads(stream.getvalue())

    def assert_blocked(self, reason):
        code, result = self.run_require()
        self.assertNotEqual(code, 0, result)
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['codex']['reason'], reason, result)

    def test_require_admits_approved_installed_plugin_from_untagged_catalog(self):
        code, result = self.run_require()
        self.assertEqual(code, 0, f'split catalog must admit its approved release: {result}')
        self.assertEqual(result['status'], 'ready')
        proof = result['codex']['upstream']
        self.assertEqual((proof['organization'], proof['candidate_commit'], proof['approvalCommit'], proof['commit']),
                         (self.plugin_url, self.release_sha, self.approval_sha, self.public_sha))

    def test_version_pin_can_come_from_entry_or_release_ref(self):
        version = self.entry.pop('version')
        self.publish_entry()
        code, result = self.run_require()
        self.assertEqual(code, 0, result)
        self.entry['version'] = version
        del self.entry['source']['ref']
        self.publish_entry()
        code, result = self.run_require()
        self.assertEqual(code, 0, result)
        del self.entry['version']
        self.publish_entry()
        self.assert_blocked('catalog-release-pin-mismatch')

    def test_cached_pin_must_match_the_registered_catalog(self):
        self.entry['source']['sha'] = self.approval_sha
        self.publish_entry()
        self.entry['source']['sha'] = self.release_sha
        self.write_entry()
        self.assert_blocked('registered-catalog-unverified')

    def test_catalog_cannot_grant_the_plugin_approval(self):
        self.git(self.plugin, 'tag', '-d', self.approval_tag)
        (self.catalog / 'snapshot.json').write_bytes(self.receipt)
        self.commit(self.catalog)
        self.git(self.catalog, 'tag', self.approval_tag)
        self.assert_blocked('snapshot-approval-unverified')

    def test_catalog_pins_must_match_the_peeled_plugin_release(self):
        for field, value in [('sha', self.approval_sha), ('sha', self.release_sha[:8]), ('sha', None),
                             ('ref', 'v2.0.0'), ('ref', 'main'), ('version', '1.1.0')]:
            with self.subTest(field=field, value=value):
                entry = self.entry if field == 'version' else self.entry['source']
                expected = entry.pop(field)
                if value is not None:
                    entry[field] = value
                self.publish_entry()
                self.assert_blocked('catalog-release-pin-mismatch')
                entry[field] = expected

    def test_public_release_cannot_become_the_catalog_install_source(self):
        self.entry['source'].update(url=startup.fork_release_policy.CANONICAL_AUTHORITY, sha=self.public_sha)
        self.publish_entry()
        shutil.rmtree(self.installed)
        shutil.copytree(self.public, self.installed, ignore=shutil.ignore_patterns('.git'))
        self.assert_blocked('catalog-plugin-source-is-canonical')

    def test_git_subdir_admits_only_the_pinned_package_directory(self):
        self.git(self.plugin, 'checkout', '-qb', 'monorepo', self.release_sha)
        nested = self.plugin / 'packages' / 'flow'
        nested.mkdir(parents=True)
        for path in self.plugin.iterdir():
            if path.name not in {'.git', 'packages'}:
                path.rename(nested / path.name)
        (self.plugin / 'sibling.txt').write_text('outside this package')
        self.entry['source'].update(source='git-subdir', path='./packages/flow', sha=self.commit(self.plugin))
        self.git(self.plugin, 'tag', '-fa', 'v1.0.0', '-m', 'Monorepo release')
        self.publish_entry()
        code, result = self.run_require()
        self.assertEqual(code, 0, result)
        self.assertEqual(result['codex']['upstream']['approvalCommit'], self.approval_sha)
        for path, reason in (('.', 'unsupported-catalog-source'), ('../flow', 'unsupported-catalog-source'),
                             ('/packages/flow', 'unsupported-catalog-source'),
                             ('packages/absent', 'offline-auth-or-host-unavailable')):
            with self.subTest(path=path):
                self.entry['source']['path'] = path
                self.publish_entry()
                self.assert_blocked(reason)

    def test_verified_candidate_does_not_authorize_different_installed_files(self):
        (self.installed / 'company.txt').write_text('unreviewed edit')
        self.assert_blocked('installed-bytes-unverified')
