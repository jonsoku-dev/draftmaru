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
_OP_ID_RE = local_endpoint.OP_ID_RE
_PAGE_ID_RE = local_endpoint.PAGE_ID_RE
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
        'command': 'python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key KEY --title TITLE --kind native-edit -- --plan PLAN_JSON',
        'expected': 'Operation reaches reconciled phase with SHA-256 matched discovery/verify readback on disk.',
    },
    {
        'id': 'multi-mode-and-styles',
        'title': 'Multi-mode Variables / Starter fallback + TextStyle & EffectStyle reuse',
        'command': 'python3 -B tools/figma_live_accept.py run --workspace WORKSPACE --scenario multi-mode-and-styles --with-fast-read --file-key FILE_KEY --page-id PAGE_ID',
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
    raw_ws = setup.get('workspace')
    ws_path = Path(raw_ws) if raw_ws else None
    live_sessions = []
    blockers = []
    if not setup.get('already_configured') or ws_path is None:
        blockers.append('workspace-not-configured')
    if not setup.get('server_running'):
        blockers.append('control-server-stopped')
    if ws_path is not None and setup.get('already_configured') and setup.get('server_running'):
        try:
            reply = figma_control.relay_request(ws_path, 'sessions')
            rows = reply.get('sessions', []) if isinstance(reply, dict) else []
            live_sessions = [row for row in rows if isinstance(row, dict) and row.get('native_status') == 'current-self-reported']
            if not live_sessions:
                blockers.append('no-live-figma-session')
        except (figma_control.ControlDiagnostic, figma_control.ReadinessError, OSError, ValueError) as exc:
            blockers.append(f'control-sessions-error: {exc}')
    ready = bool(ws_path is not None and setup.get('already_configured') and setup.get('server_running') and live_sessions and not blockers)
    return {
        'schema': REPORT_SCHEMA,
        'command': 'check-env',
        'checked_at': _utc_now(),
        'ready': ready,
        'workspace': str(ws_path) if ws_path is not None else None,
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


def _select_scenarios(scenario=None):
    selected = [row for row in SCENARIOS if scenario is None or row['id'] == scenario]
    if not selected:
        valid = ', '.join(row['id'] for row in SCENARIOS)
        raise ValueError(f'Unknown scenario {scenario!r}; expected one of: {valid}')
    return selected


def template(out=None, *, scenario=None, workspace_path=None, file_key=None, page_id=None):
    """Build an honest pending acceptance report template with zero forged observed states."""
    _validate_scope(file_key, page_id)
    selected = _select_scenarios(scenario)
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


def _evaluate_operation_row(ws, scenario_item, *, session_id, operation_id, file_key, page_id, readback_raw, note_on_ok, missing_rb_note):
    rb_path = Path(readback_raw).resolve() if isinstance(readback_raw, str) and readback_raw.strip() else None
    rb_bytes = rb_path.read_bytes() if rb_path is not None and rb_path.is_file() else None
    if rb_bytes is None:
        row = _empty_evidence_row(
            scenario_item,
            status='failed',
            file_key=file_key,
            page_id=page_id,
            notes=missing_rb_note,
        )
        row['session_id'] = session_id
        row['operation_id'] = operation_id
        return row, False, False
    rb_sha = hashlib.sha256(rb_bytes).hexdigest()
    op_detail = figma_control.status(Path(ws), operation_id=operation_id)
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
    row = {
        'id': scenario_item['id'],
        'title': scenario_item['title'],
        'status': 'observed' if journal_valid else 'failed',
        'session_id': session_id,
        'operation_id': operation_id,
        'file_key': file_key,
        'page_id': page_id,
        'journal_phases': phases,
        'readback_path': str(rb_path),
        'readback_sha256': rb_sha,
        'notes': note_on_ok if journal_valid else 'Operation journal missing native-started or completion phase.',
    }
    return row, True, journal_valid


def run(root=None, *, file_key=None, page_id=None, timeout=30, out=None, with_fast_read=False, scenario=None, plan=None):
    """Attempt live Figma Design verification cleanly; never forge results when blocked."""
    _validate_scope(file_key, page_id)
    selected_scenarios = _select_scenarios(scenario)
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
                for idx, row in enumerate(selected_scenarios)
            ],
        }
        if scenario is not None:
            doc['scenario'] = scenario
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
                for idx, row in enumerate(selected_scenarios)
            ],
        }
        if scenario is not None:
            doc['scenario'] = scenario
        if out is not None:
            private_io.atomic_write_json(Path(out), doc)
        return doc

    live_file_key = first['file_key']
    live_page_id = first['page_id']
    first_row, has_rb, journal_valid = _evaluate_operation_row(
        ws,
        SCENARIOS[0],
        session_id=first.get('session_id'),
        operation_id=first['operation_id'],
        file_key=live_file_key,
        page_id=live_page_id,
        readback_raw=first.get('readback'),
        note_on_ok=f"Observed node {first.get('node_id')} via control server.",
        missing_rb_note='First-read succeeded without a readable readback file on disk.',
    )
    if has_rb:
        first_row['absolute_bounding_box'] = first.get('absolute_bounding_box')
    else:
        rows_by_id = {SCENARIOS[0]['id']: first_row}
        for row in SCENARIOS[1:]:
            rows_by_id[row['id']] = _empty_evidence_row(
                row,
                status='not-run',
                file_key=live_file_key,
                page_id=live_page_id,
                notes='Skipped because first-read readback artifact was missing on disk.',
            )
        doc = {
            'schema': REPORT_SCHEMA,
            'command': 'run',
            'generated_at': _utc_now(),
            'overall_status': 'unverified',
            'workspace': ws,
            'env': env,
            'first_read': first,
            'evidence': [rows_by_id[item['id']] for item in selected_scenarios],
        }
        if scenario is not None:
            doc['scenario'] = scenario
        if out is not None:
            private_io.atomic_write_json(Path(out), doc)
        return doc

    rows_by_id = {SCENARIOS[0]['id']: first_row}
    for row in SCENARIOS[1:]:
        rows_by_id[row['id']] = _empty_evidence_row(
            row,
            status='pending' if journal_valid else 'not-run',
            file_key=live_file_key,
            page_id=live_page_id,
            notes=(
                'Manual or task-specific live run required.'
                if journal_valid
                else 'Skipped because first-read operation journal was incomplete.'
            ),
        )

    want_edit = plan is not None and (scenario is None or scenario == SCENARIOS[1]['id'])
    if journal_valid and want_edit:
        try:
            plan_path = Path(plan).resolve(strict=True)
            plan_key = 'live-accept-edit-' + hashlib.sha256(plan_path.read_bytes()).hexdigest()[:12]
            prep = figma_control.workspace.prepare(
                Path(ws),
                key=plan_key,
                title='Live Accept Native Edit',
                kind='native-edit',
                generator_args=['--plan', str(plan_path)],
            )
            edit_op = figma_control.run_control_operation(
                Path(ws),
                plan_key,
                'apply',
                live_file_key,
                live_page_id,
                prep['revision'],
                timeout,
            )
            edit_row, edit_has_rb, _ = _evaluate_operation_row(
                ws,
                SCENARIOS[1],
                session_id=edit_op.get('session_id') or first.get('session_id'),
                operation_id=edit_op['id'],
                file_key=live_file_key,
                page_id=live_page_id,
                readback_raw=edit_op.get('readback'),
                note_on_ok=f"Observed native-edit apply operation {edit_op['id']}.",
                missing_rb_note='Native edit operation completed without a readable readback file on disk.',
            )
            if edit_has_rb and edit_row.get('readback_path'):
                plan_doc = graph_document.read_json(plan_path)
                if isinstance(plan_doc, dict) and 'refactor' in plan_doc:
                    import figma_refactor
                    rb_doc = graph_document.read_json(Path(edit_row['readback_path']))
                    ref_ver = figma_refactor.verify(plan_doc, rb_doc, apply_result=edit_op)
                    edit_row['refactor_verification'] = ref_ver
                    if not ref_ver.get('passed'):
                        edit_row['status'] = 'failed'
                        edit_row['notes'] = f"{edit_row.get('notes', '')} Refactor verify failed: {'; '.join(ref_ver.get('errors', []))}".strip()
            rows_by_id[SCENARIOS[1]['id']] = edit_row
        except (OSError, ValueError, TypeError, KeyError, figma_control.ControlDiagnostic, figma_control.ReadinessError) as exc:
            rows_by_id[SCENARIOS[1]['id']] = _empty_evidence_row(
                SCENARIOS[1],
                status='failed',
                file_key=live_file_key,
                page_id=live_page_id,
                notes=f'Native edit execution failed: {exc}',
            )

    fast_read_doc = None
    want_fast_read = with_fast_read or scenario == SCENARIOS[2]['id']
    if want_fast_read and journal_valid:
        try:
            dp_res = figma_control.run_dynamic_plan(
                Path(ws),
                kind='fast-read',
                file_key=live_file_key,
                page_id=live_page_id,
                timeout=timeout,
            )
            rb_payload = dp_res.get('result') if isinstance(dp_res, dict) and isinstance(dp_res.get('result'), dict) else (dp_res if isinstance(dp_res, dict) else None)
            senior_readback = None
            if isinstance(rb_payload, dict) and isinstance(rb_payload.get('nodes'), list):
                import figma_refactor
                diag = figma_refactor.diagnose(rb_payload)
                vars_list = rb_payload.get('variables') if isinstance(rb_payload.get('variables'), list) else None
                styles_list = rb_payload.get('styles') if isinstance(rb_payload.get('styles'), list) else None
                cols_list = rb_payload.get('collections') if isinstance(rb_payload.get('collections'), list) else []
                senior_readback = {
                    'node_count': len(rb_payload['nodes']),
                    'variable_count': len(vars_list) if vars_list is not None else 0,
                    'style_count': len(styles_list) if styles_list is not None else 0,
                    'multi_mode_collections': sum(1 for c in cols_list if isinstance(c, dict) and isinstance(c.get('modes'), list) and len(c['modes']) > 1),
                    'exposed_instance_count': sum(1 for n in rb_payload['nodes'] if isinstance(n, dict) and n.get('isExposedInstance') is True),
                    'has_variables_list': vars_list is not None,
                    'has_styles_list': styles_list is not None,
                }
                fast_read_doc = {
                    'status': 'ok',
                    'node_count': len(rb_payload['nodes']),
                    'refactor_summary': diag.get('summary'),
                    'senior_readback': senior_readback,
                }
            else:
                fast_read_doc = {
                    'status': str(dp_res.get('state') if isinstance(dp_res, dict) else 'unavailable'),
                    'error': dp_res.get('error') if isinstance(dp_res, dict) else 'Missing nodes in fast-read result',
                }
            if isinstance(dp_res, dict) and dp_res.get('state') == 'ok' and isinstance(dp_res.get('operation_id'), str) and isinstance(dp_res.get('readback'), str):
                sc2_row, sc2_has_rb, _ = _evaluate_operation_row(
                    ws,
                    SCENARIOS[2],
                    session_id=dp_res.get('session_id') or first.get('session_id'),
                    operation_id=dp_res['operation_id'],
                    file_key=live_file_key,
                    page_id=live_page_id,
                    readback_raw=dp_res.get('readback'),
                    note_on_ok=f"Observed fast-read operation {dp_res['operation_id']}.",
                    missing_rb_note='Fast-read succeeded without a readable readback file on disk.',
                )
                if senior_readback is not None:
                    sc2_row['senior_readback'] = senior_readback
                if sc2_has_rb and sc2_row['status'] == 'observed' and sc2_row.get('readback_path'):
                    try:
                        sc2_rb_doc = graph_document.read_json(Path(sc2_row['readback_path']))
                    except (OSError, ValueError):
                        sc2_rb_doc = None
                    rb_vars = sc2_rb_doc.get('variables') if isinstance(sc2_rb_doc, dict) and isinstance(sc2_rb_doc.get('variables'), list) else None
                    rb_styles = sc2_rb_doc.get('styles') if isinstance(sc2_rb_doc, dict) and isinstance(sc2_rb_doc.get('styles'), list) else None
                    rb_nodes = sc2_rb_doc.get('nodes') if isinstance(sc2_rb_doc, dict) and isinstance(sc2_rb_doc.get('nodes'), list) else None
                    if not rb_nodes or rb_vars is None or rb_styles is None or (len(rb_vars) == 0 and len(rb_styles) == 0):
                        sc2_row['status'] = 'failed'
                        sc2_row['notes'] = 'Fast-read readback missing observed Variables or Styles on disk for multi-mode-and-styles scenario.'
                rows_by_id[SCENARIOS[2]['id']] = sc2_row
            elif scenario == SCENARIOS[2]['id'] and fast_read_doc.get('status') != 'ok':
                rows_by_id[SCENARIOS[2]['id']] = _empty_evidence_row(
                    SCENARIOS[2],
                    status='failed',
                    file_key=live_file_key,
                    page_id=live_page_id,
                    notes=f"Fast-read did not succeed: {fast_read_doc.get('error') or fast_read_doc.get('status')}",
                )
        except (OSError, ValueError, TypeError, KeyError, figma_control.ControlDiagnostic, figma_control.ReadinessError) as exc:
            fast_read_doc = {'status': 'error', 'error': str(exc)}
            if scenario == SCENARIOS[2]['id']:
                rows_by_id[SCENARIOS[2]['id']] = _empty_evidence_row(
                    SCENARIOS[2],
                    status='failed',
                    file_key=live_file_key,
                    page_id=live_page_id,
                    notes=f'Fast-read execution failed: {exc}',
                )

    evidence = [rows_by_id[item['id']] for item in selected_scenarios]
    has_failed = any(r['status'] == 'failed' for r in evidence)
    if all(r['status'] == 'observed' for r in evidence):
        overall_status = 'observed'
    elif any(r['status'] == 'observed' for r in evidence) and not has_failed:
        overall_status = 'partial-observed'
    else:
        overall_status = 'unverified'

    doc = {
        'schema': REPORT_SCHEMA,
        'command': 'run',
        'generated_at': _utc_now(),
        'overall_status': overall_status,
        'workspace': ws,
        'env': env,
        'first_read': first,
        'evidence': evidence,
    }
    if fast_read_doc is not None:
        doc['fast_read'] = fast_read_doc
    if scenario is not None:
        doc['scenario'] = scenario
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
    if not isinstance(rb_raw_path, str) or not rb_raw_path.strip() or not isinstance(rb_sha, str) or not local_endpoint.SHA256_RE.fullmatch(rb_sha):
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
    if not isinstance(rb_file, str) or not rb_file.strip():
        errors.append(f'{row_id}: readback missing fileKey')
    elif isinstance(file_key, str) and rb_file != file_key:
        errors.append(f'{row_id}: readback fileKey mismatch ({rb_file} != {file_key})')
    if not isinstance(rb_page, str) or not rb_page.strip():
        errors.append(f'{row_id}: readback missing pageId')
    elif isinstance(page_id, str) and rb_page != page_id:
        errors.append(f'{row_id}: readback pageId mismatch ({rb_page} != {page_id})')
    ref_ver = item.get('refactor_verification')
    if isinstance(ref_ver, dict) and ref_ver.get('passed') is False:
        errors.append(f'{row_id}: refactor_verification failed')
    if item.get('id') == SCENARIOS[2]['id']:
        rb_nodes = rb_doc.get('nodes')
        rb_vars = rb_doc.get('variables')
        rb_styles = rb_doc.get('styles')
        if not isinstance(rb_nodes, list) or not rb_nodes or not isinstance(rb_vars, list) or not isinstance(rb_styles, list) or (not rb_vars and not rb_styles):
            errors.append(f'{row_id}: multi-mode-and-styles readback requires non-empty nodes with observed variables or styles')


def verify_evidence(report, *, require_all=False):
    """Strictly verify live Figma Desktop acceptance evidence against anti-mock cryptographic checks."""
    errors = []
    if not isinstance(report, dict) or report.get('schema') != REPORT_SCHEMA:
        return {'passed': False, 'ok': False, 'summary': {}, 'errors': ['invalid-report-schema']}
    evidence = report.get('evidence')
    if not isinstance(evidence, list) or not evidence:
        return {'passed': False, 'ok': False, 'summary': {}, 'errors': ['missing-evidence-rows']}

    counts = {name: 0 for name in _VALID_STATUSES}
    scenario_ids = {row['id'] for row in SCENARIOS}
    seen_ids = []
    for idx, item in enumerate(evidence):
        if not isinstance(item, dict):
            errors.append(f'row-{idx}: invalid evidence item')
            continue
        row_id = item.get('id')
        if isinstance(row_id, str):
            seen_ids.append(row_id)
        status = item.get('status')
        if status not in _VALID_STATUSES:
            errors.append(f"{item.get('id', f'row-{idx}')}: unsupported status {status!r}")
            continue
        counts[status] += 1
        if status == 'observed':
            _verify_observed_row(idx, item, errors)
        elif item.get('mock') is True or item.get('synthetic') is True:
            errors.append(f"{item.get('id', f'row-{idx}')}: mock/synthetic flag forbidden")

    if len(seen_ids) != len(set(seen_ids)) or any(sid not in scenario_ids for sid in seen_ids):
        errors.append('invalid-or-duplicate-scenario-ids')
    if counts['observed'] == 0:
        errors.append('no-observed-live-evidence')
    if require_all:
        if counts['observed'] != len(evidence):
            errors.append('incomplete-live-acceptance')
        elif not report.get('scenario') and not scenario_ids <= set(seen_ids):
            errors.append('missing-required-live-scenarios')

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
    p_run.add_argument('--with-fast-read', action='store_true')
    p_run.add_argument('--scenario')
    p_run.add_argument('--plan', type=Path)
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
            res = run(
                args.workspace,
                file_key=args.file_key,
                page_id=args.page_id,
                timeout=args.timeout,
                out=args.out,
                with_fast_read=args.with_fast_read,
                scenario=args.scenario,
                plan=args.plan,
            )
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
