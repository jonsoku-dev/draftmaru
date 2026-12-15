"""Keep the generation-stage text layout guide synchronized with web_design.js."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
BRIDGE_PATH = ROOT / 'figma-bridge/web_design.js'
GUIDE_PATH = ROOT / 'docs/guide.md'

TEXT_LAYOUT_FUNCTIONS = ('webFitTextX', 'webReflowText', 'webLayoutText')
REASON_LITERAL = re.compile(r"\breason\s*=\s*(?:[^'\n]*\|\|\s*)?'([^']+)'")


def _extract_function_body(source, name):
    marker = f'function {name}('
    start = source.index(marker)
    brace = source.index('{', start)
    depth = 0
    for index in range(brace, len(source)):
        char = source[index]
        if char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0:
                return source[brace:index + 1]
    raise AssertionError(f'Unclosed function {name}')


def _text_layout_reasons():
    source = BRIDGE_PATH.read_text(encoding='utf-8')
    reasons = set()
    for name in TEXT_LAYOUT_FUNCTIONS:
        reasons.update(REASON_LITERAL.findall(_extract_function_body(source, name)))
    return reasons


class GenerationTextGuideSyncTests(unittest.TestCase):
    def test_guide_documents_every_text_layout_reason(self):
        reasons = _text_layout_reasons()
        self.assertGreaterEqual(len(reasons), 8)
        guide = GUIDE_PATH.read_text(encoding='utf-8')
        start = guide.index('<a id="generation-text-layout"></a>')
        end = guide.index('<a id="compare-flow"></a>', start)
        section = guide[start:end]
        for reason in sorted(reasons):
            with self.subTest(reason=reason):
                self.assertIn(reason, section)

    def test_generation_text_layout_anchor_and_links_exist(self):
        guide = GUIDE_PATH.read_text(encoding='utf-8')
        self.assertIn('<a id="generation-text-layout"></a>', guide)
        linked_files = (
            'docs/guide.md',
            'docs/web-design-capture.md',
            'skills/figma-flow/SKILL.md',
            'docs/site/docs/user/workflows.md',
            'docs/site/docs/user/troubleshooting.md',
            'docs/site/i18n/ja/docusaurus-plugin-content-docs/current/user/workflows.md',
            'docs/site/i18n/ja/docusaurus-plugin-content-docs/current/user/troubleshooting.md',
        )
        for relative in linked_files:
            with self.subTest(path=relative):
                text = (ROOT / relative).read_text(encoding='utf-8')
                self.assertIn('#generation-text-layout', text)


if __name__ == '__main__':
    unittest.main()
