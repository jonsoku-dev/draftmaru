"""Explicit native-started delivery with claim and runtime checks.

Synthetic plugin responses are not live Figma evidence.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import figma_control as control
import figma_workspace as workspace


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class NativeStartedTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.root = self.directory / 'workspace'
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from metrics_hub_cleanup import register_metrics_hub_cleanup
        register_metrics_hub_cleanup(self, self.root)
        assigned = self.directory / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(self.root, assigned)
        self.prepared = workspace.prepare(self.root, 'discovery', 'Read values', 'discover', ['--file-key', 'fixturefile', '--page-id', '12:1'])
        control.enable(self.root, 49198)
        self.runtime = workspace.current(self.root)['runtime']

    def enqueue(self):
        return control.enqueue(self.root, 'discovery', 'read', 'fixturefile', '12:1', self.prepared['revision'], 120)

    def claim(self):
        return control.poll(self.root, {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1', 'runtime': self.runtime})['operation']

    def started_payload(self, claim, **changes):
        payload = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
        payload['runtime'] = self.runtime
        payload.update(changes)
        return payload

    def test_the_deadline_moves_while_the_panel_repeats_the_start_and_not_after(self):
        self.enqueue()
        claim = self.claim()
        started = control.status(self.root)['claimed_at']
        payload = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
        for after in range(0, 1000, 100):
            with patch.object(control.time, 'time', return_value=started + after):
                control.note_native_started(self.root, self.started_payload(claim))
                self.assertEqual(control.status(self.root)['state'], 'claimed')
        with patch.object(control.time, 'time', return_value=started + 1000):
            self.assertEqual(control.result(self.root, {**payload, 'status': 'ok', 'readback_json': '{}'})['state'], 'ok')

        self.enqueue()
        claim = self.claim()
        started = control.status(self.root)['claimed_at']
        control.note_native_started(self.root, self.started_payload(claim))
        with patch.object(control.time, 'time', return_value=started + 130):
            self.assertEqual(control.status(self.root)['state'], 'uncertain')
            with self.assertRaises(ValueError):
                control.note_native_started(self.root, self.started_payload(claim))

    def test_a_late_answer_settles_a_write_that_nobody_read_back(self):
        # A read stands in for the write, because only the list of open writes decides.
        for writes, answer in ((True, 'ok'), (True, 'error'), (False, None)):
            with self.subTest(writes=writes, answer=answer), patch.object(control, 'READ_ONLY_OPERATIONS', set() if writes else {'read'}):
                request = self.enqueue()
                claim = self.claim()
                payload = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
                payload |= {'status': answer or 'ok', 'readback_json': '{}', **({'error': 'Refused'} if answer == 'error' else {})}
                with patch.object(control.time, 'time', return_value=request['deadline'] + 1):
                    waiting = control.status(self.root)
                    self.assertEqual(waiting['state'], 'uncertain')
                    self.assertIn('screen is locked', waiting['error'])
                    self.assertEqual(len(waiting['uncertain_operations']), int(writes))
                    with self.assertRaises(ValueError):
                        control.result(self.root, {**payload, 'claim_id': '0' * 32})
                    if not writes:
                        with self.assertRaises(ValueError):
                            control.result(self.root, payload)
                        continue
                    for _ in range(2):
                        self.assertEqual(control.result(self.root, payload)['state'], answer)
                    settled = control.status(self.root)
                self.assertEqual((settled['state'], settled.get('error'), settled['uncertain_operations']), (answer, payload.get('error'), []))

    def test_a_restart_in_the_same_figma_tab_ends_the_wait_at_once(self):
        poll = {'file_key': 'fixturefile', 'page_id': '12:1', 'runtime': self.runtime}
        for newcomer, state in (('b-tab8', 'claimed'), ('b', 'claimed'), ('a-tab7', 'claimed'), ('b-tab7', 'uncertain')):
            with self.subTest(newcomer):
                self.enqueue()
                claim = control.poll(self.root, {'session_id': 'a-tab7', **poll})['operation']
                control.note_native_started(self.root, self.started_payload(claim))
                control.poll(self.root, {'session_id': newcomer, **poll})
                seen = control.status(self.root)
                self.assertEqual(seen['state'], state)
                if state == 'claimed':
                    done = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
                    control.result(self.root, {**done, 'status': 'ok', 'readback_json': '{}'})
        self.assertIn('started the plugin again', seen['error'])

    def test_native_started_requires_explicit_authenticated_runtime(self):
        report = getattr(control, 'note_native_started', None)
        self.assertIsNotNone(report, 'native-started must be an explicit authenticated runtime event')
        plugin = (ROOT / 'figma-bridge' / 'workspace_control.js').read_text(encoding='utf-8')
        server = (ROOT / 'tools' / 'figma_control.py').read_text(encoding='utf-8')
        execute = plugin.index('async function controlExecute(task, cmd, beforeDispatch)')
        dispatch_check = plugin.index("if (Date.now() >= cmd.deadline * 1000 || figma.fileKey !== cmd.file_key || figma.currentPage.id !== outputPage", execute)
        admit = plugin.index('if (!dispatched && beforeDispatch)', dispatch_check)
        before_dispatch = plugin.index('await beforeDispatch()', admit)
        admitted_scope_check = plugin.index('Scope or deadline changed while admitting native dispatch.', before_dispatch)
        handler = plugin.index('await active.handler(message)', admitted_scope_check)
        self.assertLess(dispatch_check, admit)
        self.assertLess(admit, before_dispatch)
        self.assertLess(before_dispatch, admitted_scope_check)
        self.assertLess(admitted_scope_check, handler)
        self.assertIn("controlRequest('native-started'", plugin)
        self.assertIn("'/control/native-started'", server)

        request = self.enqueue()
        claim = self.claim()
        current = control.status(self.root)
        self.assertEqual([event['phase'] for event in current['phase_events']], ['queued', 'claimed'])
        self.assertEqual(current['state'], 'claimed')
        self.assertNotIn('native-started', json.dumps(current))

        bad_runtime = dict(self.runtime)
        bad_runtime['generation'] = '0' * 32 if self.runtime['generation'] != '0' * 32 else '1' * 32
        with self.assertRaises(ValueError):
            report(self.root, self.started_payload(claim, runtime=bad_runtime))
        with self.assertRaises(ValueError):
            report(self.root, self.started_payload(claim, operation_id='client-forged'))
        with self.assertRaises(ValueError):
            report(self.root, self.started_payload(claim, claim_id='0' * 32))
        self.assertEqual([event['phase'] for event in control.status(self.root)['phase_events']], ['queued', 'claimed'])
        self.assertEqual(control.status(self.root)['state'], 'claimed')

        accepted = report(self.root, self.started_payload(claim))
        self.assertEqual(accepted['state'], 'claimed')
        self.assertEqual(accepted['phase'], 'native-started')
        self.assertNotEqual(accepted['state'], 'ok')
        recorded = control.status(self.root)
        self.assertEqual([event['phase'] for event in recorded['phase_events']], ['queued', 'claimed', 'native-started'])
        self.assertEqual(recorded['operation_id'], request['operation_id'])
        self.assertTrue(all(event['source'] == 'server' for event in recorded['phase_events']))
        report(self.root, self.started_payload(claim))
        self.assertEqual([event['phase'] for event in control.status(self.root)['phase_events']], ['queued', 'claimed', 'native-started'])

        payload = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
        payload.update(status='ok', readback_json='{"scope":"synthetic-test-only"}')
        done = control.result(self.root, payload)
        self.assertEqual(done['state'], 'ok')
        self.assertEqual([event['phase'] for event in control.status(self.root)['phase_events']], ['queued', 'claimed', 'native-started', 'result-received'])

        legacy = self.enqueue()
        bare = control.status(self.root)
        for key in ('lifecycle_version', 'operation_id', 'phase_events', 'recovery_of'):
            bare.pop(key, None)
        bare.pop('uncertain_operations', None)
        control.save(self.root / '.control', bare)
        legacy_claim = self.claim()
        with self.assertRaises(ValueError):
            report(self.root, self.started_payload(legacy_claim))
        stored = workspace.read(self.root / '.control' / 'requests' / (legacy['id'] + '.json'), private=True, limit=32768)
        self.assertNotIn('phase_events', stored)
        self.assertNotIn('native-started', json.dumps(stored))
