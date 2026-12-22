"""Rank recurring rework from local Figma Flow observations."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime, timezone
import uuid

import local_endpoint

from .feedback import MAX_COUNT, MAX_PERIOD, MAX_ROWS, PLUGIN_ID, _choice, _count, _keys, _time
from .registry import load_schema

SCHEMA = 'figma-flow-local-diagnostics-v1'
CHECKS_METRIC = 'figma_flow_retouch_checks_total'
ISSUES_METRIC = 'figma_flow_retouch_issues_total'
_CHECK_FIELDS = ('verified', 'needs_retouch', 'unknown')
_REPORT_KEYS = {'schema', 'plugin_id', 'report_id', 'period', 'checks', 'candidates', 'versions'}

_WEB_FIXTURES = 'tests/fixtures/web_fidelity_feedback'
_WEB_CHECK = 'tests/test_web_design_feedback_fidelity.cjs'
_REGRESSIONS = {
    'web-bottom-missing': (f'{_WEB_FIXTURES}/page.html', _WEB_CHECK),
    'web-partial-coverage': (f'{_WEB_FIXTURES}/bodyscroll.html', _WEB_CHECK),
    'web-svg-omission': (f'{_WEB_FIXTURES}/patterns.html', _WEB_CHECK),
    'web-visual-fallback': (f'{_WEB_FIXTURES}/extras.html', _WEB_CHECK),
    'graph-conflict': (
        'tests/test_graph_sync.py',
        'tests.test_graph_sync.GraphSyncTests.test_three_way_disjoint_and_convergent_accept_divergent_reject',
    ),
    'native-unconfirmed': (
        'tests/test_figma_control.py',
        'tests.test_figma_control.ControlTests.test_same_task_revision_focused_getter_recovers_uncertain_apply',
    ),
}


def _policy() -> dict:
    policy = load_schema()['diagnostics']
    if policy['schema'] != SCHEMA or policy['issueStages'].keys() != _REGRESSIONS.keys():
        raise ValueError('Diagnostics schema and regression checks do not match')
    return policy


def _period_bounds(period: object) -> tuple[datetime, datetime]:
    period = _keys(period, {'start', 'end_exclusive'}, set(), 'period')
    start = _time(period['start'], 'period.start')
    end = _time(period['end_exclusive'], 'period.end_exclusive')
    if not start < end or end - start > MAX_PERIOD:
        raise ValueError('Diagnostics period must be longer than zero and at most 31 days')
    return start, end


def _event_time(event: dict) -> datetime | None:
    seconds = event.get('timestamp_unix')
    if type(seconds) in (int, float):
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            pass
    try:
        return _time(event.get('timestamp_iso'), 'event.timestamp_iso')
    except ValueError:
        return None


def _valid_version(value: object) -> bool:
    return isinstance(value, str) and value.isascii() and local_endpoint.PACKAGE_VERSION_RE.fullmatch(value) is not None


def _version_rows(checks: Iterable[dict]) -> list[dict]:
    totals = defaultdict(Counter)
    for row in checks:
        totals[row['version']].update({field: row[field] for field in _CHECK_FIELDS})
    versions = []
    for version, counts in sorted(totals.items()):
        judged = counts['verified'] + counts['needs_retouch']
        versions.append({
            'version': version,
            **counts,
            'retouch_rate': round(counts['needs_retouch'] / judged, 6) if judged else None,
        })
    return versions


def build_diagnostics(events: Iterable[object], *, start: str, end_exclusive: str) -> dict:
    """Summarize known observations in the UTC half-open period and assign an export UUID."""
    policy = _policy()
    period = {'start': start, 'end_exclusive': end_exclusive}
    first, last = _period_bounds(period)
    checks, issues = defaultdict(Counter), Counter()
    issue_stages = policy['issueStages']
    for event in events:
        if not isinstance(event, dict) or event.get('kind') != 'counter':
            continue
        name = event.get('name')
        if name not in (CHECKS_METRIC, ISSUES_METRIC):
            continue
        labels, version, value = event.get('labels'), event.get('plugin_version'), event.get('value')
        if not isinstance(labels, dict) or not _valid_version(version):
            continue
        if type(value) not in (int, float) or not 1 <= value <= MAX_COUNT or value != int(value):
            continue
        operation = labels.get('operation')
        if operation not in policy['operations']:
            continue
        at = _event_time(event)
        if at is None or not first <= at < last:
            continue

        if name == CHECKS_METRIC:
            outcome = labels.get('outcome')
            if outcome in policy['outcomes']:
                checks[version, operation][outcome] += int(value)
        else:
            reason, stage = labels.get('reason'), labels.get('stage')
            if isinstance(reason, str) and reason in issue_stages and stage == issue_stages[reason]:
                issues[version, operation, reason, stage] += int(value)

    check_rows = [
        {'version': version, 'operation': operation, 'verified': counts['verified'],
         'needs_retouch': counts['needs-retouch'], 'unknown': counts['unknown']}
        for (version, operation), counts in checks.items()
    ]
    candidates = []
    for (version, operation, reason, stage), count in issues.items():
        if count >= policy['minimumCandidateOccurrences']:
            fixture, check = _REGRESSIONS[reason]
            candidates.append({
                'version': version, 'operation': operation, 'reason': reason, 'stage': stage,
                'count': count, 'fixture': fixture, 'check': check,
            })
    return _validate({
        'schema': SCHEMA, 'plugin_id': PLUGIN_ID, 'report_id': str(uuid.uuid4()), 'period': period,
        'checks': check_rows, 'candidates': candidates, 'versions': _version_rows(check_rows),
    }, policy)


def _bounded_rows(rows: object, where: str) -> list:
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError(f'{where} must be a list of at most {MAX_ROWS} rows')
    return rows


def _validate(payload: object, policy: dict) -> dict:
    report = _keys(payload, _REPORT_KEYS, set(), 'report')
    if report['schema'] != SCHEMA or report['plugin_id'] != PLUGIN_ID:
        raise ValueError('Unsupported diagnostics schema or plugin ID')
    report_id = report['report_id']
    try:
        parsed_id = uuid.UUID(report_id) if isinstance(report_id, str) and len(report_id) == 36 else None
    except ValueError:
        parsed_id = None
    if parsed_id is None or parsed_id.version != 4 or str(parsed_id) != report_id:
        raise ValueError('report_id must be a lowercase canonical UUIDv4')
    _period_bounds(report['period'])

    operations = frozenset(policy['operations'])
    checks = {}
    for row in _bounded_rows(report['checks'], 'checks'):
        _keys(row, {'version', 'operation', *_CHECK_FIELDS}, set(), 'checks row')
        version = row['version']
        operation = _choice(row['operation'], operations, 'checks.operation')
        if not _valid_version(version) or (version, operation) in checks:
            raise ValueError('checks must have unique MAJOR.MINOR.PATCH and operation pairs')
        counts = {field: _count(row[field], f'checks.{field}') for field in _CHECK_FIELDS}
        if not any(counts.values()):
            raise ValueError('checks row must include an observation')
        checks[version, operation] = {'version': version, 'operation': operation, **counts}

    candidates = {}
    issue_stages = policy['issueStages']
    for row in _bounded_rows(report['candidates'], 'candidates'):
        _keys(row, {'version', 'operation', 'reason', 'stage', 'count', 'fixture', 'check'}, set(), 'candidates row')
        reason = _choice(row['reason'], issue_stages.keys(), 'candidates.reason')
        stage = _choice(row['stage'], {issue_stages[reason]}, 'candidates.stage')
        operation = _choice(row['operation'], operations, 'candidates.operation')
        version = row['version']
        if not _valid_version(version) or (version, operation, reason, stage) in candidates:
            raise ValueError('candidates must have unique MAJOR.MINOR.PATCH, operation, reason and stage keys')
        count = _count(row['count'], 'candidates.count')
        if count < policy['minimumCandidateOccurrences']:
            raise ValueError('candidates must meet the minimum repeat count')
        fixture, check = _REGRESSIONS[reason]
        if row['fixture'] != fixture or row['check'] != check:
            raise ValueError('candidates must name the approved regression fixture and check')
        candidates[version, operation, reason, stage] = {
            'version': version, 'operation': operation, 'reason': reason, 'stage': stage,
            'count': count, 'fixture': fixture, 'check': check,
        }

    expected_versions = _version_rows(checks.values())
    versions = {}
    for row in _bounded_rows(report['versions'], 'versions'):
        _keys(row, {'version', *_CHECK_FIELDS, 'retouch_rate'}, set(), 'versions row')
        version, rate = row['version'], row['retouch_rate']
        if not _valid_version(version) or version in versions:
            raise ValueError('versions must have unique MAJOR.MINOR.PATCH values')
        if rate is not None and (type(rate) not in (int, float) or not 0 <= rate <= 1):
            raise ValueError('versions.retouch_rate must be null or between 0 and 1')
        counts = {field: _count(row[field], f'versions.{field}') for field in _CHECK_FIELDS}
        versions[version] = {'version': version, **counts, 'retouch_rate': rate}
    if [versions[key] for key in sorted(versions)] != expected_versions:
        raise ValueError('versions must equal the totals and rates derived from checks')

    return {
        'schema': SCHEMA, 'plugin_id': PLUGIN_ID, 'report_id': report_id, 'period': dict(report['period']),
        'checks': [checks[key] for key in sorted(checks)],
        'candidates': [candidates[key] for key in sorted(candidates, key=lambda key: (-candidates[key]['count'], key))],
        'versions': expected_versions,
    }


def validate_diagnostics(payload: object) -> dict:
    """Return normalized diagnostics or raise ValueError on unsupported report data."""
    return _validate(payload, _policy())
