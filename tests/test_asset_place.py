import base64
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
        jpeg = (ROOT / 'examples/regression-program/html/positive-assets/coffee.jpg').read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            for kind, name, data in [('svg', 'icon.svg', svg), ('png', 'image.png', png()), ('jpeg', 'photo.jpg', jpeg)]:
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


if __name__ == '__main__':
    unittest.main()
