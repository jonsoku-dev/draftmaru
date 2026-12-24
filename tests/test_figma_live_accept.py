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
            self.assertEqual(st['manifest_name'], 'Draftmaru (qa-port)')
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
