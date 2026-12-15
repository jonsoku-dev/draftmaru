from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import design_intent
import figma_feature
import route_design


CAMPAIGN = (
    '실제로 LINE GAME의 포코포코 게임을 위한 게임 캠페인을 기획하고 디자인하고 이걸기반으로 개발까지 진행하고싶어. '
    '빙고게임을 만들어서 티켓을얻고 티켓을 모으면 가챠를 돌릴수있어. '
    '스크롤인터렉션 및 애니메이션이 캠페인페이지에 많이 나타나면좋겠어'
)


class DesignFirstRouteTests(unittest.TestCase):
    def test_combined_request_stops_for_approval_of_complete_figma_review(self):
        for prompt in (CAMPAIGN, '앱 화면을 디자인하고 개발해줘', 'Design and build a checkout app',
                       'Design a mobile bingo game and build the app based on this design.',
                       '빙고 게임 캠페인을 기획하고 디자인하고 이걸 기반으로 앱 개발까지 진행하고 싶어. 티켓과 가챠 화면을 만들어줘.',
                       'キャンペーンページをデザインして開発してほしい'):
            with self.subTest(prompt=prompt):
                plan = route_design.route(prompt)
                self.assertEqual(plan['direction_mode']['mode'], 'direct')
                self.assertTrue(design_intent.authoring_requested(prompt))
                self.assertEqual(plan['constraints']['review_destination'], 'figma')
                self.assertEqual(plan['workflow']['selection_boundary'], 'native-review-pending')
                gates = {g['id']: g for g in plan['gates']}
                self.assertIn('--mode direct --review-destination figma', gates['human_direction_selection']['draft_cli'])
                self.assertIn('figma_ssot_before_web_writes', gates)
                gate = gates['figma_approval_before_app']
                self.assertEqual(gate['status'], 'blocked_until_explicit_approval')
                self.assertIn('design_actions.py admit-implementation', gate['cli'])
                self.assertTrue({'app_scaffold', 'app_implementation'} <= set(gate['blocks']))
                self.assertEqual(gate['requires'][:3], ['design_system', 'shared_components', 'editable_states'])
                self.assertTrue({'editable_states', 'annotations', 'specification_board', 'prototype',
                                 'native_readback', 'explicit_user_approval'} <= set(gate['requires']))

    def test_compare_and_continuation_keep_the_app_blocked(self):
        for prompt, context, mode in ((CAMPAIGN + '. 두 가지 시안을 비교해줘', None, 'compare'),
                                      ('계속 만들어줘', CAMPAIGN, 'direct')):
            with self.subTest(prompt=prompt):
                plan = route_design.route(prompt, context=context)
                self.assertEqual(plan['direction_mode']['mode'], mode)
                self.assertIn('figma_approval_before_app', {g['id'] for g in plan['gates']})

    def test_holds_research_and_local_exclusion_override_context(self):
        for prompt in ('잠깐 보류해줘', CAMPAIGN + '. 중단해줘', CAMPAIGN + '. 자료 조사만 해줘',
                       'Research only. Design and build a checkout app.'):
            with self.subTest(prompt=prompt):
                plan = route_design.route(prompt, context=CAMPAIGN)
                self.assertIsNone(plan['workflow'])
                self.assertNotIn('figma_approval_before_app', {g['id'] for g in plan['gates']})
        local = route_design.route('피그마 없이 웹 화면을 디자인하고 개발해줘', context=CAMPAIGN)
        self.assertEqual(local['constraints']['review_destination'], 'local')
        self.assertNotIn('figma', {lane['id'] for lane in local['routes']})
        self.assertNotIn('figma_approval_before_app', {g['id'] for g in local['gates']})

    def test_design_only_or_excluded_development_does_not_request_an_app(self):
        for prompt in ('게임 캠페인 웹을 디자인해줘', '앱을 디자인하고 개발은 제외해줘',
                       'Design an app without implementing it', '피그마 개발자 모드 없이 앱 화면을 디자인해줘'):
            with self.subTest(prompt=prompt):
                plan = route_design.route(prompt)
                self.assertNotIn('figma_approval_before_app', {g['id'] for g in plan['gates']})

    def test_feature_query_links_real_review_instead_of_example_recipe(self):
        for query in (CAMPAIGN, '주석', '화면기획도', '프로토타입과 주석 및 화면 기획도'):
            with self.subTest(query=query):
                result = figma_feature.route(query)
                self.assertEqual(result['execution'], 'not-executed')
                self.assertEqual([r['id'] for r in result['routes']], ['design-review'])
                self.assertIn('verify-native-review', ' '.join(result['routes'][0]['next_steps']))
