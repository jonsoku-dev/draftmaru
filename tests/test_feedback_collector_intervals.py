from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from metrics.collector import ambiguous_intervals, chart, connect, prepare_db, purge, summarize_signals
from metrics.feedback import write_new


class FeedbackCollectorIntervalTests(unittest.TestCase):
    def test_weekly_changes_keep_unknown_origin_and_observation_count(self):
        events = {'changes': [{'change_type': 'PROPERTY_CHANGE', 'origin': 'unknown', 'count': 3}],
                  'gaps': [{'reason': 'native_overflow', 'count': 1}]}
        report = {'schema': 'test', 'plugin_version': '1.0.0', 'live_changes': events}
        row, = summarize_signals([report, report])
        self.assertEqual(row['live_change_reports'], 2)
        self.assertEqual(row['change_events'], [{**events['changes'][0], 'count': 6}])
        self.assertEqual(row['change_gaps'], {'native_overflow': 2})

    @unittest.skipUnless(os.name == 'posix', 'directory modes are POSIX-specific')
    def test_feedback_write_keeps_existing_directory_permissions(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder) / 'existing'
            parent.mkdir(mode=0o755)
            parent.chmod(0o755)
            report = parent / 'feedback.json'
            write_new(report, b'original')
            self.assertEqual(parent.stat().st_mode & 0o777, 0o755)
            self.assertEqual(report.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(ValueError):
                write_new(report, b'overwriting')
            self.assertEqual(report.read_bytes(), b'original')

    def test_adjacent_periods_do_not_overlap_with_mixed_timestamp_precision(self):
        rows = [{'schema': 'test', 'plugin_version': '1.0.0',
                 'period': {'start': a, 'end_exclusive': b}} for a, b in (
            ('2026-12-01T00:00:00Z', '2026-12-01T00:00:00.000001Z'),
            ('2026-12-01T00:00:00.000001Z', '2026-12-01T00:00:01.000000Z'),
            ('2026-12-01T00:00:01Z', '2026-12-01T00:00:01.000001Z'),
        )]
        self.assertEqual(ambiguous_intervals(rows), set())

    def test_fractional_bounds_are_accepted_and_ordered_numerically(self):
        result = chart([{'count': 20, 'sum': 125.0,
                         'cumulative_buckets': {'10.5': 20, '2.5': 10, '+Inf': 20}}])[0]
        self.assertEqual(result['percentiles'], {'p50_upper_ms': 2.5, 'p95_upper_ms': 10.5})

    def test_expiry_removes_stored_report_and_its_intake_tally(self):
        now = datetime.now(timezone.utc)
        old = now - timedelta(days=31)
        with tempfile.TemporaryDirectory() as folder:
            path = prepare_db(Path(folder) / 'reports.db')
            with connect(path) as db:
                db.execute('INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?)',
                           ('project', 'plugin', 'id', b'{}', 'start', 'end', old.isoformat()))
                db.execute('INSERT INTO intake VALUES (?, ?, ?, ?, ?)',
                           ('project', 'plugin', old.date().isoformat(), 'stored', 1))
                purge(db, now, 30)
                self.assertEqual(db.execute('SELECT count(*) FROM reports').fetchone()[0], 0)
                self.assertEqual(db.execute('SELECT count(*) FROM intake').fetchone()[0], 0)
