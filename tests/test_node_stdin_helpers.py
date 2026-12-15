"""The carousel receivers need JSON supplied by their Python callers."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import graph_governance


class NodeStdinHelpers(unittest.TestCase):
    def test_other_suites_only_launches_standalone_entries(self):
        with patch.object(graph_governance, '_run_node_tests') as run:
            graph_governance.test_other_suites(ROOT, [])
        entries = {Path(arg).name for arg in run.call_args.args[1][2:]}
        self.assertIn('test_platform_native.cjs', entries)
        self.assertFalse(entries & {'platform_receiver.cjs', 'review_replay.cjs'},
                         'Node would wait for missing carousel input')
