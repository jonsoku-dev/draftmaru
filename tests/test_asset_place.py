import base64
import copy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from asset_place import prepare_place, validate_place


def png(width=1):
    def chunk(kind, data):
        return len(data).to_bytes(4, 'big') + kind + data + zlib.crc32(kind + data).to_bytes(4, 'big')

    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', width.to_bytes(4, 'big') + b'\0\0\0\1\x08\x00\0\0\0')
            + chunk(b'IDAT', zlib.compress(bytes(width + 1))) + chunk(b'IEND', b''))


def request(kind, path, data):
    return {'mode': 'place', 'items': [{
        'id': 'art', 'parent_id': '1:2',
        'before': {'parent': {'id': '1:2'}, 'children': [], 'target': None},
        'position': {'x': 12, 'y': 8, 'width': 20, 'height': 20},
        'source': {'kind': kind, 'path': path, 'sha256': hashlib.sha256(data).hexdigest()},
    }]}


class AssetPlaceTests(unittest.TestCase):
    def test_prepare_embeds_svg_png_and_jpeg_without_disclosing_path(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><rect width="20" height="20"/></svg>'
        jpeg = (ROOT / 'tests/fixtures/photo.jpg').read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            for kind, name, data in [('svg', 'icon.svg', svg), ('svg', 'short.svg', svg.replace(b'<rect', b'<rect fill="#fff"')), ('png', 'image.png', png()), ('jpeg', 'photo.jpg', jpeg)]:
                with self.subTest(kind=kind):
                    Path(directory, name).write_bytes(data)
                    plan = request(kind, name, data)
                    source = prepare_place(plan, directory)['items'][0]['source']
                    self.assertEqual(base64.b64decode(source['bytes_base64']), data)
                    self.assertNotIn('path', source)
                    self.assertEqual(plan['items'][0]['source']['path'], name)

    def test_rejects_active_svg_bad_raster_sizes_and_changed_bytes(self):
        cases = [
            ('svg', 'bad.svg', b'<svg><script>alert(1)</script></svg>', 'SVG'),
            ('svg', 'bad.svg', b'<svg xmlns:f="urn:foreign"><f:rect/></svg>', 'foreign'),
            ('svg', 'bad.svg', b'<svg><rect/>text</svg>', 'trailing text'),
            ('svg', 'bad.svg', b'<svg><image href="https://example.test/a.png"/></svg>', 'SVG'),
            ('png', 'bad.png', png(4097), '4096'),
            ('png', 'bad.png', png()[:-4], 'signature'),
            ('jpeg', 'bad.jpg', b'\xff\xd8\xff\xd9', 'signature'),
        ]
        with tempfile.TemporaryDirectory() as directory:
            for kind, name, data, message in cases:
                with self.subTest(name=name, message=message):
                    Path(directory, name).write_bytes(data)
                    with self.assertRaisesRegex(ValueError, message):
                        prepare_place(request(kind, name, data), directory)
            Path(directory, 'image.png').write_bytes(png())
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                prepare_place(request('png', 'image.png', b'old'), directory)

    def test_relative_path_and_symlink_boundaries(self):
        for invalid in ('../image.png', '/image.png', 'a//image.png', 'a/./image.png', '.ssh/image.png', 'a\\image.png'):
            with self.subTest(path=invalid), self.assertRaisesRegex(ValueError, 'safe relative path'):
                validate_place(request('png', invalid, png()))
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as elsewhere:
            path = Path(elsewhere, 'image.png')
            path.write_bytes(png())
            Path(directory, 'outside').symlink_to(elsewhere, target_is_directory=True)
            Path(directory, 'image.png').symlink_to(path)
            for relative in ('outside/image.png', 'image.png'):
                with self.subTest(path=relative), self.assertRaisesRegex(ValueError, 'symbolic links'):
                    prepare_place(request('png', relative, png()), directory)

    def test_find_link_normalizes_only_figma_design_and_file_urls(self):
        plan = {'mode': 'find', 'items': [{'id': 'link', 'url': 'https://www.figma.com/design/source/Buttons?node-id=3-4&m=dev'}]}
        prepared = prepare_place(plan, '.')
        self.assertEqual(prepared['items'], [{'id': 'link', 'file_key': 'source', 'node_id': '3:4'}])
        for invalid in ('https://figma.com.example.test/design/source?node-id=3-4',
                        'https://www.figma.com/board/source?node-id=3-4',
                        'https://www.figma.com/FILE/source?node-id=3-4',
                        'https://www.figma.com/file/source?node-id=3-4&node-id=5-6'):
            plan['items'][0]['url'] = invalid
            with self.subTest(url=invalid), self.assertRaises(ValueError):
                validate_place(plan)

    def test_replacement_and_set_variant_admission(self):
        plan = {'mode': 'place', 'items': [{
            'id': 'replace', 'parent_id': '1:2', 'target_id': '1:3',
            'before': {'parent': {'id': '1:2'}, 'children': [], 'target': {'id': '1:3', 'type': 'INSTANCE'}},
            'source': {'kind': 'component_set', 'key': 'published', 'name': 'Buttons', 'variant_key': 'primary',
                       'library': 'Design System', 'fingerprint': {'width': 80, 'height': 20, 'variant_properties': {}}},
            'properties': {'Label#1:4': 'Test'},
        }]}
        self.assertEqual(validate_place(plan), plan)
        plan['items'][0]['source'].pop('variant_key')
        with self.assertRaisesRegex(ValueError, 'variant key'):
            validate_place(plan)

    def assert_refused(self, base, cases):
        for message, change in cases:
            with self.subTest(message=message):
                plan = copy.deepcopy(base)
                changed = change(plan['items'][0])
                with self.assertRaisesRegex(ValueError, message):
                    validate_place(changed if isinstance(changed, dict) and 'mode' in changed else plan)

    def test_find_accepts_local_names_and_published_keys_only(self):
        for item in ({'id': 'a', 'name': 'Button'}, {'id': 'a', 'kind': 'component', 'key': 'published', 'library': 'Core'}):
            self.assertEqual(validate_place({'mode': 'find', 'items': [item]})['items'], [item])
        for item, message in (({'id': 'a'}, 'local name, Figma node link'), ({'id': 'a', 'url': 'https://www.figma.com/design/x y'}, 'Design node link'), ({'id': 'a', 'url': 'https://www.figma.com/design/x?node-id=top'}, 'needs a node-id'),
                              ({'id': 'a', 'kind': 'frame', 'key': 'k'}, 'exact published kind')):
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, message):
                validate_place({'mode': 'find', 'items': [item]})

    def test_inserts_need_exact_scope_snapshot_position_and_crop(self):
        base = request('png', 'image.png', png())
        cyclic = []
        cyclic.append(cyclic)
        item = base['items'][0]
        self.assert_refused(base, (
            ('one to thirty-two items', lambda i: {'mode': 'place', 'items': []}), ('unique stable IDs', lambda i: {'mode': 'place', 'items': [item, item]}), ('exact parent', lambda i: i.update(parent_id='parent')),
            ('before snapshot', lambda i: i.update(before={'parent': {'id': '9:9'}, 'children': [], 'target': None})), ('before snapshot', lambda i: i['before'].update(target={'id': '1:3'})),
            ('finite JSON', lambda i: i['before'].update(children=[float('nan')])), ('finite JSON', lambda i: i['before'].update(children=cyclic)),
            ('supported component, set', lambda i: i['source'].update(kind='gif')), ('bounded parent-relative', lambda i: i['position'].update(width=0)), ('bounded parent-relative', lambda i: i['position'].update(x=True)),
            ('non-singular', lambda i: i.update(crop=[[1, 0, 0], [1, 0, 0]])), ('non-singular', lambda i: i.update(crop=[[1, 0], [0, 1]])), ('property overrides', lambda i: i.update(properties={'Label': 'x'}))))
        item['crop'] = [[1, 0, 0], [0, 1, 0]]
        self.assertEqual(validate_place(base), base)
        self.assertEqual(validate_place({'mode': 'place', 'items': [{'id': 'read', 'parent_id': '1:2'}]})['items'][0]['id'], 'read')

    def test_replacements_keep_a_compatible_target_and_known_component(self):
        fingerprint = {'width': 80, 'height': 20, 'variant_properties': {'State': 'Default'}}
        base = {'mode': 'place', 'items': [{'id': 'swap', 'parent_id': '1:2', 'target_id': '1:3', 'before': {'parent': {'id': '1:2'}, 'children': [], 'target': {'id': '1:3', 'type': 'INSTANCE'}},
                                            'source': {'kind': 'component', 'key': 'published', 'name': 'Button', 'fingerprint': fingerprint}, 'properties': {'Icon#1:4': True}}]}
        self.assertEqual(validate_place(base), base)
        self.assert_refused(base, (
            ('compatible signed target', lambda i: i['before']['target'].update(type='FRAME')), ('compatible signed target', lambda i: i.update(position={'x': 0, 'y': 0, 'width': 1, 'height': 1})),
            ('Component fingerprint', lambda i: i['source']['fingerprint'].update(width=-1)), ('Component fingerprint', lambda i: i['source']['fingerprint'].update(variant_properties={'State': 1})),
            ('property overrides', lambda i: i['properties'].update({'Icon#1:4': 3})), ('One replacement per native target', lambda i: {'mode': 'place', 'items': [i, {**i, 'id': 'again'}]})))

    def test_damaged_image_files_are_refused(self):
        def jpeg(*segments, end=b'\xff\xd9'):
            return b'\xff\xd8' + b''.join(segments) + end
        size = b'\xff\xc0\x00\x09\x08' + (4).to_bytes(2, 'big') + (6).to_bytes(2, 'big') + b'\x01\x00'
        scan = b'\xff\xda\x00\x02'
        with tempfile.TemporaryDirectory() as directory:
            def prepare(kind, data):
                Path(directory, 'art.' + kind).write_bytes(data)
                return prepare_place(request(kind, 'art.' + kind, data), directory)
            good = jpeg(b'\xff\xe0\x00\x02', size, scan, b'pixels')
            self.assertEqual(base64.b64decode(prepare('jpeg', good)['items'][0]['source']['bytes_base64']), good)
            for data in (jpeg(size, scan, end=b''), jpeg(size), jpeg(size, b'\xff\xff\xff'), jpeg(size, b'\xff\xe0\x7f\xff'), jpeg(scan), jpeg(b'junk')):
                with self.subTest(data=data), self.assertRaisesRegex(ValueError, 'Raster signature'):
                    prepare('jpeg', data)
            with self.assertRaisesRegex(ValueError, 'SVG asset must be UTF-8'):
                prepare('svg', b'<svg>\xff</svg>')
            with self.assertRaisesRegex(ValueError, 'bounded non-empty regular file'):
                prepare('png', b'')


if __name__ == '__main__':
    unittest.main()
