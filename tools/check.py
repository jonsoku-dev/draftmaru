#!/usr/bin/env python3
"""Run every check of this repository on your computer. No CI service runs them.

check.py [COMMIT]   check a commit (default: HEAD) in a clean copy, so changes that you have not committed do not count
check.py --push     for the pre-push hook: check the commit of each pushed branch, read from standard input

Content that passed before is not checked again.
The steps come from this file, so check out the branch that you push.
"""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment(())

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from private_io import locked_update
import test_env

ROOT = Path(__file__).resolve().parents[1]
CACHE = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'draftmaru/check'


def git(*args, check=True):
    done = subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True)
    if check and done.returncode:
        raise SystemExit(f'git {" ".join(args)} failed: {done.stderr.strip()}')
    return done.stdout.strip()


def run(name, command, cwd, env=None, show=False):
    """Run one step. Its output is printed when it fails, or when SHOW asks for it."""
    start = time.monotonic()
    # Not a pipe: a helper that the command leaves running, such as a credential helper with a locked keychain, would keep it open.
    with tempfile.TemporaryFile() as log:
        done = test_env.run([str(part) for part in command], cwd=cwd, env={**os.environ, **(env or {})}, stdin=subprocess.DEVNULL,
                            stdout=log, stderr=subprocess.STDOUT)
        log.seek(0)
        output = log.read().decode(errors='replace').strip()
    if done.returncode:
        print(f'\n===== FAILED {name}\n{output}', flush=True)
    else:
        print(f'passed {name} ({time.monotonic() - start:.0f}s)' + (f'\n{output}' if show else ''), flush=True)
    return done.returncode == 0


def prepared(name, inputs, commands):
    """A folder in the cache that COMMANDS filled once for these inputs."""
    key = hashlib.sha256('\0'.join([sys.version, *inputs]).encode()).hexdigest()[:16]
    folder = CACHE / f'{name}-{key}'
    with locked_update(folder.resolve()):  # A check that starts at the same time waits here.
        if not (folder / 'ready').is_file():
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            print(f'Preparing {name} once in {folder}', flush=True)
            for command in commands(folder):
                subprocess.run([str(part) for part in command], check=True, stdin=subprocess.DEVNULL)
            (folder / 'ready').touch()
    return folder


def python_with(name, *requirements):
    """A Python with the packages of the requirement files."""
    def commands(folder):
        yield sys.executable, '-m', 'venv', folder / 'venv'
        for path in requirements:
            yield folder / 'venv/bin/python', '-m', 'pip', 'install', '-q', '--disable-pip-version-check', '-r', path
    return prepared(name, [path.read_text(encoding='utf-8') for path in requirements], commands) / 'venv/bin/python'


def typescript(root):
    version = json.loads((root / 'library/figma-api/package.json').read_bytes())['devDependencies']['typescript']
    return prepared('typescript', [version], lambda folder: [
        ('npm', 'install', '--prefix', folder, '--ignore-scripts', '--no-package-lock', '--no-audit', '--no-fund', f'typescript@{version}'),
    ]) / 'node_modules/typescript/lib/tsc.js'


def check_copy(root, base):
    """Run all steps on a clean copy. BASE is the commit that the panel graph is compared with."""
    python = python_with('python', root / 'requirements-optional.txt', root / 'library/figma-rest/requirements.txt', root / 'requirements-coverage.txt')
    compiler = typescript(root)
    if not run('panel packages', ('npm', '--prefix', 'panel-ui', 'ci', '--ignore-scripts', '--no-audit', '--no-fund'), root):
        return False

    def tool(name, script, *args):
        return name, (python, '-B', script, *args), root
    readers = [
        tool('leak check', 'tools/publish_guard.py', 'tree'),
        tool('plugin manifests', 'tools/plugin_manifest.py'),
        tool('version', 'tools/set_version.py', '--check'),
        tool('code boundaries', 'tools/maintenance.py', 'check'),
        tool('skill dependencies', 'tools/skill_dependencies.py', '--check'),
        tool('recipe helpers', 'tools/workspace_recipes.py', 'verify-helpers'),
        tool('Figma REST list', 'tools/figma_rest_inventory.py', 'verify'),
        tool('Figma API list', 'tools/figma_api_inventory.py', 'verify', '--typescript', compiler),
        tool('Figma API baseline', 'tools/figma_api_inventory.py', 'coverage', '--check-baseline', '--typescript', compiler),
        tool('panel graph', 'tools/graph_governance.py', 'verify', '--base', base),
    ]
    writers = [
        tool('recipe bundle', 'library/figma-recipes/build.py', '--typescript', compiler),
        ('generated files are committed', ('git', 'diff', '--exit-code'), root),
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        passed = list(pool.map(lambda step: run(*step), readers))
    passed += [run(*step) for step in writers]
    with tempfile.TemporaryDirectory(prefix='draftmaru-release-') as folder:
        passed.append(run(*tool('release ZIP', 'tools/release_archive.py', '--ref', 'HEAD', '--archive', Path(folder) / 'release.zip')))
    # Some tools start the python3 on PATH, which has the packages only if the user installed them.
    settings = {'FIGMA_API_TYPESCRIPT': str(compiler), 'FIGMA_SDK_TEST_TYPESCRIPT': str(compiler),
                'PATH': os.pathsep.join([str(Path(python).parent), os.environ['PATH']])}
    passed.append(run(*tool('tests and coverage', 'tools/coverage_check.py'), settings, show=True))
    return all(passed)


@contextmanager
def clean_copy(commit):
    with tempfile.TemporaryDirectory(prefix='draftmaru-check-') as folder:
        copy = Path(folder).resolve() / 'copy'
        # A stop while Git makes the copy would leave a locked worktree. It waits until the copy can be removed.
        held = signal.pthread_sigmask(signal.SIG_BLOCK, test_env.STOP_SIGNALS) if os.name == 'posix' else None
        try:
            git('worktree', 'add', '--detach', str(copy), commit)
        except BaseException:
            if held is not None:
                signal.pthread_sigmask(signal.SIG_SETMASK, held)
            raise
        try:
            if held is not None:
                signal.pthread_sigmask(signal.SIG_SETMASK, held)
            yield copy
        finally:
            git('worktree', 'remove', '--force', str(copy))


def compared_with(commit):
    """Where the branch left origin/main. For a commit that is in it already, the release before it."""
    base = git('merge-base', commit, 'origin/main', check=False)
    if base and base != commit:
        return base
    release = git('describe', '--tags', '--abbrev=0', '--match', 'v*', commit + '^', check=False)
    return git('rev-parse', '--verify', '--quiet', (release or commit + '^') + '^{commit}', check=False) or commit


def check_commit(commit):
    """Check a commit, unless the same content passed the same steps before, with the same base and versions."""
    passed = Path(git('rev-parse', '--path-format=absolute', '--git-common-dir')) / 'draftmaru-check-passed'
    base = compared_with(commit)
    versions = f'Python {platform.python_version()} and Node ' + subprocess.run(['node', '--version'], capture_output=True, text=True).stdout.strip()
    content = hashlib.sha256('\0'.join([git('rev-parse', commit + '^{tree}'), base, versions, Path(__file__).read_text(encoding='utf-8')]).encode()).hexdigest()
    if passed.is_file() and content in passed.read_text(encoding='utf-8').split():
        print(f'{commit[:8]} passed before against {base[:8]}, with {versions}.')
        return True
    print(f'Checking {commit[:8]} against {base[:8]} in a clean copy, with {versions}', flush=True)
    with clean_copy(commit) as copy:
        good = check_copy(copy, base)
    if good:
        with passed.open('a', encoding='utf-8') as record:
            record.write(content + '\n')
    return good


def check_push(lines):
    for line in filter(None, map(str.strip, lines)):
        _name, commit, ref, _old = line.rsplit(None, 3)  # The local name can hold spaces, as in HEAD@{1 hour ago}.
        if ref.startswith('refs/heads/') and commit.strip('0') and not check_commit(commit):
            print('The push was stopped, because a check failed.', file=sys.stderr)
            return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('commit', nargs='?', default='HEAD')
    parser.add_argument('--push', action='store_true', help='for the pre-push hook')
    args = parser.parse_args(argv)
    # A hook gets GIT_DIR and similar variables, which would point the Git commands of the tests at this repository.
    for name in [name for name in os.environ if name.startswith('GIT_')]:
        del os.environ[name]
    # It also puts Git's own command folder first in PATH. A git found there does not find git-upload-pack without that PATH.
    own = git('--exec-path')
    os.environ['PATH'] = os.pathsep.join(entry for entry in os.environ['PATH'].split(os.pathsep) if entry != own)
    if args.push:
        return int(not check_push(sys.stdin.read().splitlines()))
    return int(not check_commit(git('rev-parse', '--verify', args.commit + '^{commit}')))


if __name__ == '__main__':
    # A closed terminal must not leave the temporary copy behind.
    test_env.clean_up_when_stopped()
    raise SystemExit(main())
