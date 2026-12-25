"""Unit tests for cross-platform framework adapters and tree checks."""
from __future__ import annotations

import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import framework_adapters
import native_app_tree


class FrameworkAdaptersTest(unittest.TestCase):
    def test_detect_and_normalize_across_mobile_and_web_frameworks(self):
        swiftui_nodes = [
            {
                'accessibilityIdentifier': 'cta.primary',
                'elementType': 'SwiftUI.Button',
                'value': '계속하기',
                'frame': {'x': 24, 'y': 720, 'width': 345, 'height': 52},
                'hittable': True,
                'computed_style': {'fontSizePx': 16, 'color': '#FFFFFF', 'backgroundColor': '#2563EB', 'cornerRadius': 12},
            },
            {
                'identifier': 'heroTitle',
                'elementType': 'SwiftUI.Text',
                'text': '프리미엄 요금제 안내…',
                'frame': {'x': 24, 'y': 120, 'width': 300, 'height': 24},
            },
        ]
        fw, normalized = framework_adapters.normalize_tree(swiftui_nodes, platform='ios', density=1.0)
        self.assertEqual(fw, 'swiftui')
        self.assertEqual(normalized[0]['semantic_id'], 'cta.primary')
        self.assertEqual(normalized[0]['role'], 'button')
        self.assertEqual(normalized[0]['touch_target_pt'], [345.0, 52.0])
        self.assertEqual(normalized[0]['computed_style']['color_hex'], '#FFFFFF')
        self.assertEqual(normalized[0]['computed_style']['corner_radius'], 12.0)
        self.assertTrue(normalized[1]['truncated'])

        compose_nodes = [
            {
                'testTag': 'com.example.app:id/submit_btn',
                'class': 'androidx.compose.ui.platform.ComposeView',
                'text': '결제',
                'bounds': [16, 1600, 1000, 1744],
                'clickable': True,
            }
        ]
        fw_android, android_norm = framework_adapters.normalize_tree(compose_nodes, platform='android', density=3.0)
        self.assertEqual(fw_android, 'compose')
        self.assertEqual(android_norm[0]['semantic_id'], 'submit_btn')
        self.assertEqual(android_norm[0]['touch_target_pt'], [328.0, 48.0])

        rn_nodes = [{'testID': 'rn-card', 'class_name': 'RCTView', 'bounds': [0, 0, 200, 100]}]
        fw_rn, rn_norm = framework_adapters.normalize_tree(rn_nodes, platform='ios')
        self.assertEqual(fw_rn, 'react-native')
        self.assertEqual(rn_norm[0]['semantic_id'], 'rn-card')

        flutter_nodes = [{'semanticsIdentifier': 'flt_fab', 'class_name': 'FlutterSemantics', 'bounds': [300, 700, 356, 756], 'clickable': True}]
        fw_flt, flt_norm = framework_adapters.normalize_tree(flutter_nodes, platform='android', density=1.0)
        self.assertEqual(fw_flt, 'flutter')
        self.assertEqual(flt_norm[0]['semantic_id'], 'flt_fab')

    def test_normalize_cdp_dom_extracts_styles_and_roles(self):
        dom = [
            {
                'tagName': 'BUTTON',
                'testId': 'hero-cta',
                'text': '지금 시작하기',
                'rect': {'x': 20, 'y': 400, 'width': 350, 'height': 48},
                'computedStyle': {
                    'fontSize': 15,
                    'color': 'rgb(255, 255, 255)',
                    'backgroundColor': '#111827',
                    'padding': [12, 20, 12, 20],
                    'borderRadius': 10,
                },
            }
        ]
        nodes = framework_adapters.normalize_cdp_dom(dom, viewport=(390, 844))
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0]['framework'], 'web')
        self.assertEqual(nodes[0]['role'], 'button')
        self.assertEqual(nodes[0]['semantic_id'], 'hero-cta')
        self.assertTrue(nodes[0]['clickable'])
        self.assertEqual(nodes[0]['computed_style']['padding'], {'top': 12.0, 'right': 20.0, 'bottom': 12.0, 'left': 20.0})

    def test_a_dense_screen_keeps_the_size_that_a_finger_meets(self):
        nodes = framework_adapters.normalize_cdp_dom(
            [{'tag': 'button', 'rect': {'x': 10, 'y': 20, 'width': 60, 'height': 60}, 'parentRect': [0, 0, 100, 200]}], viewport=(1000, 1400), dpr=2.0)
        self.assertEqual((nodes[0]['bounds'], nodes[0]['parent_bounds']), ([20, 40, 140, 160], [0, 0, 200, 400]))
        _, nodes = framework_adapters.normalize_tree(nodes, platform='web', density=2.0)
        self.assertEqual(nodes[0]['touch_target_pt'], [60.0, 60.0])

    def test_web_content_inside_its_scroll_area_is_not_offscreen(self):
        def failures(area, *rects):
            nodes = framework_adapters.normalize_cdp_dom([{'tag': 'p', 'text': 'Terms', 'rect': rect, 'scrollRange': area} for rect in rects], viewport=(1000, 1400), dpr=2.0)
            _, nodes = framework_adapters.normalize_tree(nodes, platform='web', density=2.0)
            return native_app_tree.evaluate_step(nodes, (1000, 1400), {'platform': 'web'})['failures']
        page = [-100, 3000, 0, 500]
        for rect in ((0, 2900, 500, 2950), (0, 600, 500, 900), (0, -100, 500, -50)):
            self.assertEqual(failures(page, rect), [])
        self.assertEqual(failures([0, 700, -300, 900], (-300, 0, 0, 20), (700, 0, 900, 20)), [])
        for area, rect in ((page, (0, 2990, 500, 3050)), (page, (-40, 0, 60, 20)), (page, (0, -200, 500, -150)), ([0, 1, 0, 1], (0, 690, 500, 750)), ([0, 700, -300, 900], (-320, 0, 0, 20)), ([0, 700, -300, 900], (700, 0, 920, 20)), (None, (0, 690, 500, 750))):
            with self.subTest(area=area, rect=rect):
                self.assertEqual(failures(area, rect), ['clipped', 'offscreen'])

    def test_evaluate_step_detects_touch_target_keyboard_and_safe_area_when_enabled(self):
        nodes = [
            {
                'index': 0, 'id': 'tiny_btn', 'semantic_id': 'tiny_btn', 'text': 'X', 'label': '',
                'class_name': 'Button', 'bounds': [20, 20, 50, 50], 'parent_bounds': [0, 0, 390, 844],
                'clickable': True, 'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True,
            },
            {
                'index': 1, 'id': 'cta_btn', 'semantic_id': 'cta_btn', 'text': '확인', 'label': '',
                'class_name': 'Button', 'bounds': [20, 620, 370, 672], 'parent_bounds': [0, 0, 390, 844],
                'clickable': True, 'enabled': True, 'visible': True, 'clipped': False, 'truncated': False, 'is_leaf_text': True,
            },
        ]
        result = native_app_tree.evaluate_step(
            nodes,
            (390, 844),
            {
                'platform': 'ios',
                'density': 1.0,
                'keyboard_bounds': [0, 560, 390, 844],
                'safe_area_insets': {'top': 47, 'bottom': 34, 'left': 0, 'right': 0},
                'checks': {
                    'check_touch_targets': True,
                    'check_keyboard_occlusion': True,
                    'check_safe_area': True,
                },
            },
        )
        self.assertEqual(result['failures'], ['keyboard-occlusion', 'safe-area-violation', 'small-touch-target'])

    def test_framework_is_read_from_the_strongest_hint(self):
        for platform, node, expected in (
                ('ios', {'framework': 'uikit', 'testID': 'x'}, 'uikit'),
                ('ios', {'elementType': 'XCUIElementTypeButton'}, 'uikit'),
                ('ios', {'elementType': 'Card'}, 'swiftui'),
                ('ios', {}, 'uikit'),
                ('android', {'id': 'com.example:id/pay'}, 'android-view'),
                ('android', {'class': 'android.widget.Button'}, 'android-view'),
                ('android', {}, 'android-view'),
                ('desktop', {'data-testid': 'pay'}, 'web'),
                ('desktop', {}, 'unknown'),
                ('web', {'testID': 'x'}, 'web')):
            with self.subTest(platform=platform, node=node):
                self.assertEqual(framework_adapters.detect_framework([node], platform), expected)
        for platform, expected in (('ios', 'uikit'), ('android', 'android-view'), ('desktop', 'unknown')):
            self.assertEqual(framework_adapters.normalize_tree(None, platform=platform), (expected, None))
        self.assertEqual(framework_adapters.detect_framework(None, 'ios', hint='flutter'), 'flutter')
        # One framework node outweighs two platform wrappers.
        nodes = [{'class': 'android.view.View'}, {'class': 'android.view.View'}, {'testTag': 'pay'}, 'broken']
        self.assertEqual(framework_adapters.detect_framework(nodes, 'android'), 'compose')

    def test_roles(self):
        for cls, extra, expected in (
                ('UITextField', {}, 'input'), ('UINavigationBar', {}, 'nav'), ('UITabBar', {}, 'tab'),
                ('AlertDialog', {}, 'modal'), ('RecyclerView', {}, 'list'), ('XCUIElementTypeTable', {}, 'list'),
                ('UITableView', {}, 'list'), ('UIImageView', {}, 'image'), ('html.p', {}, 'text'), ('p', {}, 'text'),
                ('android.view.ViewGroup', {}, 'container'), ('html.div', {'text': 'Total'}, 'text'),
                ('html.div', {'hittable': True}, 'button'), ('Canvas', {}, 'unknown'), ('UIButton', {'role': 'image'}, 'image')):
            with self.subTest(cls):
                self.assertEqual(framework_adapters.infer_role({'class_name': cls, **extra}), expected)

    def test_semantic_key_from_component_properties(self):
        key = framework_adapters.extract_semantic_key
        self.assertEqual(key({'id': ' ', 'props': {'testID': 'com.example:id/pay'}}), 'pay')
        self.assertEqual([key({'props': {'testID': 3}}), key({}), key('pay')], ['', '', ''])

    def test_computed_style_keeps_only_observed_values(self):
        style = framework_adapters.normalize_computed_style
        self.assertEqual(style({'padding': {'top': 4, 'left': 'auto'}, 'lineCount': 2, 'ellipsized': 1, 'fontWeight': '700'}),
                         {'padding': {'top': 4.0}, 'line_count': 2, 'ellipsized': True, 'font_weight': '700'})
        self.assertEqual(style({'fontSize': '30px', 'fontWeight': '400'}), {'font_size_px': 30.0, 'font_weight': '400'})
        for empty in (None, {}, {'padding': {'top': 'auto'}}, {'padding': [1, 2, 3, 'x']}, {'fontSize': -1, 'fontWeight': True},
                      {'fontSize': 'large'}, {'fontSize': 'infpx'}):
            self.assertIsNone(style(empty))

    def test_bounds_and_labels(self):
        def node(**raw):
            return framework_adapters.normalize_node(raw, platform='ios')
        box = {'left': 1, 'top': 2, 'right': 11, 'bottom': 22}
        self.assertEqual(node(bounds=box, parentFrame=[0, 0, 50, 50])['bounds'], [1, 2, 11, 22])
        self.assertEqual(node(bounds=[0, 0, 5, 5], resourceId='com.example:id/pay')['id'], 'com.example:id/pay')
        self.assertTrue(node(bounds=[0, 0, 5, 5], text='Total', style={'ellipsized': True})['truncated'])
        self.assertTrue(node(bounds=[0, 0, 5, 5], label='Tot...')['truncated'])

    def test_payloads_that_cannot_be_measured_are_refused(self):
        tree, dom, node = framework_adapters.normalize_tree, framework_adapters.normalize_cdp_dom, framework_adapters.normalize_node
        box = {'bounds': [0, 0, 1, 1]}
        for call, message in (
                (lambda: node('x', platform='ios'), 'node must be an object'),
                (lambda: node({'bounds': [0, 0, 1]}, platform='ios'), 'requires numeric bounds'),
                (lambda: node({'bounds': {'x': 0}}, platform='ios'), 'requires numeric bounds'),
                (lambda: node({'rect': {'left': 0, 'top': 0, 'right': 'a', 'bottom': 1}}, platform='ios'), 'requires numeric bounds'),
                (lambda: node(box, platform='ios', density=0), 'density must be a positive'),
                (lambda: tree({}, platform='ios'), 'must be a list of nodes or None'),
                (lambda: tree([box] * 4097, platform='ios'), 'exceeds maximum node limit'),
                (lambda: dom({}), 'must be a list or None'),
                (lambda: dom([box] * 4097), 'exceeds limit'),
                (lambda: dom([], dpr=0), 'pixel ratio must be positive'),
                (lambda: dom(['x']), 'entry must be an object')):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                call()

    def test_dom_records_without_a_box_are_left_out(self):
        self.assertIsNone(framework_adapters.normalize_cdp_dom(None))
        rows = framework_adapters.normalize_cdp_dom([
            {'tag': 'p', 'text': 'hidden'},
            {'tag': 'p', 'text': 'Long title', 'textOverflow': 'ellipsis', 'rect': [0, 0, 100, 20], 'parentRect': [0, 0, 200, 40]},
            {'tag': 'div', 'rect': [0, 0, 10, 10], 'clickable': True}])
        self.assertEqual([(row['role'], row['truncated'], row['parent_bounds'], row['clickable']) for row in rows],
                         [('text', True, [0, 0, 200, 40], False), ('button', False, None, True)])


if __name__ == '__main__':
    unittest.main()
