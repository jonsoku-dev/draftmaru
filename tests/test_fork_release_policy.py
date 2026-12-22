"""Exercise official-tag alignment against real Git histories with network disabled."""
import atexit
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.test_plugin_startup import package, startup

CANONICAL = 'https://github.com/jonsoku-dev/figma-flow.git'
ORGANIZATION = 'https://example.invalid/organization'
CLI = Path(startup.__file__).with_name('fork_release_policy.py')


class ForkReleaseTests(unittest.TestCase):
    _template = None

    @staticmethod
    def _git(repo, *args, env=None):
        return subprocess.check_output(['git','-c','user.name=Fixture','-c','user.email=test@example.invalid',
                                        '-c','commit.gpgsign=false','-c','tag.gpgsign=false',*args],
                                       cwd=repo, env=env, stderr=subprocess.DEVNULL).decode().strip()

    @classmethod
    def _ensure_template(cls):
        if cls._template is not None and cls._template.exists():
            return
        cls._template = Path(tempfile.mkdtemp(prefix='fork-release-template-')).resolve()
        atexit.register(cls._cleanup_template)
        try:
            upstream = package(cls._template/'upstream')
            org = cls._template/'organization'
            env = {**os.environ, 'GIT_ALLOW_PROTOCOL':'file', 'GIT_CONFIG_GLOBAL':os.devnull, 'GIT_CONFIG_NOSYSTEM':'1'}
            cls._git(upstream, 'init','-q', env=env)
            cls._git(upstream, 'add','.', env=env)
            cls._git(upstream, 'commit','-qm','fixture', env=env)
            cls._git(upstream, 'tag','-am','official','v1.0.0', env=env)
            cls._git(cls._template, 'clone','-q',str(upstream),str(org), env=env)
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

    def setUp(self):
        self._ensure_template()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(self._template, self.root, dirs_exist_ok=True)
        self.upstream = self.root/'upstream'
        self.org = self.root/'organization'
        env = {'GIT_ALLOW_PROTOCOL':'file','GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_COUNT':'2',
               'GIT_CONFIG_KEY_0':'url.'+self.upstream.resolve().as_uri()+'.insteadOf','GIT_CONFIG_VALUE_0':CANONICAL,
               'GIT_CONFIG_KEY_1':'url.'+self.org.resolve().as_uri()+'.insteadOf','GIT_CONFIG_VALUE_1':ORGANIZATION}
        env_patch = patch.dict(os.environ, env)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.host = startup.HostAdapter(installed_root=self.org)
        self.addCleanup(self.host.discard)
        self.inventory = dict(authority=ORGANIZATION, version='1.0.0', marketplace='company-private',source_type='git')

    def git(self, repo, *args):
        return self._git(repo, *args)

    def commit(self, repo):
        self.git(repo,'add','.')
        self.git(repo,'commit','-qm','fixture')

    def align(self):
        candidate = self.host.candidate(None,self.inventory)
        return self.host.verify_upstream(candidate)

    def test_pinned_v170_workflow_can_run_one_file_for_git_forks(self):
        verifier = self.root / 'fork_release_policy.py'
        verifier.write_bytes(CLI.read_bytes())
        run = subprocess.run([sys.executable, '-IB', str(verifier), '--checkout', str(self.org)],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)['status'], 'aligned')

    def test_equal_or_customized_descendant_is_admitted(self):
        self.assertEqual(self.align()['version'],'1.0.0')
        self.host.discard()
        (self.org/'company.txt').write_text('company customization')
        self.commit(self.org)
        self.git(self.org,'tag','-f','v1.0.0')
        self.assertEqual(self.align()['commit'],self.git(self.upstream,'rev-parse','HEAD'))
        result = subprocess.run([sys.executable,'-B',str(CLI),'--checkout',str(self.org)], capture_output=True)
        self.assertEqual(result.returncode,0,result.stdout)
        self.assertEqual(json.loads(result.stdout)['status'],'aligned')

    def test_explicit_fork_tag_must_name_the_manifest_version(self):
        for tag in ('v2.0.0', '2.0.0'):
            self.git(self.org, 'tag', tag)
            result = subprocess.run([sys.executable, '-B', str(CLI), '--checkout', str(self.org),
                                     '--ref', 'refs/tags/' + tag], capture_output=True)
            self.assertNotEqual(result.returncode, 0, 'mislabeled fork tag must be blocked')
            self.assertEqual(json.loads(result.stdout)['reason'], 'fork-tag-version-mismatch')

    def test_older_or_ahead_fork_version_is_rejected(self):
        for source, version in ((self.upstream,'1.1.0'),(self.org,'2.0.0')):
            package(source,version)
            self.commit(source)
            self.git(source,'tag','v'+version)
            with self.assertRaisesRegex(ValueError,'upstream-version-mismatch'):
                self.align()
            self.host.discard()

    def test_same_version_unrelated_history_is_rejected(self):
        self.git(self.org,'checkout','--orphan','parallel')
        (self.org/'other.txt').write_text('unrelated history')
        self.commit(self.org)
        self.git(self.org,'tag','-f','v1.0.0')
        with self.assertRaisesRegex(ValueError,'upstream-ancestry-unverified'):
            self.align()

    def test_replaced_annotated_fork_tag_is_rejected_even_at_the_same_commit(self):
        original_git = self.host.git
        def moving_tag(*args, **kwargs):
            result = original_git(*args, **kwargs)
            if args[0] == 'ls-remote':
                self.git(self.org,'tag','-fam','replaced annotation','v1.0.0')
            return result
        with patch.object(self.host,'git',side_effect=moving_tag):
            with self.assertRaisesRegex(ValueError,'release-changed-during-check'):
                self.align()

    def test_even_an_aligned_fork_cannot_hide_its_marker_with_export_ignore(self):
        marker = self.org / '.figma-flow-provenance'
        marker.mkdir()
        (marker / 'incomplete').write_text('incomplete evidence')
        (self.org / '.gitattributes').write_text('.figma-flow-provenance export-ignore\n')
        self.commit(self.org)
        self.git(self.org, 'tag', '-f', 'v1.0.0')
        with self.assertRaises(startup.ExceptionStatus):
            self.align()
        result = subprocess.run([sys.executable, '-B', str(CLI), '--checkout', str(self.org)],
                                capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)['status'], 'blocked')

    def test_approval_tag_changed_after_lookup_is_rejected(self):
        policy = startup.fork_release_policy
        ref = 'figma-flow-approvals/v1.0.0'
        self.git(self.org, 'tag', '-am', 'first', ref)
        original = policy.git

        def replace_tag(repo, *args, **options):
            result = original(repo, *args, **options)
            if args[0] == 'ls-remote':
                self.git(self.org, 'tag', '-fam', 'replacement', ref)
            return result

        with patch.object(policy, 'git', side_effect=replace_tag):
            with self.assertRaisesRegex(policy.PolicyError, 'release-changed-during-check'):
                policy.approval_evidence(self.upstream, {'version':'1.0.0'}, ORGANIZATION)

    def test_approval_blob_is_bounded_and_regular(self):
        policy = startup.fork_release_policy
        receipt = self.org / 'snapshot.json'
        for content, mode in ((b'x' * 4097, 0o644), (b'{}', 0o755)):
            with self.subTest(mode=mode):
                receipt.write_bytes(content)
                receipt.chmod(mode)
                self.commit(self.org)
                self.git(self.org, 'tag', '-f', 'figma-flow-approvals/v1.0.0')
                with self.assertRaisesRegex(policy.PolicyError, 'snapshot-approval-unverified'):
                    policy.approval_evidence(self.upstream, {'version':'1.0.0'}, ORGANIZATION)

    def test_ambiguous_and_offline_upstream_are_rejected(self):
        (self.upstream/'different').write_text('different')
        self.commit(self.upstream)
        self.git(self.upstream,'tag','1.0.0')
        with self.assertRaisesRegex(ValueError,'ambiguous-release-tags'):
            self.align()
        self.host.discard()
        self.upstream.rename(self.root/'offline')
        with self.assertRaises(ValueError):
            self.align()

    def test_read_git_blobs_and_verified_checkout_guardrails(self):
        policy = startup.fork_release_policy
        head = self.git(self.org, 'rev-parse', 'HEAD')
        for bad_spec in ('HEAD:missing.json', 'HEAD^{tree}', 'HEAD\nHEAD:plugin.json'):
            with self.subTest(bad_spec=bad_spec), self.assertRaisesRegex(policy.PolicyError, 'release-manifest-unverified'):
                policy.read_git_blobs(self.org, [bad_spec], reason='release-manifest-unverified')
        valid = policy.read_git_blobs(self.org, [head + ':plugin.json', head + ':.codex-plugin/plugin.json'], reason='release-manifest-unverified')
        self.assertEqual(policy.validate_manifest_pair(valid), '1.0.0')
        with self.assertRaisesRegex(policy.PolicyError, 'release-manifest-mismatch'):
            policy.verify_checkout(
                self.org, head, verified_commit=head,
                verified_manifests=[b'{"name":"a","version":"1.0.0"}', b'{"name":"b","version":"1.0.0"}'],
                verified_has_marker=False,
            )
        with self.assertRaisesRegex(policy.PolicyError, 'release-manifest-unverified'):
            policy.verify_checkout(
                self.org, head, verified_commit=head,
                verified_manifests=[b'{"name":"figma-flow","version":"1.0.0-rc.1"}', b'{"name":"figma-flow","version":"1.0.0-rc.1"}'],
                verified_has_marker=False,
            )
        self.git(self.org, 'tag', 'v2.0.0')
        with self.assertRaisesRegex(policy.PolicyError, 'fork-tag-version-mismatch'):
            policy.verify_checkout(
                self.org, 'refs/tags/v2.0.0', verified_commit=head,
                verified_manifests=valid, verified_has_marker=False,
            )

    def test_snapshot_verifier_caches_unchanged_helper_and_rejects_missing_helper(self):
        policy = startup.fork_release_policy
        first = policy.snapshot_verifier()
        second = policy.snapshot_verifier()
        self.assertIs(first, second)
        isolated_dir = self.root / 'isolated-verifier'
        isolated_dir.mkdir()
        isolated_copy = isolated_dir / 'fork_release_policy.py'
        isolated_copy.write_bytes(CLI.read_bytes())
        probe = (
            'import importlib.util, sys; '
            'spec = importlib.util.spec_from_file_location("isolated_policy", sys.argv[1]); '
            'mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); '
            'mod.snapshot_verifier()'
        )
        run = subprocess.run([sys.executable, '-IB', '-c', probe, str(isolated_copy)],
                             capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('snapshot-verifier-unavailable', run.stderr)

    def test_release_list_must_name_one_stable_version(self):
        policy = startup.fork_release_policy
        first, second = 'a' * 40, 'b' * 40
        self.assertEqual(policy.latest_stable(
            f'{first}\trefs/tags/v1.9.0\r\n{first}\trefs/tags/v1.10.0\n{second}\trefs/tags/v1.10.0^{{}}\nnoise'),
            {'version': '1.10.0', 'tag': 'v1.10.0', 'sha': second, 'tag_object': first})
        for refs, reason in [
            (f'{first}\trefs/tags/v1.0.0-rc.1', 'no-stable-release'),
            (f'{first}\trefs/tags/v1.0.0\n{second}\trefs/tags/v1.0.0', 'ambiguous-release-tags'),
            (f'{first}\trefs/tags/v1.0.0\n{second}\trefs/tags/1.0.0', 'ambiguous-release-tags'),
        ]:
            with self.subTest(refs=refs), self.assertRaisesRegex(policy.PolicyError, reason):
                policy.latest_stable(refs)

    def test_malformed_git_object_output_is_never_read_as_a_manifest(self):
        policy = startup.fork_release_policy
        for output in (b'', b'\xff blob 2\n{}\n', b'sha blob\n{}\n', b'sha blob two\n{}\n', b'sha blob -1\n{}\n',
                       b'sha blob 9\n{}\n', b'sha blob 1\n{}\n', b'sha blob 2\n{}\nextra'):
            completed = subprocess.CompletedProcess([], 0, stdout=output)
            with self.subTest(output=output), patch.object(policy.subprocess, 'run', return_value=completed), \
                    self.assertRaisesRegex(policy.PolicyError, 'release-manifest-unverified'):
                policy.read_git_blobs(self.org, ['HEAD:plugin.json'], reason='release-manifest-unverified')
        with self.assertRaisesRegex(policy.PolicyError, 'release-manifest-unverified'):
            policy.read_git_blobs(self.root, ['HEAD:plugin.json'], reason='release-manifest-unverified')

    def test_manifests_and_package_paths_are_checked_before_use(self):
        policy = startup.fork_release_policy
        good = b'{"name":"figma-flow","version":"1.0.0"}'
        for manifests in ([good], [good, b'\xff'], [good, b'[]'], [good, b'{}'], [good, b'{"name":"","version":"1.0.0"}'],
                          [good, b'{"name":"figma-flow","version":1}']):
            with self.subTest(manifests=manifests), \
                    self.assertRaisesRegex(policy.PolicyError, 'release-manifest-unverified'):
                policy.validate_manifest_pair(manifests)
        for path in ('/absolute', '../outside'):
            with self.subTest(path=path), self.assertRaisesRegex(policy.PolicyError, 'invalid-package-path'):
                policy.manifest_version(self.org, 'HEAD', path)

    def test_official_tag_must_carry_the_version_it_names(self):
        self.git(self.upstream, 'tag', '-am', 'official', 'v1.1.0')
        policy = startup.fork_release_policy
        bare = self.root / 'bare'
        bare.mkdir()
        with self.assertRaisesRegex(policy.PolicyError, 'upstream-manifest-mismatch'):
            policy.upstream_release(bare, '1.1.0', init_repo=True)

    def test_organization_address_is_one_identity_in_every_spelling(self):
        policy = startup.fork_release_policy
        for url, identity in [
            ('git@github.com:Acme/Flow.git', 'https://github.com/acme/flow'),
            ('ssh://git@github.com:22/Acme/Flow', 'https://github.com/acme/flow'),
            ('https://GitHub.com/Acme/Flow.git/', 'https://github.com/acme/flow'),
            ('https://git.example.invalid:8443/Acme/Flow', 'https://git.example.invalid:8443/Acme/Flow'),
        ]:
            with self.subTest(url=url):
                self.assertEqual(policy.organization_identity(url), identity)
        for url in ('http://github.com/acme/flow', 'https://user@github.com/acme/flow', 'https://github.com/',
                    'https://github.com/acme/../flow', 'https://github.com/acme/flow?token=x', '/srv/flow.git'):
            with self.subTest(url=url), self.assertRaisesRegex(policy.PolicyError, 'snapshot-organization-unverified'):
                policy.organization_identity(url)

    def test_workflow_authority_comes_only_from_a_valid_repository_and_server(self):
        policy = startup.fork_release_policy
        for repository, server, expected in [
            ('acme/flow', 'https://github.com/', 'https://github.com/acme/flow'),
            ('acme', 'https://github.com', None), ('', 'https://github.com', None),
            ('acme/flow', 'http://github.com', None), ('acme/flow', 'https://github.com/path', None),
        ]:
            with self.subTest(repository=repository, server=server), patch.dict(os.environ, {
                    'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': repository, 'GITHUB_SERVER_URL': server}):
                if expected:
                    self.assertEqual(policy.organization_authority(self.org), expected)
                else:
                    with self.assertRaisesRegex(policy.PolicyError, 'snapshot-organization-unverified'):
                        policy.organization_authority(self.org)

    def test_approval_tag_list_must_be_unambiguous(self):
        policy = startup.fork_release_policy
        ref, sha = 'refs/tags/figma-flow-approvals/v1.0.0', 'a' * 40
        for output in ('', sha, f'{sha} refs/tags/other', f'{sha} {ref}\n{sha} {ref}', f'short {ref}',
                       f'{sha} {ref}^{{}}'):
            with self.subTest(output=output), patch.object(policy, 'git', return_value=output), \
                    self.assertRaisesRegex(policy.PolicyError, 'snapshot-approval-unverified'):
                policy.approval_evidence(self.upstream, {'version': '1.0.0'}, ORGANIZATION)

    def test_snapshot_verifier_must_be_a_regular_file(self):
        policy = startup.fork_release_policy
        (self.root / 'snapshot_provenance.py').mkdir()
        with patch.object(policy, '__file__', str(self.root / 'fork_release_policy.py')), \
                self.assertRaisesRegex(policy.PolicyError, 'snapshot-verifier-unavailable'):
            policy.snapshot_verifier()

    def test_archived_snapshot_fails_fast_before_git_archive_when_approval_is_missing(self):
        policy = startup.fork_release_policy
        self.git(self.org, 'remote', 'set-url', 'origin', ORGANIZATION)
        head = self.git(self.org, 'rev-parse', 'HEAD')
        seen_cmds = []
        real_popen = policy.subprocess.Popen

        def spy_popen(cmd, *args, **kwargs):
            seen_cmds.append(list(cmd))
            return real_popen(cmd, *args, **kwargs)

        with patch.object(policy.subprocess, 'Popen', side_effect=spy_popen):
            with self.assertRaisesRegex(policy.PolicyError, 'snapshot-approval-unverified'):
                policy.archived_snapshot(self.org, head, '.', '1.0.0', {})
        self.assertFalse(any('archive' in cmd or 'init' in cmd for cmd in seen_cmds), seen_cmds)
