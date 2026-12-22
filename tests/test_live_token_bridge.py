"""Tests for the live token hot-preview bridge."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import live_token_bridge
import schema_ids


class LiveTokenBridgeTest(unittest.TestCase):
    def test_extract_and_emit_across_all_platforms(self):
        before = {'color.brand.primary': '#2563EB', 'space.md': 16, 'obsolete': '#000000'}
        after = {'color.brand.primary': '#1D4ED8', 'space.md': 16, 'radius.card': 12}
        patch = live_token_bridge.extract_token_patch(before, after)
        self.assertEqual(patch['schema'], schema_ids.ID['liveTokenPreview'])
        self.assertEqual(patch['changed_count'], 3)
        self.assertEqual(patch['changed']['color.brand.primary']['after'], '#1D4ED8')
        self.assertEqual(patch['added']['radius.card'], 12)
        self.assertEqual(patch['removed'], ['obsolete'])

        css = live_token_bridge.render_target_payload(patch, 'css')
        swiftui = live_token_bridge.render_target_payload(patch, 'swiftui')
        compose = live_token_bridge.render_target_payload(patch, 'compose')
        flutter = live_token_bridge.render_target_payload(patch, 'flutter')
        rn = live_token_bridge.render_target_payload(patch, 'react-native')
        self.assertIn('--ff-color-brand-primary: #1D4ED8;', css)
        self.assertIn('public static let radiusCard: Double = 12', swiftui)
        self.assertIn('const val radiusCard: Int = 12', compose)
        self.assertIn('static const num radiusCard = 12;', flutter)
        self.assertEqual(json.loads(rn)['tokens']['color.brand.primary'], '#1D4ED8')

        with tempfile.TemporaryDirectory() as ws:
            res = live_token_bridge.emit_preview(ws, patch)
            self.assertEqual(set(res['artifacts']), set(live_token_bridge.SUPPORTED_FORMATS))
            for item in res['artifacts'].values():
                self.assertTrue(Path(item['path']).is_file())


if __name__ == '__main__':
    unittest.main()
