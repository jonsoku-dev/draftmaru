"""Tests for multi-device verification farm and persistent loopback drivers."""
from __future__ import annotations

import base64
from contextlib import contextmanager
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import http.server
import io
import itertools
import json
import os
from pathlib import Path
import re
import shlex
import signal
import socketserver
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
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


def _tap_counter(taps: int) -> dict:
    box = {'x': 20, 'y': 100, 'width': 40, 'height': 20}
    return {'text': f'{taps} taps', 'frame': box, 'rect': box, 'bounds': [20, 100, 60, 120]}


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
                            },
                            _tap_counter(sum((call.get('params') or {}).get('action') == 'tap' for call in calls)),
                        ],
                    }
                }
            else:
                res = {'result': {'ok': True, 'method': method, 'params': req.get('params')}}
            self.wfile.write((json.dumps(res) + '\n').encode('utf-8'))
            self.wfile.flush()

    server = _MockAndroidTcpServer((local_endpoint.BIND_HOST, 0), Handler)
    thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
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
                        },
                        _tap_counter(sum(call.get('action') == 'tap' for call in calls)),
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
    thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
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
                if method == 'Runtime.evaluate' and 'responseStatus' in req['params']['expression']:
                    result = {'result': {'value': [1, None]}}
                elif method == 'Runtime.evaluate':
                    result = {
                        'result': {
                            'value': [
                                _tap_counter(sum(call['method'] == 'Input.dispatchMouseEvent' for call in calls)),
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
    thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    return server, thread, calls


class DeviceFarmTest(unittest.TestCase):
    def test_approval_gate_and_concurrent_persistent_drivers_across_all_platforms(self):
        png = _make_png(390, 844)
        tracker = _ConcurrencyTracker()
        emulator = _Command(png, replies={'shell cmd uimode night': b'Night mode: yes'})
        simulator = _Command(png, replies={'ui SIM-UDID-1 appearance': b'dark'})
        android_srv, _, android_calls = _start_android_mock_agent(png, delay_sec=0.05, tracker=tracker)
        ios_srv, _, ios_calls = _start_ios_mock_runner(png, delay_sec=0.05, tracker=tracker)
        cdp_srv, _, cdp_calls = _start_cdp_mock_server(png, delay_sec=0.05, tracker=tracker)
        self.enterContext(patch.object(device_farm.WebViewCdpDriver, '_wait_page', return_value='complete'))  # The mock page sends no events.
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
                        'density': 1,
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
                        'app': {'url': 'http://127.0.0.1/shop'},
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
                    driver_factory=lambda target: (
                        device_farm.WebViewCdpDriver(target) if target['platform'] == 'web'
                        else device_farm.IosPersistentDriver(target, command=simulator) if target['platform'] == 'ios'
                        else device_farm.AndroidPersistentDriver(target, runner=emulator)),
                )
                elapsed = time.monotonic() - started
                self.assertEqual(report['status'], 'passed')
                self.assertEqual(report['run_count'], 6)
                self.assertEqual(report['failed_runs'], 0)
                # The servers saw runs at the same time. A comparison of times would depend on the load of the computer.
                self.assertGreaterEqual(tracker.peak, 3)
                self.assertLess(elapsed, 5.0)

                # Verify screenshots were deduplicated and persisted inside blob_store.
                stat = blob_store.stat_store(ws)
                self.assertEqual(stat['blobs'], 1)
                expected_sha = hashlib.sha256(png).hexdigest()
                for run in report['runs']:
                    for step in run['steps']:
                        self.assertEqual(step['screenshot_sha256'], expected_sha)
                        self.assertEqual(step['tree_status'], 'observed')

                # Both runs give the device back the dark theme of its user.
                self.assertEqual([call for call in emulator.calls if call[-1] == 'yes'], [['shell', 'cmd', 'uimode', 'night', 'yes']] * 2)
                self.assertEqual([call for call in simulator.calls if call[-1] == 'dark'], [['ui', 'SIM-UDID-1', 'appearance', 'dark']] * 2)
                chosen = [c['params'] for c in android_calls if c.get('params', {}).get('theme') == 'dark']
                self.assertEqual(chosen, [{'action': 'toggle_theme', 'theme': 'dark'}])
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
                if 'responseStatus' in expr:
                    return {'result': {'value': [1, None]}}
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
        self.assertEqual(len(seen_exprs), 2)  # The page, and its HTTP status.
        self.assertIn('__draftmaruDomSnapshot', seen_exprs[0])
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


def _manifest(**changes):
    return {'schema': schema_ids.ID['deviceMatrix'], 'targets': [{'platform': 'android', 'device': 'emulator-5554'}],
            'steps': [{'action': 'capture'}], **changes}


class ManifestTests(unittest.TestCase):
    def test_manifest_that_cannot_run_is_refused_before_approval(self):
        target = {'platform': 'android'}
        cases = [(value, message) for message, values in {
            'must be an object': ([],),
            'Invalid device matrix schema': (_manifest(schema='other'),),
            'at least one target': (_manifest(targets=[]),),
            'Target 0 must be an object': (_manifest(targets=['x']),),
            'axes must be an object': (_manifest(axes=[]),),
            'Unsupported matrix axes: orientations': (_manifest(axes={'orientations': ['landscape']}),),
            'only light or dark': (_manifest(axes={'themes': ['blue']}),),
            'Invalid font_scale': (_manifest(axes={'font_scales': [True]}),),
            'axes.font_scales must be a list': (_manifest(axes={'font_scales': 1.3}), _manifest(axes={'font_scales': 'large'})),
            'axes.locales contains unsupported': (_manifest(axes={'locales': ['../ko']}),),
            'runs exceed limit': (_manifest(targets=[target] * 17, axes={'themes': ['light', 'dark']}),),
            'at least one step': (_manifest(steps=[]),),
            'steps exceed maximum': (_manifest(steps=[{}] * 129),),
        }.items() for value in values]
        cases += [(_manifest(targets=[{**target, **change}]), message) for change, message in (
            ({'platform': ''}, 'platform must be a non-empty'), ({'platform': 'tv'}, 'Unsupported device target platform'),
            ({'id': 'a b'}, 'id contains unsupported'), ({'agent_port': 80}, 'agent_port must be'), ({'cdp_port': 80}, 'cdp_port must be'),
            ({'snapshot': '../x'}, 'snapshot contains'), ({'density': 0}, 'density must be positive'), ({'viewport': [390]}, 'viewport must be'),
            ({'chrome_masks': {}}, 'chrome_masks must be a list'), ({'safe_area_insets': []}, 'safe_area_insets must be'),
            ({'framework': 'cobol'}, 'Unsupported framework'), ({'app': []}, 'app must be an object'))]
        cases += [(_manifest(steps=[step]), message) for step, message in (
            ('x', 'must be an object'), ({'action': 'fly'}, 'Unsupported device action'), ({'action': 'open_url', 'url': 'shop'}, 'valid URL scheme'),
            ({'action': 'input_text'}, 'text required'), ({'checks': []}, 'checks must be'),
            ({'checks': {'expect_texts': ['Pay']}}, r'steps\[0\].checks has unknown keys: expect_texts'),
            ({'checks': {'expect_text': 'Pay'}}, r'checks.expect_text must be a list'), ({'checks': {'expect_id': ['']}}, r'checks.expect_id must be a list'),
            ({'checks': {'allow_small_targets': [7]}}, r'checks.allow_small_targets must be a list'), ({'wait_sec': -1}, 'wait_sec must be'))]
        for manifest, message in cases:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                device_farm.plan_matrix(manifest)

    def test_a_launch_that_would_open_nothing_is_refused_before_approval(self):
        launch, page = {'action': 'launch'}, 'http://127.0.0.1/shop'
        for platform, key in (('ios', 'bundle_id'), ('android', 'package'), ('web', 'url')):
            with self.subTest(platform):
                with self.assertRaisesRegex(ValueError, f'The step launch would open nothing on {platform}-0. Name its app.{key}'):
                    device_farm.plan_matrix(_manifest(targets=[{'platform': platform}], steps=[{'action': 'capture'}, launch]))
                device_farm.plan_matrix(_manifest(targets=[{'platform': platform, 'app': {key: page}}], steps=[launch]))
        for target, step in (({'platform': 'ios', 'agent_port': 8200}, launch), ({'platform': 'android', 'agent_port': 8200}, launch),
                             ({'platform': 'web'}, {**launch, 'url': page}), ({'platform': 'ios'}, {'action': 'capture'})):
            with self.subTest(target=target, step=step):
                device_farm.plan_matrix(_manifest(targets=[target], steps=[step]))

    def test_every_check_that_a_step_reads_is_accepted(self):
        checks = {'expect_text': ['Pay'], 'expect_id': [], 'forbid_text': ['Error'], 'require_tree': True, 'check_offscreen': True,
                  'check_clipping': True, 'check_overlap': True, 'allow_ellipsis': ['Pay...'], 'edge_tolerance_px': 1, 'clip_tolerance_px': None,
                  'overlap_tolerance_px': 0.5, 'check_touch_targets': True, 'min_touch_target_pt': 40, 'allow_small_targets': [''], 'platform': 'ios',
                  'check_keyboard_occlusion': True, 'keyboard_height_px': 300, 'protected_ids': ['pay'], 'check_safe_area': True,
                  'safe_area_insets': {'top': 4}, 'allow_unsafe_area': ['pay']}
        self.assertEqual(device_farm.plan_matrix(_manifest(steps=[{'checks': checks}]))['steps'][0]['checks'], checks)

    def test_a_check_with_a_value_that_checks_nothing_is_refused(self):
        for checks, message in (({'expect_text': ['']}, 'expect_text must be a list of non-empty strings'), ({'forbid_text': 'Error'}, 'forbid_text must be a list'),
                                ({'page_status': '404'}, 'page_status must be an HTTP status number')):
            with self.subTest(checks), self.assertRaisesRegex(ValueError, message):
                device_farm.plan_matrix(_manifest(steps=[{'checks': checks}]))

    def test_another_device_needs_a_new_approval(self):
        for target, change in (({'platform': 'android', 'device': 'Pixel'}, {'serial': 'PHONE'}), ({'platform': 'ios', 'device': 'iPhone'}, {'udid': 'PHONE'}),
                               ({'platform': 'ios', 'device': 'iPhone'}, {'agent_port': 8200}), ({'platform': 'web'}, {'cdp_port': 9333}),
                               ({'platform': 'web', 'cdp_port': 9222}, {'ws_path': '/devtools/page/2'})):
            with self.subTest(change):
                first, second = (device_farm.plan_matrix(_manifest(targets=[row]))['approval_sha256'] for row in (target, {**target, **change}))
                self.assertNotEqual(first, second)

    def test_every_axis_value_becomes_a_named_run(self):
        plan = device_farm.plan_matrix(_manifest(
            targets=[{'platform': 'Web', 'snapshot': 'clean', 'viewport': [390, 844], 'safe_area_insets': {'top': 4}}],
            axes={'themes': ['dark'], 'font_scales': [1, 1.3], 'locales': ['ko-KR']}, steps=[{'action': 'open_url', 'url': 'shop://home'}]))
        self.assertEqual([run['run_id'] for run in plan['runs']],
                         ['web-0/font_scale=1,locale=ko-KR,theme=dark', 'web-0/font_scale=1.3,locale=ko-KR,theme=dark'])
        self.assertEqual({key: plan['runs'][0]['target'][key] for key in ('platform', 'device', 'snapshot', 'viewport')},
                         {'platform': 'web', 'device': 'web-0', 'snapshot': 'clean', 'viewport': [390, 844]})


class _Command:
    """Answers adb and simctl the way a device does and keeps every call."""

    def __init__(self, png, **answers):
        self.png, self.answers, self.calls = png, answers, []

    def __call__(self, command, **_options):
        if 'screenshot' in command:
            # simctl writes the picture to its last argument, also when that is "-".
            Path(command[-1]).write_bytes(self.png)
            return subprocess.CompletedProcess(command, 0, b'', b'')
        words = command[2:] if command[0] == 'xcrun' else command[3:]
        if words[0] == 'shell':
            words = ['shell', *shlex.split(words[1])]
        self.calls.append(words)
        text = ' '.join(words)
        if 'screencap' in text:
            return subprocess.CompletedProcess(command, 0, self.png, b'')
        for start, answer in self.answers.get('replies', {}).items():
            if text == start:
                return subprocess.CompletedProcess(command, 0, answer, b'')
        failed = self.answers.get('fail') in words
        return subprocess.CompletedProcess(command, int(failed), b'', b'device offline' if failed else b'')


HIERARCHY = b'''<hierarchy><node package="com.example.shop" class="android.widget.Button" text="Pay" resource-id="com.example.shop:id/pay"
 bounds="[0,0][100,60]" clickable="true" enabled="true" visible-to-user="true"/></hierarchy>'''


def _run(manifest, factory, **options):
    return device_farm.run_matrix_sync(None, manifest, approval_sha256=device_farm.plan_matrix(manifest)['approval_sha256'],
                                       driver_factory=factory, **options)


class MatrixRunTests(unittest.TestCase):
    PNG = _make_png()

    def test_runs_of_one_device_do_not_change_its_settings_under_each_other(self):
        night = {'emulator-5554': 'no', 'emulator-5556': 'no'}
        both_busy = threading.Barrier(2, timeout=5)

        def adb(command, **_options):
            serial, text = command[2], command[-1]
            if text.startswith('cmd uimode night'):
                chosen = text.split()[-1]
                if chosen in ('yes', 'no'):
                    night[serial] = chosen
                return subprocess.CompletedProcess(command, 0, f'Night mode: {night[serial]}'.encode(), b'')
            if 'uiautomator' in command:
                both_busy.wait()  # Breaks unless the two devices run at the same time.
                return subprocess.CompletedProcess(command, 0, HIERARCHY.replace(b'"Pay"', f'"night {night[serial]}"'.encode()), b'')
            return subprocess.CompletedProcess(command, 0, self.PNG, b'')
        report = _run(_manifest(targets=[{'id': name, 'platform': 'android', 'serial': serial, 'app': {'package': 'com.example.shop'}}
                                         for name, serial in (('a', 'emulator-5554'), ('b', 'emulator-5556'))],
                                axes={'themes': ['light', 'dark']}, steps=[{'action': 'capture', 'wait_sec': 0.05}]),
                      lambda target: device_farm.AndroidPersistentDriver(target, runner=adb))
        self.assertEqual({run['run_id']: run['steps'][0]['nodes'][0]['text'] for run in report['runs']},
                         {'a/theme=light': 'night no', 'a/theme=dark': 'night yes', 'b/theme=light': 'night no', 'b/theme=dark': 'night yes'})
        self.assertEqual(night, {'emulator-5554': 'no', 'emulator-5556': 'no'})


    def test_the_first_step_finds_its_target_on_the_screen(self):
        def tap(target, app={'package': 'com.example.shop'}):
            command = _Command(self.PNG, replies={'exec-out uiautomator dump /dev/tty': HIERARCHY})
            _run(_manifest(targets=[{'platform': 'android', 'app': app}], steps=[{'action': 'tap', 'target': target}]),
                 lambda row: device_farm.AndroidPersistentDriver(row, runner=command))
            return [call for call in command.calls if 'input' in call]
        self.assertEqual(tap({'id': 'pay'}), [['shell', 'input', 'tap', '50', '30']])
        for target, app in (({'id': 'refund'}, {'package': 'com.example.shop'}), ({'id': 'refund'}, {})):
            with self.subTest(app=app), self.assertRaisesRegex(RuntimeError, "^android-0: ValueError: Target element not found: {'id': 'refund'}"):
                tap(target, app)
        web = device_farm.WebViewCdpDriver({'cdp_port': 9222})
        with self.assertRaisesRegex(ValueError, "not found: {'id': 'refund'}"):
            web.perform('tap', {'target': {'id': 'refund'}}, None)


    def test_an_app_that_is_not_on_the_screen_does_not_pass(self):
        home = HIERARCHY.replace(b'com.example.shop', b'com.android.launcher3')
        command = _Command(self.PNG, replies={'exec-out uiautomator dump /dev/tty': home})
        report = _run(_manifest(targets=[{'platform': 'android', 'app': {'package': 'com.example.shop', 'activity': '.Main'}}],
                                steps=[{'action': 'launch'}, {'action': 'capture'}, {'action': 'back'}, {'action': 'capture', 'checks': {'require_tree': False}}]),
                      lambda target: device_farm.AndroidPersistentDriver(target, runner=command))
        self.assertEqual((report['status'], [(step['failures'], [item['code'] for item in step['unobserved']]) for step in report['runs'][0]['steps']]),
                         ('failed', [(['app-not-visible'], ['view-tree'])] * 2 + [([], ['touch-effect', 'view-tree']), ([], [])]))
        # A step that needs no view tree can end on the home screen, but not one that opens the app.
        look = {'checks': {'require_tree': False}}
        for step in ({'action': 'launch'}, {'action': 'open_url', 'url': 'shop://home'}):
            with self.subTest(step):
                report = _run(_manifest(targets=[{'platform': 'android', 'app': {'package': 'com.example.shop'}}], steps=[{**step, **look}]),
                              lambda target: device_farm.AndroidPersistentDriver(target, runner=command))
                self.assertEqual((report['status'], report['exit_code'], report['runs'][0]['steps'][0]['failures']), ('failed', 1, ['app-not-visible']))

    def test_an_ios_app_that_crashed_does_not_pass(self):
        running = b'PID\tStatus\tLabel\n77\t0\tUIKitApplication:com.example.shop[fecf][rb-legacy]\n'
        for services, checks, expected in ((running, {}, ('unverified', [], ['view-tree'])), (running, {'require_tree': False}, ('passed', [], [])),
                                           (b'PID\tStatus\tLabel\n', {'require_tree': False}, ('failed', ['app-not-visible'], []))):
            with self.subTest(expected):
                command = _Command(self.PNG, replies={'spawn SIM-1 launchctl list': services})
                report = _run(_manifest(targets=[{'platform': 'ios', 'device': 'SIM-1', 'app': {'bundle_id': 'com.example.shop'}}],
                                        steps=[{'action': 'launch', 'checks': checks}]),
                              lambda target: device_farm.IosPersistentDriver(target, command=command))
                step, = report['runs'][0]['steps']
                self.assertEqual((report['status'], step['failures'], [item['code'] for item in step['unobserved']]), expected)

    def test_an_agent_without_a_view_tree_does_not_hide_an_app_that_stopped(self):
        look = [{'action': 'capture', 'checks': {'require_tree': False}}]
        picture = {'png_base64': base64.b64encode(self.PNG).decode(), 'nodes': None}

        class Ios(device_farm.IosPersistentDriver):
            def _http_json(self, method, path, body=None):
                return picture

        class Android(device_farm.AndroidPersistentDriver):
            def _rpc(self, method, params=None):
                return picture
        ios_list, android_list = 'spawn emulator-5554 launchctl list', 'shell ps -A -o NAME'
        gone, unknown, runs = ('failed', ['app-not-visible'], []), ('unverified', [], ['app']), ('passed', [], [])
        for driver, app, answers, expected in (
                (Ios, 'com.example.shop', {ios_list: b'PID\tStatus\tLabel\n'}, gone), (Ios, 'com.example.shop', {ios_list: b''}, unknown), (Ios, '', {}, unknown),
                (Ios, 'com.example.shop', {ios_list: b'PID\tStatus\tLabel\n7\t0\tUIKitApplication:com.example.shop[1]\n'}, runs),
                (Android, 'com.example.shop', {android_list: b'NAME\ncom.example.shopping\n'}, gone), (Android, 'com.example.shop', {}, unknown), (Android, '', {}, unknown),
                (Android, 'com.example.shop', {android_list: b'NAME\ninit\ncom.example.shop:push\n'}, runs)):
            with self.subTest(driver=driver.__name__, app=app, answers=answers):
                command = _Command(self.PNG, replies=answers)
                platform, option, key = ('ios', 'command', 'bundle_id') if driver is Ios else ('android', 'runner', 'package')
                target = {'platform': platform, 'device': 'emulator-5554', 'agent_port': 8200, 'app': {key: app} if app else {}}
                report = _run(_manifest(targets=[target], steps=look), lambda row: driver(row, **{option: command}))
                step, = report['runs'][0]['steps']
                self.assertEqual((report['status'], step['failures'], [item['code'] for item in step['unobserved']]), expected)
        # A device that cannot be asked, and an agent that does not say whether a keyboard is open.
        for driver, option in ((Ios, 'command'), (Android, 'runner')):
            seen = driver({'device': 'x', 'agent_port': 8200, 'app': {'bundle_id': 'a', 'package': 'a'}}, **{option: _Command(self.PNG, fail='launchctl' if driver is Ios else 'ps')}).observe()
            self.assertEqual((seen['app_gone'], seen['keyboard_bounds']), ('unknown', 'unknown'))

    def run_shop(self, *steps, replies=(), **target):
        command = _Command(_make_png(100, 120), replies={'exec-out uiautomator dump /dev/tty': HIERARCHY, **dict(replies)})
        report = _run(_manifest(targets=[{'platform': 'android', 'app': {'package': 'com.example.shop'}, **target}], steps=list(steps)),
                      lambda row: device_farm.AndroidPersistentDriver(row, runner=command))
        return report, [[item['code'] for item in step['unobserved']] for step in report['runs'][0]['steps']]

    def test_a_touch_needs_a_place_on_the_screen_and_an_effect(self):
        self.enterContext(patch.object(device_farm, '_TOUCH_ANSWER_SEC', 0))
        for steps in ([{'action': 'tap', 'coords': [100, 1]}], [{'action': 'launch'}, {'action': 'long_press', 'coords': [1, 900]}]):
            with self.subTest(steps), self.assertRaisesRegex(RuntimeError, 'is outside the screen of 100 x 120'):
                self.run_shop(*steps)
        report, lacks = self.run_shop({'action': 'tap', 'coords': [1, 1]}, {'action': 'capture'})
        self.assertEqual((report['status'], report['exit_code'], lacks), ('unverified', 3, [['touch-effect'], []]))
        for step in ({'action': 'scroll'}, {'action': 'swipe', 'from_coords': [50, 90], 'to_coords': [50, 10]}, {'action': 'back'}):
            with self.subTest(step):
                report, lacks = self.run_shop(step)
                self.assertEqual((report['status'], lacks), ('unverified', [['touch-effect']]))
        for action in ('scroll', 'swipe'):
            with self.subTest(action), self.assertRaisesRegex(RuntimeError, 'A touch at 9000, 9000 is outside the screen of 100 x 120'):
                self.run_shop({'action': action, 'from_coords': [9000, 9000], 'to_coords': [9000, 0]})

    def test_a_check_of_the_page_status_needs_a_page_of_a_web_server(self):
        report, lacks = self.run_shop({'action': 'capture', 'checks': {'page_status': 404}})
        self.assertEqual((report['status'], lacks), ('unverified', [['page-status']]))

    def test_a_touch_that_works_late_is_seen(self):
        looks = iter([HIERARCHY] * 3)
        command = _Command(_make_png(100, 120))

        def adb(argv, **options):
            if 'uiautomator' in argv:
                return subprocess.CompletedProcess(argv, 0, next(looks, HIERARCHY.replace(b'"Pay"', b'"Paid"')), b'')
            return command(argv, **options)
        report = _run(_manifest(targets=[{'platform': 'android', 'app': {'package': 'com.example.shop'}}], steps=[{'action': 'tap', 'target': {'id': 'pay'}}]),
                      lambda row: device_farm.AndroidPersistentDriver(row, runner=adb))
        self.assertEqual((report['status'], report['runs'][0]['steps'][0]['nodes'][0]['text']), ('passed', 'Paid'))

    def test_a_check_that_needs_a_fact_of_the_device_says_when_it_is_missing(self):
        checks = {'check_touch_targets': True, 'check_keyboard_occlusion': True, 'check_safe_area': True}
        report, lacks = self.run_shop({'action': 'capture', 'checks': checks})
        self.assertEqual((report['status'], lacks), ('unverified', [['density', 'keyboard', 'safe-area']]))
        known = {'shell wm density': b'Physical density: 440\nOverride density: 160\n', 'shell dumpsys input_method': b'  mInputShown=false\n'}
        report, lacks = self.run_shop({'action': 'capture', 'checks': checks}, replies=known, safe_area_insets={'top': 1})
        self.assertEqual((lacks, report['runs'][0]['density']), ([[]], 1.0))
        # 100 x 60 pixels are too small only on a dense screen.
        dense = {**known, 'shell wm density': b'Physical density: 480\n'}
        report, _ = self.run_shop({'action': 'capture', 'checks': {'check_touch_targets': True}}, replies=dense)
        self.assertEqual(report['runs'][0]['steps'][0]['failures'], ['small-touch-target'])

    def test_a_page_that_answers_with_an_error_does_not_pass(self):
        shot = base64.b64encode(self.PNG).decode()

        def web(status, opened=()):
            def answer(method, params=None):
                if method == 'Page.captureScreenshot':
                    return {'data': shot}
                if method == 'Page.navigate':
                    return dict(opened)
                value = [1, status] if 'responseStatus' in str(params) else [{'text': 'Sorry', 'rect': [0, 0, 8, 8]}]
                return {'result': {'value': value}}

            def factory(target):
                driver = device_farm.WebViewCdpDriver(target)
                driver._cdp_call, driver._wait_page = answer, lambda: 'complete'
                return driver
            return factory
        for status, checks, expected in (
                (200, {}, ('passed', 0, [], [])), (None, {}, ('passed', 0, [], [])), (404, {}, ('failed', 1, ['page-error:404'], [])),
                (500, {}, ('failed', 1, ['page-error:500'], [])), ('no-page', {}, ('failed', 1, ['page-error:no-page'], [])),
                (404, {'page_status': 404}, ('passed', 0, [], [])), (200, {'page_status': 404}, ('failed', 1, ['page-error:200'], [])),
                (None, {'page_status': 404}, ('unverified', 3, [], ['page-status'])),
                (0, {}, ('unverified', 3, [], ['page-status']))):
            with self.subTest(status=status, checks=checks):
                report = _run(_manifest(targets=[{'platform': 'web', 'cdp_port': 9222}], steps=[{'action': 'capture', 'checks': checks}]), web(status))
                step, = report['runs'][0]['steps']
                self.assertEqual((report['status'], report['exit_code'], step['failures'], [item['code'] for item in step['unobserved']]), expected)
        report = _run(_manifest(targets=[{'platform': 'web', 'cdp_port': 9222}], steps=[{'action': 'open_url', 'url': 'http://127.0.0.1/file.zip'}]),
                      web(200, {'errorText': 'net::ERR_ABORTED'}))
        self.assertEqual((report['status'], report['runs'][0]['steps'][0]['unobserved'][0]['code']), ('unverified', 'page'))


    def test_a_device_that_cannot_be_reached_does_not_discard_the_others(self):
        def factory(target):
            if target['id'] == 'gone':
                raise ConnectionRefusedError(61, 'Connection refused')
            return device_farm.AndroidPersistentDriver(target, runner=_Command(self.PNG))
        targets = [{'id': name, 'platform': 'android'} for name in ('gone', 'here')]
        report = _run(_manifest(targets=targets), factory)
        gone, here = report['runs']
        self.assertEqual((report['status'], report['exit_code'], report['failed_runs']), ('failed', 1, 1))
        self.assertEqual((gone['run_id'], gone['status'], gone['steps']), ('gone', 'failed', []))
        self.assertIn('Connection refused', gone['error'])
        # Without the name of the app nobody knows which window is its own.
        self.assertEqual((here['run_id'], here['status'], [item['code'] for item in here['steps'][0]['unobserved']]), ('here', 'unverified', ['view-tree']))
        report = _run(_manifest(targets=targets[1:]), factory)
        self.assertEqual((report['status'], report['execution_state'], report['exit_code'], report['failed_runs'], report['unverified_runs']),
                         ('unverified', 'executed-unverified', 3, 0, 1))
        with self.assertRaisesRegex(RuntimeError, 'gone: .*Connection refused'):
            _run(_manifest(targets=targets[:1]), factory)


class CommandDriverTests(unittest.TestCase):
    PNG = _make_png()

    def android(self, app=None, **answers):
        answers.setdefault('replies', {})['exec-out uiautomator dump /dev/tty'] = HIERARCHY
        command = _Command(self.PNG, **answers)
        app = {'package': 'com.example.shop', 'activity': '.Main'} if app is None else app
        return device_farm.AndroidPersistentDriver({'device': 'emulator-5554', 'app': app}, runner=command), command.calls

    def ios(self, **answers):
        command = _Command(self.PNG, **answers)
        return device_farm.IosPersistentDriver({'device': 'SIM-1', 'app': {'bundle_id': 'com.example.shop'}}, command=command), command.calls

    def test_adb_actions(self):
        view = ['shell', 'am', 'start', '-W', '-a', 'android.intent.action.VIEW', '-d']
        tap = ['shell', 'input', 'tap', '50', '30']
        pay = {'target': {'id': 'pay'}}
        for action, step, expected in (
                ('launch', {}, [['shell', 'am', 'force-stop', 'com.example.shop'],
                                ['shell', 'am', 'start', '-W', '-n', 'com.example.shop/.Main']]),
                ('open_url', {'url': 'shop://a?b=1&c=2'}, [[*view, 'shop://a?b=1&c=2', 'com.example.shop']]),
                ('tap', pay, [tap]), ('tap', {}, [['shell', 'input', 'tap', '0', '0']]),
                ('long_press', pay, [['shell', 'input', 'swipe', '50', '30', '50', '30', '800']]),
                ('scroll', {}, [['shell', 'input', 'swipe', '200', '700', '200', '200', '250']]),
                ('swipe', {'from_coords': [9, 8], 'to_coords': [7, 6], 'duration_ms': 5}, [['shell', 'input', 'swipe', '9', '8', '7', '6', '5']]),
                ('input_text', {**pay, 'text': "it's $5; ok"}, [tap, ['shell', 'input', 'text', "it's%s$5;%sok"]]),
                ('input_text', {'text': 'ok'}, [['shell', 'input', 'text', 'ok']]),
                ('back', {}, [['shell', 'input', 'keyevent', 'KEYCODE_BACK']])):
            with self.subTest(action=action, step=step):
                driver, calls = self.android()
                nodes = driver.observe()['nodes']
                calls.clear()
                self.assertEqual(driver.perform(action, step, nodes), {'action': action, 'status': 'ok', 'mode': 'adb-fallback'})
                self.assertEqual(calls, expected)
        driver, calls = self.android(app={})
        driver.perform('open_url', {'url': 'shop://a'}, None)
        self.assertEqual(calls, [[*view, 'shop://a']])
        self.assertIsNone(driver.observe()['nodes'])
        driver, calls = self.android(app={'package': 'com.example.shop'})
        driver.perform('launch', {}, None)
        self.assertEqual(calls[1], ['shell', 'monkey', '-p', 'com.example.shop', '-c', 'android.intent.category.LAUNCHER', '1'])

    def test_device_settings_return_to_what_the_user_had(self):
        for build, replies, axis, last in (
                (self.android, {'shell cmd uimode night': b'Night mode: yes\n'}, {'theme': 'light'}, ['shell', 'cmd', 'uimode', 'night', 'yes']),
                (self.android, {}, {'theme': 'dark'}, ['shell', 'cmd', 'uimode', 'night', 'no']),
                (self.android, {'shell settings get system font_scale': b'1.15\n'}, {'font_scale': 1.3},
                 ['shell', 'settings', 'put', 'system', 'font_scale', '1.15']),
                (self.android, {'shell settings get system font_scale': b'null\n'}, {'font_scale': 1.3},
                 ['shell', 'settings', 'delete', 'system', 'font_scale']),
                (self.ios, {'ui SIM-1 appearance': b'dark\n'}, {'theme': 'light'}, ['ui', 'SIM-1', 'appearance', 'dark']),
                (self.ios, {'ui SIM-1 appearance': b'light\n'}, {'theme': 'dark'}, ['ui', 'SIM-1', 'appearance', 'light']),
                (self.ios, {'ui SIM-1 content_size': b'small\n'}, {'font_scale': 'extra-large'}, ['ui', 'SIM-1', 'content_size', 'small'])):
            with self.subTest(axis=axis, last=last):
                driver, calls = build(replies=replies)
                driver.apply_axis(axis)
                self.assertNotEqual(calls[-1], last)
                driver.close()
                self.assertEqual(calls[-1], last)

    def test_a_setting_that_does_not_return_is_named(self):
        def adb(refuse):
            def answer(command, **_options):
                text = command[-1]
                if refuse(text):
                    return subprocess.CompletedProcess(command, 1, b'', b'device offline')
                return subprocess.CompletedProcess(command, 0, b'1.15' if ' get ' in text else self.PNG, b'')
            return lambda target: device_farm.AndroidPersistentDriver(target, runner=answer)
        manifest = _manifest(targets=[{'platform': 'android'}], axes={'font_scales': [2.0]}, steps=[{'action': 'capture'}])
        lost = 'device setting not restored: RuntimeError: adb shell settings put system font_scale 1.15 failed: device offline'
        report = _run(manifest, adb(lambda text: text.endswith(' 1.15')))
        self.assertEqual((report['status'], report['runs'][0]['warnings']), ('unverified', [lost]))
        with self.assertRaisesRegex(RuntimeError, 'screencap.* failed: device offline; ' + re.escape(lost)):
            _run(manifest, adb(lambda text: text.endswith(' 1.15') or text == '-p'))

    def test_a_change_that_works_but_answers_too_late_is_undone(self):
        for build, replies, axis, last in (
                (self.android, {'shell settings get system font_scale': b'1.15'}, {'font_scale': 2.0}, ['shell', 'settings', 'put', 'system', 'font_scale', '1.15']),
                (self.android, {'shell cmd uimode night': b'Night mode: yes'}, {'theme': 'light'}, ['shell', 'cmd', 'uimode', 'night', 'yes']),
                (self.ios, {'ui SIM-1 appearance': b'dark'}, {'theme': 'light'}, ['ui', 'SIM-1', 'appearance', 'dark']),
                (self.ios, {'ui SIM-1 content_size': b'small'}, {'font_scale': 'extra-large'}, ['ui', 'SIM-1', 'content_size', 'small'])):
            with self.subTest(axis=axis, last=last):
                driver, calls = build(replies=replies)
                name = 'runner' if build == self.android else 'command'
                answer = getattr(driver, name)

                def slow(command, **options):
                    result = answer(command, **options)
                    if len(calls) == 2:
                        raise subprocess.TimeoutExpired(command, 15)
                    return result
                setattr(driver, name, slow)
                with self.assertRaises(subprocess.TimeoutExpired):
                    driver.apply_axis(axis)
                driver.close()
                self.assertEqual(calls[-1], last)

    def test_an_action_the_target_cannot_do_is_not_reported_as_done(self):
        web = device_farm.WebViewCdpDriver({'cdp_port': 9222})
        for driver, actions in ((self.android()[0], ('set_locale', 'trigger_keyboard')), (self.ios()[0], ('tap', 'back', 'set_locale')),
                                (web, ('set_locale', 'set_font_scale', 'trigger_keyboard'))):
            for action in actions:
                with self.subTest(driver=driver.driver_mode, action=action), self.assertRaisesRegex(ValueError, action):
                    driver.perform(action, {'locale': 'ko'}, None)
        with self.assertRaisesRegex(ValueError, 'set_locale'):
            self.android()[0].apply_axis({'locale': 'ko'})

    def test_wait_for_a_still_screen(self):
        for driver, _ in (self.android(), self.ios()):
            with self.subTest(driver.driver_mode):
                self.assertEqual(driver.perform('wait_idle', {}, None), {'action': 'wait_idle', 'status': 'stable', 'attempts': 2})
                frames = iter(range(3))
                driver.observe = lambda: {'png': bytes([next(frames)])}
                self.assertEqual(driver.perform('wait_idle', {}, None)['status'], 'settled')

    def test_simctl_actions(self):
        driver, calls = self.ios()
        for action, step in (('launch', {}), ('open_url', {'url': 'shop://a?b=1&c=2'}), ('capture', {})):
            self.assertEqual(driver.perform(action, step, None)['status'], 'ok')
        self.assertEqual(calls, [['launch', '--terminate-running-process', 'SIM-1', 'com.example.shop'], ['openurl', 'SIM-1', 'shop://a?b=1&c=2']])
        seen = driver.observe()
        self.assertEqual((seen['nodes'], seen['screen'], seen['png']), (None, (8, 8), self.PNG))

    def test_command_failure_names_the_command(self):
        with self.assertRaisesRegex(RuntimeError, 'adb shell .*force-stop.* failed: device offline'):
            self.android(fail='force-stop')[0].perform('launch', {}, None)
        with self.assertRaisesRegex(RuntimeError, 'simctl launch .* failed: device offline'):
            self.ios(fail='launch')[0].perform('launch', {}, None)
        driver, calls = self.ios()
        driver._restorers += [lambda: calls.append('second'), lambda: driver._simctl(b'')]
        driver.command = lambda *_, **__: (_ for _ in ()).throw(OSError('gone'))
        driver.close()
        self.assertEqual(calls, ['second'])

    def test_target_without_a_place_to_tap(self):
        driver, _ = self.android()
        node = {'id': 'pay', 'text': 'Pay'}
        self.assertEqual(device_farm._extract_node_coords(node, [3, 4]), (3, 4))
        with self.assertRaisesRegex(ValueError, 'no coordinates'):
            driver.perform('tap', {'target': {'id': 'pay'}}, [node])


class AgentTests(unittest.TestCase):
    PNG = _make_png()

    def serve(self, reply):
        """A loopback peer that sends raw bytes. None reads once; a last empty part closes the connection."""
        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                for part in (None, *reply):
                    self.request.recv(65536) if part is None else self.request.sendall(part)
                if not reply[-1]:
                    self.request.shutdown(socket.SHUT_WR)
                while self.request.recv(65536):
                    pass
        server = _MockAndroidTcpServer((local_endpoint.BIND_HOST, 0), Handler)
        self.start(server)
        return server.server_address[1]

    def start(self, server):
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def limit(self, size):
        limits = {**device_farm._farm_limits(), 'maxAgentPayloadBytes': size}
        patcher = patch.object(device_farm, '_farm_limits', lambda: limits)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_android_agent_answers(self):
        def ask(*reply):
            return device_farm.AndroidPersistentDriver({'device': 'x', 'agent_port': self.serve(reply)})._rpc('action', {})
        self.assertEqual(ask(b'{"ok":', b'true}\n'), {'ok': True})
        for reply, message in (((b'',), 'Empty response'), ((b'{"error":"no window"}\n',), 'agent error: no window')):
            with self.subTest(message), self.assertRaisesRegex(RuntimeError, message):
                ask(*reply)
        self.limit(8)
        for reply in (b'x' * 9, b'x' * 9 + b'\n'):
            with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
                ask(reply)

    def test_agent_waits_and_restores(self):
        android, _, calls = _start_android_mock_agent(self.PNG)
        runner, _, posts = _start_ios_mock_runner(self.PNG)
        self.addCleanup(android.server_close), self.addCleanup(android.shutdown)
        self.addCleanup(runner.server_close), self.addCleanup(runner.shutdown)
        adb = _Command(self.PNG, replies={'shell settings get system font_scale': b'1.15', 'shell cmd uimode night': b'Night mode: auto',
                                          'shell settings get system system_locales': b'ko-KR,en-US\n'})
        simctl = _Command(self.PNG, replies={'ui x appearance': b'dark', 'ui x content_size': b'small', 'spawn x defaults read -g AppleLocale': b'ko_KR\n'})
        for driver in (device_farm.AndroidPersistentDriver({'device': 'x', 'agent_port': android.server_address[1]}, runner=adb),
                       device_farm.IosPersistentDriver({'device': 'x', 'agent_port': runner.server_address[1]}, command=simctl)):
            driver.apply_axis({'theme': 'light', 'font_scale': 1.3, 'locale': 'de-DE'})
            driver.perform('wait_idle', {}, None)
            driver.close()
            self.assertEqual([note.rpartition('returns. ')[2] for note in driver.unrestored],
                             ['Add en-US again in the settings of the device.'] if isinstance(driver, device_farm.AndroidPersistentDriver) else [])
        changed = [{'action': 'toggle_theme', 'theme': 'light'}, {'action': 'set_font_scale', 'font_scale': 1.3}, {'action': 'set_locale', 'locale': 'de-DE'}]

        def actions(sent):
            return sorted((row for row in sent if row['action'] != 'wait_idle'), key=str)
        self.assertEqual(actions(call['params'] for call in calls if call['method'] == 'action'), sorted([*changed, {'action': 'set_locale', 'locale': 'ko-KR'}], key=str))
        self.assertEqual(actions(posts), sorted([*changed, {'action': 'set_locale', 'locale': 'ko_KR'}], key=str))
        for call in (['shell', 'settings', 'put', 'system', 'font_scale', '1.15'], ['shell', 'cmd', 'uimode', 'night', 'auto']):
            self.assertIn(call, adb.calls)
        for call in (['ui', 'x', 'content_size', 'small'], ['ui', 'x', 'appearance', 'dark']):
            self.assertIn(call, simctl.calls)

    def test_a_language_that_was_never_chosen_is_the_one_of_the_product(self):
        android, _, calls = _start_android_mock_agent(self.PNG)
        self.addCleanup(android.server_close), self.addCleanup(android.shutdown)
        for product, last, lost in ((b'en-US\n', 'en-US', 0), (b'\n', 'de-DE', 1)):
            with self.subTest(last):
                adb = _Command(self.PNG, replies={'shell settings get system system_locales': b'null\n', 'shell getprop ro.product.locale': product})
                driver = device_farm.AndroidPersistentDriver({'device': 'x', 'agent_port': android.server_address[1]}, runner=adb)
                driver.apply_axis({'locale': 'de-DE'})
                driver.close()
                self.assertEqual((calls[-1]['params']['locale'], len(driver.unrestored)), (last, lost))
        self.assertIn('the language from before the run is not known', driver.unrestored[0])

    def test_ios_runner_errors(self):
        def ask(status, body):
            head = f'HTTP/1.1 {status} x\r\nContent-Length: {len(body)}\r\n\r\n'.encode()
            return device_farm.IosPersistentDriver({'device': 'x', 'agent_port': self.serve([head + body])})._http_json('GET', '/state')
        with self.assertRaisesRegex(RuntimeError, 'HTTP 500'):
            ask(500, b'{}')
        self.limit(8)
        with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
            ask(200, b'x' * 9)

    HELLO = b'HTTP/1.1 101 Switching Protocols\r\n\r\n'

    def web(self, *reply):
        driver = device_farm.WebViewCdpDriver({'cdp_port': self.serve([reply[0], *(part for frame in reply[1:] for part in (None, frame))])})
        self.addCleanup(driver.close)
        return driver

    def test_browser_frames(self):
        answer = json.dumps({'id': 1, 'result': {'ok': 1}}).encode()
        masked = bytes([0x81, 0x80 | len(answer)]) + b'abcd' + bytes(b ^ b'abcd'[i & 3] for i, b in enumerate(answer))
        long = json.dumps({'id': 1, 'result': {'pad': 'x' * 70000}}).encode()
        event = b'{"method":"Page.loaded"}'
        before = b'\x89\x02hi' + b'\x82\x01x' + bytes([0x81, len(event)]) + event
        self.assertEqual(self.web(self.HELLO, before + masked)._cdp_call('Page.enable'), {'ok': 1})
        big = self.web(self.HELLO, b'\x81\x7f' + struct.pack('!Q', len(long)) + long)
        self.assertEqual(len(big._cdp_call('Page.enable', {'pad': 'y' * 70000})['pad']), 70000)

    def test_browser_refusals(self):
        with self.assertRaisesRegex(ValueError, 'requires a valid loopback cdp_port'):
            device_farm.WebViewCdpDriver({'cdp_port': 80})
        failed = b'{"id":1,"error":"no page"}'
        for reply, error, message in (
                ((b'',), ConnectionError, 'handshake closed'), ((b'HTTP/1.1 403 No\r\n\r\n',), ConnectionError, 'rejected handshake: HTTP/1.1 403.*/json and give .* as ws_path'),
                ((self.HELLO, b''), ConnectionError, 'Unexpected WebSocket EOF'), ((self.HELLO, b'\x88\x00'), ConnectionError, 'closed by target'),
                ((self.HELLO, b'\x81\x7f' + struct.pack('!Q', 1 << 40)), ValueError, 'exceeds size limit'),
                ((self.HELLO, bytes([0x81, len(failed)]) + failed), RuntimeError, 'CDP error in Page.enable: no page')):
            with self.subTest(message), self.assertRaisesRegex(error, message):
                self.web(*reply)._cdp_call('Page.enable')

    def test_browser_actions(self):
        driver = device_farm.WebViewCdpDriver({'cdp_port': 9222, 'app': {'url': 'http://127.0.0.1/start'}})
        sent = []
        looks = []

        def answer(method, params=None):
            if method in ('Page.enable', 'Page.getFrameTree', 'Page.setLifecycleEventsEnabled'):
                driver._lifecycle.append({'name': 'networkIdle', 'frameId': 'top', 'loaderId': 'new'})
                return {'frameTree': {'frame': {'id': 'top', 'loaderId': 'new'}}}
            if 'visualViewport' in str(params):
                return {'result': {'value': [390, 844]}}
            if 'elementsFromPoint' in str(params):
                return {'result': {'value': False}}
            (looks if 'querySelectorAll' in str(params) else sent).append((method, params))
            return {'result': {'value': [{'text': 'Start'}]}}
        driver._cdp_call = answer
        self.enterContext(patch.object(device_farm, '_PAGE_QUIET_SEC', 0))
        nodes = [{'id': 'pay', 'text': 'Pay', 'bounds': [0, 0, 100, 60]}]
        for action, step in (('open_url', {'url': 'http://127.0.0.1/a'}), ('tap', {'target': {'id': 'pay'}}), ('tap', {'coords': [7, 8]}),
                             ('input_text', {'text': 'hi'}), ('scroll', {'delta_y': 90}), ('wait_idle', {}), ('back', {}), ('launch', {})):
            driver.perform(action, step, nodes)
        self.assertEqual(sent[0], ('Page.navigate', {'url': 'http://127.0.0.1/a'}))
        self.assertEqual([(row['type'], row['x'], row['y']) for _, row in sent[1:5]],
                         [('mousePressed', 50, 30), ('mouseReleased', 50, 30), ('mousePressed', 7, 8), ('mouseReleased', 7, 8)])
        self.assertEqual(sent[5], ('Input.insertText', {'text': 'hi'}))
        self.assertEqual(sent[6][0], 'Emulation.setFocusEmulationEnabled')
        self.assertEqual({key: sent[7][1][key] for key in ('x', 'y', 'xDistance', 'yDistance')}, {'x': 195, 'y': 422, 'xDistance': 0, 'yDistance': -90})
        self.assertEqual(sent[8][1]['expression'], 'history.back(); true')
        self.assertEqual(len(looks), 6)  # open_url, wait_idle and launch each look until two answers agree
        self.assertEqual(sent[9], ('Page.navigate', {'url': 'http://127.0.0.1/start'}))
        self.assertEqual(driver.perform('capture', {}, None)['status'], 'ok')

    def test_browser_types_into_the_named_field(self):
        driver = device_farm.WebViewCdpDriver({'cdp_port': 9222})
        sent = []
        driver._cdp_call = lambda method, params=None: sent.append((method, params)) or {}
        for step in ({'target': {'id': 'mail'}}, {'coords': [50, 30]}):
            with self.subTest(step):
                sent.clear()
                driver.perform('input_text', {**step, 'text': 'hi'}, [{'id': 'mail', 'text': '', 'bounds': [0, 0, 100, 60]}])
                self.assertEqual([(params['type'], params['x'], params['y']) for _, params in sent if 'type' in params],
                                 [('mousePressed', 50, 30), ('mouseReleased', 50, 30)])
                self.assertEqual(sent[-1], ('Input.insertText', {'text': 'hi'}))

    def test_browser_holds_a_long_press(self):
        driver = device_farm.WebViewCdpDriver({'cdp_port': 9222})
        times = []
        driver._cdp_call = lambda method, params=None: times.append(time.monotonic()) or {}
        for step, least in (({'duration_ms': 60}, 0.06), ({}, 0.8)):
            driver.perform('long_press', {'coords': [5, 5], **step}, None)
            self.assertGreaterEqual(times[-1] - times[-2], least)

    def test_browser_taps_the_same_place_on_a_dense_screen(self):
        driver = device_farm.WebViewCdpDriver({'cdp_port': 9222, 'density': 2.0})
        sent = []
        driver._cdp_call = lambda method, params=None: sent.append(params) or {}
        nodes = [{'id': 'pay', 'text': 'Pay', 'bounds': [0, 0, 200, 120]}]
        for step in ({'target': {'id': 'pay'}}, {'coords': [50, 30]}):
            driver.perform('tap', step, nodes)
        self.assertEqual([(row['x'], row['y']) for row in sent if 'type' in row], [(50, 30)] * 4)

    def test_browser_taps_the_link_and_not_the_sentence_around_it(self):
        driver = device_farm.WebViewCdpDriver({'cdp_port': 9222})
        sent = []
        driver._cdp_call = lambda method, params=None: sent.append(params) or {}
        nodes = [{'id': '', 'label': '', 'text': text, 'bounds': [0, top, 100, top + 60], 'is_leaf_text': leaf}
                 for text, top, leaf in (('I agree to the terms', 0, False), ('terms', 100, True), ('Delete', 200, False), ('Delete', 300, True))]
        for target in ({'text_contains': 'terms'}, {'text': 'Delete'}, {'text_contains': 'agree'}):
            driver.perform('tap', {'target': target}, nodes)
        self.assertEqual([row['y'] for row in sent if row.get('type') == 'mousePressed'], [130, 330, 30])

    def page(self, *looks, idle=0, loader='new'):
        """A browser whose page is quiet after ``idle`` questions and then shows ``looks`` one after the other."""
        driver = device_farm.WebViewCdpDriver({'cdp_port': 9222, 'app': {'url': 'http://127.0.0.1/start'}})
        asked, looks = itertools.count(), itertools.chain(looks, itertools.repeat(looks[-1]))

        def answer(method, params=None):
            if method == 'Page.getFrameTree':
                return {'frameTree': {'frame': {'id': 'top', 'loaderId': loader}}}
            if method == 'Page.setLifecycleEventsEnabled':
                quiet = next(asked) >= idle
                driver._lifecycle += [{'name': 'networkIdle', 'frameId': 'top', 'loaderId': 'old'}, {'name': 'networkIdle', 'frameId': 'advert', 'loaderId': 'new'},
                                      {'name': 'networkIdle' if quiet else 'load', 'frameId': 'top', 'loaderId': 'new'}]
            value = next(looks) if method == 'Runtime.evaluate' else None
            if isinstance(value, Exception):
                raise value
            return {'result': {'value': value}}
        driver._cdp_call = answer
        self.enterContext(patch.multiple(device_farm, _PAGE_QUIET_SEC=0, _PAGE_POLL_SEC=0))
        return driver, asked

    def test_browser_waits_until_the_page_has_its_data(self):
        def row(text):
            return {'tag': 'h1', 'text': text, 'rect': [0, 0, 100, 40], 'visible': True}
        for action, key in (('launch', 'load'), ('open_url', 'load'), ('wait_idle', 'status')):
            with self.subTest(action):
                driver, asked = self.page([row('Checkout')], idle=4)
                self.assertEqual(driver.perform(action, {'url': 'http://127.0.0.1/start'}, None)[key], 'stable')
                self.assertEqual(next(asked), 5)
        for looks, state in (((RuntimeError('Execution context was destroyed'), [row('Hi')]), 'stable'), (([],), 'stable'),
                             (([row('1')], [row('2')], [row('3')], [row('4')]), 'settled')):
            with self.subTest(state=state, looks=looks):
                self.assertEqual(self.page(*looks)[0].perform('wait_idle', {}, None)['status'], state)

    def test_browser_names_the_page_that_did_not_open(self):
        driver, _ = self.page([])
        answer = driver._cdp_call
        for error in ('net::ERR_CONNECTION_REFUSED', 'net::ERR_ABORTED'):
            driver._cdp_call = lambda method, params=None: {'errorText': error} if method == 'Page.navigate' else answer(method, params)
            for action in ('open_url', 'launch'):
                with self.subTest(action=action, error=error):
                    if error == 'net::ERR_ABORTED':  # A download or a link to another app
                        self.assertEqual(driver.perform(action, {'url': 'shop://pay'}, None)['load'], 'stable')
                    else:
                        with self.assertRaisesRegex(ValueError, 'did not open: http://127.0.0.1/a .net::ERR_CONNECTION_REFUSED'):
                            driver.perform(action, {'url': 'http://127.0.0.1/a'}, None)

    def test_browser_stops_waiting_for_a_page_that_never_gets_quiet(self):
        with patch.object(local_endpoint, 'timeout_seconds', lambda kind: 0.05):
            for driver in (self.page([], idle=10 ** 9)[0], self.page([], loader='another')[0]):
                self.assertEqual(driver.perform('wait_idle', {}, None), {'action': 'wait_idle', 'status': 'timeout'})

    def test_browser_keeps_the_events_that_come_with_an_answer(self):
        frames = [json.dumps(row).encode() for row in ({'method': 'Page.lifecycleEvent', 'params': {'name': 'load'}}, {'id': 1, 'result': {}})]
        driver = self.web(self.HELLO, b''.join(bytes([0x81, len(frame)]) + frame for frame in frames))
        driver._cdp_call('Page.enable')
        self.assertEqual(driver._lifecycle, [{'name': 'load'}])

    def test_browser_names_the_dialog_that_blocks_the_page(self):
        opening = {'method': 'Page.javascriptDialogOpening', 'params': {'type': 'confirm', 'message': 'Delete this item?', 'url': ''}}
        closed = {'method': 'Page.javascriptDialogClosed', 'params': {'result': False, 'userInput': ''}}
        with patch.object(local_endpoint, 'timeout_seconds', lambda kind: 0.3):
            for events, message in (([opening], 'confirm dialog: Delete this item\\?'), ([opening, closed], 'did not answer in time')):
                frames = [json.dumps(row).encode() for row in events]
                with self.subTest(message), self.assertRaisesRegex(TimeoutError, message):
                    self.web(self.HELLO, b''.join(bytes([0x81, 126]) + struct.pack('!H', len(frame)) + frame for frame in frames))._cdp_call('Page.captureScreenshot')


class CommandLineTests(unittest.TestCase):
    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = device_farm.main([str(arg) for arg in args])
        return code, out.getvalue(), err.getvalue()

    def test_plan_then_approved_run_writes_the_report(self):
        server, _, _ = _start_android_mock_agent(_make_png())
        self.addCleanup(server.server_close), self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as folder:
            path, out = Path(folder) / 'matrix.json', Path(folder) / 'report.json'
            path.write_text(json.dumps(_manifest(targets=[{'platform': 'android', 'density': 1, 'agent_port': server.server_address[1]}],
                                                 steps=[{'action': 'capture', 'wait_sec': 0.001}])))
            code, text, _ = self.main('plan', '--manifest', path)
            approval = json.loads(text)['approval_sha256']
            code, text, error = self.main('run', '--workspace', folder, '--manifest', path, '--approve', approval, '--out', out)
            self.assertEqual(code, 0)
            self.assertIn('execution_state=executed-passed exit_code=0 runs=1', error)
            self.assertEqual(json.loads(out.read_text()), json.loads(text))
            code, text, error = self.main('run', '--workspace', folder, '--manifest', path, '--approve', approval, '--out', folder)
            self.assertEqual((code, json.loads(text)['status']), (2, 'passed'))
            self.assertIn('Is a directory', error)
            path.write_text('{}')
            code, _, error = self.main('plan', '--manifest', path)
            self.assertEqual(code, 2)
            self.assertIn('device-farm: Invalid device matrix schema', error)

    def test_the_run_names_what_it_could_not_observe_or_restore(self):
        server, _, _ = _start_android_mock_agent(_make_png())
        self.addCleanup(server.server_close), self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'PATH': folder}):  # An agent without adb.
            path = Path(folder) / 'matrix.json'
            path.write_text(json.dumps(_manifest(targets=[{'platform': 'android', 'agent_port': server.server_address[1]}], axes={'locales': ['ko-KR']},
                                                 steps=[{'action': 'capture', 'checks': {'check_touch_targets': True}}] * 2)))
            approval = json.loads(self.main('plan', '--manifest', path)[1])['approval_sha256']
            code, _, error = self.main('run', '--workspace', folder, '--manifest', path, '--approve', approval)
        self.assertEqual(code, 3)
        self.assertRegex(error, r'not observed: density \(step \d, \d\)')
        self.assertIn('the language from before the run is not known', error)

    def test_a_stopped_run_gives_the_device_its_text_size_back(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            size, started, screen = home / 'size', home / 'started', home / 'screen.png'
            size.write_text('1.15'), screen.write_bytes(_make_png())
            adb = home / 'adb'
            adb.write_text(f"""#!/bin/sh
case "$*" in
  *"settings get system font_scale") cat "{size}";;
  *"settings put system font_scale "*) printf "${{4##* }}" > "{size}";;
  *"am force-stop"*) touch "{started}"; sleep 1;;
  *screencap*) cat "{screen}";;
esac
""")
            adb.chmod(0o755)
            path = home / 'matrix.json'
            path.write_text(json.dumps(_manifest(targets=[{'platform': 'android', 'app': {'package': 'com.example.shop'}}], axes={'font_scales': [2.0, 3.0]},
                                                 steps=[{'action': 'launch', 'wait_sec': 10}] * 3)))
            approval = json.loads(self.main('plan', '--manifest', path)[1])['approval_sha256']
            for stop in (signal.SIGTERM, signal.SIGINT):
                with self.subTest(stop):
                    started.unlink(missing_ok=True)
                    run = subprocess.Popen([sys.executable, '-B', str(ROOT / 'tools/device_farm.py'), 'run', '--workspace', folder, '--manifest', str(path), '--approve', approval],
                                           env={**os.environ, 'PATH': folder + os.pathsep + os.environ['PATH']}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    limit = time.monotonic() + 30
                    while not started.exists() and run.poll() is None and time.monotonic() < limit:
                        time.sleep(0.02)
                    self.assertEqual(size.read_text(), '2.0')
                    run.send_signal(stop)
                    self.assertGreater(run.wait(8), 0)
                    self.assertEqual(size.read_text(), '1.15')


if __name__ == '__main__':
    unittest.main()
