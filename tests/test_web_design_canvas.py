"""Canvas pixels stay local, immutable and hash-pinned during graph binding."""
import base64
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from PIL import Image
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from web_design_source import bind_screens
from web_design_canvas_crop import canvas_capture


def png_1x1():
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b'\0\xff\0\0\xff'))
            + chunk(b'IEND', b''))


class CanvasSourceTests(unittest.TestCase):
    def test_captured_canvas_becomes_pinned_raster_and_keeps_source_measurements(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            raw = png_1x1()
            capture = {
                'screen': {'id': 'WEB-canvas', 'type': 'screen', 'title': 'Canvas', 'status': 'observed',
                           'layout': {'width': 300, 'height': 200}, 'elements': []},
                'origin': 'http://localhost:3000', 'pathname': '/', 'observedAt': '2026-11-14T00:00:00Z',
                'extent': 'viewport', 'viewport': {'width': 300, 'height': 200}, 'limitations': [], 'images': [],
                'canvases': [{'id': 'el-1', 'path': [], 'box': {'x': 2, 'y': 3, 'width': 120, 'height': 60},
                    'paint': {}, 'position': 0, 'canvas': {'width': 240, 'height': 120, 'devicePixelRatio': 2,
                    'pixelRatioX': 2, 'pixelRatioY': 2, 'captureMode': 'canvas.toDataURL',
                    'status': 'captured', 'mimeType': 'image/png',
                    'dataUrl': 'data:image/png;base64,' + base64.b64encode(raw).decode()}}],
            }
            capture_path = root / 'capture.json'
            capture_path.write_text(json.dumps(capture))
            graph_path = root / 'graph.json'
            bind_screens([capture_path], 'app', 'Canvas', graph_path)
            graph = json.loads(graph_path.read_bytes())
            image = graph['nodes'][0]['elements'][0]
            digest = hashlib.sha256(raw).hexdigest()
            self.assertEqual(image['kind'], 'image')
            self.assertEqual(image['sourceRole'], 'canvas')
            self.assertEqual(image['sourceDimensions'], {'width': 240, 'height': 120})
            self.assertEqual(image['sourcePixelRatio'], {'x': 2, 'y': 2})
            self.assertEqual(image['asset'], {'path': f'assets/canvas-{digest}.png', 'sha256': digest, 'mimeType': 'image/png'})
            self.assertEqual((root / image['asset']['path']).read_bytes(), raw)
            self.assertEqual(graph['nodes'][1]['canvas_observations'][0]['sha256'], digest)

    def test_unavailable_canvas_is_explicit_and_does_not_fabricate_an_asset(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            capture = {'screen': {'id': 'WEB-canvas', 'type': 'screen', 'title': 'Canvas', 'status': 'observed',
                        'layout': {'width': 300, 'height': 200}, 'elements': []},
                'origin': 'http://localhost:3000', 'pathname': '/', 'observedAt': '2026-11-14T00:00:00Z',
                'extent': 'viewport', 'viewport': {'width': 300, 'height': 200},
                'limitations': ['canvas pixels unavailable'], 'images': [],
                'canvases': [{'id': 'el-1', 'path': [], 'box': {'x': 2, 'y': 3, 'width': 120, 'height': 60},
                    'paint': {}, 'position': 0, 'canvas': {'width': 240, 'height': 120,
                    'captureMode': 'canvas.toDataURL', 'status': 'unavailable', 'reason': 'canvas is not origin-clean'}}]}
            capture_path = root / 'capture.json'
            capture_path.write_text(json.dumps(capture))
            graph_path = root / 'graph.json'
            bind_screens([capture_path], 'app', 'Canvas', graph_path)
            graph = json.loads(graph_path.read_bytes())
            self.assertEqual(graph['nodes'][0]['elements'], [{'id': 'el-1', 'kind': 'annotation', 'path': [],
                'box': {'x': 2, 'y': 3, 'width': 120, 'height': 60}, 'label': 'canvas pixels unavailable: canvas is not origin-clean'}])
            self.assertEqual(graph['nodes'][1]['canvas_observations'][0]['status'], 'unavailable')
            self.assertEqual(list(root.glob('assets/*')), [])

    def test_screenshot_fallback_crops_only_measured_canvas_bounds(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            screenshot = Image.new('RGB', (600, 400), 'white')
            for x in range(40, 280):
                for y in range(60, 180):
                    screenshot.putpixel((x, y), (12, 34, 56))
            screenshot_path = root / 'screen.png'
            screenshot.save(screenshot_path)
            capture = {'screen': {'id': 'WEB-canvas', 'type': 'screen', 'title': 'Canvas', 'status': 'observed',
                        'layout': {'width': 300, 'height': 200}, 'elements': []},
                'origin': 'http://localhost:3000', 'pathname': '/', 'observedAt': '2026-11-14T00:00:00Z',
                'extent': 'viewport', 'viewport': {'width': 300, 'height': 200}, 'scrollPosition': {'x': 0, 'y': 420},
                'limitations': ['canvas pixels unavailable'], 'images': [],
                'canvases': [{'id': 'el-1', 'path': [], 'box': {'x': 20, 'y': 30, 'width': 120, 'height': 60},
                    'paint': {}, 'position': 0, 'canvas': {'width': 240, 'height': 120,
                    'captureMode': 'canvas.toDataURL', 'status': 'unavailable', 'reason': 'not origin-clean'}}]}
            source_path = root / 'capture.json'
            source_path.write_text(json.dumps(capture))
            fallback = canvas_capture(source_path, screenshot_path, 'el-1', 'viewport')
            canvas = fallback['canvases'][0]['canvas']
            self.assertEqual(canvas['captureMode'], 'user-supplied-screenshot-crop')
            self.assertEqual(canvas['originalDimensions'], {'width': 240, 'height': 120})
            self.assertEqual((canvas['width'], canvas['height']), (240, 120))
            raw = base64.b64decode(canvas['dataUrl'].split(',', 1)[1])
            cropped = Image.open(__import__('io').BytesIO(raw))
            self.assertEqual(cropped.size, (240, 120))
            self.assertEqual(cropped.getpixel((0, 0)), (12, 34, 56, 255))
            self.assertEqual(cropped.getpixel((239, 119)), (12, 34, 56, 255))


class SvgCropTest(unittest.TestCase):
    def test_a_crop_fills_the_gap_of_an_omitted_svg(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            Image.new('RGB', (100, 100), (1, 2, 3)).save(root / 'shot.png')
            coverage = {'complete': False, 'reasons': ['unsupported content omitted'], 'omissions': [{'elementId': 'el-1', 'reason': 'complex SVG'}]}
            (root / 'capture.json').write_text(json.dumps({'extent': 'viewport', 'viewport': {'width': 100, 'height': 100}, 'coverage': coverage,
                'canvases': [{'id': 'el-1', 'sourceRole': 'svg', 'box': {'x': 10, 'y': 10, 'width': 20, 'height': 20},
                              'canvas': {'width': 20, 'height': 20, 'status': 'unavailable', 'reason': 'complex SVG'}}]}))
            filled = canvas_capture(root / 'capture.json', root / 'shot.png', 'el-1', 'viewport')
            self.assertEqual(filled['canvases'][0]['canvas']['status'], 'captured')
            self.assertEqual(filled['coverage'], {'complete': True, 'reasons': []})

    def test_a_crop_replaces_a_picture_that_the_import_cannot_use(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            Image.new('RGB', (100, 100), (1, 2, 3)).save(root / 'shot.png')
            picture = {'id': 'el-1', 'path': [], 'box': {'x': 10, 'y': 10, 'width': 20, 'height': 10}, 'position': 0, 'paint': {'opacity': 0.5}, 'mediaKind': 'image',
                       'requestTarget': 'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg"><text>build</text></svg>'}
            capture = {'screen': {'id': 'WEB-badge', 'type': 'screen', 'title': 'Badge', 'status': 'observed', 'layout': {'width': 100, 'height': 100}, 'elements': []},
                       'origin': 'http://localhost:3000', 'pathname': '/', 'observedAt': '2026-11-14T00:00:00Z', 'extent': 'viewport', 'viewport': {'width': 100, 'height': 100},
                       'limitations': [], 'images': [picture], 'canvases': []}
            (root / 'before.json').write_text(json.dumps(capture))
            (root / 'after.json').write_text(json.dumps(canvas_capture(root / 'before.json', root / 'shot.png', 'el-1', 'viewport')))
            seen = []
            for name in ('before', 'after'):
                bind_screens([root / f'{name}.json'], 'site', 'Site', root / f'{name}-graph.json')
                element, = json.loads((root / f'{name}-graph.json').read_bytes())['nodes'][0]['elements']
                seen.append((element['kind'], element['id'], element.get('label'), element.get('paint')))
            self.assertEqual(seen, [('annotation', 'el-1', 'unsupported SVG media', None), ('image', 'el-1', None, {})])

    def test_a_crop_replaces_an_icon_font_image_that_lost_its_fill(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            Image.new('RGB', (100, 100), (1, 2, 3)).save(root / 'shot.png')
            (root / 'capture.json').write_text(json.dumps({'extent': 'viewport', 'viewport': {'width': 100, 'height': 100},
                'canvases': [{'id': 'el-1', 'sourceRole': 'icon-font', 'box': {'x': 10, 'y': 10, 'width': 24, 'height': 24},
                              'canvas': {'width': 96, 'height': 96, 'status': 'captured', 'captureMode': 'icon-font-glyph'}}]}))
            canvas = canvas_capture(root / 'capture.json', root / 'shot.png', 'el-1', 'viewport')['canvases'][0]['canvas']
            self.assertEqual((canvas['captureMode'], canvas['width']), ('user-supplied-screenshot-crop', 24))


class CropRefusalTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.source, self.shot = self.root / 'capture.json', self.root / 'shot.png'
        Image.new('RGB', (100, 100), 'white').save(self.shot)

    def write(self, **fields):
        canvas = {'id': 'el-1', 'box': {'x': 10, 'y': 60, 'width': 20, 'height': 10}, 'canvas': {'width': 4, 'height': 2, 'status': 'unavailable'}}
        self.source.write_text(json.dumps({'extent': 'viewport', 'viewport': {'width': 100, 'height': 100}, 'screen': {'layout': {'width': 100, 'height': 400}}, 'canvases': [canvas], **fields}))
        return canvas

    def test_a_screenshot_that_does_not_show_the_canvas_is_refused(self):
        canvas = self.write()
        far = {**canvas, 'box': {**canvas['box'], 'y': 95}}
        for fields, extent, words in (
                ({}, 'page', 'must be viewport or document'), ({'extent': 'part'}, 'viewport', 'must be viewport or document'), ({}, 'document', 'need a full-document capture'), ({'extent': 'document'}, 'viewport', 'measured scroll position'),
                ({'viewport': {'width': 100, 'height': 50}}, 'viewport', 'aspect scale'), ({'canvases': []}, 'viewport', 'exactly one canvas ID'), ({'canvases': [{**canvas, 'canvas': None}]}, 'viewport', 'no measured metadata'),
                ({'canvases': [{**canvas, 'canvas': {'status': 'captured'}}]}, 'viewport', 'already has origin-clean'), ({'canvases': [far]}, 'viewport', 'outside the supplied screenshot')):
            self.write(**fields)
            with self.subTest(words), self.assertRaisesRegex(ValueError, words):
                canvas_capture(self.source, self.shot, 'el-1', extent)
        self.shot.write_text('text')
        with self.assertRaisesRegex(ValueError, 'readable raster'):
            canvas_capture(self.source, self.shot, 'el-1', 'viewport')

    def test_a_scrolled_page_is_cropped_where_the_canvas_was_seen(self):
        self.write(extent='document', scrollPosition={'x': 0, 'y': 50})
        crop = canvas_capture(self.source, self.shot, 'el-1', 'viewport')['canvases'][0]['canvas']
        self.assertEqual((crop['screenshotCrop'], crop['previousStatus']), ({'x': 10, 'y': 10, 'width': 20, 'height': 10}, 'unavailable'))

    def test_command_writes_a_new_capture(self):
        self.write()
        command = [sys.executable, '-B', str(ROOT / 'tools/web_design_canvas_crop.py'), '--capture', self.source, '--screenshot', self.shot, '--canvas-id', 'el-1', '--screenshot-extent', 'viewport', '--out', self.root / 'new.json']
        done = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(done.stdout), {'capture': str(self.root / 'new.json'), 'canvas_id': 'el-1', 'capture_mode': 'user-supplied-screenshot-crop'})
        self.assertEqual(json.loads((self.root / 'new.json').read_bytes())['canvases'][0]['canvas']['status'], 'captured')
        done = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn('web_design_canvas_crop: ', done.stderr)


if __name__ == '__main__':
    unittest.main()
