"""Exercise the standalone collector's private grant boundary through its CLI."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import feedback_collector


class FeedbackCollectorEntryTests(unittest.TestCase):
    def test_public_grants_refuse_startup_before_opening_the_database(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            database = directory / 'reports.db'
            grants = directory / 'grants.json'
            grants.write_text(json.dumps([{'token_sha256': '0' * 64, 'project_id': 'fixture',
                                          'plugin_id': 'figma-flow', 'role': 'read'}]))
            grants.chmod(0o644)
            result = subprocess.run([sys.executable, '-B', 'tools/feedback_collector.py',
                                     '--database', database, '--grants', grants], cwd=ROOT,
                                    timeout=5, text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn('private database and grants', result.stderr)
            self.assertFalse(database.exists())

    def test_private_grants_start_a_loopback_collector_until_interrupted(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp).resolve()
            directory.chmod(0o700)
            grants = directory / 'grants.json'
            grants.write_text(json.dumps([{'token_sha256': '0' * 64, 'project_id': 'fixture', 'plugin_id': 'figma-flow', 'role': 'read'}]))
            grants.chmod(0o600)
            stdout = io.StringIO()
            argv = ['feedback_collector.py', '--database', str(directory / 'reports.db'), '--grants', str(grants)]
            with mock.patch.object(sys, 'argv', argv), mock.patch('http.server.HTTPServer.serve_forever', side_effect=KeyboardInterrupt), contextlib.redirect_stdout(stdout):
                feedback_collector.main()
            self.assertRegex(stdout.getvalue(), r'^Report collector listening on http://127\.0\.0\.1:\d+\n$')
            self.assertTrue((directory / 'reports.db').is_file())
