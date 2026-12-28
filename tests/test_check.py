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
        self.copies = []
        for name, value in (('ROOT', self.root), ('check_copy', self.check_copy)):
            patch = mock.patch.object(check, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def check_copy(self, copy, base):
        self.copies.append(base)
        return (copy / 'state').read_text() == 'good'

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

    def test_a_commit_in_the_main_branch_is_compared_with_the_release_before_it(self):
        self.git('tag', 'v1.0.0')
        self.commit('state', 'bad')
        head = self.commit('other', 'text')
        self.git('update-ref', 'refs/remotes/origin/main', head)
        self.git('tag', 'v1.1.0')
        self.assertFalse(self.push(head))
        self.git('update-ref', '-d', 'refs/remotes/origin/main')
        self.assertFalse(self.push(head))
        self.assertEqual(self.copies, [self.base] * 2)

    def test_a_pass_against_the_main_branch_does_not_replace_the_check_against_the_release(self):
        self.git('tag', 'v1.0.0')
        main = self.commit('other', 'first')
        self.git('update-ref', 'refs/remotes/origin/main', main)
        head = self.commit('other', 'text')
        self.assertTrue(self.push(head))
        self.git('update-ref', 'refs/remotes/origin/main', head)
        self.assertTrue(self.push(head))
        self.assertEqual(self.copies, [main, self.base])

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

    @unittest.skipIf(os.name == 'nt', 'Windows has no signal mask')
    def test_a_stop_while_git_makes_the_copy_leaves_no_folder_and_no_worktree(self):
        for send in (os.kill, os.killpg):
            with self.subTest(send=send.__name__), tempfile.TemporaryDirectory() as folder:
                root, temporary, started = Path(folder).resolve() / 'root', Path(folder).resolve() / 'temporary', Path(folder).resolve() / 'started'
                temporary.mkdir()
                git = ['git', '-C', str(root), '-c', 'user.name=Test', '-c', 'user.email=test@example.com', '-c', 'core.hooksPath=/dev/null']
                subprocess.run(['git', 'init', '-q', str(root)], check=True)
                subprocess.run([*git, 'commit', '-q', '--allow-empty', '-m', 'First'], check=True)
                hook = root / '.git/hooks/post-checkout'
                hook.parent.mkdir(exist_ok=True)
                hook.write_text(f'#!/bin/sh\ntouch "{started}"\nsleep 1\n')
                hook.chmod(0o755)
                code = (f'import check, pathlib, time; check.ROOT = pathlib.Path({str(root)!r}); check.test_env.clean_up_when_stopped()\n'
                        'with check.clean_copy("HEAD"):\n    time.sleep(30)')
                process = subprocess.Popen([sys.executable, '-B', '-c', code], cwd=ROOT / 'tools', start_new_session=True, stderr=subprocess.DEVNULL,
                                           env={**os.environ, 'TMPDIR': str(temporary), 'GIT_CONFIG_GLOBAL': os.devnull})
                try:
                    end = time.monotonic() + 30
                    while not started.exists():
                        self.assertLess(time.monotonic(), end, 'Git did not start')
                        time.sleep(0.02)
                    send(process.pid, signal.SIGTERM)
                    self.assertEqual(process.wait(20), 128 + signal.SIGTERM)
                finally:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                self.assertEqual(list(temporary.iterdir()), [])
                listed = subprocess.run([*git, 'worktree', 'list'], capture_output=True, text=True, check=True).stdout
                self.assertEqual(len(listed.splitlines()), 1, listed)

    @unittest.skipUnless(os.name == 'posix' and importlib.util.find_spec('coverage'), 'requirements-coverage.txt is not installed')
    def test_a_test_of_a_full_disk_leaves_coverage_data_that_can_be_read(self):
        with tempfile.TemporaryDirectory() as folder:
            script, starter, rc = Path(folder) / 'script.py', Path(folder) / 'starter.py', Path(folder) / 'rc'
            script.write_text(f'import pathlib; pathlib.Path({str(Path(folder) / "out")!r}).write_bytes(b"x" * 100)\n')
            command = [sys.executable, str(ROOT / 'tests/helpers/limited_file_size.py'), '64', str(script)]
            starter.write_text(f'import subprocess; raise SystemExit(subprocess.run({command!r}).returncode)\n')
            rc.write_text(f'[run]\nparallel = true\nsigterm = true\npatch = subprocess\ndata_file = {folder}/data\n')
            run = lambda *args: subprocess.run([sys.executable, '-m', 'coverage', args[0], f'--rcfile={rc}', *args[1:]], capture_output=True, text=True)
            limited = run('run', str(starter))
            self.assertIn('File too large', limited.stderr)
            self.assertEqual(limited.returncode, 1)
            combined = run('combine')
            self.assertEqual((combined.returncode, "Couldn't use data file" in combined.stdout + combined.stderr), (0, False), combined.stdout + combined.stderr)

    def stop(self, folder, number, send):
        root, temporary, started = folder / 'copy', folder / 'temporary', folder / 'started'
        for path in (root / 'tests', root / 'tools', temporary):
            path.mkdir(parents=True)
        for name in ('coverage_check.py', 'host_versions.py', 'js_coverage.cjs', 'process_group.py', 'publish_guard.py', 'run_tests.py', 'test_env.py'):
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
