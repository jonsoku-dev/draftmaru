"""tools/import_page.py with a real Chrome on pages of a local server, up to the frame in the fake Figma."""
import base64
from collections import Counter
import http.server
import json
import os
from pathlib import Path
import random
import shlex
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]

import import_page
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
    '/auth/welcome': '<title>Welcome</title><h1>Welcome to our shop</h1>',
    '/checklist': '<title>Security checklist for small teams</title><h1>Checklist</h1>' + '<p>Use a password manager and update your computer often.</p>' * 60,
    '/contact': '<title>Contact us</title><h1>Contact us</h1><form><input name=name><textarea></textarea></form><iframe src="/recaptcha/api2/anchor" width=256 height=60></iframe>',
    '/join': '<title>Create your account</title><form><input name=user><input type=password></form><iframe src="/captcha-widget"></iframe>',
    '/captcha-only': '<title>shop.example</title><iframe src="/captcha-widget" width=900 height=700></iframe>',
    '/dialog': '<title>Dialog</title><script>alert("hi"); document.title = String([confirm("sure?"), prompt("name?")])</script><h1>After the dialog</h1>',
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
        if path in ('/account', '/start'):
            self.send_response(302)
            self.send_header('Location', '/signin' if path == '/account' else '/auth/welcome')
            self.end_headers()
            return
        if path == '/slow':
            time.sleep(8)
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
        self.assertRegex(result['not_imported'][0], r'^the bottom \d+ of 500\d\d px, because the page has more layers')
        texts = self.elements('text')
        self.assertEqual(texts[0]['text']['characters'], 'Row 0')
        self.assertGreater(len(texts), 1300)
        self.assertEqual(self.graph['nodes'][0]['coverage']['height'], self.graph['nodes'][0]['layout']['height'])

    def test_a_page_that_is_not_the_content_is_named_and_never_answered(self):
        for path, words in (('/account', r'asks for a sign-in \(.*/signin\)'), ('/check', 'bot check'), ('/captcha-only', 'bot check'), ('/gone', 'the error 503'),
                            ('/first.gif', 'not a web page'), ('http://127.0.0.1:9', 'could not be opened')):
            with self.subTest(path):
                code, result = self.read(path)
                self.assertEqual(code, 1, result)
                self.assertRegex(result['message'], words)
        for path, why in (('/article', 'an article about bot checks'), ('/signin', 'a sign-in page that was asked for'), ('/checklist', 'a title that begins like a check'),
                          ('/contact', 'a form with a captcha'), ('/join', 'a sign-up form with a captcha'), ('/start', 'a public page below /auth/')):
            with self.subTest(path):
                self.assertEqual(self.read(path)[0], 0, why + ' is content')

    def test_a_page_that_opens_dialogs_is_read_as_if_they_were_dismissed(self):
        code, result = self.read('/dialog')
        self.assertEqual((code, result['title']), (0, 'false,'), result)

    def test_a_stopped_command_leaves_no_browser_and_no_files(self):
        temporary = self.out.parent / 'tmp'
        temporary.mkdir()
        environment = {**os.environ, 'TMPDIR': str(temporary)}
        command = [sys.executable, '-B', str(ROOT / 'tools/import_page.py'), self.site + '/slow', '--dry-run', '--out', str(self.out)]
        with subprocess.Popen(command, stdout=subprocess.DEVNULL, env=environment) as process:
            for _ in range(300):
                if Site.seen['/slow']:
                    break
                time.sleep(.05)
            self.assertTrue(list(temporary.iterdir()), 'the browser has a profile')
            process.terminate()
            self.assertNotEqual(process.wait(20), 0)
        self.assertEqual([*temporary.iterdir(), *self.out.iterdir()], [])
        with mock.patch.dict(os.environ, environment), mock.patch.object(import_page, 'CAPTURE_SECONDS', 3):
            code, result = self.read('/slow')
        self.assertEqual((code, result['status']), (1, 'failed'), result)
        self.assertEqual([*temporary.iterdir(), *self.out.iterdir()], [], 'after the time limit as well')

    def test_a_local_file_arrives_with_its_pictures(self):
        folder = self.out.parent / 'my page'
        folder.mkdir()
        (folder / 'a.gif').write_bytes(GIF)
        (folder / 'index.html').write_text('<title>Local</title><p>Hello</p><img src="a.gif" width=50 height=50><img src="missing.png" width=90 height=90>', encoding='utf-8')
        code, result = self.read(str(folder / 'index.html'))
        self.assertEqual((code, result['title']), (0, 'Local'), result)
        self.assertEqual(len(self.elements('image')), 1)
        self.assertRegex(' '.join(result['not_imported']), 'did not load it')
        (folder / 'plain.html').write_text('<p>No title here</p>', encoding='utf-8')
        code, result = self.read(str(folder / 'plain.html'))
        self.assertEqual((code, result['title']), (0, 'plain.html'), result)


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

    def test_next_command_finishes_a_local_file_with_a_translucent_color_variable(self):
        page = self.base / '화면 시안' / '첫 화면.html'
        page.parent.mkdir()
        page.write_text('<title>Local</title><style>:root{--muted:rgba(0,0,0,.72)}p{color:var(--muted)}</style><h1>T</h1><p>muted text</p>', encoding='utf-8')
        self.open_figma()
        code, waits = self.page(str(page))
        self.assertEqual((code, waits['status']), (2, 'action-required'), waits)
        self.tell('reopen')
        code, done = run_page(*shlex.split(waits['next_command'])[3:])
        self.assertEqual((code, done['status']), (0, 'imported'), done)
        self.assertIn('muted text', self.frames()[0]['texts'])


if __name__ == '__main__':
    unittest.main()
