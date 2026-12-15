"""The accepted design context stays private, with credential masking."""
import json
import os
import unittest

from tests import test_metrics_insights_cli as cli_fixture


@unittest.skipUnless(os.name == 'posix', 'Private workspaces require POSIX')
class LocalMetricContextOracle(unittest.TestCase):
    def test_accepted_context_preserves_design_text_and_masks_credentials(self):
        fixture = cli_fixture.MetricsInsightsCliTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        token = cli_fixture.control.config(fixture.root)['token']
        readback = fixture.fixture.web({
            'screen_id': 'checkout',
            'frame_id': '3:4',
            'viewport': {'width': 400, 'height': 900},
            'coverage': {'complete': True, 'last_text': {'status': 'verified'}},
        })
        readback['nodes'] = [
            {'id': '3:4', 'type': 'FRAME', 'name': 'Checkout screen', 'width': 400},
            {'id': '3:5', 'type': 'TEXT', 'name': 'CTA label',
             'characters': 'Confirm your booking\nAuthorization: Bearer write-only-test-credential\n' + token},
        ]
        fixture.accept(readback, fixture.fixture.payload)
        fixture.close_hub()
        journal = fixture.root / 'metrics-local/events.jsonl'
        data = journal.read_text()
        self.assertTrue(all(value in data for value in (
            'fixturefile', '12:1', 'Checkout screen', 'Confirm your booking'
        )), 'accepted design context must remain in the private local metrics journal')
        self.assertFalse(any(value in data for value in (token, 'write-only-test-credential')))
        events = [json.loads(line) for line in data.splitlines()]
        operations = [row for row in events if row['name'] == 'figma_flow_operations_total']
        self.assertEqual(len(operations), 1)
        self.assertIn('context', operations[0])
        diagnostics = fixture.run_cli('improve')
        self.assertFalse(any(value in json.dumps(diagnostics) for value in (
            'fixturefile', 'Checkout screen', 'Confirm your booking'
        )))


if __name__ == '__main__':
    unittest.main()
