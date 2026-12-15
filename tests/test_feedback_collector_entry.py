"""Exercise the standalone collector's private grant boundary through its CLI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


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
