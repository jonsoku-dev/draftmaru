"""The pre-push hook lets only commits through whose committed content passed every check."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import check

ZERO = '0' * 40


class PushTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.git('init', '-q', '-b', 'main')
        self.base = self.commit('state', 'good')
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        self.copies, self.apps = [], []
        for name, value in (('ROOT', self.root), ('check_copy', self.check_copy), ('check_app', self.check_app)):
            patch = mock.patch.object(check, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def check_copy(self, copy, base):
        self.copies.append(base)
        return (copy / 'state').read_text() == 'good'

    def check_app(self, copy):
        self.apps.append((copy / check.APP / 'state').read_text())
        return self.apps[-1] == 'good'

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', '-C', str(self.root), *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text):
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_text(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'change')
        return self.git('rev-parse', 'HEAD')

    def push(self, commit, ref='refs/heads/work', name=None):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            return check.check_push([f'{name or ref} {commit} {ref} {ZERO}'])

    def test_the_committed_content_is_checked_once_against_the_main_branch(self):
        good = self.commit('other', 'text')
        (self.root / 'state').write_text('not committed')
        self.assertTrue(self.push(good))
        self.assertTrue(self.push(good))
        self.assertEqual(self.copies, [self.base])
        self.assertEqual(self.apps, [])
        self.assertEqual(self.git('worktree', 'list').count('\n'), 0)

    def test_a_name_that_git_does_not_know_is_reported_with_the_reason_of_git(self):
        with mock.patch.dict(check.os.environ), self.assertRaisesRegex(SystemExit, 'git rev-parse --verify absent.*fatal: '):
            check.main(['absent'])

    def test_a_push_checks_with_the_git_of_the_user_and_not_with_the_folder_that_a_hook_adds(self):
        inside, seen = self.git('--exec-path'), []
        hook = {'PATH': inside + os.pathsep + os.environ['PATH'], 'GIT_DIR': 'elsewhere'}
        with mock.patch.dict(os.environ, hook), mock.patch.object(sys, 'stdin', io.StringIO('')), \
                mock.patch.object(check, 'check_push', lambda lines: seen.append(dict(os.environ)) or True):
            self.assertEqual(check.main(['--push']), 0)
        self.assertNotIn(inside, seen[0]['PATH'].split(os.pathsep))
        self.assertNotIn('GIT_DIR', seen[0])

    def test_a_failure_stops_the_push_and_is_not_remembered_as_a_pass(self):
        bad = self.commit('state', 'bad')
        self.assertFalse(self.push(bad))
        self.assertFalse(self.push(bad))
        self.assertEqual(len(self.copies), 2)

    def test_a_change_of_the_example_app_checks_the_app_too(self):
        self.assertTrue(self.push(self.commit(check.APP + '/state', 'good')))
        self.assertFalse(self.push(self.commit(check.APP + '/state', 'bad')))
        self.assertEqual(self.apps, ['good', 'bad'])

    def test_a_commit_in_the_main_branch_is_compared_with_the_release_before_it(self):
        self.git('tag', 'v1.0.0')
        self.commit(check.APP + '/state', 'bad')
        head = self.commit('other', 'text')
        self.git('update-ref', 'refs/remotes/origin/main', head)
        self.git('tag', 'v1.1.0')
        self.assertFalse(self.push(head))
        self.git('update-ref', '-d', 'refs/remotes/origin/main')
        self.assertFalse(self.push(head))
        self.assertEqual((self.copies, self.apps), ([self.base] * 2, ['bad'] * 2))

    def test_a_pass_against_the_main_branch_does_not_replace_the_check_against_the_release(self):
        self.git('tag', 'v1.0.0')
        self.git('update-ref', 'refs/remotes/origin/main', self.commit(check.APP + '/state', 'bad'))
        head = self.commit('other', 'text')
        self.assertTrue(self.push(head))
        self.git('update-ref', 'refs/remotes/origin/main', head)
        self.assertFalse(self.push(head))
        self.assertEqual(self.apps, ['bad'])

    def test_another_python_checks_the_same_content_again(self):
        head = self.commit('other', 'text')
        self.assertTrue(self.push(head))
        with mock.patch.object(check.platform, 'python_version', return_value='3.99.0'):
            self.assertTrue(self.push(head))
        self.assertEqual(len(self.copies), 2)

    def test_other_steps_check_the_same_content_again(self):
        self.assertTrue(self.push(self.commit('other', 'text')))
        changed = self.root.parent / (self.root.name + '-check.py')
        changed.write_text('other steps')
        self.addCleanup(changed.unlink)
        with mock.patch.object(check, '__file__', str(changed)):
            self.assertTrue(self.push(self.git('rev-parse', 'HEAD')))
        self.assertEqual(len(self.copies), 2)

    def test_a_local_name_with_spaces_is_checked_and_an_empty_push_passes(self):
        self.assertFalse(self.push(self.commit('state', 'bad'), name='HEAD@{1 hour ago}'))
        self.assertTrue(check.check_push(['']))

    def test_tags_and_deleted_branches_need_no_check(self):
        bad = self.commit('state', 'bad')
        self.assertTrue(self.push(bad, 'refs/tags/v1.0.0'))
        self.assertTrue(self.push(ZERO))
        self.assertEqual(self.copies, [])

    def test_two_checks_that_start_together_prepare_a_folder_once(self):
        both, runs = threading.Barrier(2), []

        def commands(folder):
            runs.append(folder)
            with contextlib.suppress(threading.BrokenBarrierError):
                both.wait(1)  # Without a lock, the second check is here too.
            yield sys.executable, '-c', f'open({str(folder / "tool")!r}, "x").close()'
        with mock.patch.object(check, 'CACHE', self.root / 'cache'), contextlib.redirect_stdout(io.StringIO()), ThreadPoolExecutor(2) as pool:
            folders = [run.result() for run in [pool.submit(check.prepared, 'python', ['x'], commands) for _ in range(2)]]
        self.assertEqual(len(runs), 1)
        self.assertEqual(folders[0], folders[1])
        self.assertTrue((folders[0] / 'tool').is_file())


class StopTest(unittest.TestCase):
    def test_a_step_shows_its_output_and_a_step_that_ignores_the_stop_is_killed(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertTrue(check.run('good', (sys.executable, '-c', 'print("text")'), ROOT, show=True))
            self.assertFalse(check.run('bad', (sys.executable, '-c', 'raise SystemExit("reason")'), ROOT))
        self.assertRegex(output.getvalue(), r'passed good .*\ntext\n\n===== FAILED bad\nreason')

        def interrupted(process, timeout=None):
            if timeout:
                raise subprocess.TimeoutExpired('step', timeout)
            while not ready.is_file():  # It ignores the signal from here on.
                time.sleep(0.05)
            raise KeyboardInterrupt
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ready = Path(folder.name) / 'ready'
        step = f'import pathlib, signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); pathlib.Path({str(ready)!r}).touch(); time.sleep(60)'
        with mock.patch.object(subprocess.Popen, 'communicate', autospec=True, side_effect=interrupted) as communicate, self.assertRaises(KeyboardInterrupt):
            check.run('stubborn', (sys.executable, '-c', step), ROOT)
        self.assertEqual(communicate.call_args.args[0].wait(10), -signal.SIGKILL)

    def test_a_helper_that_a_step_leaves_running_does_not_hold_up_the_check(self):
        step = 'import subprocess, sys; print(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"]).pid)'
        output, start = io.StringIO(), time.monotonic()
        with contextlib.redirect_stdout(output):
            self.assertTrue(check.run('step', (sys.executable, '-c', step), ROOT, show=True))
        os.kill(int(output.getvalue().split()[-1]), signal.SIGKILL)
        self.assertLess(time.monotonic() - start, 20)

    @unittest.skipUnless(importlib.util.find_spec('coverage'), 'requirements-coverage.txt is not installed')
    def test_a_check_that_is_stopped_ends_its_tests_and_removes_its_folders(self):
        for number, group in ((signal.SIGTERM, False), (signal.SIGHUP, True), (signal.SIGINT, True)):  # A closed terminal and Ctrl+C reach the group.
            with self.subTest(signal=number.name), tempfile.TemporaryDirectory() as folder:
                self.stop(Path(folder).resolve(), number, os.killpg if group else os.kill)

    def stop(self, folder, number, send):
        root, temporary, started = folder / 'copy', folder / 'temporary', folder / 'started'
        for path in (root / 'tests', root / 'tools', temporary):
            path.mkdir(parents=True)
        for name in ('coverage_check.py', 'host_versions.py', 'js_coverage.cjs', 'publish_guard.py', 'run_tests.py', 'test_env.py'):
            shutil.copy(ROOT / 'tools' / name, root / 'tools' / name)
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        (root / 'tests/test_long.py').write_text('import os, time, unittest\n\n\nclass Case(unittest.TestCase):\n    def test_it(self):\n'
                                                 f'        with open({str(started)!r}, "w") as file:\n            file.write(str(os.getpid()))\n        time.sleep(60)\n')
        code = ('import check, sys; check.test_env.clean_up_when_stopped(); '
                f'check.run("tests", (sys.executable, "-B", "tools/coverage_check.py"), {str(root)!r})')
        process = subprocess.Popen([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env={**os.environ, 'TMPDIR': str(temporary)})
        try:
            end = time.monotonic() + 60
            while not (started.is_file() and started.read_text()):
                self.assertLess(time.monotonic(), end, 'The test did not start')
                time.sleep(0.05)
            send(process.pid, number)
            process.wait(30)
            self.assertEqual(list(temporary.iterdir()), [])
            for pid, check_gone in ((process.pid, os.killpg), (int(started.read_text()), os.kill)):
                with self.assertRaises(ProcessLookupError):
                    check_gone(pid, 0)
        finally:
            for pid in (process.pid, int(started.read_text() or 0) if started.is_file() else 0):
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    if pid:
                        os.killpg(os.getpgid(pid), signal.SIGKILL)
            process.wait()


if __name__ == '__main__':
    unittest.main()
