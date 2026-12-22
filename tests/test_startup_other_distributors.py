"""Forks, copies and other marketplaces run as installed: their versions and tags inform, only damage blocks."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests.test_plugin_startup import package, startup
import local_endpoint
import release_archive

FORK = 'https://git.company.example/design/figma-flow'
IDENTITY = {'implementation': 'a' * 64, 'generation': 'b' * 32}


class OtherDistributorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.fork = self.root / 'fork'
        environment = patch.dict(os.environ, {
            'CODEX_HOME': str(self.root / 'codex-home'), 'XDG_STATE_HOME': str(self.root / 'state'),
            'GIT_ALLOW_PROTOCOL': 'file', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_COUNT': '1',
            'GIT_CONFIG_KEY_0': f'url.{self.fork.as_uri()}.insteadOf', 'GIT_CONFIG_VALUE_0': FORK})
        environment.start()
        self.addCleanup(environment.stop)
        self.fork.mkdir()
        self.git(self.fork, 'init', '-q')
        self.release('1.1.0', 'v1.1.0')  # a tag that came along from the original

    def git(self, repo, *args):
        return subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                               '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false', *args],
                              cwd=repo, check=True, capture_output=True, timeout=60).stdout.decode().strip()

    def release(self, version, tag=None, patched=None, market='company-private'):
        package(self.fork, version)
        catalog = self.fork / '.agents/plugins/marketplace.json'
        catalog.write_text(json.dumps({**json.loads(catalog.read_text()), 'name': market}))
        if patched:
            (self.fork / 'patch.py').write_text(patched)
        self.git(self.fork, 'add', '-A')
        self.git(self.fork, 'commit', '-qm', version)
        if tag:
            self.git(self.fork, 'tag', tag)

    def install(self, version, market='company-private', source_type='git'):
        """Clone the fork as its marketplace and copy it into the cache, as Codex does."""
        for name in ('market', 'installed'):
            shutil.rmtree(self.root / name, ignore_errors=True)
        self.market, self.installed = self.root / 'market', self.root / 'installed'
        self.git(self.root, 'clone', '-q', FORK, str(self.market))
        shutil.copytree(self.market, self.installed, ignore=shutil.ignore_patterns('.git'))
        self.inventory = {
            'installedPath': str(self.installed), 'version': version, 'marketplace': market, 'marketplace_root': str(self.market),
            'authority': FORK, 'registered_source': FORK, 'package_source': {'source': 'local', 'path': './'},
            'shared': False, 'source_type': source_type, 'pin': None, 'enabled': True, 'release_provenance': False}

    def require(self, **options):
        host = startup.HostAdapter(installed_root=self.installed)
        self.addCleanup(host.discard)
        native = {'status': 'files-current', 'loaded': 'current-self-reported', 'server_online': True,
                  'runtime': {'version': self.inventory['version'], **IDENTITY}}
        with patch.object(host, 'inventory', return_value=self.inventory), patch.object(host, 'verify_installed_path'), \
             patch.object(host, 'native', return_value=native), \
             patch.object(host, 'upgrade', side_effect=AssertionError('replaced the distributor files')):
            result = startup.require(host, figma_access='allowed', workspace_path=self.root,
                                     **{'apply': not options.get('strict_source'), **options})
        return result['status'], result['codex'].get('reason')

    def test_own_patches_names_versions_and_tags_run_with_a_notice(self):
        for form, release, reason in (
                ('patch on top of the inherited tag', dict(version='1.1.0', patched='mine'), 'distributor-version'),
                ('kept at an older version', dict(version='1.0.0', patched='mine'), 'distributor-version'),
                ('bumped before tagging', dict(version='1.2.0', patched='mine'), 'installed-newer-than-release'),
                ('own version suffix', dict(version='1.1.0-acme.1', patched='mine'), 'distributor-version'),
                ('renamed marketplace', dict(version='1.1.0', market='acme'), 'release-marketplace-mismatch'),
                ('unrelated tag of a larger repository', dict(version='1.1.0', tag='v9.0.0'), 'release-manifest-mismatch')):
            for source_type in ('git', 'local'):
                with self.subTest(form=form, source_type=source_type):
                    self.git(self.fork, 'reset', '-q', '--hard', 'v1.1.0')
                    self.git(self.fork, 'tag', '-d', 'v9.0.0') if 'v9.0.0' in self.git(self.fork, 'tag') else None
                    (self.fork / 'note.txt').write_text(form)
                    self.release(**release)
                    self.install(release['version'], release.get('market', 'company-private'), source_type)
                    self.assertEqual(self.require(), ('ready-unverified-source', reason))
                    self.assertEqual(self.require(strict_source=True)[0], 'blocked')

    def test_a_damaged_install_of_a_fork_still_blocks(self):
        for source_type in ('git', 'local'):
            for damage in ('changed', 'missing'):
                with self.subTest(source_type=source_type, damage=damage):
                    self.git(self.fork, 'reset', '-q', '--hard', 'v1.1.0')
                    self.release('1.1.0', patched='mine')
                    self.install('1.1.0', source_type=source_type)
                    (self.installed / 'patch.py').write_text('broken') if damage == 'changed' else (self.installed / 'patch.py').unlink()
                    self.assertEqual(self.require(), ('blocked', 'installed-bytes-unverified'))
        # The user is editing a local clone, so the folder says nothing about the installed copy.
        (self.market / 'next.py').write_text('work in progress')
        self.assertEqual(self.require()[0], 'ready-unverified-source')

    def test_a_damaged_install_blocks_when_the_release_source_is_out_of_reach(self):
        self.release('1.1.0', patched='mine')
        for form, source_type in (('ZIP folder', 'local'), ('offline Git marketplace', 'git')):
            with self.subTest(form=form):
                self.install('1.1.0', source_type=source_type)
                if form == 'ZIP folder':
                    shutil.rmtree(self.market / '.git')
                    self.inventory['authority'] = None
                with patch.dict(os.environ, {'GIT_CONFIG_COUNT': '0'}):
                    self.assertEqual(self.require()[0], 'ready-unverified-source')
                    (self.installed / 'patch.py').unlink()
                    self.assertEqual(self.require(), ('blocked', 'installed-bytes-unverified'))
                    if source_type == 'local':  # the user moved the folder on, so it no longer shows what was installed
                        (self.market / 'patch.py').write_text('next')
                        self.assertEqual(self.require()[0], 'ready-unverified-source')

    def test_a_snapshot_marker_opts_back_in_to_strict_checks(self):
        self.release('1.1.0', patched='mine', market='acme')
        self.install('1.1.0', 'acme')
        (self.installed / startup.fork_release_policy.SNAPSHOT_MARKER).mkdir()
        self.assertEqual(self.require(), ('blocked', 'release-marketplace-mismatch'))

    def test_version_suffix_is_accepted_by_the_package_and_runtime_checks(self):
        for version, accepted in (('2.4.0', True), ('2.4.0-acme.1', True), ('2.4.0+build.7', True),
                                  ('2.4', False), ('2.4.0-', False), ('2.4.0-a/b', False), ('2.4.0 x', False)):
            with self.subTest(version=version):
                self.assertEqual(bool(local_endpoint.PACKAGE_VERSION_RE.fullmatch(version)), accepted)
                self.assertEqual(bool(release_archive.VERSION.fullmatch(version)), accepted)


if __name__ == '__main__':
    unittest.main()
