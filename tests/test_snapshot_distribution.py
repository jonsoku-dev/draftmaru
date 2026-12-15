"""Exercise keyless snapshot distribution across checkout, ZIP and startup gates."""
import hashlib
import io
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

from tests.test_plugin_startup import package, startup

TOOLS = Path(startup.__file__).parent
PROVENANCE = '.figma-flow-provenance'
CANONICAL = 'https://github.com/jonsoku-dev/figma-flow.git'
ORGANIZATION = 'https://github.com/fixture-company/figma-flow'
VERSION = '1.7.0'
APPROVAL_REF = 'refs/tags/figma-flow-approvals/v' + VERSION


class SnapshotDistributionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.canonical = self.root / 'canonical'
        self.organization = self.root / 'organization'
        self.marketplace_remote = self.root / 'marketplace-remote.git'
        self.marketplace_remote.mkdir()
        self.canonical_uri = self.canonical.as_uri()
        self.trace = self.root / 'git-trace.jsonl'
        self.signing_calls = self.root / 'signing-calls'
        binaries = self.root / 'bin'
        binaries.mkdir()
        for binary in ('ssh-keygen', 'gpg', 'gpg2'):
            stub = binaries / binary
            stub.write_text('#!/bin/sh\necho invoked >> "$SNAPSHOT_TEST_SIGNING_CALLS"\nexit 97\n')
            stub.chmod(0o700)
        self.addCleanup(self.assert_no_signing_calls)
        environment = patch.dict(os.environ, {
            'GITHUB_ACTIONS': 'false',
            'CODEX_HOME': str(self.root / 'codex-home'),  # keep the real Codex config and cache out
            'PATH': str(binaries) + os.pathsep + os.environ['PATH'],
            'SNAPSHOT_TEST_SIGNING_CALLS': str(self.signing_calls),
            'GIT_ALLOW_PROTOCOL': 'file',
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_CONFIG_COUNT': '2',
            'GIT_CONFIG_KEY_0': f'url.{self.canonical_uri}.insteadOf',
            'GIT_CONFIG_VALUE_0': CANONICAL,
            'GIT_CONFIG_KEY_1': f'url.{self.marketplace_remote.as_uri()}.insteadOf',
            'GIT_CONFIG_VALUE_1': ORGANIZATION,
            'GIT_TRACE2_EVENT': str(self.trace),
        })
        environment.start()
        self.addCleanup(environment.stop)
        package(self.canonical, VERSION)
        self.git(self.canonical, 'init', '-q')
        self.commit(self.canonical, 'Canonical release')
        self.git(self.canonical, 'tag', '-am', 'Canonical release', 'v' + VERSION)
        self.canonical_commit = self.git(self.canonical, 'rev-parse', 'HEAD')
        self.zip = self.root / 'canonical.zip'
        self.git(self.canonical, 'archive', '--format=zip', '--prefix=figma-flow-plugin/',
                 '--output', str(self.zip), 'HEAD')

        package(self.organization, '1.6.0')
        self.git(self.organization, 'init', '-q')
        self.git(self.organization, 'remote', 'add', 'origin', ORGANIZATION)
        self.commit(self.organization, 'Unrelated organization baseline')
        self.git(self.organization, 'tag', 'v1.6.0')
        self.git(self.marketplace_remote, 'init', '--bare', '-q')
        package(self.organization, VERSION)
        (self.organization / 'organization-note.txt').write_text('Organization customization\n')
        self.installed = package(self.root / 'installed', VERSION)
        self.host = startup.HostAdapter(installed_root=self.installed, runner=self.host_command)
        self.addCleanup(self.host.discard)
        self.release_json = self.root / 'canonical-release.json'
        self.zip_hash = hashlib.sha256(self.zip.read_bytes()).hexdigest()
        self.publish_canonical_release()
        transport = patch('urllib.request.urlopen', side_effect=self.github)
        transport.start()
        self.addCleanup(transport.stop)
        for key in ('FIGMA_FLOW_SNAPSHOT_SIGNERS', 'GH_TOKEN', 'GITHUB_TOKEN'):
            os.environ.pop(key, None)

    def assert_no_signing_calls(self):
        self.assertFalse(self.signing_calls.exists(), 'Snapshot code invoked a signing binary.')

    def run_command(self, *args, cwd=None, check=True):
        result = subprocess.run(args, cwd=cwd, capture_output=True, timeout=120)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        return result

    def git(self, repo, *args):
        result = self.run_command('git', '-c', 'user.name=Snapshot fixture',
                                  '-c', 'user.email=fixture@example.invalid',
                                  '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false',
                                  *args, cwd=repo)
        return result.stdout.decode().strip()

    def commit(self, repo, message):
        self.git(repo, 'add', '-A')
        self.git(repo, 'commit', '-qm', message)

    def release_org(self):
        self.commit(self.organization, 'Organization candidate')
        self.git(self.organization, 'tag', '-f', 'v' + VERSION)
        tag = 'refs/tags/v' + VERSION
        self.git(self.organization, 'push', 'origin', '+' + tag)

    def publish_canonical_release(self, digest=None):
        self.release_json.write_text(json.dumps({
            'tag_name': 'v' + VERSION, 'draft': False, 'prerelease': False,
            'target_commitish': self.canonical_commit,
            'assets': [{
                'id': 12, 'name': 'figma-flow-plugin-' + VERSION + '.zip',
                'digest': 'sha256:' + (digest or self.zip_hash),
                'size': self.zip.stat().st_size, 'state': 'uploaded',
                'browser_download_url': self.download_url,
            }],
        }))

    @property
    def download_url(self):
        return ('https://github.com/jonsoku-dev/figma-flow/releases/download/v' + VERSION
                + '/figma-flow-plugin-' + VERSION + '.zip')

    def github(self, request, *args, **kwargs):
        url = getattr(request, 'full_url', request)
        if url in ('https://api.github.com/repos/jonsoku-dev/figma-flow/releases/tags/v' + VERSION,
                   'https://api.github.com/repos/jonsoku-dev/figma-flow/releases/latest'):
            return self.response(self.release_json, url)
        if url == self.download_url:
            return self.response(self.zip, url)
        raise HTTPError(url, 404, 'Unmapped GitHub fixture request', {}, None)

    @staticmethod
    def response(path, url):
        stream = io.BytesIO(path.read_bytes())
        stream.geturl = lambda: url
        stream.headers = {'Content-Length': str(path.stat().st_size)}
        return stream

    def cli(self, script, *args, expect=0, output_json=True):
        # Patch only the HTTPS transport in the CLI subprocess. Git runs normally.
        code = """
import runpy
import sys
from pathlib import Path
from unittest.mock import patch
from tests.test_snapshot_distribution import SnapshotDistributionTests

fixture = SnapshotDistributionTests()
fixture.zip, fixture.release_json = map(Path, sys.argv[1:3])
sys.argv = sys.argv[3:]
sys.path.insert(0, str(Path(sys.argv[0]).parent))
with patch('urllib.request.urlopen', side_effect=fixture.github):
    runpy.run_path(sys.argv[0], run_name='__main__')
"""
        result = self.run_command(sys.executable, '-B', '-c', code, str(self.zip),
                                  str(self.release_json), str(TOOLS / script), *args, check=False)
        self.assertEqual(result.returncode, expect, result.stdout.decode() + result.stderr.decode())
        if not output_json:
            return result.stderr.decode()
        self.assertTrue(result.stdout, result.stderr.decode())
        return json.loads(result.stdout)

    def host_command(self, args, **options):
        if args == ['codex', 'plugin', 'list', '--json']:
            response = {'installed': [{
                'name': 'figma-flow', 'installed': True, 'enabled': True,
                'pluginId': 'figma-flow@company-private', 'marketplaceName': 'company-private',
                'version': startup.package(self.installed), 'installedPath': str(self.installed),
            }]}
        elif args == ['codex', 'plugin', 'marketplace', 'list', '--json']:
            response = {'marketplaces': [{
                'name': 'company-private', 'root': str(self.organization),
                'marketplaceSource': {'sourceType': 'git', 'source': ORGANIZATION},
            }]}
        else:
            return subprocess.run(args, **options)
        return subprocess.CompletedProcess(args, 0, json.dumps(response).encode(), b'')

    def install_candidate(self):
        if self.installed.exists():
            shutil.rmtree(self.installed)
        shutil.copytree(self.organization, self.installed, ignore=shutil.ignore_patterns('.git'))

    @property
    def receipt(self):
        return self.organization / PROVENANCE / 'snapshot.json'

    def prepare_candidate(self):
        staged = self.root / 'staged'
        shutil.copytree(self.organization, staged, ignore=shutil.ignore_patterns('.git'))
        release = ('--root', str(staged), '--zip', str(self.zip),
                   '--version', VERSION, '--canonical-commit', self.canonical_commit)
        plan = self.cli('snapshot_provenance.py', 'plan', *release)
        self.assertEqual(plan['added'], ['organization-note.txt'])
        self.cli('snapshot_provenance.py', 'prepare', *release, '--organization', ORGANIZATION,
                 '--approved-tree-sha256', plan['candidateTreeSha256'], output_json=False)
        shutil.copytree(staged / PROVENANCE, self.receipt.parent)

    def approve_candidate(self, content=None, *, local_only=False):
        approval = self.root / 'approval'
        approval.mkdir(exist_ok=True)
        if not (approval / '.git').exists():
            self.git(approval, 'init', '-q')
        (approval / 'snapshot.json').write_bytes(self.receipt.read_bytes() if content is None else content)
        self.commit(approval, 'Independent organization approval')
        receiver = self.organization if local_only else self.marketplace_remote
        self.git(receiver, 'fetch', '--no-tags', approval.as_uri(), '+HEAD:' + APPROVAL_REF)
        self.approval_commit = self.git(approval, 'rev-parse', 'HEAD')

    def checkout(self, expect=0):
        return self.cli('fork_release_policy.py', '--checkout', str(self.organization),
                        '--ref', 'v' + VERSION, expect=expect)

    def package_zip(self, expect=0):
        self.distribution = self.root / 'distributed.zip'
        return self.cli('release_archive.py', '--repo', str(self.organization), '--ref',
                        'v' + VERSION, '--archive', str(self.distribution), expect=expect)

    def startup_result(self, **options):
        self.install_candidate()
        return startup.require(self.host, figma_access='forbidden', **options)['codex']

    def assert_canonical_object_absent(self, repo=None):
        result = self.run_command('git', 'cat-file', '-e', self.canonical_commit + '^{commit}',
                                  cwd=repo or self.organization, check=False)
        self.assertNotEqual(result.returncode, 0, 'The canonical commit object was imported.')

    def git_fetches(self):
        calls = [json.loads(row).get('argv', []) for row in self.trace.read_text().splitlines()]
        return [call for call in calls if 'fetch' in call]

    def test_no_marker_requires_git_ancestry_only_when_asked(self):
        self.release_org()
        self.assert_canonical_object_absent()
        self.assertEqual(self.checkout(expect=1)['reason'], 'upstream-ancestry-unverified')
        self.assertEqual(self.startup_result(strict_source=True)['reason'], 'upstream-ancestry-unverified')
        self.assertTrue(any(CANONICAL in call for call in self.git_fetches()))
        self.assert_canonical_object_absent()

    def test_fork_release_runs_without_canonical_lineage_by_default(self):
        """A fork on its own history and version is checked against its own tags, never the original's."""
        self.release_org()
        codex = self.startup_result()
        self.assertEqual(codex['status'], 'current', codex)
        self.assertEqual(codex['upstream'], {'status': 'not-required', 'authority': ORGANIZATION})
        self.assert_no_canonical_fetch()
        self.assert_canonical_object_absent()

    def assert_snapshot_alignment(self):
        self.assert_canonical_object_absent()
        proof = self.checkout()
        self.assertEqual(proof['provenanceMode'], 'keyless-snapshot')
        self.assertEqual(proof['canonicalCommit'], self.canonical_commit)
        self.assertEqual(proof['organization'], ORGANIZATION)
        self.assertEqual(proof['version'], VERSION)
        self.assertEqual(proof['approvalRef'], APPROVAL_REF)
        self.assertEqual(proof['approvalCommit'], self.approval_commit)
        self.assertEqual(proof['candidate_commit'], self.git(self.organization, 'rev-parse', 'HEAD'))
        report = self.package_zip()
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(report['upstream'], proof)
        codex = self.startup_result()
        self.assertEqual(codex['status'], 'current', codex)
        self.assertEqual(codex['upstream'], proof)
        self.assertEqual(codex['marketplace_target'], 'current')
        with ZipFile(self.distribution) as archive:
            prefix = f'figma-flow-plugin/{PROVENANCE}/'
            evidence = [name for name in archive.namelist() if name.startswith(prefix) and name != prefix]
            self.assertEqual(evidence, [prefix + 'snapshot.json'])
            self.assertEqual(archive.read(evidence[0]), self.receipt.read_bytes())
        self.assert_canonical_object_absent()
        self.assert_no_canonical_fetch()

    def assert_no_canonical_fetch(self):
        canonical_sources = {CANONICAL, CANONICAL.removesuffix('.git'), self.canonical_uri}
        self.assertFalse(any(canonical_sources.intersection(call) for call in self.git_fetches()))

    def assert_distribution_blocked(self, reason=None):
        checkout = self.checkout(expect=1)
        archive = self.package_zip(expect=1)
        codex = self.startup_result()
        self.assertEqual(checkout['status'], 'blocked')
        self.assertEqual(archive['status'], 'blocked')
        self.assertEqual(codex['status'], 'exception')
        self.assertFalse(self.distribution.exists())
        if reason is not None:
            self.assertEqual(checkout['reason'], reason)
            self.assertEqual(archive['error'], reason)
            self.assertEqual(codex['reason'], reason)
        self.assert_canonical_object_absent()
        self.assert_no_canonical_fetch()

    def test_post_approval_mutations_fail_closed(self):
        self.prepare_candidate()
        self.release_org()
        self.approve_candidate()
        base = self.git(self.organization, 'rev-parse', 'HEAD')
        runtime = self.organization / 'runtime.py'
        for mutation in ('modified', 'added', 'deleted', 'mode', 'manifest'):
            with self.subTest(mutation=mutation):
                if mutation == 'modified':
                    runtime.write_bytes(b'tampered')
                elif mutation == 'added':
                    (self.organization / 'extra.py').write_bytes(b'unlisted')
                elif mutation == 'deleted':
                    runtime.unlink()
                elif mutation == 'mode':
                    runtime.chmod(0o755)
                    self.git(self.organization, 'update-index', '--chmod=+x', 'runtime.py')
                else:
                    manifest = self.organization / '.codex-plugin/plugin.json'
                    manifest.write_bytes(manifest.read_bytes().replace(VERSION.encode(), b'1.8.0'))
                self.release_org()
                self.assert_distribution_blocked()
                self.git(self.organization, 'checkout', '--detach', base)

    def test_valid_snapshot_with_old_canonical_version_is_rejected(self):
        self.prepare_candidate()
        self.release_org()
        self.approve_candidate()
        package(self.canonical, '1.8.0')
        self.commit(self.canonical, 'New canonical release')
        self.git(self.canonical, 'tag', 'v1.8.0')
        self.assert_distribution_blocked('upstream-version-mismatch')

    def test_canonical_zip_digest_is_checked_against_github_metadata(self):
        self.prepare_candidate()
        self.release_org()
        self.approve_candidate()
        self.publish_canonical_release(digest='0' * 64)
        self.assert_distribution_blocked()

    def test_candidate_receipt_requires_independent_approval(self):
        self.prepare_candidate()
        self.release_org()
        self.approve_candidate(local_only=True)
        self.assert_distribution_blocked('snapshot-approval-unverified')
        self.approve_candidate(b'{"approval":"different candidate"}')
        self.assert_distribution_blocked()
        self.approve_candidate()
        self.assert_snapshot_alignment()

    def test_startup_rejects_installed_mode_drift(self):
        self.prepare_candidate()
        self.release_org()
        self.approve_candidate()
        self.install_candidate()
        (self.installed / 'runtime.py').chmod(0o755)
        codex = startup.require(self.host, figma_access='forbidden')['codex']
        self.assertEqual(codex['status'], 'exception')
        self.assert_no_canonical_fetch()
