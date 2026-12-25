#!/usr/bin/env python3
"""Ultra-light UNIX domain socket JSON-RPC client for ``draftmarud``."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import struct
import sys
import tempfile

import local_endpoint
import private_io
import runtime_limits
import schema_ids

_MAX_SUN_PATH_BYTES = 100
_HEADER = struct.Struct('>I')


def _check_sun_path_len(path: Path) -> Path:
    byte_len = len(os.fspath(path).encode('utf-8'))
    if byte_len >= _MAX_SUN_PATH_BYTES:
        raise ValueError(
            f'Resolved daemon socket path is {byte_len} bytes, exceeding the '
            f'{_MAX_SUN_PATH_BYTES}-byte AF_UNIX limit: {path}'
        )
    return path


def resolve_socket_path(workspace_root, socket_path=None) -> Path:
    """Resolve the owner-only UNIX socket path for ``workspace_root``, respecting AF_UNIX limits."""
    if socket_path is not None:
        return _check_sun_path_len(Path(socket_path).expanduser().absolute())
    workspace = Path(workspace_root).expanduser().resolve()
    candidate = workspace / '.control' / local_endpoint.DAEMON_SOCKET_NAME
    if len(os.fspath(candidate).encode('utf-8')) < _MAX_SUN_PATH_BYTES:
        return candidate
    digest = hashlib.sha256(os.fspath(workspace).encode('utf-8')).hexdigest()[:16]
    uid = os.getuid() if hasattr(os, 'getuid') else 0
    fallback = Path(tempfile.gettempdir()).resolve() / f'dm-{uid}-{digest}' / local_endpoint.DAEMON_SOCKET_NAME
    if len(os.fspath(fallback).encode('utf-8')) < _MAX_SUN_PATH_BYTES:
        return fallback
    if os.name == 'posix' and Path('/tmp').is_dir():
        short = Path('/tmp') / f'dm-{uid}-{digest}' / local_endpoint.DAEMON_SOCKET_NAME
        if len(os.fspath(short).encode('utf-8')) < _MAX_SUN_PATH_BYTES:
            return short
    return _check_sun_path_len(fallback)


def _check_socket_owner(sock_path: Path) -> None:
    if sock_path.is_symlink():
        raise ValueError('Refusing symlink daemon socket')
    parent = sock_path.parent
    if parent.is_symlink() or not parent.is_dir():
        raise ValueError('Daemon socket directory does not exist')
    if os.name == 'posix':
        pinfo = parent.stat()
        if pinfo.st_uid != os.getuid() or pinfo.st_mode & 0o077:
            raise ValueError('Daemon socket directory must be owner-only (0700)')
        sinfo = sock_path.stat()
        if not stat.S_ISSOCK(sinfo.st_mode):
            raise ValueError('Daemon path is not a UNIX domain socket')
        if sinfo.st_uid != os.getuid() or sinfo.st_mode & 0o077:
            raise ValueError('Daemon socket must be owner-only (0600)')


def _recv_exact(conn: socket.socket, count: int) -> bytes:
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = conn.recv(remaining)
        if not chunk:
            raise ConnectionError('Daemon closed RPC connection unexpectedly')
        chunks.append(chunk)
        remaining -= len(chunk)
    return b''.join(chunks)


def rpc_call(
    socket_path,
    method: str,
    params: dict | None = None,
    *,
    timeout: float | None = None,
) -> dict:
    """Send one length-prefixed JSON-RPC request over UDS and return the result payload."""
    if not isinstance(method, str) or not method:
        raise ValueError('RPC method name required')
    if params is not None and not isinstance(params, dict):
        raise ValueError('RPC params must be a JSON object')

    max_frame = runtime_limits.LIMITS['daemon']['maxRpcFrameBytes']
    if timeout is None and method in {'plan.dispatch', 'overlay.dispatch', 'control.enqueue_and_wait'} and params:
        import dynamic_plan
        envelope = params.get('envelope') or params.get('plan') or params
        # A plan that is named by its ID can be a design batch, so it gets the longest default.
        kind = envelope.get('kind', 'design-ops') if method == 'plan.dispatch' and isinstance(envelope, dict) else None
        wait = params.get('timeout') or dynamic_plan.default_timeout_seconds(kind)
        timeout = float(wait) + local_endpoint.timeout_seconds('longPollSlack')
    effective_timeout = local_endpoint.timeout_seconds('serverRead') if timeout is None else float(timeout)
    sock_path = Path(socket_path).expanduser().absolute()
    _check_socket_owner(sock_path)

    req_id = secrets.token_hex(8)
    envelope = {
        'schema': schema_ids.ID['daemonRpc'],
        'id': req_id,
        'method': method,
        'params': {} if params is None else params,
    }
    encoded = json.dumps(envelope, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
    if len(encoded) > max_frame:
        raise ValueError('RPC request exceeds frame byte limit')

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(effective_timeout)
        conn.connect(os.fspath(sock_path))
        conn.sendall(_HEADER.pack(len(encoded)) + encoded)
        header = _recv_exact(conn, _HEADER.size)
        length = _HEADER.unpack(header)[0]
        if length == 0 or length > max_frame:
            raise ValueError('RPC response length outside permitted bounds')
        raw = _recv_exact(conn, length)

    reply = json.loads(raw.decode('utf-8'))
    if (not isinstance(reply, dict)
            or reply.get('schema') != schema_ids.ID['daemonRpc']
            or reply.get('id') != req_id):
        raise ValueError('Malformed daemon RPC response envelope')
    if not reply.get('ok'):
        err = reply.get('error') or {}
        raise RuntimeError(f"{err.get('code', 'rpc-error')}: {err.get('message', 'RPC call failed')}")
    return reply.get('result')


def ensure_socket_parent(sock_path: Path) -> Path:
    """Create the daemon socket parent directory as owner-only 0700 without symlinks."""
    sock_path = Path(sock_path).expanduser().absolute()
    if private_io.has_user_symlink_ancestor(sock_path):
        raise ValueError('Refusing symlink daemon socket directory')
    parent = sock_path.parent
    parent.mkdir(mode=private_io.PRIVATE_DIR_MODE, parents=True, exist_ok=True)
    if os.name == 'posix':
        info = parent.stat()
        if info.st_uid != os.getuid():
            raise ValueError('Daemon socket directory must be owned by current user')
        if info.st_mode & 0o077:
            raise ValueError(f'Daemon socket directory must be owner-only (0700): {parent}')
    return parent


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--socket', type=Path)
    parser.add_argument('--timeout', type=float)
    parser.add_argument('method')
    parser.add_argument('--params', default='{}')
    args = parser.parse_args(argv)
    try:
        params = json.loads(args.params)
        sock_path = resolve_socket_path(args.workspace, args.socket)
        result = rpc_call(sock_path, args.method, params, timeout=args.timeout)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        # A batch that was rolled back or refused is an answer, but not a success.
        return 2 if args.method == 'plan.dispatch' and result.get('status') != 'ok' else 0
    except (OSError, ValueError, RuntimeError, UnicodeDecodeError) as exc:
        print(f'daemon-rpc: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
