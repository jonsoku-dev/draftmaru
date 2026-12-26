"""The request starts a design. Only the later decision approves starting the app."""
from contextlib import contextmanager
from pathlib import Path
import json
import sys
import os
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import design_directions as directions
import figma_draft
import promote_idea
from direction_fixture import selected_direction, write
from test_direct_design import critique, make_direct
from workflow import Event, State


REQUEST = 'Figma. Design one direction for Fixture title and build the app based on the design.'


def turn(path, text, role='user', phase='final_answer'):
    with path.open('a') as stream:
        stream.write(json.dumps({'timestamp': '2026-12-11T04:00:00Z', 'type': 'response_item',
                                 'payload': {'type': 'message', 'role': role, 'phase': phase,
                                             'content': [{'text': text}]}}) + '\n')


def graph_in(locale):
    return locale and {'version': 1, 'specification_locale': locale, 'nodes': [{'id': 'R', 'type': 'requirement', 'title': 'Read a note'}, {'id': 'S', 'type': 'screen', 'title': 'Reader'}],
                       'edges': [{'from': 'R', 'to': 'S', 'type': 'appears on'}]}


@contextmanager
def reviewed(locale=None):
    # Isolate the decision from the native getter tests in test_native_flow_completeness.
    with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp), graph_in(locale)) as f, \
         patch.object(figma_draft, 'require_complete_flow', create=True):
        manifest, _ = make_direct(f, REQUEST)
        data = json.loads(manifest.read_text())
        item = data['candidates'][0]
        evidence = write(manifest.parent / 'native.json', {'observed_at': '2026-12-11T03:00:00Z'})
        data['native_review'] = {'readback': directions.pin(evidence)}
        write(manifest, data)
        turn(f.user_event, REQUEST)
        report = {'passed': True, 'file_key': 'sample', 'page_id': '1:2',
                  'screens': [{'id': '9:2', 'key': item['id'] + '.main'}]}
        presentation = (f"[{item['id']}](https://www.figma.com/design/sample/?node-id=9-2) "
                        f"{data['review_id']} {directions.pin(manifest)['sha256']} 시안 확정")
        with patch.object(directions, '_native_review', return_value=report):
            yield manifest, f.user_event, manifest.parent / 'selection.json', presentation


class AppApprovalTests(unittest.TestCase):
    def test_initial_instruction_is_not_final_design_approval(self):
        with reviewed() as (manifest, transcript, out, presentation):
            with self.assertRaises(ValueError, msg='initial instruction cannot authorize app creation'):
                directions.record_direct_admission(manifest, transcript, out)
            self.assertFalse(out.exists())

    def test_only_visible_current_frame_and_explicit_later_decision_count(self):
        with reviewed() as (manifest, transcript, out, presentation):
            turn(transcript, '시안 확정')
            turn(transcript, presentation, 'assistant', 'commentary')
            turn(transcript, '시안 확정')
            turn(transcript, presentation.replace('9-2', '9-3'), 'assistant')
            turn(transcript, '시안 확정')
            turn(transcript, presentation, 'assistant')
            turn(transcript, '알아서 진행해')
            with self.assertRaises(ValueError):
                directions.record_direct_admission(manifest, transcript, out)
            turn(transcript, '시안 확정')
            selected = directions.record_direct_admission(manifest, transcript, out)
            graph = Path(selected['product_graph']['path'])
            brief = Path(json.loads(manifest.read_text())['brief']['path'])
            result = directions.admit_implementation(out, graph, brief)
            self.assertEqual(result['candidate_sha256'], selected['candidate_sha256'])
            with self.assertRaises(ValueError):
                directions.admit_implementation(out, graph, write(manifest.parent/'other', {}))
            turn(transcript, '시안 확정 취소')
            with self.assertRaises(directions.SelectionRequired):
                directions.require_implementation_selection(out, graph)

    def test_the_reply_to_show_links_the_verified_frame_and_asks_for_the_decision(self):
        with reviewed() as (manifest, transcript, out, _):
            review = json.loads(manifest.read_text())['agent_review']['path']
            shown = directions.review_draft(manifest, review)
            self.assertFalse(shown['production_admitted'])
            for part in ('https://www.figma.com/design/sample/?node-id=9-2', '“시안 확정”', shown['draft_sha256']):
                self.assertIn(part, shown['presentation'])
            turn(transcript, shown['presentation'], 'assistant')
            turn(transcript, '시안 확정')
            self.assertEqual(directions.record_direct_admission(manifest, transcript, out)['state'], State.SELECTED.value)
            self.assertEqual(directions.guard_production(out, event=Event.HANDOFF_NATIVE)['state'], State.NATIVE.value)
            with self.assertRaisesRegex(directions.SelectionRequired, 'Selected graph requires actual native handoff'):
                directions.guard_production(out, event=Event.IMPLEMENT)
            for options in ({'event': Event.HANDOFF_NATIVE, 'batch_path': 'batch.json'}, {'event': Event.IMPLEMENT, 'native_readback': 'readback.json'}):
                with self.assertRaisesRegex(directions.SelectionRequired, 'Both actual'):
                    directions.guard_production(out, **options)
            with patch.object(directions, '_native_review', return_value={'screens': [], 'file_key': 'sample'}), self.assertRaisesRegex(ValueError, 'No verified Figma entry screen'):
                directions.review_draft(manifest, review)

    def test_the_presentation_speaks_the_language_of_the_graph_and_its_own_answer_is_accepted(self):
        for locale, answer in (('en', 'Approve design'), ('ja', 'デザイン確定')):
            with self.subTest(locale), reviewed(locale) as (manifest, transcript, out, _):
                shown = directions.review_draft(manifest, json.loads(manifest.read_text())['agent_review']['path'])
                self.assertIn(answer, shown['presentation'])
                self.assertNotRegex(shown['presentation'], '[가-힣]')
                turn(transcript, shown['presentation'], 'assistant')
                turn(transcript, answer)
                self.assertEqual(directions.record_direct_admission(manifest, transcript, out)['candidate_id'], 'A')

    def test_a_comparison_shows_both_frames_and_waits_for_one(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f, patch.object(figma_draft, 'require_complete_flow'):
            data = json.loads(f.manifest.read_text())
            Path(data['brief']['path']).write_text('Figma. Compare two designs for Fixture title and build the app based on the chosen design.')
            data.update(mode='compare', review_destination='figma', brief=directions.pin(data['brief']['path']), workflow_state='native-review-pending', workflow_symbol='NATIVE_REVIEW_PENDING')
            evidence = write(f.manifest.parent / 'native.json', {'observed_at': '2026-12-11T03:00:00Z'})
            write(f.manifest, data)
            review = write(f.manifest.parent / 'critique.json', critique(data))
            directions.review_draft(f.manifest, review)
            report = {'passed': True, 'file_key': 'sample', 'page_id': '1:2', 'screens': [{'id': f'9:{index}', 'key': name + '.main'} for index, name in enumerate('AB', 2)]}
            with patch.object(directions, '_native_review', return_value=report):
                shown = directions.verify_native_review(f.manifest, evidence)
                self.assertEqual((shown['workflow_symbol'], shown['production_admitted']), ('WAIT_SELECTION', False))
                for part in ('node-id=9-2', 'node-id=9-3', '(A / B)', '하나 골라 주세요'):
                    self.assertIn(part, shown['presentation'])
                self.assertEqual(Path(shown['question']).read_text(), shown['presentation'])
                self.assertEqual(directions.status(f.manifest)['review']['next_action'], 'present')
                f.selection_path.unlink()
                f.user_event.write_text('')
                turn(f.user_event, shown['presentation'], 'assistant')
                turn(f.user_event, '둘 다 좋아')
                with self.assertRaisesRegex(directions.SelectionRequired, 'one exact candidate selection'):
                    directions.record_selection(f.manifest, f.user_event, f.selection_path)
                turn(f.user_event, shown['presentation'], 'assistant')
                turn(f.user_event, 'B')
                selected = directions.record_selection(f.manifest, f.user_event, f.selection_path)
                self.assertEqual(selected['candidate_id'], 'B')
                record = json.loads(f.selection_path.read_text())
                record['human']['text_sha256'] = '0' * 64
                write(f.selection_path, record)
                with self.assertRaisesRegex(directions.SelectionRequired, 'App design decision or managed history changed'):
                    directions.require_selected(f.selection_path)

    def test_the_written_prompt_of_a_figma_comparison_is_enough_to_choose(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            data = json.loads(f.manifest.read_text())
            Path(data['brief']['path']).write_text('Figma native draft review. Compare two possible note-reading layouts.')
            data.update(mode='compare', review_destination='figma', brief=directions.pin(data['brief']['path']), workflow_state='native-review-pending', workflow_symbol='NATIVE_REVIEW_PENDING')
            evidence = write(f.manifest.parent / 'native.json', {'observed_at': '2026-12-11T03:00:00Z'})
            write(f.manifest, data)
            directions.review_draft(f.manifest, write(f.manifest.parent / 'critique.json', critique(data)))
            report = {'passed': True, 'file_key': 'sample', 'page_id': '1:2', 'screens': [{'id': f'9:{index}', 'key': name + '.main'} for index, name in enumerate('AB', 2)]}
            with patch.object(directions, '_native_review', return_value=report):
                prompt = Path(directions.verify_native_review(f.manifest, evidence)['question']).read_text()
                card = [{'type': 'function_call', 'name': 'request_user_input', 'call_id': 'card', 'arguments': json.dumps({'questions': [
                            {'id': 'choice', 'question': prompt, 'options': [{'label': 'A'}, {'label': 'B'}]}]})},
                        {'type': 'function_call_output', 'call_id': 'card', 'output': json.dumps({'answers': {'choice': {'answers': ['B']}}})}]
                f.selection_path.unlink()
                f.user_event.write_text(''.join(json.dumps({'timestamp': '2026-12-11T04:00:00Z', 'type': 'response_item', 'payload': row}) + '\n' for row in card))
                self.assertEqual(directions.record_selection(f.manifest, f.user_event, f.selection_path)['candidate_id'], 'B')
                f.selection_path.unlink()
                f.user_event.write_text('')
                turn(f.user_event, prompt, 'assistant')
                turn(f.user_event, 'B')
                self.assertEqual(directions.record_selection(f.manifest, f.user_event, f.selection_path)['candidate_id'], 'B')

    def test_the_approval_of_the_guide_and_its_polite_forms_count(self):
        for answer, approved in (('The design is final.', True), ('I approve the design', True), ('시안을 확정합니다.', True), ('デザインを確定してください', True),
                                 ('Is the design final?', False), ('The design is not final.', False), ('시안 확정 전이에요', False)):
            with self.subTest(answer), reviewed() as (manifest, transcript, out, shown):
                turn(transcript, shown, 'assistant')
                turn(transcript, answer)
                if approved:
                    self.assertEqual(directions.record_direct_admission(manifest, transcript, out)['candidate_id'], 'A')
                else:
                    with self.assertRaises(directions.SelectionRequired):
                        directions.record_direct_admission(manifest, transcript, out)

    def test_an_interrupted_or_foreign_history_does_not_approve(self):
        def call(transcript, name, arguments, answer=None):
            rows = [{'type': 'function_call', 'name': name, 'call_id': 'call-1', 'arguments': json.dumps(arguments)}]
            if answer is not None:
                rows.append({'type': 'function_call_output', 'call_id': 'call-1', 'output': json.dumps({'answers': {'next': {'answers': [answer]}}})})
            with transcript.open('a') as stream:
                for payload in rows:
                    stream.write(json.dumps({'timestamp': '2026-12-11T04:00:00Z', 'type': 'response_item', 'payload': payload}) + '\n')

        def ask(answer):
            return lambda transcript, shown: (turn(transcript, shown, 'assistant'), call(transcript, 'request_user_input', {'questions': [{'id': 'next', 'question': 'Continue?'}]}, answer))
        cases = {'another question after the presentation': ask(None),
                 'a hold given as an answer': ask('잠깐 기다려'), 'an answer to another question': ask('Yes'),
                 'a presentation of another review': lambda transcript, shown: turn(transcript, shown.replace('figma.com/design/sample', 'figma.com/design/other'), 'assistant')}
        for name, interrupt in cases.items():
            with self.subTest(name), reviewed() as (manifest, transcript, out, shown):
                interrupt(transcript, shown)
                turn(transcript, '시안 확정')
                with self.assertRaisesRegex(directions.SelectionRequired, '시안 확정'):
                    directions.record_direct_admission(manifest, transcript, out)
        with reviewed() as (manifest, transcript, out, shown):
            turn(transcript, shown, 'assistant')
            turn(transcript, '시안 확정')
            turn(transcript, '시안 확정')
            complete = transcript.read_text()
            self.assertEqual(directions.record_direct_admission(manifest, transcript, out)['candidate_id'], 'A')
            out.unlink()
            transcript.write_text(complete + '{"type": "resp')
            with self.assertRaisesRegex(ValueError, 'Incomplete app review history'):
                directions.record_direct_admission(manifest, transcript, out)
            transcript.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': 'other-thread'}}) + '\n' + complete)
            with patch.dict(os.environ, {'CODEX_THREAD_ID': 'this-thread'}), self.assertRaisesRegex(ValueError, 'must belong to this conversation'):
                directions.record_direct_admission(manifest, transcript, out)

    def test_technical_flag_cannot_bypass_combined_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            brief = Path(tmp)/'brief.md'
            brief.write_text(REQUEST)
            with self.assertRaises(directions.SelectionRequired):
                promote_idea.require_selection({'design_intent': 'technical'}, None, None, brief)
