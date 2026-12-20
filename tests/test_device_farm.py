"""Tests for multi-device verification farm and persistent loopback drivers."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import http.server
import json
from pathlib import Path
import socket
import socketserver
import struct
import sys
import tempfile
import threading
import time
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import blob_store
import device_farm
import local_endpoint
import schema_ids


def _make_png(width: int = 8, height: int = 8, rgba: tuple[int, int, int, int] = (20, 120, 220, 255)) -> bytes:
    row = b'\x00' + bytes(rgba) * width
    raw = zlib.compress(row * height)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack('!I', len(data)) + tag + data + struct.pack('!I', zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack('!IIBBBBB', width, height, 8, 6, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', raw) + chunk(b'IEND', b'')


class _ConcurrencyTracker:
    """Tracks overlapping in-flight mock server requests across concurrent runs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.in_flight = 0
        self.peak = 0

    @contextmanager
    def track(self):
        with self._lock:
            self.in_flight += 1
            if self.in_flight > self.peak:
                self.peak = self.in_flight
        try:
            yield
        finally:
            with self._lock:
                self.in_flight -= 1


def _sleep_tracked(delay_sec: float, tracker: _ConcurrencyTracker | None) -> None:
    if not delay_sec:
        return
    if tracker is not None:
        with tracker.track():
            time.sleep(delay_sec)
    else:
        time.sleep(delay_sec)


class _MockAndroidTcpServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True


def _start_android_mock_agent(
    png_bytes: bytes, *, delay_sec: float = 0.0, tracker: _ConcurrencyTracker | None = None
):
    calls: list[dict] = []
    b64 = base64.b64encode(png_bytes).decode('ascii')

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            line = self.rfile.readline(65536)
            if not line:
                return
            req = json.loads(line.decode('utf-8'))
            calls.append(req)
            _sleep_tracked(delay_sec, tracker)
            method = req.get('method')
            if method == 'snapshot':
                res = {
                    'result': {
                        'png_base64': b64,
                        'screen': [390, 844],
                        'keyboard_bounds': None,
                        'safe_area_insets': {'top': 24, 'bottom': 0, 'left': 0, 'right': 0},
                        'nodes': [
                            {
                                'testTag': 'cta.pay',
                                'class': 'androidx.compose.material3.Button',
                                'text': '결제하기',
                                'bounds': [20, 700, 370, 756],
                                'parent_bounds': [0, 0, 390, 844],
                                'clickable': True,
                                'computed_style': {'fontSizePx': 16, 'colorHex': '#FFFFFF', 'backgroundColor': '#2563EB'},
                            }
                        ],
                    }
                }
            else:
                res = {'result': {'ok': True, 'method': method, 'params': req.get('params')}}
            self.wfile.write((json.dumps(res) + '\n').encode('utf-8'))
            self.wfile.flush()

    server = _MockAndroidTcpServer((local_endpoint.BIND_HOST, 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, calls


def _start_ios_mock_runner(
    png_bytes: bytes, *, delay_sec: float = 0.0, tracker: _ConcurrencyTracker | None = None
):
    calls: list[dict] = []
    b64 = base64.b64encode(png_bytes).decode('ascii')

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == '/state':
                _sleep_tracked(delay_sec, tracker)
                body = json.dumps({
                    'png_base64': b64,
                    'screen': [390, 844],
                    'keyboard_bounds': None,
                    'safe_area_insets': {'top': 47, 'bottom': 34, 'left': 0, 'right': 0},
                    'nodes': [
                        {
                            'accessibilityIdentifier': 'cta.pay',
                            'elementType': 'SwiftUI.Button',
                            'text': '결제하기',
                            'frame': {'x': 20, 'y': 700, 'width': 350, 'height': 54},
                            'hittable': True,
                            'computed_style': {'fontSizePx': 16, 'colorHex': '#FFFFFF', 'backgroundColor': '#2563EB'},
                        }
                    ],
                }).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get('Content-Length') or '0')
            payload = json.loads(self.rfile.read(length).decode('utf-8')) if length else {}
            calls.append(payload)
            body = json.dumps({'ok': True, 'action': payload.get('action')}).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = local_endpoint.LoopbackHTTPServer((local_endpoint.BIND_HOST, 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, calls


def _start_cdp_mock_server(
    png_bytes: bytes, *, delay_sec: float = 0.0, tracker: _ConcurrencyTracker | None = None
):
    calls: list[dict] = []
    b64 = base64.b64encode(png_bytes).decode('ascii')

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            sock = self.request
            buf = bytearray()
            while b'\r\n\r\n' not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    return
                buf.extend(chunk)
            header_end = buf.find(b'\r\n\r\n') + 4
            headers = buf[:header_end].decode('ascii', errors='replace')
            ws_key = ''
            for line in headers.split('\r\n'):
                if line.lower().startswith('sec-websocket-key:'):
                    ws_key = line.split(':', 1)[1].strip()
            accept = base64.b64encode(
                hashlib.sha1((ws_key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode('ascii')).digest()
            ).decode('ascii')
            sock.sendall(
                (
                    'HTTP/1.1 101 Switching Protocols\r\n'
                    'Upgrade: websocket\r\n'
                    'Connection: Upgrade\r\n'
                    f'Sec-WebSocket-Accept: {accept}\r\n\r\n'
                ).encode('ascii')
            )
            prebuf = bytearray(buf[header_end:])

            def recv_n(n):
                while len(prebuf) < n:
                    c = sock.recv(4096)
                    if not c:
                        raise EOFError
                    prebuf.extend(c)
                out = bytes(prebuf[:n])
                del prebuf[:n]
                return out

            while True:
                try:
                    head = recv_n(2)
                except EOFError:
                    return
                opcode = head[0] & 0x0F
                masked = bool(head[1] & 0x80)
                length = head[1] & 0x7F
                if length == 126:
                    length = struct.unpack('!H', recv_n(2))[0]
                elif length == 127:
                    length = struct.unpack('!Q', recv_n(8))[0]
                mask = recv_n(4) if masked else b'\x00\x00\x00\x00'
                raw = recv_n(length)
                payload = bytes(b ^ mask[i & 3] for i, b in enumerate(raw))
                if opcode == 0x8:
                    return
                req = json.loads(payload.decode('utf-8'))
                calls.append(req)
                _sleep_tracked(delay_sec, tracker)
                method = req.get('method')
                if method == 'Runtime.evaluate':
                    result = {
                        'result': {
                            'value': [
                                {
                                    'tagName': 'BUTTON',
                                    'testId': 'cta.pay',
                                    'text': '결제하기',
                                    'rect': {'x': 20, 'y': 700, 'width': 350, 'height': 50},
                                    'computedStyle': {'fontSize': 16, 'color': '#FFFFFF', 'backgroundColor': '#2563EB'},
                                }
                            ]
                        }
                    }
                elif method == 'Page.captureScreenshot':
                    result = {'data': b64}
                else:
                    result = {'ok': True}
                resp = json.dumps({'id': req['id'], 'result': result}).encode('utf-8')
                frame = bytearray([0x81])
                if len(resp) < 126:
                    frame.append(len(resp))
                else:
                    frame.append(126)
                    frame.extend(struct.pack('!H', len(resp)))
                frame.extend(resp)
                sock.sendall(bytes(frame))

    server = _MockAndroidTcpServer((local_endpoint.BIND_HOST, 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, calls


class DeviceFarmTest(unittest.TestCase):
    def test_snapshot_boot_command_and_validation(self):
        argv = device_farm.android_snapshot_boot_command('Pixel_8_Pro', 'clean_warm_v2', emulator_bin='emulator')
        self.assertEqual(argv, ['emulator', '-avd', 'Pixel_8_Pro', '-snapshot', 'clean_warm_v2', '-no-boot-anim', '-no-audio'])
        with self.assertRaises(ValueError):
            device_farm.android_snapshot_boot_command('Pixel_8', '../bad snap!')

    def test_approval_gate_and_concurrent_persistent_drivers_across_all_platforms(self):
        png = _make_png(390, 844)
        tracker = _ConcurrencyTracker()
        android_srv, _, android_calls = _start_android_mock_agent(png, delay_sec=0.05, tracker=tracker)
        ios_srv, _, ios_calls = _start_ios_mock_runner(png, delay_sec=0.05, tracker=tracker)
        cdp_srv, _, cdp_calls = _start_cdp_mock_server(png, delay_sec=0.05, tracker=tracker)
        try:
            manifest = {
                'schema': schema_ids.ID['deviceMatrix'],
                'name': 'Checkout Smoke Matrix',
                'targets': [
                    {
                        'id': 'android-pixel',
                        'platform': 'android',
                        'device': 'emulator-5554',
                        'agent_port': android_srv.server_address[1],
                        'app': {'package': 'com.example.shop', 'activity': '.MainActivity'},
                    },
                    {
                        'id': 'ios-iphone16',
                        'platform': 'ios',
                        'device': 'SIM-UDID-1',
                        'agent_port': ios_srv.server_address[1],
                        'app': {'bundle_id': 'com.example.shop'},
                    },
                    {
                        'id': 'web-mobile',
                        'platform': 'web',
                        'device': 'chromium-390',
                        'cdp_port': cdp_srv.server_address[1],
                        'viewport': [390, 844],
                    },
                ],
                'axes': {
                    'themes': ['light', 'dark'],
                },
                'steps': [
                    {'action': 'launch', 'checks': {'expect_text': ['결제하기'], 'expect_id': ['cta.pay'], 'check_touch_targets': True}},
                    {'action': 'tap', 'target': {'id': 'cta.pay'}, 'checks': {'expect_text': ['결제하기']}},
                ],
            }
            plan = device_farm.plan_matrix(manifest)
            self.assertEqual(plan['run_count'], 6)

            with tempfile.TemporaryDirectory() as ws:
                blocked = device_farm.run_matrix_sync(ws, manifest, approval_sha256='wrong-digest')
                self.assertEqual(blocked['status'], 'approval-required')
                self.assertEqual(blocked['execution'], 'blocked')
                self.assertEqual(len(android_calls), 0)

                started = time.monotonic()
                report = device_farm.run_matrix_sync(
                    ws,
                    manifest,
                    approval_sha256=plan['approval_sha256'],
                    max_parallel=6,
                )
                elapsed = time.monotonic() - started
                self.assertEqual(report['status'], 'passed')
                self.assertEqual(report['run_count'], 6)
                self.assertEqual(report['failed_runs'], 0)
                # Verify real multi-run overlap and relative speedup instead of a CI-fragile absolute cutoff.
                sum_run_ms = sum(run['elapsed_ms'] for run in report['runs'])
                self.assertGreaterEqual(tracker.peak, 3)
                self.assertLess(report['elapsed_ms'], sum_run_ms * 0.65)
                self.assertLess(elapsed, 5.0)

                # Verify screenshots were deduplicated and persisted inside blob_store.
                stat = blob_store.stat_store(ws)
                self.assertEqual(stat['blobs'], 1)
                expected_sha = hashlib.sha256(png).hexdigest()
                for run in report['runs']:
                    for step in run['steps']:
                        self.assertEqual(step['screenshot_sha256'], expected_sha)
                        self.assertEqual(step['tree_status'], 'observed')

                # Dark theme runs restored to light theme in close().
                restores = [c for c in android_calls if c.get('method') == 'action' and c.get('params', {}).get('action') == 'toggle_theme' and c['params'].get('theme') == 'light']
                self.assertGreaterEqual(len(restores), 2)
                self.assertGreaterEqual(len(ios_calls), 4)
                self.assertGreaterEqual(len(cdp_calls), 4)
        finally:
            android_srv.shutdown()
            android_srv.server_close()
            ios_srv.shutdown()
            ios_srv.server_close()
            cdp_srv.shutdown()
            cdp_srv.server_close()

    def test_axis_restores_on_step_failure_and_reports_a11y_issues(self):
        actions_seen: list[tuple[str, dict]] = []
        png = _make_png(390, 844)

        class FakeDriver(device_farm.BaseDeviceDriver):
            driver_mode = 'mock-driver'

            def perform(self, action, step, current_nodes):
                actions_seen.append((action, dict(step)))
                if action == 'set_font_scale':
                    self._restorers.append(lambda: actions_seen.append(('restore_font_scale', {'font_scale': 1.0})))
                if action == 'tap' and step.get('coords') == [1, 1]:
                    raise RuntimeError('simulated step boom')
                return {'action': action}

            def observe(self):
                return {
                    'nodes': [
                        {
                            'id': 'tiny_btn', 'text': 'Go', 'bounds': [20, 720, 44, 744],
                            'parent_bounds': [0, 0, 390, 844], 'clickable': True,
                        }
                    ],
                    'png': png,
                    'screen': (390, 844),
                    'keyboard_bounds': [0, 700, 390, 844],
                    'safe_area_insets': {'top': 0, 'bottom': 0, 'left': 0, 'right': 0},
                }

        fail_manifest = {
            'schema': schema_ids.ID['deviceMatrix'],
            'targets': [{'id': 'ios-small', 'platform': 'ios', 'device': 'SIM-1'}],
            'axes': {'font_scales': [1.4]},
            'steps': [{'action': 'tap', 'coords': [1, 1], 'checks': {}}],
        }
        plan_fail = device_farm.plan_matrix(fail_manifest)
        with tempfile.TemporaryDirectory() as ws:
            with self.assertRaisesRegex(RuntimeError, 'simulated step boom'):
                device_farm.run_matrix_sync(ws, fail_manifest, approval_sha256=plan_fail['approval_sha256'],
                                         driver_factory=lambda _t: FakeDriver(_t))
            self.assertIn(('restore_font_scale', {'font_scale': 1.0}), actions_seen)

        a11y_manifest = {
            'schema': schema_ids.ID['deviceMatrix'],
            'targets': [{'id': 'ios-a11y', 'platform': 'ios', 'device': 'SIM-1'}],
            'steps': [{'action': 'capture', 'checks': {'check_touch_targets': True, 'check_keyboard_occlusion': True}}],
        }
        plan_a11y = device_farm.plan_matrix(a11y_manifest)
        with tempfile.TemporaryDirectory() as ws:
            rep = device_farm.run_matrix_sync(ws, a11y_manifest, approval_sha256=plan_a11y['approval_sha256'],
                                             driver_factory=lambda _t: FakeDriver(_t))
            self.assertEqual(rep['status'], 'failed')
            self.assertEqual(rep['runs'][0]['steps'][0]['failures'], ['keyboard-occlusion', 'small-touch-target'])
            self.assertEqual(rep['execution_state'], 'executed-failed')
            self.assertEqual(rep['exit_code'], 1)
            self.assertEqual(rep['runs'][0]['steps'][0]['capture_status'], 'observed')
            self.assertEqual(rep['runs'][0]['steps'][0]['structure_status'], 'observed')

    def test_cdp_fallback_iife_separate_statuses_and_require_executed_cli(self):
        png = _make_png(390, 844)
        driver = device_farm.WebViewCdpDriver({'id': 'web-1', 'platform': 'web', 'device': 'chromium', 'cdp_port': 9222, 'density': 1.0})
        seen_exprs: list[str] = []

        def fake_cdp(method, params=None):
            if method == 'Runtime.evaluate':
                expr = (params or {}).get('expression', '')
                seen_exprs.append(expr)
                return {
                    'result': {
                        'value': [
                            {'tag': 'button', 'id': 'btn-ok', 'text': 'OK', 'rect': [10, 20, 120, 64], 'clickable': True, 'visible': True}
                        ]
                    }
                }
            if method == 'Page.captureScreenshot':
                import base64
                return {'data': base64.b64encode(png).decode('ascii')}
            return {}

        driver._cdp_call = fake_cdp
        obs = driver.observe()
        self.assertTrue(len(seen_exprs) == 1)
        self.assertIn('__figmaFlowDomSnapshot', seen_exprs[0])
        self.assertIn('querySelectorAll', seen_exprs[0])
        self.assertEqual(len(obs['nodes']), 1)

        manifest = {
            'schema': schema_ids.ID['deviceMatrix'],
            'targets': [{'id': 'ios-1', 'platform': 'ios', 'device': 'SIM-1'}],
            'steps': [{'action': 'capture', 'checks': {}}],
        }
        import json
        with tempfile.TemporaryDirectory() as td:
            mpath = Path(td) / 'matrix.json'
            ws = Path(td) / 'ws'
            ws.mkdir()
            mpath.write_text(json.dumps(manifest), encoding='utf-8')
            rep = device_farm.run_matrix_sync(ws, manifest, approval_sha256=None)
            self.assertEqual(rep['execution_state'], 'blocked-approval-required')
            self.assertIn('exit_code', rep)
            # Without --require-executed, approval-required exits 0; with it, non-zero
            self.assertEqual(device_farm.main(['run', '--workspace', str(ws), '--manifest', str(mpath)]), 0)
            self.assertNotEqual(device_farm.main(['run', '--workspace', str(ws), '--manifest', str(mpath), '--require-executed']), 0)


if __name__ == '__main__':
    unittest.main()
