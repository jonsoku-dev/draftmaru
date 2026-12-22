"""Control operation states across enqueue, poll, result, timeout, and recovery.

Synthetic plugin responses are not live Figma evidence.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import figma_control as control
import figma_workspace as workspace
import schema_ids
from test_graph_sync import fixture


EXPECTED = {
    'read': ['pending', 'claimed', 'ok'],
    'timeout_before_claim': 'expired',
    'timeout_after_claim': 'uncertain',
    'result_after_claimed_timeout': 'rejected',
    'read_claim_timeout_blocks_later_commands': False,
    'mutation_claim_timeout': 'uncertain',
    'mutation_reenqueued_while_uncertain': 'blocked',
    'other_page_read_reconciles': False,
    'same_scope_discovery_reconciles': True,
    'duplicate_terminal_result': 'accepted',
    'conflicting_duplicate_terminal_result': 'rejected',
    'native_started': False,
}


def operation_transitions(root, discovery_revision, mutation_revision, other_revision):
    """Replay the current enqueue, poll, result, timeout, and recovery transitions."""
    original_time = time.time
    native_started = False

    def note(value):
        nonlocal native_started
        if 'native-started' in json.dumps(value):
            native_started = True
        return value

    def claim_page(page_id):
        payload = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': page_id,
                   'runtime': workspace.current(root)['runtime']}
        return control.poll(root, payload)

    def finish(claim, raw):
        payload = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
        payload.update(status='ok', readback_json=raw)
        return control.result(root, payload)

    def discovery(page_id):
        return json.dumps({'schema': schema_ids.ID['graphNativeDiscovery'], 'fileKey': 'fixturefile', 'pageId': page_id,
                            'allowed_page_ids': [page_id], 'nodes': [], 'variables': [], 'collections': []})

    try:
        control.enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', discovery_revision, 30)
        read = [note(control.status(root))['state']]
        claim = claim_page('12:1')['operation']
        read.append(note(control.status(root))['state'])
        finish(claim, '{"scope":"synthetic-test-only"}')
        read.append(note(control.status(root))['state'])

        request = control.enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', discovery_revision, 1)
        time.time = lambda: request['deadline'] + 1
        timeout_before_claim = note(control.status(root))['state']
        time.time = original_time

        request = control.enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', discovery_revision, 1)
        claim = claim_page('12:1')['operation']
        time.time = lambda: request['deadline'] + 1
        timeout_after_claim = note(control.status(root))['state']
        try:
            finish(claim, '{"scope":"synthetic-test-only"}')
            result_after_claimed_timeout = 'accepted'
        except ValueError:
            result_after_claimed_timeout = 'rejected'
        time.time = original_time
        try:
            control.enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', discovery_revision, 30)
            read_claim_timeout_blocks_later_commands = False
            finish(claim_page('12:1')['operation'], '{"scope":"synthetic-test-only"}')
        except ValueError:
            read_claim_timeout_blocks_later_commands = True

        request = control.enqueue(root, 'mutation', 'apply', 'fixturefile', '12:1', mutation_revision, 1)
        claim_page('12:1')
        time.time = lambda: request['deadline'] + 1
        mutation_claim_timeout = note(control.status(root))['state']
        mutation_id = request['id']
        time.time = original_time
        try:
            control.enqueue(root, 'mutation', 'apply', 'fixturefile', '12:1', mutation_revision, 30)
            mutation_reenqueued_while_uncertain = 'allowed'
        except ValueError as error:
            mutation_reenqueued_while_uncertain = 'blocked' if 'uncertain' in str(error) else 'other'

        control.enqueue(root, 'other-page', 'read', 'fixturefile', '12:9', other_revision, 30)
        finish(claim_page('12:9')['operation'], discovery('12:9'))
        other_page_read_reconciles = note(control.status(root)).get('reconciles') == [mutation_id]

        control.enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', discovery_revision, 30)
        recovery_claim = claim_page('12:1')['operation']
        finish(recovery_claim, discovery('12:1'))
        current = note(control.status(root))
        same_scope_discovery_reconciles = current.get('reconciles') == [mutation_id] and current['uncertain_operations'] == []
        try:
            finish(recovery_claim, discovery('12:1'))
            duplicate_terminal_result = 'accepted'
        except ValueError:
            duplicate_terminal_result = 'rejected'
        try:
            finish(recovery_claim, discovery('12:1') + '\n')
            conflicting_duplicate_terminal_result = 'accepted'
        except ValueError:
            conflicting_duplicate_terminal_result = 'rejected'
    finally:
        time.time = original_time
    return {
            'read': read,
        'timeout_before_claim': timeout_before_claim,
        'timeout_after_claim': timeout_after_claim,
        'result_after_claimed_timeout': result_after_claimed_timeout,
        'read_claim_timeout_blocks_later_commands': read_claim_timeout_blocks_later_commands,
        'mutation_claim_timeout': mutation_claim_timeout,
        'mutation_reenqueued_while_uncertain': mutation_reenqueued_while_uncertain,
        'other_page_read_reconciles': other_page_read_reconciles,
        'same_scope_discovery_reconciles': same_scope_discovery_reconciles,
        'duplicate_terminal_result': duplicate_terminal_result,
        'conflicting_duplicate_terminal_result': conflicting_duplicate_terminal_result,
        'native_started': native_started,
    }


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class OperationTransitionFixtureTests(unittest.TestCase):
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

    def test_current_operation_transitions_are_pinned(self):
        graph, native = fixture()
        native.update(fileKey='fixturefile', pageId='12:1')
        for node in native['nodes']:
            if node.get('parentId') == 'page':
                node['parentId'] = '12:1'
        source, baseline = self.directory / 'graph.json', self.directory / 'native.json'
        source.write_text(json.dumps(graph))
        baseline.write_text(json.dumps(native))
        mutating = workspace.prepare(self.root, 'mutation', 'Apply graph', 'sync', ['--graph', str(source), '--native-readback', str(baseline)])
        other = workspace.prepare(self.root, 'other-page', 'Other scope', 'discover', ['--file-key', 'fixturefile', '--page-id', '12:9'])
        observed = operation_transitions(self.root, self.prepared['revision'], mutating['revision'], other['revision'])
        self.assertEqual(observed, EXPECTED)
