"""Round 4 parity, bugfix, quality-gate, and shared-helper regression tests."""
from contextlib import redirect_stdout
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'
TESTS = ROOT / 'tests'
for _p in (TOOLS, TESTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import design_quality  # noqa: E402
import figma_control  # noqa: E402
import figma_live_accept  # noqa: E402
import figma_refactor  # noqa: E402
import figma_workspace  # noqa: E402
import graph_sync  # noqa: E402
import native_edit  # noqa: E402
import native_schema  # noqa: E402
import web_design  # noqa: E402
from test_graph_sync import fixture as graph_sync_fixture  # noqa: E402


class Round4ParityAndDedupTests(unittest.TestCase):
    def test_workspace_prepare_repairs_legacy_sha_prunes_generations_and_replay_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / 'workspace'
            identity = root / 'identity.json'
            identity.write_text('{"id":"99999"}', encoding='utf-8')
            figma_workspace.init(ws, identity)

            first = figma_workspace.prepare(
                ws, 'task-a', 'Read Page A', 'discover', ['--file-key', 'F1', '--page-id', '1:1']
            )
            # Simulate a legacy task record missing generator_sha256 before a second prepare
            with figma_workspace.locked(ws) as locked_root:
                cat = figma_workspace.current(locked_root)
                legacy_tasks = []
                for row in cat['tasks']:
                    copied = dict(row)
                    copied.pop('generator_sha256', None)
                    legacy_tasks.append(copied)
                figma_workspace.publish(locked_root, {**cat, 'tasks': legacy_tasks})

            second = figma_workspace.prepare(
                ws, 'task-b', 'Read Page B', 'discover', ['--file-key', 'F2', '--page-id', '2:1']
            )
            self.assertNotEqual(first['revision'], second['revision'])

            # Populate extra 32-hex stale generation directories and verify publish retains active + 5 newest
            gen_dir = ws / '.generations'
            stale_ids = [f'{i:032x}' for i in range(1, 10)]
            for idx, gid in enumerate(stale_ids):
                d = gen_dir / gid
                d.mkdir(parents=True, exist_ok=True)
                (d / 'stamp').write_text('x', encoding='utf-8')
                os.utime(d, (1000 + idx, 1000 + idx))

            with figma_workspace.locked(ws) as locked_root:
                cat = figma_workspace.current(locked_root)
                committed = figma_workspace.publish(locked_root, cat)
            remaining = sorted(
                p.name for p in gen_dir.iterdir()
                if p.is_dir() and len(p.name) == 32 and all(c in '0123456789abcdef' for c in p.name)
            )
            self.assertEqual(len(remaining), 6)
            self.assertIn(committed['generation'], remaining)

            # replay-batch CLI replays prepared tasks using workspace catalogue.json and exits 0
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                rc = figma_workspace.main([
                    'replay-batch',
                    '--workspace', str(ws),
                ])
            self.assertEqual(rc, 0)
            payload = json.loads(stdout.getvalue())
            # task-a had its repaired placeholder generator_sha256 replaced; current task-b did not need replay
            self.assertEqual(payload['replayed'], 1)

    def test_native_edit_rejects_duplicate_json_keys_in_pinned_web_graph(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            dup_graph = root / 'dup.json'
            dup_bytes = (
                b'{"version":1,"id":"dup-site","id":"other-site","title":"Dup",'
                b'"nodes":[{"id":"WEB-home","type":"screen","title":"Home",'
                b'"layout":{"width":390,"height":844},"elements":[]}],"edges":[]}'
            )
            dup_graph.write_bytes(dup_bytes)
            sha = hashlib.sha256(dup_bytes).hexdigest()
            plan = {
                'schema': 'figma-flow-native-edit-plan-v1',
                'file_key': 'F1',
                'page_id': '1:1',
                'web_design': {
                    'schema': 'figma-flow-web-design-v1',
                    'source_graph_path': str(dup_graph),
                    'graph_sha256': sha,
                    'graph_id': 'dup-site',
                    'readback_scope': 'page',
                    'screens': [{
                        'id': 'WEB-home',
                        'type': 'screen',
                        'title': 'Home',
                        'layout': {'width': 390, 'height': 844},
                        'elements': [],
                    }],
                },
            }
            with self.assertRaisesRegex(ValueError, 'not valid JSON'):
                native_edit.validate_plan(plan)

    def test_web_design_layout_hints_alpha_mask_and_private_writes(self):
        base_graph = {
            'version': 1,
            'id': 'sample-app',
            'title': 'Sample',
            'nodes': [{
                'id': 'WEB-home',
                'type': 'screen',
                'title': 'Home',
                'status': 'observed',
                'layout': {'width': 1280, 'height': 800},
                'elements': [{
                    'id': 'el-grid',
                    'kind': 'frame',
                    'box': {'x': 0, 'y': 0, 'width': 600, 'height': 400},
                    'layoutHints': {
                        'mode': 'GRID',
                        'gridColumns': 2,
                        'gridRowCount': 2,
                        'gridColumnSizes': [{'type': 'FIXED', 'value': 240}, {'type': 'FLEX'}],
                        'gridRowSizes': [{'type': 'HUG'}, {'type': 'FIXED', 'value': 120}],
                        'primaryAxisAlignItems': 'MIN',
                        'counterAxisAlignItems': 'CENTER',
                        'layoutSizingHorizontal': 'FILL',
                        'layoutSizingVertical': 'HUG',
                        'minWidth': 200,
                        'maxWidth': 1200,
                    },
                    'paint': {
                        'alphaMask': {
                            'angle': 180,
                            'stops': [
                                {'position': 0, 'color': '#000000'},
                                {'position': 1, 'color': '#00000000'},
                            ],
                        },
                    },
                }],
            }],
            'edges': [],
        }
        screens = web_design.validate_graph(base_graph)
        self.assertEqual(len(screens), 1)

        bad_angle = json.loads(json.dumps(base_graph))
        bad_angle['nodes'][0]['elements'][0]['paint']['alphaMask']['angle'] = 45
        with self.assertRaisesRegex(ValueError, '90 or 180'):
            web_design.validate_graph(bad_angle)

        bad_track = json.loads(json.dumps(base_graph))
        bad_track['nodes'][0]['elements'][0]['layoutHints']['gridRowCount'] = 0
        with self.assertRaisesRegex(ValueError, 'gridRowCount'):
            web_design.validate_graph(bad_track)

        bad_bounds = json.loads(json.dumps(base_graph))
        bad_bounds['nodes'][0]['elements'][0]['layoutHints']['minWidth'] = 1400
        with self.assertRaisesRegex(ValueError, 'minWidth/maxWidth'):
            web_design.validate_graph(bad_bounds)

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            src = tdir / 'graph.json'
            src.write_text(json.dumps(base_graph), encoding='utf-8')
            symlink_dir = tdir / 'linkdir'
            real_dir = tdir / 'realdir'
            real_dir.mkdir()
            symlink_dir.symlink_to(real_dir)
            with self.assertRaisesRegex(ValueError, 'symlinked parent'):
                web_design.build_plan(src, 'FILE1', '1:1', symlink_dir / 'plan.json')

    def test_figma_refactor_sizing_wrap_guard_and_verify(self):
        nodes = [
            {
                'id': '1:1', 'type': 'FRAME', 'parentId': '0:1',
                'layoutMode': 'HORIZONTAL', 'layoutWrap': 'WRAP', 'counterAxisSpacing': 16,
                'minWidth': 120, 'maxWidth': 480,
                'x': 0, 'y': 0, 'width': 320, 'height': 100,
                'fills': [], 'children': ['1:2'],
            },
            {
                'id': '1:2', 'type': 'FRAME', 'parentId': '0:1',
                'layoutMode': 'HORIZONTAL', 'layoutWrap': 'NO_WRAP', 'counterAxisSpacing': 20,
                'minWidth': 120, 'maxWidth': 480,
                'x': 0, 'y': 120, 'width': 320, 'height': 100,
                'fills': [], 'children': [],
            },
            {
                'id': '1:3', 'type': 'FRAME', 'parentId': '0:1',
                'layoutMode': 'HORIZONTAL', 'layoutWrap': 'WRAP', 'counterAxisSpacing': 16,
                'minWidth': 120, 'maxWidth': 480,
                'x': 0, 'y': 240, 'width': 320, 'height': 100,
                'fills': [], 'children': [],
            },
        ]
        readback = {'pageId': '0:1', 'nodes': nodes}
        diag = figma_refactor.diagnose(readback, min_repeat=2)
        promos = {p['token_name']: p for p in diag['variable_promotions']}
        self.assertIn('sizing/120', promos)
        self.assertEqual(promos['sizing/120']['scopes'], ['WIDTH_HEIGHT'])
        self.assertEqual(promos['sizing/480']['scopes'], ['WIDTH_HEIGHT'])
        # Only nodes with layoutWrap == WRAP keep counterAxisSpacing promotions
        counter_promo = promos.get('space/16')
        self.assertIsNotNone(counter_promo)
        self.assertNotIn('1:2', {b['node_id'] for b in counter_promo['bindings']})

        # Verify handles frames lacking figmaKey & expanded verification checks
        plan_doc = {
            'schema': 'figma-flow-native-edit-plan-v1',
            'file_key': 'F1',
            'page_id': '0:1',
            'refactor': {
                'schema': 'figma-flow-native-refactor-v1',
                'readback_sha256': 'd' * 64,
                'collection_name': 'Refactored Tokens',
                'variable_promotions': [promos['sizing/120']],
                'text_style_promotions': [],
                'effect_style_promotions': [],
                'grid_style_promotions': [],
                'component_extractions': [],
                'auto_layout_conversions': [{
                    'frame_id': '1:2',
                    'before_layout_mode': 'NONE',
                    'ordered_children': ['1:20', '1:21'],
                    'direction': 'HORIZONTAL',
                    'gap': 8,
                    'padding': [0, 0, 0, 0],
                }],
            },
        }
        post_readback = {
            'variables': [{'id': 'v:minW', 'name': 'sizing/120'}],
            'nodes': [
                {'id': '1:1', 'type': 'FRAME', 'boundVariables': {'minWidth': {'type': 'VARIABLE_ALIAS', 'id': 'v:minW'}}},
                {'id': '1:2', 'type': 'FRAME', 'layoutMode': 'HORIZONTAL', 'itemSpacing': 8,
                 'boundVariables': {'minWidth': {'type': 'VARIABLE_ALIAS', 'id': 'v:minW'}}},
                {'id': '1:3', 'type': 'FRAME', 'boundVariables': {'minWidth': {'type': 'VARIABLE_ALIAS', 'id': 'v:minW'}}},
            ],
        }
        verified = figma_refactor.verify(plan_doc, post_readback)
        self.assertTrue(verified['passed'], verified)

    def test_design_quality_detects_generalized_effects_shadows(self):
        layers = [
            {
                'id': f'card-{i}', 'kind': 'rect', 'x': 16, 'y': 24 + i * 80, 'w': 320, 'h': 64,
                'fill': '#FFFFFF', 'role': 'card',
                'effects': [{'type': 'DROP_SHADOW', 'x': 0, 'y': 4, 'blur': 12, 'spread': 0, 'color': '#111827'}],
            }
            for i in range(6)
        ] + [
            {
                'id': 'hidden-shadow', 'kind': 'rect', 'x': 16, 'y': 600, 'w': 120, 'h': 40,
                'fill': '#FFFFFF', 'role': 'card',
                'effects': [{'type': 'INNER_SHADOW', 'visible': False, 'radius': 4}],
            }
        ]
        state = {'width': 390, 'height': 844, 'bg': '#F8FAFC', 'control_boxes': {}, 'layers': layers}
        warnings = []
        boxes = {l['id']: design_quality._box(l) for l in layers}
        row = design_quality._compute_aesthetic_quality(
            state, {'id': 'cand', 'colors': {}}, 'mobile', layers, boxes, {}, 'S-ENTRY', None,
            lambda sev, code, target, detail: warnings.append({'severity': sev, 'code': code, 'target': target, 'detail': detail}),
        )
        self.assertEqual(row['shadow_layer_count'], 6)
        self.assertTrue(any(w['code'] == 'ai-slop-pattern' and '그림자 레이어(6개)' in w['detail'] for w in warnings))

    def test_live_accept_enforces_senior_readback_and_refactor_verification(self):
        cmd_tokens = figma_live_accept.SCENARIOS[2]['command']
        self.assertIn('--with-fast-read', cmd_tokens)

        with tempfile.TemporaryDirectory() as tmp:
            rb_path = Path(tmp) / 'readback.json'
            rb_path.write_text(json.dumps({
                'schema': 'figma-flow-native-edit-result-v1',
                'file_key': 'F1',
                'page_id': '1:1',
            }), encoding='utf-8')
            rb_sha = hashlib.sha256(rb_path.read_bytes()).hexdigest()
            base_row = {
                'id': 'multi-mode-and-styles',
                'status': 'observed',
                'session_id': 'sess-1234',
                'operation_id': 'a' * 32,
                'file_key': 'LiveFileKey123',
                'page_id': '1:1',
                'journal_phases': ['queued', 'claimed', 'native-started', 'result-received', 'reconciled'],
                'readback_path': str(rb_path),
                'readback_sha256': rb_sha,
            }

            errs_empty_senior = []
            figma_live_accept._verify_observed_row(2, {
                **base_row,
                'senior_readback': {
                    'variable_count': 0,
                    'collection_count': 1,
                    'mode_count': 2,
                    'text_style_count': 0,
                    'effect_style_count': 0,
                    'grid_style_count': 0,
                },
            }, errs_empty_senior)
            self.assertTrue(any('variable' in e for e in errs_empty_senior))
            self.assertTrue(any('style' in e for e in errs_empty_senior))

            errs_ref = []
            figma_live_accept._verify_observed_row(1, {
                **base_row,
                'id': 'real-edit',
                'refactor_verification': {'passed': False, 'errors': ['missing']},
            }, errs_ref)
            self.assertTrue(any('refactor_verification failed' in e for e in errs_ref))

    def test_figma_control_reports_server_stale_and_stale_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / 'workspace'
            identity = root / 'identity.json'
            identity.write_text('{"id":"12345"}', encoding='utf-8')
            figma_workspace.init(ws, identity)
            figma_workspace.prepare(ws, 'read-1', 'Read', 'discover', ['--file-key', 'F1', '--page-id', '1:1'])
            figma_control.enable(ws, 49199)
            figma_workspace.refresh(ws)

            with mock.patch.object(figma_control.workspace_registry, 'discover_workspaces', return_value=[]), \
                 mock.patch.object(figma_control.workspace_registry, 'resolve_workspace', return_value=ws.resolve()), \
                 mock.patch.object(figma_control.plugin_startup, 'require_current', return_value={'status': 'ready', 'codex': {'installedPath': str(ROOT)}, 'native': {}}), \
                 mock.patch.object(figma_control.local_endpoint, 'probe_readiness', return_value={'schema': 'old', 'protocol': 0, 'version': '0.0', 'implementation': '0' * 64}):
                stale_status = figma_control.setup_status(ws)
            self.assertTrue(stale_status['server_stale'])
            self.assertEqual(stale_status['next_action'], 'restart-serve')

            expected_rdy = figma_control.readiness()
            with mock.patch.object(figma_control.workspace_registry, 'discover_workspaces', return_value=[]), \
                 mock.patch.object(figma_control.workspace_registry, 'resolve_workspace', return_value=ws.resolve()), \
                 mock.patch.object(figma_control.plugin_startup, 'require_current', return_value={'status': 'ready', 'codex': {'installedPath': str(ROOT)}, 'native': {}}), \
                 mock.patch.object(figma_control.local_endpoint, 'probe_readiness', return_value={**expected_rdy, 'native_status': 'stale'}), \
                 mock.patch.object(figma_control, 'relay_request', return_value={'state': 'ok', 'sessions': [{'session_id': 's1', 'file_key': 'F1', 'page_id': '1:1', 'native_status': 'stale-generation', 'generation': 'f' * 32}]}):
                sess_status = figma_control.setup_status(ws)
            self.assertEqual(sess_status['stale_session_count'], 1)
            self.assertEqual(sess_status['stale_sessions'][0]['session_id'], 's1')

    def test_native_schema_and_graph_sync_bundled_helpers(self):
        native_schema.validate_shadows([{'x': 0, 'y': 2, 'blur': 8, 'spread': 0, 'color': '#112233', 'opacity': 0.25}], 'card')
        native_schema.validate_effects([
            {'type': 'DROP_SHADOW', 'radius': 8, 'offset': {'x': 0, 'y': 2}, 'color': '#112233', 'opacity': 0.3},
            {'type': 'BACKGROUND_BLUR', 'radius': 12},
        ], 'card')
        self.assertEqual(native_schema.default_layout_grids(1280)[0]['count'], 12)
        self.assertEqual(native_schema.default_layout_grids(768)[0]['count'], 8)
        self.assertEqual(native_schema.default_layout_grids(390)[0]['count'], 4)
        normalized = native_schema.normalize_layout_grids([{'pattern': 'COLUMNS', 'count': 6, 'gutterSize': 16, 'offset': 24}], width=1280)
        self.assertEqual(normalized[0]['alignment'], 'STRETCH')
        native_schema.validate_dimension_bounds({'minWidth': 100, 'maxWidth': 200}, label='test')
        with self.assertRaises(ValueError):
            native_schema.validate_dimension_bounds({'minWidth': 300, 'maxWidth': 200}, label='test')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph_obj, native = graph_sync_fixture()
            graph_path = root / 'graph.json'
            graph_path.write_text(json.dumps(graph_obj), encoding='utf-8')
            web_module = root / 'tokens.css'
            out_dir = root / 'sync-bundle'
            graph_sync.export_bundle(graph_path, out_dir, web_module, baseline=native)
            code = (out_dir / 'code.js').read_text(encoding='utf-8')
            helper_pos = code.find('function nativeInferVariableScopes(')
            sync_pos = code.find('function graphSyncWritable(')
            self.assertGreater(helper_pos, 0)
            self.assertGreater(sync_pos, helper_pos)


if __name__ == '__main__':
    unittest.main()
