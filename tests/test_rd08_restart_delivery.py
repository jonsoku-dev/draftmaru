"""Server restart and missed result delivery on the HTTP control path.

This uses the local control server. It does not open Figma Desktop.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import figma_control as control
import figma_workspace as workspace
import local_endpoint
from test_graph_sync import fixture


EXPECTED = {
    'state': 'uncertain',
    'phases': ['queued', 'claimed', 'native-started', 'uncertain'],
    'same_operation_id': True,
    'mutation_reenqueued': 'blocked',
    'plugin_rerun_redelivers': False,
    'result_delivered': False,
    'request_count': 1,
}


def restart_delivery_report(root, mutation_revision):
    """Exercise the HTTP server, then drop its memory and miss the result post."""
    settings = dict(control.config(root))
    server = control.ThreadingHTTPServer((local_endpoint.BIND_HOST, 0), control.Handler)
    server.workspace, server.token = root, settings['token']
    settings['port'] = server.server_port
    workspace.atomic(root / 'control.json', workspace.encode(settings))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original_time = time.time

    def post(path, payload):
        reply = local_endpoint.post_json(server.server_port, settings['token'], path, payload,
                                         limit=control.TRANSPORT['replyBytes'], timeout_kind='bulkRequest')
        return reply.status, json.loads(reply.body)

    try:
        runtime = workspace.current(root)['runtime']
        request = control.enqueue(root, 'mutation', 'apply', 'fixturefile', '12:1', mutation_revision, 30)
        code, polled = post('/control/poll', {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1', 'runtime': runtime})
        claim = polled.get('operation') if code == 200 else None
        if not claim:
            raise ValueError('HTTP claim was not delivered')
        started = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
        started['runtime'] = runtime
        started_code, started_body = post('/control/native-started', started)
        if started_code != 200 or started_body.get('state') != 'claimed':
            raise ValueError('HTTP native start was not recorded')
        with control.NATIVE_SESSIONS_LOCK:
            control.NATIVE_CLIENTS.pop(str(Path(root).resolve()), None)
        time.time = lambda: request['deadline'] + 1
        current = control.status(root)
        time.time = original_time
        try:
            control.enqueue(root, 'mutation', 'apply', 'fixturefile', '12:1', mutation_revision, 30)
            reenqueued = 'allowed'
        except ValueError as error:
            reenqueued = 'blocked' if 'uncertain' in str(error) else 'other'
        rerun_code, rerun = post('/control/poll', {'session_id': 'plugin-session-2', 'file_key': 'fixturefile', 'page_id': '12:1', 'runtime': runtime})
        return {
            'state': current['state'],
            'phases': [event['phase'] for event in current['phase_events']],
            'same_operation_id': current.get('operation_id') == request['id'],
            'mutation_reenqueued': reenqueued,
            'plugin_rerun_redelivers': rerun_code == 200 and rerun.get('operation') is not None,
            'result_delivered': current['state'] == 'ok',
            'request_count': len(list((Path(root) / '.control' / 'requests').glob('*.json'))),
        }
    finally:
        time.time = original_time
        server.shutdown()
        server.server_close()


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class RestartDeliveryTests(unittest.TestCase):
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
        workspace.prepare(self.root, 'discovery', 'Read values', 'discover', ['--file-key', 'fixturefile', '--page-id', '12:1'])
        control.enable(self.root, 49221)

    def test_restart_keeps_journal_when_result_delivery_fails(self):
        graph, native = fixture()
        native.update(fileKey='fixturefile', pageId='12:1')
        for node in native['nodes']:
            if node.get('parentId') == 'page':
                node['parentId'] = '12:1'
        source, baseline = self.directory / 'graph.json', self.directory / 'native.json'
        source.write_text(json.dumps(graph))
        baseline.write_text(json.dumps(native))
        mutating = workspace.prepare(self.root, 'mutation', 'Apply graph', 'sync', ['--graph', str(source), '--native-readback', str(baseline)])
        self.assertEqual(restart_delivery_report(self.root, mutating['revision']), EXPECTED)
