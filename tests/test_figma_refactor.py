#!/usr/bin/env python3
"""Tests for existing Figma file auto-refactor diagnosis, planning, and verification."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]

import figma_refactor
import native_edit
from refactor_page import instance_rows


def converted(frame, conversion):
    """Give a frame what a correct apply and a fast read say about it."""
    frame.update(layoutMode=conversion['direction'], itemSpacing=conversion.get('gap', 0),
                 **dict(zip(('paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft'), conversion['padding'])))
    if conversion.get('wrap'):
        frame.update(layoutWrap='WRAP', counterAxisSpacing=conversion['counter_axis_spacing'])
    for planned, field in (('grid_columns', 'gridColumnCount'), ('grid_rows', 'gridRowCount'), ('column_gap', 'gridColumnGap'), ('row_gap', 'gridRowGap')):
        if planned in conversion:
            frame[field] = conversion[planned]


def _properties(extraction, target):
    return {f"{prop['name']}#1:0": {'value': target.get('property_values', {}).get(prop['name'], prop['default_value'])}
            for prop in extraction.get('component_properties') or []}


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
    for node in nodes:
        node['look'] = {}
    return {'schema': 'draftmaru-graph-native-discovery-v1', 'fileKey': 'file123', 'page_id': '0:1', 'nodes': nodes, 'variables': []}


class FigmaRefactorTests(unittest.TestCase):
    def test_native_shadow_readback_metadata_does_not_block_refactor_plan(self):
        rb = _sample_readback()
        shadow = {
            'type': 'DROP_SHADOW', 'visible': True, 'radius': 4,
            'color': {'r': 0, 'g': 0, 'b': 0, 'a': 0.25},
            'offset': {'x': 0, 'y': 4}, 'spread': 0,
            'blendMode': 'NORMAL', 'showShadowBehindNode': False,
        }
        cards = [n for n in rb['nodes'] if n.get('name') == 'Card']
        for n in cards:
            n['effects'] = [{**shadow, 'boundVariables': {}}]
        plan = figma_refactor.plan(rb, 'file123', '0:1')
        promotions = plan['refactor']['effect_style_promotions']
        self.assertEqual(len(promotions), 1)
        self.assertEqual(promotions[0]['effects'], [shadow])
        self.assertEqual(promotions[0]['node_ids'], [n['id'] for n in cards])
        self.assertEqual(cards[0]['effects'][0]['boundVariables'], {})
        self.assertIn('refactor', native_edit.validate_plan(plan))

        for n in cards:
            n['effects'][0]['boundVariables'] = {'color': {'type': 'VARIABLE_ALIAS', 'id': 'V:1'}}
        bound_plan = figma_refactor.plan(rb, 'file123', '0:1')
        self.assertEqual(bound_plan['refactor']['effect_style_promotions'], [])
        self.assertTrue(bound_plan['refactor']['variable_promotions'])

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
                    post['nodes'] += instance_rows(post['nodes'], tgt['node_id'], f'9:{idx}', refactorTargetKey=tgt['node_id'], componentProperties=_properties(ext, tgt))
            for conv in pdoc['refactor']['auto_layout_conversions']:
                converted(next(n for n in post['nodes'] if n['id'] == conv['frame_id']), conv)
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
        for node in nodes:
            node['look'] = {}
        rb = {'schema': 'draftmaru-graph-native-discovery-v1', 'fileKey': 'file123', 'pageId': '0:9', 'nodes': nodes, 'variables': []}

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

            extraction = pdoc['refactor']['component_extractions'][0]
            # Verify both expert_readback pluginData.refactorTargetKey and apply_result receipt resolution
            post['expert_readback'] = {
                'nodes': [{'id': '9:1', 'type': 'INSTANCE', 'pluginData': {'refactorTargetKey': targets[0]['node_id']},
                           'componentProperties': _properties(extraction, targets[0])}]
            }
            for idx, target in enumerate(targets, start=1):
                post['nodes'] += instance_rows(post['nodes'], target['node_id'], f'9:{idx}', componentProperties=_properties(extraction, target))
            for conv in pdoc['refactor']['auto_layout_conversions']:
                converted(next(row for row in post['nodes'] if row['id'] == conv['frame_id']), conv)
            receipt = {'refactor': {'instances': [{'source_target': targets[1]['node_id'], 'instance_id': '9:2'}]}}
            ver = figma_refactor.verify(pdoc, post, apply_result=receipt)
            self.assertTrue(ver['passed'], ver['errors'])

    def test_wrapped_horizontal_inference_and_verify_cli_apply_result(self):
        rb = {
            'schema': 'draftmaru-native-fast-read-v2',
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
            command = ['verify', '--plan', str(plan_path), '--readback', str(post_path), '--apply-result', str(app_path)]
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(figma_refactor.main(command), 3)
            result = json.loads(out.getvalue())
            self.assertEqual((result['status'], result['passed'], result['errors']), ('partial', False, []))
            self.assertEqual(result['unobserved'], [f'10:0.{field}' for field in (
                'layoutWrap', 'counterAxisSpacing', 'itemSpacing', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft')])
            self.assertIn('10:0.layoutWrap, 10:0.counterAxisSpacing', err.getvalue())
            self.assertIn('plan-run --kind fast-read --persist', err.getvalue())

            converted(post['nodes'][1], convs[0])
            post_path.write_text(json.dumps(post), encoding='utf-8')
            with redirect_stdout(io.StringIO()):
                self.assertEqual(figma_refactor.main(command), 0)

    def test_rejects_outer_control_envelope_in_diagnose_plan_and_verify(self):
        rb = _sample_readback()
        pdoc = figma_refactor.plan(rb, 'file123', '0:1')
        envelope = {'plan_id': 'a' * 32, 'state': 'ok', 'result': rb}
        with self.assertRaisesRegex(ValueError, r'\.readback|\.result'):
            figma_refactor.diagnose(envelope)
        with self.assertRaisesRegex(ValueError, r'\.readback|\.result'):
            figma_refactor.plan(envelope, 'file123', '0:1')
        with self.assertRaisesRegex(ValueError, r'\.readback|\.result'):
            figma_refactor.verify(pdoc, envelope)
        op_env = {'operation_id': 'b' * 32, 'result': rb}
        with self.assertRaisesRegex(ValueError, r'\.readback|\.result'):
            figma_refactor.diagnose(op_env)

    def test_effect_style_verify_checks_shared_id_definition_and_multi_effect_order(self):
        s1 = {
            'type': 'DROP_SHADOW', 'visible': True, 'radius': 4,
            'color': {'r': 0, 'g': 0, 'b': 0, 'a': 0.25},
            'offset': {'x': 0, 'y': 2}, 'spread': 0,
            'blendMode': 'NORMAL', 'showShadowBehindNode': False,
        }
        s2 = {
            'type': 'DROP_SHADOW', 'visible': True, 'radius': 12,
            'color': {'r': 0, 'g': 0, 'b': 0, 'a': 0.12},
            'offset': {'x': 0, 'y': 8}, 'spread': -2,
            'blendMode': 'NORMAL', 'showShadowBehindNode': False,
        }
        rb = {
            'schema': 'draftmaru-graph-native-discovery-v1',
            'fileKey': 'file123',
            'pageId': '0:1',
            'nodes': [
                {'id': '0:1', 'type': 'PAGE'},
                {'id': '1:1', 'parentId': '0:1', 'type': 'RECTANGLE', 'effects': [s1, s2]},
                {'id': '1:2', 'parentId': '0:1', 'type': 'RECTANGLE', 'effects': [s1, s2]},
                {'id': '1:3', 'parentId': '0:1', 'type': 'RECTANGLE', 'effects': [s1, s2]},
            ],
            'variables': [],
            'styles': [],
        }
        pdoc = figma_refactor.plan(rb, 'file123', '0:1')
        ep = pdoc['refactor']['effect_style_promotions'][0]
        sname = ep['style_name']

        # Split effectStyleId across promoted nodes must fail
        split_post = json.loads(json.dumps(rb))
        split_post['nodes'][1]['effectStyleId'] = 'S:e1'
        split_post['nodes'][2]['effectStyleId'] = 'S:e2'
        split_post['nodes'][3]['effectStyleId'] = 'S:e1'
        split_post['styles'] = [
            {'id': 'S:e1', 'name': sname, 'type': 'EFFECT', 'effects': [s1, s2]},
            {'id': 'S:e2', 'name': sname, 'type': 'EFFECT', 'effects': [s1, s2]},
        ]
        res_split = figma_refactor.verify(pdoc, split_post)
        self.assertFalse(res_split['passed'])
        self.assertTrue(any('effect-style' in e for e in res_split['errors']))

        # Missing style definition when styles list is present must fail
        miss_post = json.loads(json.dumps(rb))
        for i in (1, 2, 3):
            miss_post['nodes'][i]['effectStyleId'] = 'S:e1'
        miss_post['styles'] = []
        res_miss = figma_refactor.verify(pdoc, miss_post)
        self.assertFalse(res_miss['passed'])

        # Reversed multi-effect order must fail
        rev_post = json.loads(json.dumps(rb))
        for i in (1, 2, 3):
            rev_post['nodes'][i]['effectStyleId'] = 'S:e1'
            rev_post['nodes'][i]['effects'] = [s2, s1]
        rev_post['styles'] = [{'id': 'S:e1', 'name': sname, 'type': 'EFFECT', 'effects': [s2, s1]}]
        res_rev = figma_refactor.verify(pdoc, rev_post)
        self.assertFalse(res_rev['passed'])

        # Matching shared ID + apply_result + exact order passes and includes undo_guidance
        good_post = json.loads(json.dumps(rb))
        for i in (1, 2, 3):
            good_post['nodes'][i]['effectStyleId'] = 'S:e1'
        good_post['styles'] = [{'id': 'S:e1', 'name': sname, 'type': 'EFFECT', 'effects': [s1, s2]}]
        apply_res = {'refactor': {'effect_styles': [{'style_name': sname, 'style_id': 'S:e1'}]}}
        res_good = figma_refactor.verify(pdoc, good_post, apply_result=apply_res)
        self.assertTrue(res_good['passed'], res_good['errors'])
        self.assertIn('undo_guidance', res_good)
        for key in ('target', 'user_undo_instruction', 'next_readback_command', 'next_verify_command'):
            self.assertIn(key, res_good['undo_guidance'])

        # Mismatched apply_result style_id must fail
        bad_apply = {'refactor': {'effect_styles': [{'style_name': sname, 'style_id': 'S:other'}]}}
        res_bad_apply = figma_refactor.verify(pdoc, good_post, apply_result=bad_apply)
        # A conflict that the page itself does not show, such as a changed value of a new variable.
        late = figma_refactor.verify(pdoc, good_post, apply_result={**apply_res, 'rollback_conflicts': [{'variable_id': 'V:1', 'field': 'surface'}, 'Restore failed']})
        self.assertEqual((late['ok'], late['errors']), (False, ['apply-conflict: V:1.surface', 'apply-conflict: Restore failed']))
        self.assertFalse(res_bad_apply['passed'])

    def test_verify_restore_reports_three_buckets_and_cli(self):
        s1 = {
            'type': 'DROP_SHADOW', 'visible': True, 'radius': 4,
            'color': {'r': 0, 'g': 0, 'b': 0, 'a': 0.25},
            'offset': {'x': 0, 'y': 2}, 'spread': 0,
            'blendMode': 'NORMAL', 'showShadowBehindNode': False,
        }
        s2 = {
            'type': 'DROP_SHADOW', 'visible': True, 'radius': 10,
            'color': {'r': 0, 'g': 0, 'b': 0, 'a': 0.1},
            'offset': {'x': 0, 'y': 6}, 'spread': 0,
            'blendMode': 'NORMAL', 'showShadowBehindNode': False,
        }
        baseline = {
            'schema': 'draftmaru-native-fast-read-v2',
            'fileKey': 'file123',
            'pageId': '0:1',
            'nodes': [
                {'id': '0:1', 'type': 'PAGE'},
                {'id': '1:1', 'parentId': '0:1', 'type': 'RECTANGLE', 'x': 0, 'y': 0, 'width': 100, 'height': 40, 'effects': [s1, s2], 'effectStyleId': '', 'boundVariables': {}},
            ],
            'document_inventory': {'styles': [], 'collections': [], 'variables': []},
        }
        apply_res = {'refactor': {'effect_styles': [{'style_name': 'Refactored/Effect/DROP_SHADOW_1', 'style_id': 'S:orphan'}]}}

        # Orphaned file-global resource detected
        orphan_rb = json.loads(json.dumps(baseline))
        orphan_rb['document_inventory'] = {
            'styles': [{'id': 'S:orphan', 'type': 'EFFECT', 'name': 'Refactored/Effect/DROP_SHADOW_1'}],
            'collections': [],
            'variables': [],
        }
        res_orphan = figma_refactor.verify_restore(baseline, orphan_rb, apply_result=apply_res)
        self.assertFalse(res_orphan['passed'])
        self.assertEqual(res_orphan['file_global_resources']['status'], 'retained_orphan')
        self.assertEqual(res_orphan['node_properties']['status'], 'restored')
        self.assertEqual(res_orphan['references']['status'], 'restored')

        # A style that was there before the run is not an orphan
        res_reused = figma_refactor.verify_restore(orphan_rb, orphan_rb, apply_result=apply_res)
        self.assertTrue(res_reused['passed'])
        self.assertEqual(res_reused['file_global_resources'], {'status': 'removed', 'removed': [], 'retained_orphans': []})

        # Missing inventory -> inventory_unobserved
        no_inv_rb = json.loads(json.dumps(baseline))
        no_inv_rb.pop('document_inventory')
        res_unobs = figma_refactor.verify_restore(baseline, no_inv_rb, apply_result=apply_res)
        self.assertEqual(res_unobs['file_global_resources']['status'], 'inventory_unobserved')
        self.assertEqual((res_unobs['status'], res_unobs['passed']), ('partial', False))

        # Clean restore -> all 3 buckets clean
        with tempfile.TemporaryDirectory() as td:
            bpath = Path(td) / 'baseline.json'
            rpath = Path(td) / 'readback.json'
            apath = Path(td) / 'apply.json'
            bpath.write_text(json.dumps(baseline), encoding='utf-8')
            rpath.write_text(json.dumps(baseline), encoding='utf-8')
            apath.write_text(json.dumps(apply_res), encoding='utf-8')
            code = figma_refactor.main(['verify-restore', '--baseline', str(bpath), '--readback', str(rpath), '--apply-result', str(apath)])
            self.assertEqual(code, 0)
            rpath.write_text(json.dumps(no_inv_rb), encoding='utf-8')
            self.assertEqual(figma_refactor.main(['verify-restore', '--baseline', str(bpath), '--readback', str(rpath)]), 3)


if __name__ == '__main__':
    unittest.main()
