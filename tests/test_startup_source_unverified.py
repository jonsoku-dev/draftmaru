"""An install whose release source cannot be reached runs with a notice; --strict-source still blocks it."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import plugin_startup as startup

RUNTIME = {'version': '1.0.0', 'implementation': 'a' * 64, 'generation': 'b' * 32}
NATIVE = {'status': 'files-current', 'loaded': 'current-self-reported', 'server_online': True, 'runtime': RUNTIME}
DOWNSTREAM = 'https://git.company.example/design/draftmaru.git'


def offline(args, **_kwargs):
    if args[:2] == ['git', 'ls-remote']:
        return subprocess.CompletedProcess(args, 128, b'', b'fatal: unable to access')
    raise AssertionError(f'unexpected host command: {args}')


def no_git(args, **_kwargs):
    if args[0] == 'git':
        raise FileNotFoundError(2, 'No such file or directory', 'git')
    raise AssertionError(f'unexpected host command: {args}')


class SourceUnverifiedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name)
        env = patch.dict(os.environ, {'CODEX_HOME': str(self.workspace / 'codex'),
                                      'XDG_STATE_HOME': str(self.workspace / 'state')})
        env.start()
        self.addCleanup(env.stop)

    def run_require(self, authority, runner, **options):
        adapter = startup.HostAdapter(runner=runner)
        inventory = {'installedPath': str(startup.ROOT), 'version': '1.0.0', 'marketplace': 'company', 'enabled': True,
                     'authority': authority, 'package_source': {'source': 'local', 'path': './'}, 'shared': False,
                     'source_type': 'local', 'pin': None}
        with patch.object(adapter, 'inventory', return_value=inventory), \
             patch.object(adapter, 'verify_installed_path'), patch.object(adapter, 'native', return_value=NATIVE):
            return startup.require(adapter, figma_access='allowed', workspace_path=self.workspace, **options)

    def test_unreachable_release_source_runs_with_a_notice(self):
        for form, authority, runner, reason in (
                ('zip without a recorded source', None, offline, 'unknown-source'),
                ('private network', DOWNSTREAM, offline, 'offline-auth-or-host-unavailable'),
                ('no git on PATH', DOWNSTREAM, no_git, 'offline-auth-or-host-unavailable')):
            with self.subTest(form=form):
                result = self.run_require(authority, runner)
                self.assertEqual(result['status'], 'ready-unverified-source', result)
                self.assertEqual(result['codex']['status'], 'source-unverified')
                self.assertEqual(result['codex']['reason'], reason)
                self.assertIn('--strict-source', result['codex']['action'])
                strict = self.run_require(authority, runner, strict_source=True)
                self.assertEqual(strict['status'], 'blocked')
                self.assertEqual(strict['codex'], {**strict['codex'], 'status': 'exception', 'reason': reason})

    def test_source_unverified_never_reports_release_ready(self):
        result = self.run_require(None, offline)
        self.assertNotIn(result['status'], ('ready', 'review-ready'))
        self.assertNotIn('upstream', result['codex'])

    def test_cli_exit_code_and_strict_flag(self):
        options = startup.parse_options(['require', '--strict-source'])
        self.assertTrue(options.strict_source)
        self.assertFalse(startup.parse_options(['check']).strict_source)
        for status, code in (('ready-unverified-source', 0), ('blocked', 1)):
            with self.subTest(status=status), patch.object(startup, 'require', return_value={'status': status, 'codex': {}}), \
                 patch('builtins.print'):
                self.assertEqual(startup.run_command(startup.parse_options(['require'])), code)

    def test_an_unfinished_operation_that_holds_back_an_update_is_named(self):
        blocked = {'status': 'blocked', 'codex': {'status': 'exception', 'reason': 'active-or-uncertain-native-operation'}}
        setup = {'ready_for_work': False, 'next_action': 'reconcile-uncertain', 'guidance': 'Read it first.'}
        options = startup.parse_options(['require', '--figma-access', 'allowed', '--workspace', str(self.workspace)])
        with patch.object(startup, 'require', return_value=blocked), patch('figma_control.setup_status', return_value=setup), \
                patch('builtins.print') as printed:
            self.assertEqual(startup.run_command(options), 1)
        self.assertEqual(json.loads(printed.call_args.args[0])['next_action'], 'reconcile-uncertain')

    def test_local_clone_without_a_usable_origin_is_unverified_not_blocked(self):
        """A shallow or recommitted clone may have a file or http origin, none, or no git to read it."""
        root = (self.workspace / 'market').resolve()
        (root / '.git').mkdir(parents=True)
        (root / '.agents/plugins').mkdir(parents=True)
        (root / '.agents/plugins/marketplace.json').write_text(json.dumps(
            {'name': 'company', 'plugins': [{'name': startup.NAME, 'source': {'source': 'local', 'path': './'}}]}))
        installed, version = self.workspace / 'installed', '1.0.0'
        (installed / '.codex-plugin').mkdir(parents=True)
        for manifest in (installed / 'plugin.json', installed / '.codex-plugin/plugin.json'):
            manifest.write_text(json.dumps({'name': startup.NAME, 'version': version}))
        source = {'sourceType': 'local', 'source': str(root)}
        answers = {('codex', '-c', 'features.remote_plugin=false', 'plugin', 'list', '--json'): {'installed': [
                       {'pluginId': startup.NAME + '@company', 'name': startup.NAME, 'marketplaceName': 'company',
                        'version': version, 'installed': True, 'enabled': True, 'marketplaceSource': source}]},
                   ('codex', 'plugin', 'marketplace', 'list', '--json'): {'marketplaces': [
                       {'name': 'company', 'root': str(root), 'marketplaceSource': source}]}}
        for form, origin in (('file origin', b'file:///srv/draftmaru\n'), ('no origin', None), ('no git', FileNotFoundError)):
            def runner(args, **_kwargs):
                if args[0] == 'git':
                    if origin is FileNotFoundError:
                        raise FileNotFoundError(2, 'No such file or directory', 'git')
                    return subprocess.CompletedProcess(args, 0 if origin else 1, origin or b'', b'')
                return subprocess.CompletedProcess(args, 0, json.dumps(answers[tuple(args)]).encode(), b'')
            with self.subTest(form=form):
                self.assertIsNone(startup.HostAdapter(runner=runner, installed_root=installed).inventory()['authority'])


if __name__ == '__main__':
    unittest.main()
