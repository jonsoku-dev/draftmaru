#!/usr/bin/env python3
"""Live Design-to-Device token hot-preview bridge for Figma Flow v2."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import http.server
import json
from pathlib import Path
import re
import secrets
import sys
import threading
import time

import figma_workspace
import local_endpoint
import private_io
import runtime_limits
import schema_ids

SUPPORTED_FORMATS = ('css', 'react-native', 'swiftui', 'compose', 'flutter')
_TOKEN_NAME_RE = re.compile(r'[A-Za-z0-9._/-]{1,128}')
_VALUE_RE = re.compile(r'[#A-Za-z0-9.,()% _-]{1,128}')
_TOKEN_BYTES = 32


def _token_limit() -> int:
    return int(runtime_limits.LIMITS['designDeviceDiff']['maxTokenKeys'])


def _body_limit() -> int:
    return int(runtime_limits.LIMITS['designDeviceDiff']['maxStudioBodyBytes'])


def _sanitize_key(name: str) -> str:
    if not isinstance(name, str) or not _TOKEN_NAME_RE.fullmatch(name.strip()):
        raise ValueError(f'Unsafe design token key: {name!r}')
    return name.strip()


def _sanitize_val(value) -> str | int | float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and _VALUE_RE.fullmatch(value.strip()):
        return value.strip()
    raise ValueError(f'Unsafe design token scalar value: {value!r}')


def extract_token_patch(before_tokens: dict, after_tokens: dict) -> dict:
    """Compute bounded added/changed/removed token delta between two token maps."""
    if not isinstance(before_tokens, dict) or not isinstance(after_tokens, dict):
        raise ValueError('Token maps must be JSON objects')
    limit = _token_limit()
    if len(before_tokens) > limit or len(after_tokens) > limit:
        raise ValueError(f'Token map exceeds key limit ({limit})')
    changed: dict = {}
    added: dict = {}
    removed: list[str] = []

    for raw_k, raw_v in after_tokens.items():
        key = _sanitize_key(raw_k)
        val = _sanitize_val(raw_v)
        if raw_k not in before_tokens:
            added[key] = val
        elif before_tokens[raw_k] != raw_v:
            changed[key] = {'before': _sanitize_val(before_tokens[raw_k]), 'after': val}

    for raw_k in before_tokens:
        if raw_k not in after_tokens:
            removed.append(_sanitize_key(raw_k))

    merged = {_sanitize_key(k): _sanitize_val(v) for k, v in after_tokens.items()}
    return {
        'schema': schema_ids.ID['liveTokenPreview'],
        'changed_count': len(changed) + len(added) + len(removed),
        'changed': changed,
        'added': added,
        'removed': sorted(removed),
        'tokens': merged,
    }


def _ident(key: str) -> str:
    parts = [p for p in re.split(r'[./_-]+', key) if p]
    if not parts:
        return 'token'
    return parts[0].lower() + ''.join(p[:1].upper() + p[1:] for p in parts[1:])


def render_target_payload(patch: dict, target_format: str) -> str:
    """Render deterministic token overlay source/JSON for a mobile or web runtime."""
    if target_format not in SUPPORTED_FORMATS:
        raise ValueError(f'Unsupported token preview format: {target_format}')
    tokens = patch.get('tokens') if isinstance(patch.get('tokens'), dict) else {}
    ordered = sorted((_sanitize_key(k), _sanitize_val(v)) for k, v in tokens.items())

    if target_format == 'css':
        lines = [':root {']
        for k, v in ordered:
            css_var = '--ff-' + re.sub(r'[./_]+', '-', k).lower()
            lines.append(f'  {css_var}: {v};')
        lines.append('}')
        return '\n'.join(lines) + '\n'

    if target_format == 'react-native':
        return json.dumps(
            {'schema': schema_ids.ID['liveTokenPreview'], 'tokens': {k: v for k, v in ordered}},
            ensure_ascii=True,
            indent=2,
            sort_keys=True,
        ) + '\n'

    if target_format == 'swiftui':
        lines = ['public enum FigmaFlowTokens {']
        for k, v in ordered:
            prop = _ident(k)
            lit = str(v) if isinstance(v, (int, float)) else json.dumps(str(v))
            kind = 'Double' if isinstance(v, (int, float)) else 'String'
            lines.append(f'    public static let {prop}: {kind} = {lit}')
        lines.append('}')
        return '\n'.join(lines) + '\n'

    if target_format == 'compose':
        lines = ['object FigmaFlowTokens {']
        for k, v in ordered:
            prop = _ident(k)
            if isinstance(v, float):
                lines.append(f'    const val {prop}: Double = {v}')
            elif isinstance(v, int):
                lines.append(f'    const val {prop}: Int = {v}')
            else:
                lines.append(f'    const val {prop}: String = {json.dumps(str(v))}')
        lines.append('}')
        return '\n'.join(lines) + '\n'

    lines = ['abstract final class FigmaFlowTokens {']
    for k, v in ordered:
        prop = _ident(k)
        lit = str(v) if isinstance(v, (int, float)) else json.dumps(str(v))
        kind = 'num' if isinstance(v, (int, float)) else 'String'
        lines.append(f'  static const {kind} {prop} = {lit};')
    lines.append('}')
    return '\n'.join(lines) + '\n'


def _ext_for_format(target_format: str) -> str:
    return {
        'css': 'tokens.css',
        'react-native': 'tokens.rn.json',
        'swiftui': 'FigmaFlowTokens.swift',
        'compose': 'FigmaFlowTokens.kt',
        'flutter': 'figma_flow_tokens.dart',
    }[target_format]


def emit_preview(
    workspace,
    patch: dict,
    *,
    formats: tuple[str, ...] | list[str] = SUPPORTED_FORMATS,
    out_dir: str | Path | None = None,
) -> dict:
    """Atomically write multi-platform token hot-preview overlays and return manifest."""
    if out_dir is None:
        base = figma_workspace.private_dir(workspace) / '.control' / 'token-preview'
    else:
        base = Path(out_dir).expanduser().resolve()
        if base.is_symlink():
            raise ValueError('Refusing symlink token preview output directory')
    artifacts: dict[str, dict] = {}
    for fmt in formats:
        content = render_target_payload(patch, fmt).encode('utf-8')
        filename = _ext_for_format(fmt)
        dest = base / filename
        private_io.atomic_write(dest, content, create_parent=True, mode=private_io.PRIVATE_FILE_MODE)
        artifacts[fmt] = {
            'path': str(dest),
            'bytes': len(content),
            'sha256': hashlib.sha256(content).hexdigest(),
        }
    return {
        'schema': schema_ids.ID['liveTokenPreview'],
        'changed_count': patch.get('changed_count', 0),
        'formats': list(formats),
        'artifacts': artifacts,
        'updated_at': time.time(),
    }


class LiveTokenBridgeServer:
    """Authenticated loopback HTTP hot-preview server for dev clients (zero rebuild)."""

    def __init__(self, workspace, *, port: int = 0, token: str | None = None) -> None:
        self.workspace = workspace
        self._token = token or secrets.token_hex(_TOKEN_BYTES)
        self._latest: dict = {'schema': schema_ids.ID['liveTokenPreview'], 'tokens': {}, 'changed_count': 0}
        self._server: http.server.HTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._requested_port = port
        self.port: int = 0

    def start(self) -> dict:
        bridge = self
        max_bytes = _body_limit()

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _check_host(self) -> bool:
                host = (self.headers.get('Host') or '').strip()
                return host in local_endpoint.accepted_host_headers(bridge.port)

            def _check_auth(self) -> bool:
                auth = self.headers.get('Authorization') or ''
                if not auth.startswith('Bearer '):
                    return False
                return hmac.compare_digest(auth[7:].strip(), bridge._token)

            def _send(self, status: int, payload: dict) -> None:
                local_endpoint.send_json_reply(self, status, payload, origins=(), ensure_ascii=True, close=True)

            def do_GET(self):
                if not self._check_host():
                    self._send(403, {'error': 'forbidden-host'})
                    return
                if not self._check_auth():
                    self._send(401, {'error': 'unauthorized'})
                    return
                if self.path == '/tokens/latest':
                    self._send(200, bridge._latest)
                    return
                self._send(404, {'error': 'not-found'})

            def do_POST(self):
                if not self._check_host():
                    self._send(403, {'error': 'forbidden-host'})
                    return
                if not self._check_auth():
                    self._send(401, {'error': 'unauthorized'})
                    return
                if self.path != '/tokens/push':
                    self._send(404, {'error': 'not-found'})
                    return
                raw_len = int(self.headers.get('Content-Length') or '0')
                if raw_len > max_bytes:
                    self._send(413, {'error': 'payload-too-large'})
                    return
                body = json.loads(self.rfile.read(raw_len).decode('utf-8')) if raw_len else {}
                patch = extract_token_patch(bridge._latest.get('tokens', {}), body.get('tokens', {}))
                emitted = emit_preview(bridge.workspace, patch)
                bridge._latest = {**patch, 'artifacts': emitted['artifacts']}
                self._send(200, bridge._latest)

        srv = local_endpoint.LoopbackHTTPServer((local_endpoint.BIND_HOST, int(self._requested_port)), Handler)
        self._server = srv
        self.port = int(srv.server_port)
        self._thread = threading.Thread(target=srv.serve_forever, daemon=True)
        self._thread.start()
        return {'url': f'{local_endpoint.origin(self.port)}/tokens/latest', 'port': self.port, 'token': self._token}

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    diff_cmd = sub.add_parser('diff', help='Diff before/after design token JSON files')
    diff_cmd.add_argument('--before', type=Path, required=True)
    diff_cmd.add_argument('--after', type=Path, required=True)

    emit_cmd = sub.add_parser('emit', help='Emit live token preview files for mobile/web targets')
    emit_cmd.add_argument('--workspace', type=Path, required=True)
    emit_cmd.add_argument('--tokens', type=Path, required=True)
    emit_cmd.add_argument('--out-dir', type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == 'diff':
            res = extract_token_patch(json.loads(args.before.read_bytes()), json.loads(args.after.read_bytes()))
        else:
            patch = extract_token_patch({}, json.loads(args.tokens.read_bytes()))
            res = emit_preview(args.workspace, patch, out_dir=args.out_dir)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f'live-token-bridge: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
