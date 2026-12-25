"""Briefs that must neither bypass nor wrongly inherit app review."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import design_intent
import figma_feature
import route_design


class DesignFirstIntentTests(unittest.TestCase):
    def assert_gated(self, prompt, context=None, mode='direct'):
        plan = route_design.route(prompt, context=context)
        gates = {row['id']: row for row in plan['gates']}
        self.assertIn('figma_approval_before_app', list(gates))
        self.assertEqual(gates['figma_approval_before_app']['status'], 'blocked_until_explicit_approval')
        self.assertEqual(plan['direction_mode']['mode'], mode)
        self.assertEqual(plan['constraints']['authority'], 'plan_does_not_grant_permissions')
        return plan

    def test_figma_then_app_including_ui_labels(self):
        for prompt in (
                '피그마부터 만들고 이게 픽스가되면 앱을 생성해줘',
                '피그마 먼저 → 확정 후 앱 개발까지 부탁해',
                '취소 버튼이 있는 결제 화면을 디자인하고 앱으로 구현해줘',
                'Create the checkout in Figma first. After approval, scaffold the app.',
                'Design a checkout app with a Cancel button before implementing it.',
                'Design the website and turn it into a working app.',
                '앱을 디자인하고 두 화면을 구현해줘. https://example.org/cancel'):
            with self.subTest(prompt=prompt):
                self.assert_gated(prompt)
                self.assertTrue(design_intent.authoring_requested(prompt))
                self.assertEqual([r['id'] for r in figma_feature.route(prompt)['routes']], ['design-review'])

    def test_design_and_implementation_across_turns(self):
        for context, prompt, mode in (
                ('예약 앱 시안을 피그마에서 만들어줘', '픽스되면 개발까지 진행해줘', 'direct'),
                ('Design the checkout screen.', 'Then implement it in React.', 'direct'),
                ('두 가지 앱 시안을 비교해줘', '고른 뒤에 앱을 만들어줘', 'compare'),
                ('Design and build a checkout app.', 'Now scaffold it.', 'direct')):
            with self.subTest(prompt=prompt):
                plan = self.assert_gated(prompt, context, mode)
                self.assertNotEqual(plan['direction_mode']['source'], 'current_request')
                self.assertNotEqual(design_intent.direction_mode(prompt)['mode'], 'direct')

    def test_past_scope_is_not_a_new_instruction(self):
        context = 'Design and build a checkout app.'
        for prompt in ('Install dependencies for a Python script.', 'Explain all 3 cases.',
                       '계속하되 개발은 제외해줘', '계속하되 피그마 없이 로컬 HTML로만 만들어줘'):
            with self.subTest(prompt=prompt):
                plan = route_design.route(prompt, context=context)
                self.assertNotIn('figma_approval_before_app', [g['id'] for g in plan['gates']])
                self.assertNotEqual(plan['direction_mode']['basis'], 'design_then_implementation')

    def test_a_generic_continuation_cannot_clear_a_pause(self):
        context = 'Design and build a checkout website in Figma.'
        for stop in ('Stop.', '보류해줘', '조사만 해줘'):
            with self.subTest(stop=stop):
                plan = route_design.route('계속 만들어줘', context=context + ' ' + stop)
                self.assertIsNone(plan['workflow'])
                self.assertNotIn('figma', [r['id'] for r in plan['routes']])

    def test_a_product_that_can_cancel_or_pause_is_no_hold(self):
        for prompt in ('주문 취소 화면 만들어줘', '예약 취소 화면을 디자인해줘', '예약을 취소할 수 있는 화면을 디자인해줘', 'Redesign the stop screen of a bus app',
                       'Design a timer app with start, stop and pause', 'Design a music player screen with play, pause and next',
                       'Design a subscription page where users can cancel their plan', 'Design a hotel booking site; let guests cancel for free',
                       'Design one concept for an order cancel screen'):
            with self.subTest(prompt):
                self.assertFalse(design_intent.authoring_held(prompt))
                self.assertTrue(design_intent.authoring_requested(prompt))
                self.assertEqual(route_design.route(prompt)['mode'], 'execute')
                for hold in ('Stop.', '작업 취소해줘'):
                    self.assertTrue(design_intent.authoring_held(prompt + '. ' + hold))
        for hold in ('시안 확정 취소', '작업 취소 화면은 나중에', '취소 화면은 나중에 하자', '디자인 취소', 'Cancel the page', 'Please cancel page 2', 'Stop screen work',
                     'For the moment cancel page work', 'Cancel page and stop', 'Save it and stop', 'I want to cancel', 'As a user I cancel this', 'Start, no, stop'):
            with self.subTest(hold):
                self.assertTrue(design_intent.authoring_held(hold))

    def test_workflow_rule_can_plan_a_gate_but_cannot_author_a_design(self):
        rule = '방금과같은 프롬프트에서는 피그마가 반드시 먼저 만들어지고, 이게 픽스가되면 앱이 생성되어야함'
        self.assert_gated(rule)
        self.assertFalse(design_intent.authoring_requested(rule))

    def test_exclusions_and_description_do_not_grant_app_authority(self):
        for prompt in ('피그마에서 앱 화면을 디자인해줘. 개발은 안 할 거야.',
                       '앱을 디자인해줘. 앱 생성은 하지 말고.',
                       'Design the app without building it.',
                       'Design an app and create a clickable prototype in Figma.',
                       'Design and build a mockup of the app.',
                       'Design the app in Figma.', '피그마에 앱 화면을 만들어줘'):
            with self.subTest(prompt=prompt):
                self.assertFalse(design_intent.requires_figma_first(prompt))
        for prompt in ('How can I design and build a checkout app?',
                       'Explain how to design and build an app.',
                       '앱을 디자인하고 개발하는 방법만 설명해줘',
                       'Cancel. Design and build an app with a Cancel button.',
                       '피그마에서 앱 디자인하고 개발해줘. 작업 취소해줘.'):
            with self.subTest(prompt=prompt):
                self.assertFalse(design_intent.authoring_requested(prompt))
                self.assertIsNone(route_design.route(prompt)['workflow'])
