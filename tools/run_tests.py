#!/usr/bin/env python3
"""Run the tests, one process for each file, several at once.

tests/test_* needs no browser, no Codex and no Figma.
tests/e2e_* starts a real Chrome or Codex. tools/check.py runs both kinds with all other checks.
"""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

import test_env

ROOT = Path(__file__).resolve().parents[1]
FILE_SECONDS = 300
STOP_SECONDS = 10
SKIPPED = re.compile(r'skipped=(\d+)|^(?:#|ℹ) skipped (\d+)', re.M)


def command(root, path):
    isolated = [sys.executable, '-B', str(root / 'tools/test_env.py')]
    if path.suffix == '.cjs':
        return [*isolated, 'node', '--test', str(path)]
    return [*isolated, sys.executable, '-B', '-m', 'unittest', 'discover', '-s', str(path.parent), '-p', path.name]


def run(root, path, no_skips, stopped):
    start = time.monotonic()
    with subprocess.Popen(command(root, path), cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        while time.monotonic() - start < FILE_SECONDS and not stopped.is_set():
            try:
                output, code = b''.join(process.communicate(timeout=1)), process.returncode
                break
            except subprocess.TimeoutExpired:
                pass
        else:
            process.terminate()  # test_env.py then ends the test with its processes and removes its folder.
            try:
                output = b''.join(process.communicate(timeout=STOP_SECONDS))
            except subprocess.TimeoutExpired as late:  # A process in a session of its own keeps the output open.
                process.kill()
                output = (late.stdout or b'') + (late.stderr or b'')
            code, output = 1, output + f'\nStopped after {FILE_SECONDS} seconds'.encode()
    output = output.decode(errors='replace')
    skipped = sum(int(a or b) for a, b in SKIPPED.findall(output))
    if skipped and no_skips and not code:
        code, output = 1, f'{output}\nA test was skipped. Install Google Chrome (or set CHROME_BIN), the Codex CLI and the packages of requirements-optional.txt.'
    return path.name, code, output, skipped, time.monotonic() - start


def run_files(root, paths, workers, no_skips=False):
    """Print the output of each file that failed, and return their names."""
    start, failed, skips, times = time.monotonic(), [], [], []
    stopped = threading.Event()
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        try:
            for job in as_completed([pool.submit(run, root, path, no_skips, stopped) for path in paths]):
                name, code, output, skipped, seconds = job.result()
                times.append((seconds, name))
                if skipped:
                    skips.append(f'{name} {skipped}')
                if code:
                    failed.append(name)
                    print(f'\n===== FAILED {name}\n{output.rstrip()}', flush=True)
        except BaseException:  # Ctrl+C or a signal: start nothing more and end what runs.
            stopped.set()
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    print('\nSlowest: ' + ', '.join(f'{name} {seconds:.0f}s' for seconds, name in sorted(times, reverse=True)[:5]))
    if skips:
        print('Skipped tests: ' + ', '.join(sorted(skips)))
    print(f'{len(paths) - len(failed)} of {len(paths)} test files passed in {time.monotonic() - start:.0f}s')
    if failed:
        print('Failed: ' + ' '.join(sorted(failed)))
    return failed


def find(root, prefix):
    return sorted(path for path in (root / 'tests').iterdir() if path.name.startswith(prefix) and path.suffix in {'.py', '.cjs'})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('files', nargs='*', help='names of files in tests/ (default: all tests/test_*)')
    parser.add_argument('--e2e', action='store_true', help='run tests/e2e_* instead')
    parser.add_argument('--workers', type=int, default=os.cpu_count() or 4)
    args = parser.parse_args(argv)
    paths = [ROOT / 'tests' / Path(name).name for name in args.files] or find(ROOT, 'e2e_' if args.e2e else 'test_')
    missing = [path.name for path in paths if not path.is_file()]
    if missing or not paths:
        parser.error('No such test: ' + ', '.join(missing or ['tests/']))
    try:
        return int(bool(run_files(ROOT, paths, args.workers, no_skips=args.e2e)))
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    test_env.clean_up_when_stopped()
    raise SystemExit(main())
