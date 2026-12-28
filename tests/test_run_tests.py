"""The test runner reports failures, and an end-to-end test that cannot run counts as one."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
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
        for name in ('test_env.py', 'process_group.py', 'publish_guard.py', 'host_versions.py'):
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

    def test_a_file_that_hangs_ends_with_its_processes_and_shows_where_it_waits(self):
        for name, detached in (('hangs', False), ('leaves', True)):  # A detached child keeps the output open.
            (self.root / f'tests/test_{name}.py').write_text(CASE % f"""import json, os, subprocess, tempfile
        print('waiting in {name}', flush=True)
        child = subprocess.Popen(['sleep', '60'], start_new_session={detached})
        with open({str(self.root / name)!r}, 'w') as facts:
            json.dump([os.getpid(), child.pid, os.environ['XDG_CONFIG_HOME'], tempfile.mkdtemp()], facts)
        child.wait()""")
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(run_tests, 'FILE_SECONDS', 5), mock.patch.object(run_tests, 'STOP_SECONDS', 2, create=True):
            self.assertEqual(run_tests.main([]), 1)
        for name in ('hangs', 'leaves'):
            test, child, *folders = json.loads((self.root / name).read_text())
            if name == 'leaves':
                os.kill(child, signal.SIGKILL)
            with self.subTest(name=name):
                self.assertRegex(output.getvalue(), rf'waiting in {name}\n(.*\n)*?Stopped after 5 seconds')
                with self.assertRaises(ProcessLookupError):
                    os.kill(test, signal.SIGKILL)
                self.assertEqual([folder for folder in folders if Path(folder).exists()], [])

    @unittest.skipUnless(hasattr(signal, 'SIGHUP'), 'Windows has no SIGHUP')
    def test_a_test_gets_the_usual_signals_when_the_run_ignores_them(self):
        (self.root / 'tests/test_signals.py').write_text(CASE % '''import signal
        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_DFL)
        self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)''')
        code = ('import pathlib, signal, run_tests; signal.signal(signal.SIGHUP, signal.SIG_IGN); signal.signal(signal.SIGINT, signal.SIG_IGN); '
                f'run_tests.ROOT = pathlib.Path({str(self.root)!r}); raise SystemExit(run_tests.main([]))')
        done = subprocess.run([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_an_interrupted_run_starts_nothing_more_and_ends_at_once(self):
        for number in range(6):
            (self.root / f'tests/test_{number}.py').write_text(CASE % f"""import os, time
        open({str(self.root)!r} + '/started-{number}', 'w').write(str(os.getpid()))
        time.sleep(20)""")
        code = f'import pathlib, run_tests; run_tests.ROOT = pathlib.Path({str(self.root)!r}); raise SystemExit(run_tests.main(["--workers", "2"]))'
        process = subprocess.Popen([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            end = time.monotonic() + 15
            while sum(bool(path.read_text()) for path in self.root.glob('started-*')) < 2 and time.monotonic() < end:
                time.sleep(0.05)
            os.killpg(process.pid, signal.SIGINT)  # As Ctrl+C does.
            errors = process.communicate(timeout=15)[1]
        finally:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
        self.assertEqual((process.returncode, errors), (130, ''))
        started = list(self.root.glob('started-*'))
        self.assertEqual(len(started), 2)
        for path in started:
            with self.assertRaises(ProcessLookupError):
                os.kill(int(path.read_text()), 0)


if __name__ == '__main__':
    unittest.main()
