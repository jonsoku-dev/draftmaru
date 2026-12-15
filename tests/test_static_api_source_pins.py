"""Detect stale static API inputs even where the TypeScript witness is unavailable."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import figma_api_inventory as inventory


class StaticApiSourcePins(unittest.TestCase):
    def test_static_reference_inputs_match_the_shipped_sources(self):
        baseline = json.loads((inventory.LIBRARY / 'coverage-baseline.json').read_bytes())
        pins = {row['path']: row['sha256'] for row in baseline['sources']}
        actual = {row['path']: hashlib.sha256(row['text'].encode()).hexdigest()
                  for row in inventory.coverage_sources()}
        stale = sorted(path for path in actual.keys() | pins.keys() if actual.get(path) != pins.get(path))
        self.assertFalse(stale, 'Static API source pins differ')
