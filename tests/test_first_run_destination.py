"""Fresh creation scope: lower-cost drafts, no Dev Mode or generated approval."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from review_destination import resolve
from route_design import route


class FirstRunDestinationTests(unittest.TestCase):
    def test_new_campaign_and_tool_bans_take_design_canvas_branch(self):
        for brief in ('게임 신작 캠페인 페이지를 만들어줘', '게임 캠페인 시안 세 가지', '버튼에 주석 달린 예약 프로토타입 부탁해',
                      'Figma에서 Dev Mode 없이 캠페인 화면을 만들어줘',
                      'Figma MCP 없이 로컬에서 게임 캠페인 페이지를 만들어줘',
                      'Build a campaign website without Figma Dev Mode.'):
            with self.subTest(brief=brief):
                plan = route(brief)
                self.assertEqual(resolve(brief), 'figma')
                self.assertFalse(plan['constraints']['dev_mode_required'])
                gates = {g['id']:g for g in plan['gates']}
                mode = 'compare' if brief == '게임 캠페인 시안 세 가지' else 'inspect-context'
                self.assertEqual(plan['direction_mode']['mode'], mode)
                if mode == 'compare':
                    self.assertIn('--mode compare', gates['human_direction_selection']['draft_cli'])
                    self.assertIn('--review-destination figma', gates['human_direction_selection']['draft_cli'])
                    self.assertEqual(gates['figma_direction_review']['status'], 'required_before_selection')
                else:
                    self.assertIsNone(gates['human_direction_selection']['draft_cli'])
                    self.assertIsNone(plan['workflow']['approval_event'])
                    self.assertEqual(gates['figma_direction_review']['status'], 'required_after_context_resolution')
                with self.assertRaises(ValueError):
                    resolve(brief, explicit='local')

    def test_resolved_direct_and_compare_keep_actual_figma_destination(self):
        for brief, mode, status in (
                ('Figma에서 시안 하나만 디자인해줘. MCP 없이 Dev Mode 없이.', 'direct', 'required_before_admission'),
                ('Create three concepts for a campaign website without Figma Dev Mode.', 'compare', 'required_before_selection')):
            with self.subTest(brief=brief):
                plan = route(brief)
                gates = {g['id']: g for g in plan['gates']}
                self.assertEqual(plan['direction_mode']['mode'], mode)
                self.assertIn('--mode ' + mode, gates['human_direction_selection']['draft_cli'])
                self.assertIn('--review-destination figma', gates['human_direction_selection']['draft_cli'])
                self.assertEqual(gates['figma_direction_review']['status'], status)
                self.assertFalse(plan['constraints']['dev_mode_required'])

    def test_explicit_web_only_preserved_and_conflicts_fail(self):
        brief = 'Figma 없이 로컬 HTML 화면만 만들어줘'
        self.assertEqual(resolve(brief,context='Figma 제작'), 'local')
        self.assertNotIn('figma_direction_review', {g['id'] for g in route(brief,context='Figma 제작')['gates']})
        with self.assertRaises(ValueError):
            resolve(brief,graph_requires=True)
        plan = route('게임 캠페인 디자인 자료 조사만')
        self.assertIsNone(plan['workflow'])
        self.assertIsNone(route('기존 캠페인 시안들을 검토해줘')['workflow'])

    def test_a_request_for_a_new_screen_gets_the_figma_review_in_each_language(self):
        for brief in ('Create a login screen', 'Design a checkout page', 'Make a mockup of an app', 'Build me a booking app', 'Design a shopping site',
                      'Redesign the checkout page', 'Redesign every screen in the app', 'Create two versions of the login screen',
                      'Can you design a page where users upload photos?', 'Use our brand.\nCreate a profile page with an avatar', '로그인 화면 만들어줘',
                      '画面を作ってください', 'ログイン画面を作って', 'ログインページを作ってください。', 'ToDoアプリをデザインして', '管理ダッシュボードをデザインして', '画面を作成していただけますか'):
            with self.subTest(brief):
                plan = route(brief)
                self.assertEqual(plan['constraints']['review_destination'], 'figma')
                self.assertLessEqual({'figma_direction_review', 'human_direction_selection'}, {gate['id'] for gate in plan['gates']})
        self.assertIsNotNone(route('Apply both', context='Create a login screen')['workflow'])

    def test_work_that_only_mentions_a_screen_gets_no_design_review(self):
        for brief in ('Create an icon for our checkout page', 'Create an app icon', 'Create a new page called Icons', 'Create a cover page', 'Create a component for the login screen',
                      'Go to Design page 2 or Design page.', 'Do not create a login page', 'Please do not redesign the app', 'Did you design the checkout screen?',
                      'When did we create the login screen?', 'Build the app and run the tests', 'Build the Android app and run tests', 'Build a script that exports each screen',
                      'Make the modal full screen', 'Make a modal full screen', 'Make the image fill screen', 'Make the dialog open off screen', 'Make the login screen, but blue',
                      'Make every button on the screen blue', 'Make a page wider', 'Draw a red box around the login screen', 'Redesign the login screen button',
                      '새 페이지 만들어줘', '페이지 디자인은 유지하고 버튼 색만 바꿔줘', '페이지 디자인 복사해줘', '페이지 만들기 버튼 추가해줘',
                      '新しいページを作って', 'アプリのアイコンを作って', 'アプリのデザイン、変えないで', '画面のデザイン、そのままでボタンだけ直して', '画面作成、完了しました',
                      '画面を作成しないで', '画面を作っています', '画面を作成するボタンを追加して', '画面を作ってくれてありがとう'):
            with self.subTest(brief):
                self.assertIsNone(route(brief)['workflow'])
