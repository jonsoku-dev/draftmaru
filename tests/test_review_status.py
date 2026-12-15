"""Read-only review progress using temporary inputs and synthetic conversations."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import design_directions as directions
from direction_fixture import selected_direction, write
from test_app_approval import reviewed, turn
from test_direct_design import make_direct
from test_explicit_mode_packets import demo


class ReviewStatusTests(unittest.TestCase):
    def test_selection_must_belong_to_the_requested_manifest(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(tmp) as fixture:
            other = fixture.manifest.with_name('other.json')
            other.write_bytes(fixture.manifest.read_bytes())
            status = directions.status(other, fixture.selection_path)
            self.assertEqual(status['selection']['status'], 'not-admitted')
            self.assertIn('selection-mismatch', status['review']['blockers'])

    def test_changed_native_readback_invalidates_direct_approval(self):
        with reviewed() as (manifest, transcript, selection, presentation):
            turn(transcript, presentation, 'assistant')
            turn(transcript, '시안 확정')
            directions.record_direct_admission(manifest, transcript, selection)
            readback = json.loads(manifest.read_text())['native_review']['readback']
            Path(readback['path']).write_text('{}')
            status = directions.status(manifest, selection)
            self.assertEqual(status['selection']['status'], 'not-admitted')
            self.assertIn('stale-input', status['review']['blockers'])
            self.assertEqual(status['review']['next_action'], 'review-again')
            self.assertIsNone(status['review']['native'])

    def test_current_decision_and_later_revision_do_not_leak_history(self):
        with reviewed() as (manifest, transcript, selection, presentation):
            pending = directions.status(manifest)['review']
            self.assertEqual(pending['next_action'], 'present')
            self.assertEqual(pending['native']['screens'], 1)
            turn(transcript, presentation, 'assistant')
            turn(transcript, '시안 확정')
            directions.record_direct_admission(manifest, transcript, selection)
            self.assertIsNone(directions.status(manifest)['selection'])
            report = directions.status(manifest, selection)
            self.assertEqual(report['review']['decision'], 'verified')
            self.assertEqual(report['review']['next_action'], 'admit-implementation')
            self.assertNotIn(str(manifest.parent), json.dumps(report['review']))
            turn(transcript, 'private revision request')
            report = directions.status(manifest, selection)
            self.assertEqual(report['review']['decision'], 'not-admitted')
            self.assertIn('invalid-selection', report['review']['blockers'])
            self.assertNotIn('private revision', json.dumps(report))
            self.assertNotIn(str(transcript), json.dumps(report))

    def test_design_only_does_not_offer_app_generation(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(tmp) as fixture:
            self.assertEqual(directions.status(fixture.manifest)['review']['next_action'], 'select')
            report = directions.status(fixture.manifest, fixture.selection_path)
            self.assertEqual(report['selection']['status'], 'verified')
            self.assertEqual(report['review']['next_action'], 'design-complete')
            direct, _ = make_direct(fixture)
            self.assertEqual(directions.status(direct)['review']['next_action'], 'admit-direct')

    def test_pending_native_review_and_forged_saved_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(demo.instantiate(Path(tmp) / 'demo')['manifest'])
            report = directions.status(manifest)
            self.assertEqual(report['review']['next_action'], 'verify-native-review')
            self.assertIsNone(report['review']['native'])
            data = json.loads(manifest.read_text())
            fake = write(manifest.parent / 'fake.json', {})
            data['native_review'] = {'packet_sha256': directions.review_packet_sha256(data),
                                     'readback': directions.pin(fake), 'report': {'passed': True}}
            write(manifest, data)
            report = directions.status(manifest)
            self.assertIn('invalid-native-review', report['review']['blockers'])
            self.assertIsNone(report['review']['native'])

    def test_nested_layout_assets_are_checked_before_native_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(demo.instantiate(Path(tmp) / 'demo')['manifest'])
            data = json.loads(manifest.read_text())
            layout_path = Path(data['native_layout']['path'])
            layout = json.loads(layout_path.read_text())
            layout['assets']['extra'] = {'path': 'missing.png', 'sha256': '0' * 64}
            data['native_layout'] = directions.pin(write(layout_path, layout))
            write(manifest, data)
            report = directions.status(manifest)
            self.assertIn('missing-input', report['review']['blockers'])
            self.assertTrue(any(i['role'] == 'layout-asset' and i['status'] == 'missing' for i in report['inputs']))

    def test_review_shows_only_checks_returned_by_the_current_verifier(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(tmp, native_review=True) as fixture:
            data = json.loads(fixture.manifest.read_text())
            data['native_review']['report']['screens'] = [{'id': 'stale'}]
            write(fixture.manifest, data)
            report = directions.status(fixture.manifest)
            self.assertEqual(report['review']['native'], {
                'screens': 2, 'links': 0, 'returns': 0, 'annotations': 0, 'boards': 0, 'foundations': 0})
            self.assertEqual(report['review']['next_action'], 'select')
            Path(data['native_review']['readback']['path']).unlink()
            report = directions.status(fixture.manifest)
            self.assertIn('missing-input', report['review']['blockers'])
            self.assertIsNone(report['review']['native'])

    def test_untrusted_missing_and_stale_design_inputs(self):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp) / 'project') as fixture:
            data = json.loads(fixture.manifest.read_text())
            outside = write(Path(tmp) / 'private.json', {})
            data['research'] = directions.pin(outside)
            data['candidates'][0]['previews'][0].pop('file')
            original_open = Path.open

            def guarded_open(path, *args, **kwargs):
                self.assertNotIn(path.resolve(), (outside.resolve(), fixture.user_event, fixture.selection_path))
                return original_open(path, *args, **kwargs)

            with patch.object(Path, 'open', guarded_open):
                self.assertIsNone(directions.status(fixture.manifest)['selection'])
                fixture.product_graph.write_text('{}')
                write(fixture.manifest, data)
                report = directions.status(fixture.manifest, fixture.selection_path)
            self.assertEqual(report['review']['next_action'], 'review-again')
            self.assertIn('stale-input', report['review']['blockers'])
            self.assertIn('invalid-input', report['review']['blockers'])
            self.assertNotIn(str(outside), json.dumps(report))
            self.assertFalse(any(i['status'] == 'current' and i['role'] == 'research' for i in report['inputs']))

    def test_external_workspace_evidence_requires_explicit_exact_input(self):
        with reviewed() as (manifest, transcript, selection, presentation), tempfile.TemporaryDirectory() as tmp:
            external = write(Path(tmp) / 'native.json', {'observed_at': '2026-12-11T03:00:00Z'})
            data = json.loads(manifest.read_text())
            data['native_review']['readback'] = directions.pin(external)
            write(manifest, data)
            other = write(Path(tmp) / 'copy.json', json.loads(external.read_text()))
            with patch.object(Path, 'open', autospec=True, side_effect=Path.open) as opened:
                for supplied in (None, other):
                    report = directions.status(manifest, readback_path=supplied)
                    self.assertEqual(report['review']['next_action'], 'review-again')
                    self.assertIsNone(report['review']['native'])
                    self.assertNotIn(str(external), json.dumps(report))
                self.assertNotIn(external, [call.args[0] for call in opened.call_args_list])
            report = directions.status(manifest, readback_path=external)
            self.assertEqual(report['review']['next_action'], 'present')
            write(external, {})
            self.assertIn('stale-input', directions.status(manifest, readback_path=external)['review']['blockers'])
