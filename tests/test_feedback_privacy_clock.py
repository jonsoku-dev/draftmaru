"""A UTC timestamp must not masquerade as a leaked page ID."""
from datetime import datetime, timezone
import os
import unittest
from unittest.mock import patch

from tests import test_metrics_feedback as fixture
from metrics import feedback


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class FeedbackPrivacyClockTests(unittest.TestCase):
    def test_page_id_is_distinct_from_report_timestamps(self):
        case = fixture.FeedbackReportTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        hub = case.hub()
        instant = int(datetime(2026, 12, 12, 12, 13, 49, tzinfo=timezone.utc).timestamp()) * 10**9
        with patch('metrics.hub.now_unix_ns', side_effect=[instant, instant + 1000]):
            fixture.terminal(hub)
            snapshot = fixture.snapshot(hub)
            start = feedback.totals(snapshot)
            fixture.terminal(hub)
            report = feedback.build_report(start, feedback.totals(fixture.snapshot(hub)))

        self.assertEqual(report['period'], {'start': '2026-12-12T12:13:49.000000Z',
                                            'end_exclusive': '2026-12-12T12:13:49.000001Z'})
        page_id = next(row['labels']['page_id'] for row in snapshot['counters'] if 'page_id' in row['labels'])
        self.assertIn(page_id, fixture.SECRETS)
        injected = dict(report, page_id=page_id)
        with self.assertRaisesRegex(ValueError, 'report keys'):
            feedback.validate_report(injected)
        self.assertIn(page_id, feedback.canonical_bytes(injected).decode())
        for payload in (start, report):
            raw = feedback.canonical_bytes(payload).decode()
            self.assertEqual([value for value in fixture.SECRETS if value in raw], [])
