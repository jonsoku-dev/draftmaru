"""An approved design-only brief is still not an order to generate an app."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import design_directions as directions
import promote_idea
from direction_fixture import selected_direction, write
from test_app_approval import reviewed, turn
from test_direct_design import make_direct


class DesignScopeTests(unittest.TestCase):
    def test_design_only_does_not_imply_app_admission(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as f:
            request = 'Figma. Create one direction for the app without comparison. Design only.'
            manifest, _ = make_direct(f, request)
            data = json.loads(manifest.read_text())
            native = write(manifest.parent / 'native.json', {'observed_at': '2026-12-11T03:00:00Z'})
            data['native_review'] = {'readback': directions.pin(native)}
            write(manifest, data)
            turn(f.user_event, request)
            target = manifest.parent / 'selection.json'
            with patch.object(directions, '_native_review', return_value={'passed': True}):
                selected = directions.record_direct_admission(manifest, f.user_event, target)
                graph = Path(selected['product_graph']['path'])
                brief = Path(data['brief']['path'])
                self.assertEqual(directions.require_selected(target)['candidate_id'], selected['candidate_id'])
                with self.assertRaises(directions.SelectionRequired, msg='design approval cannot start an app'):
                    directions.admit_implementation(target, graph, brief)
                with self.assertRaises(directions.SelectionRequired):
                    promote_idea.require_selection({'design_intent': 'create'}, graph, target, brief)

    def test_confirm_design_synonym_survives_status_but_not_an_edit(self):
        with reviewed() as (manifest, transcript, out, presentation):
            turn(transcript, presentation, 'assistant')
            turn(transcript, '디자인 확정')
            chosen = directions.record_direct_admission(manifest, transcript, out)
            turn(transcript, '진행 상황 알려줘')
            turn(transcript, '계속 진행해줘')
            self.assertEqual(directions.require_selected(out)['candidate_id'], chosen['candidate_id'])
            turn(transcript, '버튼을 위쪽으로 옮겨줘')
            with self.assertRaises(directions.SelectionRequired):
                directions.require_selected(out)
