"""Two scoped reads, from the same pinned synthetic interactive graph."""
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
from test_flow_inspection import write_flow
from flow_inspection import inspect_flow
from review_reports import flow_has_issues


class FlowComparisonTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.graph, self.before = write_flow(self.root)
        self.after = deepcopy(self.before)
        self.after['observed_at'] = '2026-08-10T01:25:45Z'
        self.origin = self.root/'before.json'
        self.current = self.root/'after.json'

    def inspect(self, **kwargs):
        self.origin.write_text(json.dumps(self.before))
        self.current.write_text(json.dumps(self.after))
        return inspect_flow(self.graph, self.current, baseline_path=self.origin, **kwargs)

    def test_stale_hotspot_observation_does_not_override_measured_position(self):
        hit = self.after['web_design']['tabs']['states'][0]['hotspots'][0]
        node = next(n for n in self.after['nodes'] if n['id'] == hit['node_id'])
        node['x'] += 12
        self.current.write_text(json.dumps(self.after))
        first = inspect_flow(self.graph, self.current)['screens'][0]
        self.assertIn('edge_changed', first['issues'], 'stale click coordinates must not pass')
        self.assertNotEqual(first['links'][0]['status'], 'current')

    def test_mismatched_and_reversed_reads_are_rejected(self):
        for path, bad in [(('pageId',), 'another-page'), (('fileKey',), 'other-file'),
                          (('observed_at',), self.after['observed_at']),
                          (('observed_at',), '2026-08-10T04:30:00+01:00'),
                          (('native_edit', 'plan_sha256'), 'f'*64),
                          (('web_design', 'graph_sha256'), 'a'*64),
                          (('native_edit', 'operation'), 'apply'), (('readback_scope',), 'page')]:
            with self.subTest(path=path, bad=bad):
                original = deepcopy(self.before)
                row = self.before if len(path)==1 else self.before[path[0]]
                row[path[-1]] = bad
                with self.assertRaises(ValueError):
                    self.inspect()
                self.before = original

    def test_moved_layer_and_font_are_measured_without_readback_text(self):
        for data in (self.before, self.after):
            data['nodes'][1].update(elementId='s1-code', x=24, y=9, fontSize=16,
                                    name='private layer', characters='private text')
        self.after['nodes'][1].update(x=4, y=9.001, fontSize=14)
        self.after['web_design']['screens'][0]['status'] = 'changed'
        result = self.inspect()
        self.assertEqual(result['comparison']['changed'], ['WEB-tabs-1'])
        diff = result['screens'][0]['comparison']
        self.assertEqual(diff['opened'], ['frame_changed'])
        self.assertEqual(diff['geometry'], 'partial')
        self.assertEqual([(c['field'], c['before'], c['after']) for c in diff['changes']],
                         [('x', 24, 4), ('fontSize', 16, 14)])
        for secret in ('private text', 'private layer', 'private-file-key', '1:2"', str(self.root)):
            self.assertNotIn(secret, json.dumps(result))

    def test_reparented_layer_must_not_claim_motion_between_coordinate_spaces(self):
        self.before['nodes'][1].update(x=40, y=32)
        self.after['nodes'][1].update(x=30, y=22, parentId='1:3')
        result = self.inspect()
        screen = result['screens'][0]
        self.assertEqual([d['field'] for d in screen['comparison']['changes']], ['reparented'])
        self.assertIn('evidence_conflict', screen['issues'])
        self.assertTrue(flow_has_issues(result))

    def test_legacy_read_does_not_assume_zero_and_notes_cannot_clear_an_issue(self):
        self.before['nodes'][1]['elementId'] = self.after['nodes'][1]['elementId'] = 's1-code'
        self.after['nodes'][1].update(x=10, y=8)
        self.after['web_design']['screens'][0]['status'] = 'changed'
        self.inspect()
        sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        notes_path = self.root/'notes.json'
        notes = dict(graph_sha256=sha(self.graph), initial_read_sha256=sha(self.origin),
                     final_read_sha256=sha(self.current),
                     after_import=[dict(screen='WEB-tabs-1', element='s1-code', delta_x=-20, reason='secret')])
        notes_path.write_text(json.dumps(notes))
        result = self.inspect(notes_path=notes_path)
        delta = result['screens'][0]['comparison']
        self.assertFalse(delta['changes'])
        self.assertEqual(delta['notes'][0]['delta_x'], -20)
        self.assertNotIn('secret', json.dumps(result))
        self.assertTrue(flow_has_issues(result))
        for key in ('graph_sha256', 'initial_read_sha256', 'final_read_sha256'):
            notes_path.write_text(json.dumps({**notes, key:'0'*64}))
            with self.assertRaises(ValueError):
                self.inspect(notes_path=notes_path)
        notes['after_import'][0]['element']='missing'
        notes_path.write_text(json.dumps(notes))
        with self.assertRaises(ValueError):
            self.inspect(notes_path=notes_path)

    def test_repair_is_distinct_from_repeated_and_new_issues(self):
        self.before['web_design']['tabs']['states'][0]['hotspots'][0]['x'] += 5
        result = self.inspect()
        self.assertGreater(result['comparison']['resolved'], 0)
        self.assertEqual(result['screens'][0]['links'][0]['previous_status'], 'changed')
        self.assertFalse(flow_has_issues(result))
        self.after['web_design']['tabs']['states'][0]['hotspots'][0]['x'] += 5
        repeated = self.inspect()
        self.assertEqual(repeated['comparison']['changed'], [])
        self.assertGreater(repeated['comparison']['remaining'], 0)
        self.assertTrue(flow_has_issues(repeated))

    def test_comparison_cli_reports_only_an_explicit_pair(self):
        self.inspect()
        cmd=[sys.executable,'-B',str(ROOT/'tools/design_actions.py'),'inspect-flow',
             '--graph',str(self.graph),'--readback',str(self.current)]
        basic = json.loads(subprocess.check_output(cmd))
        self.assertNotIn('comparison', basic)
        result=json.loads(subprocess.check_output([*cmd, '--baseline',str(self.origin),'--strict']))
        self.assertEqual(result['comparison']['changed'], [])
        self.assertEqual(result['comparison']['observed_at'], self.before['observed_at'])
        self.assertEqual(result['entry'], basic['entry'])

    def test_missing_coordinates_are_not_assumed_and_non_numbers_are_not_valid(self):
        result = self.inspect()
        self.assertEqual(result['screens'][0]['comparison']['geometry'], 'partial')
        for row in self.before['nodes'] + self.after['nodes']:
            row.pop('x', None)
            row.pop('y', None)
        result = self.inspect()
        self.assertEqual(result['screens'][0]['comparison']['geometry'], 'unavailable')
        self.assertEqual(result['comparison']['changed'], [])
        self.after['nodes'][1]['x'] = True
        self.assertIn('geometry_invalid', self.inspect()['screens'][0]['issues'])

    def test_large_layer_delta_is_bounded_without_losing_counts(self):
        for data in (self.before, self.after):
            for i in range(90):
                data['nodes'].append(dict(data['nodes'][1], id=f'1:{20+i}', x=i, y=0))
            data['web_design']['screens'][0]['editable_node_count'] += 90
        for row in self.after['nodes'][-90:]:
            row['x'] += 12
        delta = self.inspect()['screens'][0]['comparison']
        self.assertEqual(len(delta['changes']) + delta['omitted'], 90)
        self.assertLessEqual(len(delta['changes']), 50)

    def test_baseline_and_current_are_not_allowed_to_mix_files_or_implicit_evidence(self):
        self.inspect()
        for pair in ((None, self.current), (self.current, None)):
            with self.assertRaises(ValueError):
                inspect_flow(self.graph, self.current, baseline_path=pair[0], notes_path=pair[1])

    def test_counts_are_per_screen_and_exclude_global_diagnostics(self):
        self.after['nodes'].clear()
        result = self.inspect()
        self.assertIn('node_scope', result['comparison']['global']['opened'])
        self.assertEqual(result['comparison']['opened'], 2)
        self.assertTrue(all('node_scope' in s['comparison']['opened'] for s in result['screens']))

    def test_matching_xy_does_not_imply_font_was_observed(self):
        for data in (self.before, self.after):
            for row in data['nodes']:
                row.setdefault('x', 1)
                row.setdefault('y', 2)
        self.before['nodes'][1]['fontSize'] = 16
        delta = self.inspect()['screens'][0]['comparison']
        self.assertEqual(delta['geometry'], 'full')
        self.assertIn('fontSize', delta['unavailable_fields'])
        self.assertFalse(delta['changes'])

    def layer_pair(self):
        """The non-hotspot layer of the first screen, once per read."""
        rows = [data['nodes'][1] for data in (self.before, self.after)]
        for row in rows:
            row.update(type='TEXT', fillTypes=['SOLID'], effectTypes=[], isMask=False)
        return rows

    def changes(self):
        return [(c['field'], c['before'], c['after']) for c in self.inspect()['screens'][0]['comparison']['changes']]

    def test_paint_effect_type_and_mask_changes_are_reported_by_value(self):
        _, node = self.layer_pair()
        node.update(fillTypes=['SOLID', 'IMAGE'], effectTypes=['DROP_SHADOW'], isMask=True)
        self.assertEqual(self.changes(), [('fillTypes', ['SOLID'], ['SOLID', 'IMAGE']), ('effectTypes', [], ['DROP_SHADOW']), ('isMask', False, True)])

    def test_malformed_layer_evidence_is_refused(self):
        for values, message in ((dict(isMask='yes'), 'mask evidence'), (dict(fillTypes='IMAGE'), 'layer type evidence'), (dict(effectTypes=['drop shadow']), 'layer type evidence')):
            with self.subTest(values=values):
                self.layer_pair()[1].update(values)
                with self.assertRaisesRegex(ValueError, message):
                    self.inspect()

    def test_removed_added_and_replaced_layers_are_distinct(self):
        self.before['nodes'][1]['elementId'] = 's1-code'
        self.after['nodes'][1]['elementId'] = 's1-title'
        self.assertEqual(self.changes(), [('replaced', None, None)])
        self.after['nodes'][1].update(id='1:77', elementId='s1-code')
        self.assertEqual(sorted(c[0] for c in self.changes()), ['added', 'removed'])
