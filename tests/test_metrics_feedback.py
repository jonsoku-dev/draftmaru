"""Manual feedback reports: local interval deltas, strict allowlist, preview bytes and explicit submit."""
from __future__ import annotations

import argparse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import figma_control as control
import figma_workspace as workspace
import metrics
from metrics import cli as metrics_cli
from metrics import feedback

SECRETS = ('fixturefile', '123456:78123456', 'task-secret', 'user-1', 'doc text', 'Bearer', 'sk-live')


def terminal(hub, operation='selection-info', state='ok', queue_ms=200.0, plugin_ms=30.0):
    hub.record_source('operations', {
        'event': 'operation_terminal', 'task_kind': 'discover', 'operation': operation, 'state': state,
        'queue_ms': queue_ms, 'plugin_ms': plugin_ms, 'e2e_ms': queue_ms + plugin_ms, 'route': 'normal',
        'file_key': 'fixturefile', 'page_id': '123456:78123456', 'task_key': 'task-secret',
    })


def snapshot(hub):
    return json.loads(hub.render_pull('json')[1])


def utc(text):
    return datetime.strptime(text, '%Y-%m-%dT%H:%M:%S.%fZ')


class _RawCollector:
    """Answers the first request with a malformed status line, then 201; records every body."""

    def __init__(self):
        self.sock = socket.create_server(('127.0.0.1', 0))
        self.port, self.bodies = self.sock.getsockname()[1], []
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while len(self.bodies) < 2:  # On Linux, a socket does not close while a thread waits in accept.
            conn, _ = self.sock.accept()
            with conn:
                data = b''
                while b'\r\n\r\n' not in data:
                    data += conn.recv(65536)
                head, body = data.split(b'\r\n\r\n', 1)
                length = int([l for l in head.split(b'\r\n') if l.lower().startswith(b'content-length')][0].split(b':')[1])
                while len(body) < length:
                    body += conn.recv(65536)
                self.bodies.append(body)
                conn.sendall(b'NOT-HTTP garbage\r\n\r\n' if len(self.bodies) == 1 else
                             b'HTTP/1.1 201 Created\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')


class _Collector(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.server.bodies.append((body, self.headers.get('Authorization')))
        status = self.server.statuses.pop(0) if self.server.statuses else 201
        self.send_response(status)
        if status == 302:
            self.send_header('Location', f'http://127.0.0.1:{self.server.server_port}/elsewhere')
        self.end_headers()


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class FeedbackReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        env = patch.dict(os.environ, {'XDG_CONFIG_HOME': str(self.dir / 'xdg')})
        env.start()
        self.addCleanup(env.stop)
        self.root = self.dir / 'workspace'
        (self.dir / 'assigned.json').write_text('{"id":"998877"}', encoding='utf-8')
        workspace.init(self.root, self.dir / 'assigned.json')
        control.enable(self.root, 49210)
        cfg = metrics.default_config()
        cfg['enabled'] = True
        cfg['sources'] = {'operations': True, 'live_changes': True, 'workspace': True, 'quality': True, 'benchmark': False}
        cfg['privacy']['scope_labels'] = 'scoped'  # worst case: identifiers present in local labels
        cfg['pull'] = {'enabled': True, 'auth': 'control-token', 'formats': ['json']}
        metrics.save_config(metrics.workspace_config_path(self.root), cfg)
        self.addCleanup(self._drop_hub)

    def _drop_hub(self):
        with control.METRICS_HUBS_LOCK:
            hub = control.METRICS_HUBS.pop(str(self.root.resolve()), None)
        if hub is not None:
            hub.close()

    def hub(self):
        return control.get_metrics_hub(self.root, start_workers=False)

    def run_cli(self, *argv):
        parser = argparse.ArgumentParser()
        metrics_cli.register_metrics_subparser(parser.add_subparsers(dest='command'))
        return metrics_cli.run_metrics_cli(parser.parse_args(['metrics', *argv]))

    def collector(self, statuses=()):
        server = ThreadingHTTPServer(('127.0.0.1', 0), _Collector)
        server.bodies, server.statuses = [], list(statuses)
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_interval_delta_through_running_serve_is_allowlisted(self):
        settings = control.config(self.root)
        server = ThreadingHTTPServer(('127.0.0.1', 0), control.Handler)
        server.workspace, server.token = self.root, settings['token']
        settings['port'] = server.server_port
        workspace.atomic(self.root / 'control.json', workspace.encode(settings))
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        hub = self.hub()
        terminal(hub, queue_ms=985.0)  # before start: must not be counted
        start, report_path = self.dir / 'out' / 'start.json', self.dir / 'out' / 'report.json'
        code, _ = self.run_cli('feedback-start', '--workspace', str(self.root), '--out', str(start))
        self.assertEqual(code, 0)
        self.assertFalse(any(s in start.read_text() for s in SECRETS))
        terminal(hub, queue_ms=237.0)
        terminal(hub, queue_ms=20.0)
        terminal(hub, operation='read', state='error', queue_ms=4.0, plugin_ms=1.0)
        terminal(hub, operation='custom-private-op')
        hub.record_source('live_changes', {'events': [{'type': 'PROPERTY_CHANGE', 'origin': 'unknown'}],
                                           'gap_reason': 'native_overflow', 'file_key': 'fixturefile', 'page_id': '123456:78123456'})
        code, out = self.run_cli('feedback-end', '--workspace', str(self.root), '--start', str(start), '--out', str(report_path))
        self.assertEqual(code, 0, out)
        raw = report_path.read_bytes()
        self.assertEqual(oct(report_path.stat().st_mode & 0o777), '0o600')
        self.assertEqual(json.loads(out)['report_id'], json.loads(raw)['report_id'])
        report = json.loads(raw)
        self.assertEqual(report['interval'], 'complete')
        self.assertEqual(report['period'], json.loads(out)['period'])
        self.assertEqual(report['period']['start'], json.loads(start.read_bytes())['generated_at'])
        self.assertGreater(utc(report['period']['end_exclusive']), utc(report['period']['start']))
        self.assertEqual(report['plugin_version'], hub.plugin_version)
        rows = {(r['operation'], r['outcome']): r for r in report['operations']}
        self.assertEqual(set(rows), {('selection-info', 'ok'), ('read', 'error'), ('unknown', 'ok')})
        ok = rows[('selection-info', 'ok')]
        self.assertEqual(ok['completed_count'], 2)
        self.assertEqual(ok['queue_ms']['count'], 2)
        self.assertEqual(ok['queue_ms']['sum'], 257.0)
        self.assertEqual(ok['queue_ms']['cumulative_buckets']['25'], 1)
        self.assertEqual(ok['queue_ms']['cumulative_buckets']['250'], 2)
        self.assertEqual(ok['queue_ms']['cumulative_buckets']['+Inf'], 2)
        self.assertEqual(rows[('read', 'error')]['plugin_ms']['count'], 1)
        self.assertEqual(report['live_changes'], {
            'changes': [{'change_type': 'PROPERTY_CHANGE', 'origin': 'unknown', 'count': 1}],
            'gaps': [{'reason': 'native_overflow', 'count': 1}],
        })
        self.assertEqual(set(report['delivery']), {'export_ok', 'export_error', 'queue_dropped'})
        self.assertNotIn('os_family', report)
        self.assertFalse(any(s in raw.decode() for s in (*SECRETS, 'custom-private-op', str(self.root), 'instance')))
        self.assertEqual(feedback.validate_report(report), report)
        self.assertEqual(feedback.canonical_bytes(report), raw)
        self.assertEqual(self.run_cli('feedback-preview', '--report', str(report_path)), (0, raw.decode()))

        again = self.dir / 'out' / 'again.json'
        code, out = self.run_cli('feedback-end', '--workspace', str(self.root), '--start', str(start), '--out', str(again))
        self.assertNotEqual(json.loads(again.read_bytes())['report_id'], report['report_id'])
        code, out = self.run_cli('feedback-end', '--workspace', str(self.root), '--start', str(start), '--out', str(report_path))
        self.assertEqual(code, 2)
        self.assertIn('overwrite', json.loads(out)['error'])
        self.assertEqual(report_path.read_bytes(), raw)

        # Back-to-back intervals inside one second share a border and never overlap.
        periods = []
        for index in range(2):
            s_path, r_path = self.dir / 'seq' / f's{index}.json', self.dir / 'seq' / f'r{index}.json'
            self.assertEqual(self.run_cli('feedback-start', '--workspace', str(self.root), '--out', str(s_path))[0], 0)
            terminal(hub)
            code, out = self.run_cli('feedback-end', '--workspace', str(self.root), '--start', str(s_path), '--out', str(r_path))
            self.assertEqual(code, 0, out)
            periods.append(json.loads(r_path.read_bytes())['period'])
            self.assertEqual(json.loads(r_path.read_bytes())['operations'][0]['completed_count'], 1)
        self.assertLessEqual(utc(periods[0]['end_exclusive']), utc(periods[1]['start']))
        self.assertLess((utc(periods[1]['end_exclusive']) - utc(periods[0]['start'])).total_seconds(), 1.0)

        # Attribution follows the running hub, not the CLI's manifest.
        hub.plugin_version = '9.8.7'
        s_path, r_path = self.dir / 'seq' / 'mixed-start.json', self.dir / 'seq' / 'mixed.json'
        self.run_cli('feedback-start', '--workspace', str(self.root), '--out', str(s_path))
        self.run_cli('feedback-end', '--workspace', str(self.root), '--start', str(s_path), '--out', str(r_path))
        self.assertEqual(json.loads(r_path.read_bytes())['plugin_version'], '9.8.7')

    def test_named_cli_reports_actionable_errors(self):
        def cli(*argv):
            done = subprocess.run([sys.executable, '-B', str(ROOT / 'tools' / 'figma_control.py'), 'metrics', *argv],
                                  capture_output=True, text=True, timeout=60, env=os.environ)
            return done.returncode, json.loads(done.stdout)['error'] if done.stdout else done.stderr

        code, error = cli('feedback-start', '--workspace', str(self.root), '--out', str(self.dir / 's.json'))
        self.assertEqual(code, 2)
        self.assertIn('running serve', error)
        self.assertFalse((self.dir / 's.json').exists())
        stale = self.dir / 'stale.json'
        stale.write_text('{"schema":"figma-flow-feedback-start-v0"}')
        os.chmod(stale, 0o600)
        code, error = cli('feedback-end', '--workspace', str(self.root), '--start', str(stale), '--out', str(self.dir / 'r.json'))
        self.assertEqual((code, 'run feedback-start again' in error), (2, True))
        os.chmod(stale, 0o644)
        code, error = cli('feedback-end', '--workspace', str(self.root), '--start', str(stale), '--out', str(self.dir / 'r.json'))
        self.assertEqual((code, 'owner-only' in error), (2, True))
        code, error = cli('feedback-start', '--workspace', str(self.root), '--out', str(stale))
        self.assertEqual((code, 'overwrite' in error), (2, True))
        bad = self.dir / 'bad-report.json'
        bad.write_text('{"schema":"figma-flow-feedback-v1","file_key":"fixturefile"}')
        os.chmod(bad, 0o600)
        code, error = cli('feedback-preview', '--report', str(bad))
        self.assertEqual((code, 'report keys' in error, 'fixturefile' in error), (2, True, False))
        code, error = cli('feedback-submit', '--report', str(bad), '--url', 'https://collector.invalid/v1')
        self.assertEqual(code, 2)
        self.assertNotIn(str(self.dir), error)

    def test_concurrent_exports_never_replace_a_file(self):
        target = self.dir / 'race' / 'report.json'
        outcomes = []

        def write(index):
            try:
                feedback.write_new(target, f'{index}\n'.encode())
                outcomes.append(index)
            except ValueError:
                outcomes.append(None)

        threads = [threading.Thread(target=write, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        winners = [o for o in outcomes if o is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(target.read_text(), f'{winners[0]}\n')
        self.assertEqual(oct(target.stat().st_mode & 0o777), '0o600')

    def test_restart_and_counter_reset_are_explicit_and_carry_no_counts(self):
        hub = self.hub()
        terminal(hub)
        start = feedback.totals(snapshot(hub))
        terminal(hub)
        restarted = metrics.MetricsHub(self.root, start_workers=False)
        self.addCleanup(restarted.close)
        terminal(restarted)
        terminal(restarted)
        restarted.plugin_version = '1.2.3'  # mixed runtimes across a restart: attribute to the end runtime
        report = feedback.build_report(start, feedback.totals(snapshot(restarted)), include_os=True)
        self.assertEqual((report['interval'], report['plugin_version']), ('process_restart', '1.2.3'))
        self.assertEqual(report['operations'], [])
        self.assertNotIn('delivery', report)
        self.assertIn(report['os_family'], feedback.OS_FAMILIES)

        end = feedback.totals(snapshot(hub))
        end['operations']['selection-info|ok']['completed_count'] = 0
        reset = feedback.build_report(start, end)
        self.assertEqual((reset['interval'], reset['operations']), ('counter_reset', []))
        with self.assertRaisesRegex(ValueError, 'same instant'):
            feedback.build_report(start, start)
        tampered = dict(end, plugin_version='0.0.1')
        with self.assertRaisesRegex(ValueError, 'does not match'):
            feedback.build_report(start, tampered)
        injected = json.loads(json.dumps(start))
        injected['operations']['fixturefile|ok'] = {'completed_count': 1}
        with self.assertRaisesRegex(ValueError, 'allowlist'):
            feedback.validate_start(injected)

    def test_validator_rejects_anything_outside_the_allowlist(self):
        base = {
            'schema': feedback.SCHEMA, 'plugin_id': 'figma-flow', 'plugin_version': '1.2.2',
            'report_id': str(uuid.uuid4()), 'period': {'start': '2026-12-01T00:00:00Z', 'end_exclusive': '2026-12-02T00:00:00Z'},
            'interval': 'complete',
            'operations': [{'operation': 'selection-info', 'outcome': 'ok', 'completed_count': 40, 'queue_ms': {
                'count': 40, 'sum': 12800, 'cumulative_buckets': {'1000': 40, '100': 7, '+Inf': 40, '250': 18, '500': 33}}}],
        }
        normalized = feedback.validate_report(base)
        self.assertEqual(list(normalized['operations'][0]['queue_ms']['cumulative_buckets']), ['100', '250', '500', '1000', '+Inf'])

        def bad(mutate):
            payload = json.loads(json.dumps(base))
            mutate(payload)
            with self.assertRaises(ValueError):
                feedback.validate_report(payload)

        bad(lambda p: p.update(file_key='fixturefile'))
        bad(lambda p: p['operations'][0].update(file_key='fixturefile'))
        bad(lambda p: p['operations'][0].update(operation='/Users/me/project'))
        mixed = json.loads(json.dumps(base))
        mixed['period'] = {'start': '2026-12-01T00:00:00Z', 'end_exclusive': '2026-12-01T00:00:00.000001Z'}
        self.assertEqual(feedback.validate_report(mixed)['period'], mixed['period'])
        bad(lambda p: p['period'].update(start='2026-12-01'))
        bad(lambda p: p['period'].update(start='2026-12-01T00:00:00.5Z'))
        bad(lambda p: p['period'].update(start='2026-12-01T00:00:00.000000+00:00'))
        bad(lambda p: p['period'].update(end_exclusive=p['period']['start']))
        bad(lambda p: p['period'].update(end_exclusive='2027-02-01T00:00:00Z'))
        bad(lambda p: p.update(report_id=p['report_id'].upper()))
        bad(lambda p: p.update(report_id='00000000-0000-1000-8000-000000000000'))
        bad(lambda p: p.update(interval='process_restart'))
        bad(lambda p: p.update(os_family='Darwin 25.6.0'))
        bad(lambda p: p.update(live_changes={'changes': [{'change_type': 'x', 'origin': 'unknown', 'count': 1}], 'gaps': []}))
        bad(lambda p: p['operations'][0]['queue_ms']['cumulative_buckets'].update({'250': 50}))
        bad(lambda p: p['operations'][0]['queue_ms']['cumulative_buckets'].update({'100.0': 7}))
        bad(lambda p: p['operations'][0]['queue_ms'].update(sum=float('nan')))
        bad(lambda p: p['operations'].append(dict(p['operations'][0])))
        bad(lambda p: p['operations'][0].update(completed_count=True))

    def write_report(self):
        report = feedback.validate_report({
            'schema': feedback.SCHEMA, 'plugin_id': 'figma-flow', 'plugin_version': '1.2.2', 'report_id': str(uuid.uuid4()),
            'period': {'start': '2026-12-01T00:00:00Z', 'end_exclusive': '2026-12-01T01:00:00Z'},
            'interval': 'complete', 'operations': [],
        })
        path = self.dir / 'report.json'
        path.write_bytes(feedback.canonical_bytes(report))
        os.chmod(path, 0o600)
        return path, report

    def test_submit_retries_identical_bytes_and_stops_on_conflict(self):
        path, report = self.write_report()
        server = self.collector([503, 201])
        url = f'http://127.0.0.1:{server.server_port}/v1/plugin-reports'
        with patch.dict(os.environ, {'FEEDBACK_TOKEN': 'sk-live-123'}):
            result = feedback.submit(path, url, headers={'Authorization': 'Bearer ${FEEDBACK_TOKEN}'}, sleep=lambda _s: None)
        self.assertEqual((result['status'], result['attempts'], result['http_status']), ('accepted', 2, 201))
        self.assertEqual(result['report_id'], report['report_id'])
        self.assertEqual([b for b, _ in server.bodies], [path.read_bytes()] * 2)
        self.assertEqual(server.bodies[0][1], 'Bearer sk-live-123')
        self.assertNotIn('sk-live', json.dumps(result))

        server.statuses = [409]
        self.assertEqual(feedback.submit(path, url, sleep=lambda _s: None)['status'], 'conflict')
        server.statuses = [302]
        redirected = feedback.submit(path, url, sleep=lambda _s: None)
        self.assertEqual((redirected['status'], redirected['attempts']), ('failed', 1))
        self.assertEqual(len(server.bodies), 4)

        raw_server = _RawCollector()
        self.addCleanup(raw_server.sock.close)
        retried = feedback.submit(path, f'http://127.0.0.1:{raw_server.port}/v1', sleep=lambda _s: None)
        self.assertEqual((retried['status'], retried['attempts'], retried['failed_attempts']), ('accepted', 2, 1))
        self.assertEqual(raw_server.bodies, [path.read_bytes()] * 2)
        raw_server.sock.close()
        down = feedback.submit(path, f'http://127.0.0.1:{raw_server.port}/v1', max_retries=1, sleep=lambda _s: None)
        self.assertEqual((down['status'], down['failed_attempts'], down['error']), ('failed', 2, 'connection_failed'))

        code, out = self.run_cli('feedback-submit', '--report', str(path), '--url', url, '--max-retries', '0')
        self.assertEqual((code, json.loads(out)['status']), (0, 'accepted'))
        code, out = self.run_cli('feedback-submit', '--report', str(path), '--url', 'http://collector.example/v1')
        self.assertEqual(code, 2)
        self.assertIn('https', json.loads(out)['error'])

    def test_edited_report_is_not_previewed_or_submitted(self):
        path, _report = self.write_report()
        data = json.loads(path.read_bytes())
        data['note'] = 'doc text'
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')
        self.assertEqual(self.run_cli('feedback-preview', '--report', str(path))[0], 2)
        path.write_bytes(path.read_bytes().replace(b',\n  "note": "doc text"', b'').replace(b'  "note": "doc text",\n', b'') + b' ')
        with self.assertRaisesRegex(ValueError, 'differ'):
            feedback.submit(path, 'http://127.0.0.1:9/x')


if __name__ == '__main__':
    unittest.main()
