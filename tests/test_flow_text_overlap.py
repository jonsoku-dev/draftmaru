"""Acceptance checks for newly intersecting text boxes in a screen-scoped READ."""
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
from flow_text_geometry import inspect_text_geometry
from review_reports import flow_has_issues, render_flow
from test_flow_inspection import write_flow


class TextOverlapTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.graph, self.read = write_flow(Path(tmp))
        self.current = Path(tmp) / 'after.json'
        source = json.loads(self.graph.read_bytes())
        self.screen = source['nodes'][0]
        for i, screen in enumerate(source['nodes'], 1):
            left = screen['elements'][-1]
            left['box']['width'] = 120
            left['text']['textAlignHorizontal'] = 'center'
            right = deepcopy(left)
            right['id'] = f's{i}-private-peer'
            right['box'].update(x=548, width=72)
            right['text']['characters'] = 'Private content'
            screen['elements'].append(right)
            node = next(n for n in self.read['nodes'] if n['id'] == f'{i}:2')
            node.update(elementId=left['id'], **left['box'])
            peer = dict(node, id=f'{i}:77', elementId=right['id'], name='private-layer', **right['box'])
            self.read['nodes'].append(peer)
            self.read['web_design']['screens'][i-1]['editable_node_count'] += 1
            if i == 1:
                self.left, self.right = node, peer
        self.graph.write_text(json.dumps(source))
        digest = hashlib.sha256(self.graph.read_bytes()).hexdigest()
        self.read['graph_sha256'] = self.read['web_design']['graph_sha256'] = digest

    def widen(self, width):
        self.left.update(x=460 - width / 2, width=width)

    def inspect(self, before=None):
        baseline = None
        if before:
            baseline = self.current.with_name('before.json')
            baseline.write_text(json.dumps(before))
            self.read['observed_at'] = '2026-08-10T01:28:45Z'
        self.current.write_text(json.dumps(self.read))
        return inspect_flow(self.graph, self.current, baseline_path=baseline, require_text_geometry=True)

    def test_centered_labels_can_collide_without_crossing_parent_or_losing_alignment(self):
        self.widen(228)
        self.current.write_text(json.dumps(self.read))
        for flag in ('--strict', '--require-text-geometry'):
            result = subprocess.run([sys.executable, '-B', ROOT / 'tools/design_actions.py', 'inspect-flow',
                                     '--graph', self.graph, '--readback', self.current, flag],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 1, 'strict read accepted a 26 px text collision')
            report = json.loads(result.stdout)
            first, second = report['screens']
            self.assertTrue(flow_has_issues(report))
            self.assertEqual((first['issues'], first['status']), (['text_overlap'], 'unverified'))
            self.assertEqual(first['links'][0]['status'], 'current')
            self.assertEqual(second['status'], 'current')
            geometry = first['text_geometry']
            self.assertEqual((geometry['status'], geometry['measured']), ('failed', 2))
            pair, = geometry['findings']
            self.assertEqual((pair['element'], pair['peer']), (3, 4))
            self.assertEqual((pair['overlap_x'], pair['overlap_y']), (26, 24))
            html = render_flow(report)
            for marker in ('겹침', '26', '24'):
                self.assertIn(marker, html)
            for private in ('s1-private-peer', 'private-layer', 'Private content', '1:77', 'private-file-key'):
                self.assertNotIn(private, result.stdout + html)

    def test_contact_rounding_and_separation_are_not_collisions(self):
        for width in (120, 176, 177):
            self.widen(width)
            self.assertFalse(flow_has_issues(self.inspect()))
        self.widen(178)
        self.assertEqual(self.inspect()['screens'][0]['issues'], ['text_overlap'])
        self.screen['elements'][-1]['box']['y'] = self.right['y'] = 64
        self.assertEqual(self.geometry()['status'], 'current')

    def geometry(self):
        members = {n['id']: n for n in self.read['nodes'] if n['screenKey'] == self.left['screenKey']}
        return inspect_text_geometry(self.screen, '1:1', members)

    def test_growing_line_height_and_reversed_read_order(self):
        self.screen['elements'][-1]['box'].update(x=400, y=72)
        self.right.update(x=400, y=72)
        self.left.update(y=20, height=64)
        first = self.geometry()
        self.read['nodes'].reverse()
        self.assertEqual(first, self.geometry())
        self.assertEqual(first['status'], 'failed')
        pair, = first['findings']
        self.assertEqual((pair['overlap_x'], pair['overlap_y']), (72, 12))

    def test_nested_parent_and_incomplete_mapping(self):
        frame, _, left, right = self.screen['elements']
        left.update(path=[frame['id']], box=dict(x=60, y=50, width=40, height=24))
        right.update(path=[frame['id']], box=dict(x=120, y=50, width=40, height=24))
        self.read['nodes'].append(dict(self.left, id='parent', type='FRAME', parentId='1:1',
                                       elementId=frame['id'], **frame['box']))
        self.left.update(parentId='parent', x=25, y=10, width=70)
        self.right.update(parentId='parent', x=85, y=10, width=70)
        findings = self.geometry()['findings']
        self.assertEqual(len(findings), 1, 'expected a measured nested collision')
        pair, = findings
        self.assertEqual((pair['issue'], pair['overlap_x']), ('text_overlap', 10))
        self.read['nodes'].append(dict(self.left, id='ambiguous'))
        result = self.geometry()
        self.assertEqual(result['status'], 'unverified')
        self.assertEqual([item['issue'] for item in result['findings']], ['text_geometry_unverified'])

    def test_many_collisions_have_a_bounded_report_and_exact_remainder(self):
        template = self.screen['elements'][-1]
        self.screen['elements'] = []
        self.read['nodes'] = [self.read['nodes'][0]]
        for i in range(12):
            element = dict(template, id=f'label-{i}', box=dict(x=400+i*10, y=40, width=8, height=24))
            self.screen['elements'].append(element)
            self.read['nodes'].append(dict(self.left, id=f'node-{i}', elementId=element['id'],
                                           x=304+i*10, width=200))
        result = self.geometry()
        pairs = [item for item in result['findings'] if item['issue'] == 'text_overlap']
        self.assertEqual(len(pairs), 50)
        self.assertEqual(len({(item['element'], item['peer']) for item in pairs}), 50)
        self.assertEqual(result['overlap_omitted'], 16)

    def test_source_overlap_and_different_parents_are_preserved(self):
        peer = self.screen['elements'][-1]
        peer['box']['x'] = self.right['x'] = 478
        self.assertEqual(self.geometry()['status'], 'current')
        peer['box']['x'] = 548
        peer['path'] = ['s1-tab-a']
        parent = self.screen['elements'][0]
        parent['box'].update(x=200, y=0, width=620)
        self.right.update(x=348, parentId='other-parent')
        self.read['nodes'].append(dict(self.right, id='other-parent', type='FRAME', parentId='1:1',
                                       elementId=parent['id'], **parent['box']))
        self.widen(228)
        self.assertEqual(self.geometry()['status'], 'current')

    def test_missing_evidence_cannot_resolve_collision_but_a_measured_fix_can(self):
        self.widen(228)
        earlier = deepcopy(self.read)
        self.widen(120)
        fixed = self.inspect(earlier)
        self.assertEqual(fixed['screens'][0]['comparison']['resolved'], ['text_overlap'])
        self.assertFalse(flow_has_issues(fixed))
        self.right.pop('width')
        unknown = self.inspect(earlier)['screens'][0]
        self.assertIn('text_geometry_unverified', unknown['issues'])
        self.assertNotIn('text_overlap', unknown['comparison']['resolved'])
        self.assertIn('text_overlap', unknown['comparison']['inconclusive'])
