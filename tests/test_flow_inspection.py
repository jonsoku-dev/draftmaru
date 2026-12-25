"""Compare a captured graph to a synthetic, screen-scoped native read."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'tools'), str(Path(__file__).resolve().parent)]
import web_design
import test_web_design as fixtures


def write_flow(directory, kind='tabs'):
    graph_path = directory / 'graph.json'
    if kind == 'tabs':
        web_design.join_tab_observations(*fixtures.write_tab_inputs(directory), graph_path)
    elif kind == 'disclosure':
        web_design.join_disclosure_observations(*fixtures.write_disclosure_inputs(directory), graph_path)
    elif kind == 'carousel':
        fixtures.write_carousel_evidence(directory)
        graph_path.write_text(json.dumps(fixtures.carousel_graph()))
    else:
        graph_path.write_text(json.dumps(fixtures.graph()))
    source = json.loads(graph_path.read_bytes())
    digest = hashlib.sha256(graph_path.read_bytes()).hexdigest()
    web = {'schema': 'draftmaru-web-design-receipt-v1', 'graph_id': source['id'],
           'graph_sha256': digest, 'screens': []}
    read = {'schema': 'draftmaru-web-screen-discovery-v1', 'readback_scope': 'screens',
            'graph_sha256': digest, 'observed_at': '2026-08-10T01:23:45.000Z',
            'native_edit': {'operation': 'read', 'applied': False, 'plan_sha256': 'a' * 64},
            'fileKey': 'private-file-key', 'pageId': '0:1', 'nodes': [], 'web_design': web}
    contract = source.get(kind)
    frames = {} if not contract else {s['id']: f"{s['index'] + 1}:1" for s in contract['states']}
    for i, screen in enumerate(source['nodes'], 1):
        frame = f'{i}:1'
        viewport = {k: screen['layout'][k] for k in ('width', 'height')}
        root = {'id': frame, 'parentId': '0:1', 'screenKey': source['id'] + '/' + screen['id'],
                'type': 'FRAME', 'elementId': None, **viewport}
        read['nodes'].append(root)
        read['nodes'].append(dict(root, id=f'{i}:2', parentId=frame, type='TEXT'))
        receipt = {'screen_id': screen['id'], 'frame_id': frame, 'status': 'current',
                   'viewport': viewport, 'component_mains': [], 'editable_node_count': 1,
                   'scene_fingerprint': '1:' + 'f' * 32}
        web['screens'].append(receipt)
        if not contract:
            continue
        start = frames[contract['initialState']]
        flow = web.setdefault(kind, {'frame_key': contract['frameKey'], 'status': 'current',
            'initial_state': contract['initialState'], 'flow_start_node_id': start,
            'flow_start': {'node_id': start, 'name': 'Flow 2', 'status': 'current'}, 'states': []})
        state = contract['states'][i - 1]
        row = {'state_id': state['id'], 'screen_id': screen['id'], 'frame_id': frame,
               'status': 'current', 'hotspots': [], 'controls': [], 'reactions': []}
        flow['states'].append(row)
        for edge in contract['transitions']:
            if edge['from'] != state['id']:
                continue
            trigger = edge['trigger']
            route = {'edge_id': edge['id'], 'input': trigger, 'trigger': 'ON_CLICK', 'status': 'current',
                     'boundary': False, 'timeout': None, 'transition': None, 'destination_id': frames[edge['to']]}
            if kind == 'carousel':
                flow.update(autoplay=contract['autoplay'], wrap=contract['wrap'])
                if trigger == 'autoplay':
                    row['reactions'].append(dict(route, node_id=frame, trigger='AFTER_TIMEOUT', timeout=5))
                    continue
                left = trigger == 'swipe_right'
                route.update(trigger='ON_DRAG', side='left' if left else 'right',
                             transition={'type': 'PUSH', 'direction': 'RIGHT' if left else 'LEFT',
                                         'easing': {'type': 'EASE_OUT'}, 'duration': 0.3, 'matchLayers': False})
                box = {'x': 0 if left else 195, 'y': 200, 'width': 195, 'height': 420}
            else:
                box = next(e['box'] for e in screen['elements'] if e['id'] == edge['controlElementId'])
            node_id = f"{i}:{len(row['hotspots']) + 3}"
            row['hotspots'].append(dict(route, node_id=node_id, **box))
            read['nodes'].append(dict(root, id=node_id, parentId=frame, **box))
            receipt['editable_node_count'] += 1
    return graph_path, read


class FlowInspectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.graph, self.read = write_flow(self.root)
        self.web = self.read['web_design']
        self.flow = self.web['tabs']
        self.edges = self.flow['states'][0]['hotspots']

    def inspect(self, **kwargs):
        from flow_inspection import inspect_flow
        path = self.root / 'read.json'
        path.write_text(json.dumps(self.read))
        return inspect_flow(self.graph, path, **kwargs)

    def test_changed_frame_is_distinct_from_a_working_click(self):
        self.web['screens'][0]['status'] = 'changed'
        result = self.inspect()
        self.assertEqual(result['issues'], [])
        self.assertEqual(result['entry'], 'WEB-tabs-1')
        first, second = result['screens']
        self.assertEqual(first['status'], 'changed')
        self.assertEqual(first['issues'], ['frame_changed'])
        self.assertEqual(first['links'][0]['status'], 'current')
        self.assertEqual(first['links'][0]['target'], second['id'])
        self.assertEqual(second['issues'], [])
        for private in ('private-file-key', 'frame_id', 'preview', 'approved', str(self.root)):
            self.assertNotIn(private, json.dumps(result))
        image = self.inspect(include_previews=True)['screens'][0]['preview']
        self.assertEqual(base64.b64decode(image), fixtures.PNG_SAMPLE)

    def test_forged_current_click_cannot_prove_reachability_or_return(self):
        self.edges[0]['destination_id'] = '1:1'
        first, second = self.inspect()['screens']
        self.assertEqual(first['links'][0]['status'], 'changed')
        self.assertIn('unreachable', second['issues'])
        self.edges.clear()
        self.assertIn('edge_missing', self.inspect()['screens'][0]['issues'])
        self.flow['states'][1]['hotspots'].clear()
        self.assertIn('no_return', self.inspect()['screens'][1]['issues'])

    def test_duplicate_unexpected_and_misaligned_hits(self):
        self.edges.append(dict(self.edges[0]))
        first = self.inspect()['screens'][0]
        self.assertIn('edge_duplicate', first['issues'])
        self.assertNotEqual(first['links'][0]['status'], 'current')
        self.edges[1]['edge_id'] = 'other'
        self.assertIn('edge_unexpected', self.inspect()['screens'][0]['issues'])
        self.edges.pop()
        self.edges[0]['x'] += 1
        self.assertIn('edge_changed', self.inspect()['screens'][0]['issues'])

    def test_wrong_start_and_source(self):
        self.flow['flow_start']['node_id'] = '2:1'
        self.assertIsNone(self.inspect()['entry'])
        self.flow['states'][0]['screen_id'] = 'WEB-tabs-2'
        self.assertIn('state_mapping', self.inspect()['screens'][0]['issues'])

    def test_instance_and_master_must_be_in_observed_scope(self):
        first = self.web['screens'][0]
        first['component_mains'] = [{'instance_id': '1:2', 'main_id': '2:2'}]
        self.read['nodes'][1]['type'] = 'INSTANCE'
        self.read['nodes'][4]['type'] = 'COMPONENT'
        result = self.inspect()['screens']
        self.assertEqual(result[0]['instances'], 1)
        self.assertEqual(result[1]['masters'], 1)
        self.assertEqual(result[0]['issues'], [])
        first['component_mains'][0]['main_id'] = '2:3'
        self.assertIn('component_mapping', self.inspect()['screens'][0]['issues'])
        first['component_mains'].clear()
        self.assertIn('component_mapping', self.inspect()['screens'][0]['issues'])

    def test_a_main_in_the_component_section_lies_outside_every_screen(self):
        graph = json.loads(self.graph.read_bytes())
        for i, node in enumerate(graph['nodes'], 1):
            node['elements'].append({'id': 'go', 'kind': 'component', 'componentKey': 'control-button', 'path': [], 'box': {'x': 0, 'y': 0, 'width': 80, 'height': 20}})
            self.read['nodes'].append(dict(next(n for n in self.read['nodes'] if n['id'] == f'{i}:2'), id=f'{i}:9', type='INSTANCE', elementId='go'))
            self.web['screens'][i - 1].update(component_mains=[{'instance_id': f'{i}:9', 'main_id': '9:9', 'section_id': '9:1'}],
                                              editable_node_count=self.web['screens'][i - 1]['editable_node_count'] + 1)

        def inspect():
            self.graph.write_text(json.dumps(graph))
            self.read['graph_sha256'] = self.web['graph_sha256'] = hashlib.sha256(self.graph.read_bytes()).hexdigest()
            return self.inspect()['screens']
        result = inspect()
        self.assertEqual([('component_mapping' in s['issues'], s['instances'], s['masters']) for s in result], [(False, 1, 1), (False, 1, 0)])
        # Two controls of a different height cannot have the same main.
        graph['nodes'][1]['elements'][-1]['box']['height'] = 40
        self.assertEqual(['component_mapping' in s['issues'] for s in inspect()], [False, True])

    def test_the_mark_of_a_gap_is_no_broken_component(self):
        self.graph, self.read = write_flow(self.root, 'plain')
        graph = json.loads(self.graph.read_bytes())
        graph['nodes'][0]['elements'].append({'id': 'gap', 'kind': 'annotation', 'path': [], 'label': 'embedded page (iframe)',
                                              'box': {'x': 0, 'y': 0, 'width': 20, 'height': 20}})
        self.graph.write_text(json.dumps(graph))
        self.web = self.read['web_design']
        self.read['graph_sha256'] = self.web['graph_sha256'] = hashlib.sha256(self.graph.read_bytes()).hexdigest()
        self.read['nodes'][1].update(type='INSTANCE', elementId='gap')
        for mains in ([{'instance_id': '1:2', 'main_id': '9:9'}], []):
            self.web['screens'][0]['component_mains'] = mains
            with self.subTest(mains=mains):
                self.assertNotIn('component_mapping', self.inspect()['screens'][0]['issues'])
                self.assertEqual(self.inspect()['screens'][0]['instances'], 0)

    def test_incomplete_scope(self):
        self.read['nodes'].clear()
        result = self.inspect()
        self.assertNotEqual(result['screens'][0]['status'], 'current')
        self.assertNotEqual(result['screens'][0]['links'][0]['status'], 'current')
        self.assertIsNone(result['entry'])

    def test_detached_nodes_and_incomplete_read_receipts(self):
        text = self.read['nodes'][1]
        text['parentId'] = text['id']
        self.assertIn('frame_mapping', self.inspect()['screens'][0]['issues'])
        self.read['native_edit'].pop('plan_sha256')
        with self.assertRaises(ValueError):
            self.inspect()

    def test_inferred_carousel_edges_are_not_proof_of_navigation(self):
        folder = self.root / 'carousel'
        folder.mkdir()
        self.graph, self.read = write_flow(folder, 'carousel')
        source = json.loads(self.graph.read_text())
        edge = source['carousel']['transitions'][0]
        edge.pop('evidence')
        edge['observed'] = False
        self.graph.write_text(json.dumps(source))
        digest = hashlib.sha256(self.graph.read_bytes()).hexdigest()
        self.read['graph_sha256'] = self.read['web_design']['graph_sha256'] = digest
        first = self.inspect()['screens'][0]
        self.assertEqual(first['links'][0]['status'], 'unverified')
        self.assertIn('edge_unverified', first['issues'])

    def test_requires_exact_graph_and_pinned_evidence_and_read_operation(self):
        self.read['native_edit']['operation'] = 'apply'
        with self.assertRaises(ValueError):
            self.inspect()
        self.read['native_edit']['operation'] = 'read'
        original = self.graph.read_bytes()
        self.graph.write_bytes(original + b' ')
        with self.assertRaises(ValueError):
            self.inspect()
        self.graph.write_bytes(original)
        (self.root / 'state.png').write_bytes(b'broken')
        with self.assertRaises(ValueError):
            self.inspect()

    def test_malformed_slide_duration_only_invalidates_its_link(self):
        folder = self.root / 'carousel'
        folder.mkdir()
        self.graph, self.read = write_flow(folder, 'carousel')
        states = self.read['web_design']['carousel']['states']
        drag = next(h for state in states for h in state['hotspots'] if h.get('transition'))
        drag['transition']['duration'] = '0.3'
        report = self.inspect()
        links = [link for screen in report['screens'] for link in screen['links']]
        self.assertEqual([link['id'] for link in links if link['status'] == 'changed'], [drag['edge_id']])
        self.assertTrue(any(link['status'] == 'current' for link in links))

    def test_other_supported_graphs(self):
        for kind in ('static', 'disclosure', 'carousel'):
            with self.subTest(kind=kind):
                folder = self.root / kind
                folder.mkdir()
                self.graph, self.read = write_flow(folder, kind)
                result = self.inspect()
                self.assertEqual(result['kind'], kind)
                self.assertEqual(result['issues'], [])
                self.assertTrue(all(not s['issues'] for s in result['screens']))
                if kind == 'carousel':
                    self.read['web_design'][kind]['states'][0]['reactions'][0]['timeout'] = 50
                    self.assertIn('edge_changed', self.inspect()['screens'][0]['issues'])
