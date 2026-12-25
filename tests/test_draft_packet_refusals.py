"""What stops a reviewed direction from becoming a Figma packet; the review demo is real, nothing is written to Figma."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'tools'), str(Path(__file__).resolve().parent)]
import design_directions as directions
import figma_draft as draft
from review_demo import demo

STATE = 'state-bulletin-overview'


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False))
    return path


class DraftPacketRefusalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name).resolve()
        cls.manifest = Path(demo.instantiate(cls.root / 'demo')['manifest'])
        cls.data = json.loads(cls.manifest.read_text())
        cls.layout_path = Path(cls.data['native_layout']['path'])
        cls.layout = json.loads(cls.layout_path.read_text())
        cls.graph = json.loads(Path(cls.data['candidates'][0]['product_graph']['path']).read_text())

    def packet(self, change=lambda layout, screen: None, target=(), folder=None, **options):
        """Pin a changed layout as the native target of the same review and prepare it."""
        layout, data = copy.deepcopy(self.layout), copy.deepcopy(self.data)
        source = next(row for row in layout['candidates'] if row['id'] == 'bulletin')
        change(layout, source['state_layouts']['desktop'][STATE])
        path = write((folder or self.layout_path.parent) / 'changed-layout.json', layout)
        data.pop('native_layout')
        data['native_target'] = {'mode': 'current-design-file', 'layout': directions.pin(path), **dict(target)}
        return draft.make_packet(write(self.manifest.with_name('changed.json'), data), **options)

    def refused(self, *cases):
        for expected, change, options in cases:
            with self.subTest(expected), self.assertRaisesRegex(ValueError, expected):
                self.packet(change, **options)

    def test_the_target_and_the_pinned_layout_are_explicit(self):
        same = lambda layout, screen: None
        self.refused(
            ('must pin its owned authored native layout', same, {'target': {'layout': None}}), ('differs from immutable reviewed layout', same, {'layout_path': self.layout_path}), ('must belong to the reviewed project', same, {'folder': self.root}),
            ('Explicit exploratory native layout', lambda l, s: l.update(scope='selected-production'), {}), ('exact-file native target required', same, {'target': {'mode': 'any-file'}}),
            ('differs from reviewed exact file', same, {'target': {'mode': 'exact-file', 'file_key': 'reviewed-file'}, 'file_key': 'other-file'}), ('Safe exact target file key', same, {'file_key': 'a file/key'}))
        packet = self.packet(target={'mode': 'exact-file', 'file_key': 'reviewed-file'})
        self.assertEqual((packet['fileKey'], packet['prepared_target']), ('reviewed-file', {'mode': 'exact-file', 'file_key': 'reviewed-file'}))

    def test_each_candidate_keeps_its_graph_states_controls_and_editable_text(self):
        def button(**fields):
            return lambda layout, screen: screen.update(product_buttons={'extra': {'box': [48, 700, 120, 44], 'variant': next(iter(layout['candidates'][0]['control_styles']['desktop'])), 'label': 'Extra', **fields}})

        def candidate(change):
            return lambda layout, screen: change(layout['candidates'][0])
        first = self.layout['candidates'][0]
        reference = first['references']['desktop']
        self.refused(
            (r'Authored layout invalid \(1\)', lambda l, s: s.update(width=0), {}), ('identities must match reviewed candidates', lambda l, s: l['candidates'].pop(), {}), ('graph/color roles mismatch', candidate(lambda c: c['colors'].update(ink='#000000')), {}),
            ('fonts/control styles required', candidate(lambda c: c.update(control_styles={})), {}), ('Exact canonical states required', candidate(lambda c: c['state_layouts']['desktop'].popitem()), {}), ('Exact state control layout required', lambda l, s: s['control_boxes'].clear(), {}),
            ('Editable text required', lambda l, s: s.update(layers=[row for row in s['layers'] if row['kind'] != 'text']), {}), ('Nonempty product button specification_id', button(specification_id=' '), {}), ('unbound current-screen graph action', button(specification_id='action-gone'), {}),
            ('separate labeled references', lambda l, s: s['layers'].append({'id': 'shot', 'kind': 'image', 'x': 0, 'y': 0, 'w': 40, 'h': 40, 'asset': reference}), {}), ('Exact labeled raster reference', lambda l, s: l['assets'][reference].update(sha256='0' * 64), {}),
            ('Pinned owned draft asset', lambda l, s: l['assets'].update(extra={'path': 'gone.png', 'sha256': '0' * 64}), {}), ('Pinned owned draft asset', lambda l, s: l['assets'].update(extra={**l['assets'][reference], 'sha256': '0' * 64}), {}))

    def test_a_wrongly_shaped_value_is_named_and_hides_no_other_problem(self):
        control = next(iter(self.layout['candidates'][0]['state_layouts']['desktop'][STATE]['control_boxes']))
        where = f'bulletin.desktop.{STATE}'
        button_box = lambda c, s: s.update(product_buttons={'extra': [48, 700, 120, 44]}, containers=[{'key': 'actions', 'kind': 'group', 'children': ['summary', control]}])
        for expected, change in (
                (f'{where}.extra: product button requires box, variant and label', button_box),
                ('bulletin.control_styles must be an object', lambda c, s: c.update(control_styles=['bold'])), ('bulletin.control_styles.mobile must be an object', lambda c, s: c['control_styles'].update(mobile=None)),
                ('bulletin.state_layouts must be an object', lambda c, s: c.update(state_layouts=['desktop'])), ('bulletin.state_layouts.desktop must be an object', lambda c, s: c['state_layouts'].update(desktop=[s])),
                (f'fill at {where}.bad', lambda c, s: s['layers'].append({'id': 'bad', 'kind': 'rect', 'x': 0, 'y': 0, 'w': 9, 'h': 9, 'fill': {'token': 'ink'}})),
                (f'layer kinds allowed: {where}.bad', lambda c, s: s['layers'].append({'id': 'bad', 'kind': ['rect']})),
                (f"{where}.summary: undeclared ink ['ink']", lambda c, s: next(row for row in s['layers'] if row['id'] == 'summary').update(ink=['ink']))):
            def both(layout, screen):
                change(layout['candidates'][0], screen)
                layout['modes'] = []
            with self.subTest(expected), self.assertRaises(ValueError) as refused:
                self.packet(both)
            self.assertIn(expected, str(refused.exception))
            self.assertIn('token_modes must be', str(refused.exception))
        self.refused(('assets.extra must be an object', lambda l, s: l['assets'].update(extra='photo.png'), {}))

    def test_declared_modes_grids_and_containers_reach_the_packet_solved(self):
        def tree(layout, screen):
            layout['modes'] = ['light']
            control, box = next(iter(screen['control_boxes'].items()))
            screen.update(layout_grids=[{'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 4, 'gutterSize': 16, 'offset': 16}], product_buttons={'extra': {'box': [0, 0, 120, 44], 'variant': next(iter(layout['candidates'][0]['control_styles']['desktop'])), 'label': 'Extra'}},
                          containers=[{'key': 'actions', 'kind': 'auto-layout', 'parent': None, 'children': ['summary', control, 'extra'], 'origin': [48, 304], 'layout': {'direction': 'VERTICAL', 'gap': 8, 'padding': [0, 0, 0, 0], 'width': 'hug', 'height': 'hug'}}])
            tree.control, tree.height = control, box[3]
        packet = self.packet(tree)
        self.assertEqual(packet['modes'], ['light'])
        screen = packet['candidates'][0]['state_layouts']['desktop'][STATE]
        summary = next(row for row in screen['layers'] if row['id'] == 'summary')
        self.assertEqual((summary['x'], summary['y']), (48, 304))
        self.assertEqual(screen['control_boxes'][tree.control][:2], [48, 304 + summary['h'] + 8])
        self.assertEqual(screen['product_buttons']['extra']['box'], [48, 304 + summary['h'] + tree.height + 16, 120, 44])
        self.assertEqual((screen['containers'][0]['key'], screen['layout_grids'][0]['count']), ('actions', 4))
        plain = self.packet(lambda layout, screen: screen.update(containers=[{'key': 'copy', 'kind': 'group', 'parent': None, 'children': ['kicker', 'headline']}]))
        self.assertEqual(plain['candidates'][0]['state_layouts']['desktop'][STATE]['containers'][0]['kind'], 'group')

    def test_the_prototype_is_canonical_and_returns_to_its_start(self):
        def edge(**fields):
            return lambda graph, prototype: prototype['bindings'][0].update(fields)
        states = [row['id'] for row in self.graph['draft_prototype']['states']]
        for expected, change in (
                ('states/returns required', lambda g, p: g.pop('draft_prototype')), ('Unique canonical review states', lambda g, p: p['states'].append(p['states'][0])), ('Unambiguous declared entry', lambda g, p: p.update(entry_state='gone')),
                ('Unique existing entry_states', lambda g, p: p.update(entry_states=[states[0], states[0]])), ('State/screen must be canonical', lambda g, p: p['states'][0].update(screen='gone')),
                ('requires a different target state', lambda g, p: p['bindings'][0].update(target_state=p['bindings'][0]['source_state'])), ('per-viewport prototype edge', edge(viewport='watch')), ('does not match canonical annotation', edge(control_id='gone')),
                ('reachable from and return', lambda g, p: p.update(bindings=[row for row in p['bindings'] if row['viewport'] == 'desktop']))):
            graph = copy.deepcopy(self.graph)
            change(graph, graph['draft_prototype'])
            with self.subTest(expected), self.assertRaisesRegex(ValueError, expected):
                draft._review_prototype(graph)
        self.assertEqual(draft._review_prototype(self.graph)[1], states[0])


if __name__ == '__main__':
    unittest.main()
