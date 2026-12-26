"""Control plane for design-ops and design-look: classification, durability, recovery, CLI input and bundling."""
import contextlib
import http.server
import io
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import dynamic_plan
import figma_control as control
import figma_workspace as workspace
import local_endpoint
import runtime_limits

FILE, PAGE, SESSION = 'fixturefile', '12:1', 'plugin-session-1'
OVERLAY = {'action': 'place', 'targetFrameId': '12:2'}
OPS = {'ops': [{'op': 'set', 'target': '12:2', 'props': {'name': 'Card'}}]}


def free_port():
    with socket.socket() as probe:
        probe.bind((local_endpoint.BIND_HOST, 0))
        return probe.getsockname()[1]


def make_workspace(base, port):
    root = Path(base).resolve() / 'ws'
    assigned = Path(base) / 'assigned.json'
    assigned.write_text('{"id":"12345"}', encoding='utf-8')
    workspace.init(root, assigned)
    control.enable(root, port, refresh=True)
    return root


class PlanHarness(unittest.TestCase):
    """The control server functions in process, with this test as the plugin."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='dm-design-ops-')
        self.addCleanup(temporary.cleanup)
        self.root = make_workspace(temporary.name, free_port())
        self.runtime = workspace.current(self.root)['runtime']
        self.directory = control.state_dir(self.root)
        self.addCleanup(self.forget)

    def forget(self):
        """What a server restart loses."""
        key = str(self.root)
        control.DYNAMIC_PLANS.pop(key, None)
        control.NATIVE_CLIENTS.pop(key, None)
        getattr(control, 'DYNAMIC_PLANS_ADOPTED', set()).discard(key)

    def submit(self, kind, payload, *, timeout=30, require_session=False):
        envelope = dynamic_plan.issue_plan(
            self.root, kind=kind, file_key=FILE, page_id=PAGE, payload=payload,
            target_kernel_sha256=self.runtime['implementation'], persist=False)
        control.submit_dynamic_plan(self.root, {'action': 'submit', 'envelope': envelope, 'wait': False,
                                                'timeout': timeout, 'require_session': require_session})
        return envelope['plan_id']

    def poll(self, session=SESSION):
        return control.poll(self.root, {'session_id': session, 'file_key': FILE, 'page_id': PAGE, 'runtime': self.runtime})

    def claim(self, kind='device-overlay', payload=OVERLAY, *, session=SESSION, timeout=30):
        plan_id = self.submit(kind, payload, timeout=timeout)
        plan = self.poll(session)['dynamic_plan']
        self.assertEqual(plan['plan_id'], plan_id)
        return plan

    def stop(self):
        self.addCleanup(control.STOPPING.clear)
        return control.accept_stop(mock.Mock(workspace=self.root), {})

    def answer(self, plan, readback, status='ok'):
        return control.result(self.root, {
            'dynamic_plan_id': plan['plan_id'], 'status': status, 'readback_json': json.dumps(readback),
            **{key: plan[key] for key in ('claim_id', 'session_id', 'file_key', 'page_id')}})

    def state(self, plan):
        return control.submit_dynamic_plan(self.root, {'action': 'status', 'plan_id': plan['plan_id']})

    def expire(self, plan):
        with mock.patch.object(control.time, 'time', return_value=time.time() + 60):
            summary = self.state(plan)
        self.assertEqual(summary['state'], 'uncertain')

    def uncertain(self):
        return set(control.uncertainties_for_file(self.directory, FILE))


class ReproducedBugTests(PlanHarness):
    """Each of these failed on 2.4.0."""

    def test_a_stop_waits_for_a_plan_and_then_refuses_new_ones(self):
        plan = self.claim()
        self.assertEqual(self.stop(), {'stopping': False, 'running_operations': 1})
        self.answer(plan, {'ok': True})
        self.assertEqual(self.stop(), {'stopping': True, 'running_operations': 0})
        with self.assertRaisesRegex(control.ControlDiagnostic, 'stopping'):
            self.submit('device-overlay', OVERLAY)

    def test_uncertain_plan_is_listed_and_a_scoped_read_recovers_the_file(self):
        prepared = workspace.prepare(self.root, 'discovery', 'Discovery', 'discover', ['--file-key', FILE, '--page-id', PAGE])
        self.runtime = workspace.current(self.root)['runtime']
        plan = self.claim()
        self.expire(plan)
        rows = control.status(self.root)['uncertain_operations']
        self.assertEqual([(row['id'], row['operation'], row['key']) for row in rows],
                         [(plan['plan_id'], 'dynamic-plan:device-overlay', None)])
        with self.assertRaisesRegex(control.ControlDiagnostic, 'uncertain'):
            self.submit('device-overlay', OVERLAY)
        control.enqueue(self.root, 'discovery', 'read', FILE, PAGE, prepared['revision'], 30)
        read = self.poll()['operation']
        control.result(self.root, {**{key: read[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')},
                                   'status': 'ok', 'readback_json': json.dumps({
                                       'schema': 'draftmaru-graph-native-discovery-v1', 'fileKey': FILE, 'pageId': PAGE,
                                       'allowed_page_ids': [PAGE], 'nodes': [], 'variables': [], 'collections': []})})
        self.assertEqual(control.status(self.root)['uncertain_operations'], [])
        self.claim()

    def test_status_of_a_plan_id_does_not_deny_that_the_plan_ran(self):
        plan = self.claim('design-ops', OPS)
        for state in ('claimed', 'uncertain'):
            with self.subTest(state=state):
                with self.assertRaisesRegex(control.ControlDiagnostic, r'No prepared task.*plan can still have run.*look --reconcile'):
                    control.status(self.root, plan['plan_id'])
            if state == 'claimed':
                self.expire(plan)
        self.assertEqual(self.uncertain(), {plan['plan_id']})

    def test_late_result_settles_an_uncertain_plan(self):
        for status in ('ok', 'error'):
            with self.subTest(status=status):
                plan = self.claim()
                self.expire(plan)
                self.assertEqual(self.uncertain(), {plan['plan_id']})
                with self.assertRaisesRegex(ValueError, 'mismatch'):
                    self.answer({**plan, 'claim_id': '0' * 32}, {'done': True}, status)
                self.assertEqual(self.uncertain(), {plan['plan_id']})
                self.assertEqual(self.answer(plan, {'done': True}, status)['state'], status)
                self.assertEqual(self.uncertain(), set())
                self.assertEqual(self.state(plan)['state'], status)
                self.assertEqual(self.answer(plan, {'done': True}, status)['state'], status, 'a repeated post stays accepted')

    def test_plan_claimed_before_a_restart_is_uncertain_and_its_result_still_counts(self):
        plan = self.claim()
        self.assertEqual(self.uncertain(), set(), 'a running plan is not uncertain yet')
        self.forget()
        self.poll()
        self.assertEqual(self.uncertain(), {plan['plan_id']})
        with self.assertRaisesRegex(control.ControlDiagnostic, 'uncertain'):
            self.submit('device-overlay', OVERLAY)
        self.assertEqual(self.answer(plan, {'done': True})['state'], 'ok')
        self.assertEqual(self.uncertain(), set())
        self.forget()
        self.poll()
        self.assertEqual(self.uncertain(), set(), 'a settled plan leaves nothing behind')

    def test_poll_that_finds_an_expired_write_does_not_deadlock(self):
        plan = self.claim(timeout=0.1)
        time.sleep(0.15)
        done = threading.Thread(target=self.poll, daemon=True)
        done.start()
        done.join(10)
        self.assertFalse(done.is_alive(), 'the poll waited for the workspace lock that it holds itself')
        self.assertEqual(self.uncertain(), {plan['plan_id']})


class ServerProcessTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='dm-serve-')
        self.addCleanup(temporary.cleanup)
        self.port = free_port()
        self.root = make_workspace(temporary.name, self.port)
        self.runtime = workspace.current(self.root)['runtime']
        self.token = control.config(self.root)['token']
        self.polls = 0

    def serve(self):
        server = subprocess.Popen([sys.executable, '-B', str(ROOT / 'tools/figma_control.py'), 'serve', '--workspace', str(self.root)],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        self.assertTrue(json.loads(server.stdout.readline())['serving'])
        return server

    def post(self, route, body):
        reply = local_endpoint.post_json(self.port, self.token, route, body, limit=1 << 24, timeout=30)
        return reply.status, json.loads(reply.body)

    def poll(self, **extra):
        status, body = self.post('/control/poll', {'session_id': SESSION, 'file_key': FILE, 'page_id': PAGE,
                                                   'runtime': self.runtime, **extra})
        self.assertEqual(status, 200, body)
        return body

    def test_the_waiting_poll_of_a_closed_window_does_not_take_the_next_command(self):
        """Reopening the plugin right before a command sent that command to the window that was gone."""
        import http.client
        self.serve()
        closed = http.client.HTTPConnection(local_endpoint.BIND_HOST, self.port, timeout=10)
        closed.request('POST', '/control/poll', json.dumps({'session_id': 'closed-window', 'file_key': FILE, 'page_id': PAGE,
                                                            'runtime': self.runtime, 'hold_id': 'c' * 32}),
                       {'Host': local_endpoint.host_header(self.port), 'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'})
        time.sleep(.3)
        closed.close()
        self.poll()
        envelope = dynamic_plan.issue_plan(self.root, kind='device-overlay', file_key=FILE, page_id=PAGE, payload=OVERLAY,
                                           target_kernel_sha256=self.runtime['implementation'], token=self.token, persist=False)
        status, body = self.post(local_endpoint.DYNAMIC_PLAN_ROUTE, {'action': 'submit', 'envelope': envelope, 'wait': False, 'timeout': 30, 'require_session': True})
        self.assertEqual(status, 200, body)
        time.sleep(.3)
        self.assertEqual((self.poll().get('dynamic_plan') or {}).get('plan_id'), envelope['plan_id'])

    def test_first_plan_run_after_a_fresh_serve_succeeds(self):
        self.serve()
        self.poll()
        stop, failures = threading.Event(), []

        def plugin():
            try:
                while not stop.is_set():
                    self.polls += 1
                    plan = self.poll(hold_id=f'{self.polls:032x}').get('dynamic_plan')
                    if plan:
                        status, body = self.post('/control/result', {
                            'dynamic_plan_id': plan['plan_id'], 'status': 'ok', 'readback_json': '{"nodes":[]}',
                            **{key: plan[key] for key in ('claim_id', 'session_id', 'file_key', 'page_id')}})
                        self.assertEqual(status, 200, body)
            except Exception as error:  # reported by the test thread
                failures.append(repr(error))

        thread = threading.Thread(target=plugin, daemon=True)
        thread.start()
        try:
            run = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/figma_control.py'), 'plan-run', '--workspace', str(self.root),
                                  '--kind', 'fast-read', '--file-key', FILE, '--page-id', PAGE], capture_output=True, text=True, timeout=60)
        finally:
            stop.set()
            thread.join(10)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)['state'], 'ok')
        self.assertEqual(failures, [])

    def test_a_running_server_stops_without_the_identity_file_and_through_a_symlink(self):
        def run(command, path):
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/figma_control.py'), command, '--workspace', str(path)],
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)['state']

        link = self.root.with_name('link')
        link.symlink_to(self.root)
        self.serve()
        self.assertEqual(run('stop', link), 'stopped')
        self.serve()
        (self.root / 'identity.json').rename(self.root.with_name('identity.json'))
        self.assertEqual(run('status', self.root), 'idle')
        self.assertEqual(run('stop', self.root), 'stopped')

    def test_endpoint_checks_and_a_token_that_is_never_printed(self):
        import http.client
        server = subprocess.Popen([sys.executable, '-B', str(ROOT / 'tools/figma_control.py'), 'serve', '--workspace', str(self.root)],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        printed = server.stdout.readline()
        host = local_endpoint.host_header(self.port)
        good = {'Host': host, 'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'}

        def status(**changes):
            connection = http.client.HTTPConnection(local_endpoint.BIND_HOST, self.port, timeout=10)
            connection.request('POST', local_endpoint.DYNAMIC_PLAN_ROUTE, b'{"action":"status","plan_id":"' + b'a' * 32 + b'"}',
                               {key: value for key, value in {**good, **changes}.items() if value is not None})
            reply = connection.getresponse()
            body = reply.read().decode()
            connection.close()
            self.assertNotIn(self.token, body)
            return reply.status

        self.assertEqual(status(), 200)
        for changes in ({'Host': 'evil.example'}, {'Host': f'evil.example:{self.port}'}, {'Origin': 'https://evil.example'},
                        {'Authorization': None}, {'Authorization': 'Bearer ' + '0' * 64}, {'Authorization': self.token}):
            with self.subTest(changes=list(changes.items())[0][0]):
                self.assertEqual(status(**changes), 403)
        for arguments in (['--payload-json', '{'], ['--payload-json', '{"list":["pages"]}'], ['--payload-json', '{"list":["pages"]}', '--file-key', FILE, '--page-id', PAGE]):
            run = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/figma_control.py'), 'plan-run', '--workspace', str(self.root),
                                  '--kind', 'design-look', *arguments], capture_output=True, text=True, timeout=60)
            self.assertEqual(run.returncode, 2)
            printed += run.stdout + run.stderr
        server.terminate()
        printed += server.stdout.read()
        server.stdout.close()
        self.assertNotIn(self.token, printed)
        logged = [path for path in self.root.rglob('*') if path.is_file() and self.token.encode() in path.read_bytes()]
        self.assertLessEqual({path.name for path in logged}, {'control.json', 'code.js'}, 'only the config and the plugin hold the token')

    def test_stopped_command_leaves_its_applied_batch_in_the_status(self):
        self.serve()
        self.poll()
        run = subprocess.Popen([sys.executable, '-B', str(ROOT / 'tools/figma_control.py'), 'plan-run', '--workspace', str(self.root), '--kind',
                                'design-ops', '--file-key', FILE, '--page-id', PAGE, '--payload-json', json.dumps(OPS)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        self.addCleanup(run.stderr.close)
        plan = None
        while plan is None:
            plan = self.poll().get('dynamic_plan')
        run.kill()
        run.wait()
        self.assertIn(plan['plan_id'], run.stderr.read())
        status, body = self.post('/control/result', {
            'dynamic_plan_id': plan['plan_id'], 'status': 'ok', 'readback_json': '{"status":"applied","renders":[{"id":"12:2","base64":"AAAA"}]}',
            **{key: plan[key] for key in ('claim_id', 'session_id', 'file_key', 'page_id')}})
        self.assertEqual(status, 200, body)
        row, = control.status(self.root)['unreported_plans']
        self.assertEqual((row['id'], json.loads(Path(row['readback']).read_text())['renders'][0]['base64']), (plan['plan_id'], 'AAAA'))

    def test_killed_server_reports_the_claimed_write_when_it_starts_again(self):
        first = self.serve()
        self.poll()
        envelope = dynamic_plan.issue_plan(self.root, kind='device-overlay', file_key=FILE, page_id=PAGE, payload=OVERLAY,
                                           target_kernel_sha256=self.runtime['implementation'], persist=False)
        status, body = self.post(local_endpoint.DYNAMIC_PLAN_ROUTE, {'action': 'submit', 'envelope': envelope, 'wait': False})
        self.assertEqual(status, 200, body)
        plan = self.poll()['dynamic_plan']
        first.send_signal(signal.SIGKILL)
        first.wait()
        self.serve()
        self.assertEqual([row['id'] for row in control.status(self.root)['uncertain_operations']], [plan['plan_id']])
        status, body = self.post('/control/result', {
            'dynamic_plan_id': plan['plan_id'], 'status': 'ok', 'readback_json': '{"done":true}',
            **{key: plan[key] for key in ('claim_id', 'session_id', 'file_key', 'page_id')}})
        self.assertEqual((status, body.get('state')), (200, 'ok'))
        self.assertEqual(control.status(self.root)['uncertain_operations'], [])


class ClassificationTests(unittest.TestCase):
    def test_every_kind_is_classified_and_the_bridge_agrees(self):
        self.assertEqual(set(dynamic_plan.KIND_ACCESS.values()), {'read', 'mutating'})
        self.assertEqual(control._DYNAMIC_PLAN_KINDS, tuple(dynamic_plan.KIND_ACCESS))
        cases = [{'kind': kind, 'payload': {}} for kind in (*dynamic_plan.KIND_ACCESS, 'unlisted-kind', 'toString')]
        cases += [{'kind': 'design-ops', 'payload': {'dryRun': value}} for value in (True, False, 'yes')]
        cases += [{'kind': 'device-overlay', 'payload': {'action': action}}
                  for action in (*sorted(dynamic_plan.OVERLAY_READ_ACTIONS), 'place', 'toggle', 'clear', 'unlisted-action')]
        script = ('const fs=require("fs"),vm=require("vm");const env=vm.createContext({});'
                  'vm.runInContext(fs.readFileSync(process.argv[1],"utf8"),env);env.cases=JSON.parse(process.argv[2]);'
                  'console.log(vm.runInContext("JSON.stringify([CONTROL_PLAN_ACCESS,cases.map(controlPlanMutates)])",env));')
        out = subprocess.run(['node', '-e', script, str(ROOT / 'figma-bridge/workspace_control.js'), json.dumps(cases)],
                             capture_output=True, text=True, check=True).stdout
        table, mutates = json.loads(out)
        self.assertEqual(table, dict(dynamic_plan.KIND_ACCESS))
        self.assertEqual(mutates, [control._is_mutating_dynamic_plan(case) for case in cases])
        self.assertEqual([case['payload'] for case, writes in zip(cases, mutates) if case['kind'] == 'design-ops' and not writes], [{'dryRun': True}])
        writes = {case['kind'] for case, writes in zip(cases, mutates) if writes}
        self.assertEqual(writes, {'device-overlay', 'design-ops', 'unlisted-kind', 'toString'})

    def test_payload_shape_and_limits(self):
        limits = runtime_limits.LIMITS['designOps']
        accept = dynamic_plan.validate_kind_payload
        accept('design-ops', {**OPS, 'assets': {'hero': {'kind': 'image', 'base64': 'AAAA'}}, 'dryRun': True,
                              'render': [{'target': 'card', 'format': 'PNG'}], 'inspect': True})
        accept('design-ops', {'ops': OPS['ops'] * limits['maxOps']})
        for payload in ({'render': [{'target': '12:2'}]}, {'inspect': {'targets': ['12:2'], 'depth': 2}},
                        {'reconcile': 'a' * 32}, {'list': ['styles', 'fonts:Inter']}):
            accept('design-look', payload)
        too_big = 'A' * (limits['maxAssetBytes'] * 4 // 3 + 8)
        for payload in ({}, {'ops': []}, {'ops': [{}]}, {'ops': ['set']}, {'ops': OPS['ops'] * (limits['maxOps'] + 1)},
                        {**OPS, 'other': 1}, {'ops': [{'op': 'set', 'targets': ['1:2'] * (limits['maxTargetsPerOp'] + 1)}]},
                        {**OPS, 'render': [{'target': '1:2'}] * (limits['maxRenders'] + 1)}, {**OPS, 'render': [{}]},
                        {**OPS, 'inspect': 1}, {**OPS, 'dryRun': 'yes'}, {**OPS, 'assets': []},
                        {**OPS, 'assets': {'a': {'kind': 'image', 'base64': too_big}}},
                        {**OPS, 'assets': {'a': {'kind': 'audio', 'base64': 'AAAA'}}}):
            with self.subTest(payload=str(payload)[:80]), self.assertRaises(ValueError):
                accept('design-ops', payload)
        for payload in ({}, {'ops': []}, {'reconcile': 'nope'}, {'list': [1]}, {'list': 'styles'}, {'inspect': {'depth': 1}}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                accept('design-look', payload)


class BundleTests(PlanHarness):
    def test_published_plugin_carries_the_contract_limits_and_executor_in_order(self):
        generation = workspace.current(self.root)['generation']
        code_path = self.root / '.generations' / generation / 'code.js'
        code = code_path.read_text(encoding='utf-8')
        order = ['const DESIGN_OPS_CONTRACT = ', 'const DESIGN_OPS_LIMITS = ']
        order += [(ROOT / 'figma-bridge' / name).read_text(encoding='utf-8') for name in (
            'native_fast_read.js', 'design_ops_values.js', 'design_ops_nodes.js', 'design_ops_library.js', 'design_ops_look.js',
            'design_ops_rollback.js', 'design_ops.js', 'device_overlay.js', 'workspace_control.js')]
        offsets = [code.index(part) for part in order]
        self.assertEqual(offsets, sorted(offsets))
        for name, expected in (
                ('DESIGN_OPS_CONTRACT', workspace._plugin_design_contract()),
                ('DESIGN_OPS_LIMITS', dict(runtime_limits.LIMITS['designOps']))):
            line = next(line for line in code.splitlines() if line.startswith(f'const {name} = '))
            self.assertEqual(json.loads(line.partition(' = ')[2].removesuffix(';')), expected)
        # Compiling the whole file also proves that no executor name collides with the shared scope.
        script = 'const fs=require("fs"),vm=require("vm");new vm.Script(fs.readFileSync(process.argv[1],"utf8"));'
        check = subprocess.run(['node', '-e', script, str(code_path)], capture_output=True, text=True)
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_injected_contract_drops_only_what_the_plugin_never_reads(self):
        full, sent = json.loads((ROOT / 'library/design-ops/contract.json').read_bytes()), workspace._plugin_design_contract()
        self.assertEqual(set(full) - set(sent), workspace._DESIGN_CONTRACT_DOCS & set(full))
        dropped = {key for table in ('ops', 'props', 'styleProps') for name, row in full[table].items()
                   for key in set(row) - set(sent[table][name])}
        self.assertLessEqual({'api', 'note'}, dropped)
        self.assertLessEqual(dropped, workspace._DESIGN_CONTRACT_ROW_DOCS)
        bridge = '\n'.join(path.read_text(encoding='utf-8') for path in (ROOT / 'figma-bridge').glob('design_ops*.js'))
        self.assertEqual([key for key in sorted(workspace._DESIGN_CONTRACT_ROW_DOCS) if re.search(rf'\.{key}\b', bridge)], [])
        self.assertEqual([key for key in sorted(workspace._DESIGN_CONTRACT_DOCS)
                          if re.search(rf'(DESIGN_OPS_CONTRACT|contract)\.{key}\b', bridge)], [])

    def test_executor_and_contract_are_part_of_the_trusted_source_digest(self):
        tracked = {name for folder in ('figma-bridge', 'library') for name, _ in workspace._source_files(folder, workspace._TRUSTED_IGNORED)}
        self.assertLessEqual({'library/design-ops/contract.json', *(f'figma-bridge/design_ops{part}.js' for part in (
            '', '_values', '_nodes', '_library', '_look'))}, tracked)


class DesignPlanTests(PlanHarness):
    def look(self, target, status, *, session=SESSION, plan_id=None):
        plan = self.claim('design-look', {'reconcile': target}, session=session)
        self.answer(plan, {'status': 'looked', 'receipt': {'plan_id': plan_id or target, 'status': status}})
        return self.state(plan)

    def test_timed_out_batch_blocks_writes_until_its_receipt_is_read(self):
        plan = self.claim('design-ops', OPS)
        self.expire(plan)
        with self.assertRaisesRegex(control.ControlDiagnostic, plan['plan_id']):
            self.submit('design-ops', OPS)
        row = control.status(self.root)['uncertain_operations'][0]
        self.assertEqual(row['reconcile'], {'kind': 'design-look', 'payload': {'reconcile': plan['plan_id']}})
        self.look(plan['plan_id'], 'applied', plan_id='b' * 32)
        self.look(plan['plan_id'], 'no-such-status')
        self.assertEqual(self.uncertain(), {plan['plan_id']}, 'only a known outcome of that exact plan counts')
        self.assertEqual(self.look(plan['plan_id'], 'applied')['reconciled'], plan['plan_id'])
        self.assertEqual(self.uncertain(), set())
        self.claim('design-ops', OPS)

    def test_open_receipt_from_another_session_counts_only_after_the_plan_expires(self):
        for status in ('absent', 'running'):
            with self.subTest(status=status):
                plan = self.claim('design-ops', OPS)
                self.expire(plan)
                self.look(plan['plan_id'], status, session='plugin-session-2')
                self.assertEqual(self.uncertain(), {plan['plan_id']})
                self.look(plan['plan_id'], status)
                self.assertEqual(self.uncertain(), set())
                plan = self.claim('design-ops', OPS)
                self.expire(plan)
                entries = json.loads((self.directory / 'uncertainty.json').read_text())
                entries['operations'][plan['plan_id']]['expires_at'] = time.time() - 1
                workspace.atomic(self.directory / 'uncertainty.json', workspace.encode(entries))
                self.look(plan['plan_id'], status, session='plugin-session-2')
                self.assertEqual(self.uncertain(), set())

    def test_absent_receipt_does_not_clear_a_kind_that_writes_no_receipts(self):
        plan = self.claim()
        self.expire(plan)
        self.look(plan['plan_id'], 'absent')
        self.assertEqual(self.uncertain(), {plan['plan_id']})

    def test_unwritable_claim_marker_keeps_the_plan_queued(self):
        self.submit('design-ops', OPS)
        with mock.patch.object(control, '_save_plan_entries', side_effect=OSError('disk full')), self.assertRaises(OSError):
            self.poll()
        self.assertIsNotNone(self.poll().get('dynamic_plan'))

    def test_timed_out_batch_still_blocks_writes_when_the_disk_was_full_at_the_timeout(self):
        plan = self.claim('design-ops', OPS)
        with mock.patch.object(workspace, 'atomic', side_effect=OSError('disk full')), self.assertRaises(OSError):
            self.expire(plan)
        with mock.patch.object(control.time, 'time', return_value=time.time() + 60), \
                self.assertRaisesRegex(control.ControlDiagnostic, 'remains uncertain'):
            self.submit('design-ops', OPS)
        self.assertEqual(self.uncertain(), {plan['plan_id']})

    def test_running_claim_admits_the_next_plan_after_the_session_looks_silent(self):
        self.claim('design-ops', OPS, timeout=60)
        with control.NATIVE_SESSIONS_LOCK:
            for entry in (control.NATIVE_CLIENTS[str(self.root)], control.NATIVE_SESSIONS[(str(self.root), SESSION)]):
                entry['seen_at'] -= 30
        self.submit('design-look', {'list': ['pages']}, require_session=True)
        control.DYNAMIC_PLANS[str(self.root)].clear()
        with self.assertRaises(control.ReadinessError):
            self.submit('design-look', {'list': ['pages']}, require_session=True)

    def silence(self, seconds):
        """Age every heartbeat, as a plugin that runs a long batch does."""
        for table in (control.NATIVE_CLIENTS, control.NATIVE_SESSIONS):
            for key, entry in table.items():
                if str(self.root) in (key, key[0]):
                    entry['seen_at'] -= seconds
        state = control.RELAY_STATES[str(self.root)]
        for entry in (*state['sessions'].values(), state['context']):
            entry['seen_at'] -= seconds

    def test_busy_session_stays_listed_and_targetable_during_a_long_batch(self):
        context = {'session_id': SESSION, 'file_key': FILE, 'page_id': PAGE, 'user_id': None, 'selection': []}
        poll = {'session_id': SESSION, 'file_key': FILE, 'page_id': PAGE, 'runtime': self.runtime, 'relay': {'context': context}}
        control.poll(self.root, poll)
        plan = self.claim('design-ops', OPS, timeout=60)
        self.silence(200)  # past the heartbeat limit and past session retention
        row, = control.relay_command(self.root, {'action': 'sessions'})['sessions']
        self.assertEqual((row['busy'], row['running_plan']['plan_id'], row['running_plan']['kind'], row['native_status']),
                         (True, plan['plan_id'], 'design-ops', 'current-self-reported'))
        self.assertGreater(row['last_poll_age_seconds'], 100, 'the real silence stays visible')
        self.assertTrue(control._live_metrics_state(self.root)['plugin_online'])

        sent = []
        with (mock.patch.object(control, 'relay_request', side_effect=lambda root, action: control.relay_command(root, {'action': action})),
              mock.patch.object(control, 'run_dynamic_plan', side_effect=lambda _root, **kwargs: sent.append(kwargs) or {'state': 'ok'}),
              contextlib.redirect_stdout(io.StringIO())):
            control.main(['plan-run', '--workspace', str(self.root), '--kind', 'design-look', '--payload-json', '{"list":["pages"]}'])
        self.assertEqual([(call['file_key'], call['page_id']) for call in sent], [(FILE, PAGE)])

        self.answer(plan, {'status': 'applied'})
        self.state(plan)
        row, = control.relay_command(self.root, {'action': 'sessions'})['sessions']
        self.assertEqual((row['busy'], row['running_plan']), (False, None))
        control.poll(self.root, poll)
        plan = self.claim('design-ops', OPS, timeout=60)
        self.silence(200)
        control.DYNAMIC_PLANS[str(self.root)][plan['plan_id']]['deadline'] = time.time() - 1
        self.assertEqual(control.relay_command(self.root, {'action': 'sessions'})['sessions'], [], 'a plan past its deadline proves nothing')

    def test_held_poll_picks_up_a_queued_plan_at_once(self):
        self.poll()
        waits = []
        for index in range(5):
            got = {}
            held = threading.Thread(target=lambda: got.update(control.poll(self.root, {
                'session_id': SESSION, 'file_key': FILE, 'page_id': PAGE, 'runtime': self.runtime, 'hold_id': f'{index:032x}'})))
            held.start()
            time.sleep(0.15)
            self.submit('design-look', {'list': ['pages']})
            held.join(30)
            record = control.DYNAMIC_PLANS[str(self.root)][got['dynamic_plan']['plan_id']]
            waits.append(record['claimed_at'] - record['created_at'])
        self.assertLess(sorted(waits)[2], control.POLL_HOLD_SECONDS / 4, waits)

    def test_readback_keeps_undelivered_renders_only(self):
        render = {'name': 'card', 'id': '12:2', 'format': 'PNG', 'width': 4, 'height': 4, 'bytes': 3, 'base64': 'AAAA'}
        plan = self.claim('design-look', {'render': [{'target': '12:2'}]})
        self.answer(plan, {'status': 'looked', 'renders': [render]})
        stored = json.loads(Path(self.state(plan)['readback']).read_text())
        self.assertEqual(stored['renders'], [render], 'nobody waited, so the file is the only copy')

        out = {}
        envelope = dynamic_plan.issue_plan(self.root, kind='design-look', file_key=FILE, page_id=PAGE, payload={'list': ['pages']},
                                           target_kernel_sha256=self.runtime['implementation'], persist=False)
        waiter = threading.Thread(target=lambda: out.update(control.submit_dynamic_plan(self.root, {
            'action': 'submit', 'envelope': envelope, 'wait': True, 'timeout': 30})))
        waiter.start()
        plan = None
        while plan is None:
            plan = self.poll().get('dynamic_plan')
        self.answer(plan, {'status': 'looked', 'renders': [render]})
        waiter.join(30)
        self.assertEqual(out['result']['renders'], [render])
        stored = json.loads(Path(out['readback']).read_text())
        self.assertEqual(stored['renders'], [{**render, 'base64': None}])
        self.assertEqual((stored['fileKey'], stored['pageId']), (FILE, PAGE))

    def test_finished_plans_release_their_ops_and_older_results(self):
        with mock.patch.object(control, '_MAX_DYNAMIC_PLAN_RESULTS', 1):
            plans = []
            for _ in range(3):
                plans.append(self.claim('design-ops', {**OPS, 'dryRun': True}))
                self.answer(plans[-1], {'status': 'checked'})
            self.submit('design-look', {'list': ['pages']})
        records = control.DYNAMIC_PLANS[str(self.root)]
        self.assertEqual([records[plan['plan_id']]['result'] for plan in plans], [None, None, {'status': 'checked'}])
        self.assertEqual(records[plans[0]['plan_id']]['envelope']['payload'], {'dryRun': True})
        self.assertEqual(json.loads(Path(self.state(plans[0])['readback']).read_text())['status'], 'checked')

    def test_largest_admitted_payload_fits_the_plugin_reply_limit(self):
        op = {'op': 'set', 'target': '12:3', 'props': {'fills': [{'type': 'SOLID', 'color': {'r': 0.1, 'g': 0.2, 'b': 0.3}}] * 60}}
        payload = {'ops': [op] * 2000}
        size = len(dynamic_plan._canonical_json(payload))
        self.assertGreater(size, 5_000_000)
        self.submit('design-ops', payload)
        plan = self.poll()
        handler = type('Capture', (control._HandlerMixin,), {'headers': {}, 'send_response': lambda *_: None,
                                                             'send_header': lambda *_: None, 'end_headers': lambda *_: None})()
        handler.wfile = io.BytesIO()
        handler.reply(200, plan)
        ceiling = runtime_limits.LIMITS['dynamicPlan']['maxPayloadBytes']
        overhead = len(handler.wfile.getvalue()) - size
        self.assertLess(ceiling + overhead, control.TRANSPORT['replyBytes'])

    def test_timeouts_follow_the_kind_and_long_waits_get_long_plans(self):
        limits = runtime_limits.LIMITS
        sent = []

        def post(_port, _token, _route, body, **_kwargs):
            sent.append(body)
            return local_endpoint.Reply(200, b'{"state":"ok"}', None)

        with mock.patch.object(local_endpoint, 'post_json', side_effect=post):
            for kind, payload, timeout in (('design-ops', OPS, None), ('fast-read', {}, None), ('design-ops', OPS, 900)):
                control.run_dynamic_plan(self.root, kind=kind, file_key=FILE, page_id=PAGE, payload=payload, timeout=timeout)
        self.assertEqual([body['timeout'] for body in sent],
                         [limits['designOps']['defaultTimeoutSeconds'], local_endpoint.timeout_seconds('serverRead'), 900])
        ttl = [round(body['envelope']['expires_at'] - body['envelope']['issued_at']) for body in sent]
        self.assertEqual(ttl, [limits['dynamicPlan']['defaultTtlSeconds']] * 2 + [900])


class LostAnswerTests(PlanHarness):
    """A batch can finish while nobody waits for it."""

    def applied_unnoticed(self):
        plan = self.claim('design-ops', OPS)
        self.answer(plan, {'status': 'applied', 'renders': [{'id': '12:2', 'base64': 'AAAA'}]})
        return plan

    def test_unnoticed_batch_is_listed_and_not_drawn_twice_until_somebody_reads_it(self):
        plan = self.applied_unnoticed()
        row, = control.status(self.root)['unreported_plans']
        self.assertEqual((row['id'], row['file_key'], row['page_id'], row['status']), (plan['plan_id'], FILE, PAGE, 'applied'))
        self.assertEqual(json.loads(Path(row['readback']).read_text())['renders'][0]['base64'], 'AAAA')
        with self.assertRaisesRegex(control.ControlDiagnostic, plan['plan_id']):
            self.submit('design-ops', OPS)
        self.submit('design-ops', {'ops': [{'op': 'delete', 'target': '12:2'}]})
        self.forget()
        self.assertEqual(len(control.status(self.root)['unreported_plans']), 1, 'a restart keeps it')
        self.answer(self.claim('design-look', row['reconcile']['payload']), {'status': 'looked', 'receipt': {'plan_id': plan['plan_id'], 'status': 'applied'}})
        self.assertEqual(len(control.status(self.root)['unreported_plans']), 1, 'nobody read this answer either')
        self.wait_for('design-look', row['reconcile']['payload'], {'status': 'looked', 'receipt': {'plan_id': plan['plan_id'], 'status': 'applied'}})
        self.assertEqual(control.status(self.root)['unreported_plans'], [])
        self.claim('design-ops', OPS)

    def wait_for(self, kind, payload, readback, **options):
        """Submit as a command that waits, answer as the plugin, and return what the command gets."""
        envelope = dynamic_plan.issue_plan(self.root, kind=kind, file_key=FILE, page_id=PAGE, payload=payload,
                                           target_kernel_sha256=self.runtime['implementation'], persist=False)
        out = {}
        waiter = threading.Thread(target=lambda: out.update(control.submit_dynamic_plan(
            self.root, {'action': 'submit', 'envelope': envelope, 'timeout': 30}, **options)))
        waiter.start()
        plan = None
        while plan is None and waiter.is_alive():
            plan = self.poll().get('dynamic_plan')
        if plan:
            self.answer(plan, readback)
        waiter.join(30)
        return out

    def test_reported_or_harmless_batches_are_not_listed(self):
        self.wait_for('design-ops', OPS, {'status': 'applied'})
        for status in ('rolled-back', 'rejected'):
            self.answer(self.claim('design-ops', OPS), {'status': status})
        self.answer(self.claim('design-ops', {**OPS, 'dryRun': True}), {'status': 'checked'})
        plan = self.applied_unnoticed()
        self.assertEqual(self.state(plan)['result']['status'], 'applied')
        self.assertEqual(control.status(self.root)['unreported_plans'], [])

    def test_late_answer_after_the_command_gave_up_is_listed(self):
        plan = self.claim('design-ops', OPS)
        self.expire(plan)
        self.answer(plan, {'status': 'applied'})
        self.assertEqual(self.uncertain(), set())
        self.assertEqual([row['id'] for row in control.status(self.root)['unreported_plans']], [plan['plan_id']])

    def test_command_that_stops_before_the_plugin_takes_the_batch_withdraws_it(self):
        envelope = dynamic_plan.issue_plan(self.root, kind='design-ops', file_key=FILE, page_id=PAGE, payload=OPS,
                                           target_kernel_sha256=self.runtime['implementation'], persist=False)
        out = control.submit_dynamic_plan(self.root, {'action': 'submit', 'envelope': envelope, 'timeout': 30}, caller_alive=lambda: False)
        self.assertEqual(out['state'], 'expired')
        self.assertIsNone(self.poll().get('dynamic_plan'))

    def test_broken_connection_is_uncertain_and_a_refused_one_is_not(self):
        errors = io.StringIO()
        with mock.patch.object(local_endpoint, 'post_json', side_effect=ConnectionResetError()), contextlib.redirect_stderr(errors):
            reply = control.run_dynamic_plan(self.root, kind='design-ops', file_key=FILE, page_id=PAGE, payload=OPS)
        self.assertEqual(reply['state'], 'uncertain')
        self.assertIn(reply['plan_id'], errors.getvalue())
        for error, payload in ((ConnectionRefusedError(), OPS), (ConnectionResetError(), {**OPS, 'dryRun': True})):
            with (mock.patch.object(local_endpoint, 'post_json', side_effect=error), contextlib.redirect_stderr(io.StringIO()),
                  self.assertRaises(control.ReadinessError)):
                control.run_dynamic_plan(self.root, kind='design-ops', file_key=FILE, page_id=PAGE, payload=payload)

    def test_dry_run_without_an_answer_blocks_nothing(self):
        plan = self.claim('design-ops', {**OPS, 'dryRun': True})
        with mock.patch.object(control.time, 'time', return_value=time.time() + 60):
            self.assertEqual(self.state(plan)['state'], 'expired')
        self.assertEqual((self.uncertain(), control._plan_claims(self.directory)), (set(), {}))
        self.claim('design-ops', OPS)

    def test_a_read_that_the_panel_took_and_never_answered_says_to_reopen_the_panel(self):
        for kind, payload in (('design-look', {'list': ['pages']}), ('design-ops', {**OPS, 'dryRun': True})):
            for taken, message in ((True, 'Figma picked the request up and did not answer in time.*Close and reopen the Draftmaru panel.*--timeout'), (False, '^Dynamic plan expired$')):
                with self.subTest(kind, taken=taken):
                    plan = self.claim(kind, payload) if taken else {'plan_id': self.submit(kind, payload)}
                    with mock.patch.object(control.time, 'time', return_value=time.time() + 60):
                        summary = self.state(plan)
                    self.assertEqual((summary['state'], self.uncertain()), ('expired', set()))
                    self.assertRegex(summary['error'], message)


class OtherPageAndWindowTests(PlanHarness):
    OTHER = '77:1'

    def on_page(self, page, kind, payload):
        envelope = dynamic_plan.issue_plan(self.root, kind=kind, file_key=FILE, page_id=page, payload=payload,
                                           target_kernel_sha256=self.runtime['implementation'], persist=False)
        control.submit_dynamic_plan(self.root, {'action': 'submit', 'envelope': envelope, 'wait': False})
        return control.poll(self.root, {'session_id': SESSION, 'file_key': FILE, 'page_id': page, 'runtime': self.runtime})['dynamic_plan']

    def outlive(self, plan):
        """Move the signed expiry of an uncertain plan into the past."""
        entries = json.loads((self.directory / 'uncertainty.json').read_text())
        entries['operations'][plan['plan_id']]['expires_at'] = time.time() - 1
        workspace.atomic(self.directory / 'uncertainty.json', workspace.encode(entries))

    def test_recovery_names_the_page_of_the_batch_and_refuses_another_page(self):
        plan = self.claim('design-ops', OPS)
        self.expire(plan)
        with self.assertRaisesRegex(control.ControlDiagnostic, f'Open page {PAGE} in Figma'):
            self.on_page(self.OTHER, 'design-ops', OPS)
        with self.assertRaisesRegex(control.ControlDiagnostic, f'ran on page {PAGE}'):
            self.on_page(self.OTHER, 'design-look', {'reconcile': plan['plan_id']})

    def test_list_of_pages_without_the_page_of_an_expired_batch_opens_the_file(self):
        plan = self.claim('design-ops', OPS)
        self.expire(plan)
        pages = [{'id': self.OTHER, 'name': 'New'}]

        def look(rows):
            read = self.on_page(self.OTHER, 'design-look', {'list': ['pages']})
            self.answer(read, {'status': 'looked', 'lists': {'pages': rows}})
            return self.state(read)

        look(pages)
        self.assertEqual(self.uncertain(), {plan['plan_id']}, 'another window can still run it until it expires')
        self.outlive(plan)
        look([*pages, {'id': PAGE, 'name': 'Old'}])
        self.assertEqual(self.uncertain(), {plan['plan_id']}, 'the page is there, so its receipt can be read')
        self.assertEqual(look(pages)['page_deleted'], [plan['plan_id']])
        self.assertEqual(self.uncertain(), set())

    def test_two_windows_never_write_one_file_at_once(self):
        first = self.claim('design-ops', OPS)
        second = self.submit('design-ops', {'ops': [{'op': 'delete', 'target': '12:9'}]})
        self.assertIsNone(self.poll('plugin-session-2').get('dynamic_plan'))
        with self.assertRaisesRegex(control.ControlDiagnostic, 'Another write is running'):
            control._claim_direct_plan(self.root, {'plan_id': 'b' * 32, 'file_key': FILE}, 'plugin-session-2')
        got = {}
        held = threading.Thread(target=lambda: got.update(control.poll(self.root, {
            'session_id': 'plugin-session-2', 'file_key': FILE, 'page_id': PAGE, 'runtime': self.runtime, 'hold_id': 'e' * 32})))
        held.start()
        time.sleep(0.15)
        self.answer(first, {'status': 'rolled-back'})
        held.join(30)
        self.assertEqual(got['dynamic_plan']['plan_id'], second, 'the waiting window starts as soon as the other one is done')

    def test_read_from_another_window_does_not_clear_a_batch_that_can_still_run(self):
        prepared = workspace.prepare(self.root, 'discovery', 'Discovery', 'discover', ['--file-key', FILE, '--page-id', PAGE])
        self.runtime = workspace.current(self.root)['runtime']
        plan = self.claim('design-ops', OPS)
        self.expire(plan)

        def read(session):
            control.enqueue(self.root, 'discovery', 'read', FILE, PAGE, prepared['revision'], 30)
            request = self.poll(session)['operation']
            control.result(self.root, {**{key: request[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')},
                                       'status': 'ok', 'readback_json': json.dumps({
                                           'schema': 'draftmaru-graph-native-discovery-v1', 'fileKey': FILE, 'pageId': PAGE,
                                           'allowed_page_ids': [PAGE], 'nodes': [], 'variables': [], 'collections': []})})

        read('plugin-session-2')
        self.assertEqual(self.uncertain(), {plan['plan_id']})
        self.outlive(plan)
        read('plugin-session-2')
        self.assertEqual(self.uncertain(), set())


class UpgradeTests(PlanHarness):
    """The install was updated, but the workspace, the server or the plugin is still the old one."""

    def refused(self, reply, probe=('none', None)):
        with (mock.patch.object(local_endpoint, 'post_json', return_value=local_endpoint.Reply(409, json.dumps(reply).encode(), None)),
              mock.patch.object(local_endpoint, 'probe_port_listener', return_value=probe), contextlib.redirect_stderr(io.StringIO()),
              self.assertRaises(control.ReadinessError) as raised):
            control.run_dynamic_plan(self.root, kind='design-ops', file_key=FILE, page_id=PAGE, payload=OPS)
        return str(raised.exception)

    def test_failure_names_the_part_that_is_old(self):
        opaque = {'error': 'Control request rejected; inspect private operation status'}
        self.assertNotIn('another Draftmaru version', self.refused(opaque))
        self.assertIn('Restart figma_control.py serve', self.refused(opaque, ('ok', {**control.readiness(), 'implementation': '0' * 64})))
        self.assertIn('Restart figma_control.py serve', self.refused(opaque, ('outdated', None)))
        with mock.patch.object(control, '_loaded_native_implementation', return_value='f' * 64):
            self.assertIn('figma_workspace.py refresh', self.refused(opaque))
            status = control.setup_status(self.root)
        self.assertEqual((status['runtime_current'], status['ready_for_work'], status['next_action']), (False, False, 'refresh-workspace'))
        self.assertTrue(control.setup_status(self.root)['runtime_current'])
        # A release that changes only its number needs the refresh as well.
        with mock.patch.object(control, 'LOADED_VERSION', '99.0.0'):
            self.assertEqual(control.setup_status(self.root)['next_action'], 'refresh-workspace')

    def test_own_server_from_before_the_update_is_not_a_port_conflict(self):
        class Old(http.server.BaseHTTPRequestHandler):
            status = 409

            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(self.status)
                self.end_headers()
                self.wfile.write(b'{"error": "Control request rejected; inspect private operation status"}')

            def log_message(self, *args):
                pass

        with local_endpoint.LoopbackHTTPServer(('127.0.0.1', 0), Old) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            settings = {**control.config(self.root), 'port': server.server_port}
            with mock.patch.object(control, 'config', return_value=settings), \
                 mock.patch.object(control, 'control_embedded_in_manifest', return_value=True):
                status = control.setup_status(self.root)
                self.assertEqual((status['port_listener'], status['server_stale'], status['next_action']),
                                 ('stale-build', True, 'restart-serve'))
                Old.status = 401
                self.assertEqual(control.setup_status(self.root)['next_action'], 'resolve-port-conflict')
            server.shutdown()

    def test_wrong_timeout_is_explained(self):
        envelope = dynamic_plan.issue_plan(self.root, kind='design-ops', file_key=FILE, page_id=PAGE, payload=OPS,
                                           target_kernel_sha256=self.runtime['implementation'], persist=False)
        limit = runtime_limits.LIMITS['control']['maxWaitSeconds']
        with self.assertRaisesRegex(control.ControlDiagnostic, f'between 0.1 and {limit}'):
            control.submit_dynamic_plan(self.root, {'action': 'submit', 'envelope': envelope, 'timeout': 4000})


class RetentionTests(PlanHarness):
    def files(self, directory, prefix, count, size=10):
        ids = [f'{index:032x}' for index in range(count)]
        for index, plan_id in enumerate(ids):
            path = directory / f'{prefix}{plan_id}.json'
            path.write_bytes(b'x' * size)
            os.utime(path, (1000 + index, 1000 + index))
        return ids

    def left(self, directory, prefix, ids):
        return [index for index, plan_id in enumerate(ids) if (directory / f'{prefix}{plan_id}.json').exists()]

    def test_count_and_byte_limits_delete_the_oldest_and_never_an_open_plan(self):
        directory = self.directory / 'readbacks'
        ids = self.files(directory, 'dplan-', 6)
        for name in (f'{ids[0]}.json', 'dplan-notes.json'):
            (directory / name).write_bytes(b'x')
        control._prune_plan_files(directory, 'dplan-', {ids[1]}, max_files=3, max_bytes=1000)
        self.assertEqual(self.left(directory, 'dplan-', ids), [1, 3, 4, 5])
        control._prune_plan_files(directory, 'dplan-', {ids[1]}, max_files=3, max_bytes=25)
        self.assertEqual(self.left(directory, 'dplan-', ids), [1, 4, 5])
        control._prune_plan_files(directory, 'dplan-', set(), max_files=3, max_bytes=5)
        self.assertEqual(self.left(directory, 'dplan-', ids), [5], 'the newest stays even when it alone is too large')
        self.assertTrue((directory / f'{ids[0]}.json').exists() and (directory / 'dplan-notes.json').exists(), 'other files are not ours')

    def test_results_and_persisted_plans_apply_the_named_limits(self):
        uncertain = self.claim()
        self.expire(uncertain)
        small = {**runtime_limits.LIMITS['dynamicPlan'], 'maxPlansRetained': 2, 'maxReadbacksRetained': 2}
        plans = dynamic_plan.plans_dir(self.root)
        readbacks = self.directory / 'readbacks'
        for directory, name in ((plans, f"{uncertain['plan_id']}.json"), (readbacks, f"dplan-{uncertain['plan_id']}.json")):
            (directory / name).write_bytes(b'{}')
            os.utime(directory / name, (1, 1))
        self.files(plans, '', 4)
        self.files(readbacks, 'dplan-', 4)
        with mock.patch.object(runtime_limits, 'LIMITS', {**runtime_limits.LIMITS, 'dynamicPlan': small}):
            envelope = dynamic_plan.issue_plan(self.root, kind='fast-read', file_key=FILE, page_id=PAGE, payload={}, persist=True)
            plan = self.claim('fast-read', {})
            self.answer(plan, {'nodes': []})
            for _ in range(4):
                self.answer(self.claim('design-look', {'list': ['pages']}), {'status': 'looked'})
        self.assertEqual(sorted(path.stem for path in plans.glob('*.json')), sorted([uncertain['plan_id'], envelope['plan_id'], f'{3:032x}']))
        names = sorted(path.stem for path in readbacks.glob('dplan-*.json'))
        self.assertEqual([name for name in names if 'design' not in name],
                         sorted(f'dplan-{name}' for name in (uncertain['plan_id'], plan['plan_id'], f'{3:032x}')),
                         'design work does not push out the reads that an acceptance report cites')
        self.assertEqual(len([name for name in names if 'design' in name]), 2)


class PlanSecurityTests(PlanHarness):
    def envelope(self, kind='design-ops', payload=OPS, **options):
        return dynamic_plan.issue_plan(self.root, kind=kind, file_key=FILE, page_id=PAGE, payload=payload,
                                       **{'target_kernel_sha256': self.runtime['implementation'], 'persist': False, **options})

    def send(self, envelope):
        return control.submit_dynamic_plan(self.root, {'action': 'submit', 'envelope': envelope, 'wait': False})

    def test_one_plan_id_runs_once_even_after_the_queue_forgot_it(self):
        envelope = self.envelope()
        self.send(envelope)
        plan = self.poll()['dynamic_plan']
        self.answer(plan, {'status': 'applied'})
        self.state(plan)
        with self.assertRaisesRegex(ValueError, 'already submitted'):
            self.send(envelope)
        control.DYNAMIC_PLANS[str(self.root)].clear()
        with self.assertRaisesRegex(ValueError, 'already submitted'):
            self.send(envelope)
        self.assertIsNone(self.poll().get('dynamic_plan'))

    def test_write_signed_before_a_restart_is_refused_and_a_read_is_not(self):
        write, read = self.envelope(), self.envelope('design-look', {'list': ['pages']})
        self.forget()
        control.DYNAMIC_PLANS_SPENT.pop(str(self.root), None)
        with mock.patch.object(control, 'PROCESS_STARTED_AT', time.time()):
            with self.assertRaisesRegex(control.ControlDiagnostic, 'before the server started'):
                self.send(write)
            self.send(read)
            self.send(self.envelope())

    def test_kernel_pin_blocks_other_sources_at_submit_and_at_claim(self):
        with self.assertRaisesRegex(ValueError, 'target_kernel_sha256'):
            self.send(self.envelope(target_kernel_sha256='f' * 64))
        self.send(self.envelope())
        other = {**self.runtime, 'implementation': 'e' * 64}
        for runtime in (other, None):
            reply = control.poll(self.root, {'session_id': SESSION, 'file_key': FILE, 'page_id': PAGE,
                                             **({'runtime': runtime} if runtime else {})})
            self.assertIsNone(reply.get('dynamic_plan'))
        self.assertIsNotNone(self.poll().get('dynamic_plan'))

    def test_changed_payload_or_foreign_key_is_refused(self):
        envelope = self.envelope()
        for forged in ({**envelope, 'payload': {'ops': [{'op': 'delete', 'target': '12:2'}]}},
                       {**envelope, 'expires_at': envelope['expires_at'] + 60},
                       self.envelope(token='0' * 64)):
            with self.assertRaises(ValueError):
                self.send(forged)
        self.assertIsNone(self.poll().get('dynamic_plan'))


class PlanRunInputTests(PlanHarness):
    def cli(self, *arguments, stdin=b'', result=None):
        """Run the real parser and return exit code, stderr and the payload that would be sent."""
        seen = []

        def run(_root, **kwargs):
            seen.append(kwargs['payload'])
            return {'state': 'ok', 'session_id': SESSION, 'result': result or {'status': 'applied'}}

        errors = io.StringIO()
        with (mock.patch.object(control, 'run_dynamic_plan', side_effect=run), contextlib.redirect_stdout(io.StringIO()),
              contextlib.redirect_stderr(errors), mock.patch.object(sys, 'stdin', io.TextIOWrapper(io.BytesIO(stdin)))):
            code = control.main(['plan-run', '--workspace', str(self.root), '--file-key', FILE, '--page-id', PAGE, *arguments])
        return code, errors.getvalue(), seen

    def test_payload_file_and_stdin(self):
        path = self.root.parent / 'payload.json'
        path.write_text(json.dumps(OPS), encoding='utf-8')
        self.assertEqual(self.cli('--kind', 'design-ops', '--payload-file', str(path)), (0, '', [OPS]))
        self.assertEqual(self.cli('--kind', 'design-ops', '--payload-file', '-', stdin=json.dumps(OPS).encode()), (0, '', [OPS]))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            control.main(['plan-run', '--workspace', str(self.root), '--kind', 'design-ops', '--payload-file', '-', '--payload-json', '{}'])

    def test_bad_input_names_the_problem_without_private_paths(self):
        limit = runtime_limits.LIMITS['dynamicPlan']['maxPayloadBytes']
        missing = self.root.parent / 'missing.json'
        for arguments, stdin, message in (
                (('--payload-file', str(missing)), b'', 'cannot be read'),
                (('--payload-file', '-'), b' ' * (limit + 1), f'exceeds {limit} bytes'),
                (('--payload-file', '-'), b'{', 'not valid JSON'),
                (('--payload-json', '{"ops":[]}'), b'', 'requires 1 to')):
            with self.subTest(message=message):
                code, errors, seen = self.cli('--kind', 'design-ops', *arguments, stdin=stdin)
                self.assertEqual((code, seen), (2, []))
                self.assertIn(message, errors)
                self.assertNotIn(str(self.root.parent), errors)

    def test_payload_file_that_others_control_is_refused(self):
        base = self.root.parent
        real, link, pipe, shared = base / 'real.json', base / 'link.json', base / 'pipe', base / 'shared.json'
        for path in (real, shared):
            path.write_text(json.dumps(OPS), encoding='utf-8')
        link.symlink_to(real)
        os.mkfifo(pipe)
        shared.chmod(0o666)
        for path, message in ((link, 'must not be a symlink'), (pipe, 'must be a regular file'), (base, 'Is a directory'),
                              (shared, 'chmod o-w')):
            with self.subTest(path=path.name):
                code, errors, seen = self.cli('--kind', 'design-ops', '--payload-file', str(path))
                self.assertEqual((code, seen), (2, []))
                self.assertIn(message, errors)
                self.assertNotIn(str(base), errors)

    def test_exit_code_reports_a_batch_that_did_not_apply(self):
        for status, code in (('applied', 0), ('checked', 0), ('rolled-back', 2), ('rejected', 2), ('rollback-conflict', 2)):
            with self.subTest(status=status):
                self.assertEqual(self.cli('--kind', 'design-ops', '--payload-json', json.dumps(OPS), result={'status': status})[0], code)
        self.assertEqual(self.cli('--kind', 'design-look', '--payload-json', '{"list":["pages"]}', result={'status': 'looked'})[0], 0)


class DaemonPathTests(PlanHarness):
    def push(self, answers, *, payload=OVERLAY, timeout=0.2):
        """Dispatch one overlay over the daemon socket. Each answer is sent as the plugin would send it."""
        import asyncio
        import figma_daemon

        async def scenario():
            daemon = figma_daemon.DraftmaruDaemon(self.root)
            daemon._token = control.config(self.root)['token']
            client = figma_daemon._WsClient(writer=None, session_id=SESSION)
            daemon.ws_sessions[SESSION] = figma_daemon._PluginSession(SESSION, FILE, PAGE, self.runtime, client)
            seen = []

            async def send(_client, message):
                if message['type'] != 'plan:dispatch':
                    return
                seen.append(message['plan']['plan_id'])
                self.claims_at_dispatch = set(control._plan_claims(self.directory))
                if answers == 'gone':
                    raise ConnectionError('socket closed')
                for answer in answers:
                    await daemon._handle_ws_text(client, json.dumps({'type': 'plan:result', 'plan_id': seen[0], **answer}).encode())

            async def late(session=SESSION, **answer):
                sender = figma_daemon._WsClient(writer=None, session_id=session)
                await daemon._handle_ws_text(sender, json.dumps({'type': 'plan:result', 'plan_id': seen[0], **answer}).encode())

            daemon._send_ws_json = send
            envelope = dynamic_plan.issue_plan(self.root, kind='device-overlay', file_key=FILE, page_id=PAGE, payload=payload,
                                               target_kernel_sha256=self.runtime['implementation'], persist=False)
            outcome = None
            try:
                outcome = await daemon._dispatch_dynamic_plan({'envelope': envelope, 'timeout': timeout, 'session_id': SESSION})
            except (OSError, ValueError, RuntimeError) as error:
                outcome = error
            return outcome, envelope, late, daemon

        return asyncio.run(self.finish(scenario))

    async def finish(self, scenario):
        outcome, envelope, late, daemon = await scenario()
        self.outcome, self.sent, self.daemon = outcome, envelope, daemon
        if self.follow_up:
            await self.follow_up(late)
        return outcome

    follow_up = None

    def test_pushed_write_is_claimed_then_settled_by_its_answer(self):
        for status in ('ok', 'error'):
            reply = self.push([{'status': status, 'readback': {'overlayNodeId': '1:9'}}])
            self.assertEqual(reply['status'], status)
            self.assertEqual(self.claims_at_dispatch, {self.sent['plan_id']})
            self.assertEqual((self.uncertain(), control._plan_claims(self.directory)), (set(), {}))
        self.push([{'status': 'ok', 'readback': {}}], payload={'action': 'jump', 'nodeId': '1:2'})
        self.assertEqual(self.claims_at_dispatch, set(), 'a read needs no claim')

    def test_pushed_write_without_an_answer_blocks_the_next_write_until_the_answer_arrives(self):
        async def follow_up(late):
            self.assertEqual(self.uncertain(), {self.sent['plan_id']})
            with self.assertRaisesRegex(control.ControlDiagnostic, 'uncertain'):
                control._claim_direct_plan(self.root, {**self.sent, 'plan_id': 'b' * 32}, SESSION)
            await late(session='plugin-session-2', status='ok', readback={})
            self.assertEqual(self.uncertain(), {self.sent['plan_id']}, 'only the session that got the write can settle it')
            await late(status='ok', readback={'overlayNodeId': '1:9'})
            self.assertEqual(self.uncertain(), set())
            stored = self.directory / 'readbacks' / f"dplan-{self.sent['plan_id']}.json"
            self.assertEqual(json.loads(stored.read_text())['overlayNodeId'], '1:9')

        self.follow_up = follow_up
        for answers, error in (([], TimeoutError), ('gone', ConnectionError)):
            with self.subTest(error=error.__name__):
                self.assertIsInstance(self.push(answers), error)
        control._abandon_direct_plan(self.root, self.sent['plan_id'])
        self.assertEqual(self.uncertain(), set(), 'an answer that came first leaves nothing to abandon')

    def test_daemon_that_died_during_a_pushed_write_reports_it_when_it_starts_again(self):
        import asyncio
        import figma_daemon
        envelope = dynamic_plan.issue_plan(self.root, kind='device-overlay', file_key=FILE, page_id=PAGE, payload=OVERLAY,
                                           target_kernel_sha256=self.runtime['implementation'], persist=False)
        control._claim_direct_plan(self.root, envelope, SESSION)

        async def restart():
            daemon = figma_daemon.DraftmaruDaemon(self.root, port=0)
            await daemon.start()
            await daemon.stop()

        asyncio.run(restart())
        self.assertEqual(self.uncertain(), {envelope['plan_id']})
        self.assertEqual(control._plan_claims(self.directory), {})

    def test_pushed_write_runs_once(self):
        import asyncio
        self.push([{'status': 'ok', 'readback': {}}])
        with self.assertRaisesRegex(ValueError, 'already submitted'):
            asyncio.run(self.daemon._dispatch_dynamic_plan({'envelope': self.sent, 'session_id': SESSION}))
        self.assertEqual(control._plan_claims(self.directory), {})

    def test_daemon_and_rpc_client_send_design_plans_through_control(self):
        import asyncio
        import daemon_rpc
        import figma_daemon
        daemon = figma_daemon.DraftmaruDaemon(self.root)
        reply = {'state': 'ok', 'session_id': SESSION, 'result': {'status': 'applied'}}
        params = {'kind': 'design-ops', 'file_key': FILE, 'page_id': PAGE, 'payload': OPS,
                  'target_kernel_sha256': self.runtime['implementation']}
        with (mock.patch.object(daemon, '_select_session', side_effect=AssertionError('no direct dispatch')),
              mock.patch.object(control, 'run_dynamic_plan', return_value=reply) as run):
            out = asyncio.run(daemon._dispatch_dynamic_plan(params))
            self.assertEqual((out['transport'], out['readback']), ('control-poll', {'status': 'applied'}))
            wait = runtime_limits.LIMITS['designOps']['defaultTimeoutSeconds']
            self.assertEqual(run.call_args.kwargs['timeout'], wait)
            self.assertEqual(run.call_args.kwargs['envelope']['kind'], 'design-ops')
            run.return_value = {**reply, 'result': {'status': 'rolled-back'}}
            self.assertEqual(asyncio.run(daemon._dispatch_dynamic_plan(params))['status'], 'rolled-back')
            with self.assertRaisesRegex(RuntimeError, 'omit session_id'):
                asyncio.run(daemon._dispatch_dynamic_plan({**params, 'session_id': SESSION}))
        with (mock.patch.object(daemon_rpc, '_check_socket_owner'), mock.patch.object(daemon_rpc.socket, 'socket') as opened):
            opened.return_value.__enter__.return_value.connect.side_effect = OSError('stop')
            with self.assertRaises(OSError):
                daemon_rpc.rpc_call(self.root / 'x.sock', 'plan.dispatch', params)
            self.assertGreater(opened.return_value.__enter__.return_value.settimeout.call_args.args[0], wait)
            with self.assertRaises(OSError):
                daemon_rpc.rpc_call(self.root / 'x.sock', 'plan.dispatch', {'plan_id': 'a' * 32})
            self.assertGreater(opened.return_value.__enter__.return_value.settimeout.call_args.args[0], wait, 'the stored plan can be a batch')
        for status, code in (('ok', 0), ('rolled-back', 2)):
            with mock.patch.object(daemon_rpc, 'rpc_call', return_value={'status': status}), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(daemon_rpc.main(['--workspace', str(self.root), 'plan.dispatch']), code)


if __name__ == '__main__':
    unittest.main()
