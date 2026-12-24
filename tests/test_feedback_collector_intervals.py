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
