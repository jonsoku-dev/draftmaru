"""Unit tests for cross-platform framework adapters and Phase 2 tree checks."""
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


if __name__ == '__main__':
    unittest.main()
