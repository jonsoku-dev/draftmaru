"""Manual, user-started feedback reports: interval deltas of local metrics, strict allowlist, explicit submit.

Nothing here runs in the background. A report is the difference between two local `/metrics/json`
snapshots of the same serve process; only allowlisted aggregate fields ever leave the PC.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import time
from typing import TYPE_CHECKING, Any

import local_endpoint
import private_io
import runtime_limits

if TYPE_CHECKING:
    import urllib.request
    from .secrets import SecretResolver

SCHEMA = 'figma-flow-feedback-v1'
START_SCHEMA = 'figma-flow-feedback-start-v1'
PLUGIN_ID = 'figma-flow'

_ROOT = Path(__file__).resolve().parents[2]
_POLICY = json.loads((_ROOT / 'library' / 'figma-profile' / 'policy.json').read_bytes())
OPERATIONS = frozenset(op for ops in _POLICY['taskOperations'].values() for op in ops) | {'unknown'}
OUTCOMES = frozenset({'ok', 'error', 'uncertain', 'expired', 'unknown'})
CHANGE_TYPES = frozenset({'CREATE', 'DELETE', 'PROPERTY_CHANGE', 'unknown'})
ORIGINS = frozenset({'figma-flow-plugin', 'unknown'})
OS_FAMILIES = frozenset({'macos', 'windows', 'linux', 'other'})
INTERVALS = frozenset({'complete', 'process_restart', 'counter_reset'})
HISTOGRAMS = {
    'queue_ms': 'figma_flow_operation_queue_ms',
    'plugin_ms': 'figma_flow_operation_plugin_ms',
    'e2e_ms': 'figma_flow_operation_e2e_ms',
}
DELIVERY_FIELDS = ('export_ok', 'export_error', 'queue_dropped')

MAX_COUNT = 10 ** 9
MAX_SUM = 1e15
MAX_ROWS = 64
MAX_BOUNDS = 32
MAX_PERIOD = timedelta(days=31)
MAX_REPORT_BYTES = 65536
MAX_START_BYTES = 262144
# Seconds form stays accepted; exports use exactly six fraction digits. Both are UTC.
_TIME = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{6})?Z')
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_INSTANCE = re.compile(r'[0-9a-f]{32}')
_START_KEYS = {'schema', 'instance', 'generated_at', 'plugin_version', 'live_changes_enabled',
               'operations', 'changes', 'gaps', 'delivery'}


def utc_from_ns(unix_ns: int) -> str:
    """Canonical microsecond UTC text, truncated (never rounded up past the instant)."""
    return (_EPOCH + timedelta(microseconds=unix_ns // 1000)).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def os_family() -> str:
    import platform
    return {'Darwin': 'macos', 'Windows': 'windows', 'Linux': 'linux'}.get(platform.system(), 'other')


def _gap_reasons() -> frozenset[str]:
    value = globals().get('GAP_REASONS')
    if value is None:
        from .types import LIVE_GAP_REASONS
        globals()['GAP_REASONS'] = LIVE_GAP_REASONS
        value = LIVE_GAP_REASONS
    return value


def _no_redirect():
    value = globals().get('_NoRedirect')
    if value is None:
        import urllib.request

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_args, **_kwargs):
                return None

        globals()['_NoRedirect'] = _NoRedirect
        value = _NoRedirect
    return value


def __getattr__(name: str) -> Any:
    if name == 'GAP_REASONS':
        return _gap_reasons()
    if name == '_NoRedirect':
        return _no_redirect()
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


# ---- validation -------------------------------------------------------------------------------

def _keys(value: Any, required: set[str], optional: set[str], where: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f'{where} must be an object')
    keys = set(value)
    if not required <= keys or keys - required - optional:
        raise ValueError(f'{where} keys must be {sorted(required)} plus optional {sorted(optional)}')
    return value


def _count(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COUNT:
        raise ValueError(f'{where} must be an integer between 0 and {MAX_COUNT}')
    return value


def _choice(value: Any, allowed: frozenset[str], where: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f'{where} is not an allowed value')
    return value


def _time(value: Any, where: str) -> datetime:
    match = _TIME.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ValueError(f'{where} must be YYYY-MM-DDTHH:MM:SSZ or YYYY-MM-DDTHH:MM:SS.ffffffZ')
    try:
        return datetime.strptime(value, '%Y-%m-%dT%H:%M:%S.%fZ' if match.group(1) else '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError(f'{where} is not a valid UTC time') from None


def bound_key(bound: float) -> str:
    return str(int(bound)) if float(bound).is_integer() else repr(float(bound))


def _histogram(value: Any, where: str) -> dict:
    _keys(value, {'count', 'sum', 'cumulative_buckets'}, set(), where)
    count = _count(value['count'], f'{where}.count')
    total = value['sum']
    if isinstance(total, bool) or not isinstance(total, (int, float)) or not math.isfinite(total) or not 0 <= total <= MAX_SUM:
        raise ValueError(f'{where}.sum must be a finite number between 0 and {MAX_SUM:g}')
    buckets = value['cumulative_buckets']
    if not isinstance(buckets, dict) or buckets.get('+Inf') != count or not 2 <= len(buckets) <= MAX_BOUNDS + 1:
        raise ValueError(f'{where}.cumulative_buckets needs 1-{MAX_BOUNDS} bounds and "+Inf" equal to count')
    bounds = []
    for key in buckets:
        if key == '+Inf':
            continue
        try:
            bound = float(key)
        except (TypeError, ValueError):
            raise ValueError(f'{where} has a non-numeric bucket bound') from None
        if not math.isfinite(bound) or bound <= 0 or bound_key(bound) != key:
            raise ValueError(f'{where} bucket bounds must be positive canonical numbers')
        bounds.append(bound)
    bounds.sort()
    if len(set(bounds)) != len(bounds):
        raise ValueError(f'{where} bucket bounds must be unique')
    ordered = {bound_key(b): _count(buckets[bound_key(b)], f'{where} bucket') for b in bounds}
    ordered['+Inf'] = count
    counts = list(ordered.values())
    if any(a > b for a, b in zip(counts, counts[1:])):
        raise ValueError(f'{where} cumulative bucket counts must not decrease')
    return {'count': count, 'sum': round(float(total), 3), 'cumulative_buckets': ordered}


def validate_report(payload: Any) -> dict:
    """Return the canonical normalized report or raise ValueError. Unknown keys or values are rejected."""
    _keys(payload, {'schema', 'plugin_id', 'plugin_version', 'report_id', 'period', 'interval', 'operations'},
          {'os_family', 'live_changes', 'delivery'}, 'report')
    if payload['schema'] != SCHEMA:
        raise ValueError(f'report.schema must be {SCHEMA}')
    if payload['plugin_id'] != PLUGIN_ID:
        raise ValueError(f'report.plugin_id must be {PLUGIN_ID}')
    version = payload['plugin_version']
    if not isinstance(version, str) or not local_endpoint.PACKAGE_VERSION_RE.fullmatch(version):
        raise ValueError('report.plugin_version must be MAJOR.MINOR.PATCH')
    report_id = payload['report_id']
    import uuid
    try:
        parsed_id = uuid.UUID(report_id) if isinstance(report_id, str) else None
    except ValueError:
        parsed_id = None
    if parsed_id is None or parsed_id.version != 4 or str(parsed_id) != report_id:
        raise ValueError('report.report_id must be a lowercase canonical UUIDv4')
    period = _keys(payload['period'], {'start', 'end_exclusive'}, set(), 'report.period')
    start, end = _time(period['start'], 'period.start'), _time(period['end_exclusive'], 'period.end_exclusive')
    if not start < end <= start + MAX_PERIOD:
        raise ValueError('report.period must satisfy start < end_exclusive <= start + 31 days')
    interval = _choice(payload['interval'], INTERVALS, 'report.interval')

    rows = payload['operations']
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError(f'report.operations must be a list of at most {MAX_ROWS} rows')
    operations = {}
    for index, row in enumerate(rows):
        where = f'operations[{index}]'
        _keys(row, {'operation', 'outcome', 'completed_count'}, set(HISTOGRAMS), where)
        key = (_choice(row['operation'], OPERATIONS, f'{where}.operation'), _choice(row['outcome'], OUTCOMES, f'{where}.outcome'))
        if key in operations:
            raise ValueError(f'{where} repeats operation and outcome')
        clean = {'operation': key[0], 'outcome': key[1], 'completed_count': _count(row['completed_count'], f'{where}.completed_count')}
        for field in HISTOGRAMS:
            if field in row:
                clean[field] = _histogram(row[field], f'{where}.{field}')
                if clean[field]['count'] > clean['completed_count']:
                    raise ValueError(f'{where}.{field}.count exceeds completed_count')
        operations[key] = clean
    report = {
        'schema': SCHEMA, 'plugin_id': PLUGIN_ID, 'plugin_version': version, 'report_id': report_id,
        'period': {'start': period['start'], 'end_exclusive': period['end_exclusive']},
        'interval': interval, 'operations': [operations[key] for key in sorted(operations)],
    }
    if 'os_family' in payload:
        report['os_family'] = _choice(payload['os_family'], OS_FAMILIES, 'report.os_family')
    if 'live_changes' in payload:
        live = _keys(payload['live_changes'], {'changes', 'gaps'}, set(), 'report.live_changes')
        report['live_changes'] = {
            'changes': _rows(live['changes'], {'change_type': CHANGE_TYPES, 'origin': ORIGINS}, 'live_changes.changes'),
            'gaps': _rows(live['gaps'], {'reason': _gap_reasons()}, 'live_changes.gaps'),
        }
    if 'delivery' in payload:
        delivery = _keys(payload['delivery'], set(DELIVERY_FIELDS), set(), 'report.delivery')
        report['delivery'] = {field: _count(delivery[field], f'delivery.{field}') for field in DELIVERY_FIELDS}
    if interval != 'complete' and (report['operations'] or 'live_changes' in report or 'delivery' in report):
        raise ValueError('An incomplete interval carries no operations, live_changes or delivery counts')
    return report


def _rows(rows: Any, labels: dict[str, frozenset[str]], where: str) -> list[dict]:
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError(f'{where} must be a list of at most {MAX_ROWS} rows')
    seen = {}
    for index, row in enumerate(rows):
        _keys(row, {*labels, 'count'}, set(), f'{where}[{index}]')
        key = tuple(_choice(row[name], allowed, f'{where}[{index}].{name}') for name, allowed in labels.items())
        if key in seen:
            raise ValueError(f'{where}[{index}] repeats its labels')
        seen[key] = {**dict(zip(labels, key)), 'count': _count(row['count'], f'{where}[{index}].count')}
    return [seen[key] for key in sorted(seen)]


def canonical_bytes(report: dict) -> bytes:
    """The exact bytes previewed, written and submitted for a normalized report."""
    return (json.dumps(report, ensure_ascii=True, allow_nan=False, sort_keys=True, indent=2) + '\n').encode('ascii')


# ---- capture and delta ------------------------------------------------------------------------

def _allowed(value: Any, allowed: frozenset[str]) -> str:
    return value if isinstance(value, str) and value in allowed else 'unknown'


def totals(snapshot: dict) -> dict:
    """Fold a `figma-flow-metrics-snapshot-v1` dict into allowlisted cumulative totals; all other labels are dropped."""
    if not isinstance(snapshot, dict) or snapshot.get('schema') != 'figma-flow-metrics-snapshot-v1':
        raise ValueError('Local metrics snapshot has an unexpected schema')
    instance, version, at_ns = snapshot.get('instance'), snapshot.get('plugin_version'), snapshot.get('generated_at_ns')
    if (not isinstance(instance, str) or not _INSTANCE.fullmatch(instance) or not isinstance(version, str)
            or not local_endpoint.PACKAGE_VERSION_RE.fullmatch(version) or isinstance(at_ns, bool) or not isinstance(at_ns, int) or at_ns <= 0):
        raise ValueError('The running serve started before this feedback version; restart serve, then run feedback-start again')
    ops: dict[str, dict] = {}
    changes: dict[str, int] = {}
    gaps: dict[str, int] = {}
    delivery = dict.fromkeys(DELIVERY_FIELDS, 0)

    def op_row(labels):
        key = _allowed(labels.get('operation'), OPERATIONS) + '|' + _allowed(labels.get('state'), OUTCOMES)
        return ops.setdefault(key, {'completed_count': 0})

    for counter in snapshot.get('counters') or []:
        name, labels, value = counter.get('name'), counter.get('labels') or {}, int(counter.get('value') or 0)
        if name == 'figma_flow_operations_total':
            op_row(labels)['completed_count'] += value
        elif name == 'figma_flow_live_changes_total':
            key = _allowed(labels.get('change_type'), CHANGE_TYPES) + '|' + _allowed(labels.get('origin'), ORIGINS)
            changes[key] = changes.get(key, 0) + value
        elif name == 'figma_flow_live_change_gaps_total':
            key = _allowed(labels.get('reason'), _gap_reasons())
            gaps[key] = gaps.get(key, 0) + value
        elif name == 'figma_flow_metrics_export_total':
            delivery['export_ok' if labels.get('status') == 'ok' else 'export_error'] += value
        elif name == 'figma_flow_metrics_queue_dropped_total':
            delivery['queue_dropped'] += value
    names = {metric: field for field, metric in HISTOGRAMS.items()}
    for hist in snapshot.get('histograms') or []:
        field = names.get(hist.get('name'))
        if field is None:
            continue
        row = op_row(hist.get('labels') or {}).setdefault(field, {'count': 0, 'sum': 0.0, 'cumulative_buckets': {}})
        row['count'] += int(hist['count'])
        row['sum'] += float(hist['sum'])
        for bound, value in hist['buckets']:
            key = '+Inf' if bound == '+Inf' else bound_key(float(bound))
            row['cumulative_buckets'][key] = row['cumulative_buckets'].get(key, 0) + int(value)
    sources = snapshot.get('sources') or {}
    return {
        'schema': START_SCHEMA, 'instance': instance, 'generated_at': utc_from_ns(at_ns),
        'plugin_version': version, 'live_changes_enabled': sources.get('live_changes') is True,
        'operations': ops, 'changes': changes, 'gaps': gaps, 'delivery': delivery,
    }


class _Reset(Exception):
    pass


def _minus(end: int, start: int) -> int:
    if end < start:
        raise _Reset
    return end - start


def _hist_delta(end: dict | None, start: dict | None) -> dict | None:
    if end is None:
        if start is not None:
            raise _Reset
        return None
    start = start or {'count': 0, 'sum': 0.0, 'cumulative_buckets': dict.fromkeys(end['cumulative_buckets'], 0)}
    if set(start['cumulative_buckets']) != set(end['cumulative_buckets']):
        raise _Reset
    count = _minus(end['count'], start['count'])
    if not count:
        return None
    return {
        'count': count,
        'sum': max(0.0, round(end['sum'] - start['sum'], 3)),
        'cumulative_buckets': {k: _minus(v, start['cumulative_buckets'][k]) for k, v in end['cumulative_buckets'].items()},
    }


def build_report(start: dict, end: dict, *, include_os: bool = False, report_id: str | None = None) -> dict:
    """Return a validated report for the interval [start, end] with a fresh UUID per export."""
    start, end = validate_start(start), validate_start(end)
    first, last = _time(start['generated_at'], 'start'), _time(end['generated_at'], 'end')
    if last == first:
        raise ValueError('Start and end were captured at the same instant; run feedback-end again')
    if last < first:
        raise ValueError('The end snapshot is older than the start file; run feedback-start again')
    if start['instance'] == end['instance'] and start['plugin_version'] != end['plugin_version']:
        raise ValueError('The start file does not match the running serve; run feedback-start again')
    import uuid
    report: dict[str, Any] = {
        'schema': SCHEMA, 'plugin_id': PLUGIN_ID, 'plugin_version': end['plugin_version'],
        'report_id': report_id or str(uuid.uuid4()),
        'period': {'start': start['generated_at'], 'end_exclusive': end['generated_at']},
        'interval': 'complete', 'operations': [],
    }
    if include_os:
        report['os_family'] = os_family()
    if start['instance'] != end['instance']:
        report['interval'] = 'process_restart'
        return validate_report(report)
    try:
        if start['operations'].keys() - end['operations'].keys():
            raise _Reset
        for key, row in end['operations'].items():
            before = start['operations'].get(key, {'completed_count': 0})
            out = {'completed_count': _minus(row['completed_count'], before['completed_count'])}
            for field in HISTOGRAMS:
                delta = _hist_delta(row.get(field), before.get(field))
                if delta:
                    out[field] = delta
            if out['completed_count'] or len(out) > 1:
                operation, outcome = key.split('|')
                report['operations'].append({'operation': operation, 'outcome': outcome, **out})
        if start['live_changes_enabled'] and end['live_changes_enabled']:
            report['live_changes'] = {
                'changes': [{'change_type': k.split('|')[0], 'origin': k.split('|')[1], 'count': n}
                            for k in end['changes'] if (n := _minus(end['changes'][k], start['changes'].get(k, 0)))],
                'gaps': [{'reason': k, 'count': n} for k in end['gaps'] if (n := _minus(end['gaps'][k], start['gaps'].get(k, 0)))],
            }
            if set(start['changes']) - set(end['changes']) or set(start['gaps']) - set(end['gaps']):
                raise _Reset
        report['delivery'] = {f: _minus(end['delivery'][f], start['delivery'][f]) for f in DELIVERY_FIELDS}
    except _Reset:
        report = {**report, 'interval': 'counter_reset', 'operations': []}
        report.pop('live_changes', None)
        report.pop('delivery', None)
    return validate_report(report)


def _private_bytes(path: Path, limit: int, what: str) -> bytes:
    path = Path(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        raise ValueError(f'{what} does not exist') from None
    if not path.is_file() or path.is_symlink() or info.st_size > limit:
        raise ValueError(f'{what} must be a regular file of at most {limit} bytes')
    if os.name == 'posix' and (info.st_mode & 0o077 or info.st_uid != os.getuid()):
        raise ValueError(f'{what} must be owner-only (0600)')
    return path.read_bytes()


def validate_start(value: Any) -> dict:
    """Return normalized cumulative totals (a start file or an end capture) or raise ValueError."""
    _keys(value, _START_KEYS, set(), 'start')
    if (value['schema'] != START_SCHEMA or not isinstance(value['instance'], str) or not _INSTANCE.fullmatch(value['instance'])
            or not isinstance(value['plugin_version'], str) or not local_endpoint.PACKAGE_VERSION_RE.fullmatch(value['plugin_version'])
            or not isinstance(value['live_changes_enabled'], bool)):
        raise ValueError('start header is invalid')
    _time(value['generated_at'], 'start.generated_at')

    def table(rows: Any, labels: tuple[frozenset[str], ...], where: str) -> dict:
        if not isinstance(rows, dict) or len(rows) > MAX_ROWS:
            raise ValueError(f'{where} must be an object of at most {MAX_ROWS} rows')
        for key in rows:
            parts = key.split('|') if isinstance(key, str) else []
            if len(parts) != len(labels) or any(part not in allowed for part, allowed in zip(parts, labels)):
                raise ValueError(f'{where} has a label outside the allowlist')
        return rows

    operations = {}
    for key, row in table(value['operations'], (OPERATIONS, OUTCOMES), 'start.operations').items():
        _keys(row, {'completed_count'}, set(HISTOGRAMS), 'start.operations row')
        operations[key] = {'completed_count': _count(row['completed_count'], 'start completed_count'),
                           **{f: _histogram(row[f], f'start {f}') for f in HISTOGRAMS if f in row}}
    return {
        **{k: value[k] for k in ('schema', 'instance', 'generated_at', 'plugin_version', 'live_changes_enabled')},
        'operations': operations,
        'changes': {k: _count(n, 'start change count') for k, n in table(value['changes'], (CHANGE_TYPES, ORIGINS), 'start.changes').items()},
        'gaps': {k: _count(n, 'start gap count') for k, n in table(value['gaps'], (_gap_reasons(),), 'start.gaps').items()},
        'delivery': {f: _count(n, 'start delivery count') for f, n in _keys(value['delivery'], set(DELIVERY_FIELDS), set(), 'start.delivery').items()},
    }


def load_start_file(path: Path) -> dict:
    raw = _private_bytes(path, MAX_START_BYTES, 'Start file')
    try:
        return validate_start(json.loads(raw.decode('utf-8')))
    except (UnicodeDecodeError, ValueError):
        raise ValueError('Start file is not a valid feedback start from this version; run feedback-start again') from None


def write_new(path: Path, raw: bytes) -> None:
    """Create ``path`` owner-only; never replace an existing file, even under concurrent exports."""
    path = Path(path).expanduser().absolute()
    parent = path.parent
    parent.mkdir(mode=private_io.PRIVATE_DIR_MODE, parents=True, exist_ok=True)
    flags = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(parent, flags)
    try:
        info = os.fstat(fd)
        if os.name == 'posix' and (info.st_uid != os.getuid() or info.st_mode & 0o022):
            raise ValueError('Feedback output needs an owner-controlled directory')
        private_io.atomic_write_dir_fd(fd, path.name, raw, exclusive=True)
    except FileExistsError:
        raise ValueError('Refusing to overwrite an existing feedback file; choose a new --out path') from None
    finally:
        os.close(fd)


def load_report_file(path: Path) -> tuple[bytes, dict]:
    """Read a report file and require that its bytes are exactly the canonical form of an allowlisted report."""
    raw = _private_bytes(path, MAX_REPORT_BYTES, 'Report')
    try:
        report = validate_report(json.loads(raw.decode('utf-8')))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError('Report is not JSON') from None
    if canonical_bytes(report) != raw:
        raise ValueError('Report bytes differ from the exported form; export a new report instead of editing it')
    return raw, report


# ---- explicit submission ----------------------------------------------------------------------

_OPENER = None


def _opener(holder: dict, *handlers) -> urllib.request.OpenerDirector:
    """Build ``holder['_OPENER']`` on first use: an opener loads the system CA bundle, which no other command needs."""
    if holder['_OPENER'] is None:
        import urllib.request
        holder['_OPENER'] = urllib.request.build_opener(*handlers)
    return holder['_OPENER']


def _post_json(opener: urllib.request.OpenerDirector, url: str, raw: bytes, headers: dict[str, str],
               timeout: float) -> tuple[int | None, str | None, str | None]:
    import http.client
    import urllib.error
    import urllib.request
    request = urllib.request.Request(url, data=raw, headers=headers, method='POST')
    try:
        with opener.open(request, timeout=timeout) as response:
            status = int(response.status)
            response.read(runtime_limits.NETWORK['maxErrorResponseBytes'])
            return status, None, None
    except urllib.error.HTTPError as exc:
        try:
            return int(exc.code), None, exc.headers.get('Retry-After') if exc.headers else None
        finally:
            exc.close()
    # Categories only: exception text can carry hosts, paths or response fragments.
    except TimeoutError:
        return None, 'timeout', None
    except http.client.HTTPException:
        return None, 'bad_http_response', None
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, 'reason', None)
        return None, 'timeout' if isinstance(reason, TimeoutError) else 'connection_failed', None


def submit(path: Path, url: str, *, headers: dict[str, str] | None = None, allow_insecure_http: bool = False,
           max_retries: int = 2, timeout: float | None = None, sleep=time.sleep,
           secret_resolver: SecretResolver | None = None) -> dict:
    """POST the exact report bytes once per attempt; retries resend the same bytes and report_id."""
    from .config import validate_http_url
    from .secrets import SecretResolver as _SecretResolver
    if isinstance(max_retries, bool) or not 0 <= max_retries <= 5:
        raise ValueError('max_retries must be between 0 and 5')
    raw, report = load_report_file(path)
    url = validate_http_url(url, allow_insecure_http=allow_insecure_http)
    resolved = (secret_resolver or _SecretResolver()).resolve_headers(headers)
    resolved['Content-Type'] = 'application/json'
    return _submit_bytes(_opener(globals(), _no_redirect()), url, raw, report['report_id'], resolved,
                         max_retries=max_retries, timeout=timeout, sleep=sleep)


def _submit_bytes(opener: urllib.request.OpenerDirector, url: str, raw: bytes, report_id: str,
                  headers: dict[str, str], *,
                  max_retries: int = 2, timeout: float | None = None, sleep=time.sleep) -> dict:
    from .registry import load_schema
    timeout = float(load_schema()['defaults']['sinkTimeoutSec']) if timeout is None else timeout
    result = {'report_id': report_id, 'bytes': len(raw), 'attempts': 0, 'status': 'failed',
              'http_status': None, 'failed_attempts': 0}
    for attempt in range(max_retries + 1):
        result['attempts'] = attempt + 1
        status, error, _retry_after = _post_json(opener, url, raw, headers, timeout)
        result['http_status'] = status
        result.pop('error', None)
        if error:
            result['error'] = error
        if status is not None and 200 <= status < 300:
            result['status'] = 'accepted'
            return result
        result['failed_attempts'] += 1
        if status == 409:
            result['status'] = 'conflict'
            return result
        if status is not None and not (status == 429 or status >= 500):
            return result
        if attempt < max_retries:
            sleep(min(8.0, 0.5 * 2 ** attempt))
    return result
