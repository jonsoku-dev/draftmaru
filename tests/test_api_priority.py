import json
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'skills/draftmaru/scripts'))
import api_priority
import native_api_probe
import design_type_review_graph
from graph import validate_graph
from review_api_coverage import observed_member_evidence
from review_api_coverage import PUBLIC_OBSERVATION_OVERLAYS


class ApiPriorityTest(unittest.TestCase):
    def test_receipt_overlays_report_baseline_and_current_exact_key_union(self):
        baseline_overlay = json.loads(PUBLIC_OBSERVATION_OVERLAYS[0].read_text())
        baseline = api_priority.build(overlays=[baseline_overlay])
        current = api_priority.build(include_public_overlays=True)
        audit = json.loads(api_priority.AUDIT.read_text())
        base_graph = json.loads(api_priority.OBSERVATIONS.read_text())
        baseline_keys = {row['key'] for row in audit['members']
            if row['release_status']['candidate']['status'] == 'observed'}
        baseline_keys.update(observed_member_evidence(audit, base_graph))
        for path in PUBLIC_OBSERVATION_OVERLAYS[:2]:
            baseline_keys.update(observed_member_evidence(audit, json.loads(path.read_text()), require_receipts=True))
        current_overlay_keys = set()
        for path in PUBLIC_OBSERVATION_OVERLAYS[2:]:
            current_overlay_keys.update(observed_member_evidence(audit, json.loads(path.read_text()), require_receipts=True))
        expected_remaining = len(audit['members']) - len(baseline_keys | current_overlay_keys)
        self.assertEqual(baseline['source']['unobserved_members'], 1232)
        self.assertEqual(current['source']['unobserved_members'], expected_remaining)
        report = json.loads(subprocess.check_output(
            [sys.executable, str(ROOT / 'tools/review_api_coverage.py')], text=True))
        self.assertEqual((report['baseline_release'], report['baseline_observed'],
                          report['before_032_unobserved'], report['this_release'],
                          report['newly_observed'], report['remaining_without_live_member_evidence']),
                         ('0.31.0', len(baseline_keys), len(audit['members']) - len(baseline_keys),
                          '0.32.0', len(current_overlay_keys - baseline_keys), expected_remaining))

    def test_inventory_keeps_every_exact_audit_key_and_real_graph_status(self):
        audit = json.loads(api_priority.AUDIT.read_text())
        graph = json.loads(api_priority.OBSERVATIONS.read_text())
        inventory = api_priority.build(audit, graph)
        self.assertEqual(len(inventory['rows']), len(audit['members']))
        self.assertEqual({row['api_member_id'] for row in inventory['rows']},
                         {row['key'] for row in audit['members']})
        observed = set(observed_member_evidence(audit, graph))
        self.assertEqual(inventory['source']['observed_graph_member_ids'], len(observed))
        self.assertEqual(inventory['source']['unobserved_members'], 1255)
        for row in inventory['rows']:
            self.assertTrue(row['priority_reasons'])
            self.assertIn('receiver_types', row)
            self.assertIn(row['design_scope'], {'design-node', 'shared-node', 'design-api',
                'figjam-only', 'slides-only', 'other-editor-only', 'runtime-object-unresolved',
                'other-runtime-node', 'type-only', 'unresolved'})
            if row['api_member_id'] in observed:
                self.assertEqual(row['evidence_status'], 'observed-in-observation-graph')
                self.assertTrue(row['observation_evidence'])
        self.assertTrue(all(row['evidence_status'] != 'success' for row in inventory['rows']))
        text_case = next(row for row in inventory['rows'] if row['name'] == 'textCase')
        self.assertIn('TEXT', text_case['receiver_types'])
        css_method = next(row for row in inventory['rows'] if row['name'] == 'getCSSAsync')
        self.assertEqual(css_method['feasibility'], 'read-only-method')
        self.assertEqual(css_method['method_requirement'], 'purpose-approved-read-only-method-map')
        component_method = next(row for row in inventory['rows'] if row['name'] == 'createComponentFromNode')
        self.assertEqual(component_method['feasibility'], 'owned-write-method')
        self.assertTrue(any('reusable component' in reason for reason in component_method['priority_reasons']))
        font_list = next(row for row in inventory['rows'] if row['name'] == 'listAvailableFontsAsync')
        self.assertEqual(font_list['feasibility'], 'read-only-method')

    def test_feasible_queue_filters_unobserved_rows(self):
        inventory = api_priority.build()
        rows = api_priority.queue(inventory, limit=40, feasible_only=True)
        self.assertLessEqual(len(rows), 40)
        self.assertTrue(all(row['evidence_status'] not in ('observed', 'observed-in-observation-graph')
                            and row['feasibility'] in ('readable-property', 'read-only-method', 'owned-write-method')
                            for row in rows))
        self.assertEqual(rows, sorted(rows, key=lambda row: (-row['priority_score'], row['api_member_id'])))
        all_unobserved = api_priority.queue(inventory, limit=10000)
        self.assertEqual(len(all_unobserved), 1255)
        self.assertTrue(any(row['feasibility'] in ('type-only', 'receiver-unresolved')
                            for row in all_unobserved))
        top = all_unobserved[:40]
        self.assertTrue(all(row['feasibility'] in ('readable-property', 'read-only-method', 'owned-write-method')
                            for row in top))
        self.assertTrue(any(row['name'] == 'textWrapStyle' and 'TEXT' in row['receiver_types']
                            for row in top))
        by_receiver = api_priority.queue(inventory, receiver='TEXT')
        self.assertTrue(by_receiver)
        self.assertTrue(all('TEXT' in row['receiver_types'] for row in by_receiver))
        self.assertFalse(api_priority.queue(inventory, receiver='BaseNonResizableTextMixin'))
        design_rows = api_priority.queue(inventory, limit=None, design_only=True)
        self.assertTrue(design_rows)
        self.assertTrue(all(row['design_scope'] in {'design-node', 'shared-node', 'design-api'}
                            for row in design_rows))
        self.assertFalse(any(row['design_scope'] in {'figjam-only', 'slides-only'} for row in design_rows))
        self.assertTrue(api_priority.queue(inventory, limit=10, receiver='FRAME', design_only=True))
        self.assertFalse(api_priority.queue(inventory, limit=10, receiver='CONNECTOR', design_only=True))

    def test_writable_property_is_still_readable_and_unapproved_methods_need_scenario(self):
        base = {'owner': 'LayoutMixin', 'name': 'resizeWithoutConstraints', 'kind': 'MethodSignature',
            'signature': 'resizeWithoutConstraints(width: number, height: number): void', 'readonly': False,
            'official_declaration': {'documented_editors': ['figma'], 'required_permissions': [],
                                    'restricted_access': False, 'restrictions': []},
            'type_surface': {'class': 'runtime-object-member'}, 'release_status': {'candidate': {'status': 'unresolved'}}}
        unapproved = api_priority._priority(base, [], ['FRAME'])
        self.assertEqual(unapproved['feasibility'], 'method-needs-scenario')
        approved = dict(base, name='resize', signature='resize(width: number, height: number): void')
        approved_result = api_priority._priority(approved, [], ['FRAME'])
        self.assertEqual(approved_result['feasibility'], 'owned-write-method')
        gate = dict(base, owner='BaseNonResizableTextMixin', name='setRangeFontName',
            official_declaration={'documented_editors': ['figjam'], 'required_permissions': ['current-user'],
                                  'restricted_access': True, 'restrictions': []})
        gated = api_priority._priority(gate, [], ['TEXT'])
        self.assertEqual(gated['feasibility'], 'editor-or-permission-gated')
        self.assertEqual(gated['method_requirement'], 'scenario-review-required')
        writable_property = dict(base, owner='LayoutMixin', name='cornerRadius', kind='PropertySignature',
            signature='cornerRadius: number', readonly=False)
        writable_property['type_surface'] = {'class': 'runtime-object-member'}
        readable = api_priority._priority(writable_property, [], ['RECTANGLE'])
        self.assertEqual(readable['feasibility'], 'readable-property')
        self.assertEqual(readable['access'], 'property-read')
        self.assertEqual(readable['write_capability'], 'writable-property')
        self.assertEqual(api_priority._design_scope(writable_property, readable)[0], 'design-node')

    def test_editor_specific_nodes_remain_in_the_denominator_as_out_of_scope(self):
        inventory = api_priority.build(include_public_overlays=True)
        sticky = next(row for row in inventory['rows'] if row['owner'] == 'StickyNode' and row['name'] == 'isWideWidth')
        slide = next(row for row in inventory['rows'] if row['owner'] == 'SlideNode' and row['name'] == 'isSkippedSlide')
        self.assertEqual(sticky['design_scope'], 'figjam-only')
        self.assertEqual(slide['design_scope'], 'slides-only')
        self.assertEqual(inventory['source']['audit_member_count'], 1382)
        all_unobserved = api_priority.queue(inventory, limit=None)
        self.assertEqual(len(all_unobserved), inventory['source']['unobserved_members'])
        design_queue = api_priority.queue(inventory, limit=None, design_only=True)
        self.assertEqual(design_queue, [row for row in all_unobserved
            if row['design_scope'] in {'design-node', 'shared-node', 'design-api'}])
        graph = design_type_review_graph.build_graph('FILE_KEY', '1:1')
        scope = json.loads(next(node['detail'] for node in graph['nodes'] if node['id'] == 'scope:lab'))
        queue_commands = [command for command in scope['queueCommands'] if '--receiver' in command]
        self.assertTrue(queue_commands)
        self.assertTrue(all('--design-only' in command for command in queue_commands))
        queue_by_receiver = {}
        for node in graph['nodes']:
            if not node['id'].startswith('figma:member:'):
                continue
            detail = json.loads(node['detail'])
            self.assertIn(detail['queue_receiver'], ('TEXT', 'FRAME', 'PluginAPI'))
            if detail['queue_position'] is not None:
                if detail['queue_receiver'] not in queue_by_receiver:
                    queue_by_receiver[detail['queue_receiver']] = api_priority.queue(
                        inventory, limit=None, receiver=detail['queue_receiver'], design_only=True)
                queued = queue_by_receiver[detail['queue_receiver']][detail['queue_position'] - 1]
                self.assertEqual(queued['api_member_id'], detail['api_member_id'])
                self.assertIn(queued['design_scope'], {'design-node', 'shared-node', 'design-api'})

    def test_dynamic_page_write_only_property_points_to_its_async_read_method(self):
        inventory = api_priority.build(include_public_overlays=True)
        prop = next(row for row in inventory['rows']
                    if row['owner'] == 'InstanceNode' and row['name'] == 'mainComponent')
        method = next(row for row in inventory['rows']
                      if row['owner'] == 'InstanceNode' and row['name'] == 'getMainComponentAsync')
        self.assertEqual(prop['feasibility'], 'write-only-in-dynamic-page')
        self.assertEqual(prop['access'], 'property-write-only')
        self.assertEqual(method['feasibility'], 'read-only-method')
        instances = next(row for row in inventory['rows']
                         if row['owner'] == 'ComponentNode' and row['name'] == 'instances')
        get_instances = next(row for row in inventory['rows']
                             if row['owner'] == 'ComponentNode' and row['name'] == 'getInstancesAsync')
        self.assertEqual(instances['feasibility'], 'unavailable-in-dynamic-page')
        self.assertEqual(get_instances['feasibility'], 'read-only-method')

    def test_function_valued_properties_are_not_method_or_getter_candidates(self):
        inventory = api_priority.build(include_public_overlays=True)
        for owner, name in [('CodegenAPI', 'refresh'), ('UIAPI', 'onmessage')]:
            row = next(row for row in inventory['rows'] if row['owner'] == owner and row['name'] == name)
            self.assertEqual(row['feasibility'], 'function-valued-property')
            self.assertEqual(row['access'], 'function-valued-property')
        feasible = api_priority.queue(inventory, limit=None, feasible_only=True)
        self.assertFalse(any(row['feasibility'] == 'function-valued-property' for row in feasible))

    def test_graph_export_connects_entire_queue_to_members_use_cases_facts_and_status(self):
        inventory = api_priority.build()
        rows = api_priority.queue(inventory, limit=None)
        graph = api_priority.queue_graph(inventory, rows)
        by_id = {node['id']: node for node in graph['nodes']}
        edge_set = {(edge['from'], edge['to'], edge['type']) for edge in graph['edges']}
        priority_ids = {node_id for node_id in by_id if node_id.startswith('priority:')}
        member_ids = {node_id for node_id in by_id if node_id.startswith('api-member:')}
        self.assertEqual(len(priority_ids), 1255)
        self.assertEqual(len(member_ids), 1255)
        for priority_id in priority_ids:
            api_id = priority_id.removeprefix('priority:')
            member_id = 'api-member:' + api_id
            self.assertIn((priority_id, member_id, 'prioritizes'), edge_set)
            self.assertTrue(any(source == priority_id and relation in ('classified as', 'has evidence status', 'has fact')
                                for source, _, relation in edge_set))
        self.assertIn('use-case:designer', by_id)
        self.assertIn('use-case:developer', by_id)
        self.assertIn('use-case:planner', by_id)
        self.assertTrue(all(edge['from'] in by_id and edge['to'] in by_id for edge in graph['edges']))
        errors, warnings = validate_graph(graph)
        self.assertEqual(errors, [])
        self.assertEqual(graph['validation'], {'status': 'structurally-valid', 'errors': [], 'warnings': warnings})

    def test_cli_default_joins_public_overlay_and_baseline_only_replays_029(self):
        tmp_root = ROOT / '.tmp'
        tmp_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=tmp_root) as temporary:
            default_path = Path(temporary) / 'default.json'
            baseline_path = Path(temporary) / 'baseline.json'
            subprocess.run([sys.executable, str(ROOT / 'tools/api_priority.py'), 'build',
                '--out', str(default_path)], check=True, capture_output=True, text=True)
            subprocess.run([sys.executable, str(ROOT / 'tools/api_priority.py'), 'build',
                '--baseline-only', '--out', str(baseline_path)], check=True, capture_output=True, text=True)
            default = json.loads(default_path.read_text())
            baseline = json.loads(baseline_path.read_text())
            self.assertEqual(baseline['source']['overlay_graph_ids'], [])
            self.assertIn('flow-editor-observations-030', default['source']['overlay_graph_ids'])
            self.assertLess(default['source']['unobserved_members'], baseline['source']['unobserved_members'])
            default_keys = {row['api_member_id'] for row in default['rows']
                            if row['evidence_status'] == 'observed-in-observation-graph'}
            baseline_keys = {row['api_member_id'] for row in baseline['rows']
                             if row['evidence_status'] == 'observed-in-observation-graph'}
            self.assertGreater(len(default_keys - baseline_keys), 0)

    def test_the_first_documented_command_works_in_a_fresh_clone(self):
        guide = (ROOT / 'docs/api-priority.md').read_text(encoding='utf-8')
        command = guide.split('```sh\n')[1].splitlines()[0].split()
        self.assertEqual(command[:3], ['python3', '-B', 'tools/api_priority.py'])
        with tempfile.TemporaryDirectory() as temporary:
            result = subprocess.run([sys.executable, '-B', str(ROOT / command[2]), *command[3:]], cwd=temporary, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((Path(temporary) / command[-1]).is_file())

    def test_group_and_vector_targets_are_exact_receiver_candidates(self):
        selection = {'schema': native_api_probe.SELECTION_SCHEMA,
            'fileKey': 'SampleDesignFile', 'pageId': '1:1', 'nodes': [
                {'semantic_id': 'mask-group', 'observed_node_id': '2:1', 'observed_type': 'GROUP'},
                {'semantic_id': 'grid-frame', 'observed_node_id': '2:2', 'observed_type': 'FRAME'}]}
        plan = native_api_probe.prepare(selection, file_key=selection['fileKey'], page_id=selection['pageId'])
        catalog = native_api_probe.load_catalog()
        audit = json.loads(native_api_probe.AUDIT_PATH.read_text())
        audit_rows = native_api_probe._audit_rows(catalog, audit)
        vector_fields = {row['property'] for row in native_api_probe.candidates_for_type(catalog, audit_rows, 'VECTOR')}
        self.assertTrue({'strokeAlign', 'strokeCap', 'strokeJoin', 'dashPattern',
                         'absoluteTransform', 'relativeTransform'} <= vector_fields)
        self.assertIn('GROUP', plan['nodeTypeInterfaces'])
        self.assertTrue(all(row['receiver_type'] in ('GROUP', 'FRAME')
                            for rows in plan['candidatesByType'].values() for row in rows))

    def test_unlinked_observed_member_node_does_not_count(self):
        audit = json.loads(api_priority.AUDIT.read_text())
        graph = json.loads(api_priority.OBSERVATIONS.read_text())
        before = api_priority.build(audit, graph)
        linked = set(observed_member_evidence(audit, graph))
        unlinked_row = next(row for row in audit['members'] if row['key'] not in linked
                            and row['release_status']['candidate']['status'] != 'observed')
        graph['nodes'].append({'id': unlinked_row['key'], 'type': 'figma', 'status': 'observed',
            'title': unlinked_row['owner'] + '.' + unlinked_row['name']})
        after = api_priority.build(audit, graph)
        self.assertEqual(after['source']['observed_graph_member_ids'], before['source']['observed_graph_member_ids'])
        row = next(item for item in after['rows'] if item['api_member_id'] == unlinked_row['key'])
        self.assertEqual(row['release_status'], 'unresolved')
        self.assertEqual(row['observation_evidence'], [])
        self.assertEqual(after['source']['unobserved_members'], 1255)

    def test_overlay_requires_linked_fresh_timestamped_success_receipt(self):
        audit = json.loads(api_priority.AUDIT.read_text())
        candidate = next(row for row in audit['members']
                         if row['release_status']['candidate']['status'] == 'unresolved')
        base = {'version': 1, 'id': 'priority-empty-base', 'nodes': [], 'edges': []}
        stamp = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
        evidence = {'id': 'OBS-new-batch', 'type': 'test', 'status': 'observed', 'source': 'native-readback',
                    'observed_at': stamp, 'receipt_sha256': 'a' * 64, 'getter_counts': {'success': 1}}
        member = {'id': candidate['key'], 'type': 'figma', 'status': 'observed',
                  'title': candidate['owner'] + '.' + candidate['name']}
        overlay = {'version': 1, 'id': 'priority-overlay', 'nodes': [evidence, member],
                   'edges': [{'from': evidence['id'], 'to': member['id'], 'type': 'observed member'}]}
        result = api_priority.build(audit, base, overlays=[overlay])
        row = next(item for item in result['rows'] if item['api_member_id'] == candidate['key'])
        self.assertEqual(row['evidence_status'], 'observed-in-observation-graph')
        self.assertEqual(row['observation_evidence'][0]['observed_at'], stamp)
        resize = next(row for row in audit['members'] if row['owner'] == 'LayoutMixin' and row['name'] == 'resize')
        operation = {'version': 1, 'id': 'priority-operation-overlay', 'nodes': [
            {'id': 'OBS-owned-write', 'type': 'test', 'status': 'observed', 'source': 'owned-fixture',
             'observed_at': stamp, 'receipt_sha256': 'b' * 64, 'operation_counts': {'success': 1}},
            {'id': resize['key'], 'type': 'figma', 'status': 'observed',
             'title': resize['owner'] + '.' + resize['name']}],
            'edges': [{'from': 'OBS-owned-write', 'to': resize['key'], 'type': 'observed member'}]}
        operation_result = api_priority.build(audit, base, overlays=[operation])
        operation_row = next(item for item in operation_result['rows'] if item['api_member_id'] == resize['key'])
        self.assertEqual(operation_row['evidence_status'], 'observed-in-observation-graph')
        invalid = json.loads(json.dumps(overlay))
        invalid['nodes'][0].pop('observed_at')
        with self.assertRaisesRegex(ValueError, 'timestamped receipt'):
            api_priority.build(audit, base, overlays=[invalid])
        future = json.loads(json.dumps(overlay))
        future['nodes'][0]['observed_at'] = '2099-01-01T00:00:00Z'
        with self.assertRaisesRegex(ValueError, 'timestamped receipt'):
            api_priority.build(audit, base, overlays=[future])
        dangling = {'version': 1, 'id': 'bad-shape', 'nodes': [],
                    'edges': [{'from': 'missing', 'to': 'member:bad', 'type': 'observed member'}]}
        with self.assertRaisesRegex(ValueError, 'edge'):
            api_priority.build(audit, dangling)
        duplicate = {'version': 1, 'id': 'duplicate-node', 'nodes': [
            {'id': 'same', 'type': 'test'}, {'id': 'same', 'type': 'figma'}], 'edges': []}
        with self.assertRaisesRegex(ValueError, 'Duplicate observation node'):
            api_priority.build(audit, duplicate)


if __name__ == '__main__':
    unittest.main()
