"""A command starts without loading what only some commands use."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CommandStartupTests(unittest.TestCase):
    def test_each_opener_is_built_once_and_keeps_its_own_handlers(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        from metrics import destinations, feedback
        opener = destinations._opener()
        self.assertIs(destinations._opener(), opener)
        self.assertIsNot(feedback._opener(vars(feedback), feedback._NoRedirect), opener)
        kinds = [type(handler).__name__ for handler in opener.handlers]
        self.assertIn('_NoRedirect', kinds)
        self.assertNotIn('ProxyHandler', kinds)

if __name__ == '__main__':
    unittest.main()
