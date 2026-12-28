"""Preview: Figma auto layout in HTML, a snapshot measured in the browser, and a clear answer without one."""
import contextlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_ops_compile
import design_patterns as patterns
import design_preview as preview
import design_preview_model as design_model

INK, PAPER = '#111111', '#ffffff'
CARD = {'ops': [
    {'op': 'collection-create', 'as': 'c', 'name': 'Color', 'modes': ['Light', 'Dark']},
    {'op': 'variable-create', 'as': 'paper', 'collection': 'c', 'name': 'paper', 'type': 'COLOR', 'values': {'Light': PAPER, 'Dark': INK}},
    {'type': 'COMPONENT', 'as': 'chip', 'name': 'Chip', 'layout': 'row', 'padding': 8, 'children': [{'type': 'RECTANGLE', 'size': [10, 10], 'fill': INK}]},
    {'type': 'FRAME', 'as': 'card', 'name': 'Card', 'layout': 'row', 'gap': 12, 'padding': 20, 'w': 400, 'h': 100, 'align': 'center', 'fill': {'$var': 'paper'}, 'children': [
        {'type': 'RECTANGLE', 'name': 'Left', 'size': [50, 40], 'fill': INK},
        {'type': 'FRAME', 'name': 'Middle', 'w': 'fill', 'h': 'fill', 'fill': INK},
        {'type': 'INSTANCE', 'name': 'Right', 'component': 'chip'}]}]}


class PreviewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_main(self, document, *flags):
        file = self.folder / 'document.json'
        file.write_text(json.dumps(document), encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as errors:
            code = preview.main([str(file), '--out', str(self.folder / 'out'), *flags])
        return code, out.getvalue(), errors.getvalue()

    def test_without_a_browser_it_writes_html_and_says_so(self):
        with mock.patch.object(preview, 'find_chrome', return_value=None):
            code, out, _ = self.run_main(CARD, '--lint')
        result = json.loads(out)
        self.assertEqual((code, result['images']), (0, []))
        self.assertIn('CHROME_BIN', result['notes'][0])
        self.assertIn('approximate preview', Path(result['html']).read_text(encoding='utf-8').lower())

    def fake_chrome(self, *lines, play=subprocess.Popen):
        """Play one shell line per start. The starts are counted here, so a slow computer cannot change their order."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        starts = []

        def start(command, **options):
            starts.append(command)
            return play(['/bin/sh', '-c', lines[len(starts) - 1], str(folder / 'chrome')], **options)

        self.enterContext(mock.patch.object(preview.subprocess, 'Popen', start))
        return starts, folder

    def test_a_browser_that_hangs_is_started_again_with_a_new_profile(self):
        starts, _ = self.fake_chrome('exec sleep 60', 'echo watchdog >&2; exit 5', 'echo "<html>half"', 'echo "<html></html>"')
        with mock.patch.object(preview, 'CHROME_SECONDS', 4):
            self.assertEqual(preview._chrome('chrome', 'about:blank', '--dump-dom'), '<html></html>\n')
        self.assertEqual(len({part for command in starts for part in command if part.startswith('--user-data-dir=')}), 4)

    def test_a_browser_that_never_delivers_is_an_error_with_its_reason(self):
        for line, seconds, reason in (('exec sleep 60', .1, 'gave no answer in 0.1 seconds'), ('echo watchdog >&2; exit 5', 60, 'stopped with code 5: watchdog')):
            with self.subTest(reason), mock.patch.object(preview, 'CHROME_SECONDS', seconds):
                self.fake_chrome(*[line] * 4)
                with self.assertRaisesRegex(OSError, reason):
                    preview._chrome('chrome', 'about:blank', '--dump-dom')

    def test_a_browser_that_delivers_and_then_hangs_is_not_waited_for(self):
        started = time.monotonic()
        self.fake_chrome('echo "<html></html>"; exec sleep 60')
        self.assertEqual(preview._chrome('chrome', 'about:blank', '--dump-dom'), '<html></html>\n')
        _, folder = self.fake_chrome('printf "IEND\\256B\\140\\202" > "$(dirname "$0")/shot.png"; exec sleep 60')
        shot = folder / 'shot.png'
        shot.write_bytes(b'old picture IEND\xaeB`\x82')
        preview._chrome('chrome', 'about:blank', image=shot)
        self.assertEqual(shot.read_bytes(), b'IEND\xaeB`\x82')
        self.assertLess(time.monotonic() - started, 20)

    @unittest.skipUnless(preview.find_chrome(), 'needs Chrome')
    def test_measures_auto_layout_as_figma_does(self):
        code, out, errors = self.run_main(CARD, '--node', 'card', '--lint')
        self.assertEqual(code, 0, errors)
        result = json.loads(out)
        rows = {row['name']: row for row in json.loads(Path(result['snapshot']).read_text(encoding='utf-8'))['nodes']}
        box = lambda name: tuple(round(rows[name][key]) for key in ('x', 'y', 'w', 'h'))
        self.assertEqual(box('Card')[2:], (400, 100))
        self.assertEqual(box('Left'), (20, 30, 50, 40))
        # 400 - 2 * 20 padding - 2 * 12 gap - 50 - 26 for the instance
        self.assertEqual(box('Middle'), (82, 20, 260, 60))
        self.assertEqual(box('Right'), (354, 37, 26, 26))
        image = result['images'][0]
        self.assertEqual((image['width'], image['height']), (400, 100))
        self.assertTrue(Path(image['path']).read_bytes().startswith(b'\x89PNG'))
        self.assertIn('lint', result)

    @unittest.skipUnless(preview.find_chrome(), 'needs Chrome')
    def test_constraints_hold_in_a_frame_that_fills_a_padded_stack(self):
        pinned = {'type': 'FRAME', 'name': 'Picture', 'w': 'fill', 'h': 100, 'fill': INK, 'children': [
            {'type': 'RECTANGLE', 'name': 'Corner', 'x': 310, 'y': 10, 'size': [40, 40], 'fill': PAPER, 'constraints': {'horizontal': 'MAX', 'vertical': 'MIN'}}]}
        code, out, errors = self.run_main({'ops': [
            {'op': 'collection-create', 'as': 'c', 'name': 'Space', 'modes': ['One']},
            {'op': 'variable-create', 'as': 'pad', 'collection': 'c', 'name': 'pad', 'type': 'FLOAT', 'values': {'One': 20}},
            {'type': 'COMPONENT', 'as': 'card', 'name': 'Card', 'layout': 'column', 'w': 400, 'padding': {'$var': 'pad'}, 'fill': PAPER, 'children': [pinned]},
            {'type': 'INSTANCE', 'as': 'small', 'name': 'Small', 'component': 'card', 'w': 300}]}, '--node', 'small')
        self.assertEqual(code, 0, out + errors)
        rows = {row['name']: row for row in json.loads(Path(json.loads(out)['snapshot']).read_text(encoding='utf-8'))['nodes']}
        # 10 from the right edge in the component (400 - 2 * 20 - 40 - 310), so 10 from it in the instance.
        self.assertEqual((round(rows['Picture']['w']), round(rows['Corner']['x']), round(rows['Corner']['w'])), (260, 210, 40))

    @unittest.skipUnless(preview.find_chrome(), 'needs Chrome')
    def test_a_small_layer_is_taken_in_a_window_that_chrome_does_not_hang_in(self):
        with mock.patch.object(preview, '_chrome', side_effect=preview._chrome) as starts:
            result, out, errors = self.run_main({'ops': [{'type': 'RECTANGLE', 'name': 'Dot', 'size': [9, 7], 'fill': INK}]}, '--scale', '2')
        self.assertEqual(result, 0, out + errors)
        self.assertIn('--window-size=400,400', starts.call_args.args)
        image = json.loads(out)['images'][0]
        data = Path(image['path']).read_bytes()
        self.assertEqual((image['width'], image['height'], struct.unpack('>II', data[16:24])), (9, 7, (18, 14)))

    @unittest.skipUnless(preview.find_chrome(), 'needs Chrome')
    def test_a_picture_has_the_size_that_chrome_gives_it_at_any_scale(self):
        for scale, expected in (('1.1', [(451, 33), (33, 451), (10, 8)]), ('1.5', [(615, 45), (45, 615), (14, 11)]), ('0.1', [(205, 15), (15, 205), (5, 4)])):
            result, out, errors = self.run_main({'ops': [{'type': 'RECTANGLE', 'name': f'{w}x{h}', 'size': [w, h], 'fill': INK} for w, h in ((410, 30), (30, 410), (9, 7))]}, '--scale', scale)
            self.assertEqual(result, 0, out + errors)
            with self.subTest(scale=scale):
                self.assertEqual([struct.unpack('>II', Path(image['path']).read_bytes()[16:24]) for image in json.loads(out)['images']], expected)

    def test_every_top_layer_gets_a_file_of_its_own(self):
        names = ['Login', 'Login', 'Login 2', 'login']
        code, out, errors = self.run_main({'ops': [{'type': 'FRAME', 'name': name, 'size': [20 + at, 20], 'fill': INK} for at, name in enumerate(names)]})
        self.assertEqual(code, 0, errors)
        paths = [Path(image['path']) for image in json.loads(out)['images']]
        self.assertEqual([path.name for path in paths], ['Login.png', 'Login-2.png', 'Login-2-2.png', 'login-3.png'])
        self.assertEqual([struct.unpack('>I', path.read_bytes()[16:20])[0] for path in paths], [20, 21, 22, 23])

    def test_a_cut_picture_keeps_its_top_left_pixels(self):
        chunk = lambda kind, body: struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
        for colour, size in ((2, 3), (6, 4)):
            with self.subTest(colour=colour):
                # Every row starts with the number of its filter; the pixels are numbered so that a shift would show.
                rows = [bytes([row % 5]) + bytes(row * 40 + at for at in range(5 * size)) for row in range(6)]
                packed = zlib.compress(b''.join(rows))
                path = self.folder / 'shot.png'
                head = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 5, 6, 8, colour, 0, 0, 0))
                path.write_bytes(head + chunk(b'IDAT', packed[:9]) + chunk(b'IDAT', packed[9:]) + chunk(b'IEND', b''))
                preview._cut(path, 2, 3)
                body = zlib.compress(b''.join(row[:2 * size + 1] for row in rows[:3]))
                self.assertEqual(path.read_bytes(), head[:16] + struct.pack('>II', 2, 3) + bytes((8, colour, 0, 0, 0))
                                 + struct.pack('>I', zlib.crc32(b'IHDR' + struct.pack('>IIBBBBB', 2, 3, 8, colour, 0, 0, 0)))
                                 + chunk(b'IDAT', body) + chunk(b'IEND', b''))
                for width, height, kept in ((None, 3, (5, 3)), (2, None, (2, 6))):
                    path.write_bytes(head + chunk(b'IDAT', packed) + chunk(b'IEND', b''))
                    preview._cut(path, width, height)
                    self.assertEqual(struct.unpack('>II', path.read_bytes()[16:24]), kept)
        path.write_bytes(head[:25] + b'\x03' + head[26:])
        with self.assertRaisesRegex(OSError, 'unknown kind'):
            preview._cut(path, 2, 3)

    @unittest.skipUnless(preview.find_chrome(), 'needs Chrome')
    def test_a_document_cannot_run_a_script_or_leave_the_page(self):
        code = "document.title='TAKEN';document.body.textContent='TAKEN'"
        svg = lambda body: {'type': 'SVG', 'name': 'Icon', 'svg': f'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9">{body}</svg>'}
        for layer in (svg(f'<script>{code}</script>'), svg(f'<image href="data:," onerror="{code}"/>'), svg('<meta http-equiv="refresh" content="0;url=about:blank"/>'),
                      {'type': 'TEXT', 'name': 'Words', 'text': 'x', 'fontName': {'family': f'</script><script>{code}</script>', 'style': 'Regular'}}):
            with self.subTest(layer=layer):
                result, out, errors = self.run_main({'ops': [layer]})
                self.assertEqual(result, 0, out + errors)
                dom = preview._chrome(preview.find_chrome(), Path(json.loads(out)['html']).as_uri() + '?measure', *preview.MEASURING)
                self.assertNotIn('<title>TAKEN', dom)
                self.assertIn('id="measured"', dom)

    def test_mode_changes_the_resolved_colour(self):
        light, dark = (preview.preview(CARD, mode=mode, node='card')[1][0][1] for mode in ('Light', 'Dark'))
        self.assertNotEqual(light, dark)

    @unittest.skipUnless(preview.find_chrome(), 'needs Chrome')
    def test_rows_say_the_same_as_the_ones_of_the_bridge(self):
        label = {'type': 'TEXT', 'text': 'Go', 'w': 80}
        document = {'ops': [
            {'type': 'COMPONENT', 'as': 'on', 'name': 'State=On', 'layout': 'row', 'children': [{**label, 'as': 'on/label'}]}, {'type': 'COMPONENT', 'as': 'off', 'name': 'State=Off', 'layout': 'row', 'children': [{**label, 'as': 'off/label'}]},
            {'op': 'variants', 'targets': ['on', 'off'], 'as': 'set', 'props': {'name': 'Button'}},
            {'op': 'prop-add', 'target': 'set', 'name': 'Label', 'type': 'TEXT', 'default': 'Go', 'apply': [{'target': 'on/label', 'field': 'characters'}, {'target': 'off/label', 'field': 'characters'}]},
            {'type': 'FRAME', 'as': 'page', 'name': 'Page', 'layout': 'column', 'w': 300, 'overflowDirection': 'VERTICAL', 'fill': PAPER, 'children': [
                {'type': 'INSTANCE', 'as': 'used', 'name': 'Used', 'component': 'off'},
                {'type': 'TEXT', 'as': 'words', 'name': 'Words', 'text': '👋 Hello you', 'w': 200},
                {'type': 'FRAME', 'name': 'Wrap', 'layout': 'row', 'layoutWrap': 'WRAP', 'gap': 12, 'w': 30, 'children': [{'type': 'RECTANGLE', 'name': f'Tile {at}', 'size': [20, 20], 'fill': INK} for at in (1, 2)]}]},
            {'op': 'instance-props', 'target': 'used', 'values': {'Label': 'Stop'}},
            {'op': 'text-range', 'target': 'words', 'ranges': [{'match': 'Hello', 'props': {'fontSize': 20}}]}], 'inspect': ['page'], 'render': False}
        document['ops'][4]['as'] = document['inspect'][0] = 'screen'
        code, out, errors = self.run_main(document, '--node', 'screen')
        self.assertEqual(code, 0, out + errors)
        drawn = json.loads(Path(json.loads(out)['snapshot']).read_text(encoding='utf-8'))['nodes']
        script = "const {createFakeFigma, runOps} = require(process.argv[1]); const {ops, ...rest} = JSON.parse(require('fs').readFileSync(0)); runOps(createFakeFigma({fonts: [{family: 'Inter', style: 'Regular'}]}), ops, rest).then(done => process.stdout.write(JSON.stringify(done.inspect.nodes)));"
        done = subprocess.run(['node', '-e', script, str(ROOT / 'tests/helpers/fake_design_figma.cjs')], input=json.dumps(design_ops_compile.compile_document(document).payload), capture_output=True, text=True, check=True, timeout=60)
        row = lambda rows, name: next(row for row in rows if row['name'] == name)
        for rows in (drawn, json.loads(done.stdout)):
            self.assertEqual({key.split('#')[0]: value for key, value in row(rows, 'Used')['component']['props'].items()}, {'State': 'Off', 'Label': 'Stop'})
            self.assertEqual([(part['start'], part['end']) for part in row(rows, 'Words')['text']['segments']], [(0, 3), (3, 8), (8, 12)])
            self.assertEqual(row(rows, 'Page')['overflow'], 'VERTICAL')
            self.assertEqual(row(rows, 'Tile 2')['y'], 32)
        self.assertEqual(row(drawn, 'Wrap')['layout']['crossGap'], 12)

    def test_a_wrapping_column_keeps_its_two_gaps_apart(self):
        for layout, css in (('row', 'gap:30px 8px'), ('column', 'gap:8px 30px')):
            html = preview.preview({'ops': [{'type': 'FRAME', 'name': 'Tags', 'layout': layout, 'layoutWrap': 'WRAP', 'gap': 8, 'counterAxisSpacing': 30, 'size': [90, 90]}]})[1][0][1]
            self.assertIn(css, html)

    def test_a_layer_inside_an_instance_keeps_its_own_colour(self):
        def solid(color):
            return [{'type': 'SOLID', 'color': color}]
        icon = lambda name: {'type': 'COMPONENT', 'as': name, 'name': name, 'size': [24, 24], 'children': [{'type': 'RECTANGLE', 'name': 'Stroke', 'size': [24, 24], 'fill': INK}]}
        document = design_model.Document(design_ops_compile.compile_document({'ops': [
            icon('plus'), icon('minus'), {'type': 'COMPONENT', 'as': 'button', 'name': 'Button', 'layout': 'row', 'children': [{'type': 'INSTANCE', 'as': 'button/icon', 'name': 'Icon', 'component': 'plus'}]},
            {'op': 'prop-add', 'target': 'button', 'name': 'Icon', 'type': 'INSTANCE_SWAP', 'default': 'plus', 'apply': [{'target': 'button/icon', 'field': 'mainComponent'}]},
            {'op': 'set', 'targets': ['button/icon/Stroke'], 'props': {'fills': solid('#ff0000')}},
            {'type': 'INSTANCE', 'as': 'one', 'component': 'button'}, {'type': 'INSTANCE', 'as': 'two', 'component': 'button'},
            {'op': 'instance-props', 'target': 'one', 'values': {'Icon': 'minus'}}, {'op': 'set', 'target': 'two/Icon/Stroke', 'props': {'fills': solid('#0000ff')}}]}).payload)
        inks = [document.expand(document.names[name]).children[0].children[0].paints('fills')[0]['color'] for name in ('one', 'two')]
        self.assertEqual([[round(ink[part]) for part in 'rgb'] for ink in inks], [[1, 0, 0], [0, 0, 1]])

    @unittest.skipUnless(preview.find_chrome(), 'needs Chrome')
    def test_a_relative_folder_and_a_dark_drawing(self):
        with contextlib.chdir(self.folder):
            result, rows = preview.render(CARD, 'relative/out', node='card', mode='Dark')
        self.assertTrue(Path(result['images'][0]['path']).is_file())
        self.assertEqual(list(rows[0]['modes'].values()), ['Dark'])

    def test_what_cannot_be_drawn_is_said(self):
        listed = {'ops': [{'type': 'TEXT', 'as': 'list', 'text': 'One'}, {'op': 'text-range', 'target': 'list', 'ranges': [{'start': 0, 'end': 3, 'props': {'listOptions': {'type': 'UNORDERED'}}}]}]}
        self.assertIn('bullets', json.loads(self.run_main(listed, '--html-only')[1])['notes'][0])

    def test_mistakes_are_named(self):
        with self.assertRaises(SystemExit):
            self.run_main(CARD, '--html-only', '--lint')

        self.assertIn('Card', self.run_main(CARD, '--node', 'nothing', '--html-only')[2])
        self.assertIn('Dim', self.run_main(CARD, '--mode', 'Dim', '--html-only')[2])
        code, out, _ = self.run_main({'ops': [{'type': 'FRAME', 'nmae': 'x'}]}, '--html-only')
        self.assertEqual((code, json.loads(out)['status']), (1, 'invalid'))

    @unittest.skipUnless(preview.find_chrome(), 'needs Chrome')
    def test_a_turned_layer_is_placed_like_in_the_bridge(self):
        rect = {'type': 'RECTANGLE', 'name': 'Inner', 'size': [40, 10], 'fill': INK, 'x': 20, 'y': 5}
        code, out, errors = self.run_main({'ops': [{'type': 'FRAME', 'name': 'Chart', 'size': [300, 400], 'children': [
            {'type': 'FRAME', 'name': 'Axis', 'size': [100, 20], 'x': 24, 'y': 300, 'rotation': 90, 'children': [rect]}]}]})
        self.assertEqual(code, 0, errors)
        rows = {row['name']: row for row in json.loads(Path(json.loads(out)['snapshot']).read_text())['nodes']}
        self.assertEqual([(rows[name]['abs'], rows[name]['w'], rows[name]['h'], rows[name].get('rotation')) for name in ('Axis', 'Inner')],
                         [({'x': 24, 'y': 300}, 100, 20, 90), ({'x': 29, 'y': 280}, 40, 10, None)])
        slanted = {'type': 'FRAME', 'name': 'Axis', 'size': [100, 20], 'x': 24, 'y': 300, 'rotation': 30, 'children': [rect]}
        code, out, errors = self.run_main({'ops': [{'type': 'FRAME', 'name': 'Chart', 'size': [300, 400], 'children': [slanted]}]})
        self.assertEqual(code, 0, errors)
        rows = {row['name']: row for row in json.loads(Path(json.loads(out)['snapshot']).read_text())['nodes']}
        self.assertEqual([[round(value) for value in (*rows[name]['abs'].values(), rows[name]['w'], rows[name]['h'])] for name in ('Axis', 'Inner')], [[24, 300, 100, 20], [44, 294, 40, 10]])

    def test_long_words_do_not_overlap(self):
        words = json.loads((ROOT / 'examples/design-ops/showcase/long-german-content.json').read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as folder:
            for name, variant, width in (('dashboard', 'overview', 320), ('table', 'list', 768), ('checkout', 'split', 1120), ('pricing', 'compare', 1120), ('settings', 'tabs', 1100), ('landing', 'timetable', 320)):
                with self.subTest(name=name, width=width):
                    file = Path(folder) / f'{name}.json'
                    file.write_text(json.dumps(patterns.build(name, variant=variant, width=width, content=words)), encoding='utf-8')
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        self.assertEqual(preview.main([str(file), '--out', folder, '--node', f'screen/{name}/{variant}/{width}/light', '--lint']), 0)
                    wrong = [row for row in json.loads(out.getvalue())['lint']['findings'] if row['rule'] in ('text-overlap', 'text-clipped')]
                    self.assertEqual(wrong, [])


if __name__ == '__main__':
    unittest.main()
