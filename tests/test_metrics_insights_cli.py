"""Headless acceptance through accepted native receipts and real metrics CLI calls."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from tests import test_metrics_retouch


control = test_metrics_retouch.control
workspace = test_metrics_retouch.workspace
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == 'posix', 'Private workspaces require POSIX')
class MetricsInsightsCliTests(unittest.TestCase):
    def setUp(self):
        fixture = test_metrics_retouch.RetouchReceiptTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.fixture = fixture
        self.root = fixture.root
        self.addCleanup(self.close_hub)

    def close_hub(self):
        hub = control.METRICS_HUBS.pop(str(self.root.resolve()), None)
        if hub is not None:
            hub.flush_all()
            hub.close()

    def metrics_process(self, *args, env=None):
        return subprocess.run(
            [sys.executable, '-B', str(ROOT / 'tools/figma_control.py'), 'metrics', *args],
            env=env, capture_output=True, text=True, timeout=20,
        )

    def run_cli(self, *args, env=None):
        completed = self.metrics_process(*args, '--workspace', str(self.root), env=env)
        self.assertEqual(completed.returncode, 0, completed.stderr or completed.stdout)
        return json.loads(completed.stdout)

    def accept(self, readback, payload):
        body = {**payload, 'status': 'ok', 'readback_json': json.dumps(readback)}
        self.assertTrue(control.result(self.root, body)['accepted'])

    def claim_another_apply(self):
        control.enqueue(self.root, 'retouch', 'apply', 'fixturefile', '12:1',
                        self.fixture.payload['revision'], 120)
        data = control.poll(self.root, {'session_id': 'plugin-session-1', 'file_key': 'fixturefile',
                                        'page_id': '12:1', 'runtime': workspace.current(self.root)['runtime']})
        return {key: data['operation'][key] for key in self.fixture.payload}

    def test_default_local_receipts_to_cli_diagnostics_and_rest(self):
        screen = {'coverage': {'complete': False, 'last_text': {'status': 'missing'}}}
        partial_web = self.fixture.web(screen)
        self.accept(partial_web, self.fixture.payload)
        self.accept(partial_web, self.fixture.payload)
        self.accept(partial_web, self.claim_another_apply())
        self.accept({
            'schema': 'figma-flow-native-edit-readback-v1',
            'native_edit': {'applied': None, 'mutation_state': 'partial', 'core_completed': True},
            'rollback_conflicts': [{'kind': 'post-apply-readback-failed', 'actual': 'private-marker'}],
        }, self.claim_another_apply())
        self.accept(self.fixture.web({
            'reused': True, 'coverage': {'complete': True, 'last_text': {'status': 'verified'}},
            'fallbacks': [], 'unsupported': [],
        }), self.claim_another_apply())
        self.close_hub()

        self.assertFalse((self.root / 'metrics.json').exists())
        journal = self.root / 'metrics-local/events.jsonl'
        events = journal.read_bytes()
        accepted = [row for row in map(json.loads, events.splitlines())
                    if row['name'] == 'figma_flow_operations_total']
        self.assertEqual(len(accepted), 4)
        self.assertTrue(all(row['context']['file_key'] == 'fixturefile' and row['context']['page_id'] == '12:1'
                            for row in accepted))
        self.assertNotIn(b'private-marker', events)
        self.assertEqual(journal.stat().st_mode & 0o777, 0o600)
        report = self.root.parent / 'diagnostics.json'
        diagnostics = self.run_cli('improve', '--out', str(report))
        self.assertNotIn('fixturefile', json.dumps(diagnostics))
        self.assertEqual(diagnostics['versions'][0]['needs_retouch'], 2)
        self.assertEqual(diagnostics['versions'][0]['unknown'], 2)
        self.assertEqual({row['reason'] for row in diagnostics['candidates']},
                         {'web-bottom-missing', 'web-partial-coverage'})
        self.assertTrue(all(row['count'] == 2 for row in diagnostics['candidates']))
        self.assertEqual(journal.read_bytes(), events)

        captured = []

        class Receiver(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = self.rfile.read(int(self.headers['Content-Length']))
                captured.append((self.path, self.headers['Idempotency-Key'], payload))
                self.send_response(201)
                self.end_headers()

            def log_message(self, *_args):
                pass

        with HTTPServer(('127.0.0.1', 0), Receiver) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
            thread.start()
            try:
                env = {**os.environ, 'TEST_METRICS_URL': f'http://127.0.0.1:{server.server_port}/records'}
                self.run_cli('destination', 'set', '--name', 'quality', '--type', 'rest',
                             '--url-ref', '${TEST_METRICS_URL}', env=env)
                send = ('destination', 'send', '--name', 'quality', '--report', str(report))
                self.assertEqual(self.run_cli(*send, '--dry-run', env=env)['status'], 'dry_run')
                self.assertEqual(captured, [])
                self.assertEqual(self.run_cli(*send, env=env)['status'], 'accepted')
                self.assertEqual(captured, [('/records', diagnostics['report_id'], report.read_bytes())])
            finally:
                server.shutdown()
                thread.join(timeout=5)
        journal.chmod(0o644)
        denied = self.metrics_process('improve', '--workspace', str(self.root))
        self.assertEqual(denied.returncode, 2, denied.stdout)
        self.assertIn('owner-only', json.loads(denied.stdout)['error'])

    def test_workspace_settings_keep_global_opt_out_and_hide_inherited_secrets(self):
        from metrics.config import default_config, save_config, user_config_path

        # Isolate this test within the already private test runner environment.
        with patch.dict(os.environ, {'XDG_CONFIG_HOME': str(self.root.parent / 'config')}):
            config = default_config()
            config['enabled'] = False
            config['pull'].update(auth='bearer-secret', bearer_secret='test-bearer-value')
            config['sinks'] = [{
                'id': 'test-sink', 'type': 'http-json', 'url': 'http://127.0.0.1:20000/private-endpoint',
                'headers': {'Authorization': 'Bearer test-sink-value'},
            }]
            save_config(user_config_path(), config, registry=control.metrics.default_registry())
            before = user_config_path().read_bytes()
            initial = self.run_cli('init')['config']
            self.assertFalse(initial['enabled'])
            pull = self.run_cli('set-pull', '--enabled', 'false')['pull']
            visible = json.dumps({'config': initial, 'pull': pull})
            for value in ('test-bearer-value', 'test-sink-value', 'private-endpoint'):
                self.assertNotIn(value, visible)
            self.assertEqual(user_config_path().read_bytes(), before)
            self.assertNotIn('enabled', json.loads((self.root / 'metrics.json').read_bytes()))
            self.accept(self.fixture.web({'coverage': {'complete': False}}), self.fixture.payload)
            self.close_hub()
            self.assertFalse((self.root / 'metrics-local').exists())

    def test_legacy_sink_configuration_does_not_echo_credentials(self):
        url = 'http://127.0.0.1:20000/ingest?token=fixture-query-credential'
        header = 'Authorization=Bearer fixture-header-credential'
        result = self.run_cli('add-sink', '--id', 'private', '--type', 'http-json',
                              '--url', url, '--header', header)
        self.assertEqual(result['sink']['id'], 'private')
        output = json.dumps(result)
        self.assertNotIn('fixture-query-credential', output)
        self.assertNotIn('fixture-header-credential', output)
        stored = json.loads((self.root / 'metrics.json').read_bytes())['sinks'][0]
        self.assertEqual(stored['url'], url)
        self.assertEqual(stored['headers']['Authorization'], 'Bearer fixture-header-credential')

    def test_global_init_keeps_legacy_export_dormant_and_rejects_combined_overflow(self):
        from metrics.config import load_effective_config, save_config, user_config_path

        registry = control.metrics.default_registry()
        local = self.root / 'metrics.json'
        sink = {'id': 'workspace-sink', 'type': 'http-json', 'url': 'http://127.0.0.1:20000/'}
        save_config(local, {'schema': registry.schema['configSchema'], 'sinks': [sink]},
                    registry=registry, preserve_layer=True)
        before = local.read_bytes()
        with patch.dict(os.environ, {'XDG_CONFIG_HOME': str(self.root.parent / 'config')}):
            init = self.metrics_process('init', '--global')
            self.assertEqual(init.returncode, 0, init.stdout)
            self.assertEqual(set(json.loads(user_config_path().read_bytes())), {'schema'})
            config, provenance = load_effective_config(self.root, registry=registry)
            self.assertTrue(config['enabled'])
            self.assertFalse(provenance['export_enabled'])
            sinks = [{**sink, 'id': f'global-{i}'} for i in range(registry.schema['limits']['maxSinks'] - 1)]
            save_config(user_config_path(), {'schema': registry.schema['configSchema'], 'sinks': sinks},
                        registry=registry, preserve_layer=True)
            edit = self.metrics_process('add-sink', '--workspace', str(self.root), '--id', 'overflow',
                                        '--type', 'http-json', '--url', sink['url'])
            self.assertEqual(edit.returncode, 2, edit.stderr or edit.stdout)
            self.assertEqual(local.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
