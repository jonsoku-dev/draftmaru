"""The host states what the user decided. The words of the user only suggest it, and never decide in silence."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for directory in (ROOT / 'tools', ROOT / 'tests'):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))
import design_directions
from direction_fixture import selected_direction
from test_direct_design import critique, make_direct


class RecordedRequestTests(unittest.TestCase):
    REQUEST = 'Create one login screen in Figma for the note reader without comparison.'

    def precheck(self, *later, request=REQUEST, **options):
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as fixture:
            brief = Path(tmp) / 'brief.md'
            brief.write_text(request)
            rows = [{'type': 'session_meta', 'payload': {'id': 'thread'}}]
            rows += [{'type': 'event_msg', 'payload': {'type': 'user_message', 'message': text}} for text in (request, *later)]
            fixture.user_event.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            with patch.dict(os.environ, {'CODEX_THREAD_ID': 'thread'}):
                return design_directions.precheck_direct_authority(brief, fixture.user_event, request_text=request, **options)

    def test_a_recorded_stop_ends_the_request_until_it_is_sent_again(self):
        for stop in ('Stop.', '작업 취소해줘', '中止してください', 'Do not use Figma'):
            with self.subTest(stop):
                blocked = self.precheck(stop, 'go on')
                self.assertFalse(blocked['passed'])
                self.assertIn(stop, blocked['blocked_reason'])
                self.assertTrue(self.precheck(stop, self.REQUEST)['passed'])

    def test_a_doubtful_message_asks_once_and_the_next_message_clears_it(self):
        for doubt in ('Design a dialog with cancel and save', '주문 취소 화면도 만들어줘', 'キャンセル画面も作って',
                      'The icons are SVG files. Do not draw them in Figma; import them.', 'The old page is local HTML only. Not in Figma. Can you import it too?'):
            with self.subTest(doubt):
                blocked = self.precheck(doubt)
                self.assertFalse(blocked['passed'])
                self.assertIn(doubt, blocked['blocked_reason'])
                self.assertIn('Ask the user once', blocked['blocked_reason'])
                self.assertFalse(self.precheck(doubt, '<environment_context>\n</environment_context>')['passed'])
                self.assertTrue(self.precheck(doubt, '계속해 줘')['passed'])
                self.assertFalse(self.precheck(doubt, 'Stop.', 'go on')['passed'])

    def test_a_request_with_a_product_stop_word_or_an_unclear_destination(self):
        self.assertTrue(self.precheck(request='Design one dialog with cancel and save in Figma without comparison.')['passed'])
        request = 'Create one login screen for the note reader without comparison. The icons are SVG files. Do not draw them in Figma; import them.'
        self.assertIn('--review-destination', self.precheck(request=request)['blocked_reason'])
        self.assertTrue(self.precheck(request=request, review_destination='figma')['passed'])


class DraftDestinationTests(unittest.TestCase):
    def test_the_draft_keeps_the_words_and_the_selection_uses_them(self):
        request = 'Create one direction for Fixture title and Open the note as a web prototype without comparison.'
        with tempfile.TemporaryDirectory() as tmp, selected_direction(Path(tmp)) as fixture:
            manifest, _ = make_direct(fixture)
            old = json.loads(manifest.read_text())
            brief = Path(tmp) / 'words.md'
            candidate = old['candidates'][0]
            item = {key: candidate[key] for key in ('id', 'title', 'composition', 'typography', 'interaction')}
            item.update(source=candidate['source']['path'], review=candidate['review']['path'], graph=candidate['product_graph']['path'],
                        previews=[dict(viewport=row['viewport'], width=row['width'], height=row['height'], path=row['file']['path']) for row in candidate['previews']])
            spec = {'content': old['content'], 'candidates': [item],
                    'direct_instruction': {'request_text': request, 'anchors': [{'artifact': 'brief', 'excerpt': request}]}}

            def draft(name, **options):
                return design_directions.create_draft(old['project_root'], brief, old['research']['path'], spec, Path(tmp) / name, mode='direct', **options)
            brief.write_text('Do not draw the icons in Figma, import them.\n' + request)
            self.assertEqual(draft('unstated')['unclear'][0]['option'], '--review-destination')
            brief.write_text(request)
            self.assertNotIn('unclear', draft('sure'))
            with self.assertRaisesRegex(ValueError, '--destination-words'):
                draft('refused', review_destination='local')
            manifest = Path(draft('words', review_destination='local', destination_words='as a web prototype')['manifest'])
            data = json.loads(manifest.read_text())
            self.assertEqual((data['review_destination'], data['destination_words']), ('local', 'as a web prototype'))
            review = Path(tmp) / 'critique.json'
            review.write_text(json.dumps(critique(data)))
            design_directions.review_draft(manifest, review)
            with fixture.user_event.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': request}}) + '\n')
            out = manifest.parent / 'selection.json'
            design_directions.record_direct_admission(manifest, fixture.user_event, out)
            self.assertEqual(design_directions.require_selected(out)['destination_words'], 'as a web prototype')
            data = json.loads(manifest.read_text())
            manifest.write_text(json.dumps({**data, 'destination_words': 'web'}))
            with self.assertRaises(design_directions.SelectionRequired):
                design_directions.require_selected(out)


if __name__ == '__main__':
    unittest.main()
