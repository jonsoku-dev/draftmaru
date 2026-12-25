"""Single owner of local loopback endpoints and the control-server HTTP client.

Hosts, default ports and timeouts come from ``library/figma-profile/policy.json``
``controlEndpoint`` (validated by ``relay_limits.control_endpoint``). The same
policy is embedded in the generated plugin runtime as ``WORKSPACE_PROFILE_POLICY``,
so Python tools and the Figma bridge read one source of truth.
"""
from __future__ import annotations

import schema_ids
import json
from pathlib import Path
import re
from typing import NamedTuple

import relay_limits
import runtime_limits

POLICY_PATH = relay_limits.ROOT / 'library' / 'figma-profile' / 'policy.json'
_POLICY = json.loads(POLICY_PATH.read_bytes())
ENDPOINT = relay_limits.control_endpoint(_POLICY)
_TRANSPORT = relay_limits.control_transport(_POLICY)
READINESS_LIMIT = _TRANSPORT['readinessReplyBytes']
CHANGE_REPLY_LIMIT = _TRANSPORT['changeReplyBytes']

CONTROL_SCHEMA = schema_ids.ID['control']
BIND_HOST = ENDPOINT['bindHost']
ORIGIN_HOST = ENDPOINT['originHost']
IPV4_LOOPBACK_HOSTS = (ORIGIN_HOST, BIND_HOST)
LOOPBACK_HOSTS = frozenset(ENDPOINT['loopbackHosts'])
FIGMA_ORIGINS = frozenset({'null', 'https://www.figma.com', 'https://figma.com'})
DEFAULT_PORTS = dict(ENDPOINT['defaultPorts'])
ORIGIN_PATTERN = re.compile(r'http://' + re.escape(ORIGIN_HOST) + r':([0-9]{1,5})')
READINESS_ROUTE = '/control/readiness'
WS_CONTROL_ROUTE = '/control/ws'
DYNAMIC_PLAN_ROUTE = '/control/dynamic-plan'
RELAY_ROUTE = '/control/relay'
CHANGES_ROUTE = '/control/changes'
DAEMON_SOCKET_NAME = 'daemon.sock'
_TOKEN = re.compile(r'[a-f0-9]{64}')
SHA256_RE = _TOKEN
SHA256_ANYCASE_RE = re.compile(r'[0-9a-fA-F]{64}')
MAX_FILE_KEY_LENGTH = 128
FILE_KEY = re.compile(rf'[A-Za-z0-9]{{1,{MAX_FILE_KEY_LENGTH}}}')
FILE_KEY_SLUG_RE = re.compile(r'[A-Za-z0-9_-]+')
_IDENTITY_RE = re.compile(r'[A-Za-z0-9_-]{1,128}')
_PAGE_ID_RE = re.compile(r'[0-9]+:[0-9]+')
PAGE_ID_RE = _PAGE_ID_RE
_OP_ID_RE = re.compile(r'[a-f0-9]{32}')
OP_ID_RE = _OP_ID_RE
# A fork may add its own suffix, such as 2.4.0-acme.1.
PACKAGE_VERSION_RE = re.compile(r'[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(?:[-+][0-9A-Za-z.+-]{1,64})?')
NODE_ID_RE = re.compile(r'(?:I?[0-9]+:[0-9]+)(?:;[0-9]+:[0-9]+)*')
LIFECYCLE_FIELDS = ('lifecycle_version', 'operation_id', 'phase_events', 'recovery_of')
PHASES = {'queued', 'claimed', 'native-started', 'result-received', 'reconciled', 'uncertain'}


def identity(value, label):
    if not isinstance(value, str) or not _IDENTITY_RE.fullmatch(value):
        raise ValueError('Invalid ' + label)
    return value


def exact_file_key(value):
    if not isinstance(value, str) or not FILE_KEY.fullmatch(value):
        raise ValueError('Exact Figma file key required, not the whole address')


def scope(file_key, page_id, revision):
    exact_file_key(file_key)
    if not isinstance(page_id, str) or not _PAGE_ID_RE.fullmatch(page_id):
        raise ValueError('Exact numeric Figma page ID required, such as 12:1. A Figma address writes it as 12-1')
    if not isinstance(revision, str) or not _TOKEN.fullmatch(revision):
        raise ValueError('Exact task revision SHA256 required')


def lifecycle_present(request):
    return any(field in request for field in LIFECYCLE_FIELDS)


def validate_lifecycle(request):
    events = request.get('phase_events')
    recovery = request.get('recovery_of') if 'recovery_of' in request else False
    valid_recovery = recovery is None or (
        isinstance(recovery, list) and all(isinstance(item, str) and _OP_ID_RE.fullmatch(item) for item in recovery))
    valid_events = isinstance(events, list) and all(
        isinstance(event, dict) and event.get('source') == 'server' and event.get('phase') in PHASES and isinstance(event.get('time'), str)
        for event in events)
    if request.get('lifecycle_version') != 1 or request.get('operation_id') != request.get('id') or not valid_events or not valid_recovery:
        raise ValueError('Invalid operation lifecycle')


def __getattr__(name: str):
    if name == 'LoopbackHTTPServer':
        from http.server import ThreadingHTTPServer
        import socket
        from socketserver import TCPServer

        class LoopbackHTTPServer(ThreadingHTTPServer):
            """Bind a loopback socket without the HTTP server's reverse DNS lookup."""

            def server_bind(self):
                TCPServer.server_bind(self)
                self.server_name = ORIGIN_HOST
                self.server_port = self.server_address[1]

            def get_request(self):
                conn, addr = super().get_request()
                try:
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except OSError:
                    pass
                return conn, addr

        globals()['LoopbackHTTPServer'] = LoopbackHTTPServer
        return LoopbackHTTPServer
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


class Reply(NamedTuple):
    status: int
    body: bytes
    content_length: str | None


def timeout_seconds(kind: str) -> float:
    return ENDPOINT['timeoutsMs'][kind] / 1000


def valid_port(port) -> bool:
    return type(port) is int and port in runtime_limits.UNPRIVILEGED_PORTS


def host_header(port: int) -> str:
    return f'{ORIGIN_HOST}:{port}'


def bind_header(port: int) -> str:
    return f'{BIND_HOST}:{port}'


def accepted_host_headers(port: int) -> set[str]:
    return {f'{ORIGIN_HOST}:{port}', f'{BIND_HOST}:{port}'}


def origin(port: int) -> str:
    return f'http://{ORIGIN_HOST}:{port}'


def bind_origin(port: int) -> str:
    return f'http://{BIND_HOST}:{port}'


def origin_pattern(suffix: str = '') -> re.Pattern[str]:
    return re.compile(r'http://' + re.escape(ORIGIN_HOST) + r':[0-9]+' + re.escape(suffix))


def read_endpoint(root, *, limit: int = 4096) -> tuple[int, str] | None:
    """Fail-open read of ``control.json`` → ``(port, token)``; never writes."""
    import private_io
    try:
        data = private_io.read_private_json(Path(root) / 'control.json', limit=limit)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if data.get('schema') != CONTROL_SCHEMA:
        return None
    port, token = data.get('port'), data.get('token')
    if not valid_port(port) or not isinstance(token, str) or not _TOKEN.fullmatch(token):
        return None
    return port, token


def send_json_reply(handler, status: int, payload, *, origins=FIGMA_ORIGINS,
                    ensure_ascii: bool = True, allow_nan: bool = False, close: bool = False) -> None:
    """Write a loopback JSON response with Figma CORS and no-store security headers."""
    body = json.dumps(payload, ensure_ascii=ensure_ascii, allow_nan=allow_nan).encode('utf-8')
    handler.send_response(status)
    origin = handler.headers.get('Origin')
    if origin in origins:
        handler.send_header('Access-Control-Allow-Origin', origin)
        handler.send_header('Vary', 'Origin')
        handler.send_header('Access-Control-Allow-Methods', 'POST')
        handler.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
        if handler.headers.get('Access-Control-Request-Private-Network') == 'true':
            handler.send_header('Access-Control-Allow-Private-Network', 'true')
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.send_header('Content-Length', str(len(body)))
    if close:
        handler.send_header('Connection', 'close')
    handler.end_headers()
    handler.wfile.write(body)


_NO_DELAY_HTTP_CONN_CLS = None


def connect(port: int, *, timeout_kind: str = 'request', timeout: float | None = None):
    global _NO_DELAY_HTTP_CONN_CLS
    cls = _NO_DELAY_HTTP_CONN_CLS
    if cls is None:
        import http.client
        import socket

        class _NoDelayHTTPConnection(http.client.HTTPConnection):
            def connect(self):
                super().connect()
                if self.sock is not None:
                    try:
                        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    except OSError:
                        pass

        _NO_DELAY_HTTP_CONN_CLS = _NoDelayHTTPConnection
        cls = _NoDelayHTTPConnection
    return cls(BIND_HOST, port, timeout=timeout_seconds(timeout_kind) if timeout is None else timeout)


def request(port: int, token: str, method: str, route: str, body: bytes | None = None, *, limit: int,
            timeout_kind: str = 'request', timeout: float | None = None) -> Reply:
    """Authenticated loopback request. Reads at most ``limit + 1`` bytes; callers reject ``len > limit``.

    Raises ``OSError``/``http.client.HTTPException`` on transport failure.
    """
    connection = connect(port, timeout_kind=timeout_kind, timeout=timeout)
    headers = {'Host': host_header(port), 'Authorization': 'Bearer ' + token}
    if body is not None:
        headers['Content-Type'] = 'application/json'
    try:
        connection.request(method, route, body, headers)
        response = connection.getresponse()
        return Reply(response.status, response.read(limit + 1), response.getheader('Content-Length'))
    finally:
        connection.close()


def post_json(port: int, token: str, route: str, payload, *, limit: int, timeout_kind: str = 'request',
              timeout: float | None = None) -> Reply:
    body = json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('utf-8')
    return request(port, token, 'POST', route, body, limit=limit, timeout_kind=timeout_kind, timeout=timeout)


def probe_readiness(port: int, token: str, *, timeout_kind: str = 'probe') -> dict | None:
    """Read-only readiness probe; returns the decoded object or ``None`` when unreachable/invalid."""
    state, value = probe_port_listener(port, token, timeout_kind=timeout_kind)
    return value if state == 'ok' else None


_DEFAULT_PROBE_READINESS = probe_readiness


def probe_port_listener(port: int, token: str, *, timeout_kind: str = 'probe') -> tuple[str, dict | None]:
    """Distinguish no listener vs matching readiness reply vs this workspace's outdated server vs foreign/unauthorized listener."""
    if probe_readiness is not _DEFAULT_PROBE_READINESS:
        mocked = probe_readiness(port, token, timeout_kind=timeout_kind)
        return ('ok', mocked) if isinstance(mocked, dict) else ('none', None)
    import http.client
    try:
        reply = request(port, token, 'POST', READINESS_ROUTE, b'{}', limit=READINESS_LIMIT, timeout_kind=timeout_kind)
    except ConnectionRefusedError:
        return 'none', None
    except (OSError, http.client.HTTPException):
        return 'none', None
    if reply.status in (401, 403):
        return 'foreign-or-unauthorized', None
    if reply.status == 409:
        # The token was accepted, but the server's code no longer fits the workspace: it started before an update.
        return 'outdated', None
    if reply.status != 200 or len(reply.body) > READINESS_LIMIT:
        return 'foreign-or-unauthorized', None
    try:
        value = json.loads(reply.body)
    except (ValueError, UnicodeError, RecursionError):
        return 'foreign-or-unauthorized', None
    if not isinstance(value, dict):
        return 'foreign-or-unauthorized', None
    return 'ok', value


DISCONNECT_ROUTE = '/control/disconnect'
STOP_ROUTE = '/control/stop'


def probe_workspace(root, *, timeout_kind: str = 'probe') -> dict | None:
    endpoint = read_endpoint(root)
    return None if endpoint is None else probe_readiness(*endpoint, timeout_kind=timeout_kind)
