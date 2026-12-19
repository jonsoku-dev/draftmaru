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


if __name__ == '__main__':
    unittest.main()
