"""Refuse to package an archive from an unaligned fork or an altered snapshot."""
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from tests import test_snapshot_distribution as snapshots
import release_archive

TOOL = Path(__file__).resolve().parents[1] / 'tools/release_archive.py'


class ForkArchiveAdmission(unittest.TestCase):
    def test_hosted_snapshot_uses_its_organization_server(self):
        from unittest.mock import patch
        from tools.fork_release_policy import organization_authority
        with patch.dict(os.environ, {'GITHUB_ACTIONS':'true','GITHUB_SERVER_URL':'https://git.company.example',
                                     'GITHUB_REPOSITORY':'design/flow'}):
            self.assertEqual(organization_authority(Path.cwd()), 'https://git.company.example/design/flow')

    def test_fork_cannot_package_version_ahead_of_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root/'fork'
            official = root/'official'
            for checkout, version in ((official,'0.9.1'),(project,'0.9.2')):
                checkout.mkdir()
                (checkout/'.codex-plugin').mkdir()
                for filename in ('plugin.json','.codex-plugin/plugin.json'):
                    (checkout/filename).write_text(json.dumps({'name':'figma-flow','version':version}))
                git_env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
                git = ['git','-c','user.name=Fixture','-c','user.email=test@example.invalid','-C',str(checkout)]
                for args in (['init','-q'],['add','.'],['commit','-qm','fixture'],['tag','v'+version]):
                    subprocess.run(git + args, check=True, env=git_env)
            subprocess.run(['git','-C',str(project),'remote','add','origin','https://github.com/jonsoku-dev/figma-flow.git'],check=True,env=git_env)
            archive = root/'forbidden.zip'
            # The publishing repository is a fork even if its local remote was changed.
            env = {**git_env, 'GITHUB_ACTIONS':'true', 'GITHUB_REPOSITORY':'fixture/organization',
                   'GIT_ALLOW_PROTOCOL':'file','GIT_CONFIG_COUNT':'1',
                   'GIT_CONFIG_KEY_0':'url.'+official.as_uri()+'.insteadOf',
                   'GIT_CONFIG_VALUE_0':'https://github.com/jonsoku-dev/figma-flow.git'}
            result = subprocess.run([sys.executable,'-B',str(TOOL),'--repo',str(project),'--verify-lineage',
                                     '--archive',str(archive)],env=env,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0,'unaligned fork must not publish an archive')
            self.assertIn('upstream-version-mismatch',result.stdout)
            self.assertFalse(archive.exists())
            # Without the opt-in, a fork, mirror or offline network packages its own commit and never contacts the original.
            offline = {**env, 'GIT_CONFIG_VALUE_0':'https://unreachable.invalid/figma-flow.git'}
            result = subprocess.run([sys.executable,'-B',str(TOOL),'--repo',str(project),
                                     '--archive',str(archive)],env=offline,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual(json.loads(result.stdout)['version'],'0.9.2')
            self.assertTrue(archive.exists())


class SnapshotArtifactAdmission(unittest.TestCase):
    def setUp(self):
        self.fixture = snapshots.SnapshotDistributionTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.prepare_candidate()
        self.fixture.release_org()
        self.fixture.approve_candidate()
        self.inventory = self.fixture.host.inventory()

    def test_rechecks_final_zip_before_publication(self):
        fixture = self.fixture
        target = fixture.root / 'distribution.zip'
        build = release_archive.archive_source

        def altered_zip(repo, commit, output):
            build(repo, commit, output)
            with ZipFile(output, 'a') as archive:
                archive.writestr('figma-flow-plugin/extra.txt', 'unapproved')

        args = SimpleNamespace(repo=fixture.organization, ref='HEAD', archive=target, verify_lineage=False)
        with patch.object(release_archive, 'archive_source', side_effect=altered_zip):
            with self.assertRaisesRegex(ValueError, 'snapshot mismatch'):
                release_archive.run(args)
        self.assertFalse(target.exists())

    def test_installed_git_checkout_and_changed_executable_mode(self):
        fixture = self.fixture
        candidate = fixture.host.candidate(None, self.inventory)
        fixture.host.verify_upstream(candidate)
        installed = {'pluginId':'figma-flow@company-private', 'name':'figma-flow',
                     'marketplaceName':'company-private', 'version':snapshots.VERSION,
                     'installedPath':str(fixture.organization)}
        self.assertEqual(fixture.host.verify_install(installed, candidate, self.inventory), fixture.organization)
        runtime = fixture.organization / 'runtime.py'
        before = runtime.read_bytes()
        runtime.write_bytes(b'changed after verification')
        with self.assertRaisesRegex(ValueError, 'installed-bytes-unverified'):
            fixture.host.verify_install(installed, candidate, self.inventory)
        runtime.write_bytes(before)
        runtime.chmod(runtime.stat().st_mode ^ 0o100)
        with self.assertRaisesRegex(ValueError, 'snapshot mismatch'):
            fixture.host.verify_install(installed, candidate, self.inventory)

    def test_registered_local_git_and_linked_worktree(self):
        fixture = self.fixture
        linked = fixture.root / 'linked'
        fixture.git(fixture.organization, 'worktree', 'add', '--detach', str(linked), 'HEAD')
        for registered in (fixture.organization, linked):
            with self.subTest(registered=registered.name):
                inventory = {**self.inventory, 'source_type':'local', 'registered_source':str(registered),
                             'marketplace_root':str(registered), 'installedPath':str(registered),
                             'release_provenance':False}
                candidate = fixture.host.candidate(None, inventory)
                fixture.host.verify_upstream(candidate)
                fixture.host.verify_registered_target(candidate, inventory)
                with patch.object(fixture.host, 'command') as command:
                    with self.assertRaisesRegex(ValueError, 'snapshot-local-update-requires-registered-git'):
                        fixture.host.upgrade(candidate, inventory)
                    command.assert_not_called()
                fixture.host.discard()
        copied = fixture.root / 'copied'
        shutil.copytree(linked, copied)
        with self.assertRaises(ValueError):
            fixture.host.verify_snapshot_install(copied, candidate)

    def test_installed_git_origin_must_match_registered_organization(self):
        fixture = self.fixture
        candidate = fixture.host.candidate(None, self.inventory)
        fixture.host.verify_upstream(candidate)
        fixture.git(fixture.organization, 'remote', 'set-url', 'origin', 'https://github.com/another/project')
        with self.assertRaisesRegex(ValueError, 'installed-snapshot-repository-unverified'):
            fixture.host.verify_snapshot_install(fixture.organization, candidate)
