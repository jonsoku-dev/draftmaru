"""Dynamic plans, poll-hold delivery, result recording, history, and native-started tracking."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
import math
import change_journal
import graph_document
import local_endpoint
import operation_detail as detail_projection
import runtime_limits
import schema_ids
import figma_workspace as workspace

def _fc():
    mod = sys.modules.get('figma_control')
    if mod is not None:
        return mod
    main = sys.modules.get('__main__')
    if main is not None and getattr(main, '__file__', None):
        if Path(main.__file__).resolve().name == 'figma_control.py':
            return main
    import figma_control as mod
    return mod


def _dynamic_plan_seq(root):
    root_key = str(Path(root).resolve())
    with _fc().DYNAMIC_PLANS_LOCK:
        return _fc().DYNAMIC_PLAN_SEQ.get(root_key, 0)


def _is_mutating_dynamic_plan(envelope):
    return isinstance(envelope, dict) and _fc()._lazy_module('dynamic_plan').is_mutating(
        envelope.get('kind'), envelope.get('payload'))


def _dynamic_plan_phases(record):
    phases = []
    if record.get('created_at') is not None:
        phases.append('queued')
    if record.get('claimed_at') is not None:
        phases.append('claimed')
    if record.get('state') == 'ok' and record.get('completed_at') is not None:
        phases.append('result-received')
    elif record.get('state') == 'uncertain':
        phases.append('uncertain')
    return phases


def _dynamic_plan_summary(record):
    return {
        'plan_id': record['plan_id'],
        'claim_id': record.get('claim_id'),
        'result_fingerprint': record.get('result_fingerprint'),
        'file_key': record['file_key'],
        'page_id': record['page_id'],
        'state': record['state'],
        'session_id': record.get('session_id'),
        'execution_mode': 'v2-dynamic-plan',
        'reopen_required': False,
        'phases': _fc()._dynamic_plan_phases(record),
        'readback': record.get('readback'),
        'result': record.get('result'),
        'error': record.get('error'),
        **{key: record[key] for key in ('reconciled', 'page_deleted') if record.get(key)},
    }


def _without_heavy_payload(envelope):
    """A finished plan no longer needs its ops and assets, which can be megabytes."""
    payload = envelope.get('payload')
    if not isinstance(payload, dict):
        return envelope
    return {**envelope, 'payload': {key: value for key, value in payload.items() if key not in {'ops', 'assets'}}}


def _expire_dynamic_plan_unlocked(rec, now, expired_mutating=None):
    is_uncertain = rec['state'] == 'claimed' and _fc()._is_mutating_dynamic_plan(rec['envelope'])
    rec.update(
        state='uncertain' if is_uncertain else 'expired',
        completed_at=now,
        error=rec.get('error') or ('Dynamic plan timed out after claim' if is_uncertain else 'Dynamic plan expired'),
    )
    rec['envelope'] = _without_heavy_payload(rec['envelope'])
    if is_uncertain and expired_mutating is not None:
        expired_mutating.append(dict(rec))


def _prune_dynamic_plans_unlocked(plans, now, expired_mutating=None):
    for pid, rec in list(plans.items()):
        if rec['state'] not in _fc().TERMINAL and now >= rec['deadline']:
            _fc()._expire_dynamic_plan_unlocked(rec, now, expired_mutating)
    terminal = sorted((r for r in plans.values() if r['state'] in _fc().TERMINAL), key=lambda r: r['created_at'])
    for rec in terminal[:-_fc()._MAX_DYNAMIC_PLAN_RESULTS]:
        rec['result'] = None
    while len(plans) >= _fc()._MAX_DYNAMIC_PLANS:
        if not terminal:
            raise _fc().ControlDiagnostic('Dynamic plan queue full; retry after active plans finish')
        plans.pop(terminal.pop(0)['plan_id'], None)


def _claim_dynamic_plan_unlocked(root, *, session_id, file_key, page_id, runtime, legacy, file_uncertainties):
    root_key = str(Path(root).resolve())
    impl = runtime.get('implementation') if isinstance(runtime, dict) else None
    now = time.time()
    expired_mutating = []
    claimed_payload = claimed = None
    with _fc().DYNAMIC_PLANS_LOCK:
        plans = _fc().DYNAMIC_PLANS.get(root_key)
        if not plans:
            return None
        for rec in plans.values():
            envelope = rec['envelope']
            if rec['state'] == 'claimed' and now >= rec['deadline']:
                _fc()._expire_dynamic_plan_unlocked(rec, now, expired_mutating)
                continue
            if rec['state'] != 'pending':
                continue
            if now >= rec['deadline'] or now >= float(envelope['expires_at']):
                _fc()._expire_dynamic_plan_unlocked(rec, now, expired_mutating)
                continue
            if envelope['file_key'] != file_key or envelope['page_id'] != page_id:
                continue
            if impl != envelope['target_kernel_sha256']:
                continue
            newly_uncertain = any(item['file_key'] == file_key for item in expired_mutating)
            if _fc()._is_mutating_dynamic_plan(envelope) and (legacy in ('unchecked', 'held') or file_uncertainties or newly_uncertain
                    or _fc()._running_write(_fc().state_dir(root), file_key, session_id=session_id)):
                continue
            claim_id = secrets.token_hex(16)
            rec.update(state='claimed', claim_id=claim_id, session_id=session_id, claimed_at=now)
            claimed_payload = {**envelope, 'claim_id': claim_id, 'session_id': session_id}
            claimed = rec
            break
    try:
        _fc()._record_dynamic_plan_uncertainties(root, expired_mutating, lock_held=True)
        if claimed is not None and _fc()._is_mutating_dynamic_plan(claimed_payload):
            # Written before the plugin sees the plan, so a server that dies now still knows about the write.
            directory = _fc().state_dir(root)
            _fc()._save_plan_entries(directory, 'dynamic-claims.json', {
                **_fc()._plan_claims(directory), claimed['plan_id']: _fc()._plan_entry(claimed, 'claimed')})
    except (OSError, ValueError):
        with _fc().DYNAMIC_PLANS_LOCK:
            if claimed is not None and claimed['state'] == 'claimed':
                claimed.update(state='pending', claim_id=None, session_id=None, claimed_at=None)
        raise
    return claimed_payload


def submit_dynamic_plan(root, payload, *, caller_alive=lambda: True):
    """Queue and optionally await a signed v2 dynamic plan via HTTP control polling."""
    if not isinstance(payload, dict) or payload.get('action') not in {'submit', 'status'}:
        raise ValueError('Dynamic plan action submit or status required')
    action = payload['action']
    if action == 'status':
        if set(payload) != {'action', 'plan_id'} or not isinstance(payload['plan_id'], str) or not re.fullmatch(r'[a-f0-9]{32}', payload['plan_id']):
            raise ValueError('Valid dynamic plan_id required')
        root_key = str(_fc().workspace.private_dir(root).resolve())
        expired_mutating = []
        with _fc().DYNAMIC_PLANS_LOCK:
            rec = _fc().DYNAMIC_PLANS.get(root_key, {}).get(payload['plan_id'])
            if rec is None:
                return {'plan_id': payload['plan_id'], 'state': 'unknown', 'result': None, 'error': None}
            now = time.time()
            if rec['state'] not in _fc().TERMINAL and now >= rec['deadline']:
                _fc()._expire_dynamic_plan_unlocked(rec, now, expired_mutating)
            summary = _fc()._dynamic_plan_summary(rec)
        if expired_mutating:
            _fc()._record_dynamic_plan_uncertainties(root, expired_mutating)
        if summary['state'] in {'ok', 'error'}:
            with _fc().workspace.locked(root) as root:
                _fc()._forget_unreported_unlocked(_fc().state_dir(root), summary['plan_id'])
        return summary

    if set(payload) - {'action', 'envelope', 'wait', 'timeout', 'require_session'} or 'envelope' not in payload:
        raise ValueError('Exact dynamic plan submit fields required')
    wait_result = payload.get('wait', True)
    require_session = payload.get('require_session', False)
    if type(wait_result) is not bool or type(require_session) is not bool:
        raise ValueError('Invalid dynamic plan boolean option')
    max_wait = runtime_limits.LIMITS['control']['maxWaitSeconds']
    wait_timeout = payload.get('timeout')
    if wait_timeout is None:
        kind = payload['envelope'].get('kind') if isinstance(payload['envelope'], dict) else None
        wait_timeout = _fc()._lazy_module('dynamic_plan').default_timeout_seconds(kind)
    if (not isinstance(wait_timeout, (int, float)) or isinstance(wait_timeout, bool) or
            not math.isfinite(wait_timeout) or not 0.1 <= wait_timeout <= max_wait):
        raise _fc().ControlDiagnostic(f'Dynamic plan timeout must be between 0.1 and {max_wait} seconds')

    verified = _fc()._lazy_module('dynamic_plan').verify_plan(root, payload['envelope'])
    with _fc().workspace.locked(root) as root:
        _fc().config(root)
        catalogue = _fc().workspace.current(root, repair=False)
        expected_impl = (catalogue.get('runtime') or {}).get('implementation')
        if verified['target_kernel_sha256'] != expected_impl:
            raise _fc().ControlDiagnostic('Dynamic plan target_kernel_sha256 differs from current workspace runtime. ' + UPGRADE_STEPS)
        if require_session:
            state = _fc().native_state(root, file_key=verified['file_key'], page_id=verified['page_id'])
            if state['native_status'] != 'current-self-reported':
                raise _fc().ReadinessError('No verified Figma plugin session is open on this file and page; reopen the registered Figma Flow plugin')
        directory = _fc().state_dir(root)
        blocking = _fc().uncertainties_for_file(directory, verified['file_key'])
        if blocking and _fc()._is_mutating_dynamic_plan(verified):
            raise _fc().ControlDiagnostic(_fc()._uncertain_plan_message(blocking))
        _fc()._check_design_plan_unlocked(directory, verified)

    root_key = str(root.resolve())
    plan_id = verified['plan_id']
    done_key, done_event = _fc()._register_op_done(root_key, 'dplan:' + plan_id) if wait_result else (None, None)
    try:
        expired_mutating = []
        try:
            with _fc().DYNAMIC_PLANS_LOCK:
                plans = _fc().DYNAMIC_PLANS.setdefault(root_key, {})
                if plan_id in plans:
                    raise ValueError('Dynamic plan ID already submitted')
                _fc()._spend_plan_id(root_key, verified)
                now = time.time()
                _fc()._prune_dynamic_plans_unlocked(plans, now, expired_mutating)
                if _fc()._is_mutating_dynamic_plan(verified) and any(
                        item['file_key'] == verified['file_key'] for item in expired_mutating):
                    raise _fc().ControlDiagnostic(_fc()._uncertain_plan_message({
                        item['plan_id']: _fc()._plan_entry(item, 'uncertain') for item in expired_mutating
                        if item['file_key'] == verified['file_key']}))
                deadline = min(float(verified['expires_at']), now + float(wait_timeout))
                record = {
                    'plan_id': plan_id,
                    'envelope': verified,
                    'file_key': verified['file_key'],
                    'page_id': verified['page_id'],
                    'state': 'pending',
                    'created_at': now,
                    'claimed_at': None,
                    'completed_at': None,
                    'deadline': deadline,
                    'claim_id': None,
                    'session_id': None,
                    'readback': None,
                    'result_fingerprint': None,
                    'result': None,
                    'error': None,
                    'caller_alive': caller_alive,
                }
                plans[plan_id] = record
                _fc().DYNAMIC_PLAN_SEQ[root_key] = _fc().DYNAMIC_PLAN_SEQ.get(root_key, 0) + 1
                initial_summary = _fc()._dynamic_plan_summary(record)
        finally:
            if expired_mutating:
                _fc()._record_dynamic_plan_uncertainties(root, expired_mutating)
        _fc()._wake_poll_holds(verified['file_key'])
        if not wait_result:
            return initial_summary
        while True:
            wait_expired_mutating = []
            terminal_summary = None
            with _fc().DYNAMIC_PLANS_LOCK:
                current = _fc().DYNAMIC_PLANS.get(root_key, {}).get(plan_id)
                if current is None:
                    raise ValueError('Dynamic plan state disappeared')
                now = time.time()
                if current['state'] not in _fc().TERMINAL and now >= current['deadline']:
                    _fc()._expire_dynamic_plan_unlocked(current, now, wait_expired_mutating)
                elif current['state'] == 'pending' and not caller_alive():
                    # Not taken yet, so a stopped command changes nothing.
                    _fc()._expire_dynamic_plan_unlocked(current, now)
                if current['state'] in _fc().TERMINAL:
                    terminal_summary = _fc()._dynamic_plan_summary(current)
                remaining = max(0.01, current['deadline'] - now)
            if wait_expired_mutating:
                _fc()._record_dynamic_plan_uncertainties(root, wait_expired_mutating)
            if terminal_summary is not None:
                return terminal_summary
            done_event.wait(min(_fc()._OP_DONE_POLL_STEP, remaining))
            done_event.clear()
    finally:
        if done_key is not None:
            with _fc().OP_DONE_LOCK:
                if _fc().OP_DONE_EVENTS.get(done_key) is done_event:
                    _fc().OP_DONE_EVENTS.pop(done_key, None)


def _dynamic_plan_result(root, payload, *, large_body_bytes=None):
    required = {'dynamic_plan_id', 'claim_id', 'session_id', 'file_key', 'page_id', 'status'}
    if not required <= set(payload) or set(payload) - required - {'readback_json', 'error'} or payload['status'] not in {'ok', 'error'}:
        raise ValueError('Exact dynamic plan result fields required')
    plan_id = payload['dynamic_plan_id']
    claim_id = payload['claim_id']
    for field in (plan_id, claim_id):
        if not isinstance(field, str) or not re.fullmatch(r'[a-f0-9]{32}', field):
            raise ValueError('Invalid dynamic plan result identifier')
    _fc().identity(payload['session_id'], 'plugin session')
    _fc().scope(payload['file_key'], payload['page_id'], '0' * 64)
    raw = payload.get('readback_json')
    large_read = large_body_bytes is not None
    if large_read and (payload['status'] != 'ok' or raw is None or not 0 < large_body_bytes <= _fc().MAX_LARGE_READ_BODY):
        raise ValueError('A large dynamic plan result requires a successful bounded read')
    decoded = None
    if raw is not None:
        if not isinstance(raw, str):
            raise ValueError('Dynamic plan readback must be a bounded JSON object string')
        raw_bytes = len(raw.encode('utf-8'))
        if raw_bytes > (_fc().MAX_LARGE_READBACK if large_read else _fc().MAX_READBACK):
            raise ValueError('Dynamic plan readback exceeds byte limit')
        decoded = graph_document.decode_json(raw)
        if not isinstance(decoded, dict):
            raise ValueError('Dynamic plan readback must be a JSON object')
    elif payload['status'] == 'ok':
        raise ValueError('Successful dynamic plan requires readback_json')
    if payload.get('error') is not None and (
            not isinstance(payload['error'], str)
            or len(payload['error']) > runtime_limits.LIMITS['control']['maxErrorChars']):
        raise ValueError('Invalid dynamic plan error')

    fingerprint = graph_document.canonical_sha256(payload, ensure_ascii=True)
    root_resolved = _fc().workspace.private_dir(root).resolve()
    root_key = str(root_resolved)
    readback_path = None
    with _fc().workspace.locked(root_resolved) as locked_root:
        with _fc().DYNAMIC_PLANS_LOCK:
            record = _fc().DYNAMIC_PLANS.get(root_key, {}).get(plan_id)
            if not record:
                raise ValueError('Unknown dynamic plan result')
            # A late result is the evidence that an uncertain plan lacks, so only a foreign claim is refused.
            if any(record.get(key) != payload[key] for key in ('claim_id', 'session_id', 'file_key', 'page_id')):
                raise ValueError('Dynamic plan result claim or scope mismatch')
            if record['state'] in {'ok', 'error'}:
                if record.get('result_fingerprint') != fingerprint:
                    raise ValueError('Terminal dynamic plan result differs from accepted result')
                return {'accepted': True, 'dynamic_plan_id': plan_id, 'state': record['state']}
            envelope = record['envelope']
        directory = _fc().state_dir(locked_root)
        page_deleted = []
        with _fc().OP_DONE_LOCK:
            waited = record['state'] == 'claimed' and (root_key, 'dplan:' + plan_id) in _fc().OP_DONE_EVENTS
        delivered = waited and record['caller_alive']()
        if payload['status'] == 'ok' and isinstance(decoded, dict):
            changed = envelope.get('kind') == 'design-ops' and decoded.get('status') in ('applied', 'rollback-conflict')
            if changed and not delivered:
                # Before the save, so that retention keeps the only copy of the renders.
                _fc()._note_unreported_unlocked(directory, {**_fc()._plan_entry({**record, 'completed_at': time.time()}, 'unreported'),
                                                            'status': decoded['status']})
            readback_path = _fc()._save_plan_readback(directory, plan_id, payload['file_key'], payload['page_id'], decoded,
                                                      delivered=delivered, kind=envelope.get('kind'))
            page_deleted = _fc()._plans_on_deleted_pages(directory, envelope, decoded)
            receipt = decoded.get('receipt') if envelope.get('kind') == 'design-look' else None
            if isinstance(receipt, dict) and delivered:
                _fc()._forget_unreported_unlocked(directory, receipt.get('plan_id'))
        reconciled = _fc()._reconciled_plan(directory, envelope, payload, decoded)
        if reconciled or page_deleted or _fc()._is_mutating_dynamic_plan(envelope):
            _fc()._settle_plans_unlocked(directory, {plan_id, reconciled, *page_deleted})
        _fc()._record_answering_session(locked_root, payload)
        with _fc().DYNAMIC_PLANS_LOCK:
            record.update(
                state=payload['status'],
                envelope=_without_heavy_payload(envelope),
                result=decoded,
                readback=readback_path,
                error=payload.get('error'),
                completed_at=time.time(),
                result_fingerprint=fingerprint,
                **({'reconciled': reconciled} if reconciled else {}),
                **({'page_deleted': page_deleted} if page_deleted else {}),
            )
            if _fc()._is_mutating_dynamic_plan(envelope):
                # A write that another window held back can start now: its held poll looks again when this number changes.
                _fc().DYNAMIC_PLAN_SEQ[root_key] = _fc().DYNAMIC_PLAN_SEQ.get(root_key, 0) + 1
    _fc()._signal_operation_done(root_key, 'dplan:' + plan_id)
    return {'accepted': True, 'dynamic_plan_id': plan_id, 'state': payload['status']}


UPGRADE_STEPS = ('The workspace still has the plugin code of another Figma Flow version. Run figma_workspace.py refresh --workspace WORKSPACE, '
                 'restart figma_control.py serve, then close the plugin and open the same Figma Flow again.')


def _version_problem(root, settings):
    """Why a server or a plugin of another version refuses plans, or an empty string."""
    try:
        published = (_fc().workspace.current(root, repair=False).get('runtime') or {}).get('implementation')
        _, live = _fc().local_endpoint.probe_port_listener(settings['port'], settings['token'])
        expected = _fc().readiness()
    except (OSError, ValueError):
        return ''
    if published != _fc()._loaded_native_implementation():
        return UPGRADE_STEPS
    if live and any(live.get(key) != expected[key] for key in ('schema', 'protocol', 'version', 'implementation')):
        return 'The running control server has the code of another Figma Flow version. Restart figma_control.py serve.'
    return ''


def run_dynamic_plan(root, *, kind=None, file_key=None, page_id=None, payload=None, envelope=None,
                     timeout=None, persist=False, require_session=True):
    """Issue/verify and dispatch a signed dynamic plan to the live Figma plugin via HTTP control polling."""
    ws_root = _fc().workspace.private_dir(root)
    settings = _fc().config(ws_root)
    dp = _fc()._lazy_module('dynamic_plan')
    wait_seconds = float(timeout) if timeout is not None else dp.default_timeout_seconds(
        kind if envelope is None else envelope.get('kind'))
    if envelope is None:
        plan_limits = runtime_limits.LIMITS['dynamicPlan']
        env_obj = dp.issue_plan(
            ws_root,
            kind=kind,
            file_key=file_key,
            page_id=page_id,
            payload=payload or {},
            target_kernel_sha256=_fc()._loaded_native_implementation(),
            token=settings['token'],
            persist=bool(persist),
            # The plugin stops at the signed expiry, so a longer wait needs a longer plan.
            ttl_seconds=max(plan_limits['defaultTtlSeconds'], min(wait_seconds, plan_limits['maxTtlSeconds'])),
        )
    else:
        env_obj = dp.verify_plan(ws_root, envelope, token=settings['token'])

    request_body = {
        'action': 'submit',
        'envelope': env_obj,
        'wait': True,
        'timeout': wait_seconds,
        'require_session': bool(require_session),
    }
    writes_design = env_obj['kind'] == 'design-ops' and dp.is_mutating(env_obj['kind'], env_obj['payload'])
    if writes_design:
        # Printed first: a command that is stopped while it waits must leave the ID that reads the outcome.
        print(f"plan {env_obj['plan_id']}", file=sys.stderr, flush=True)
    try:
        reply = _fc().local_endpoint.post_json(
            settings['port'],
            settings['token'],
            _fc().local_endpoint.DYNAMIC_PLAN_ROUTE,
            request_body,
            limit=_fc().MAX_LARGE_READBACK,
            timeout=wait_seconds + _fc().local_endpoint.timeout_seconds('longPollSlack'),
        )
    except (OSError, _fc()._http_exception()) as error:
        if writes_design and not isinstance(error, ConnectionRefusedError):
            return {'plan_id': env_obj['plan_id'], 'state': 'uncertain', 'result': None,
                    'error': 'The connection to the control server broke after the batch was sent'}
        client_entry = _fc()._native_client(str(ws_root.resolve()), file_key=env_obj['file_key'])
        if client_entry and time.time() - client_entry.get('seen_at', 0) <= _fc().RELAY_TTL:
            return _fc().submit_dynamic_plan(ws_root, request_body)
        raise _fc().ReadinessError('Control server unavailable; start figma_control.py serve --workspace WORKSPACE') from None
    if len(reply.body) > _fc().MAX_LARGE_READBACK:
        raise _fc().ReadinessError('Dynamic plan response exceeded byte limit')
    try:
        decoded = json.loads(reply.body)
    except (ValueError, UnicodeError):
        decoded = None
    if reply.status != 200 or not isinstance(decoded, dict):
        msg = decoded.get('error') if isinstance(decoded, dict) and isinstance(decoded.get('error'), str) else f'HTTP {reply.status}'
        raise _fc().ReadinessError(' '.join(filter(None, (f'Dynamic plan dispatch failed: {msg}', UPGRADE_STEPS not in msg and _version_problem(ws_root, settings)))))
    return decoded


def _wake_poll_holds(file_key=None):
    with _fc().POLL_HOLDS_LOCK:
        for hold_id, event in list(_fc().POLL_HOLDS.items()):
            target = _fc().POLL_HOLD_FILES.get(hold_id)
            if file_key is None or target is None or target == file_key:
                event.set()


def _register_op_done(root_key, operation_id):
    key = (root_key, operation_id)
    with _fc().OP_DONE_LOCK:
        event = _fc().OP_DONE_EVENTS.get(key)
        if event is None:
            while len(_fc().OP_DONE_EVENTS) >= _fc()._MAX_OP_DONE_EVENTS:
                del _fc().OP_DONE_EVENTS[next(iter(_fc().OP_DONE_EVENTS))]
            event = threading.Event()
            _fc().OP_DONE_EVENTS[key] = event
        return key, event


def _signal_operation_done(root_key, operation_id):
    with _fc().OP_DONE_LOCK:
        event = _fc().OP_DONE_EVENTS.get((root_key, operation_id))
        if event is not None:
            event.set()


def wait_for_operation(root, operation_id, timeout=None):
    """Wait for ``operation_id`` to reach a terminal state with instant in-process wakeup."""
    root_key = str(Path(root).resolve())
    key, event = _fc()._register_op_done(root_key, operation_id)
    try:
        value = _fc().status(root, operation_id)
        deadline = value['deadline'] if timeout is None else min(value['deadline'], time.time() + timeout)
        while value['state'] not in _fc().TERMINAL:
            remaining = max(0.01, deadline - time.time())
            event.wait(min(_fc()._OP_DONE_POLL_STEP, remaining))
            event.clear()
            value = _fc().status(root, operation_id)
        return value
    finally:
        with _fc().OP_DONE_LOCK:
            if _fc().OP_DONE_EVENTS.get(key) is event:
                _fc().OP_DONE_EVENTS.pop(key, None)


def _poll_hold_event(hold_id):
    """A wake may reach the server before its held poll, so both sides share one bounded event."""
    if not isinstance(hold_id, str) or not re.fullmatch(r'[a-f0-9]{32}', hold_id):
        raise ValueError('Invalid poll hold')
    with _fc().POLL_HOLDS_LOCK:
        event = _fc().POLL_HOLDS.setdefault(hold_id, threading.Event())
        while len(_fc().POLL_HOLDS) > 64:
            del _fc().POLL_HOLDS[next(iter(_fc().POLL_HOLDS))]
        return event


def poll_wake(payload):
    if not isinstance(payload, dict) or set(payload) != {'hold_id'}:
        raise ValueError('Exact poll wake fields required')
    _fc()._poll_hold_event(payload['hold_id']).set()
    return {'woken': True}


def _active_marker(directory):
    try:
        stat = os.stat(directory / 'active.json')
    except FileNotFoundError:
        return None
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


def poll(root, payload):
    """Plugin poll. With hold_id, an idle reply waits up to pollHold for a newly queued operation."""
    hold_id = payload.get('hold_id') if isinstance(payload, dict) else None
    wake = _fc()._poll_hold_event(hold_id) if hold_id is not None else None
    if wake is not None:
        with _fc().POLL_HOLDS_LOCK:
            _fc().POLL_HOLD_FILES[hold_id] = payload.get('file_key') if isinstance(payload, dict) else None
            _fc().POLL_HOLD_SESSIONS[hold_id] = payload.get('session_id') if isinstance(payload, dict) else None
    try:
        fields = {key: item for key, item in payload.items() if key != 'hold_id'} if isinstance(payload, dict) else payload
        # Sample before the first pass so an enqueue between that pass and the hold still wakes it.
        directory = _fc().state_dir(_fc().workspace.private_dir(root)) if wake is not None else None
        marker = _fc()._active_marker(directory) if wake is not None else None
        dplan_seq = _fc()._dynamic_plan_seq(root) if wake is not None else 0
        value = {**_fc()._poll_once(root, fields), 'poll_hold': True}
        # A poll that delivered edits returns at once so the plugin's chained poll drains any backlog.
        if (wake is None or value['operation'] is not None or value.get('dynamic_plan') is not None or
                (value.get('relay') or {}).get('profile_request') or
                (fields.get('change_batch') or {}).get('events')):
            return value
        deadline = time.monotonic() + _fc().POLL_HOLD_SECONDS
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            woken = wake.wait(min(_fc().POLL_HOLD_STEP, remaining))
            if _fc()._active_marker(directory) != marker or _fc()._dynamic_plan_seq(root) != dplan_seq:
                marker = _fc()._active_marker(directory)
                dplan_seq = _fc()._dynamic_plan_seq(root)
                # Claim only: the relay context and change batch were already recorded by the first pass.
                claim = _fc()._poll_once(root, {key: payload[key] for key in ('session_id', 'file_key', 'page_id', 'runtime') if key in payload})
                if claim['operation'] is not None or claim.get('dynamic_plan') is not None:
                    return {**value, **claim}
            if woken:
                break
        return value
    finally:
        if wake is not None:
            with _fc().POLL_HOLDS_LOCK:
                _fc().POLL_HOLDS.pop(hold_id, None)
                _fc().POLL_HOLD_FILES.pop(hold_id, None)
                _fc().POLL_HOLD_SESSIONS.pop(hold_id, None)


def _poll_once(root, payload):
    poll_fields = {'session_id', 'file_key', 'page_id'}
    if not isinstance(payload, dict) or set(payload) - (poll_fields | {'runtime', 'relay', 'change_batch'}) or not poll_fields <= set(payload):
        raise ValueError('Exact plugin poll fields required')
    runtime = payload.get('runtime')
    if runtime is not None and (not isinstance(runtime, dict) or set(runtime) != {'version', 'implementation', 'generation'} or
            not isinstance(runtime['version'], str) or not local_endpoint.PACKAGE_VERSION_RE.fullmatch(runtime['version']) or
            not isinstance(runtime['implementation'], str) or not re.fullmatch(r'[a-f0-9]{64}', runtime['implementation']) or
            not isinstance(runtime['generation'], str) or not re.fullmatch(r'[a-f0-9]{32}', runtime['generation'])):
        raise ValueError('Invalid native runtime identity')
    session = _fc().identity(payload['session_id'], 'plugin session')
    _fc().scope(payload['file_key'], payload['page_id'], '0' * 64)
    relay = None
    if 'relay' in payload:
        relay_payload = payload['relay']
        if not isinstance(relay_payload, dict) or set(relay_payload) - {'context', 'profile_result'}:
            raise ValueError('Invalid relay poll')
        if 'context' in relay_payload:
            context = _fc()._validate_relay_context(relay_payload['context'])
            if (context['session_id'], context['file_key'], context['page_id']) != (session, payload['file_key'], payload['page_id']):
                raise ValueError('Relay context differs from authenticated plugin poll')
        relay = _fc().relay_poll(root, relay_payload)
    with _fc().workspace.locked(root) as root:
        _fc()._record_native_session(str(root.resolve()), session, payload['file_key'], payload['page_id'], runtime, time.time())
        native = _fc().native_state(root, session_id=session, file_key=payload['file_key'])
        directory = _fc().state_dir(root)
        _fc()._adopt_dynamic_plans_unlocked(root)
        _, by_file, legacy = _fc()._load_active_index(directory)
        request = _fc()._current_slot(directory, by_file, payload['file_key'])
        file_uncertainties = _fc().uncertainties_for_file(directory, payload['file_key'])
        if relay is not None and relay.get('profile_request'):
            unresolved = request and request['state'] in {'pending', 'claimed', 'uncertain'}
            if not unresolved:
                unresolved = bool(file_uncertainties)
            relay_context = relay.get('context')
            current_native = (native['native_status'] == 'current-self-reported' and
                              isinstance(relay_context, dict) and relay_context.get('session_id') == session and
                              relay_context.get('file_key') == payload['file_key'] and relay_context.get('page_id') == payload['page_id'])
            if unresolved or not current_native:
                relay = {**relay, 'profile_request': None}

        change_receipt = None
        # A plugin from another build gets its status back, so the panel can say what to do; its changes are not recorded.
        if 'change_batch' in payload and (runtime is None or native['native_status'] == 'current-self-reported'):
            batch = payload['change_batch']
            batch_scope = batch.get('scope') if isinstance(batch, dict) else None
            relay_context = relay.get('context') if relay is not None else None
            if (not isinstance(batch_scope, dict) or set(batch_scope) != {'file_key', 'page_id', 'generation', 'session_id'} or
                    not isinstance(relay_context, dict) or runtime is None or
                    (batch_scope['session_id'], batch_scope['file_key'], batch_scope['page_id'], batch_scope['generation']) !=
                    (session, payload['file_key'], payload['page_id'], runtime['generation']) or
                    (relay_context['session_id'], relay_context['file_key'], relay_context['page_id']) !=
                    (session, payload['file_key'], payload['page_id'])):
                raise ValueError('Native changes require the verified active session, file, page and canonical runtime')
            change_key = (str(root.resolve()), payload['file_key'], payload['page_id'])
            with _fc().CHANGE_CLIENTS_LOCK:
                previous = _fc().CHANGE_CLIENTS.get(change_key)
            seen = time.time()
            reconnected = previous is None or (previous[0] == batch_scope and seen - previous[2] > _fc().RELAY_TTL)

            accepted_rows = []

            def record_change_client(rows):
                accepted_rows.extend(rows)
                with _fc().CHANGE_CLIENTS_LOCK:
                    # Navigation in one plugin preserves separate documents and separate plugin sessions.
                    for key, (scope, _, _) in list(_fc().CHANGE_CLIENTS.items()):
                        if key[:2] == change_key[:2] and key != change_key and scope['session_id'] == session:
                            del _fc().CHANGE_CLIENTS[key]
                    if len(_fc().CHANGE_CLIENTS) >= 128 and change_key not in _fc().CHANGE_CLIENTS:
                        oldest = min(_fc().CHANGE_CLIENTS, key=lambda key: _fc().CHANGE_CLIENTS[key][2])
                        del _fc().CHANGE_CLIENTS[oldest]
                    _fc().CHANGE_CLIENTS[change_key] = (dict(batch_scope), runtime, seen)

            change_receipt = change_journal.ingest(directory / 'changes.json', batch, batch_scope,
                                                   reconnected=reconnected, on_accepted=record_change_client)
            if accepted_rows:
                _fc()._record_metrics_source(root, 'live_changes', {
                    'events': [r['event'] for r in accepted_rows if r['kind'] == 'change'],
                    'gap_reasons': [r['gap']['reason'] for r in accepted_rows if r['kind'] == 'gap'],
                    'file_key': payload['file_key'],
                    'page_id': payload['page_id'],
                })


        write_claimed = bool(request and request['state'] == 'claimed' and request['operation'] not in _fc().READ_ONLY_OPERATIONS)

        def poll_reply(value):
            profile_command = relay.get('profile_request') if relay is not None else None
            if profile_command:
                _fc().relay_mark_dispatched(root, profile_command['request_id'])
            dplan_cmd = None
            if value.get('operation') is None and native['native_status'] == 'current-self-reported' and runtime is not None:
                dplan_cmd = _fc()._claim_dynamic_plan_unlocked(
                    root,
                    session_id=session,
                    file_key=payload['file_key'],
                    page_id=payload['page_id'],
                    runtime=runtime,
                    legacy=legacy,
                    # A prepared write that runs in another window blocks as well.
                    file_uncertainties=file_uncertainties or write_claimed,
                )
            return {**value,
                    **({'dynamic_plan': dplan_cmd} if dplan_cmd is not None else {}),
                    **({'relay': relay} if relay is not None else {}),
                    **({'changes': change_receipt} if change_receipt is not None else {})}
        if not request or request['state'] != 'pending':
            advice = {'native_action': _fc().LEGACY_RECOVERY} if legacy and not request else {}
            return poll_reply({'operation': None, **native, **advice})
        if native['native_status'] != 'current-self-reported':
            return poll_reply({'operation': None, **native})
        if legacy in ('unchecked', 'held') and request['operation'] not in _fc().READ_ONLY_OPERATIONS:
            return poll_reply({'operation': None, **native, 'native_action': _fc().LEGACY_RECOVERY})
        if request['operation'] not in _fc().READ_ONLY_OPERATIONS and file_uncertainties:
            request.update(state='error', error='Previous mutation remains uncertain', completed_at=time.time())
            _fc().save(directory, request)
            _fc()._record_operation_terminal(root, request, task_kind='unknown')
            return poll_reply({'operation': None, **native})
        if request['file_key'] != payload['file_key'] or request['page_id'] != payload['page_id'] and not request.get('focus_page', False):
            return poll_reply({'operation': None, **native})
        if request['operation'] not in _fc().READ_ONLY_OPERATIONS and _fc()._running_write(directory, request['file_key'], session_id=session):
            return poll_reply({'operation': None, **native})
        try:
            row = _fc().task(root, request)
            if row.get('generator_sha256') != _fc()._loaded_native_implementation():
                raise ValueError('Prepared task generator differs from the running relay')
        except ValueError:
            request.update(state='error', error='Prepared task changed before claim', completed_at=time.time())
            _fc().save(directory, request)
            _fc()._record_operation_terminal(root, request, task_kind='unknown')
            return poll_reply({'operation': None, **native})
        if _fc().lifecycle_present(request):
            _fc().validate_lifecycle(request)
        request.update(state='claimed', session_id=session, claim_id=secrets.token_hex(16), claimed_at=time.time())
        can_fence_read = (request['operation'] == 'read' and request['page_id'] == payload['page_id'] and
                          native['native_status'] == 'current-self-reported')
        if can_fence_read:
            request['claimed_change_generation'] = runtime['generation']
        if _fc().lifecycle_present(request):
            _fc().record_phase(request, 'claimed')
        _fc().save(directory, request)
        command_fields = ('id', 'claim_id', 'session_id', 'key', 'operation', 'file_key', 'page_id', 'revision', 'deadline')
        command = {**{key: request[key] for key in command_fields}, 'focus_page': request.get('focus_page', False)}
        if request.get('fresh'): command['fresh'] = True
        if request.get('selection'): command['selection'] = request['selection']
        if request.get('viewer_options') is not None: command['viewer_options'] = request['viewer_options']
        return poll_reply({**native, 'operation': command, **({'change_fence': True} if can_fence_read else {})})


def handoff_signature(root, receipt):
    signed = {key: value for key, value in receipt.items() if key != 'handoff_signature'}
    return _fc().workspace.sign_catalogue(root, {'schema': 'figma-flow-handoff-attestation-v1', 'receipt': signed})['signature']


def result(root, payload, *, large_body_bytes=None):
    if isinstance(payload, dict) and 'dynamic_plan_id' in payload:
        return _fc()._dynamic_plan_result(root, payload, large_body_bytes=large_body_bytes)
    required = {'id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision', 'status'}
    if not required <= set(payload) or set(payload) - required - {'readback_json', 'error', 'change_fence'} or payload['status'] not in {'ok', 'error'}:
        raise ValueError('Exact plugin result fields required')
    for field in ('id', 'claim_id'):
        if not isinstance(payload[field], str) or not re.fullmatch(r'[a-f0-9]{32}', payload[field]):
            raise ValueError('Invalid result ' + field)
    _fc().identity(payload['session_id'], 'plugin session')
    _fc().scope(payload['file_key'], payload['page_id'], payload['revision'])
    raw = payload.get('readback_json')
    large_read = large_body_bytes is not None
    if large_read and (payload['status'] != 'ok' or raw is None or not 0 < large_body_bytes <= _fc().MAX_LARGE_READ_BODY):
        raise ValueError('A large result requires a successful bounded read')
    decoded = None
    if raw is not None:
        if not isinstance(raw, str):
            raise ValueError('Readback must be a bounded JSON object string')
        raw_bytes = len(raw.encode('utf-8'))
        if raw_bytes > (_fc().MAX_LARGE_READBACK if large_read else _fc().MAX_READBACK):
            raise ValueError('Readback must be a bounded JSON object string')
        decoded = graph_document.decode_json(raw)
        if not isinstance(decoded, dict):
            raise ValueError('Readback must be a bounded JSON object string')
        if large_read and raw_bytes <= _fc().MAX_READBACK and large_body_bytes <= _fc().MAX_BODY:
            raise ValueError('Use the ordinary route for this result')
    if payload.get('error') is not None and (
            not isinstance(payload['error'], str)
            or len(payload['error']) > runtime_limits.LIMITS['control']['maxErrorChars']):
        raise ValueError('Invalid plugin error')
    fingerprint = graph_document.canonical_sha256(payload, ensure_ascii=True)
    with _fc().workspace.locked(root) as root:
        directory = _fc().state_dir(root)
        receipt_path = directory / 'receipts' / (payload['id'] + '.json')
        if receipt_path.exists():
            receipt = _fc().workspace.read(receipt_path, private=True, limit=32768)
            if (large_read and receipt.get('operation') != 'read' or
                    receipt.get('state') not in {'ok', 'error'} or receipt.get('state') != payload['status'] or
                    receipt.get('result_payload_sha256') != fingerprint or
                    any(payload[key] != receipt.get(key) for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision'))):
                raise ValueError('Terminal result differs from the accepted plugin result')
            if _fc().lifecycle_present(receipt):
                _fc().validate_lifecycle(receipt)
            return {'accepted': True, 'id': receipt['id'], 'state': receipt['state']}
        request = _fc()._claim_for_payload(directory, payload)
        if not request or request['state'] != 'claimed':
            raise ValueError('No current claim accepts this result')
        if _fc().lifecycle_present(request):
            _fc().validate_lifecycle(request)
        if any(payload[key] != request[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')):
            raise ValueError('Result claim or scope mismatch')
        if large_read and request['operation'] != 'read':
            raise ValueError('A large result requires a claimed read operation')
        try:
            row = _fc().task(root, request)
        except ValueError:
            request.update(state='uncertain', error='Prepared task changed after claim', completed_at=time.time())
            if _fc().lifecycle_present(request):
                _fc().record_phase(request, 'uncertain')
            _fc().save(directory, request)
            _fc()._record_operation_terminal(root, request, task_kind='unknown')
            raise ValueError('Prepared task changed after claim')
        if payload['status'] == 'ok' and raw is None:
            raise ValueError('Successful operation requires the actual native result JSON')
        if 'change_fence' in payload:
            fence = payload['change_fence']
            generation = request.get('claimed_change_generation')
            expected_scope = {**{key: request[key] for key in ('file_key', 'page_id', 'session_id')},
                              'generation': generation}
            cursor = fence.get('cursor') if isinstance(fence, dict) else None
            if (request['operation'] != 'read' or payload['status'] != 'ok' or generation is None or
                    not isinstance(fence, dict) or set(fence) != {'scope', 'cursor'} or fence['scope'] != expected_scope or
                    not isinstance(cursor, dict) or set(cursor) != {'epoch', 'seq'} or
                    not isinstance(cursor['epoch'], str) or not re.fullmatch(r'[a-f0-9]{32}', cursor['epoch']) or
                    type(cursor['seq']) is not int or cursor['seq'] < 0):
                raise ValueError('Change fence differs from the claimed native read')
            request['change_fence'] = fence
        if payload['status'] == 'ok' and request['operation'] == 'sync' and json.loads(raw).get('status') not in {'baseline', 'applied', 'unchanged'}:
            raise ValueError('Successful sync requires a native baseline, applied or unchanged result')
        handoff = 'handoff_manifest_sha256' in request and payload['status'] == 'ok'
        if handoff and not any(event['phase'] == 'native-started' for event in request.get('phase_events', ())):
            raise ValueError('Handoff result requires the verified native start for this claim')
        if raw is not None:
            path = directory / 'readbacks' / (request['id'] + '.json')
            _fc().workspace.atomic(path, raw.encode('utf-8'))
            request['readback'] = str(path)
        request.update(state=payload['status'], completed_at=time.time(), result_payload_sha256=fingerprint,
                       evidence='authenticated-running-plugin-result; not independent origin authentication')
        if payload.get('error'):
            request['error'] = payload['error']
        pending = _fc().uncertainties(directory)
        readback = decoded if pending['operations'] and payload['status'] == 'ok' else None
        recovered = [identity for identity, original in pending['operations'].items()
                     if readback is not None and _fc().recovery_read(request, row, readback, original, root=root)]
        if recovered:
            request['reconciles'] = recovered
        if _fc().lifecycle_present(request):
            _fc().record_phase(request, 'result-received')
            if recovered:
                request['recovery_of'] = list(recovered)
                _fc().record_phase(request, 'reconciled')
        if handoff:
            request['handoff_readback_sha256'] = _fc().workspace.digest(raw.encode('utf-8'))
            request['handoff_signature'] = _fc().handoff_signature(root, request)
        _fc().save(directory, request)
        if recovered:
            for operation_id in recovered:
                del pending['operations'][operation_id]
            _fc().workspace.atomic(directory / 'uncertainty.json', _fc().workspace.encode(pending))
        root_key = str(root.resolve())
        _fc()._record_answering_session(root, payload)
    _fc()._signal_operation_done(root_key, request['id'])
    _fc()._record_operation_terminal(
        root,
        request,
        task_kind=row['kind'],
        readback_bytes=len(raw.encode('utf-8')) if raw is not None else None,
        route='large' if large_read else 'normal',
        readback=decoded,
    )
    return {'accepted': True, 'id': request['id'], 'state': request['state']}


def status(root, operation_id=None, *, file_key=None):
    with _fc().workspace.locked(root) as root:
        directory = _fc().state_dir(root)
        if operation_id is not None and file_key is not None:
            raise ValueError('Specify either --id or --file-key')
        if file_key is not None and (not isinstance(file_key, str) or not _fc().FILE_KEY.fullmatch(file_key)):
            raise ValueError('Exact Figma file key required')
        if operation_id is not None and not re.fullmatch(r'[a-f0-9]{32}', operation_id):
            raise ValueError('Invalid operation ID')
        latest_id, by_file, displaced = _fc()._admission_index(directory)
        requests = _fc()._settled_requests(directory, by_file)
        requests.update((req['id'], req) for req in displaced)
        current_ops = _fc()._live_rows(requests.values())
        if file_key is not None:
            value = next((req for req in current_ops if req['file_key'] == file_key), None)
            value = value or requests.get(by_file.get(file_key)) or {'state': 'idle', 'file_key': file_key}
        elif operation_id is not None:
            value = requests.get(operation_id) or _fc()._read_request(directory, operation_id)
        else:
            value = requests.get(latest_id) or {'state': 'idle'}
        pending = _fc().uncertainties(directory)['operations']
        journal = _fc().journal_history(value if isinstance(value, dict) else {})
        return {**value, **({'legacy_recovery': _fc().LEGACY_RECOVERY} if displaced else {}), 'journal': journal,
                'active_operations': [{'id': op['id'], 'key': op['key'], 'operation': op['operation'],
                                       'file_key': op['file_key'], 'page_id': op['page_id'], 'state': op['state']}
                                      for op in current_ops],
                # A dynamic plan has no prepared task, so its key and revision are null.
                'uncertain_operations': [{**{key: original.get(key) for key in ('id', 'key', 'operation', 'file_key', 'page_id', 'revision')},
                                          **({'reconcile': {'kind': 'design-look', 'payload': {'reconcile': original['id']}}}
                                             if original.get('operation') == 'dynamic-plan:design-ops' else {})}
                                         for original in pending.values()],
                'unreported_plans': [{**{key: entry.get(key) for key in ('id', 'file_key', 'page_id', 'status', 'completed_at')},
                                      'readback': str(directory / 'readbacks' / f"dplan-design-{entry['id']}.json"),
                                      'reconcile': {'kind': 'design-look', 'payload': {'reconcile': entry['id']}}}
                                     for entry in _fc()._unreported_plans(directory).values()]}


def history(root, payload):
    """Bounded canonical summaries, never native readback or client telemetry."""
    if set(payload) != {'session_id', 'file_key', 'page_id', 'runtime'}:
        raise ValueError('Exact history scope required')
    _fc().identity(payload['session_id'], 'native session')
    _fc().scope(payload['file_key'], payload['page_id'], '0' * 64)
    with _fc().workspace.locked(root) as root:
        catalogue = _fc().workspace.current(root, repair=False)
        if payload['runtime'] != catalogue.get('runtime'):
            raise ValueError('History runtime differs from the current prepared workspace')
        directory = _fc().state_dir(root)
        _fc().active(directory)
        rows = []
        paths = sorted(directory.joinpath('requests').glob('*.json'), key=lambda path: path.stat().st_mtime_ns, reverse=True)
        for path in paths:
            if not re.fullmatch(r'[a-f0-9]{32}\.json', path.name):
                continue
            request = _fc().workspace.read(path, private=True, limit=32768)
            if request.get('file_key') != payload['file_key'] or request.get('page_id') != payload['page_id']:
                continue
            journal = _fc().journal_history(request)
            if request.get('id') != path.stem or not isinstance(request.get('key'), str) or len(request['key']) > 200:
                continue
            revision = request.get('revision')
            if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{64}', revision) or request.get('operation') not in set.union(*_fc().OPERATIONS.values()):
                continue
            rows.append({'taskKey': request['key'], 'revision': revision, 'operation': request['operation'],
                         'operationId': request['id'], **{key: journal[key] for key in ('classification', 'phase', 'phases')}})
            if len(rows) == 80:
                break
        inputs = [_fc().workspace.task_input_freshness(root, task) for task in catalogue['tasks']
                  if task.get('input_record') and task.get('fileKey') in {None, payload['file_key']}]
        return {'journalHistory': list(reversed(rows)), 'inputFreshness': inputs[:80]}


def history_detail(root, payload):
    """Bounded read-only exact-scope operation detail, causal relations, and safe diff."""
    return detail_projection.build_operation_detail(
        root,
        payload,
        control_schema=_fc().SCHEMA,
        journal_history_fn=_fc().journal_history,
        conflict_detail_fn=_fc().conflict_detail,
    )


operation_detail = history_detail


def pinned_operation_transitions(root, discovery_revision, mutation_revision, other_revision):
    """Replay the current enqueue, poll, result, timeout, and recovery transitions."""
    original_time = time.time
    native_started = False

    def note(value):
        nonlocal native_started
        if 'native-started' in json.dumps(value):
            native_started = True
        return value

    def claim_page(page_id):
        payload = {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': page_id,
                   'runtime': _fc().workspace.current(root)['runtime']}
        return _fc().poll(root, payload)

    def finish(claim, raw):
        payload = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
        payload.update(status='ok', readback_json=raw)
        return _fc().result(root, payload)

    def discovery(page_id):
        return json.dumps({'schema': schema_ids.ID['graphNativeDiscovery'], 'fileKey': 'fixturefile', 'pageId': page_id,
                            'allowed_page_ids': [page_id], 'nodes': [], 'variables': [], 'collections': []})

    try:
        _fc().enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', discovery_revision, 30)
        read = [note(_fc().status(root))['state']]
        claim = claim_page('12:1')['operation']
        read.append(note(_fc().status(root))['state'])
        finish(claim, '{"scope":"synthetic-test-only"}')
        read.append(note(_fc().status(root))['state'])

        request = _fc().enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', discovery_revision, 1)
        time.time = lambda: request['deadline'] + 1
        timeout_before_claim = note(_fc().status(root))['state']
        time.time = original_time

        request = _fc().enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', discovery_revision, 1)
        claim = claim_page('12:1')['operation']
        time.time = lambda: request['deadline'] + 1
        timeout_after_claim = note(_fc().status(root))['state']
        try:
            finish(claim, '{"scope":"synthetic-test-only"}')
            result_after_claimed_timeout = 'accepted'
        except ValueError:
            result_after_claimed_timeout = 'rejected'
        time.time = original_time
        try:
            _fc().enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', discovery_revision, 30)
            read_claim_timeout_blocks_later_commands = False
            finish(claim_page('12:1')['operation'], '{"scope":"synthetic-test-only"}')
        except ValueError:
            read_claim_timeout_blocks_later_commands = True

        request = _fc().enqueue(root, 'mutation', 'apply', 'fixturefile', '12:1', mutation_revision, 1)
        claim_page('12:1')
        time.time = lambda: request['deadline'] + 1
        mutation_claim_timeout = note(_fc().status(root))['state']
        mutation_id = request['id']
        time.time = original_time
        try:
            _fc().enqueue(root, 'mutation', 'apply', 'fixturefile', '12:1', mutation_revision, 30)
            mutation_reenqueued_while_uncertain = 'allowed'
        except ValueError as error:
            mutation_reenqueued_while_uncertain = 'blocked' if 'uncertain' in str(error) else 'other'

        _fc().enqueue(root, 'other-page', 'read', 'fixturefile', '12:9', other_revision, 30)
        finish(claim_page('12:9')['operation'], discovery('12:9'))
        other_page_read_reconciles = note(_fc().status(root)).get('reconciles') == [mutation_id]

        _fc().enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', discovery_revision, 30)
        recovery_claim = claim_page('12:1')['operation']
        finish(recovery_claim, discovery('12:1'))
        current = note(_fc().status(root))
        same_scope_discovery_reconciles = current.get('reconciles') == [mutation_id] and current['uncertain_operations'] == []
        try:
            finish(recovery_claim, discovery('12:1'))
            duplicate_terminal_result = 'accepted'
        except ValueError:
            duplicate_terminal_result = 'rejected'
        try:
            finish(recovery_claim, discovery('12:1') + '\n')
            conflicting_duplicate_terminal_result = 'accepted'
        except ValueError:
            conflicting_duplicate_terminal_result = 'rejected'
    finally:
        time.time = original_time
    return {
        'schema': 'figma-flow-operation-transition-fixture-v1',
        'read': read,
        'timeout_before_claim': timeout_before_claim,
        'timeout_after_claim': timeout_after_claim,
        'result_after_claimed_timeout': result_after_claimed_timeout,
        'read_claim_timeout_blocks_later_commands': read_claim_timeout_blocks_later_commands,
        'mutation_claim_timeout': mutation_claim_timeout,
        'mutation_reenqueued_while_uncertain': mutation_reenqueued_while_uncertain,
        'other_page_read_reconciles': other_page_read_reconciles,
        'same_scope_discovery_reconciles': same_scope_discovery_reconciles,
        'duplicate_terminal_result': duplicate_terminal_result,
        'conflicting_duplicate_terminal_result': conflicting_duplicate_terminal_result,
        'native_started': native_started,
    }


def note_native_started(root, payload):
    """Record one explicit native start after the claim and current runtime match."""
    required = {'id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision', 'runtime'}
    if set(payload) != required:
        raise ValueError('Exact native start fields required')
    runtime = payload['runtime']
    if (not isinstance(runtime, dict) or set(runtime) != {'version', 'implementation', 'generation'} or
            not isinstance(runtime['version'], str) or not local_endpoint.PACKAGE_VERSION_RE.fullmatch(runtime['version']) or
            not isinstance(runtime['implementation'], str) or not re.fullmatch(r'[a-f0-9]{64}', runtime['implementation']) or
            not isinstance(runtime['generation'], str) or not re.fullmatch(r'[a-f0-9]{32}', runtime['generation'])):
        raise ValueError('Invalid native runtime identity')
    with _fc().workspace.locked(root) as root:
        directory = _fc().state_dir(root)
        request = _fc()._claim_for_payload(directory, payload)
        if not request or request['state'] != 'claimed':
            raise ValueError('No current claim accepts native start')
        if any(payload[key] != request[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')):
            raise ValueError('Native start claim or scope mismatch')
        if not _fc().lifecycle_present(request):
            raise ValueError('Invalid operation lifecycle')
        _fc().validate_lifecycle(request)
        catalogue = _fc().workspace.current(root, repair=False)
        client = _fc()._native_client(str(root.resolve()), session_id=payload['session_id'], file_key=payload['file_key'])
        if not _fc().loaded_native_matches(catalogue, runtime) or not client or client.get('session_id') != payload['session_id'] or client.get('runtime') != payload['runtime']:
            raise ValueError('Native start runtime does not match the claimed session')
        if any(isinstance(event, dict) and event.get('phase') == 'native-started' for event in request['phase_events']):
            raise ValueError('Native start was already recorded')
        _fc().record_phase(request, 'native-started')
        _fc().save(directory, request)
        return {'accepted': True, 'id': request['id'], 'state': request['state'], 'phase': 'native-started'}


def restart_delivery_report(root, mutation_revision):
    """Exercise the HTTP server, then drop its memory and miss the result post."""
    settings = dict(_fc().config(root))
    server = _fc().__getattr__('ThreadingHTTPServer')((_fc().local_endpoint.BIND_HOST, 0), _fc().__getattr__('Handler'))
    server.workspace, server.token = root, settings['token']
    settings['port'] = server.server_port
    _fc().workspace.atomic(root / 'control.json', _fc().workspace.encode(settings))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original_time = time.time

    def post(path, payload):
        reply = _fc().local_endpoint.post_json(server.server_port, settings['token'], path, payload,
                                         limit=_fc().TRANSPORT['replyBytes'], timeout_kind='bulkRequest')
        return reply.status, json.loads(reply.body)

    try:
        runtime = _fc().workspace.current(root)['runtime']
        request = _fc().enqueue(root, 'mutation', 'apply', 'fixturefile', '12:1', mutation_revision, 30)
        code, polled = post(_fc().local_endpoint.POLL_ROUTE, {'session_id': 'plugin-session-1', 'file_key': 'fixturefile', 'page_id': '12:1', 'runtime': runtime})
        claim = polled.get('operation') if code == 200 else None
        if not claim:
            raise ValueError('HTTP claim was not delivered')
        started = {key: claim[key] for key in ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')}
        started['runtime'] = runtime
        started_code, started_body = post(_fc().local_endpoint.NATIVE_STARTED_ROUTE, started)
        if started_code != 200 or started_body.get('state') != 'claimed':
            raise ValueError('HTTP native start was not recorded')
        with _fc().NATIVE_SESSIONS_LOCK:
            _fc().NATIVE_CLIENTS.pop(str(Path(root).resolve()), None)
        time.time = lambda: request['deadline'] + 1
        current = _fc().status(root)
        time.time = original_time
        try:
            _fc().enqueue(root, 'mutation', 'apply', 'fixturefile', '12:1', mutation_revision, 30)
            reenqueued = 'allowed'
        except ValueError as error:
            reenqueued = 'blocked' if 'uncertain' in str(error) else 'other'
        rerun_code, rerun = post(_fc().local_endpoint.POLL_ROUTE, {'session_id': 'plugin-session-2', 'file_key': 'fixturefile', 'page_id': '12:1', 'runtime': runtime})
        return {
            'schema': 'figma-flow-control-restart-v1',
            'state': current['state'],
            'phases': [event['phase'] for event in current['phase_events']],
            'same_operation_id': current.get('operation_id') == request['id'],
            'mutation_reenqueued': reenqueued,
            'plugin_rerun_redelivers': rerun_code == 200 and rerun.get('operation') is not None,
            'result_delivered': current['state'] == 'ok',
            'request_count': len(list((Path(root) / '.control' / 'requests').glob('*.json'))),
        }
    finally:
        time.time = original_time
        server.shutdown()
        server.server_close()
