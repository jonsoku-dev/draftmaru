from contextlib import closing
import hashlib
import http.client
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from metrics.collector import create_server


def report(plugin='figma-flow', version='1.2.2', day=1, buckets=None):
    return {
        'schema': 'figma-flow-feedback-v1', 'plugin_id': plugin,
        'plugin_version': version, 'report_id': str(uuid4()),
        'interval': 'complete',
        'period': {'start': f'2026-12-{day:02d}T00:00:00Z',
                   'end_exclusive': f'2026-12-{day + 1:02d}T00:00:00Z'},
        'operations': [{
            'operation': 'selection-info', 'outcome': 'ok', 'completed_count': 20,
            'queue_ms': {'count': 20, 'sum': 4800, 'cumulative_buckets': buckets or
                         {'100': 1, '250': 16, '1000': 20, '+Inf': 20}},
        }],
    }


class FeedbackCollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'reports.db'
        self.write_token = 'fixture-writer-' + 'w' * 32
        self.read_token = 'fixture-reader-' + 'r' * 32
        self.other_token = 'fixture-other-' + 'x' * 32
        self.fixture_token = 'fixture-custom-' + 'z' * 32
        self.grants = [
            self.grant(self.write_token, 'project-a', 'figma-flow', 'submit'),
            self.grant(self.read_token, 'project-a', 'figma-flow', 'read'),
            self.grant(self.other_token, 'project-b', 'figma-flow', 'read'),
            self.grant(self.fixture_token, 'project-a', 'fixture-plugin', 'submit'),
        ]

    @staticmethod
    def grant(token, project, plugin, role):
        return {'token_sha256': hashlib.sha256(token.encode()).hexdigest(),
                'project_id': project, 'plugin_id': plugin, 'role': role}

    def start(self, adapters=None):
        self.server = create_server(self.db, self.grants, adapters=adapters)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop, self.server, self.thread)

    @staticmethod
    def stop(server, thread):
        if thread.is_alive():
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

    def request(self, method, path, token, payload=None):
        with closing(http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)) as conn:
            conn.request(method, path, None if payload is None else json.dumps(payload),
                         {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
            response = conn.getresponse()
            return response.status, json.loads(response.read())

    def submit(self, payload, token=None):
        return self.request('POST', '/v1/plugin-reports', token or self.write_token, payload)

    def weekly(self, token=None, plugin='figma-flow'):
        path = f'/v1/plugin-reports/weekly?plugin_id={plugin}&start=2026-12-01'
        return self.request('GET', path, token or self.read_token)

    def test_retry_lost_response_restart_and_conflicting_body(self):
        self.start()
        first = report()
        self.assertEqual(self.submit(first)[0], 201)  # Deliberately discard the receipt.
        self.stop(self.server, self.thread)
        self.start()
        self.assertEqual(self.submit(first), (200, {'status': 'duplicate'}))
        second = {**first, 'report_id': str(uuid4())}
        self.assertEqual(self.submit(second)[0], 201)
        self.assertEqual(self.submit({**first, 'plugin_version': '1.2.3'})[0], 409)
        status, result = self.weekly()
        self.assertEqual(status, 200)
        self.assertEqual(result['reports_received'], 2)
        self.assertEqual(result['ambiguous_overlap_reports'], 2)

    def test_registered_adapter_and_project_role_isolation(self):
        def second_plugin(payload):
            if set(payload) != {'plugin_id', 'plugin_version', 'schema', 'report_id', 'period', 'interval', 'operations'}:
                raise ValueError('invalid fields')
            if payload['operations']:
                raise ValueError('unsupported data')
            return payload

        self.start({('fixture-plugin', 'fixture-feedback-v1'): second_plugin})
        item = {**report(plugin='fixture-plugin'), 'schema': 'fixture-feedback-v1', 'operations': []}
        self.assertEqual(self.submit(item)[0], 403)
        self.assertEqual(self.submit(item, self.fixture_token)[0], 201)
        self.assertEqual(self.weekly(plugin='fixture-plugin')[0], 403)
        self.assertEqual(self.weekly(self.write_token)[0], 403)
        self.assertEqual(self.submit(report(), self.read_token)[0], 403)
        self.assertEqual(self.submit(report())[0], 201)
        self.assertEqual(self.weekly(self.other_token)[1]['reports_received'], 0)
        self.assertEqual(self.weekly()[1]['reports_received'], 1)

    def test_strict_shape_and_weekly_bucket_comparability(self):
        self.start()
        item = report()
        self.assertEqual(self.submit({**item, 'path': '/fixture/private'})[0], 422)
        self.assertEqual(self.submit(item)[0], 201)
        self.assertEqual(self.submit(report(day=3))[0], 201)
        self.assertEqual(self.submit(report(day=5, buckets={'250': 16, '1000': 20, '+Inf': 20}))[0], 201)
        status, result = self.weekly()
        self.assertEqual(status, 200)
        self.assertEqual(self.weekly()[1], result)
        self.assertEqual(result['reports_received'], 3)
        self.assertEqual(result['groups'][0]['completed_count'], 60)
        self.assertEqual(len(result['groups'][0]['histograms']['queue_ms']), 2)
        self.assertIn('different-bucket-boundaries', result['groups'][0]['warnings'])
        self.assertNotIn(self.write_token, json.dumps(result))
