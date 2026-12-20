#!/usr/bin/env python3
"""Tests for existing Figma file auto-refactor diagnosis, planning, and verification."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import figma_refactor
import native_edit


def _sample_readback():
    nodes = [
        {'id': '0:1', 'type': 'PAGE', 'name': 'Messy Page'},
        # Non-overlapping horizontal bar frame -> HORIZONTAL auto-layout + spacing/radius literals
        {
            'id': '1:0', 'parentId': '0:1', 'type': 'FRAME', 'name': 'Toolbar', 'layoutMode': 'NONE',
            'x': 24, 'y': 24, 'width': 440, 'height': 64,
            'fills': [{'type': 'SOLID', 'visible': True, 'opacity': 1, 'color': {'r': 1.0, 'g': 1.0, 'b': 1.0}}],
            'cornerRadius': 12, 'boundVariables': {},
        },
        {'id': '1:1', 'parentId': '1:0', 'type': 'RECTANGLE', 'name': 'BtnA', 'x': 40, 'y': 36, 'width': 120, 'height': 40, 'fills': [{'type': 'SOLID', 'visible': True, 'opacity': 1, 'color': {'r': 0.06, 'g': 0.46, 'b': 0.43}}], 'boundVariables': {}},
        {'id': '1:2', 'parentId': '1:0', 'type': 'RECTANGLE', 'name': 'BtnB', 'x': 176, 'y': 36, 'width': 120, 'height': 40, 'fills': [{'type': 'SOLID', 'visible': True, 'opacity': 1, 'color': {'r': 0.96, 'g': 0.96, 'b': 0.96}}], 'boundVariables': {}},
        # Overlapping frame must NOT convert to auto-layout
        {'id': '2:0', 'parentId': '0:1', 'type': 'FRAME', 'name': 'HeroStack', 'layoutMode': 'NONE', 'x': 24, 'y': 100, 'width': 400, 'height': 200},
        {'id': '2:1', 'parentId': '2:0', 'type': 'RECTANGLE', 'x': 30, 'y': 110, 'width': 200, 'height': 120},
        {'id': '2:2', 'parentId': '2:0', 'type': 'TEXT', 'x': 60, 'y': 130, 'width': 140, 'height': 40, 'characters': 'Overlay'},
        # Container holding 3 repeated uncomponentized card groups
        {'id': '3:0', 'parentId': '0:1', 'type': 'FRAME', 'name': 'Section', 'layoutMode': 'NONE', 'x': 24, 'y': 320, 'width': 900, 'height': 220},
    ]
    for i in range(3):
        fid = f'3:{10 + i}'
        nodes.append({'id': fid, 'parentId': '3:0', 'type': 'FRAME', 'name': 'Card', 'layoutMode': 'NONE', 'x': 40 + i * 240, 'y': 340, 'width': 200, 'height': 120, 'fills': [{'type': 'SOLID', 'visible': True, 'opacity': 1, 'color': {'r': 1.0, 'g': 1.0, 'b': 1.0}}], 'cornerRadius': 12, 'boundVariables': {}})
        nodes.append({'id': f'3:{20 + i}', 'parentId': fid, 'type': 'TEXT', 'name': 'Label', 'x': 56 + i * 240, 'y': 356, 'width': 160, 'height': 24, 'characters': f'Card {i + 1}'})
    return {'schema': 'figma-flow-graph-native-discovery-v1', 'fileKey': 'file123', 'page_id': '0:1', 'nodes': nodes, 'variables': []}


class FigmaRefactorTests(unittest.TestCase):
    def test_diagnose_plan_prepare_and_verify_roundtrip(self):
        rb = _sample_readback()
        diag = figma_refactor.diagnose(rb, min_repeat=3)
        self.assertGreaterEqual(diag['summary']['variable_promotions'], 2)
        self.assertEqual(diag['summary']['component_extractions'], 1)
        self.assertEqual(diag['summary']['instance_swaps'], 2)
        # HeroStack overlaps so it is skipped; Toolbar converts cleanly
        conv_ids = {c['frame_id']: c['direction'] for c in diag['auto_layout_conversions']}
        self.assertEqual(conv_ids.get('1:0'), 'HORIZONTAL')
        self.assertNotIn('2:0', conv_ids)

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            rb_path = tdir / 'readback.json'
            rb_path.write_text(json.dumps(rb))
            plan_path = tdir / 'refactor-plan.json'
            pdoc = figma_refactor.plan(rb, 'file123', '0:1', out=plan_path, readback_path=rb_path)
            self.assertIn('refactor', native_edit.validate_plan(pdoc))

            # prepare() succeeds without leaking readback_path into generated code.js
            prep_dir = tdir / 'prepared'
            prepared = native_edit.prepare(plan_path, prep_dir)
            code_js = (prep_dir / 'code.js').read_text()
            self.assertIn('nativeRefactorRun', code_js)
            self.assertNotIn(str(rb_path), code_js)
            self.assertEqual(prepared['status'], 'prepared-not-executed')

            # Simulate post-apply readback and run verify()
            post = json.loads(json.dumps(rb))
            for idx, promo in enumerate(pdoc['refactor']['variable_promotions'], start=1):
                vid = f'V:{idx}'
                post['variables'].append({'id': vid, 'name': promo['token_name']})
                for b in promo['bindings']:
                    node = next(n for n in post['nodes'] if n['id'] == b['node_id'])
                    if b['field'] in ('fills', 'strokes'):
                        node[b['field']][b.get('paint_index', 0)]['boundVariables'] = {'color': {'type': 'VARIABLE_ALIAS', 'id': vid}}
                    else:
                        node['boundVariables'][b['field']] = {'type': 'VARIABLE_ALIAS', 'id': vid}
            for ext in pdoc['refactor']['component_extractions']:
                for idx, tgt in enumerate(ext['instance_targets'], start=1):
                    post['nodes'].append({'id': f'9:{idx}', 'type': 'INSTANCE', 'refactorTargetKey': tgt['node_id']})
            for conv in pdoc['refactor']['auto_layout_conversions']:
                node = next(n for n in post['nodes'] if n['id'] == conv['frame_id'])
                node['layoutMode'] = conv['direction']
            ver = figma_refactor.verify(pdoc, post)
            self.assertTrue(ver['passed'], ver['errors'])

    def test_min_repeat_page_id_sparse_overrides_ui_plan_and_verify_receipt(self):
        nodes = [
            {'id': '0:9', 'type': 'PAGE', 'name': 'Alt Page'},
            # Repeat-2 color should be filtered out when min_repeat=3
            {'id': '1:1', 'parentId': '0:9', 'type': 'RECTANGLE', 'fills': [{'type': 'SOLID', 'visible': True, 'opacity': 1, 'color': {'r': 0.2, 'g': 0.3, 'b': 0.4}}], 'boundVariables': {}},
            {'id': '1:2', 'parentId': '0:9', 'type': 'RECTANGLE', 'fills': [{'type': 'SOLID', 'visible': True, 'opacity': 1, 'color': {'r': 0.2, 'g': 0.3, 'b': 0.4}}], 'boundVariables': {}},
            # Repeat-3 color should be promoted
            {'id': '1:3', 'parentId': '0:9', 'type': 'RECTANGLE', 'fills': [{'type': 'SOLID', 'visible': True, 'opacity': 1, 'color': {'r': 0.8, 'g': 0.1, 'b': 0.1}}], 'boundVariables': {}},
            {'id': '1:4', 'parentId': '0:9', 'type': 'RECTANGLE', 'fills': [{'type': 'SOLID', 'visible': True, 'opacity': 1, 'color': {'r': 0.8, 'g': 0.1, 'b': 0.1}}], 'boundVariables': {}},
            {'id': '1:5', 'parentId': '0:9', 'type': 'RECTANGLE', 'fills': [{'type': 'SOLID', 'visible': True, 'opacity': 1, 'color': {'r': 0.8, 'g': 0.1, 'b': 0.1}}], 'boundVariables': {}},
            {'id': '3:0', 'parentId': '0:9', 'type': 'FRAME', 'layoutMode': 'NONE', 'x': 0, 'y': 0, 'width': 900, 'height': 300},
        ]
        for i in range(3):
            cid = f'3:{10 + i}'
            nodes.append({'id': cid, 'parentId': '3:0', 'type': 'FRAME', 'name': 'Card', 'layoutMode': 'NONE', 'x': i * 240, 'y': 20, 'width': 200, 'height': 120, 'boundVariables': {}})
            nodes.append({'id': f'3:{20 + i}', 'parentId': cid, 'type': 'TEXT', 'name': 'Heading', 'x': i * 240 + 12, 'y': 30, 'width': 160, 'height': 20, 'characters': 'Same'})
            nodes.append({'id': f'3:{30 + i}', 'parentId': cid, 'type': 'TEXT', 'name': 'Sub', 'x': i * 240 + 12, 'y': 56, 'width': 160, 'height': 20, 'characters': f'Sub {i + 1}'})
        rb = {'schema': 'figma-flow-graph-native-discovery-v1', 'fileKey': 'file123', 'pageId': '0:9', 'nodes': nodes, 'variables': []}

        diag = figma_refactor.diagnose(rb, min_repeat=3)
        self.assertEqual(len(diag['variable_promotions']), 1)
        self.assertEqual(len(diag['variable_promotions'][0]['bindings']), 3)
        targets = diag['component_extractions'][0]['instance_targets']
        self.assertEqual(targets[0]['text_overrides'], [{'index': 1, 'characters': 'Sub 2'}])
        self.assertEqual(targets[1]['text_overrides'], [{'index': 1, 'characters': 'Sub 3'}])

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            rb_path = tdir / 'rb.json'
            rb_path.write_text(json.dumps(rb))
            plan_path = tdir / 'plan.json'
            pdoc = figma_refactor.plan(rb, 'file123', '0:9', out=plan_path, readback_path=rb_path)
            self.assertEqual(pdoc['page_id'], '0:9')

            prep_dir = tdir / 'prep'
            native_edit.prepare(plan_path, prep_dir)
            ui_html = (prep_dir / 'ui.html').read_text(encoding='utf-8')
            self.assertIn(pdoc['refactor']['variable_promotions'][0]['token_name'], ui_html)
            self.assertIn(pdoc['refactor']['component_extractions'][0]['component_name'], ui_html)

            post = json.loads(json.dumps(rb))
            promo = pdoc['refactor']['variable_promotions'][0]
            post['variables'].append({'id': 'V:1', 'name': promo['token_name']})
            for b in promo['bindings']:
                n = next(row for row in post['nodes'] if row['id'] == b['node_id'])
                n['fills'][0]['boundVariables'] = {'color': {'type': 'VARIABLE_ALIAS', 'id': 'V:1'}}

            # Verify both expert_readback pluginData.refactorTargetKey and apply_result receipt resolution
            post['expert_readback'] = {
                'nodes': [{'id': '9:1', 'type': 'INSTANCE', 'pluginData': {'refactorTargetKey': targets[0]['node_id']}}]
            }
            post['nodes'].append({'id': '9:2', 'type': 'INSTANCE'})
            for conv in pdoc['refactor']['auto_layout_conversions']:
                next(row for row in post['nodes'] if row['id'] == conv['frame_id'])['layoutMode'] = conv['direction']
            receipt = {'refactor': {'instances': [{'source_target': targets[1]['node_id'], 'instance_id': '9:2'}]}}
            ver = figma_refactor.verify(pdoc, post, apply_result=receipt)
            self.assertTrue(ver['passed'], ver['errors'])

    def test_wrapped_horizontal_inference_and_verify_cli_apply_result(self):
        rb = {
            'schema': 'figma-flow-native-fast-read-v2',
            'fileKey': 'File123',
            'pageId': '1:1',
            'nodes': [
                {'id': '1:1', 'type': 'PAGE'},
                {'id': '10:0', 'parentId': '1:1', 'type': 'FRAME', 'name': 'Tags', 'layoutMode': 'NONE', 'x': 0, 'y': 0, 'width': 260, 'height': 140},
                {'id': '10:1', 'parentId': '10:0', 'type': 'RECTANGLE', 'x': 12, 'y': 12, 'width': 80, 'height': 32},
                {'id': '10:2', 'parentId': '10:0', 'type': 'RECTANGLE', 'x': 100, 'y': 12, 'width': 80, 'height': 32},
                {'id': '10:3', 'parentId': '10:0', 'type': 'RECTANGLE', 'x': 12, 'y': 56, 'width': 90, 'height': 32},
            ],
            'variables': [],
        }
        diag = figma_refactor.diagnose(rb)
        convs = diag['auto_layout_conversions']
        self.assertEqual(len(convs), 1)
        self.assertEqual(convs[0]['direction'], 'HORIZONTAL')
        self.assertTrue(convs[0]['wrap'])
        self.assertEqual(convs[0]['counter_axis_spacing'], 12)
        with tempfile.TemporaryDirectory() as td:
            rb_path = Path(td) / 'rb.json'
            plan_path = Path(td) / 'plan.json'
            post_path = Path(td) / 'post.json'
            app_path = Path(td) / 'apply.json'
            rb_path.write_text(json.dumps(rb), encoding='utf-8')
            figma_refactor.plan(rb, 'File123', '1:1', out=plan_path, readback_path=rb_path)
            post = json.loads(json.dumps(rb))
            post['nodes'][1]['layoutMode'] = 'HORIZONTAL'
            post_path.write_text(json.dumps(post), encoding='utf-8')
            app_path.write_text(json.dumps({'refactor': {}}), encoding='utf-8')
            code = figma_refactor.main(['verify', '--plan', str(plan_path), '--readback', str(post_path), '--apply-result', str(app_path)])
            self.assertEqual(code, 0)


if __name__ == '__main__':
    unittest.main()
