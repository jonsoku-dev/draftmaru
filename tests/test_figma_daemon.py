"""Integration tests for ``figma_daemon``, ``daemon_rpc``, WS binary blobs, and zero-reopen plan dispatch."""
import asyncio
import base64
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import blob_store
import dynamic_plan
import daemon_rpc
import figma_control
import figma_daemon
import figma_workspace
import local_endpoint

_WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


def _recv_exact(sock: socket.socket, count: int) -> bytes:
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise ConnectionError('Unexpected EOF from WebSocket server')
        chunks.append(chunk)
        remaining -= len(chunk)
    return b''.join(chunks)


class _WsConn:
    def __init__(self, sock: socket.socket, prebuffer: bytes = b''):
        self.sock = sock
        self.prebuffer = bytearray(prebuffer)

    def read_bytes(self, count: int) -> bytes:
        if self.prebuffer:
            take = min(len(self.prebuffer), count)
            head = bytes(self.prebuffer[:take])
            del self.prebuffer[:take]
            if len(head) == count:
                return head
            return head + _recv_exact(self.sock, count - len(head))
        return _recv_exact(self.sock, count)

    def sendall(self, data: bytes) -> None:
        self.sock.sendall(data)

    def close(self) -> None:
        self.sock.close()


def _ws_raw_handshake(port: int, *, route: str, host: str, origin: str | None = 'https://www.figma.com',
                      auth_token: str | None = None, protocols: list[str] | None = None) -> tuple[int, dict, _WsConn]:
    sock = socket.create_connection((local_endpoint.BIND_HOST, port), timeout=5.0)
    ws_key = base64.b64encode(secrets.token_bytes(16)).decode('ascii')
    lines = [
        f'GET {route} HTTP/1.1',
        f'Host: {host}',
        'Upgrade: websocket',
        'Connection: Upgrade',
        'Sec-WebSocket-Version: 13',
        f'Sec-WebSocket-Key: {ws_key}',
    ]
    if origin is not None:
        lines.append(f'Origin: {origin}')
    if auth_token is not None:
        lines.append(f'Authorization: Bearer {auth_token}')
    if protocols:
        lines.append('Sec-WebSocket-Protocol: ' + ', '.join(protocols))
    lines.extend(('', ''))
    sock.sendall('\r\n'.join(lines).encode('ascii'))

    buf = b''
    while b'\r\n\r\n' not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
    head, _sep, rest = buf.partition(b'\r\n\r\n')
    header_lines = head.decode('latin-1').split('\r\n')
    status_code = int(header_lines[0].split(' ')[1])
    headers = {}
    for line in header_lines[1:]:
        if ':' in line:
            k, v = line.split(':', 1)
            headers[k.strip().lower()] = v.strip()
    if status_code == 101:
        expected_accept = base64.b64encode(hashlib.sha1((ws_key + _WS_GUID).encode('ascii')).digest()).decode('ascii')
        assert headers.get('sec-websocket-accept') == expected_accept
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
    return status_code, headers, _WsConn(sock, rest if status_code == 101 else b'')


def _ws_send_frame(conn: _WsConn, opcode: int, payload: bytes = b'', *, fin: bool = True) -> None:
    mask = secrets.token_bytes(4)
    length = len(payload)
    b1 = (0x80 if fin else 0x00) | (opcode & 0x0F)
    if length < 126:
        hdr = bytes((b1, 0x80 | length))
    elif length <= 0xFFFF:
        hdr = bytes((b1, 0x80 | 126)) + struct.pack('>H', length)
    else:
        hdr = bytes((b1, 0x80 | 127)) + struct.pack('>Q', length)
    repeated = (mask * ((length >> 2) + 1))[:length]
    masked = (int.from_bytes(payload, 'big') ^ int.from_bytes(repeated, 'big')).to_bytes(length, 'big') if length else b''
    conn.sendall(hdr + mask + masked)


def _ws_recv_frame(conn: _WsConn) -> tuple[int, bytes, bool]:
    b1, b2 = conn.read_bytes(2)
    fin = bool(b1 & 0x80)
    opcode = b1 & 0x0F
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack('>H', conn.read_bytes(2))[0]
    elif length == 127:
        length = struct.unpack('>Q', conn.read_bytes(8))[0]
    payload = conn.read_bytes(length) if length else b''
    return opcode, payload, fin


def _make_png(width: int, height: int, fill_rgb: tuple[int, int, int], box: tuple[int, int, int, int] | None = None,
              box_rgb: tuple[int, int, int] = (255, 0, 0)) -> bytes:
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            if box and box[0] <= x < box[2] and box[1] <= y < box[3]:
                rows.extend(box_rgb)
            else:
                rows.extend(fill_rgb)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))

    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(bytes(rows))) + chunk(b'IEND', b'')


class _DaemonRunner:
    def __init__(self, workspace: Path):
        self.daemon = figma_daemon.DraftmaruDaemon(workspace, port=0)
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.meta: dict = {}

    def _run(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.meta = self.loop.run_until_complete(self.daemon.start())
        except BaseException as exc:
            self.error = exc
            self.ready.set()
            return
        self.ready.set()
        self.loop.run_forever()
        self.loop.run_until_complete(self.daemon.stop())
        self.loop.close()

    def start(self) -> dict:
        self.thread.start()
        assert self.ready.wait(5.0)
        if self.error is not None:
            raise self.error
        return self.meta

    def stop(self):
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5.0)


class FigmaDaemonTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='dm-')
        self.base = Path(self._tmp.name).resolve()
        self.workspace = self.base / 'ws'
        assigned = self.base / 'assigned.json'
        assigned.write_text('{"id": "12345"}', encoding='utf-8')
        figma_workspace.init(self.workspace, assigned)
        figma_control.enable(self.workspace, 43189)
        self.token = figma_control.config(self.workspace)['token']
        self.runner = _DaemonRunner(self.workspace)
        self.meta = self.runner.start()
        self.port = self.meta['ws_port']
        self.sock_path = Path(self.meta['socket_path'])

    def tearDown(self):
        self.runner.stop()
        self._tmp.cleanup()

    def test_a_wrong_socket_path_leaves_the_file_and_its_folder_alone(self):
        folder = self.base / 'project'
        folder.mkdir()
        folder.chmod(0o755)
        notes = folder / 'notes.md'
        notes.write_text('keep')
        for path, reason in ((notes, 'not a socket'), (folder / 'new.sock', 'owner-only')):
            daemon = figma_daemon.DraftmaruDaemon(self.workspace, port=0, socket_path=path)
            with self.assertRaisesRegex(ValueError, reason):
                asyncio.run(daemon.start())
        self.assertEqual((notes.read_text(), folder.stat().st_mode & 0o777), ('keep', 0o755))

    def test_the_daemon_leaves_the_port_of_the_control_server_free(self):
        self.runner.stop()

        async def served_port(control_port):
            daemon = figma_daemon.DraftmaruDaemon(self.workspace)
            meta = await daemon.start()
            try:
                self.assertEqual(json.loads((self.workspace / '.control/daemon.json').read_bytes())['ws_port'], meta['ws_port'])
                self.assertNotEqual(meta['ws_port'], control_port)
            finally:
                await daemon.stop()

        with socket.socket() as control:
            control.bind((local_endpoint.BIND_HOST, 0))
            control.listen()
            figma_control.enable(self.workspace, control.getsockname()[1])
            asyncio.run(served_port(control.getsockname()[1]))

    def test_ws_security_and_handshake_variants(self):
        host = local_endpoint.host_header(self.port)
        # Wrong route -> 404
        code, _hdrs, s = _ws_raw_handshake(self.port, route='/wrong', host=host, auth_token=self.token)
        s.close()
        self.assertEqual(code, 404)

        # Bad origin -> 403
        code, _hdrs, s = _ws_raw_handshake(self.port, route=local_endpoint.WS_CONTROL_ROUTE, host=host,
                                           origin='https://evil.example', auth_token=self.token)
        s.close()
        self.assertEqual(code, 403)

        # Bad host -> 403
        code, _hdrs, s = _ws_raw_handshake(self.port, route=local_endpoint.WS_CONTROL_ROUTE, host='evil.example:9999',
                                           auth_token=self.token)
        s.close()
        self.assertEqual(code, 403)

        # Missing / wrong token -> 403
        code, _hdrs, s = _ws_raw_handshake(self.port, route=local_endpoint.WS_CONTROL_ROUTE, host=host,
                                           auth_token='0' * 64)
        s.close()
        self.assertEqual(code, 403)

        # Valid Bearer header
        code, _hdrs, s1 = _ws_raw_handshake(self.port, route=local_endpoint.WS_CONTROL_ROUTE, host=host,
                                            origin='https://www.figma.com', auth_token=self.token)
        self.assertEqual(code, 101)
        s1.close()

        # Valid subprotocol bearer + Origin: null (Figma plugin iframe)
        code, hdrs, s2 = _ws_raw_handshake(self.port, route=local_endpoint.WS_CONTROL_ROUTE, host=host,
                                           origin='null', protocols=['draftmaru-v2', 'bearer.' + self.token])
        self.assertEqual(code, 101)
        self.assertEqual(hdrs.get('sec-websocket-protocol'), 'draftmaru-v2')
        s2.close()

    def test_ws_ping_pong_and_fragmented_session_hello(self):
        host = local_endpoint.host_header(self.port)
        code, _hdrs, ws = _ws_raw_handshake(self.port, route=local_endpoint.WS_CONTROL_ROUTE, host=host,
                                            auth_token=self.token)
        self.assertEqual(code, 101)
        try:
            _ws_send_frame(ws, 0x9, b'heartbeat')
            op, payload, fin = _ws_recv_frame(ws)
            self.assertEqual((op, payload, fin), (0xA, b'heartbeat', True))

            hello = json.dumps({
                'type': 'session:hello',
                'session_id': 'ws-session-1',
                'file_key': 'fileabc',
                'page_id': '12:1',
                'runtime': figma_workspace.current(self.workspace)['runtime'],
            }).encode('utf-8')
            mid = len(hello) // 2
            _ws_send_frame(ws, 0x1, hello[:mid], fin=False)
            _ws_send_frame(ws, 0x0, hello[mid:], fin=True)

            op, ack_raw, _ = _ws_recv_frame(ws)
            self.assertEqual(op, 0x1)
            ack = json.loads(ack_raw.decode('utf-8'))
            self.assertEqual(ack['type'], 'session:ack')
            self.assertEqual(ack['session_id'], 'ws-session-1')

            sessions = daemon_rpc.rpc_call(self.sock_path, 'sessions.list')
            self.assertEqual(len(sessions['sessions']), 1)
            self.assertEqual(sessions['sessions'][0]['session_id'], 'ws-session-1')
        finally:
            ws.close()

    def test_binary_dmbl_blob_ingest_and_rpc_roundtrip(self):
        host = local_endpoint.host_header(self.port)
        code, _hdrs, ws = _ws_raw_handshake(self.port, route=local_endpoint.WS_CONTROL_ROUTE, host=host,
                                            auth_token=self.token)
        self.assertEqual(code, 101)
        try:
            raw_bytes = bytes((i % 256 for i in range(90000)))
            digest = hashlib.sha256(raw_bytes).hexdigest()
            header = json.dumps({
                'kind': 'blob',
                'request_id': 'blob-req-1',
                'node_id': '1:99',
                'media_type': 'image/png',
                'sha256': digest,
            }).encode('utf-8')
            frame = b'DMBL' + struct.pack('>I', len(header)) + header + raw_bytes
            _ws_send_frame(ws, 0x2, frame)

            op, ack_raw, _ = _ws_recv_frame(ws)
            self.assertEqual(op, 0x1)
            ack = json.loads(ack_raw.decode('utf-8'))
            self.assertEqual(ack['type'], 'blob:ack')
            self.assertEqual(ack['request_id'], 'blob-req-1')
            self.assertEqual(ack['sha256'], digest)
            self.assertEqual(ack['bytes'], len(raw_bytes))
            self.assertFalse(ack['existed'])

            self.assertEqual(blob_store.get_blob(self.workspace, digest), raw_bytes)
            rpc_blob = daemon_rpc.rpc_call(self.sock_path, 'blob.get', {'sha256': digest})
            self.assertEqual(base64.b64decode(rpc_blob['data_base64']), raw_bytes)

            # Corrupted SHA-256 rejected gracefully with blob:error.
            bad_header = json.dumps({
                'kind': 'blob',
                'request_id': 'blob-req-bad',
                'media_type': 'image/png',
                'sha256': '0' * 64,
            }).encode('utf-8')
            _ws_send_frame(ws, 0x2, b'DMBL' + struct.pack('>I', len(bad_header)) + bad_header + b'abc')
            op, err_raw, _ = _ws_recv_frame(ws)
            self.assertEqual(op, 0x1)
            self.assertEqual(json.loads(err_raw.decode('utf-8'))['type'], 'blob:error')
        finally:
            ws.close()

    def test_zero_reopen_dynamic_plan_dispatch_and_daemon_rpc_cli(self):
        host = local_endpoint.host_header(self.port)
        code, _hdrs, ws = _ws_raw_handshake(self.port, route=local_endpoint.WS_CONTROL_ROUTE, host=host,
                                            auth_token=self.token)
        self.assertEqual(code, 101)
        runtime = figma_workspace.current(self.workspace)['runtime']

        def plugin_loop():
            hello = json.dumps({
                'type': 'session:hello',
                'session_id': 'plugin-live-1',
                'file_key': 'designfile1',
                'page_id': '12:1',
                'runtime': runtime,
            }).encode('utf-8')
            _ws_send_frame(ws, 0x1, hello)
            _ws_recv_frame(ws)  # session:ack

            op, raw, _ = _ws_recv_frame(ws)
            assert op == 0x1
            msg = json.loads(raw.decode('utf-8'))
            assert msg['type'] == 'plan:dispatch'
            verified = dynamic_plan.verify_plan(
                self.workspace,
                msg['plan'],
                expected_file_key='designfile1',
                expected_page_id='12:1',
                expected_kernel_sha256=runtime['implementation'],
            )
            reply = json.dumps({
                'type': 'plan:result',
                'plan_id': verified['plan_id'],
                'status': 'ok',
                'readback': {'schema': 'draftmaru-native-fast-delta-v2', 'nodes': verified['payload']['nodeIds']},
            }).encode('utf-8')
            _ws_send_frame(ws, 0x1, reply)

        worker = threading.Thread(target=plugin_loop, daemon=True)
        worker.start()
        try:
            # Wait briefly until session registers.
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if daemon_rpc.rpc_call(self.sock_path, 'sessions.list')['sessions']:
                    break
                time.sleep(0.01)

            dispatched = daemon_rpc.rpc_call(self.sock_path, 'plan.dispatch', {
                'kind': 'delta-read',
                'file_key': 'designfile1',
                'page_id': '12:1',
                'payload': {'nodeIds': ['12:5', '12:6']},
            })
            self.assertEqual(dispatched['status'], 'ok')
            self.assertEqual(dispatched['session_id'], 'plugin-live-1')
            self.assertEqual(dispatched['readback']['nodes'], ['12:5', '12:6'])

            cli = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'tools' / 'daemon_rpc.py'),
                 '--workspace', str(self.workspace), '--socket', str(self.sock_path), 'ping'],
                capture_output=True, text=True, check=True, timeout=10,
            )
            ping_data = json.loads(cli.stdout)
            self.assertTrue(ping_data['ok'])
            self.assertEqual(ping_data['ws_port'], self.port)
        finally:
            worker.join(timeout=3.0)
            ws.close()

    def test_deep_socket_path_fallback_and_diff_pixels_rpc(self):
        deep_ws = self.base / ('a' * 50) / ('b' * 50) / 'workspace'
        resolved = daemon_rpc.resolve_socket_path(deep_ws)
        self.assertLess(len(os.fspath(resolved).encode('utf-8')), 100)
        self.assertEqual(resolved, daemon_rpc.resolve_socket_path(deep_ws))

        # Even when TMPDIR itself is long enough to exceed AF_UNIX limits, POSIX falls back to /tmp.
        if os.name == 'posix' and Path('/tmp').is_dir():
            long_tmp = self.base / ('t' * 85)
            long_tmp.mkdir(exist_ok=True)
            old_tempdir = tempfile.tempdir
            try:
                tempfile.tempdir = str(long_tmp)
                resolved_long_tmp = daemon_rpc.resolve_socket_path(deep_ws)
                self.assertLess(len(os.fspath(resolved_long_tmp).encode('utf-8')), 100)
            finally:
                tempfile.tempdir = old_tempdir

        before_png = self.base / 'before.png'
        hidden_png = self.base / 'hidden.png'
        restored_png = self.base / 'restored.png'
        img_before = _make_png(20, 20, (255, 255, 255), box=(4, 5, 12, 13))
        img_hidden = _make_png(20, 20, (255, 255, 255))
        before_png.write_bytes(img_before)
        restored_png.write_bytes(img_before)
        hidden_png.write_bytes(img_hidden)

        diff = daemon_rpc.rpc_call(self.sock_path, 'diff.pixels', {
            'before_path': str(before_png),
            'hidden_path': str(hidden_png),
            'restored_path': str(restored_png),
            'width': 20,
            'height': 20,
            'crop_x': 2,
            'crop_y': 2,
            'crop_width': 16,
            'crop_height': 16,
        })
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.assertEqual(diff, {'reason': 'pillow-unavailable'})
        else:
            self.assertEqual(diff, {'paintedRect': {'x': 4, 'y': 5, 'width': 8, 'height': 8}})

    def test_figma_control_wait_for_operation_instant_wakeup(self):
        rev = figma_workspace.prepare(
            self.workspace, 'disc-wakeup', 'Wakeup read', 'discover',
            ['--file-key', 'fixturefile', '--page-id', '12:1'],
        )['revision']
        runtime = figma_workspace.current(self.workspace)['runtime']
        started = time.monotonic()

        req = figma_control.enqueue(
            self.workspace, 'disc-wakeup', 'selection-info', 'fixturefile', '12:1', rev, 10,
            viewer_options={'include_text': False},
        )
        wait_result = []

        def waiter():
            wait_result.append(figma_control.wait_for_operation(self.workspace, req['id'], timeout=5.0))

        t = threading.Thread(target=waiter, daemon=True)
        t.start()

        polled = figma_control.poll(self.workspace, {
            'session_id': 'wake-sess-1',
            'file_key': 'fixturefile',
            'page_id': '12:1',
            'runtime': runtime,
        })
        claim = polled['operation']
        self.assertIsNotNone(claim)
        figma_control.result(self.workspace, {
            'id': claim['id'],
            'claim_id': claim['claim_id'],
            'session_id': 'wake-sess-1',
            'file_key': 'fixturefile',
            'page_id': '12:1',
            'revision': rev,
            'status': 'ok',
            'readback_json': json.dumps({'schema': 'draftmaru-viewer-result-v1', 'operation': 'selection-info'}),
        })
        t.join(timeout=2.0)
        elapsed = time.monotonic() - started
        self.assertFalse(t.is_alive())
        self.assertEqual(wait_result[0]['state'], 'ok')
        self.assertLess(elapsed, 0.5)


    # Protocol limits and refusals

    def connect(self, session_id=None, **hello):
        code, _headers, conn = _ws_raw_handshake(self.port, route=local_endpoint.WS_CONTROL_ROUTE, host=local_endpoint.host_header(self.port), auth_token=self.token)
        self.assertEqual(code, 101)
        self.addCleanup(conn.close)
        if session_id:
            ack = self.ask(conn, {'type': 'session:hello', 'session_id': session_id, 'file_key': 'fileabc', 'page_id': '12:1', **hello})
            self.assertEqual(ack['type'], 'session:ack')
        return conn

    def ask(self, conn, message):
        _ws_send_frame(conn, 0x1, message if isinstance(message, bytes) else json.dumps(message).encode())
        return json.loads(_ws_recv_frame(conn)[1])

    def raw_http(self, request):
        with socket.create_connection((local_endpoint.BIND_HOST, self.port), timeout=5) as conn:
            conn.sendall(request)
            conn.shutdown(socket.SHUT_WR)
            data = b''
            while chunk := conn.recv(4096):
                data += chunk
        return data.split(b'\r\n')[0].decode()

    def raw_rpc(self, body):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(5)
            conn.connect(os.fspath(self.sock_path))
            conn.sendall(struct.pack('>I', len(body)) + body)
            header = conn.recv(4)
            return json.loads(_recv_exact(conn, struct.unpack('>I', header)[0])) if header else None

    def test_handshake_refuses_malformed_http(self):
        route = local_endpoint.WS_CONTROL_ROUTE
        start = f'GET {route} HTTP/1.1\r\n'
        good = f'Host: {local_endpoint.host_header(self.port)}\r\nOrigin: https://www.figma.com\r\nAuthorization: Bearer {self.token}\r\n'
        for request, expected in (
                ('', '400 Bad Request'), (f'POST {route} HTTP/1.1\r\n\r\n', '400 Bad Request'), (start + 'Host: x\r\n', '400 Bad Request'),
                (start + 'no colon here\r\n\r\n', '400 Bad Request'), (start + good + '\r\n', '400 Bad Request'),
                (start + good + 'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: not*base64\r\n\r\n', '400 Bad Request'),
                (start + 'A: b\r\n' * (figma_daemon._MAX_HTTP_HEADER_LINES + 1), '431 Request Header Fields Too Large'),
                (start + 'A: ' + 'b' * 40000 + '\r\nB: ' + 'c' * 40000 + '\r\n\r\n', '431 Request Header Fields Too Large')):
            with self.subTest(request=request[:60]):
                self.assertEqual(self.raw_http(request.encode()), 'HTTP/1.1 ' + expected)

    def test_connections_beyond_the_limit_are_turned_away(self):
        self.connect()
        with mock.patch.object(figma_daemon, '_daemon_limits', return_value={**figma_daemon._daemon_limits(), 'maxWsClients': 1}):
            code, _headers, conn = _ws_raw_handshake(self.port, route=local_endpoint.WS_CONTROL_ROUTE, host=local_endpoint.host_header(self.port), auth_token=self.token)
            conn.close()
        self.assertEqual(code, 503)

    def test_protocol_violations_close_with_the_matching_code(self):
        mask = b'\0\0\0\0'
        too_large = figma_daemon._daemon_limits()['maxWsFrameBytes'] + 1
        for name, frames, code in (
                ('reserved bit', bytes((0xC1, 0x80)) + mask, 1002), ('unmasked', bytes((0x81, 0x00)), 1002),
                ('oversized', bytes((0x82, 0xFF)) + struct.pack('>Q', too_large) + mask, 1009), ('fragmented ping', bytes((0x09, 0x80)) + mask, 1002),
                ('continuation first', bytes((0x80, 0x80)) + mask, 1002), ('new text inside fragments', bytes((0x01, 0x80)) + mask + bytes((0x81, 0x80)) + mask, 1002),
                ('unknown opcode', bytes((0x83, 0x80)) + mask, 1003), ('close', bytes((0x88, 0x82)) + mask + struct.pack('>H', 1000), 1000)):
            with self.subTest(name):
                conn = self.connect()
                conn.sendall(frames)
                opcode, payload, _ = _ws_recv_frame(conn)
                self.assertEqual((opcode, struct.unpack('>H', payload)[0]), (0x8, code))
        with mock.patch.object(figma_daemon, '_daemon_limits', return_value={**figma_daemon._daemon_limits(), 'maxWsFrameBytes': 6}):
            conn = self.connect()
            _ws_send_frame(conn, 0x1, b'1234', fin=False)
            _ws_send_frame(conn, 0x0, b'5678')
            self.assertEqual(struct.unpack('>H', _ws_recv_frame(conn)[1])[0], 1009)

    def test_messages_that_cannot_be_used_get_an_error_and_keep_the_connection(self):
        conn = self.connect()
        runtime = figma_workspace.current(self.workspace)['runtime']
        hello = {'type': 'session:hello', 'session_id': 's-1', 'file_key': 'fileabc', 'page_id': '12:1'}
        for message, kind, text in ((b'{', 'error', 'Invalid JSON'), (b'\xff', 'error', 'Invalid JSON'), ([], 'error', 'type required'),
                                    ({**hello, 'page_id': 'page'}, 'session:error', ''), ({**hello, 'runtime': {**runtime, 'version': 2}}, 'session:error', 'Invalid native runtime'),
                                    ({'type': 'operation:result', 'id': 'x'}, 'operation:ack', 'Session mismatch')):
            with self.subTest(message=message):
                reply = self.ask(conn, message)
                self.assertEqual(reply['type'], kind)
                self.assertIn(text, reply['error'])
        self.assertEqual(self.ask(conn, {'type': 'ping'})['type'], 'pong')

    def test_binary_frames_name_what_is_wrong_and_a_split_frame_is_stored(self):
        conn = self.connect()

        def frame(header, body=b'data'):
            raw = header if isinstance(header, bytes) else json.dumps(header).encode()
            return b'DMBL' + struct.pack('>I', len(raw)) + raw + body
        for data, text in ((b'DMB', 'truncated'), (b'XXXX' + struct.pack('>I', 2) + b'{}', 'Invalid binary frame header'), (frame(b'{'), 'Invalid binary JSON'),
                           (frame({'kind': 'video'}), 'Unsupported binary frame'), (frame({'kind': 'blob', 'media_type': '<b>'}), '')):
            with self.subTest(data=data[:24]):
                _ws_send_frame(conn, 0x2, data)
                reply = json.loads(_ws_recv_frame(conn)[1])
                self.assertEqual(reply['type'], 'blob:error')
                self.assertIn(text, reply['error'])
        data = frame({'kind': 'blob', 'request_id': 'r', 'media_type': 'image/png'})
        _ws_send_frame(conn, 0x2, data[:9], fin=False)
        _ws_send_frame(conn, 0x0, data[9:])
        ack = json.loads(_ws_recv_frame(conn)[1])
        self.assertEqual((ack['type'], ack['sha256']), ('blob:ack', hashlib.sha256(b'data').hexdigest()))

    def test_selection_and_operation_results_belong_to_the_connected_session(self):
        conn = self.connect('panel-1')
        for kind in ('selection:changed', 'node:changed'):
            _ws_send_frame(conn, 0x1, json.dumps({'type': kind, 'selection': [{'id': '1:2'}, {'id': '1:3'}]}).encode())
        self.assertEqual(self.ask(conn, {'type': 'ping'})['type'], 'pong')
        self.assertEqual(daemon_rpc.rpc_call(self.sock_path, 'sessions.list')['sessions'][0]['selection_count'], 2)
        with mock.patch.object(figma_control, 'result', side_effect=[{'state': 'ok'}, ValueError('claim expired')]) as result:
            self.assertEqual(self.ask(conn, {'type': 'operation:result', 'payload': {'id': 'a', 'session_id': 'panel-1'}}),
                             {'type': 'operation:ack', 'id': 'a', 'ok': True, 'result': {'state': 'ok'}})
            self.assertEqual(self.ask(conn, {'type': 'operation:result', 'id': 'b', 'session_id': 'panel-1'})['error'], 'claim expired')
        self.assertEqual(result.call_args_list[0].args[1], {'id': 'a', 'session_id': 'panel-1'})

    def test_malformed_rpc_requests_get_a_coded_answer(self):
        import schema_ids
        request = {'schema': schema_ids.ID['daemonRpc'], 'id': 'r1', 'method': 'ping'}
        self.assertTrue(self.raw_rpc(json.dumps(request).encode())['ok'])
        for body, code in ((b'[]', 'invalid-request'), (json.dumps({**request, 'schema': 'x'}).encode(), 'invalid-request'),
                           (json.dumps({**request, 'params': []}).encode(), 'invalid-params'), (json.dumps({**request, 'method': 'fly'}).encode(), 'ValueError')):
            with self.subTest(body=body):
                self.assertEqual(self.raw_rpc(body)['error']['code'], code)
        self.assertIsNone(self.raw_rpc(b''))
        self.assertIsNone(self.raw_rpc(b'{'))
        daemon_rpc.rpc_call(self.sock_path, 'blob.put', {'data_base64': base64.b64encode(b'x' * 900).decode()})
        with mock.patch.object(figma_daemon, '_daemon_limits', return_value={**figma_daemon._daemon_limits(), 'maxRpcFrameBytes': 600}):
            reply = self.raw_rpc(json.dumps({**request, 'method': 'blob.get', 'params': {'sha256': hashlib.sha256(b'x' * 900).hexdigest()}}).encode())
        self.assertEqual(reply['error']['code'], 'response-too-large')

    def rpc(self, method, **params):
        return daemon_rpc.rpc_call(self.sock_path, method, params)

    def test_rpc_methods_store_plan_and_judge_in_this_workspace(self):
        digest = hashlib.sha256(b'pixels').hexdigest()
        self.assertFalse(self.rpc('blob.has', sha256=digest)['exists'])
        self.assertEqual(self.rpc('blob.put', data_base64=base64.b64encode(b'pixels').decode(), media_type='image/png')['sha256'], digest)
        self.assertTrue(self.rpc('blob.has', sha256=digest)['exists'])
        self.assertEqual(self.rpc('blob.get', sha256=digest, include_base64=False), {'sha256': digest, 'bytes': 6, 'media_type': 'image/png'})
        self.assertEqual(self.rpc('blob.stat')['blobs'], 1)
        with self.assertRaisesRegex(RuntimeError, 'requires data_base64'):
            self.rpc('blob.put')
        plan = self.rpc('plan.issue', kind='delta-read', file_key='fileabc', page_id='12:1', payload={'nodeIds': ['1:2']})
        self.assertEqual(self.rpc('plan.verify', envelope=plan, expected_file_key='fileabc')['plan_id'], plan['plan_id'])
        with self.assertRaisesRegex(RuntimeError, 'ValueError'):
            self.rpc('plan.verify', envelope=plan, expected_file_key='another')
        self.assertEqual(self.rpc('diff.waive', fingerprint='f1', status='platform-variance', reason='font')['reason'], 'font')
        frame = {'id': '10:20', 'name': 'Home', 'screen': [120, 160], 'nodes': []}
        observed = {'run_id': 'r', 'platform': 'ios', 'tree_status': 'observed', 'screen': [120, 160], 'nodes': [], 'issues': []}
        png = base64.b64encode(_make_png(120, 160, (255, 255, 255))).decode()
        diff = self.rpc('diff.design_device', figma_frame=frame, device_observation=observed, figma_png_base64=png, device_png_base64=png)
        self.assertEqual(diff['platform'], 'ios')
        receipt = self.rpc('diff.signoff', figma_file_key='fileabc', figma_page_id='12:1', figma_revision='7', graph_sha256='a' * 64, target_diffs=[diff])
        self.assertEqual(receipt['reviewer'], 'codex-user')
        self.assertEqual(self.rpc('control.status')['state'], 'idle')
        with self.assertRaisesRegex(RuntimeError, 'KeyError'):
            self.rpc('farm.run')
        manifest = {'schema': daemon_rpc.schema_ids.ID['deviceMatrix'], 'steps': [{'action': 'launch'}],
                    'targets': [{'platform': 'android', 'device': 'emulator-5554', 'app': {'package': 'com.example.shop'}}]}
        self.assertEqual(self.rpc('farm.run', manifest=manifest)['status'], 'approval-required')

    def test_pixel_diff_parameters_are_checked_before_an_image_is_opened(self):
        image = self.base / 'screen.png'
        image.write_bytes(_make_png(4, 4, (0, 0, 0)))
        (self.base / 'link.png').symlink_to(image)
        good = dict(before_path=str(image), hidden_path=str(image), restored_path=str(image), width=4, height=4, crop_x=0, crop_y=0, crop_width=4, crop_height=4)
        for change, message in ((dict(width=None), 'positive integers'), (dict(height=0), 'positive integers'), (dict(crop_x=True), 'Invalid crop parameter: crop_x'),
                                (dict(crop_y=float('inf')), 'Invalid crop'), (dict(before_path=''), 'Invalid image path'), (dict(hidden_path=str(self.base / 'link.png')), 'without symlinks')):
            with self.subTest(message=message, change=str(change)[:40]), self.assertRaisesRegex(ValueError, message):
                figma_daemon._compute_pixel_diff({**good, **change})
        with self.assertRaisesRegex(ValueError, 'Missing diff.pixels'):
            figma_daemon._compute_pixel_diff({})
        self.assertEqual(figma_daemon._compute_pixel_diff(good), {'reason': 'empty-ink'})
        with mock.patch.dict(sys.modules, {'PIL': None}):
            self.assertEqual(figma_daemon._compute_pixel_diff(good), {'reason': 'pillow-unavailable'})

    def dispatch(self, **params):
        """Send a read plan while the caller plays the plugin; the box receives the answer or the error."""
        box = {}

        def run():
            try:
                box['reply'] = self.rpc('plan.dispatch', kind='delta-read', file_key='fileabc', page_id='12:1', payload={'nodeIds': ['1:2']}, **params)
            except RuntimeError as exc:
                box['error'] = str(exc)
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread, box

    def test_a_plan_fails_clearly_without_a_live_matching_session(self):
        for params, message in ((dict(session_id='gone'), 'session-unavailable: no live session gone'), (dict(plan_id='f' * 32), 'Dynamic plan')):
            thread, box = self.dispatch(**params)
            thread.join(5)
            self.assertIn(message, box['error'])
        old = {**figma_workspace.current(self.workspace)['runtime'], 'implementation': 'b' * 64}
        self.connect('panel-old', runtime=old)
        thread, box = self.dispatch(session_id='panel-old')
        thread.join(5)
        self.assertIn('kernel implementation differs', box['error'])

    def test_a_closed_panel_or_no_answer_ends_the_waiting_plan(self):
        conn = self.connect('panel-1')
        thread, box = self.dispatch(session_id='panel-1')
        plan_id = json.loads(_ws_recv_frame(conn)[1])['plan']['plan_id']
        self.assertIn(plan_id, self.runner.daemon.pending_plans)
        _ws_send_frame(conn, 0x8)
        thread.join(5)
        self.assertIn('Plugin session panel-1 disconnected', box['error'])
        self.connect('panel-2')
        thread, box = self.dispatch(session_id='panel-2', timeout=0.05)
        thread.join(5)
        self.assertIn('The plugin did not answer in time.', box['error'])
        self.assertEqual(self.runner.daemon.pending_plans, {})

    def test_an_issued_plan_runs_by_its_id_once_at_a_time(self):
        plan = self.rpc('plan.issue', kind='delta-read', file_key='fileabc', page_id='12:1', payload={'nodeIds': ['1:2']})
        conn = self.connect('panel-1')
        thread, box = self.dispatch(plan_id=plan['plan_id'], session_id='panel-1')
        self.assertEqual(json.loads(_ws_recv_frame(conn)[1])['plan']['plan_id'], plan['plan_id'])
        second, second_box = self.dispatch(plan_id=plan['plan_id'], session_id='panel-1')
        second.join(5)
        self.assertIn('already in flight', second_box['error'])
        _ws_send_frame(conn, 0x1, json.dumps({'type': 'plan:result', 'plan_id': plan['plan_id'], 'status': 'error', 'result': {'reason': 'locked'}}).encode())
        thread.join(5)
        self.assertEqual((box['reply']['status'], box['reply']['result']), ('error', {'reason': 'locked'}))

    def test_stopping_the_daemon_fails_a_waiting_plan(self):
        conn = self.connect('panel-1')
        thread, box = self.dispatch(session_id='panel-1')
        _ws_recv_frame(conn)
        self.assertEqual(asyncio.run_coroutine_threadsafe(self._stop_reports(), self.runner.loop).result(5), 'Daemon is already running')
        thread.join(5)
        self.assertIn('Daemon shutting down', box['error'])
        self.assertFalse(self.sock_path.exists())

    async def _stop_reports(self):
        try:
            await self.runner.daemon.start()
        except RuntimeError as exc:
            message = str(exc)
        await self.runner.daemon.stop()
        await asyncio.sleep(0.05)  # lets the waiting call send its error before the loop ends
        return message

    def test_a_running_socket_is_kept_and_a_stale_one_is_replaced(self):
        with self.assertRaisesRegex(RuntimeError, 'already listening'):
            figma_daemon._prepare_socket_path(self.sock_path)
        stale = self.base / 's.sock'
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(os.fspath(stale))
        figma_daemon._prepare_socket_path(stale)
        self.assertFalse(stale.exists())
        stale.symlink_to(self.sock_path)
        with self.assertRaisesRegex(ValueError, 'symlink daemon socket'):
            figma_daemon._prepare_socket_path(stale)

    def serve(self, **env):
        process = subprocess.Popen([sys.executable, '-B', str(ROOT / 'tools/figma_daemon.py'), 'serve', '--workspace', str(self.workspace)],
                                   env={**os.environ, **env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        return process, json.loads(process.stdout.readline())

    def send(self, client, meta, method, **params):
        client.connect(meta['socket_path'])
        body = json.dumps({'schema': daemon_rpc.schema_ids.ID['daemonRpc'], 'id': 'a', 'method': method, 'params': params}).encode()
        client.sendall(struct.pack('>I', len(body)) + body)

    def send_and_wait(self, client, meta):
        """Ask for something that no panel answers."""
        task = figma_workspace.prepare(self.workspace, 'task-a', 'Read', 'discover', ['--file-key', 'fileA', '--page-id', '12:1'])
        self.send(client, meta, 'control.enqueue_and_wait', key='task-a', operation='read', file_key='fileA', page_id='12:1', revision=task['revision'], timeout=60)
        deadline = time.monotonic() + 10
        while not figma_control._peek_active_operations(self.workspace) and time.monotonic() < deadline:
            time.sleep(0.02)

    def test_serve_command_ends_soon_while_clients_wait_and_keeps_the_files_of_its_successor(self):
        self.runner.stop()
        old, meta = self.serve()
        with socket.socket(socket.AF_UNIX) as idle, socket.socket(socket.AF_UNIX) as waiting:
            idle.connect(meta['socket_path'])
            self.send_and_wait(waiting, meta)
            old.send_signal(signal.SIGTERM)
            deadline = time.monotonic() + 10
            while Path(meta['socket_path']).exists() and time.monotonic() < deadline:
                time.sleep(0.005)
            new, meta = self.serve()
            self.assertEqual(old.wait(15), 0)
        self.assertEqual(daemon_rpc.rpc_call(meta['socket_path'], 'ping')['pid'], new.pid)
        self.assertEqual(json.loads((self.workspace / '.control/daemon.json').read_bytes())['pid'], new.pid)

    def test_a_stopped_daemon_gives_the_device_its_text_size_back(self):
        self.runner.stop()
        size, started = self.base / 'size', self.base / 'started'
        size.write_text('1.15')
        adb = self.base / 'adb'
        # The launch takes longer than the daemon waits for its clients.
        adb.write_text(f"""#!/bin/sh
case "$*" in
  *"settings get system font_scale") cat "{size}";;
  *"settings put system font_scale "*) printf "${{4##* }}" > "{size}";;
  *"am force-stop"*) touch "{started}"; sleep 4;;
esac
""")
        adb.chmod(0o755)
        manifest = {'schema': daemon_rpc.schema_ids.ID['deviceMatrix'], 'axes': {'font_scales': [2.0, 3.0]},
                    'targets': [{'platform': 'android', 'device': 'emulator-5554', 'app': {'package': 'com.example.shop'}}],
                    'steps': [{'action': 'launch', 'wait_sec': 30}]}
        daemon, meta = self.serve(PATH=f'{self.base}{os.pathsep}{os.environ["PATH"]}')
        approval = daemon_rpc.rpc_call(meta['socket_path'], 'farm.plan', {'manifest': manifest})['approval_sha256']
        with socket.socket(socket.AF_UNIX) as run, socket.socket(socket.AF_UNIX) as waiting:
            self.send(run, meta, 'farm.run', manifest=manifest, approval_sha256=approval)
            self.send_and_wait(waiting, meta)
            deadline = time.monotonic() + 10
            while not started.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(size.read_text(), '2.0')
            daemon.send_signal(signal.SIGTERM)
            self.assertEqual(daemon.wait(15), 0)
        self.assertEqual(size.read_text(), '1.15')

    def test_serve_command_runs_until_it_is_terminated(self):
        self.runner.stop()
        process = subprocess.Popen([sys.executable, '-B', str(ROOT / 'tools/figma_daemon.py'), 'serve', '--workspace', str(self.workspace), '--port', '0'],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.kill)
        started = json.loads(process.stdout.readline())
        self.assertTrue(started['serving'])
        self.assertTrue(daemon_rpc.rpc_call(started['socket_path'], 'ping')['ok'])
        process.send_signal(signal.SIGTERM)
        self.assertEqual((process.communicate(timeout=10)[1], process.returncode), ('', 0))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(figma_daemon.main(['serve', '--workspace', str(self.base / 'nothing')]), 2)
        self.assertIn('figma-daemon: ', stderr.getvalue())


class RpcClientTests(unittest.TestCase):
    """The client checks who owns the socket and what comes back before it trusts an answer."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='dm-')
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()

    def serve(self, *replies):
        path = self.folder / 'd.sock'
        path.unlink(missing_ok=True)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(os.fspath(path))
        path.chmod(0o600)
        server.listen()

        def answer():
            for reply in replies:
                try:
                    conn, _ = server.accept()
                except OSError:  # the test ended before it asked for every reply
                    return
                with conn:
                    request = json.loads(_recv_exact(conn, struct.unpack('>I', _recv_exact(conn, 4))[0]))
                    conn.sendall(reply(request) if callable(reply) else reply)
        threading.Thread(target=answer, daemon=True).start()
        return path

    @staticmethod
    def frame(**values):
        def build(request):
            body = json.dumps({'schema': request['schema'], 'id': request['id'], **values}).encode()
            return struct.pack('>I', len(body)) + body
        return build

    def test_bad_answers_are_refused(self):
        path = self.serve(b'', struct.pack('>I', 0), struct.pack('>I', 2) + b'{}', self.frame(ok=True, id='other'), self.frame(ok=False), self.frame(ok=True, result={'n': 1}))
        for error, message in ((ConnectionError, 'closed RPC connection'), (ValueError, 'outside permitted bounds'), (ValueError, 'Malformed daemon RPC'),
                               (ValueError, 'Malformed daemon RPC'), (RuntimeError, 'rpc-error: RPC call failed')):
            with self.subTest(message), self.assertRaisesRegex(error, message):
                daemon_rpc.rpc_call(path, 'ping')
        self.assertEqual(daemon_rpc.rpc_call(path, 'ping'), {'n': 1})

    def test_calls_and_sockets_that_are_not_private_are_refused(self):
        path = self.serve()
        for call, message in ((lambda: daemon_rpc.rpc_call(path, ''), 'method name'), (lambda: daemon_rpc.rpc_call(path, 'ping', []), 'JSON object'),
                              (lambda: daemon_rpc.rpc_call(self.folder / 'none/d.sock', 'ping'), 'does not exist'), (lambda: daemon_rpc.resolve_socket_path('/w', '/' + 'x' * 120), 'AF_UNIX limit')):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                call()
        with mock.patch.object(daemon_rpc.runtime_limits, 'LIMITS', {'daemon': {'maxRpcFrameBytes': 10}}), self.assertRaisesRegex(ValueError, 'exceeds frame byte limit'):
            daemon_rpc.rpc_call(path, 'ping')
        path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, r'owner-only \(0600\)'):
            daemon_rpc.rpc_call(path, 'ping')
        (self.folder / 'plain').write_text('')
        with self.assertRaisesRegex(ValueError, 'not a UNIX domain socket'):
            daemon_rpc.rpc_call(self.folder / 'plain', 'ping')
        (self.folder / 'link').symlink_to(path)
        with self.assertRaisesRegex(ValueError, 'symlink daemon socket'):
            daemon_rpc.rpc_call(self.folder / 'link', 'ping')
        self.folder.chmod(0o755)
        with self.assertRaisesRegex(ValueError, r'owner-only \(0700\)'):
            daemon_rpc.rpc_call(path, 'ping')
        real, link = self.folder / 'real', self.folder / 'alias'
        real.mkdir()
        link.symlink_to(real)
        with self.assertRaisesRegex(ValueError, 'symlink daemon socket directory'):
            daemon_rpc.ensure_socket_parent(link / 'new/d.sock')

    def test_a_waiting_call_outlasts_the_wait_that_it_asked_for(self):
        path = self.serve(*[self.frame(ok=True, result={'state': 'expired'})] * 4)
        for method in ('overlay.dispatch', 'control.enqueue_and_wait'):
            for params, wait in (({'timeout': 30}, 30), ({'key': 'task-a'}, local_endpoint.timeout_seconds('serverRead'))):
                with self.subTest(method, params=params), mock.patch.object(socket.socket, 'settimeout', autospec=True) as settimeout:
                    daemon_rpc.rpc_call(path, method, params)
                    self.assertEqual(settimeout.call_args.args[-1], wait + local_endpoint.timeout_seconds('longPollSlack'))

    def test_a_dispatched_design_batch_waits_for_its_own_deadline(self):
        path = self.serve(self.frame(ok=True, result={'status': 'ok'}), self.frame(ok=True, result={'status': 'rolled-back'}))
        with mock.patch.object(socket.socket, 'settimeout', autospec=True) as settimeout:
            daemon_rpc.rpc_call(path, 'plan.dispatch', {'plan_id': 'p1'})
        self.assertEqual(settimeout.call_args.args[-1], dynamic_plan.default_timeout_seconds('design-ops') + local_endpoint.timeout_seconds('longPollSlack'))
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = daemon_rpc.main(['--workspace', str(self.folder), '--socket', str(path), '--params', '{"plan_id":"p1"}', 'plan.dispatch'])
        self.assertEqual((code, json.loads(stdout.getvalue())), (2, {'status': 'rolled-back'}))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(daemon_rpc.main(['--workspace', str(self.folder), '--params', '{', 'ping']), 2)
        self.assertIn('daemon-rpc: Expecting property name', stderr.getvalue())


if __name__ == '__main__':
    unittest.main()
