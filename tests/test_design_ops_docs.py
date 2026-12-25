"""The design-ops documents follow the catalog, and their examples are valid documents."""
import contextlib
import io
import json
from pathlib import Path
import re
import shlex
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import design_craft
import design_kit
import design_ops_compile as compiler
import design_ops_coverage as coverage
import design_patterns
from design_ops_types import catalog


class DesignOpsDocsTest(unittest.TestCase):
    def test_examples_in_the_skill_reference_compile(self):
        path = ROOT / 'skills/draftmaru/references/design-ops.md'
        blocks = re.findall(r'```json\n(.*?)```', path.read_text(encoding='utf-8'), re.S)
        self.assertTrue(blocks)
        for block in blocks:
            self.assertEqual(compiler.compile_document(json.loads(block), ROOT).warnings, [])

    def test_theme_kit_and_screen_of_an_example_share_one_set_of_names(self):
        # Otherwise the lint links the screen to the variables of another set.
        tools = {tool.__name__: tool for tool in (design_craft, design_kit, design_patterns)}
        for path in ('skills/draftmaru/references/design-ops.md', 'docs/guide.md'):
            names, commands = set(), re.findall(r'^ *python3 -B tools/(design_craft|design_kit|design_patterns)\.py ((?:theme|ops|build) .*) > ', (ROOT / path).read_text(encoding='utf-8'), re.M)
            for tool, options in commands:
                with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(tools[tool].main(shlex.split(options)), 0)
                made = json.loads(out.getvalue())
                names.add(f"{made['prefix']} Color" if 'prefix' in made else next(op['name'] for op in made['ops'] if op.get('as') == 'craft.color'))
            self.assertEqual((len(commands), len(names)), (4, 1), (path, names))

if __name__ == '__main__':
    unittest.main()
