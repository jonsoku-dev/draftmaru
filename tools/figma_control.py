#!/usr/bin/env python3
"""Bounded local commands for running Figma Flow plugin sessions across tabs.

Each open Figma file tab has its own control session (`session_id`) and independent
per-file operation slot/uncertainty gate so multiple tabs can run concurrently.
Uncertain writes on a file still require a successful scoped read on that file
before another write.
"""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    # The split modules import figma_control; without this alias they get a second copy with empty plan and session state.
    sys.modules.setdefault('figma_control', sys.modules['__main__'])

import argparse
import schema_ids
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import select
import shlex
import socket
import threading
import time

import figma_workspace as workspace
import operation_detail as detail_projection
import relay_view
import relay_limits
import change_journal
import graph_document
import local_endpoint
import private_io
import runtime_limits
import workspace_registry

CAROUSEL_OPERATIONS = frozenset({'carousel-select', 'carousel-present'})
SCHEMA = local_endpoint.CONTROL_SCHEMA
NON_CANVAS_OPERATIONS = {'native-summary', *relay_view.OPERATIONS, *CAROUSEL_OPERATIONS}
READ_ONLY_OPERATIONS = {'read', *NON_CANVAS_OPERATIONS}
TERMINAL = {'ok', 'error', 'uncertain', 'expired'}
ORIGINS = local_endpoint.FIGMA_ORIGINS
READINESS_PROTOCOL = 'figma-flow-control-readiness-v1'


def operation_options(operation, options):
    if operation in relay_view.OPERATIONS:
        return relay_view.validate_options(operation, options)
    if operation in CAROUSEL_OPERATIONS:
        if not isinstance(options, dict) or set(options) != {'execution_id', 'state_id'}:
            raise ValueError('Carousel operation requires its readback execution and state IDs')
        if not isinstance(options['execution_id'], str) or not re.fullmatch(r'[a-z0-9-]{1,80}', options['execution_id']):
            raise ValueError('Invalid carousel readback execution ID')
        if not isinstance(options['state_id'], str) or not re.fullmatch(r'[^\x00-\x1f]{1,128}', options['state_id']):
            raise ValueError('Invalid carousel state ID')
        return dict(options)
    if options is not None:
        raise ValueError('Operation options are not admitted for this operation')
    return None
# Capture the implementation loaded by this process on first use (and eagerly on serve), even if installation files change later.
LOADED_VERSION = json.loads((Path(__file__).resolve().parents[1] / 'plugin.json').read_bytes())['version']
PROFILE_POLICY_PATH = Path(__file__).resolve().parents[1] / 'library' / 'figma-profile' / 'policy.json'
PROFILE_POLICY = json.loads(PROFILE_POLICY_PATH.read_bytes())
TRANSPORT = relay_limits.control_transport(PROFILE_POLICY)
MAX_BODY = TRANSPORT['normal']['bodyBytes']
MAX_READBACK = TRANSPORT['normal']['readbackBytes']
MAX_LARGE_READ_BODY = TRANSPORT['largeRead']['bodyBytes']
MAX_LARGE_READBACK = TRANSPORT['largeRead']['readbackBytes']
MAX_READINESS = TRANSPORT['readinessReplyBytes']
OPERATIONS = {kind: set(actions) for kind, actions in PROFILE_POLICY['taskOperations'].items()}
METRICS_SCHEMA_PATH = Path(__file__).resolve().parents[1] / 'library' / 'metrics' / 'schema.json'
METRICS_PACKAGE_DIR = Path(__file__).resolve().parent / 'metrics'
METRICS_INGEST_LIMIT = json.loads(METRICS_SCHEMA_PATH.read_bytes())['limits']['maxIngestBodyBytes']
RELAY_REPLY_LIMIT = TRANSPORT['relayReplyBytes']
CHANGE_REPLY_LIMIT = TRANSPORT['changeReplyBytes']


def _metrics_implementation_bytes():
    chunks = [METRICS_SCHEMA_PATH.read_bytes()]
    for path in sorted(METRICS_PACKAGE_DIR.rglob('*.py')):
        if '__pycache__' not in path.parts:
            chunks.append(path.read_bytes())
    return b'\0'.join(chunks)


def _compute_loaded_implementation():
    return hashlib.sha256(
        Path(__file__).read_bytes()
        + b'\0' + Path(workspace.__file__).read_bytes()
        + b'\0' + Path(detail_projection.__file__).read_bytes()
        + b'\0' + Path(relay_view.__file__).read_bytes()
        + b'\0' + Path(change_journal.__file__).read_bytes()
        + b'\0' + PROFILE_POLICY_PATH.read_bytes()
        + b'\0' + Path(relay_limits.__file__).read_bytes()
        + b'\0' + (relay_limits.ROOT / relay_limits.LIMITS_FILE).read_bytes()
        + b'\0' + Path(workspace_registry.__file__).read_bytes()
        + b'\0' + Path(local_endpoint.__file__).read_bytes()
        + b'\0' + (Path(__file__).resolve().parent / 'plugin_startup.py').read_bytes()
        + b'\0' + Path(private_io.__file__).read_bytes()
        + b'\0' + Path(schema_ids.__file__).read_bytes()
        + b'\0' + schema_ids.REGISTRY_PATH.read_bytes()
        + b'\0' + Path(runtime_limits.__file__).read_bytes()
        + b'\0' + runtime_limits.LIMITS_PATH.read_bytes()
        + b'\0' + (Path(__file__).resolve().parent / 'control_sessions.py').read_bytes()
        + b'\0' + (Path(__file__).resolve().parent / 'control_queue.py').read_bytes()
        + b'\0' + (Path(__file__).resolve().parent / 'control_operations.py').read_bytes()
        + b'\0' + (Path(__file__).resolve().parent / 'control_plan_store.py').read_bytes()
        + b'\0' + (Path(__file__).resolve().parent / 'control_setup_cli.py').read_bytes()
        + b'\0' + (Path(__file__).resolve().parent / 'startup_host_adapter.py').read_bytes()
        + b'\0' + (Path(__file__).resolve().parent / 'workspace_compiler.py').read_bytes()
        + b'\0' + (Path(__file__).resolve().parent / 'workspace_cli.py').read_bytes()
        + b'\0' + _metrics_implementation_bytes()
    ).hexdigest()


def _loaded_native_implementation():
    value = globals().get('LOADED_NATIVE_IMPLEMENTATION')
    if value is None:
        value = workspace.trusted_sources()
        globals()['LOADED_NATIVE_IMPLEMENTATION'] = value
    return value


def _loaded_implementation():
    value = globals().get('LOADED_IMPLEMENTATION')
    if value is None:
        value = _compute_loaded_implementation()
        globals()['LOADED_IMPLEMENTATION'] = value
    return value


if __name__ != '__main__':
    LOADED_NATIVE_IMPLEMENTATION = workspace.trusted_sources()
    LOADED_IMPLEMENTATION = _compute_loaded_implementation()


def _http_exception():
    import http.client
    return http.client.HTTPException


def _lazy_module(name):
    value = globals().get(name)
    if value is None:
        return __getattr__(name)
    return value


def __getattr__(name):
    if name == 'LOADED_NATIVE_IMPLEMENTATION':
        return _loaded_native_implementation()
    if name == 'LOADED_IMPLEMENTATION':
        return _loaded_implementation()
    if name == 'plugin_startup':
        import plugin_startup as _plugin_startup
        globals()['plugin_startup'] = _plugin_startup
        return _plugin_startup
    if name == 'dynamic_plan':
        import dynamic_plan as _dynamic_plan
        globals()['dynamic_plan'] = _dynamic_plan
        return _dynamic_plan
    if name == '_DYNAMIC_PLAN_KINDS':
        return tuple(_lazy_module('dynamic_plan').KIND_ACCESS)
    if name == 'metrics':
        import metrics as _metrics
        globals()['metrics'] = _metrics
        return _metrics
    if name == 'metrics_cli':
        from metrics import cli as _metrics_cli
        globals()['metrics_cli'] = _metrics_cli
        return _metrics_cli
    if name == 'metrics_retouch':
        from metrics import retouch as _metrics_retouch
        globals()['metrics_retouch'] = _metrics_retouch
        return _metrics_retouch
    if name == 'MetricSample':
        from metrics.types import MetricSample as _MetricSample
        globals()['MetricSample'] = _MetricSample
        return _MetricSample
    if name == 'ThreadingHTTPServer':
        from http.server import ThreadingHTTPServer as _ThreadingHTTPServer
        globals()['ThreadingHTTPServer'] = _ThreadingHTTPServer
        return _ThreadingHTTPServer
    if name == 'Handler':
        from http.server import BaseHTTPRequestHandler
        class Handler(_HandlerMixin, BaseHTTPRequestHandler):
            pass
        globals()['Handler'] = Handler
        return Handler
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


METRICS_HUBS = {}
METRICS_HUBS_LOCK = threading.Lock()


NATIVE_CLIENTS = {}
NATIVE_SESSIONS = {}
NATIVE_SESSIONS_LOCK = threading.RLock()
CHANGE_CLIENTS = {}
CHANGE_CLIENTS_LOCK = threading.Lock()
RELAY_STATES = {}
RELAY_LOCK = threading.RLock()
RELAY_TTL = 15
RELAY_REQUEST_TTL = 120
SESSION_RETENTION_TTL = 60
MAX_TRACKED_SESSIONS = 64
MAX_ACTIVE_FILES = 64
MAX_FILE_KEY_LENGTH = local_endpoint.MAX_FILE_KEY_LENGTH
FILE_KEY = local_endpoint.FILE_KEY
# ASCII keys and 32-character operation IDs, plus the JSON indentation and latest ID.
ACTIVE_MAP_BYTES = MAX_ACTIVE_FILES * (MAX_FILE_KEY_LENGTH + 32 + 16) + 128
PROFILE_PLANS = set(PROFILE_POLICY['options']['plans'])
PROFILE_SEATS = set(PROFILE_POLICY['options']['seats'])
PROFILE_ERROR_CODES = {'profile-save-failed', 'profile-storage-unavailable'}




class ControlDiagnostic(ValueError):
    """CLI-safe recovery guidance. Never include request values or private paths."""


class ReadinessError(ControlDiagnostic):
    pass




POLL_HOLD_SECONDS = local_endpoint.timeout_seconds('pollHold')
POLL_HOLD_STEP = .02  # enqueue runs in a separate CLI process, so a held poll watches active.json
POLL_HOLDS = {}
POLL_HOLD_FILES = {}
POLL_HOLD_SESSIONS = {}
POLL_HOLDS_LOCK = threading.Lock()
OP_DONE_EVENTS = {}
OP_DONE_LOCK = threading.Lock()
_OP_DONE_POLL_STEP = .05
_MAX_OP_DONE_EVENTS = 256
DYNAMIC_PLANS = {}
DYNAMIC_PLAN_SEQ = {}
DYNAMIC_PLANS_LOCK = threading.RLock()
_MAX_DYNAMIC_PLANS = 128
# A result can hold megabytes of renders. Older plans keep only their readback file.
_MAX_DYNAMIC_PLAN_RESULTS = 16
DYNAMIC_PLANS_ADOPTED = set()
DYNAMIC_PLANS_SPENT = {}
PROCESS_STARTED_AT = time.time()








class _HandlerMixin:
    def log_message(self, *_args):
        pass

    def reply(self, code, value):
        # Compact: indentation can triple a plan and push an admitted payload past the plugin's reply limit.
        body = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode()
        self.send_response(code)
        origin = self.headers.get('Origin')
        if origin in ORIGINS:
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
            self.send_header('Access-Control-Allow-Methods', 'POST')
            if self.headers.get('Access-Control-Request-Private-Network') == 'true':
                self.send_header('Access-Control-Allow-Private-Network', 'true')
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_raw(self, code, content_type, body):
        self.send_response(code)
        origin = self.headers.get('Origin')
        if origin in ORIGINS:
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Vary', 'Origin')
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _metrics_host_allowed(self, *, require_no_origin=False):
        port = self.server.server_port
        if self.headers.get('Host') not in local_endpoint.accepted_host_headers(port):
            return False
        origin = self.headers.get('Origin')
        if require_no_origin:
            return origin is None
        return origin in ORIGINS | {None}

    def _metrics_pull_authorized(self, hub):
        auth_mode, bearer_secret = hub.pull_auth_config()
        header = self.headers.get('Authorization', '')
        if auth_mode == 'none':
            return True
        if auth_mode == 'control-token':
            return hmac.compare_digest(header, 'Bearer ' + self.server.token)
        if auth_mode == 'bearer-secret' and bearer_secret:
            try:
                expected = hub.secret_resolver.resolve(bearer_secret)
            except ValueError:
                return False
            return bool(expected) and hmac.compare_digest(header, 'Bearer ' + expected)
        return False

    def _caller_alive(self):
        """Whether the waiting command still holds its connection. It sends nothing more, so readable means closed."""
        try:
            return not select.select([self.connection], [], [], 0)[0] or self.connection.recv(1, socket.MSG_PEEK) != b''
        except (OSError, ValueError):
            return False

    def allowed(self):
        return (self.path in {'/control/poll', '/control/result', '/control/result-large', '/control/readiness', '/control/native-started', '/control/history', '/control/history-detail', '/control/relay', '/control/changes', '/control/poll-wake', local_endpoint.DISCONNECT_ROUTE, local_endpoint.DYNAMIC_PLAN_ROUTE} and self.headers.get('Host') == local_endpoint.host_header(self.server.server_port)
                and self.headers.get('Origin') in ORIGINS | {None})

    def do_OPTIONS(self):
        self.reply(200 if self.allowed() else 403, {})

    def do_GET(self):
        if self.path not in {'/metrics', '/metrics/json', '/metrics/doctor'}:
            return self.reply(404, {'error': 'Endpoint not found'})
        if not self._metrics_host_allowed():
            return self.reply(403, {'error': 'Metrics endpoint host or origin rejected'})
        hub = get_metrics_hub(self.server.workspace, start_workers=True)
        if self.path == '/metrics/doctor':
            if not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + self.server.token):
                return self.reply(403, {'error': 'Metrics doctor authentication rejected'})
            report = hub.doctor_report(live_state=_live_metrics_state(self.server.workspace), server_online=True)
            return self.reply(200, report)
        fmt = 'json' if self.path == '/metrics/json' else 'prometheus'
        if not hub.is_pull_enabled(fmt):
            return self.reply(404, {'error': 'Metrics pull endpoint is disabled'})
        if not self._metrics_pull_authorized(hub):
            return self.reply(403, {'error': 'Metrics authentication rejected'})
        content_type, body = hub.render_pull(fmt)
        return self.send_raw(200, content_type, body)

    def do_POST(self):
        if self.path == '/metrics/ingest':
            self.connection.settimeout(local_endpoint.timeout_seconds('serverMetricsIngest'))
            if not self._metrics_host_allowed(require_no_origin=True) or not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + self.server.token):
                return self.reply(403, {'error': 'Metrics ingest authentication or endpoint rejected'})
            length = self.headers.get('Content-Length', '')
            if self.headers.get('Transfer-Encoding') or self.headers.get_content_type() != 'application/json' or not re.fullmatch(r'[0-9]{1,9}', length) or not 0 < int(length) <= METRICS_INGEST_LIMIT:
                return self.reply(413, {'error': 'Invalid metrics ingest request body'})
            try:
                body = self.rfile.read(int(length))
                if len(body) != int(length):
                    raise ValueError('Incomplete metrics ingest body')
                payload = graph_document.decode_json(body)
                if not isinstance(payload, dict) or set(payload) != {'source', 'payload'} or not isinstance(payload['source'], str) or not isinstance(payload['payload'], dict):
                    raise ValueError('Metrics ingest requires source and payload object')
                hub = get_metrics_hub(self.server.workspace, start_workers=True)
                if not hub.registry.has_source(payload['source']):
                    raise ValueError('Unknown metrics source')
                recorded = hub.record_source(payload['source'], payload['payload'])
                return self.reply(200, {'accepted': True, 'recorded': recorded})
            except (ValueError, KeyError, TypeError, OSError):
                return self.reply(409, {'error': 'Metrics ingest request rejected'})
        if self.path == '/metrics/flush':
            self.connection.settimeout(local_endpoint.timeout_seconds('serverRead'))
            if not self._metrics_host_allowed(require_no_origin=True) or not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + self.server.token):
                return self.reply(403, {'error': 'Metrics flush authentication or endpoint rejected'})
            length = self.headers.get('Content-Length', '')
            max_flush_body = runtime_limits.LIMITS['control']['maxMetricsFlushBodyBytes']
            if self.headers.get('Transfer-Encoding') or self.headers.get_content_type() != 'application/json' or not re.fullmatch(r'[0-9]{1,9}', length) or not 0 < int(length) <= max_flush_body:
                return self.reply(413, {'error': 'Invalid metrics flush request body'})
            try:
                body = self.rfile.read(int(length))
                if len(body) != int(length):
                    raise ValueError('Incomplete metrics flush body')
                payload = graph_document.decode_json(body)
                if not isinstance(payload, dict) or payload:
                    raise ValueError('Exact empty flush object required')
                hub = get_metrics_hub(self.server.workspace, start_workers=True)
                results = hub.flush_all()
                serialized = {
                    sid: (
                        None if res is None else {
                            'ok': res.ok,
                            'sent_count': res.sent_count,
                            'status_code': res.status_code,
                            'latency_ms': round(res.latency_ms, 2) if res.latency_ms is not None else None,
                            'error': res.error,
                        }
                    )
                    for sid, res in results.items()
                }
                return self.reply(200, {'flushed': True, 'sinks': serialized})
            except (ValueError, KeyError, TypeError, OSError):
                return self.reply(409, {'error': 'Metrics flush request rejected'})
        self.connection.settimeout(local_endpoint.timeout_seconds('serverLongPoll' if self.path in {'/control/changes', local_endpoint.DYNAMIC_PLAN_ROUTE} else 'serverRead'))
        if not self.allowed() or not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + self.server.token):
            return self.reply(403, {'error': 'Control authentication or endpoint rejected'})
        length = self.headers.get('Content-Length', '')
        body_limit = MAX_LARGE_READ_BODY if self.path == '/control/result-large' else MAX_BODY
        if self.headers.get('Transfer-Encoding') or self.headers.get_content_type() != 'application/json' or not re.fullmatch(r'[0-9]{1,9}', length) or not 0 < int(length) <= body_limit:
            return self.reply(413, {'error': 'Invalid control request body'})
        try:
            body = self.rfile.read(int(length))
            if len(body) != int(length):
                raise ValueError('Incomplete control request body')
            payload = graph_document.decode_json(body)
            del body
            if not isinstance(payload, dict):
                raise ValueError('Object required')
            if self.path == '/control/readiness':
                if payload:
                    if set(payload) != {'file_key', 'page_id', 'focus_page'} or type(payload['focus_page']) is not bool:
                        raise ValueError('Invalid readiness scope')
                    scope(payload['file_key'], payload['page_id'], '0' * 64)
                value = readiness(self.server.workspace, file_key=payload.get('file_key'),
                                  page_id=None if payload.get('focus_page') else payload.get('page_id'))
            elif self.path == '/control/native-started':
                value = note_native_started(self.server.workspace, payload)
            elif self.path == '/control/history':
                value = history(self.server.workspace, payload)
            elif self.path == '/control/history-detail':
                value = history_detail(self.server.workspace, payload)
            elif self.path == '/control/relay':
                value = relay_command(self.server.workspace, payload)
            elif self.path == '/control/poll-wake':
                value = poll_wake(payload)
            elif self.path == local_endpoint.DISCONNECT_ROUTE:
                value = disconnect(self.server.workspace, payload)
            elif self.path == local_endpoint.DYNAMIC_PLAN_ROUTE:
                value = submit_dynamic_plan(self.server.workspace, payload, caller_alive=self._caller_alive)
            elif self.path == '/control/changes':
                if set(payload) - {'file_key', 'page_id', 'cursor', 'timeout'} or not {'file_key', 'page_id', 'timeout'} <= set(payload):
                    raise ValueError('Exact change query fields required')
                value = change_query(self.server.workspace, payload['file_key'], payload['page_id'],
                                     cursor=payload.get('cursor'), timeout=payload['timeout'])
            elif self.path == '/control/result-large':
                value = result(self.server.workspace, payload, large_body_bytes=int(length))
            else:
                value = poll(self.server.workspace, payload) if self.path == '/control/poll' else result(self.server.workspace, payload)
        except detail_projection.OperationNotFoundError as error:
            return self.reply(404, {'error': 'Control operation not found in this scope', 'reason': error.reason})
        except detail_projection.OperationRejectedError as error:
            return self.reply(409, {'error': 'Control request rejected; inspect private operation status', 'reason': error.reason})
        except ControlDiagnostic as error:
            if self.path == local_endpoint.DYNAMIC_PLAN_ROUTE:
                return self.reply(409, {'error': str(error), 'reason': 'session-unavailable'})
            return self.reply(409, {'error': 'Control request rejected; inspect private operation status'})
        except (ValueError, KeyError, TypeError, OSError):
            if self.path == '/control/history-detail':
                return self.reply(409, {'error': 'Control request rejected; inspect private operation status', 'reason': 'request-rejected'})
            return self.reply(409, {'error': 'Control request rejected; inspect private operation status'})
        self.reply(200, value)


# Ordered setup steps: the first step whose `blocked_by` fact is false is the next action.
# This tuple is the single owner of the setup action vocabulary (see tools/ssot-scan.json).
SETUP_STEPS = (
    {'action': 'init-workspace', 'blocked_by': 'workspace_available',
     'command': 'python3 -B tools/figma_workspace.py init --workspace {workspace} --id-from <MANIFEST>',
     'guidance': 'Initialize the private workspace once with your Figma plugin manifest ID.'},
    {'action': 'select-workspace', 'blocked_by': 'workspace_choice_resolved',
     'command': 'python3 -B tools/figma_control.py setup-status --workspace {workspace}',
     'guidance': 'Choose a registered path with --workspace. To select a PC default, run '
                 'figma_workspace.py remember --workspace PATH --default.'},
    {'action': 'enable-control', 'blocked_by': 'control_enabled',
     'command': 'python3 -B tools/figma_control.py enable --workspace {workspace} --port {control_port} --refresh',
     'guidance': 'Enable local control once and embed it into the existing workspace.'},
    {'action': 'refresh-workspace', 'blocked_by': 'manifest_synced',
     'command': 'python3 -B tools/figma_workspace.py refresh --workspace {workspace}',
     'guidance': 'Refresh the existing workspace once: manifest.json lacks the control endpoint, or the plugin code is from another '
                 'Figma Flow version. Then restart serve if it runs, close the plugin and open the same one again.'},
    {'action': 'restart-serve', 'blocked_by': 'server_current',
     'command': 'python3 -B tools/figma_control.py serve --workspace {workspace}',
     'guidance': 'A running control server uses an older code implementation; restart `figma_control.py serve` without re-initializing.'},
    {'action': 'resolve-port-conflict', 'blocked_by': 'port_available',
     'command': 'python3 -B tools/figma_control.py setup-status --workspace {workspace}',
     'guidance': 'Another process or workspace already listens on this control port; stop the conflicting listener or assign a unique port before starting serve.'},
    {'action': 'start-serve', 'blocked_by': 'server_running',
     'command': 'python3 -B tools/figma_control.py serve --workspace {workspace}',
     'guidance': 'Workspace is already configured; start the local control server without re-initializing.'},
    {'action': 'reopen-plugin', 'blocked_by': 'plugin_connected',
     'command': 'python3 -B tools/figma_control.py metrics watch --workspace {workspace} --until-ready',
     'guidance': 'Workspace and server are ready; open the SAME registered Figma Flow plugin in Figma Desktop (do not create a new plugin or re-init).'},
    {'action': 'reconcile-uncertain', 'blocked_by': 'no_uncertain_operations',
     'command': 'python3 -B tools/figma_control.py status --workspace {workspace}',
     'guidance': 'Run a scoped discover/read before mutating to reconcile uncertain operations. For an uncertain design-ops '
                 'plan, run plan-run --kind design-look with payload {"reconcile": PLAN_ID} on the same page.'},
    {'action': 'inspect-profile', 'blocked_by': 'profile_confirmed',
     'command': 'python3 -B tools/figma_control.py profile get --workspace {workspace}{profile_target}',
     'guidance': 'Check the current Design account, file, page and client storage. Profile detection retries automatically.'},
    {'action': 'ready', 'blocked_by': None, 'command': None,
     'guidance': 'Workspace, server, plugin, and profile are ready. Proceed directly without reconfiguring.'},
)
SETUP_ACTIONS = tuple(step['action'] for step in SETUP_STEPS)




def serve(root):
    _loaded_native_implementation()
    _loaded_implementation()
    root = workspace.private_dir(root)
    with workspace.locked(root):
        workspace.current(root)
        value = config(root)
        directory = state_dir(root)
    fd = os.open(directory / 'server.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a+b') as lock:
        if os.fstat(lock.fileno()).st_mode & 0o077 or os.fstat(lock.fileno()).st_uid != os.getuid():
            raise ValueError('Control server lock must be owner-only')
        try:
            workspace.fcntl.flock(lock, workspace.fcntl.LOCK_EX | workspace.fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ControlDiagnostic('Another `figma_control.py serve` process already holds server.lock; stop it before restarting.') from error
        with workspace.locked(root):
            _adopt_dynamic_plans_unlocked(root)
        with local_endpoint.LoopbackHTTPServer((local_endpoint.BIND_HOST, value['port']), __getattr__('Handler')) as server:
            server.workspace, server.token = root, value['token']
            hub = get_metrics_hub(root, start_workers=True)
            print(json.dumps({'serving': True, 'port': value['port']}), flush=True)
            try:
                server.serve_forever()
            finally:
                hub.flush_all()
                hub.close()





from control_sessions import (
    context_fingerprint,
    _record_native_session,
    _record_answering_session,
    _native_client,
    _cli_context,
    _validate_profile_projection,
    _relay_key,
    _relay_state,
    _validate_relay_context,
    _expire_profile_request,
    _relay_poll_unlocked,
    _relay_reply,
    relay_poll,
    relay_mark_dispatched,
    _live_relay_sessions,
    _relay_command_unlocked,
    relay_command,
    relay_request,
    change_query,
    change_request,
    loaded_native_matches,
    native_state,
    readiness,
    disconnect,
)
from control_queue import (
    require_ready,
    require_scope_ready,
    config,
    state_dir,
    identity,
    scope,
    handoff_request_signature,
    task,
    save,
    uncertainties,
    uncertainties_for_file,
    _asset_find_recovery,
    recovery_task_matches,
    recovery_read,
    LIFECYCLE_FIELDS,
    PHASES,
    lifecycle_present,
    validate_lifecycle,
    record_phase,
    journal_history,
    task_operation_boundary,
    conflict_detail,
    _peek_active_operations,
    _peek_active_and_uncertain,
    _live_metrics_state,
    _collect_live_gauges,
    get_metrics_hub,
    _record_metrics_source,
    _record_operation_terminal,
    _expire_if_due,
    _read_request,
    _read_slot,
    _load_active_index,
    _read_active_map,
    _write_active_map,
    _settled_requests,
    LEGACY_RECOVERY,
    _displaced_ids,
    _recover_legacy_index,
    _admission_index,
    _reserve_slot,
    _current_slot,
    _claim_for_payload,
    active_for_file,
    _live_rows,
    active_operations,
    active,
    control_embedded_in_manifest,
    enable,
    enqueue,
)
from control_plan_store import (
    _plan_claims,
    _unreported_plans,
    _note_unreported_unlocked,
    _forget_unreported_unlocked,
    _running_write,
    _check_design_plan_unlocked,
    _plans_on_deleted_pages,
    _save_plan_entries,
    _plan_entry,
    _settle_plans_unlocked,
    _record_dynamic_plan_uncertainties,
    _adopt_dynamic_plans_unlocked,
    _uncertain_plan_message,
    _reconciled_plan,
    _open_plan_ids,
    _prune_plan_files,
    _save_plan_readback,
    _spend_plan_id,
    _running_plans,
    _direct_claim_id,
    _claim_direct_plan,
    _abandon_direct_plan,
    _settle_direct_plan,
)
from control_operations import (
    _dynamic_plan_seq,
    _is_mutating_dynamic_plan,
    _dynamic_plan_phases,
    _dynamic_plan_summary,
    _expire_dynamic_plan_unlocked,
    _prune_dynamic_plans_unlocked,
    _claim_dynamic_plan_unlocked,
    submit_dynamic_plan,
    _dynamic_plan_result,
    run_dynamic_plan,
    _wake_poll_holds,
    _register_op_done,
    _signal_operation_done,
    wait_for_operation,
    _poll_hold_event,
    poll_wake,
    _active_marker,
    poll,
    _poll_once,
    handoff_signature,
    result,
    status,
    history,
    history_detail,
    operation_detail,
    pinned_operation_transitions,
    note_native_started,
    restart_delivery_report,
)
from control_setup_cli import (
    next_setup_step,
    setup_status,
    prepared_status,
    require_work_current,
    require_watch_current,
    run_control_operation,
    first_read,
    main,
)


if __name__ == '__main__':
    raise SystemExit(main())
