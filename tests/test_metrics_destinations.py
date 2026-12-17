"""Explicit diagnostic egress reaches only a fake or injected destination."""
from __future__ import annotations

import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

from metrics import destinations, feedback


class _Receiver(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers['Content-Length']))
        self.server.calls.append((self.path, raw, dict(self.headers.items())))
        status = self.server.statuses.pop(0)
        self.send_response(status)
        if status == 307:
            self.send_header('Location', '/redirected')
        self.end_headers()
        self.wfile.write(b'private receiver response')


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class DestinationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.workspace = self.root / 'workspace'
        self.workspace.mkdir()
        self.config = self.workspace / 'metrics-destinations.json'
        self.report = self.root / 'feedback.json'
        self.data = feedback.validate_report({
            'schema': feedback.SCHEMA, 'plugin_id': 'figma-flow', 'plugin_version': '1.2.2',
            'report_id': '305b6a7d-68a4-407d-a36c-1e1f408ecfc6',
            'period': {'start': '2026-12-02T00:00:00Z', 'end_exclusive': '2026-12-03T00:00:00Z'},
            'interval': 'complete',
            'operations': [{'operation': 'selection-info', 'outcome': 'ok', 'completed_count': 7}],
        })
        self.raw = feedback.canonical_bytes(self.data)
        feedback.write_new(self.report, self.raw)
        self.parser = argparse.ArgumentParser()
        destinations.register_destination_subparser(self.parser.add_subparsers(dest='metrics_action'))

    def command(self, action, *args, workspace=None):
        parsed = self.parser.parse_args(['destination', action, '--workspace', str(workspace or self.workspace), *args])
        code, output = destinations.run_destination(parsed)
        self.assertNotIn('secret-test', output)
        self.assertNotIn('private receiver response', output)
        return code, json.loads(output)

    def configure(self, kind, *, bearer_ref=None, url_ref='${METRICS_URL}'):
        args = ('--bearer-ref', bearer_ref) if bearer_ref else ()
        code, output = self.command('set', '--name', 'team', '--type', kind, '--url-ref', url_ref, *args)
        self.assertEqual(code, 0, output)

    def send(self, *args, report=None):
        return self.command('send', '--name', 'team', '--report', str(report or self.report), *args)

    def receiver(self, statuses):
        server = ThreadingHTTPServer(('127.0.0.1', 0), _Receiver)
        server.statuses, server.calls = list(statuses), []
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, f'http://127.0.0.1:{server.server_port}/reports'

    def test_settings_are_workspace_only_private_and_network_free(self):
        other = self.root / 'other'
        other.mkdir()
        with (patch.object(destinations, '_OPENER') as opener,
              patch.object(destinations, 'SecretResolver') as resolver):
            self.assertEqual(self.command('list'), (0, {'destinations': []}))
            self.assertFalse(self.config.exists())
            self.configure('slack')
            self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.command('list'), (0, {'destinations': [
                {'name': 'team', 'type': 'slack', 'bearer_configured': False},
            ]}))
            self.assertEqual(self.command('list', workspace=other), (0, {'destinations': []}))
            self.assertEqual(self.command('remove', '--name', 'team'), (0, {'removed': 'team'}))
            self.assertEqual(self.command('list'), (0, {'destinations': []}))
            self.assertFalse((self.workspace / 'metrics.json').exists())
            self.assertNotIn('https://', self.config.read_text())
            resolver.assert_not_called()
            opener.open.assert_not_called()

        self.config.chmod(0o644)
        self.assertEqual(self.command('list')[0], 2)
        self.config.unlink()
        self.config.symlink_to(self.root / 'missing')
        self.assertEqual(self.command('list')[0], 2)

    def test_rest_sends_exact_report_and_one_idempotency_key_across_retries(self):
        server, url = self.receiver([503, 201])
        token_file = self.root / 'bearer'
        token_file.write_text('secret-test-rest\n')
        token_file.chmod(0o600)
        self.configure('rest', bearer_ref=f'file:{token_file}')
        with patch.dict(os.environ, {
            'METRICS_URL': url, 'HTTP_PROXY': 'http://127.0.0.1:9', 'NO_PROXY': '',
        }):
            code, dry = self.send('--dry-run')
            self.assertEqual(code, 0, dry)
            self.assertEqual(dry['attempts'], 0)
            self.assertEqual(dry['sha256'], hashlib.sha256(self.raw).hexdigest())
            self.assertEqual(server.calls, [])
            code, sent = self.send()
        self.assertEqual(code, 0, sent)
        self.assertEqual((sent['status'], sent['attempts']), ('accepted', 2))
        self.assertEqual(len(server.calls), 2)
        for path, body, headers in server.calls:
            self.assertEqual(path, '/reports')
            self.assertEqual(body, self.raw)
            self.assertEqual(headers['Idempotency-Key'], self.data['report_id'])
            self.assertEqual(headers['Content-Type'], 'application/json')
            self.assertEqual(headers['Authorization'], 'Bearer secret-test-rest')
        self.assertNotIn('secret-test-rest', self.config.read_text())

    def test_rest_rejects_redirect_without_forwarding_request(self):
        server, url = self.receiver([307])
        self.configure('rest')
        with patch.dict(os.environ, {'METRICS_URL': url}):
            code, sent = self.send()
        self.assertEqual(code, 2)
        self.assertEqual((sent['http_status'], sent['attempts']), (307, 1))
        self.assertEqual([call[0] for call in server.calls], ['/reports'])

    def test_slack_posts_only_counts_and_never_replays_uncertain_result(self):
        self.configure('slack')
        url = 'https://hooks.slack.com/services/T000/B000/secrettest'
        with (patch.dict(os.environ, {'METRICS_URL': url}),
              patch.object(destinations, '_OPENER') as opener):
            code, dry = self.send('--dry-run')
            self.assertEqual(code, 0, dry)
            self.assertIn('7 OK', dry['text'])
            opener.open.assert_not_called()

            opener.open.side_effect = TimeoutError(url)
            code, sent = self.send()
            self.assertEqual(code, 2)
            self.assertEqual(sent['status'], 'uncertain')
            self.assertNotIn('secrettest', json.dumps(sent))
            opener.open.assert_called_once()
            request = opener.open.call_args.args[0]
            self.assertEqual(request.full_url, url)
            self.assertEqual(request.get_method(), 'POST')
            self.assertEqual(request.get_header('Content-type'), 'application/json')
            self.assertEqual(json.loads(request.data), {'text': dry['text']})
            for withheld in ('selection-info', self.data['report_id'], 'secrettest'):
                self.assertNotIn(withheld, request.data.decode())

            opener.reset_mock()
            opener.open.side_effect = HTTPError(url, 429, 'secret-test', {'Retry-After': '42'}, io.BytesIO())
            code, sent = self.send()
            self.assertEqual(code, 2)
            self.assertEqual((sent['status'], sent['retry_after_seconds']), ('rate_limited', 42))
            opener.open.assert_called_once()

            opener.reset_mock()
            opener.open.side_effect = None
            opener.open.return_value.__enter__.return_value = Mock(status=200)
            self.assertEqual(self.send()[0], 0)
            opener.open.assert_called_once()

    def test_invalid_reference_url_or_report_prevents_network(self):
        with patch.object(destinations, '_OPENER') as opener:
            code, _ = self.command('set', '--name', 'team', '--type', 'slack',
                                   '--url-ref', 'https://hooks.slack.com/services/T/B/secrettest')
            self.assertEqual(code, 2)
            self.assertFalse(self.config.exists())
            self.configure('rest', bearer_ref='${METRICS_TOKEN}')
            for url in (
                'http://collector.example/reports',
                'https://collector.example/reports?token=secret-test',
                'https://secret-test@collector.example/reports',
                'http://127.0.0.1.example/reports',
                'http://[::1]example/reports',
            ):
                with self.subTest(url=url), patch.dict(
                    os.environ, {'METRICS_URL': url, 'METRICS_TOKEN': 'valid-secret-token'}
                ):
                    code, payload = self.send()
                    self.assertEqual(code, 2)
                    self.assertIn('REST requires HTTPS or loopback HTTP', payload['error'])
            with patch.dict(os.environ, {
                'METRICS_URL': 'https://collector.example/reports', 'METRICS_TOKEN': 'secret-test\r\nInjected: value',
            }):
                code, payload = self.send()
                self.assertEqual(code, 2)
                self.assertIn('valid token', payload['error'])
            self.report.write_bytes(self.raw + b' ')
            with patch.dict(os.environ, {
                'METRICS_URL': 'https://collector.example/reports', 'METRICS_TOKEN': 'valid-secret-token',
            }):
                code, payload = self.send()
                self.assertEqual(code, 2)
                self.assertIn('unedited, owner-only report', payload['error'])
            self.configure('slack')
            with patch.dict(os.environ, {'METRICS_URL': 'https://hooks.slack.com.example/services/T/B/secrettest'}):
                self.report.write_bytes(self.raw)
                code, payload = self.send()
                self.assertEqual(code, 2)
                self.assertIn('Slack requires an HTTPS incoming webhook URL', payload['error'])
            opener.open.assert_not_called()

    def test_diagnostics_uses_same_exact_bytes_and_safe_slack_projection(self):
        from metrics.improvement import validate_diagnostics

        report = validate_diagnostics({
            'schema': 'figma-flow-local-diagnostics-v1', 'plugin_id': 'figma-flow',
            'report_id': self.data['report_id'], 'period': self.data['period'],
            'checks': [{'version': '1.2.2', 'operation': 'apply', 'verified': 3, 'needs_retouch': 1, 'unknown': 2}],
            'versions': [{'version': '1.2.2', 'verified': 3, 'needs_retouch': 1, 'unknown': 2, 'retouch_rate': 0.25}],
            'candidates': [],
        })
        report_path = self.root / 'diagnostics.json'
        raw = feedback.canonical_bytes(report)
        feedback.write_new(report_path, raw)
        server, url = self.receiver([201])
        self.configure('rest')
        with patch.dict(os.environ, {'METRICS_URL': url}):
            code, sent = self.send(report=report_path)
        self.assertEqual(code, 0, sent)
        self.assertEqual(server.calls[0][1], raw)
        self.assertEqual(server.calls[0][2]['Idempotency-Key'], report['report_id'])
        self.configure('slack')
        with (patch.dict(os.environ, {'METRICS_URL': 'https://hooks.slack.com/services/T/B/secrettest'}),
              patch.object(destinations, '_OPENER') as opener):
            code, dry = self.send('--dry-run', report=report_path)
            self.assertEqual(code, 0, dry)
            self.assertIn('3 verified, 1 to retouch, 2 unknown', dry['text'])
            self.assertNotIn('1.2.2', dry['text'])
            self.assertNotIn('apply', dry['text'])
            opener.open.assert_not_called()
