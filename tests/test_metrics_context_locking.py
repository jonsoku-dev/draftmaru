"""Preparing optional metric context must not hold control or hub locks."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import os
from threading import Event
import unittest
from unittest.mock import patch

from tests import test_metrics_insights_cli as cli_fixture
from metrics import local_context


@unittest.skipUnless(os.name == 'posix', 'Private workspaces require POSIX')
class LocalContextLockTests(unittest.TestCase):
    def test_receipt_status_and_metrics_snapshot_remain_available_during_projection(self):
        fixture = cli_fixture.MetricsInsightsCliTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        control = cli_fixture.control
        hub = control.get_metrics_hub(fixture.root)
        receipt = fixture.fixture.payload
        projecting = Event()
        resume = Event()
        project = local_context.project

        def pause_projection(value):
            projecting.set()
            if not resume.wait(5):
                raise AssertionError('Projection fixture did not resume')
            return project(value)

        readback = fixture.fixture.web({
            'frame_id': '3:4', 'coverage': {'complete': True, 'last_text': {'status': 'verified'}},
        })
        with patch.object(local_context, 'project', side_effect=pause_projection):
            with ThreadPoolExecutor(max_workers=3) as workers:
                result = workers.submit(fixture.accept, readback, receipt)
                try:
                    self.assertTrue(projecting.wait(3), 'Receipt did not reach the local projection')
                    status = workers.submit(control.status, fixture.root, receipt['id'])
                    snapshot = workers.submit(hub.snapshot)
                    try:
                        state = status.result(timeout=1)['state']
                        snapshot.result(timeout=1)
                    except TimeoutError:
                        self.fail('receipt status and snapshot must be available while projecting context')
                    self.assertEqual(state, 'ok')
                finally:
                    resume.set()
                result.result(timeout=3)


if __name__ == '__main__':
    unittest.main()
