"""How the acceptance runner reports a missing Figma session and refuses weak evidence. Only the Figma side is simulated."""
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
sys.path.insert(0, str(ROOT / 'tools'))
import figma_live_accept as accept
import schema_ids

FILE, PAGE = 'RealFileKey789', '12:34'
FIRST, EDIT, STYLES = (row['id'] for row in accept.SCENARIOS)
PHASES = ['queued', 'claimed', 'native-started', 'result-received']
LIVE = {'session_id': 'live-1', 'native_status': 'current-self-reported', 'activity_state': 'active'}
SETUP = {'already_configured': True, 'server_running': True, 'alias': 'qa', 'control_port': 9001, 'expected_generation': 'g1', 'guidance': 'Open the plugin.', 'next_command': 'serve'}


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.setup = {**SETUP, 'workspace': str(self.root)}

    def save(self, name, value):
        path = self.root / name
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return path

    def figma(self, **replies):
        """Put the replies of the control server in place; a value that is an error is raised."""
        for name, reply in {'setup_status': self.setup, 'relay_request': {'sessions': [LIVE]}, 'status': {'journal': {'phases': [{'phase': phase} for phase in PHASES]}}, **replies}.items():
            many = isinstance(reply, list)
            patcher = mock.patch.object(accept.figma_control, name, side_effect=reply if many or isinstance(reply, Exception) else None, return_value=reply)
            patcher.start()
            self.addCleanup(patcher.stop)

    def first(self, **changes):
        page = self.save('first.json', {'fileKey': FILE, 'pageId': PAGE, 'nodes': [{'id': PAGE, 'type': 'PAGE'}]})
        return {'state': 'ok', 'session_id': 'live-1', 'operation_id': 'a1' * 16, 'file_key': FILE, 'page_id': PAGE, 'node_id': '12:99', 'readback': str(page), **changes}

    def fast_read(self, readback=None, **changes):
        page = {'fileKey': FILE, 'pageId': PAGE, 'nodes': [{'id': PAGE, 'type': 'PAGE'}], 'variables': [{'id': 'V:1'}], 'styles': [], 'collections': [{'modes': [{}, {}]}]}
        path = self.save('fast.json', page if readback is None else readback)
        return {'state': 'ok', 'plan_id': 'b2' * 16, 'claim_id': 'c3' * 16, 'result_fingerprint': 'd4' * 32, 'phases': ['queued', 'claimed', 'result-received'], 'readback': str(path), 'result': page, **changes}

    def cli(self, *args):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = accept.main([str(arg) for arg in args])
        return code, json.loads(output.getvalue() or errors.getvalue())

    def test_the_environment_check_names_each_blocker(self):
        for changes, sessions, options, blockers in (
                ({}, [LIVE], {}, []), ({}, [{**LIVE, 'native_status': 'stale', 'activity_state': 'lingering'}], {}, ['no-live-figma-session']),
                ({}, [LIVE], {'expect_disconnected': True}, ['session-still-connected']), ({}, [], {'expect_disconnected': True}, []),
                ({}, [LIVE], {'expect_alias': 'x', 'expect_port': 1, 'expect_generation': 'g2'}, ["alias-mismatch: expected 'x', got 'qa'", 'port-mismatch: expected 1, got 9001', "generation-mismatch: expected 'g2', got 'g1'"]),
                ({'already_configured': False, 'workspace': None, 'registered_workspaces': ['a', 'b']}, [], {}, ['multiple-workspaces-registered: pass --workspace PATH'])):
            with self.subTest(blockers):
                self.figma(setup_status={**self.setup, **changes}, relay_request={'sessions': sessions})
                result = accept.check_env('x', **options)
                self.assertEqual((result['ready'], result['blockers']), (not blockers, blockers))
                self.assertEqual(result['lingering_session_count'], sum(row.get('activity_state') == 'lingering' for row in sessions))
        self.figma(relay_request=OSError('refused'))
        self.assertEqual(accept.check_env('x')['blockers'], ['control-sessions-error: refused', 'no-live-figma-session'])

    def test_the_environment_check_waits_until_the_window_is_closed(self):
        self.figma(relay_request=[{'sessions': [LIVE]}, {'sessions': []}])
        with mock.patch('time.sleep') as sleep:
            code, result = self.cli('check-env', '--expect-disconnected', '--wait-disconnected', '5')
        self.assertEqual((code, result['ready'], sleep.call_count), (0, True, 1))

    def test_a_blocked_or_unverified_first_read_is_not_reported_as_observed(self):
        self.figma(relay_request={'sessions': []})
        code, report = self.cli('run', '--workspace', self.root, '--scenario', EDIT, '--out', self.root / 'blocked.json')
        self.assertEqual((code, report['overall_status'], report['scenario'], report['next_command']), (1, 'blocked', EDIT, 'serve'))
        self.assertEqual(report, json.loads((self.root / 'blocked.json').read_text()))
        for state, status in (('unverified', 'failed'), ('no-selection', 'blocked')):
            self.figma(first_read={'state': state, 'guidance': 'Select one layer.', 'next_action': 'select-a-layer'})
            report = accept.run(self.root, scenario=FIRST, out=self.root / 'first-report.json')
            self.assertEqual((report['overall_status'], report['blockers'], report['evidence'][0]['status'], report['evidence'][0]['notes']), (status, ['select-a-layer'], status, 'Select one layer.'))
            self.assertEqual(json.loads((self.root / 'first-report.json').read_text()), report)
            self.assertFalse(accept.verify_evidence(report)['passed'])
        self.figma(first_read=self.first(readback='missing.json'))
        report = accept.run(self.root, scenario=STYLES)
        self.assertEqual((report['overall_status'], report['scenario'], report['evidence'][0]['status']), ('unverified', STYLES, 'not-run'))

    def test_a_plan_that_cannot_be_prepared_fails_only_its_own_row(self):
        self.figma(first_read=self.first())
        report = accept.run(self.root, plan=self.root / 'missing-plan.json')
        self.assertEqual([row['status'] for row in report['evidence']], ['observed', 'failed', 'pending'])
        self.assertIn('Native edit execution failed', report['evidence'][1]['notes'])

    def test_a_fast_read_without_usable_proof_fails_the_style_scenario(self):
        for name, reply, note in (
                ('error state', {'state': 'error', 'error': 'page closed'}, 'Fast-read did not succeed: page closed'), ('no connection', OSError('refused'), 'Fast-read execution failed: refused'),
                ('no file', self.fast_read(readback='x') | {'readback': str(self.root / 'none.json')}, 'without a readable readback file'), ('damaged file', self.fast_read(readback='{'), 'missing observed Variables or Styles'),
                ('not claimed', self.fast_read(phases=['queued']), 'missing claimed or completion')):
            with self.subTest(name):
                if name == 'damaged file':
                    self.save('fast.json', '{')
                self.figma(first_read=self.first(), run_dynamic_plan=reply)
                report = accept.run(self.root, scenario=STYLES)
                self.assertEqual((report['overall_status'], report['evidence'][0]['status']), ('unverified', 'failed'))
                self.assertIn(note, report['evidence'][0]['notes'])
        self.figma(first_read=self.first(), run_dynamic_plan=self.fast_read())
        report = accept.run(self.root, scenario=STYLES)
        self.assertEqual((report['overall_status'], report['evidence'][0]['senior_readback']['multi_mode_observed']), ('observed', True))
        self.assertTrue(accept.verify_evidence(report, require_all=True, require_multi_mode=True)['passed'])

    def observed(self, **changes):
        first = self.first()
        path = Path(first['readback'])
        row = {'id': FIRST, 'title': 'First read', 'status': 'observed', 'session_id': 'live-1', 'operation_id': 'a1' * 16, 'file_key': FILE, 'page_id': PAGE,
               'journal_phases': PHASES, 'readback_path': str(path), 'readback_sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'notes': 'Read.', **changes}
        return {'schema': accept.REPORT_SCHEMA, 'overall_status': 'observed', 'scenario': FIRST, 'evidence': [row]}

    def test_each_weak_proof_is_refused_with_its_reason(self):
        self.assertTrue(accept.verify_evidence(self.observed(), require_all=True)['passed'])
        damaged = self.save('damaged.json', '{')
        for reason, changes in (
                ('mock/synthetic flag forbidden on observed evidence', {'mock': True}), ('placeholder token forbidden in notes', {'notes': 'todo'}), ('missing session_id', {'session_id': ' '}),
                ('invalid 32-hex operation_id', {'operation_id': 'x'}), ('invalid or placeholder file_key', {'file_key': 'your_file_key'}), ('invalid or placeholder page_id', {'page_id': '0:0'}),
                ('unsupported proof_channel', {'proof_channel': 'email'}), ('invalid journal_phases', {'journal_phases': ['done']}), ('missing completion journal phase', {'journal_phases': ['native-started']}),
                ('uncertain journal phase', {'journal_phases': [*PHASES, 'uncertain']}), ('64-hex readback_sha256 required', {'readback_sha256': 'abc'}), ('does not exist on disk', {'readback_path': str(self.root / 'none.json')}),
                ('unreadable readback JSON', {'readback_path': str(damaged), 'readback_sha256': hashlib.sha256(b'{').hexdigest()}), ('readback pageId mismatch', {'page_id': '1:2'}), ('readback fileKey mismatch', {'file_key': 'OtherFile1'}),
                ('refactor_verification failed', {'refactor_verification': {'passed': False}}), ('unsupported status', {'status': 'great'}), ('mock/synthetic flag forbidden', {'status': 'pending', 'mock': True}),
                ('invalid-or-duplicate-scenario-ids', {'id': 'other'})):
            with self.subTest(reason):
                result = accept.verify_evidence(self.observed(**changes))
                self.assertFalse(result['passed'])
                self.assertTrue(any(reason in error for error in result['errors']), result['errors'])
        dynamic = accept.verify_evidence(self.observed(id=STYLES, proof_channel='dynamic-plan', journal_phases=['queued', 'result-received']))['errors']
        for part in ('matching 32-hex plan_id', '32-hex claim_id', '64-hex result_fingerprint', 'missing claimed phase', 'non-empty nodes with observed variables or styles'):
            self.assertTrue(any(part in error for error in dynamic), dynamic)
        for report, error in (({}, 'invalid-report-schema'), ({'schema': accept.REPORT_SCHEMA, 'evidence': []}, 'missing-evidence-rows'), ({'schema': accept.REPORT_SCHEMA, 'evidence': ['x']}, 'row-0: invalid evidence item')):
            self.assertIn(error, accept.verify_evidence(report)['errors'])

    def test_the_commands_write_a_template_a_verdict_a_summary_and_a_sealed_round(self):
        out = self.root / 'template.json'
        code, template = self.cli('template', '--out', out, '--scenario', STYLES, '--file-key', FILE)
        self.assertEqual((code, [row['id'] for row in template['evidence']], json.loads(out.read_text())), (0, [STYLES], template))
        for args, error in ((['--scenario', 'other'], "Unknown scenario 'other'"), (['--page-id', '0:0'], 'page_id'), (['--file-key', 'example'], 'file_key')):
            code, refused = self.cli('template', '--out', out, *args)
            self.assertEqual((code, refused['passed']), (1, False))
            self.assertIn(error, refused['error'])
        report = self.save('report.json', self.observed())
        self.assertEqual(self.cli('verify-evidence', '--report', report)[0], 0)
        self.assertEqual(self.cli('verify-evidence', '--report', self.save('empty.json', template))[0], 1)
        code, summary = self.cli('summarize', '--report', report)
        self.assertEqual((code, summary['exit_code'], summary['schema']), (0, 0, schema_ids.ID['liveAcceptanceSummary']))
        self.assertNotIn(FILE, json.dumps(summary))
        self.assertIn('redaction check', self.cli('summarize', '--report', self.save('leak.json', {**self.observed(), 'overall_status': 'Users/somebody/private'.join(('/', '/x'))}))[1]['error'])

        subprocess.run(['git', 'init', '-q', self.root / 'code'], check=True)
        subprocess.run(['git', '-C', self.root / 'code', '-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-q', '--allow-empty', '-m', 'x'], check=True)
        commit = subprocess.run(['git', '-C', self.root / 'code', 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
        self.figma(setup_status={**self.setup, 'workspace_initialized': True, 'connected_sessions': [{**LIVE, 'native_generation': 'g1'}]}, status=ValueError('locked'))
        code, receipt = self.cli('seal-round', '--workspace', self.root, '--round-id', 'r1', '--report', report, '--out', self.root / 'round.json', '--candidate-checkout', self.root / 'code',
                                 '--public-summary-out', self.root / 'public.json', '--ui-control-released', 'false', '--failed-command', 'npm test')
        self.assertEqual((code, receipt['code_provenance']['candidate_commit'], receipt['round']['failed_commands'], receipt['runtime_state']['loaded_generations'], receipt['completion_gates']['ui_control_released']),
                         (0, commit, ['npm test'], ['g1'], False))
        self.assertFalse(receipt['completion_gates']['active_operations_drained'], 'an unreadable status is no proof that nothing runs')
        self.assertNotIn(FILE, (self.root / 'public.json').read_text())


if __name__ == '__main__':
    unittest.main()
