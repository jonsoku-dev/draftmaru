"""tools/import_page.py with a real Chrome on pages of a local server, up to the frame in the fake Figma."""
import base64
from collections import Counter
import http.server
import json
from pathlib import Path
import random
import struct
import sys
import tempfile
import threading
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]

from test_import_page import FigmaCase, run_page

GIF = base64.b64decode('R0lGODlhAQABAIAAAP8AAP///yH5BAAAAAAALAAAAAABAAEAAAICRAEAOw==')
PAGES = {
    '/shop': '<title>Shop</title><h1>Summer sale</h1><img src="/first.gif" width=200 height=100><div style="height:3000px"></div>'
             '<img src="/lazy.png?1" loading=lazy width=300 height=300><p>Last line</p>'
             '<div style="position:fixed;bottom:0;background:#eee">We use cookies. <button onclick="document.title=\'clicked\'">Accept</button></div>',
    '/heavy': '<title>Heavy</title><h1>Photos</h1>' + ''.join(f'<img src="/photo.png?{index}" width=300 height=300>' for index in range(4)),
    '/long': '<title>Long</title>' + ''.join(f'<p style="margin:0;height:20px">Row {index}</p>' for index in range(2500)),
    '/signin': '<title>Sign in</title><form><input name=user><input type=password></form>',
    '/check': '<title>Just a moment...</title><p>Verify you are human</p>',
    '/article': '<title>Bot checks explained</title><p>' + 'A site asks: verify you are human. ' * 80 + '</p>',
}


def noise(side):
    """A PNG that does not get smaller."""
    chunk = lambda tag, data: struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    rows = b''.join(b'\0' + random.Random(row).randbytes(side * 3) for row in range(side))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', side, side, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows, 0))
            + chunk(b'IEND', b''))


class Site(http.server.BaseHTTPRequestHandler):
    seen, files = Counter(), {'/first.gif': GIF, '/lazy.png': noise(64), '/photo.png': noise(1024)}

    def do_GET(self):
        path = self.path.split('?')[0]
        self.seen[self.path] += 1
        if path == '/account':
            self.send_response(302)
            self.send_header('Location', '/signin')
            self.end_headers()
            return
        body = self.files.get(path) or PAGES.get(path, 'broken').encode()
        self.send_response(200 if path in self.files or path in PAGES else 503)
        self.send_header('Content-Type', 'image/png' if path in self.files else 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def serve(case):
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    case.addCleanup(server.server_close)
    case.addCleanup(server.shutdown)
    Site.seen.clear()
    return f'http://127.0.0.1:{server.server_port}'


class PageTests(unittest.TestCase):
    def setUp(self):
        self.site = serve(self)
        temporary = tempfile.TemporaryDirectory(prefix='dm-import-page-')
        self.addCleanup(temporary.cleanup)
        self.out = Path(temporary.name).resolve() / 'out'

    def read(self, address, *args):
        code, result = run_page(self.site + address if address.count('/') == 1 else address, '--out', self.out, '--dry-run', *args)
        self.graph = json.loads((self.out / 'page/graph.json').read_bytes()) if code == 0 else None
        return code, result

    def elements(self, kind):
        return [row for row in self.graph['nodes'][0]['elements'] if row['kind'] == kind]

    def test_more_pictures_than_one_import_holds_are_scaled_down(self):
        code, result = self.read('/heavy')
        self.assertEqual((code, result['not_imported']), (0, []), result)
        self.assertRegex(result['notes'][0], r'had 12\.\d MB .* scaled down to 2 pixels')
        images = self.elements('image')
        self.assertEqual(len(images), 4)
        sizes = [(self.out / 'page' / row['asset']['path']).stat().st_size for row in images]
        self.assertLess(sum(sizes), 8_000_000)

    def test_a_page_with_too_many_layers_arrives_from_the_top(self):
        code, result = self.read('/long')
        self.assertEqual(code, 0, result)
        self.assertRegex(result['notes'][0], r'shows the top \d+ of 500\d\d px')
        texts = self.elements('text')
        self.assertEqual(texts[0]['text']['characters'], 'Row 0')
        self.assertGreater(len(texts), 1300)
        self.assertEqual(self.graph['nodes'][0]['coverage']['height'], self.graph['nodes'][0]['layout']['height'])

    def test_a_page_that_is_not_the_content_is_named_and_never_answered(self):
        for path, words in (('/account', r'asks for a sign-in \(.*/signin\)'), ('/check', 'bot check'), ('/gone', 'the error 503'),
                            ('/first.gif', 'not a web page'), ('http://127.0.0.1:9', 'could not be opened')):
            with self.subTest(path):
                code, result = self.read(path)
                self.assertEqual(code, 1, result)
                self.assertRegex(result['message'], words)
        self.assertEqual(self.read('/article')[0], 0, 'an article about bot checks is content')
        self.assertEqual(self.read('/signin')[0], 0, 'a sign-in page that was asked for is content')

    def test_a_local_file_arrives_with_its_pictures(self):
        folder = self.out.parent / 'my page'
        folder.mkdir()
        (folder / 'a.gif').write_bytes(GIF)
        (folder / 'index.html').write_text('<title>Local</title><p>Hello</p><img src="a.gif" width=50 height=50><img src="missing.png" width=90 height=90>', encoding='utf-8')
        code, result = self.read(str(folder / 'index.html'))
        self.assertEqual((code, result['title']), (0, 'Local'), result)
        self.assertEqual(len(self.elements('image')), 1)
        self.assertRegex(' '.join(result['not_imported']), 'did not load it')


class WholeWayTests(FigmaCase):
    def test_a_page_goes_from_the_browser_into_the_open_file(self):
        site = serve(self)
        self.open_figma()
        code, waits = self.page(site + '/shop')
        self.assertEqual((code, waits['status']), (2, 'action-required'), waits)
        self.tell('reopen')
        code, done = self.page(site + '/shop')
        self.assertEqual((code, done['status'], done['title']), (0, 'imported', 'Shop'), done)
        [frame] = self.frames()
        self.assertEqual(frame['images'], 2, 'the lazy picture as well')
        self.assertEqual([text for text in frame['texts'] if text in ('Summer sale', 'Last line', 'Accept')], ['Summer sale', 'Last line', 'Accept'])
        self.assertGreater(frame['height'], 3300)
        self.assertRegex(' '.join(done['notes']), 'cookie banner')
        self.assertEqual({path: Site.seen[path] for path in ('/shop', '/first.gif', '/lazy.png?1')}, {'/shop': 1, '/first.gif': 1, '/lazy.png?1': 1},
                         'the browser loads each address once')


if __name__ == '__main__':
    unittest.main()
