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


@contextmanager
def private_test_config():
    with tempfile.TemporaryDirectory(prefix='draftmaru-test-config-') as directory:
        yield str(Path(directory).resolve())


def terminate(signum, _frame):
    raise SystemExit(128 + signum)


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
    with private_test_config() as xdg:
        env = {'PYTHON': sys.executable, **os.environ, 'XDG_CONFIG_HOME': xdg}  # Node tests start this Python.
        try:
            process = subprocess.Popen(argv, env=env, start_new_session=os.name == 'posix')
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
    signal.signal(signal.SIGTERM, terminate)
    raise SystemExit(main(sys.argv[1:]))
