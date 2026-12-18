"""Workspace destinations for explicitly sending one exported metrics report."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .secrets import SecretResolver

_CONFIG_NAME = 'metrics-destinations.json'
_CONFIG_SCHEMA = 'figma-flow-metrics-destinations-v1'
_MAX_DESTINATIONS = 32
_MAX_CONFIG_BYTES = 262144
_MAX_BEARER_LENGTH = 8192
_NAME = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')
_ENV_REF = re.compile(r'\$\{[A-Za-z_][A-Za-z0-9_]*\}')
_BEARER = re.compile(r'[A-Za-z0-9._~+/-]+=*')
_SLACK_HOSTS = {'hooks.slack.com', 'hooks.slack-gov.com'}
_SLACK_PATH = re.compile(r'/services/[A-Za-z0-9]+/[A-Za-z0-9]+/[A-Za-z0-9]+')
# Named destinations must reach only the explicitly resolved URL, independent of proxy settings.
_OPENER = None  # Built on first use by _opener().


def __getattr__(name: str) -> Any:
    if name == 'feedback':
        from . import feedback as _feedback
        globals()['feedback'] = _feedback
        return _feedback
    if name == 'SecretResolver':
        from .secrets import SecretResolver as _SecretResolver
        globals()['SecretResolver'] = _SecretResolver
        return _SecretResolver
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


def _resolve_attr(name: str) -> Any:
    value = globals().get(name)
    if value is None:
        return __getattr__(name)
    return value


def _opener():
    import urllib.request
    feedback = _resolve_attr('feedback')
    return feedback._opener(globals(), urllib.request.ProxyHandler({}), feedback._NoRedirect)


class _DestinationError(ValueError):
    """An error whose message is safe to print."""


def _config_path(workspace: Path) -> Path:
    workspace = workspace.expanduser().absolute()
    if workspace.is_symlink() or not workspace.is_dir():
        raise _DestinationError('Specify an existing workspace directory without symlinks')
    info = workspace.stat()
    if os.name == 'posix' and (info.st_uid != os.getuid() or info.st_mode & 0o022):
        raise _DestinationError('Destination settings require an owner-controlled workspace directory')
    return workspace / _CONFIG_NAME


def _check_ref(value: str) -> None:
    if isinstance(value, str) and len(value) <= 256:
        if _ENV_REF.fullmatch(value):
            return
        if value.startswith(('file:/', 'file:~/')) and not any(ord(char) < 32 for char in value):
            return
    raise _DestinationError('Use a whole secret reference: ${ENV_VAR}, file:/absolute/path or file:~/path')


def _validate_destination(name: str, row: dict) -> None:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise _DestinationError('Destination names use 1–64 lowercase letters, digits, dashes or underscores')
    if (not isinstance(row, dict) or not {'type', 'url_ref'} <= row.keys() <= {'type', 'url_ref', 'bearer_ref'}
            or row['type'] not in ('slack', 'rest')):
        raise _DestinationError('Destination settings must specify a Slack or REST endpoint reference')
    _check_ref(row['url_ref'])
    if 'bearer_ref' in row:
        if row['type'] != 'rest':
            raise _DestinationError('A bearer reference is supported only for REST destinations')
        _check_ref(row['bearer_ref'])


def _load_config(path: Path) -> dict:
    try:
        path.lstat()
    except FileNotFoundError:
        return {}
    try:
        feedback = _resolve_attr('feedback')
        raw = feedback._private_bytes(path, _MAX_CONFIG_BYTES, 'Destination settings')
        settings = json.loads(raw)
    except (ValueError, RecursionError):
        raise _DestinationError('Destination settings must be an owner-only, bounded JSON file') from None
    if (not isinstance(settings, dict) or settings.keys() != {'schema', 'destinations'}
            or settings['schema'] != _CONFIG_SCHEMA or not isinstance(settings['destinations'], dict)
            or len(settings['destinations']) > _MAX_DESTINATIONS):
        raise _DestinationError('Destination settings have an invalid schema or exceed 32 destinations')
    for name, row in settings['destinations'].items():
        _validate_destination(name, row)
    return settings['destinations']


def _public_destination(name: str, row: dict) -> dict:
    return {'name': name, 'type': row['type'], 'bearer_configured': 'bearer_ref' in row}


def _load_report(path: Path) -> tuple[bytes, dict]:
    try:
        feedback = _resolve_attr('feedback')
        raw = feedback._private_bytes(path.expanduser(), feedback.MAX_REPORT_BYTES, 'Report')
        value = json.loads(raw)
        if isinstance(value, dict) and value.get('schema') == feedback.SCHEMA:
            report = feedback.validate_report(value)
        else:
            from .improvement import validate_diagnostics
            report = validate_diagnostics(value)
        if feedback.canonical_bytes(report) != raw:
            raise ValueError('Noncanonical report')
    except (ValueError, RecursionError):
        raise _DestinationError('Use an unedited, owner-only report exported by Figma Flow') from None
    return raw, report


def _resolve(ref: str, resolver: SecretResolver) -> str:
    try:
        return resolver.resolve(ref)
    except (OSError, ValueError):
        raise _DestinationError('A destination secret reference could not be resolved') from None


def _validate_url(url: str, kind: str) -> None:
    from urllib.parse import urlsplit
    import local_endpoint
    try:
        if not re.fullmatch(r'[!-~]{1,4096}', url) or any(char in url for char in ('?', '#', '\\')):
            raise ValueError
        target = urlsplit(url)
        host, port = target.hostname, target.port
        if not host or target.username is not None or target.password is not None or port == 0:
            raise ValueError
        authority = f'[{host}]' if ':' in host else host
        if port is not None:
            authority += f':{port}'
        if authority.lower() != target.netloc.lower() or not re.fullmatch(r'[a-z0-9.:-]+', host):
            raise ValueError
        if kind == 'slack':
            if (target.scheme != 'https' or host not in _SLACK_HOSTS or port not in (None, 443)
                    or not _SLACK_PATH.fullmatch(target.path)):
                raise ValueError
        elif not (target.scheme == 'https' or
                  (target.scheme == 'http' and host in local_endpoint.LOOPBACK_HOSTS)):
            raise ValueError
    except ValueError:
        if kind == 'slack':
            raise _DestinationError('Slack requires an HTTPS incoming webhook URL from Slack or GovSlack') from None
        raise _DestinationError('REST requires HTTPS or loopback HTTP with no embedded credentials, query or fragment') from None


def _slack_text(report: dict) -> str:
    feedback = _resolve_attr('feedback')
    if report['schema'] == feedback.SCHEMA:
        counts = dict.fromkeys(feedback.OUTCOMES, 0)
        for row in report['operations']:
            counts[row['outcome']] += row['completed_count']
        interval = {'complete': 'complete', 'process_restart': 'serve restarted',
                    'counter_reset': 'counters reset'}[report['interval']]
        return (f'Figma Flow feedback\nInterval: {interval}\n'
                f'Operations: {counts["ok"]} OK, {counts["error"]} errors, {counts["uncertain"]} uncertain, '
                f'{counts["expired"]} expired, {counts["unknown"]} unknown.')
    counts = {
        status: sum(row[status] for row in report['checks'])
        for status in ('verified', 'needs_retouch', 'unknown')
    }
    return (f'Figma Flow diagnostics\n'
            f'Checks: {counts["verified"]} verified, {counts["needs_retouch"]} to retouch, {counts["unknown"]} unknown.\n'
            f'Improvement candidates: {len(report["candidates"])}.')


def _send_slack(url: str, payload: bytes, headers: dict[str, str]) -> dict:
    from .registry import load_schema
    feedback = _resolve_attr('feedback')
    timeout = float(load_schema()['defaults']['sinkTimeoutSec'])
    status, error, retry_after = feedback._post_json(_opener(), url, payload, headers, timeout)
    result = {'status': 'failed', 'attempts': 1, 'http_status': status}
    if error:
        result['error'] = error
    if status is None or status >= 500:
        result['status'] = 'uncertain'
    elif 200 <= status < 300:
        result['status'] = 'accepted'
    elif status == 429:
        result['status'] = 'rate_limited'
        if retry_after and re.fullmatch(r'[0-9]{1,9}', retry_after):
            result['retry_after_seconds'] = int(retry_after)
    return result


def _send_report(args: argparse.Namespace, row: dict) -> dict:
    raw, report = _load_report(args.report)
    resolver = _resolve_attr('SecretResolver')()
    url = _resolve(row['url_ref'], resolver)
    _validate_url(url, row['type'])
    headers = {'Content-Type': 'application/json'}
    if 'bearer_ref' in row:
        token = _resolve(row['bearer_ref'], resolver)
        if len(token) > _MAX_BEARER_LENGTH or not _BEARER.fullmatch(token):
            raise _DestinationError('The REST bearer reference did not resolve to a valid token')
        headers['Authorization'] = f'Bearer {token}'
    if row['type'] == 'slack':
        message = _slack_text(report)
        payload = json.dumps({'text': message}, ensure_ascii=True).encode('ascii')
    else:
        headers['Idempotency-Key'] = report['report_id']
        payload = raw
    result = {
        'destination': args.name, 'type': row['type'], 'schema': report['schema'], 'report_id': report['report_id'],
        'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest(),
    }
    if args.dry_run:
        result.update(status='dry_run', attempts=0)
        if row['type'] == 'slack':
            result['text'] = message
    elif row['type'] == 'slack':
        result.update(_send_slack(url, payload, headers))
    else:
        feedback = _resolve_attr('feedback')
        result.update(feedback._submit_bytes(_opener(), url, payload, report['report_id'], headers))
    return result


def register_destination_subparser(actions: argparse._SubParsersAction) -> None:
    parser = actions.add_parser('destination', help='Configure and explicitly send reports to Slack or REST')
    commands = parser.add_subparsers(dest='destination_action', required=True)
    for action, help_text in (
        ('set', 'Save a named destination using secret references'),
        ('list', 'List destination names and types'),
        ('remove', 'Remove one named destination'),
        ('send', 'Validate and send one exported report'),
    ):
        command = commands.add_parser(action, help=help_text)
        command.add_argument('--workspace', type=Path, required=True)
        if action != 'list':
            command.add_argument('--name', required=True)
        if action == 'set':
            command.add_argument('--type', dest='destination_type', choices=('slack', 'rest'), required=True)
            command.add_argument('--url-ref', required=True)
            command.add_argument('--bearer-ref')
        if action == 'send':
            command.add_argument('--report', type=Path, required=True)
            command.add_argument('--dry-run', action='store_true')


def run_destination(args: argparse.Namespace) -> tuple[int, str]:
    """Perform one explicit, workspace-scoped destination command."""
    import private_io
    try:
        path = _config_path(args.workspace)
        action = args.destination_action
        if action in ('set', 'remove'):
            with private_io.locked_update(path):
                configured = _load_config(path)
                if action == 'set':
                    row = {'type': args.destination_type, 'url_ref': args.url_ref}
                    if args.bearer_ref is not None:
                        row['bearer_ref'] = args.bearer_ref
                    _validate_destination(args.name, row)
                    configured[args.name] = row
                    if len(configured) > _MAX_DESTINATIONS:
                        raise _DestinationError('A workspace supports at most 32 destinations')
                    result = _public_destination(args.name, row)
                else:
                    if configured.pop(args.name, None) is None:
                        raise _DestinationError('No destination with that name in this workspace')
                    result = {'removed': args.name}
                private_io.atomic_write_json(path, {'schema': _CONFIG_SCHEMA, 'destinations': configured},
                                             create_parent=False)
        else:
            configured = _load_config(path)
            if action == 'list':
                result = {'destinations': [_public_destination(name, configured[name]) for name in sorted(configured)]}
            else:
                if args.name not in configured:
                    raise _DestinationError('No destination with that name in this workspace')
                result = _send_report(args, configured[args.name])
        code = 0 if action != 'send' or result['status'] in {'accepted', 'dry_run'} else 2
    except _DestinationError as error:
        code, result = 2, {'error': str(error)}
    except (OSError, ValueError):
        code, result = 2, {'error': 'Destination operation failed while accessing local files or transport'}
    return code, json.dumps(result, ensure_ascii=True) + '\n'
