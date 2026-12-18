"""End-to-end tests for Verification Companion Studio, daemon v2 RPC handlers, overlay JS, and feature routes."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import http.client
import json
from pathlib import Path
import secrets
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import blob_store
import design_device_diff
import device_review_studio
import ff_rpc
import figma_control
import figma_daemon
import figma_feature
import figma_workspace
import local_endpoint
import schema_ids


def _png_bytes() -> bytes:
    row = b'\x00' + bytes((37, 99, 235, 255)) * 8
    raw = zlib.compress(row * 8)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack('!I', len(data)) + tag + data + struct.pack('!I', zlib.crc32(tag + data) & 0xFFFFFFFF)

    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', 8, 8, 8, 6, 0, 0, 0)) + chunk(b'IDAT', raw) + chunk(b'IEND', b'')


def _ws_handshake_and_run_plugin(ws_port: int, token: str, runtime: dict, plan_log: list[dict], stop_event: threading.Event):
    async def client_task():
        reader, writer = await asyncio.open_connection(local_endpoint.BIND_HOST, ws_port)
        key = base64.b64encode(secrets.token_bytes(16)).decode('ascii')
        req = (
            f'GET {local_endpoint.WS_CONTROL_ROUTE} HTTP/1.1\r\n'
            f'Host: {local_endpoint.host_header(ws_port)}\r\n'
            f'Origin: {local_endpoint.ORIGIN_HOST}\r\n'
            'Upgrade: websocket\r\n'
            'Connection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\n'
            f'Sec-WebSocket-Protocol: figma-flow-v2, bearer.{token}\r\n'
            'Sec-WebSocket-Version: 13\r\n\r\n'
        )
        # Note: use https://www.figma.com Origin just like Figma desktop sandbox iframe.
        req = req.replace(f'Origin: {local_endpoint.ORIGIN_HOST}', 'Origin: https://www.figma.com')
        writer.write(req.encode('ascii'))
        await writer.drain()
        await reader.readuntil(b'\r\n\r\n')

        def mask_frame(opcode: int, payload: bytes) -> bytes:
            m = secrets.token_bytes(4)
            head = bytearray([0x80 | opcode])
            n = len(payload)
            if n < 126:
                head.append(0x80 | n)
            elif n <= 0xFFFF:
                head.append(0x80 | 126)
                head.extend(struct.pack('!H', n))
            else:
                head.append(0x80 | 127)
                head.extend(struct.pack('!Q', n))
            head.extend(m)
            return bytes(head) + bytes(b ^ m[i & 3] for i, b in enumerate(payload))

        hello = json.dumps({
            'type': 'session:hello',
            'session_id': 'sess-studio-e2e',
            'file_key': 'FILEKEYDEMO',
            'page_id': '0:1',
            'runtime': runtime,
        }).encode('utf-8')
        writer.write(mask_frame(0x1, hello))
        await writer.drain()

        while not stop_event.is_set():
            try:
                head = await asyncio.wait_for(reader.readexactly(2), timeout=0.2)
            except asyncio.TimeoutError:
                continue
            except asyncio.IncompleteReadError:
                break
            opcode = head[0] & 0x0F
            length = head[1] & 0x7F
            if length == 126:
                length = struct.unpack('!H', await reader.readexactly(2))[0]
            elif length == 127:
                length = struct.unpack('!Q', await reader.readexactly(8))[0]
            data = await reader.readexactly(length)
            if opcode == 0x8:
                break
            if opcode != 0x1:
                continue
            msg = json.loads(data.decode('utf-8'))
            if msg.get('type') == 'plan:dispatch':
                plan = msg['plan']
                plan_log.append(plan)
                reply = json.dumps({
                    'type': 'plan:result',
                    'plan_id': plan['plan_id'],
                    'status': 'ok',
                    'result': {'action': (plan.get('payload') or {}).get('action'), 'nodeId': (plan.get('payload') or {}).get('nodeId')},
                }).encode('utf-8')
                writer.write(mask_frame(0x1, reply))
                await writer.drain()
        writer.close()

    asyncio.run(client_task())


class DeviceReviewStudioTest(unittest.TestCase):
    def test_device_overlay_node_suite_passes(self):
        proc = subprocess.run(['node', str(ROOT / 'tests' / 'test_device_overlay.cjs')], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('test_device_overlay: PASS', proc.stdout)

    def test_published_workspace_code_js_bundles_v2_modules_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            ws = base / 'ws'
            assigned = base / 'assigned.json'
            assigned.write_text('{"id": "12345"}', encoding='utf-8')
            figma_workspace.init(ws, assigned)
            figma_workspace.prepare(
                ws, 'v2-bundle', 'V2 Bundle', 'discover', ['--file-key', 'FILEKEYDEMO', '--page-id', '0:1'],
            )
            gen = figma_workspace.current(ws)['runtime']['generation']
            code_path = ws / '.generations' / gen / 'code.js'
            code_text = code_path.read_text(encoding='utf-8')
            for symbol in ('readFastPage', 'readFastDelta', 'placeDeviceOverlay', 'dispatchV2DynamicPlan'):
                self.assertIn(symbol, code_text)
            check = subprocess.run(
                ['node', '-e', 'const fs=require("fs"),vm=require("vm");new vm.Script(fs.readFileSync(process.argv[1],"utf8"));', str(code_path)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(check.returncode, 0, check.stderr)

    def test_studio_html_escapes_untrusted_text_and_csp(self):
        report = {
            'name': '<script>alert(1)</script>',
            'figma_file_key': 'FILE123',
            'figma_page_id': '0:1',
            'figma_frame_id': '10:20',
            'figma_revision': 'a' * 64,
            'graph_sha256': 'b' * 64,
            'diffs': [
                {
                    'run_id': 'ios</script><img onerror=alert(1)>',
                    'platform': 'ios',
                    'figma_frame_id': '10:20',
                    'status': 'failed',
                    'counts': {'fix-required': 1, 'platform-variance': 0, 'approved': 0},
                    'issues': [{'layer': 'tokens-style', 'code': 'color-drift', 'fingerprint': 'fp1', 'figma_node_id': '10:21', 'verdict': 'fix-required'}],
                }
            ],
        }
        rendered = device_review_studio.render_studio_html(report)
        self.assertIn("Content-Security-Policy", rendered)
        self.assertNotIn('<script>alert(1)</script>', rendered)
        self.assertNotIn('</script><img onerror=alert(1)>', rendered)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', rendered)

    def test_studio_daemon_and_feature_routes_end_to_end(self):
        # 1. Verify all 5 new v2 feature routes resolve cleanly without collisions.
        expected_routes = [
            ('device farm', 'device-farm'),
            ('멀티 디바이스', 'device-farm'),
            ('design device diff', 'design-device-diff'),
            ('시안 구현 대조', 'design-device-diff'),
            ('prototype journey', 'prototype-journey'),
            ('프로토타입 여정', 'prototype-journey'),
            ('verification studio', 'verification-studio'),
            ('검수 스튜디오', 'verification-studio'),
            ('live token preview', 'live-token-preview'),
            ('라이브 토큰 프리뷰', 'live-token-preview'),
        ]
        for query, want_id in expected_routes:
            res = figma_feature.route(query)
            self.assertEqual(res['status'], 'routed', f'Failed query {query}: {res}')
            self.assertEqual(res['routes'][0]['id'], want_id)

        # 2. Live daemon + WS plugin + Verification Studio HTTP bridge end-to-end flow.
        png = _png_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            ws = base / 'ws'
            assigned = base / 'assigned.json'
            assigned.write_text('{"id": "12345"}', encoding='utf-8')
            figma_workspace.init(ws, assigned)
            figma_control.enable(ws, local_endpoint.DEFAULT_PORTS['control'])
            figma_workspace.prepare(
                ws, 'v2-demo', 'V2 Demo', 'discover', ['--file-key', 'FILEKEYDEMO', '--page-id', '0:1'],
            )
            runtime = figma_workspace.current(ws)['runtime']

            daemon_loop = asyncio.new_event_loop()
            daemon_ready = threading.Event()
            daemon_holder: dict = {}

            def run_daemon():
                asyncio.set_event_loop(daemon_loop)
                d = figma_daemon.FigmaFlowDaemon(ws, port=0)
                meta = daemon_loop.run_until_complete(d.start())
                daemon_holder['daemon'] = d
                daemon_holder['meta'] = meta
                daemon_ready.set()
                daemon_loop.run_forever()
                daemon_loop.run_until_complete(d.stop())
                daemon_loop.close()

            d_thread = threading.Thread(target=run_daemon, daemon=True)
            d_thread.start()
            self.assertTrue(daemon_ready.wait(timeout=5))
            meta = daemon_holder['meta']
            sock_path = Path(meta['socket_path'])

            stop_plugin = threading.Event()
            dispatched_plans: list[dict] = []
            p_thread = threading.Thread(
                target=_ws_handshake_and_run_plugin,
                args=(meta['ws_port'], daemon_holder['daemon']._token, runtime, dispatched_plans, stop_plugin),
                daemon=True,
            )
            p_thread.start()

            try:
                # Wait briefly for WS plugin hello handshake
                for _ in range(40):
                    sessions = ff_rpc.rpc_call(sock_path, 'sessions.list', {})['sessions']
                    if sessions:
                        break
                    threading.Event().wait(0.05)
                self.assertEqual(len(sessions), 1)

                put_res = blob_store.put_blob(ws, png, media_type='image/png')
                report = {
                    'name': 'Checkout Verification',
                    'figma_file_key': 'FILEKEYDEMO',
                    'figma_page_id': '0:1',
                    'figma_frame_id': '10:20',
                    'figma_revision': 'a' * 64,
                    'graph_sha256': 'b' * 64,
                    'diffs': [
                        {
                            'run_id': 'ios-main',
                            'platform': 'ios',
                            'figma_frame_id': '10:20',
                            'device_screenshot_sha256': put_res['sha256'],
                            'tree_observed': True,
                            'status': 'failed',
                            'counts': {'fix-required': 1, 'platform-variance': 0, 'approved': 0},
                            'issues': [
                                {
                                    'layer': 'tokens-style',
                                    'code': 'color-drift',
                                    'fingerprint': 'fp-color-1',
                                    'figma_node_id': '10:21',
                                    'verdict': 'fix-required',
                                    'bounds': [10, 10, 80, 40],
                                }
                            ],
                        }
                    ],
                }
                studio = device_review_studio.DeviceReviewStudioServer(ws, report, daemon_socket=sock_path)
                info = studio.start()
                try:
                    # Fetch HTML & Blob
                    conn = local_endpoint.connect(info['port'])
                    conn.request('GET', '/', None, {'Host': local_endpoint.host_header(info['port'])})
                    html_resp = conn.getresponse()
                    self.assertEqual(html_resp.status, 200)
                    self.assertIn('Content-Security-Policy', dict(html_resp.getheaders()))
                    html_resp.read()
                    conn.close()

                    conn = local_endpoint.connect(info['port'])
                    conn.request('GET', f"/api/blob/{put_res['sha256']}", None, {'Host': local_endpoint.host_header(info['port'])})
                    blob_resp = conn.getresponse()
                    self.assertEqual(blob_resp.status, 200)
                    self.assertEqual(blob_resp.read(), png)
                    conn.close()

                    # Jump to Figma node & place canvas overlay via live daemon WS
                    headers = {
                        'Host': local_endpoint.host_header(info['port']),
                        'Authorization': 'Bearer ' + info['token'],
                        'Content-Type': 'application/json',
                    }
                    conn = local_endpoint.connect(info['port'])
                    conn.request('POST', '/api/jump', json.dumps({'node_id': '10:21'}).encode('utf-8'), headers)
                    jump_res = json.loads(conn.getresponse().read().decode('utf-8'))
                    conn.close()
                    self.assertTrue(jump_res['ok'])
                    self.assertEqual(jump_res['daemon']['result']['nodeId'], '10:21')

                    conn = local_endpoint.connect(info['port'])
                    conn.request('POST', '/api/overlay', json.dumps({'action': 'place', 'target_frame_id': '10:20'}).encode('utf-8'), headers)
                    overlay_res = json.loads(conn.getresponse().read().decode('utf-8'))
                    conn.close()
                    self.assertTrue(overlay_res['ok'])
                    self.assertEqual(len(dispatched_plans), 2)
                    self.assertTrue(all(p['kind'] == 'device-overlay' for p in dispatched_plans))

                    # Record waiver verdict and verify persisted JSON
                    conn = local_endpoint.connect(info['port'])
                    conn.request('POST', '/api/verdict', json.dumps({
                        'fingerprint': 'fp-color-1',
                        'status': 'approved',
                        'reason': 'Optical match confirmed',
                    }).encode('utf-8'), headers)
                    verdict_res = json.loads(conn.getresponse().read().decode('utf-8'))
                    conn.close()
                    self.assertEqual(verdict_res['verdict']['status'], 'approved')
                    self.assertIn('fp-color-1', design_device_diff.load_verdicts(ws))

                    # Generate & verify sign-off via daemon RPC
                    conn = local_endpoint.connect(info['port'])
                    conn.request('POST', '/api/signoff', json.dumps({'notes': 'Signed in studio'}).encode('utf-8'), headers)
                    receipt = json.loads(conn.getresponse().read().decode('utf-8'))
                    conn.close()
                    verified = ff_rpc.rpc_call(sock_path, 'diff.verify_signoff', {'receipt': receipt})
                    self.assertTrue(verified['verified'])

                    # Exercise remaining v2 daemon RPC handlers on live UDS socket
                    fplan = ff_rpc.rpc_call(sock_path, 'farm.plan', {
                        'manifest': {
                            'schema': schema_ids.ID['deviceMatrix'],
                            'targets': [{'id': 'ios-1', 'platform': 'ios', 'device': 'SIM-1'}],
                            'steps': [{'action': 'capture', 'checks': {}}],
                        }
                    })
                    self.assertEqual(fplan['run_count'], 1)
                    jres = ff_rpc.rpc_call(sock_path, 'journey.compile', {
                        'figma_doc': {'roots': [{'id': '10:20', 'type': 'FRAME', 'name': 'Home', 'children': []}]}
                    })
                    self.assertEqual(jres['schema'], schema_ids.ID['prototypeJourney'])
                    tprev = ff_rpc.rpc_call(sock_path, 'tokens.preview', {
                        'patch': {'tokens': {'color.primary': '#2563EB'}, 'changed_count': 1},
                        'formats': ['css'],
                    })
                    self.assertIn('css', tprev['artifacts'])
                finally:
                    studio.stop()
            finally:
                stop_plugin.set()
                p_thread.join(timeout=2)
                daemon_loop.call_soon_threadsafe(daemon_loop.stop)
                d_thread.join(timeout=5)


if __name__ == '__main__':
    unittest.main()
