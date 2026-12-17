"""Invariants of the test set itself: every check kept under tests/ is run by CI.

The workflow (.github/workflows/test.yml) reaches tests/ through three rules: Python files named test*.py (four
shards of tools/test_shards.py), Python files named by a `unittest discover -s tests -p PATTERN` step, and the
*.cjs files directly in tests/ (`tools/graph_governance.py test-other-suites`, whose contract tests run under
`verify`). Any other check runs only when a file that those rules run names it.

Each test states one invariant (its ID opens the docstring) and reads the real tree and the real workflow. A
`test_counterexample_*` test asserts an invariant that is false today: it is an expected failure and reports
"unexpected success" once every listed file is run. The listed files pass when run by hand, so these are gaps in
coverage, not hidden failures.
"""
import ast
import fnmatch
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / 'tests'
WORKFLOW = ROOT / '.github/workflows/test.yml'
GOVERNANCE = ROOT / 'library/panel-design/governance.json'
SHARD_PATTERN = 'test*.py'


def python_patterns(workflow):
    """The file name patterns under which the workflow hands tests/ to unittest."""
    if 'tools/test_shards.py --start-dir tests' not in workflow:
        raise AssertionError('the workflow no longer runs the shards over tests/')
    return [SHARD_PATTERN, *re.findall(r"unittest discover -s tests -p '([^']+)'", workflow)]


def test_methods(path):
    """How many test methods the classes of one Python file define; -1 when it builds its suite in load_tests."""
    tree = ast.parse(path.read_text(encoding='utf-8'))
    if any(isinstance(node, ast.FunctionDef) and node.name == 'load_tests' for node in tree.body):
        return -1
    return sum(isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and member.name.startswith('test')
               for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.bases for member in node.body)


def collected(path, patterns, tests=TESTS):
    """True when a discovery pattern collects this file; discovery only looks directly in the tests folder."""
    return (path.parent == tests and path.stem.isidentifier()
            and any(fnmatch.fnmatch(path.name, pattern) for pattern in patterns))


def undiscovered(files, patterns, tests=TESTS):
    """Python files that define test cases and that no pattern collects."""
    return sorted(path.relative_to(tests).as_posix() for path in files
                  if test_methods(path) and not collected(path, patterns, tests))


def named_by_a_runner(path, runners):
    """True when a file that CI runs names this file, by file name or as an imported module."""
    module = re.compile(r'(?<![\w.])' + re.escape(path.stem) + r'(?![\w.])')
    return any(path.name in text or module.search(text) for name, text in runners.items() if name != path.name)


class CiCoverageInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WORKFLOW.read_text(encoding='utf-8')
        cls.patterns = python_patterns(cls.workflow)
        cls.python = sorted(path for path in TESTS.rglob('*.py') if '__pycache__' not in path.parts)
        cls.collected = [path for path in cls.python if collected(path, cls.patterns)]
        # What CI runs by rule: the workflow text, the collected Python files and the Node suites directly in tests/.
        # This file names the counterexample files in its docstrings without running them, so it is left out.
        cls.runners = {'test.yml': cls.workflow}
        for path in [*cls.collected, *sorted(TESTS.glob('*.cjs'))]:
            if path.name != Path(__file__).name:
                cls.runners[path.name] = path.read_text(encoding='utf-8')

    def test_every_python_test_case_file_is_collected_by_a_ci_rule(self):
        """K1: every Python file under tests/ that defines test cases is collected by one of the workflow's
        discovery patterns. Proven over the real tree: no file is left out. Negative control: in a scratch tests
        folder, a test file under a name no pattern matches and one a level down in helpers/ are both reported,
        and correctly named files are not."""
        self.assertEqual(undiscovered(self.python, self.patterns), [])
        self.assertGreater(len(self.collected), 300, 'the scan found too few files to mean anything')
        case = 'import unittest\n\n\nclass Case(unittest.TestCase):\n    def test_one(self):\n        pass\n'
        with tempfile.TemporaryDirectory() as temporary:
            scratch = Path(temporary) / 'tests'
            (scratch / 'helpers').mkdir(parents=True)
            names = ('test_named.py', 'finalize_named.py', 'check_login.py', 'helpers/test_nested.py')
            for name in names:
                (scratch / name).write_text(case)
            (scratch / 'helper_without_cases.py').write_text('VALUE = 1\n')
            self.assertEqual(undiscovered(sorted(scratch.rglob('*.py')), self.patterns, scratch),
                             ['check_login.py', 'helpers/test_nested.py'])

    @unittest.skipUnless(os.name == 'posix', 'The stand-in for node is a shell script')
    def test_every_cjs_suite_in_tests_is_run_or_declared(self):
        """K2: `graph_governance.py test-other-suites` passes every tests/*.cjs file to `node --test` except the
        contract tests the governance graph declares and the two receivers that read standard input; no suite is
        dropped and none is passed twice. Proven by running the real command with a stand-in `node` that records
        its arguments and comparing them, both ways, with the files on disk."""
        contract = set(json.loads(GOVERNANCE.read_text(encoding='utf-8'))['contractTests'])
        receivers = {'tests/platform_receiver.cjs', 'tests/review_replay.cjs'}
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / 'argv.txt'
            node = Path(temporary) / 'node'
            node.write_text('#!/bin/sh\nprintf \'%s\\n\' "$@" >> "$CI_COVERAGE_LOG"\n')
            node.chmod(node.stat().st_mode | stat.S_IXUSR)
            env = {**os.environ, 'PATH': temporary + os.pathsep + os.environ.get('PATH', os.defpath),
                   'CI_COVERAGE_LOG': str(log)}
            done = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/graph_governance.py'), 'test-other-suites'],
                                  cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            arguments = log.read_text().split('\n')[:-1]
        self.assertEqual(arguments[0], '--test')
        passed = arguments[1:]
        everything = {path.relative_to(ROOT).as_posix() for path in TESTS.glob('*.cjs')}
        self.assertGreater(len(passed), 100, 'the command passed too few suites to mean anything')
        self.assertEqual(len(passed), len(set(passed)), 'a suite is passed twice')
        self.assertEqual(set(passed), everything - contract - receivers)
        self.assertLessEqual(contract | receivers, everything, 'a declared contract test or receiver is missing')

    def test_every_file_the_shards_collect_defines_a_test(self):
        """K3: every tests/test*.py file defines at least one test method (or builds its suite in load_tests), so
        no shard file runs nothing. Proven over the real tree; tools/test_shards.py also refuses such a file at
        run time. The same statement for the other discovery pattern is counterexample K5."""
        empty = [path.name for path in self.collected
                 if fnmatch.fnmatch(path.name, SHARD_PATTERN) and test_methods(path) == 0]
        self.assertEqual(empty, [])

    @unittest.expectedFailure
    def test_counterexample_a_node_suite_with_an_mjs_extension_is_never_run(self):
        """K4: every Node test suite under tests/ (a file that imports node:test) is run by CI, whatever its
        extension. Counterexample: tests/test_panel_view_registry.mjs holds two tests; the *.cjs rule does not
        match it and no file in the repository names it. Reproduce: `node --test
        tests/test_panel_view_registry.mjs` passes by hand, and the name appears in no CI log."""
        suites = [path for path in sorted(TESTS.rglob('*')) if path.suffix in ('.mjs', '.js') and path.is_file()
                  and 'node:test' in path.read_text(encoding='utf-8', errors='replace')]
        self.assertEqual([path.relative_to(ROOT).as_posix() for path in suites
                          if not named_by_a_runner(path, self.runners)], [])

    @unittest.expectedFailure
    def test_counterexample_a_collected_file_without_test_cases_runs_nothing(self):
        """K5: every Python file a workflow discovery pattern collects contributes at least one test.
        Counterexample: tests/finalize_selective_sync.py matches finalize_*.py but defines only main(), so
        discovery imports it and runs nothing; the Node suite it drives (tests/helpers/finalize_selective_sync.cjs)
        is therefore never run either. Reproduce: `python3 -B -m unittest discover -s tests -p
        finalize_selective_sync.py` prints "Ran 0 tests", while `python3 -B tests/finalize_selective_sync.py`
        runs the oracle."""
        self.assertEqual([path.name for path in self.collected if test_methods(path) == 0], [])

    @unittest.expectedFailure
    def test_counterexample_two_oracle_scripts_are_run_by_nothing(self):
        """K6: every oracle script under tests/ (*_oracle.py, *_oracle.mjs; the *.cjs ones fall under K2) is
        executed by a file CI runs. Counterexample: tests/asset_exchange_subset_oracle.py and
        tests/relay_result_detail_oracle.mjs are named only by a spec graph, which executes nothing; the three
        sibling relay oracles are run by tests/test_relay_publication.py. Reproduce: search the repository for
        either file name."""
        oracles = [path for path in sorted(TESTS.glob('*_oracle.*')) if path.suffix in ('.py', '.mjs')]
        self.assertGreaterEqual(len(oracles), 5)
        self.assertEqual([path.name for path in oracles if not named_by_a_runner(path, self.runners)], [])


if __name__ == '__main__':
    unittest.main()
