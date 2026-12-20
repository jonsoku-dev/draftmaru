#!/usr/bin/env python3
"""Focused regression suite covering Round 3 senior parity upgrades (Phases 1-4)."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]

import design_actions
import design_system
import draft_foundation_audit
import draft_token_plan
import figma_draft
import figma_live_accept
import figma_refactor
import native_edit
import schema_ids
import web_design

from test_draft_foundation_audit import modeled_fixture


class Round3SeniorParityTests(unittest.TestCase):
    def test_phase1_min_max_height_blur_and_strict_review_cli(self):
        # design_system accepts min_height/max_height and emits CSS properties, rejecting min > max
        design = {
            'version': 1,
            'tokens': {
                'color': {'ink': {'$type': 'color', '$value': '#111111'}, 'bg': {'$type': 'color', '$value': '#ffffff'}},
                'type': {'body': {'$type': 'fontFamily', '$value': 'Inter'}, 'md': {'$type': 'dimension', '$value': '16px'}},
                'space': {'pad': {'$type': 'dimension', '$value': '12px'}},
            },
            'components': {
                'box': {
                    'min_height': 48,
                    'max_height': 120,
                    'variants': {'default': {'background': 'color.bg', 'color': 'color.ink', 'padding': 'space.pad', 'font-size': 'type.md', 'font-family': 'type.body'}},
                },
            },
            'screens': [{'id': 'home', 'title': 'Home', 'trace': ['REQ-1'], 'elements': [{'id': 'b1', 'kind': 'component', 'component': 'box', 'variant': 'default', 'text': 'Hi'}]}],
        }
        compiled = design_system.compile_design(design)
        css = design_system.components_css(compiled)
        self.assertIn('min-height: 48px;', css)
        self.assertIn('max-height: 120px;', css)

        bad_design = copy.deepcopy(design)
        bad_design['components']['box']['min_height'] = 200
        with self.assertRaises(ValueError):
            design_system.compile_design(bad_design)

        # web_design accepts minHeight/maxHeight + BACKGROUND_BLUR and rejects minHeight > maxHeight
        with tempfile.TemporaryDirectory() as td:
            src_graph = Path(td) / 'graph.json'
            graph = {
                'version': 1,
                'id': 'web-r3',
                'title': 'Round 3 Web Graph',
                'web_token_modes': ['light', 'dark'],
                'web_tokens': {
                    '--bg': {'type': 'color', 'value': '#ffffff', 'valuesByMode': {'light': '#ffffff', 'dark': '#0f172a'}},
                    '--font-body': {'type': 'fontFamily', 'value': 'Inter', 'valuesByMode': {'light': 'Inter', 'dark': 'Inter'}},
                },
                'nodes': [{
                    'id': 'WEB-home',
                    'type': 'screen',
                    'title': 'Home',
                    'status': 'observed',
                    'layout': {'width': 390, 'height': 844, 'background': '#ffffff', 'explicit_mode': 'dark'},
                    'elements': [{
                        'id': 'card',
                        'kind': 'frame',
                        'path': [],
                        'box': {'x': 0, 'y': 0, 'width': 300, 'height': 80},
                        'paint': {'background': '#ffffff', 'effects': [{'type': 'BACKGROUND_BLUR', 'radius': 8}]},
                        'layoutHints': {'mode': 'FLEX', 'direction': 'VERTICAL', 'minHeight': 48, 'maxHeight': 160},
                    }],
                }],
                'edges': [],
            }
            src_graph.write_text(json.dumps(graph), encoding='utf-8')
            validated = web_design.validate_graph(graph)
            self.assertEqual(len(validated), 1)
            web_design.build_plan(src_graph, 'File123', '0:1', Path(td) / 'plan.json')
            plan_doc = json.loads((Path(td) / 'plan.json').read_text(encoding='utf-8'))
            self.assertEqual(plan_doc['web_design']['web_token_modes'], ['light', 'dark'])
            self.assertIn('web_design', native_edit.validate_plan(plan_doc))

            bad_graph = copy.deepcopy(graph)
            bad_graph['nodes'][0]['elements'][0]['layoutHints'] = {'mode': 'FLEX', 'minHeight': 200, 'maxHeight': 100}
            with self.assertRaises(ValueError):
                web_design.validate_graph(bad_graph)

    def test_phase1_prepare_native_review_strict_expert_aesthetic(self):
        import io
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            manifest_path = tdir / 'manifest.json'
            out_dir = tdir / 'out'
            layout_path = tdir / 'layout.json'
            manifest_path.write_text('{}', encoding='utf-8')
            layout_path.write_text('{}', encoding='utf-8')

            fail_report = {'passed': False, 'errors': ['bad-layout'], 'warnings': [], 'summary': {'warning_codes': {}}}
            with mock.patch.object(design_actions.directions, 'assert_workflow_sync'), \
                 mock.patch('design_quality.run', return_value=fail_report) as run_mock, \
                 mock.patch('sys.stdout', new_callable=io.StringIO), \
                 mock.patch('sys.stderr', new_callable=io.StringIO):
                code = design_actions.main([
                    'prepare-native-review', '--manifest', str(manifest_path), '--out', str(out_dir),
                    '--layout', str(layout_path), '--strict', '--expert', '--aesthetic',
                ])
            self.assertEqual(code, 1)
            run_mock.assert_called_once_with(layout_path, strict=True, expert=True, aesthetic=True)

            ok_report = {
                'passed': True, 'errors': [], 'warnings': [],
                'summary': {'warning_codes': {}},
                'expert_summary': {'score': 1.0},
                'aesthetic_summary': {'passed': True, 'enabled': True},
            }
            stdout_buf = io.StringIO()
            with mock.patch.object(design_actions.directions, 'assert_workflow_sync'), \
                 mock.patch('design_quality.run', return_value=ok_report), \
                 mock.patch.object(design_actions.directions, 'admit_native_draft', return_value={'state': 'draft_review_ready', 'workflow_symbol': 'DRAFT_REVIEW'}), \
                 mock.patch('figma_draft.prepare', return_value={'warnings': [], 'plugin': str(out_dir)}), \
                 mock.patch('sys.stdout', stdout_buf):
                ok_code = design_actions.main([
                    'prepare-native-review', '--manifest', str(manifest_path), '--out', str(out_dir),
                    '--layout', str(layout_path), '--strict', '--expert', '--aesthetic',
                ])
            self.assertEqual(ok_code, 0)
            payload = json.loads(stdout_buf.getvalue())
            self.assertEqual(payload['quality']['expert_summary'], {'score': 1.0})
            self.assertEqual(payload['quality']['aesthetic_summary'], {'passed': True, 'enabled': True})

    def test_phase3_draft_effects_multimode_audit_and_screen_findings(self):
        # foundation_bindings propagates valuesByMode when present
        native_rb, candidate = modeled_fixture()
        candidate['graph']['design_foundations']['roles'][2]['valuesByMode'] = {'light': 24, 'dark': 32}
        candidate['foundationBindings'] = draft_token_plan.foundation_bindings(
            {
                'id': 'a',
                'colors': {'ink': '#102030'},
                'fonts': {'body': {'family': 'Inter', 'style': 'Regular'}},
                'control_styles': {
                    'desktop': {'Primary': {'radius': 0, 'paddingX': 24, 'paddingY': 14, 'fontSize': 14, 'fill': 'ink', 'ink': 'ink'}},
                    'mobile': {'Primary': {'radius': 0, 'paddingX': 24, 'paddingY': 14, 'fontSize': 14, 'fill': 'ink', 'ink': 'ink'}},
                },
                'state_layouts': {
                    'desktop': {'ST': {'width': 250, 'height': 200, 'bg': 'ink', 'layers': [{'id': 'headline', 'kind': 'text', 'font': 'body', 'size': 14, 'value': 'A native title', 'ink': 'ink', 'x': 10, 'y': 10, 'w': 120, 'h': 40}], 'control_boxes': {}, 'product_buttons': {'sample': {'box': [10, 80, 120, 40], 'variant': 'Primary', 'label': 'Sample'}}}},
                    'mobile': {'ST': {'width': 250, 'height': 200, 'bg': 'ink', 'layers': [{'id': 'headline', 'kind': 'text', 'font': 'body', 'size': 14, 'value': 'A native title', 'ink': 'ink', 'x': 10, 'y': 10, 'w': 120, 'h': 40}], 'control_boxes': {}}},
                },
            },
            {
                'nodes': [],
                'draft_prototype': {'states': [{'id': 'ST', 'screen': 'SCR'}], 'bindings': []},
                'design_foundations': candidate['graph']['design_foundations'],
            },
        )
        space_binding = next(r for r in candidate['foundationBindings'] if r['token'] == 'space/page')
        self.assertEqual(space_binding['valuesByMode'], {'light': 24, 'dark': 32})

        # Add multi-mode color role too & verify starter single-mode fallback degrades cleanly
        candidate['graph']['design_foundations']['roles'][0]['valuesByMode'] = {'light': '#102030', 'dark': '#f8fafc'}
        native_rb['modeFallback'] = 'starter-single-mode'
        audit_starter = draft_foundation_audit.audit_draft_foundations(native_rb, candidate)
        self.assertTrue(audit_starter['passed'], audit_starter['errors'])

        # Without starter fallback, declaring dark mode in valuesByMode requires dark mode in readback
        del native_rb['modeFallback']
        audit_missing_mode = draft_foundation_audit.audit_draft_foundations(native_rb, candidate)
        self.assertFalse(audit_missing_mode['passed'])
        self.assertTrue(any('missing-variable-mode' in e for e in audit_missing_mode['errors']))

        # With dark mode + explicit_mode screen, audit passes cleanly (scene + headline use dark color, palette/main stay light)
        dark_ink = {'r': 248 / 255, 'g': 250 / 255, 'b': 252 / 255, 'a': 1}
        native_rb['collections'][0]['modes'] = [{'modeId': 'mode', 'name': 'light'}, {'modeId': 'm:dark', 'name': 'dark'}]
        for v in native_rb['variables']:
            if v['id'] == 'primitive-color':
                v['valuesByMode']['m:dark'] = dark_ink
            elif v['id'] == 'color':
                v['valuesByMode']['m:dark'] = {'type': 'VARIABLE_ALIAS', 'id': 'primitive-color'}
            elif v['id'] == 'space-primitive':
                v['valuesByMode']['m:dark'] = 32
            elif v['id'] == 'space-semantic':
                v['valuesByMode']['m:dark'] = {'type': 'VARIABLE_ALIAS', 'id': 'space-primitive'}
            else:
                v['valuesByMode']['m:dark'] = v['valuesByMode']['mode']
        native_rb['nodes'][1]['explicitVariableModes'] = {'collection': 'm:dark'}
        native_rb['nodes'][1]['fills'][0]['color'] = dark_ink
        native_rb['nodes'][2]['fills'][0]['color'] = dark_ink
        candidate['state_layouts']['desktop']['ST']['explicit_mode'] = 'dark'
        audit_ok_multimode = draft_foundation_audit.audit_draft_foundations(native_rb, candidate)
        self.assertTrue(audit_ok_multimode['passed'], audit_ok_multimode['errors'])
        self.assertGreaterEqual(audit_ok_multimode['expert_architecture']['multi_mode_variables'], 1)

        # layout_errors validates effects, token_modes, explicit_mode & screen_findings catches grid/container/effect drift
        authored = {
            'token_modes': ['light', 'dark'],
            'assets': {},
            'candidates': [{
                'id': 'c1',
                'fonts': {'body': {'family': 'Inter', 'style': 'Regular'}},
                'colors': {'paper': '#ffffff', 'ink': '#111111'},
                'control_styles': {'desktop': {'Primary': {'fontSize': 14, 'minHeight': 40, 'maxWidth': 220, 'paddingX': 12, 'paddingY': 8, 'radius': 8, 'fill': 'paper', 'ink': 'ink'}}},
                'state_layouts': {
                    'desktop': {
                        's1': {
                            'width': 400, 'height': 600, 'bg': 'paper', 'explicit_mode': 'sepia',
                            'layout_grids': [{'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 4, 'gutterSize': 16, 'offset': 16}],
                            'layers': [{'id': 't1', 'kind': 'text', 'value': 'Hi', 'size': 14, 'ink': 'ink', 'font': 'body', 'x': 10, 'y': 10, 'w': 100, 'h': 24, 'effects': []}],
                            'control_boxes': {},
                        },
                    },
                },
            }],
        }
        errs = figma_draft.layout_errors(authored)
        self.assertTrue(any('explicit_mode' in e for e in errs), errs)
        self.assertTrue(any('Native draft' in e or 'effects' in e for e in errs), errs)

        cand = {
            'id': 'c1',
            'fonts': {'body': {'family': 'Inter', 'style': 'Regular'}},
            'prototype': {'bindings': []},
            'control_styles': {'desktop': {'Primary': {'fontSize': 14, 'minHeight': 40, 'maxWidth': 220, 'paddingX': 12, 'paddingY': 8, 'radius': 8, 'fill': 'paper', 'ink': 'ink'}}},
            'state_layouts': {
                'desktop': {
                    's1': {
                        'width': 400, 'height': 600, 'bg': 'paper',
                        'layout_grids': [{'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 4, 'gutterSize': 16, 'offset': 16}],
                        'effects': [{'type': 'BACKGROUND_BLUR', 'radius': 8}],
                        'containers': [{'key': 'g1', 'kind': 'auto-layout', 'parent': None, 'children': ['t1'], 'layout': {'direction': 'GRID', 'columns': 2, 'gap': 12, 'padding': [0, 0, 0, 0], 'width': 'hug', 'height': 'hug', 'min_width': 150}}],
                        'layers': [{'id': 't1', 'kind': 'text', 'value': 'Hi', 'size': 14, 'ink': 'ink', 'font': 'body', 'x': 10, 'y': 10, 'w': 100, 'h': 24}],
                        'control_boxes': {},
                    },
                },
            },
        }
        frame_node = {'id': 'f1', 'type': 'FRAME', 'parentId': '0:1', 'x': 0, 'y': 0, 'width': 400, 'height': 600, 'visible': True, 'opacity': 1, 'effects': []}
        c_node = {'id': 'c1node', 'type': 'FRAME', 'parentId': 'f1', 'layoutMode': 'GRID', 'gridColumnCount': 3, 'minWidth': 100, 'paddingTop': 0, 'paddingRight': 0, 'paddingBottom': 0, 'paddingLeft': 0, 'visible': True}
        t_node = {'id': 't1node', 'type': 'TEXT', 'parentId': 'c1node', 'layoutPositioning': 'AUTO', 'x': 10, 'y': 10, 'width': 100, 'height': 24, 'characters': 'Hi', 'fontSize': 14, 'fontName': {'family': 'Inter', 'style': 'Regular'}, 'visible': True, 'opacity': 1}
        findings = figma_draft.native_screen_findings(cand, 'desktop', 's1', frame_node, {'c1.desktop.s1.g1': c_node, 'c1.desktop.s1.t1': t_node}, page_id='0:1', assets={})
        codes = {f['code'] for f in findings}
        self.assertIn('grid-drift', codes)
        self.assertIn('effect-drift', codes)
        self.assertIn('container-layout-drift', codes)

    def test_phase4_refactor_styles_component_properties_verify_and_live_accept_hook(self):
        fn = {'family': 'Inter', 'style': 'Bold'}
        effect = [{'type': 'DROP_SHADOW', 'radius': 8, 'offset': {'x': 0, 'y': 4}, 'color': {'r': 0, 'g': 0, 'b': 0, 'a': 0.2}}]
        grids = [{'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 12, 'gutterSize': 24, 'offset': 64}]
        nodes = [
            {'id': '0:1', 'type': 'PAGE', 'name': 'P'},
            {'id': '1:0', 'type': 'FRAME', 'parentId': '0:1', 'layoutMode': 'NONE', 'x': 0, 'y': 0, 'width': 400, 'height': 400, 'layoutGrids': grids, 'effects': effect},
            {'id': '1:1', 'type': 'FRAME', 'parentId': '0:1', 'layoutMode': 'NONE', 'x': 0, 'y': 500, 'width': 400, 'height': 400, 'layoutGrids': grids, 'effects': effect},
            {'id': '1:2', 'type': 'FRAME', 'parentId': '0:1', 'layoutMode': 'NONE', 'x': 0, 'y': 1000, 'width': 400, 'height': 400, 'layoutGrids': grids, 'effects': effect},
            {'id': '2:0', 'type': 'FRAME', 'parentId': '0:1', 'layoutMode': 'NONE', 'x': 500, 'y': 0, 'width': 300, 'height': 500},
        ]
        for i in range(3):
            cid = f'2:{10 + i}'
            nodes.append({'id': cid, 'parentId': '2:0', 'type': 'FRAME', 'name': 'Card', 'layoutMode': 'NONE', 'x': 520, 'y': 20 + i * 110, 'width': 240, 'height': 90, 'boundVariables': {}})
            nodes.append({'id': f'2:{20 + i}', 'parentId': cid, 'type': 'TEXT', 'name': 'Label', 'x': 532, 'y': 30 + i * 110, 'width': 120, 'height': 20, 'characters': f'Card {i + 1}', 'fontName': fn, 'fontSize': 20})
            nodes.append({'id': f'2:{30 + i}', 'parentId': cid, 'type': 'RECTANGLE', 'name': 'Dot', 'x': 700, 'y': 30 + i * 110, 'width': 12, 'height': 12, 'visible': (i == 0)})
        rb = {'schema': 'figma-flow-native-fast-read-v2', 'fileKey': 'File123', 'pageId': '0:1', 'nodes': nodes, 'variables': []}
        diag = figma_refactor.diagnose(rb, min_repeat=3)
        self.assertEqual(len(diag['text_style_promotions']), 1)
        self.assertEqual(len(diag['effect_style_promotions']), 1)
        self.assertEqual(len(diag['grid_style_promotions']), 1)
        cprops = diag['component_extractions'][0]['component_properties']
        self.assertEqual({p['type'] for p in cprops}, {'TEXT', 'BOOLEAN'})
        targets = diag['component_extractions'][0]['instance_targets']
        self.assertEqual(targets[0]['property_values']['show_Dot'], False)

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            plan_path = tdir / 'plan.json'
            pdoc = figma_refactor.plan(rb, 'File123', '0:1', out=plan_path)
            post = copy.deepcopy(rb)
            post['styles'] = [
                {'id': 'ts:1', 'name': pdoc['refactor']['text_style_promotions'][0]['style_name']},
                {'id': 'es:1', 'name': pdoc['refactor']['effect_style_promotions'][0]['style_name']},
                {'id': 'gs:1', 'name': pdoc['refactor']['grid_style_promotions'][0]['style_name']},
            ]
            for tp in pdoc['refactor']['text_style_promotions']:
                for nid in tp['node_ids']:
                    next(n for n in post['nodes'] if n['id'] == nid)['textStyleId'] = 'ts:1'
            for ep in pdoc['refactor']['effect_style_promotions']:
                for nid in ep['node_ids']:
                    next(n for n in post['nodes'] if n['id'] == nid)['effectStyleId'] = 'es:1'
            for gp in pdoc['refactor']['grid_style_promotions']:
                for nid in gp['node_ids']:
                    next(n for n in post['nodes'] if n['id'] == nid)['gridStyleId'] = 'gs:1'
            for idx, tgt in enumerate(pdoc['refactor']['component_extractions'][0]['instance_targets'], start=1):
                pvals = tgt.get('property_values') or {}
                post['nodes'].append({
                    'id': f'9:{idx}',
                    'type': 'INSTANCE',
                    'refactorTargetKey': tgt['node_id'],
                    'componentProperties': {f'{k}#{idx}:0': {'type': 'BOOLEAN' if isinstance(v, bool) else 'TEXT', 'value': v} for k, v in pvals.items()},
                })
            for conv in pdoc['refactor']['auto_layout_conversions']:
                next(n for n in post['nodes'] if n['id'] == conv['frame_id'])['layoutMode'] = conv['direction']
            ver = figma_refactor.verify(pdoc, post)
            self.assertTrue(ver['passed'], ver['errors'])

            # Break property value -> verify catches it and live_accept fails closed
            rb_first = tdir / 'first.json'
            rb_first.write_text(json.dumps({'fileKey': 'File123', 'pageId': '0:1'}), encoding='utf-8')
            rb_edit = tdir / 'edit.json'
            bad_post = copy.deepcopy(post)
            bad_post['fileKey'] = 'File123'
            bad_post['pageId'] = '0:1'
            bad_inst = next(n for n in bad_post['nodes'] if n['id'] == '9:1')
            bad_inst['componentProperties']['show_Dot#1:0']['value'] = True
            rb_edit.write_text(json.dumps(bad_post), encoding='utf-8')

            online_env = {'schema': schema_ids.ID['liveAcceptanceReport'], 'command': 'check-env', 'ready': True, 'workspace': str(tdir), 'setup': {'already_configured': True, 'server_running': True}, 'sessions': [{'session_id': 's-1', 'native_status': 'current-self-reported'}], 'blockers': []}
            first_ok = {'state': 'ok', 'workspace': str(tdir), 'session_id': 's-1', 'operation_id': 'a1' * 16, 'file_key': 'File123', 'page_id': '0:1', 'node_id': '1:0', 'readback': str(rb_first)}
            edit_op = {'id': 'b2' * 16, 'session_id': 's-1', 'readback': str(rb_edit)}
            op_detail = {'journal': {'phases': [{'phase': 'queued'}, {'phase': 'native-started'}, {'phase': 'reconciled'}]}}
            with mock.patch.object(figma_live_accept, 'check_env', return_value=online_env), \
                 mock.patch.object(figma_live_accept.figma_control, 'first_read', return_value=first_ok), \
                 mock.patch.object(figma_live_accept.figma_control.workspace, 'prepare', return_value={'revision': 'rev-1'}), \
                 mock.patch.object(figma_live_accept.figma_control, 'run_control_operation', return_value=edit_op), \
                 mock.patch.object(figma_live_accept.figma_control, 'status', return_value=op_detail):
                live_res = figma_live_accept.run(tdir, scenario='native-edit-roundtrip', plan=plan_path)
            self.assertEqual(live_res['evidence'][0]['status'], 'failed')
            self.assertIn('Refactor verify failed', live_res['evidence'][0]['notes'])


if __name__ == '__main__':
    unittest.main()
