"""Read-only status and flow reports, from synthetic inputs only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
from direction_fixture import selected_direction
from test_flow_inspection import write_flow


class ReviewReports(unittest.TestCase):
    def command(self, *args, exit_code=0):
        result = subprocess.run([sys.executable, '-B', str(ROOT/'tools/design_actions.py'), *args],
                                capture_output=True, text=True, timeout=40)
        self.assertEqual(result.returncode, exit_code, result.stderr[:500])
        return result.stdout

    def test_status_html_omits_paths_and_shows_the_invalidated_input(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            f.product_graph.write_text('{}')
            before = {p: p.read_bytes() for p in Path(tmp).rglob('*') if p.is_file()}
            output = self.command('status', '--manifest', f.manifest, '--selection', f.selection_path, '--format', 'html')
            self.assertIn('review-again', output)
            self.assertIn('화면 그래프', output)
            self.assertIn('변경됨', output)
            self.assertNotIn(tmp, output)
            self.assertNotIn('<script', output)
            self.assertEqual(before, {p: p.read_bytes() for p in Path(tmp).rglob('*') if p.is_file()})

    def test_flow_reports_never_translate_a_clean_graph_into_app_permission(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph, read = write_flow(root)
            receipt = root/'read.json'
            receipt.write_text(json.dumps(read))
            args = ('inspect-flow', '--graph', graph, '--readback', receipt)
            result = json.loads(self.command(*args, '--strict'))
            self.assertEqual(result['entry'], 'WEB-tabs-1')
            self.assertNotIn('preview', json.dumps(result))
            read['web_design']['screens'][1]['status'] = 'changed'
            receipt.write_text(json.dumps(read))
            result = json.loads(self.command(*args, '--strict', exit_code=1))
            self.assertIn('frame_changed', result['screens'][1]['issues'])
            page = self.command(*args, '--format', 'html')
            self.assertIn('앱 구현을 승인하지 않습니다', page)
            self.assertIn('변경됨', page)
            self.assertIn('href="#screen-2"', page)
            self.assertNotIn('data:image', page)
            preview = self.command(*args, '--format', 'html', '--include-previews')
            self.assertIn('data:image/png;base64,', preview)
            self.assertIn('브라우저 캡처', preview)
            for secret in (tmp, 'private-file-key', '<script', 'https://', '<form'):
                self.assertNotIn(secret, preview)

    def test_untrusted_labels_cannot_become_executable_markup_or_urls(self):
        from review_reports import render_flow
        title = '<img src=x onerror=alert(1)>'
        screen = dict(id='javascript:alert(2)', title=title, status='changed', issues=['frame_changed'],
                      masters=2, instances=3, links=[dict(id='bad', status='missing', label=title, target='other')])
        page = render_flow(dict(kind='tabs', title=title, entry=None, screens=[screen], observed_at='',
                                graph_id='mock', graph_sha256='a'*64, issues=['entry_missing']))
        self.assertIn('&lt;img', page)
        self.assertNotIn('<img', page)
        self.assertNotIn('href="javascript:', page)
        self.assertNotIn('href="#other"', page)
        self.assertIn('Content-Security-Policy', page)
        self.assertIn('content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'"', page)
        quoted = '" onclick="alert(1)'
        target = dict(id='other', title=quoted, status='current', issues=[], masters=1, instances=1, links=[])
        hotspot_screen = dict(id='first', title=quoted, status='current', issues=[], masters=1, instances=1,
                              preview='iVBORw0KGgo=',
                              links=[dict(id='ok', status='current', label=quoted, target='other', area=[10, 20, 30, 40])])
        quoted_page = render_flow(dict(kind='tabs', title=quoted, entry='first', screens=[hotspot_screen, target],
                                       observed_at='', graph_id='mock', graph_sha256='a'*64, issues=[]))
        self.assertIn('class="hotspot"', quoted_page)
        self.assertIn('&quot;', quoted_page)
        self.assertNotIn('" onclick="', quoted_page)

    def test_only_verified_clicks_on_matching_capture_bounds_are_actionable(self):
        import hashlib
        import struct
        import zlib
        from test_web_design import png_chunk
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph, read = write_flow(root)
            receipt = root / 'read.json'
            receipt.write_text(json.dumps(read))
            args = ('inspect-flow', '--graph', graph, '--readback', receipt, '--format', 'html', '--include-previews')
            self.assertNotIn('class="hotspot"', self.command(*args))
            data = json.loads(graph.read_text())
            width, height = (data['nodes'][0]['layout'][key] for key in ('width', 'height'))
            pixels = zlib.compress(bytes((width * 3 + 1) * height))
            image = (b'\x89PNG\r\n\x1a\n' + png_chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
                     + png_chunk(b'IDAT', pixels) + png_chunk(b'IEND', b''))
            (root/'state.png').write_bytes(image)
            for state in data['tabs']['states']:
                state['capture']['sha256'] = hashlib.sha256(image).hexdigest()
            for edge in data['tabs']['transitions']:
                edge['evidence']['sha256'] = hashlib.sha256(image).hexdigest()
            graph.write_text(json.dumps(data))
            web = read['web_design']
            read['graph_sha256'] = web['graph_sha256'] = hashlib.sha256(graph.read_bytes()).hexdigest()
            receipt.write_text(json.dumps(read))
            self.assertEqual(self.command(*args).count('class="hotspot"'), 2)
            web['tabs']['states'][0]['hotspots'][0]['destination_id'] = '1:1'
            receipt.write_text(json.dumps(read))
            self.assertEqual(self.command(*args).count('class="hotspot"'), 1)
