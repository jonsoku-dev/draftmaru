"""One layer that Figma cannot hold must not cost the rest of the page."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from web_design_source import bind_screens


def frame(name, x, y, width, height, path=(), **extra):
    return {'id': name, 'kind': 'frame', 'path': list(path), 'box': {'x': x, 'y': y, 'width': width, 'height': height}, 'paint': {}, **extra}


def vector(name, svg, **box):
    return {'id': name, 'kind': 'vector', 'path': [], 'box': {'x': 0, 'y': 0, 'width': 10, 'height': 10, **box}, 'svg': svg}


SVG = '<svg viewBox="0 0 10 10" width="10" height="10" xmlns="http://www.w3.org/2000/svg">%s</svg>'
COVERAGE = {'requestedExtent': 'viewport', 'extent': 'viewport', 'width': 1440, 'height': 900, 'documentHeight': 900,
            'complete': True, 'reasons': [], 'lastText': None}


class LimitTests(unittest.TestCase):
    def bind(self, elements, canvases=(), **coverage):
        capture = {'origin': 'http://localhost', 'pathname': '/', 'observedAt': '2026-01-01T00:00:00Z', 'extent': 'viewport',
                   'viewport': {'width': 1440, 'height': 900}, 'images': [], 'canvases': list(canvases), 'coverage': {**COVERAGE, **coverage},
                   'screen': {'id': 'WEB-a', 'type': 'screen', 'title': 'A', 'status': 'observed',
                              'layout': {'width': 1440, 'height': 900, 'background': '#ffffff'}, 'elements': elements}}
        with tempfile.TemporaryDirectory() as folder:
            source, out = Path(folder, 'capture.json'), Path(folder, 'graph.json')
            source.write_text(json.dumps(capture))
            result = bind_screens([source], 'a', 'A', out)
            nodes = json.loads(out.read_text())['nodes']
        return result, {e['id']: e for e in nodes[0]['elements']}, nodes[0]['coverage'], nodes[1]

    def test_a_decoration_far_past_the_limits_is_cut_outside_the_screen(self):
        tall = frame('tall', -719.06, -701124, 2878.13, 1403148)
        wide = frame('wide', -1097061.75, -89.96, 2195563.5, 1079.91)
        result, layers, coverage, evidence = self.bind([tall, frame('child', 20, 30, 100, 50, ['tall']), wide, frame('normal', 0, 0, 1440, 900)])
        self.assertEqual(list(layers), ['tall', 'child', 'wide', 'normal'])
        # The measured side that fits stays, and the cut side still covers the whole screen.
        self.assertEqual(layers['tall']['box'], {'x': -719.06, 'y': -4096, 'width': 2878.13, 'height': 900 + 2 * 4096})
        self.assertEqual(layers['wide']['box'], {'x': -4096, 'y': -89.96, 'width': 1440 + 2 * 4096, 'height': 1079.91})
        self.assertEqual([(row['screen'], row['elementId'], row['action']) for row in result['changed_layers']],
                         [('WEB-a', 'tall', 'cut'), ('WEB-a', 'wide', 'cut')])
        self.assertIn('2878x1403148 px at -719, -701124; the limit is 32768 px', result['changed_layers'][0]['reason'])
        self.assertTrue(any(line.startswith('tall cut outside the screen') for line in evidence['limitations']))
        self.assertTrue(coverage['complete'])

    def test_other_layers_past_the_limits_are_left_out_by_name(self):
        shape = SVG % '<path d="M0 0h1"/>'
        captured = {'id': 'pic', 'path': [], 'box': {'x': 0, 'y': 0, 'width': 5, 'height': 5}, 'position': 2, 'paint': {},
                    'canvas': {'status': 'unavailable', 'reason': 'x'}}
        _, layers, coverage, _ = self.bind([vector('huge', shape, width=99999), vector('kept', shape)],
                                          [captured, {**captured, 'id': 'far', 'box': {**captured['box'], 'x': 9999999}}], lastText={'elementId': 'huge', 'text': 'x', 'bottom': 5})
        # A picture without its pixels leaves a marker in its place. The huge layer has no place that Figma allows.
        self.assertEqual([(key, layer['kind']) for key, layer in layers.items()], [('kept', 'vector'), ('pic', 'annotation')])
        self.assertEqual([row['elementId'] for row in coverage['omissions']], ['huge', 'far'])
        self.assertIsNone(coverage['lastText'])
        self.assertEqual((coverage['complete'], coverage['reasons']), (False, ['unsupported content omitted']))

    def test_one_refused_svg_does_not_stop_the_page(self):
        _, layers, coverage, _ = self.bind([vector('bad', SVG % '<text>x</text>'), vector('good', SVG % '<path d="M0 0h1"/>')])
        self.assertEqual([(key, layer['kind']) for key, layer in layers.items()], [('bad', 'annotation'), ('good', 'vector')])
        self.assertIn('SVG refused', layers['bad']['label'])
        self.assertEqual(coverage['omissions'][0]['elementId'], 'bad')
        self.assertIn('SVG refused', coverage['omissions'][0]['reason'])

    def test_a_broken_box_is_still_refused_with_the_next_step(self):
        for width in (-5, None):
            with self.subTest(width), self.assertRaisesRegex(ValueError, 'capture it again'):
                self.bind([frame('bad', 0, 0, width, 10)])


if __name__ == '__main__':
    unittest.main()
