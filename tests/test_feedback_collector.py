from contextlib import closing
import hashlib
import http.client
import json
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from metrics import collector
from metrics.collector import create_server
from metrics.feedback import DELIVERY_FIELDS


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

    def raw(self, *headers, body=b'', path='/v1/plugin-reports', method='POST'):
        """Send one request whose framing http.client would correct."""
        with socket.create_connection(('127.0.0.1', self.server.server_port), timeout=5) as connection:
            lines = [f'{method} {path} HTTP/1.0', 'Authorization: Bearer ' + (self.write_token if method == 'POST' else self.read_token), *headers]
            connection.sendall('\r\n'.join([*lines, '', '']).encode() + body)
            connection.shutdown(socket.SHUT_WR)
            reply = b''.join(iter(lambda: connection.recv(65536), b''))
        head, _, content = reply.partition(b'\r\n\r\n')
        return int(head.split()[1]), json.loads(content)

    def test_startup_refuses_unclear_grants_retention_and_storage(self):
        good = self.grants[0]
        for grants in ([], {}, ['text'], [{**good, 'extra': 1}], [{**good, 'role': 'admin'}], [{**good, 'token_sha256': 'x'}], [{**good, 'project_id': 'Bad Name'}], [good, good]):
            with self.subTest(grants=grants), self.assertRaisesRegex(ValueError, 'collector grant'):
                create_server(self.db, grants)
        for options, message in (({'retention_days': 0}, 'Retention must be'), ({'retention_days': True}, 'Retention must be'), ({'adapters': {('figma-flow', 'figma-flow-feedback-v1'): dict}}, 'cannot be replaced')):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                create_server(self.db, self.grants, **options)
        self.assertFalse(self.db.exists())
        self.db.write_bytes(b'')
        self.db.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'Invalid database file'):
            create_server(self.db, self.grants)
        shared = Path(self.tmp.name) / 'shared'
        shared.mkdir()
        shared.chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'owner-only collector directory'):
            create_server(shared / 'reports.db', self.grants)

    def test_unusable_reports_are_refused_and_counted(self):
        def renamed(payload):
            return {**payload, 'report_id': str(uuid4())}

        self.start({('fixture-plugin', 'fixture-feedback-v1'): renamed})
        item = report()
        for change in ({'schema': 'other'}, {'report_id': 'text'}, {'report_id': item['report_id'].upper()}, {'plugin_version': '1'}, {'plugin_id': 7}, {'interval': 'part'}, {'period': []},
                       {'period': {'start': '2026-12-02T00:00:00Z', 'end_exclusive': '2026-12-01T00:00:00Z'}}, {'period': {'start': '2026-12-01T00:00:00+01:00', 'end_exclusive': '2026-12-02T00:00:00Z'}}):
            with self.subTest(change=change):
                self.assertEqual(self.submit({**item, **change}), (422, {'status': 'invalid-report'}))
        self.assertEqual(self.submit({**item, 'plugin_id': 'fixture-plugin', 'schema': 'fixture-feedback-v1'}, self.fixture_token)[0], 422)
        body = json.dumps(item).encode()
        kind = 'Content-Type: application/json'
        for headers, content, expected in (
                ((kind,), b'', (422, 'invalid-report')), ((kind, 'Content-Length: 2', 'Content-Length: 2'), b'{}', (422, 'invalid-report')), (('Content-Type: text/plain', f'Content-Length: {len(body)}'), body, (422, 'invalid-report')),
                ((kind, f'Content-Length: {collector.MAX_REPORT_BYTES + 1}'), b'', (413, 'report-too-large')), ((kind, 'Content-Length: 9'), b'{}', (422, 'invalid-report')),
                ((kind, 'Content-Length: 15'), b'{"a":1, "a": 2}', (422, 'invalid-report')), ((kind, 'Content-Length: 10'), b'{"a": NaN}', (422, 'invalid-report'))):
            with self.subTest(headers=headers):
                status, reply = self.raw(*headers, body=content)
                self.assertEqual((status, reply['status']), expected)
        with sqlite3.connect(self.db) as db:
            counts = dict(db.execute("SELECT status, SUM(count) FROM intake WHERE plugin='figma-flow' GROUP BY status"))
        db.close()
        self.assertEqual(counts, {'invalid-report': 15, 'report-too-large': 1})
        self.assertEqual(self.weekly()[1]['reports_received'], 0)

    def test_unknown_routes_and_windows_are_refused(self):
        self.start()
        weekly = '/v1/plugin-reports/weekly'
        for method, path, token, expected in (
                ('POST', '/other', self.write_token, (404, {'status': 'not-found'})), ('GET', '/v1/plugin-reports', self.read_token, (404, {'status': 'not-found'})),
                ('GET', weekly, self.read_token, (400, {'status': 'invalid-window'})), ('GET', weekly + '?plugin_id=figma-flow&end=2026-12-01', self.read_token, (400, {'status': 'invalid-window'})), ('GET', weekly + '?plugin_id=figma-flow&start=20261201', self.read_token, (400, {'status': 'invalid-window'})),
                ('GET', weekly + '?plugin_id=figma-flow&start=9999-12-31', self.read_token, (400, {'status': 'invalid-window'})), ('GET', weekly + '?plugin_id=figma-flow&start=2026-12-01', 'short', (403, {'status': 'forbidden'}))):
            with self.subTest(path=path):
                self.assertEqual(self.request(method, path, token), expected)
        self.assertEqual(self.raw(method='GET', path='http://[x/'), (400, {'status': 'invalid-window'}))

    def test_weekly_names_failures_gaps_and_small_samples(self):
        self.start()
        item = report()
        item['operations'] = [{'operation': 'selection-info', 'outcome': 'error', 'completed_count': 2, 'queue_ms': {'count': 2, 'sum': 10, 'cumulative_buckets': {'100': 2, '+Inf': 2}}}]
        item['live_changes'] = {'changes': [], 'gaps': [{'reason': 'native_overflow', 'count': 3}, {'reason': 'unknown', 'count': 0}]}
        item['delivery'] = dict.fromkeys(DELIVERY_FIELDS, 2)
        self.assertEqual(self.submit(item)[0], 201)
        result = self.weekly()[1]
        self.assertEqual(result['groups'][0]['warnings'], ['insufficient-samples'])
        self.assertIsNone(result['groups'][0]['histograms']['queue_ms'][0]['percentiles'])
        self.assertEqual((result['signals'][0]['delivery_reports'], result['signals'][0]['delivery']), (1, item['delivery']))
        self.assertIn({'schema': item['schema'], 'plugin_version': '1.2.2', 'signal': 'change-gap', 'reason': 'native_overflow', 'count': 3}, result['review_candidates'])
        self.assertEqual(len([row for row in result['review_candidates'] if row.get('signal') == 'change-gap']), 1)
        self.assertEqual(self.submit(report(day=3))[0], 201)
        with patch.object(collector, 'MAX_WEEKLY_ROWS', 1):
            self.assertEqual(self.weekly(), (400, {'status': 'invalid-window'}))

    def test_a_damaged_database_answers_unavailable(self):
        self.start()
        with sqlite3.connect(self.db) as db:
            db.executescript('DROP TABLE reports; DROP TABLE intake;')
        db.close()
        self.server.next_purge = 0
        self.assertEqual(self.submit(report()), (503, {'status': 'unavailable'}))
        self.assertEqual(self.weekly(), (503, {'status': 'unavailable'}))
        self.assertEqual(self.submit({}), (422, {'status': 'invalid-report'}))


if __name__ == '__main__':
    unittest.main()
