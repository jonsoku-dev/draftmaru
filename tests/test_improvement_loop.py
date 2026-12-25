"""The loop ends only when every file was read after its last change and the last rounds were quiet."""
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


def finding(outcome):
    return {'title': 't', 'file': 'tools/web_a.py', 'outcome': outcome, 'reason': 'r'}


def number(outcome=None, read=None, changed=(), areas=FILES):
    return {'commit': 'c', 'changed': list(changed), 'areas': {
        area: {'read': FILES[area] if read is None else read, 'findings': [finding(outcome)] if outcome and area == 'web-import' else []} for area in areas}}


class DecisionTests(unittest.TestCase):
    def decide(self, *rounds):
        return loop.decide({'earlier': [], 'rounds': list(rounds)}, FILES)[0]

    def test_two_quiet_rounds_end_the_loop_and_a_fix_or_a_failed_fix_starts_the_count_again(self):
        self.assertEqual(self.decide(number()), 'continue')
        self.assertEqual(self.decide(number(), number('rejected')), 'done')
        for outcome in ('fixed', 'dropped'):
            self.assertEqual(self.decide(number(), number(outcome), number()), 'continue')
            self.assertEqual(self.decide(number(), number(outcome), number(), number()), 'done')

    def test_a_file_that_nobody_read_or_that_another_area_changed_keeps_its_area_open(self):
        self.assertEqual(self.decide(number(read=[]), number(read=[])), 'continue')
        state = {'earlier': [], 'rounds': [number(), number(changed=['tools/design_lint.py'], areas=['web-import']), number(areas=['web-import'])]}
        self.assertEqual(loop.open_areas(state, FILES), {'quality': ['tools/design_lint.py']})

    def test_the_loop_pauses_when_fixes_break_as_much_as_they_repair_or_when_it_does_not_end(self):
        self.assertEqual(self.decide(number('dropped'), number('dropped')), 'pause')
        self.assertEqual(self.decide(number('dropped'), number('fixed')), 'continue')
        self.assertEqual(self.decide(*[number('fixed')] * loop.MAX_ROUNDS), 'pause')

    def test_every_code_file_belongs_to_one_area(self):
        files = [path for paths in loop.area_files(ROOT).values() for path in paths]
        self.assertEqual(len(files), len(set(files)))
        self.assertIn('figma-bridge/web_design.js', files)

    def test_a_result_without_a_reason_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'needs title, file, reason'):
            loop.checked(ROOT, {'commit': 'HEAD', 'areas': {'quality': {'read': [], 'findings': [{**finding('fixed'), 'reason': ''}]}}})


class CoverageTests(unittest.TestCase):
    def test_a_file_may_not_get_more_lines_without_a_test(self):
        files = {'old.py': {'lines': 50, 'missing': [1, 2, 3, 9, 10]}, 'new.py': {'lines': 5, 'missing': [4]}}
        self.assertEqual(coverage_check.worse(files, {'old.py': 5, 'new.py': 1}), [])
        self.assertEqual(coverage_check.worse(files, {'old.py': 1}), [
            'new.py: 1 lines without a test, 0 allowed. Lines 4', 'old.py: 5 lines without a test, 1 allowed. Lines 1-3 9-10'])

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
