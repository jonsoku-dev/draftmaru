"""Check the distributed, file-openable asset preview against its pinned authoring graph."""
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import asset_place


EXAMPLE = Path(__file__).resolve().parents[1] / 'examples/asset-exchange'


class Preview(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.images = []
        self.text = []
        self.feed(document)

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            self.images.append(dict(attrs)['src'])

    def handle_data(self, data):
        self.text.append(data.strip())


class AssetExampleProjectionTests(unittest.TestCase):
    def test_the_pictures_can_be_placed_in_figma(self):
        for path in sorted((EXAMPLE / 'assets').iterdir()):
            with self.subTest(path.name):
                asset_place._validate_bytes(path.suffix[1:], path.read_bytes())

    def test_pinned_graph_edits_rebuild_the_offline_cards_and_preserve_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'cards'
            shutil.copytree(EXAMPLE, root)
            page = root / 'index.html'
            mapping = root / 'cards.json'
            cards = json.loads(mapping.read_bytes())
            graph_file = root / cards['graph']['path']
            graph = json.loads(graph_file.read_bytes())
            originals = {row['path']: (root / row['path']).read_bytes() for row in cards['consumers']}
            for row in cards['consumers']:
                self.assertEqual(hashlib.sha256(originals[row['path']]).hexdigest(), row['baseline_sha256'])
            self.assertTrue((root / 'assets/checker.png').read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))
            self.assertIn('index.html', (root / 'README.md').read_text())

            def render(*flags):
                return subprocess.run([sys.executable, '-B', 'render.py', *flags], cwd=root,
                                      text=True, capture_output=True)

            self.assertEqual(render().returncode, 0)
            original = page.read_bytes()
            graph['title'] = 'A & B'
            title = graph['nodes'][0]['elements'][0]['text']
            title.update(characters='<New ridge>', color='#123456', fontSize=27)
            graph['nodes'][0]['layout']['background'] = '#ABCDEF'
            graph_file.write_text(json.dumps(graph))
            self.assertNotEqual(render('--write').returncode, 0)
            self.assertEqual(page.read_bytes(), original)
            cards['graph']['sha256'] = hashlib.sha256(graph_file.read_bytes()).hexdigest()
            mapping.write_text(json.dumps(cards))
            self.assertNotEqual(render().returncode, 0)
            self.assertEqual(page.read_bytes(), original)
            result = render('--write')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(render().returncode, 0)
            html = page.read_text()
            preview = Preview(html)
            self.assertIn('A & B', preview.text)
            self.assertIn('<New ridge>', preview.text)
            self.assertNotIn('Ridge walk', preview.text)
            self.assertIn('#123456', html)
            self.assertIn('#ABCDEF', html)
            self.assertIn('27px', html)
            self.assertEqual(preview.images, [row['path'] for row in cards['consumers']])
            self.assertEqual(originals, {path: (root / path).read_bytes() for path in originals})
