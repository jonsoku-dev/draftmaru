#!/usr/bin/env python3
"""Live Figma Design desktop acceptance environment check, runner, and evidence verifier."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import figma_control
import graph_document
import local_endpoint
import private_io
import schema_ids

REPORT_SCHEMA = schema_ids.ID['liveAcceptanceReport']
_OP_ID_RE = re.compile(r'^[a-f0-9]{32}$')
_PAGE_ID_RE = re.compile(r'^[0-9]+:[0-9]+$')
_VALID_STATUSES = frozenset({'pending', 'blocked', 'failed', 'not-run', 'observed'})
_COMPLETION_PHASES = frozenset({'result-received', 'reconciled'})
_PLACEHOLDER_MARKERS = (
    'placeholder', 'mock', 'dummy', 'fake', 'todo', 'tbd', 'file_key_here', 'example_key', 'your_file_key',
)

SCENARIOS = (
    {
        'id': 'first-read-bounds',
        'title': 'Live Figma Design session & selected-node first-read bounds',
        'command': 'python3 -B tools/figma_control.py first-read --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID',
        'expected': 'Current session emits native-started + result-received journal phases and page-absolute observed bounds.',
    },
    {
        'id': 'native-edit-roundtrip',
        'title': 'Rollback-safe native edit / auto-refactor apply + post-apply readback',
        'command': 'python3 -B tools/native_edit.py prepare --plan PLAN_JSON --workspace WORKSPACE --page-id PAGE_ID',
        'expected': 'Operation reaches reconciled phase with SHA-256 matched discovery/verify readback on disk.',
    },
    {
        'id': 'multi-mode-and-styles',
        'title': 'Multi-mode Variables / Starter fallback + TextStyle & EffectStyle reuse',
        'command': 'python3 -B tools/figma_follow.py inspect --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID',
        'expected': 'Observed page readback confirms Variables, Styles, and exposed nested instances without mock substitutes.',
    },
)


def _utc_now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _contains_placeholder(text):
    if not isinstance(text, str):
        return False
    low = text.strip().lower()
    if low in {'0:0', 'example', 'sample', 'none'}:
        return True
    return any(re.search(r'(?:^|[^a-z0-9])' + re.escape(tok) + r'(?:$|[^a-z0-9])', low) for tok in _PLACEHOLDER_MARKERS)


def _validate_scope(file_key, page_id):
    if file_key is not None and (not isinstance(file_key, str) or not local_endpoint.FILE_KEY.fullmatch(file_key) or _contains_placeholder(file_key)):
        raise ValueError(f'Invalid non-placeholder Figma file_key: {file_key!r}')
    if page_id is not None and (not isinstance(page_id, str) or not _PAGE_ID_RE.fullmatch(page_id) or page_id == '0:0'):
        raise ValueError(f'Invalid non-placeholder Figma page_id: {page_id!r}')


def check_env(root=None):
    """Inspect real workspace registration, control server state, and live Figma Design sessions."""
    setup = figma_control.setup_status(root)
    ws_path = Path(setup['workspace'])
    live_sessions = []
    blockers = []
    if not setup.get('already_configured'):
        blockers.append('workspace-not-configured')
    if not setup.get('server_running'):
        blockers.append('control-server-stopped')
    if setup.get('already_configured') and setup.get('server_running'):
        try:
            reply = figma_control.relay_request(ws_path, 'sessions')
            rows = reply.get('sessions', []) if isinstance(reply, dict) else []
            live_sessions = [row for row in rows if isinstance(row, dict) and row.get('native_status') == 'current-self-reported']
            if not live_sessions:
                blockers.append('no-live-figma-session')
        except (figma_control.ControlDiagnostic, figma_control.ReadinessError, OSError, ValueError) as exc:
            blockers.append(f'control-sessions-error: {exc}')
    ready = bool(setup.get('already_configured') and setup.get('server_running') and live_sessions and not blockers)
    return {
        'schema': REPORT_SCHEMA,
        'command': 'check-env',
        'checked_at': _utc_now(),
        'ready': ready,
        'workspace': str(ws_path),
        'setup': setup,
        'sessions': live_sessions,
        'blockers': blockers,
    }


def _empty_evidence_row(item, *, status='pending', file_key=None, page_id=None, notes=''):
    return {
        'id': item['id'],
        'title': item['title'],
        'status': status,
        'session_id': None,
        'operation_id': None,
        'file_key': file_key,
        'page_id': page_id,
        'journal_phases': [],
        'readback_path': None,
        'readback_sha256': None,
        'notes': notes,
    }


def template(out=None, *, scenario=None, workspace_path=None, file_key=None, page_id=None):
    """Build an honest pending acceptance report template with zero forged observed states."""
    _validate_scope(file_key, page_id)
    selected = [row for row in SCENARIOS if scenario is None or row['id'] == scenario]
    if not selected:
        valid = ', '.join(row['id'] for row in SCENARIOS)
        raise ValueError(f'Unknown scenario {scenario!r}; expected one of: {valid}')
    doc = {
        'schema': REPORT_SCHEMA,
        'command': 'template',
        'generated_at': _utc_now(),
        'overall_status': 'pending',
        'workspace': str(workspace_path) if workspace_path is not None else None,
        'evidence': [_empty_evidence_row(row, status='pending', file_key=file_key, page_id=page_id) for row in selected],
    }
    if out is not None:
        private_io.atomic_write_json(Path(out), doc)
    return doc


def run(root=None, *, file_key=None, page_id=None, timeout=30, out=None):
    """Attempt live Figma Design first-read verification cleanly; never forge results when blocked."""
    _validate_scope(file_key, page_id)
    env = check_env(root)
    ws = env['workspace']
    if not env['ready']:
        doc = {
            'schema': REPORT_SCHEMA,
            'command': 'run',
            'generated_at': _utc_now(),
            'overall_status': 'blocked',
            'workspace': ws,
            'env': env,
            'blockers': env['blockers'],
            'guidance': env['setup'].get('guidance'),
            'next_command': env['setup'].get('next_command'),
            'evidence': [
                _empty_evidence_row(
                    row,
                    status='blocked' if idx == 0 else 'not-run',
                    file_key=file_key,
                    page_id=page_id,
                    notes='Blocked: live Figma Design desktop session is not ready.',
                )
                for idx, row in enumerate(SCENARIOS)
            ],
        }
        if out is not None:
            private_io.atomic_write_json(Path(out), doc)
        return doc

    first = figma_control.first_read(ws, file_key=file_key, page_id=page_id, timeout=timeout)
    if first.get('state') != 'ok':
        status_label = 'failed' if first.get('state') == 'unverified' else 'blocked'
        doc = {
            'schema': REPORT_SCHEMA,
            'command': 'run',
            'generated_at': _utc_now(),
            'overall_status': status_label,
            'workspace': ws,
            'env': env,
            'blockers': [first.get('next_action') or first.get('state') or 'first-read-incomplete'],
            'first_read': first,
            'guidance': first.get('guidance'),
            'next_command': first.get('next_command'),
            'evidence': [
                _empty_evidence_row(
                    row,
                    status=status_label if idx == 0 else 'not-run',
                    file_key=first.get('file_key', file_key),
                    page_id=first.get('page_id', page_id),
                    notes=first.get('guidance') or '',
                )
                for idx, row in enumerate(SCENARIOS)
            ],
        }
        if out is not None:
            private_io.atomic_write_json(Path(out), doc)
        return doc

    rb_path = Path(first['readback']).resolve()
    rb_sha = hashlib.sha256(rb_path.read_bytes()).hexdigest()
    op_detail = figma_control.status(Path(ws), operation_id=first['operation_id'])
    phases = [
        ev['phase']
        for ev in (op_detail.get('journal') or {}).get('phases', [])
        if isinstance(ev, dict) and isinstance(ev.get('phase'), str)
    ]
    journal_valid = (
        'native-started' in phases
        and any(p in _COMPLETION_PHASES for p in phases)
        and 'uncertain' not in phases
    )
    first_row = {
        'id': SCENARIOS[0]['id'],
        'title': SCENARIOS[0]['title'],
        'status': 'observed' if journal_valid else 'failed',
        'session_id': first['session_id'],
        'operation_id': first['operation_id'],
        'file_key': first['file_key'],
        'page_id': first['page_id'],
        'journal_phases': phases,
        'readback_path': str(rb_path),
        'readback_sha256': rb_sha,
        'absolute_bounding_box': first.get('absolute_bounding_box'),
        'notes': (
            f"Observed node {first.get('node_id')} via control server."
            if journal_valid
            else 'Operation journal missing native-started or completion phase.'
        ),
    }
    rest_rows = [
        _empty_evidence_row(
            row,
            status='pending' if journal_valid else 'not-run',
            file_key=first['file_key'],
            page_id=first['page_id'],
            notes=(
                'Manual or task-specific live run required.'
                if journal_valid
                else 'Skipped because first-read operation journal was incomplete.'
            ),
        )
        for row in SCENARIOS[1:]
    ]
    doc = {
        'schema': REPORT_SCHEMA,
        'command': 'run',
        'generated_at': _utc_now(),
        'overall_status': 'partial-observed' if journal_valid else 'unverified',
        'workspace': ws,
        'env': env,
        'first_read': first,
        'evidence': [first_row, *rest_rows],
    }
    if out is not None:
        private_io.atomic_write_json(Path(out), doc)
    return doc


def _verify_observed_row(idx, item, errors):
    row_id = item.get('id') or f'row-{idx}'
    if item.get('mock') is True or item.get('synthetic') is True:
        errors.append(f'{row_id}: mock/synthetic flag forbidden on observed evidence')
        return
    for field in ('session_id', 'operation_id', 'file_key', 'page_id', 'readback_path', 'readback_sha256', 'notes'):
        val = item.get(field)
        if isinstance(val, str) and _contains_placeholder(val):
            errors.append(f'{row_id}: placeholder token forbidden in {field}')
    session_id = item.get('session_id')
    if not isinstance(session_id, str) or not session_id.strip():
        errors.append(f'{row_id}: missing session_id')
    op_id = item.get('operation_id')
    if not isinstance(op_id, str) or not _OP_ID_RE.fullmatch(op_id):
        errors.append(f'{row_id}: invalid 32-hex operation_id')
    file_key = item.get('file_key')
    page_id = item.get('page_id')
    if not isinstance(file_key, str) or not local_endpoint.FILE_KEY.fullmatch(file_key) or _contains_placeholder(file_key):
        errors.append(f'{row_id}: invalid or placeholder file_key')
    if not isinstance(page_id, str) or not _PAGE_ID_RE.fullmatch(page_id) or page_id == '0:0':
        errors.append(f'{row_id}: invalid or placeholder page_id')

    phases = item.get('journal_phases')
    if not isinstance(phases, list) or not phases or any(p not in local_endpoint.PHASES for p in phases):
        errors.append(f'{row_id}: invalid journal_phases')
    else:
        if 'native-started' not in phases:
            errors.append(f'{row_id}: missing native-started journal phase')
        if not any(p in _COMPLETION_PHASES for p in phases):
            errors.append(f'{row_id}: missing completion journal phase (result-received/reconciled)')
        if 'uncertain' in phases:
            errors.append(f'{row_id}: uncertain journal phase requires live recovery')

    rb_raw_path = item.get('readback_path')
    rb_sha = item.get('readback_sha256')
    if not isinstance(rb_raw_path, str) or not rb_raw_path.strip() or not isinstance(rb_sha, str) or not re.fullmatch(r'[a-f0-9]{64}', rb_sha):
        errors.append(f'{row_id}: readback_path and 64-hex readback_sha256 required')
        return
    rb_path = Path(rb_raw_path)
    if not rb_path.is_file():
        errors.append(f'{row_id}: readback file does not exist on disk: {rb_raw_path}')
        return
    actual_sha = hashlib.sha256(rb_path.read_bytes()).hexdigest()
    if actual_sha != rb_sha:
        errors.append(f'{row_id}: readback_sha256 mismatch')
        return
    try:
        rb_doc = graph_document.read_json(rb_path)
    except (OSError, ValueError) as exc:
        errors.append(f'{row_id}: unreadable readback JSON ({exc})')
        return
    if not isinstance(rb_doc, dict) or rb_doc.get('mock') is True or rb_doc.get('synthetic') is True:
        errors.append(f'{row_id}: synthetic/mock readback artifact forbidden')
        return
    rb_file = rb_doc.get('fileKey') or rb_doc.get('file_key')
    rb_page = rb_doc.get('pageId') or rb_doc.get('page_id')
    if isinstance(rb_file, str) and isinstance(file_key, str) and rb_file != file_key:
        errors.append(f'{row_id}: readback fileKey mismatch ({rb_file} != {file_key})')
    if isinstance(rb_page, str) and isinstance(page_id, str) and rb_page != page_id:
        errors.append(f'{row_id}: readback pageId mismatch ({rb_page} != {page_id})')


def verify_evidence(report, *, require_all=False):
    """Strictly verify live Figma Desktop acceptance evidence against anti-mock cryptographic checks."""
    errors = []
    if not isinstance(report, dict) or report.get('schema') != REPORT_SCHEMA:
        return {'passed': False, 'ok': False, 'summary': {}, 'errors': ['invalid-report-schema']}
    evidence = report.get('evidence')
    if not isinstance(evidence, list) or not evidence:
        return {'passed': False, 'ok': False, 'summary': {}, 'errors': ['missing-evidence-rows']}

    counts = {name: 0 for name in _VALID_STATUSES}
    for idx, item in enumerate(evidence):
        if not isinstance(item, dict):
            errors.append(f'row-{idx}: invalid evidence item')
            continue
        status = item.get('status')
        if status not in _VALID_STATUSES:
            errors.append(f"{item.get('id', f'row-{idx}')}: unsupported status {status!r}")
            continue
        counts[status] += 1
        if status == 'observed':
            _verify_observed_row(idx, item, errors)
        elif item.get('mock') is True or item.get('synthetic') is True:
            errors.append(f"{item.get('id', f'row-{idx}')}: mock/synthetic flag forbidden")

    if counts['observed'] == 0:
        errors.append('no-observed-live-evidence')
    if require_all and counts['observed'] != len(evidence):
        errors.append('incomplete-live-acceptance')

    passed = not errors
    return {
        'passed': passed,
        'ok': passed,
        'summary': {'total': len(evidence), **counts},
        'errors': errors,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_env = sub.add_parser('check-env')
    p_env.add_argument('--workspace')

    p_tpl = sub.add_parser('template')
    p_tpl.add_argument('--out', type=Path, required=True)
    p_tpl.add_argument('--scenario')
    p_tpl.add_argument('--workspace')
    p_tpl.add_argument('--file-key')
    p_tpl.add_argument('--page-id')

    p_run = sub.add_parser('run')
    p_run.add_argument('--workspace')
    p_run.add_argument('--file-key')
    p_run.add_argument('--page-id')
    p_run.add_argument('--timeout', type=int, default=30)
    p_run.add_argument('--out', type=Path)

    p_ver = sub.add_parser('verify-evidence')
    p_ver.add_argument('--report', type=Path, required=True)
    p_ver.add_argument('--require-all', action='store_true')

    args = parser.parse_args(argv)
    try:
        if args.command == 'check-env':
            res = check_env(args.workspace)
            code = 0
        elif args.command == 'template':
            res = template(
                args.out,
                scenario=args.scenario,
                workspace_path=args.workspace,
                file_key=args.file_key,
                page_id=args.page_id,
            )
            code = 0
        elif args.command == 'run':
            res = run(args.workspace, file_key=args.file_key, page_id=args.page_id, timeout=args.timeout, out=args.out)
            code = 0 if res.get('overall_status') in ('observed', 'partial-observed') else 1
        else:
            report = graph_document.read_json(args.report)
            res = verify_evidence(report, require_all=args.require_all)
            code = 0 if res['passed'] else 1
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return code
    except (OSError, ValueError, TypeError, KeyError, figma_control.ControlDiagnostic, figma_control.ReadinessError) as exc:
        print(json.dumps({'passed': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
