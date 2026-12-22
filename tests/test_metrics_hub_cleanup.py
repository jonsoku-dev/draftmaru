"""Verify metrics hub cleanup runs before temp dir removal with no live worker threads."""
from pathlib import Path
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import figma_control as control
import figma_workspace as workspace
from metrics_hub_cleanup import close_metrics_hub, register_metrics_hub_cleanup


class MetricsHubCleanupTests(unittest.TestCase):
    def test_cleanup_runs_before_tempdir_and_stops_metrics_threads(self):
        events = []
        # Other test modules of the same process can still have a hub.
        earlier = set(threading.enumerate())

        class Inner(unittest.TestCase):
            def runTest(self):
                tmp = tempfile.TemporaryDirectory()
                ws = Path(tmp.name) / 'workspace'

                def checked_temp_cleanup():
                    live = [t.name for t in threading.enumerate()
                            if t not in earlier and t.is_alive() and t.name.startswith('figma-flow-metrics-')]
                    events.append(('tempdir_cleanup', live, str(ws.resolve()) in control.METRICS_HUBS))
                    tmp.cleanup()

                self.addCleanup(checked_temp_cleanup)
                assigned = Path(tmp.name) / 'assigned.json'
                assigned.write_text('{"id":"12345"}', encoding='utf-8')
                workspace.init(ws, assigned)
                prepared = workspace.prepare(
                    ws, 'discovery', 'Read values', 'discover',
                    ['--file-key', 'fixturefile', '--page-id', '12:1'],
                )
                control.enable(ws, 49198)
                register_metrics_hub_cleanup(self, ws)
                request = control.enqueue(ws, 'discovery', 'read', 'fixturefile', '12:1', prepared['revision'], 60)
                claimed = control.poll(ws, {'session_id': 'cleanup-probe', 'file_key': 'fixturefile',
                                            'page_id': '12:1', 'runtime': workspace.current(ws)['runtime']})['operation']
                control.result(ws, {
                    'id': request['id'], 'claim_id': claimed['claim_id'], 'session_id': 'cleanup-probe',
                    'file_key': 'fixturefile', 'page_id': '12:1', 'revision': prepared['revision'],
                    'status': 'ok', 'readback_json': '{}',
                })
                self.assertIn(str(ws.resolve()), control.METRICS_HUBS)
                live_before = [t.name for t in threading.enumerate()
                               if t not in earlier and t.is_alive() and t.name.startswith('figma-flow-metrics-')]
                events.append(('during_test', live_before))

        case = Inner()
        result = unittest.TestResult()
        case.run(result)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0][0], 'during_test')
        self.assertTrue(events[0][1], 'expected at least one figma-flow-metrics-* thread before cleanup')
        self.assertEqual(events[1], ('tempdir_cleanup', [], False))

    def test_close_metrics_hub_is_idempotent_on_absent_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(close_metrics_hub(Path(tmp) / 'missing'))


if __name__ == '__main__':
    unittest.main()
