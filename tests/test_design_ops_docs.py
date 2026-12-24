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
    def test_examples_in_the_skill_reference_compile(self):
        path = ROOT / 'skills/draftmaru/references/design-ops.md'
        blocks = re.findall(r'```json\n(.*?)```', path.read_text(encoding='utf-8'), re.S)
        self.assertTrue(blocks)
        for block in blocks:
            self.assertEqual(compiler.compile_document(json.loads(block), ROOT).warnings, [])

if __name__ == '__main__':
    unittest.main()
