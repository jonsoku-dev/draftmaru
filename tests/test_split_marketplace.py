"""Run require against separate catalog, plugin and canonical Git repositories."""
import atexit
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

from tests.test_plugin_startup import ORIGINAL_NAME, package, startup
from tools import snapshot_provenance as provenance


class SplitMarketplaceTests(unittest.TestCase):
    catalog_url = 'https://example.invalid/team/example-catalog'
    plugin_url = 'https://example.invalid/team/plugins/draftmaru'
    approval_tag = 'draftmaru-approvals/v1.0.0'
    _template = None

    @staticmethod
    def _git(root, *args, env=None):
        return subprocess.check_output(['git', '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                                        '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false', *args],
                                       cwd=root, env=env, stderr=subprocess.PIPE).decode().strip()

    @classmethod
    def _commit(cls, root, env=None):
        cls._git(root, 'add', '.', env=env)
        cls._git(root, 'commit', '-qm', 'fixture', env=env)
        return cls._git(root, 'rev-parse', 'HEAD', env=env)

    @classmethod
    def _ensure_template(cls):
        if cls._template is not None and cls._template.exists():
            return
        cls._template = Path(tempfile.mkdtemp(prefix='split-marketplace-template-')).resolve()
        atexit.register(cls._cleanup_template)
        try:
            public = package(cls._template / 'canonical', name=ORIGINAL_NAME)
            catalog = cls._template / 'catalog'
            plugin = cls._template / 'plugin'
            installed = cls._template / 'home/plugins/cache/example-catalog' / startup.NAME / '1.0.0'
            public_url = startup.fork_release_policy.CANONICAL_AUTHORITY
            env = {
                **os.environ,
                'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
                'GIT_CONFIG_COUNT': '3', 'GIT_ALLOW_PROTOCOL': 'file',
                'CODEX_HOME': str(cls._template / 'home'),
            }
            for index, (url, path) in enumerate(((public_url, public), (cls.plugin_url, plugin),
                                                 (cls.catalog_url, catalog))):
                env[f'GIT_CONFIG_KEY_{index}'] = 'url.' + path.as_uri() + '.insteadOf'
                env[f'GIT_CONFIG_VALUE_{index}'] = url
            cls._git(public, 'init', '-q', env=env)
            cls._public_sha = cls._commit(public, env=env)
            cls._git(public, 'tag', 'v1.0.0', env=env)
            archive = cls._template / 'canonical.zip'
            cls._git(public, 'archive', '--format=zip', '--prefix=draftmaru-plugin/',
                     '--output=' + str(archive), 'HEAD', env=env)
            cls._manifest = provenance.archive_manifest(archive, '1.0.0', cls._public_sha)

            shutil.copytree(public, plugin, ignore=shutil.ignore_patterns('.git'))
            package(plugin)
            (plugin / 'company.txt').write_text('company-approved patch')
            approved_hash = provenance.digest(provenance.encoded(provenance.tree_inventory(plugin)))
            with patch.object(provenance, 'official_manifest', return_value=cls._manifest):
                provenance.main(['prepare', '--root', str(plugin), '--version', '1.0.0', '--organization', cls.plugin_url,
                                 '--canonical-commit', cls._public_sha, '--approved-tree-sha256', approved_hash])
            shutil.copytree(plugin, installed)
            cls._git(plugin, 'init', '-q', env=env)
            cls._release_sha = cls._commit(plugin, env=env)
            cls._git(plugin, 'tag', '-am', 'plugin release', 'v1.0.0', env=env)
            cls._receipt = (plugin / provenance.META / provenance.RECEIPT).read_bytes()
            (plugin / 'snapshot.json').write_bytes(cls._receipt)
            cls._approval_sha = cls._commit(plugin, env=env)
            cls._git(plugin, 'tag', cls.approval_tag, env=env)

            entry = {'name': startup.NAME, 'version': '1.0.0',
                     'source': {'source': 'url', 'url': cls.plugin_url, 'ref': 'v1.0.0', 'sha': cls._release_sha}}
            descriptor = catalog / '.agents/plugins/marketplace.json'
            descriptor.parent.mkdir(parents=True)
            cls._git(catalog, 'init', '-q', '-b', 'main', env=env)
            cls._git(catalog, 'remote', 'add', 'origin', cls.catalog_url, env=env)
            descriptor.write_text(json.dumps({'name': 'example-catalog', 'plugins': [entry]}))
            cls._commit(catalog, env=env)
        except BaseException:
            cls._cleanup_template()
            raise

    @classmethod
    def _cleanup_template(cls):
        root = cls._template
        cls._template = None
        if root is not None:
            shutil.rmtree(root, ignore_errors=True)

    @classmethod
    def setUpClass(cls):
        cls._ensure_template()

    @classmethod
    def tearDownClass(cls):
        cls._cleanup_template()

    def git(self, root, *args):
        return self._git(root, *args)

    def commit(self, root):
        return self._commit(root)

    def setUp(self):
        self._ensure_template()
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        shutil.copytree(self._template, self.work, dirs_exist_ok=True)
        self.public = self.work / 'canonical'
        self.catalog = self.work / 'catalog'
        self.plugin = self.work / 'plugin'
        self.installed = self.work / 'home/plugins/cache/example-catalog' / startup.NAME / '1.0.0'
        public_url = startup.fork_release_policy.CANONICAL_AUTHORITY
        env = {'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
               'GIT_CONFIG_COUNT': '3', 'GIT_ALLOW_PROTOCOL': 'file', 'CODEX_HOME': str(self.work / 'home')}
        for index, (url, path) in enumerate(((public_url, self.public), (self.plugin_url, self.plugin),
                                               (self.catalog_url, self.catalog))):
            env[f'GIT_CONFIG_KEY_{index}'] = 'url.' + path.as_uri() + '.insteadOf'
            env[f'GIT_CONFIG_VALUE_{index}'] = url
        self.enterContext(patch.dict(os.environ, env))
        self.public_sha = self._public_sha
        self.release_sha = self._release_sha
        self.receipt = self._receipt
        self.approval_sha = self._approval_sha
        self.enterContext(patch.object(startup.fork_release_policy, 'snapshot_verifier', return_value=provenance))
        self.enterContext(patch.object(provenance, 'official_manifest', return_value=self._manifest))
        self.entry = {'name': startup.NAME, 'version': '1.0.0',
                      'source': {'source': 'url', 'url': self.plugin_url, 'ref': 'v1.0.0', 'sha': self.release_sha}}
        self.descriptor = self.catalog / '.agents/plugins/marketplace.json'

    def write_entry(self):
        self.descriptor.write_text(json.dumps({'name': 'example-catalog', 'plugins': [self.entry]}))

    def publish_entry(self):
        self.write_entry()
        self.commit(self.catalog)

    def run_require(self, *options):
        def runner(args, **kwargs):
            if args[0] != 'codex':
                return subprocess.run(args, **kwargs)
            if args == ['codex', '-c', 'features.remote_plugin=false', 'plugin', 'list', '--json']:
                value = {'installed': [{'name': startup.NAME, 'pluginId': startup.NAME + '@example-catalog',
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
                code = startup.main(['require', '--read-only', '--workspace', str(self.work), '--figma-access', 'allowed', *options])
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

    def test_any_catalog_may_list_the_original_at_its_latest_or_an_older_release(self):
        url = startup.fork_release_policy.CANONICAL_AUTHORITY
        self.enterContext(patch.dict(os.environ, {'GIT_CONFIG_COUNT': '4', 'GIT_CONFIG_VALUE_3': url.removesuffix('.git'),
                                                  'GIT_CONFIG_KEY_3': 'url.' + self.public.as_uri() + '.insteadOf'}))
        # The original itself is installed here, so its release has the name of the code under test.
        package(self.public)
        self.git(self.public, 'commit', '-qa', '--allow-empty', '-m', 'original release')
        self.git(self.public, 'tag', '-f', 'v1.0.0')
        self.entry['source'].update(url=url, sha=self.git(self.public, 'rev-parse', 'HEAD'))
        self.publish_entry()
        shutil.rmtree(self.installed)
        shutil.copytree(self.public, self.installed, ignore=shutil.ignore_patterns('.git'))
        code, result = self.run_require()
        self.assertEqual((code, result['status']), (0, 'ready'), result)
        package(self.public, '1.1.0')
        self.commit(self.public)
        self.git(self.public, 'tag', 'v1.1.0')
        for pin in ('sha', 'tag'):
            with self.subTest(pin=pin):
                if pin == 'tag':
                    del self.entry['source']['sha']
                    self.publish_entry()
                code, result = self.run_require()
                self.assertEqual((code, result['status']), (0, 'ready-unverified-source'), result)
                self.assertEqual((result['codex']['version'], result['codex']['diagnostic']['latest_tag']), ('1.0.0', 'v1.1.0'))
                original = (self.installed / 'runtime.py').read_bytes()
                (self.installed / 'runtime.py').write_text('not the pinned release')
                self.assertEqual(self.run_require()[1]['status'], 'ready-unverified-source')
                (self.installed / 'runtime.py').unlink()
                self.assert_blocked('installed-files-missing')
                (self.installed / 'runtime.py').write_bytes(original)
        self.assertNotEqual(self.run_require('--strict-source')[0], 0)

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
