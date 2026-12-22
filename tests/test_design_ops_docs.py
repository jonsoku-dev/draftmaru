"""The design-ops documents follow the catalog, and their examples are valid documents."""
import contextlib
import io
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_ops_compile as compiler
import design_ops_coverage as coverage
from design_ops_types import catalog


class DesignOpsDocsTest(unittest.TestCase):
    def test_generated_list_is_current(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            coverage.main(['markdown'])
        self.assertEqual((ROOT / 'docs/figma-capabilities.generated.md').read_text(encoding='utf-8'), output.getvalue(),
                         'run: python3 -B tools/design_ops_coverage.py markdown > docs/figma-capabilities.generated.md')

    def test_summary_has_every_group_and_every_editor_only_feature_in_its_own_row(self):
        text = (ROOT / 'docs/figma-capabilities.md').read_text(encoding='utf-8')
        rows = {}
        for line in text.splitlines():
            cells = line.strip('|').split('|')
            if line.startswith('| ') and len(cells) == 4 and '(`' in cells[0]:
                name, identity = re.fullmatch(r' (.+) \(`([\w-]+)`\) ', cells[0]).groups()
                rows[identity] = (name, set(re.findall(r'\(`([\w-]+)`\)', cells[3])))
        self.assertEqual(rows, {group['id']: (group['titleKo'], {row['id'] for row in catalog()['uiOnly'] if row['group'] == group['id']})
                                for group in catalog()['groups']})

    def test_examples_in_the_skill_reference_compile(self):
        path = ROOT / 'skills/figma-flow/references/design-ops.md'
        blocks = re.findall(r'```json\n(.*?)```', path.read_text(encoding='utf-8'), re.S)
        self.assertTrue(blocks)
        for block in blocks:
            self.assertEqual(compiler.compile_document(json.loads(block), ROOT).warnings, [])

    def test_the_guide_says_the_same_in_its_three_languages(self):
        text = (ROOT / 'docs/guide.md').read_text(encoding='utf-8')
        korean, rest = text.split('## English quick start')
        english, japanese = rest.split('## 日本語クイックスタート')
        for term in ('surface_kind', 'placeholder-copy', 'figma-flow-artifact-critique-v3', '--prefix Shop', '--single-mode light', '--voice', 'updated-existing', 'undo-used',
                     'if_that_page_was_deleted', 'unreported_plans', 'runtime_current', 'refs.json', '--profile graphic'):
            for language, part in (('ko', korean), ('en', english), ('ja', japanese)):
                with self.subTest(term, language=language):
                    self.assertIn(term, part)


if __name__ == '__main__':
    unittest.main()
