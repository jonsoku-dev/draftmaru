"""The improvement loop always ends, and it calls itself done only when every file was read and nothing major was left."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import coverage_check
import improvement_loop as loop

FILES = {'web-import': ['tools/web_a.py', 'tools/web_b.py'], 'quality': ['tools/design_lint.py']}


def finding(outcome, severity='major', title='t'):
    return {'title': title, 'file': 'tools/web_a.py', 'severity': severity, 'outcome': outcome, 'reason': 'r'}


def number(*found, read=None, failed=()):
    return {'commit': 'HEAD', 'failed': list(failed), 'areas': {
        area: {'read': paths if read is None else read, 'findings': list(found) if area == 'web-import' else []}
        for area, paths in FILES.items() if area not in failed}}


def state(*rounds, attempt=1):
    return {'attempt': attempt, 'earlier': [], 'rounds': list(rounds)}


class DecisionTests(unittest.TestCase):
    def decide(self, *rounds, attempt=1):
        return loop.decide(state(*rounds, attempt=attempt), FILES)[0]

    def test_two_rounds_without_a_major_finding_end_the_loop(self):
        self.assertEqual(self.decide(number()), 'continue')
        self.assertEqual(self.decide(number(), number(finding('fixed', 'minor'), finding('rejected'), finding('deferred'))), 'done')
        for outcome in ('fixed', 'dropped'):
            self.assertEqual(self.decide(number(), number(finding(outcome)), number()), 'continue')
            self.assertEqual(self.decide(number(), number(finding(outcome)), number(), number()), 'done')

    def test_an_area_stays_open_until_each_file_was_read_and_a_failed_area_is_not_quiet(self):
        self.assertEqual(loop.open_areas(state(number(read=['tools/web_a.py']), number(read=['tools/design_lint.py'])), FILES), {'web-import': ['tools/web_b.py']})
        self.assertEqual(loop.open_areas(state(number(), number(failed=['quality'])), FILES), {'quality': []})

    def test_every_loop_ends_at_a_limit_with_a_redesign_before_the_last_attempt(self):
        busy = [number(finding('fixed'))] * loop.MAX_ROUNDS
        self.assertEqual(self.decide(*busy[1:]), 'continue')
        self.assertEqual(self.decide(*busy), 'redesign')
        self.assertEqual(self.decide(*busy, attempt=loop.MAX_ATTEMPTS), 'stopped')
        self.assertEqual(self.decide(*[number(finding('dropped'))] * 2), 'redesign')
        self.assertEqual(self.decide(number(finding('dropped')), number(finding('fixed'))), 'continue')
        self.assertEqual(self.decide(*[number(failed=['quality'])] * 2), 'redesign')

    def test_a_finding_is_deferred_after_its_fix_failed_twice(self):
        once = loop.known(state(number(finding('dropped'))))['web-import']
        twice = loop.known(state(number(finding('dropped')), number(finding('dropped'))))['web-import']
        later = loop.known(state(number(finding('dropped')), number(finding('fixed'))))['web-import']
        self.assertEqual([[row['outcome'] for row in rows] for rows in (once, twice, later)], [['dropped'], ['deferred'], ['fixed']])

    def test_the_numbers_of_a_round_say_what_to_improve_in_the_loop(self):
        texts = lambda *rounds: ' '.join(loop.signals(state(*rounds), FILES))
        self.assertEqual(texts(number(finding('fixed'))), '')
        self.assertIn('not real', texts(number(finding('rejected'))))
        self.assertIn('broke something', texts(number(finding('fixed'), finding('dropped'))))
        self.assertIn('No result for quality', texts(number(failed=['quality'])))
        self.assertEqual(texts(number(read=[])), '')
        many = {'quality': [f'tools/design_{index}.py' for index in range(loop.FEW_FILES + 1)]}
        self.assertIn('unread in quality', ' '.join(loop.signals(state({'commit': 'HEAD', 'failed': [], 'areas': {'quality': {'read': [], 'findings': []}}}), many)))

    def test_a_loop_restarts_only_after_a_redesign_that_changed_it(self):
        with tempfile.TemporaryDirectory() as folder:
            def git(*args):
                subprocess.run(['git', '-C', folder, '-c', 'user.name=t', '-c', 'user.email=t@example.com', '-c', 'core.hooksPath=/dev/null', *args], check=True, capture_output=True)
            git('init', '-q')
            git('commit', '-qm', 'start', '--allow-empty')
            commit = loop.git(folder, 'rev-parse', 'HEAD')
            ended = state(*[{**number(finding('fixed'), finding('deferred', title='kept')), 'commit': commit}] * loop.MAX_ROUNDS)
            with self.assertRaisesRegex(SystemExit, 'Nothing in the loop changed'):
                loop.restarted(folder, ended, FILES, 'why')
            (Path(folder) / 'docs').mkdir()
            (Path(folder) / 'docs/improvement-loop.md').write_text('new')
            git('add', '-A')
            git('commit', '-qm', 'redesign')
            again = loop.restarted(folder, ended, FILES, 'why')
            self.assertEqual((again['attempt'], again['rounds'], {row['title'] for row in again['earlier']}), (2, [], {'kept'}))
            with self.assertRaisesRegex(SystemExit, 'continue'):
                loop.restarted(folder, again, FILES, 'why')

    def test_every_code_file_belongs_to_one_area(self):
        files = [path for paths in loop.area_files(ROOT).values() for path in paths]
        self.assertEqual(len(files), len(set(files)))
        self.assertIn('figma-bridge/web_design.js', files)

    def test_a_result_without_a_reason_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'needs title, file, reason'):
            loop.checked(ROOT, {**number(), 'areas': {'quality': {'read': [], 'findings': [{**finding('fixed'), 'reason': ''}]}}})

    def test_a_file_counts_as_read_with_its_full_path_too(self):
        result = loop.checked(ROOT, number(read=[f'{ROOT}/tools/web_a.py']))
        self.assertEqual(result['areas']['web-import']['read'], ['tools/web_a.py'])


class CoverageTests(unittest.TestCase):
    def test_a_file_may_not_get_more_lines_without_a_test(self):
        files = {'old.py': {'lines': 50, 'missing': [1, 2, 3, 9, 10]}, 'new.py': {'lines': 5, 'missing': [4]}}
        self.assertEqual(coverage_check.worse(files, {'old.py': 5, 'new.py': 1}), [])
        self.assertEqual(coverage_check.worse(files, {'old.py': 1}), [
            'new.py: 1 lines without a test, 0 allowed. Lines 4', 'old.py: 5 lines without a test, 1 allowed. Lines 1-3 9-10'])

    def test_an_update_never_raises_a_limit(self):
        files = {'better.py': {'lines': 9, 'missing': [1]}, 'worse.py': {'lines': 9, 'missing': [1, 2, 3]}, 'new.py': {'lines': 9, 'missing': [4]}}
        self.assertEqual(coverage_check.lowered(files, {'better.py': 5, 'worse.py': 2, 'gone.py': 1}), {'better.py': 1, 'new.py': 0, 'worse.py': 2})

    def test_lines_are_counted_in_a_script_that_a_test_joins_and_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / 'part.js').write_text("// A comment\nfunction used(value) {\n  if (value) {\n    return 'never';\n  }\n  return 'ran';\n}\nfunction unused() {\n  return 1;\n}\n")
            (root / 'idle.js').write_text('let a = 1;\n')
            (root / 'run.cjs').write_text("const text = require('node:fs').readFileSync(__dirname + '/part.js', 'utf8');\nrequire('node:vm').runInNewContext('const before = 1;\\n' + text + '\\nused(0)', {});\n")
            recorder = str(ROOT / 'tools/js_coverage.cjs')
            env = {**os.environ, 'NODE_OPTIONS': '', 'DRAFTMARU_JS_COVERAGE': json.dumps({'root': str(root), 'out': str(root), 'files': ['part.js', 'idle.js']})}
            subprocess.run(['node', '--require', recorder, str(root / 'run.cjs')], env=env, check=True)
            result = json.loads(subprocess.run(['node', recorder], env=env, check=True, capture_output=True).stdout)
        self.assertEqual(result, {'part.js': {'lines': 6, 'missing': [4, 8, 9], 'ran': True}, 'idle.js': {'lines': 1, 'missing': [1], 'ran': False}})


if __name__ == '__main__':
    unittest.main()
