#!/usr/bin/env python3
"""Run the tests and measure which lines of the Python and JavaScript code they run.

coverage_check.py            run all tests, print the coverage and compare it with tools/coverage-baseline.json
coverage_check.py --update   also write lower numbers to the baseline. It never raises one
coverage_check.py --json F   also write the lines that no test runs to F

A file may not have more lines without a test than the baseline allows. A new file starts at zero.
Not measured: JSX, which runs only as a bundle, single functions that a tool sends to Chrome, and scripts that run only inside Figma.
"""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment(('coverage',))

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import test_env

ROOT = Path(__file__).resolve().parents[1]
BASELINE = 'tools/coverage-baseline.json'
PYTHON = ('tools', 'skills', 'library/figma-recipes')
JAVASCRIPT = ('figma-bridge', 'claude-status', 'library/figma-recipes', 'library/figma-api', 'panel-ui/src', 'tools')
JITTER = 3  # Lines that run only when a process stops at a certain moment.
RC = """[run]
branch = True
parallel = True
sigterm = True
patch = subprocess
source = {source}
data_file = {out}/data
[report]
include_namespace_packages = True
"""


def sources(root, folders, *suffixes):
    listed = subprocess.run(['git', '-C', str(root), 'ls-files', '--cached', '--others', '--exclude-standard', *folders], check=True, capture_output=True, text=True).stdout.split('\n')
    return [name for name in listed if name.endswith(suffixes) and (root / name).is_file()]


def ranges(lines):
    """[1, 2, 3, 7] as '1-3 7'."""
    groups = []
    for line in lines:
        if groups and groups[-1][1] == line - 1:
            groups[-1][1] = line
        else:
            groups.append([line, line])
    return ' '.join(f'{a}-{b}' if a != b else str(a) for a, b in groups)


def measure(root, out):
    """Run both kinds of tests. Returns whether they passed and {file: {lines, missing}}."""
    rc = out / 'rc'
    rc.write_text(RC.format(source=','.join(str(root / name) for name in PYTHON), out=out), encoding='utf-8')
    recorder = root / 'tools/js_coverage.cjs'
    settings = {'root': str(root), 'out': str(out), 'files': sources(root, JAVASCRIPT, '.js', '.mjs', '.cjs')}
    env = {**os.environ, 'DRAFTMARU_JS_COVERAGE': json.dumps(settings),
           'NODE_OPTIONS': f'{os.environ.get("NODE_OPTIONS", "")} --require {json.dumps(str(recorder))}'.strip()}
    passed = True
    # One after the other: each run uses all processors, and the browser tests have short time limits.
    for kind in ([], ['--e2e']):
        command = [sys.executable, '-B', '-m', 'coverage', 'run', f'--rcfile={rc}', str(root / 'tools/run_tests.py'), *kind]
        passed = test_env.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL).returncode == 0 and passed
    for command in (['combine', '-q'], ['json', '-q', '-o', str(out / 'python.json')]):
        subprocess.run([sys.executable, '-B', '-m', 'coverage', command[0], f'--rcfile={rc}', *command[1:]], cwd=root, check=True)
    files = {name: {'lines': file['summary']['num_statements'], 'missing': file['missing_lines']}
             for name, file in json.loads((out / 'python.json').read_bytes())['files'].items()}
    script = subprocess.run(['node', str(recorder)], check=True, capture_output=True, text=True,
                            env={**os.environ, 'DRAFTMARU_JS_COVERAGE': env['DRAFTMARU_JS_COVERAGE']}).stdout
    files.update({name: {key: file[key] for key in ('lines', 'missing')} for name, file in json.loads(script).items()})
    return passed, files


def worse(files, baseline):
    """The files with more lines without a test than the baseline allows."""
    return [f'{name}: {len(file["missing"])} lines without a test, {baseline.get(name, 0)} allowed. Lines {ranges(file["missing"])}'
            for name, file in sorted(files.items()) if len(file['missing']) > baseline.get(name, 0) + (JITTER if name in baseline else 0)]


def lowered(files, baseline):
    """The new baseline. A number that went up keeps its old limit, so the file stays a problem until a test runs its lines."""
    return {name: min(len(file['missing']), baseline.get(name, 0)) for name, file in sorted(files.items())}


def summary(files):
    rows = []
    for title, suffixes in (('Python', ('.py',)), ('JavaScript', ('.js', '.mjs', '.cjs'))):
        chosen = [file for name, file in files.items() if name.endswith(suffixes)]
        lines, missing = sum(file['lines'] for file in chosen), sum(len(file['missing']) for file in chosen)
        rows.append(f'{title}: {100 * (lines - missing) / max(1, lines):.1f}% of {lines} lines in {len(chosen)} files, {missing} without a test')
    return '\n'.join(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--update', action='store_true')
    parser.add_argument('--json', type=Path)
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix='draftmaru-coverage-') as folder:
        passed, files = measure(ROOT, Path(folder).resolve())
    print(summary(files))
    if args.json:
        args.json.write_text(json.dumps({name: {**file, 'missing': ranges(file['missing'])} for name, file in files.items()}, indent=1), encoding='utf-8')
    path = ROOT / BASELINE
    baseline = json.loads(path.read_bytes()) if path.is_file() else {name: len(file['missing']) for name, file in files.items()}
    problems = worse(files, baseline)
    if args.update and passed:
        path.write_text(json.dumps(lowered(files, baseline), indent=1) + '\n', encoding='utf-8')
    for problem in problems:
        print(problem)
    return int(not passed or bool(problems))


if __name__ == '__main__':
    test_env.clean_up_when_stopped()
    raise SystemExit(main())
