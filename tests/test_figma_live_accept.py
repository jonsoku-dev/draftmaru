#!/usr/bin/env python3
"""Tests for the live Figma Design desktop acceptance harness and anti-mock verifier."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import figma_live_accept
import schema_ids


class FigmaLiveAcceptTests(unittest.TestCase):
    def test_check_env_honestly_reports_blockers_when_unconfigured(self):
        fake_setup = {
            'workspace': '/private/tmp/unconfigured-ws',
            'already_configured': False,
            'server_running': False,
            'next_action': 'setup-workspace',
            'next_command': 'python3 tools/figma_control.py setup',
            'guidance': 'Configure workspace first.',
        }
        with mock.patch.object(figma_live_accept.figma_control, 'setup_status', return_value=fake_setup):
            env = figma_live_accept.check_env('/private/tmp/unconfigured-ws')
        self.assertFalse(env['ready'])
        self.assertIn('workspace-not-configured', env['blockers'])
        self.assertIn('control-server-stopped', env['blockers'])

    def test_check_env_handles_none_workspace_cleanly(self):
        null_setup = {
            'workspace': None,
            'already_configured': False,
            'server_running': False,
            'next_action': 'recover-registration',
            'next_command': None,
            'guidance': 'No valid workspace.',
        }
        with mock.patch.object(figma_live_accept.figma_control, 'setup_status', return_value=null_setup):
            code = figma_live_accept.main(['check-env'])
            env = figma_live_accept.check_env(None)
        self.assertEqual(code, 0)
        self.assertFalse(env['ready'])
        self.assertIsNone(env['workspace'])
        self.assertIn('workspace-not-configured', env['blockers'])
        self.assertIn('control-server-stopped', env['blockers'])

    def test_template_defaults_to_pending_and_rejects_placeholders(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / 'tpl.json'
            doc = figma_live_accept.template(out, file_key='AbcDef123', page_id='10:20')
            self.assertTrue(out.is_file())
            self.assertEqual(doc['schema'], schema_ids.ID['liveAcceptanceReport'])
            self.assertEqual(doc['overall_status'], 'pending')
            for row in doc['evidence']:
                self.assertEqual(row['status'], 'pending')
                self.assertIsNone(row['readback_sha256'])
            res = figma_live_accept.verify_evidence(doc)
            self.assertFalse(res['passed'])
            self.assertIn('no-observed-live-evidence', res['errors'])
            with self.assertRaises(ValueError):
                figma_live_accept.template(out, file_key='mock_file_key', page_id='10:20')

    def test_run_returns_blocked_without_forging_pass_when_server_offline(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / 'report.json'
            offline_env = {
                'schema': schema_ids.ID['liveAcceptanceReport'],
                'command': 'check-env',
                'ready': False,
                'workspace': td,
                'setup': {'already_configured': False, 'server_running': False, 'guidance': 'Open Figma Design and run control serve.'},
                'sessions': [],
                'blockers': ['workspace-not-configured', 'control-server-stopped'],
            }
            with mock.patch.object(figma_live_accept, 'check_env', return_value=offline_env):
                code = figma_live_accept.main(['run', '--workspace', td, '--out', str(out)])
            self.assertEqual(code, 1)
            report = json.loads(out.read_text(encoding='utf-8'))
            self.assertEqual(report['overall_status'], 'blocked')
            self.assertEqual(report['evidence'][0]['status'], 'blocked')
            self.assertNotEqual(report['evidence'][0]['status'], 'observed')

    def test_run_and_verify_observed_live_evidence_with_sha256_and_anti_mock_guards(self):
        with tempfile.TemporaryDirectory() as td:
            rb_path = Path(td) / 'first_read.json'
            rb_payload = {
                'schema': schema_ids.ID['viewerResult'],
                'operation': 'selection-info',
                'fileKey': 'RealFileKey789',
                'pageId': '12:34',
                'geometry': {'coordinate_space': 'page-absolute-axis-aligned', 'nodes': [{'id': '12:99', 'status': 'observed', 'absoluteBoundingBox': {'x': 0, 'y': 0, 'width': 320, 'height': 64}}]},
            }
            rb_path.write_text(json.dumps(rb_payload), encoding='utf-8')
            op_id = 'a1b2c3d4' * 4
            online_env = {
                'schema': schema_ids.ID['liveAcceptanceReport'],
                'command': 'check-env',
                'ready': True,
                'workspace': td,
                'setup': {'already_configured': True, 'server_running': True},
                'sessions': [{'session_id': 'sess-live-1', 'native_status': 'current-self-reported'}],
                'blockers': [],
            }
            first_ok = {
                'state': 'ok',
                'workspace': td,
                'session_id': 'sess-live-1',
                'operation_id': op_id,
                'file_key': 'RealFileKey789',
                'page_id': '12:34',
                'node_id': '12:99',
                'absolute_bounding_box': {'x': 0, 'y': 0, 'width': 320, 'height': 64},
                'readback': str(rb_path),
            }
            op_detail = {'journal': {'phases': [{'phase': 'queued'}, {'phase': 'claimed'}, {'phase': 'native-started'}, {'phase': 'result-received'}]}}
            report_path = Path(td) / 'live_report.json'
            with mock.patch.object(figma_live_accept, 'check_env', return_value=online_env), \
                 mock.patch.object(figma_live_accept.figma_control, 'first_read', return_value=first_ok), \
                 mock.patch.object(figma_live_accept.figma_control, 'status', return_value=op_detail):
                code = figma_live_accept.main(['run', '--workspace', td, '--out', str(report_path)])
            self.assertEqual(code, 0)
            report = json.loads(report_path.read_text(encoding='utf-8'))
            self.assertEqual(report['overall_status'], 'partial-observed')
            self.assertEqual(report['evidence'][0]['readback_sha256'], hashlib.sha256(rb_path.read_bytes()).hexdigest())

            # Partial pass passes basic verify_evidence, fails --require-all
            self.assertTrue(figma_live_accept.verify_evidence(report)['passed'])
            self.assertFalse(figma_live_accept.verify_evidence(report, require_all=True)['passed'])

            # Forgery tests: corrupt hash, remove native-started, or mark mock=True -> rejected
            tampered = json.loads(json.dumps(report))
            tampered['evidence'][0]['readback_sha256'] = '0' * 64
            self.assertFalse(figma_live_accept.verify_evidence(tampered)['passed'])

            missing_phase = json.loads(json.dumps(report))
            missing_phase['evidence'][0]['journal_phases'] = ['queued', 'result-received']
            res_phase = figma_live_accept.verify_evidence(missing_phase)
            self.assertFalse(res_phase['passed'])
            self.assertTrue(any('native-started' in err for err in res_phase['errors']))

            synthetic_rb = json.loads(json.dumps(rb_payload))
            synthetic_rb['synthetic'] = True
            rb_path.write_text(json.dumps(synthetic_rb), encoding='utf-8')
            report['evidence'][0]['readback_sha256'] = hashlib.sha256(rb_path.read_bytes()).hexdigest()
            res_synth = figma_live_accept.verify_evidence(report)
            self.assertFalse(res_synth['passed'])
            self.assertTrue(any('synthetic/mock' in err for err in res_synth['errors']))

    def test_run_refuses_to_synthesize_missing_native_started_phase(self):
        with tempfile.TemporaryDirectory() as td:
            rb_path = Path(td) / 'first_read.json'
            rb_path.write_text(json.dumps({'fileKey': 'RealFileKey789', 'pageId': '12:34'}), encoding='utf-8')
            online_env = {
                'schema': schema_ids.ID['liveAcceptanceReport'],
                'command': 'check-env',
                'ready': True,
                'workspace': td,
                'setup': {'already_configured': True, 'server_running': True},
                'sessions': [{'session_id': 'sess-live-1', 'native_status': 'current-self-reported'}],
                'blockers': [],
            }
            first_ok = {
                'state': 'ok',
                'workspace': td,
                'session_id': 'sess-live-1',
                'operation_id': 'a1b2c3d4' * 4,
                'file_key': 'RealFileKey789',
                'page_id': '12:34',
                'node_id': '12:99',
                'absolute_bounding_box': {'x': 0, 'y': 0, 'width': 320, 'height': 64},
                'readback': str(rb_path),
            }
            incomplete_journal = {'journal': {'phases': [{'phase': 'queued'}, {'phase': 'result-received'}]}}
            out_path = Path(td) / 'incomplete.json'
            with mock.patch.object(figma_live_accept, 'check_env', return_value=online_env), \
                 mock.patch.object(figma_live_accept.figma_control, 'first_read', return_value=first_ok), \
                 mock.patch.object(figma_live_accept.figma_control, 'status', return_value=incomplete_journal):
                code = figma_live_accept.main(['run', '--workspace', td, '--out', str(out_path)])
            self.assertEqual(code, 1)
            report = json.loads(out_path.read_text(encoding='utf-8'))
            self.assertEqual(report['overall_status'], 'unverified')
            self.assertEqual(report['evidence'][0]['status'], 'failed')
            self.assertEqual(report['evidence'][0]['journal_phases'], ['queued', 'result-received'])
            self.assertFalse(figma_live_accept.verify_evidence(report)['passed'])

    def test_run_handles_missing_readback_file_and_with_fast_read_and_missing_scope_in_readback(self):
        with tempfile.TemporaryDirectory() as td:
            online_env = {
                'schema': schema_ids.ID['liveAcceptanceReport'],
                'command': 'check-env',
                'ready': True,
                'workspace': td,
                'setup': {'already_configured': True, 'server_running': True},
                'sessions': [{'session_id': 'sess-live-1', 'native_status': 'current-self-reported'}],
                'blockers': [],
            }
            missing_rb_first = {
                'state': 'ok',
                'workspace': td,
                'session_id': 'sess-live-1',
                'operation_id': 'b1b2c3d4' * 4,
                'file_key': 'RealFileKey789',
                'page_id': '12:34',
                'node_id': '12:99',
                'readback': str(Path(td) / 'does_not_exist.json'),
            }
            out_missing = Path(td) / 'missing_rb.json'
            with mock.patch.object(figma_live_accept, 'check_env', return_value=online_env), \
                 mock.patch.object(figma_live_accept.figma_control, 'first_read', return_value=missing_rb_first):
                code = figma_live_accept.main(['run', '--workspace', td, '--out', str(out_missing)])
            self.assertEqual(code, 1)
            missing_doc = json.loads(out_missing.read_text(encoding='utf-8'))
            self.assertEqual(missing_doc['overall_status'], 'unverified')
            self.assertEqual(missing_doc['evidence'][0]['status'], 'failed')

            rb_no_scope = Path(td) / 'rb_no_scope.json'
            rb_no_scope.write_text(json.dumps({'nodes': [{'id': '12:34', 'type': 'PAGE'}]}), encoding='utf-8')
            rb_good = Path(td) / 'rb_good.json'
            rb_good.write_text(json.dumps({'fileKey': 'RealFileKey789', 'pageId': '12:34', 'nodes': [{'id': '12:34', 'type': 'PAGE'}]}), encoding='utf-8')
            first_ok = {
                'state': 'ok',
                'workspace': td,
                'session_id': 'sess-live-1',
                'operation_id': 'c1c2c3d4' * 4,
                'file_key': 'RealFileKey789',
                'page_id': '12:34',
                'node_id': '12:99',
                'readback': str(rb_good),
            }
            op_detail = {'journal': {'phases': [{'phase': 'queued'}, {'phase': 'claimed'}, {'phase': 'native-started'}, {'phase': 'result-received'}]}}
            fast_read_reply = {
                'state': 'ok',
                'result': {
                    'schema': 'figma-flow-native-fast-read-v2',
                    'nodes': [
                        {'id': '12:34', 'type': 'PAGE'},
                        {'id': '12:99', 'parentId': '12:34', 'type': 'FRAME', 'x': 0, 'y': 0, 'width': 100, 'height': 40},
                    ],
                },
            }
            with mock.patch.object(figma_live_accept, 'check_env', return_value=online_env), \
                 mock.patch.object(figma_live_accept.figma_control, 'first_read', return_value=first_ok), \
                 mock.patch.object(figma_live_accept.figma_control, 'status', return_value=op_detail), \
                 mock.patch.object(figma_live_accept.figma_control, 'run_dynamic_plan', return_value=fast_read_reply) as dp_mock:
                res = figma_live_accept.run(td, with_fast_read=True)
            dp_mock.assert_called_once()
            self.assertEqual(res['overall_status'], 'partial-observed')
            self.assertEqual(res['fast_read']['status'], 'ok')
            self.assertEqual(res['fast_read']['node_count'], 2)

            bad_scope_report = json.loads(json.dumps(res))
            bad_scope_report['evidence'][0]['readback_path'] = str(rb_no_scope)
            bad_scope_report['evidence'][0]['readback_sha256'] = hashlib.sha256(rb_no_scope.read_bytes()).hexdigest()
            ver = figma_live_accept.verify_evidence(bad_scope_report)
            self.assertFalse(ver['passed'])
            self.assertTrue(any('missing fileKey' in err for err in ver['errors']))
            self.assertTrue(any('missing pageId' in err for err in ver['errors']))

    def test_run_scenario_and_plan_execute_real_edit_scenario(self):
        with tempfile.TemporaryDirectory() as td:
            rb_path = Path(td) / 'first_read.json'
            rb_path.write_text(json.dumps({'fileKey': 'RealFileKey789', 'pageId': '12:34'}), encoding='utf-8')
            edit_rb = Path(td) / 'edit_read.json'
            edit_rb.write_text(json.dumps({'fileKey': 'RealFileKey789', 'pageId': '12:34'}), encoding='utf-8')
            plan_path = Path(td) / 'edit_plan.json'
            plan_path.write_text(json.dumps({'schema': schema_ids.ID['nativeEditPlan']}), encoding='utf-8')
            online_env = {
                'schema': schema_ids.ID['liveAcceptanceReport'],
                'command': 'check-env',
                'ready': True,
                'workspace': td,
                'setup': {'already_configured': True, 'server_running': True},
                'sessions': [{'session_id': 'sess-live-1', 'native_status': 'current-self-reported'}],
                'blockers': [],
            }
            first_ok = {'state': 'ok', 'workspace': td, 'session_id': 'sess-live-1', 'operation_id': 'a1b2c3d4' * 4, 'file_key': 'RealFileKey789', 'page_id': '12:34', 'node_id': '12:99', 'readback': str(rb_path)}
            edit_op = {'id': 'e1f2a3b4' * 4, 'session_id': 'sess-live-1', 'readback': str(edit_rb)}
            op_detail = {'journal': {'phases': [{'phase': 'queued'}, {'phase': 'native-started'}, {'phase': 'reconciled'}]}}
            with mock.patch.object(figma_live_accept, 'check_env', return_value=online_env), \
                 mock.patch.object(figma_live_accept.figma_control, 'first_read', return_value=first_ok), \
                 mock.patch.object(figma_live_accept.figma_control.workspace, 'prepare', return_value={'revision': 'rev-1'}), \
                 mock.patch.object(figma_live_accept.figma_control, 'run_control_operation', return_value=edit_op), \
                 mock.patch.object(figma_live_accept.figma_control, 'status', return_value=op_detail):
                res = figma_live_accept.run(td, scenario='native-edit-roundtrip', plan=plan_path)
            self.assertEqual(res['overall_status'], 'observed')
            self.assertEqual(len(res['evidence']), 1)
            self.assertEqual(res['evidence'][0]['id'], 'native-edit-roundtrip')
            self.assertEqual(res['evidence'][0]['status'], 'observed')
            self.assertTrue(figma_live_accept.verify_evidence(res, require_all=True)['passed'])

    def test_run_and_verify_dynamic_plan_fast_read_with_real_disk_proof_and_starter_mode_distinction(self):
        with tempfile.TemporaryDirectory() as td:
            rb_first = Path(td) / 'first_read.json'
            rb_first.write_text(json.dumps({'fileKey': 'RealFileKey789', 'pageId': '12:34'}), encoding='utf-8')
            rb_edit = Path(td) / 'edit_read.json'
            rb_edit.write_text(json.dumps({'fileKey': 'RealFileKey789', 'pageId': '12:34'}), encoding='utf-8')
            rb_fast = Path(td) / 'dplan_fast_read.json'
            fast_payload = {
                'schema': 'figma-flow-native-fast-read-v2',
                'fileKey': 'RealFileKey789',
                'pageId': '12:34',
                'nodes': [{'id': '12:34', 'type': 'PAGE'}, {'id': '12:99', 'type': 'FRAME'}],
                'variables': [{'id': 'VariableID:1:1', 'name': 'space/md'}],
                'styles': [{'id': 'S:1', 'type': 'TEXT', 'name': 'Body'}],
                'collections': [{'id': 'VariableCollectionId:1:0', 'name': 'Tokens', 'modes': [{'modeId': '1:0', 'name': 'Default'}]}],
            }
            rb_fast.write_text(json.dumps(fast_payload), encoding='utf-8')
            plan_path = Path(td) / 'edit_plan.json'
            plan_path.write_text(json.dumps({'schema': schema_ids.ID['nativeEditPlan']}), encoding='utf-8')
            online_env = {
                'schema': schema_ids.ID['liveAcceptanceReport'],
                'command': 'check-env',
                'ready': True,
                'workspace': td,
                'setup': {'already_configured': True, 'server_running': True},
                'sessions': [{'session_id': 'sess-live-1', 'native_status': 'current-self-reported'}],
                'blockers': [],
            }
            first_ok = {'state': 'ok', 'workspace': td, 'session_id': 'sess-live-1', 'operation_id': 'a1b2c3d4' * 4, 'file_key': 'RealFileKey789', 'page_id': '12:34', 'node_id': '12:99', 'readback': str(rb_first)}
            edit_op = {'id': 'e1f2a3b4' * 4, 'session_id': 'sess-live-1', 'readback': str(rb_edit)}
            op_detail = {'journal': {'phases': [{'phase': 'queued'}, {'phase': 'claimed'}, {'phase': 'native-started'}, {'phase': 'result-received'}]}}
            dp_id = 'f1e2d3c4' * 4
            dp_reply = {
                'plan_id': dp_id,
                'claim_id': '1234abcd' * 4,
                'result_fingerprint': '9a' * 32,
                'file_key': 'RealFileKey789',
                'page_id': '12:34',
                'state': 'ok',
                'session_id': 'sess-live-1',
                'phases': ['queued', 'claimed', 'result-received'],
                'readback': str(rb_fast),
                'result': fast_payload,
                'error': None,
            }
            with mock.patch.object(figma_live_accept, 'check_env', return_value=online_env), \
                 mock.patch.object(figma_live_accept.figma_control, 'first_read', return_value=first_ok), \
                 mock.patch.object(figma_live_accept.figma_control.workspace, 'prepare', return_value={'revision': 'rev-1'}), \
                 mock.patch.object(figma_live_accept.figma_control, 'run_control_operation', return_value=edit_op), \
                 mock.patch.object(figma_live_accept.figma_control, 'status', return_value=op_detail), \
                 mock.patch.object(figma_live_accept.figma_control, 'run_dynamic_plan', return_value=dp_reply):
                res = figma_live_accept.run(td, with_fast_read=True, plan=plan_path)
            self.assertEqual(res['overall_status'], 'observed')
            sc2 = res['evidence'][2]
            self.assertEqual(sc2['id'], 'multi-mode-and-styles')
            self.assertEqual(sc2['status'], 'observed')
            self.assertEqual(sc2['proof_channel'], 'dynamic-plan')
            self.assertEqual(sc2['plan_id'], dp_id)
            self.assertEqual(sc2['journal_phases'], ['queued', 'claimed', 'result-received'])
            self.assertNotIn('native-started', sc2['journal_phases'])
            self.assertEqual(sc2['readback_sha256'], hashlib.sha256(rb_fast.read_bytes()).hexdigest())
            self.assertEqual(sc2['senior_readback']['collection_mode_counts'], [1])
            self.assertFalse(sc2['senior_readback']['multi_mode_observed'])
            self.assertTrue(figma_live_accept.verify_evidence(res, require_all=True)['passed'])

            # Forgery / channel abuse checks must fail closed.
            bad_claim = json.loads(json.dumps(res))
            bad_claim['evidence'][2]['claim_id'] = 'bad'
            self.assertFalse(figma_live_accept.verify_evidence(bad_claim, require_all=True)['passed'])

            bad_channel = json.loads(json.dumps(res))
            bad_channel['evidence'][0]['proof_channel'] = 'dynamic-plan'
            bad_channel['evidence'][0]['journal_phases'] = ['queued', 'claimed', 'result-received']
            self.assertFalse(figma_live_accept.verify_evidence(bad_channel, require_all=True)['passed'])

    def test_figma_control_dynamic_plan_result_persists_owner_only_readback_and_phases(self):
        import figma_control
        import figma_workspace
        import local_endpoint
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / 'ws'
            assigned = Path(td) / 'assigned.json'
            assigned.write_text('{"id":"12345"}', encoding='utf-8')
            figma_workspace.init(ws, assigned)
            figma_control.enable(ws, local_endpoint.DEFAULT_PORTS['control'])
            settings = figma_control.config(ws)
            runtime = figma_workspace.current(ws)['runtime']
            env_obj = figma_control._lazy_module('dynamic_plan').issue_plan(
                ws, kind='fast-read', file_key='RealFileKey789', page_id='12:34',
                payload={}, target_kernel_sha256=runtime['implementation'], token=settings['token'],
            )
            queued = figma_control.submit_dynamic_plan(ws, {'action': 'submit', 'envelope': env_obj, 'wait': False})
            self.assertEqual(queued['state'], 'pending')
            self.assertEqual(queued['phases'], ['queued'])
            self.assertIsNone(queued['readback'])
            claimed = figma_control._claim_dynamic_plan_unlocked(
                ws, session_id='sess-live-1', file_key='RealFileKey789', page_id='12:34',
                runtime=runtime, legacy=False, file_uncertainties={},
            )
            self.assertIsNotNone(claimed)
            rb_obj = {'schema': 'figma-flow-native-fast-read-v2', 'pageId': '12:34', 'nodes': [{'id': '12:34', 'type': 'PAGE'}], 'variables': [], 'styles': [{'id': 'S:1'}]}
            ack = figma_control._dynamic_plan_result(ws, {
                'dynamic_plan_id': env_obj['plan_id'],
                'claim_id': claimed['claim_id'],
                'session_id': 'sess-live-1',
                'file_key': 'RealFileKey789',
                'page_id': '12:34',
                'status': 'ok',
                'readback_json': json.dumps(rb_obj),
            })
            self.assertTrue(ack['accepted'])
            summary = figma_control.submit_dynamic_plan(ws, {'action': 'status', 'plan_id': env_obj['plan_id']})
            self.assertEqual(summary['state'], 'ok')
            self.assertEqual(summary['claim_id'], claimed['claim_id'])
            self.assertEqual(summary['phases'], ['queued', 'claimed', 'result-received'])
            self.assertTrue(summary['result_fingerprint'])
            rb_path = Path(summary['readback'])
            self.assertTrue(rb_path.is_file())
            disk_doc = json.loads(rb_path.read_text(encoding='utf-8'))
            self.assertEqual(disk_doc['fileKey'], 'RealFileKey789')
            self.assertEqual(disk_doc['pageId'], '12:34')

    def test_verify_evidence_rejects_forged_multi_mode_and_summarize_and_seal_round(self):
        import figma_control
        import figma_workspace
        import local_endpoint
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ws = root / 'ws'
            assigned = root / 'assigned.json'
            assigned.write_text('{"id":"12345"}', encoding='utf-8')
            figma_workspace.init(ws, assigned, alias='qa-r9')
            figma_control.enable(ws, local_endpoint.DEFAULT_PORTS['control'])
            rb = root / 'rb.json'
            rb.write_text(json.dumps({
                'fileKey': 'RealFileKey999',
                'pageId': '12:34',
                'nodes': [{'id': '12:34', 'type': 'PAGE'}],
                'variables': [{'id': 'V:1'}],
                'styles': [],
                'collections': [{'id': 'C:1', 'modes': [{'modeId': 'm1', 'name': 'Default'}]}],
            }), encoding='utf-8')
            sha = hashlib.sha256(rb.read_bytes()).hexdigest()
            report = {
                'schema': figma_live_accept.REPORT_SCHEMA,
                'overall_status': 'observed',
                'evidence': [{
                    'id': 'multi-mode-and-styles',
                    'title': 'Multi-mode',
                    'status': 'observed',
                    'session_id': 'sess-live-1',
                    'proof_channel': 'dynamic-plan',
                    'plan_id': 'a' * 32,
                    'operation_id': 'a' * 32,
                    'claim_id': 'b' * 32,
                    'result_fingerprint': 'c' * 64,
                    'file_key': 'RealFileKey999',
                    'page_id': '12:34',
                    'journal_phases': ['queued', 'claimed', 'result-received'],
                    'readback_path': str(rb),
                    'readback_sha256': sha,
                    'senior_readback': {'collection_mode_counts': [1], 'multi_mode_observed': True},
                }],
            }
            ver = figma_live_accept.verify_evidence(report)
            self.assertFalse(ver['passed'])
            self.assertTrue(any('multi_mode_observed' in e for e in ver['errors']))
            report['evidence'][0]['senior_readback']['multi_mode_observed'] = False
            self.assertTrue(figma_live_accept.verify_evidence(report)['passed'])
            self.assertFalse(figma_live_accept.verify_evidence(report, require_multi_mode=True)['passed'])

            report_path = root / 'report.json'
            report_path.write_text(json.dumps(report), encoding='utf-8')
            summary_path = root / 'summary.json'
            summary = figma_live_accept.summarize_report(report_path, exit_code=0, out=summary_path)
            self.assertNotIn('RealFileKey999', summary_path.read_text(encoding='utf-8'))
            self.assertEqual(summary['report_sha256'], hashlib.sha256(report_path.read_bytes()).hexdigest())
            self.assertEqual(summary['evidence'][0]['file_key_sha256'], hashlib.sha256(b'RealFileKey999').hexdigest())

            req = root / 'req.txt'
            req.write_text('round request', encoding='utf-8')
            receipt_path = root / 'round-receipt.json'
            receipt = figma_live_accept.seal_round(
                workspace_path=ws,
                round_id='round-9',
                report_path=report_path,
                out=receipt_path,
                request_file=req,
                ui_control_released=True,
                schedule_state='paused',
            )
            self.assertEqual(receipt['schema'], figma_live_accept.ROUND_RECEIPT_SCHEMA)
            self.assertEqual(receipt['code_provenance']['alias'], 'qa-r9')
            self.assertEqual(receipt['report']['sha256'], hashlib.sha256(report_path.read_bytes()).hexdigest())
            self.assertTrue(receipt['completion_gates']['report_verified'])
            self.assertTrue(receipt['completion_gates']['ui_control_released'])
            self.assertEqual(receipt['completion_gates']['schedule_state'], 'paused')

    def test_setup_status_reports_manifest_path_alias_and_port_conflict_and_disconnect(self):
        import figma_control
        import figma_workspace
        import local_endpoint
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ws = root / 'ws'
            assigned = root / 'assigned.json'
            assigned.write_text('{"id":"12345"}', encoding='utf-8')
            figma_workspace.init(ws, assigned, alias='qa-port')
            figma_control.enable(ws, local_endpoint.DEFAULT_PORTS['control'], refresh=True)
            with patch.object(local_endpoint, 'probe_port_listener', return_value=('foreign-or-unauthorized', None)):
                st = figma_control.setup_status(ws)
            self.assertEqual(st['alias'], 'qa-port')
            self.assertEqual(st['manifest_name'], 'Figma Flow (qa-port)')
            self.assertEqual(st['manifest_path'], str((ws / 'manifest.json').resolve()))
            self.assertEqual(st['port_listener'], 'foreign-or-unauthorized')
            self.assertEqual(st['next_action'], 'resolve-port-conflict')

            # Explicit disconnect immediately clears live session.
            rt = figma_workspace.current(ws)['runtime']
            figma_control._record_native_session(str(ws.resolve()), 'sess-close', 'FileKey123', '1:2', rt, 10**12)
            disc = figma_control.disconnect(ws, {'session_id': 'sess-close', 'file_key': 'FileKey123'})
            self.assertTrue(disc['disconnected'])
            self.assertTrue(disc['removed'])
            self.assertIsNone(figma_control._native_client(str(ws.resolve()), session_id='sess-close'))

    def test_plan_run_auto_binds_or_disambiguates_multiple_sessions(self):
        import figma_control
        import figma_workspace
        import local_endpoint
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ws = root / 'ws'
            assigned = root / 'assigned.json'
            assigned.write_text('{"id":"12345"}', encoding='utf-8')
            figma_workspace.init(ws, assigned)
            figma_control.enable(ws, local_endpoint.DEFAULT_PORTS['control'], refresh=True)
            two = {'state': 'ok', 'sessions': [
                {'session_id': 's1', 'file_key': 'FILEA', 'page_id': '1:1', 'native_status': 'current-self-reported'},
                {'session_id': 's2', 'file_key': 'FILEB', 'page_id': '2:2', 'native_status': 'current-self-reported'},
            ]}
            import io
            out = io.StringIO()
            with patch.object(figma_control, 'relay_request', return_value=two), patch('sys.stdout', out):
                code = figma_control.main(['plan-run', '--workspace', str(ws), '--kind', 'selection-inspect'])
            self.assertEqual(code, 2)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload['next_action'], 'choose-target-page')
            self.assertEqual(payload['execution_mode'], 'v2-dynamic-plan')
            self.assertFalse(payload['reopen_required'])
            self.assertEqual(len(payload['sessions']), 2)


if __name__ == '__main__':
    unittest.main()
