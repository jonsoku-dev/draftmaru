"""Seeded random walks over the figma_control operation lifecycle.

Each walk enqueues reads and writes, claims them from the plugin side, returns
ok/error results (including duplicates, conflicting duplicates and late
results) and moves a fake clock past deadlines. After every step:

- a terminal state (ok, error, uncertain, expired) never changes again, except
  that the late answer of the same claim settles an uncertain write once, and
  states only move forward: pending -> claimed -> terminal, or pending -> terminal;
- `expired` means no claim was ever handed out, `ok` means one was;
- every terminal request has a receipt with the same content, and no live
  request has one;
- an accepted result names the claim that produced it, an identical repeat is
  accepted with the same state, and a different repeat is rejected without
  changing the receipt;
- at most one operation per file is live.

Synthetic plugin responses are not live Figma evidence.
"""
import json
import os
from pathlib import Path
import random
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import figma_control as control
import figma_workspace as workspace
from test_graph_sync import fixture

SEEDS = range(12)
STEPS = 30
RANK = {'pending': 0, 'claimed': 1}
FIELDS = ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')


class Clock:
    def __init__(self):
        self.now = time.time()

    def __call__(self):
        return self.now


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class OperationLifecycleWalks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.root = self.directory / 'workspace'
        from metrics_hub_cleanup import register_metrics_hub_cleanup
        register_metrics_hub_cleanup(self, self.root)
        assigned = self.directory / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(self.root, assigned)
        graph, native = fixture()
        native.update(fileKey='fixturefile', pageId='12:1')
        for node in native['nodes']:
            if node.get('parentId') == 'page':
                node['parentId'] = '12:1'
        source, baseline = self.directory / 'graph.json', self.directory / 'native.json'
        source.write_text(json.dumps(graph))
        baseline.write_text(json.dumps(native))
        self.tasks = {
            'discovery': ('read', '12:1', workspace.prepare(self.root, 'discovery', 'Read values', 'discover',
                                                            ['--file-key', 'fixturefile', '--page-id', '12:1'])),
            'other-page': ('read', '12:9', workspace.prepare(self.root, 'other-page', 'Other scope', 'discover',
                                                             ['--file-key', 'fixturefile', '--page-id', '12:9'])),
            'mutation': ('apply', '12:1', workspace.prepare(self.root, 'mutation', 'Apply graph', 'sync',
                                                            ['--graph', str(source), '--native-readback', str(baseline)])),
        }
        control.enable(self.root, 49198)
        self.state = control.state_dir(self.root)

    def discovery(self, page_id):
        return json.dumps({'schema': control.schema_ids.ID['graphNativeDiscovery'], 'fileKey': 'fixturefile',
                           'pageId': page_id, 'allowed_page_ids': [page_id], 'nodes': [], 'variables': [], 'collections': []})

    def records(self, folder):
        return {path.stem: path.read_bytes() for path in (self.state / folder).glob('*.json')}

    def walk(self, seed):
        rng = random.Random(seed)
        clock = Clock()
        observed, claimed, accepted, claims = {}, set(), {}, []
        with patch.object(time, 'time', clock):
            for step in range(STEPS):
                action = rng.choices(['enqueue', 'claim', 'result', 'repeat', 'tick', 'late'], [4, 4, 4, 2, 2, 1])[0]
                if action == 'enqueue':
                    key = rng.choice(list(self.tasks))
                    operation, page, prepared = self.tasks[key]
                    try:
                        request = control.enqueue(self.root, key, operation, 'fixturefile', page, prepared['revision'],
                                                  rng.choice([1, 5, 30]))
                        observed.setdefault(request['id'], []).append(request['state'])
                    except ValueError:
                        pass
                elif action == 'claim':
                    page = rng.choice(['12:1', '12:9'])
                    reply = control.poll(self.root, {'session_id': 'plugin-session-1', 'file_key': 'fixturefile',
                                                     'page_id': page, 'runtime': workspace.current(self.root)['runtime']})
                    if reply.get('operation'):
                        claims.append(reply['operation'])
                        claimed.add(reply['operation']['id'])
                elif action in ('result', 'late') and claims:
                    claim = claims[-1] if rng.random() < 0.8 else rng.choice(claims)
                    if action == 'late':
                        clock.now = max(clock.now, claim['deadline'] + 1)
                    status = rng.choice(['ok', 'ok', 'error'])
                    payload = {key: claim[key] for key in FIELDS}
                    payload['status'] = status
                    if status == 'ok':
                        payload['readback_json'] = self.discovery(claim['page_id']) if rng.random() < 0.5 else '{"scope":"synthetic-test-only"}'
                    else:
                        payload['error'] = 'synthetic plugin error'
                    try:
                        reply = control.result(self.root, payload)
                    except ValueError:
                        reply = None
                    if reply is not None:
                        with self.subTest(seed=seed, step=step, check='accepted result names its claim'):
                            self.assertEqual(reply['state'], status)
                            receipt = json.loads((self.state / 'receipts' / (claim['id'] + '.json')).read_bytes())
                            self.assertEqual({key: receipt[key] for key in FIELDS}, {key: payload[key] for key in FIELDS})
                            self.assertEqual(receipt['state'], status)
                        accepted.setdefault(claim['id'], payload)
                elif action == 'repeat' and accepted:
                    operation_id = rng.choice(sorted(accepted))
                    payload = dict(accepted[operation_id])
                    before = self.records('receipts')[operation_id]
                    reply = control.result(self.root, payload)
                    with self.subTest(seed=seed, step=step, check='identical repeat is accepted'):
                        self.assertEqual(reply, {'accepted': True, 'id': operation_id, 'state': payload['status']})
                    changed = dict(payload)
                    if payload['status'] == 'ok':
                        changed['readback_json'] = payload['readback_json'] + '\n'
                    else:
                        changed['error'] = payload['error'] + '!'
                    with self.subTest(seed=seed, step=step, check='different repeat is rejected'):
                        with self.assertRaises(ValueError):
                            control.result(self.root, changed)
                        self.assertEqual(self.records('receipts')[operation_id], before)
                elif action == 'tick':
                    clock.now += rng.choice([0.5, 2, 6, 40])
                self.check(seed, step, observed, claimed)
        return observed

    def check(self, seed, step, observed, claimed):
        current = control.status(self.root)
        with self.subTest(seed=seed, step=step, check='one live operation per file'):
            files = [op['file_key'] for op in current['active_operations']]
            self.assertEqual(len(files), len(set(files)), current['active_operations'])
        for operation_id, states in observed.items():
            states.append(control.status(self.root, operation_id)['state'])
        requests, receipts = self.records('requests'), self.records('receipts')
        for operation_id, states in observed.items():
            with self.subTest(seed=seed, step=step, id=operation_id, states=states):
                terminal = [state for state in states if state in control.TERMINAL]
                if terminal:
                    order = list(dict.fromkeys(states[states.index(terminal[0]):]))
                    settled = len(order) == 2 and order[0] == 'uncertain' and order[1] in {'ok', 'error'}
                    self.assertTrue(len(order) == 1 or settled, 'terminal state changed')
                    if settled:
                        self.assertNotIn(json.loads(requests[operation_id])['operation'], control.READ_ONLY_OPERATIONS)
                ranks = [RANK.get(state, 2) for state in states]
                self.assertEqual(ranks, sorted(ranks), 'state moved backwards')
                if 'expired' in states:
                    self.assertNotIn(operation_id, claimed)
                if 'ok' in states:
                    self.assertIn(operation_id, claimed)
                record = json.loads(requests[operation_id])
                if record['state'] in control.TERMINAL:
                    self.assertEqual(json.loads(receipts[operation_id]), record, 'receipt differs from the request')
                else:
                    self.assertNotIn(operation_id, receipts)

    def test_random_walks_keep_terminal_states_final_and_receipts_matching(self):
        seen = set()
        for seed in SEEDS:
            # A fresh queue per walk keeps one seed from steering the next.
            for folder in ('requests', 'receipts', 'readbacks'):
                for path in (self.state / folder).glob('*.json'):
                    path.unlink()
            for name in ('active.json', 'uncertainty.json'):
                (self.state / name).unlink(missing_ok=True)
            for states in self.walk(seed).values():
                seen.update(states)
        # The walks must reach every state, or the properties above say little.
        self.assertLessEqual({'pending', 'claimed', 'ok', 'error', 'uncertain', 'expired'}, seen)


if __name__ == '__main__':
    unittest.main()
