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
import local_endpoint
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

    def test_loopback_token_server_auth_and_push_fetch(self):
        with tempfile.TemporaryDirectory() as ws:
            srv = live_token_bridge.LiveTokenBridgeServer(ws)
            info = srv.start()
            try:
                conn = local_endpoint.connect(info['port'])
                conn.request('GET', '/tokens/latest', None, {'Host': local_endpoint.host_header(info['port'])})
                unauth = conn.getresponse()
                unauth.read()
                conn.close()
                self.assertEqual(unauth.status, 401)

                conn = local_endpoint.connect(info['port'])
                headers = {
                    'Host': local_endpoint.host_header(info['port']),
                    'Authorization': 'Bearer ' + info['token'],
                    'Content-Type': 'application/json',
                }
                body = json.dumps({'tokens': {'color.cta': '#2563EB', 'space.sm': 8}}).encode('utf-8')
                conn.request('POST', '/tokens/push', body, headers)
                pushed = json.loads(conn.getresponse().read().decode('utf-8'))
                conn.close()
                self.assertEqual(pushed['changed_count'], 2)
                self.assertIn('swiftui', pushed['artifacts'])

                conn = local_endpoint.connect(info['port'])
                conn.request('GET', '/tokens/latest', None, {
                    'Host': local_endpoint.host_header(info['port']),
                    'Authorization': 'Bearer ' + info['token'],
                })
                latest = json.loads(conn.getresponse().read().decode('utf-8'))
                conn.close()
                self.assertEqual(latest['tokens']['color.cta'], '#2563EB')
            finally:
                srv.stop()


if __name__ == '__main__':
    unittest.main()
