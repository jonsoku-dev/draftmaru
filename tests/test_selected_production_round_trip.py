"""One chosen direction from its native review to the verified production page, with the compiled plugin in between."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import design_directions as directions
import figma_draft as draft
from review_demo import demo

STATE = 'state-bulletin-overview'
FRAME = 'bulletin.desktop.' + STATE
DIRECTIVE = 'Keep the chosen design and correct the contrast of the summary text.'


def build(folder):
    """Run the prepared plugin in the fake Figma host and return the readback it saves."""
    run = subprocess.run([shutil.which('node'), str(ROOT / 'tests/helpers/run_direction_review.cjs'), str(folder)], capture_output=True, text=True, timeout=30)
    if run.returncode:
        raise AssertionError(run.stderr)
    return folder / 'readback.json'


class SelectedProductionRoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = cls.root = Path(temp.name).resolve()
        cls.manifest = Path(demo.instantiate(root / 'demo')['manifest'])
        draft.prepare(cls.manifest, root / 'review', plugin_id='123', file_key='synthetic-file')
        reviewed = directions.verify_native_review(cls.manifest, build(root / 'review'))
        data = json.loads(cls.manifest.read_text())
        managed = root / 'managed'
        managed.mkdir()
        user_event = managed / 'session.jsonl'
        user_event.write_text(''.join(json.dumps({'type': 'response_item', 'payload': {'type': 'message', 'role': role, 'content': [{'type': kind, 'text': text}]}}) + '\n' for role, kind, text in (
            ('assistant', 'output_text', f"Review {data['review_id']} {reviewed['draft_sha256']}. Compare bulletin and agenda."),
            ('user', 'input_text', 'bulletin'), ('user', 'input_text', DIRECTIVE))))
        cls.enterClassContext(patch.object(directions, 'user_record_root', return_value=managed))
        cls.selection = cls.manifest.parent / 'selection.json'
        selected = directions.record_selection(cls.manifest, user_event, cls.selection)

        reviewed_layout = Path(data['native_layout']['path'])
        original = json.loads(reviewed_layout.read_text())
        before = next(row for row in original['candidates'] if row['id'] == 'bulletin')
        after = copy.deepcopy(before)
        layers = after['state_layouts']['desktop'][STATE]['layers']
        at = next(index for index, row in enumerate(layers) if row['id'] == 'summary')
        layers.insert(at, {'id': 'summary-backing', 'kind': 'rect', 'x': 40, 'y': 296, 'w': 460, 'h': 72, 'fill': 'paper', 'role': 'surface'})
        after['layouts'] = {viewport: copy.deepcopy(after['state_layouts'][viewport][STATE]) for viewport in after['layouts']}
        cls.graph = Path(selected['product_graph']['path']).with_name('production-graph.json')
        cls.graph.write_bytes(Path(selected['product_graph']['path']).read_bytes())
        after['graph'] = directions.pin(cls.graph)
        cls.layout = reviewed_layout.with_name('production-layout.json')
        cls.layout.write_text(json.dumps({**original, 'schema': 'figma-flow-authored-native-production-v1', 'scope': 'selected-production', 'candidates': [after],
            'sourceSelection': {'path': selected['selection_path'], 'sha256': selected['selection_sha256'], 'candidate_id': 'bulletin',
                                'candidate_sha256': selected['candidate_sha256'], 'review_layout_sha256': draft.sha(reviewed_layout.read_bytes())}}))
        message = list(directions._messages(user_event))[-1]
        cls.change = reviewed_layout.with_name('change.json')
        cls.change.write_text(json.dumps({'schema': 'figma-flow-selected-production-change-v1', 'candidate_id': 'bulletin', 'categories': ['contrast'],
            'selection': directions.pin(cls.selection), 'reviewed_layout': directions.pin(reviewed_layout), 'production_layout': directions.pin(cls.layout),
            'production_graph': directions.pin(cls.graph),
            'user': {'path': str(user_event), 'prefix_length': message['prefix_length'], 'prefix_sha256': message['prefix_sha256'], 'directive': DIRECTIVE},
            'changes': [{'path': ['state_layouts', 'desktop', STATE, 'layers', 'summary-backing'], 'before': None, 'after': layers[at],
                         'category': 'contrast', 'text_ids': ['summary']}]}))
        cls.out = root / 'production'
        cls.prepared = draft.prepare(None, cls.out, plugin_id='123', file_key='synthetic-file', layout_path=cls.layout,
                                     selection_path=cls.selection, product_graph=cls.graph, change_request=cls.change)
        cls.packet = cls.out / 'packet.json'
        cls.readback = build(cls.out)

    def verify(self, change=lambda raw: None):
        raw = json.loads(self.readback.read_text())
        change(raw)
        path = self.root / 'changed.json'
        path.write_text(json.dumps(raw))
        return draft.verify_native_production(self.packet, path)

    def test_only_the_chosen_direction_reaches_the_production_page(self):
        packet = json.loads(self.packet.read_text())
        self.assertEqual((packet['scope'], packet['production_admitted'], packet['excluded_candidates']), ('selected-production', True, ['agenda']))
        self.assertEqual({row['id'] for row in packet['candidates']}, {'bulletin'})
        self.assertEqual(set(packet['assets']), {'bulletin-reference-desktop', 'bulletin-reference-mobile'})
        self.assertEqual(Path(self.prepared['zip']).name, 'Figma-Selected-Production.zip')
        report = draft.verify_native_production(self.packet, self.readback)
        self.assertEqual((report['passed'], report['errors'], report['production_admitted']), (True, [], True))
        self.assertEqual(report['sourceSelection']['candidate_id'], 'bulletin')
        self.assertEqual(report['source_packet'], directions.pin(self.packet))
        raw = json.loads(self.readback.read_text())
        self.assertTrue(any(row.get('semanticKey') == FRAME + '.summary-backing' for row in raw['nodes']))

    def test_the_panel_shows_the_choice_and_offers_no_demo_or_receiver(self):
        packet = json.loads(self.packet.read_text())
        html = draft.ui_html(review=packet)
        self.assertIn(packet['candidates'][0]['title'], html)
        self.assertIn('const PAIR = null;', html)
        with self.assertRaisesRegex(ValueError, 'not an exploratory receiver'):
            draft.ui_html(review=packet, night_demo=True)

    def test_a_production_readback_must_carry_its_own_authority(self):
        def foreign(raw):
            raw['nodes'].append({**raw['nodes'][-1], 'id': 'foreign', 'semanticKey': 'agenda.desktop.' + STATE})
        for message, change in (
                ('source/scope attestation missing', lambda raw: raw.update(change_request=None)),
                ('source/scope attestation missing', lambda raw: raw.update(schema='figma-flow-native-direction-readback-v1')),
                ('only selected candidate notes and palette', lambda raw: raw['noteFrames'].update(agenda={})),
                ('Unselected candidate found', foreign),
                ('Exact current checked draft inputs', lambda raw: raw.update(production_admitted=False))):
            with self.subTest(message):
                report = self.verify(change)
                self.assertFalse(report['passed'])
                self.assertIn(message, '\n'.join(report['errors']))

    def test_the_command_rechecks_the_packet_against_the_current_sources(self):
        self.assertTrue(self.verify()['passed'])
        edited = self.root / 'edited-packet.json'
        edited.write_text(json.dumps({**json.loads(self.packet.read_text()), 'boundary': 'Edited after preparation'}))
        report = draft.verify_native_production(edited, self.readback)
        self.assertEqual((report['passed'], report['errors']), (False, ['Prepared production packet differs from current admitted source pins']))
        with patch.object(sys, 'argv', ['figma_draft.py', 'verify-production', '--packet', str(self.packet), '--readback', str(self.readback)]), patch('builtins.print') as shown:
            with self.assertRaises(SystemExit) as stop:
                draft.main()
        self.assertEqual((stop.exception.code, json.loads(shown.call_args.args[0])['passed']), (0, True))

    def test_production_needs_the_reviewed_manifest_and_every_authority_file(self):
        with self.assertRaisesRegex(ValueError, 'requires pinned --change-request'):
            draft.make_packet(None, self.layout, 'synthetic-file', selection_path=self.selection)
        with self.assertRaisesRegex(ValueError, 'selection and review manifest differ'):
            draft.make_packet(self.packet, self.layout, 'synthetic-file', selection_path=self.selection)


if __name__ == '__main__':
    unittest.main()
