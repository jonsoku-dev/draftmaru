"""Public flow inspection of native line boxes, independently of route and frame receipts."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
from flow_inspection import inspect_flow
from review_reports import flow_has_issues, render_flow
from test_flow_inspection import write_flow


class TextGeometryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.graph, self.read = write_flow(self.root)
        self.current = self.root / 'current.json'
        self.source = json.loads(self.graph.read_bytes())
        self.elements = self.source['nodes'][0]['elements']
        self.label = self.elements[-1]
        self.label.update(path=['s1-tab-a'], box=dict(x=152, y=73, width=36, height=31))
        self.label['text'].update(textAlignHorizontal='center', lineHeight=98)
        self.parent = dict(self.read['nodes'][0], id='private-parent', parentId='1:1',
                           elementId='s1-tab-a', **self.elements[0]['box'])
        self.read['nodes'].append(self.parent)
        self.read['web_design']['screens'][0]['editable_node_count'] += 1
        self.node = self.read['nodes'][1]
        self.node.update(parentId=self.parent['id'], elementId=self.label['id'], x=129, y=0,
                         width=42, height=98, name='private-layer', characters='private-label')

    def inspect(self, previous=None):
        self.graph.write_text(json.dumps(self.source))
        digest = hashlib.sha256(self.graph.read_bytes()).hexdigest()
        baseline = None
        if previous:
            baseline = self.root / 'before.json'
            previous['graph_sha256'] = previous['web_design']['graph_sha256'] = digest
            baseline.write_text(json.dumps(previous))
            self.read['observed_at'] = '2026-08-10T01:25:45Z'
        self.read['graph_sha256'] = self.read['web_design']['graph_sha256'] = digest
        self.current.write_text(json.dumps(self.read))
        return inspect_flow(self.graph, self.current, baseline_path=baseline)

    def test_full_height_line_escapes_even_when_receipt_and_links_match(self):
        self.node['y'] = 17
        report = self.inspect()
        first, second = report['screens']
        self.assertIn('text_overflow', first['issues'], 'strict inspection missed native text overflow')
        self.assertIn('text_misaligned', first['issues'])
        self.assertEqual(first['status'], 'unverified')
        self.assertEqual(first['links'][0]['status'], 'current')
        self.assertFalse(second['issues'])
        findings = first['text_geometry']['findings']
        self.assertTrue(any(f.get('edge') == 'bottom' and f['px'] == 17 for f in findings))
        self.assertTrue(any(f.get('axis') == 'y' and f['expected'] == 0 for f in findings))
        for output in (json.dumps(report, ensure_ascii=False), render_flow(report)):
            self.assertIn('아래', output)
            self.assertIn('17 px', output)
            for private in ('private-parent', 'private-layer', 'private-label', 'private-file-key'):
                self.assertNotIn(private, output)
        result = subprocess.run([sys.executable, '-B', ROOT / 'tools/design_actions.py', 'inspect-flow',
                                 '--graph', self.graph, '--readback', self.current, '--strict'],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout), report)

    def test_interior_misalignment_is_distinct_from_width_drift(self):
        self.assertFalse(flow_has_issues(self.inspect()))
        self.node.update(x=140, y=46, height=20)
        first = self.inspect()['screens'][0]
        self.assertEqual(first['issues'], ['text_misaligned'])
        self.assertEqual({f['axis'] for f in first['text_geometry']['findings']}, {'x', 'y'})

    def test_edge_tolerance_and_intentionally_clipped_source(self):
        self.node.update(x=258.5)
        first = self.inspect()['screens'][0]
        self.assertNotIn('text_overflow', first['issues'])
        self.node.update(x=259)
        self.assertIn('text_overflow', self.inspect()['screens'][0]['issues'])
        self.label['box']['x'] = 286
        self.assertFalse(flow_has_issues(self.inspect()))
        self.node['y'] = -3
        findings = self.inspect()['screens'][0]['text_geometry']['findings']
        self.assertEqual([f.get('edge') for f in findings], ['top'])

    def test_source_overhang_is_not_unlimited_permission_to_cross_that_edge(self):
        self.label['box']['y'] = self.elements[0]['box']['y'] - 1
        self.node['y'] = -1.5
        self.assertFalse(flow_has_issues(self.inspect()))
        self.node['y'] = -6
        result = self.inspect()['screens'][0]
        if 'text_overflow' not in result['issues']:
            self.fail('native overhang exceeded the captured edge without a finding')
        finding, = result['text_geometry']['findings']
        self.assertEqual((finding['edge'], finding['px']), ('top', 6))
        self.assertEqual(result['status'], 'unverified')

    def test_fitted_native_width_preserves_trailing_or_proportional_insets(self):
        self.label['text']['textAlignHorizontal'] = 'left'
        self.label['box'].update(x=210, width=90)
        self.node.update(x=160, width=120)
        self.assertFalse(flow_has_issues(self.inspect()))
        self.label['box'].update(x=40, width=250)
        self.node.update(x=4, width=290)
        self.assertFalse(flow_has_issues(self.inspect()))
        self.node.update(x=10)
        self.assertIn('text_misaligned', self.inspect()['screens'][0]['issues'])

    def test_missing_coordinates_on_every_layer_cannot_pass_a_matched_screen(self):
        for node in self.read['nodes']:
            node.pop('x', None)
            node.pop('y', None)
        report = self.inspect()
        self.assertTrue(flow_has_issues(report))
        first, legacy = report['screens']
        self.assertIn('text_geometry_unverified', first['issues'])
        self.assertEqual(first['text_geometry']['measured'], 0)
        self.assertEqual(legacy['text_geometry']['status'], 'unavailable')
        self.assertIn('좌표', render_flow(report))

    def test_partial_or_ambiguous_measurements_do_not_certify_a_screen(self):
        for row, field, value in [(self.node, 'x', None), (self.node, 'height', 0),
                                  (self.parent, 'width', True), (self.parent, 'elementId', 's1-tab-b')]:
            with self.subTest(field=field):
                old = row[field]
                row[field] = value
                report = self.inspect()
                row[field] = old
                self.assertIn('text_geometry_unverified', report['screens'][0]['issues'])
        self.read['nodes'].append(dict(self.node, id='other'))
        self.read['web_design']['screens'][0]['editable_node_count'] += 1
        self.assertIn('text_geometry_unverified', self.inspect()['screens'][0]['issues'])

    def test_partial_evidence_reports_both_a_known_failure_and_an_unmeasured_run(self):
        self.elements.append(dict(self.label, id='extra'))
        self.node.update(y=17)
        first = self.inspect()['screens'][0]
        self.assertIn('text_overflow', first['issues'])
        self.assertIn('text_geometry_unverified', first['issues'])
        self.assertEqual(first['text_geometry']['expected'], 2)
        self.assertEqual(first['text_geometry']['measured'], 1)
        self.assertEqual(first['text_geometry']['status'], 'unverified')

    def test_component_label_box_is_parent_relative(self):
        self.label.update(kind='component', box=dict(x=450, y=75, width=300, height=98),
                          props=dict(labelBox=dict(x=132, y=33, width=36, height=31)))
        self.parent.update(type='COMPONENT', elementId=self.label['id'], x=450, y=75)
        self.assertFalse(flow_has_issues(self.inspect()))
        self.node.update(x=267)
        self.assertIn('text_overflow', self.inspect()['screens'][0]['issues'])

    def test_compare_distinguishes_measured_repair_from_missing_evidence(self):
        before = deepcopy(self.read)
        before['nodes'][1]['y'] = 17
        report = self.inspect(before)
        self.assertIn('text_overflow', report['screens'][0]['comparison']['resolved'])
        self.assertFalse(flow_has_issues(report))
        self.node.pop('y')
        report = self.inspect(before)
        diff = report['screens'][0]['comparison']
        self.assertIn('text_geometry_unverified', diff['opened'])
        self.assertNotIn('text_overflow', diff['resolved'])
        self.assertEqual(report['comparison']['resolved'], 0)
        self.assertTrue(flow_has_issues(report))
