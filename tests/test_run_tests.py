"""The test runner reports failures, and the pre-push hook lets only commits with passing end-to-end tests through."""
import contextlib
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import run_tests

ZERO = '0' * 40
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
        self.git('init', '-q', '-b', 'main')
        root = mock.patch.object(run_tests, 'ROOT', self.root)
        root.start()
        self.addCleanup(root.stop)

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', '-C', str(self.root), *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, statement):
        (self.root / 'tests/e2e_case.py').write_text(CASE % statement)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'change')
        return self.git('rev-parse', 'HEAD')

    def push(self, commit, ref='refs/heads/main'):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = run_tests.check_push([f'{ref} {commit} {ref} {ZERO}'], 2)
        return code, output.getvalue()

    def test_a_push_runs_the_committed_tests_once(self):
        good = self.commit('pass')
        (self.root / 'tests/e2e_case.py').write_text(CASE % "self.fail('not committed')")
        code, output = self.push(good)
        self.assertEqual(code, 0, output)
        self.assertIn('1 of 1 test files passed', output)
        self.assertEqual(self.push(good), (0, ''))
        self.assertEqual(self.git('worktree', 'list').count('\n'), 0)

    def test_a_failed_or_skipped_test_stops_the_push(self):
        for statement, message in (("self.fail('broken button')", 'broken button'), ("self.skipTest('no Chrome')", 'Install Google Chrome')):
            with self.subTest(statement):
                bad = self.commit(statement)
                for _ in range(2):  # A failure is not remembered as a pass.
                    code, output = self.push(bad)
                    self.assertEqual(code, 1, output)
                    self.assertIn(message, output)

    def test_tags_and_deleted_branches_need_no_run(self):
        bad = self.commit("self.fail('broken')")
        self.assertEqual(self.push(bad, 'refs/tags/v1.0.0'), (0, ''))
        self.assertEqual(self.push(ZERO), (0, ''))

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
