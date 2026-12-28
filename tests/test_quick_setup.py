"""One-command setup: it does every step on this computer, and its page follows the real state."""
import contextlib
import http.client
import http.server
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import figma_control
import figma_workspace
import host_versions
import local_endpoint
import panel_artifacts
import quick_setup

TEXT = json.loads((ROOT / 'tools/quick_setup_text.json').read_text(encoding='utf-8'))


def shape(value):
    if isinstance(value, dict):
        return {key: shape(item) for key, item in value.items()}
    return [shape(item) for item in value] if isinstance(value, list) else sorted(re.findall(r'\{\w+\}', value)) if isinstance(value, str) else value


class TextTests(unittest.TestCase):
    def test_the_page_says_the_same_in_every_language_of_the_panel(self):
        panel = json.loads((ROOT / 'figma-bridge/locales/relay.json').read_text(encoding='utf-8'))['relay.title']
        self.assertEqual(set(TEXT), set(panel))
        for locale in TEXT:
            self.assertEqual(shape(TEXT[locale]), shape(TEXT['en']), locale)

    def test_every_stop_has_an_explanation(self):
        source = (ROOT / 'tools/quick_setup.py').read_text(encoding='utf-8')
        named = set(re.findall(r"SetupStop\('([a-z-]+)'", source)) | {'install-failed', 'failed'} | quick_setup.NEEDS_FIGMA
        from_status = {step['action'] for step in figma_control.SETUP_STEPS if step['blocked_by']} | {'recover-registration'}
        done_here = {quick_setup.ACTION[fact] for fact in ('workspace_available', 'control_enabled', 'manifest_synced', 'server_running', 'plugin_connected')}
        self.assertLessEqual({'two-copies', 'codex-missing', 'server-failed'}, named)
        self.assertEqual((named | from_status) - done_here - set(TEXT['en']['problems']), set())


class PageTests(unittest.TestCase):
    def setUp(self):
        self.board = quick_setup.Board('python3 quick_setup.py')
        with mock.patch.object(quick_setup.webbrowser, 'open') as opened, contextlib.redirect_stdout(io.StringIO()):
            self.server = quick_setup.open_page(self.board)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = opened.call_args.args[0]

    def press(self, path, origin):
        connection = http.client.HTTPConnection(local_endpoint.BIND_HOST, self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.request('POST', path, headers={'Origin': origin})
        return connection.getresponse().status

    def get(self, path, host=None):
        connection = http.client.HTTPConnection(local_endpoint.BIND_HOST, self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.request('GET', path, headers={'Host': host} if host else {})
        reply = connection.getresponse()
        return reply.status, reply.read()

    def test_only_the_opened_address_answers(self):
        prefix = self.server.prefix
        self.assertTrue(self.url.endswith(prefix))
        for name in quick_setup.PAGE_FILES:
            self.assertEqual(self.get(prefix + name)[0], 200, name)
        self.assertEqual(self.get('/state')[0], 404)
        self.assertEqual(self.get(prefix + '../quick_setup.py')[0], 404)
        self.assertEqual(self.get(prefix + 'state', host='attacker.example')[0], 404)

    def test_only_a_button_of_this_page_reaches_the_setup(self):
        prefix, here = self.server.prefix, 'http://' + local_endpoint.bind_header(self.server.server_port)
        for path, origin in ((prefix + 'stop', 'https://attacker.example'), ('/stop', here), (prefix + 'delete', here)):
            self.assertEqual(self.press(path, origin), 404, (path, origin))
        self.assertIsNone(self.board.wait(0.01))
        self.assertEqual(self.press(prefix + 'stop', here), 202)
        self.assertEqual(self.board.wait(5), 'stop')

    def test_the_same_answer_twice_is_a_change_and_an_old_one_goes_away(self):
        self.board.notice({'code': 'busy', 'detail': '1'})
        self.board.answered()
        first = self.board.snapshot()
        self.board.notice({'code': 'busy', 'detail': '1'})
        self.board.answered()
        self.assertNotEqual(first, self.board.snapshot())
        with mock.patch.object(quick_setup, 'NOTICE_SECONDS', -1):
            self.board.notice({'code': 'busy', 'detail': '1'})
        self.assertIsNone(json.loads(self.board.snapshot())['notice'])

    def test_the_next_version_keeps_the_address_of_the_open_page(self):
        self.server.shutdown()
        self.server.server_close()
        with mock.patch.dict(os.environ, {quick_setup.PAGE_ADDRESS: f'{self.server.server_port} {self.server.prefix}'}), \
                mock.patch.object(quick_setup.webbrowser, 'open', side_effect=AssertionError):
            after = quick_setup.open_page(self.board)
            self.assertNotIn(quick_setup.PAGE_ADDRESS, os.environ)
        self.addCleanup(after.server_close)
        self.addCleanup(after.shutdown)
        self.assertEqual((after.server_port, after.prefix), (self.server.server_port, self.server.prefix))

    def test_a_stuck_step_stays_until_it_is_done_and_then_the_page_changes(self):
        def state():
            return json.loads(self.get(self.server.prefix + 'state')[1])
        self.board.begin('plugin')
        self.board.done('plugin', version='1.0.0')
        self.board.begin('packages')
        self.board.stuck('packages-failed', 'no network')
        self.board.begin('packages')
        self.assertEqual((state()['steps']['packages'], state()['problem']['code']), ('stuck', 'packages-failed'))
        self.board.done('packages')
        self.board.begin('server')
        self.assertEqual((state()['steps']['packages'], state()['problem'], state()['steps']['server']), ('done', None, 'now'))
        self.board.ready()
        self.assertTrue(state()['ready'])


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class RunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        folders = {name: str(self.home / name) for name in ('XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME', 'CODEX_HOME')}
        for folder in folders.values():
            Path(folder).mkdir(mode=0o700)
        codex = self.home / 'bin/codex'  # These runs only ask whether a codex command exists.
        codex.parent.mkdir()
        codex.write_text('#!/bin/sh\nexit 1\n')
        codex.chmod(0o755)
        folders['PATH'] = f'{codex.parent}{os.pathsep}{os.environ["PATH"]}'
        for patch in (mock.patch.dict(os.environ, folders), mock.patch.object(quick_setup, 'python_environment', lambda _plugin: Path(sys.executable)),
                      mock.patch.object(quick_setup, 'figma_is_open', lambda: True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.workspace = self.home / 'workspace'
        self.board = quick_setup.Board('command')

    def run_setup(self, *arguments):
        options = quick_setup.parse(['--skip-install', '--workspace', str(self.workspace), *arguments])
        setup = quick_setup.Run(options, self.board)
        self.addCleanup(self.stop_server, setup)
        return setup

    @staticmethod
    def stop_server(setup):
        if setup.setup and setup.setup.server:
            setup.setup.server.terminate()
            setup.setup.server.wait(10)

    def attempt(self, setup):
        """One pass. Returns the code of the step that needs the user, or None when everything works."""
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                setup.attempt()
            except quick_setup.SetupStop as stop:
                self.board.stuck(stop.code, str(stop), **stop.facts)
                return stop.code
        return None

    def poll_as_plugin(self, locale):
        settings = figma_control.config(self.workspace)
        context = {'session_id': 'plugin-session', 'file_key': 'fixturefile', 'page_id': '12:1', 'user_id': 'user-1', 'selection': [], 'locale': locale,
                   'profile': {'declared': {'plan': 'unknown', 'seat': 'unknown'}, 'needsSetup': False, 'storage': 'local'}}
        body = {'session_id': 'plugin-session', 'file_key': 'fixturefile', 'page_id': '12:1',
                'runtime': figma_workspace.current(self.workspace)['runtime'], 'relay': {'context': context}}
        connection = http.client.HTTPConnection(local_endpoint.BIND_HOST, settings['port'], timeout=10)
        self.addCleanup(connection.close)
        connection.request('POST', '/control/poll', json.dumps(body), {
            'Host': local_endpoint.host_header(settings['port']), 'Origin': 'null', 'Content-Type': 'application/json',
            'Authorization': 'Bearer ' + settings['token']})
        reply = connection.getresponse()
        self.assertEqual(reply.status, 200, reply.read())

    def test_everything_but_figma_is_done_in_one_run_and_the_connection_finishes_it(self):
        state_folder = self.home / 'XDG_STATE_HOME/draftmaru'
        state_folder.mkdir(mode=0o755)  # as 2.6.0 and 2.7.0 made it
        setup = self.run_setup('--port', str(quick_setup.free_port(47310)))
        self.assertEqual(self.attempt(setup), 'open-plugin')
        self.assertEqual(state_folder.stat().st_mode & 0o777, 0o700, 'the startup check refuses to update otherwise')
        plugin_id = json.loads((self.workspace / 'manifest.json').read_text(encoding='utf-8'))['id']
        self.assertRegex(plugin_id, r'^[0-9]{19}$')
        state = json.loads(self.board.snapshot())
        self.assertEqual(state['steps'], {'plugin': 'done', 'packages': 'done', 'server': 'done', 'figma': 'turn'})
        self.assertEqual(state['facts']['manifest'], str(self.workspace / 'manifest.json'))

        self.poll_as_plugin('ja')
        with mock.patch.object(quick_setup.Setup, 'check', lambda _self: 'ready'):
            self.assertIsNone(self.attempt(setup))
        state = json.loads(self.board.snapshot())
        self.assertEqual((state['steps']['figma'], state['problem'], state['locale']), ('done', None, 'ja'))

    def test_the_server_stops_only_when_nothing_runs_and_starts_only_when_asked(self):
        setup = self.run_setup('--port', str(quick_setup.free_port(47400)))
        self.attempt(setup)
        settings = figma_control.config(self.workspace)
        reply = local_endpoint.connect(settings['port'])
        self.addCleanup(reply.close)
        reply.request('POST', local_endpoint.STOP_ROUTE, '{}', {'Host': local_endpoint.host_header(settings['port']), 'Origin': 'null',
                      'Content-Type': 'application/json', 'Authorization': 'Bearer ' + settings['token']})
        self.assertEqual(reply.getresponse().status, 403, 'a page must not stop the server')

        self.assertIsNone(setup.setup.stop_server())
        self.assertEqual(setup.setup.server.wait(10), 0)
        with self.assertRaises(quick_setup.ServerOff):
            self.attempt(setup)
        setup.setup.served = False
        self.assertEqual(self.attempt(setup), 'open-plugin')

    def test_a_running_operation_keeps_the_server(self):
        self.attempt(self.run_setup('--port', str(quick_setup.free_port(47430))))
        server = mock.Mock(workspace=self.workspace)
        self.addCleanup(figma_control.STOPPING.clear)
        with mock.patch.object(figma_control, '_peek_active_operations', lambda _root: [{'state': 'claimed'}]):
            self.assertEqual(figma_control.accept_stop(server, {}), {'stopping': False, 'running_operations': 1})
        self.assertFalse(figma_control.STOPPING)
        self.assertEqual(figma_control.accept_stop(server, {}), {'stopping': True, 'running_operations': 0})

    def test_a_second_run_keeps_the_workspace_and_its_id(self):
        port = str(quick_setup.free_port(47340))
        first = self.run_setup('--port', port)
        self.attempt(first)
        identity = (self.workspace / 'identity.json').read_bytes()
        self.stop_server(first)
        self.assertEqual(self.attempt(self.run_setup()), 'open-plugin')
        self.assertEqual((self.workspace / 'identity.json').read_bytes(), identity)
        self.assertEqual(figma_control.config(self.workspace)['port'], int(port))

    def test_an_id_that_figma_assigned_is_used(self):
        manifest = self.home / 'assigned.json'
        manifest.write_text('{"id": "554433"}', encoding='utf-8')
        self.attempt(self.run_setup('--id-from', str(manifest), '--port', str(quick_setup.free_port(47370))))
        self.assertEqual(json.loads((self.workspace / 'manifest.json').read_text(encoding='utf-8'))['id'], '554433')

    def test_a_server_of_another_version_is_replaced(self):
        first = self.run_setup('--port', str(quick_setup.free_port(47460)))
        self.attempt(first)
        old = first.setup.server
        second = self.run_setup()
        status = quick_setup.Setup.status
        stale = lambda setup: {**status(setup), **({'next_action': quick_setup.ACTION['server_current']} if old.poll() is None else {})}
        with mock.patch.object(quick_setup.Setup, 'status', stale):
            self.assertEqual(self.attempt(second), 'open-plugin')
        self.assertEqual(old.wait(10), 0)
        self.assertIsNone(second.setup.server.poll())

    def test_a_state_folder_that_cannot_be_written_is_shown_and_the_next_pass_works(self):
        state_folder = self.home / 'XDG_STATE_HOME'
        state_folder.chmod(0o500)
        self.addCleanup(state_folder.chmod, 0o700)
        setup = self.run_setup('--port', str(quick_setup.free_port(47340)))
        self.assertEqual(self.attempt(setup), 'failed')
        self.assertIn(str(state_folder), json.loads(self.board.snapshot())['problem']['detail'])
        state_folder.chmod(0o700)
        self.assertEqual(self.attempt(setup), 'open-plugin')

    def test_a_busy_server_of_another_version_stays(self):
        setup = self.run_setup()
        setup.setup = quick_setup.Setup(ROOT, Path(sys.executable), setup.options)
        with mock.patch.object(quick_setup.Setup, 'stop_server', lambda _setup: {'code': 'busy', 'detail': '1'}), \
                mock.patch.object(quick_setup.Setup, 'start_server', side_effect=AssertionError), \
                self.assertRaises(quick_setup.SetupStop) as stop:
            setup.setup.restart_server({'guidance': 'restart', 'control_port': 47460})
        self.assertEqual(stop.exception.code, quick_setup.ACTION['server_current'])

    def installed(self, source_type):
        name = quick_setup.NAME
        codex = Path(os.environ['CODEX_HOME'])
        folder = codex / 'plugins/cache/market' / name / '1.0.0'
        folder.mkdir(parents=True)
        (folder / 'plugin.json').write_text('{}', encoding='utf-8')
        (codex / 'config.toml').write_text(f'[marketplaces.market]\nsource_type = "{source_type}"\n[plugins."{name}@market"]\nenabled = true\n',
                                           encoding='utf-8')
        return name

    def test_an_update_refreshes_a_git_marketplace_and_reinstalls(self):
        name, calls = self.installed('git'), []
        answers = {'upgrade': {'errors': []}, 'add': {'installedPath': '/new/2.0.0'}}
        with mock.patch.object(quick_setup, 'reply', lambda args, *_rest: calls.append(args) or answers[args[-3]]):
            self.assertEqual(quick_setup.update_plugin(str(ROOT), None), Path('/new/2.0.0'))
        self.assertEqual([call[2:] for call in calls], [['marketplace', 'upgrade', 'market', '--json'], ['add', f'{name}@market', '--json']])

    def test_an_update_leaves_the_plugin_folder_before_codex_removes_it(self):
        self.installed('git')
        plugin = quick_setup.installed_copies(quick_setup.NAME)[0][1].resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(plugin)
        folders = []
        with mock.patch.object(quick_setup, 'reply', lambda *_args: folders.append(Path.cwd()) or {'errors': [], 'installedPath': '/new'}):
            quick_setup.update_plugin(str(ROOT), None)
        self.assertEqual(len(folders), 2)
        self.assertNotIn(plugin, folders)

    def test_an_update_of_a_folder_only_reinstalls(self):
        name, calls = self.installed('local'), []
        with mock.patch.object(quick_setup, 'reply', lambda args, *_rest: calls.append(args) or {'installedPath': '/new/2.0.0'}):
            quick_setup.update_plugin(str(ROOT), None)
        self.assertEqual([call[2:] for call in calls], [['add', f'{name}@market', '--json']])

    def test_the_new_version_continues_an_update_with_its_own_code(self):
        with mock.patch.object(quick_setup, 'update_plugin', lambda *_source: Path('/new/2.0.0')), \
                mock.patch.object(quick_setup.os, 'execv', side_effect=SystemExit) as run, contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaises(SystemExit):
            quick_setup.main(['--update', '--no-wait'])
        self.assertEqual(run.call_args.args[1][1:], ['-B', '/new/2.0.0/tools/quick_setup.py', '--no-wait', '--all-workspaces'])

    def test_the_new_version_goes_on_when_the_update_removed_the_folder_that_the_command_ran_in(self):
        self.addCleanup(os.chdir, os.getcwd())
        old = tempfile.mkdtemp()
        os.chdir(old)
        os.rmdir(old)
        with mock.patch.object(quick_setup, 'drive', lambda *_args: 0):
            self.assertEqual(quick_setup.main(['--no-page']), 0)
        self.assertEqual(Path.cwd(), quick_setup.ROOT)

    def test_an_interrupted_update_says_how_to_go_on(self):
        output = io.StringIO()
        with mock.patch.object(quick_setup, 'update_plugin', side_effect=KeyboardInterrupt), contextlib.redirect_stdout(output):
            self.assertEqual(quick_setup.main(['--update', '--no-wait']), 130)
        self.assertIn('Run the same command again to continue.', output.getvalue())

    def test_a_plugin_that_was_replaced_during_the_setup_hands_over_to_its_successor(self):
        self.installed('git')
        successor = Path(os.environ['CODEX_HOME']) / 'plugins/cache/market' / quick_setup.NAME / '1.0.0'
        setup = self.run_setup('--port', str(quick_setup.free_port(47490)))
        self.attempt(setup)
        reply = json.dumps({'status': 'blocked', 'reason': 'restart-updated-package'})
        with mock.patch.object(quick_setup, 'run', lambda *_args, **_options: mock.Mock(returncode=2, stdout=reply, stderr='')), \
                self.assertRaises(quick_setup.Replaced):
            setup.setup.check()
        page = mock.Mock(server_port=1234, prefix='/secret/')
        # The release can have the version, and so the folder, of the code that was installed before it.
        for running in (quick_setup.ROOT, successor.resolve()):
            with self.subTest(running=running), mock.patch.object(quick_setup, 'ROOT', running), \
                    mock.patch.object(quick_setup, 'drive', side_effect=quick_setup.Replaced), \
                    mock.patch.object(quick_setup, 'open_page', lambda _board: page), \
                    mock.patch.object(quick_setup.os, 'execv', side_effect=SystemExit) as run, contextlib.redirect_stdout(io.StringIO()), \
                    self.assertRaises(SystemExit):
                quick_setup.main(['--port', '1'])
            self.assertEqual(run.call_args.args[1][1:], ['-B', str(successor / 'tools/quick_setup.py'), '--port', '1'])
            self.assertEqual(os.environ.pop(quick_setup.PAGE_ADDRESS), '1234 /secret/')

    def test_an_install_that_the_startup_check_fixed_to_a_tag_follows_releases_again(self):
        name, calls = self.installed('git'), []
        config = Path(os.environ['CODEX_HOME']) / 'config.toml'
        config.write_text(config.read_text(encoding='utf-8').replace('source_type = "git"', 'source_type = "git"\nsource = "owner/repo"\nref = "v1.0.0"'), encoding='utf-8')

        def reply(args, *_rest):
            calls.append(args[2:-1])
            if args[3] == 'add' and network != 'on':
                raise KeyboardInterrupt if network == 'stopped' else quick_setup.SetupStop('install-failed', 'offline')
            return {'installedPath': '/new/2.0.0', 'errors': []}

        def run(args):
            if args[0] != 'git':
                calls.append(args[2:-1])
            return mock.Mock(returncode=int(network == 'off'), stderr='no network')
        for user_ref, network, expected in (
                (None, 'on', [['marketplace', 'remove', 'market'], ['marketplace', 'add', 'owner/repo'], ['add', f'{name}@market']]),
                (None, 'lost on the way', [['marketplace', 'remove', 'market'], ['marketplace', 'add', 'owner/repo'], ['marketplace', 'add', 'owner/repo', '--ref', 'v1.0.0']]),
                (None, 'stopped', [['marketplace', 'remove', 'market'], ['marketplace', 'add', 'owner/repo'], ['marketplace', 'add', 'owner/repo', '--ref', 'v1.0.0']]),
                (None, 'off', []),
                ('v1.0.0', 'on', [['add', f'{name}@market']])):
            calls.clear()
            with self.subTest(user_ref=user_ref, network=network), contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch.object(quick_setup.plugin_startup.HostAdapter, 'user_ref', lambda *_args: user_ref), \
                    mock.patch.object(quick_setup, 'reply', reply), mock.patch.object(quick_setup, 'run', run):
                with self.assertRaises(KeyboardInterrupt if network == 'stopped' else quick_setup.SetupStop) if network != 'on' else contextlib.nullcontext():
                    quick_setup.update_plugin(str(ROOT), None)
                self.assertEqual(calls, expected)

    def test_another_ref_than_the_one_of_the_install_stops_and_says_how_to_get_it(self):
        name, calls = self.installed('git'), []
        config = Path(os.environ['CODEX_HOME']) / 'config.toml'
        plain = config.read_text(encoding='utf-8')
        for registered in ('source = "owner/repo"', 'source = "owner/repo"\nref = "v1.0.0"'):
            config.write_text(plain.replace('source_type = "git"', 'source_type = "git"\n' + registered), encoding='utf-8')
            for change in (quick_setup.install_plugin, quick_setup.update_plugin):
                with self.subTest(registered=registered, change=change.__name__), self.assertRaises(quick_setup.SetupStop) as stop, \
                        mock.patch.object(quick_setup, 'reply', lambda args, *_rest: calls.append(args) or {'installedPath': '/new', 'errors': []}):
                    change(str(ROOT), 'v0.9.0')
                self.assertIn(f'codex plugin remove {name}@market\n  codex plugin marketplace remove market\n'
                              f'  codex plugin marketplace add owner/repo --ref v0.9.0\n  codex plugin add {name}@market\n', str(stop.exception))
        self.assertEqual(calls, [])
        # The second run of the same command goes on, and an update stays on the tag.
        self.assertEqual(quick_setup.install_plugin(str(ROOT), 'v1.0.0')[1], 'already installed')
        with mock.patch.object(quick_setup, 'reply', lambda args, *_rest: calls.append(args[2:-1]) or {'installedPath': '/new'}), \
                mock.patch.object(quick_setup.plugin_startup.HostAdapter, 'user_ref', lambda *_args: None), contextlib.redirect_stdout(io.StringIO()):
            quick_setup.update_plugin(str(ROOT), 'v1.0.0')
        self.assertEqual(calls, [['add', f'{name}@market']])

    def update_record(self, folder, authority, market='market'):
        """What the startup check keeps of an update."""
        record = Path(os.environ['XDG_STATE_HOME']) / quick_setup.NAME / 'plugin-updates' / folder / 'recovery.json'
        record.parent.mkdir(mode=0o700, parents=True)
        figma_workspace.atomic(record, json.dumps({'marketplace': market, 'authority': authority}).encode())
        return record

    def test_a_marketplace_that_an_earlier_update_lost_is_registered_again(self):
        name, calls = self.installed('git'), []
        (Path(os.environ['CODEX_HOME']) / 'config.toml').write_text(f'[plugins."{name}@market"]\nenabled = true\n', encoding='utf-8')
        os.utime(self.update_record('recovery-1', 'https://company.example/earlier'), (1, 1))
        self.update_record('recovery-2', 'https://company.example/repo')
        self.update_record('recovery-3', 'https://company.example/unrelated', market='other')
        with mock.patch.object(quick_setup, 'reply', lambda args, *_rest: calls.append(args) or {'installedPath': '/new/2.0.0'}), \
                mock.patch.object(quick_setup, 'run', lambda _args: mock.Mock(returncode=0)):
            quick_setup.update_plugin(str(ROOT), None)
        self.assertEqual([call[2:-1] for call in calls], [['marketplace', 'add', 'https://company.example/repo'], ['add', f'{name}@market']])

    def test_an_install_from_a_copy_of_the_startup_check_follows_releases_again(self):
        """The startup check registers its own folder after a failed update, and when it updates a clone."""
        name, calls = self.installed('local'), []
        copy = self.update_record('recovery-1', 'https://company.example/repo').with_name('source')
        config = Path(os.environ['CODEX_HOME']) / 'config.toml'
        config.write_text(config.read_text(encoding='utf-8').replace('source_type = "local"', f'source_type = "local"\nsource = "{copy}"'), encoding='utf-8')

        def reply(args, *_rest):
            calls.append(args[2:-1])
            if args[3] == 'add' and network != 'on':
                raise quick_setup.SetupStop('install-failed', 'offline')
            return {'installedPath': '/new/2.0.0'}

        def run(args):
            if args[0] != 'git':
                calls.append(args[2:-1])
            return mock.Mock(returncode=0)
        moved = [['marketplace', 'remove', 'market'], ['marketplace', 'add', 'https://company.example/repo']]
        for network, last in (('on', ['add', f'{name}@market']), ('lost on the way', ['marketplace', 'add', str(copy)])):
            calls.clear()
            with self.subTest(network=network), contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch.object(quick_setup, 'reply', reply), mock.patch.object(quick_setup, 'run', run):
                with self.assertRaises(quick_setup.SetupStop) if network != 'on' else contextlib.nullcontext():
                    quick_setup.update_plugin(str(ROOT), None)
                self.assertEqual(calls, [*moved, last])

    def test_an_update_without_an_install_uses_the_named_source(self):
        with mock.patch.object(quick_setup, 'install_plugin', lambda *source: (source, 'installed')):
            self.assertEqual(quick_setup.update_plugin('owner/repo', 'v2.0.0'), ('owner/repo', 'v2.0.0'))

    def test_a_missing_or_broken_codex_is_explained(self):
        with mock.patch.object(quick_setup.shutil, 'which', lambda _name: None), self.assertRaises(quick_setup.SetupStop) as stop:
            quick_setup.update_plugin(str(ROOT), None)
        self.assertEqual(stop.exception.code, 'codex-missing')
        (Path(os.environ['CODEX_HOME']) / 'config.toml').write_text('[broken', encoding='utf-8')
        with self.assertRaisesRegex(quick_setup.SetupStop, 'config.toml'):
            quick_setup.installed_copies(quick_setup.NAME)

    def test_an_existing_workspace_moves_to_the_named_port_and_is_registered(self):
        first = self.run_setup('--port', str(quick_setup.free_port(47520)))
        self.attempt(first)
        old = figma_control.config(self.workspace)
        registry = Path(os.environ['XDG_CONFIG_HOME'])
        [path.unlink() for path in registry.rglob('workspaces.json')]
        port = quick_setup.free_port(old['port'] + 1)
        self.assertEqual(self.attempt(self.run_setup('--port', str(port))), 'open-plugin')
        self.assertEqual(first.setup.server.wait(10), 0)
        self.assertEqual(figma_control.config(self.workspace), {**old, 'port': port})
        self.assertEqual([row['path'] for row in figma_control.setup_status(self.workspace)['registered_workspaces']], [str(self.workspace)])

    def test_a_port_that_cannot_be_used_leaves_the_server_running(self):
        first = self.run_setup('--port', str(quick_setup.free_port(47700)))
        self.attempt(first)
        old = figma_control.config(self.workspace)
        with socket.create_server((local_endpoint.BIND_HOST, 0)) as other:
            busy = other.getsockname()[1]
            for port, code in ((70000, 'failed'), (busy, quick_setup.ACTION['port_available'])):
                with self.subTest(port=port):
                    self.assertEqual(self.attempt(self.run_setup('--port', str(port))), code)
                    detail = json.loads(self.board.snapshot())['problem']['detail']
                    self.assertIn(str(port), detail)
                    self.assertIn(f'The port stays {old["port"]}', detail)
                    self.assertEqual(figma_control.config(self.workspace), old)
                    self.assertIsNone(first.setup.server.poll())
            self.workspace = self.home / 'new'
            self.assertEqual(self.attempt(self.run_setup('--port', str(busy))), quick_setup.ACTION['port_available'])
            self.assertFalse(figma_control.setup_status(self.workspace)['control_enabled'])

    def test_a_workspace_leaves_a_port_that_another_program_answers_on(self):
        class Other(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                if self.server.answer is None:
                    return self.send_error(404)
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(self.server.answer)))
                self.end_headers()
                self.wfile.write(self.server.answer)

            def log_message(self, *_args):
                pass
        first = self.run_setup('--port', str(quick_setup.free_port(47640)))
        self.attempt(first)
        self.stop_server(first)
        port = figma_control.config(self.workspace)['port']
        other = http.server.HTTPServer((local_endpoint.BIND_HOST, port), Other)
        other.answer = None
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        with self.subTest('its own server runs too'), figma_control.server_lock(self.workspace) as free, \
                self.assertRaisesRegex(figma_control.ControlDiagnostic, 'does not answer'):
            self.assertTrue(free)
            figma_control.stop_server(self.workspace)
        for answer in (None, b'{"status": "ok"}'):
            with self.subTest('only the other program runs', answer=answer):
                other.answer = answer
                self.assertEqual(figma_control.stop_server(self.workspace)['state'], 'not-running')
        moved = quick_setup.free_port(port + 1)
        self.assertEqual(self.attempt(self.run_setup('--port', str(moved))), 'open-plugin')
        self.assertEqual(figma_control.config(self.workspace)['port'], moved)

    def test_the_other_workspaces_get_the_version_only_when_asked(self):
        self.attempt(self.run_setup('--port', str(quick_setup.free_port(47550))))
        main, self.workspace = self.workspace, self.home / 'other'
        self.attempt(self.run_setup('--port', str(quick_setup.free_port(47580))))
        other, self.workspace = self.workspace, main
        status, refreshed = quick_setup.Setup.status, []

        def stale(setup):
            value = status(setup)
            return {**value, 'next_action': quick_setup.ACTION['manifest_synced']} if setup.workspace == other and not refreshed else value
        with mock.patch.object(quick_setup.Setup, 'status', stale), \
                mock.patch.object(quick_setup.Setup, 'refresh_workspace', lambda setup, _status: refreshed.append(setup.workspace)):
            self.attempt(self.run_setup())
            self.assertEqual(refreshed, [])
            self.attempt(self.run_setup('--all-workspaces'))
        self.assertEqual(refreshed, [other])

    def test_a_codex_that_is_too_old_is_named(self):
        for version, code in (('0.130.0', 'codex-old'), ('9.0.0', 'install-failed')):
            answer = mock.Mock(returncode=2, stdout='', stderr='unexpected argument')
            note = mock.patch.object(quick_setup.host_versions.subprocess, 'run', lambda *_a, **_o: mock.Mock(stdout=f'codex-cli {version}'.encode()))
            with self.subTest(version=version), mock.patch.object(quick_setup, 'run', lambda _args: answer), note, \
                    mock.patch.object(quick_setup.host_versions.shutil, 'which', lambda _name: '/bin/codex'), self.assertRaises(quick_setup.SetupStop) as stop:
                quick_setup.reply(['codex', 'plugin'], 'Failed.', 'install-failed')
            self.assertEqual(stop.exception.code, code)
            self.assertIn(version, str(stop.exception))

    def test_a_codex_that_does_not_answer_stops_the_setup(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        codex = folder / 'codex'
        codex.write_text('#!/bin/sh\n[ "$1" = --version ] && echo "codex-cli 9.0.0" && exit\nexec sleep 20\n')
        codex.chmod(0o755)
        with mock.patch.dict(os.environ, PATH=f'{folder}{os.pathsep}{os.environ["PATH"]}'), mock.patch.object(quick_setup, 'CODEX_SECONDS', 1, create=True), \
                self.assertRaisesRegex(quick_setup.SetupStop, 'No answer within 1 seconds') as stop:
            quick_setup.reply(['codex', 'plugin'], 'Failed.', 'install-failed')
        self.assertEqual(stop.exception.code, 'install-failed')

    def test_in_wsl_figma_gets_a_windows_path_and_windows_parts_are_refused(self):
        calls = []

        def run(args, **options):
            calls.append([*args, *options.values()])
            return mock.Mock(returncode=0, stdout='\\\\wsl.localhost\\Ubuntu\\srv\\manifest.json\n')
        with mock.patch.object(quick_setup, 'in_wsl', lambda: True), mock.patch.object(quick_setup, 'run', run):
            self.assertEqual(quick_setup.figma_path('/srv/manifest.json'), '\\\\wsl.localhost\\Ubuntu\\srv\\manifest.json')
            self.assertTrue(quick_setup.copy_text('text'))
            self.assertEqual(calls, [['wslpath', '-w', '/srv/manifest.json'], ['clip.exe', 'text']])
            with mock.patch.object(quick_setup.shutil, 'which', lambda _name: '/mnt/c/codex'), self.assertRaisesRegex(quick_setup.SetupStop, 'inside Linux'):
                quick_setup.require_codex()
            setup = self.run_setup()
            setup.setup = quick_setup.Setup(ROOT, sys.executable, quick_setup.parse(['--workspace', '/mnt/c/work']))
            with self.assertRaisesRegex(quick_setup.SetupStop, 'Windows drive'):
                setup.setup.init_workspace({'registered_workspaces': []})
        with mock.patch.object(quick_setup, 'in_wsl', lambda: True), mock.patch.object(quick_setup, 'run', side_effect=FileNotFoundError):
            self.assertEqual(quick_setup.figma_path('/srv/manifest.json'), '/srv/manifest.json')
            self.assertFalse(quick_setup.copy_text('text'))

    def test_native_windows_gets_the_way_that_works(self):
        output = io.StringIO()
        with mock.patch.object(quick_setup.os, 'name', 'nt'), contextlib.redirect_stdout(output):
            self.assertEqual(quick_setup.main(['--no-page']), 1)
        self.assertIn('WSL2', output.getvalue())

    def test_a_port_of_a_registered_workspace_is_not_given_away(self):
        port = quick_setup.free_port(47610)
        self.assertGreater(quick_setup.free_port(port, {port}), port)

    def test_two_enabled_copies_stop_the_setup(self):
        name = quick_setup.NAME
        codex = Path(os.environ['CODEX_HOME'])
        rows = ''
        for market in ('one', 'two'):
            folder = codex / 'plugins/cache' / market / name / '1.0.0'
            folder.mkdir(parents=True)
            (folder / 'plugin.json').write_text('{}', encoding='utf-8')
            rows += f'[plugins."{name}@{market}"]\nenabled = true\n'
        (codex / 'config.toml').write_text(rows, encoding='utf-8')
        with self.assertRaises(quick_setup.SetupStop) as stop:
            quick_setup.install_plugin(str(ROOT), None)
        self.assertEqual(stop.exception.code, 'two-copies')


class EnvironmentTests(unittest.TestCase):
    def test_an_environment_whose_python_is_gone_is_made_again(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {'XDG_DATA_HOME': folder}):
            empty = Path(folder) / 'plugin'
            empty.mkdir()
            (empty / 'requirements-optional.txt').write_text('', encoding='utf-8')
            python = quick_setup.python_environment(empty)
            for link in python.parent.glob('python*'):
                link.unlink()
                link.symlink_to(Path(folder) / 'uninstalled')
            self.assertEqual(quick_setup.python_environment(empty), python)
            self.assertTrue(python.exists())

    def test_a_data_folder_that_cannot_be_written_stops_the_setup_with_its_name(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'file').touch()
            closed = Path(folder) / 'closed'
            closed.mkdir(mode=0o500)
            for data in (Path(folder) / 'file', closed / 'data'):
                with self.subTest(data=data.name), mock.patch.dict(os.environ, {'XDG_DATA_HOME': str(data)}):
                    with self.assertRaisesRegex(quick_setup.SetupStop, f'Could not create the Python environment in {data}') as stop:
                        quick_setup.python_environment(ROOT)
                    self.assertEqual(stop.exception.code, 'packages-failed')

    def test_a_half_made_environment_is_made_again(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {'XDG_DATA_HOME': folder}):
            plugin = Path(folder) / 'plugin'
            plugin.mkdir()
            (plugin / 'requirements-optional.txt').write_text('', encoding='utf-8')
            subprocess.run([sys.executable, '-m', 'venv', '--without-pip', host_versions.environment()], check=True)
            self.assertFalse(host_versions.environment_works())
            quick_setup.python_environment(plugin)
            self.assertTrue(host_versions.environment_works())


class RemovedFolderTests(unittest.TestCase):
    def test_a_server_whose_folder_an_update_removed_still_says_which_part_is_old(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copy2(ROOT / 'plugin.json', root / 'plugin.json')
            with mock.patch.object(panel_artifacts, 'ROOT', root):
                name = panel_artifacts.display_name()
                (root / 'plugin.json').unlink()
                self.assertEqual(panel_artifacts.display_name(), name)
            with mock.patch.object(panel_artifacts, 'ROOT', root / 'other'), self.assertRaises(OSError):
                panel_artifacts.display_name()


class PythonOfTheSetupTests(unittest.TestCase):
    def test_a_python_that_is_too_old_goes_on_in_the_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            python = Path(folder) / 'draftmaru/venv/bin/python'
            python.parent.mkdir(parents=True)
            python.write_text('#!/bin/sh\necho "$*"\n', encoding='utf-8')
            python.chmod(0o700)
            (python.parents[1] / 'pyvenv.cfg').write_text('version = 3.13.3\n', encoding='utf-8')
            tool = ROOT / 'tools/quick_setup.py'
            code = (f'import runpy, sys; sys.path.insert(0, {str(ROOT / "tools")!r}); sys.version_info = (3, 9, 6); '
                    f'sys.argv = [{str(tool)!r}, "--update"]; runpy.run_path(sys.argv[0], run_name="__main__")')
            result = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, env={**os.environ, 'XDG_DATA_HOME': folder})
            self.assertEqual((result.returncode, result.stdout), (0, f'-B {tool} --update\n'), result.stderr)

    def test_the_page_names_a_python_that_the_terminal_finds(self):
        for on_path in (True, False):
            with self.subTest(on_path=on_path), tempfile.TemporaryDirectory() as folder:
                if on_path:
                    (Path(folder) / Path(sys.executable).name).symlink_to(sys.executable)
                with mock.patch.dict(os.environ, {'PATH': folder}), mock.patch.object(quick_setup, 'drive', side_effect=lambda options, board: board._value['facts']['command']) as drive:
                    command = quick_setup.main(['--no-page', '--skip-install'])
                self.assertEqual(drive.call_count, 1)
                self.assertTrue(command.startswith((Path(sys.executable).name if on_path else sys.executable) + ' -B '), command)


class InstallScriptTests(unittest.TestCase):
    def test_it_installs_and_hands_the_other_options_to_the_setup(self):
        self.check('false', [])

    def test_it_refreshes_a_marketplace_that_codex_already_knows(self):
        self.check('true', ['plugin marketplace upgrade market'])

    def test_it_finds_a_python_by_its_other_names_and_through_uv(self):
        old = '#!/bin/sh\nexit 1\n'
        for files in ({'python3': old, 'python3.15': None}, {'python3': old, 'python3.15': old, 'uv': '#!/bin/sh\n[ "$3" = --no-python-downloads ] && echo "$HOME/hidden"\n', 'hidden': None}):
            with self.subTest(names=list(files)):
                result = self.install(files)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('setup []', result.stdout)
        result = self.install({'python3': old})
        self.assertEqual((result.returncode, result.stdout), (1, ''))
        self.assertIn('uv python install 3.13', result.stderr)

    def test_it_says_which_codex_failed_and_uses_an_install_that_is_there(self):
        failing = '#!/bin/sh\ncase "$1" in --version) echo codex-cli 0.130.0 ;; *) exit 2 ;; esac\n'
        result = self.install({'python3': None, 'codex': failing})
        self.assertEqual(result.returncode, 1)
        self.assertRegex(result.stderr, r'codex-cli 0\.130\.0 at .*/codex\. Draftmaru needs ' + re.escape('.'.join(map(str, host_versions.CODEX['plugins']))))
        result = self.install({'python3': None, 'codex': failing, '.codex/plugins/cache/market/draftmaru/1.0.0/tools/quick_setup.py': 'import sys; print("installed", sys.argv[1:])'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("installed ['--update']", result.stdout)

        result = self.install({'python3': None, 'codex': failing}, '--ref', 'v0.0.1')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Check that jonsoku-dev/draftmaru has the tag v0.0.1.', result.stderr)

    def test_an_earlier_install_that_codex_keeps_is_named_with_the_way_to_remove_it(self):
        result = self.install({'python3': None, 'codex': '#!/bin/sh\nexit 2\n', '.codex/plugins/cache/market/draftmaru/2.5.0/plugin.json': '{}'})
        self.assertEqual(result.returncode, 1)
        self.assertIn('Draftmaru 2.5.0 is already installed', result.stderr)
        self.assertIn('codex plugin remove draftmaru@market\n  codex plugin marketplace remove market\n', result.stderr)
        self.assertNotIn('codex update', result.stderr)

    def test_it_finishes_an_update_that_stopped_before_the_plugin_was_installed(self):
        """Codex then has the marketplace at the new tag, refuses to add it again, and has no plugin."""
        cache = '"$HOME/.codex/plugins/cache/draftmaru-local/draftmaru'
        codex = ('#!/bin/sh\n[ "$*" = "plugin add draftmaru@draftmaru-local --json" ] || exit 1\n'
                 f'/bin/mkdir -p {cache}" && /bin/mv "$HOME/release" {cache}/1.1.0"\n')
        files = {'python3': None, 'codex': codex, 'release/tools/quick_setup.py': 'import sys; print("installed", sys.argv[1:])'}
        result = self.install(files)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("installed ['--update']", result.stdout)
        # Another version was asked for, so the marketplace has to go first.
        result = self.install(files, '--ref', 'v1.0.0')
        self.assertEqual((result.returncode, result.stdout), (1, ''))
        self.assertIn('codex plugin marketplace remove draftmaru-local', result.stderr)

    def test_a_version_without_the_setup_command_is_explained(self):
        result = self.install({'python3': None, 'installed/tools/quick_setup.py': ''}, remove='installed/tools/quick_setup.py')
        self.assertEqual(result.returncode, 1)
        self.assertIn('has no setup command', result.stderr)

    def test_windows_shells_get_the_way_that_works(self):
        result = self.install({'python3': None, 'uname': '#!/bin/sh\necho MINGW64_NT-10.0\n'})
        self.assertEqual(result.returncode, 1)
        self.assertIn('WSL2', result.stderr)

    def install(self, files, *arguments, remove=None):
        """Run the script with these commands first on PATH. None stands for this Python."""
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            files = {'codex': f'#!/bin/sh\ncase "$2" in marketplace) echo \'{{"marketplaceName": "market", "alreadyAdded": false}}\' ;; *) echo \'{{"installedPath": "{home}/installed"}}\' ;; esac\n',
                     'installed/tools/quick_setup.py': 'import sys; print("setup", sys.argv[1:])', **files}
            for name, text in files.items():
                path = home / name
                path.parent.mkdir(parents=True, exist_ok=True)
                if text is None:
                    path.symlink_to(sys.executable)
                else:
                    path.write_text(text, encoding='utf-8')
                    path.chmod(0o700)
            if remove:
                (home / remove).unlink()
            # Only these folders, because /usr/bin has a python3 on some computers.
            for name in ('sh', 'uname', 'env', 'codex'):
                if not (home / name).exists():
                    (home / name).symlink_to(shutil.which(name, path='/bin:/usr/bin'))
            return subprocess.run(['/bin/sh', str(ROOT / 'install.sh'), *arguments], capture_output=True, text=True, env={'PATH': folder, 'HOME': folder})

    def check(self, already_added, refresh):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            installed = home / 'installed'
            (installed / 'tools').mkdir(parents=True)
            (installed / 'tools/quick_setup.py').write_text('import sys; print("setup", sys.argv[1:])', encoding='utf-8')
            codex = home / 'codex'
            codex.write_text('#!/bin/sh\necho "$*" >> "$CALLS"\ncase "$2" in\n'
                             f' marketplace) echo \'{{"marketplaceName": "market", "alreadyAdded": {already_added}}}\' ;;\n'
                             f' *) echo \'{{"installedPath": "{installed}"}}\' ;;\nesac\n', encoding='utf-8')
            codex.chmod(0o700)
            python = home / 'python3'
            python.symlink_to(sys.executable)
            calls = home / 'calls'
            result = subprocess.run(['/bin/sh', str(ROOT / 'install.sh'), '--ref', 'v1.0.0', '--no-page'], capture_output=True, text=True,
                                    env={'PATH': f'{home}:/usr/bin:/bin', 'CALLS': str(calls), 'DRAFTMARU_SOURCE': 'owner/repo', 'HOME': folder})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("setup ['--no-page']", result.stdout)
            self.assertEqual(calls.read_text(encoding='utf-8').splitlines(),
                             ['plugin marketplace add owner/repo --ref v1.0.0 --json', *refresh, 'plugin add draftmaru@market --json'])


if __name__ == '__main__':
    unittest.main()
