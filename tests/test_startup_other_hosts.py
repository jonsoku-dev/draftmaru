"""Installs that Codex does not own, marketplaces the user pinned, and packages that lost a module."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.test_plugin_startup import package, startup
import figma_workspace as workspace
import plugin_manifest

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = 'https://github.com/jonsoku-dev/draftmaru'
IDENTITY = {'implementation': 'a' * 64, 'generation': 'b' * 32}


class HostCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.claude = self.root / 'claude'
        environment = patch.dict(os.environ, {
            'CODEX_HOME': str(self.root / 'codex-home'), 'XDG_STATE_HOME': str(self.root / 'state'),
            'CLAUDE_CONFIG_DIR': str(self.claude), 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'})
        environment.start()
        self.addCleanup(environment.stop)
        for key in ('CODEX_THREAD_ID', 'CLAUDE_CODE_PLUGIN_CACHE_DIR'):
            os.environ.pop(key, None)

    def git(self, repo, *args):
        return subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', *args],
                              cwd=repo, check=True, capture_output=True, timeout=60).stdout.decode().strip()

    def require(self, root, inventory=None, **options):
        def runner(args, **kwargs):
            if args[0] == 'codex':
                raise FileNotFoundError(2, 'No such file or directory', 'codex')
            return subprocess.run(args, **kwargs)
        host = startup.HostAdapter(runner=runner, installed_root=root)
        native = {'status': 'files-current', 'loaded': 'current-self-reported', 'server_online': True,
                  'runtime': {'version': startup.package(root), **IDENTITY}}
        with patch.object(host, 'native', return_value=native):
            return startup.require(host, figma_access='allowed', workspace_path=self.root, **options)


class OtherHostTests(HostCase):
    def claude_install(self, kind='git', version='1.0.0'):
        """The folders and records Claude Code 2.1.348 leaves after `claude plugin install`."""
        market = package(self.root / 'market', version)
        (market / '.claude-plugin').mkdir(exist_ok=True)
        (market / '.claude-plugin/marketplace.json').write_text(json.dumps(
            {'name': 'company', 'owner': {'name': 'Company'}, 'plugins': [{'name': startup.NAME, 'source': './'}]}))
        self.git(market, 'init', '-q')
        self.git(market, 'add', '-A')
        self.git(market, 'commit', '-qm', version)
        installed = self.claude / 'plugins/cache/company' / startup.NAME / version
        shutil.copytree(market, installed, ignore=shutil.ignore_patterns('.git'))
        (installed / '.in_use').mkdir()
        (installed / '.in_use/123').write_text('{}')
        (self.claude / 'plugins/installed_plugins.json').write_text(json.dumps({'version': 2, 'plugins': {
            startup.NAME + '@company': [{'scope': 'user', 'installPath': str(installed), 'version': version,
                                         'gitCommitSha': self.git(market, 'rev-parse', 'HEAD')}]}}))
        (self.claude / 'plugins/known_marketplaces.json').write_text(json.dumps(
            {'company': {'source': {'source': kind}, 'installLocation': str(market)}}))
        return market, installed

    def test_claude_code_install_needs_no_codex_and_reports_its_source_unverified(self):
        market, installed = self.claude_install()
        result = self.require(installed)
        self.assertEqual((result['status'], result['codex']['reason']), ('ready-unverified-source', 'installed-by-other-host'), result)
        self.assertNotIn('--strict-source', result['codex']['action'])
        self.assertEqual(self.require(installed, strict_source=True)['status'], 'blocked')
        # A local marketplace folder is loaded in place, not from the cache.
        market, _installed = shutil.rmtree(self.root / 'market'), shutil.rmtree(self.claude)
        market, _installed = self.claude_install('directory')
        self.assertEqual(self.require(market)['status'], 'ready-unverified-source')

    def test_a_missing_file_of_a_claude_code_install_blocks_with_its_own_repair(self):
        market, installed = self.claude_install()
        (installed / 'runtime.py').unlink()
        result = self.require(installed)
        self.assertEqual((result['status'], result['codex']['reason']), ('blocked', 'installed-files-missing'))
        action = result['codex']['diagnostic']['action']
        self.assertIn(f'claude plugin install {startup.NAME}@company', action)
        self.assertNotIn('codex', action)
        (installed / 'runtime.py').write_text('edited in place')
        self.assertEqual(self.require(installed)['status'], 'ready-unverified-source')

    def test_the_documented_update_reads_the_marketplace_again_first(self):
        """`claude plugin update` alone compares with the copy of the marketplace that it already has."""
        commands = re.findall(r'claude plugin (?:marketplace )?update', (ROOT / 'docs/installation.md').read_text(encoding='utf-8'))
        self.assertEqual(commands, ['claude plugin marketplace update', 'claude plugin update'])

    def test_unknown_host_runs_and_a_stale_figma_runtime_still_blocks(self):
        installed = package(self.root / 'elsewhere')
        self.assertEqual(self.require(installed)['status'], 'ready-unverified-source')
        with patch.dict(IDENTITY, generation='stale'):
            self.assertEqual(self.require(installed)['status'], 'blocked')

    def test_codex_keeps_its_own_checks(self):
        installed = package(self.root / 'elsewhere')
        home = self.root / 'codex-home'
        with patch.dict(os.environ, {'CODEX_THREAD_ID': 'thread'}):
            self.assertEqual(self.require(installed)['codex']['diagnostic']['kind'], 'executable-missing')
        home.mkdir()
        (home / 'config.toml').write_text(f'[marketplaces.company]\nsource_type = "local"\nsource = {json.dumps(str(installed))}\n')
        self.assertEqual(self.require(installed)['codex']['diagnostic']['stage'], 'codex-plugin-list')
        self.assertEqual(self.require(package(home / 'plugins/cache/company/x/1.0.0'))['status'], 'blocked')


class UserPinTests(HostCase):
    def setUp(self):
        super().setUp()
        self.old, self.new = package(self.root / 'old'), package(self.root / 'new', '1.1.0')
        self.home = self.root / 'codex-home'
        self.home.mkdir()

    def inventory(self, ref):
        (self.home / 'config.toml').write_text(
            f'[marketplaces.company]\nsource_type = "git"\nsource = "{ORIGINAL}.git"\n' + (f'ref = "{ref}"\n' if ref else ''))
        host = startup.HostAdapter(installed_root=self.old)
        user_ref = host.user_ref('company', ORIGINAL + '.git', host.codex_config(self.home))
        return host, {'installedPath': str(self.old), 'version': '1.0.0', 'marketplace': 'company', 'marketplace_root': str(self.old),
                      'authority': ORIGINAL, 'package_source': {'source': 'local', 'path': './'}, 'shared': False,
                      'source_type': 'git', 'pin': None, 'enabled': True, 'user_ref': user_ref}

    def ensure(self, ref, **options):
        host, inventory = self.inventory(ref)
        candidate = {'version': '1.1.0', 'tag': 'v1.1.0', 'authority': ORIGINAL, 'path': str(self.new),
                     'bytes': startup.source_bytes(self.new)}
        with patch.object(host, 'inventory', return_value=inventory), patch.object(host, 'candidate', return_value=candidate), \
             patch.object(host, 'verify_upstream', return_value={'status': 'current'}), \
             patch.object(host, 'command', side_effect=AssertionError('changed a pinned install')):
            return startup.ensure(host, **options)['codex']

    def updater_record(self, authority=ORIGINAL):
        folder = self.root / 'state' / startup.NAME / 'plugin-updates/recovery-a'
        folder.mkdir(parents=True, exist_ok=True)
        for path in (folder, *folder.parents[:3]):
            path.chmod(0o700)
        workspace.atomic(folder / 'recovery.json', workspace.encode(
            {'marketplace': 'company', 'authority': authority, 'candidate_source': str(self.new)}))

    def test_a_user_pin_stands_and_names_the_newer_release(self):
        result = self.ensure('v1.0.0')
        self.assertEqual((result['status'], result['pinned_ref'], result['latest_tag']), ('source-unverified', 'v1.0.0', 'v1.1.0'))
        self.assertEqual(result['reason'], 'marketplace-ref-pin')
        self.assertIn('without --ref', result['action'])
        strict = self.ensure('v1.0.0', strict_source=True)
        self.assertEqual((strict['status'], strict['reason']), ('exception', 'explicit-version-pin'))

    def test_only_the_updaters_own_pin_is_followed_by_updates(self):
        self.assertEqual(self.inventory('v1.1.0')[1]['user_ref'], 'v1.1.0')
        self.updater_record('https://github.com/someone/else')
        self.assertEqual(self.inventory('v1.1.0')[1]['user_ref'], 'v1.1.0')
        self.updater_record()
        self.assertIsNone(self.inventory('v1.1.0')[1]['user_ref'])
        self.assertEqual(self.inventory('v1.0.0')[1]['user_ref'], 'v1.0.0')
        self.assertIsNone(self.inventory(None)[1]['user_ref'])


class MissingFileTests(HostCase):
    def test_a_missing_file_names_the_file_and_the_repair(self):
        for home, command in (('codex-home', f'codex plugin add {startup.NAME}@company'),
                              ('claude', f'claude plugin install {startup.NAME}@company'), (None, 'the tool that installed it')):
            target = self.root / home / 'plugins/cache/company' / startup.NAME / '1.0.0' if home else self.root / 'copy'
            shutil.copytree(ROOT / 'tools', target / 'tools', ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copy(ROOT / 'plugin.json', target)
            for path in ROOT.iterdir():
                if path.name not in ('tools', 'plugin.json', '.git'):
                    (target / path.name).symlink_to(path)
            for name in ('tools/local_endpoint.py', 'tools/startup_host_adapter.py', 'tools/other_host_install.py',
                         'tools/private_io.py'):
                with self.subTest(home=home, name=name):
                    path = target / name
                    saved = path.read_bytes()
                    path.unlink()
                    reply = subprocess.run([sys.executable, '-B', str(target / 'tools/plugin_startup.py'), 'check'],
                                           capture_output=True, text=True, timeout=30)
                    path.write_bytes(saved)
                    self.assertEqual((reply.returncode, reply.stderr), (1, ''))
                    result = json.loads(reply.stdout)
                    self.assertEqual((result['reason'], result['missing']), ('package-file-missing', str(path)))
                    self.assertIn(str(path), result['action'])
                    self.assertIn(command, result['action'])


class ManifestTests(unittest.TestCase):
    def test_every_host_manifest_comes_from_the_portable_one(self):
        manifest = json.loads((ROOT / 'plugin.json').read_bytes())
        market = json.loads((ROOT / '.agents/plugins/marketplace.json').read_bytes())['name']
        self.assertEqual(plugin_manifest.check(ROOT), [])
        claude = json.loads((ROOT / '.claude-plugin/plugin.json').read_bytes())
        self.assertEqual((claude['name'], claude['version']), (manifest['name'], manifest['version']))
        # Anthropic's directory reads the listing from these fields, and the icon must be a square PNG of 512 to 2048 px.
        icon = (ROOT / claude['icon']).read_bytes()
        self.assertEqual(icon[:8], b'\x89PNG\r\n\x1a\n')
        width, height = (int.from_bytes(icon[at:at + 4]) for at in (16, 20))
        self.assertTrue(width == height and 512 <= width <= 2048 and len(icon) < 2_000_000, (width, height, len(icon)))
        for key in ('documentationUrl', 'supportUrl', 'privacyPolicyUrl'):
            self.assertTrue(claude[key].startswith(manifest['repository'] + '/'), claude[key])
        with self.assertRaisesRegex(ValueError, 'com.anthropic extension cannot override'):
            plugin_manifest.projection({**manifest, 'extensions': {'com.anthropic': {'version': '9.9.9'}}}, 'com.anthropic')
        catalog = json.loads((ROOT / '.claude-plugin/marketplace.json').read_bytes())
        self.assertEqual((catalog['name'], [(row['name'], row['source']) for row in catalog['plugins']]),
                         (market, [(manifest['name'], './')]))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('.agents', '.codex-plugin', '.claude-plugin'):
                shutil.copytree(ROOT / name, root / name)
            (root / 'plugin.json').write_text(json.dumps({**manifest, 'version': manifest['version'] + '-acme.1'}))
            (root / '.claude-plugin/marketplace.json').unlink()
            self.assertEqual([row['path'] for row in plugin_manifest.check(root)],
                             ['.codex-plugin/plugin.json', '.claude-plugin/plugin.json', '.claude-plugin/marketplace.json'])
            # A fork that renames the plugin keeps the name and the policy of its Codex marketplace.
            (root / 'plugin.json').write_text(json.dumps({**manifest, 'name': 'acme-design'}))
            plugin_manifest.write(root)
            self.assertEqual(plugin_manifest.check(root), [])
            before, after = (json.loads((folder / '.agents/plugins/marketplace.json').read_bytes()) for folder in (ROOT, root))
            here = [row for row in before['plugins'] if row['source'] == {'source': 'local', 'path': './'}]
            self.assertEqual(len(here), 1, 'The Codex marketplace must offer this plugin once.')
            here[0]['name'] = 'acme-design'
            self.assertEqual(after, before)


if __name__ == '__main__':
    unittest.main()
