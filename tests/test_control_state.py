"""Relay mailbox and command queue bookkeeping: bounds, expiry, and refusal of damaged private state."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_control as control
import figma_workspace as workspace

PRO = {'plan': 'professional', 'seat': 'full'}
SCOPE = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1'}


def reply(body, status=200):
    return mock.Mock(status=status, body=body if isinstance(body, bytes) else json.dumps(body).encode(), content_length=None)


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class ControlStateCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'workspace'
        assigned = self.root.parent / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(self.root, assigned)
        control.enable(self.root, 49198)
        self.directory = control.state_dir(self.root)
        self.key = str(self.root)
        for target, name in ((control.plugin_startup, 'require_current'), (control, '_record_operation_terminal')):
            patcher = mock.patch.object(target, name, return_value={'status': 'ready'})
            patcher.start()
            self.addCleanup(patcher.stop)
        for state in (control.RELAY_STATES, control.NATIVE_CLIENTS, control.NATIVE_SESSIONS):
            patcher = mock.patch.dict(state, {}, clear=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def put(self, name, value):
        workspace.atomic(self.directory / name, workspace.encode(value))

    def request(self, oid, **values):
        now = time.time()
        row = {'schema': control.SCHEMA, 'id': oid, 'state': 'pending', 'operation': 'read', 'file_key': 'fixturefile', 'page_id': '12:1',
               'created_at': now, 'deadline': now + 60, **values}
        self.put(f'requests/{oid}.json', row)
        return row


class RelayMailboxTests(ControlStateCase):
    def context(self, **values):
        return {**SCOPE, 'user_id': 'local-account', 'selection': [], **values}

    def poll(self, **values):
        payload = {'context': self.context(**values.pop('context', {})), **values}
        return control.relay_poll(self.root, payload)

    def online(self, **values):
        reply = self.poll(context=values)
        runtime = workspace.current(self.root)['runtime']
        control._record_native_session(self.key, SCOPE['session_id'], 'fixturefile', '12:1', runtime, time.time())
        return reply

    def command(self, action, **values):
        return control.relay_command(self.root, {'action': action, **values})

    def save_profile(self, **values):
        observed = self.command('context')
        return self.command('profile-set', profile=PRO, expected_context=observed['context_fingerprint'], **values)

    def test_malformed_poll_messages_are_refused_without_a_session(self):
        good = {'declared': PRO, 'needsSetup': False, 'storage': 'local'}
        for payload, message in (
                ([], 'Invalid relay poll'), ({'extra': 1}, 'Invalid relay poll'), ({'context': []}, 'Invalid relay context'),
                ({'context': self.context(user_id='a b')}, 'account identifier'), ({'context': self.context(selection='1:2')}, 'bounded selection'),
                ({'context': self.context(selection_total=-1)}, 'selection coverage'), ({'context': self.context(selection_total=3, selection_truncated=False)}, 'selection coverage'),
                ({'context': self.context(selection=[{'id': '1:2'}])}, 'selection metadata'),
                ({'context': self.context(locale='<b>')}, 'panel language'), ({'context': self.context(locale=['ko'])}, 'panel language'),
                ({'context': self.context(file_name='x' * 201)}, 'file or page name'), ({'context': self.context(page_name=None)}, 'file or page name'),
                ({'context': self.context(selection=[{'id': '', 'name': 'Card', 'type': 'FRAME'}])}, 'selection metadata'),
                ({'context': self.context(profile={**good, 'storage': 'cloud'})}, 'Invalid profile projection'),
                ({'context': self.context(profile={**good, 'capabilities': {'designRead': True}})}, 'Invalid profile capabilities'),
                ({'profile_result': {'status': 'ok'}}, 'Invalid profile result'), ({'profile_result': {'status': 'ok', 'request_id': 'short'}}, 'Invalid profile request ID')):
            with self.subTest(message=message, payload=payload), self.assertRaisesRegex(ValueError, message):
                control.relay_poll(self.root, payload)
        self.assertEqual(self.command('sessions'), {'state': 'offline', 'count': 0, 'sessions': []})

    def test_malformed_commands_are_refused(self):
        for payload, message in (([], 'Invalid relay command'), ({'action': 'reboot'}, 'Invalid relay command'),
                                 ({'action': 'context', 'file_key': 'a/b'}, 'Exact Figma file key'), ({'action': 'context', 'session_id': '!'}, 'plugin session')):
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, message):
                control.relay_command(self.root, payload)
        self.online()
        with self.assertRaisesRegex(ValueError, 'Invalid profile declaration'):
            self.command('profile-set', profile={'plan': 'gold', 'seat': 'full'}, expected_context='x')

    def test_a_filter_without_a_match_lists_what_is_open(self):
        self.assertEqual(self.command('context'), {'state': 'offline', 'context': None})
        self.online()
        self.assertEqual(self.command('context', file_key='otherfile'), {'state': 'offline', 'context': None, 'available_sessions': [SCOPE]})
        self.assertEqual(self.command('context', session_id=SCOPE['session_id'])['context']['page_id'], '12:1')

    def test_profile_save_is_delivered_once_and_finished_by_the_matching_answer(self):
        self.online()
        queued = self.save_profile()
        self.assertEqual((queued['state'], queued['requested_profile']), ('pending', PRO))
        self.assertEqual(self.save_profile()['request_id'], queued['request_id'])
        other = self.command('profile-set', profile={'plan': 'starter', 'seat': 'view'}, expected_context=self.command('context')['context_fingerprint'])
        self.assertEqual(other['state'], 'busy')
        self.assertEqual(self.poll()['profile_request']['profile'], PRO)
        control.relay_mark_dispatched(self.root, queued['request_id'])
        control.relay_mark_dispatched(self.root, 'f' * 32)
        saved = {'declared': PRO, 'needsSetup': False, 'storage': 'local'}
        self.poll(profile_result={'request_id': queued['request_id'], 'status': 'ok', 'profile': saved})
        self.assertEqual(self.command('profile-status', request_id=queued['request_id'])['state'], 'ok')
        self.online(profile=saved)
        self.assertEqual(self.save_profile(), {'state': 'ok', 'profile': saved, **SCOPE})

    def test_an_answer_that_does_not_prove_the_save_stays_uncertain_or_failed(self):
        for result, expected in (({'status': 'ok', 'profile': {'declared': {'plan': 'starter', 'seat': 'view'}, 'needsSetup': False, 'storage': 'local'}}, ('uncertain', None)),
                                 ({'status': 'ok', 'profile': {'declared': 'broken'}}, ('uncertain', None)),
                                 ({'status': 'error', 'error_code': 'profile-save-failed'}, ('error', 'profile-save-failed'))):
            with self.subTest(result=result):
                self.online()
                queued = self.save_profile()
                self.poll(profile_result={'request_id': queued['request_id'], **result})
                row = self.command('profile-status', request_id=queued['request_id'])
                self.assertEqual((row['state'], row['error_code']), expected)

    def test_an_unanswered_save_expires_or_turns_uncertain_once_delivered(self):
        for dispatched, expected in ((False, 'expired'), (True, 'uncertain')):
            with self.subTest(dispatched=dispatched):
                self.online()
                queued = self.save_profile()
                if dispatched:
                    control.relay_mark_dispatched(self.root, queued['request_id'])
                state = control.RELAY_STATES[self.key]
                state['requests'][queued['request_id']]['deadline'] = 0
                self.assertEqual(self.command('profile-status', request_id=queued['request_id'])['state'], expected)
                self.assertEqual((state['active'], state['active_by_session']), (None, {}))
                late = {'request_id': queued['request_id'], 'status': 'error', 'error_code': 'profile-storage-unavailable'}
                self.poll(profile_result=late)
                self.assertEqual(self.command('profile-status', request_id=queued['request_id'])['state'], expected)

    def test_a_save_without_a_known_account_stays_unconfirmed(self):
        self.online(user_id=None)
        self.assertEqual(self.save_profile()['state'], 'unconfirmed')

    def test_mailboxes_sessions_and_finished_requests_are_bounded(self):
        now = time.time()
        for i in range(128):
            control.RELAY_STATES[f'/workspace/{i}'] = {'touched_at': i}
        state = control._relay_state(self.root)
        self.assertEqual((len(control.RELAY_STATES), '/workspace/0' in control.RELAY_STATES), (128, False))
        state['sessions'].update({f's{i}': {'seen_at': now - 30 + i / 10} for i in range(control.MAX_TRACKED_SESSIONS + 3)})
        state['requests'].update({f'r{i}': {'state': 'pending' if i == 0 else 'ok', 'created_at': i, 'completed_at': now} for i in range(70)})
        state['requests']['old'] = {'state': 'ok', 'completed_at': now - control.RELAY_REQUEST_TTL - 1}
        state.update(active='r1', active_by_session={'s5': 'r2', 's0': 'r3'})
        control._relay_state(self.root)
        self.assertEqual((len(state['sessions']), 's2' in state['sessions'], 's3' in state['sessions']), (control.MAX_TRACKED_SESSIONS, False, True))
        self.assertEqual(state['active_by_session'], {'s5': 'r2'})
        self.assertEqual(len(state['requests']), 64)
        self.assertLessEqual({'r0', 'r1', 'r2'}, set(state['requests']))
        self.assertFalse({'old', 'r3', 'r4'} & set(state['requests']))

    def test_native_session_tables_are_bounded_and_prefer_the_live_session(self):
        now = time.time()
        for i in range(256):
            control.NATIVE_SESSIONS[(f'/w/{i}', 's')] = {'seen_at': i, 'file_key': 'f'}
            control.NATIVE_CLIENTS[f'/w/{i}'] = {'seen_at': i}
        control._record_native_session(self.key, 'one', 'filea', '1:1', {}, now)
        self.assertEqual((len(control.NATIVE_SESSIONS), len(control.NATIVE_CLIENTS)), (256, 256))
        self.assertNotIn(('/w/0', 's'), control.NATIVE_SESSIONS)
        self.assertNotIn('/w/0', control.NATIVE_CLIENTS)
        control._record_native_session(self.key, 'two', 'fileb', '1:1', {}, now + 1)
        self.assertEqual(control._native_client(self.key, file_key='filea')['session_id'], 'one')
        self.assertEqual(control._native_client(self.key, session_id='one')['session_id'], 'one')
        self.assertIsNone(control._native_client(self.key, session_id='one', file_key='fileb'))
        control.NATIVE_CLIENTS[self.key]['seen_at'] = now - control.RELAY_TTL - 5
        self.assertEqual(control._native_client(self.key)['session_id'], 'two')
        control.NATIVE_CLIENTS[self.key] = {'seen_at': now}
        self.assertEqual(control._native_client(self.key, session_id='one'), {'seen_at': now})

    def test_disconnect_forgets_the_panel_and_wakes_its_waiting_poll(self):
        for payload in ([], {}, {'session_id': 'plugin-session-1', 'extra': 1}, {'session_id': 'plugin-session-1', 'file_key': 'a/b'}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                control.disconnect(self.root, payload)
        self.online()
        event, other = threading.Event(), threading.Event()
        with (mock.patch.dict(control.POLL_HOLDS, {'mine': event, 'other': other}, clear=True),
              mock.patch.dict(control.POLL_HOLD_SESSIONS, {'mine': SCOPE['session_id'], 'other': 'someone-else', 'gone': SCOPE['session_id']}, clear=True)):
            self.assertTrue(control.disconnect(self.root, {'session_id': SCOPE['session_id']})['removed'])
        self.assertEqual((event.is_set(), other.is_set()), (True, False))
        self.assertEqual(self.command('sessions')['state'], 'offline')
        self.assertFalse(control.disconnect(self.root, {'session_id': SCOPE['session_id'], 'file_key': 'fixturefile'})['removed'])

    def test_client_calls_explain_an_unusable_server(self):
        calls = (lambda: control.relay_request(self.root, 'context', session_id=SCOPE['session_id']), lambda: control.change_request(self.root, 'fixturefile', '12:1'))
        for call, noun in zip(calls, ('Relay request|Malformed relay', 'Change query|Malformed change')):
            for answer, message in ((OSError('down'), 'Control server unavailable'), (reply({}, 500), noun), (reply([]), noun)):
                with self.subTest(message=message), mock.patch.object(control.local_endpoint, 'request', side_effect=[answer]) as request:
                    with self.assertRaisesRegex(control.ReadinessError, message):
                        call()
        with mock.patch.object(control.local_endpoint, 'request', return_value=reply({'state': 'ok'})) as request:
            self.assertEqual(calls[0](), {'state': 'ok'})
            self.assertEqual(json.loads(request.call_args.args[4]), {'action': 'context', 'session_id': SCOPE['session_id']})


class CommandQueueTests(ControlStateCase):
    def test_readiness_names_a_slow_or_broken_connection(self):
        for error, message in ((ConnectionRefusedError(), 'not running'), (TimeoutError(), 'timed out'), (OSError('reset'), 'connection failed')):
            with self.subTest(message), mock.patch.object(control.local_endpoint, 'request', side_effect=error):
                with self.assertRaisesRegex(control.ReadinessError, message):
                    control.require_scope_ready(self.root, 'fixturefile', '12:1')

    def test_damaged_private_files_are_refused_and_never_rewritten(self):
        oid = 'a' * 32
        files = [f'{i:032x}' for i in range(control.MAX_ACTIVE_FILES)]
        full = {f'file{i}': name for i, name in enumerate(files)}
        cases = {
            'Invalid operation pointer': [{'version': 3}, [], {'id': 'short'}, {'by_file': []}, {'by_file': {**full, 'more': oid}}, {'by_file': {'a/b': oid}}, {'by_file': {'fixturefile': 'x'}}],
            'Invalid legacy recovery marker': [{'id': files[0], 'by_file': full, 'legacy_recovery': 'maybe'}],
        }
        for message, pointers in cases.items():
            for pointer in pointers:
                with self.subTest(pointer=str(pointer)[:60]):
                    self.put('active.json', pointer)
                    before = (self.directory / 'active.json').read_bytes()
                    with self.assertRaisesRegex(ValueError, message):
                        control.active(self.directory)
                    self.assertEqual((self.directory / 'active.json').read_bytes(), before)
        self.put('active.json', {'id': oid, 'by_file': {'fixturefile': 'b' * 32}})
        self.request(oid)
        with self.assertRaisesRegex(ValueError, 'Invalid operation pointer'):
            control.active(self.directory)
        self.put('uncertainty.json', {'schema': control.SCHEMA, 'operations': []})
        with self.assertRaisesRegex(ValueError, 'uncertainty marker'):
            control.uncertainties(self.directory)
        self.put('../control.json', {'schema': control.SCHEMA, 'port': 49198, 'token': 'short'})
        with self.assertRaisesRegex(ValueError, 'Invalid private control configuration'):
            control.config(self.root)
        with self.assertRaisesRegex(ValueError, 'exceeds capacity'):
            control._write_active_map(self.directory, {**full, 'more': oid}, oid)

    def test_enqueue_refuses_malformed_options_without_leaving_a_request(self):
        values = dict(key='mutation', file_key='fixturefile', page_id='12:1', revision='a' * 64, timeout=30)
        for options, message in ((dict(operation='read', timeout=True), 'Timeout must be between'), (dict(operation='apply', selected_ids=['a']), 'exact 64-character plan hash'),
                                 (dict(operation='apply', plan_sha256='b' * 64), 'needs at least one --selected-id.*leave out both'),
                                 (dict(operation='apply', plan_sha256='b' * 64, selected_ids=['a', 'a']), 'unique bounded selected IDs'),
                                 (dict(operation='read', fresh=True), 'Fresh import'), (dict(operation='read', viewer_options={}), 'only for viewer operations')):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                control.enqueue(self.root, **{**values, **options})
        self.assertEqual(list((self.directory / 'requests').glob('*.json')), [])

    def test_a_slot_must_match_its_request(self):
        oid = 'a' * 32
        self.put('active.json', {'version': 2, 'id': oid, 'by_file': {'fixturefile': oid}})
        for changes, message in ((dict(id='b' * 32), 'Invalid operation record'), (dict(file_key='otherfile'), 'does not match the request'),
                                 (dict(state=None), 'Invalid active operation state'), (dict(state='paused'), 'Invalid active operation state'), (dict(deadline='soon'), 'Invalid active operation state')):
            with self.subTest(changes=changes):
                row = self.request(oid)
                self.put(f'requests/{oid}.json', {**row, **changes})
                with self.assertRaisesRegex(ValueError, message):
                    control.active_for_file(self.directory, 'fixturefile')
                self.assertEqual(control._peek_active_operations(self.root), [])
        self.request(oid)
        self.assertEqual(control.active(self.directory, file_key='fixturefile')['id'], oid)
        self.assertIsNone(control.active(self.directory, file_key='otherfile'))

    def test_health_views_survive_damaged_files(self):
        self.assertEqual(control._peek_active_and_uncertain(self.root), (None, 0))
        self.put('uncertainty.json', {'operations': {'a': {}}})
        self.assertEqual(control._peek_active_and_uncertain(self.root), (None, 1))
        for name in ('uncertainty.json', 'active.json'):
            (self.directory / name).write_text('{')
            (self.directory / name).chmod(0o600)
        self.assertEqual(control._peek_active_and_uncertain(self.root), (None, 0))
        control.NATIVE_CLIENTS[self.key] = {'seen_at': time.time(), 'session_id': 's'}
        with mock.patch.object(control, 'native_state', side_effect=OSError('gone')):
            state = control._live_metrics_state(self.root)
        self.assertEqual((state['plugin_online'], state['runtime_status'], state['active_operation_state']), (True, 'unverified', 'idle'))

    def test_operations_displaced_by_an_older_full_queue_stay_visible(self):
        by_file = {}
        for i in range(control.MAX_ACTIVE_FILES):
            oid = f'{i:032x}'
            by_file[f'file{i}'] = oid
            self.request(oid, file_key=f'file{i}', state='complete')
        live, done, late = 'a' * 32, 'b' * 32, 'c' * 32
        self.request(live, file_key='displaced')
        self.request(done, file_key='finished', state='complete')
        self.request(late, file_key='late', deadline=1)
        for mode in ('held', 'draining'):
            self.put('active.json', {'id': '0' * 32, 'by_file': by_file, 'legacy_recovery': mode})
            self.put('legacy-backlog.json', [live, done, late, 'not-an-id', 'd' * 32])
            self.assertEqual([row['id'] for row in control._peek_active_operations(self.root)], [live])
        claim = control._claim_for_payload(self.directory, {'file_key': 'displaced', 'id': live})
        self.assertEqual(claim['id'], live)
        with self.assertRaisesRegex(ValueError, 'Invalid operation ID'):
            control._claim_for_payload(self.directory, {'file_key': 'displaced', 'id': '../x'})
        self.put('legacy-backlog.json', {})
        self.assertEqual(control._peek_active_operations(self.root), [])

    def test_enable_reports_whether_the_registered_plugin_already_knows_the_server(self):
        settings = control.config(self.root)
        folder = self.root.parent / 'plugin'
        folder.mkdir()
        origin = control.local_endpoint.origin(settings['port'])
        snippet = 'const WORKSPACE_CONTROL_CONFIG = ' + json.dumps({'url': origin, 'token': settings['token']}) + ';'
        (folder / 'code.js').write_text(snippet)
        network = {'networkAccess': {'devAllowedDomains': [origin]}}
        (self.root.parent / 'outside.js').write_text(snippet)
        for manifest, expected in (({**network, 'main': 'code.js'}, True), ({'main': 'code.js'}, False), ({**network}, False), ({**network, 'main': '../outside.js'}, False),
                                   ({**network, 'main': 'missing.js'}, False), ({**network, 'networkAccess': []}, False)):
            with self.subTest(manifest=manifest):
                (folder / 'manifest.json').write_text(json.dumps(manifest))
                self.assertIs(control.control_embedded_in_manifest(folder, settings), expected)
        (folder / 'manifest.json').write_text('{')
        self.assertFalse(control.control_embedded_in_manifest(folder, settings))

    def test_history_and_conflict_details_refuse_malformed_evidence(self):
        with self.assertRaisesRegex(ValueError, 'Invalid operation journal'):
            control.journal_history([])
        with self.assertRaisesRegex(ValueError, 'Invalid operation lifecycle'):
            control.record_phase({'id': 'a' * 32}, 'dreaming')
        plan = 'c' * 64
        conflict = {'node_id': '1:2', 'field': 'x', 'observed': 3, 'reason': 'changed'}
        operation = {'node_id': '1:2', 'field': 'x', 'before': 1, 'after': 2}

        def readback(conflicts, operations=(None, operation)):
            return {'rollback_conflicts': conflicts, 'native_edit': {'plan_sha256': plan, 'operations': list(operations)}}
        self.assertEqual(control.conflict_detail(readback([conflict]))['conflicts'],
                         [{'target': '1:2', 'field': 'x', 'before': 1, 'after': 2, 'observed': 3, 'rollback': 'changed', 'plan_sha256': plan}])
        for value in ([], {}, readback([]), readback([1]), readback([{'field': 'x'}]), readback([{**conflict, 'node_id': '9:9'}]),
                      readback([{key: value for key, value in conflict.items() if key != 'observed'}]), readback([{**conflict, 'reason': ''}])):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'Invalid conflict detail'):
                control.conflict_detail(value)


if __name__ == '__main__':
    unittest.main()
