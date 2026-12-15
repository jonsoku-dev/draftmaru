"""An exclusion is not a reason to fall back to unconstrained app generation."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import design_directions
import promote_idea
from direction_fixture import write


class DesignOnlyPreparationTests(unittest.TestCase):
    def test_no_app_prompt_for_design_only_or_suspended_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph = {'nodes': [{'id': 'S', 'type': 'screen', 'title': 'Main', 'status': 'planned'}], 'edges': []}
            source = write(root / 'draft.json', {'version': 1, **graph})
            catalog = write(root / 'catalog.json', {'version': 1, 'projects': [
                dict(label='Game', status='draft', graph_sha256=design_directions.pin(source)['sha256'], **graph)]})
            brief = root / 'brief.md'
            for i, text in enumerate(('게임 앱 시안만 피그마에서 만들어줘. 개발은 하지 마.',
                                      'Design a mobile app in Figma. Design only.',
                                      'アプリのデザインのみ。開発は不要です。',
                                      'Stop. Do not build the website.',
                                      '앱은 만들지 말고 시안만 보여줘.')):
                brief.write_text(text)
                for intent in ('create', 'technical'):
                    with self.subTest(text=text, intent=intent):
                        out = root / f'{i}-{intent}'
                        with self.assertRaises(design_directions.SelectionRequired,
                                               msg='an excluded app cannot emit a build prompt'):
                            promote_idea.prepare(catalog, 'Game', source, brief, out, intent=intent)
                        self.assertFalse(out.exists())

    def test_design_exclusion_does_not_block_a_technical_change(self):
        for brief in ('Skip design. Implement the service.', '디자인 없이 API만 구현해줘.',
                      'Fix the Cancel button in the existing web app.'):
            design_directions.require_non_app_scope(brief)
