import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import web_design_media as media
from web_design import validate_svg
from web_design_media import _detected_raster_mime, _fetch, _no_redirect, _request_policy, normalize_svg
from web_design_source import bind_screens

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2 2">%s</svg>'
MP4, WEBM = b'\0\0\0\x18ftypmp42' + bytes(8), b'\x1a\x45\xdf\xa3' + bytes(8)


def chunk(kind, payload, crc=None):
    return struct.pack('>I', len(payload)) + kind + payload + struct.pack('>I', zlib.crc32(kind + payload) if crc is None else crc)


def png(*chunks):
    return b'\x89PNG\r\n\x1a\n' + b''.join(chunks)


HEAD, BODY, END = chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0)), chunk(b'IDAT', zlib.compress(bytes(5))), chunk(b'IEND', b'')
PNG = png(HEAD, BODY, END)


class WebDesignMediaTests(unittest.TestCase):
    def test_redirect_handler_refuses_redirect_without_network(self):
        class Request:
            full_url = 'https://public.example.test/image.png'

        with self.assertRaises(urllib.error.HTTPError) as caught:
            _no_redirect(None, Request(), None, 302, 'Found', {}, 'https://other.example.test/image.png')
        self.assertEqual(caught.exception.code, 302)
        self.assertIn('redirect refused', str(caught.exception))

    def test_media_policy_rejects_unreviewed_private_hosts_and_allows_exact_local_origin(self):
        reviewed = {'http://127.0.0.1:8871'}
        _request_policy('http://127.0.0.1:8871/asset.png', 'http://127.0.0.1:8871', reviewed)
        _request_policy('http://localhost:8871/asset.png', 'http://localhost:8871', {'http://localhost:8871'})
        with self.assertRaisesRegex(ValueError, 'reviewed local app origin'):
            _request_policy('http://127.0.0.1:9999/asset.png', 'http://127.0.0.1:8871', reviewed)
        with self.assertRaisesRegex(ValueError, 'Private'):
            _request_policy('http://169.254.169.254/latest/meta-data', 'https://example.com', reviewed)
        with patch('web_design_media._public_addresses', return_value=[__import__('ipaddress').ip_address('10.0.0.4')]):
            with self.assertRaisesRegex(ValueError, 'Private'):
                _request_policy('https://internal.example.test/image.svg', 'https://example.com', reviewed)

    def test_a_second_dns_answer_cannot_reach_a_private_address(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_error(404)

            def log_message(self, *args):
                pass

        server = HTTPServer(('127.0.0.1', 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        for scheme in ('http', 'https'):
            answers = iter(('93.184.216.34', '127.0.0.1'))
            # The local server has no certificate, so HTTPS connects without one here.
            with (self.subTest(scheme), patch('http.client.HTTPSConnection.connect', http.client.HTTPConnection.connect),
                  patch('socket.getaddrinfo', lambda host, port, *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (next(answers), port))])):
                result = _fetch(f'{scheme}://rebind.example:{server.server_port}/a.png', page_origin='https://example.com')
                self.assertIn('private address', result['reason'])
                self.assertEqual(requests, [])

    def test_svg_normalizes_metadata_comments_and_short_hex(self):
        raw = b'''<?xml version="1.0"?>\n<!--export note--><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2 2" preserveAspectRatio="xMidYMid"><title>mark</title><g id="shape" fill="#0D0"><path d="M0 0h2v2z"/></g></svg>'''
        svg = normalize_svg(raw)
        self.assertNotIn('export note', svg)
        self.assertNotIn('preserveAspectRatio', svg)
        self.assertIn('fill="#00DD00"', svg)

    def test_svg_paint_keywords_have_no_case(self):
        body = '<defs><linearGradient id="g"><stop offset="0" stop-color="%s"/></linearGradient></defs><path fill="%s" stroke="%s" d="M0 0h2v2z"/>'
        self.assertEqual(normalize_svg((SVG % (body % ('currentcolor', 'CURRENTCOLOR', 'NONE'))).encode()),
                         normalize_svg((SVG % (body % ('currentColor', 'currentColor', 'none'))).encode()))

    def test_svg_refuses_external_paint_and_unknown_elements(self):
        for raw in (
            b'<svg xmlns="http://www.w3.org/2000/svg"><path fill="url(https://evil)" d="M0 0"/></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            b'<!DOCTYPE svg><svg xmlns="http://www.w3.org/2000/svg"/>',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                normalize_svg(raw)

    def test_svg_keeps_only_resolved_local_clip_paths(self):
        raw = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2 2" fill="none"><defs><clipPath id="clip0"><rect width="2" height="2" fill="white"/></clipPath></defs><g clip-path="url(#clip0)"><path fill="black" d="M0 0h2v2z"/></g></svg>'''
        normalized = normalize_svg(raw)
        self.assertIn('clip-path="url(#clip0)"', normalized)
        self.assertIn('fill="#000000"', normalized)
        with self.assertRaisesRegex(ValueError, 'resolve'):
            normalize_svg(b'<svg xmlns="http://www.w3.org/2000/svg"><g clip-path="url(#missing)"/></svg>')

    def test_svg_keeps_bounded_internal_gradients_and_local_paints(self):
        raw = b'''<svg xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="warm" gradientUnits="userSpaceOnUse" x1="-10" y1="0" x2="10" y2="1"><stop offset="0%" stopColor="#abc"/><stop offset="1" stop-color="white"/></linearGradient></defs><path fill="url(#warm)" d="M0 0h2v2z"/></svg>'''
        normalized = normalize_svg(raw)
        validate_svg(normalized)
        self.assertIn('fill="url(#warm)"', normalized)
        self.assertIn('stop-color="#aabbcc"', normalized)
        with self.assertRaisesRegex(ValueError, 'resolve'):
            normalize_svg(b'<svg xmlns="http://www.w3.org/2000/svg"><path fill="url(#missing)" d="M0 0"/></svg>')

    def test_raster_type_follows_verified_signature_and_keeps_response_type(self):
        self.assertEqual(_detected_raster_mime(b'\x89PNG\r\n\x1a\nrest', 'image/jpeg'), 'image/png')
        self.assertEqual(_detected_raster_mime(b'\xff\xd8\xffrest', 'image/png'), 'image/jpeg')
        self.assertIsNone(_detected_raster_mime(b'not an image', 'image/png'))

    def test_external_media_binds_only_exact_verified_request(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            raw = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2 2"><path fill="#abc" d="M0 0h2v2z"/></svg>'
            (root / 'media.svg').write_bytes(raw)
            url = 'https://assets.example.test/mark.svg?rev=4'
            index = root / 'index.json'
            index.write_text(json.dumps({'assets': [{
                'origin': 'http://localhost:8000', 'requestTarget': url,
                'fetchUrl': url, 'fetchStatus': 200, 'status': 'available',
                'path': 'media.svg', 'sha256': hashlib.sha256(raw).hexdigest(),
                'mimeType': 'image/svg+xml',
            }]}))
            box = {'x': 0, 'y': 0, 'width': 20, 'height': 20}
            capture = root / 'capture.json'
            capture.write_text(json.dumps({
                'screen': {'id': 'WEB-mark', 'type': 'screen', 'title': 'Mark', 'status': 'observed',
                           'layout': {'width': 30, 'height': 30}, 'elements': []},
                'origin': 'http://localhost:8000', 'pathname': '/', 'observedAt': 'now',
                'extent': 'viewport', 'viewport': {'width': 30, 'height': 30}, 'limitations': [],
                'images': [{'id': 'mark', 'box': box, 'paint': {}, 'path': [],
                            'requestTarget': url, 'position': 0}],
            }))
            graph = root / 'graph.json'
            bind_screens([capture], 'site', 'Site', graph, index)
            node = json.loads(graph.read_bytes())['nodes'][0]['elements'][0]
            self.assertEqual(node['kind'], 'vector')
        self.assertIn('fill="#aabbcc"', node['svg'])

    def test_external_fetch_provenance_requires_exact_url_and_success(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            index = root / 'index.json'
            index.write_text(json.dumps([{
                'origin': 'http://localhost:8000', 'requestTarget': 'https://a.example/image.png',
                'fetchUrl': 'https://a.example/redirected.png', 'fetchStatus': 200,
                'path': 'image.png', 'sha256': '0' * 64, 'mimeType': 'image/png',
            }]))
            with self.assertRaisesRegex(ValueError, 'without redirects'):
                bind_screens([], 'site', 'Site', root / 'graph.json', index)


class MediaRuleTest(unittest.TestCase):
    def test_a_png_is_whole_and_of_a_usable_size(self):
        self.assertTrue(media.valid_png(PNG))
        wide = chunk(b'IHDR', struct.pack('>IIBBBBB', 40000, 1, 8, 6, 0, 0, 0))
        for name, data in {'text': 'PNG', 'signature': b'GIF89a', 'cut off': PNG[:-6], 'damaged': png(HEAD, chunk(b'IDAT', b'x', 7), END), 'no header': png(BODY, END), 'too wide': png(wide, BODY, END),
                           'second header': png(HEAD, HEAD, BODY, END), 'no pixels': png(HEAD, END), 'no end': png(HEAD, BODY), 'more after the end': PNG + b'x'}.items():
            with self.subTest(name):
                self.assertFalse(media.valid_png(data))

    def test_an_svg_says_what_it_may_not_hold(self):
        clip = '<defs><clipPath id="c">%s</clipPath></defs>'
        fade = '<defs><linearGradient id="g"%s>%s</linearGradient></defs>'
        stop = '<stop offset="0"/>'
        for body, words in (
                ('<foreignObject/>', 'unsupported content'), ('<path>text</path>', 'unsupported content'), ('<use href="#gone"/>', 'unsupported content'), ('<g id="a"><use href="#a"/></g>', 'unsupported content'),
                ('<path id="a"/><use href="#a" x="50%"/>', 'unsupported content'), ('<path stroke-linecap="wide"/>', 'plain numbers or keywords'),
                ('<defs><clipPath/></defs>', 'clip paths need unique'), ((clip % '') * 2, 'clip paths need unique'), ((fade % ('', stop)) * 2, 'gradients need unique'),
                (fade % (' gradientUnits="page"', stop), 'coordinate system'), (fade % (' xmlns:a="urn:a" a:gradientUnits="page"', stop), 'coordinate system'), (fade % (' x1="wide"', stop), 'outside bounded'),
                (fade % (' x1="99999"', stop), 'outside bounded'), (fade % ('', ''), 'one to thirty two'), (fade % ('', '<stop offset="half"/>'), 'must be normalized'),
                (fade % ('', '<stop offset="120%"/>'), 'must be normalized'), (fade % ('', '<stop stop-opacity="1.5"/>'), 'opacity must be'), (fade % ('', '<stop stop-color="reddish"/>'), 'color must be literal'),
                (fade % ('', '<stop><stop/></stop>'), 'cannot have child'), ('<g clip-path="url(https://a.example/c)"/>', 'clip path references'), ('<path fill="reddish"/>', 'literal hex'),
                ('<path fill="#12345"/>', 'literal hex'), ('<path onclick="x"/>', 'unsupported or external attribute'), ('<path d="data:x"/>', 'unsupported or external attribute'),
                ('<line fill="#000000"/>', 'line fill must be none'), (clip % '<g/>', 'clip geometry')):
            with self.subTest(body), self.assertRaisesRegex(ValueError, words):
                normalize_svg((SVG % body).encode())
        full = SVG % ('<path fill="#abc"/>' * 50 + '<path d="%s"/>')
        full %= '0' * (200_002 - len(full))
        for raw, words in ((b'<svg', 'Malformed'), (b'<g/>', 'root required'), (b'<svg>' + b' ' * 200_000 + b'</svg>', '200 KB'), ((SVG % ('<path fill="#abc"/>' * 1300)).encode(), 'unsupported content'),
                           (full.encode(), 'Normalized SVG exceeds')):
            with self.subTest(raw[:20]), self.assertRaisesRegex(ValueError, words):
                normalize_svg(raw)

    def test_an_svg_of_a_drawing_tool_keeps_its_shapes(self):
        square = '<path id="a" d="M0 0h9v9z"/>'
        for body, parts in (
                # A shape that is drawn more than once.
                ('<defs>' + square + '</defs><use href="#a" x="3" fill="gold"/>', ['<path fill="#ffd700" transform="translate(3 0)" d="M0 0h9v9z"/>']),
                ('<g id="b" opacity=".5">' + square + '</g><use xmlns:x="http://www.w3.org/1999/xlink" x:href="#b" opacity=".5"/>', ['<g opacity=".5"><g opacity=".5"><path d="M0 0h9v9z"/></g></g>']),
                ('<g><defs><path id="a" transform="scale(2)" d="M0 0h9v9z"/></defs><use href="#a" transform="rotate(9)"/></g>', ['><g><path transform="rotate(9) scale(2)" d="M0 0h9v9z"/></g><']),
                # A mask or a clip path that names its shape.
                ('<defs>' + square + '</defs><mask id="m" fill="#fff"><use href="#a"/></mask><g mask="url(#m)"><path fill="red" d="M0 0h4v4z"/></g>',
                 ['<defs><clipPath id="m"><path d="M0 0h9v9z"/></clipPath></defs>', '<g clip-path="url(#m)"><path fill="#ff0000" d="M0 0h4v4z"/></g>']),
                # A clip path and a gradient outside <defs>, and a cut on a single shape.
                ('<g><clipPath id="c" clipPathUnits="userSpaceOnUse"><path d="M0 0h2v2z"/></clipPath></g><path clip-path="url(#c)" transform="scale(2)" d="M1 1h9z"/>',
                 ['<defs><clipPath id="c"><path d="M0 0h2v2z"/></clipPath></defs>', '<g transform="scale(2)" clip-path="url(#c)"><path d="M1 1h9z"/></g>']),
                ('<linearGradient id="g" x1="0" x2="0.5"><stop stop-color="rgba(255,0,0,.5)"/><stop offset="1" stop-color="transparent"/></linearGradient><linearGradient id="h" x1="1" href="#g"/><path fill="url(\'#h\')" d="M0 0h9z"/>',
                 ['<linearGradient id="h" x1="1" x2="0.5"><stop stop-opacity="0.5" stop-color="#ff0000"/><stop offset="1" stop-opacity="0" stop-color="#000000"/></linearGradient>', 'fill="url(#h)"']),
                # What draws nothing and what only joins shapes.
                ('<a href="https://a.example/"><path style="display:none" d="M9 9z"/><path style="mix-blend-mode:multiply" d="M1 1h9z"/></a>', ['<g><path d="M1 1h9z"/></g>'])):
            with self.subTest(body):
                svg = normalize_svg((SVG % body).encode())
                for part in parts:
                    self.assertIn(part, svg.replace(' />', '/>'))

    def test_a_normalized_svg_can_be_normalized_again(self):
        once = normalize_svg((SVG % '<path fill="#0008" stroke="#11223344" d="M0 0"/>').encode())
        self.assertIn('fill="#00000088" stroke="#11223344"', once)
        self.assertEqual(normalize_svg(once.encode()), once)
        validate_svg(once)

    def test_an_icon_keeps_its_line_ends_and_style_rules(self):
        body = ('<style>.a{fill:none;stroke:#111}</style><path class="a" data-name="x" stroke-linecap="round" stroke-dasharray="4 2" d="M0 0"/>'
                '<rect style="fill:rgba(255, 0, 0, .5)" transform="rotate(45)" width="2" height="2"/>')
        svg = normalize_svg((SVG % body).encode())
        for part in ('fill="none"', 'stroke="#111111"', 'stroke-linecap="round"', 'stroke-dasharray="4 2"', 'fill="#ff0000"', 'fill-opacity="0.5"', 'transform="rotate(45)"'):
            self.assertIn(part, svg)
        self.assertNotIn('data-name', svg)
        validate_svg(svg)
        for bad in ('<style>path{fill:red}</style>', '<path stroke-linecap="url(x)"/>', '<path mask="url(#f)"/>'):
            with self.subTest(bad), self.assertRaises(ValueError):
                validate_svg(normalize_svg((SVG % bad).encode()))

    def test_a_logo_loses_its_filter_but_stays(self):
        svg = normalize_svg((SVG % '<defs><filter id="f"><feGaussianBlur stdDeviation="1"/></filter></defs><path filter="url(#f)" d="M0 0h2v2z"/>').encode())
        self.assertNotIn('filter', svg)
        self.assertIn('d="M0 0h2v2z"', svg)
        validate_svg(svg)

    def test_exports_of_drawing_tools_keep_their_shape(self):
        doctype = '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd"%s>'
        shape = SVG % '<path d="M0 0h2v2z"/>'
        self.assertIn('M0 0h2v2z', normalize_svg((doctype % '' + shape).encode()))
        for unsafe in ('[<!ENTITY a "b">]', '['):
            with self.subTest(unsafe), self.assertRaises(ValueError):
                normalize_svg((doctype % unsafe + shape).encode())
        svg = normalize_svg((SVG % '<defs><linearGradient id="a" x1="1.2e-08" y1="0" x2="1" y2="0"><stop offset="1e-3" stop-color="#fff"/></linearGradient></defs>'
                                   '<path fill="url(#a)" d="M0 0h2v2z"/>').encode())
        self.assertIn('x1="0.000000"', svg)
        self.assertIn('offset="0.001"', svg)
        validate_svg(svg)

    def test_a_drawing_inside_a_drawing_keeps_its_place(self):
        inner = '<svg x="%s" y="1.5" width="1" height="1" viewBox="0 0 9 9"><path d="M0 0h9v9z"/></svg>'
        svg = normalize_svg((SVG.replace('<svg', '<svg x="7"') % (inner % '1px' + inner.replace('1.5', '0') % '0')).encode())
        validate_svg(svg)
        self.assertEqual(svg.count('<g'), 1)
        self.assertRegex(svg, r'<g transform="translate\(1 1\.5\)"><svg [^>]*viewBox="0 0 9 9">')
        for value, x in (('0%', '0'), ('0em', '0'), ('', '0'), ('NaN', '0'), ('1.2e-08', '0'), ('1e1', '10'), ('+1', '1'), ('-.5PX', '-0.5')):
            with self.subTest(value):
                svg = normalize_svg((SVG % (inner % value)).encode())
                self.assertIn(f'translate({x} 1.5)', svg)
                validate_svg(svg)
        self.assertNotIn('<g', normalize_svg((SVG % (inner.replace('1.5', '0px') % '0em')).encode()))
        for value in ('50%', '1em', 'calc(1px + 1px)'):
            with self.subTest(value), self.assertRaisesRegex(ValueError, 'inside an SVG'):
                normalize_svg((SVG % (inner % value)).encode())

    def test_a_mask_that_shows_whole_shapes_becomes_a_clip_path(self):
        page = ('<filter id="f"><feFlood/><feGaussianBlur stdDeviation="2"/></filter><mask id="m" style="mask-type:%s" maskUnits="userSpaceOnUse"><path d="M0 0h9v9z" fill="%s"/></mask>'
                '<g mask="url(#m)"><path d="M1 1h2v2z"/><g filter="url(#f)"><path d="M7 7h2v2z"/></g></g>')
        for kind, fill in (('alpha', 'black'), ('luminance', 'white')):
            svg = normalize_svg((SVG % (page % (kind, fill))).encode())
            validate_svg(svg)
            self.assertIn('clip-path="url(#m)"', svg)
            self.assertIn('M1 1h2v2z', svg)
            self.assertNotIn('M7 7h2v2z', svg)
        with self.assertRaises(ValueError):
            normalize_svg((SVG % (page % ('luminance', '#808080'))).encode())
        # A drop shadow leaves the shape, a hole stays a hole, and the bounds of the mask cut as well.
        shape = '<path fill-rule="evenodd" d="M0 0h2v2H0zM1 1h1v1H1z" fill="white"/>'
        svg = normalize_svg((SVG % ('<filter id="f"><feGaussianBlur stdDeviation="1"/><feBlend in="SourceGraphic"/></filter>'
            f'<mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="1" height="2">{shape}</mask><g mask="url(#m)"><g filter="url(#f)"><path d="M0 0h2v2z"/></g></g>')).encode())
        validate_svg(svg)
        for part in ('clip-rule="evenodd"', '<clipPath id="m-box"><rect x="0" y="0" width="1" height="2" /></clipPath>', '<g clip-path="url(#m)"><g clip-path="url(#m-box)"><g><path'):
            self.assertIn(part, svg)
        # Bounds around the whole picture cut nothing. Bounds in percent of the shape have no form that Figma reads.
        bounded = '<mask id="m" x="%s" y="0" width="100%%" height="100%%"><path fill="#fff" d="M0 0h2v2z"/></mask><g mask="url(#m)"><path d="M0 0h2v2z"/></g>'
        self.assertNotIn('m-box', normalize_svg((SVG % (bounded % '0%')).encode()))
        with self.assertRaisesRegex(ValueError, 'unsupported content'):
            normalize_svg((SVG % (bounded % '50%')).encode())
        # Design tools write the rule once, on a group around the mask.
        group = '<g fill-rule="evenodd"><mask id="m"><path fill="#fff" d="M0 0h2v2H0zM1 1h1v1H1z"/></mask><g mask="url(#m)"><path d="M0 0h2v2z"/></g></g>'
        self.assertIn('clip-rule="evenodd"', normalize_svg((SVG % group).encode()))
        with self.assertRaises(ValueError):
            normalize_svg((SVG % ('<style>.a{clip-path:url(#c)}</style><clipPath id="c"><rect width="1" height="1"/></clipPath>'
                f'<mask id="m">{shape}</mask><g class="a" mask="url(#m)"/>')).encode())

    def test_comments_cannot_hide_a_declaration_or_stop_the_import(self):
        hidden = b'<!DOC<!---->TYPE svg [<!EN<!---->TITY p "M0 0h2v2z">]><svg xmlns="http://www.w3.org/2000/svg"><path d="&p;"/></svg>'
        slow = [SVG % ('<!--' * 40_000), SVG % ('<style>' + 'a' * 150_000 + '</style>'), SVG % ('<style>' + '/*' * 80_000 + '</style>')]
        for data in (hidden, hidden.replace(b'<!---->', b'<?xml x?>'), slow[0].encode()):
            with self.assertRaises(ValueError):
                normalize_svg(data)
        start = time.monotonic()
        for text in slow[1:]:
            normalize_svg(text.encode())
        with self.assertRaises(ValueError):
            normalize_svg((SVG % f'<path fill="rgb(1,2,3 {"1" * 150_000}" d="M0 0"/>').encode())
        names = [f'a{n}' for n in range(500)]
        with self.assertRaises(ValueError):
            normalize_svg((SVG % ('<style>' + ''.join(f'.{name}{{x:y}}' for name in names) + '</style>' + ''.join(f'<g class="{name}">' for name in names)
                                  + '<mask id="m"><path fill="#fff" d="M0 0h2v2z"/></mask>' * 500 + '</g>' * 500)).encode())
        self.assertFalse(media.svg_stretches((SVG % ('<!--' + '<svg ' * 39_000 + '-->')).encode(), False))
        self.assertFalse(media.svg_stretches(('<svg ' * 39_000).encode(), False))
        self.assertLess(time.monotonic() - start, 5)

    def test_a_file_that_stretches_keeps_its_shape_when_object_fit_says_so(self):
        for size, fitted, stretches in (('', False, True), ('', True, True), ('width="20" height="20px" ', False, True),
                                        ('width="20" height="20px" ', True, False), ('width="100%" height="20" ', True, True)):
            with self.subTest(size=size, fitted=fitted):
                self.assertEqual(media.svg_stretches(f'<!--<svg>--><svg {size}preserveAspectRatio="none" viewBox="0 0 2 2"/>'.encode(), fitted), stretches)
        self.assertFalse(media.svg_stretches((SVG % '<svg preserveAspectRatio="none"/>').encode(), False))

    def test_a_turned_picture_without_a_usable_size_is_refused(self):
        turn = {'matrix': [0, 1, -1, 0, 0, 0], 'pivot': [5, 5]}
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s">%s</svg>'
        box = {'x': 0, 'y': 0, 'width': 10, 'height': 10}
        self.assertIn('matrix(0 1 -1 0 10 0)', media.turn_svg(svg % ('0 0 10 10', '<path d="M0 0h2v2z"/>'), box, turn)[0])
        for view, shape, size in (('0 0 0 0', '', 10), ('0 0 10 10', '<rect width="50%" height="5"/>', 10), ('0 0 10 10', '', 1e6)):
            with self.subTest(view=view, shape=shape), self.assertRaises(ValueError):
                media.turn_svg(svg % (view, shape), {**box, 'height': size}, turn)

    def test_a_pattern_with_too_many_shapes_is_not_repeated(self):
        tile = {'x': 0, 'y': 0, 'width': 10, 'height': 10}
        repeat = {'area': {'x': 0, 'y': 0, 'width': 40, 'height': 10}, 'across': True, 'down': False}
        svg, area = media.repeat_svg(SVG % ('<path d="M0 0h2v2z"/>' * 10), tile, repeat)
        self.assertEqual((svg.count('<path'), area), (40, repeat['area']))
        self.assertIsNone(media.repeat_svg(SVG % ('<path d="M0 0h2v2z"/>' * (media.WEB_LIMITS['maxSvgElements'] // 3)), tile, repeat))

    def test_an_icon_file_takes_its_measured_size_and_place(self):
        plain, sized, bare = ('<svg xmlns="http://www.w3.org/2000/svg" %s/>' % text for text in ('viewBox="0 0 24 24"', 'width="24" height="12"', ''))
        self.assertIn('viewBox="-12 0 48 24"', media.fit_svg(plain, {'width': 40, 'height': 20}))
        self.assertIn('viewBox="0 0 24 12"', media.fit_svg(sized, {'width': 48, 'height': 24}))
        area = {'x': 10, 'y': 20, 'width': 200, 'height': 32}

        def place(svg, width, height, x='0%', y='50%'):
            box = media.place_css_svg(svg, area, {'width': width, 'height': height, 'position': [x, y]})
            return box and tuple(box.values())
        self.assertEqual(place(plain, 16, None, '8px'), (18, 28, 16, 16))
        self.assertEqual(place(plain, None, 16, 'calc(100% - 8px)'), (186, 28, 16, 16))
        self.assertEqual(place(sized, None, None), (10, 30, 24, 12))
        self.assertEqual(place(plain, None, None), (10, 20, 32, 32))
        self.assertIsNone(place(bare, 16, None))

    def test_an_svg_that_covers_or_fits_keeps_its_position(self):
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'
        area = {'x': 0, 'y': 0, 'width': 200, 'height': 24}
        for fit, side in (('contain', 24), ('cover', 200)):
            box = media.place_css_svg(svg, area, {'width': None, 'height': None, 'fit': fit, 'position': ['0%', '0%']})
            self.assertEqual(box, {'x': 0, 'y': 0, 'width': side, 'height': side})

    def test_a_silhouette_keeps_the_transparency(self):
        svg = SVG % '<path fill="#ff000080" stroke="none"/>'
        self.assertIn('fill="#00aa0080" stroke="none"', media.apply_svg_silhouette(normalize_svg(svg.encode()), '#00AA00'))
        for paint, color in (('<path fill="currentColor"/>', '#000000'), ('<path fill="url(#g)"/>', '#000000'), ('<path fill="red"/>', '#000000'), ('<path/>', 'black')):
            self.assertIsNone(media.apply_svg_silhouette(SVG % paint, color))

    def test_the_signature_decides_the_type(self):
        self.assertEqual(_detected_raster_mime(b'RIFF0000WEBP', 'image/webp'), 'image/webp')
        self.assertIsNone(_detected_raster_mime(PNG, 'text/html'))

    def test_only_plain_public_addresses_are_asked(self):
        for origin, words in (('ftp://a.example', 'credential-free'), ('https://me:pw@a.example', 'credential-free'), ('https://a.example/page', 'credential-free'), ('https://a.example:99999', 'invalid port')):
            with self.subTest(origin), self.assertRaisesRegex(ValueError, words):
                _request_policy('https://93.184.216.34/a.png', origin, ())
        for url, words in (('file:///a.png', 'credential-free'), ('https://a.example/a.png#x', 'without a fragment'), ('https://a.example:99999/a.png', 'invalid port')):
            with self.subTest(url), self.assertRaisesRegex(ValueError, words):
                _request_policy(url, 'https://a.example', ())
        _request_policy('https://93.184.216.34/a.png', 'https://a.example', ())
        with patch('socket.getaddrinfo', side_effect=OSError('offline')), self.assertRaisesRegex(ValueError, 'did not resolve'):
            _request_policy('https://gone.example/a.png', 'https://a.example', ())
        self.assertIn('page origin is required', _fetch('https://93.184.216.34/a.png')['reason'])


class CollectTest(unittest.TestCase):
    """The collector against a local web server. The rule about public addresses has its own tests above, so it is open here."""

    FILES = {
        '/photo.avif': ('image/avif', b'\0\0\0\x20ftypavif'), '/moving.gif': ('image/gif', b'GIF89a'),
        '/a.png': ('image/jpeg', PNG), '/mark.svg': ('image/svg+xml', (SVG % '<path fill="#abc" d="M0 0"/>').encode()), '/clip.mp4': ('video/mp4', MP4), '/clip.webm': ('video/webm', WEBM),
        '/clip.mov': ('video/quicktime', b'\0\0\0\x14ftypqt  ' + bytes(8)), '/fake.mp4': ('video/mp4', b'<html>'), '/fake.png': ('image/png', b'<html>'), '/page': ('text/html', b'<html>'), '/bad.svg': ('image/svg+xml', b'<svg'), '/cut.png': ('image/png', PNG[:-9]),
    }

    @classmethod
    def setUpClass(cls):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == '/moved.png':
                    self.send_response(302)
                    self.send_header('Location', '/a.png')
                    self.end_headers()
                    return
                kind, body = cls.FILES[self.path]
                self.send_response(200)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', len(PNG if self.path == '/cut.png' else body))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        cls.server = HTTPServer(('127.0.0.1', 0), Handler)
        cls.origin = f'http://127.0.0.1:{cls.server.server_port}'
        threading.Thread(target=cls.server.serve_forever, kwargs={'poll_interval': .01}, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for change in (patch.object(media, '_request_policy'), patch.dict(os.environ, PATH=f'{self.bin}:/bin:/usr/bin')):
            change.start()
            self.addCleanup(change.stop)

    def tool(self, name, body):
        (self.bin / name).write_text('#!/bin/sh\n' + body)
        (self.bin / name).chmod(0o755)

    def tools(self, *, width=480, length=2, audio=True, frame=PNG, clip=MP4):
        """ffmpeg and ffprobe that answer without decoding anything."""
        (self.root / 'frame').write_bytes(frame)
        (self.root / 'clip').write_bytes(clip)
        self.tool('ffmpeg', f'for out; do :; done\ncase "$out" in *.png) cp {self.root}/frame "$out";; *) cp {self.root}/clip "$out";; esac\n')
        sound = '{"codec_type":"audio","codec_name":"aac"},' if audio else ''
        self.tool('ffprobe', f"""for file; do :; done
case "$file" in *derivatives*) w={width}; d={length};; *) w=1920; d=2;; esac
echo '{{"streams":[{sound}{{"codec_type":"video","codec_name":"h264","width":'$w',"height":270}}],"format":{{"duration":"'$d'","size":"20"}}}}'
""")

    def fetch(self, path, is_video=False):
        return _fetch(self.origin + path, is_video, self.origin)

    def test_a_refused_answer_says_why(self):
        for path, video, words in (('/moved.png', False, 'redirect refused'), ('/page', False, 'unsupported media type: text/html'), ('/clip.mp4', False, 'unsupported media type'), ('/fake.png', False, 'raster signature do not match'),
                                   ('/fake.mp4', True, 'container signature do not match'), ('/bad.svg', False, 'unsupported SVG media: Malformed SVG'), ('/cut.png', False, 'download was incomplete')):
            with self.subTest(path):
                result = self.fetch(path, video)
                self.assertEqual(result['status'], 'unavailable')
                self.assertIn(words, result['reason'])
        with patch.object(media, 'MAX_MEDIA_BYTES', 10):
            self.assertIn('media exceeds', self.fetch('/a.png')['reason'])

    def test_a_type_that_differs_from_the_answer_is_named_by_its_bytes(self):
        result = self.fetch('/a.png')
        self.assertEqual((result['mimeType'], result['responseMimeType'], result['filename'], result['sourceBytes']), ('image/png', 'image/jpeg', hashlib.sha256(PNG).hexdigest() + '.png', None))
        for path in ('/photo.avif', '/moving.gif'):
            self.assertEqual(self.fetch(path)['filename'][-5:].partition('.')[2], path.partition('.')[2])
        for path, ending in (('/clip.mov', '.mov'), ('/clip.webm', '.webm'), ('/clip.mp4', '.mp4')):
            result = self.fetch(path, True)
            self.assertEqual((result['status'], Path(result['filename']).suffix), ('available', ending))

    def collect(self, survey=None, capture=None, directory='files'):
        paths = []
        for name, value in (('survey', survey or {}), ('capture', capture or {})):
            paths.append(self.root / f'{name}.json')
            paths[-1].write_text(json.dumps({'origin': self.origin, **value}))
        summary = media.collect(paths[:1], self.root / directory, self.root / 'index.json', paths[1:])
        index = json.loads((self.root / 'index.json').read_bytes())
        return summary, {row['requestTarget'].removeprefix(self.origin): row for row in index['assets']}

    def test_every_observed_file_is_kept_with_its_proof(self):
        self.tools()
        at = lambda path: self.origin + path
        summary, rows = self.collect({'images': [{'url': at('/a.png')}, {'url': ''}], 'videos': [{'url': at('/clip.mp4'), 'poster': at('/a.png')}, {}], 'paint': [{'url': at('/mark.svg')}, {}]},
                                     {'images': [{'requestTarget': at('/clip.webm'), 'mediaKind': 'video', 'fallbackRequestTarget': at('/page')}, {'requestTarget': at('/a.png')}, {}]})
        self.assertEqual({name: summary[name] for name in ('requests', 'available', 'unavailable')}, {'requests': 5, 'available': 4, 'unavailable': 1})
        for row in rows.values():
            for item in (row, row.get('derivedAsset'), row.get('fallbackAsset')):
                if item and item['status'] == 'available':
                    self.assertEqual(hashlib.sha256((self.root / item['path']).read_bytes()).hexdigest(), item['sha256'])
        self.assertEqual((rows['/page']['status'], rows['/page']['reason']), ('unavailable', 'unsupported media type: text/html'))
        self.assertEqual((self.root / rows['/mark.svg']['sourcePath']).read_bytes(), self.FILES['/mark.svg'][1])
        clip = rows['/clip.mp4']
        self.assertEqual((clip['mediaKind'], clip['videoMetadata']['durationSeconds'], clip['videoMetadata']['audioCodecs'], clip['derivedAsset']['encoding']['audio']), ('video', 2.0, ['aac'], 'AAC 96 kbps preserved'))
        self.assertEqual((clip['fallbackAsset']['width'], clip['fallbackAsset']['height'], clip['fallbackAsset']['path'].split('/')[0]), (1, 1, 'files'))
        again, same = self.collect({'images': [{'url': at('/a.png')}], 'videos': [{'url': at('/clip.mp4')}], 'paint': [{'url': at('/mark.svg')}]})
        self.assertEqual((again['available'], same['/clip.mp4']['derivedAsset']['sha256']), (3, clip['derivedAsset']['sha256']))

    def test_a_file_that_an_interrupted_write_left_behind_is_replaced(self):
        survey = {'images': [{'url': self.origin + '/a.png'}], 'paint': [{'url': self.origin + '/mark.svg'}]}
        rows = self.collect(survey)[1]
        files = [self.root / rows['/a.png']['path'], self.root / rows['/mark.svg']['path'], self.root / rows['/mark.svg']['sourcePath']]
        whole = [file.read_bytes() for file in files]
        for file in files:
            file.write_bytes(file.read_bytes()[:10])
        self.collect(survey)
        self.assertEqual([file.read_bytes() for file in files], whole)
        # A write that fails leaves nothing under the final name.
        files[0].unlink()
        with patch('os.fsync', side_effect=OSError(28, 'No space left on device')), self.assertRaises(OSError):
            self.collect(survey)
        self.assertFalse(files[0].exists())

    def test_a_clip_that_cannot_be_reduced_keeps_its_reason(self):
        clip = lambda: self.collect({'videos': [{'url': self.origin + '/clip.mp4'}]})[1]['/clip.mp4']
        row = clip()
        self.assertEqual((row['videoMetadata']['reason'], row['derivativeStatus']['reason'], row['fallbackStatus']['reason']), ('ffprobe not installed', 'ffmpeg not installed', 'ffmpeg not installed'))
        self.tools(audio=False)
        self.assertEqual(clip()['derivedAsset']['encoding']['audio'], 'source has no audio')
        for change, words in (({'width': 960}, 'exceeds width or duration'), ({'length': 3}, 'exceeds width or duration'), ({'length': 0}, 'exceeds width or duration')):
            self.tools(**change)
            self.assertIn(words, clip()['derivativeStatus']['reason'])
            self.assertEqual([*(self.root / 'files/derivatives').iterdir()], [], 'a refused clip is not left behind')
        self.tools(frame=b'not a picture')
        self.assertIn('could not extract frame', clip()['fallbackStatus']['reason'])
        self.tool('ffmpeg', 'exit 1\n')
        self.assertIn('could not produce bounded MP4', clip()['derivativeStatus']['reason'])
        self.tools()
        self.tool('ffprobe', 'for file; do :; done\ncase "$file" in *derivatives*) exit 1;; esac\n' + (self.bin / 'ffprobe').read_text())
        self.assertIn('failed input contract', clip()['derivativeStatus']['reason'])
        self.tool('ffprobe', 'exit 1\n')
        row = clip()
        self.assertIn('CalledProcessError', row['videoMetadata']['reason'])
        self.assertEqual(row['derivativeStatus']['reason'], 'source video metadata unavailable')

    def test_a_clip_that_cannot_be_reduced_does_not_lose_the_other_media(self):
        both = {'images': [{'url': self.origin + '/a.png'}], 'videos': [{'url': self.origin + '/clip.webm'}]}
        self.tools()
        # A recording that was written as a stream has no length in its file.
        self.tool('ffprobe', (self.bin / 'ffprobe').read_text().replace('w=1920; d=2', 'w=1920; d='))
        rows = self.collect(both)[1]
        self.assertEqual((rows['/a.png']['status'], rows['/clip.webm']['derivativeStatus']['reason']), ('available', 'video has no stored duration'))
        self.tools()
        self.tool('ffmpeg', 'exec sleep 60\n')
        run = subprocess.run
        with patch('subprocess.run', lambda command, **options: run(command, **{**options, **({'timeout': .1} if 'ffmpeg' in command[0] else {})})):
            rows = self.collect(both)[1]
        self.assertEqual((rows['/a.png']['status'], rows['/clip.webm']['derivativeStatus']['reason'], rows['/clip.webm']['fallbackStatus']['reason']),
                         ('available', 'ffmpeg could not produce bounded MP4 within 120 seconds', 'ffmpeg could not extract frame at 0.5 seconds within 45 seconds'))

    def test_command(self):
        (self.root / 'survey.json').write_text(json.dumps({'origin': 'https://a.example', 'images': []}))
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/web_design_media.py'), '--survey', self.root / 'survey.json', '--out-dir', self.root / 'files', '--index', self.root / 'index.json'],
                              capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(done.stdout), {'requests': 0, 'available': 0, 'unavailable': 0, 'index': str(self.root / 'index.json')})
        self.assertEqual(json.loads((self.root / 'index.json').read_bytes()), {'schema': media.CAPTURE_INDEX_SCHEMA, 'assets': []})


if __name__ == '__main__':
    unittest.main()
