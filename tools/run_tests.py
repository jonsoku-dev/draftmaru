#!/usr/bin/env python3
"""Run the tests, one process for each file, several at once.

tests/test_* needs no browser, no Codex and no Figma. CI runs these.
tests/e2e_* starts a real Chrome or Codex. These run on your computer: the pre-push hook runs them for every branch you push.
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
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
FILE_SECONDS = 300
SKIPPED = re.compile(r'skipped=(\d+)|^(?:#|ℹ) skipped (\d+)', re.M)


def command(root, path):
    isolated = [sys.executable, '-B', str(root / 'tools/test_env.py')]
    if path.suffix == '.cjs':
        return [*isolated, 'node', '--test', str(path)]
    return [*isolated, sys.executable, '-B', '-m', 'unittest', 'discover', '-s', str(path.parent), '-p', path.name]


def run(root, path, no_skips):
    start = time.monotonic()
    try:
        done = subprocess.run(command(root, path), cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace', timeout=FILE_SECONDS)
        code, output = done.returncode, done.stdout + done.stderr
    except subprocess.TimeoutExpired:
        code, output = 1, f'Stopped after {FILE_SECONDS} seconds'
    skipped = sum(int(a or b) for a, b in SKIPPED.findall(output))
    if skipped and no_skips and not code:
        code, output = 1, f'{output}\nA test was skipped. Install Google Chrome (or set CHROME_BIN), the Codex CLI and the packages of requirements-optional.txt.'
    return path.name, code, output, skipped, time.monotonic() - start


def run_files(root, paths, workers, no_skips=False):
    """Print the output of each file that failed, and return their names."""
    start, failed, skips, times = time.monotonic(), [], [], []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for job in as_completed([pool.submit(run, root, path, no_skips) for path in paths]):
            name, code, output, skipped, seconds = job.result()
            times.append((seconds, name))
            if skipped:
                skips.append(f'{name} {skipped}')
            if code:
                failed.append(name)
                print(f'\n===== FAILED {name}\n{output.rstrip()}', flush=True)
    print('\nSlowest: ' + ', '.join(f'{name} {seconds:.0f}s' for seconds, name in sorted(times, reverse=True)[:5]))
    if skips:
        print('Skipped tests: ' + ', '.join(sorted(skips)))
    print(f'{len(paths) - len(failed)} of {len(paths)} test files passed in {time.monotonic() - start:.0f}s')
    if failed:
        print('Failed: ' + ' '.join(sorted(failed)))
    return failed


def find(root, prefix):
    return sorted(path for path in (root / 'tests').iterdir() if path.name.startswith(prefix) and path.suffix in {'.py', '.cjs'})


def git(*args):
    return subprocess.run(['git', '-C', str(ROOT), *args], check=True, capture_output=True, text=True).stdout.strip()


def check_push(lines, workers):
    """Run the end-to-end tests on the commits of a push, as committed. Content that passed before is not run again."""
    # A hook gets GIT_DIR and similar variables, which would point the Git commands of the tests at this repository.
    for name in [name for name in os.environ if name.startswith('GIT_')]:
        del os.environ[name]
    passed = Path(git('rev-parse', '--path-format=absolute', '--git-common-dir')) / 'draftmaru-e2e-passed'
    for line in lines:
        ref, commit = line.split()[2], line.split()[1]
        if not ref.startswith('refs/heads/') or not commit.strip('0'):
            continue
        tree = git('rev-parse', commit + '^{tree}')
        if passed.is_file() and tree in passed.read_text(encoding='utf-8').split():
            continue
        with tempfile.TemporaryDirectory(prefix='draftmaru-e2e-') as folder:
            copy = Path(folder).resolve() / 'copy'
            git('worktree', 'add', '--detach', str(copy), commit)
            try:
                paths = find(copy, 'e2e_')
                modules = ROOT / 'panel-ui/node_modules'
                if modules.is_dir():
                    (copy / 'panel-ui/node_modules').symlink_to(modules.resolve(), target_is_directory=True)
                print(f'Running {len(paths)} end-to-end test files on {commit[:8]} before the push', flush=True)
                if paths and run_files(copy, paths, workers, no_skips=True):
                    print('The push was stopped, because an end-to-end test failed.', file=sys.stderr)
                    return 1
            finally:
                git('worktree', 'remove', '--force', str(copy))
        with passed.open('a', encoding='utf-8') as record:
            record.write(tree + '\n')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('files', nargs='*', help='names of files in tests/ (default: all tests/test_*)')
    parser.add_argument('--e2e', action='store_true', help='run tests/e2e_* instead')
    parser.add_argument('--push', action='store_true', help='for the pre-push hook: read the pushed commits from standard input')
    parser.add_argument('--workers', type=int, default=os.cpu_count() or 4)
    args = parser.parse_args(argv)
    if args.push:
        return check_push(sys.stdin.read().splitlines(), args.workers)
    paths = [ROOT / 'tests' / Path(name).name for name in args.files] or find(ROOT, 'e2e_' if args.e2e else 'test_')
    missing = [path.name for path in paths if not path.is_file()]
    if missing or not paths:
        parser.error('No such test: ' + ', '.join(missing or ['tests/']))
    return int(bool(run_files(ROOT, paths, args.workers, no_skips=args.e2e)))


if __name__ == '__main__':
    raise SystemExit(main())
