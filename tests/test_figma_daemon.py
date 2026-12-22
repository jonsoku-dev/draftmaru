"""Integration tests for ``figma_daemon``, ``ff_rpc``, WS binary blobs, and zero-reopen plan dispatch."""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import blob_store
import dynamic_plan
import ff_rpc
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
        self.daemon = figma_daemon.FigmaFlowDaemon(workspace, port=0)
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
        self._tmp = tempfile.TemporaryDirectory(prefix='ff-')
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
            daemon = figma_daemon.FigmaFlowDaemon(self.workspace, port=0, socket_path=path)
            with self.assertRaisesRegex(ValueError, reason):
                asyncio.run(daemon.start())
        self.assertEqual((notes.read_text(), folder.stat().st_mode & 0o777), ('keep', 0o755))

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
                                           origin='null', protocols=['figma-flow-v2', 'bearer.' + self.token])
        self.assertEqual(code, 101)
        self.assertEqual(hdrs.get('sec-websocket-protocol'), 'figma-flow-v2')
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

            sessions = ff_rpc.rpc_call(self.sock_path, 'sessions.list')
            self.assertEqual(len(sessions['sessions']), 1)
            self.assertEqual(sessions['sessions'][0]['session_id'], 'ws-session-1')
        finally:
            ws.close()

    def test_binary_ffbl_blob_ingest_and_rpc_roundtrip(self):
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
            frame = b'FFBL' + struct.pack('>I', len(header)) + header + raw_bytes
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
            rpc_blob = ff_rpc.rpc_call(self.sock_path, 'blob.get', {'sha256': digest})
            self.assertEqual(base64.b64decode(rpc_blob['data_base64']), raw_bytes)

            # Corrupted SHA-256 rejected gracefully with blob:error.
            bad_header = json.dumps({
                'kind': 'blob',
                'request_id': 'blob-req-bad',
                'media_type': 'image/png',
                'sha256': '0' * 64,
            }).encode('utf-8')
            _ws_send_frame(ws, 0x2, b'FFBL' + struct.pack('>I', len(bad_header)) + bad_header + b'abc')
            op, err_raw, _ = _ws_recv_frame(ws)
            self.assertEqual(op, 0x1)
            self.assertEqual(json.loads(err_raw.decode('utf-8'))['type'], 'blob:error')
        finally:
            ws.close()

    def test_zero_reopen_dynamic_plan_dispatch_and_ff_rpc_cli(self):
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
                'readback': {'schema': 'figma-flow-native-fast-delta-v2', 'nodes': verified['payload']['nodeIds']},
            }).encode('utf-8')
            _ws_send_frame(ws, 0x1, reply)

        worker = threading.Thread(target=plugin_loop, daemon=True)
        worker.start()
        try:
            # Wait briefly until session registers.
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if ff_rpc.rpc_call(self.sock_path, 'sessions.list')['sessions']:
                    break
                time.sleep(0.01)

            dispatched = ff_rpc.rpc_call(self.sock_path, 'plan.dispatch', {
                'kind': 'delta-read',
                'file_key': 'designfile1',
                'page_id': '12:1',
                'payload': {'nodeIds': ['12:5', '12:6']},
            })
            self.assertEqual(dispatched['status'], 'ok')
            self.assertEqual(dispatched['session_id'], 'plugin-live-1')
            self.assertEqual(dispatched['readback']['nodes'], ['12:5', '12:6'])

            cli = subprocess.run(
                [sys.executable, '-B', str(ROOT / 'tools' / 'ff_rpc.py'),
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
        resolved = ff_rpc.resolve_socket_path(deep_ws)
        self.assertLess(len(os.fspath(resolved).encode('utf-8')), 100)
        self.assertEqual(resolved, ff_rpc.resolve_socket_path(deep_ws))

        # Even when TMPDIR itself is long enough to exceed AF_UNIX limits, POSIX falls back to /tmp.
        if os.name == 'posix' and Path('/tmp').is_dir():
            long_tmp = self.base / ('t' * 85)
            long_tmp.mkdir(exist_ok=True)
            old_tempdir = tempfile.tempdir
            try:
                tempfile.tempdir = str(long_tmp)
                resolved_long_tmp = ff_rpc.resolve_socket_path(deep_ws)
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

        diff = ff_rpc.rpc_call(self.sock_path, 'diff.pixels', {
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
            'readback_json': json.dumps({'schema': 'figma-flow-viewer-result-v1', 'operation': 'selection-info'}),
        })
        t.join(timeout=2.0)
        elapsed = time.monotonic() - started
        self.assertFalse(t.is_alive())
        self.assertEqual(wait_result[0]['state'], 'ok')
        self.assertLess(elapsed, 0.5)


if __name__ == '__main__':
    unittest.main()
