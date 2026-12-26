"""What a web graph may not say: each row changes one value of a valid graph and names the answer."""
import base64
from contextlib import contextmanager
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'tools')]

import test_web_design as fixtures
import web_design
import web_design_validation

PNG = fixtures.PNG_SAMPLE
MP4 = b'\0\0\0\x18ftypmp42' + bytes(8)
GONE = object()
BOX = {'x': 0, 'y': 0, 'width': 40, 'height': 20}
STOPS = [{'position': 0, 'color': '#000000'}, {'position': 1, 'color': '#ffffff'}]
SVG = '<svg xmlns="http://www.w3.org/2000/svg">%s</svg>'


def pin(path, mime, data=PNG):
    return {'path': path, 'sha256': hashlib.sha256(data).hexdigest(), 'mimeType': mime}


def graph():
    """One screen with one element of every kind that has rules of its own."""
    value = fixtures.graph()
    value['nodes'][0]['elements'] += [
        {'id': 'frame', 'kind': 'frame', 'path': [], 'box': BOX, 'paint': {}},
        {'id': 'photo', 'kind': 'image', 'path': ['frame'], 'box': BOX, 'asset': pin('a.png', 'image/png'), 'paint': {}},
        {'id': 'clip', 'kind': 'video', 'path': [], 'box': BOX, 'asset': pin('a.mp4', 'video/mp4', MP4), 'fallbackAsset': pin('a.png', 'image/png')},
        {'id': 'mark', 'kind': 'vector', 'path': [], 'box': BOX, 'svg': SVG % '<path d="M0 0"/>', 'paint': {}},
        {'id': 'button', 'kind': 'component', 'path': [], 'box': BOX, 'componentKey': 'button', 'text': {'characters': 'Go'}, 'props': {'labelBox': {'x': 2, 'y': 2, 'width': 30, 'height': 16}}},
    ]
    return value


def change(value, path, new):
    """A copy with one place set, or removed for ``GONE``. ``#frame`` finds an item by its id."""
    value = copy.deepcopy(value)
    at = value
    *steps, last = path.split('/') if isinstance(path, str) else path
    key = lambda place, step: next(index for index, item in enumerate(place) if item.get('id') == step[1:]) if step.startswith('#') else int(step) if isinstance(place, list) else step
    for step in steps:
        at = at[key(at, step)]
    if new is GONE:
        del at[key(at, last)]
    elif isinstance(at, list) and last == '+':
        at.append(new)
    else:
        at[key(at, last)] = new
    return value


@contextmanager
def limit(**values):
    small = {**web_design.WL, **values}
    with mock.patch.object(web_design, 'WL', small), mock.patch.object(web_design_validation, 'WL', small):
        yield


def joined(screens, observations, join):
    """The graph that a join writes from these screens and observations."""
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / 'state.png').write_bytes(PNG)
        (folder / 'screens.json').write_text(json.dumps(screens))
        (folder / 'seen.json').write_text(json.dumps(observations))
        join(folder / 'screens.json', folder / 'seen.json', folder / 'out.json')
        return json.loads((folder / 'out.json').read_bytes())


class GraphCase(unittest.TestCase):
    def table(self, base, prefix, rows):
        web_design.validate_graph(base)
        for path, new, words in rows:
            with self.subTest(path=path, value='removed' if new is GONE else str(new)[:80]), self.assertRaisesRegex(ValueError, words):
                web_design.validate_graph(change(base, prefix + path, new))


class GraphRefusalTest(GraphCase):
    def test_graph_and_nodes(self):
        self.table(graph(), '', [
            ('version', 2, 'Invalid canonical graph'), ('title', ' ', 'stable id required'), ('id', 'Has Spaces', 'stable id required'), ('extra', 1, 'stable id required'),
            ('nodes', [], 'Bounded canonical graph'), ('nodes/+', {'id': 'x' * 161, 'type': 'reference', 'title': 'T', 'status': 'planned'}, 'stable ID, type and title'),
            ('edges', [{'from': 'WEB-home', 'to': 'WEB-home', 'type': 'x', 'why': 1}], 'declared node IDs'), ('auto_layout_grids', 'yes', 'must be boolean'), ('component_library_section', 1, 'must be boolean'),
            ('specification_locale', 'fr', 'ko, en or ja'), ('annotation_authority', ' ', 'non-empty string or object'), ('nodes/0/id', 'home', 'one to 256 WEB screen'),
        ])
        for path, new in (('specification_locale', 'ko'), ('annotation_authority', {'team': 'design'}), ('nodes/0/annotation_authority', 'Design'), ('nodes/0/annotation', {}), ('nodes/0/purpose', 'Welcome')):
            web_design.validate_graph(change(graph(), path, new))

    def test_screens(self):
        self.table(graph(), 'nodes/0/', [
            ('extra', 1, 'Unsupported WEB screen'), ('purpose', ' ', 'semantic field: purpose'), ('annotation', 'text', 'annotation must be an object'), ('annotation_authority', 3, 'annotation_authority must be'),
            ('layout/width', 0, 'actual viewport dimensions'), ('layout/height', float('inf'), 'actual viewport dimensions'), ('layout/background', 'white', 'Hex screen background'),
            ('layout/explicit_mode', ' ', 'explicit_mode'), ('elements', {}, 'element list required'),
            ('layout/layoutGrids', {}, 'at most 8 grids'), ('layout/layoutGrids', ['GRID'], 'layoutGrids pattern'), ('layout/layoutGrids', [{'pattern': 'DOTS'}], 'layoutGrids pattern'),
            ('layout/layoutGrids', [{'pattern': 'grid', 'sectionSize': 0}], 'sectionSize'), ('layout/layoutGrids', [{'pattern': 'COLUMNS', 'count': 0}], 'COLUMNS/ROWS'),
            ('layout/layoutGrids', [{'pattern': 'ROWS', 'count': 2, 'offset': -1}], 'COLUMNS/ROWS'),
        ])
        web_design.validate_graph(change(graph(), 'nodes/0/layout/layoutGrids', [{'pattern': 'GRID'}, {'pattern': 'COLUMNS', 'count': 12, 'gutterSize': 0}]))

    def test_elements(self):
        self.table(graph(), 'nodes/0/elements/', [
            ('#frame/kind', 'div', 'Stable typed element id'), ('#frame/id', '', 'Stable typed element id'), ('#mark/id', 'clip', 'Duplicate screen element'), ('#frame/name', 'n' * 101, 'Layer name'),
            ('#button/componentKey', '', 'family keys'), ('#photo/componentKey', 'a key', 'family keys'), ('#frame/componentKey', 'key', 'family keys'), ('#photo/clipsContent', True, 'Only frames can clip'),
            ('#photo/path', ['frame', ''], 'ancestor path'), ('#photo/path', ['clip'], 'existing ancestor frame'), ('#frame/path', ['frame'], 'existing ancestor frame'),
            ('#frame/box', {'x': 0}, 'element bounds'), ('#frame/box/x', float('nan'), 'element bounds'), ('#frame/box/width', -1, 'element bounds'),
            ('#button/props/labelBox/width', 60, 'labelBox must fit'), ('#button/props/labelBox/x', -1, 'labelBox must fit'), ('#frame/props', {'labelBox': BOX}, 'labelBox must fit'),
            ('#heading/text', GONE, 'text characters required'), ('#heading/text/characters', 'x' * 10_001, 'text characters required'), ('#photo/componentKey', 'family', 'must repeat once per screen'),
        ])
        web_design.validate_graph(change(graph(), 'nodes/0/elements/#button/props', []))

    def test_text(self):
        fade = {'angle': 90, 'stops': STOPS}
        plain = change(graph(), 'nodes/0/elements/#heading/text/color', GONE)
        self.table(graph(), 'nodes/0/elements/', [
            ('#heading/text/wrap', 1, 'text fields'), ('#heading/text/characters', 5, 'Text characters required'), ('#heading/text/breakBefore', 'page', 'text break'), ('#button/text/breakBefore', 'none', 'text break'),
            ('#heading/text/fontSize', '32', 'Finite text fontSize'), ('#heading/text/lineHeight', float('inf'), 'Finite text lineHeight'), ('#heading/text/color', 'red', 'literal hex color'),
            ('#heading/text/paintApproximation', 'average', 'paint approximation'), ('#heading/text/linearGradient', fade, 'cannot mix'),
        ])
        self.table(plain, 'nodes/0/elements/#heading/text/', [
            ('paintApproximation', 'first-gradient-stop', 'visible representative color'), ('linearGradient', {'angle': 'down', 'stops': STOPS}, 'finite angle'), ('linearGradient', {'angle': 0, 'stops': STOPS[:1]}, 'two to sixteen'),
            ('linearGradient', {'angle': 0, 'stops': STOPS[::-1]}, 'sorted normalized'), ('linearGradient', {'angle': 0, 'stops': [STOPS[0], {'position': 1, 'color': 'white'}]}, 'sorted normalized'),
        ])
        web_design.validate_graph(change(plain, 'nodes/0/elements/#heading/text/linearGradient', fade))
        with self.assertRaisesRegex(ValueError, 'requires two to sixteen stops'):
            web_design._validate_gradient_stops(None, 'A mask')

    def test_media(self):
        self.table(graph(), 'nodes/0/elements/', [
            ('#photo/objectFit', 'fill', 'objectFit'), ('#mark/svg', '<svg', 'Malformed'), ('#photo/asset/path', '../a.png', 'hash-pinned local raster'), ('#photo/asset/path', '/a.png', 'hash-pinned local raster'),
            ('#photo/asset/mimeType', 'image/gif', 'hash-pinned local raster'), ('#photo/asset/sha256', 'abc', 'hash-pinned local raster'), ('#clip/asset/mimeType', 'video/quicktime', 'MP4/WebM'), ('#clip/fallbackAsset', GONE, 'raster fallback'),
            ('#photo/objectFit', 'tile', 'tile with a scale'), ('#photo/tileScale', .5, 'tile with a scale'), ('#photo/turn', [1, 0, 0], 'turn'), ('#frame/turn', [0, 1, -1, 0], 'turn'),
        ])
        tiled = change(change(graph(), 'nodes/0/elements/#photo/objectFit', 'tile'), 'nodes/0/elements/#photo/tileScale', .5)
        web_design.validate_graph(change(tiled, 'nodes/0/elements/#photo/turn', [0, 1, -1, 0]))
        with self.assertRaisesRegex(ValueError, 'loaded from pinned local paths'):
            web_design.validate_graph(graph(), require_embedded=True)

    def test_paint(self):
        dark = [{'name': 'brightness', 'value': 0}]
        fade = {'angle': 90, 'stops': STOPS}
        shadow = {'type': 'DROP_SHADOW', 'x': 0, 'y': 1, 'blur': 2, 'spread': 0, 'color': '#000000'}
        layer = {'kind': 'radial', 'centerX': .5, 'centerY': .5, 'stops': STOPS}
        masks = lambda *layers, **more: {'alphaMaskComposite': 'intersect', 'alphaMasks': list(layers), **more}
        self.table(graph(), 'nodes/0/elements/', [
            ('#frame/paint', {'shadow': 1}, 'paint fields'), ('#frame/paint', {'background': 'red'}, 'literal hex'), ('#frame/paint', {'opacity': 2}, 'bounded opacity'), ('#frame/paint', {'borderRadius': -1}, 'bounded borderRadius'),
            ('#frame/paint', {'cssFilter': dark}, 'filter chain required on media'), ('#photo/paint', {'cssFilter': []}, 'filter chain required on media'), ('#photo/paint', {'cssFilter': [{'name': 'blur', 'value': 1}]}, 'known operation'),
            ('#photo/paint', {'cssFilter': [{'name': 'hue-rotate', 'value': 'far'}]}, 'finite and bounded'), ('#photo/paint', {'cssFilter': [{'name': 'sepia', 'value': 2}]}, 'between zero and one'),
            ('#photo/paint', {'cssFilter': [{'name': 'contrast', 'value': -1}]}, 'cannot be negative'), ('#mark/paint', {'svgSilhouetteColor': '#000000'}, 'brightness-zero'), ('#photo/paint', {'cssFilter': dark, 'svgSilhouetteColor': '#000000'}, 'brightness-zero'),
            ('#frame/paint', {'radialGradient': {'centerX': 2, 'centerY': 0, 'stops': STOPS}}, 'normalized center'), ('#frame/paint', {'radialGradient': {'centerX': 0, 'centerY': 0, 'radiusX': 0, 'radiusY': 1, 'stops': STOPS}}, 'radi'),
            ('#frame/paint', {'blendMode': 'DISSOLVE'}, 'blend'), ('#frame/paint', {'effects': [shadow] * 9}, 'At most eight'), ('#frame/paint', {'effects': [{'type': 'GLOW'}]}, 'Unsupported native effect'),
            ('#frame/paint', {'effects': [{'type': 'LAYER_BLUR', 'radius': 101}]}, 'between 0 and 100'), ('#frame/paint', {'effects': [{**shadow, 'blur': -1}]}, 'Shadow needs'), ('#frame/paint', {'effects': [{**shadow, 'color': 'black'}]}, 'Shadow needs'),
            ('#frame/paint', {'alphaMask': {**fade, 'angle': 45}}, '90 or 180'), ('#frame/paint', {'alphaMaskComposite': 'intersect'}, 'requires mask layers'), ('#frame/paint', masks(), 'one to eight'), ('#frame/paint', masks({**layer, 'kind': 'conic'}), 'linear or radial'),
            ('#frame/paint', masks({**layer, 'angle': 90}), 'stops and geometry'), ('#frame/paint', masks({'kind': 'linear', 'angle': 45, 'stops': STOPS}), '90 or 180 degrees'), ('#frame/paint', masks({**layer, 'centerX': 2}), 'center must be normalized'),
        ])
        for where, paint in (('#mark', {'cssFilter': dark, 'svgSilhouetteColor': '#112233'}), ('#photo', {'cssFilter': [{'name': 'sepia', 'value': 1}]}), ('#frame', {'alphaMask': fade, 'effects': [shadow, {'type': 'BACKGROUND_BLUR', 'radius': 4}],
                                                                                                                                                      'blendMode': 'MULTIPLY', 'radialGradient': {'centerX': 0, 'centerY': 1, 'radiusX': 2, 'radiusY': .5, 'stops': STOPS}})):
            web_design.validate_graph(change(graph(), f'nodes/0/elements/{where}/paint', paint))

    def test_layout_hints(self):
        base = change(graph(), 'nodes/0/elements/#frame/layoutHints', {
            'mode': 'GRID', 'direction': 'GRID', 'wrap': True, 'gridColumns': 2, 'gridRowCount': 1, 'primaryAxisAlignItems': 'MIN', 'counterAxisAlignItems': 'MAX', 'layoutSizingHorizontal': 'FILL',
            'gridColumnSizes': [{'type': 'FIXED', 'value': 20}, {'type': 'FLEX'}], 'padding': [0, 1, 2, 3], 'gap': 4, 'minWidth': 1})
        self.table(base, 'nodes/0/elements/#frame/layoutHints/', [
            ('mode', 'TABLE', 'layoutHints declaration'), ('other', 1, 'layoutHints declaration'), ('direction', 'UP', 'direction'), ('wrap', 'yes', 'wrap flag'), ('gridColumns', 0, 'gridColumns'), ('gridRowCount', 65, 'gridRowCount'),
            ('primaryAxisAlignItems', 'BASELINE', 'primaryAxisAlignItems'), ('counterAxisAlignItems', 'SPACE_BETWEEN', 'counterAxisAlignItems'), ('layoutSizingVertical', 'AUTO', 'layoutSizingVertical'), ('gridColumnSizes', [], 'gridColumnSizes'),
            ('gridRowSizes', [{'type': 'AUTO'}], 'gridRowSizes entry'), ('gridRowSizes', [{'type': 'FIXED', 'value': 0}], 'track value'), ('padding', [1, 2], 'padding'), ('gap', -1, 'gap'), ('minWidth', -1, 'minWidth'),
        ])
        with self.assertRaisesRegex(ValueError, 'layoutHints declaration'):
            web_design.validate_graph(change(graph(), 'nodes/0/elements/#photo/layoutHints', {'mode': 'FLEX'}))

    def test_tokens(self):
        token = {'type': 'color', 'value': '#112233', 'scopes': ['FILL_COLOR'], 'valuesByMode': {'dark': '#ffffff'}}
        base = {**graph(), 'web_token_modes': ['light', 'dark'], 'web_tokens': {'--ink': token, '--gap': {'type': 'dimension', 'value': 4}, '--face': {'type': 'fontFamily', 'value': 'Inter'}}}
        self.table(base, '', [
            ('web_token_modes', ['dark', 'dark'], '1 to 16 unique'), ('web_token_modes', [], '1 to 16 unique'), ('web_tokens', [], 'at most 256'), ('web_tokens/ink', token, 'CSS custom properties'), ('web_tokens/--ink/type', 'shadow', 'Unsupported web_tokens type'),
            ('web_tokens/--ink/value', 'red', 'color value: --ink'), ('web_tokens/--gap/value', -1, 'numeric value: --gap'), ('web_tokens/--face/value', ' ', 'string value: --face'), ('web_tokens/--ink/scopes', [], 'scopes: --ink'),
            ('web_tokens/--ink/valuesByMode', {}, 'valuesByMode: --ink'), ('web_tokens/--ink/valuesByMode', {'night': '#000000'}, "mode 'night'"), ('web_tokens/--ink/valuesByMode/dark', 'red', r'--ink\[dark\]'), ('nodes/0/layout/explicit_mode', 'night', 'explicit_mode'),
        ])
        web_design.validate_graph(change(base, 'nodes/0/layout/explicit_mode', 'dark'))

    def test_coverage(self):
        base = change(graph(), 'nodes/0/coverage', {'requestedExtent': 'document', 'extent': 'viewport', 'width': 390, 'height': 844, 'documentHeight': 2000, 'complete': False, 'reasons': ['long page'],
                                                   'lastText': {'elementId': 'heading', 'bottom': 88}, 'omissions': [{'elementId': 'x', 'reason': 'hidden'}]})
        self.table(base, 'nodes/0/coverage/', [
            ('complete', True, 'reasons it is partial'), ('height', 800, 'reasons it is partial'), ('extent', 'page', 'reasons it is partial'), ('lastText/elementId', 'gone', 'captured element'), ('omissions', [{'elementId': 'x', 'reason': ''}], 'bounded reason')])


class InteractionRefusalTest(GraphCase):
    """The states and clicks that were seen in the browser."""

    def test_tabs(self):
        base = joined(fixtures.tab_screens(), fixtures.tab_observations(), web_design.join_tab_observations)
        self.table(base, 'tabs/', [
            ('frameKey', 'a key', 'stable frame key'), ('source/dpr', 0, 'Tabs source must pin'), ('source/url', 'file:///a', 'Tabs source must pin'), ('states', [], 'two to sixteen observed panel'), ('states/1/index', 5, 'unique screens'),
            ('states/1/contentSha256', 'a' * 64, 'unique screens'), ('states/1/capture', {'path': ''}, 'unique screens'), ('initialState', 'tab-9', 'initial state'), ('transitions', [], 'bounded list'), ('transitions/0/trigger', 'hover', 'observed clicks'),
            ('transitions/0/controlElementId', 's1-code', 'captured frame inside'), ('transitions/+', {**base['tabs']['transitions'][0], 'id': 'edge-9'}, 'only one observed destination'), ('source/viewport/height', 800, 'match the browser viewport'),
            ('source/viewport/width', 1500, 'match the browser viewport')])
        with self.assertRaisesRegex(ValueError, 'initial state or an observed destination'):
            web_design.validate_graph(change(base, 'tabs/transitions/0', GONE))
        both = {**base, 'disclosure': {}}
        with self.assertRaisesRegex(ValueError, 'at most one observed interaction'):
            web_design.validate_graph(both)
        tall = change(change(base, 'nodes/0/layout/height', 3000), 'nodes/0/coverage', {'requestedExtent': 'document', 'extent': 'document', 'width': 1425, 'height': 3000, 'documentHeight': 3000, 'complete': True, 'reasons': [], 'lastText': None})
        web_design.validate_graph(tall)

    def test_disclosure(self):
        base = joined(fixtures.disclosure_screens(), fixtures.disclosure_observations(), web_design.join_disclosure_observations)
        self.table(base, 'disclosure/', [
            ('mode', 'multiple', 'single-collapsible mode'), ('items', ['One'], 'unique bounded item labels'), ('states', [], 'two to sixteen observed states'), ('states/1/index', 0, 'unique screens'), ('states/0/answerSha256', 'a' * 64, 'cannot carry'),
            ('states/1/expandedItem', 'Other', 'declared item label'), ('initialState', 'none', 'initial state'), ('transitions', [], 'bounded list'), ('transitions/0/observed', False, 'observed clicks'), ('transitions/0/action', 'close', 'autoClosedItem must match'),
            ('transitions/0/controlElementId', 's1-q1-label', 'captured frame inside'), ('transitions/+', {**base['disclosure']['transitions'][0], 'id': 'edge-9'}, 'at most one observed transition'), ('source/viewport/height', 901, 'match the browser viewport')])
        twice = change(change(base, 'disclosure/states/2/expandedItem', fixtures.FAQ_Q1), 'disclosure/states/2/label', fixtures.FAQ_Q1)
        with self.assertRaisesRegex(ValueError, 'cannot repeat an expanded item'):
            web_design.validate_graph(twice)

    def test_carousel(self):
        base = fixtures.carousel_graph()
        self.table(base, 'carousel/', [
            ('frameKey', '특징', 'frameKey requires'), ('label', ' ', '1 to 120 visible'), ('source/viewport', {}, 'Carousel source must pin'), ('states', [], 'two to sixteen ordered'), ('states/0/railBounds/width', -1, 'element bounds'), ('initialState', 'feature-9', 'wrap settings'),
            ('wrap/manual', 'yes', 'wrap settings'), ('transitions', [], 'explicit edge list'), ('transitions/0/trigger', 'tap', 'state/trigger endpoints'), ('transitions/0/observed', 1, 'must be boolean'), ('transitions/0/evidence', GONE, 'concrete evidence'),
            ('transitions/0/evidence', {'path': ''}, 'path and SHA-256 receipt'), ('transitions/0/observed', False, 'Inferred carousel'), ('transitions/+', {**base['carousel']['transitions'][0], 'id': 'again'}, 'at most one deterministic'),
            ('autoplay/enabled', False, 'disabled autoplay forbids'), ('controls', {'nextElementId': 'a', 'previousElementId': 'a'}, 'captured next/previous'), ('controls', {'nextElementId': 'a'}, 'matching transition edges'),
            ('states/0/screenId', 'WEB-other', 'exist in the canonical graph'), ('states/0/railBounds/width', 0, 'fit each captured screen'), ('states/0/railBounds/width', 400, 'fit each captured screen'), ('states/0/capture', {'path': 'a.png'}, 'capture pin')])
        manual = copy.deepcopy(base)
        for edge in manual['carousel']['transitions']:
            edge['trigger'] = {'swipe_left': 'next', 'swipe_right': 'previous'}.get(edge['trigger'], edge['trigger'])
        controls = {'nextElementId': 'next', 'previousElementId': 'previous'}
        with self.assertRaisesRegex(ValueError, 'require their captured controls'):
            web_design.validate_graph(manual)
        manual['carousel']['controls'] = controls
        with self.assertRaisesRegex(ValueError, 'captured in every state'):
            web_design.validate_graph(manual)
        for node in manual['nodes']:
            node['elements'] = [{'id': name, 'kind': 'frame', 'box': BOX} for name in controls.values()]
        web_design.validate_graph(manual)
        # Without a wrap, the first and the last state keep their place.
        ends = copy.deepcopy(base)
        ends['carousel']['wrap'] = {'manual': False, 'autoplay': False}
        for edge in ends['carousel']['transitions']:
            if (edge['from'], edge['trigger']) in {('feature-4', 'swipe_left'), ('feature-4', 'autoplay'), ('feature-1', 'swipe_right')}:
                edge['to'] = edge['from']
        web_design.validate_graph(ends)

    def test_evidence_files(self):
        base = fixtures.carousel_graph()
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            fixtures.write_carousel_evidence(folder)
            check = lambda value: web_design.validate_interaction_evidence(folder / 'graph.json', value)
            check(base)
            check(graph())
            for data, words in ((b'GIF89a', 'bounded PNG'), (None, 'missing or outside')):
                (folder / 'capture-1.png').unlink()
                if data:
                    (folder / 'capture-1.png').write_bytes(data)
                with self.assertRaisesRegex(ValueError, words):
                    check(base)
            fixtures.write_carousel_evidence(folder)
            with self.assertRaisesRegex(ValueError, 'SHA-256 changed'):
                check(change(base, 'carousel/states/0/capture/sha256', '0' * 64))
            with limit(maxPreviewBytes=len(PNG)):
                check(base)
            other = PNG[:-12] + fixtures.png_chunk(b'tEXt', b'a\0b') + PNG[-12:]
            (folder / 'capture-1.png').write_bytes(other)
            with limit(maxPreviewBytes=len(other) + 1), self.assertRaisesRegex(ValueError, '8 MB evidence limit'):
                check(change(base, 'carousel/states/0/capture/sha256', hashlib.sha256(other).hexdigest()))


class FolderCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def write(self, value, name='graph.json'):
        (self.root / name).write_text(json.dumps(value))
        return self.root / name


class JoinRefusalTest(FolderCase):
    def table(self, join, screens, seen, rows):
        (self.root / 'state.png').write_bytes(PNG)
        (self.root / 'screens.json').write_text(json.dumps(screens))
        for path, new, words in rows:
            (self.root / 'seen.json').write_text(json.dumps(change(seen, path, new)))
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, words):
                join(self.root / 'screens.json', self.root / 'seen.json', self.root / 'out.json')
            self.assertFalse((self.root / 'out.json').exists())

    def test_what_the_browser_did_not_show_is_refused(self):
        self.table(web_design.join_tab_observations, fixtures.tab_screens(), fixtures.tab_observations(), [
            ('schemaVersion', 2, 'tab observations are required'), ('states/1/id', 'WEB-tabs-1', 'distinct tab states'), ('tabs/initialState', 'WEB-x', 'initial tab state'), ('transitions/0/input', 'hover', 'clicks between known')])
        self.table(web_design.join_disclosure_observations, fixtures.disclosure_screens(), fixtures.disclosure_observations(), [
            ('note', 1, 'disclosure observations are required'), ('states/1/id', 'WEB-faq-1', 'distinct disclosure states'), ('disclosure/items', GONE, 'must declare frameKey'), ('disclosure/initialState', 'WEB-x', 'initial disclosure state'),
            ('states/0/capture', GONE, 'exact state, answer'), ('transitions/0/input', 'hover', 'clicks between known')])
        source = ROOT / 'tests/fixtures/web_carousel_synthetic'
        screens, seen = (json.loads((source / name).read_bytes()) for name in ('screens.json', 'observations.json'))
        self.table(web_design.join_carousel_observations, screens, seen, [
            ('schemaVersion', 2, 'carousel observations are required'), ('states/0/index', 7, 'declared state order'), ('transitions/0', 'next', 'must be an object'), ('transitions/0/observed', 'yes', 'as a boolean'), ('transitions/0/input', 'tap', 'supported input'),
            ('carousel/wrap', {'manual': True}, 'wrap behavior'), ('carousel/initialState', 'WEB-x', 'initial state'), ('carousel/autoplayEnabled', 'yes', 'must be boolean'), ('source/viewport/width', 2000, 'match the browser observation viewport')])
        self.table(web_design.join_carousel_observations, {**change(screens, 'nodes/0/id', 'WEB-renamed'), 'edges': []}, seen, [
            ('schemaVersion', 1, 'captured canonical WEB screen')])

    def test_files_that_do_not_belong_together_are_refused(self):
        screens, seen = fixtures.write_tab_inputs(self.root)
        join = web_design.join_tab_observations
        for path, value, words in ((screens, [], 'JSON objects'), (screens, {**fixtures.tab_screens(), 'tabs': None}, 'replace an existing')):
            path.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, words):
                join(screens, seen, self.root / 'out.json')
        fixtures.write_tab_inputs(self.root)
        with self.assertRaisesRegex(ValueError, 'regular local files'):
            join(self.root / 'none.json', seen, self.root / 'out.json')
        with self.assertRaisesRegex(ValueError, 'beside its browser evidence'):
            join(screens, seen, self.root / 'other/out.json')
        with limit(maxGraphBytes=10), self.assertRaisesRegex(ValueError, 'Bounded canonical graph'):
            join(screens, seen, self.root / 'out.json')


class PlanTest(FolderCase):
    def plan(self, value, **options):
        web_design.build_plan(self.write(value), 'FILE', '1:1', self.root / 'plan.json', **options)
        return json.loads((self.root / 'plan.json').read_bytes())['web_design']

    def test_a_plan_keeps_the_options_of_the_graph(self):
        web = self.plan({**graph(), 'auto_layout_grids': True, 'web_tokens': {'--gap': {'type': 'number', 'value': 4}}}, preview_width=400, readback_scope='screens', screen_ids=['WEB-home'])
        self.assertEqual((web['auto_layout_grids'], web['web_tokens']['--gap']['value'], web['preview_width'], web['readback_scope']), (True, 4, 400, 'screens'))

    def test_a_plan_that_would_lose_something_is_refused(self):
        many = graph()
        many['nodes'] += [{**fixtures.graph()['nodes'][0], 'id': f'WEB-{index}'} for index in range(16)]
        tabs = joined(fixtures.tab_screens(), fixtures.tab_observations(), web_design.join_tab_observations)
        faq = joined(fixtures.disclosure_screens(), fixtures.disclosure_observations(), web_design.join_disclosure_observations)
        for value, options, words in ((graph(), {'screen_ids': ['WEB-x']}, 'not in source graph: WEB-x'), (many, {}, 'at most sixteen'), (graph(), {'preview_width': 200}, 'between 360 and 480'), (graph(), {'readback_scope': 'file'}, 'readback scope'),
                                      (fixtures.carousel_graph(), {'screen_ids': ['WEB-saas-feature-1']}, 'every carousel state'), (tabs, {'screen_ids': ['WEB-tabs-1']}, 'every tab state'), (faq, {'screen_ids': ['WEB-faq-1']}, 'every disclosure state')):
            with self.subTest(words), self.assertRaisesRegex(ValueError, words):
                self.plan(value, **options)
        with self.assertRaisesRegex(ValueError, 'regular local file'):
            web_design.build_plan(self.root / 'none.json', 'FILE', '1:1', self.root / 'plan.json')
        with limit(maxGraphBytes=10), self.assertRaisesRegex(ValueError, 'Bounded source graph'):
            self.plan(graph())
        (self.root / 'link').symlink_to(self.root / 'real', target_is_directory=True)
        (self.root / 'real').mkdir()
        with self.assertRaisesRegex(ValueError, 'symlinked parent'):
            web_design.build_plan(self.write(graph()), 'FILE', '1:1', self.root / 'link/plan.json')

    def test_only_pinned_files_below_the_graph_are_embedded(self):
        (self.root / 'a.png').write_bytes(PNG)
        (self.root / 'a.mp4').write_bytes(MP4)
        web = lambda: {'source_graph_path': str(self.write(graph())), 'screens': copy.deepcopy(graph()['nodes'])}
        value = web()
        pins = web_design.embed_local_assets(value)
        self.assertEqual([Path(row['path']).name for row in pins], ['a.png', 'a.mp4', 'a.png'])
        self.assertEqual({base64.b64decode(text) for text in value['assets'].values()}, {PNG, MP4})
        with self.assertRaisesRegex(ValueError, '8 MB total'):
            web_design.embed_local_assets(web(), max_total=10)
        (self.root / 'a.png').write_bytes(PNG + b'x')
        with self.assertRaisesRegex(ValueError, 'hash or file signature'):
            web_design.embed_local_assets(web())
        (self.root / 'a.png').unlink()
        with self.assertRaisesRegex(ValueError, 'stay under the graph'):
            web_design.embed_local_assets(web())
        (self.root / 'a.png').symlink_to(self.root / 'a.mp4')
        with self.assertRaisesRegex(ValueError, 'symbolic link'):
            web_design.embed_local_assets(web())

    def test_an_svg_of_a_graph_follows_the_same_rules(self):
        clip = '<defs><clipPath id="c">%s</clipPath></defs>'
        fade = '<defs><linearGradient id="g"%s>%s</linearGradient></defs>'
        stop = '<stop offset="0"/>'
        for body, words in (
                ('<text>x</text>', 'element or text'), ('<g><defs/></g>', 'direct root'), ('<clipPath id="c"/>', 'clip paths need unique'), (clip % '<g/>', 'clip geometry'), (fade.replace(' id="g"', '') % ('', stop), 'gradients need unique'),
                (fade % (' gradientUnits="page"', stop), 'coordinate system'), (fade % (' xmlns:a="urn:a" a:gradientUnits="page"', stop), 'coordinate system'), (fade % ('', ''), 'thirty two stops'), ('<defs><path/></defs>', 'SVG definition'),
                (fade % ('', '<stop><stop/></stop>'), 'cannot have child'), ('<path clip-path="url(#c)"/>', 'local ID on a group'), ('<path fill="url(https://a.example)"/>', 'paint server'), ('<path style="x"/>', 'external SVG attribute'),
                ('<path fill-rule="odd"/>', 'evenodd or nonzero'), (fade % (' x1="far"', stop), 'outside bounded'), (fade % ('', '<stop offset="2"/>'), 'must be normalized'), (fade % ('', '<stop offset="120%"/>'), 'between zero and one'),
                (fade % ('', '<stop stop-opacity="2"/>'), 'opacity must be'), (fade % ('', '<stop stop-color="red"/>'), 'color must be literal'), ('<path fill="red"/>', 'literal hex'), ('<line fill="#000000"/>', 'line fill'), ('<g clip-path="url(#c)"/>', 'resolve locally')):
            with self.subTest(body), self.assertRaisesRegex(ValueError, words):
                web_design.validate_svg(SVG % body)
        for svg, words in ((None, 'Bounded standalone'), ('<!DOCTYPE svg><svg/>', 'Bounded standalone'), ('<g/>', 'root required')):
            with self.subTest(svg), self.assertRaisesRegex(ValueError, words):
                web_design.validate_svg(svg)
        self.assertFalse(web_design.image_signature(PNG, 'image/gif'))


class PreflightTest(FolderCase):
    def test_each_stage_says_what_it_waits_for(self):
        good, broken, many = self.write(graph()), self.root / 'broken.json', self.write([], 'list.json')
        broken.write_text('{')
        none, spec = self.root / 'none.json', self.write({}, 'spec.json')
        receipt = self.write({'screens': [1, 2]}, 'receipt.json')
        for stage, options, status in (
                ('capture', {}, 'not-provided'), ('capture', {'capture_path': none}, 'missing'), ('capture', {'capture_path': broken}, 'invalid'), ('capture', {'capture_path': good}, 'ready'),
                ('graph', {}, 'missing'), ('graph', {'graph_path': none}, 'missing'), ('graph', {'graph_path': broken}, 'invalid'), ('graph', {'graph_path': many}, 'invalid'), ('graph', {'graph_path': good}, 'ready'),
                ('apply', {}, 'missing'), ('apply', {'plan_path': good}, 'plan-ready-receipt-pending'), ('apply', {'receipt_path': none}, 'missing'), ('apply', {'receipt_path': broken}, 'invalid'), ('apply', {'receipt_path': many}, 'invalid'),
                ('apply', {'receipt_path': receipt, 'graph_path': many}, 'ready'), ('screen-spec', {}, 'missing'), ('screen-spec', {'screen_spec_path': none}, 'missing'), ('screen-spec', {'screen_spec_path': spec, 'graph_path': none}, 'ready')):
            with self.subTest(stage=stage, options=[*options.values()]):
                result = web_design.preflight(stage, **options)
                self.assertEqual((result['stages'][stage]['status'], result['ok'], bool(result['errors'])), (status, status not in ('missing', 'invalid'), status in ('missing', 'invalid')))
        with self.assertRaisesRegex(ValueError, 'stage must be one of'):
            web_design.preflight('later')

    def test_what_was_asked_and_what_arrived_are_compared(self):
        value = self.write({**fixtures.carousel_graph(), 'component_library_section': True})
        for receipt, wanted in (({}, ('missing', 'missing')), ({'section_node_id': '1:2', 'carousel': {'frame': '1:3'}}, ('present', 'wired'))):
            result = web_design.preflight('graph', graph_path=value, receipt_path=self.write(receipt, 'receipt.json'))
            self.assertEqual((result['section_node_status'], result['prototype_reactions_wired']), wanted)
        result = web_design.preflight('graph', graph_path=self.write(graph()))
        self.assertEqual((result['section_node_status'], result['prototype_reactions_wired']), ('not-requested', 'not-requested'))

    def test_command(self):
        good = self.write(graph())
        command = [sys.executable, '-B', str(ROOT / 'tools/web_design.py'), 'preflight', '--stage', 'graph']
        for more, code in (([], 2), (['--graph', good], 0)):
            done = subprocess.run([*command, *more], capture_output=True, text=True)
            self.assertEqual((done.returncode, json.loads(done.stdout)['ok']), (code, code == 0), done.stderr)
        # The rules also work when their module is the first one that is loaded.
        script = f'import json, sys; sys.path.insert(0, {str(ROOT / "tools")!r}); from web_design_validation import _box; _box({json.dumps(BOX)}); _box({{}})'
        done = subprocess.run([sys.executable, '-B', '-c', script], capture_output=True, text=True)
        self.assertIn('element bounds required', done.stderr)


if __name__ == '__main__':
    unittest.main()
