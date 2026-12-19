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


if __name__ == '__main__':
    unittest.main()
