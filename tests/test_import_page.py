"""One command puts a web page into Figma: what it asks for, what it sends and what it leaves behind.

The browser part is a small stand-in here; e2e_import_page.py runs the real one. The control server and the published
plugin are the real ones, and the plugin draws in the fake Figma.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]

import figma_control as control
import figma_workspace as workspace
import import_page
from test_design_ops_control import free_port, make_workspace

FILE = 'fixturefile'
READY = {'status': 'ready'}
CAPTURE = {
    'screen': {'id': 'WEB-example-com', 'type': 'screen', 'title': 'Shop', 'status': 'observed', 'layout': {'width': 1440, 'height': 900, 'background': '#ffffff'}, 'elements': [
        {'id': 'e1', 'kind': 'text', 'path': [], 'box': {'x': 20, 'y': 20, 'width': 200, 'height': 30}, 'paint': {},
         'text': {'characters': 'Summer sale', 'color': '#111111', 'fontSize': 20, 'fontWeight': 400, 'fontFamily': 'Inter', 'lineHeight': 24}}]},
    'images': [{'id': f'i{index}', 'path': [], 'box': {'x': 0, 'y': 100 * index, 'width': size, 'height': size}, 'paint': {}, 'position': 1, 'requestTarget': f'/{index}.gif'}
               for index, size in enumerate((40, 300))],
    'origin': 'https://example.com', 'pathname': '/', 'extent': 'document', 'viewport': {'width': 1440, 'height': 900},
    'limitations': ['CSS blend mode'], 'observedAt': '2026-01-01T00:00:00Z'}
IMAGES = {'assets': [{'origin': 'https://example.com', 'requestTarget': '/0.gif', 'status': 'unavailable', 'reason': 'too small'},
                     {'origin': 'https://example.com', 'requestTarget': '/1.gif', 'status': 'unavailable', 'reason': 'the browser did not load it'}]}
FOUND = {'title': 'Shop', 'address': 'https://example.com/', 'cookies': True}


def run_page(*args):
    """Returns ``(exit code, printed object)``."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = import_page.main([str(arg) for arg in args])
    return code, json.loads(out.getvalue())


class FigmaCase(unittest.TestCase):
    """A workspace with a running server and an open plugin."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='dm-import-page-')
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.enter(mock.patch.dict(os.environ, {'XDG_CONFIG_HOME': str(self.base / 'config')}))
        self.require = self.enter(mock.patch.object(control.plugin_startup, 'require_current', return_value=READY))
        self.root = make_workspace(self.base, free_port())
        server = subprocess.Popen([sys.executable, '-B', str(ROOT / 'tools/figma_control.py'), 'serve', '--workspace', str(self.root)],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.stop(server)
        self.assertTrue(json.loads(server.stdout.readline())['serving'])
        self.out = self.base / 'out'

    def enter(self, patch):
        self.addCleanup(patch.stop)
        return patch.start()

    def stop(self, process):
        for stream in filter(None, (process.stdin, process.stdout)):
            self.addCleanup(stream.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)

    def open_figma(self):
        self.figma = subprocess.Popen(['node', str(ROOT / 'tests/helpers/workspace_plugin.cjs'), str(self.root / 'manifest.json'), FILE],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.stop(self.figma)
        self.figma.stdout.readline()
        self.wait_for_window()

    def tell(self, line):
        self.figma.stdin.write(line + '\n')
        self.figma.stdin.flush()
        reply = json.loads(self.figma.stdout.readline())
        if line == 'reopen':
            self.wait_for_window()
        return reply

    def wait_for_window(self):
        for _ in range(200):
            rows = control.relay_request(self.root, 'sessions').get('sessions', [])
            if any(row['native_status'] == 'current-self-reported' for row in rows):
                return
            import time
            time.sleep(.05)
        self.fail('the plugin did not connect')

    def page(self, url='https://example.com', *args):
        return run_page(url, '--workspace', self.root, '--out', self.out, *args)

    def frames(self):
        return [row for row in self.tell('layers') if row['type'] == 'FRAME']


class ImportTests(FigmaCase):
    def setUp(self):
        super().setUp()
        self.reads = self.base / 'reads'
        browser = self.base / 'bin/node'
        browser.parent.mkdir()
        browser.write_text(f'''#!{sys.executable}
import json, pathlib, sys
out = pathlib.Path(sys.argv[sys.argv.index('--out') + 1])
(out / 'assets').mkdir()
(out / 'capture.json').write_text({json.dumps(json.dumps(CAPTURE))})
(out / 'images.json').write_text({json.dumps(json.dumps(IMAGES))})
with open({str(self.reads)!r}, 'a') as log: log.write('read ')
print({json.dumps(json.dumps(FOUND))}, flush=True)
assert [gap['id'] for gap in json.loads(sys.stdin.readline())] == ['i1', 'i0'], 'the missing pictures, the largest first'
print('[]')
''', encoding='utf-8')
        browser.chmod(0o755)
        self.browser = browser

    def page(self, *args, **more):
        with mock.patch.object(import_page.shutil, 'which', return_value=str(self.browser)):
            return super().page(*args, **more)

    def count_reads(self):
        return self.reads.read_text().split().count('read')

    def test_a_page_arrives_and_a_second_import_makes_a_second_frame_with_the_same_one_task(self):
        code, waits = self.page()
        self.assertEqual((code, waits['status']), (2, 'action-required'))
        self.assertIn('Start Draftmaru', waits['next_step'])
        self.assertEqual(workspace.current(self.root)['tasks'], [], 'nothing is prepared before a file is open')
        self.open_figma()
        for number in (1, 2):
            code, waits = self.page()
            self.assertEqual((code, waits['status']), (2, 'action-required'))
            self.assertRegex(waits['next_step'], r'close the Draftmaru window .* Plugins > Development > Draftmaru\. Then run next_command')
            self.assertEqual(self.page()[1]['status'], 'action-required', 'the window must be opened again first')
            self.tell('reopen')
            code, done = self.page()
            self.assertEqual((code, done['status']), (0, 'imported'), done)
            self.assertEqual(Path(done['png']).read_bytes()[:4], b'\x89PNG')
            frames = self.frames()
            self.assertEqual(len(frames), number)
            self.assertIn('Summer sale', frames[-1]['texts'])
            self.assertEqual(done['frame']['id'], frames[-1]['id'])
            self.assertEqual(self.count_reads(), number, 'one read of the page is enough for one import')
            self.assertEqual([task['key'] for task in workspace.current(self.root)['tasks']], ['import-page'])
            for folder in ('.tasks', '.import-page'):
                self.assertEqual(len(list((self.root / folder).iterdir())), 1, folder)
        self.assertGreaterEqual(frames[1]['x'], frames[0]['x'] + frames[0]['width'], 'the new frame stands beside the first one')
        self.assertRegex(done['not_imported'][0], r'^1 place left empty: the browser did not load it \(300 x 300 px, 100 px from the top')
        self.assertIn('too small', done['not_imported'][1])
        self.assertIn('CSS blend mode', done['not_imported'][2])
        self.assertIn('cookie banner', done['notes'][0])
        # Other work in the workspace goes on when the user deletes the results.
        import shutil
        shutil.rmtree(self.out)
        workspace.prepare(self.root, 'other', 'Other', 'discover', ['--file-key', FILE, '--page-id', '1:2'], infer_thread=False)

    def test_an_answer_that_got_lost_does_not_make_the_frame_twice(self):
        self.open_figma()
        self.page()
        self.tell('reopen')
        self.tell('lose')
        with mock.patch.object(import_page, 'APPLY_SECONDS', 4):
            code, lost = self.page()
        self.assertEqual((code, lost['status']), (2, 'uncertain'), lost)
        self.assertEqual(len(self.frames()), 1)
        self.tell('reopen')
        code, done = self.page()
        self.assertEqual((code, done['status']), (0, 'imported'), done)
        self.assertEqual([row['id'] for row in self.frames()], [done['frame']['id']])
        self.assertEqual(self.count_reads(), 1)

    def test_the_startup_check_stops_the_import_before_the_workspace_changes(self):
        self.open_figma()
        before = workspace.current(self.root)
        self.require.return_value = {'status': 'blocked'}
        code, refused = self.page()
        self.assertEqual((code, refused['status']), (2, 'failed'))
        self.assertIn('startup blocked', refused['message'])
        self.assertEqual(workspace.current(self.root), before)
        self.assertEqual(self.frames(), [])

    def test_a_dry_run_needs_no_workspace_and_the_next_run_uses_its_page(self):
        with mock.patch.object(import_page.shutil, 'which', return_value=str(self.browser)):
            code, read = run_page('https://example.com', '--out', self.out, '--dry-run')
            self.assertEqual((code, read['status']), (0, 'captured'))
            code, waits = run_page('https://example.com', '--out', self.out, '--workspace', self.base / 'none')
        self.assertEqual((code, waits['status']), (2, 'action-required'))
        self.assertEqual(self.count_reads(), 1)
        self.page('https://example.com', '--viewport')
        self.assertEqual(self.count_reads(), 2, 'another extent is another page')

    def test_damaged_files_of_an_earlier_run_are_read_again(self):
        self.page()
        for name in ('import.json', 'graph.json'):
            for content in ('{', '[]') if name == 'import.json' else ('{',):
                (self.out / 'page' / name).write_text(content)
                before = self.count_reads()
                code, result = self.page()
                self.assertEqual((code, result['title'], self.count_reads()), (2, 'Shop', before + 1), name)

    def test_a_sandbox_that_hides_the_server_is_named_and_the_read_page_stays(self):
        blocked = {'return_value': {**control.setup_status(self.root), 'server_running': False}}
        for name, patch in (('codex', mock.patch.dict(os.environ, {'CODEX_SANDBOX_NETWORK_DISABLED': '1'})),
                            ('other', mock.patch.object(import_page.local_endpoint, 'connect', side_effect=PermissionError(1, 'not permitted')))):
            with self.subTest(name), mock.patch.object(control, 'setup_status', **blocked), patch:
                code, result = self.page()
                self.assertEqual((code, result['status']), (2, 'action-required'))
                self.assertIn('sandbox', result['message'])
                self.assertIn('outside of it', result['next_step'])
        with mock.patch.dict(os.environ), mock.patch.object(control, 'setup_status', **blocked):
            os.environ.pop('CODEX_SANDBOX_NETWORK_DISABLED', None)
            self.assertIn('not ready', self.page()[1]['message'], 'a server that answers is not behind a sandbox')
            with mock.patch.object(import_page.local_endpoint, 'connect', side_effect=ConnectionRefusedError()):
                self.assertIn('not ready', self.page()[1]['message'], 'a server that is off is not a sandbox')
        self.assertEqual(self.count_reads(), 1)

    def test_a_browser_that_a_sandbox_stops_gets_a_next_step(self):
        self.browser.write_text(f'#!{sys.executable}\nprint({json.dumps(json.dumps({"error": "The browser could not start (gone).", "no_browser": True}))})\n')
        code, result = self.page('https://example.com', '--dry-run')
        self.assertEqual((code, result['status']), (1, 'failed'))
        self.assertIn('outside of it', result['next_step'])
        self.assertTrue(result['next_command'].endswith('--dry-run'))

    def test_a_command_that_cannot_work_is_refused_before_the_page_is_read(self):
        link = self.base / 'link'
        link.symlink_to(self.base)
        (self.base / 'file').write_text('keep')
        for args, status, message in ((('https://example.com', '--width', '100'), 'invalid', '--width must be between'),
                                      (('https://example.com', '--out', link / 'out'), 'invalid', 'below a symlink'),
                                      (('https://example.com', '--out', self.base / 'file'), 'failed', 'file')):
            with self.subTest(args):
                code, refused = self.page(*args)
                self.assertEqual((code, refused['status']), (1, status))
                self.assertIn(message, refused['message'])
        with mock.patch.object(import_page.shutil, 'which', return_value=None):
            code, refused = super().page()
        self.assertEqual((code, refused['status']), (1, 'invalid'))
        self.assertIn('Node.js is not installed', refused['message'])
        self.assertFalse(self.reads.exists())

    def test_a_page_whose_layers_cannot_be_made_leaves_no_files(self):
        self.browser.write_text(self.browser.read_text().replace('Summer sale', '').replace('"kind": "text"', '"kind": "poem"').replace('\\"kind\\": \\"text\\"', '\\"kind\\": \\"poem\\"'))
        code, result = self.page()
        self.assertEqual((code, result['status']), (1, 'failed'))
        self.assertIn('its layers cannot be made in Figma', result['message'])
        self.assertEqual(list(self.out.iterdir()), [])

    def test_a_picture_that_cannot_take_its_place_leaves_the_gap(self):
        turned = json.loads(json.dumps(CAPTURE))
        turned['images'][1]['turn'] = {'matrix': [0, 1, -1, 0], 'pivot': {'x': 150, 'y': 250}}
        code = self.browser.read_text().replace(json.dumps(json.dumps(CAPTURE)), json.dumps(json.dumps(turned)))
        self.browser.write_text(code.replace("print('[]')", "(out / 'i1.png').write_bytes(b'x' * 40)\nprint('[\"i1\"]')"))
        read = self.page('https://example.com', '--dry-run')[1]
        self.assertEqual((read['status'], read['shown_as_pictures']), ('captured', []))
        self.assertRegex(read['not_imported'][0], '^1 place left empty')

    def test_a_browser_that_ends_before_the_pictures_costs_only_them(self):
        self.browser.write_text(self.browser.read_text().replace("print('[]')", "sys.exit('gone')"))
        code, read = self.page('https://example.com', '--dry-run')
        self.assertEqual((code, read['status'], read['shown_as_pictures']), (0, 'captured', []))
        self.assertRegex(read['not_imported'][0], '^1 place left empty')
        self.browser.write_text(f"#!{sys.executable}\nimport sys; sys.exit('no memory')")
        code, failed = self.page('https://example.com', '--dry-run')
        self.assertEqual((code, failed['message']), (1, 'The browser part stopped: no memory'))

    def test_a_browser_that_does_not_stop_is_ended(self):
        number = self.base / 'number'
        self.browser.write_text(f"#!{sys.executable}\nimport os, pathlib, signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                                f"pathlib.Path({str(number)!r}).write_text(str(os.getpid())); print('{{\"error\": \"stuck\"}}', flush=True); time.sleep(60)")
        with mock.patch.object(import_page, 'STOP_SECONDS', .2):
            code, failed = self.page('https://example.com', '--dry-run')
        self.assertEqual((code, failed['message']), (1, 'stuck'))
        with self.assertRaises(ProcessLookupError):
            os.kill(int(number.read_text()), 0)

    def test_a_task_of_the_user_with_the_same_name_is_left_alone(self):
        self.open_figma()
        workspace.prepare(self.root, 'import-page', 'Mine', 'discover', ['--file-key', FILE, '--page-id', '1:2'], infer_thread=False)
        before = workspace.current(self.root)['tasks']
        code, refused = self.page()
        self.assertEqual((code, refused['status']), (2, 'invalid'))
        self.assertIn('another task with the name import-page', refused['message'])
        self.assertEqual(workspace.current(self.root)['tasks'], before)

    def test_a_task_that_cannot_be_prepared_leaves_nothing_in_the_workspace(self):
        self.open_figma()
        with mock.patch.object(control.workspace, 'prepare', side_effect=ValueError('no room')):
            code, failed = self.page()
        self.assertEqual((code, failed['status'], failed['message']), (2, 'failed', 'no room'))
        self.assertEqual(list((self.root / '.import-page').iterdir()), [])
        self.assertEqual(self.page()[1]['message'], 'The page is ready for Figma.')

    def test_a_frame_without_its_picture_is_imported_and_the_picture_gets_its_own_command(self):
        self.open_figma()
        for answer in ({'side_effect': ValueError('the picture is too large')}, {'return_value': {'result': {}}}):
            with self.subTest(answer):
                self.page()
                self.tell('reopen')
                with mock.patch.object(control, 'run_dynamic_plan', **answer):
                    code, done = self.page()
                self.assertEqual((code, done['status'], done['png']), (0, 'imported', None))
                self.assertEqual(done.get('png_problem'), 'the picture is too large' if 'side_effect' in answer else None)
                self.assertRegex(done['next_step'], f"only its picture is missing: .*design_ops.py look .*--render {done['frame']['id']}")

    def test_a_folder_with_other_files_is_left_alone(self):
        (self.out / 'page').mkdir(parents=True)
        (self.out / 'page/mine.txt').write_text('keep')
        code, refused = self.page()
        self.assertEqual((code, refused['status']), (1, 'invalid'))
        self.assertEqual((self.out / 'page/mine.txt').read_text(), 'keep')


class ChoiceTests(unittest.TestCase):
    def choose(self, rows, state=None, **options):
        rows = [{'file_key': file, 'file_name': file, 'page_id': page, 'page_name': page, 'native_status': 'unverified', 'last_poll_age_seconds': age}
                for file, page, age in rows]
        fake = SimpleNamespace(relay_request=lambda root, action: {'sessions': rows})
        return import_page.choose_target(fake, None, SimpleNamespace(**{'file_key': None, 'page_id': None, **options}), state or {})[:2]

    def refused(self, *args, **options):
        with self.assertRaises(import_page.Stop) as stop:
            self.choose(*args, **options)
        self.assertEqual(stop.exception.result['status'], 'action-required')
        return stop.exception.result

    def test_the_one_open_file_is_the_target_and_several_are_a_question(self):
        self.assertEqual(self.choose([('a', '1:1', 1)]), ('a', '1:1'))
        self.assertEqual(self.choose([('a', '1:1', 9), ('a', '1:1', 1)]), ('a', '1:1'), 'a window that was closed and opened again')
        two = [('a', '1:1', 1), ('b', '2:1', 1)]
        self.assertIn('--file-key', self.refused(two)['next_step'])
        self.assertEqual(len(self.refused(two)['open_files']), 2)
        self.assertEqual(self.choose(two, file_key='b'), ('b', '2:1'))
        self.assertEqual(self.choose(two, {'target': {'file_key': 'b', 'page_id': '2:7'}}), ('b', '2:7'), 'the page that was prepared')
        self.assertIn('--page-id', self.refused([('a', '1:1', 1), ('a', '1:2', 1)])['next_step'])
        self.assertIn('Open that file', self.refused(two, file_key='c')['next_step'])
        self.assertIn('Start Draftmaru', self.refused([])['next_step'])

    def test_an_address_is_a_site_or_a_local_file(self):
        self.assertEqual(import_page.page_address('http://localhost:3000/a'), 'http://localhost:3000/a')
        self.assertTrue(import_page.page_address(str(ROOT / 'README.md')).startswith('file:///'))
        for value, hint in (('example.com/shop', 'https://example.com/shop'), ('example.com:8443', 'https://example.com:8443'), ('localhost:3000', r'mean http://localhost:3000\?'), ('localhost/app', 'mean http://localhost/app'),
                            ('127.0.0.1:8080/a.html', 'mean http://127.0.0.1:8080/a.html'), ('[::1]:3000', r'mean http://\[::1\]:3000'), ('web:3000', 'mean http://web:3000'), ('shop.test/a', 'mean http://shop.test/a'), ('no file', 'not a local file'), ('https://me:secret@example.com', 'no user name'),
                            ('javascript:alert(1)', 'not an http'), ('http://[::1', 'not an http'), ('~no-such-user/a.html', 'not a local file'), ('data:' + 'x' * 5000, 'not an http')):
            with self.subTest(value[:40]), self.assertRaisesRegex(import_page.Stop, hint):
                import_page.page_address(value)

    def test_the_address_of_a_local_file_names_the_same_file_when_it_comes_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve() / '화면 시안' / '100% a#1.html'
            path.parent.mkdir()
            path.write_text('x')
            address = import_page.page_address(str(path))
            self.assertEqual(import_page.page_address(address), address)
            self.assertEqual(import_page.page_address(address + '?a=1#/cart'), address + '?a=1#/cart', 'the state of the page stays')

    def test_the_largest_missing_part_comes_first_in_plain_words(self):
        box = {'x': 0, 'y': 0, 'width': 300, 'height': 200}
        screen = {'type': 'screen', 'layout': {'width': 1000, 'height': 2000}, 'elements': [{'kind': 'annotation', 'path': [], 'label': 'embedded page', 'box': box}, {'kind': 'text', 'path': [], 'box': {**box, 'y': 900}}],
                  'coverage': {'reasons': ['more than 5000 layers: the page below 2000 px is left out'], 'requestedExtent': 'document', 'documentHeight': 57000, 'omissions': [{'reason': f'larger than Figma allows: {size}x9 px at 0, 0; the limit is 32768 px'} for size in (40000, 50000)]}}
        graph = {'nodes': [screen, {'type': 'reference', 'limitations': ['CSS blend mode', 'el-38 cut outside the screen: larger than Figma allows: 1440x57021 px']}]}
        lines = import_page.not_imported(graph)
        self.assertRegex(lines[0], '^the bottom 55000 of 57000 px, because the page has more layers')
        self.assertRegex(lines[1], '^1 place left empty: embedded page')
        self.assertEqual(lines[2:], ['2 small parts left out: larger than Figma allows', 'missing or drawn in another way: CSS blend mode'])
        screen['coverage']['documentHeight'] = 2040
        self.assertRegex(import_page.not_imported(graph)[0], 'embedded page', 'the larger area')
        hidden = [{'kind': 'down', 'missing': 1980, 'box': {**box, 'width': 360}}, {'kind': 'down', 'missing': 20, 'box': box}, {'kind': 'across', 'missing': 500, 'box': {**box, 'height': 10}},
                  {'kind': 'invisible', 'box': box}, {'kind': 'invisible', 'box': box}]
        lines = import_page.not_imported(graph, unshown=hidden)
        self.assertEqual([lines[0], lines[1], lines[4]], ['the hidden 1980 px of a scrolling area (360 px wide, 0 px from the top), and the hidden part of 1 more',
                         '2 places left out: text that the page keeps invisible (largest 300 x 200 px, 0 px from the top)', 'the hidden 500 px of a row that scrolls sideways (10 px high, 0 px from the top)'])

    def test_a_large_part_without_content_is_named(self):
        text = lambda y: {'kind': 'text', 'path': [], 'box': {'x': 0, 'y': y, 'width': 100, 'height': 20}}
        screen = {'type': 'screen', 'layout': {'width': 1000, 'height': 9000}, 'elements': [{'kind': 'frame', 'path': [], 'box': {'x': 0, 'y': 0, 'width': 1000, 'height': 9000}}, text(10), text(1200), text(4000)]}
        lines = import_page.not_imported({'nodes': [screen, {'type': 'reference', 'limitations': []}]})
        self.assertEqual([line[:49].split('. ')[0] for line in lines], ['the page shows nothing from 4020 to 9000 px', 'the page shows nothing from 1220 to 4000 px'])

    def test_a_gap_is_as_large_as_the_part_that_shows(self):
        sheet = {'x': -40, 'y': 60, 'width': 300, 'height': 300}
        icon = {'id': 'a', 'kind': 'frame', 'path': [], 'clipsContent': True, 'box': {'x': 0, 'y': 100, 'width': 10, 'height': 18}}
        screen = {'type': 'screen', 'layout': {'width': 1000, 'height': 2000}, 'elements': [
            icon, {'id': 'b', 'kind': 'annotation', 'path': ['a'], 'label': 'sheet', 'box': sheet}, {'id': 'c', 'kind': 'annotation', 'path': [], 'label': 'page', 'box': {**sheet, 'y': 1900}},
            {'id': 'd', 'kind': 'annotation', 'path': ['a'], 'label': 'out of sight', 'box': {**sheet, 'y': 500}}]}
        self.assertEqual({gap['id']: list(gap['box'].values()) for gap in import_page.gaps_of({'nodes': [screen]})}, {'b': [0, 100, 10, 18], 'c': [0, 1900, 260, 100]})


if __name__ == '__main__':
    unittest.main()
