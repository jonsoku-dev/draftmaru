import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = ROOT / '.tmp'
sys.path.insert(0, str(ROOT / 'tools'))
import figma_workspace
import graph_sync
import native_api_probe as probe

FILE_KEY = 'TEST_FILE_KEY'
PAGE_ID = '9001:1000'
SELECTION = {
    'schema': probe.SELECTION_SCHEMA,
    'fileKey': FILE_KEY,
    'pageId': PAGE_ID,
    'nodes': [
        {'semantic_id': 'demo-grid', 'observed_node_id': '9001:1001', 'observed_type': 'FRAME'},
        {'semantic_id': 'motion-dot', 'observed_node_id': '9001:1002', 'observed_type': 'ELLIPSE'},
        {'semantic_id': 'shape-union', 'observed_node_id': '9001:1003', 'observed_type': 'BOOLEAN_OPERATION'},
        {'semantic_id': 'motion-section', 'observed_node_id': '9001:1004', 'observed_type': 'SECTION'},
        {'semantic_id': 'booking-main', 'observed_node_id': '9001:1005', 'observed_type': 'COMPONENT'},
        {'semantic_id': 'booking-preview', 'observed_node_id': '9001:1006', 'observed_type': 'INSTANCE'},
        {'semantic_id': 'booking-label', 'observed_node_id': '9001:1007', 'observed_type': 'TEXT'},
        {'semantic_id': 'demo-cell', 'observed_node_id': '9001:1008', 'observed_type': 'RECTANGLE'},
        {'semantic_id': 'booking-family', 'observed_node_id': '9001:1009', 'observed_type': 'COMPONENT_SET'},
    ],
}


class NativeApiProbeTest(unittest.TestCase):
    def test_documented_read_methods_use_static_calls_and_safe_projection(self):
        plan = probe.prepare(SELECTION, file_key=FILE_KEY, page_id=PAGE_ID)
        catalog = probe.load_catalog()
        audit_rows = probe._audit_rows(catalog, json.loads(probe.AUDIT_PATH.read_text()))
        methods = {row['property'] for row in probe.candidates_for_type(catalog, audit_rows, 'TEXT')
                   if row['access'] == 'method'}
        self.assertEqual(methods, {'getCSSAsync', 'getRangeFontName', 'getRangeFontSize', 'getRangeFontWeight', 'getRangeFills'})
        method_rows = [row for row in probe.candidates_for_type(catalog, audit_rows, 'TEXT')
                       if row['access'] == 'method']
        plan['eligibleByType']['TEXT'].extend(method_rows)
        plan['candidatesByType']['TEXT'].extend(method_rows)
        TMP_ROOT.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TMP_ROOT) as temporary:
            config_path = Path(temporary) / 'config.json'
            config_path.write_text(json.dumps(plan))
            subprocess.run(['node', str(ROOT / 'tests/helpers/native_api_probe_methods.cjs'),
                            str(config_path), str(ROOT / 'figma-bridge/native_api_probe.js')], check=True)

    def test_dynamic_page_instance_uses_the_documented_async_main_component_getter(self):
        audit = json.loads(probe.AUDIT_PATH.read_bytes())
        member = next(row for row in audit['members']
                      if row['owner'] == 'InstanceNode' and row['name'] == 'getMainComponentAsync')
        selection = {'schema': probe.SELECTION_SCHEMA, 'fileKey': FILE_KEY, 'pageId': PAGE_ID,
            'nodes': [{'semantic_id': 'scene-instance', 'observed_node_id': '9001:1010',
                       'observed_type': 'INSTANCE'}], 'recheck_member_ids': [member['key']]}
        plan = probe.prepare(selection, file_key=FILE_KEY, page_id=PAGE_ID)
        TMP_ROOT.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TMP_ROOT) as temporary:
            config_path = Path(temporary) / 'config.json'
            config_path.write_text(json.dumps(plan))
            subprocess.run(['node', str(ROOT / 'tests/helpers/native_api_probe_instance.cjs'),
                            str(config_path), str(ROOT / 'figma-bridge/native_api_probe.js')], check=True)

    def test_exact_unobserved_candidate_can_be_targeted_without_reading_values(self):
        component = {'semantic_id': 'scene-component', 'observed_node_id': '9001:1011',
                     'observed_type': 'COMPONENT'}
        audit = json.loads(probe.AUDIT_PATH.read_bytes())
        member = next(row for row in audit['members']
                      if row['owner'] == 'VariantMixin' and row['name'] == 'variantProperties')
        selection = {'schema': probe.SELECTION_SCHEMA, 'fileKey': FILE_KEY, 'pageId': PAGE_ID,
            'nodes': [{'semantic_id': component['semantic_id'], 'observed_node_id': component['observed_node_id'],
                       'observed_type': component['observed_type']}], 'candidate_member_ids': [member['key']]}
        plan = probe.prepare(selection, file_key=FILE_KEY, page_id=PAGE_ID)
        TMP_ROOT.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TMP_ROOT) as temporary:
            config_path = Path(temporary) / 'config.json'
            config_path.write_text(json.dumps(plan))
            subprocess.run(['node', str(ROOT / 'tests/helpers/native_api_probe_instance.cjs'),
                            str(config_path), str(ROOT / 'figma-bridge/native_api_probe.js')], check=True)

    def test_workspace_admission_pins_selection_and_builds_public_read_only_task(self):
        TMP_ROOT.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TMP_ROOT) as temporary:
            root = Path(temporary).resolve()
            selection_path = root / 'selection.json'
            selection_path.write_text(json.dumps(SELECTION))
            args, options, pins = figma_workspace.arguments('discover', [
                '--file-key', FILE_KEY, '--page-id', PAGE_ID, '--api-probe', str(selection_path)])
            self.assertIn('--api-probe', options)
            self.assertIn('--api-probe', pins)

            direct = root / 'direct'
            graph_sync.discovery_bundle(FILE_KEY, PAGE_ID, [], direct, api_probe_path=str(selection_path))
            direct_manifest = json.loads((direct / 'manifest.json').read_text())
            direct_source = (direct / 'code.js').read_text()
            self.assertNotIn('enablePrivatePluginApi', direct_manifest)
            for excluded in ['page.findAll', 'readNativeSemantics', 'figma.variables', 'figma.getLocalTextStyles']:
                self.assertNotIn(excluded, direct_source)
            self.assertEqual(direct_source.count('figma.getNodeByIdAsync'), 1)
            subprocess.run(['node', '--check', str(direct / 'code.js')], check=True)
            self.assertIn("summary-read').hidden = !discovery || !!config.api_probe", (direct / 'ui.html').read_text())

            id_path = root / 'assigned-id.json'
            id_path.write_text(json.dumps({'id': '123456789'}))
            workspace = root / 'workspace'
            figma_workspace.init(workspace, id_path)
            admitted = figma_workspace.prepare(workspace, 'api-probe-0', 'Native API probe batch 0',
                'discover', ['--file-key', FILE_KEY, '--page-id', PAGE_ID, '--api-probe', str(selection_path)],
                infer_thread=False)
            task = next(row for row in figma_workspace.current(workspace)['tasks'] if row['key'] == 'api-probe-0')
            bundle = figma_workspace.task_artifacts(workspace, task)
            manifest = json.loads((bundle / 'manifest.json').read_text())
            self.assertEqual(manifest['id'], '123456789')
            self.assertNotIn('enablePrivatePluginApi', manifest)
            self.assertEqual(task['input_pins']['--api-probe'], pins['--api-probe'])
            self.assertEqual(admitted['key'], task['key'])

    def read_the_pinned_catalogue_once(self):
        catalog = probe.load_catalog()
        inventory = probe.api_priority.build(audit=json.loads(probe.AUDIT_PATH.read_bytes()), catalog=catalog, include_public_overlays=True)
        for owner, name, value in ((probe, 'load_catalog', catalog), (probe.api_priority, 'build', inventory)):
            patcher = mock.patch.object(owner, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_selection_outside_its_bounds_is_refused(self):
        self.read_the_pinned_catalogue_once()
        keys = {'file_key': FILE_KEY, 'page_id': PAGE_ID}
        page = {'semantic_id': 'page', 'observed_node_id': '9001:1', 'observed_type': 'PAGE'}
        for message, selection, options in (
                ('are required to bind', SELECTION, {'page_id': 'home'}), ('differs from the admitted', SELECTION, {'page_id': '1:2'}), ('probe-selection-v1 request', {**SELECTION, 'note': 'x'}, {}),
                ('exact previously observed scene nodes', {**SELECTION, 'nodes': []}, {}), ('nonnegative multiple of 16', SELECTION, {'candidate_offset': 5}), ('either an observed-key recheck', {**SELECTION, 'recheck_member_ids': [], 'candidate_member_ids': []}, {}),
                ('Targeted candidates require unique', {**SELECTION, 'candidate_member_ids': ['a', 'a']}, {}), ('must be unresolved feasible', {**SELECTION, 'candidate_member_ids': ['unknown']}, {}),
                ('unique exact semantic_id', {**SELECTION, 'nodes': SELECTION['nodes'][:1] * 2}, {})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                probe.prepare(selection, **{**keys, **options})
        component = next(row for row in SELECTION['nodes'] if row['observed_type'] == 'COMPONENT')
        plan = probe.prepare({**SELECTION, 'nodes': [component]}, **keys)
        member = plan['candidatesByType']['COMPONENT'][0]['api_member_id']
        admitted, _config = probe.normalize_selection({**SELECTION, 'nodes': [component], 'candidate_member_ids': [member]}, **keys)
        self.assertEqual(admitted['candidate_member_ids'], [member])
        component_only = next(row['api_member_id'] for row in plan['eligibleByType']['COMPONENT'] if row['property'] == 'variantProperties')
        with self.assertRaisesRegex(ValueError, 'supported by the selected receivers'):
            probe.prepare({**SELECTION, 'nodes': [page], 'candidate_member_ids': [component_only]}, **keys)

    def test_the_command_continues_from_the_saved_readback(self):
        self.read_the_pinned_catalogue_once()
        def cli(*args):
            output, errors = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                try:
                    code = probe.main(['prepare', '--file-key', FILE_KEY, '--page-id', PAGE_ID, *map(str, args)])
                except SystemExit as stop:
                    return stop.code, errors.getvalue()
            return code, json.loads(output.getvalue())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            selection, readback = root / 'selection.json', root / 'readback.json'
            selection.write_text(json.dumps(SELECTION))
            code, first = cli('--selection', selection)
            self.assertEqual((code, first), (0, {**SELECTION, 'candidate_offset': 0}))
            plan = probe.prepare(SELECTION, file_key=FILE_KEY, page_id=PAGE_ID)
            component = next(row for row in SELECTION['nodes'] if row['observed_type'] == 'COMPONENT')
            seen = {'semantic_id': component['semantic_id'], 'observed_node_id': component['observed_node_id'], 'api_member_id': plan['candidatesByType']['COMPONENT'][0]['api_member_id'], 'status': 'success'}
            receipt = {'schema': probe.READBACK_SCHEMA, 'fileKey': FILE_KEY, 'pageId': PAGE_ID, 'observed_at': '2026-11-13T15:33:24Z', 'api_probe': {
                'schema': 'figma-flow-native-api-probe-v1', 'observations': [seen], **{key: plan[key] for key in ('auditRelease', 'apiSource', 'auditSha256', 'fieldPolicySha256', 'selectionSha256')}}}
            readback.write_text(json.dumps(receipt))
            code, summary = cli('--selection', selection, '--candidate-offset', 16, '--previous-readback', readback, '--out', root / 'next.json')
            saved = json.loads((root / 'next.json').read_text())
            self.assertEqual((code, summary['candidate_offset'], summary['targets'], summary['previous_receipt']), (0, 16, len(SELECTION['nodes']), '2026-11-13T15:33:24Z'))
            self.assertEqual((saved['candidate_offset'], saved['previous_readback']['api_probe']['observations']), (16, [seen]))
            self.assertTrue(probe.prepare(saved, file_key=FILE_KEY, page_id=PAGE_ID)['previous']['comparable'])
            self.assertEqual(cli('--selection', selection, '--out', root / 'next.json')[0], 1)
            self.assertIn('bounded regular JSON file', cli('--selection', root / 'missing.json')[1])
            for change in ({'observations': [seen, seen]}, {'observations': [{**seen, 'status': 'great'}]}, {'observations': 'x'}, {'schema': 'x'}):
                readback.write_text(json.dumps({**receipt, 'api_probe': {**receipt['api_probe'], **change}}))
                self.assertIn('actual receipt timestamp', cli('--selection', selection, '--previous-readback', readback)[1])
            for observed_at in (None, '2026-11-13T15:33:24', '2999-01-01T00:00:00Z'):
                readback.write_text(json.dumps({**receipt, 'observed_at': observed_at}))
                self.assertIn('actual receipt timestamp', cli('--selection', selection, '--previous-readback', readback)[1])


if __name__ == '__main__':
    unittest.main()
