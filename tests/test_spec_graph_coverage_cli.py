import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'tools/spec_graph_coverage.py'


class SpecGraphCoverageCliTests(unittest.TestCase):
    def test_clean_and_incomplete_roots_emit_json_and_matching_exit_codes(self):
        clean = subprocess.run([sys.executable, '-B', CLI, ROOT], capture_output=True, text=True)
        self.assertEqual(clean.returncode, 0, clean.stderr.strip().splitlines()[-1:] or "clean graph CLI")
        self.assertEqual(json.loads(clean.stdout), [])
        with tempfile.TemporaryDirectory() as empty:
            incomplete = subprocess.run([sys.executable, '-B', CLI, empty], capture_output=True, text=True)
        self.assertEqual(incomplete.returncode, 1, incomplete.stderr)
        self.assertIn('missing-specs-root', {item['code'] for item in json.loads(incomplete.stdout)})
