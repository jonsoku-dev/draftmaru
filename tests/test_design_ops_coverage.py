import contextlib
import copy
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

import design_ops_coverage as coverage
from design_ops_types import catalog, contract


class CoverageTest(unittest.TestCase):
    def setUp(self):
        self.table = copy.deepcopy(contract())

    def test_every_member_has_a_class_and_the_file_is_current(self):
        self.assertEqual(coverage.main(['check']), 0)
        data, problems = coverage.build()
        self.assertEqual(problems, [])
        for name, row in data['members'].items():
            self.assertIn(row['class'], coverage.CLASSES)
            self.assertTrue(row.get('by') or row.get('why') or row['class'] == 'read', name)

    def command(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = coverage.main([*argv])
        return code, out.getvalue(), err.getvalue()

if __name__ == '__main__':
    unittest.main()
