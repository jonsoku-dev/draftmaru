"""The compiled review plugin against the readback check: one honest round trip, then one broken fact at a time."""
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_draft as draft

SPEC = importlib.util.spec_from_file_location('review_demo', ROOT / 'examples/native-direction-review/demo.py')
demo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo)

FRAME = 'bulletin.desktop.state-bulletin-overview'
DETAILS = 'bulletin.desktop.state-bulletin-details'
CONTROL = FRAME + '.bulletin-open'
MAIN = 'bulletin.desktop.component.Primary'


class Readback:
    """A saved readback that a case can change by semantic key."""
    def __init__(self, raw):
        self.raw = copy.deepcopy(raw)
        self.nodes = {row['id']: row for row in self.raw['nodes']}
        self.keyed = {row['semanticKey']: row for row in self.raw['nodes'] if row.get('semanticKey')}

    def set(self, key, **fields):
        self.keyed[key].update(fields)

    def drop(self, key):
        self.raw['nodes'].remove(self.keyed[key])

    def variable(self, name):
        return next(row for row in self.raw['variables'] if row['name'] == name)

    def note(self, key):
        """The board text that explains the node with this key."""
        target = self.keyed[key]['id']
        entry = next(row for board in self.raw['noteFrames'].values() for row in board['entries'] if row['targetId'] == target)
        return self.nodes[entry['textNodeId']]

    def palette(self):
        return self.raw['palettes']['bulletin']

    def sample(self, field):
        return self.nodes[self.palette()['samples'][0][field]]


class ReviewReadbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name).resolve()
        cls.manifest = demo.instantiate(cls.root / 'demo')['manifest']
        cls.out = cls.root / 'out'
        draft.prepare(cls.manifest, cls.out, plugin_id='123', file_key='synthetic-file')
        run = subprocess.run([shutil.which('node'), str(ROOT / 'tests/helpers/run_direction_review.cjs'), str(cls.out)], capture_output=True, text=True, timeout=30)
        if run.returncode:
            raise AssertionError(run.stderr)
        cls.path = cls.out / 'readback.json'
        cls.raw = json.loads(cls.path.read_text())
        cls.broken = cls.root / 'broken.json'

    def verify(self, change):
        readback = Readback(self.raw)
        change(readback)
        self.broken.write_text(json.dumps(readback.raw))
        return draft.verify_native_review(self.manifest, self.broken)

    def refuses(self, cases):
        for message, change in cases:
            with self.subTest(message):
                report = self.verify(change)
                self.assertFalse(report['passed'])
                self.assertIn(message, '\n'.join(report['errors']))

    def test_the_plugin_output_passes_and_the_report_names_every_checked_target(self):
        report = draft.verify_native_review(self.manifest, self.path)
        self.assertEqual((report['passed'], report['errors'], report['layout_findings']), (True, [], []))
        self.assertEqual(report['scope'], 'exploratory-only')
        self.assertFalse(report['production_admitted'])
        self.assertEqual({row['key'] for row in report['screens'] if row['viewport'] == 'desktop'} & {FRAME, DETAILS}, {FRAME, DETAILS})
        self.assertEqual((len(report['screens']), len(report['prototype_checks']), len(report['return_checks'])), (8, 8, 4))
        self.assertEqual({row['candidate']: row['linked_targets'] for row in report['design_note_board_checks']}, {'bulletin': 8, 'agenda': 8})
        self.assertTrue(all(row['passed'] for row in report['foundation_checks']))
        self.assertEqual(report['file_key'], 'synthetic-file')
        self.assertIn('synthetic-file?node-id=', report['design_url'])
        self.assertEqual(report['source_readback']['path'], str(self.path))

    def test_the_command_prints_the_report_and_exits_by_the_verdict(self):
        self.broken.write_text('{}')
        for path, code, passed in ((self.path, 0, True), (self.broken, 2, False)):
            run = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/figma_draft.py'), 'verify', '--manifest', str(self.manifest), '--readback', str(path)], capture_output=True, text=True)
            self.assertEqual((run.returncode, json.loads(run.stdout)['passed']), (code, passed), run.stderr)

    def test_a_readback_of_another_file_page_or_build_is_refused(self):
        self.refuses((
            ('Exact current checked draft inputs', lambda r: r.raw.update(fileKey='other-file')),
            ('Exact current checked draft inputs', lambda r: r.raw.update(approved=True)),
            ('Exact current checked draft inputs', lambda r: r.raw.update(candidate_pins={})),
            ('Owned draft root page required', lambda r: r.raw.update(page_owner='0' * 64)),
            ('Native geometry failure diagnostics', lambda r: r.raw.update(schema='figma-flow-native-geometry-failure-v1')),
            ('Native readback nodes must be a list', lambda r: r.raw.update(nodes={})),
            ('Duplicate native node id', lambda r: r.raw['nodes'].append(dict(r.keyed[FRAME]))),
            ('Duplicate required native semantic key: ' + FRAME, lambda r: r.raw['nodes'].append({**r.keyed[FRAME], 'id': 'copy'})),
            ('Every native readback node requires', lambda r: r.raw['nodes'].append('n1')),
            ('Every native readback node requires', lambda r: r.raw['nodes'].append({'id': ''})),
            ('Native semanticKey must be a string', lambda r: r.raw['nodes'].append({'id': 'x', 'semanticKey': 7})),
            ('Actual native variables and typography styles required', lambda r: r.raw.update(textStyles=[])),
        ))

    def test_a_changed_screen_or_layer_is_named_with_its_repair(self):
        self.refuses((
            (FRAME + ': frame-missing', lambda r: r.drop(FRAME)),
            (FRAME + '.table: layer-missing', lambda r: r.drop(FRAME + '.table')),
            (FRAME + ': frame-size-drift', lambda r: r.set(FRAME, width=900)),
            (FRAME + ': parent-drift', lambda r: r.set(FRAME, parentId=r.keyed[DETAILS]['id'])),
            (FRAME + ': geometry-missing', lambda r: r.set(FRAME, x=None)),
            (FRAME + '.table: geometry-drift', lambda r: r.set(FRAME + '.table', x=700)),
            (FRAME + '.table: geometry-missing', lambda r: r.set(FRAME + '.table', width=0)),
            (FRAME + '.table: parent-drift', lambda r: r.set(FRAME + '.table', parentId='gone')),
            (FRAME + '.table: off-canvas', lambda r: r.set(FRAME + '.table', x=1000)),
            (FRAME + '.summary: text-overflow', lambda r: r.set(FRAME + '.summary', height=90)),
        ))

    def test_text_shapes_and_paints_must_be_the_authored_editable_ones(self):
        self.refuses((
            ('Native shape opacity differs', lambda r: r.set(FRAME + '.sun-glow', opacity=.9)),
            ('Native shape cornerRadius differs', lambda r: r.set(FRAME + '.table', cornerRadius=2)),
            ('Native shape strokeWeight differs', lambda r: r.set(FRAME + '.card-0', strokeWeight=5)),
            ('Native shape stroke missing', lambda r: r.set(FRAME + '.card-0', strokes=[])),
            ('Actual editable native shape missing', lambda r: r.set(FRAME + '.sun', type='RECTANGLE')),
            (FRAME + '.summary: text', lambda r: r.set(FRAME + '.summary', characters='Another sentence')),
            (FRAME + '.summary: ', lambda r: r.set(FRAME + '.summary', fontSize=18)),
            (FRAME + '.summary: ', lambda r: r.set(FRAME + '.summary', fontName={'family': 'Arial', 'style': 'Regular'})),
            ('Unbound visible solid paint', lambda r: r.set('review.component-library', fills=[{'type': 'SOLID', 'color': {'r': 0, 'g': 0, 'b': 0}}])),
            ('Native typography role unbound', lambda r: r.note(FRAME).update(boundVariables={})),
        ))

    def test_controls_must_stay_connected_component_instances(self):
        self.refuses((
            (CONTROL + ': control-source-drift', lambda r: r.set(CONTROL, mainComponentId='gone')),
            (CONTROL + ': control-shape-drift', lambda r: r.set(CONTROL, cornerRadius=20)),
            (CONTROL + ': control-padding-drift', lambda r: r.set(CONTROL, paddingLeft=4)),
            (CONTROL + ': control-layout-drift', lambda r: r.set(MAIN, minHeight=10)),
            (CONTROL + ': off-canvas', lambda r: r.set(CONTROL, x=1000)),
            (CONTROL + '.label: control-label-missing', lambda r: r.drop(CONTROL + '.label')),
            (CONTROL + '.label: control-label-overflow', lambda r: r.set(CONTROL + '.label', x=0)),
            (CONTROL + '.label: control-label-alignment', lambda r: r.set(CONTROL + '.label', x=24, width=100)),
            (FRAME + '.summary: control-text-overlap', lambda r: r.set(FRAME + '.summary', y=650)),
            (FRAME + '.summary: text-overlap', lambda r: r.set(FRAME + '.summary', y=140)),
            ('Exact native click destination missing: ' + CONTROL, lambda r: r.set(CONTROL, reactions=[])),
            ('Canonical native annotation field missing: purpose', lambda r: r.set(CONTROL, annotations=[])),
            ('Canonical native annotation field missing: purpose', lambda r: r.set(FRAME, annotations=[])),
        ))

    def test_the_palette_and_the_note_board_must_be_readable_and_linked(self):
        def board(r):
            return r.nodes[r.raw['noteFrames']['bulletin']['boardId']]
        self.refuses((
            ('Visible role palette missing', lambda r: r.palette().update(libraryId='gone')),
            ('Documented primary/secondary samples required', lambda r: r.palette()['samples'].pop()),
            ('Real meaningful palette sample missing', lambda r: r.palette()['samples'][0].update(useCases=[])),
            ('Ordinary Design-mode note board missing', lambda r: board(r).update(layoutMode='NONE')),
            ('Readable ordinary Design note text missing', lambda r: r.note(FRAME).update(fontSize=9)),
            ('Visible Design note omits source meaning', lambda r: r.note(FRAME).update(characters='A note')),
            ('Actual same-file Design target hyperlink missing', lambda r: r.note(FRAME).update(hyperlink=None)),
            ('Ordinary note board clips readable text', lambda r: r.note(FRAME).update(y=100000)),
        ))

    def test_the_foundation_audit_names_the_native_value_that_broke(self):
        packet = json.loads((self.out / 'packet.json').read_text())
        paper = 'bulletin/color/paper'
        def value(name, new):
            def change(r, c):
                row = r.variable(name)
                row['valuesByMode'] = dict.fromkeys(row['valuesByMode'], new)
            return change
        cases = (
            ('invalid-draft-foundation-evidence: actual owning page required', lambda r, c: r.raw.update(pageId='gone')),
            ('invalid-draft-foundation-evidence: invalid native nodes', lambda r, c: r.raw.update(nodes=[{'id': 1}])),
            ('invalid-draft-foundation-evidence: candidate id and exact', lambda r, c: c.update(graph=None)),
            ('invalid-draft-foundation-evidence: per-candidate planned foundation roles required', lambda r, c: (c.update(foundations={}), c['graph'].update(design_foundations={}))),
            ('candidate-foundations-differ-from-graph', lambda r, c: c.update(foundations={})),
            ('invalid-draft-scope', lambda r, c: r.raw.update(scope='selected-production')),
            ('compiled-foundation-plan-differs-from-graph', lambda r, c: c['foundationBindings'].pop()),
            ('missing-observed-font-size', lambda r, c: r.set(FRAME + '.summary', fontSize=0)),
            ('invalid-native-variable: variable owning collection unavailable', lambda r, c: r.raw.update(collections=[])),
            ('invalid-native-variable: actual variable mode unavailable', lambda r, c: r.variable(paper).update(valuesByMode={})),
            ('invalid-native-variable: invalid COLOR/FLOAT/STRING', value(paper, 'paper')),
            ('invalid-native-variable: native color outside channel range', value(paper, {'r': 9, 'g': 0, 'b': 0})),
            ('missing-or-ambiguous-canonical-role-variable', lambda r, c: r.variable(paper).update(name='bulletin/color/other')),
            ('missing-visible-owning-frame', lambda r, c: r.set(FRAME + '.summary', parentId=r.raw['pageId'])),
            ('palette-meaning-differs-from-graph: label', lambda r, c: r.palette()['samples'][0].update(label='Other')),
            ('palette-sample-coverage-mismatch', lambda r, c: r.palette()['samples'].pop()),
            ('missing-real-palette-owner', lambda r, c: r.palette().update(libraryId=None)),
            ('invalid-real-palette-relationship', lambda r, c: r.palette()['samples'][0].update(mainComponentId='gone')),
            ('missing-real-palette-label', lambda r, c: r.sample('labelNodeId').update(characters='Other')),
            ('missing-real-palette-documentation', lambda r, c: r.sample('documentationNodeId').update(characters='Other')),
            ('overlapping-owner-frames', lambda r, c: r.set(FRAME, absoluteBoundingBox=r.keyed[DETAILS]['absoluteBoundingBox'])),
            ('missing-real-visible-bounds', lambda r, c: r.set(FRAME, absoluteBoundingBox=None)),
            ('intended-field-value-mismatch', lambda r, c: r.set(FRAME + '.summary', fontName={'family': 'Arial', 'style': 'Regular'})),
        )
        for message, change in cases:
            with self.subTest(message):
                readback, candidate = Readback(self.raw), copy.deepcopy(packet['candidates'][0])
                change(readback, candidate)
                report = draft.audit_draft_foundations(readback.raw, candidate)
                self.assertEqual((report['passed'], report['status']), (False, 'blocked'))
                self.assertIn(message, '\n'.join(report['errors']))


if __name__ == '__main__':
    unittest.main()
