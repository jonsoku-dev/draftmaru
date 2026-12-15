"""The request starts a design. Only the later decision approves starting the app."""
from contextlib import contextmanager
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import design_directions as directions
import figma_draft
import promote_idea
from direction_fixture import selected_direction, write
from test_direct_design import make_direct


REQUEST = 'Figma. Design one direction for Fixture title and build the app based on the design.'


def turn(path, text, role='user', phase='final_answer'):
    with path.open('a') as stream:
        stream.write(json.dumps({'timestamp': '2026-12-11T04:00:00Z', 'type': 'response_item',
                                 'payload': {'type': 'message', 'role': role, 'phase': phase,
                                             'content': [{'text': text}]}}) + '\n')


@contextmanager
def reviewed():
    # Isolate the decision from the native getter tests in test_native_flow_completeness.
    with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f, \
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

    def test_technical_flag_cannot_bypass_combined_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            brief = Path(tmp)/'brief.md'
            brief.write_text(REQUEST)
            with self.assertRaises(directions.SelectionRequired):
                promote_idea.require_selection({'design_intent': 'technical'}, None, None, brief)
