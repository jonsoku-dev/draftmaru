"""Isolated controller fixtures; no real user approval, GUI, hooks or production generation."""
import copy
import io
import json
from contextlib import redirect_stderr
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import app_states
import design_actions
import design_directions as directions
import sync_workflow
from workflow import State
from direction_fixture import selected_direction
from test_direct_design import make_direct


def full_disk(marker):
    """Every file write that contains `marker` stops halfway, as on a full disk."""
    real = io.open

    def limited(*args, **options):
        stream = real(*args, **options)
        write = getattr(stream, 'write', None)

        def fail(content):
            if marker in (content if isinstance(content, str) else bytes(content).decode(errors='ignore')):
                write(content[:len(content) // 2])
                stream.flush()
                raise OSError(28, 'No space left on device')
            return write(content)
        stream.write = fail
        return stream
    return mock.patch('io.open', limited)


class DirectionAdmissionTests(unittest.TestCase):
    def test_layout_css_is_part_of_structure_signature_but_palette_and_selectors_are_not(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            data = json.loads(f.manifest.read_text())
            content = directions.read(data['content'])
            html = []
            shared_html = Path(data['candidates'][0]['source']['path']).read_text().replace('</html>', '')
            for candidate, declarations in zip(data['candidates'], ('left: 24px; width: 680px', 'left: 360px; width: 320px')):
                source = Path(candidate['source']['path'])
                source.write_text(shared_html + f'<style>.panel{{{declarations};color:#123456}}</style></html>')
                candidate['source'] = directions.pin(source)
                candidate['sha256'] = directions.digest({key: candidate[key] for key in ('id', 'title', 'composition', 'typography', 'interaction', 'source', 'review', 'product_graph', 'previews')})
                html.append(directions._candidate(candidate, content))
            self.assertNotEqual(html[0]['signatures']['structure'], html[1]['signatures']['structure'])
            self.assertEqual(directions._layout_signature('<style>.a{left:24px;color:red}</style>'),
                             directions._layout_signature('<style>.renamed{left:24px;color:blue}</style>'))

    def test_selected_fixture_is_exact_idempotent_and_append_only(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            before = f.selection_path.read_bytes()
            admitted = directions.record_selection(f.manifest, f.user_event, f.selection_path)
            self.assertEqual(admitted['state'], State.SELECTED.value)
            self.assertEqual(f.selection_path.read_bytes(), before)
            with f.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'agent_message', 'message': 'Read-only audit.'}}) + '\n')
            self.assertEqual(directions.require_selected(f.selection_path)['selection_sha256'], directions.pin(f.selection_path)['sha256'])

    def test_no_choice_auto_delegation_and_all_form_choice_do_not_authorize(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            original = f.selection_path.read_bytes()
            records = [json.loads(line) for line in f.user_event.read_text().splitlines()]
            for role, text in [('assistant', 'A'), ('user', '1,2,3 모두'), ('user', '알아서 선택해줘')]:
                changed = copy.deepcopy(records)
                changed[-1]['payload'].update(role=role, content=[{'type': 'input_text', 'text': text}])
                f.user_event.write_text(''.join(json.dumps(item) + '\n' for item in changed))
                with self.assertRaises(ValueError):
                    directions.record_selection(f.manifest, f.user_event, f.selection_path)
                self.assertEqual(f.selection_path.read_bytes(), original)

    def test_structured_real_user_reply_and_explicit_revocation(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            data = json.loads(f.manifest.read_text())
            reply = '<send_user_message_question_reply>' + json.dumps([{'questionItemId': 'direction',
                'question': data['review_id'] + ' ' + directions.pin(f.manifest)['sha256'], 'answer': 'B'}]) + '</send_user_message_question_reply>'
            with f.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': reply}}) + '\n')
            self.assertEqual(directions.record_selection(f.manifest, f.user_event, f.selection_path)['candidate_id'], 'B')
            with f.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': '선택 취소'}}) + '\n')
            with self.assertRaises(directions.SelectionRequired):
                directions.require_selected(f.selection_path)

    def test_a_choice_on_a_question_card_can_be_changed_later(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            f.selection_path.unlink()
            prompt = (f.manifest.parent / 'selection-prompt.txt').read_text()
            card = [{'type': 'function_call', 'name': 'request_user_input', 'call_id': 'card', 'arguments': json.dumps({'questions': [
                        {'id': 'choice', 'question': prompt, 'options': [{'label': 'A'}, {'label': 'B'}]}]})},
                    {'type': 'function_call_output', 'call_id': 'card', 'output': json.dumps({'answers': {'choice': {'answers': ['B']}}})}]
            f.user_event.write_text(''.join(json.dumps({'type': 'response_item', 'payload': payload}) + '\n' for payload in card))
            self.assertEqual(directions.record_selection(f.manifest, f.user_event, f.selection_path)['candidate_id'], 'B')
            with f.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': 'A'}}) + '\n')
            self.assertEqual(directions.record_selection(f.manifest, f.user_event, f.selection_path)['candidate_id'], 'A')

    def test_stale_candidate_and_duplicate_or_cosmetic_candidates_fail(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            data = json.loads(f.manifest.read_text())
            broken = copy.deepcopy(data)
            second = broken['candidates'][1]
            second['previews'] = copy.deepcopy(broken['candidates'][0]['previews'])
            second['sha256'] = directions.digest({key: value for key, value in second.items() if key != 'sha256'})
            with self.assertRaisesRegex(ValueError, 'Same-byte|cosmetic'):
                directions.validate_draft(f.manifest, require_agent_review=False, _data=broken)
            source = Path(data['candidates'][0]['source']['path'])
            source.write_text(source.read_text() + '<p>Changed scope</p>')
            with self.assertRaises(directions.SelectionRequired):
                directions.require_selected(f.selection_path)

    def test_reselect_invalidates_active_eligibility_without_deleting_history(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            old = f.selection_path.read_bytes()
            result = directions.reselect(f.selection_path)
            self.assertEqual(result['workflow_state'], State.WAIT_SELECTION.value)
            self.assertTrue(result['invalidated_active_records'])
            self.assertEqual(Path(result['archived_selection']['path']).read_bytes(), old)
            with self.assertRaises(directions.SelectionRequired):
                directions.require_selected(f.selection_path)
            with self.assertRaises(ValueError):
                directions.record_selection(f.manifest, f.user_event, f.selection_path)

    def test_a_full_disk_keeps_the_earlier_record_and_the_next_try_works(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            manifest, selection = f.manifest, f.selection_path
            judgement = json.loads(manifest.read_text())['agent_review']['path']

            def answer_again():
                with f.user_event.open('a') as stream:
                    stream.write(json.dumps({'type': 'response_item', 'payload': {
                        'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': 'A'}]}}) + '\n')
            select = lambda: directions.record_selection(manifest, f.user_event, selection)
            for name, prepare, action, path, marker in (
                    ('review', lambda: None, lambda: directions.review_draft(manifest, judgement), manifest, 'workflow_symbol'),
                    ('reselect', lambda: None, lambda: directions.reselect(selection), selection, 'archived_selection'),
                    ('select again', answer_again, select, selection, 'authority_boundary'),
                    ('first select', selection.unlink, select, selection, 'authority_boundary')):
                with self.subTest(name):
                    prepare()
                    before = path.read_bytes() if path.exists() else None
                    with full_disk(marker), self.assertRaisesRegex(OSError, 'No space left'):
                        action()
                    self.assertEqual(path.read_bytes() if path.exists() else None, before)
                    action()
                    json.loads(path.read_text())
            with full_disk('workflow_symbol'), self.assertRaisesRegex(OSError, 'No space left'):
                make_direct(f)
            self.assertTrue(make_direct(f)[0].is_file())

    def test_an_interrupted_archive_is_written_again(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            old = f.selection_path.read_bytes()
            with full_disk('human'), self.assertRaisesRegex(OSError, 'No space left'):
                directions.reselect(f.selection_path)
            self.assertEqual(Path(directions.reselect(f.selection_path)['archived_selection']['path']).read_bytes(), old)

    def test_candidate_scope_escape_and_early_error_do_not_invent_current_state(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            data = json.loads(f.manifest.read_text())
            data['candidates'][0]['source']['path'] = str(Path(tmp).parent / 'outside.html')
            with self.assertRaisesRegex(ValueError, 'escapes'):
                directions.validate_draft(f.manifest, require_agent_review=False, _data=data)
            error = io.StringIO()
            with redirect_stderr(error):
                code = design_actions.main(['draft', '--project', tmp, '--brief', 'missing.md', '--research', 'missing.md', '--from-existing', 'missing.json', '--out', str(Path(tmp) / 'no-output')])
            self.assertEqual(code, 1)
            self.assertIsNone(json.loads(error.getvalue())['workflow_state'])
            self.assertFalse((Path(tmp) / 'no-output').exists())

    def test_graph_exports_are_synchronized_and_product_state_drift_is_rejected(self):
        self.assertEqual(sync_workflow.check(), [])
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            state_id = 'STATE-READ'
            graph = base / 'graph.json'
            graph.write_text(json.dumps({'nodes': [{'id': state_id, 'type': 'state', 'title': 'Read'}]}))
            export = base / 'states.js'
            export.write_text(app_states.render(graph))
            consumer = base / 'app.js'
            consumer.write_text("import {AppState} from './states.js';const current=AppState.STATE_READ;")
            declaration = {'exports': [{'path': 'states.js'}], 'consumers': [{'path': 'app.js', 'export': 'states.js'}]}
            self.assertTrue(app_states.validate(graph, declaration, base)['passed'])
            consumer.write_text(consumer.read_text() + 'const duplicate=' + json.dumps(state_id) + ';')
            self.assertFalse(app_states.validate(graph, declaration, base)['passed'])
            consumer.write_text("import {AppState} from './states.js';const current=AppState.UNDECLARED;")
            self.assertFalse(app_states.validate(graph, declaration, base)['passed'])
            export.write_text(export.read_text() + '// drift')
            self.assertFalse(app_states.validate(graph, declaration, base)['passed'])


if __name__ == '__main__':
    unittest.main()
