"""A local clone of the original with its own changes is never replaced by an automatic update."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests.test_plugin_startup import package, startup

CANONICAL = 'https://github.com/jonsoku-dev/draftmaru.git'
RUNTIME = {'version': '1.0.0', 'implementation': 'a' * 64, 'generation': 'b' * 32}
NATIVE = {'status': 'files-current', 'loaded': 'current-self-reported', 'server_online': True, 'runtime': RUNTIME}


class LocalCloneChangesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.canonical = self.root / 'canonical'
        environment = patch.dict(os.environ, {
            'CODEX_HOME': str(self.root / 'codex-home'), 'XDG_STATE_HOME': str(self.root / 'state'),
            'GIT_ALLOW_PROTOCOL': 'file', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
            # Both spellings of the original's URL resolve to the local fixture; Git picks the longest match.
            'GIT_CONFIG_COUNT': '2', 'GIT_CONFIG_KEY_0': f'url.{self.canonical.as_uri()}.insteadOf',
            'GIT_CONFIG_VALUE_0': CANONICAL, 'GIT_CONFIG_KEY_1': f'url.{self.canonical.as_uri()}.insteadOf',
            'GIT_CONFIG_VALUE_1': CANONICAL.removesuffix('.git')})
        environment.start()
        self.addCleanup(environment.stop)
        package(self.canonical, '1.0.0')
        self.git(self.canonical, 'init', '-q')
        self.commit(self.canonical, 'v1.0.0')
        self.git(self.canonical, 'tag', '-am', 'v1.0.0', 'v1.0.0')
        self.clone = self.root / 'clone'
        self.git(self.root, 'clone', '-q', CANONICAL, str(self.clone))
        self.installed = self.root / 'installed'
        shutil.copytree(self.clone, self.installed, ignore=shutil.ignore_patterns('.git'))
        package(self.canonical, '1.1.0')
        self.commit(self.canonical, 'v1.1.0')
        self.git(self.canonical, 'tag', '-am', 'v1.1.0', 'v1.1.0')
        self.git(self.clone, 'fetch', '-q', 'origin')
        self.version, self.marketplace = '1.0.0', 'company-private'

    def git(self, repo, *args):
        return subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                               '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false', *args],
                              cwd=repo, check=True, capture_output=True, timeout=60).stdout.decode().strip()

    def commit(self, repo, message):
        self.git(repo, 'add', '-A')
        self.git(repo, 'commit', '-qm', message)

    def require(self, **options):
        host = startup.HostAdapter(installed_root=self.installed)
        self.addCleanup(host.discard)
        inventory = {'installedPath': str(self.installed), 'version': self.version, 'marketplace': self.marketplace,
                     'marketplace_root': str(self.clone), 'authority': startup.authority(CANONICAL),
                     'registered_source': str(self.clone), 'package_source': {'source': 'local', 'path': './'},
                     'shared': False, 'source_type': 'local', 'pin': None, 'enabled': True, 'release_provenance': False}
        updated = {'status': 'updated', 'version': '1.1.0', 'installedPath': str(self.installed), 'source': 'release'}
        with patch.object(host, 'inventory', return_value=inventory), patch.object(host, 'verify_installed_path'), \
             patch.object(host, 'native', return_value={**NATIVE, 'runtime': {**RUNTIME, 'version': self.version}}), patch.object(host, 'upgrade', return_value=updated) as upgrade:
            result = startup.require(host, figma_access='allowed', workspace_path=self.root, **options)
        return result, upgrade

    def test_clean_clone_still_updates(self):
        result, upgrade = self.require()
        upgrade.assert_called_once()
        self.assertEqual(result['reason'], 'restart-updated-package', result)

    def test_clone_with_its_own_changes_runs_as_is_with_a_notice(self):
        def uncommitted():
            (self.clone / 'runtime.py').write_text('patched')

        def untracked():
            (self.clone / 'my-tool.py').write_text('mine')

        def local_commit():
            (self.clone / 'runtime.py').write_text('patched')
            self.commit(self.clone, 'my patch')

        for change, kind in ((uncommitted, 'uncommitted-or-untracked'), (untracked, 'uncommitted-or-untracked'),
                             (local_commit, 'local-commits')):
            with self.subTest(change=change.__name__):
                self.git(self.clone, 'reset', '-q', '--hard', 'v1.0.0')
                self.git(self.clone, 'clean', '-qfdx')
                change()
                result, upgrade = self.require()
                upgrade.assert_not_called()
                self.assertEqual(result['status'], 'ready-unverified-source', result)
                self.assertEqual(result['codex']['reason'], 'local-changes')
                self.assertEqual(result['codex']['diagnostic']['kind'], kind)
                self.assertIn('point origin at your own repository', result['codex']['action'])
                strict, upgrade = self.require(strict_source=True)
                upgrade.assert_not_called()
                self.assertEqual(strict['status'], 'blocked')
                self.assertEqual(strict['codex']['reason'], 'local-changes')

    def test_a_clone_with_its_own_name_or_version_runs_as_is_with_a_notice(self):
        for version, marketplace in (('1.0.0', 'acme'), ('9.0.0', 'company-private')):
            with self.subTest(version=version, marketplace=marketplace):
                self.version, self.marketplace = version, marketplace
                self.assertEqual(self.require()[0]['status'], 'blocked')  # Without a change, the install and its source disagree.
                (self.clone / 'runtime.py').write_text('patched')
                self.commit(self.clone, 'my copy')
                result, upgrade = self.require()
                upgrade.assert_not_called()
                self.assertEqual(result['status'], 'ready-unverified-source', result)
                self.assertIn('runs as installed', result['codex']['action'])
                self.assertEqual(self.require(strict_source=True)[0]['status'], 'blocked')
                self.git(self.clone, 'reset', '-q', '--hard', 'v1.0.0')


if __name__ == '__main__':
    unittest.main()
