"""Opt-in report intake and weekly review. Run with tools/feedback_collector.py."""
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import local_endpoint

from .feedback import MAX_REPORT_BYTES, SCHEMA, validate_report


REPORTS = '/v1/plugin-reports'
MAX_WEEKLY_ROWS = 4096
MAX_GRANTS = 128
MIN_PERCENTILE_SAMPLES = 20
SCOPE = re.compile(r'[a-z0-9][a-z0-9._-]{0,63}')
BEARER = re.compile(r'Bearer ([A-Za-z0-9._~+/=-]{32,256})')
HISTOGRAMS = ('queue_ms', 'plugin_ms', 'e2e_ms')
IDENTITY = ('schema', 'plugin_id', 'plugin_version', 'report_id', 'period', 'interval')


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(',', ':')).encode()


def decode(raw):
    def object_from_pairs(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError('Duplicate JSON field')
        return value

    def invalid_constant(_):
        raise ValueError('Non-finite JSON number')

    return json.loads(raw, object_pairs_hook=object_from_pairs, parse_constant=invalid_constant)


def grant_index(grants):
    if not isinstance(grants, list) or not 1 <= len(grants) <= MAX_GRANTS:
        raise ValueError('Invalid collector grants')
    result = {}
    for row in grants:
        if not isinstance(row, dict) or set(row) != {'token_sha256', 'project_id', 'plugin_id', 'role'}:
            raise ValueError('Invalid collector grant')
        digest, project, plugin, role = (row[field] for field in ('token_sha256', 'project_id', 'plugin_id', 'role'))
        if (not all(isinstance(field, str) for field in row.values())
                or not re.fullmatch(r'[0-9a-f]{64}', digest) or digest in result
                or not SCOPE.fullmatch(project) or not SCOPE.fullmatch(plugin) or role not in {'read', 'submit'}):
            raise ValueError('Invalid or duplicate collector grant')
        result[digest] = (project, plugin, role)
    return result


@contextmanager
def connect(path):
    with closing(sqlite3.connect(path)) as connection, connection:
        yield connection


def prepare_db(path):
    parent = Path(path).expanduser().absolute().parent
    if (os.name != 'posix' or parent.is_symlink() or not parent.is_dir()
            or parent.stat().st_mode & 0o077 or parent.stat().st_uid != os.getuid()):
        raise ValueError('Use an owner-only collector directory')
    path = parent / Path(path).name
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    os.close(fd)
    if not path.is_file() or path.stat().st_mode & 0o077 or path.stat().st_uid != os.getuid():
        raise ValueError('Invalid database file')
    with connect(path) as db:
        db.execute('''CREATE TABLE IF NOT EXISTS reports (
            project TEXT NOT NULL, plugin TEXT NOT NULL, id TEXT NOT NULL, payload BLOB NOT NULL,
            start TEXT NOT NULL, end TEXT NOT NULL, expires TEXT NOT NULL,
            PRIMARY KEY (project, plugin, id))''')
        db.execute('CREATE INDEX IF NOT EXISTS reports_window ON reports(project, plugin, start, end)')
        db.execute('CREATE INDEX IF NOT EXISTS reports_expiry ON reports(expires)')
        db.execute('''CREATE TABLE IF NOT EXISTS intake (
            project TEXT NOT NULL, plugin TEXT NOT NULL, day TEXT NOT NULL,
            status TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY (project, plugin, day, status))''')
    return path


def purge(db, when, retention_days):
    db.execute('DELETE FROM reports WHERE expires <= ?', (when.isoformat(),))
    oldest = (when - timedelta(days=retention_days)).date().isoformat()
    db.execute('DELETE FROM intake WHERE day < ?', (oldest,))


def count_intake(db, scope, day, status):
    db.execute('''INSERT INTO intake VALUES (?, ?, ?, ?, 1)
        ON CONFLICT (project, plugin, day, status) DO UPDATE SET count=count+1''', (*scope, day, status))


def instant_key(value):
    instant = datetime.fromisoformat(value)
    full = instant.strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    seconds = instant.strftime('%Y-%m-%dT%H:%M:%SZ')
    if instant.tzinfo != timezone.utc or value not in (seconds, full):
        raise ValueError('Expected a canonical UTC timestamp')
    return full


def report_identity(value):
    if not isinstance(value, dict) or not all(isinstance(value.get(k), str) for k in IDENTITY if k != 'period'):
        raise ValueError('Missing report identity')
    report_id = UUID(value['report_id'])
    if report_id.version != 4 or str(report_id) != value['report_id']:
        raise ValueError('Expected a canonical UUIDv4')
    if (not SCOPE.fullmatch(value['schema']) or not SCOPE.fullmatch(value['plugin_id'])
            or not re.fullmatch(r'[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}', value['plugin_version'])
            or value['interval'] not in {'complete', 'process_restart', 'counter_reset'}):
        raise ValueError('Invalid report identity')
    period = value['period']
    if not isinstance(period, dict) or set(period) != {'start', 'end_exclusive'}:
        raise ValueError('Invalid report period')
    start, end = (datetime.fromisoformat(instant_key(period[k])) for k in ('start', 'end_exclusive'))
    if not timedelta(0) < end - start <= timedelta(days=31):
        raise ValueError('Invalid report period')
    return canonical({k: value[k] for k in IDENTITY})


def store(path, project, report, retention_days):
    now = datetime.now(timezone.utc)
    scope = (project, report['plugin_id'], report['report_id'])
    payload = canonical(report)
    start, end = (instant_key(report['period'][key]) for key in ('start', 'end_exclusive'))
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        purge(db, now, retention_days)
        prior = db.execute('SELECT payload FROM reports WHERE project=? AND plugin=? AND id=?', scope).fetchone()
        if prior is not None:
            duplicate = prior[0] == payload
            count_intake(db, scope[:2], now.date().isoformat(), 'duplicate' if duplicate else 'conflict')
            return HTTPStatus.OK if duplicate else HTTPStatus.CONFLICT
        db.execute('INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?)',
                   (*scope, payload, start, end, (now + timedelta(days=retention_days)).isoformat()))
        count_intake(db, scope[:2], now.date().isoformat(), 'stored')
    return HTTPStatus.CREATED


def ambiguous_intervals(reports):
    # The report intentionally carries no installation key. Any overlapping interval in a version is ambiguous.
    previous = {}
    ambiguous = set()
    for index, report in enumerate(reports):
        version = (report['schema'], report['plugin_version'])
        period = {key: instant_key(instant) for key, instant in report['period'].items()}
        prior = previous.get(version)
        if prior and period['start'] < prior[0]:
            ambiguous.update((index, prior[1]))
        if not prior or period['end_exclusive'] > prior[0]:
            previous[version] = (period['end_exclusive'], index)
    return ambiguous


def percentiles(count, buckets):
    if count < MIN_PERCENTILE_SAMPLES:
        return None
    return {f'p{p}_upper_ms': next((float(bound) for bound, n in buckets.items()
                                   if bound != '+Inf' and n >= (count * p + 99) // 100), None)
            for p in (50, 95)}


def chart(histograms):
    grouped = defaultdict(list)
    for hist in histograms:
        boundaries = tuple(sorted(hist['cumulative_buckets'], key=float))
        grouped[boundaries].append(hist)
    result = []
    for boundaries, rows in sorted(grouped.items()):
        count = sum(row['count'] for row in rows)
        buckets = {bound: sum(row['cumulative_buckets'][bound] for row in rows) for bound in boundaries}
        result.append({'count': count, 'sum': math.fsum(row['sum'] for row in rows),
                       'cumulative_buckets': buckets, 'percentiles': percentiles(count, buckets)})
    return result


def summarize_operations(reports):
    grouped = defaultdict(list)
    for report in reports:
        for row in report['operations']:
            key = (report['schema'], report['plugin_version'], row['operation'], row['outcome'])
            grouped[key].append(row)
    totals = Counter()
    for (schema, version, operation, _), rows in grouped.items():
        totals[schema, version, operation] += sum(r['completed_count'] for r in rows)
    result = []
    for (schema, version, operation, outcome), rows in sorted(grouped.items()):
        count = sum(row['completed_count'] for row in rows)
        completed = totals[schema, version, operation]
        histograms = {name: chart(row[name] for row in rows if name in row) for name in HISTOGRAMS}
        warnings = []
        if any(len(lanes) > 1 for lanes in histograms.values()):
            warnings.append('different-bucket-boundaries')
        if completed < MIN_PERCENTILE_SAMPLES or any(lane['percentiles'] is None for lanes in histograms.values() for lane in lanes):
            warnings.append('insufficient-samples')
        result.append({'schema': schema, 'plugin_version': version, 'operation': operation, 'outcome': outcome,
                       'completed_count': count, 'observed_completed': completed,
                       'outcome_fraction': count / completed if completed else None,
                       'histograms': histograms, 'warnings': warnings})
    return result


def summarize_signals(reports):
    grouped = defaultdict(lambda: {'change_gaps': Counter(), 'change_events': Counter(), 'delivery': Counter(),
                                    'live_change_reports': 0, 'delivery_reports': 0})
    for report in reports:
        row = grouped[report['schema'], report['plugin_version']]
        if 'live_changes' in report:
            row['live_change_reports'] += 1
            for change in report['live_changes']['changes']:
                row['change_events'][change['change_type'], change['origin']] += change['count']
            for gap in report['live_changes']['gaps']:
                row['change_gaps'][gap['reason']] += gap['count']
        if 'delivery' in report:
            row['delivery_reports'] += 1
            row['delivery'].update(report['delivery'])
    result = []
    for (schema, version), row in sorted(grouped.items()):
        events = [{'change_type': change, 'origin': origin, 'count': count}
                  for (change, origin), count in sorted(row.pop('change_events').items())]
        result.append({'schema': schema, 'plugin_version': version, **row, 'change_events': events})
    return result


def review_candidates(groups, signals):
    candidates = [
        {key: row[key] for key in ('schema', 'plugin_version', 'operation', 'outcome', 'completed_count')}
        for row in groups if row['outcome'] in {'error', 'uncertain', 'expired'} and row['completed_count']
    ]
    for row in signals:
        for reason, count in sorted(row['change_gaps'].items()):
            if count:
                candidates.append({'schema': row['schema'], 'plugin_version': row['plugin_version'],
                                   'signal': 'change-gap', 'reason': reason, 'count': count})
    return candidates


def weekly(path, project, plugin, start, retention_days):
    end = start + timedelta(days=7)
    start_at, end_at = (day.isoformat() + 'T00:00:00Z' for day in (start, end))
    start_key, end_key = instant_key(start_at), instant_key(end_at)
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        purge(db, datetime.now(timezone.utc), retention_days)
        rows = db.execute('''SELECT payload FROM reports
            WHERE project=? AND plugin=? AND start < ? AND end > ?
            ORDER BY start, end, id LIMIT ?''', (project, plugin, end_key, start_key, MAX_WEEKLY_ROWS + 1)).fetchall()
        intake = dict(db.execute('''SELECT status, SUM(count) FROM intake
            WHERE project=? AND plugin=? AND day>=? AND day<? GROUP BY status''',
                                 (project, plugin, start.isoformat(), end.isoformat())))
    if len(rows) > MAX_WEEKLY_ROWS:
        raise OverflowError('Too many reports for a weekly summary')
    reports = [json.loads(row[0]) for row in rows]
    complete = [report for report in reports if report['interval'] == 'complete']
    ambiguous = ambiguous_intervals(complete)

    def contained(report):
        period = report['period']
        return start_key <= instant_key(period['start']) and instant_key(period['end_exclusive']) <= end_key

    eligible = [report for i, report in enumerate(complete) if i not in ambiguous and contained(report)]
    groups, signals = summarize_operations(eligible), summarize_signals(eligible)
    return {'plugin_id': plugin, 'period': {'start': start_at, 'end_exclusive': end_at},
            'reports_received': len(reports), 'intervals': Counter(report['interval'] for report in reports),
            'ambiguous_overlap_reports': len(ambiguous),
            'boundary_crossing_reports': sum(not contained(report) for report in reports),
            'included_reports': len(eligible), 'groups': groups, 'signals': signals,
            'review_candidates': review_candidates(groups, signals), 'intake_received_in_week': intake,
            'sample': 'opt-in-reports'}


def create_server(path, grants, *, port=0, adapters=None, retention_days=30):
    credentials = grant_index(grants)
    if type(retention_days) is not int or not 1 <= retention_days <= 365:
        raise ValueError('Retention must be between 1 and 365 days')
    builtin = ('figma-flow', SCHEMA)
    if adapters and builtin in adapters:
        raise ValueError('The built-in Figma Flow validator cannot be replaced')
    registry = {builtin: validate_report, **(adapters or {})}
    db_path = prepare_db(path)

    class Server(ThreadingHTTPServer):
        next_purge = 0

        def service_actions(self):
            now = time.monotonic()
            if now >= self.next_purge:
                self.next_purge = now + 60
                try:
                    with connect(db_path) as db:
                        purge(db, datetime.now(timezone.utc), retention_days)
                except sqlite3.Error:
                    pass  # A later tick or an intake transaction will retry.

    class Handler(BaseHTTPRequestHandler):
        timeout = local_endpoint.timeout_seconds('request')

        def log_message(self, *_):
            pass

        def reply(self, status, value):
            body = canonical(value)
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def grant(self, role):
            entries = self.headers.get_all('Authorization', [])
            match = BEARER.fullmatch(entries[0]) if len(entries) == 1 else None
            scope = credentials.get(hashlib.sha256(match[1].encode()).hexdigest()) if match else None
            if scope is None or scope[2] != role:
                self.reply(HTTPStatus.FORBIDDEN, {'status': 'forbidden'})
                return None
            return scope[:2]

        def rejected(self, scope, status, reason):
            try:
                with connect(db_path) as db:
                    count_intake(db, scope, datetime.now(timezone.utc).date().isoformat(), reason)
            except sqlite3.Error:
                pass
            self.reply(status, {'status': reason})

        def do_POST(self):
            if self.path != REPORTS:
                self.reply(HTTPStatus.NOT_FOUND, {'status': 'not-found'})
                return
            scope = self.grant('submit')
            if scope is None:
                return
            try:
                length = self.headers.get_all('Content-Length', [])
                if (self.headers.get('Transfer-Encoding') is not None or len(length) != 1
                        or not re.fullmatch(r'[1-9][0-9]{0,5}', length[0])
                        or self.headers.get_content_type() != 'application/json'):
                    raise ValueError('Invalid report request')
                size = int(length[0])
                if size > MAX_REPORT_BYTES:
                    self.rejected(scope, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, 'report-too-large')
                    return
                body = self.rfile.read(size)
                if len(body) != size:
                    raise ValueError('Incomplete request')
                value = decode(body)
                identity = report_identity(value)
                project, plugin = scope
                if value['plugin_id'] != plugin:
                    self.rejected(scope, HTTPStatus.FORBIDDEN, 'forbidden')
                    return
                adapter = registry.get((plugin, value['schema']))
                if adapter is None:
                    raise ValueError('Unknown report schema')
                accepted = adapter(value)
                if report_identity(accepted) != identity:
                    raise ValueError('An adapter cannot change the report identity')
                status = store(db_path, project, accepted, retention_days)
            except (ValueError, OverflowError, RecursionError, KeyError, TypeError):
                self.rejected(scope, HTTPStatus.UNPROCESSABLE_ENTITY, 'invalid-report')
                return
            except (sqlite3.Error, TimeoutError):
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, {'status': 'unavailable'})
                return
            self.reply(status, {'status': {201: 'stored', 200: 'duplicate', 409: 'conflict'}[status]})

        def do_GET(self):
            try:
                route = urlsplit(self.path)
            except ValueError:
                self.reply(HTTPStatus.BAD_REQUEST, {'status': 'invalid-window'})
                return
            if route.path != REPORTS + '/weekly':
                self.reply(HTTPStatus.NOT_FOUND, {'status': 'not-found'})
                return
            scope = self.grant('read')
            if scope is None:
                return
            try:
                params = parse_qs(route.query, strict_parsing=True, max_num_fields=2)
                if set(params) != {'plugin_id', 'start'} or not all(len(values) == 1 for values in params.values()):
                    raise ValueError('Invalid weekly query')
                project, plugin = scope
                if params['plugin_id'] != [plugin]:
                    self.reply(HTTPStatus.FORBIDDEN, {'status': 'forbidden'})
                    return
                date_text = params['start'][0]
                start = date.fromisoformat(date_text)
                if date_text != start.isoformat():
                    raise ValueError('Expected YYYY-MM-DD')
                result = weekly(db_path, project, plugin, start, retention_days)
            except (ValueError, OverflowError):
                self.reply(HTTPStatus.BAD_REQUEST, {'status': 'invalid-window'})
                return
            except sqlite3.Error:
                self.reply(HTTPStatus.SERVICE_UNAVAILABLE, {'status': 'unavailable'})
                return
            self.reply(HTTPStatus.OK, result)

    return Server((local_endpoint.BIND_HOST, port), Handler)
