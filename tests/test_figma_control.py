"""Relay protocol tests. Synthetic plugin responses are not live Figma evidence."""
import contextlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

_HERE = Path(__file__).resolve().parent
for _directory in (_HERE.parent / 'tools', _HERE):
    if str(_directory) not in sys.path:
        sys.path.insert(0, str(_directory))
import figma_control as control
import figma_workspace as workspace


REQUIRE_CURRENT = control.plugin_startup.require_current


def _close_metrics_hub(workspace_root):
    with control.METRICS_HUBS_LOCK:
        hub = control.METRICS_HUBS.pop(str(Path(workspace_root).resolve()), None)
    if hub is not None:
        hub.close()


def run_fixture_cli(*args):
    # Child processes need their own release authority fixture.
    script = """from unittest.mock import patch
import figma_control as control
with patch.object(control.plugin_startup, 'require_current', return_value={'status': 'ready'}):
    raise SystemExit(control.main())
"""
    return subprocess.run([sys.executable, '-B', '-c', script, *args], cwd=Path(control.__file__).parent,
                          text=True, capture_output=True, timeout=30)


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class ControlTests(unittest.TestCase):
    def setUp(self):
        authority = patch.object(control.plugin_startup, 'require_current', return_value={'status': 'ready'})
        self.release_check = authority.start()
        self.addCleanup(authority.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.root = self.directory / 'workspace'
        self.addCleanup(_close_metrics_hub, self.root)
        assigned = self.directory / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(self.root, assigned)
        self.prepared = workspace.prepare(self.root, 'discovery', 'Read values', 'discover', ['--file-key', 'fixturefile', '--page-id', '12:1'])
        control.enable(self.root, 49198)

    def enqueue(self, **changes):
        values = dict(root=self.root, key='discovery', operation='read', file_key='fixturefile', page_id='12:1', revision=self.prepared['revision'], timeout=120)
        values.update(changes)
        return control.enqueue(**values)

    def start_server(self, handler=control.Handler):
        settings = control.config(self.root)
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        server.workspace, server.token = self.root, settings['token']
        settings['port'] = server.server_port
        workspace.atomic(self.root / 'control.json', workspace.encode(settings))
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def post_control(self, server, path, payload):
        settings = control.config(self.root)
        connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
        connection.request('POST', path, workspace.encode(payload),
                           {'Host': f'localhost:{server.server_port}',
                            'Authorization': 'Bearer ' + settings['token'],
                            'Content-Type': 'application/json'})
        response = connection.getresponse()
        code, value = response.status, json.loads(response.read())
        connection.close()
        return code, value

    def run_args(self, *extra):
        return ['run', '--workspace', str(self.root), '--key', 'discovery', '--operation', 'read',
                '--file-key', 'fixturefile', '--page-id', '12:1', '--expected-revision', self.prepared['revision'], *extra]

    def snapshot(self):
        return {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob('*') if path.is_file()}

    def claim(self, **changes):
        payload = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'runtime': workspace.current(self.root)['runtime']}
        payload.update(changes)
        return control.poll(self.root, payload)['operation']

    def result(self, claim, **changes):
        payload = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
        payload.update(status='ok', readback_json='{"scope":"synthetic-test-only"}\n')
        payload.update(changes)
        return control.result(self.root, payload)

    def mutation(self, **changes):
        if not hasattr(self, 'mutating'):
            from test_graph_sync import fixture
            graph, native = fixture()
            native.update(fileKey='fixturefile', pageId='12:1')
            for node in native['nodes']:
                if node.get('parentId') == 'page':
                    node['parentId'] = '12:1'
            source, baseline = self.directory / 'graph.json', self.directory / 'native.json'
            source.write_text(json.dumps(graph))
            baseline.write_text(json.dumps(native))
            self.mutating = workspace.prepare(self.root, 'mutation', 'Apply graph', 'sync', ['--graph', str(source), '--native-readback', str(baseline)])
        return self.enqueue(key='mutation', operation='apply', revision=self.mutating['revision'], **changes)

    def uncertain_mutation(self):
        request = self.mutation(timeout=30)
        self.claim()
        with patch.object(control.time, 'time', return_value=request['deadline'] + 1):
            self.assertEqual(control.status(self.root)['state'], 'uncertain')
        return request

    def discovery_readback(self, **changes):
        value = {'schema': 'draftmaru-graph-native-discovery-v1', 'fileKey': 'fixturefile', 'pageId': '12:1',
                 'allowed_page_ids': ['12:1'], 'nodes': [], 'variables': [], 'collections': [], 'observed_at': 'synthetic-test-only'}
        value.update(changes)
        return json.dumps(value)

    def test_cli_reads_fresh_native_context_and_round_trips_profile_declaration(self):
        self.start_server()
        context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': 'local-account-id', 'selection': [{'id': '13:4', 'name': 'Button', 'type': 'COMPONENT'}],
                   'profile': {'declared': {'plan': 'unknown', 'seat': 'unknown'}, 'needsSetup': True, 'storage': 'local'}}
        payload = {'session_id': context['session_id'], 'file_key': context['file_key'], 'page_id': context['page_id'],
                   'runtime': workspace.current(self.root)['runtime'], 'relay': {'context': context}}
        poll = control.poll(self.root, payload)
        self.assertEqual(poll['relay']['context']['selection'], context['selection'])
        observed = control.relay_request(self.root, 'context')
        self.assertEqual(observed['context']['page_id'], '12:1')
        self.assertEqual(control.relay_request(self.root, 'profile-get')['profile']['declared']['plan'], 'unknown')

        changed = {**context, 'page_id': '12:2'}
        changed_payload = {**payload, 'page_id': '12:2', 'relay': {'context': changed}}
        control.poll(self.root, changed_payload)
        stale = control.relay_request(self.root, 'profile-set', profile={'plan': 'professional', 'seat': 'full'},
                                      expected_context=observed['context_fingerprint'])
        self.assertEqual(stale['state'], 'scope-changed')
        payload, context = changed_payload, changed
        observed = control.relay_request(self.root, 'context')

        result = {}
        def set_profile():
            args = ['profile', '--workspace', str(self.root), 'set', '--plan', 'professional', '--seat', 'full',
                    '--expected-context', observed['context_fingerprint'], '--timeout', '3']
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result['code'] = control.main(args)
            result['value'] = json.loads(output.getvalue())
        worker = threading.Thread(target=set_profile)
        worker.start()
        deadline = time.time() + 2
        command = None
        while time.time() < deadline and command is None:
            command = control.poll(self.root, payload)['relay']['profile_request']
            if command is None:
                time.sleep(.02)
        self.assertIsNotNone(command)
        self.assertEqual(command['profile'], {'plan': 'professional', 'seat': 'full'})
        saved = {'declared': command['profile'], 'needsSetup': False, 'storage': 'local'}
        response = {**payload, 'relay': {'context': {**context, 'profile': saved}, 'profile_result': {
            'request_id': command['request_id'], 'status': 'ok', 'profile': saved}}}
        self.assertIsNone(control.poll(self.root, response)['relay']['profile_request'])
        self.assertIsNone(control.poll(self.root, response)['relay']['profile_request'])  # lost HTTP response replay
        conflicting = json.loads(json.dumps(response))
        conflicting['relay']['profile_result']['status'] = 'error'
        self.assertIsNone(control.poll(self.root, conflicting)['relay']['profile_request'])
        self.assertEqual(control.relay_request(self.root, 'profile-status', request_id=command['request_id'])['state'], 'ok')
        worker.join(timeout=4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result['code'], 0)
        self.assertEqual(result['value']['state'], 'ok')
        self.assertEqual(control.relay_request(self.root, 'profile-get')['profile']['declared'], command['profile'])

    def test_change_feed_accepts_verified_batch_and_replays_idempotently_after_restart(self):
        runtime = workspace.current(self.root)['runtime']
        context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': None, 'selection': []}
        scope = {'file_key': 'fixturefile', 'page_id': '12:1', 'generation': runtime['generation'],
                 'session_id': context['session_id']}
        batch = {'scope': scope, 'cursor': {'epoch': 'b' * 32, 'seq': 1},
                 'events': [{'seq': 1, 'node_id': '13:2', 'type': 'PROPERTY_CHANGE',
                             'properties': ['fills'], 'origin': 'unknown'}], 'gap': None}
        batch['status'] = 'available'
        poll = {'session_id': context['session_id'], 'file_key': 'fixturefile', 'page_id': '12:1',
                'runtime': runtime, 'relay': {'context': context}, 'change_batch': batch}
        receipt = control.poll(self.root, poll)['changes']
        self.assertEqual(receipt['accepted_cursor'], batch['cursor'])
        again = control.poll(self.root, poll)['changes']
        self.assertEqual(again['accepted_cursor'], batch['cursor'])
        snapshot = control.change_query(self.root, 'fixturefile', '12:1')
        self.assertEqual(snapshot['events'], [])
        self.assertEqual(snapshot['cursor']['seq'], 1)
        resume = control.change_query(self.root, 'fixturefile', '12:1', cursor={'epoch': snapshot['cursor']['epoch'], 'seq': 0})
        self.assertEqual(len(resume['events']), 1)
        self.assertEqual(resume['events'][0]['node_id'], '13:2')
        self.assertEqual(control.change_query(self.root, 'fixturefile', '12:1', cursor=snapshot['cursor'])['events'], [])

    def test_live_metrics_count_only_journaled_changes_and_each_gap(self):
        from metrics.sources import LiveChangesSourceAdapter
        from metrics import feedback, journal

        runtime = workspace.current(self.root)['runtime']
        context = {'file_key': 'fixturefile', 'page_id': '12:1', 'session_id': 'session-one',
                   'user_id': None, 'selection': []}
        observed = []

        def record(root, source, payload):
            if source == 'live_changes':
                samples, _ = LiveChangesSourceAdapter().normalize(payload)
                observed.extend(sample.labels.get('reason') or sample.labels['change_type'] for sample in samples)

        def poll(epoch, seq, event_seqs=(), gap=None, unavailable=False):
            scope = {k: context[k] for k in ('file_key', 'page_id', 'session_id')}
            batch = {'scope': {**scope, 'generation': runtime['generation']},
                     'cursor': {'epoch': epoch * 32, 'seq': seq}, 'gap': gap,
                     'events': [{'seq': n, 'type': 'CREATE', 'node_id': '12:2', 'properties': [],
                                 'origin': 'unknown'} for n in event_seqs],
                     'status': 'unavailable' if unavailable else 'available'}
            if unavailable:
                batch['reason'] = 'page-listener-unavailable'
            return control.poll(self.root, {**scope, 'runtime': runtime, 'relay': {'context': context},
                                            'change_batch': batch})['changes']

        with patch.object(control, '_record_metrics_source', side_effect=record):
            poll('a', 1, [1])
            poll('a', 2, [1, 2])
            poll('a', 2, [1, 2])
            with control.CHANGE_CLIENTS_LOCK:
                control.CHANGE_CLIENTS.pop((str(self.root.resolve()), 'fixturefile', '12:1'))
            poll('b', 3, [3], {'from': 1, 'to': 2})
            poll('b', 3, [3], {'from': 1, 'to': 2})
            poll('b', 3, unavailable=True)
            poll('b', 3, unavailable=True)
            context['session_id'] = 'session-two'
            poll('c', 1, gap={'from': 1, 'to': 1})
        expected_gaps = ['connection_restarted', 'cursor_epoch_changed', 'native_overflow',
                         'listener_unavailable', 'session_rollover', 'native_overflow']
        self.assertCountEqual(observed, ['CREATE'] * 3 + expected_gaps)
        stream, = control.change_journal._read(control.state_dir(self.root) / 'changes.json')['streams'].values()
        self.assertCountEqual([r['gap']['reason'] for r in stream['events'] if r['kind'] == 'gap'], expected_gaps)
        for reason in expected_gaps + ['unavailable']:
            self.assertIn(reason, feedback.GAP_REASONS)
            self.assertIn(reason, journal._LABELS['draftmaru_live_change_gaps_total']['reason'])

    def test_following_two_open_pages_preserves_both_live_scopes(self):
        runtime = workspace.current(self.root)['runtime']
        for index, file_key in enumerate(('fixturefile', 'secondfile')):
            context = {'file_key': file_key, 'page_id': '12:1', 'session_id': 'view-' + str(index),
                       'user_id': None, 'selection': []}
            scope = {k: context[k] for k in ('file_key','page_id','session_id')}
            batch = {'scope': {**scope, 'generation': runtime['generation']}, 'status':'available',
                     'cursor': {'epoch':str(index)*32,'seq':0}, 'gap':None,'events':[]}
            control.poll(self.root,{**scope,'runtime':runtime,'relay':{'context':context},'change_batch':batch})
        for index, file_key in enumerate(('fixturefile', 'secondfile')):
            snapshot = control.change_query(self.root,file_key,'12:1')
            self.assertFalse(snapshot['offline'])
            self.assertEqual(snapshot['scope']['session_id'],'view-' + str(index))

    def test_a_plugin_from_another_build_hears_its_status_and_its_changes_are_not_recorded(self):
        runtime = {**workspace.current(self.root)['runtime'], 'implementation': 'f' * 64}
        scope = {'file_key': 'fixturefile', 'page_id': '12:1', 'session_id': 'view-1'}
        batch = {'scope': {**scope, 'generation': runtime['generation']}, 'status': 'available',
                 'cursor': {'epoch': 'a' * 32, 'seq': 0}, 'gap': None, 'events': []}
        poll = {**scope, 'relay': {'context': {**scope, 'user_id': None, 'selection': []}}, 'change_batch': batch}
        reply = control.poll(self.root, {**poll, 'runtime': runtime})
        self.assertEqual(reply['native_status'], 'unverified')
        self.assertIsNone(reply.get('changes'))
        self.assertTrue(control.change_query(self.root, 'fixturefile', '12:1')['offline'])
        with self.assertRaisesRegex(ValueError, 'canonical runtime'):
            control.poll(self.root, poll)

    def _track_hold_wait(self, target_hold_id):
        entered = threading.Event()
        real_hold_event = control._poll_hold_event

        def tracked(hold_id):
            event = real_hold_event(hold_id)
            if hold_id == target_hold_id and not getattr(event, '_tracked_wait', False):
                real_wait = event.wait

                def tracked_wait(timeout=None):
                    entered.set()
                    return real_wait(timeout)

                event.wait = tracked_wait
                event._tracked_wait = True
            return event

        return entered, patch.object(control, '_poll_hold_event', side_effect=tracked)

    def test_blocked_change_query_wakes_when_authenticated_poll_records_event(self):
        server = self.start_server()
        runtime = workspace.current(self.root)['runtime']
        session = 'plugin-session-1'
        context = {'session_id': session, 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': None, 'selection': []}
        base = {'scope': {'file_key': 'fixturefile', 'page_id': '12:1',
                          'generation': runtime['generation'], 'session_id': session},
                'cursor': {'epoch': 'a' * 32, 'seq': 0}, 'events': [], 'gap': None, 'status': 'available'}
        poll = {'session_id': session, 'file_key': 'fixturefile', 'page_id': '12:1', 'runtime': runtime,
                'relay': {'context': context}, 'change_batch': base}
        control.poll(self.root, poll)
        initial = control.change_query(self.root, 'fixturefile', '12:1')
        result = []
        waiting = threading.Event()
        real_wait = control.change_journal._condition.wait

        def tracked_wait(timeout=None):
            waiting.set()
            return real_wait(timeout)

        with patch.object(control.change_journal._condition, 'wait', side_effect=tracked_wait):
            waiter = threading.Thread(target=lambda: result.append(control.change_request(
                self.root, 'fixturefile', '12:1', cursor=initial['cursor'], timeout=5)))
            waiter.start()
            self.assertTrue(waiting.wait(2.0), 'change query waiter did not enter wait')
            next_batch = {**base, 'cursor': {'epoch': 'a' * 32, 'seq': 1},
                          'events': [{'seq': 1, 'node_id': '13:3', 'type': 'PROPERTY_CHANGE',
                                      'properties': ['opacity'], 'origin': 'unknown'}]}
            code, _ = self.post_control(server, '/control/poll', {**poll, 'change_batch': next_batch})
            self.assertEqual(code, 200)
            waiter.join(2)
        self.assertFalse(waiter.is_alive())
        self.assertEqual(result[0]['events'][0]['node_id'], '13:3')

    def held_poll(self, hold_id, **extra):
        return {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                'runtime': workspace.current(self.root)['runtime'], 'hold_id': hold_id, **extra}

    def test_held_poll_claims_task_queued_during_hold_without_holding_workspace_lock(self):
        replies = []
        entered, hold_patch = self._track_hold_wait('a' * 32)
        with patch.object(control, 'POLL_HOLD_SECONDS', 3.0), hold_patch:
            holder = threading.Thread(target=lambda: replies.append(control.poll(self.root, self.held_poll('a' * 32))))
            holder.start()
            self.assertTrue(entered.wait(2.0), 'held poll did not enter wait loop')
            started = time.monotonic()
            queued = self.enqueue(operation='selection-info', viewer_options={'include_text': False})
            holder.join(control.POLL_HOLD_SECONDS + 1)
            self.assertFalse(holder.is_alive())
            self.assertEqual(replies[0]['operation']['id'], queued['id'])
            self.assertIs(replies[0]['poll_hold'], True)
            self.assertLess(time.monotonic() - started, control.POLL_HOLD_SECONDS / 2)
            claimed = control.status(self.root, queued['id'])
            self.assertLess(claimed['claimed_at'] - claimed['created_at'], control.POLL_HOLD_SECONDS / 2)
        self.assertIsNone(self.claim())
        self.assertEqual(control.POLL_HOLDS, {})

    def test_task_queued_right_after_the_idle_pass_is_claimed_with_that_pass_relay_and_ack(self):
        runtime = workspace.current(self.root)['runtime']
        context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': None, 'selection': []}
        batch = {'scope': {'file_key': 'fixturefile', 'page_id': '12:1', 'generation': runtime['generation'],
                           'session_id': 'plugin-session-1'},
                 'cursor': {'epoch': 'd' * 32, 'seq': 0}, 'gap': None, 'status': 'available', 'events': []}
        original, queued = control._poll_once, []
        def idle_pass_then_enqueue(root, payload):
            value = original(root, payload)
            if not queued:  # lands after the idle pass releases the lock and before the hold starts
                queued.append(self.enqueue(operation='selection-info', viewer_options={'include_text': False}))
            return value
        with patch.object(control, 'POLL_HOLD_SECONDS', 3.0), patch.object(control, '_poll_once', side_effect=idle_pass_then_enqueue):
            started = time.monotonic()
            reply = control.poll(self.root, self.held_poll('d' * 32, relay={'context': context}, change_batch=batch))
            self.assertLess(time.monotonic() - started, control.POLL_HOLD_SECONDS / 2)
        self.assertEqual(reply['operation']['id'], queued[0]['id'])
        self.assertEqual(reply['changes']['accepted_cursor'], batch['cursor'])
        self.assertEqual(reply['relay']['context']['session_id'], 'plugin-session-1')

    def test_wake_releases_held_poll_and_a_poll_with_edits_never_holds(self):
        server = self.start_server()
        runtime = workspace.current(self.root)['runtime']
        context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': None, 'selection': []}
        batch = {'scope': {'file_key': 'fixturefile', 'page_id': '12:1', 'generation': runtime['generation'],
                           'session_id': 'plugin-session-1'},
                 'cursor': {'epoch': 'a' * 32, 'seq': 0}, 'gap': None, 'status': 'available', 'events': []}
        replies = []
        entered, hold_patch = self._track_hold_wait('b' * 32)
        with patch.object(control, 'POLL_HOLD_SECONDS', 3.0), hold_patch:
            holder = threading.Thread(target=lambda: replies.append(self.post_control(
                server, '/control/poll', self.held_poll('b' * 32, relay={'context': context}, change_batch=batch))))
            holder.start()
            self.assertTrue(entered.wait(2.0), 'held poll did not enter wait loop')
            self.assertFalse(control.change_query(self.root, 'fixturefile', '12:1')['offline'])
            started = time.monotonic()
            self.assertEqual(self.post_control(server, '/control/poll-wake', {'hold_id': 'b' * 32}), (200, {'woken': True}))
            holder.join(control.POLL_HOLD_SECONDS + 1)
            self.assertFalse(holder.is_alive())
            self.assertLess(time.monotonic() - started, control.POLL_HOLD_SECONDS / 2)
            code, reply = replies[0]
            self.assertEqual(code, 200)
            self.assertIsNone(reply['operation'])
            self.assertEqual(reply['changes']['accepted_cursor'], batch['cursor'])
            self.assertEqual(reply['relay']['context']['session_id'], 'plugin-session-1')
            started = time.monotonic()
            edited = {**batch, 'cursor': {'epoch': 'a' * 32, 'seq': 1},
                      'events': [{'seq': 1, 'node_id': '13:2', 'type': 'PROPERTY_CHANGE', 'properties': ['height'], 'origin': 'unknown'}]}
            code, reply = self.post_control(server, '/control/poll', self.held_poll('e' * 32, relay={'context': context}, change_batch=edited))
            self.assertEqual((code, reply['changes']['accepted_cursor']), (200, edited['cursor']))
            self.assertLess(time.monotonic() - started, control.POLL_HOLD_SECONDS / 2, 'a poll that delivered edits does not hold')
        epoch = control.change_query(self.root, 'fixturefile', '12:1')['cursor']['epoch']
        replay = control.change_query(self.root, 'fixturefile', '12:1', cursor={'epoch': epoch, 'seq': 0})
        self.assertEqual([event['node_id'] for event in replay['events']], ['13:2'])
        self.assertEqual(self.post_control(server, '/control/poll-wake', {'hold_id': 'b' * 32, 'x': 1})[0], 409)

    def test_idle_hold_is_bounded_and_poll_without_hold_returns_at_once(self):
        payload = self.held_poll('c' * 32)
        plain = {key: value for key, value in payload.items() if key != 'hold_id'}
        with patch.object(control, 'POLL_HOLD_SECONDS', 3.0):
            started = time.monotonic()
            reply = control.poll(self.root, plain)
            self.assertLess(time.monotonic() - started, control.POLL_HOLD_SECONDS / 2)
        self.assertIs(reply['poll_hold'], True)
        started = time.monotonic()
        self.assertIsNone(control.poll(self.root, payload)['operation'])
        self.assertGreaterEqual(time.monotonic() - started, control.POLL_HOLD_SECONDS - .05)
        self.assertLess(time.monotonic() - started, control.POLL_HOLD_SECONDS + 1.5)
        with self.assertRaises(ValueError):
            control.poll(self.root, {**plain, 'hold_id': 'not-hex'})
        self.assertEqual(control.POLL_HOLDS, {})

    def test_session_rollover_is_journaled_as_a_gap_without_relabeling_old_events(self):
        runtime = workspace.current(self.root)['runtime']
        old_context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                       'user_id': None, 'selection': []}
        scope = {'file_key': 'fixturefile', 'page_id': '12:1', 'generation': runtime['generation'],
                 'session_id': old_context['session_id']}
        batch = {'scope': scope, 'cursor': {'epoch': 'c' * 32, 'seq': 1}, 'status': 'available', 'gap': None,
                 'events': [{'seq': 1, 'node_id': '13:4', 'type': 'PROPERTY_CHANGE',
                             'properties': ['opacity'], 'origin': 'unknown'}]}
        control.poll(self.root, {'session_id': old_context['session_id'], 'file_key': 'fixturefile',
                     'page_id': '12:1', 'runtime': runtime, 'relay': {'context': old_context}, 'change_batch': batch})
        initial = control.change_query(self.root, 'fixturefile', '12:1')
        new_context = {**old_context, 'session_id': 'plugin-session-2'}
        new_scope = {**scope, 'session_id': new_context['session_id']}
        next_batch = {'scope': new_scope, 'cursor': {'epoch': 'd' * 32, 'seq': 0},
                      'status': 'available', 'gap': None, 'events': []}
        receipt = control.poll(self.root, {'session_id': new_context['session_id'], 'file_key': 'fixturefile',
                                  'page_id': '12:1', 'runtime': runtime, 'relay': {'context': new_context},
                                  'change_batch': next_batch})['changes']
        self.assertTrue(receipt['session_rollover'])
        resumed = control.change_query(self.root, 'fixturefile', '12:1', cursor=initial['cursor'])
        self.assertEqual(resumed['gap']['reason'], 'session_rollover')
        self.assertEqual(resumed['events'], [])
        self.assertIsNone(control.change_query(self.root, 'fixturefile', '12:1')['gap'])
        self.assertIsNone(control.change_query(self.root, 'fixturefile', '12:1', cursor=resumed['cursor'])['gap'])

    def test_alternating_plugin_sessions_keep_independent_cursors_without_poll_noise(self):
        runtime = workspace.current(self.root)['runtime']
        scopes = []
        for name, epoch in (('plugin-session-a', 'e' * 32), ('plugin-session-b', 'f' * 32)):
            context = {'session_id': name, 'file_key': 'fixturefile', 'page_id': '12:1',
                       'user_id': None, 'selection': []}
            source_scope = {'file_key': 'fixturefile', 'page_id': '12:1',
                            'generation': runtime['generation'], 'session_id': name}
            scopes.append((context, source_scope, epoch))
            batch = {'scope': source_scope, 'cursor': {'epoch': epoch, 'seq': 0},
                     'status': 'available', 'events': [], 'gap': None}
            control.poll(self.root, {'session_id': name, 'file_key': 'fixturefile', 'page_id': '12:1',
                                     'runtime': runtime, 'relay': {'context': context}, 'change_batch': batch})
        for index in range(20):
            context, source_scope, epoch = scopes[index % 2]
            batch = {'scope': source_scope, 'cursor': {'epoch': epoch, 'seq': 0},
                     'status': 'available', 'events': [], 'gap': None}
            control.poll(self.root, {'session_id': context['session_id'], 'file_key': 'fixturefile',
                                     'page_id': '12:1', 'runtime': runtime, 'relay': {'context': context},
                                     'change_batch': batch})
        path = control.state_dir(self.root) / 'changes.json'
        stream = next(iter(control.change_journal._read(path)['streams'].values()))
        self.assertEqual([(entry['seq'], entry['gap']['reason']) for entry in stream['events']],
                         [(1, 'session_rollover')])
        for context, source_scope, epoch in scopes:
            batch = {'scope': source_scope, 'cursor': {'epoch': epoch, 'seq': 1},
                     'status': 'available', 'gap': None,
                     'events': [{'seq': 1, 'node_id': 'I1:2;3:4', 'type': 'PROPERTY_CHANGE',
                                 'properties': ['opacity'], 'unknown_properties': [],
                                 'properties_truncated': False, 'origin': 'unknown'}]}
            control.poll(self.root, {'session_id': context['session_id'], 'file_key': 'fixturefile',
                                     'page_id': '12:1', 'runtime': runtime, 'relay': {'context': context},
                                     'change_batch': batch})
        values = control.change_query(self.root, 'fixturefile', '12:1', cursor={'epoch': stream['epoch'], 'seq': stream['seq']})
        self.assertEqual(len(values['events']), 2)
        self.assertEqual({item['scope']['session_id'] for item in values['events']},
                         {'plugin-session-a', 'plugin-session-b'})
        self.assertIsNone(values['gap'])

    def test_connected_read_receipt_preserves_only_the_claimed_native_change_fence(self):
        runtime = workspace.current(self.root)['runtime']
        self.enqueue()
        claim = self.claim()
        scope = {'file_key': claim['file_key'], 'page_id': claim['page_id'],
                 'session_id': claim['session_id'], 'generation': runtime['generation']}
        fence = {'scope': scope, 'cursor': {'epoch': 'a' * 32, 'seq': 7}}
        for key, other in (('session_id', 'other-session'), ('page_id', '12:2'), ('generation', 'b' * 32)):
            with self.subTest(field=key), self.assertRaises(ValueError):
                self.result(claim, change_fence={**fence, 'scope': {**scope, key: other}})
        self.assertTrue(self.result(claim, change_fence=fence)['accepted'])
        self.assertEqual(control.status(self.root, claim['id'])['change_fence'], fence)

    def test_change_query_rechecks_online_state_after_long_poll_timeout(self):
        runtime = workspace.current(self.root)['runtime']
        context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': None, 'selection': []}
        scope = {'file_key': 'fixturefile', 'page_id': '12:1', 'generation': runtime['generation'],
                 'session_id': context['session_id']}
        batch = {'scope': scope, 'cursor': {'epoch': '9' * 32, 'seq': 0},
                 'status': 'available', 'events': [], 'gap': None}
        control.poll(self.root, {'session_id': context['session_id'], 'file_key': 'fixturefile',
                                 'page_id': '12:1', 'runtime': runtime,
                                 'relay': {'context': context}, 'change_batch': batch})
        snapshot = control.change_query(self.root, 'fixturefile', '12:1')
        calls = []
        def provider():
            calls.append(1)
            return scope, len(calls) > 1
        result = control.change_journal.query(control.state_dir(self.root) / 'changes.json',
            'fixturefile', '12:1', cursor=snapshot['cursor'], timeout=1, status_provider=provider)
        self.assertGreaterEqual(len(calls), 2)
        self.assertFalse(result['offline'])

    def test_changes_cli_uses_authenticated_loopback_query(self):
        self.start_server()
        self.claim()
        initial = control.change_query(self.root, 'fixturefile', '12:1')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = control.main(['changes', '--workspace', str(self.root), '--file-key', 'fixturefile',
                                 '--page-id', '12:1', '--cursor', json.dumps(initial['cursor']), '--timeout', '0.05'])
        self.assertEqual(code, 0)
        value = json.loads(output.getvalue())
        self.assertEqual(value['events'], [])
        self.assertTrue(value['offline'])

    def test_profile_relay_fields_are_disjoint_and_cannot_overwrite_during_active_task(self):
        self.start_server()
        context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': 'local-account-id', 'selection': []}
        payload = {'session_id': context['session_id'], 'file_key': context['file_key'], 'page_id': context['page_id'],
                   'runtime': workspace.current(self.root)['runtime'], 'relay': {'context': context}}
        control.poll(self.root, payload)
        observed = control.relay_request(self.root, 'context')
        self.enqueue()  # Leaves a prepared native task active and pending.
        busy = control.relay_request(self.root, 'profile-set', profile={'plan': 'professional', 'seat': 'full'},
                                     expected_context=observed['context_fingerprint'])
        self.assertEqual(busy['state'], 'busy')
        with self.assertRaises(ValueError):
            control.relay_command(self.root, {'action': 'profile-set', 'operation': 'apply',
                'profile': {'plan': 'professional', 'seat': 'full'},
                'expected_context': observed['context_fingerprint']})

    def test_profile_set_waits_for_an_unresolved_write_but_not_for_a_read_that_timed_out(self):
        self.start_server()
        context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': 'local-account-id', 'selection': []}
        payload = {**{key: context[key] for key in ('session_id', 'file_key', 'page_id')},
                   'runtime': workspace.current(self.root)['runtime'], 'relay': {'context': context}}

        def set_profile():
            payload['runtime'] = workspace.current(self.root)['runtime']
            control.poll(self.root, payload)
            observed = control.relay_request(self.root, 'context')
            return control.relay_request(self.root, 'profile-set', profile={'plan': 'professional', 'seat': 'full'},
                                         expected_context=observed['context_fingerprint'])
        request = self.enqueue()
        self.claim()
        with patch.object(control.time, 'time', return_value=request['deadline'] + 1):
            self.assertEqual(control.status(self.root)['state'], 'uncertain')
        queued = set_profile()
        self.assertEqual(queued['state'], 'pending')
        self.assertEqual(control.poll(self.root, payload)['relay']['profile_request']['request_id'], queued['request_id'])
        control.RELAY_STATES.pop(str(self.root.resolve()))
        self.uncertain_mutation()
        self.assertEqual(set_profile()['state'], 'busy')

    def test_profile_set_rejects_stale_native_generation(self):
        self.start_server()
        context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': 'local-account-id', 'selection': []}
        payload = {'session_id': context['session_id'], 'file_key': context['file_key'], 'page_id': context['page_id'],
                   'runtime': workspace.current(self.root)['runtime'], 'relay': {'context': context}}
        control.poll(self.root, payload)
        expected = workspace.current(self.root)['runtime']
        stale = {**expected, 'generation': '0' * 32}
        control.NATIVE_CLIENTS[str(self.root.resolve())] = {'runtime': stale, 'session_id': context['session_id'], 'seen_at': time.time()}
        current = control.relay_request(self.root, 'context')
        self.assertEqual(current['context']['native_status'], 'unverified')
        rejected = control.relay_request(self.root, 'profile-set', profile={'plan': 'professional', 'seat': 'full'},
                                         expected_context=current['context_fingerprint'])
        self.assertEqual(rejected['state'], 'stale-native')

    def test_orphaned_ack_after_server_restart_is_consumed_and_poll_recovers(self):
        server = self.start_server()
        context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': 'local-account-id', 'selection': []}
        payload = {'session_id': context['session_id'], 'file_key': context['file_key'], 'page_id': context['page_id'],
                   'runtime': workspace.current(self.root)['runtime'],
                   'relay': {'context': context, 'profile_result': {
                       'request_id': 'f' * 32, 'status': 'ok',
                       'profile': {'declared': {'plan': 'professional', 'seat': 'full'},
                                   'needsSetup': False, 'storage': 'local'}}}}
        control.RELAY_STATES.pop(str(self.root.resolve()), None)  # Model the server losing its in-memory mailbox.
        code, response = self.post_control(server, '/control/poll', payload)
        self.assertEqual(code, 200)
        self.assertIsNone(response['relay']['profile_request'])
        status = control.relay_command(self.root, {'action': 'profile-status', 'request_id': 'f' * 32})
        self.assertEqual(status['state'], 'uncertain')
        next_poll = {key: value for key, value in payload.items() if key != 'relay'}
        next_poll['relay'] = {'context': context}
        self.assertEqual(self.post_control(server, '/control/poll', next_poll)[0], 200)

    def test_ack_after_dispatched_request_expires_is_uncertain_and_poll_recovers(self):
        server = self.start_server()
        context = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'user_id': 'local-account-id', 'selection': []}
        base = {'session_id': context['session_id'], 'file_key': context['file_key'], 'page_id': context['page_id'],
                'runtime': workspace.current(self.root)['runtime']}
        code, initial = self.post_control(server, '/control/poll', {**base, 'relay': {'context': context}})
        self.assertEqual(code, 200)
        observed = control.relay_request(self.root, 'context')
        queued = control.relay_request(self.root, 'profile-set', profile={'plan': 'professional', 'seat': 'full'},
                                       expected_context=observed['context_fingerprint'])
        code, delivered = self.post_control(server, '/control/poll', {**base, 'relay': {'context': context}})
        self.assertEqual(code, 200)
        command = delivered['relay']['profile_request']
        self.assertEqual(command['request_id'], queued['request_id'])
        request = control._relay_state(self.root)['requests'][queued['request_id']]
        self.assertIn('dispatched_at', request)
        late = {**base, 'relay': {'context': context, 'profile_result': {
            'request_id': queued['request_id'], 'status': 'ok',
            'profile': {'declared': {'plan': 'professional', 'seat': 'full'},
                        'needsSetup': False, 'storage': 'local'}}}}
        with patch.object(control.time, 'time', return_value=request['deadline'] + 1):
            code, received = self.post_control(server, '/control/poll', late)
            self.assertEqual(code, 200)
        self.assertIsNone(received['relay']['profile_request'])
        self.assertEqual(control.relay_request(self.root, 'profile-status', request_id=queued['request_id'])['state'], 'uncertain')
        code, recovered = self.post_control(server, '/control/poll', {**base, 'relay': {'context': context}})
        self.assertEqual(code, 200)
        self.assertIsNone(recovered['relay']['profile_request'])

    def test_run_requires_current_release_and_target_before_queue(self):
        self.start_server()
        for poll in ({'file_key': 'otherfile'}, {'page_id': '12:9'}, {'runtime': None}):
            self.claim(**poll)
            with contextlib.redirect_stderr(io.StringIO()) as error:
                self.assertEqual(control.main(self.run_args('--no-wait')), 2)
            self.assertIn('Native plugin runtime', error.getvalue())
        self.claim()
        self.release_check.return_value = {'status': 'blocked'}
        with contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(control.main(self.run_args('--no-wait')), 2)
        self.assertIn('plugin_startup.py require', error.getvalue())
        self.assertFalse(list((self.root / '.control/requests').glob('*.json')))

    def test_signed_recovery_read_passes_exact_scope_to_startup(self):
        self.uncertain_mutation()
        self.start_server()
        self.claim()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(control.main(self.run_args('--no-wait')), 0)
        self.release_check.assert_called_once_with(self.root, apply=False, recovery_scope=('fixturefile', '12:1'), file_key='fixturefile')

    @contextlib.contextmanager
    def newer_release(self, *, version='99.0.0', **inventory):
        """The real startup check on this workspace, while the release source offers this version."""
        startup, source = control.plugin_startup, 'https://github.com/jonsoku-dev/draftmaru'
        installed = {'installedPath': str(startup.ROOT), 'version': control.LOADED_VERSION, 'marketplace': 'local', 'enabled': True,
                     'authority': source, 'package_source': {'source': 'local', 'path': './'}, 'shared': False, 'source_type': 'git', 'pin': None,
                     **inventory}
        # Not the files of this checkout: the node_modules of a developer hold links, which an installed plugin never has.
        files = {'plugin': 'the same in both'}
        candidate = {'version': version, 'bytes': files, 'authority': source}
        adapter = startup.HostAdapter
        self.release_check.side_effect = REQUIRE_CURRENT
        with patch.object(startup, 'source_bytes', return_value=files), patch.object(adapter, 'inventory', return_value=installed), patch.object(adapter, 'candidate', return_value=candidate), \
                patch.object(adapter, 'verify_installed_path'), patch.object(adapter, 'verify_registered_target'), \
                patch.object(adapter, 'verify_upstream', return_value={'status': 'aligned'}), \
                patch.object(adapter, 'upgrade', return_value={'status': 'updated', 'version': '99.0.0'}) as upgrade:
            yield upgrade

    def require(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            control.plugin_startup.main(['require', '--figma-access', 'allowed', '--workspace', str(self.root)])
        return json.loads(output.getvalue())

    def test_the_read_that_settles_an_operation_runs_while_the_operation_holds_back_a_new_release(self):
        self.start_server()
        workspace.refresh(self.root)
        self.uncertain_mutation()
        self.claim()
        for shared in (False, True):
            with self.subTest(shared=shared), self.newer_release(shared=shared) as upgrade:
                blocked = self.require()
                self.assertEqual((blocked['status'], blocked['next_action']), ('blocked', 'reconcile-uncertain'))
                upgrade.assert_not_called()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as error:
                    self.assertEqual(control.main(self.run_args('--no-wait')), 0, error.getvalue())
                self.result(self.claim(), status='error', readback_json=None, error='Synthetic read failed')
        with self.newer_release() as upgrade:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(control.main(self.run_args('--no-wait')), 0)
            self.result(self.claim(), readback_json=self.discovery_readback())
            self.assertEqual(self.require()['reason'], 'restart-updated-package')
            upgrade.assert_called_once()
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(control.main(self.run_args('--no-wait')), 2)

    def test_a_running_operation_that_blocks_the_startup_check_is_named(self):
        self.start_server()
        workspace.refresh(self.root)
        payload = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1', 'runtime': workspace.current(self.root)['runtime']}
        control.poll(self.root, {**payload, 'relay': {'context': {
            **{key: payload[key] for key in ('session_id', 'file_key', 'page_id')}, 'user_id': 'local-account-id', 'selection': [],
            'profile': {'declared': {'plan': 'professional', 'seat': 'full'}, 'needsSetup': False, 'storage': 'local'}}}})
        self.enqueue()
        for state in ('pending', 'claimed'):
            for version in ('99.0.0', control.LOADED_VERSION):
                with self.subTest(state=state, version=version), self.newer_release(version=version):
                    blocked = self.require()
                    self.assertEqual((blocked['status'], blocked['next_action']), ('blocked', 'wait-for-native-operation'))
                    self.assertIn('figma_control.py status', blocked['guidance'])
            self.claim()

    def test_follow_checks_release_before_opening_its_change_feed(self):
        from types import SimpleNamespace
        import figma_follow
        self.start_server()
        self.claim()
        args = SimpleNamespace(workspace=self.root, file_key='fixturefile', page_id='12:1',
                               read_task=None, revision=None, graph=None, pairing=None, web_module=None,
                               component_edits=False, inspect_task=None, inspect_revision=None,
                               include_text=False, apply_clean=False)
        self.release_check.return_value = {'status': 'blocked'}
        with patch.object(control, 'change_request') as feed, self.assertRaisesRegex(ValueError, 'startup blocked'):
            figma_follow.follow(args)
        feed.assert_not_called()
        self.release_check.assert_called_once_with(self.root, apply=False, recovery_scope=None, file_key='fixturefile')
        self.assertFalse((self.root / '.control/followers').exists())
        self.release_check.return_value = {'status': 'ready'}
        self.assertEqual(figma_follow.settings(args), self.root)
        args.page_id = '12:9'
        with self.assertRaisesRegex(ValueError, 'runtime is stale'):
            figma_follow.settings(args)

    def test_pending_read_rejects_stale_signed_catalogue_and_matching_native(self):
        request = self.enqueue()
        catalogue = workspace.current(self.root)
        runtime = catalogue['runtime']
        for stale in ({**runtime, 'version': '0.0.1'}, {**runtime, 'implementation': '0' * 64}):
            with self.subTest(stale=stale):
                catalogue['runtime'] = stale
                sealed = workspace.encode(workspace.sign_catalogue(self.root, catalogue))
                workspace.atomic(self.root / '.generations' / catalogue['generation'] / 'catalogue.json', sealed)
                self.assertIsNone(self.claim(runtime=stale))
                self.assertEqual(control.readiness(self.root)['native_status'], 'unverified')
                self.assertEqual(control.status(self.root, request['id'])['state'], 'pending')

    def test_read_waits_for_authenticated_current_runtime(self):
        request = self.enqueue()
        self.assertIsNone(self.claim(runtime=None))
        self.assertIsNone(self.claim(runtime={**workspace.current(self.root)['runtime'], 'generation': '0' * 32}))
        self.assertEqual(control.status(self.root, request['id'])['state'], 'pending')
        self.assertEqual(self.claim()['id'], request['id'])

    def test_native_runtime_must_be_current_before_mutation_claim(self):
        self.mutation()
        self.assertIsNone(self.claim(runtime=None))
        stale = {**workspace.current(self.root)['runtime'], 'generation': '0' * 32}
        self.assertIsNone(self.claim(runtime=stale))
        state = control.readiness(self.root)
        self.assertEqual(state['native_status'], 'unverified')
        self.assertIn('SAME', state['native_action'])
        self.assertIsNotNone(self.claim())
        self.assertEqual(control.readiness(self.root)['native_status'], 'current-self-reported')
        with patch.object(control.time, 'time', return_value=control.time.time() + 30):
            self.assertEqual(control.readiness(self.root)['native_status'], 'unverified')

    def test_accepted_long_result_refreshes_only_until_next_native_timeout(self):
        started = control.time.time()
        for status in ('ok', 'error'):
            with self.subTest(status=status), patch.object(control.time, 'time', return_value=started):
                self.enqueue(timeout=300)
                claim = self.claim()
                before = control.native_state(self.root)
            with patch.object(control.time, 'time', return_value=started + 120):
                self.assertEqual(control.native_state(self.root)['native_status'], 'unverified')
                accepted = self.result(claim, status=status, readback_json=None if status == 'error' else '{}')
                self.assertEqual(accepted, {'accepted': True, 'id': claim['id'], 'state': status})
                self.assertEqual(control.native_state(self.root), before)
            with patch.object(control.time, 'time', return_value=started + 136):
                self.assertEqual(control.native_state(self.root)['native_status'], 'unverified')

    def test_rejected_result_never_refreshes_native_client(self):
        started = control.time.time()
        with patch.object(control.time, 'time', return_value=started):
            self.enqueue(timeout=300)
            claim = self.claim()
        client = control.NATIVE_CLIENTS[str(self.root.resolve())].copy()
        with patch.object(control.time, 'time', return_value=started + 120):
            for changes in ({'session_id': 'spoof'}, {'claim_id': '0' * 32}, {'revision': '0' * 64},
                            {'file_key': 'other'}, {'page_id': '12:9'}, {'status': 'unknown'},
                            {'readback_json': None}, {'readback_json': '[]'}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    self.result(claim, **changes)
                self.assertEqual(control.NATIVE_CLIENTS[str(self.root.resolve())], client)
                self.assertEqual(control.native_state(self.root)['native_status'], 'unverified')
            with patch.object(control, 'save', side_effect=OSError('Synthetic persist failure')):
                with self.assertRaises(OSError):
                    self.result(claim)
            self.assertEqual(control.NATIVE_CLIENTS[str(self.root.resolve())], client)
        with patch.object(control.time, 'time', return_value=started + 301):
            with self.assertRaises(ValueError):
                self.result(claim)
            self.assertEqual(control.NATIVE_CLIENTS[str(self.root.resolve())], client)

    def test_accepted_result_cannot_refresh_unknown_session_or_runtime(self):
        started = control.time.time()
        for case in ('other-session', 'stale-runtime', 'legacy-poll', 'legacy-client', 'absent-client'):
            with self.subTest(case=case), patch.object(control.time, 'time', return_value=started):
                self.enqueue(timeout=300)
                claim = self.claim()
                client_key = str(self.root.resolve())
                if case == 'other-session':
                    self.claim(session_id='other-session')
                elif case == 'stale-runtime':
                    self.claim(runtime={**workspace.current(self.root)['runtime'], 'generation': '0' * 32})
                elif case == 'legacy-poll':
                    control.poll(self.root, {'session_id': claim['session_id'], 'file_key': 'fixturefile', 'page_id': '12:1'})
                elif case == 'legacy-client':
                    control.NATIVE_CLIENTS[client_key].pop('session_id', None)
                else:
                    del control.NATIVE_CLIENTS[client_key]
                before = control.NATIVE_CLIENTS.get(client_key)
                before = before.copy() if before else None
            with patch.object(control.time, 'time', return_value=started + 120):
                self.assertTrue(self.result(claim)['accepted'])
                self.assertEqual(control.NATIVE_CLIENTS.get(client_key), before)
                self.assertEqual(control.native_state(self.root)['native_status'], 'unverified')

    def test_enable_is_private_idempotent_and_keeps_its_token_on_another_port(self):
        before = (self.root / 'control.json').read_bytes()
        control.enable(self.root, 49198)
        self.assertEqual(before, (self.root / 'control.json').read_bytes())
        self.assertEqual((self.root / 'control.json').stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            control.enable(self.root, 80)
        lock = self.root / '.control/server.lock'
        with open(os.open(lock, os.O_RDWR | os.O_CREAT, 0o600), 'r+b') as held:
            workspace.fcntl.flock(held, workspace.fcntl.LOCK_EX)
            with self.assertRaisesRegex(control.ControlDiagnostic, 'runs on port'):
                control.enable(self.root, 49199)
        self.assertEqual(before, (self.root / 'control.json').read_bytes())
        self.assertTrue(control.enable(self.root, 49199, refresh=True)['refreshed'])
        self.assertEqual(control.config(self.root), {**json.loads(before), 'port': 49199})

    def test_nothing_is_queued_or_handed_out_after_the_server_agreed_to_stop(self):
        self.enqueue()
        with patch.object(control, '_peek_active_operations', lambda _root: []):
            self.assertTrue(control.accept_stop(Mock(workspace=self.root), {})['stopping'])
        self.addCleanup(control.STOPPING.clear)
        with self.assertRaisesRegex(ValueError, 'stopping'):
            self.claim()
        control.STOPPING.clear()
        self.assertIsNotNone(self.claim())

    def test_revision_kind_scope_and_single_active_admission(self):
        self.assertEqual(control.OPERATIONS['review'], {'create'})
        for mutation in ({'revision': '0' * 64}, {'operation': 'apply'}, {'file_key': 'other'}, {'page_id': '12:2'}, {'timeout': float('nan')}):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.enqueue(**mutation)
        self.enqueue()
        with self.assertRaises(ValueError):
            self.enqueue()

    def test_poll_never_enqueues_or_redelivers_claim(self):
        self.assertIsNone(self.claim())
        request = self.enqueue()
        self.assertIsNone(self.claim(page_id='12:9'))
        claim = self.claim()
        self.assertEqual(claim['id'], request['id'])
        self.assertIsNone(self.claim())
        self.assertIsNone(self.claim(session_id='other-session'))
        self.assertEqual(control.status(self.root)['state'], 'claimed')

    def test_native_summary_is_a_scoped_read_and_partial_apply_options_are_forwarded(self):
        summary = self.enqueue(operation='native-summary')
        claim = self.claim()
        self.assertEqual(claim['operation'], 'native-summary')
        self.result(claim, readback_json='{"schema":"draftmaru-native-read-summary-v1"}')
        with self.assertRaisesRegex(ValueError, 'Fresh import'):
            self.enqueue(fresh=True)
        request = self.mutation(selected_ids=['space / 1'], plan_sha256='a' * 64)
        claim = self.claim()
        self.assertEqual(claim['selection'], {'protocol': 2, 'plan_sha256': 'a' * 64, 'selected_ids': ['space / 1']})
        self.assertEqual(request['selection']['selected_ids'], ['space / 1'])
        self.assertIsNotNone(summary)

    def test_a_partial_apply_that_is_too_large_is_refused_and_leaves_the_workspace_usable(self):
        rows = lambda count, name: [f'{name}/{index}' for index in range(count)]
        for selected in (rows(500, 'color/' + 'a' * 100), rows(200, '\uc0c9\uc0c1/' + '\uac00' * 40)):
            with self.subTest(selected[0]), self.assertRaisesRegex(control.ControlDiagnostic, 'fewer --selected-id'):
                self.mutation(selected_ids=selected, plan_sha256='a' * 64)
            self.assertEqual(control.status(self.root)['state'], 'idle')
        self.mutation(selected_ids=[f'{index:064x}' for index in range(500)], plan_sha256='a' * 64)
        # The answer goes into the same file, so the longest error that the plugin may report must fit too.
        self.result(self.claim(), status='error', readback_json=None, error='\uac00' * 2000)
        self.assertEqual(control.status(self.root)['state'], 'error')

    def test_viewer_options_are_validated_at_enqueue_and_claim(self):
        request = self.enqueue(operation='viewer-history', viewer_options={})
        claim = self.claim()
        self.assertEqual(request['viewer_options'], {})
        self.assertEqual(claim['viewer_options'], {})
        with self.assertRaises(ValueError):
            self.enqueue(operation='select-node', viewer_options={'node_id': 'bad'})

    def test_explicit_focus_claims_only_same_file_and_returns_pinned_target(self):
        self.enqueue(focus_page=True)
        self.assertIsNone(self.claim(file_key='otherfile', page_id='12:9'))
        self.assertEqual(control.status(self.root)['state'], 'pending')
        claim = self.claim(page_id='12:9')
        self.assertTrue(claim['focus_page'])
        self.assertEqual(claim['file_key'], 'fixturefile')
        self.assertEqual(claim['page_id'], '12:1')
        self.result(claim)

    def test_focus_rejects_unpinned_signed_tasks_and_nonboolean_options(self):
        with self.assertRaises(ValueError):
            self.enqueue(focus_page='yes')
        with workspace.locked(self.root):
            catalogue = workspace.current(self.root)
            catalogue['tasks'][0].update(fileKey=None, pageId=None)
            workspace.publish(self.root, catalogue)
        with self.assertRaisesRegex(ValueError, 'exact signed task'):
            self.enqueue(focus_page=True)
        self.enqueue()
        self.assertIsNone(self.claim(page_id='12:9'))
        claim = self.claim()
        self.assertFalse(claim['focus_page'])

    def test_cli_explicit_focus_option_is_preserved(self):
        self.start_server()
        self.claim()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = control.main(['run', '--workspace', str(self.root), '--key', 'discovery', '--operation', 'read', '--file-key', 'fixturefile', '--page-id', '12:1', '--expected-revision', self.prepared['revision'], '--focus-page', '--no-wait'])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(output.getvalue())['focus_page'])

    def test_cli_viewer_history_run_preserves_options_through_readiness_and_signed_queue(self):
        self.start_server()
        self.claim()
        common = ['run', '--workspace', str(self.root), '--key', 'discovery', '--operation', 'viewer-history',
                  '--file-key', 'fixturefile', '--page-id', '12:1', '--expected-revision', self.prepared['revision'], '--no-wait']
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(control.main([*common, '--node-id', '12:1']), 2)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(control.main(common), 0)
        self.assertEqual(json.loads(output.getvalue())['viewer_options'], {})

    def test_run_flags_must_belong_to_the_selected_operation(self):
        common = ['run', '--workspace', str(self.root), '--key', 'discovery', '--file-key', 'fixturefile', '--page-id', '12:1',
                  '--expected-revision', self.prepared['revision'], '--operation']
        queued = []

        def queue(*_args, viewer_options=None, **_options):
            queued.append(viewer_options)
            return {'state': 'pending'}
        node, language, geometry = ['--node-id', '12:1'], ['--language', 'ko'], ['--geometry-node-id', '12:1']
        refused = [
            ['read', '--inspect-node-id', '12:1'], ['read', '--field', 'characters'], ['read', '--execution-id', 'run-1'], ['read', *node],
            ['select-node', *node, *language], ['viewer-language', *language, *node], ['selection-info', *node],
            ['selection-info', *geometry, '--include-text'], ['viewer-history', *geometry], ['carousel-present', '--execution-id', 'run-1', *language],
        ]
        accepted = [
            (['read'], None), (['select-node', *node], {'node_id': '12:1'}), (['viewer-language', *language], {'language': 'ko'}),
            (['selection-info', '--include-text'], {'include_text': True}),
            (['selection-info', *geometry], {'include_text': False, 'geometry_node_ids': ['12:1']}),
            (['selection-info', '--inspect-node-id', '12:1', '--field', 'characters'],
             {'include_text': False, 'inspect_node_ids': ['12:1'], 'fields': ['characters']}),
        ]
        with patch.object(control, 'run_control_operation', side_effect=queue):
            for flags in refused:
                with self.subTest(refused=flags), contextlib.redirect_stderr(io.StringIO()) as error:
                    self.assertEqual(control.main([*common, *flags]), 2)
                    self.assertRegex(error.getvalue(), '^figma-control: (Property reads require|Carousel flags|Viewer flags|Geometry-only)')
            self.assertEqual(queued, [])
            for flags, options in accepted:
                with self.subTest(accepted=flags), contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(control.main([*common, *flags]), 0)
                    self.assertEqual(json.loads(output.getvalue()), {'state': 'pending'})
                    self.assertEqual(queued.pop(), options)

    def test_carousel_options_are_closed_and_other_operations_take_none(self):
        good = {'execution_id': 'run-1', 'state_id': 'start'}
        self.assertEqual(control.operation_options('carousel-select', good), good)
        self.assertIsNone(control.operation_options('read', None))
        for operation, options, message in (
                ('carousel-select', None, 'requires its readback'), ('carousel-select', {**good, 'x': 1}, 'requires its readback'),
                ('carousel-select', {**good, 'execution_id': 'Run 1'}, 'execution ID'), ('carousel-present', {**good, 'state_id': 'a\nb'}, 'state ID'),
                ('read', {}, 'not admitted')):
            with self.subTest(operation=operation, options=options), self.assertRaisesRegex(ValueError, message):
                control.operation_options(operation, options)

    def test_profile_commands_check_their_flags_and_report_the_request(self):
        base = ['profile', '--workspace', str(self.root)]
        complete = ['set', '--plan', 'professional', '--seat', 'full', '--expected-context', 'a' * 64]
        calls = []

        def relay(_root, action, **fields):
            calls.append((action, fields))
            return {'state': 'uncertain' if action == 'profile-status' else 'ok'}
        with patch.object(control, 'relay_request', side_effect=relay):
            for flags in (['status'], complete[:3], complete[:5], [*complete, '--timeout', '0']):
                with self.subTest(flags=flags), contextlib.redirect_stderr(io.StringIO()) as error:
                    self.assertEqual(control.main([*base, *flags]), 2)
                    self.assertRegex(error.getvalue(), '^figma-control: Profile (status|set) requires --')
            self.assertEqual(calls, [])
            for flags, code, call in (
                    (['get', '--file-key', 'fixturefile'], 0, ('profile-get', {'file_key': 'fixturefile', 'session_id': None})),
                    (['status', '--request-id', 'r1'], 2, ('profile-status', {'request_id': 'r1'})),
                    (complete, 0, ('profile-set', {'profile': {'plan': 'professional', 'seat': 'full'}, 'expected_context': 'a' * 64,
                                                   'file_key': None, 'session_id': None}))):
                with self.subTest(flags=flags), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(control.main([*base, *flags]), code)
                    self.assertEqual(calls.pop(), call)

    def test_setup_and_first_read_flags_are_checked_before_any_work(self):
        for argv, message in (
                (['setup-status', '--key', 'discovery'], 'requires --workspace, --key and --expected-revision'),
                (['setup-status', '--workspace', str(self.root), '--key', 'discovery', '--expected-revision', 'x'], 'Exact task revision SHA256 required'),
                (['first-read', '--file-key', 'fixturefile'], 'Pass --file-key and --page-id together'),
                (['first-read', '--timeout', '0'], 'valid first-read timeout'),
                (['changes', '--workspace', str(self.root), '--file-key', 'fixturefile', '--page-id', '12:1', '--timeout', '61'], 'between 0 and 60 seconds')):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()) as error:
                self.assertEqual(control.main(argv), 2)
                self.assertIn(message, error.getvalue())

    def test_result_exact_claim_and_scope_and_preserves_large_bytes(self):
        self.enqueue()
        claim = self.claim()
        for change in ({'session_id': 'other'}, {'claim_id': '0' * 32}, {'revision': '0' * 64}, {'file_key': 'other'}, {'page_id': '12:9'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.result(claim, **change)
        raw = '{"scope":"synthetic-test-only","payload":"' + 'x' * 3_000_000 + '"}\n'
        self.result(claim, readback_json=raw)
        receipt = control.status(self.root)
        self.assertEqual(receipt['state'], 'ok')
        self.assertEqual(Path(receipt['readback']).read_bytes(), raw.encode())
        self.assertEqual(Path(receipt['readback']).stat().st_mode & 0o777, 0o600)
        self.assertTrue((self.root / '.control/receipts' / (claim['id'] + '.json')).is_file())
        with self.assertRaises(ValueError):
            self.result(claim)

    def test_error_receipt_and_required_readback(self):
        self.enqueue()
        claim = self.claim()
        with self.assertRaises(ValueError):
            self.result(claim, readback_json=None)
        self.result(claim, status='error', readback_json=None, error='Synthetic plugin failure')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(control.main(['status', '--workspace', str(self.root)]), 2)
        self.assertEqual(control.status(self.root)['error'], 'Synthetic plugin failure')

    def test_deadline_before_claim_expires_after_claim_is_uncertain(self):
        request = self.enqueue(timeout=1)
        with patch.object(control.time, 'time', return_value=request['deadline'] + 1):
            self.assertEqual(control.status(self.root)['state'], 'expired')
        request = self.enqueue(timeout=1)
        claim = self.claim()
        with patch.object(control.time, 'time', return_value=request['deadline'] + 1):
            self.assertEqual(control.status(self.root)['state'], 'uncertain')
            with self.assertRaises(ValueError):
                self.result(claim)
        self.assertIsNone(self.claim())
        self.assertEqual(control.status(self.root)['uncertain_operations'], [])
        self.enqueue()
        self.assertEqual(control.status(self.root)['state'], 'pending')
        self.assertEqual(control.status(self.root, request['id'])['state'], 'uncertain')

    def test_only_current_or_missing_frames_from_the_same_pinned_web_plan_recover(self):
        scope = dict(file_key='file', page_id='1:1', key='responsive', revision='rev')
        request = dict(**scope, operation='read')
        row = dict(kind='native-edit', input_pins={'--plan': 'a' * 64})
        data = dict(schema='draftmaru-web-screen-discovery-v1', fileKey='file', pageId='1:1',
                    readback_scope='screens', nodes=[], graph_sha256='b' * 64,
                    native_edit=dict(operation='read', applied=False, plan_sha256='a' * 64),
                    web_design=dict(graph_sha256='b' * 64, screens=[dict(status='current', frame_id='2:1')]))
        self.assertTrue(control.recovery_read(request, row, data, scope))
        self.assertFalse(control.recovery_read(dict(request, revision='other'), row, data, scope))
        data['web_design']['screens'][0]['status'] = 'changed'
        self.assertFalse(control.recovery_read(request, row, data, scope))
        data['web_design']['screens'][0] = dict(status='missing', frame_id=None)
        self.assertTrue(control.recovery_read(request, row, data, scope))
        data['native_edit']['plan_sha256'] = 'c' * 64
        self.assertFalse(control.recovery_read(request, row, data, scope))

    def test_expired_or_failed_recovery_read_does_not_unblock_mutation(self):
        original = self.uncertain_mutation()
        receipt = (self.root / '.control/receipts' / (original['id'] + '.json')).read_bytes()
        read = self.enqueue(timeout=1)
        with patch.object(control.time, 'time', return_value=read['deadline'] + 1):
            self.assertEqual(control.status(self.root)['state'], 'expired')
        with self.assertRaisesRegex(ValueError, 'uncertain'):
            self.mutation()
        self.enqueue()
        self.result(self.claim(), status='error', readback_json=None, error='Synthetic read failed')
        with self.assertRaisesRegex(ValueError, 'uncertain'):
            self.mutation()
        self.assertEqual((self.root / '.control/receipts' / (original['id'] + '.json')).read_bytes(), receipt)

    def test_successful_unrelated_or_wrong_getter_read_does_not_reconcile(self):
        original = self.uncertain_mutation()
        other = workspace.prepare(self.root, 'other-page', 'Other scope', 'discover', ['--file-key', 'fixturefile', '--page-id', '12:9'])
        self.enqueue(key='other-page', page_id='12:9', revision=other['revision'])
        self.result(self.claim(page_id='12:9'), readback_json=self.discovery_readback(pageId='12:9', allowed_page_ids=['12:9']))
        with self.assertRaisesRegex(ValueError, 'uncertain'):
            self.mutation()
        for raw in ('{}', self.discovery_readback(pageId='12:9'), self.discovery_readback(fileKey='otherfile'), self.discovery_readback(status='failed'), self.discovery_readback(allowed_page_ids=None)):
            self.enqueue()
            self.result(self.claim(), readback_json=raw)
            with self.assertRaisesRegex(ValueError, 'uncertain'):
                self.mutation()
        self.assertEqual(control.status(self.root)['uncertain_operations'][0]['id'], original['id'])

    def test_signed_same_scope_discovery_recovers_and_audits_without_rewriting_original(self):
        original = self.uncertain_mutation()
        receipt = (self.root / '.control/receipts' / (original['id'] + '.json')).read_bytes()
        read = self.enqueue()
        self.result(self.claim(), readback_json=self.discovery_readback())
        self.assertEqual(control.status(self.root)['reconciles'], [original['id']])
        self.assertEqual(control.status(self.root)['uncertain_operations'], [])
        self.assertEqual((self.root / '.control/receipts' / (original['id'] + '.json')).read_bytes(), receipt)
        self.assertEqual(workspace.read(self.root / '.control/receipts' / (read['id'] + '.json'), private=True)['reconciles'], [original['id']])
        self.mutation()
        self.assertEqual(control.status(self.root)['state'], 'pending')

    def test_changed_mutating_revision_requires_scoped_discovery_not_new_revision_read(self):
        original = self.mutation()
        claim = self.claim()
        # Simulate out-of-band catalogue drift; normal publication now rejects active claims.
        with workspace.locked(self.root):
            catalogue = workspace.current(self.root)
            changed = next(row for row in catalogue['tasks'] if row['key'] == 'mutation')
            changed['title'] = 'Updated apply'
            changed['revision'] = workspace.digest(workspace.encode(changed))
            sealed = workspace.encode(workspace.sign_catalogue(self.root, catalogue))
            workspace.atomic(self.root / '.generations' / catalogue['generation'] / 'catalogue.json', sealed)
            workspace.atomic(self.root / 'catalogue.json', sealed)
        with self.assertRaises(ValueError):
            self.result(claim)
        self.enqueue(key='mutation', revision=changed['revision'])
        raw = json.dumps({'schema': 'draftmaru-graph-token-readback-v1', 'operation': 'inspect', 'file_key': 'fixturefile', 'page_id': '12:1', 'tokens': [], 'components': []})
        self.result(self.claim(), readback_json=raw)
        with self.assertRaisesRegex(ValueError, 'uncertain'):
            self.enqueue(key='mutation', operation='apply', revision=changed['revision'])
        self.enqueue()
        self.result(self.claim(), readback_json=self.discovery_readback())
        self.assertEqual(control.status(self.root)['reconciles'], [original['id']])
        self.enqueue(key='mutation', operation='apply', revision=changed['revision'])

    def test_same_task_revision_focused_getter_recovers_uncertain_apply(self):
        original = self.uncertain_mutation()
        self.enqueue(key='mutation', revision=self.mutating['revision'])
        raw = json.dumps({'schema': 'draftmaru-graph-token-readback-v1', 'operation': 'inspect',
                          'file_key': 'fixturefile', 'page_id': '12:1', 'tokens': [], 'components': []})
        self.result(self.claim(), readback_json=raw)
        self.assertEqual(control.status(self.root)['reconciles'], [original['id']])
        self.mutation()

    def test_create_only_review_recovers_via_signed_discovery_of_original_scope(self):
        with patch.object(control, 'task', return_value={'kind': 'review', 'generator_sha256': control.LOADED_NATIVE_IMPLEMENTATION}):
            original = self.enqueue(key='review-create', operation='create', revision='f' * 64, timeout=1)
            self.claim()
        with patch.object(control.time, 'time', return_value=original['deadline'] + 1):
            self.assertEqual(control.status(self.root)['state'], 'uncertain')
        self.enqueue()
        self.result(self.claim(), readback_json=self.discovery_readback())
        self.assertEqual(control.status(self.root)['reconciles'], [original['id']])
        self.mutation()

    def test_legacy_pointer_bypass_is_recovered_and_pending_mutation_never_claims(self):
        original = self.uncertain_mutation()
        self.enqueue()
        self.result(self.claim(), status='error', readback_json=None)
        (self.root / '.control/uncertainty.json').unlink()
        with self.assertRaisesRegex(ValueError, 'uncertain'):
            self.mutation()
        self.assertEqual(control.status(self.root)['uncertain_operations'][0]['id'], original['id'])
        # A queued legacy mutation must also be rejected at the claim boundary.
        directory = self.root / '.control'
        forged_pending = dict(original, id='f' * 32, state='pending', deadline=control.time.time() + 120)
        control.save(directory, forged_pending)
        workspace.atomic(directory / 'active.json', workspace.encode({'id': forged_pending['id']}))
        self.assertIsNone(self.claim())
        self.assertEqual(control.status(self.root)['state'], 'error')

    def test_sync_requires_actual_success_payload_and_preserves_preview_error(self):
        with patch.object(control, 'task', return_value={'kind': 'import', 'generator_sha256': control.LOADED_NATIVE_IMPLEMENTATION}):
            self.enqueue(operation='sync')
            claim = self.claim()
            for raw in (None, '{"status":"error"}', '{"status":"ok"}'):
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    self.result(claim, readback_json=raw)
            raw = '{"status":"applied","preview_error":"Synthetic independent preview failure"}'
            self.result(claim, readback_json=raw)
        receipt = control.status(self.root)
        self.assertEqual(receipt['state'], 'ok')
        self.assertIn('preview_error', Path(receipt['readback']).read_text())

    def test_cli_wait_exits_nonzero_on_deadline(self):
        self.start_server()
        self.claim()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = control.main(['run', '--workspace', str(self.root), '--key', 'discovery', '--operation', 'read', '--file-key', 'fixturefile', '--page-id', '12:1', '--expected-revision', self.prepared['revision'], '--timeout', '1'])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(output.getvalue())['state'], 'expired')

    def test_changed_signed_task_artifact_is_not_claimed(self):
        self.enqueue()
        row = workspace.current(self.root)['tasks'][0]
        bundle = workspace.task_artifacts(self.root, row)
        (bundle / 'code.js').write_text('changed outside trusted compiler')
        self.assertIsNone(self.claim())
        self.assertEqual(control.status(self.root)['state'], 'error')

    def test_result_after_catalogue_revision_change_becomes_uncertain(self):
        self.enqueue()
        claim = self.claim()
        # Preserve the server's stale-result defense independently of the publication guard.
        with workspace.locked(self.root):
            catalogue = workspace.current(self.root)
            changed = next(row for row in catalogue['tasks'] if row['key'] == 'discovery')
            changed['title'] = 'Updated read'
            changed['revision'] = workspace.digest(workspace.encode(changed))
            sealed = workspace.encode(workspace.sign_catalogue(self.root, catalogue))
            workspace.atomic(self.root / '.generations' / catalogue['generation'] / 'catalogue.json', sealed)
            workspace.atomic(self.root / 'catalogue.json', sealed)
        with self.assertRaises(ValueError):
            self.result(claim)
        self.assertEqual(control.status(self.root)['state'], 'uncertain')

    def test_http_auth_exact_endpoints_and_no_remote_queue(self):
        config = control.config(self.root)
        server = ThreadingHTTPServer(('127.0.0.1', 0), control.Handler)
        server.workspace, server.token = self.root, config['token']
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(path, payload, **headers):
            connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
            base = {'Host': f'localhost:{server.server_port}', 'Authorization': 'Bearer ' + config['token'], 'Content-Type': 'application/json'}
            base.update(headers)
            connection.request('POST', path, json.dumps(payload), base)
            response = connection.getresponse()
            code, body = response.status, json.loads(response.read())
            connection.close()
            return code, body

        payload = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1',
                   'runtime': workspace.current(self.root)['runtime']}
        self.assertEqual(post('/control/poll', payload, Authorization='Bearer wrong')[0], 403)
        self.assertEqual(post('/control/poll', payload, Host='evil.example')[0], 403)
        self.assertEqual(post('/control/poll', payload, Origin='https://evil.example')[0], 403)
        self.assertEqual(post('/control/run', payload)[0], 403)
        self.assertEqual(post('/control/poll', {**payload, 'script': 'eval()'})[0], 409)
        self.enqueue(timeout=300)
        code, response = post('/control/poll', payload)
        self.assertEqual(code, 200)
        claim = response['operation']
        result = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
        result.update(status='ok', readback_json='{"scope":"synthetic-http-only"}')
        client = control.NATIVE_CLIENTS[str(self.root.resolve())].copy()
        with patch.object(control.time, 'time', return_value=client['seen_at'] + 120):
            self.assertEqual(post('/control/result', result, Authorization='Bearer wrong')[0], 403)
            self.assertEqual(control.NATIVE_CLIENTS[str(self.root.resolve())], client)
            self.assertEqual(control.native_state(self.root)['native_status'], 'unverified')
            self.assertEqual(post('/control/result', result)[0], 200)
            self.assertEqual(control.native_state(self.root)['native_status'], 'current-self-reported')
        self.assertEqual(control.status(self.root)['state'], 'ok')

    def test_cli_no_wait_status_and_invalid_arguments(self):
        self.start_server()
        self.claim()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = control.main(['run', '--workspace', str(self.root), '--key', 'discovery', '--operation', 'read', '--file-key', 'fixturefile', '--page-id', '12:1', '--expected-revision', self.prepared['revision'], '--no-wait'])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())['state'], 'pending')
        pending = control.status(self.root)
        self.assertEqual(pending['state'], 'pending')
        self.assertNotIn('session_id', pending)
        with self.assertRaises(ValueError):
            control.status(self.root, '../escape')

    def test_readiness_is_authenticated_exact_and_read_only(self):
        server = self.start_server()
        settings = control.config(self.root)
        before = self.snapshot()

        def post(body=b'{}', **headers):
            connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
            base = {'Host': f'localhost:{server.server_port}', 'Authorization': 'Bearer ' + settings['token'],
                    'Content-Type': 'application/json'}
            base.update(headers)
            connection.request('POST', '/control/readiness', body, base)
            response = connection.getresponse()
            code, value = response.status, json.loads(response.read())
            connection.close()
            return code, value

        with patch.object(control, 'state_dir', side_effect=AssertionError('Readiness touched queue')), \
                patch.object(control, 'active', side_effect=AssertionError('Readiness checked deadline')), \
                patch.object(control, 'poll', side_effect=AssertionError('Readiness polled')), \
                patch.object(control, 'status', side_effect=AssertionError('Readiness checked status')):
            self.assertEqual(post(Authorization='Bearer wrong')[0], 403)
            self.assertEqual(post(Host='evil.example')[0], 403)
            self.assertEqual(post(Origin='https://evil.example')[0], 403)
            for body in (b'{"unexpected":true}', b'[]', b'null', b'{'):
                self.assertEqual(post(body)[0], 409)
            self.assertEqual(post(**{'Content-Length': str(control.MAX_BODY + 1)})[0], 413)
            code, value = post(Origin='null')
            self.assertEqual(code, 200)
            self.assertEqual(value, control.readiness(self.root))
        self.assertEqual(self.snapshot(), before)
        with patch.object(Path, 'read_bytes', side_effect=AssertionError('Re-read installed files')):
            self.assertEqual({k:v for k,v in control.readiness().items() if not k.startswith('native_') and not k.endswith('_native')},
                             {k:v for k,v in value.items() if not k.startswith('native_') and not k.endswith('_native')})

    def test_readiness_failures_precede_all_cli_queue_mutations(self):
        class ResponseHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                self.server.observed = (self.path, self.headers.get('Host'), self.rfile.read(int(self.headers['Content-Length'])))
                self.send_response(self.server.code)
                if self.server.include_length:
                    self.send_header('Content-Length', str(len(self.server.body)))
                self.end_headers()
                self.wfile.write(self.server.body)

        server = self.start_server(ResponseHandler)
        server.include_length = True
        valid = control.readiness()
        cases = [(403, b'{}', 'HTTP 403'), (404, b'{}', 'HTTP 404'),
                 (200, b'{', 'malformed'), (200, b'[]', 'unsupported format'),
                 (200, b'x' * (control.MAX_READINESS + 1), 'oversized')]
        for field in ('schema', 'protocol', 'version', 'implementation'):
            cases.append((200, workspace.encode({**valid, field: 'old'}), 'differs'))
        cases.extend([(200, workspace.encode({**valid, 'operations': {'discover': []}}), 'does not support'),
                      (200, workspace.encode({**valid, 'operations': []}), 'capabilities are malformed')])
        for code, body, message in cases:
            server.code, server.body = code, body
            before = self.snapshot()
            for extra in ((), ('--no-wait',)):
                with self.subTest(code=code, message=message, extra=extra), \
                        contextlib.redirect_stderr(io.StringIO()) as error, \
                        patch.object(control, 'enqueue', side_effect=AssertionError('Enqueued before readiness')):
                    self.assertEqual(control.main(self.run_args(*extra)), 2)
                    self.assertIn(message, error.getvalue())
                    self.assertIn('restart only this workspace', error.getvalue())
                    self.assertNotIn(control.config(self.root)['token'], error.getvalue())
                self.assertEqual(self.snapshot(), before)
            self.assertEqual(server.observed, ('/control/readiness', f'localhost:{server.server_port}', workspace.encode({'file_key': 'fixturefile', 'page_id': '12:1', 'focus_page': False})))
        server.include_length = False
        server.code, server.body = 200, b'x' * (control.MAX_READINESS + 1)
        before = self.snapshot()
        with contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(control.main(self.run_args('--no-wait')), 2)
        self.assertIn('oversized', error.getvalue())
        self.assertEqual(self.snapshot(), before)

    def test_current_server_admits_native_edit_after_readiness(self):
        plan = self.directory / 'edit.json'
        plan.write_text(json.dumps({'schema': 'draftmaru-native-edit-plan-v1',
            'file_key': 'fixturefile', 'page_id': '12:1',
            'edits': [{'node_id': '3:4', 'field': 'paddingLeft', 'before': 12, 'after': 20}]}))
        prepared = workspace.prepare(self.root, 'native-edit', 'Edit scoped values', 'native-edit', ['--plan', str(plan)])
        with self.assertRaisesRegex(ValueError, 'Partial apply selection'):
            control.enqueue(self.root, 'native-edit', 'apply', 'fixturefile', '12:1', prepared['revision'], 120,
                            selected_ids=['any'], plan_sha256='a' * 64)
        self.start_server()
        self.claim()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = control.main(['run', '--workspace', str(self.root), '--key', 'native-edit', '--operation', 'apply',
                '--file-key', 'fixturefile', '--page-id', '12:1', '--expected-revision', prepared['revision'], '--no-wait'])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())['state'], 'pending')
        claimed = self.claim()
        self.assertEqual(claimed['key'], 'native-edit')
        self.result(claimed)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = control.main(['run', '--workspace', str(self.root), '--key', 'native-edit', '--operation', 'carousel-present',
                '--file-key', 'fixturefile', '--page-id', '12:1', '--expected-revision', prepared['revision'],
                '--execution-id', 'run-1', '--state-id', 'start', '--no-wait'])
        self.assertEqual(code, 0)
        command = self.claim()
        self.assertEqual(command['operation'], 'carousel-present')
        self.assertEqual(command['viewer_options'], {'execution_id': 'run-1', 'state_id': 'start'})

    def test_missing_server_rejects_before_queue_mutation(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), control.Handler)
        settings = control.config(self.root)
        settings['port'] = server.server_port
        server.server_close()
        workspace.atomic(self.root / 'control.json', workspace.encode(settings))
        before = self.snapshot()
        with contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(control.main(self.run_args('--no-wait')), 2)
        self.assertIn('Control server is not running', error.getvalue())
        self.assertEqual(self.snapshot(), before)



class StartupAdmissionTests(unittest.TestCase):
    def admit(self, report):
        stderr = io.StringIO()
        with patch.object(control.plugin_startup, 'require_current', return_value=report), contextlib.redirect_stderr(stderr):
            control.require_work_current('workspace')
        return stderr.getvalue()

    def test_unverified_release_source_runs_with_a_notice(self):
        notice = self.admit({'status': 'ready-unverified-source', 'codex': {
            'status': 'source-unverified', 'reason': 'offline-auth-or-host-unavailable', 'action': 'Rerun with --strict-source.'}})
        self.assertIn('not checked against its release source (offline-auth-or-host-unavailable)', notice)
        self.assertIn('--strict-source', notice)

    def test_ready_and_canonical_review_stay_silent_and_everything_else_blocks(self):
        self.assertEqual(self.admit({'status': 'ready'}), '')
        self.assertEqual(self.admit({'status': 'review-ready', 'codex': {'upstream': {'provenanceMode': 'canonical-review'}}}), '')
        for report in ({'status': 'blocked'}, {'status': 'review-ready', 'codex': {'upstream': {'provenanceMode': 'canonical-release'}}},
                       {'status': 'ready-unverified'}, {}):
            with self.subTest(report=report), self.assertRaises(control.ControlDiagnostic):
                self.admit(report)

if __name__ == '__main__':
    unittest.main()
