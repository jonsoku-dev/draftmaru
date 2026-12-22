#!/usr/bin/env python3
"""Pure-stdlib asyncio persistent daemon (``figma-flowd``) for Figma Flow v2."""
from __future__ import annotations

import argparse
import asyncio
import base64
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import stat
import struct
import sys
import time
from urllib.parse import urlsplit

import blob_store
import design_device_diff
import device_farm
import dynamic_plan
import ff_rpc
import figma_control
import figma_workspace
import live_token_bridge
import local_endpoint
import private_io
import prototype_journey
import runtime_limits
import schema_ids

_WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
_WS_SUBPROTOCOL = 'figma-flow-v2'
_BINARY_MAGIC = b'FFBL'
_U16 = struct.Struct('>H')
_U32 = struct.Struct('>I')
_U64 = struct.Struct('>Q')
_BINARY_PREFIX = struct.Struct('>4sI')
_MAX_HTTP_HEADER_LINES = 64
_MAX_WS_CONTROL_PAYLOAD = 125
_WS_EXT_16 = 126
_WS_EXT_64 = 127
_WS_KEY_BYTES = 16
_MS_PER_SECOND = 1000
_MAX_PIXEL_PATH_BYTES = 4096
_RUNTIME_VERSION_RE = local_endpoint.PACKAGE_VERSION_RE
_HEX32_RE = local_endpoint.OP_ID_RE
_HEX64_RE = local_endpoint.SHA256_RE


def _daemon_limits():
    return runtime_limits.LIMITS['daemon']


def _unmask(mask_key: bytes, data: bytes) -> bytes:
    length = len(data)
    if length == 0:
        return b''
    repeated = (mask_key * ((length >> 2) + 1))[:length]
    return (int.from_bytes(data, 'big') ^ int.from_bytes(repeated, 'big')).to_bytes(length, 'big')


def _encode_ws_frame(opcode: int, payload: bytes = b'') -> bytes:
    length = len(payload)
    first = 0x80 | (opcode & 0x0F)
    if length < _WS_EXT_16:
        header = bytes((first, length))
    elif length <= 0xFFFF:
        header = bytes((first, _WS_EXT_16)) + _U16.pack(length)
    else:
        header = bytes((first, _WS_EXT_64)) + _U64.pack(length)
    return header + payload


@dataclass(eq=False)
class _WsClient:
    writer: asyncio.StreamWriter
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    session_id: str | None = None
    connected_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)


@dataclass
class _PluginSession:
    session_id: str
    file_key: str
    page_id: str
    runtime: dict | None
    client: _WsClient
    connected_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    selection: list = field(default_factory=list)

    def summary(self) -> dict:
        return {
            'session_id': self.session_id,
            'file_key': self.file_key,
            'page_id': self.page_id,
            'runtime': self.runtime,
            'connected_at': self.connected_at,
            'last_seen': self.last_seen,
            'selection_count': len(self.selection),
        }


def _validate_runtime(runtime) -> dict | None:
    if runtime is None:
        return None
    if (not isinstance(runtime, dict)
            or set(runtime) != {'version', 'implementation', 'generation'}
            or not isinstance(runtime['version'], str)
            or not _RUNTIME_VERSION_RE.fullmatch(runtime['version'])
            or not isinstance(runtime['implementation'], str)
            or not _HEX64_RE.fullmatch(runtime['implementation'])
            or not isinstance(runtime['generation'], str)
            or not _HEX32_RE.fullmatch(runtime['generation'])):
        raise ValueError('Invalid native runtime identity')
    return dict(runtime)


def _compute_pixel_diff(params: dict) -> dict:
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return {'reason': 'pillow-unavailable'}

    required = ('before_path', 'hidden_path', 'restored_path',
                'width', 'height', 'crop_x', 'crop_y', 'crop_width', 'crop_height')
    if any(key not in params for key in required):
        raise ValueError('Missing diff.pixels parameters')

    paths = []
    for key in ('before_path', 'hidden_path', 'restored_path'):
        raw_path = params[key]
        if not isinstance(raw_path, str) or not raw_path or len(raw_path) > _MAX_PIXEL_PATH_BYTES:
            raise ValueError(f'Invalid image path parameter: {key}')
        candidate = Path(raw_path).expanduser().absolute()
        if candidate.is_symlink() or any(parent.is_symlink() for parent in candidate.parents) or not candidate.is_file():
            raise ValueError(f'Image path must be an existing regular file without symlinks: {key}')
        paths.append(candidate)

    width, height = params['width'], params['height']
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise ValueError('Pixel diff dimensions must be positive integers')

    crop_vals = []
    for key in ('crop_x', 'crop_y', 'crop_width', 'crop_height'):
        val = params[key]
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            raise ValueError(f'Invalid crop parameter: {key}')
        crop_vals.append(float(val))
    crop_x, crop_y, crop_width, crop_height = crop_vals

    with Image.open(paths[0]) as b_im, Image.open(paths[1]) as h_im, Image.open(paths[2]) as r_im:
        before, hidden, restored = b_im.convert('RGB'), h_im.convert('RGB'), r_im.convert('RGB')
    if any(image.size != (width, height) for image in (before, hidden, restored)):
        return {'reason': 'unexpected-screenshot-size'}

    left = max(0, int(crop_x))
    top = max(0, int(crop_y))
    right = min(width, int(crop_x + crop_width + 0.999999))
    bottom = min(height, int(crop_y + crop_height + 0.999999))
    if right <= left or bottom <= top:
        return {'reason': 'empty-crop'}

    before_crop = before.crop((left, top, right, bottom))
    hidden_crop = hidden.crop((left, top, right, bottom))
    restored_crop = restored.crop((left, top, right, bottom))
    if ImageChops.difference(before_crop, restored_crop).getbbox():
        return {'reason': 'unstable-render'}

    diff = ImageChops.difference(before_crop, hidden_crop)
    largest = ImageChops.lighter(ImageChops.lighter(diff.getchannel('R'), diff.getchannel('G')), diff.getchannel('B'))
    ink = largest.point(lambda value: 255 if value > 0 else 0).getbbox()
    if not ink:
        return {'reason': 'empty-ink'}

    ink_left, ink_top, ink_right, ink_bottom = ink
    if ink_left == 0 or ink_top == 0 or ink_right == right - left or ink_bottom == bottom - top:
        return {'reason': 'ink-touches-crop-edge'}
    return {
        'paintedRect': {
            'x': left + ink_left,
            'y': top + ink_top,
            'width': ink_right - ink_left,
            'height': ink_bottom - ink_top,
        }
    }


def _prepare_socket_path(sock_path: Path) -> None:
    if sock_path.is_symlink():
        raise ValueError('Refusing symlink daemon socket')
    if not sock_path.exists():
        return
    if not stat.S_ISSOCK(sock_path.stat().st_mode):
        raise ValueError(f'Refusing to replace a file that is not a socket: {sock_path}')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(local_endpoint.timeout_seconds('probe'))
        try:
            probe.connect(os.fspath(sock_path))
        except (ConnectionRefusedError, FileNotFoundError):
            sock_path.unlink(missing_ok=True)
            return
    raise RuntimeError(f'Daemon already listening on {sock_path}')


class FigmaFlowDaemon:
    """Persistent asyncio daemon handling UDS JSON-RPC, WebSocket push, binary blobs, and dynamic plans."""

    def __init__(self, workspace_root: Path, *, port: int | None = None, socket_path: Path | None = None):
        self.workspace_root = figma_workspace.private_dir(workspace_root)
        self._requested_port = port
        self._requested_socket_path = socket_path
        self.socket_path: Path | None = None
        self.ws_port: int | None = None
        self._token: str = ''
        self._kernel_sha: str = ''
        self._ws_server: asyncio.AbstractServer | None = None
        self._uds_server: asyncio.AbstractServer | None = None
        self._ws_clients: set[_WsClient] = set()
        self.ws_sessions: dict[str, _PluginSession] = {}
        self.pending_plans: dict[str, tuple[str, asyncio.Future]] = {}
        self._event_subscribers: set[asyncio.Queue] = set()
        self._started_monotonic: float = 0.0
        self._running = False

    async def start(self) -> dict:
        if self._running:
            raise RuntimeError('Daemon is already running')
        config = figma_control.config(self.workspace_root)
        with figma_workspace.locked(self.workspace_root):
            figma_control._adopt_dynamic_plans_unlocked(self.workspace_root)
        self._token = config['token']
        self._kernel_sha = figma_workspace.trusted_sources()
        bind_port = config['port'] if self._requested_port is None else self._requested_port
        if bind_port != 0:
            figma_workspace.checked_port(bind_port)

        sock_path = ff_rpc.resolve_socket_path(self.workspace_root, self._requested_socket_path)
        _prepare_socket_path(sock_path)
        ff_rpc.ensure_socket_parent(sock_path)

        max_ws = _daemon_limits()['maxWsFrameBytes']
        self._ws_server = await asyncio.start_server(
            self._handle_ws_client,
            host=local_endpoint.BIND_HOST,
            port=bind_port,
            limit=max_ws,
        )
        self.ws_port = self._ws_server.sockets[0].getsockname()[1]

        self._uds_server = await asyncio.start_unix_server(
            self._handle_rpc_client,
            path=os.fspath(sock_path),
            limit=_daemon_limits()['maxRpcFrameBytes'],
        )
        if os.name == 'posix':
            os.chmod(sock_path, private_io.PRIVATE_FILE_MODE)

        self.socket_path = sock_path
        self._started_monotonic = time.monotonic()
        self._running = True

        metadata = {
            'pid': os.getpid(),
            'ws_port': self.ws_port,
            'socket_path': os.fspath(sock_path),
            'started_at': time.time(),
        }
        control_dir = figma_workspace.private_dir(self.workspace_root / '.control', create=True)
        private_io.atomic_write_json(control_dir / 'daemon.json', metadata, create_parent=False)
        return metadata

    async def stop(self) -> None:
        self._running = False
        for plan_id, (_sid, fut) in list(self.pending_plans.items()):
            if not fut.done():
                fut.set_exception(ConnectionError('Daemon shutting down'))
            self.pending_plans.pop(plan_id, None)

        for client in list(self._ws_clients):
            try:
                await self._send_ws_frame(client, 0x8, _U16.pack(1001))
            except OSError:
                pass
            try:
                client.writer.close()
            except OSError:
                pass

        for server in (self._uds_server, self._ws_server):
            if server is not None:
                server.close()
                try:
                    await server.wait_closed()
                except OSError:
                    pass

        self._ws_server = None
        self._uds_server = None
        self.ws_sessions.clear()
        self._ws_clients.clear()

        if self.socket_path is not None and not self.socket_path.is_symlink():
            self.socket_path.unlink(missing_ok=True)
        daemon_meta = self.workspace_root / '.control' / 'daemon.json'
        if daemon_meta.exists() and not daemon_meta.is_symlink():
            daemon_meta.unlink(missing_ok=True)

    async def _send_ws_frame(self, client: _WsClient, opcode: int, payload: bytes = b'') -> None:
        frame = _encode_ws_frame(opcode, payload)
        async with client.lock:
            client.writer.write(frame)
            await client.writer.drain()

    async def _send_ws_json(self, client: _WsClient, data: dict) -> None:
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
        await self._send_ws_frame(client, 0x1, raw)

    def _emit_event(self, event: dict) -> None:
        for queue in list(self._event_subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def _send_http_rejection(self, writer: asyncio.StreamWriter, status_line: str) -> None:
        raw = (
            f'HTTP/1.1 {status_line}\r\n'
            'Content-Length: 0\r\n'
            'Cache-Control: no-store\r\n'
            'Connection: close\r\n\r\n'
        ).encode('ascii')
        writer.write(raw)
        await writer.drain()

    def _authorize_ws(self, headers: dict[str, str]) -> tuple[bool, str | None]:
        host = headers.get('host', '').strip()
        if self.ws_port is None or host not in local_endpoint.accepted_host_headers(self.ws_port):
            return False, None

        origin = headers.get('origin')
        if origin is not None and origin.strip() not in local_endpoint.FIGMA_ORIGINS:
            return False, None

        auth = headers.get('authorization', '')
        auth_ok = auth.startswith('Bearer ') and hmac.compare_digest(auth[7:].strip(), self._token)

        raw_protos = headers.get('sec-websocket-protocol', '')
        offered = [part.strip() for part in raw_protos.split(',') if part.strip()]
        matched_bearer_proto = None
        for proto in offered:
            if proto.startswith('bearer.') and hmac.compare_digest(proto[7:], self._token):
                matched_bearer_proto = proto
                break

        if not (auth_ok or matched_bearer_proto):
            return False, None

        selected_proto = None
        if offered:
            if _WS_SUBPROTOCOL in offered:
                selected_proto = _WS_SUBPROTOCOL
            elif matched_bearer_proto is not None:
                selected_proto = matched_bearer_proto
        return True, selected_proto

    async def _handle_ws_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        limits = _daemon_limits()
        max_header = limits['binaryHeaderMaxBytes']
        max_ws = limits['maxWsFrameBytes']
        handshake_timeout = local_endpoint.timeout_seconds('probe')
        client = _WsClient(writer=writer)
        try:
            request_line = await asyncio.wait_for(reader.readline(), timeout=handshake_timeout)
            if not request_line or len(request_line) > max_header:
                await self._send_http_rejection(writer, '400 Bad Request')
                return
            parts = request_line.decode('latin-1').rstrip('\r\n').split(' ')
            if len(parts) != 3 or parts[0] != 'GET' or not parts[2].startswith('HTTP/1.'):
                await self._send_http_rejection(writer, '400 Bad Request')
                return
            target_path = urlsplit(parts[1]).path
            if target_path != local_endpoint.WS_CONTROL_ROUTE:
                await self._send_http_rejection(writer, '404 Not Found')
                return

            headers: dict[str, str] = {}
            total_bytes = len(request_line)
            for _ in range(_MAX_HTTP_HEADER_LINES):
                line = await asyncio.wait_for(reader.readline(), timeout=handshake_timeout)
                if not line:
                    await self._send_http_rejection(writer, '400 Bad Request')
                    return
                total_bytes += len(line)
                if total_bytes > max_header:
                    await self._send_http_rejection(writer, '431 Request Header Fields Too Large')
                    return
                if line in (b'\r\n', b'\n'):
                    break
                decoded = line.decode('latin-1').rstrip('\r\n')
                if ':' not in decoded:
                    await self._send_http_rejection(writer, '400 Bad Request')
                    return
                name, val = decoded.split(':', 1)
                lname = name.strip().lower()
                headers[lname] = f'{headers[lname]}, {val.strip()}' if lname in headers else val.strip()
            else:
                await self._send_http_rejection(writer, '431 Request Header Fields Too Large')
                return

            authorized, selected_proto = self._authorize_ws(headers)
            if not authorized:
                await self._send_http_rejection(writer, '403 Forbidden')
                return

            upgrade = headers.get('upgrade', '').lower()
            conn_tokens = {item.strip().lower() for item in headers.get('connection', '').split(',')}
            ws_version = headers.get('sec-websocket-version', '').strip()
            ws_key = headers.get('sec-websocket-key', '').strip()
            try:
                decoded_key = base64.b64decode(ws_key, validate=True)
            except ValueError:
                decoded_key = b''
            if upgrade != 'websocket' or 'upgrade' not in conn_tokens or ws_version != '13' or len(decoded_key) != _WS_KEY_BYTES:
                await self._send_http_rejection(writer, '400 Bad Request')
                return

            if len(self._ws_clients) >= limits['maxWsClients']:
                await self._send_http_rejection(writer, '503 Service Unavailable')
                return

            accept = base64.b64encode(hashlib.sha1((ws_key + _WS_GUID).encode('ascii')).digest()).decode('ascii')
            response_lines = [
                'HTTP/1.1 101 Switching Protocols',
                'Upgrade: websocket',
                'Connection: Upgrade',
                f'Sec-WebSocket-Accept: {accept}',
            ]
            if selected_proto is not None:
                response_lines.append(f'Sec-WebSocket-Protocol: {selected_proto}')
            response_lines.extend(('', ''))
            writer.write('\r\n'.join(response_lines).encode('ascii'))
            await writer.drain()

            raw_sock = writer.get_extra_info('socket')
            if raw_sock is not None:
                try:
                    raw_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except OSError:
                    pass

            self._ws_clients.add(client)
            frag_opcode = None
            frag_chunks: list[bytes] = []
            frag_size = 0

            while True:
                try:
                    header_bytes = await reader.readexactly(2)
                except asyncio.IncompleteReadError:
                    break
                b1, b2 = header_bytes
                fin = bool(b1 & 0x80)
                if b1 & 0x70:
                    await self._send_ws_frame(client, 0x8, _U16.pack(1002))
                    break
                opcode = b1 & 0x0F
                masked = bool(b2 & 0x80)
                length = b2 & 0x7F
                if not masked:
                    await self._send_ws_frame(client, 0x8, _U16.pack(1002))
                    break
                if length == _WS_EXT_16:
                    length = _U16.unpack(await reader.readexactly(2))[0]
                elif length == _WS_EXT_64:
                    length = _U64.unpack(await reader.readexactly(8))[0]

                if length > max_ws:
                    await self._send_ws_frame(client, 0x8, _U16.pack(1009))
                    break

                if opcode >= 0x8:
                    if not fin or length > _MAX_WS_CONTROL_PAYLOAD:
                        await self._send_ws_frame(client, 0x8, _U16.pack(1002))
                        break
                    mask_key = await reader.readexactly(4)
                    payload = _unmask(mask_key, await reader.readexactly(length) if length else b'')
                    client.last_seen = time.time()
                    if opcode == 0x8:
                        close_payload = payload[:2] if len(payload) >= 2 else b''
                        await self._send_ws_frame(client, 0x8, close_payload)
                        break
                    if opcode == 0x9:
                        await self._send_ws_frame(client, 0xA, payload)
                    continue

                mask_key = await reader.readexactly(4)
                payload = _unmask(mask_key, await reader.readexactly(length) if length else b'')
                client.last_seen = time.time()

                if opcode in (0x1, 0x2):
                    if frag_opcode is not None:
                        await self._send_ws_frame(client, 0x8, _U16.pack(1002))
                        break
                    if fin:
                        if opcode == 0x1:
                            await self._handle_ws_text(client, payload)
                        else:
                            await self._handle_ws_binary(client, payload)
                    else:
                        frag_opcode = opcode
                        frag_chunks = [payload]
                        frag_size = len(payload)
                elif opcode == 0x0:
                    if frag_opcode is None:
                        await self._send_ws_frame(client, 0x8, _U16.pack(1002))
                        break
                    frag_size += len(payload)
                    if frag_size > max_ws:
                        await self._send_ws_frame(client, 0x8, _U16.pack(1009))
                        break
                    frag_chunks.append(payload)
                    if fin:
                        full = b''.join(frag_chunks)
                        done_opcode = frag_opcode
                        frag_opcode = None
                        frag_chunks = []
                        frag_size = 0
                        if done_opcode == 0x1:
                            await self._handle_ws_text(client, full)
                        else:
                            await self._handle_ws_binary(client, full)
                else:
                    await self._send_ws_frame(client, 0x8, _U16.pack(1003))
                    break
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError, UnicodeDecodeError):
            pass
        finally:
            self._ws_clients.discard(client)
            sid = client.session_id
            if sid and self.ws_sessions.get(sid) is not None and self.ws_sessions[sid].client is client:
                self.ws_sessions.pop(sid, None)
                for plan_id, (owner_sid, fut) in list(self.pending_plans.items()):
                    if owner_sid == sid and not fut.done():
                        fut.set_exception(ConnectionError(f'Plugin session {sid} disconnected'))
                        self.pending_plans.pop(plan_id, None)
            try:
                writer.close()
                await writer.wait_closed()
            except OSError:
                pass

    async def _handle_ws_text(self, client: _WsClient, payload: bytes) -> None:
        try:
            msg = json.loads(payload.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            await self._send_ws_json(client, {'type': 'error', 'error': 'Invalid JSON message'})
            return
        if not isinstance(msg, dict) or not isinstance(msg.get('type'), str):
            await self._send_ws_json(client, {'type': 'error', 'error': 'Message object with type required'})
            return

        msg_type = msg['type']
        if msg_type == 'session:hello':
            try:
                sid = local_endpoint.identity(msg.get('session_id'), 'plugin session')
                file_key = msg.get('file_key')
                page_id = msg.get('page_id')
                local_endpoint.scope(file_key, page_id, '0' * 64)
                runtime = _validate_runtime(msg.get('runtime'))
            except ValueError as exc:
                await self._send_ws_json(client, {'type': 'session:error', 'error': str(exc)})
                return
            client.session_id = sid
            session = _PluginSession(
                session_id=sid,
                file_key=file_key,
                page_id=page_id,
                runtime=runtime,
                client=client,
            )
            self.ws_sessions[sid] = session
            await self._send_ws_json(client, {
                'type': 'session:ack',
                'session_id': sid,
                'file_key': file_key,
                'page_id': page_id,
                'server_time': time.time(),
                'ws_protocol': 2,
            })
            return

        if msg_type == 'plan:result':
            plan_id = msg.get('plan_id')
            if not isinstance(plan_id, str) or client.session_id is None:
                return
            expected_sid, fut = self.pending_plans.get(plan_id, (None, None))
            if fut is not None and not fut.done():
                if client.session_id == expected_sid:
                    fut.set_result(msg)
                return
            try:
                await asyncio.to_thread(figma_control._settle_direct_plan, self.workspace_root, plan_id, client.session_id,
                                        self._plan_readback(msg) if msg.get('status', 'ok') == 'ok' else None)
            except (OSError, ValueError) as exc:
                await self._send_ws_json(client, {'type': 'error', 'error': str(exc)})
            return

        if msg_type == 'operation:result':
            op_payload = msg.get('payload') if isinstance(msg.get('payload'), dict) else {
                key: value for key, value in msg.items() if key != 'type'
            }
            if client.session_id is None or op_payload.get('session_id') != client.session_id:
                await self._send_ws_json(client, {
                    'type': 'operation:ack',
                    'id': op_payload.get('id'),
                    'ok': False,
                    'error': 'Session mismatch for operation result',
                })
                return
            try:
                accepted = await asyncio.to_thread(figma_control.result, self.workspace_root, op_payload)
                await self._send_ws_json(client, {
                    'type': 'operation:ack',
                    'id': op_payload.get('id'),
                    'ok': True,
                    'result': accepted,
                })
            except (OSError, ValueError, TypeError, KeyError) as exc:
                await self._send_ws_json(client, {
                    'type': 'operation:ack',
                    'id': op_payload.get('id'),
                    'ok': False,
                    'error': str(exc),
                })
            return

        if msg_type in ('selection:changed', 'node:changed'):
            sid = client.session_id
            session = self.ws_sessions.get(sid) if sid else None
            if session is None:
                return
            session.last_seen = time.time()
            if msg_type == 'selection:changed' and isinstance(msg.get('selection'), list):
                session.selection = list(msg['selection'])
            self._emit_event({
                'type': msg_type,
                'session_id': sid,
                'file_key': session.file_key,
                'page_id': session.page_id,
                'payload': msg,
            })
            return

        if msg_type == 'ping':
            await self._send_ws_json(client, {'type': 'pong', 'ts': time.time()})

    async def _handle_ws_binary(self, client: _WsClient, frame_bytes: bytes) -> None:
        max_header = _daemon_limits()['binaryHeaderMaxBytes']
        if len(frame_bytes) < _BINARY_PREFIX.size:
            await self._send_ws_json(client, {'type': 'blob:error', 'error': 'Binary frame header truncated'})
            return
        magic, header_len = _BINARY_PREFIX.unpack_from(frame_bytes, 0)
        if magic != _BINARY_MAGIC or header_len == 0 or header_len > max_header or _BINARY_PREFIX.size + header_len > len(frame_bytes):
            await self._send_ws_json(client, {'type': 'blob:error', 'error': 'Invalid binary frame header'})
            return
        try:
            header = json.loads(frame_bytes[_BINARY_PREFIX.size:_BINARY_PREFIX.size + header_len].decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            await self._send_ws_json(client, {'type': 'blob:error', 'error': 'Invalid binary JSON header'})
            return
        if not isinstance(header, dict) or header.get('kind') != 'blob':
            await self._send_ws_json(client, {'type': 'blob:error', 'error': 'Unsupported binary frame kind'})
            return

        request_id = header.get('request_id')
        node_id = header.get('node_id')
        raw_payload = memoryview(frame_bytes)[_BINARY_PREFIX.size + header_len:]
        expected_sha = header.get('sha256')
        if expected_sha is not None:
            if not isinstance(expected_sha, str) or hashlib.sha256(raw_payload).hexdigest() != expected_sha:
                await self._send_ws_json(client, {
                    'type': 'blob:error',
                    'request_id': request_id,
                    'error': 'Binary blob SHA-256 mismatch',
                })
                return

        media_type = header.get('media_type', 'application/octet-stream')
        try:
            stored = await asyncio.to_thread(
                blob_store.put_blob,
                self.workspace_root,
                raw_payload,
                media_type=media_type,
            )
            await self._send_ws_json(client, {
                'type': 'blob:ack',
                'request_id': request_id,
                'node_id': node_id,
                **stored,
            })
        except (OSError, ValueError) as exc:
            await self._send_ws_json(client, {
                'type': 'blob:error',
                'request_id': request_id,
                'error': str(exc),
            })

    async def _handle_rpc_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        max_rpc = _daemon_limits()['maxRpcFrameBytes']
        try:
            header = await reader.readexactly(_U32.size)
            length = _U32.unpack(header)[0]
            if length == 0 or length > max_rpc:
                return
            raw = await reader.readexactly(length)
            req = json.loads(raw.decode('utf-8'))
            req_id = req.get('id') if isinstance(req, dict) else None
            if (not isinstance(req, dict)
                    or req.get('schema') != schema_ids.ID['daemonRpc']
                    or not isinstance(req_id, str)
                    or not isinstance(req.get('method'), str)):
                reply = {
                    'schema': schema_ids.ID['daemonRpc'],
                    'id': req_id if isinstance(req_id, str) else '',
                    'ok': False,
                    'error': {'code': 'invalid-request', 'message': 'Malformed daemon RPC request'},
                }
            else:
                params = req.get('params')
                if params is None:
                    params = {}
                if not isinstance(params, dict):
                    reply = {
                        'schema': schema_ids.ID['daemonRpc'],
                        'id': req_id,
                        'ok': False,
                        'error': {'code': 'invalid-params', 'message': 'RPC params must be a JSON object'},
                    }
                else:
                    try:
                        result = await self._dispatch_rpc(req['method'], params)
                        reply = {'schema': schema_ids.ID['daemonRpc'], 'id': req_id, 'ok': True, 'result': result}
                    except Exception as exc:
                        code = getattr(exc, 'code', None) or type(exc).__name__
                        reply = {
                            'schema': schema_ids.ID['daemonRpc'],
                            'id': req_id,
                            'ok': False,
                            'error': {'code': code, 'message': str(exc)},
                        }
            encoded = json.dumps(reply, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
            if len(encoded) > max_rpc:
                fallback = {
                    'schema': schema_ids.ID['daemonRpc'],
                    'id': req_id if isinstance(req_id, str) else '',
                    'ok': False,
                    'error': {'code': 'response-too-large', 'message': 'RPC reply exceeds frame limit'},
                }
                encoded = json.dumps(fallback, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            writer.write(_U32.pack(len(encoded)) + encoded)
            await writer.drain()
        except (asyncio.IncompleteReadError, OSError, ValueError, UnicodeDecodeError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except OSError:
                pass

    def _select_session(self, file_key: str, page_id: str, session_id: str | None = None) -> _PluginSession:
        if session_id is not None:
            session = self.ws_sessions.get(session_id)
            if session is None or (session.file_key, session.page_id) != (file_key, page_id):
                raise RuntimeError(f'session-unavailable: no live session {session_id} for {file_key}/{page_id}')
            return session
        matches = [
            session for session in self.ws_sessions.values()
            if (session.file_key, session.page_id) == (file_key, page_id)
        ]
        if not matches:
            raise RuntimeError(f'session-unavailable: no live plugin session for {file_key}/{page_id}')
        matches.sort(key=lambda item: item.last_seen, reverse=True)
        return matches[0]

    async def _dispatch_rpc(self, method: str, params: dict) -> dict:
        if method == 'ping':
            return {
                'ok': True,
                'pid': os.getpid(),
                'uptime_ms': round((time.monotonic() - self._started_monotonic) * _MS_PER_SECOND, 2),
                'ws_port': self.ws_port,
                'ws_clients': len(self._ws_clients),
                'active_sessions': len(self.ws_sessions),
            }

        if method == 'sessions.list':
            return {'sessions': [session.summary() for session in self.ws_sessions.values()]}

        if method == 'blob.put':
            encoded = params.get('data_base64')
            if not isinstance(encoded, str):
                raise ValueError('blob.put requires data_base64')
            raw = base64.b64decode(encoded.encode('ascii'), validate=True)
            media_type = params.get('media_type', 'application/octet-stream')
            return await asyncio.to_thread(blob_store.put_blob, self.workspace_root, raw, media_type=media_type)

        if method == 'blob.get':
            digest = params.get('sha256')
            include_base64 = params.get('include_base64', True)
            raw = await asyncio.to_thread(blob_store.get_blob, self.workspace_root, digest)
            meta = await asyncio.to_thread(blob_store.get_blob_meta, self.workspace_root, digest)
            reply = {
                'sha256': digest,
                'bytes': len(raw),
                'media_type': meta['media_type'] if meta else 'application/octet-stream',
            }
            if include_base64:
                reply['data_base64'] = base64.b64encode(raw).decode('ascii')
            return reply

        if method == 'blob.has':
            digest = params.get('sha256')
            return {'sha256': digest, 'exists': await asyncio.to_thread(blob_store.has_blob, self.workspace_root, digest)}

        if method == 'blob.stat':
            return await asyncio.to_thread(blob_store.stat_store, self.workspace_root)

        if method == 'plan.issue':
            return await asyncio.to_thread(
                dynamic_plan.issue_plan,
                self.workspace_root,
                kind=params.get('kind'),
                file_key=params.get('file_key'),
                page_id=params.get('page_id'),
                payload=params.get('payload'),
                ttl_seconds=params.get('ttl_seconds'),
                target_kernel_sha256=params.get('target_kernel_sha256') or self._kernel_sha,
                token=self._token,
            )

        if method == 'plan.verify':
            return dynamic_plan.verify_plan(
                self.workspace_root,
                params.get('envelope'),
                expected_file_key=params.get('expected_file_key'),
                expected_page_id=params.get('expected_page_id'),
                expected_kernel_sha256=params.get('expected_kernel_sha256'),
                token=self._token,
            )

        if method == 'plan.dispatch':
            return await self._dispatch_dynamic_plan(params)

        if method == 'overlay.dispatch':
            overlay_params = {
                **params,
                'kind': 'device-overlay',
            }
            return await self._dispatch_dynamic_plan(overlay_params)

        if method == 'farm.plan':
            return await asyncio.to_thread(device_farm.plan_matrix, params['manifest'])

        if method == 'farm.run':
            return await device_farm.run_matrix(
                self.workspace_root,
                params['manifest'],
                approval_sha256=params.get('approval_sha256'),
                max_parallel=params.get('max_parallel'),
                store_blobs=bool(params.get('store_blobs', True)),
            )

        if method == 'diff.design_device':
            return await asyncio.to_thread(
                design_device_diff.compare_design_and_device,
                self.workspace_root,
                figma_frame=params['figma_frame'],
                device_observation=params['device_observation'],
                figma_png=base64.b64decode(params['figma_png_base64']) if params.get('figma_png_base64') else None,
                device_png=base64.b64decode(params['device_png_base64']) if params.get('device_png_base64') else None,
                policy=params.get('policy'),
                tolerances=params.get('tolerances'),
            )

        if method == 'diff.waive':
            return await asyncio.to_thread(
                design_device_diff.record_verdict,
                self.workspace_root,
                fingerprint=params['fingerprint'],
                status=params['status'],
                reason=params.get('reason', ''),
                reviewer=params.get('reviewer', 'codex-user'),
                platform=params.get('platform'),
                axis=params.get('axis'),
            )

        if method == 'diff.signoff':
            return await asyncio.to_thread(
                design_device_diff.create_signoff,
                self.workspace_root,
                figma_file_key=params['figma_file_key'],
                figma_page_id=params['figma_page_id'],
                figma_revision=params['figma_revision'],
                graph_sha256=params['graph_sha256'],
                target_diffs=params['target_diffs'],
                reviewer=params.get('reviewer', 'codex-user'),
                notes=params.get('notes', ''),
            )

        if method == 'diff.verify_signoff':
            return await asyncio.to_thread(
                design_device_diff.verify_signoff,
                self.workspace_root,
                params['receipt'],
                expected_figma_revision=params.get('expected_figma_revision'),
                expected_graph_sha256=params.get('expected_graph_sha256'),
            )

        if method == 'journey.compile':
            return await asyncio.to_thread(
                prototype_journey.compile_journey,
                params['figma_doc'],
                start_flow_id=params.get('start_flow_id'),
                max_steps=params.get('max_steps'),
            )

        if method == 'tokens.preview':
            return await asyncio.to_thread(
                live_token_bridge.emit_preview,
                self.workspace_root,
                params['patch'],
                formats=params.get('formats', live_token_bridge.SUPPORTED_FORMATS),
            )

        if method == 'control.enqueue_and_wait':
            timeout = params.get('timeout', local_endpoint.timeout_seconds('serverRead'))
            req = await asyncio.to_thread(
                figma_control.enqueue,
                self.workspace_root,
                params['key'],
                params['operation'],
                params['file_key'],
                params['page_id'],
                params['revision'],
                timeout,
                focus_page=params.get('focus_page', False),
                fresh=params.get('fresh', False),
                selected_ids=params.get('selected_ids'),
                plan_sha256=params.get('plan_sha256'),
                viewer_options=params.get('viewer_options'),
                handoff_manifest_sha256=params.get('handoff_manifest_sha256'),
            )
            return await asyncio.to_thread(figma_control.wait_for_operation, self.workspace_root, req['id'], timeout)

        if method == 'control.status':
            return await asyncio.to_thread(
                figma_control.status,
                self.workspace_root,
                params.get('operation_id'),
                file_key=params.get('file_key'),
            )

        if method == 'diff.pixels':
            return await asyncio.to_thread(_compute_pixel_diff, params)

        raise ValueError(f'Unknown daemon RPC method: {method}')

    @staticmethod
    def _plan_readback(reply: dict):
        return reply.get('readback') if 'readback' in reply else reply.get('result')

    async def _dispatch_dynamic_plan(self, params: dict) -> dict:
        if 'envelope' in params or 'plan' in params:
            candidate = params.get('envelope', params.get('plan'))
            envelope = dynamic_plan.verify_plan(self.workspace_root, candidate, token=self._token)
        elif 'plan_id' in params:
            loaded = await asyncio.to_thread(dynamic_plan.load_plan, self.workspace_root, params['plan_id'])
            envelope = dynamic_plan.verify_plan(self.workspace_root, loaded, token=self._token)
        else:
            envelope = dynamic_plan.issue_plan(
                self.workspace_root,
                kind=params.get('kind'),
                file_key=params.get('file_key'),
                page_id=params.get('page_id'),
                payload=params.get('payload'),
                ttl_seconds=params.get('ttl_seconds'),
                target_kernel_sha256=params.get('target_kernel_sha256') or self._kernel_sha,
                token=self._token,
                persist=bool(params.get('persist', False)),
            )

        timeout = params.get('timeout')
        wait_seconds = dynamic_plan.default_timeout_seconds(envelope['kind']) if timeout is None else float(timeout)
        try:
            if envelope['kind'] in dynamic_plan.DESIGN_KINDS:
                # Only the control server records claims, uncertain writes and their reconciliation.
                raise RuntimeError('Design plans run through control polling; omit session_id')
            session = self._select_session(envelope['file_key'], envelope['page_id'], params.get('session_id'))
        except (ValueError, RuntimeError):
            if params.get('session_id') is not None:
                raise
            via_control = await asyncio.to_thread(
                figma_control.run_dynamic_plan,
                self.workspace_root,
                envelope=envelope,
                timeout=wait_seconds,
            )
            if via_control.get('state') != 'ok':
                raise RuntimeError(f"{via_control.get('error') or 'No answer'} (plan {envelope['plan_id']}, {via_control.get('state')})")
            batch = (via_control.get('result') or {}).get('status')
            changed = envelope['kind'] != 'design-ops' or batch in dynamic_plan.DESIGN_OPS_SUCCESS
            return {
                'plan_id': envelope['plan_id'],
                'session_id': via_control.get('session_id'),
                'status': 'ok' if changed else batch or 'error',
                'transport': 'control-poll',
                'readback': via_control.get('result'),
            }
        if session.runtime and session.runtime.get('implementation') != envelope['target_kernel_sha256']:
            raise ValueError('Connected plugin kernel implementation differs from dynamic plan target_kernel_sha256')

        plan_id = envelope['plan_id']
        if plan_id in self.pending_plans:
            raise RuntimeError(f'Dynamic plan {plan_id} is already in flight')

        mutating = dynamic_plan.is_mutating(envelope['kind'], envelope['payload'])
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self.pending_plans[plan_id] = (session.session_id, fut)
        claimed = False
        try:
            if mutating:
                # Written before the plugin sees the plan, so a daemon that dies now still knows about the write.
                await asyncio.to_thread(figma_control._claim_direct_plan, self.workspace_root, envelope, session.session_id)
                claimed = True
            await self._send_ws_json(session.client, {'type': 'plan:dispatch', 'plan': envelope})
            reply = await asyncio.wait_for(fut, timeout=wait_seconds)
            if claimed:
                await asyncio.to_thread(figma_control._settle_direct_plan, self.workspace_root, plan_id, session.session_id)
                claimed = False
        except asyncio.TimeoutError:
            raise TimeoutError('The plugin did not answer in time.' + (
                ' The write is recorded as uncertain; read the file before writing again.' if claimed else '')) from None
        finally:
            self.pending_plans.pop(plan_id, None)
            if claimed:
                await asyncio.to_thread(figma_control._abandon_direct_plan, self.workspace_root, plan_id)
        extra = {k: v for k, v in reply.items() if k not in {'type', 'plan_id'}}
        status = reply.get('status', 'ok')
        readback_path = None
        claim_id = reply.get('claim_id')
        result_fp = reply.get('result_fingerprint')
        payload_data = self._plan_readback(reply)
        if status == 'ok' and isinstance(payload_data, dict):
            with figma_workspace.locked(self.workspace_root):
                readback_path = figma_control._save_plan_readback(
                    figma_control.state_dir(self.workspace_root), plan_id, envelope['file_key'], envelope['page_id'],
                    payload_data, delivered=True)
            claim_id = claim_id or figma_control._direct_claim_id(plan_id, session.session_id)
            result_fp = result_fp or hashlib.sha256(figma_workspace.encode(payload_data)).hexdigest()
        return {
            'plan_id': plan_id,
            'session_id': session.session_id,
            'status': status,
            **({'claim_id': claim_id} if claim_id else {}),
            **({'result_fingerprint': result_fp} if result_fp else {}),
            **({'readback_path': readback_path} if readback_path else {}),
            **extra,
        }


async def _serve_forever(workspace: Path, port: int | None, socket_path: Path | None) -> None:
    daemon = FigmaFlowDaemon(workspace, port=port, socket_path=socket_path)
    meta = await daemon.start()
    print(json.dumps({'serving': True, **meta}, ensure_ascii=False), flush=True)
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass
    try:
        await stop_event.wait()
    finally:
        await daemon.stop()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    serve_cmd = commands.add_parser('serve', help='Run the persistent Figma Flow v2 daemon')
    serve_cmd.add_argument('--workspace', type=Path, required=True)
    serve_cmd.add_argument('--port', type=int)
    serve_cmd.add_argument('--socket', type=Path)
    args = parser.parse_args(argv)
    if args.command == 'serve':
        try:
            asyncio.run(_serve_forever(args.workspace, args.port, args.socket))
            return 0
        except KeyboardInterrupt:
            return 0
        except (OSError, ValueError, RuntimeError) as exc:
            print(f'figma-daemon: {exc}', file=sys.stderr)
            return 2
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
