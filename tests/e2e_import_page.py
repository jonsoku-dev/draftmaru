"""tools/import_page.py with a real Chrome on pages of a local server, up to the frame in the fake Figma."""
import base64
from collections import Counter
import http.server
import io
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

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]

import import_page
from test_import_page import FigmaCase, run_page

GIF = base64.b64decode('R0lGODlhAQABAIAAAP8AAP///yH5BAAAAAAALAAAAAABAAEAAAICRAEAOw==')
JPEG_XL = base64.b64decode('/woIAAAMABKIAgC4AF3lEgAAFSqjjBu8nOv58kOHxbSN6wxttW1hSaLIODZJJ3BIEkkaoCUzGM6qJAE=')
PAGES = {
    '/shop': '<title>Shop</title><h1>Summer sale</h1><img src="/first.gif" width=200 height=100><div style="height:3000px"></div>'
             '<img src="/lazy.png?1" loading=lazy width=300 height=300><p>Last line</p>'
             '<div style="position:fixed;bottom:0;background:#eee">We use cookies. <button onclick="document.title=\'clicked\'">Accept</button></div>',
    '/heavy': '<title>Heavy</title><h1>Photos</h1>' + ''.join(f'<img src="/photo.png?{index}" width=300 height=300>' for index in range(4)),
    '/long': '<title>Long</title>' + ''.join(f'<p style="margin:0;font-size:4px;line-height:4px">Row {index}</p>' for index in range(5500)),
    '/gaps': '<title>Gaps</title><style>body{margin:0}#c,#c canvas{width:400px;height:200px;position:relative}#c,#b{opacity:.5}#c p{position:absolute;inset:0;margin:0;background:#ff0000}iframe{border:0;width:400px;height:200px;display:block}'
             '#b{width:400px;height:200px;background:url("data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' width=\'400\' height=\'200\'%3E%3Crect width=\'400\' height=\'200\' fill=\'%230000ff\'/%3E%3Ctext y=\'90\'%3EA%3C/text%3E%3C/svg%3E")}'
             '#b div{height:200px;background:#ff0000}</style><div id=c><canvas width=400 height=200></canvas><p>Over</p></div><iframe></iframe><div id=b><div>Front</div></div>'
             '<img src="/photo.webp" width=100 height=50><script>const other = location.origin.replace("127.0.0.1", "localhost"), context = document.querySelector("canvas").getContext("2d");'
             'context.fillStyle = "#00ff00"; context.fillRect(0, 0, 400, 200); const image = new Image(); image.onload = () => context.drawImage(image, 0, 0); image.src = other + "/first.gif";'
             'document.querySelector("iframe").src = other + "/green"</script>',
    '/app': '<title>App</title><style>html,body{margin:0;height:100%;overflow:hidden}main{height:100%;overflow:auto}div{height:2990px}p{height:10px;margin:0;background:#ff0000}</style><main><div>Top</div><p></p></main>',
    '/empty': '<title>Empty</title>',
    '/green': '<title>Green</title><body style="margin:0;background:#00ff00">',
    '/signin': '<title>Sign in</title><form><input name=user><input type=password></form>',
    '/check': '<title>Just a moment...</title><p>Verify you are human</p>',
    '/auth/welcome': '<title>Welcome</title><h1>Welcome to our shop</h1>',
    '/checklist': '<title>Security checklist for small teams</title><h1>Checklist</h1>' + '<p>Use a password manager and update your computer often.</p>' * 60,
    '/contact': '<title>Contact us</title><h1>Contact us</h1><form><input name=name><textarea></textarea></form><iframe src="/recaptcha/api2/anchor" width=256 height=60></iframe>',
    '/join': '<title>Create your account</title><form><input name=user><input type=password></form><iframe src="/captcha-widget"></iframe>',
    '/captcha-only': '<title>shop.example</title><iframe src="/captcha-widget" width=900 height=700></iframe>',
    '/dialog': '<title>Dialog</title><script>alert("hi"); document.title = String([confirm("sure?"), prompt("name?")])</script><h1>After the dialog</h1>',
    '/locked': '<title>Locked</title><style>html,body{margin:0;height:100%;overflow:hidden}section{height:400px;opacity:0}.in{opacity:1}</style>' + ''.join(f'<section>Story {index}</section>' for index in range(10))
               + '<img data-src="/lazy.png?2" width=300 height=300><iframe title="Consent Message" src="/green" style="position:fixed;bottom:0;left:0;width:100%;height:200px;border:0"></iframe>'
               '<script>new IntersectionObserver(([row]) => { if (row.isIntersecting) row.target.src = row.target.dataset.src; }).observe(document.querySelector("img"));'
               'const watch = new IntersectionObserver(rows => rows.forEach(row => row.target.classList.toggle("in", row.isIntersecting))); document.querySelectorAll("section").forEach(row => watch.observe(row))</script>',
    '/reveal': '<!doctype html><title>Reveal</title><style>body{margin:0}section{height:400px}@keyframes show{from{opacity:0;transform:translateY(90px)}to{opacity:1}}@keyframes pass{0%,100%{opacity:0}50%{opacity:1}}section{animation:show linear both;animation-timeline:view()}'
               'section:nth-of-type(5){animation-name:pass}button{position:fixed;bottom:0;opacity:0}.in{opacity:1}</style>' + ''.join(f'<section>Part {index}</section>' for index in range(9))
               + '<button>Back to top</button><script>addEventListener("scroll", () => document.querySelector("button").classList.toggle("in", scrollY > 300))</script>',
    '/hangs': '<title>Hangs</title><h1>Shop</h1><img src="/never" width=300 height=200><p>Text under it</p>',
    '/sheet': '<title>Sheet</title><style>i{display:block;width:20px;height:30px;background:url("/icons.svg") -40px -40px/300px 300px no-repeat}</style><i></i><iframe src="/green" width=200 height=100 style="border:0"></iframe><img src="/jpeg-xl" width=60 height=60 style="object-fit:cover">',
    '/captcha-heading': '<title>shop.example</title><h1>One more step</h1><iframe src="/captcha-widget" width=400 height=300></iframe>',
    '/badge': '<title>Shop</title><h1>Shop</h1><div class="grecaptcha-badge"><iframe src="/recaptcha/api2/anchor" width=256 height=60></iframe></div>',
    '/article': '<title>Bot checks explained</title><p>' + 'A site asks: verify you are human. ' * 80 + '</p>',
}


def webp():
    file = io.BytesIO()
    Image.new('RGB', (100, 50), '#0000ff').save(file, 'WEBP')
    return file.getvalue()


def noise(side):
    """A PNG that does not get smaller."""
    chunk = lambda tag, data: struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    rows = b''.join(b'\0' + random.Random(row).randbytes(side * 3) for row in range(side))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', side, side, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows, 0))
            + chunk(b'IEND', b''))


class Site(http.server.BaseHTTPRequestHandler):
    seen, stop, files = Counter(), threading.Event(), {'/icons.svg': b'<svg xmlns="http://www.w3.org/2000/svg" width="300" height="300"><rect width="300" height="300" fill="#ff0000"/><text x="40" y="50">A</text></svg>', '/first.gif': GIF, '/lazy.png': noise(64), '/photo.png': noise(1700), '/photo.webp': webp()}

    def do_GET(self):
        path = self.path.split('?')[0]
        self.seen[self.path] += 1
        if path in ('/account', '/start'):
            self.send_response(302)
            self.send_header('Location', '/signin' if path == '/account' else '/auth/welcome')
            self.end_headers()
            return
        if path == '/basic':
            self.send_response(401)
            self.send_header('WWW-Authenticate', 'Basic realm="x"')
            self.end_headers()
            return
        if path == '/never':
            self.stop.wait(200)
            return
        if path == '/slow':
            time.sleep(8)
        if path == '/jpeg-xl':  # As sites that offer JPEG XL to an <img> in Chrome, and PNG to any other request.
            path = '/lazy.png' if self.headers.get('Sec-Fetch-Dest') != 'image' else path
        body = JPEG_XL if path == '/jpeg-xl' else self.files.get(path) or PAGES.get(path, 'broken').encode()
        self.send_response(200 if path == '/jpeg-xl' or path in self.files or path in PAGES else 503)
        self.send_header('Content-Type', 'image/svg+xml' if path.endswith('.svg') else 'image/png' if path in self.files else 'text/html; charset=utf-8')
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
    Site.stop.clear()
    case.addCleanup(Site.stop.set)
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
        self.assertIn('scaled down', result['notes'][0])
        images = self.elements('image')
        self.assertEqual(len(images), 4)
        sizes = [(self.out / 'page' / row['asset']['path']).stat().st_size for row in images]
        self.assertLess(sum(sizes), 8_000_000)

    def test_a_page_with_too_many_layers_arrives_from_the_top(self):
        code, result = self.read('/long')
        self.assertEqual(code, 0, result)
        self.assertRegex(result['not_imported'][0], r'^the bottom \d+ of 220\d\d px, because the page has more layers')
        texts = self.elements('text')
        self.assertEqual(texts[0]['text']['characters'], 'Row 0')
        self.assertGreater(len(texts), 4900)
        self.assertEqual(self.graph['nodes'][0]['coverage']['height'], self.graph['nodes'][0]['layout']['height'])

    def test_what_has_no_form_in_figma_arrives_as_a_picture_of_that_place_alone(self):
        code, result = self.read('/gaps')
        self.assertEqual((code, result['not_imported']), (0, []), result)
        self.assertEqual(len(result['shown_as_pictures']), 3, result)
        self.assertRegex(' '.join(result['shown_as_pictures']), r'embedded page \(iframe\) \(400 x 200 px, 200 px from the top\)')
        colors = []
        for row in self.elements('image'):
            with Image.open(self.out / 'page' / row['asset']['path']) as picture:
                self.assertIn(picture.format, ('PNG', 'JPEG'))
                width, height = picture.size
                colors.append([tuple(value // 50 * 50 for value in picture.convert('RGBA').getpixel(at)) for at in ((width // 2, height // 4), (width - 3, height - 3))])
        green, blue = (0, 250, 0, 250), (0, 0, 250, 250)  # The frame around a picture is what makes it translucent.
        self.assertEqual(colors, [[green] * 2, [blue] * 2, [green] * 2, [blue] * 2], 'the other site, the WebP picture, the canvas and the background')
        self.assertEqual([row['text']['characters'] for row in self.elements('text')], ['Over', 'Front'])

    def test_the_browser_picture_of_a_page_that_scrolls_inside_is_whole(self):
        code, result = self.read('/app')
        self.assertEqual(code, 0, result)
        with Image.open(result['browser_png']) as picture:
            self.assertEqual((picture.size, picture.convert('RGB').getpixel((700, 2995))), ((1440, 3000), (255, 0, 0)))

    def test_a_page_that_is_not_the_content_is_named_and_never_answered(self):
        for path, words in (('/account', r'asks for a sign-in \(.*/signin\)'), ('/basic', 'asks for a sign-in'), ('/check', 'bot check'), ('/captcha-heading', 'bot check'), ('/captcha-only', 'bot check'), ('/gone', 'the error 503'),
                            ('/first.gif', 'not a web page'), ('/empty', 'shows an empty page'), ('http://127.0.0.1:9', 'could not be opened')):
            with self.subTest(path):
                code, result = self.read(path)
                self.assertEqual(code, 1, result)
                self.assertRegex(result['message'], words)
        for path, why in (('/article', 'an article about bot checks'), ('/signin', 'a sign-in page that was asked for'), ('/checklist', 'a title that begins like a check'),
                          ('/contact', 'a form with a captcha'), ('/badge', 'the badge of a captcha service'), ('/join', 'a sign-up form with a captcha'), ('/start', 'a public page below /auth/')):
            with self.subTest(path):
                self.assertEqual(self.read(path)[0], 0, why + ' is content')

    def test_a_browser_that_cannot_start_is_no_fault_of_the_page(self):
        with mock.patch.dict(os.environ, {'CHROME_BIN': '/usr/bin/false'}):
            code, result = self.read('/shop')
        self.assertEqual((code, result['status']), (1, 'failed'))
        self.assertRegex(result['message'], 'browser could not start')
        self.assertIn('outside of it', result['next_step'])

    def texts(self):
        return [row['text']['characters'] for row in self.elements('text')]

    def colors(self, result, *places):
        with Image.open(result['browser_png']) as picture:
            return [picture.convert('L').crop((0, top, 300, top + 60)).getextrema()[0] for top in places]

    def test_a_page_behind_an_open_box_loads_and_shows_all_of_itself(self):
        code, result = self.read('/locked')
        self.assertEqual((code, result['not_imported']), (0, []), result)
        self.assertEqual(self.texts(), [f'Story {index}' for index in range(10)])
        self.assertEqual(len(self.elements('image')), 2, 'the picture that waits for the reader, and the question')
        self.assertEqual(self.graph['nodes'][0]['layout']['height'], 4300)
        self.assertIn('cookie banner', ' '.join(result['notes']))
        self.assertLess(max(self.colors(result, 3600)), 100, 'the browser picture shows the last story as well')

    def test_sections_that_show_only_on_the_screen_are_all_there(self):
        code, result = self.read('/reveal')
        self.assertEqual((code, result['not_imported']), (0, []), result)
        self.assertEqual(sorted(self.texts()), [f'Part {index}' for index in range(9)], 'without the button that the first screen hides')
        self.assertEqual(sorted(round(row['box']['y'] / 400) for row in self.elements('text')), list(range(9)))
        self.assertFalse([row for row in self.graph['nodes'][0]['elements'] if row.get('paint', {}).get('opacity', 1) < 1 and row['box']['y'] > 400], 'nothing is half faded')
        self.assertLess(max(self.colors(result, 1600, 3200)), 100, 'the browser picture shows them as well')

    def test_a_picture_that_never_comes_costs_one_gap(self):
        start = time.monotonic()
        code, result = self.read('/hangs')
        self.assertEqual(code, 0, result)
        self.assertEqual(self.texts(), ['Shop', 'Text under it'])
        self.assertRegex(result['not_imported'][0], r'^1 place left empty: the browser did not load it \(300 x 200 px')
        self.assertIn('did not come in time', result['notes'][0])
        self.assertLess(time.monotonic() - start, 90)

    def test_an_icon_from_a_sheet_counts_with_its_own_size(self):
        code, result = self.read('/sheet')
        self.assertEqual((code, result['not_imported']), (0, []), result)
        self.assertRegex(result['shown_as_pictures'][0], 'embedded page')
        self.assertEqual((len(result['shown_as_pictures']), len(self.elements('image'))), (2, 3), 'JPEG XL comes in another type')
        self.assertRegex(result['shown_as_pictures'][1], r'\(20 x 30 px, ')
        icon = min(self.elements('image'), key=lambda row: row['box']['width'])
        with Image.open(self.out / 'page' / icon['asset']['path']) as picture:
            self.assertEqual((picture.size, icon['box']['width'], icon['box']['height']), ((40, 60), 20, 30))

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
