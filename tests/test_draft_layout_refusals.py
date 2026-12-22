"""What an author reads when a draft layout or its Figma readback is wrong; synthetic getters, no Figma writes."""
import base64
import copy
import unittest

from test_native_control_icons import ASSET, SHAPE
from test_native_render_geometry import draft, findings, fixture

KEY = 'candidate.mobile.idle'
STYLE = {'fontSize': 14, 'paddingX': 12, 'paddingY': 10, 'radius': 4, 'minHeight': 44, 'maxWidth': 350}
BLUR = {'type': 'LAYER_BLUR', 'radius': 4}
SHADOW = {'x': 0, 'y': 2, 'blur': 4, 'spread': 0, 'color': '#000000', 'opacity': .5}
DROP = {'type': 'DROP_SHADOW', 'radius': 8, 'offset': {'x': 0, 'y': 4}, 'color': '#336699', 'opacity': .4}


def authored():
    candidate = fixture()[0]
    candidate['control_styles']['mobile']['Primary'] = dict(STYLE)
    return {'candidates': [candidate]}


class LayoutRefusalTests(unittest.TestCase):
    def refused(self, *cases):
        self.assertEqual(draft.layout_errors(authored()), [])
        for message, change in cases:
            data = authored()
            candidate = data['candidates'][0]
            change(data, candidate['control_styles']['mobile']['Primary'], candidate['state_layouts']['mobile']['idle'])
            with self.subTest(message):
                self.assertTrue(any(message in error for error in draft.layout_errors(data)), draft.layout_errors(data))

    def test_modes_and_candidates(self):
        self.refused(
            ('at most one of token_modes or modes', lambda d, s, l: d.update(token_modes=['light'], modes=['light'])),
            ('1..16 unique non-empty strings', lambda d, s, l: d.update(modes=['light', 'light'])), ('1..16 unique non-empty strings', lambda d, s, l: d.update(token_modes=[' light'])),
            ('candidate row must be an object', lambda d, s, l: d['candidates'].append('second')),
            ('explicit_mode must be a non-empty string', lambda d, s, l: l.update(explicit_mode=' dark')),
            ("explicit_mode 'dark' not in declared", lambda d, s, l: (d.update(modes=['light']), l.update(explicit_mode='dark'))))
        data = authored()
        data['modes'] = ['light', 'dark']
        data['candidates'][0]['state_layouts']['mobile']['idle']['explicit_mode'] = 'dark'
        self.assertEqual(draft.layout_errors(data), [])

    def test_control_styles(self):
        def style(**fields):
            return lambda data, control, layout: control.update(fields)
        where = 'candidate.mobile.component.Primary: '
        self.refused(
            (where + 'control style must be an object', lambda d, s, l: d['candidates'][0]['control_styles']['mobile'].update(Primary='bold')),
            ('Control space-between requires a label and icon', style(justifyContent='space-between')), (where + 'declare at most one of shadows or effects', style(shadows=[], effects=[])),
            ('Invalid effects[0] radius', style(effects=[{'type': 'LAYER_BLUR'}])), (where + 'unknown control font role', style(font='display-2')), (where + 'minHeight must be finite and positive', style(minHeight=0)),
            (where + 'radius must be finite and non-negative', style(radius=-1)), (where + 'leading must be finite and positive', style(leading=0)), (where + 'letter_spacing must be finite pixels', style(letter_spacing='1')),
            (where + 'undeclared stroke color', style(stroke='gold')), (where + 'stroke_width must be finite and positive', style(stroke='ink', stroke_width=0)), (where + 'stroke_width requires stroke', style(stroke_width=1)))

    def test_screens_containers_and_product_buttons(self):
        def screen(**fields):
            return lambda data, style, layout: layout.update(fields)

        def container(**fields):
            return screen(containers=[{'key': 'group', 'kind': 'frame', 'parent': None, 'children': ['body'], 'box': [0, 140, 300, 60], **fields}])

        def button(name='send', **fields):
            return screen(product_buttons={name: {'box': [16, 250, 200, 44], 'variant': 'Primary', 'label': 'Send', **fields}})
        self.refused(
            ('width/height must be finite and > 0', screen(width=0)), (KEY + ': declare at most one of shadows or effects', screen(shadows=[], effects=[])),
            ('shadows', screen(shadows=[{'x': 0}])), ('Invalid effects[0] type', screen(effects=[{'type': 'GLOW'}])),
            ('Declare at most one of shadows or effects: ' + KEY + '.group', container(shadows=[], effects=[])), ('invalid containers: ', container(shadows=[{'x': 0}])), ('invalid containers: Invalid effects[0]', container(effects=[{'type': 'GLOW'}])),
            ('product_buttons must be an object', screen(product_buttons=['send'])), ('unique safe product button id', button('1 send')), ('requires box, variant and label', button(note='x')),
            ('finite positive product button geometry', button(box=[0, 0, 0, 44])))
        for change in (container(), container(shadows=[SHADOW]), container(effects=[BLUR]), button(), screen(effects=[DROP]), screen(shadows=[SHADOW])):
            data = authored()
            change(data, None, data['candidates'][0]['state_layouts']['mobile']['idle'])
            self.assertEqual(draft.layout_errors(data), [])

    def test_a_container_can_hold_a_control(self):
        data = authored()
        layout = data['candidates'][0]['state_layouts']['mobile']['idle']
        layout.update(control_boxes={'open': [16, 200, 100, 44]}, product_buttons={'send': {'box': [16, 260, 100, 44], 'variant': 'Primary', 'label': 'Send'}},
                      containers=[{'key': 'actions', 'kind': 'group', 'parent': None, 'children': ['open', 'send']}])
        self.assertEqual(draft.layout_errors(data), [])
        for box in ([16, 200, 100], [16, 200, 0, 44], None):
            layout['control_boxes']['open'] = box
            self.assertIn(KEY + '.open: finite positive control geometry required', draft.layout_errors(data))
        layout.update(control_boxes=['open'])
        self.assertIn(KEY + ': control_boxes must be an object', draft.layout_errors(data))

    def test_layer_effects(self):
        shape = {'id': 'card', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 40, 'h': 40, 'fill': 'ink'}
        draft.check_layer({**shape, 'effects': [BLUR, DROP]}, {'ink': '#000000'}, {}, KEY)
        for message, fields in (('at most one of shadows or effects', {'shadows': [], 'effects': []}), ('blur effect cannot declare shadow fields', {'effects': [{**BLUR, 'spread': 1}]})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                draft.check_layer({**shape, **fields}, {'ink': '#000000'}, {}, KEY)


class ReadbackFindingTests(unittest.TestCase):
    def test_effects_are_compared_in_order_with_every_value(self):
        candidate, frame, nodes = fixture()
        layout = candidate['state_layouts']['mobile']['idle']
        rgba = {'r': .2, 'g': .4, 'b': .6, 'a': .4}
        layout['effects'] = [dict(DROP), {'type': 'INNER_SHADOW', 'radius': 2, 'spread': 1, 'offset': {'x': 1, 'y': 1}, 'color': rgba}, BLUR]
        native = [{'type': 'DROP_SHADOW', 'radius': 8, 'offset': {'x': 0, 'y': 4}, 'color': rgba, 'visible': True, 'blendMode': 'NORMAL', 'showShadowBehindNode': True}, {'type': 'INNER_SHADOW', 'radius': 2, 'spread': 1, 'offset': {'x': 1, 'y': 1}, 'color': rgba}, BLUR]
        frame['effects'] = native
        self.assertEqual(findings(candidate, frame, nodes), [])
        for index, change in ((0, None), (0, {'type': 'INNER_SHADOW'}), (0, {'visible': False}), (0, {'radius': 9}), (0, {'radius': None}), (0, {'blendMode': 'MULTIPLY'}), (0, {'showShadowBehindNode': False}),
                              (0, {'offset': None}), (0, {'offset': {'x': 0, 'y': 5}}), (1, {'spread': 0}), (0, {'color': None}), (0, {'color': {**rgba, 'a': 1}}), (2, {'radius': 5})):
            changed = copy.deepcopy(native)
            changed[index] = change and {**changed[index], **change}
            frame['effects'] = changed
            with self.subTest(index=index, change=change):
                self.assertEqual([(row['code'], row['layer']) for row in findings(candidate, frame, nodes)], [('effect-drift', KEY)])
        layout.pop('effects')
        layout['shadows'] = [SHADOW]
        for effect in (['none'], [{'type': 'DROP_SHADOW', 'visible': True, 'blendMode': 'NORMAL', 'showShadowBehindNode': True, 'radius': 4}]):
            frame['effects'] = effect
            self.assertEqual([row['code'] for row in findings(candidate, frame, nodes)], ['shadow-drift'])

    def test_a_grid_and_a_scroll_ancestor_are_read_back(self):
        candidate, frame, nodes = fixture()
        candidate['state_layouts']['mobile']['idle']['layout_grids'] = [{'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 4, 'gutterSize': 16, 'offset': 16}]
        for grids, codes in (([{'pattern': 'COLUMNS', 'count': 4}], []), ([{'pattern': 'COLUMNS', 'count': 6}], ['grid-drift']), ([], ['grid-drift'])):
            frame['layoutGrids'] = grids
            self.assertEqual([row['code'] for row in findings(candidate, frame, nodes)], codes)
        candidate, frame, nodes = fixture()
        candidate['state_layouts']['mobile']['idle']['containers'] = [{'key': 'row', 'kind': 'auto-layout', 'parent': None, 'children': ['body'], 'layout': {'direction': 'VERTICAL', 'gap': 0, 'padding': [0, 0, 0, 0]}}]
        nodes[KEY + '.row'] = {'id': 'row', 'type': 'FRAME', 'parentId': 'frame', 'x': 0, 'y': 0, 'width': 390, 'height': 800, 'layoutMode': 'VERTICAL', 'itemSpacing': 0, 'paddingTop': 0, 'paddingRight': 0, 'paddingBottom': 0, 'paddingLeft': 0}
        nodes[KEY + '.body'].update(parentId='row')
        self.assertEqual([(row['code'], row['layer']) for row in findings(candidate, frame, nodes)], [('container-flow-drift', KEY + '.body')])
        nodes[KEY + '.body'].update(parentId='frame', layoutPositioning='AUTO')
        self.assertEqual([(row['code'], row['layer']) for row in findings(candidate, frame, nodes)], [('parent-drift', KEY + '.body')])

    def test_a_product_control_keeps_its_place_bounds_stroke_and_icon(self):
        candidate, frame, nodes = fixture()
        style = {**STYLE, 'leading': 20, 'paddingX': 20, 'paddingY': 12, 'stroke': 'ink', 'stroke_width': 2, 'justifyContent': 'space-between', 'icon': {'asset': 'arrow', 'placement': 'after', 'width': 18, 'height': 18, 'gap': 18}}
        candidate['control_styles']['mobile']['Primary'] = style
        candidate['state_layouts']['mobile']['idle']['product_buttons'] = {'send': {'box': [16, 250, 200, 54], 'variant': 'Primary', 'label': 'Send'}}
        shape = {'x': 16, 'y': 250, 'width': 200, 'height': 54, 'itemSpacing': 18, 'primaryAxisAlignItems': 'SPACE_BETWEEN', 'paddingLeft': 20, 'paddingRight': 20, 'paddingTop': 12, 'paddingBottom': 12, 'cornerRadius': 4,
                 'strokeWeight': 2, 'strokes': [{'type': 'SOLID'}]}
        label = {'type': 'TEXT', 'x': 20, 'y': 17, 'width': 70, 'height': 20, 'characters': 'Send', 'fontName': candidate['fonts']['body'], 'fontSize': 14, 'lineHeight': {'unit': 'PIXELS', 'value': 20}, 'letterSpacing': {'unit': 'PIXELS', 'value': 0},
                 'textAutoResize': 'WIDTH_AND_HEIGHT', 'layoutSizingHorizontal': 'HUG', 'textAlignHorizontal': 'CENTER'}
        icon = {'type': 'FRAME', 'x': 162, 'y': 18, 'width': 18, 'height': 18, 'controlIconAsset': 'arrow', 'iconSource': ASSET, 'iconShape': SHAPE, 'iconShapeAuthored': SHAPE}
        main_key, name = 'candidate.mobile.component.Primary', KEY + '.send'
        nodes.update({main_key: {**shape, 'id': 'main', 'type': 'COMPONENT', 'minHeight': 44, 'maxWidth': 350}, main_key + '.label': {**label, 'id': 'main-label', 'parentId': 'main'}, main_key + '.icon': {**icon, 'id': 'main-icon', 'parentId': 'main'},
                      name: {**shape, 'id': 'send', 'type': 'INSTANCE', 'parentId': 'frame', 'mainComponentId': 'main'}, name + '.label': {**label, 'id': 'label', 'parentId': 'send'}, name + '.icon': {**icon, 'id': 'icon', 'parentId': 'send'}})

        def codes(target, **fields):
            changed = copy.deepcopy(nodes)
            changed[target].update(fields)
            return {row['code'] for row in draft.native_screen_findings(candidate, 'mobile', 'idle', changed[KEY], changed, assets={'arrow': ASSET})}
        self.assertEqual(codes(name), set())
        for target, fields, code in ((main_key, {'minHeight': 40}, 'control-layout-drift'), (main_key, {'maxWidth': None}, 'control-layout-drift'), (name, {'strokes': []}, 'control-shape-drift'), (name, {'strokeWeight': 1}, 'control-shape-drift'),
                                     (name, {'primaryAxisAlignItems': 'CENTER'}, 'control-alignment-drift'), (name, {'x': 300}, 'off-canvas'), (name + '.icon', {'iconSource': 'other'}, 'control-icon-asset'), (main_key + '.icon', {'width': 20}, 'control-icon-geometry'),
                                     (name + '.label', {'layoutSizingHorizontal': 'FIXED'}, 'control-icon-sizing'), (name + '.label', {'parentId': 'main'}, 'control-icon-group'), (name, {'width': None}, 'control-icon-geometry')):
            with self.subTest(target=target, fields=fields):
                self.assertIn(code, codes(target, **fields))
        candidate['state_layouts']['mobile']['idle']['product_buttons']['send']['label'] = 'Send\nnow'
        self.assertIn('text-max-lines', codes(name + '.label', characters='Send\nnow'))

    def test_a_malformed_readback_is_refused_with_its_part(self):
        candidate = fixture()[0]
        candidate['prototype']['states'] = [{'id': 'idle'}]
        candidate['state_layouts'] = {viewport: candidate['state_layouts']['mobile'] for viewport in ('desktop', 'mobile')}
        packet = {'candidates': [candidate]}
        pixel = base64.b64encode(b'pixel').decode()
        image = {'id': '1', 'rasterImageRef': 'hash', 'fills': [{'type': 'IMAGE', 'imageHash': 'hash'}]}
        for message, raw in (('readback must be an object', []), ('nodes must be a list', {}), ('rasterImages must be an object', {'nodes': [], 'rasterImages': []}), ('non-empty string hashes', {'nodes': [], 'rasterImages': {'hash': 1}}),
                             ('valid base64 bytes', {'nodes': [], 'rasterImages': {'hash': '%'}}), ('non-empty bytes', {'nodes': [], 'rasterImages': {'hash': ''}}), ('requires a non-empty string id', {'nodes': ['1']}), ('requires a non-empty string id', {'nodes': [{'id': ''}]}),
                             ('must be base64 text', {'nodes': [{**image, 'rasterImageBytes': 1}], 'rasterImages': {'hash': pixel}}), ('conflicts with inline', {'nodes': [{**image, 'rasterImageBytes': 'b3RoZXI='}], 'rasterImages': {'hash': pixel}}),
                             ('semanticKey must be a string: 1', {'nodes': [{'id': '1', 'semanticKey': 4}]})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                draft._native_readback_nodes(raw, packet)
        nodes, keyed = draft._native_readback_nodes({'nodes': [{**image, 'rasterImageBytes': pixel, 'semanticKey': 'a'}, {'id': '2', 'semanticKey': ''}], 'rasterImages': {'hash': pixel}}, packet)
        self.assertEqual((nodes['1']['rasterImageBytes'], set(nodes), set(keyed)), (pixel, {'1', '2'}, {'a'}))
        for key in ('review.component-library', 'candidate.mobile.component-set', 'candidate.mobile.component.Primary.label', 'candidate.mobile.component.Primary.icon'):
            candidate['control_styles']['mobile']['Primary'] = {'icon': {'asset': 'arrow'}}
            packet['require_complete_flow'] = True
            with self.subTest(key), self.assertRaisesRegex(ValueError, '(?i)duplicate'):
                draft._native_readback_nodes({'nodes': [{'id': '1', 'semanticKey': key}, {'id': '2', 'semanticKey': key}]}, packet)

    def test_an_older_note_must_keep_every_field_and_state(self):
        note = {'purpose': 'Book a seat', 'behavior': 'Opens the form', 'functional_states': ['loading']}
        node = {'annotations': [{'label': 'Book a seat'}, {'label': 'Opens the form while loading'}]}
        draft.check_note(node, note)
        for message, change in (('annotation field missing: behavior', {'behavior': 'Closes'}), ('functional state missing', {'functional_states': ['error']})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                draft.check_note(node, {**note, **change})


if __name__ == '__main__':
    unittest.main()
