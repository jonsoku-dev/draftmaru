"""Modeled transcript/validator fixtures only; no real user consent or native execution."""
import json
import re
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import design_directions as directions

CHOICE = '현장 브리핑으로 본제작까지 진행해줘. Computer Use 없이 Figma·웹 양방향 동기화까지 테스트하고, 남은 대비 경고도 해결해줘.'


class DirectionSelectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'modeled-session.jsonl'
        self.draft = {'draft': {'path': str(self.root / 'directions.json'), 'sha256': 'd' * 64}, 'data': {
            'review_id': 'modeled-current-review', 'review_destination': 'figma',
            'native_review': {'readback': {'path': 'modeled-readback.json', 'sha256': 'e' * 64}},
            'candidates': [{'id': 'briefing', 'title': '현장 브리핑', 'sha256': 'a' * 64},
                           {'id': 'notebook', 'title': '등반 수첩', 'sha256': 'b' * 64}]}}
        self.report = {'passed': True, 'file_key': 'modeled-file', 'page_id': '12:1', 'screens': [
            {'id': '12:2', 'key': 'briefing.desktop.state-overview'},
            {'id': '12:3', 'key': 'notebook.desktop.state-overview'}]}
        self.readback = self.root / 'modeled-readback.json'
        self.readback.write_text(json.dumps({'observed_at': '2026-11-10T10:00:00Z'}))
        self.draft['data']['native_review']['readback'] = directions.pin(self.readback)
        self.links = ('[현장 브리핑 Figma](https://www.figma.com/design/modeled-file?node-id=12-2)\n'
                      '[등반 수첩 Figma](https://www.figma.com/design/modeled-file?node-id=12-3)')
        self.root_patch = patch.object(directions, 'user_record_root', return_value=self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        native_patch = patch.object(directions, '_native_review', return_value=self.report)
        self.native = native_patch.start()
        self.addCleanup(native_patch.stop)

    def record(self, role, text, *, phase=None):
        payload = {'type': 'message', 'role': role, 'content': [{'type': 'output_text' if role == 'assistant' else 'input_text', 'text': text}]}
        if phase:
            payload['phase'] = phase
        return {'type': 'response_item', 'timestamp': '2026-11-10T10:01:00Z' if role == 'assistant' else '2026-11-10T10:02:00Z', 'payload': payload}

    def write(self, answer=CHOICE, *, presentation=None, phase='final_answer'):
        self.source.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in [
            self.record('assistant', self.links if presentation is None else presentation, phase=phase), self.record('user', answer)]))

    def recognize(self, expected=None):
        return directions._human(self.draft, self.source, expected=expected)

    def append(self, role, text):
        with self.source.open('a') as stream:
            stream.write(json.dumps(self.record(role, text), ensure_ascii=False) + '\n')

    def test_exact_title_affirmative_after_current_native_links_accepts_independent_work(self):
        self.write()
        human, candidate = self.recognize()
        self.assertEqual(candidate['id'], 'briefing')
        self.assertEqual(human['candidate_id'], 'briefing')
        self.native.assert_called_once_with(self.draft['draft']['path'], self.draft['data'])
        self.append('assistant', 'Read-only continuation')
        self.assertEqual(self.recognize(expected=human)[0], human)

    def test_legacy_id_hash_presentation_and_title_forms_remain_pinned(self):
        presentation = self.draft['data']['review_id'] + ' ' + self.draft['draft']['sha256']
        for answer, identity in [('briefing', 'briefing'), ('notebook ' + 'b' * 64, 'notebook'),
                                 ('현장 브리핑을 선택할게요.', 'briefing'), ('“등반 수첩”으로 진행해줘.', 'notebook')]:
            with self.subTest(answer=answer):
                self.write(answer, presentation=presentation, phase=None)
                human, candidate = self.recognize()
                self.assertEqual(candidate['id'], identity)
                self.assertEqual(self.recognize(expected=human)[0], human)
        self.native.assert_not_called()

    def test_explicit_compare_requires_final_complete_packet_and_actual_question(self):
        self.draft['data']['mode'] = 'compare'
        self.draft['data']['review_destination'] = 'local'
        self.draft['data']['review_surface'] = {'path': '/review.html', 'sha256': '1' * 64}
        self.draft['data']['comparison_image'] = {'path': '/comparison.png', 'sha256': '2' * 64}
        good = (f"Review {self.draft['data']['review_id']}\nManifest SHA256 {self.draft['draft']['sha256']}\n"
                "Review surface /review.html\nComparison image /comparison.png\n"
                "briefing: 현장 브리핑 · " + 'a' * 64 + "\nnotebook: 등반 수첩 · " + 'b' * 64 +
                "\n어떤 시안으로 진행할까요？")
        for presentation, phase in [(self.draft['data']['review_id'] + ' ' + self.draft['draft']['sha256'], 'final_answer'),
                                    (good, 'commentary'),
                                    (good.replace('/comparison.png', '/wrong.png'), 'final_answer'),
                                    (good.replace('notebook: 등반 수첩 · ' + 'b' * 64, 'notebook only'), 'final_answer')]:
            with self.subTest(phase=phase, presentation=presentation[:30]):
                self.write(presentation=presentation, phase=phase)
                with self.assertRaises(ValueError):
                    self.recognize()
        self.write(presentation=good)
        self.assertEqual(self.recognize()[1]['id'], 'briefing')
        formatted = re.sub(r'(Review|Manifest SHA256|Review surface|Comparison image|briefing|notebook)', r'`\1`', good)
        formatted = formatted.replace('어떤 시안으로 진행할까요？', 'どの案で進めますか？')
        self.write(presentation=formatted)
        self.assertEqual(self.recognize()[1]['id'], 'briefing')
        self.write(presentation='```text\n' + good + '\n```\nどの案で進めますか？')
        with self.assertRaises(ValueError):
            self.recognize()

    def test_explicit_compare_accepts_verified_native_links_with_complete_final_prompt(self):
        self.draft['data']['mode'] = 'compare'
        self.draft['data']['review_surface'] = {'path': '/review.html', 'sha256': '1' * 64}
        self.draft['data']['comparison_image'] = {'path': '/comparison.png', 'sha256': '2' * 64}
        prompt = (f"Review {self.draft['data']['review_id']} {self.draft['draft']['sha256']} /review.html /comparison.png "
                  "briefing " + 'a' * 64 + " notebook " + 'b' * 64 + " which exact candidate to carry forward\n" + self.links)
        self.write(presentation=prompt.rsplit('\n', 1)[0])
        with self.assertRaises(ValueError):
            self.recognize()
        self.write(presentation=prompt)
        self.assertEqual(self.recognize()[1]['id'], 'briefing')

    def test_explicit_compare_question_reply_requires_prior_actual_tool_question(self):
        self.draft['data']['mode'] = 'compare'
        self.draft['data']['review_surface'] = {'path': '/review.html', 'sha256': '1' * 64}
        self.draft['data']['comparison_image'] = {'path': '/comparison.png', 'sha256': '2' * 64}
        self.draft['data']['review_destination'] = 'local'
        question = (f"Review {self.draft['data']['review_id']}\nManifest SHA256 {self.draft['draft']['sha256']}\n"
                    "Review surface /review.html\nComparison image /comparison.png\nbriefing " + 'a' * 64 +
                    "\nnotebook " + 'b' * 64 + "\nwhich exact candidate to carry forward")
        reply = '<send_user_message_question_reply>' + json.dumps([{'question': question, 'questionItemId': 'q1', 'answer': CHOICE}]) + '</send_user_message_question_reply>'
        self.source.write_text(json.dumps(self.record('user', reply), ensure_ascii=False) + '\n')
        with self.assertRaises(ValueError):
            self.recognize()
        call = {'type': 'response_item', 'payload': {'type': 'function_call', 'name': 'request_user_input_async', 'arguments': json.dumps({'questions': [{'question': question, 'title': 'Choose a direction'}]})}}
        malformed = {'type': 'response_item', 'payload': {'type': 'function_call', 'name': 'request_user_input_async', 'arguments': json.dumps({'questions': None})}}
        self.source.write_text(json.dumps(malformed) + '\n' + json.dumps(call) + '\n' + json.dumps(self.record('user', reply), ensure_ascii=False) + '\n')
        self.assertEqual(self.recognize()[1]['id'], 'briefing')

    def test_a_malformed_reply_or_foreign_link_is_no_choice(self):
        def reply(value):
            return '<send_user_message_question_reply>' + value + '</send_user_message_question_reply>'
        for answer in (reply('not json'), reply('[]'), reply(json.dumps([{'question': 'Other question', 'questionItemId': 'x', 'answer': 'briefing'}])), 'neither'):
            self.write(answer)
            with self.subTest(answer), self.assertRaises(ValueError):
                self.recognize()
        for old, new in (('modeled-file', 'other-file'), ('?node-id=12-2', ''), ('www.figma.com', 'example.com')):
            self.write(presentation=self.links.replace(old, new))
            with self.subTest(new), self.assertRaises(ValueError):
                self.recognize()
        self.write()
        for report in ({**self.report, 'passed': False}, {**self.report, 'file_key': None}):
            self.native.return_value = report
            with self.assertRaises(ValueError):
                self.recognize()

    def test_a_single_question_of_the_host_counts_as_the_asked_question(self):
        surface = {'path': 'review.html'}
        self.draft['data'].update(mode='compare', review_destination='local', review_surface=surface, comparison_image={'path': 'compare.png'})
        data = self.draft['data']
        question = ' '.join([data['review_id'], self.draft['draft']['sha256'], *(value for row in data['candidates'] for value in (row['id'], row['sha256'])), surface['path'], 'compare.png'])
        call = {'type': 'response_item', 'payload': {'type': 'function_call', 'name': 'request_user_input', 'call_id': 'one', 'arguments': json.dumps({'question': question})}}
        answer = self.record('user', '<send_user_message_question_reply>' + json.dumps([{'question': question, 'questionItemId': 'x', 'answer': 'briefing'}]) + '</send_user_message_question_reply>')
        for rows, chosen in (([call, answer], True), ([answer], False)):
            self.source.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows))
            if chosen:
                self.assertEqual(self.recognize()[1]['id'], 'briefing')
            else:
                with self.assertRaises(ValueError):
                    self.recognize()

    def card(self, question, *answers, options=('briefing', 'notebook'), description='You can reselect later'):
        questions = [{'id': 'one', 'question': question, 'options': [{'label': label, 'description': description} for label in options]}]
        rows = [{'type': 'function_call', 'name': 'request_user_input', 'call_id': 'card', 'arguments': json.dumps({'questions': questions}, ensure_ascii=False)},
                {'type': 'function_call_output', 'call_id': 'card', 'output': json.dumps({'answers': {'one': {'answers': answers}}})}]
        with self.source.open('a') as stream:
            for payload in rows:
                stream.write(json.dumps({'type': 'response_item', 'timestamp': '2026-11-10T10:03:00Z', 'payload': payload}, ensure_ascii=False) + '\n')

    def test_an_answered_question_card_chooses_like_a_message(self):
        data = self.draft['data']
        data.update(mode='compare', review_surface={'path': '/review.html'}, comparison_image={'path': '/compare.png'})
        prompt = ' '.join([data['review_id'], self.draft['draft']['sha256'], '/review.html /compare.png',
                           *(value for row in data['candidates'] for value in (row['id'], row['sha256'])), self.links])
        for question in ('Which direction?', 'Which candidate should we carry forward?', '어떤 시안으로 진행할까요?', f"Review {data['review_id']}: which one?", prompt):
            with self.subTest(question[:40]):
                self.write('Show me the links again', presentation=prompt)
                self.card(question, 'notebook')
                human, candidate = self.recognize()
                self.assertEqual(candidate['id'], 'notebook')
                self.card('Dark mode?', 'None', options=('Yes', 'None'))
                self.assertEqual(self.recognize(expected=human)[0], human)
                self.append('user', '선택 취소')
                with self.assertRaises(ValueError):
                    self.recognize()
        review = f"Review {data['review_id']}: "
        for question, answers in (('Which one should I drop?', ['notebook']), (review + 'which one should I drop?', ['notebook']),
                                  (review + 'which one had the unreadable header?', ['notebook']), ('Which header do you like?', ['notebook']), ('Which direction?', ['notebook', 'user_note: not yet']),
                                  ('Which direction?', ['notebook, briefing']), (prompt.replace(data['review_id'], 'another-review'), ['notebook'])):
            with self.subTest(question[:40], answers=answers):
                self.write('Show me the links again', presentation=prompt)
                self.card(question, *answers)
                with self.assertRaisesRegex(ValueError, 'one candidate id'):
                    self.recognize()
        self.write('briefing', presentation=prompt)
        human, _ = self.recognize()
        self.card(review + 'which one should I archive?', 'notebook')
        self.assertEqual(self.recognize(expected=human)[0], human)
        data['mode'] = None
        for question, chosen in ((data['review_id'] + ' ' + self.draft['draft']['sha256'], True), (review + 'which one should I drop?', False)):
            self.write('Show me the links again', presentation=data['review_id'] + ' ' + self.draft['draft']['sha256'])
            self.card(question, 'notebook')
            with self.subTest(question[:40], mode=None):
                if chosen:
                    self.assertEqual(self.recognize()[1]['id'], 'notebook')
                else:
                    with self.assertRaises(ValueError):
                        self.recognize()
        data['mode'] = 'compare'
        for destination, question, chosen in (('local', prompt, True), ('figma', prompt, True), ('figma', prompt.replace(self.links, ''), False),
                                              ('figma', prompt.replace('12-3', '12-9'), False)):
            data['review_destination'] = destination
            self.source.write_text('')
            self.card(question, 'briefing')
            if chosen:
                self.assertEqual(self.recognize()[1]['id'], 'briefing')
            else:
                with self.assertRaises(ValueError):
                    self.recognize()

    def test_a_stop_ends_the_choice_until_the_user_chooses_again(self):
        def reply(answer):
            return '<send_user_message_question_reply>' + json.dumps([{'question': 'Go on?', 'questionItemId': 'x', 'answer': answer}]) + '</send_user_message_question_reply>'
        for stop in ('Stop.', '작업 취소해줘', '中止してください', 'Do not use Figma', reply('Stop.'), '만들지 마세요', '제작 금지', 'Never mind, do not build this.', '作らないでください'):
            with self.subTest(stop):
                self.write()
                first, _ = self.recognize()
                self.append('user', stop)
                for expected in (None, first):
                    with self.assertRaisesRegex(ValueError, 'one candidate id'):
                        self.recognize(expected=expected)
                self.append('user', 'briefing')
                again, _ = self.recognize()
                self.assertEqual(self.recognize(expected=again)[0], again)
                with self.assertRaisesRegex(ValueError, 'revoked'):
                    self.recognize(expected=first)
        self.write()
        human, _ = self.recognize()
        self.append('user', reply('Add a cancel button to the booking screen'))
        self.assertEqual(self.recognize(expected=human)[0], human)

    def test_a_doubtful_message_after_the_choice_asks_once_by_name(self):
        for doubt in ('Figma는 빼고 해줘', 'Not in Figma, please', 'Figma에 만들지 마', 'I changed my mind, stop', '웹만 해줘', '검토만 해줘'):
            with self.subTest(doubt):
                self.write()
                human, _ = self.recognize()
                self.append('user', doubt)
                with self.assertRaisesRegex(ValueError, re.escape(doubt) + '.*Ask the user once'):
                    self.recognize(expected=human)
                self.append('user', '계속해 줘')
                self.assertEqual(self.recognize(expected=human)[0], human)
                self.append('user', doubt)
                self.append('user', 'notebook')
                self.assertEqual(self.recognize()[1]['id'], 'notebook')

    def test_a_note_on_a_part_of_figma_or_an_extra_file_keeps_the_choice(self):
        for note in ('Do not use Figma AI for the pictures.', 'Make the header without Figma variables.', 'Skip Figma comments, keep going', 'No Figma plugins please',
                     'Also save a local HTML copy of the review', '로컬 HTML도 같이 저장해줘.', 'Figma 없이도 볼 수 있게 PNG도 저장해 줘', 'Save a PNG so my boss can view it without Figma',
                     '웹만 먼저 만들어 줘', 'Do not make the header bigger', '헤더를 크게 만들지 마', "Don't stop", "I'll wait", '<turn_note>Stop the work.</turn_note>'):
            with self.subTest(note):
                self.write()
                human, _ = self.recognize()
                self.append('user', note)
                self.assertEqual(self.recognize(expected=human)[0], human)
                self.write('현장 브리핑으로 진행해줘. ' + note)
                self.assertEqual(self.recognize()[1]['id'], 'briefing')
        for ban in ('Do not use Figma or its AI', 'Local HTML only', '로컬 HTML로만 해줘'):
            self.write('현장 브리핑으로 진행해줘. ' + ban)
            with self.subTest(ban), self.assertRaises(ValueError):
                self.recognize()

    def test_a_question_card_that_presents_an_app_comparison_takes_the_choice(self):
        data = self.draft['data']
        brief = self.root / 'brief.md'
        brief.write_text('Compare two designs for the app. Design the UI and build the app.')
        data.update(mode='compare', brief=directions.pin(brief), review_surface={'path': '/review.html'}, comparison_image={'path': '/compare.png'})
        prompt = ' '.join([data['review_id'], self.draft['draft']['sha256'], '/review.html /compare.png',
                           *(value for row in data['candidates'] for value in (row['id'], row['sha256'])), self.links])
        for question, answer, chosen in ((prompt, 'notebook', True), (prompt, 'Neither', False), ('Which direction?', 'notebook', False),
                                         (prompt.replace('12-3', '12-9'), 'notebook', False)):
            with self.subTest(question[:40], answer=answer):
                self.source.write_text('')
                self.card(question, answer, options=('briefing', 'notebook', 'Neither'))
                if not chosen:
                    with self.assertRaises(ValueError):
                        self.recognize()
                    continue
                human, candidate = self.recognize()
                self.assertEqual(candidate['id'], 'notebook')
                self.card('Dark mode?', 'Yes', options=('Yes', 'No'))
                self.assertEqual(self.recognize(expected=human)[0], human)
                for description in ('Do not build dark mode now', 'Without Figma variables'):
                    self.card('Dark mode?', 'No', options=('Yes', 'No'), description=description)
                    self.assertEqual(self.recognize(expected=human)[0], human)
                kept = self.source.read_text()
                for stop, description in (('Stop', 'Later'), ('Do not use Figma', 'Later'), ('Not now', 'Stop the work')):
                    self.card('Go on?', stop, options=('Go on', stop), description=description)
                    with self.subTest(stop), self.assertRaises(ValueError):
                        self.recognize(expected=human)
                    self.source.write_text(kept)
                self.append('user', '개발은 보류해줘')
                with self.assertRaises(ValueError):
                    self.recognize(expected=human)

    def test_later_hold_reversal_and_aggregate_request_reject_selection(self):
        for suffix in ['잠깐, 아직 시작하지 마.', '아니, 방금 요청은 취소할게.', '둘 다 같이 제작해줘.']:
            self.write('현장 브리핑으로 본제작까지 진행해줘. ' + suffix)
            with self.assertRaises(ValueError):
                self.recognize()

    def test_negative_ambiguous_multi_candidate_and_delegation_are_not_choices(self):
        for answer in ['현장 브리핑', '현장 브리핑으로', '현장브리핑으로 진행해줘.',
                       '현장 브리핑으로 진행하지 마.', '현장 브리핑으로 진행할까?',
                       '현장 브리핑으로 진행해줘도 될까?', '현장 브리핑이 좋을 것 같아.',
                       '현장 브리핑 말고 선택해줘.', '둘 중 알아서 선택해서 진행해줘.',
                       '현장 브리핑과 등반 수첩을 모두 선택해줘.',
                       '현장 브리핑으로 진행해줘. 등반 수첩도 같이 만들어줘.',
                       '현장 브리핑으로 진행해줘. notebook도 포함해.',
                       '현장 브리핑으로 진행해줘. 선택은 아직 하지 마.',
                       '사용자가 현장 브리핑으로 진행해줘 라고 말했다.']:
            with self.subTest(answer=answer):
                self.write(answer)
                with self.assertRaises(ValueError):
                    self.recognize()

    def test_native_anchor_requires_each_correct_labeled_current_candidate_node(self):
        for presentation in [self.links.splitlines()[0], self.links.replace('modeled-file', 'another-file'),
                             self.links.replace('12-2', '12-999'), self.links.replace('12-2', '12-1'),
                             self.links.replace('현장 브리핑 Figma', '등반 수첩 Figma'),
                             self.links.replace('www.figma.com', 'www.figma.com.evil.invalid'),
                             '```markdown\n' + self.links + '\n```', '`' + self.links.splitlines()[0] + '`',
                             'https://www.figma.com/design/modeled-file?node-id=12-2']:
            with self.subTest(presentation=presentation):
                self.write(presentation=presentation)
                with self.assertRaises(ValueError):
                    self.recognize()
        self.write(presentation=self.links.replace('12-2', '12%3A2').replace('12-3', '12%3A3'))
        self.assertEqual(self.recognize()[1]['id'], 'briefing')

    def test_nonvisible_tool_arguments_agent_events_and_late_presentation_do_not_admit(self):
        for record in [self.record('assistant', self.links, phase='commentary'),
                       {'type': 'event_msg', 'payload': {'type': 'agent_message', 'message': self.links}},
                       {'type': 'response_item', 'payload': {'type': 'function_call', 'name': 'request_user_input', 'arguments': self.links}}]:
            self.source.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in [record, self.record('user', CHOICE)]))
            with self.assertRaises(ValueError):
                self.recognize()
        self.source.write_text(json.dumps(self.record('user', CHOICE), ensure_ascii=False) + '\n')
        self.append('assistant', self.links)
        with self.assertRaises(ValueError):
            self.recognize()

    def test_native_validation_failure_and_new_foreign_presentation_fail_closed(self):
        self.write()
        self.native.side_effect = ValueError('stale native readback')
        with self.assertRaisesRegex(ValueError, 'stale native'):
            self.recognize()
        self.native.side_effect = None
        records = [self.record('assistant', self.links, phase='final_answer'),
                   self.record('assistant', self.links.replace('modeled-file', 'foreign-file'), phase='final_answer'),
                   self.record('user', CHOICE)]
        self.source.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in records))
        with self.assertRaises(ValueError):
            self.recognize()

    def test_native_anchor_rejects_missing_malformed_or_future_getter_time(self):
        self.write()
        for observed_at in (None, 'invalid', '2026-11-10T10:00:00', '2026-11-10T10:03:00Z'):
            with self.subTest(observed_at=observed_at):
                self.readback.write_text(json.dumps({'observed_at': observed_at}))
                self.draft['data']['native_review']['readback'] = directions.pin(self.readback)
                with self.assertRaises(ValueError):
                    self.recognize()
        self.readback.write_text(json.dumps({'observed_at': '2026-11-10T10:00:00Z'}))
        self.draft['data']['native_review']['readback'] = directions.pin(self.readback)
        records = [json.loads(line) for line in self.source.read_text().splitlines()]
        for timestamp in (None, 'invalid', '2026-11-10T10:01:00'):
            with self.subTest(presentation_timestamp=timestamp):
                records[0]['timestamp'] = timestamp
                self.source.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in records))
                with self.assertRaises(ValueError):
                    self.recognize()

    def test_revocation_supersession_and_prefix_mutation_keep_old_guards(self):
        self.write()
        human = self.recognize()[0]
        self.append('user', '선택 취소')
        with self.assertRaises(ValueError):
            self.recognize(expected=human)
        self.write()
        human = self.recognize()[0]
        self.append('user', '등반 수첩으로 선택해줘.')
        with self.assertRaisesRegex(ValueError, 'superseded'):
            self.recognize(expected=human)
        self.write()
        human = self.recognize()[0]
        self.source.write_text(self.source.read_text().replace('Computer Use', 'Computer use'))
        with self.assertRaisesRegex(ValueError, 'prefix changed'):
            self.recognize(expected=human)

    def test_duplicate_titles_and_self_written_external_records_are_not_admitted(self):
        self.write()
        self.draft['data']['candidates'][1]['title'] = '현장 브리핑'
        with self.assertRaises(ValueError):
            self.recognize()
        with tempfile.TemporaryDirectory() as foreign:
            external = Path(foreign) / 'approval.jsonl'
            external.write_text(self.source.read_text())
            with self.assertRaisesRegex(ValueError, 'managed user-turn'):
                directions._human(self.draft, external)
