"""Local metrics privacy, compatibility, and durable storage checks."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))

import metrics
from metrics import journal


@unittest.skipUnless(os.name == 'posix', 'Private workspaces require POSIX')
class LocalJournalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        settings = patch.dict(os.environ, {'XDG_CONFIG_HOME': str(root / 'config')})
        settings.start()
        self.addCleanup(settings.stop)
        self.workspace = root / 'workspace'
        self.workspace.mkdir(mode=0o700)
        self.directory = self.workspace / 'metrics-local'
        self.active = self.directory / 'events.jsonl'
        self.schema = metrics.default_config()['schema']

    def hub(self, *, workers=False):
        hub = metrics.MetricsHub(self.workspace, start_workers=workers)
        self.addCleanup(hub.close)
        return hub

    def config(self, *, global_config=False, **config):
        path = metrics.user_config_path() if global_config else metrics.workspace_config_path(self.workspace)
        return metrics.save_config(path, {'schema': self.schema, **config}, preserve_layer=True)

    def rows(self):
        return list(journal.iter_local_events(self.workspace))

    @staticmethod
    def operation(hub, value=1):
        hub.inc('figma_flow_operations_total', value, {'task_kind': 'discover', 'operation': 'read', 'state': 'ok'})

    def test_default_records_strict_operation_and_quality_samples_asynchronously(self):
        hub = self.hub(workers=True)
        self.assertTrue(hub.is_enabled())
        self.assertFalse(hub.is_pull_enabled('json'))
        self.assertEqual(self.rows(), [])
        self.assertFalse(self.directory.exists())
        hub.record_source('operations', {
            'event': 'operation_terminal', 'task_kind': 'discover', 'operation': 'native-summary',
            'state': 'ok', 'e2e_ms': 45, 'readback_bytes': 12000, 'file_key': 'private-file',
            'page_id': 'private-page', 'task_key': 'private-task', 'readback': 'private-readback',
        })
        hub.record_source('quality', {'passed': False, 'strict': True, 'errors': 2, 'warnings': 1})
        hub.record_source('operations', {'event': 'operation_terminal', 'task_kind': 'private-project',
                                         'operation': 'private-command', 'state': 'private-result'})
        hub.inc('unregistered-private-metric')
        hub.observe('figma_flow_operation_plugin_ms', float('inf'),
                    {'task_kind': 'discover', 'operation': 'read', 'state': 'ok'})
        self.assertEqual(hub.record_source('live_changes', {'gap_reason': 'unavailable'}), 0)
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and len(self.rows()) < 6:
            time.sleep(0.05)
        rows = self.rows()
        self.assertCountEqual([row['name'] for row in rows], [
            'figma_flow_operations_total', 'figma_flow_operation_e2e_ms', 'figma_flow_readback_bytes',
            'figma_flow_quality_checks_total', 'figma_flow_quality_issues_total', 'figma_flow_quality_issues_total',
        ])
        for row in rows:
            self.assertEqual(set(row), {'name', 'kind', 'source', 'labels', 'value',
                                        'plugin_version', 'timestamp_unix', 'timestamp_iso'})
            self.assertEqual(row['plugin_version'], hub.plugin_version)
        self.assertNotIn('private-', self.active.read_text())
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.active.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.rows(), list(journal.iter_local_events(self.workspace)))

    def test_sparse_layers_preserve_explicit_opt_out_and_legacy_egress(self):
        custom_path = self.workspace / 'custom.jsonl'
        sink = {'id': 'configured', 'type': 'jsonl-file', 'path': str(custom_path)}
        self.config(global_config=True, enabled=False, sources={'operations': False, 'quality': False})
        saved = self.config(sources={'operations': True}, sinks=[sink], pull={'enabled': True})
        self.assertNotIn('enabled', saved)
        hub = self.hub()
        self.assertFalse(hub.is_enabled())
        self.operation(hub)
        self.assertFalse(hub.flush_all())
        self.assertFalse(self.directory.exists())
        self.config(global_config=True, sources={'quality': False})
        self.assertTrue(hub.is_enabled())
        self.assertFalse(hub.source_enabled('quality'))
        self.assertFalse(hub.is_pull_enabled('json'))
        self.operation(hub)
        hub.flush_all()
        self.assertEqual(len(self.rows()), 1)
        self.assertFalse(custom_path.exists())
        self.config(enabled=False)
        self.operation(hub)
        hub.flush_all()
        self.assertEqual(len(self.rows()), 1)

    def test_optional_sink_stays_separate_and_local_observation_is_never_exported(self):
        custom_path = self.workspace / 'custom.jsonl'
        self.config(enabled=True, sinks=[{'id': 'configured', 'type': 'jsonl-file', 'path': str(custom_path)}],
                    pull={'enabled': True}, privacy={'scope_labels': 'scoped', 'static_tags': {'team': 'private-team'}})
        hub = self.hub()
        self.assertTrue(hub.is_pull_enabled('json'))
        hub.record_source('operations', {'event': 'operation_terminal', 'task_kind': 'discover',
                                         'operation': 'read', 'state': 'ok', 'file_key': 'private-file'})
        self.assertTrue(hub.flush_all()['configured'].ok)
        hub.record_source('quality', {'passed': False, 'strict': True, 'errors': 1})
        hub.emit_local_event('figma_flow_quality_checks_total', {'passed': 'true', 'strict': 'false', 'page_id': 'private-page'})
        hub.reload(force=True)
        # The journal queue survives unrelated config reloads.
        self.assertEqual(set(hub.flush_all()), {'configured'})
        self.assertEqual(len(self.rows()), 4)
        self.assertNotIn('private-', self.active.read_text())
        external = [json.loads(line) for line in custom_path.read_text().splitlines()]
        self.assertEqual([row['name'] for row in external], ['figma_flow_operations_total'])
        self.assertEqual(external[0]['labels']['file_key'], 'private-file')
        self.assertNotIn('figma_flow_quality_checks_total', {row['name'] for row in hub.snapshot().counters})

    def test_rotation_restart_and_interrupted_tail(self):
        with patch.multiple(journal, MAX_BYTES=1024, MAX_BACKUPS=2):
            hub = self.hub()
            for number in range(1, 18):
                self.operation(hub, number)
                hub.flush_all()
            hub.close()
            with self.active.open('ab') as broken:
                broken.write(b'{"truncated":')
            restarted = self.hub()
            self.operation(restarted, 18)
            restarted.flush_all()
            rows = self.rows()
            self.assertLess(len(rows), 18)
            self.assertEqual(rows[-1]['value'], 18)
            self.assertEqual([r['timestamp_unix'] for r in rows], sorted(r['timestamp_unix'] for r in rows))
            self.assertEqual({path.name for path in self.directory.iterdir()},
                             {'events.jsonl', 'events.jsonl.1', 'events.jsonl.2'})
            self.assertTrue(all(path.stat().st_size <= 1024 for path in self.directory.iterdir()))

    def test_independent_processes_do_not_lose_or_duplicate_records(self):
        script = (
            'import sys; import metrics; '
            'h=metrics.MetricsHub(sys.argv[1], start_workers=False); '
            'start=int(sys.argv[2]); '
            'labels=dict(task_kind="discover", operation="read", state="ok")\n'
            'for value in range(start, start+20):\n'
            '    h.inc("figma_flow_operations_total", value, labels)\n'
            '    h.flush_all()\n'
            'h.close()'
        )
        env = {**os.environ, 'PYTHONPATH': str(TOOLS)}
        commands = [[sys.executable, '-B', '-c', script, str(self.workspace), str(start)] for start in (1, 21)]
        with subprocess.Popen(commands[0], env=env) as first, subprocess.Popen(commands[1], env=env) as second:
            self.assertEqual(first.wait(timeout=10), 0)
            self.assertEqual(second.wait(timeout=10), 0)
        self.assertCountEqual([row['value'] for row in self.rows()], range(1, 41))

    def test_linked_unsafe_journal_and_conflicting_configured_sink_are_refused(self):
        outside = self.workspace.parent / 'outside'
        outside.mkdir(mode=0o700)
        self.directory.symlink_to(outside, target_is_directory=True)
        hub = self.hub()
        self.operation(hub)
        hub.flush_all()
        self.assertEqual(list(outside.iterdir()), [])
        with self.assertRaises(OSError):
            self.rows()
        self.directory.unlink()
        self.directory.mkdir(mode=0o700)
        other = outside / 'other.jsonl'
        other.touch(mode=0o600)
        os.link(other, self.active)
        self.operation(hub)
        hub.flush_all()
        self.assertEqual(other.read_bytes(), b'')
        with self.assertRaises(ValueError):
            self.rows()
        self.active.unlink()
        self.config(enabled=True, sinks=[{'id': 'reserved', 'type': 'jsonl-file', 'path': str(self.active)}])
        self.operation(hub)
        self.assertEqual(hub.flush_all(), {})
        with self.assertRaisesRegex(ValueError, 'path outside the local metrics journal'):
            hub.test_sink('reserved')
        self.assertEqual(len(self.rows()), 1)
