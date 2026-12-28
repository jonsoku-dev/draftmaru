#!/usr/bin/env python3
"""Run a test command and its descendants with a fresh, owner-only XDG config root."""
from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

STOP_SIGNALS = [getattr(signal, name) for name in ('SIGINT', 'SIGTERM', 'SIGHUP') if hasattr(signal, name)]  # Windows has no SIGHUP.
STOP_SECONDS = 20  # Longer than run_tests.py needs to end its files.


@contextmanager
def private_test_config():
    with tempfile.TemporaryDirectory(prefix='draftmaru-test-config-') as directory:
        yield str(Path(directory).resolve())


def terminate(signum, _frame):
    for number in STOP_SIGNALS:
        signal.signal(number, lambda *_: None)  # A second signal must not interrupt the cleanup. A new process would inherit SIG_IGN.
    raise SystemExit(128 + signum)


def clean_up_when_stopped():
    for number in STOP_SIGNALS:
        if signal.getsignal(number) != signal.SIG_IGN:  # As nohup sets it.
            signal.signal(number, terminate)


def run(command, **options):
    """subprocess.run that lets the command end its own processes and remove its folders when this process is stopped."""
    with subprocess.Popen(command, **options) as process:
        try:
            output = process.communicate()[0]
        except BaseException:
            process.terminate()
            try:
                process.communicate(timeout=STOP_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
            raise
    return subprocess.CompletedProcess(command, process.returncode, output)


def usual_signals():
    """A test starts with the default signals, also when nohup or a script made this process ignore them."""
    for number in STOP_SIGNALS:
        signal.signal(number, signal.SIG_DFL)


def warn_without_hooks():
    """Remind maintainers of the original repository to turn on the leak-check hooks; silent everywhere else."""
    try:
        spec = importlib.util.spec_from_file_location('publish_guard', Path(__file__).with_name('publish_guard.py'))
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        message = guard.hooks_reminder()
    except Exception:
        return
    if message:
        print(f'test_env: {message}', file=sys.stderr)


def main(argv):
    warn_without_hooks()
    if not argv:
        print('Usage: test_env.py COMMAND [ARG ...]', file=sys.stderr)
        return 2
    # The temporary files of a test that is killed go with TMPDIR. Its name is short, because the path of a socket is limited to about 104 bytes.
    with private_test_config() as xdg, tempfile.TemporaryDirectory(prefix='dm-', ignore_cleanup_errors=True) as temporary:
        env = {'PYTHON': sys.executable, **os.environ, 'XDG_CONFIG_HOME': xdg, 'TMPDIR': temporary}  # Node tests start this Python.
        try:
            process = subprocess.Popen(argv, env=env, start_new_session=os.name == 'posix', preexec_fn=usual_signals if os.name == 'posix' else None)
        except OSError as error:
            print(f'test_env: {error}', file=sys.stderr)
            return 127
        try:
            code = process.wait()
        finally:
            if os.name == 'posix':
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass  # macOS reports EPERM when the group holds only unreaped zombies.
            elif process.poll() is None:
                process.kill()
            process.wait()
        return code if code >= 0 else 128 - code


if __name__ == '__main__':
    clean_up_when_stopped()
    raise SystemExit(main(sys.argv[1:]))
