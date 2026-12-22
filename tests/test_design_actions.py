"""The design commands end to end: what each one prints, and what it says when it stops."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import asset_batch
import design_actions
import sync_workflow
import workflow
from direction_fixture import selected_direction, write
from test_direct_design import REQUEST, critique, make_direct
from workflow import State


def run(*argv):
    """Exit code and the JSON (or text) of the stream the command used."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = design_actions.main([str(value) for value in argv])
    text = out.getvalue() or err.getvalue()
    if out.getvalue() and err.getvalue():
        raise AssertionError('one answer on two streams')
    try:
        return code, json.loads(text)
    except ValueError:
        return code, text


class SelectedDirectionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        context = selected_direction(self.base)
        self.fixture = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def test_a_choice_leads_to_the_app_and_to_the_image_requests(self):
        f = self.fixture
        code, selected = run('validate-selection', '--selection', f.selection_path)
        self.assertEqual((code, selected['candidate_id']), (0, 'A'))
        brief = json.loads(f.manifest.read_text())['brief']['path']
        code, admitted = run('admit-implementation', '--selection', f.selection_path, '--graph', f.product_graph, '--brief', brief)
        self.assertEqual((code, admitted), (0, {
            'candidate_id': 'A', 'candidate_sha256': selected['candidate_sha256'], 'selection_sha256': selected['selection_sha256'],
            'effect_status': 'admitted-not-executed'}))
        concept, pack = self.base / 'concept.md', self.base / 'pack'
        concept.write_text('Use a shared game world and the exact chosen printable composition.')
        asset_batch.freeze(concept, [], ['label:logo', 'key:key_art', 'cast:character', 'plate:section_title', 'frame:button_frame'],
                           pack, selection_path=f.selection_path, batch_id='batch', game_id='game', concept_id='concept', version='1')
        packet = pack / 'generation-requests.json'
        command = ('generate-requests', '--selection', f.selection_path, '--batch', pack / 'batch.json', '--requests', packet)
        code, released = run(*command)
        self.assertEqual((code, released['workflow_symbol']), (0, State.GENERATION.name))
        self.assertEqual(released['requests'], json.loads(packet.read_text())['requests'])
        self.assertIn('Actual image_gen host calls', released['pending'])
        packet.write_text('{}')
        code, blocked = run(*command)
        self.assertEqual((code, blocked['cause'], blocked['executed']), (1, 'invalid-input', []))
        self.assertIn('Cached host requests differ', blocked['blocked_reason'])

    def test_a_new_choice_is_waited_for_after_reselect(self):
        f = self.fixture
        code, revoked = run('reselect', '--selection', f.selection_path)
        self.assertEqual((code, revoked['workflow_state']), (0, State.WAIT_SELECTION.value))
        for command in (('validate-selection', '--selection', f.selection_path),
                        ('admit-implementation', '--selection', f.selection_path, '--graph', f.product_graph, '--brief', f.product_graph)):
            with self.subTest(command[0]):
                code, blocked = run(*command)
                self.assertEqual((code, blocked['cause'], blocked['required_boundary']),
                                 (1, 'selection-required', State.WAIT_SELECTION.name))
        self.assertIn('앱 작업을 중단하고', blocked['next_action'])
        # The answer that was already used is not a new answer.
        command = ('select', '--manifest', f.manifest, '--user-event', f.user_event, '--out', f.selection_path)
        code, blocked = run(*command)
        self.assertEqual((code, blocked['workflow_symbol']), (1, State.WAIT_SELECTION.name))
        review = json.loads(f.manifest.read_text())['review_id']
        shown = f"Review {review} {design_actions.directions.pin(f.manifest)['sha256']}. Compare A and B."
        with f.user_event.open('a') as stream:
            for role, kind, text in (('assistant', 'output_text', shown), ('user', 'input_text', 'B')):
                stream.write(json.dumps({'type': 'response_item', 'payload': {
                    'type': 'message', 'role': role, 'content': [{'type': kind, 'text': text}]}}) + '\n')
        code, selected = run(*command)
        self.assertEqual((code, selected.get('candidate_id')), (0, 'B'), selected)

    def test_a_direct_design_is_reviewed_and_admitted(self):
        f = self.fixture
        manifest, review = make_direct(f)
        code, reviewed = run('review', '--manifest', manifest, '--judgement', review)
        self.assertEqual((code, reviewed['workflow_state']), (0, State.SELECTION_READY.value))
        out = manifest.parent / 'selection.json'
        command = ('admit-direct', '--manifest', manifest, '--user-event', f.user_event, '--out', out)
        code, blocked = run(*command)
        self.assertEqual((code, out.exists()), (1, False))
        with f.user_event.open('a') as stream:
            stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': REQUEST}}) + '\n')
        code, admitted = run(*command)
        self.assertEqual((code, admitted['authority']), (0, 'direct-user-instruction'))
        self.assertTrue(out.is_file())

    def test_a_computer_without_pillow_is_told_what_to_install(self):
        with mock.patch.dict(sys.modules, {'PIL': None}):
            code, blocked = run('review', '--manifest', self.fixture.manifest, '--judgement', self.fixture.manifest)
        self.assertEqual((code, blocked['cause']), (1, 'missing-dependency'), blocked)
        self.assertIn('-m pip install Pillow', blocked['next_action'])

    def test_a_changed_input_is_named_and_never_repaired(self):
        f = self.fixture
        data = json.loads(f.manifest.read_text())
        judgement = write(self.base / 'judgement.json', critique(data))
        source = Path(data['candidates'][0]['source']['path'])
        source.write_text(source.read_text() + '<p>later</p>')
        before = f.manifest.read_bytes()
        code, blocked = run('review', '--manifest', f.manifest, '--judgement', judgement)
        self.assertEqual((code, blocked['cause'], blocked['workflow_state']), (1, 'stale-input', None))
        self.assertIn(str(source), blocked['blocked_reason'])
        self.assertIn('해시를 손으로 고치지 마세요', blocked['next_action'])
        self.assertEqual(f.manifest.read_bytes(), before)


class CommandTest(unittest.TestCase):
    def test_the_workflow_graph_in_both_forms(self):
        code, graph = run('graph')
        self.assertEqual((code, graph), (0, workflow.public_graph()))
        code, text = run('graph', '--format', 'mermaid')
        self.assertEqual((code, text), (0, workflow.mermaid() + '\n'))

    def test_a_changed_workflow_names_its_check(self):
        with tempfile.TemporaryDirectory() as folder:
            selection = Path(folder, 'selection.json')
            command = ('reselect', '--selection', selection)
            with mock.patch.object(sync_workflow, 'check', return_value=['docs']):
                code, blocked = run(*command)
            self.assertEqual((code, blocked['cause']), (1, 'workflow-drift'))
            self.assertIn('tools/sync_workflow.py --check', blocked['next_action'])

if __name__ == '__main__':
    unittest.main()
