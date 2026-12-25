"""The test runner reports failures, and an end-to-end test that cannot run counts as one."""
import contextlib
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import run_tests

CASE = 'import unittest\n\n\nclass Case(unittest.TestCase):\n    def test_it(self):\n        %s\n'


class RunnerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / 'tests').mkdir()
        (self.root / 'tools').mkdir()
        for name in ('test_env.py', 'publish_guard.py', 'host_versions.py'):
            shutil.copy(ROOT / 'tools' / name, self.root / 'tools' / name)
        root = mock.patch.object(run_tests, 'ROOT', self.root)
        root.start()
        self.addCleanup(root.stop)

    def test_a_skipped_end_to_end_test_fails(self):
        (self.root / 'tests/e2e_case.py').write_text(CASE % "self.skipTest('no Chrome')")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(run_tests.main(['--e2e']), 1)
        self.assertIn('Install Google Chrome', output.getvalue())

    def test_failures_and_unknown_names_are_reported(self):
        for name, statement in (('good', 'pass'), ('bad', 'self.fail()'), ('skipped', "self.skipTest('later')")):
            (self.root / f'tests/test_{name}.py').write_text(CASE % statement)
        (self.root / 'tests/test_script.cjs').write_text("require('node:test')('works', () => {});\n")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(run_tests.main([]), 1)
            self.assertEqual(run_tests.main(['test_good.py', 'test_script.cjs']), 0)
        self.assertIn('3 of 4 test files passed', output.getvalue())
        self.assertIn('Failed: test_bad.py', output.getvalue())
        self.assertIn('Skipped tests: test_skipped.py 1', output.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
            run_tests.main(['test_absent.py'])
        self.assertIn('test_absent.py', errors.getvalue())


if __name__ == '__main__':
    unittest.main()
