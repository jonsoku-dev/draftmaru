"""Regression tests for scope-pinned NF-01 component families native-edit provisioning."""
import contextlib
import copy
import hashlib
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

LIMITED = str(Path(__file__).resolve().parent / 'helpers/limited_file_size.py')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import family_provision  # noqa: E402
import native_edit  # noqa: E402


def sample_six_family_design():
    return {
        'version': 1,
        'tokens': {
            'color': {
                'ink': {'$type': 'color', '$value': '#1f242b'},
                'muted': {'$type': 'color', '$value': '#59616b'},
                'surface': {'$type': 'color', '$value': '#ffffff'},
                'border': {'$type': 'color', '$value': '#c7cdd4'},
                'accent': {'$type': 'color', '$value': '#1849a5'},
                'danger': {'$type': 'color', '$value': '#b42318'},
            },
            'space': {
                'xs': {'$type': 'dimension', '$value': '4px'},
                'sm': {'$type': 'dimension', '$value': '8px'},
            },
            'radius': {
                'sm': {'$type': 'dimension', '$value': '4px'},
            },
            'font': {
                'body': {'$type': 'fontFamily', '$value': 'Inter'},
                'size': {'$type': 'dimension', '$value': '14px'},
            },
        },
        'componentFamilies': [
            {
                'id': 'input',
                'version': 1,
                'component': 'input',
                'layout': 'HORIZONTAL',
                'axes': {'state': ['default', 'focus', 'error', 'disabled']},
                'properties': [
                    {'id': 'value', 'name': 'Value', 'type': 'TEXT', 'targetKey': 'label', 'default_value': 'Sample input'},
                ],
            },
            {
                'id': 'checkbox',
                'version': 1,
                'component': 'checkbox',
                'layout': 'HORIZONTAL',
                'axes': {'state': ['unchecked', 'checked', 'disabled']},
                'properties': [
                    {'id': 'optionLabel', 'name': 'Label', 'type': 'TEXT', 'targetKey': 'label', 'default_value': 'Confirm guide'},
                ],
            },
            {
                'id': 'radio',
                'version': 1,
                'component': 'radio',
                'layout': 'HORIZONTAL',
                'axes': {'state': ['unselected', 'selected', 'disabled']},
                'properties': [
                    {'id': 'choiceLabel', 'name': 'Label', 'type': 'TEXT', 'targetKey': 'label', 'default_value': 'Morning slot'},
                ],
            },
            {
                'id': 'field',
                'version': 1,
                'component': 'field',
                'layout': 'VERTICAL',
                'axes': {'state': ['default', 'error', 'disabled']},
                'properties': [
                    {'id': 'label', 'name': 'Label', 'type': 'TEXT', 'targetKey': 'field-label', 'default_value': 'Participant'},
                    {'id': 'helpText', 'name': 'Help', 'type': 'TEXT', 'targetKey': 'field-help', 'default_value': 'Sample helper text'},
                    {'id': 'showHelp', 'name': 'Show help', 'type': 'BOOLEAN', 'targetKey': 'field-help', 'default_value': True},
                    {
                        'id': 'control',
                        'name': 'Control',
                        'type': 'INSTANCE_SWAP',
                        'targetKey': 'field-control',
                        'allowedFamilyIds': ['input', 'checkbox', 'radio'],
                        'default_value': {'component': 'input', 'variant': 'default'},
                        'preferred_values': [
                            {'component': 'input', 'variant': 'default'},
                            {'component': 'checkbox', 'variant': 'unchecked'},
                            {'component': 'radio', 'variant': 'unselected'},
                        ],
                    },
                ],
            },
            {
                'id': 'table-cell',
                'version': 1,
                'component': 'table-cell',
                'layout': 'HORIZONTAL',
                'axes': {'state': ['default', 'header']},
                'properties': [
                    {'id': 'cellText', 'name': 'Cell text', 'type': 'TEXT', 'targetKey': 'label', 'default_value': 'Sample cell'},
                ],
            },
            {
                'id': 'table-row',
                'version': 1,
                'component': 'table-row',
                'layout': 'HORIZONTAL',
                'axes': {'state': ['default', 'selected']},
                'properties': [
                    {
                        'id': 'firstCell',
                        'name': 'Cell',
                        'type': 'INSTANCE_SWAP',
                        'targetKey': 'cell-0',
                        'allowedFamilyIds': ['table-cell'],
                        'default_value': {'component': 'table-cell', 'variant': 'default'},
                    },
                    {
                        'id': 'secondCell',
                        'name': 'Cell',
                        'type': 'INSTANCE_SWAP',
                        'targetKey': 'cell-1',
                        'allowedFamilyIds': ['table-cell'],
                        'default_value': {'component': 'table-cell', 'variant': 'default'},
                    },
                    {'id': 'showSecondCell', 'name': 'Show optional column', 'type': 'BOOLEAN', 'targetKey': 'cell-1', 'default_value': True},
                ],
            },
        ],
        'components': {
            'input': {
                'usage': 'Sample input states',
                'variants': {
                    'default': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.border', 'padding': 'space.sm', 'border-radius': 'radius.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'focus': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.accent', 'padding': 'space.sm', 'border-radius': 'radius.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'error': {'color': 'color.danger', 'background': 'color.surface', 'border-color': 'color.danger', 'padding': 'space.sm', 'border-radius': 'radius.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'disabled': {'color': 'color.muted', 'background': 'color.surface', 'border-color': 'color.border', 'padding': 'space.sm', 'border-radius': 'radius.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                },
            },
            'checkbox': {
                'usage': 'Sample checkbox states',
                'variants': {
                    'unchecked': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.border', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'checked': {'color': 'color.accent', 'background': 'color.surface', 'border-color': 'color.accent', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'disabled': {'color': 'color.muted', 'background': 'color.surface', 'border-color': 'color.border', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                },
            },
            'radio': {
                'usage': 'Sample radio states',
                'variants': {
                    'unselected': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.border', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'selected': {'color': 'color.accent', 'background': 'color.surface', 'border-color': 'color.accent', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'disabled': {'color': 'color.muted', 'background': 'color.surface', 'border-color': 'color.border', 'padding': 'space.xs', 'gap': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                },
            },
            'field': {
                'usage': 'Sample field states',
                'variants': {
                    'default': {'color': 'color.ink', 'background': 'color.surface', 'padding': 'space.sm', 'gap': 'space.xs', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'error': {'color': 'color.danger', 'background': 'color.surface', 'padding': 'space.sm', 'gap': 'space.xs', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'disabled': {'color': 'color.muted', 'background': 'color.surface', 'padding': 'space.sm', 'gap': 'space.xs', 'font-family': 'font.body', 'font-size': 'font.size'},
                },
            },
            'table-cell': {
                'usage': 'Sample table cell states',
                'variants': {
                    'default': {'color': 'color.ink', 'background': 'color.surface', 'padding': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'header': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.border', 'padding': 'space.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                },
            },
            'table-row': {
                'usage': 'Sample table row states',
                'variants': {
                    'default': {'color': 'color.ink', 'background': 'color.surface', 'border-color': 'color.border', 'gap': 'space.sm', 'padding': 'space.xs', 'font-family': 'font.body', 'font-size': 'font.size'},
                    'selected': {'color': 'color.accent', 'background': 'color.surface', 'border-color': 'color.accent', 'gap': 'space.sm', 'padding': 'space.xs', 'font-family': 'font.body', 'font-size': 'font.size'},
                },
            },
            'action-button': {
                'usage': 'Undeclared control stays outside NF-01 family sets',
                'variants': {
                    'primary': {'color': 'color.surface', 'background': 'color.accent', 'padding': 'space.sm', 'border-radius': 'radius.sm', 'font-family': 'font.body', 'font-size': 'font.size'},
                },
            },
        },
        'screens': [
            {
                'id': 'sample-screen',
                'title': 'Sample Form and Roster',
                'trace': ['REQ-SAMPLE-1'],
                'elements': [
                    {
                        'id': 'field-primary',
                        'kind': 'component',
                        'component': 'field',
                        'variant': 'default',
                        'text': 'Participant',
                        'property_values': {
                            'label': 'Participant',
                            'helpText': 'Sample helper text',
                            'showHelp': True,
                            'control': {'component': 'input', 'variant': 'default'},
                        },
                    },
                    {
                        'id': 'field-secondary',
                        'kind': 'component',
                        'component': 'field',
                        'variant': 'error',
                        'text': 'Safety check',
                        'property_values': {
                            'label': 'Safety check',
                            'helpText': 'Confirm notice',
                            'showHelp': True,
                            'control': {'component': 'checkbox', 'variant': 'checked'},
                        },
                    },
                    {
                        'id': 'radio-choice-a',
                        'kind': 'component',
                        'component': 'radio',
                        'variant': 'selected',
                        'text': 'Morning slot',
                        'property_values': {'choiceLabel': 'Morning slot'},
                    },
                    {
                        'id': 'row-1',
                        'kind': 'component',
                        'component': 'table-row',
                        'variant': 'default',
                        'text': 'Row 1',
                        'property_values': {
                            'firstCell': {'component': 'table-cell', 'variant': 'header'},
                            'secondCell': {'component': 'table-cell', 'variant': 'default'},
                            'showSecondCell': True,
                        },
                    },
                    {
                        'id': 'submit-btn',
                        'kind': 'component',
                        'component': 'action-button',
                        'variant': 'primary',
                        'text': 'Save',
                    },
                ],
            }
        ],
    }


def sample_discovery(*, file_key='sample_file_01', page_id='10:1', include_sibling=True, extra_nodes=()):
    nodes = [
        {
            'id': page_id,
            'parentId': '0:0',
            'type': 'PAGE',
            'name': 'Test Page',
            'semanticKey': None,
        },
    ]
    if include_sibling:
        nodes.append({
            'id': '10:2',
            'parentId': page_id,
            'type': 'FRAME',
            'name': 'Existing Screen',
            'semanticKey': None,
            'x': 0,
            'y': 0,
            'width': 1200,
            'height': 800,
            'absoluteBoundingBox': {'x': 0, 'y': 0, 'width': 1200, 'height': 800},
        })
    nodes.extend(extra_nodes)
    return {
        'schema': 'draftmaru-graph-native-discovery-v1',
        'fileKey': file_key,
        'pageId': page_id,
        'allowed_page_ids': [page_id],
        'nodes': nodes,
        'collections': [],
        'variables': [],
    }


class FamilyProvisionPlanTests(unittest.TestCase):
    def test_cli_compiles_linked_graph_and_workspace_bundle_with_pinned_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            design_path = base / 'design.json'
            graph_path = base / 'graph.json'
            readback_path = base / 'readback.json'
            plan_path = base / 'plan.json'
            ws_dir = base / 'workspace'
            assigned_path = base / 'assigned.json'
            assigned_path.write_text('{"id": "987654321"}\n', encoding='utf-8')

            design_bytes = (json.dumps(sample_six_family_design(), indent=2) + '\n').encode('utf-8')
            design_path.write_bytes(design_bytes)
            graph_bytes = (json.dumps({
                'version': 1,
                'id': 'sample-owned-families',
                'title': 'Sample Owned Families',
                'design_source': 'design.json',
                'nodes': [],
                'edges': [],
            }, indent=2) + '\n').encode('utf-8')
            graph_path.write_bytes(graph_bytes)
            rb_bytes = (json.dumps(sample_discovery(), indent=2) + '\n').encode('utf-8')
            readback_path.write_bytes(rb_bytes)

            proc = subprocess.run(
                [
                    sys.executable, '-B', str(ROOT / 'tools' / 'native_edit.py'),
                    'component-families',
                    '--graph', str(graph_path),
                    '--readback', str(readback_path),
                    '--file-key', 'sample_file_01',
                    '--page-id', '10:1',
                    '--out', str(plan_path),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=True,
            )
            receipt = json.loads(proc.stdout)
            self.assertEqual(receipt['status'], 'prepared-not-executed')
            self.assertEqual(receipt['position'], {'x': 1296, 'y': 0})
            self.assertEqual(sorted(receipt['families']), ['checkbox', 'field', 'input', 'radio', 'table-cell', 'table-row'])
            self.assertEqual(receipt['instance_count'], 4)
            self.assertFalse(receipt['existing_workbench'])

            init_proc = subprocess.run(
                [
                    sys.executable, '-B', str(ROOT / 'tools' / 'figma_workspace.py'),
                    'init', '--workspace', str(ws_dir), '--id-from', str(assigned_path),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn('987654321', init_proc.stdout)

            ws_proc = subprocess.run(
                [
                    sys.executable, '-B', str(ROOT / 'tools' / 'figma_workspace.py'),
                    'prepare',
                    '--workspace', str(ws_dir),
                    '--key', 'nf01-family-proof',
                    '--title', 'NF-01 Family Proof',
                    '--project', 'sample',
                    '--kind', 'native-edit',
                    '--',
                    '--plan', str(plan_path),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=True,
            )
            ws_receipt = json.loads(ws_proc.stdout)
            import figma_workspace
            catalogue = figma_workspace.current(ws_dir)
            task = next(row for row in catalogue['tasks'] if row['key'] == 'nf01-family-proof')
            self.assertEqual(task['kind'], 'native-edit')
            self.assertEqual(task['fileKey'], 'sample_file_01')
            self.assertEqual(task['pageId'], '10:1')
            self.assertEqual(task['revision'], ws_receipt['revision'])
            task_bundle = figma_workspace.task_artifacts(ws_dir, task)
            code_js = (task_bundle / 'code.js').read_text(encoding='utf-8')
            self.assertEqual(subprocess.run(['node', '--check', str(task_bundle / 'code.js')], capture_output=True).returncode, 0)
            self.assertIn('ensureSemanticComponents', code_js)
            self.assertIn('nativeFamilyProvisionRun', code_js)
            self.assertNotIn(str(base), code_js)
            plan_line = next(line for line in code_js.splitlines() if line.startswith('const NATIVE_EDIT_PLAN = '))
            embedded_plan = json.loads(plan_line[len('const NATIVE_EDIT_PLAN = '):-1])
            self.assertNotIn('source_graph_path', embedded_plan['provision'])
            self.assertNotIn('design_source_path', embedded_plan['provision'])
            self.assertNotIn('readback_path', embedded_plan['provision'])

            pins_doc = json.loads((task_bundle / 'source-inputs.json').read_text(encoding='utf-8'))
            self.assertEqual(pins_doc['schema'], 'draftmaru-source-pins-v1')
            pins_by_path = {entry['path']: entry['sha256'] for entry in pins_doc['pins']}
            self.assertEqual(pins_by_path[str(plan_path.resolve())], hashlib.sha256(plan_path.read_bytes()).hexdigest())
            self.assertEqual(pins_by_path[str(graph_path.resolve())], hashlib.sha256(graph_bytes).hexdigest())
            self.assertEqual(pins_by_path[str(design_path.resolve())], hashlib.sha256(design_bytes).hexdigest())
            self.assertEqual(pins_by_path[str(readback_path.resolve())], hashlib.sha256(rb_bytes).hexdigest())

    def test_repeat_prepare_preserves_existing_workbench_position_and_allows_owned_subtree_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            design_path = base / 'design.json'
            readback_path = base / 'readback.json'
            plan_path = base / 'plan.json'
            design_path.write_text(json.dumps(sample_six_family_design(), indent=2) + '\n', encoding='utf-8')

            existing_nodes = [
                {
                    'id': '20:1',
                    'parentId': '10:1',
                    'type': 'FRAME',
                    'name': 'NF-01 · Component families workbench',
                    'semanticKey': 'nf01.component-families/workbench',
                    'x': 1500,
                    'y': 48,
                    'width': 960,
                    'height': 1400,
                    'absoluteBoundingBox': {'x': 1500, 'y': 48, 'width': 960, 'height': 1400},
                },
                {
                    'id': '20:2',
                    'parentId': '20:1',
                    'type': 'COMPONENT_SET',
                    'name': 'Field',
                    'semanticKey': 'nf01.component-families/set:field',
                    'x': 24,
                    'y': 24,
                    'width': 320,
                    'height': 180,
                    'absoluteBoundingBox': {'x': 1524, 'y': 72, 'width': 320, 'height': 180},
                },
                {
                    'id': '20:3',
                    'parentId': '20:1',
                    'type': 'INSTANCE',
                    'name': 'Participant',
                    'semanticKey': 'nf01.component-families/instance:field-primary',
                    'x': 24,
                    'y': 300,
                    'width': 320,
                    'height': 80,
                    'absoluteBoundingBox': {'x': 1524, 'y': 348, 'width': 320, 'height': 80},
                },
            ]
            readback_path.write_text(
                json.dumps(sample_discovery(extra_nodes=existing_nodes), indent=2) + '\n',
                encoding='utf-8',
            )
            receipt = family_provision.prepare(design_path, readback_path, 'sample_file_01', '10:1', plan_path)
            self.assertTrue(receipt['existing_workbench'])
            self.assertEqual(receipt['position'], {'x': 1500, 'y': 48})
            plan = json.loads(plan_path.read_text(encoding='utf-8'))
            self.assertEqual([row['id'] for row in plan['provision']['page_roots']], ['10:2'])

    def test_rejects_scope_mismatch_collision_tampering_stale_pins_and_invalid_declarations(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            design_path = base / 'design.json'
            readback_path = base / 'readback.json'
            design_path.write_text(json.dumps(sample_six_family_design(), indent=2) + '\n', encoding='utf-8')
            readback_path.write_text(json.dumps(sample_discovery(), indent=2) + '\n', encoding='utf-8')

            with self.assertRaisesRegex(ValueError, 'exact file and existing page'):
                family_provision.prepare(design_path, readback_path, 'wrong_file', '10:1', base / 'bad-file.json')
            with self.assertRaisesRegex(ValueError, 'exact file and existing page'):
                family_provision.prepare(design_path, readback_path, 'sample_file_01', '99:9', base / 'bad-page.json')
            self.assertFalse((base / 'bad-file.json').exists())
            self.assertFalse((base / 'bad-page.json').exists())

            colliding_rb = base / 'collision-readback.json'
            colliding_rb.write_text(
                json.dumps(sample_discovery(extra_nodes=[{
                    'id': '10:9',
                    'parentId': '10:1',
                    'type': 'FRAME',
                    'name': 'Colliding node',
                    'semanticKey': 'nf01.component-families/set:field',
                    'x': 0,
                    'y': 900,
                    'width': 100,
                    'height': 100,
                    'absoluteBoundingBox': {'x': 0, 'y': 900, 'width': 100, 'height': 100},
                }]), indent=2) + '\n',
                encoding='utf-8',
            )
            with self.assertRaisesRegex(ValueError, 'outside the owned workbench'):
                family_provision.prepare(design_path, colliding_rb, 'sample_file_01', '10:1', base / 'collision.json')

            bad_family_doc = sample_six_family_design()
            bad_family_doc['componentFamilies'][0]['id'] = 'button'
            bad_family_path = base / 'bad-family.json'
            bad_family_path.write_text(json.dumps(bad_family_doc, indent=2) + '\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                family_provision.prepare(bad_family_path, readback_path, 'sample_file_01', '10:1', base / 'bad-fam-plan.json')

            traversal_graph = base / 'traversal-graph.json'
            traversal_graph.write_text(json.dumps({'version': 1, 'id': 'bad', 'design_source': '../outside.json'}), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'within the graph directory'):
                family_provision.prepare(traversal_graph, readback_path, 'sample_file_01', '10:1', base / 'trav-plan.json')

            valid_plan_path = base / 'valid-plan.json'
            family_provision.prepare(design_path, readback_path, 'sample_file_01', '10:1', valid_plan_path)
            valid_plan = json.loads(valid_plan_path.read_text(encoding='utf-8'))

            tampered = copy.deepcopy(valid_plan)
            tampered['provision']['contract']['instances'][0]['propertyValues']['label'] = 'Tampered after compile'
            with self.assertRaisesRegex(ValueError, 'differs from its pinned canonical sources'):
                native_edit.validate_plan(tampered)

            design_path.write_text(json.dumps(sample_six_family_design(), indent=4) + '\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'changed or is unavailable'):
                native_edit.prepare(valid_plan_path, base / 'stale-bundle')

    def test_empty_dedicated_page_places_workbench_at_origin_for_owned_example(self):
        owned_design = ROOT / 'examples' / 'owned-component-families' / 'design.json'
        owned_graph = ROOT / 'examples' / 'owned-component-families' / 'graph.json'
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            readback_path = base / 'empty-page-discovery.json'
            readback_path.write_text(
                json.dumps(sample_discovery(include_sibling=False), indent=2) + '\n',
                encoding='utf-8',
            )
            plan_from_design = base / 'plan-from-design.json'
            r_design = family_provision.prepare(owned_design, readback_path, 'sample_file_01', '10:1', plan_from_design)
            self.assertEqual(r_design['position'], {'x': 0, 'y': 0})
            self.assertEqual(sorted(r_design['families']), ['checkbox', 'field', 'input', 'radio', 'table-cell', 'table-row'])
            self.assertGreaterEqual(r_design['instance_count'], 2)

            plan_from_graph = base / 'plan-from-graph.json'
            r_graph = family_provision.prepare(owned_graph, readback_path, 'sample_file_01', '10:1', plan_from_graph)
            self.assertEqual(r_graph['graph_id'], 'owned-component-families')
            self.assertIn('design_source_sha256', r_graph)
            self.assertEqual(r_graph['position'], {'x': 0, 'y': 0})

    def test_exact_json_equal_rejects_type_and_signed_zero_mismatches(self):
        eq = family_provision._exact_json_equal
        self.assertTrue(eq({'a': [1, 2.5, True, None, 'x']}, {'a': [1, 2.5, True, None, 'x']}))
        for left, right in (
            (1, True),
            (0, False),
            (1, 1.0),
            (0.0, -0.0),
            ([1, 2], (1, 2)),
            ({'a': 1}, {'a': 1.0}),
            ({'a': 0}, {'a': False}),
            ({'a': 1}, {'a': 1, 'b': 2}),
        ):
            with self.subTest(left=left, right=right):
                self.assertFalse(eq(left, right))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            design_path = base / 'design.json'
            design_path.write_text(json.dumps(sample_six_family_design(), indent=2) + '\n', encoding='utf-8')
            rb_path = base / 'readback.json'
            rb_path.write_text(json.dumps(sample_discovery(include_sibling=False), indent=2) + '\n', encoding='utf-8')
            plan_path = base / 'plan.json'
            family_provision.prepare(design_path, rb_path, 'sample_file_01', '10:1', plan_path)
            valid = json.loads(plan_path.read_text(encoding='utf-8'))
            native_edit.validate_plan(valid)
            tampered_float = copy.deepcopy(valid)
            tampered_float['provision']['position']['x'] = 0.0
            with self.assertRaisesRegex(ValueError, 'differs from its pinned canonical sources'):
                native_edit.validate_plan(tampered_float)
            tampered_bool = copy.deepcopy(valid)
            tampered_bool['provision']['contract']['version'] = True
            with self.assertRaisesRegex(ValueError, 'differs from its pinned canonical sources'):
                native_edit.validate_plan(tampered_bool)

    def test_compile_graph_component_families_preserves_and_isolates_caller_input(self):
        import design_system
        raw = sample_six_family_design()
        raw_before = copy.deepcopy(raw)
        compiled = design_system.compile_design(raw)
        compiled_before = copy.deepcopy(compiled)
        stripped = copy.deepcopy(compiled)
        stripped.pop('family_preview', None)
        stripped.pop('status', None)
        stripped_before = copy.deepcopy(stripped)

        from_raw = design_system.compile_graph_component_families(raw)
        from_compiled = design_system.compile_graph_component_families(compiled)
        from_stripped = design_system.compile_graph_component_families(stripped)
        self.assertEqual(from_raw, from_compiled)
        self.assertEqual(from_raw, from_stripped)
        self.assertEqual(raw, raw_before)
        self.assertEqual(compiled, compiled_before)
        self.assertEqual(stripped, stripped_before)

        from_compiled['componentSets'][0]['axes']['state'].append('mutated')
        from_compiled['componentSets'][0]['variants'][0]['style']['background']['r'] = -1.0
        for inst in from_compiled['instances']:
            if 'domSource' in inst:
                inst['domSource']['tag'] = 'mutated'
                break
        self.assertEqual(compiled, compiled_before)
        self.assertEqual(design_system.compile_graph_component_families(compiled), from_raw)


class FamilyProvisionRefusalTests(unittest.TestCase):
    WORKBENCH = {'id': '20:1', 'parentId': '10:1', 'type': 'FRAME', 'name': 'Workbench', 'semanticKey': 'nf01.component-families/workbench',
                 'absoluteBoundingBox': {'x': 9, 'y': 8, 'width': 10, 'height': 10}}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.design, self.readback, self.out = (self.base / name for name in ('design.json', 'readback.json', 'plan.json'))
        self.design.write_text(json.dumps(sample_six_family_design()))
        self.readback.write_text(json.dumps(sample_discovery()))

    def prepare(self, graph=None, readback=None, file_key='sample_file_01', page_id='10:1', **options):
        return family_provision.prepare(graph or self.design, readback or self.readback, file_key, page_id, self.out, **options)

    def refused(self, message, **options):
        with self.assertRaisesRegex(ValueError, message):
            self.prepare(**options)
        self.assertFalse(self.out.exists())

    @unittest.skipIf(sys.platform == 'win32', 'a file size limit stands in for a full disk')
    def test_a_failed_write_leaves_no_plan_and_the_retry_works(self):
        command = [sys.executable, '-B', family_provision.__file__, 'prepare', '--graph', self.design, '--readback', self.readback,
                   '--file-key', 'sample_file_01', '--page-id', '10:1', '--out', self.out]
        failed = subprocess.run([sys.executable, '-B', LIMITED, '64', *command[2:]], capture_output=True)
        self.assertEqual((failed.returncode, self.out.exists()), (1, False), failed.stdout)
        self.prepare()
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)

    def test_inputs_and_source_files_are_checked_before_a_plan_is_written(self):
        linked = self.base / 'linked.json'
        linked.symlink_to(self.design)
        for message, options in (('path is required', {'graph': '  '}), ('missing or not a regular file', {'graph': linked}), ('file_key', {'file_key': 'a/b'}),
                                 ('page_id', {'page_id': 'page'}), ('owner_key', {'owner_key': '1 bad'}), ('workbench_name', {'workbench_name': ' '})):
            with self.subTest(message=message):
                self.refused(message, **options)
        with mock.patch.object(family_provision, '_GRAPH_LIMIT', 10):
            self.refused('source graph exceeds size bound')
        with mock.patch.object(family_provision, 'MAX_PROVISION_PLAN_BYTES', 10):
            self.refused('Bounded plan JSON')
        self.out.mkdir()
        with self.assertRaisesRegex(FileExistsError, 'Refusing to overwrite'):
            self.prepare()
        self.out = self.base / 'missing' / 'plan.json'
        self.refused('existing local directory')

    def test_malformed_graphs_and_design_links_are_named(self):
        graph, linked = self.base / 'graph.json', self.base / 'linked.json'
        linked.symlink_to(self.design)
        (self.base / 'list.json').write_text('[]')
        (self.base / 'broken.json').write_text('{')
        outside = self.base / 'outside'
        outside.mkdir()
        (outside / 'design.json').write_text('{}')
        (self.base / 'project').mkdir()
        (self.base / 'project' / 'link').symlink_to(outside)
        for text, message in (('{', 'source graph is not valid'), ('[]', 'source graph must be a JSON object'), ('{"design_source": 1}', 'relative local path'),
                              ('{"design_source": "linked.json"}', 'must not be a symlink'), ('{"design_source": "broken.json"}', 'design_source is not valid'),
                              ('{"design_source": "list.json"}', 'design_source must be a JSON object'), ('{"design_source": "design.json", "id": "has space"}', 'Graph id')):
            with self.subTest(message):
                graph.write_text(text)
                self.refused(message, graph=graph)
        project = self.base / 'project' / 'graph.json'
        project.write_text('{"design_source": "link/design.json"}')
        self.refused('escaped the graph directory', graph=project)
        empty = sample_six_family_design()
        for screen in empty['screens']:
            screen['elements'] = [{'id': 'text', 'kind': 'text', 'text': 'x'}]
        graph.write_text(json.dumps(empty))
        self.refused('1-200 declared component family instances', graph=graph)

    def test_families_that_figma_refuses_are_named_before_a_plan_is_written(self):
        def family(design, name):
            return next(row for row in design['componentFamilies'] if row['id'] == name)

        def cell_axes(axes):
            def change(design):
                family(design, 'table-cell')['axes'] = axes
                variants = design['components']['table-cell']['variants']
                design['components']['table-cell']['variants'] = {value: variants.get(value, variants['default']) for values in axes.values() for value in values}
            return change

        def many(design):
            elements = design['screens'][0]['elements']
            elements += [{**elements[2], 'id': f'radio-{at}'} for at in range(200)]
        def text(value):
            return lambda design: next(row for row in design['screens'][0]['elements'] if row['id'] == 'field-primary').update(text=value)
        for message, change in (
                (r'Secret.* field-primary\.text', text('Password: at least 8 characters')),
                (r'Invalid text value in field-primary\.text', text('x' * 2001)),
                (r'Secret.* field\..*\.name', lambda design: family(design, 'field')['properties'][0].update(name='Password: label')),
                ('family input .*layout GRID', lambda design: family(design, 'input').update(layout='GRID')),
                (r'family table-cell .*state, role', cell_axes({'state': ['default', 'header'], 'role': ['body']})),
                (r'family table-cell .*role: footer', cell_axes({'role': ['header', 'footer', 'default']})),
                ('1-200 declared component family instances', many)):
            with self.subTest(message):
                design = sample_six_family_design()
                change(design)
                self.design.write_text(json.dumps(design))
                self.refused(message)

    def test_a_swap_without_allowed_families_allows_what_the_design_puts_in_it(self):
        design = sample_six_family_design()
        field, = (row for row in design['componentFamilies'] if row['id'] == 'field')
        control, = (row for row in field['properties'] if row['id'] == 'control')
        del control['allowedFamilyIds'], control['preferred_values']
        self.design.write_text(json.dumps(design))
        self.prepare()
        made, = (row for row in json.loads(self.out.read_text())['provision']['contract']['componentSets'] if row['family'] == 'field')
        swap, = (row for row in made['properties'] if row['id'] == 'control')
        self.assertEqual(swap['allowedSetIds'], ['nf01.component-families/set:input', 'nf01.component-families/set:checkbox'])
        self.assertEqual(made['swapTargets'], swap['allowedSetIds'])

    def test_malformed_native_discovery_is_refused(self):
        sibling = {'id': '10:3', 'parentId': '10:1', 'type': 'FRAME', 'name': 'Other'}
        numbers = {'x': 0, 'y': 0, 'width': 1, 'height': 1}
        page = {'id': '10:1', 'parentId': '0:0', 'type': 'FRAME', 'name': 'Page'}
        for message, value in (('Actual top-level bounds', sample_discovery(extra_nodes=[sibling])),
                               ('Invalid existing page root', sample_discovery(extra_nodes=[{**sibling, 'absoluteBoundingBox': numbers}])),
                               ('page is absent', {**sample_discovery(), 'nodes': [page]}),
                               ('Duplicate owned', sample_discovery(extra_nodes=[self.WORKBENCH, {**self.WORKBENCH, 'id': '20:2'}])),
                               ('another parent or node type', sample_discovery(extra_nodes=[{**self.WORKBENCH, 'type': 'GROUP'}])),
                               ('workbench bounds are required', sample_discovery(extra_nodes=[{**self.WORKBENCH, 'absoluteBoundingBox': None}]))):
            with self.subTest(message):
                self.readback.write_text(json.dumps(value))
                self.refused(message)
        self.readback.write_text('{')
        self.refused('readback is not valid UTF-8 JSON')

    def test_a_workbench_without_local_position_keeps_its_page_position(self):
        value = sample_discovery(extra_nodes=[self.WORKBENCH])
        value['nodes'][0]['parentId'] = '20:1'
        self.readback.write_text(json.dumps(value))
        self.assertEqual(self.prepare()['position'], {'x': 9, 'y': 8})

    def test_a_set_with_many_variants_reserves_a_wider_place(self):
        self.prepare()
        narrow = json.loads(self.out.read_text())['provision']['workbench_bounds']
        self.out.unlink()
        design = sample_six_family_design()
        cell, = (family for family in design['componentFamilies'] if family['id'] == 'table-cell')
        cell['axes'] = {'tone': ['default', 'header', 'c', 'd', 'e', 'f']}
        variants = design['components']['table-cell']['variants']
        variants.update({tone: dict(variants['default']) for tone in 'cdef'})
        self.design.write_text(json.dumps(design))
        self.prepare()
        # Four variants fit. Each other one takes 280.
        self.assertEqual(json.loads(self.out.read_text())['provision']['workbench_bounds'], {**narrow, 'width': narrow['width'] + 2 * 280})

    def test_a_changed_plan_names_the_tampered_pin(self):
        graph = self.base / 'graph.json'
        graph.write_text('{"id": "g", "design_source": "design.json"}')
        self.prepare(graph=graph)
        plan = json.loads(self.out.read_text())
        self.assertIs(family_provision.validate_provision(plan), plan)
        other = self.base / 'other.json'
        other.write_bytes(self.design.read_bytes())

        def without_design(provision):
            del provision['design_source_path'], provision['design_source_sha256']
        for message, change in (('Exact NF-01', lambda p: p.update(extra=1)), ('Absolute pinned path', lambda p: p.update(source_graph_path='graph.json')),
                                ('Valid pinned graph_sha256', lambda p: p.update(graph_sha256='x')), ('compiled semantic family contract', lambda p: p.update(contract={})),
                                ('design_source_path differs', lambda p: p.update(design_source_path=str(other))), ('design_source_path differs', without_design),
                                ('Finite workbench position', lambda p: p.update(position={'x': 1})), ('Finite workbench bounds', lambda p: p.update(workbench_bounds=[]))):
            with self.subTest(message=message):
                changed = copy.deepcopy(plan)
                change(changed['provision'])
                with self.assertRaisesRegex(ValueError, message):
                    family_provision.validate_provision(changed)
        for limit, message in ((10, 'source graph exceeds'), (len(graph.read_bytes()), 'design_source exceeds')):
            with self.subTest(message), mock.patch.object(family_provision, '_GRAPH_LIMIT', limit), self.assertRaisesRegex(ValueError, message):
                family_provision.validate_provision(plan)

        self.out.unlink()
        self.prepare()
        inline = json.loads(self.out.read_text())
        inline['provision'].update(design_source_path=str(self.design), design_source_sha256=hashlib.sha256(self.design.read_bytes()).hexdigest())
        with self.assertRaisesRegex(ValueError, 'Unexpected or missing design_source pin'):
            family_provision.validate_provision(inline)

    def test_the_command_accepts_relative_paths_and_reports_a_refusal(self):
        argv = ['family_provision.py', 'prepare', '--graph', 'design.json', '--readback', 'readback.json', '--file-key', 'sample_file_01', '--page-id', '10:1', '--out', 'plan.json']
        results = []
        for _ in range(2):
            out = io.StringIO()
            with contextlib.chdir(self.base), mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(out):
                results.append((family_provision.main(), json.loads(out.getvalue())))
        (code, receipt), (again, refusal) = results
        self.assertEqual((code, receipt['plan'], receipt['status']), (0, str(self.out), 'prepared-not-executed'))
        self.assertEqual(json.loads(self.out.read_text())['provision']['source_graph_path'], str(self.design))
        self.assertEqual((again, refusal['status']), (1, 'blocked'))
        self.assertIn('Refusing to overwrite', refusal['error'])

    def test_nan_only_equals_nan(self):
        self.assertTrue(family_provision._exact_json_equal([math.nan], [math.nan]))
        self.assertFalse(family_provision._exact_json_equal([math.nan], [1.0]))


if __name__ == '__main__':
    unittest.main()
