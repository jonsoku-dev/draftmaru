"""The host states what the user decided. The words of the user only suggest it, and never decide in silence."""
import contextlib
import io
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
import campaign_forms
import design_directions
import design_intent
import review_destination
import route_design
from direction_fixture import selected_direction
from test_direct_design import critique, make_direct

MENU = '1 기념·행사형, 2 출시·공개형, 3 참여·프로모션형 중 선택한다.'
FORMS = [row['id'] for row in campaign_forms.load()['forms']]


def lanes(plan):
    return {row['id'] for row in plan['routes']}


def topics(plan):
    return {row['topic'] for row in plan['unclear']}


class ExclusionTests(unittest.TestCase):
    # What the user leaves out, and what must stay.
    CASES = [
        ('아이콘은 빼고 랜딩 화면을 디자인해 줘', ['icons'], []),
        ('アイコン抜きでログイン画面を作って', ['icons'], []),
        ('Design a landing page. Skip the icons', ['icons'], []),
        ('새 로고나 새 아이콘 없이 랜딩 화면을 디자인해 줘', ['logo', 'icons'], []),
        ('새 로고와 새 이미지 없이 랜딩 화면을 디자인해 줘', ['logo', 'images'], []),
        ('로고 디자인과 아이콘 디자인은 하지 말고 랜딩 화면을 디자인해 줘', ['logo', 'icons'], []),
        ('이미지 추가나 아이콘 추가 없이 화면을 디자인해 줘', ['images', 'icons'], []),
        ('新しいロゴや新しいアイコンなしで画面を作って', ['logo', 'icons'], []),
        ('アイコンの変更やロゴの変更は禁止。画面を作って', ['logo', 'icons'], []),
        ("Design a landing page and don't leave out the logo", ['none'], ['logo']),
        ('Design a landing page. Never leave out the icons', ['none'], ['icons']),
        ('Design a landing page that never loses the logo', ['none'], ['logo']),
        ('Design a settings screen in Figma. Never use icons or buttons smaller than 24px', ['none'], ['icons']),
        ('Design a settings screen. Never use fonts or colors outside the system', ['none'], ['typography']),
        ('Design a splash screen with a button to pause and skip the animation', ['none'], ['motion']),
        ('Design a flow for guests who sign up and skip the photo', ['none'], ['images']),
        ('고객이 사진을 빼고 저장하는 화면을 디자인해 줘', ['none'], ['images']),
    ]

    def test_the_stated_list_wins_and_the_words_alone_are_questioned(self):
        for text, out, kept in self.CASES:
            with self.subTest(text):
                plan = route_design.route(text, work='new-ui', destination='figma', exclude=out)
                self.assertFalse(lanes(plan) & set(out), lanes(plan))
                self.assertLessEqual(set(kept), lanes(plan))
                self.assertEqual(plan['prompt'], text)
                self.assertEqual(plan['stated'], {'work': 'new-ui', 'exclude': out, 'destination': 'figma'})
                guess = route_design.route(text)
                self.assertIn('--exclude', {row['option'] for row in guess['unclear']})

    def test_a_game_campaign_does_not_add_back_a_lane_that_is_out(self):
        plan = route_design.route('게임 캠페인 랜딩을 만들어줘. 로고랑 아이콘은 필요 없어', work='new-ui', exclude=['logo', 'icon'], forms=['none'])
        self.assertFalse({'logo', 'icons'} & lanes(plan))
        self.assertIn('images', lanes(plan))

    def test_a_statement_against_plain_words_is_named(self):
        self.assertEqual(topics(route_design.route('Create a login screen with a new logo', work='new-ui', exclude=['logo'])), {'exclude'})
        self.assertEqual(topics(route_design.route('로고 없이 로그인 화면 만들어줘', work='new-ui', exclude=['none'])), {'exclude'})
        self.assertEqual(topics(route_design.route('Create a login screen. Keep the logo as it is', work='new-ui', exclude=['logo'])), set())

    def test_an_unknown_lane_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'Exclusions must be none, or some of logo, icons'):
            route_design.route('Create a login screen', exclude=['video'])


class WorkTests(unittest.TestCase):
    REQUESTS = ('I need a login screen', 'Improve the login screen', 'Design screens for a bank app', 'For our bakery, design an app', '로그인 페이지가 필요해요',
                'ログイン画面が必要です', '設定画面のデザインをお願いします', 'Design a dialog with cancel and save')
    OTHER = ('Make the modal full screen', '페이지 디자인은 유지하고 버튼 색만 바꿔줘', 'アプリのデザイン、変えないで', 'Did you design the checkout screen?')

    def test_an_ordinary_request_gets_the_design_review_when_the_host_states_it(self):
        for text in self.REQUESTS:
            with self.subTest(text):
                plan = route_design.route(text, work='new-ui')
                self.assertLessEqual({'figma_direction_review', 'human_direction_selection'}, {gate['id'] for gate in plan['gates']})
                self.assertEqual(plan['constraints']['review_destination'], 'figma')
                guess = route_design.route(text)
                self.assertTrue(guess['workflow'] or 'work' in topics(guess))

    def test_other_work_gets_no_design_review(self):
        for text in self.OTHER:
            with self.subTest(text):
                self.assertIsNone(route_design.route(text, work='other')['workflow'])
                self.assertEqual(topics(route_design.route(text, work='other')), set())
                guess = route_design.route(text)
                self.assertIsNone(guess['workflow'])
                self.assertIn('work', topics(guess))

    def test_research_and_hold_can_be_stated(self):
        self.assertEqual(route_design.route('Which logo would fit us?', work='research')['mode'], 'research')
        plan = route_design.route('오늘은 여기까지. 로그인 화면은 내일 하자', work='hold')
        self.assertEqual((plan['mode'], plan['workflow']), ('hold', None))

    def test_a_plain_stop_holds_whatever_the_host_states(self):
        for text in ('Create a login screen. Stop.', '로그인 화면 만들어줘. 작업 취소해줘', 'ログイン画面を作って。やっぱり中止して。'):
            for work in (None, 'new-ui', 'other'):
                with self.subTest(text=text, work=work):
                    plan = route_design.route(text, work=work)
                    self.assertEqual((plan['mode'], plan['workflow']), ('hold', None))
                    self.assertEqual('work' in topics(plan), work is not None)
        self.assertEqual(route_design.route('Continue', context='Create a login screen. Stop.', work='new-ui')['mode'], 'hold')

    def test_a_ban_on_the_work_is_named(self):
        self.assertIn('work', topics(route_design.route('조사만 해줘. 로그인 화면', work='new-ui')))


class CampaignFormTests(unittest.TestCase):
    ANSWERS = {'2번이요': '2', '1번과 3번': '1,3', '2로 해줘': '2', '2번!': '2', '두 번째로 해줘': '2', '2番でお願いします': '2', 'The second one, please': '2',
               '1번 하고 2번은 제외': '1', '1번 하고 2번은 빼줘': '1', '3 유형으로 모두 만들어줘': 'all', '3 유형별로 하나씩 만들어줘': 'all',
               '3 유형 비교해줘': 'all', '3 유형 중에서 추천해줘': 'all', '3 유형 중 2번': '2', '2번 배너 3개 만들어줘': '2', '2번에 나눠서 만들어줘': 'all'}

    def test_a_stated_answer_plans_exactly_these_forms(self):
        for text, forms in self.ANSWERS.items():
            with self.subTest(text):
                want = FORMS if forms == 'all' else [FORMS[int(number) - 1] for number in forms.split(',')]
                plan = route_design.route(text, context=MENU, forms=forms.split(','))
                self.assertEqual([row['id'] for row in plan['campaign_forms']], want)
                self.assertNotIn('forms', topics(plan))
                guess = route_design.route(text, context=MENU)
                self.assertTrue([row['id'] for row in guess['campaign_forms']] == want or 'forms' in topics(guess))

    def test_answers_that_the_words_settle_need_no_question(self):
        for text, want in (('2', FORMS[1:2]), ('1, 3', [FORMS[0], FORMS[2]]), ('모두', FORMS), ('기념·행사형으로 해줘', FORMS[:1])):
            with self.subTest(text):
                plan = route_design.route(text, context=MENU)
                self.assertEqual([row['id'] for row in plan['campaign_forms']], want)
                self.assertNotIn('forms', topics(plan))
        self.assertEqual(topics(route_design.route('2주 안에 로그인 화면 만들어줘')), set())

    def test_command_accepts_the_numbers_and_refuses_others(self):
        def run(*argv):
            with patch.object(sys, 'argv', ['campaign_forms.py', *argv]), contextlib.redirect_stdout(io.StringIO()) as out:
                campaign_forms.main()
            return json.loads(out.getvalue())
        stated = run('--prompt', '2번이요', '--context', MENU, '--forms', '1, 3')
        self.assertEqual([row['id'] for row in stated['forms']], [FORMS[0], FORMS[2]])
        self.assertEqual((stated['stated'], stated['prompt']), (['1', '3'], '2번이요'))
        self.assertEqual(run('--prompt', '2번이요', '--context', MENU)['unclear'][0]['option'], '--forms')
        self.assertEqual(run('--prompt', '필요 없어요', '--context', MENU, '--forms', 'none')['forms'], [])
        with self.assertRaisesRegex(ValueError, 'Forms must be all, none'):
            run('--prompt', '4번', '--forms', '4')
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            run('--forms', '2')


class DestinationTests(unittest.TestCase):
    LOCAL = ('Create a login page in code, not in Figma', 'ログイン画面をFigmaではなくコードで作って', '피그마에 그리지 말고 코드로 로그인 화면 만들어줘',
             '피그마 없이 로그인 화면 만들어줘')
    FIGMA = ('새 피그마 파일을 만들지 말고 홈 프레임 옆에 로그인 화면을 그려줘', '새 피그마 파일은 만들지 말고 같은 파일에 로그인 화면을 그려줘',
             'https://www.figma.com/design/abc/x 새 피그마 파일은 만들지 말고 로그인 화면을 그려줘',
             'Add a login frame to https://www.figma.com/design/abc/x. Do not make a Figma file.',
             "Design a login screen in this frame. Don't make a Figma file.", "Don't make a Figma file. Put the login screen next to the home frame.",
             'Our site is local HTML only. Not in Figma. Please redesign it.',
             'Design a login screen. The icons are SVG files. Do not draw them in Figma; import them.',
             'Our engineers design and build pages in HTML, not in Figma. Draw a login page.',
             'The devs use Storybook and never use Figma. Create a login screen with handoff notes.')

    def test_the_stated_destination_is_used_and_accepted_by_the_draft(self):
        for texts, stated in ((self.LOCAL, 'local'), (self.FIGMA, 'figma')):
            for text in texts:
                with self.subTest(text):
                    plan = route_design.route(text, work='new-ui', destination=stated)
                    self.assertEqual(plan['constraints']['review_destination'], stated)
                    self.assertEqual('figma' in lanes(plan), stated == 'figma')
                    self.assertNotIn('destination', topics(plan))
                    self.assertEqual(review_destination.resolve(text, explicit=stated), stated)
                    self.assertTrue(review_destination.read(text) == (stated, True) or review_destination.unclear(text))

    def test_a_statement_against_plain_words_needs_the_words_of_the_user(self):
        text = '피그마 없이 로그인 화면 만들어줘'
        self.assertIn('destination', topics(route_design.route(text, work='new-ui', destination='figma')))
        with self.assertRaisesRegex(ValueError, 'excludes Figma.*--destination-words'):
            review_destination.resolve(text, explicit='figma')
        with self.assertRaisesRegex(ValueError, 'exclude Figma'):
            review_destination.resolve(text, explicit='figma', words=text)
        text = '로그인 화면을 우리 저장소에 바로 만들어줘'
        with self.assertRaisesRegex(ValueError, 'does not ask for local-only work'):
            review_destination.resolve(text, explicit='local')
        with self.assertRaisesRegex(ValueError, 'not in the brief'):
            review_destination.resolve(text, explicit='local', words='피그마 없이')
        self.assertEqual(review_destination.resolve(text, explicit='local', words='우리 저장소에 바로'), 'local')
        with self.assertRaisesRegex(ValueError, 'Canonical graph requires Figma'):
            review_destination.resolve(text, explicit='local', words='우리 저장소에 바로', graph_requires=True)
        plan = route_design.route(text + ' 시안 하나만', work='new-ui', destination='local')
        command = next(gate['draft_cli'] for gate in plan['gates'] if gate['id'] == 'human_direction_selection')
        self.assertIn('--review-destination local --destination-words', command)


class StopTests(unittest.TestCase):
    ORDERS = ('Do not start, pause and ask me first.', 'Do not start and cancel the request.', "Let's take a quick pause while I view it.",
              'Do not edit, stop, and show me what you have.', '전부 취소 앱도 지워', '일단 중단 앱은 나중에 하자', 'Design a login screen\nStop editing pages.',
              'Design feedback\nPause page work until Monday.', 'Design review\nStop editing pages for now.', 'Design review notes\nStop app work.',
              'Design feedback\n\nStop changing screens.', '시안 확정 취소', '작업 취소 화면은 나중에', '취소 화면은 나중에 하자', 'Cancel the page', 'Please cancel page 2',
              'Stop screen work', 'For the moment cancel page work', 'Design a login page, no, stop', '로그인 화면 만들어줘, 아니 취소해', '그만해', '잠깐 기다려',
              '中止してください', '作業を止めてください', 'キャンセルしてください', '待ってください', 'Design a dialog with cancel and save. Stop.')
    PRODUCT = ('Design a dialog with cancel and save', 'Design an order cancel screen', '주문 취소 화면 만들어줘', 'キャンセル画面を作って', 'I need a cancel dialog',
               'Design a hotel booking site; let guests cancel for free', 'Design a timer app with start, stop and pause', '예약을 취소할 수 있는 화면을 디자인해줘',
               '予約をキャンセルできる画面をデザインして')

    def test_a_real_stop_is_an_order_and_a_product_word_is_only_doubtful(self):
        for text in self.ORDERS:
            with self.subTest(text):
                self.assertTrue(design_intent.authoring_held(text))
                self.assertEqual(route_design.route(text, work='new-ui')['mode'], 'hold')
        for text in self.PRODUCT:
            with self.subTest(text):
                self.assertFalse(design_intent.authoring_held(text))
                self.assertTrue(design_intent.stop_unclear(text))
                plan = route_design.route(text, work='new-ui')
                self.assertIsNotNone(plan['workflow'])
                self.assertEqual(topics(plan), set())
                self.assertIn('work', topics(route_design.route(text)))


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
