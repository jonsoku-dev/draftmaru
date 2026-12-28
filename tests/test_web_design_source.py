"""Exercise capture-to-graph admission with self-contained local input bytes."""

import base64
import contextlib
import hashlib
import io
import json
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zlib

from PIL import Image, ImageCms

LIMITED = str(Path(__file__).resolve().parent / 'helpers/limited_file_size.py')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import web_design
from web_design_source import bind_screens


class WebSourceTests(unittest.TestCase):
    def test_binds_only_explicit_local_bytes_and_keeps_paint_order(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def chunk(tag, data):
                return (
                    struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
                )

            raw = (
                b'\x89PNG\r\n\x1a\n'
                + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(b'\0\0\0\0'))
                + chunk(b'IEND', b'')
            )
            (root / 'pixel.png').write_bytes(raw)
            binding = dict(
                origin='http://localhost:8000',
                requestTarget='/pixel.png',
                path='pixel.png',
                sha256=hashlib.sha256(raw).hexdigest(),
                mimeType='image/png',
            )
            box = dict(x=0, y=0, width=20, height=20)
            element = {'id': 'frame', 'kind': 'frame', 'path': [], 'box': box}
            screen = {
                'id': 'WEB-page',
                'type': 'screen',
                'title': 'Page',
                'status': 'observed',
                'layout': {'width': 300, 'height': 200},
                'elements': [element],
            }
            image = {
                'id': 'photo',
                'path': ['frame'],
                'box': box,
                'paint': {},
                'requestTarget': '/pixel.png',
                'position': 1,
            }
            obs = {
                'screen': screen,
                'origin': binding['origin'],
                'pathname': '/',
                'observedAt': '2026-11-14T00:00:00Z',
                'extent': 'document',
                'viewport': {'width': 300, 'height': 200},
                'limitations': [],
                'images': [image, {**image, 'id': 'missing', 'requestTarget': '/missing.png'}],
            }
            capture = root / 'capture.json'
            capture.write_text(json.dumps(obs))
            index = root / 'index.json'
            index.write_text(json.dumps([binding]))
            graph = root / 'graph.json'
            bind_screens([capture], 'app', 'App', graph, index)
            nodes = json.loads(graph.read_bytes())['nodes']
            self.assertEqual([(row['id'], row['kind']) for row in nodes[0]['elements']], [('frame', 'frame'), ('photo', 'image'), ('missing', 'annotation')])
            self.assertEqual(nodes[0]['elements'][1]['asset']['sha256'], binding['sha256'])
            self.assertEqual(nodes[1]['omitted_images'], {'unbound local image': 1})
            with self.assertRaises(ValueError):
                bind_screens([capture], 'app', 'App', graph, index)
            (root / 'pixel.png').write_bytes(raw + b'changed')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                bind_screens([capture], 'app', 'App', root / 'stale.json', index)
            self.assertFalse((root / 'stale.json').exists())

    def test_bind_screens_merges_web_tokens_and_emits_senior_flags(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            capture = root / 'capture.json'
            capture.write_text(json.dumps({
                'origin': 'https://app.example.test',
                'pathname': '/',
                'observedAt': '2026-12-19T00:00:00Z',
                'extent': 'document',
                'viewport': {'width': 1280, 'height': 800},
                'limitations': [],
                'images': [],
                'web_tokens': {'--color-brand': {'type': 'color', 'value': '#112233'}},
                'screen': {
                    'id': 'WEB-HOME',
                    'type': 'screen',
                    'title': 'Home',
                    'status': 'observed',
                    'layout': {'width': 1280, 'height': 800},
                    'elements': [{'id': 'hero', 'kind': 'frame', 'box': {'x': 0, 'y': 0, 'width': 400, 'height': 120}, 'paint': {}, 'path': []}],
                },
            }))
            out = root / 'graph.json'
            bind_screens([capture], 'web-senior', 'Senior', out, auto_layout_grids=True, component_library_section=True)
            doc = json.loads(out.read_bytes())
            self.assertEqual(doc['web_tokens']['--color-brand']['value'], '#112233')
            self.assertTrue(doc['auto_layout_grids'])
            self.assertTrue(doc['component_library_section'])


def png(gray=0):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(bytes([0, gray, gray, gray]))) + chunk(b'IEND', b'')


ORIGIN = 'http://localhost:8000'
CDN = 'https://cdn.example/a.png'
MP4 = b'\0\0\0\x18ftypmp42' + bytes(8)
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><path fill="#ff0000" d="M0 0"/></svg>'
BOX = {'x': 0, 'y': 0, 'width': 20, 'height': 20}


class BindTest(unittest.TestCase):
    """One picture of a captured page and what the media index knows about it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def file(self, name, data, mime='image/png'):
        (self.root / name).write_bytes(data)
        return {'path': name, 'sha256': hashlib.sha256(data).hexdigest(), 'mimeType': mime, 'status': 'available'}

    def capture(self, *images, **fields):
        return {'screen': {'id': 'WEB-page', 'type': 'screen', 'title': 'Page', 'status': 'observed', 'layout': {'width': 300, 'height': 200}, 'elements': []}, 'origin': ORIGIN, 'pathname': '/', 'observedAt': 'now',
                'extent': 'viewport', 'viewport': {'width': 300, 'height': 200}, 'limitations': [], 'images': [{'id': f'm{index}', 'path': [], 'box': BOX, 'paint': {}, 'position': 0, **image} for index, image in enumerate(images)], **fields}

    def bind(self, *captures, index=(), **options):
        """``(screen, observation)`` of the first capture in the written graph."""
        paths = []
        for number, value in enumerate(captures):
            paths.append(self.root / f'capture-{number}.json')
            paths[-1].write_text(json.dumps(value))
        (self.root / 'index.json').write_text(json.dumps({'assets': [{'origin': ORIGIN, **row} for row in index]} if isinstance(index, (list, tuple)) else index))
        out = self.root / 'graph.json'
        out.unlink(missing_ok=True)
        bind_screens(paths, 'app', 'App', out, self.root / 'index.json', **options)
        return json.loads(out.read_bytes())['nodes'][:2]

    def refused(self, words, *captures, **options):
        with self.subTest(words), self.assertRaisesRegex(ValueError, words):
            self.bind(*captures, **options)
        self.assertFalse((self.root / 'graph.json').exists())

    def test_a_picture_that_is_not_there_is_counted_with_its_reason(self):
        page = self.file('page.html', b'<html>', 'text/html')
        broken = self.file('bad.svg', b'<svg', 'image/svg+xml')
        images = [{'requestTarget': ''}, {'requestTarget': '', 'mediaKind': 'video-poster'}, {'requestTarget': CDN}, {'requestTarget': '/gone.png'}, {'requestTarget': '/late.png'}, {'requestTarget': '/page'}, {'requestTarget': '/bad.svg'}]
        screen, seen = self.bind(self.capture(*images), index=[{'requestTarget': '/late.png', 'status': 'unavailable', 'reason': 'timed out'}, {'requestTarget': '/page', **page}, {'requestTarget': '/bad.svg', **broken}])
        # Each gap keeps its place and says why, so the marker in Figma can say it too.
        self.assertEqual({item['kind'] for item in screen['elements']}, {'annotation'})
        self.assertEqual(sorted(item['label'] for item in screen['elements']), sorted(key for key in seen['omitted_images'] if 'poster' not in key))
        self.assertEqual(seen['omitted_images'], {'media request unavailable': 1, 'video poster absent; generated frame fallback is used': 1, 'unbound external media': 1, 'unbound local image': 1,
                                                  'unavailable media: timed out': 1, 'unsupported media type or signature': 1, 'unsupported SVG media': 1})

    def test_an_absolute_address_of_the_page_finds_its_relative_entry(self):
        asset = self.file('a.png', png())
        screen, seen = self.bind(self.capture({'requestTarget': ORIGIN + '/a.png?v=2'}, {'requestTarget': CDN}), index=[{'requestTarget': '/a.png?v=2', **asset}, {
            'requestTarget': CDN, 'fetchUrl': CDN, 'fetchStatus': 200, **asset, 'sourcePath': 'a.png', 'sourceSha256': asset['sha256']}])
        self.assertEqual([item['asset']['path'] for item in screen['elements']], ['a.png', 'a.png'])
        self.assertEqual([row.get('sourcePath') for row in seen['bound_media'] if row['requestTarget'] == CDN], ['a.png'])

    def test_a_picture_in_the_page_is_known_by_its_bytes(self):
        jpeg, gif = b'\xff\xd8\xff\xe0' + bytes(8), b'GIF89a' + bytes(8)
        rows = [('image/jpg', jpeg, 'image/jpeg'), ('image/jpeg', png(), 'image/png'), ('', png(), 'image/png'), ('image/gif', gif, None), ('image/png', gif, None), ('image/svg+xml', png(), None), ('image/svg+xml', SVG, 'vector')]
        screen, _seen = self.bind(self.capture(*({'requestTarget': f'data:{mime};base64,{base64.b64encode(data).decode()}'} for mime, data, _want in rows)))
        self.assertEqual([item['asset']['mimeType'] if item['kind'] == 'image' else None if item['kind'] == 'annotation' else item['kind'] for item in screen['elements']], [want for _mime, _data, want in rows])
        refused = ('data:image/png', 'data:image/png;base64,***')
        self.assertEqual(self.bind(self.capture(*({'requestTarget': url} for url in refused)))[1]['omitted_images'], {'unavailable media: unsupported data URL': 2})

    def test_a_turned_photo_keeps_its_turn(self):
        turned = {'requestTarget': '/a.png', 'turn': {'matrix': [0, 1, -1, 0, 0, 0], 'pivot': [5, 5]}}
        screen, seen = self.bind(self.capture(turned), index=[{'requestTarget': '/a.png', **self.file('a.png', png())}])
        self.assertEqual([(item['kind'], item['turn']) for item in screen['elements']], [('image', [0, 1, -1, 0])])
        self.assertEqual(seen['limitations'], [])

    def picture(self, kind, size, color=(1, 2, 3), noise=False, **options):
        image = Image.frombytes('RGB', size, random.Random(1).randbytes(size[0] * size[1] * 3)) if noise else Image.new('RGB', size, color)
        out = io.BytesIO()
        image.save(out, kind, **options)
        return out.getvalue()

    def size(self, element):
        with Image.open(self.root / element['asset']['path']) as image:
            return image.size

    def test_a_picture_that_figma_does_not_take_is_drawn_anew(self):
        gif = self.picture('GIF', (6, 4))
        rows = [('/a.avif', self.picture('AVIF', (60, 40)), 'image/avif', (60, 40)), ('/a.webp', self.picture('WEBP', (60, 40)), 'image/webp', (60, 40)), ('/b.gif', gif, 'image/gif', (6, 4)), ('/wide.png', self.picture('PNG', (5000, 10)), 'image/png', (4096, 8)),
                # A browser ignores a broken color profile, and so does the import.
                ('/profile.png', self.picture('PNG', (60, 40), icc_profile=b'broken'), 'image/png', (60, 40))]
        inline = 'data:image/gif;base64,' + base64.b64encode(gif).decode()
        screen, seen = self.bind(self.capture(*({'requestTarget': row[0], 'position': 0} for row in rows), {'requestTarget': inline}),
                                 index=[{'requestTarget': name, **self.file(name[1:], data, mime)} for name, data, mime, _ in rows])
        self.assertEqual(seen['omitted_images'], {})
        pictures = [(element['asset']['mimeType'], self.size(element)) for element in screen['elements']]
        self.assertEqual(pictures, [('image/jpeg', (60, 40)), ('image/jpeg', (60, 40)), ('image/png', (6, 4)), ('image/jpeg', (4096, 8)), ('image/jpeg', (60, 40)), ('image/png', (6, 4))])

    def test_a_page_with_many_photos_fits_into_one_import(self):
        photos = {f'/{name}.png': self.picture('PNG', (1100 + index, 1100), noise=True) for index, name in enumerate('abc')}
        self.assertGreater(sum(map(len, photos.values())), 8_000_000)
        screen, seen = self.bind(self.capture(*({'requestTarget': name, 'box': {'x': 0, 'y': 0, 'width': 300, 'height': 200}} for name in photos)),
                                 index=[{'requestTarget': name, **self.file(name[1:], data)} for name, data in photos.items()])
        self.assertIn('pictures made smaller to fit into one import', seen['limitations'])
        sizes = [self.size(element) for element in screen['elements']]
        self.assertTrue(all(width >= 600 for width, _ in sizes), sizes)
        web = {'source_graph_path': str(self.root / 'graph.json'), 'screens': [screen]}
        web_design.embed_local_assets(web)
        self.assertEqual(len(web['assets']), 3)

    def test_pictures_that_cannot_get_smaller_leave_the_page_whole(self):
        photos = {f'/{name}.png': self.picture('PNG', (1100 + index, 1100), noise=True) for index, name in enumerate('abc')}
        # In the first a part of the file has a wrong length. The second ends too early.
        no_size = {name: data[:33] + struct.pack('>I', 9) + data[37:] for name, data in photos.items()}
        no_pixels = {f'/{name}.jpg': self.picture('JPEG', (1700 + index, 1700), noise=True, quality=95)[:-1000] for index, name in enumerate('abc')}
        for case, files, mime, pillow in (('no Pillow', photos, 'image/png', mock.patch.dict(sys.modules, {'PIL': None})), ('no size', no_size, 'image/png', contextlib.nullcontext()),
                                          ('no pixels', no_pixels, 'image/jpeg', contextlib.nullcontext())):
            with self.subTest(case), pillow:
                screen, _seen = self.bind(self.capture(*({'requestTarget': name} for name in files)),
                                          index=[{'requestTarget': name, **self.file(name[1:], data, mime)} for name, data in files.items()])
                self.assertEqual([element['kind'] for element in screen['elements']], ['image', 'image', 'annotation'])
                self.assertIn('too large for one import', screen['elements'][2]['label'])

    def test_a_damaged_picture_costs_only_itself(self):
        photo = self.picture('AVIF', (60, 40), noise=True)
        files = {'/short.avif': photo[:-3], '/size.avif': photo.replace(b'av01', b'none'), '/whole.avif': photo}
        screen, _seen = self.bind(self.capture(*({'requestTarget': name, 'position': 0} for name in files)),
                                  index=[{'requestTarget': name, **self.file(name[1:], data, 'image/avif')} for name, data in files.items()])
        self.assertEqual([element['kind'] for element in screen['elements']], ['annotation', 'annotation', 'image'])

    def test_without_pillow_a_picture_that_figma_does_not_take_leaves_a_gap(self):
        with mock.patch.dict(sys.modules, {'PIL': None}):
            screen, _seen = self.bind(self.capture({'requestTarget': '/a.webp'}), index=[{'requestTarget': '/a.webp', **self.file('a.webp', b'RIFF0000WEBP', 'image/webp')}])
        self.assertEqual([(element['kind'], element['label']) for element in screen['elements']], [('annotation', 'unsupported media type or signature')])

    def test_a_phone_photo_arrives_upright_and_in_its_colors(self):
        # A profile in which red and green have changed places, so that a wrong color is easy to see.
        profile = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes().replace('sRGB'.encode('utf-16-be'), 'test'.encode('utf-16-be')))
        red_tag, green_tag = profile.index(b'rXYZ'), profile.index(b'gXYZ')
        profile[red_tag:red_tag + 4], profile[green_tag:green_tag + 4] = b'gXYZ', b'rXYZ'

        def photo(size, noise=False):
            """A photo as a phone stores it: lying on its side, with a note to turn it right. Its top edge shows red."""
            image = Image.open(io.BytesIO(self.picture('PNG', size, noise=noise)))
            image.paste('lime', (0, 0, size[0] // 4, size[1]))
            note = Image.Exif()
            note[0x0112] = 6
            out = io.BytesIO()
            image.save(out, 'JPEG', exif=note, icc_profile=bytes(profile), quality=95)
            return out.getvalue()
        large, many = photo((4800, 1200)), {f'/{name}.jpg': photo((1500 + index, 1000), True) for index, name in enumerate('abcdefgh')}
        self.assertGreater(sum(map(len, many.values())), 8_000_000)
        box = {'x': 0, 'y': 0, 'width': 300, 'height': 450}
        for files, side in (({'/large.jpg': large}, (1024, 4096)), ({'/small.jpg': photo((900, 600))}, (600, 900)), (many, None)):
            (self.root / 'graph.json').unlink(missing_ok=True)
            screen, _seen = self.bind(self.capture(*({'requestTarget': name, 'box': box} for name in files)),
                                      index=[{'requestTarget': name, **self.file(name[1:], data, 'image/jpeg')} for name, data in files.items()])
            drawn = [element['asset']['path'] for element in screen['elements'] if 'picture-' in element['asset']['path']]
            with Image.open(self.root / drawn[0]) as image:
                self.assertGreater(image.height, image.width)
                self.assertEqual(image.size, side or image.size)
                self.assertGreaterEqual(image.width, 300)
                self.assertEqual((image.getexif().get(0x0112), image.info.get('icc_profile')), (None, None))
                red, green, _blue = image.convert('RGB').getpixel((image.width // 2, image.height // 10))
                self.assertTrue(red > 200 and green < 60, (red, green))

    def test_a_filter_that_cannot_be_drawn_is_a_limitation(self):
        dark = {'cssFilter': [{'name': 'brightness', 'value': 0}]}
        index = [{'requestTarget': '/a.png', **self.file('a.png', png())}, {'requestTarget': '/a.svg', **self.file('a.svg', SVG, 'image/svg+xml')},
                 {'requestTarget': '/b.svg', **self.file('b.svg', SVG.replace(b'#ff0000', b'currentColor'), 'image/svg+xml')}]
        for target, paint, words, element in (('/a.png', dark, ['unsupported CSS filter on raster media'], 'image'), ('/a.svg', dark, ['unsupported CSS filter chain'], '#ff0000'),
                                              ('/a.svg', {**dark, 'svgSilhouetteColor': '#112233'}, [], '#112233'), ('/b.svg', {**dark, 'svgSilhouetteColor': '#112233'}, ['unsupported CSS filter on SVG paint'], 'currentColor')):
            with self.subTest(target=target, paint=paint):
                screen, seen = self.bind(self.capture({'requestTarget': target, 'paint': paint}), index=index)
                self.assertEqual(seen['limitations'], words)
                self.assertIn(element, json.dumps(screen['elements'][0]))

    def clip(self, **fields):
        still = self.file('still.png', png())
        return {'requestTarget': '/clip.mp4', 'mediaKind': 'video', **self.file('clip.mp4', MP4, 'video/mp4'), 'derivedAsset': {**self.file('small.mp4', MP4 + b'0', 'video/mp4'), 'encoding': {'crf': 29}}, 'fallbackAsset': still, **fields}

    def test_a_clip_is_bound_with_its_still(self):
        poster = self.file('poster.png', png(9))
        image = {'requestTarget': '/clip.mp4', 'fallbackRequestTarget': '/poster.png'}
        for entry, still, notes in (({'requestTarget': '/poster.png', **poster}, 'poster.png', {}), ({'requestTarget': '/other.png', **poster}, 'still.png', {'video poster unavailable; generated frame fallback used': 1}),
                                    ({'requestTarget': '/poster.png', **poster, 'mimeType': 'image/svg+xml'}, 'still.png', {'unsupported video poster type; generated frame fallback used': 1})):
            screen, seen = self.bind(self.capture(image), index=[self.clip(), entry])
            self.assertEqual((screen['elements'][0]['kind'], screen['elements'][0]['asset']['path'], screen['elements'][0]['fallbackAsset']['path'], seen['omitted_images']), ('video', 'small.mp4', still, notes))
        url = 'https://cdn.example/clip.mp4'
        pin = self.bind(self.capture({'requestTarget': url}), index=[self.clip(requestTarget=url, fetchUrl=url, fetchStatus=200)])[1]['bound_media'][0]
        self.assertEqual((pin['sourceAsset']['path'], pin['asset']['path'], pin['fallbackAsset']['path'], pin['encoding']), ('clip.mp4', 'small.mp4', 'still.png', {'crf': 29}))

    def test_a_clip_without_all_its_files_is_left_out_or_refused(self):
        page = self.capture({'requestTarget': '/clip.mp4'})
        for fields, words in (({'mimeType': 'video/ogg'}, 'unsupported video signature'), ({'derivedAsset': {'status': 'unavailable'}}, 'video derivative unavailable'), ({'fallbackAsset': None}, 'video fallback unavailable')):
            screen, seen = self.bind(page, index=[self.clip(**fields)])
            self.assertEqual(([item['label'] for item in screen['elements']], seen['omitted_images']), ([words], {words: 1}))
        clip = self.clip()
        self.refused('derivative does not match', page, index=[{**clip, 'derivedAsset': {**clip['derivedAsset'], 'sha256': '0' * 64}}])
        self.refused('fallback does not match', page, index=[{**clip, 'fallbackAsset': {**clip['fallbackAsset'], 'sha256': '0' * 64}}])

    def test_an_entry_that_proves_nothing_is_refused(self):
        asset = self.file('a.png', png())
        entry = {'requestTarget': '/a.png', **asset}
        page = self.capture({'requestTarget': '/a.png'})
        self.refused('assets list', page, index={'assets': {}})
        self.refused('Ambiguous image binding', page, index=[entry, entry])
        self.refused('without credentials', page, index=[{**entry, 'requestTarget': 'https://me:pw@cdn.example/a.png'}])
        self.refused('without a fragment', self.capture({'requestTarget': '/a.png#x'}), index=[{**entry, 'requestTarget': '/a.png#x'}])
        self.refused('without a fragment', self.capture({'requestTarget': 'a.png'}), index=[{**entry, 'requestTarget': 'a.png'}])
        self.refused('stay inside the graph', page, index=[{**entry, 'path': '../a.png'}])
        self.refused('Original media bytes', page, index=[{**entry, 'sourcePath': 'a.png', 'sourceSha256': '0' * 64}])

    def canvas(self, **fields):
        data = 'data:image/png;base64,' + base64.b64encode(png()).decode()
        return {'id': 'c', 'path': [], 'box': BOX, 'paint': {}, 'position': 0, 'canvas': {'status': 'captured', 'dataUrl': data, 'width': 1, 'height': 1, **fields}}

    def test_a_canvas_must_be_a_whole_png(self):
        prefix = 'data:image/png;base64,'
        for url, words in ((None, 'must contain a PNG'), ('data:image/gif;base64,AA', 'must contain a PNG'), (prefix + 'A' * 10_700_000, '8 MB limit'), (prefix + '***', 'base64 is invalid'), (prefix + 'AAAA', 'invalid or exceeds')):
            self.refused(words, self.capture(canvases=[self.canvas(dataUrl=url)]))
        self.refused('must be a list', self.capture(canvases={}))
        page = self.capture(canvases=[self.canvas(originalDimensions={'width': 2, 'height': 2}), {**self.canvas(), 'id': 'd', 'canvas': None}])
        screen, seen = self.bind(page)
        self.assertEqual(screen['elements'][0]['originalCanvasDimensions'], {'width': 2, 'height': 2})
        self.assertEqual(seen['omitted_images'], {'canvas pixels unavailable: canvas pixels unavailable': 1})
        self.bind(page)
        (self.root / screen['elements'][0]['asset']['path']).write_bytes(b'other')
        with self.assertRaisesRegex(ValueError, 'different bytes'):
            self.bind(page)

    def test_captures_that_cannot_be_joined_are_refused(self):
        page = self.capture()
        self.refused('Duplicate captured screen', page, page)
        self.refused('retain ancestor paths', self.capture({'requestTarget': '/a.png', 'path': None}))
        other = self.capture(web_tokens={'--late': {'type': 'number', 'value': 1}, '--t0': {'type': 'number', 'value': 9}})
        other['screen'] = {**other['screen'], 'id': 'WEB-other'}
        coverage = {'requestedExtent': 'viewport', 'extent': 'viewport', 'width': 300, 'height': 200, 'documentHeight': 200, 'complete': True, 'reasons': [], 'lastText': None}
        screen, seen = self.bind(self.capture(coverage=coverage, web_tokens={f'--t{index}': {'type': 'number', 'value': 1} for index in range(256)}), other)
        self.assertEqual((screen['coverage'], seen['coverage']), (coverage, coverage))
        tokens = json.loads((self.root / 'graph.json').read_bytes())['web_tokens']
        self.assertEqual((len(tokens), tokens['--t0']['value'], '--late' in tokens), (256, 1, False))

    def test_command(self):
        (self.root / 'capture.json').write_text(json.dumps(self.capture()))
        command = [sys.executable, '-B', str(ROOT / 'tools/web_design_source.py'), '--capture', self.root / 'capture.json', '--id', 'app', '--title', 'App', '--out', self.root / 'graph.json']
        done = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(done.stdout), {'graph': str(self.root / 'graph.json'), 'sha256': hashlib.sha256((self.root / 'graph.json').read_bytes()).hexdigest(), 'screens': 1})
        done = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (2, 'web-design-source: Choose a new graph output; keep the original observation.\n'))

    def test_a_write_that_fails_leaves_nothing_and_the_same_command_works_again(self):
        picture = SVG.replace(b'M0 0', b'M0 0' + b'L1 1' * 200)
        (self.root / 'capture.json').write_text(json.dumps(self.capture({'requestTarget': 'data:image/svg+xml;base64,' + base64.b64encode(picture).decode()})))
        command = [sys.executable, '-B', str(ROOT / 'tools/web_design_source.py'), '--capture', self.root / 'capture.json', '--id', 'app', '--title', 'App', '--out', self.root / 'graph.json']
        written = lambda: sorted(path.name.split('-')[0] for path in self.root.rglob('*') if path.is_file())
        # A limit of the file size stands in for a full disk: first the picture does not fit, then the graph.
        for size, kept in ((500, ['capture.json']), (len(picture), ['capture.json', 'inline'])):
            done = subprocess.run([sys.executable, '-B', LIMITED, str(size), *command[2:]], capture_output=True, text=True)
            self.assertEqual((done.returncode, 'File too large' in done.stderr, written()), (2, True, kept))
        subprocess.run(command, capture_output=True, check=True)
        self.assertEqual(written(), ['capture.json', 'graph.json', 'inline'])


if __name__ == '__main__':
    unittest.main()
