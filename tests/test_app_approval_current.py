"""Synthetic app review histories. No access to real sessions, Figma or a generator."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import design_directions as directions
from direction_fixture import write
from test_app_approval import REQUEST, reviewed, turn


class CurrentAppApprovalTests(unittest.TestCase):
    def test_new_user_turn_or_replaced_review_supersedes_app_approval(self):
        with reviewed() as (manifest, transcript, out, presentation):
            turn(transcript, presentation, 'assistant')
            turn(transcript, '시안 확정')
            selected = directions.record_direct_admission(manifest, transcript, out)
            graph = Path(selected['product_graph']['path'])
            brief = Path(json.loads(manifest.read_text())['brief']['path'])
            approved = transcript.read_text()
            for role, text in [('user', '버튼은 파란색으로 해줘'), ('user', '아직은 아니야'),
                               ('user', 'Actually, not yet.'), ('user', 'この案はまだです'),
                               ('assistant', presentation.replace('9-2', '9-3'))]:
                with self.subTest(role=role, text=text):
                    transcript.write_text(approved)
                    turn(transcript, text, role)
                    with self.assertRaises(directions.SelectionRequired):
                        directions.admit_implementation(out, graph, brief)

    def test_direct_approval_must_reference_the_current_visible_presentation(self):
        for change in ('다른 질문입니다. 시작할까요?', '버튼은 파란색으로 해줘'):
            with self.subTest(change=change), reviewed() as (manifest, transcript, out, presentation):
                turn(transcript, presentation, 'assistant')
                turn(transcript, change, 'assistant' if '?' in change else 'user')
                turn(transcript, '시안 확정')
                with self.assertRaises(ValueError):
                    directions.record_direct_admission(manifest, transcript, out)
                self.assertFalse(out.exists())

    def test_earlier_timestamp_cannot_approve_a_later_presentation(self):
        with reviewed() as (manifest, transcript, out, presentation):
            turn(transcript, presentation, 'assistant')
            turn(transcript, '시안 확정')
            transcript.write_text(transcript.read_text().replace(
                '04:00:00Z', '05:00:00Z', 2))
            with self.assertRaises(ValueError):
                directions.record_direct_admission(manifest, transcript, out)
            self.assertFalse(out.exists())

    def test_compare_decision_cannot_survive_a_revision_or_replaced_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brief = root / 'brief.md'
            brief.write_text('Compare two designs for the app. Design the UI and build the app.')
            native = write(root / 'native.json', {'observed_at': '2026-12-11T03:00:00Z'})
            candidates = [{'id': name, 'title': 'Direction ' + name, 'sha256': name.lower() * 64}
                          for name in ('A', 'B')]
            draft = {'draft': {'path': str(root / 'manifest'), 'sha256': 'c' * 64},
                     'data': {'mode': 'compare', 'review_destination': 'figma', 'review_id': 'review-1',
                              'brief': directions.pin(brief), 'native_review': {'readback': directions.pin(native)},
                              'review_surface': {'path': '/review.html'}, 'comparison_image': {'path': '/image.png'},
                              'candidates': candidates}}
            report = {'passed': True, 'file_key': 'sample',
                      'screens': [{'id': '1:1', 'key': 'A.main'}, {'id': '1:2', 'key': 'B.main'}]}
            presentation = (f"review-1 {'c' * 64} /review.html /image.png A {'a' * 64} B {'b' * 64}\n"
                            "[A](https://www.figma.com/design/sample/?node-id=1-1)\n"
                            "[B](https://www.figma.com/design/sample/?node-id=1-2)")
            transcript = root / 'session.jsonl'
            with patch.object(directions, 'user_record_root', return_value=root), \
                 patch.object(directions, '_native_review', return_value=report):
                turn(transcript, presentation, 'assistant')
                turn(transcript, 'A')
                human, candidate = directions._human(draft, transcript)
                self.assertEqual(candidate['id'], 'A')
                approved = transcript.read_text()
                for role, text in [('user', 'A와 B를 섞어줘'), ('user', '개발은 보류해줘'),
                                   ('assistant', presentation.replace('1-1', '2-1'))]:
                    with self.subTest(text=text):
                        transcript.write_text(approved)
                        turn(transcript, text, role)
                        with self.assertRaises(ValueError):
                            directions._human(draft, transcript, expected=human)
                transcript.write_text('')
                turn(transcript, presentation, 'assistant')
                turn(transcript, 'Direction A로 진행해줘. 앱은 만들지 마.')
                with self.assertRaises(ValueError):
                    directions._human(draft, transcript)

    def test_prepare_only_cannot_emit_app_instructions_before_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            brief = root / 'brief.md'
            brief.write_text(REQUEST)
            graph = {'nodes': [{'id': 'S', 'type': 'screen', 'title': 'Main', 'status': 'planned'}], 'edges': []}
            draft = write(root / 'draft.json', {'version': 1, **graph})
            catalog = write(root / 'catalog.json', {'version': 1, 'projects': [
                dict(label='App', status='draft', graph_sha256=directions.pin(draft)['sha256'], **graph)]})
            for intent in ('technical', 'create'):
                with self.subTest(intent=intent):
                    out = root / intent
                    result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/promote_idea.py'),
                                             '--idea', 'App', '--catalog', str(catalog), '--graph', str(draft),
                                             '--brief', str(brief), '--intent', intent, '--out', str(out),
                                             '--prepare-only'], capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertIn('WAIT_SELECTION', result.stderr)
                    self.assertFalse(out.exists())
