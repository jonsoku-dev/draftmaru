"""Native session tracking, relay state machine, change requests, and disconnect handling."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import time
import hmac
import re
import change_journal
import relay_view

# The server may still send its last metrics before it ends.
STOP_SECONDS = 30


def _fc():
    import figma_control  # registers itself under this name even when it runs as the command
    return figma_control


def context_fingerprint(context):
    scope_value = {key: context.get(key) for key in ('session_id', 'file_key', 'page_id', 'user_id',
                                                        'native_status', 'native_session_matches',
                                                        'native_generation', 'expected_generation')}
    return hashlib.sha256(_fc().workspace.encode(scope_value)).hexdigest()


def _record_native_session(root_key, session_id, file_key, page_id, runtime, now):
    with _fc().NATIVE_SESSIONS_LOCK:
        for key in [k for k, entry in list(_fc().NATIVE_SESSIONS.items())
                    if k[0] == root_key and entry.get('file_key') == file_key and entry.get('page_id') == page_id and k[1] != session_id]:
            _fc().NATIVE_SESSIONS.pop(key, None)
        if len(_fc().NATIVE_SESSIONS) >= 256 and (root_key, session_id) not in _fc().NATIVE_SESSIONS:
            oldest = min(_fc().NATIVE_SESSIONS, key=lambda k: _fc().NATIVE_SESSIONS[k].get('seen_at', 0))
            _fc().NATIVE_SESSIONS.pop(oldest, None)
        _fc().NATIVE_SESSIONS[(root_key, session_id)] = {
            'runtime': runtime, 'session_id': session_id, 'file_key': file_key, 'page_id': page_id, 'seen_at': now,
        }
        if len(_fc().NATIVE_CLIENTS) >= 256 and root_key not in _fc().NATIVE_CLIENTS:
            _fc().NATIVE_CLIENTS.pop(next(iter(_fc().NATIVE_CLIENTS)))
        _fc().NATIVE_CLIENTS[root_key] = {'runtime': runtime, 'session_id': session_id, 'seen_at': now}


def _record_answering_session(root, payload):
    """An accepted result is a sign of life too: the next command must find the session before its next poll."""
    root_key = str(root.resolve())
    expected_runtime = _fc().workspace.current(root, repair=False).get('runtime')
    now_seen = time.time()
    with _fc().NATIVE_SESSIONS_LOCK:
        client = _fc().NATIVE_CLIENTS.get(root_key)
        session_entry = _fc().NATIVE_SESSIONS.get((root_key, payload['session_id']))
        if not (client and 'session_id' in client and expected_runtime):
            return
        if client.get('session_id') == payload['session_id'] and client.get('runtime') == expected_runtime:
            client['seen_at'] = now_seen
        if not (session_entry and session_entry.get('runtime') == expected_runtime
                and session_entry.get('file_key') == payload['file_key']):
            return
        session_entry['seen_at'] = now_seen
    with _fc().RELAY_LOCK:
        relay_entry = _fc().RELAY_STATES.get(root_key, {}).get('sessions', {}).get(payload['session_id'])
        if relay_entry and relay_entry.get('file_key') == payload['file_key']:
            relay_entry['seen_at'] = now_seen


def _native_client(root_key, *, session_id=None, file_key=None, page_id=None):
    client = _stored_native_client(root_key, session_id=session_id, file_key=file_key, page_id=page_id)
    if client and client.get('session_id') in _fc()._running_plans(root_key):
        client['seen_at'] = time.time()
    return client


def _stored_native_client(root_key, *, session_id=None, file_key=None, page_id=None):
    with _fc().NATIVE_SESSIONS_LOCK:
        latest = _fc().NATIVE_CLIENTS.get(root_key)
        if latest is None:
            for key in [k for k in _fc().NATIVE_SESSIONS if k[0] == root_key]:
                _fc().NATIVE_SESSIONS.pop(key, None)
            return None
        if session_id is not None:
            if 'session_id' not in latest:
                return dict(latest)
            entry = _fc().NATIVE_SESSIONS.get((root_key, session_id))
            if entry is not None and file_key is not None and entry.get('file_key') != file_key:
                return None
            if latest.get('session_id') == session_id:
                return dict(latest)
            if entry is not None:
                return dict(entry)
            return None
        if file_key is not None:
            # One file can be open on two pages, so the session that polled last can be on the other page.
            matches = [entry for (rk, _), entry in _fc().NATIVE_SESSIONS.items() if rk == root_key and entry.get('file_key') == file_key
                       and (page_id is None or entry.get('page_id') == page_id)]
            if matches:
                freshest = max(matches, key=lambda item: item.get('seen_at', 0))
                if latest.get('session_id') == freshest.get('session_id'):
                    return dict(latest)
                return dict(freshest)
            has_any_sessions = any(rk == root_key for rk, _ in _fc().NATIVE_SESSIONS)
            return None if has_any_sessions else dict(latest)
        if 'session_id' not in latest:
            return dict(latest)
        now = time.time()
        if now - latest.get('seen_at', 0) <= _fc().RELAY_TTL:
            return dict(latest)
        workspace_sessions = [entry for (rk, _), entry in _fc().NATIVE_SESSIONS.items() if rk == root_key]
        if workspace_sessions:
            freshest = max(workspace_sessions, key=lambda item: item.get('seen_at', 0))
            if now - freshest.get('seen_at', 0) <= _fc().RELAY_TTL:
                return dict(freshest)
        return dict(latest)


def _cli_context(root, context):
    status = _fc().native_state(root, session_id=context.get('session_id'), file_key=context.get('file_key'))
    client = _fc()._native_client(_fc()._relay_key(root), session_id=context.get('session_id'), file_key=context.get('file_key'))
    session_matches = bool(client and client.get('session_id') == context.get('session_id') and
                           time.time() - client.get('seen_at', 0) <= _fc().RELAY_TTL)
    observed = status.get('observed_native') or {}
    expected = status.get('expected_native') or {}
    native_status_value = status['native_status'] if session_matches else 'unverified'
    return {**context, 'native_status': native_status_value, 'native_session_matches': session_matches,
            'native_generation': observed.get('generation'), 'expected_generation': expected.get('generation')}


def _validate_profile_projection(profile):
    if profile is None:
        return
    required = {'declared', 'needsSetup', 'storage'}
    allowed = required | {'capabilities'}
    if (not isinstance(profile, dict) or set(profile) - allowed or not required <= set(profile) or
            not isinstance(profile.get('declared'), dict) or set(profile['declared']) != {'plan', 'seat'} or
            profile['declared'].get('plan') not in _fc().PROFILE_PLANS or profile['declared'].get('seat') not in _fc().PROFILE_SEATS or
            not isinstance(profile['needsSetup'], bool) or profile['storage'] not in {'local', 'session'}):
        raise ValueError('Invalid profile projection')
    capabilities = profile.get('capabilities')
    if capabilities is not None and (not isinstance(capabilities, dict) or
            set(capabilities) != set(_fc().PROFILE_POLICY['capabilities']) or
            any(not isinstance(value, bool) for value in capabilities.values())):
        raise ValueError('Invalid profile capabilities')


def _relay_key(root):
    return str(Path(root).resolve())


def _relay_state(root):
    key = _fc()._relay_key(root)
    now = time.time()
    state = _fc().RELAY_STATES.get(key)
    if state is None:
        if len(_fc().RELAY_STATES) >= 128:
            oldest = min(_fc().RELAY_STATES, key=lambda item: _fc().RELAY_STATES[item].get('touched_at', 0))
            _fc().RELAY_STATES.pop(oldest, None)
        state = {'context': None, 'sessions': {}, 'requests': {}, 'active': None, 'active_by_session': {}}
        _fc().RELAY_STATES[key] = state
    state.setdefault('sessions', {})
    state.setdefault('active_by_session', {})
    state['touched_at'] = now
    sessions = state['sessions']
    busy = _fc()._running_plans(key)
    for sid, entry in list(sessions.items()):
        if sid not in busy and now - entry.get('seen_at', 0) > _fc().SESSION_RETENTION_TTL:
            sessions.pop(sid, None)
            state['active_by_session'].pop(sid, None)
    if len(sessions) > _fc().MAX_TRACKED_SESSIONS:
        for sid, _ in sorted(sessions.items(), key=lambda item: item[1].get('seen_at', 0)):
            sessions.pop(sid, None)
            state['active_by_session'].pop(sid, None)
            if len(sessions) <= _fc().MAX_TRACKED_SESSIONS:
                break
    requests = state['requests']
    for request_id, request in list(requests.items()):
        if request['state'] != 'pending' and now - request.get('completed_at', now) > _fc().RELAY_REQUEST_TTL:
            requests.pop(request_id, None)
    if len(requests) > 64:
        active_ids = {rid for rid in state['active_by_session'].values() if rid}
        if state.get('active'):
            active_ids.add(state['active'])
        for request_id, request in sorted(requests.items(), key=lambda item: item[1].get('created_at', 0)):
            if request_id not in active_ids and request['state'] != 'pending':
                requests.pop(request_id, None)
                if len(requests) <= 64:
                    break
    return state


def _validate_relay_context(value):
    if not isinstance(value, dict) or set(value) - {'session_id', 'file_key', 'file_name', 'page_id', 'page_name', 'user_id', 'selection', 'selection_total', 'selection_truncated', 'profile', 'locale'} or not {'session_id', 'file_key', 'page_id', 'user_id', 'selection'} <= set(value):
        raise ValueError('Invalid relay context')
    _fc().identity(value['session_id'], 'plugin session')
    _fc().scope(value['file_key'], value['page_id'], '0' * 64)
    if value['user_id'] is not None and (not isinstance(value['user_id'], str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,256}', value['user_id'])):
        raise ValueError('Invalid local account identifier')
    rows = value['selection']
    if not isinstance(rows, list) or len(rows) > relay_view.MAX_NODES:
        raise ValueError('Invalid bounded selection')
    total = value.get('selection_total', len(rows))
    truncated = value.get('selection_truncated', total > len(rows))
    if not isinstance(total, int) or isinstance(total, bool) or total < len(rows) or not isinstance(truncated, bool) or truncated != (total > len(rows)):
        raise ValueError('Invalid selection coverage')
    selection = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'id', 'name', 'type'}:
            raise ValueError('Invalid selection metadata')
        if any(not isinstance(row[key], str) or len(row[key]) > limit or (key != 'name' and not row[key])
               for key, limit in (('id', 200), ('name', 200), ('type', 80))):
            raise ValueError('Invalid selection metadata')
        selection.append(dict(row))
    if value.get('locale') is not None and (not isinstance(value['locale'], str) or not re.fullmatch(r'[a-z]{2}', value['locale'])):
        raise ValueError('Invalid panel language')
    if any(not isinstance(value.get(key, ''), str) or len(value.get(key, '')) > 200 for key in ('file_name', 'page_name')):
        raise ValueError('Invalid file or page name')
    _fc()._validate_profile_projection(value.get('profile'))
    return {**value, 'selection': selection, 'selection_total': total, 'selection_truncated': truncated}


def _expire_profile_request(state, request_id, now):
    if not request_id:
        return None
    request = state['requests'].get(request_id)
    if not request or request['state'] != 'pending' or now > request['deadline']:
        if request and request['state'] == 'pending':
            terminal = 'uncertain' if request.get('dispatched_at') else 'expired'
            request.update(state=terminal, completed_at=now)
        if state.get('active') == request_id:
            state['active'] = None
        for sid, active_rid in list(state.get('active_by_session', {}).items()):
            if active_rid == request_id:
                state['active_by_session'].pop(sid, None)
        return None
    return request


def _relay_poll_unlocked(root, payload):
    if not isinstance(payload, dict) or set(payload) - {'context', 'profile_result'}:
        raise ValueError('Invalid relay poll')
    now = time.time()
    state = _fc()._relay_state(root)
    context = _fc()._validate_relay_context(payload['context']) if 'context' in payload else None
    if context:
        recorded = {**context, 'seen_at': now}
        state['context'] = recorded
        state['sessions'][context['session_id']] = recorded
    result = payload.get('profile_result')
    if result is not None:
        if not isinstance(result, dict) or set(result) - {'request_id', 'status', 'profile', 'error_code'} or not {'request_id', 'status'} <= set(result):
            raise ValueError('Invalid profile result')
        request_id = result.get('request_id')
        request = state['requests'].get(request_id) if isinstance(request_id, str) else None
        if request_id and (not isinstance(request_id, str) or not re.fullmatch(r'[a-f0-9]{32}', request_id)):
            raise ValueError('Invalid profile request ID')
        if result['status'] in {'ok', 'error', 'uncertain'}:
            error_code = result.get('error_code')
            if error_code is None or error_code in _fc().PROFILE_ERROR_CODES:
                profile = result.get('profile')
                try:
                    _fc()._validate_profile_projection(profile)
                except ValueError:
                    profile = None
                    error_code = None
                ack = {'status': result['status']}
                if profile is not None:
                    ack['profile'] = profile
                if error_code is not None:
                    ack['error_code'] = error_code
                if request is None and request_id:
                    # A server restart lost the mailbox. Consume the late result as uncertain;
                    # never issue a new save based on an orphaned acknowledgement.
                    request = {'request_id': request_id, 'session_id': context.get('session_id') if context else None,
                               'file_key': context.get('file_key') if context else None,
                               'page_id': context.get('page_id') if context else None,
                               'user_id': context.get('user_id') if context else None,
                               'requested_profile': None, 'state': 'uncertain', 'observed_profile': profile,
                               'error_code': error_code, 'ack': ack, 'created_at': now, 'completed_at': now}
                    state['requests'][request_id] = request
                elif request:
                    if request.get('ack') == ack:
                        pass
                    elif request['state'] == 'pending':
                        same_scope = context and all(context[field] == request[field] for field in ('session_id', 'file_key', 'page_id', 'user_id'))
                        if now > request['deadline'] or not same_scope:
                            terminal = 'uncertain' if request.get('dispatched_at') else 'expired'
                            request.update(state=terminal, observed_profile=profile, error_code=error_code,
                                           ack=ack, completed_at=now)
                        else:
                            status = result['status']
                            if status == 'ok' and (not profile or profile.get('declared') != request['requested_profile'] or
                                    profile.get('storage') != 'local' or profile.get('needsSetup') is not False):
                                status = 'uncertain'
                            request.update(state=status, observed_profile=profile, error_code=error_code,
                                           ack=ack, completed_at=now)
                    elif request['state'] in {'expired', 'uncertain'} and request.get('dispatched_at'):
                        request.update(state='uncertain', observed_profile=profile, error_code=error_code,
                                       ack=ack, completed_at=now)
                    else:
                        # Conflicting or late ACKs for terminal requests are consumed, not retried forever.
                        request['ignored_ack'] = ack
    session_id = context['session_id'] if context else None
    if session_id:
        active_id = state['active_by_session'].get(session_id)
        if not active_id and state.get('active'):
            candidate = state['requests'].get(state['active'])
            if candidate and candidate.get('session_id') == session_id:
                active_id = state['active']
    else:
        active_id = state.get('active')
    request = _fc()._expire_profile_request(state, active_id, now)
    if request and request['state'] == 'pending' and context and all(context[field] == request[field] for field in ('session_id', 'file_key', 'page_id', 'user_id')):
        command = {key: request[key] for key in ('request_id', 'session_id', 'file_key', 'page_id', 'user_id')}
        command['profile'] = request['requested_profile']
    else:
        command = None
    return _fc()._relay_reply(state, now, command, current_context=context)


def _relay_reply(state, now, command=None, *, current_context=None):
    ctx = current_context if current_context is not None else (
        {key: value for key, value in state['context'].items() if key != 'seen_at'}
        if state['context'] and now - state['context']['seen_at'] <= _fc().RELAY_TTL else None
    )
    return {'profile_request': command, 'context': ctx}


def relay_poll(root, payload):
    with _fc().RELAY_LOCK:
        return _fc()._relay_poll_unlocked(root, payload)


def relay_mark_dispatched(root, request_id):
    with _fc().RELAY_LOCK:
        state = _fc()._relay_state(root)
        request = state['requests'].get(request_id)
        if request and request['state'] == 'pending' and time.time() <= request['deadline']:
            request.setdefault('dispatched_at', time.time())


def _live_relay_sessions(state, now, busy=()):
    live = [entry for sid, entry in state.get('sessions', {}).items()
            if sid in busy or now - entry.get('seen_at', 0) <= _fc().RELAY_TTL]
    known_sids = {entry.get('session_id') for entry in live}
    fallback = state.get('context')
    if isinstance(fallback, dict) and now - fallback.get('seen_at', 0) <= _fc().RELAY_TTL and fallback.get('session_id') not in known_sids:
        live.append(fallback)
    live.sort(key=lambda item: item.get('seen_at', 0), reverse=True)
    return live


def _relay_command_unlocked(root, payload):
    if not isinstance(payload, dict) or payload.get('action') not in {'sessions', 'context', 'profile-get', 'profile-set', 'profile-status'}:
        raise ValueError('Invalid relay command')
    state = _fc()._relay_state(root)
    now = time.time()
    action = payload['action']
    required = {
        'sessions': {'action'},
        'context': {'action'},
        'profile-get': {'action'},
        'profile-status': {'action', 'request_id'},
        'profile-set': {'action', 'profile', 'expected_context'},
    }
    optional = {
        'sessions': set(),
        'context': {'file_key', 'session_id'},
        'profile-get': {'file_key', 'session_id'},
        'profile-status': set(),
        'profile-set': {'file_key', 'session_id'},
    }
    keys = set(payload)
    if not required[action] <= keys or keys - (required[action] | optional[action]):
        raise ValueError('Relay command fields do not match its action')
    filter_file = payload.get('file_key')
    filter_session = payload.get('session_id')
    if filter_file is not None:
        _fc().exact_file_key(filter_file)
    if filter_session is not None:
        _fc().identity(filter_session, 'plugin session')
    for sid in list(state['active_by_session']):
        _fc()._expire_profile_request(state, state['active_by_session'].get(sid), now)
    _fc()._expire_profile_request(state, state.get('active'), now)
    if action == 'profile-status':
        request = state['requests'].get(payload.get('request_id'))
        if request and request['state'] == 'pending' and now > request['deadline']:
            request.update(state='uncertain' if request.get('dispatched_at') else 'expired', completed_at=now)
            if state.get('active') == request['request_id']:
                state['active'] = None
            if request.get('session_id') and state['active_by_session'].get(request['session_id']) == request['request_id']:
                state['active_by_session'].pop(request['session_id'], None)
        return dict(request) if request else {'state': 'expired', 'request_id': payload.get('request_id')}
    busy = _fc()._running_plans(_fc()._relay_key(root))
    live = _fc()._live_relay_sessions(state, now, busy)
    if action == 'sessions':
        active_by_file = {op['file_key']: op for op in _fc()._peek_active_operations(root)}
        sessions_out = []
        for raw_ctx in live:
            seen_at = raw_ctx.get('seen_at', 0)
            poll_age = round(max(0.0, now - seen_at), 3) if seen_at else None
            clean = {key: value for key, value in raw_ctx.items() if key != 'seen_at'}
            ctx = _fc()._cli_context(root, clean)
            op = active_by_file.get(ctx['file_key'])
            sid = ctx.get('session_id')
            with _fc().POLL_HOLDS_LOCK:
                holding = sid in set(_fc().POLL_HOLD_SESSIONS.values())
            plan = busy.get(sid)
            active = holding or op is not None or plan is not None or (poll_age is not None and poll_age <= 2.5)
            sessions_out.append({
                **ctx,
                'context_fingerprint': _fc().context_fingerprint(ctx),
                'last_poll_age_seconds': poll_age,
                'poll_holding': holding,
                'activity_state': 'active' if active else 'lingering',
                'active_operation': ({'id': op['id'], 'key': op['key'], 'operation': op['operation'], 'state': op['state']} if op else None),
                'busy': plan is not None,
                'running_plan': ({'plan_id': plan['plan_id'], 'kind': plan['envelope']['kind'],
                                  'running_seconds': round(now - plan['claimed_at'], 3),
                                  'deadline_seconds': round(plan['deadline'] - now, 3)} if plan else None),
            })
        reply = {'state': 'ok' if sessions_out else 'offline', 'count': len(sessions_out), 'sessions': sessions_out}
        # Shorten the longest selections until the reply fits. `context` returns the whole selection of one tab.
        rows = relay_view.MAX_NODES
        while rows and len(json.dumps(reply, separators=(',', ':'))) > _fc().RELAY_REPLY_LIMIT:
            rows -= 1
            for session in sessions_out:
                if len(session['selection']) > rows:
                    session.update(selection=session['selection'][:rows], selection_truncated=True)
        return reply
    filtered = [
        entry for entry in live
        if (filter_file is None or entry.get('file_key') == filter_file)
        and (filter_session is None or entry.get('session_id') == filter_session)
    ]
    if not filtered:
        available = [{'session_id': entry.get('session_id'), 'file_key': entry.get('file_key'), 'page_id': entry.get('page_id')} for entry in live]
        return {'state': 'offline', 'context': None, **({'available_sessions': available} if available else {})}
    multi_meta = (
        {'sessions_count': len(live), 'multiple_sessions': True,
         'available_files': list(dict.fromkeys(entry.get('file_key') for entry in live))}
        if len(live) > 1 else {}
    )
    if action in {'context', 'profile-get'}:
        selected = filtered[0]
        context = _fc()._cli_context(root, {key: value for key, value in selected.items() if key != 'seen_at'})
        fp = _fc().context_fingerprint(context)
        if action == 'context':
            return {'state': 'ok', 'context': context, 'context_fingerprint': fp, **multi_meta}
        return {'state': 'ok' if context.get('profile') else 'unknown', 'context': context,
                'profile': context.get('profile'), 'context_fingerprint': fp, **multi_meta}
    profile = payload.get('profile')
    if (not isinstance(profile, dict) or set(profile) != {'plan', 'seat'} or
            profile['plan'] not in _fc().PROFILE_PLANS or profile['seat'] not in _fc().PROFILE_SEATS):
        raise ValueError('Invalid profile declaration')
    expected_context = payload.get('expected_context')
    matched = None
    for candidate_raw in filtered:
        candidate = _fc()._cli_context(root, {key: value for key, value in candidate_raw.items() if key != 'seen_at'})
        fp = _fc().context_fingerprint(candidate)
        if isinstance(expected_context, str) and hmac.compare_digest(expected_context, fp):
            matched = (candidate, fp)
            break
    if matched is None:
        fallback_ctx = _fc()._cli_context(root, {key: value for key, value in filtered[0].items() if key != 'seen_at'})
        return {'state': 'scope-changed', 'context_fingerprint': _fc().context_fingerprint(fallback_ctx)}
    context, fingerprint = matched
    if context.get('native_status') != 'current-self-reported' or context.get('native_generation') != context.get('expected_generation'):
        return {'state': 'stale-native', 'context': context, 'context_fingerprint': fingerprint}
    if context.get('user_id') is None:
        return {'state': 'unconfirmed', 'context': context, 'profile': context.get('profile')}
    target_sid = context['session_id']
    active_id = state['active_by_session'].get(target_sid)
    if not active_id and state.get('active'):
        fallback_req = state['requests'].get(state['active'])
        if fallback_req and fallback_req.get('session_id') == target_sid:
            active_id = state['active']
    existing = state['requests'].get(active_id) if active_id else None
    if existing and existing['state'] == 'pending':
        if all(existing[field] == context[field] for field in ('session_id', 'file_key', 'page_id', 'user_id')) and existing['requested_profile'] == profile:
            return {key: value for key, value in existing.items() if key != 'deadline'}
        return {'state': 'busy', 'context_fingerprint': fingerprint}
    current_profile = context.get('profile')
    if (current_profile and current_profile['storage'] == 'local' and not current_profile['needsSetup'] and
            current_profile['declared'] == profile):
        return {'state': 'ok', 'profile': current_profile,
                **{key: context[key] for key in ('session_id', 'file_key', 'page_id')}}
    directory = _fc().state_dir(root)
    active_request = _fc().active_for_file(directory, context['file_key'])
    if ((active_request and active_request['state'] in {'pending', 'claimed'}) or
            _fc().uncertainties_for_file(directory, context['file_key'])):
        return {'state': 'busy', 'context_fingerprint': fingerprint}
    request_id = secrets.token_hex(16)
    request = {'request_id': request_id, **{key: context[key] for key in ('session_id', 'file_key', 'page_id', 'user_id')},
               'requested_profile': profile, 'state': 'pending', 'created_at': now, 'deadline': now + _fc().RELAY_REQUEST_TTL}
    state['requests'][request_id] = request
    state['active_by_session'][target_sid] = request_id
    state['active'] = request_id
    return {key: value for key, value in request.items() if key != 'deadline'}


def relay_command(root, payload):
    if isinstance(payload, dict) and payload.get('action') == 'profile-set':
        _fc().require_work_current(root)
    with _fc().workspace.locked(root):
        with _fc().RELAY_LOCK:
            return _fc()._relay_command_unlocked(root, payload)


def relay_request(root, action, *, profile=None, request_id=None, expected_context=None, file_key=None, session_id=None):
    settings = _fc().config(_fc().workspace.private_dir(root))
    payload = {'action': action}
    if profile is not None:
        payload['profile'] = profile
    if request_id is not None:
        payload['request_id'] = request_id
    if expected_context is not None:
        payload['expected_context'] = expected_context
    if file_key is not None:
        _fc().exact_file_key(file_key)
        payload['file_key'] = file_key
    if session_id is not None:
        payload['session_id'] = session_id
    try:
        reply = _fc().local_endpoint.request(settings['port'], settings['token'], 'POST', _fc().local_endpoint.RELAY_ROUTE,
                                       _fc().workspace.encode(payload), limit=_fc().RELAY_REPLY_LIMIT,
                                       timeout_kind='serverLongPoll' if action == 'profile-set' else 'request')
    except (OSError, _fc()._http_exception()):
        raise _fc().ReadinessError('Control server unavailable; reopen the same Draftmaru plugin') from None
    if reply.status != 200 or len(reply.body) > _fc().RELAY_REPLY_LIMIT:
        raise _fc().ReadinessError('Relay request rejected or oversized; reopen the same Draftmaru plugin')
    value = json.loads(reply.body)
    if not isinstance(value, dict):
        raise _fc().ReadinessError('Malformed relay response')
    return value


def change_query(root, file_key, page_id, *, cursor=None, timeout=0):
    """Query the durable current-page change feed; a missing cursor starts at its head."""
    _fc().scope(file_key, page_id, '0' * 64)
    root = _fc().workspace.private_dir(root)
    def live_context():
        key = (str(root.resolve()),file_key,page_id)
        with _fc().CHANGE_CLIENTS_LOCK:
            observed = _fc().CHANGE_CLIENTS.get(key)
        if observed:
            current, runtime, seen = observed
            online = time.time() - seen <= _fc().RELAY_TTL and _fc().loaded_native_matches(_fc().workspace.current(root, repair=False), runtime)
            return current, online
        return None, False
    return change_journal.query(_fc().state_dir(root) / 'changes.json', file_key, page_id, cursor, timeout,
                                status_provider=live_context)


def change_request(root, file_key, page_id, *, cursor=None, timeout=0):
    settings = _fc().config(_fc().workspace.private_dir(root))
    payload = {'file_key': file_key, 'page_id': page_id, 'timeout': timeout}
    if cursor is not None:
        payload['cursor'] = cursor
    try:
        reply = _fc().local_endpoint.request(settings['port'], settings['token'], 'POST', _fc().local_endpoint.CHANGES_ROUTE,
                                       _fc().workspace.encode(payload), limit=_fc().CHANGE_REPLY_LIMIT,
                                       timeout=_fc().local_endpoint.timeout_seconds('longPollSlack') + timeout)
    except (OSError, _fc()._http_exception()):
        raise _fc().ReadinessError('Control server unavailable; reopen the same Draftmaru plugin') from None
    if reply.status != 200 or len(reply.body) > _fc().CHANGE_REPLY_LIMIT:
        raise _fc().ReadinessError('Change query rejected or oversized; reopen the same Draftmaru plugin')
    value = json.loads(reply.body)
    if not isinstance(value, dict):
        raise _fc().ReadinessError('Malformed change query response')
    return value


def loaded_native_matches(catalogue, observed):
    expected = catalogue.get('runtime')
    return (isinstance(expected, dict) and expected == observed and expected.get('version') == _fc().LOADED_VERSION
            and expected.get('implementation') == _fc()._loaded_native_implementation()
            and expected.get('generation') == catalogue['generation'])


def native_state(root, *, session_id=None, file_key=None, page_id=None):
    catalogue = _fc().workspace.current(_fc().workspace.private_dir(root), repair=False)
    expected = catalogue.get('runtime')
    root_key = str(Path(root).resolve())
    client = _fc()._native_client(root_key, session_id=session_id, file_key=file_key, page_id=page_id)
    if file_key is not None:
        with _fc().NATIVE_SESSIONS_LOCK:
            entry = _fc().NATIVE_SESSIONS.get((root_key, client.get('session_id'))) if client else None
            entry = dict(entry) if isinstance(entry, dict) else None
        if not entry or entry['file_key'] != file_key or (page_id is not None and entry['page_id'] != page_id):
            client = None
    observed = client['runtime'] if client and time.time() - client['seen_at'] <= _fc().RELAY_TTL else None
    current = _fc().loaded_native_matches(catalogue, observed)
    if not current and session_id is None and file_key is None:
        # The panel of another open file can be the old one and poll last. Work in a file asks for that file again.
        with _fc().NATIVE_SESSIONS_LOCK:
            others = [session for key, session in _fc().NATIVE_SESSIONS if key == root_key]
        for state in (_fc().native_state(root, session_id=session) for session in others):
            if state['native_status'] == 'current-self-reported':
                return state
    return {'expected_native': expected, 'observed_native': observed,
            'native_status': 'current-self-reported' if current else 'unverified',
            'native_action': None if current else 'Reopen the SAME registered Draftmaru plugin; then wait for its authenticated poll.'}


def readiness(root=None, *, file_key=None, page_id=None):
    return {'schema': _fc().SCHEMA, 'protocol': _fc().READINESS_PROTOCOL, 'version': _fc().LOADED_VERSION,
            **(_fc().native_state(root, file_key=file_key, page_id=page_id) if root is not None else {'expected_native': None, 'observed_native': None, 'native_status': 'unverified', 'native_action': 'Reopen the SAME registered Draftmaru plugin; then wait for its authenticated poll.'}),
            'implementation': _fc()._loaded_implementation(),
            'operations': {kind: sorted(operations) for kind, operations in _fc().OPERATIONS.items()}}


def disconnect(root, payload):
    """Explicitly evict a closing panel session so disconnected checks observe 0 live sessions promptly."""
    if not isinstance(payload, dict) or set(payload) - {'session_id', 'file_key'} or 'session_id' not in payload:
        raise ValueError('Explicit session_id required for disconnect')
    sid = _fc().identity(payload['session_id'], 'plugin session')
    fkey = payload.get('file_key')
    if fkey is not None and (not isinstance(fkey, str) or not _fc().FILE_KEY.fullmatch(fkey)):
        raise ValueError('Invalid file_key')
    root_key = _fc()._relay_key(root)
    removed = False
    with _fc().NATIVE_SESSIONS_LOCK:
        entry = _fc().NATIVE_SESSIONS.get((root_key, sid))
        if entry is not None and (fkey is None or entry.get('file_key') == fkey):
            _fc().NATIVE_SESSIONS.pop((root_key, sid), None)
            removed = True
        latest = _fc().NATIVE_CLIENTS.get(root_key)
        if latest and latest.get('session_id') == sid:
            _fc().NATIVE_CLIENTS.pop(root_key, None)
            removed = True
    state = _fc().RELAY_STATES.get(root_key)
    if isinstance(state, dict):
        sessions = state.get('sessions')
        if isinstance(sessions, dict):
            removed = bool(sessions.pop(sid, None)) or removed
        ctx = state.get('context')
        if isinstance(ctx, dict) and ctx.get('session_id') == sid:
            state['context'] = None
    with _fc().POLL_HOLDS_LOCK:
        for hold_id, held_sid in list(_fc().POLL_HOLD_SESSIONS.items()):
            if held_sid == sid:
                ev = _fc().POLL_HOLDS.get(hold_id)
                if ev is not None:
                    ev.set()
    return {'disconnected': True, 'session_id': sid, 'removed': removed}


def accept_stop(server, payload):
    """Agree to stop only when no operation waits or runs. From then on the server takes no new work."""
    if payload:
        raise ValueError('Exact empty stop object required')
    root = server.workspace
    now = time.time()
    with _fc().workspace.locked(root):
        with _fc().DYNAMIC_PLANS_LOCK:
            plans = [plan for plan in _fc().DYNAMIC_PLANS.get(str(Path(root).resolve()), {}).values()
                     if plan['state'] in {'pending', 'claimed'} and now < plan['deadline']]
            running = len(plans) + len(_fc()._peek_active_operations(root))
            if not running:
                _fc().STOPPING.add(_fc()._relay_key(root))
    return {'stopping': not running, 'running_operations': running}


@contextlib.contextmanager
def server_lock(root):
    """True when no server of this workspace runs. A server holds this lock until its process ends."""
    try:
        fd = os.open(root / '.control/server.lock', os.O_RDWR | os.O_NOFOLLOW)
    except FileNotFoundError:
        yield True
        return
    with os.fdopen(fd, 'r+b') as lock:
        try:
            _fc().workspace.fcntl.flock(lock, _fc().workspace.fcntl.LOCK_EX | _fc().workspace.fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def stop_server(root):
    """Ask the workspace's server to stop, and wait until it is gone. The workspace and its files stay."""
    local_endpoint = _fc().local_endpoint
    settings = _fc().config(root)
    with server_lock(root) as free:  # The port can belong to another program, so the lock decides.
        if free:
            return {'state': 'not-running', 'port': settings['port']}
    listener, _ = local_endpoint.probe_port_listener(settings['port'], settings['token'])
    if listener in ('none', 'foreign-or-unauthorized'):
        raise _fc().ControlDiagnostic('The server runs but does not answer. Try again in a few seconds. If it stays like this, stop it with '
                                      'Ctrl+C in the terminal where it runs.')
    reply = local_endpoint.post_json(settings['port'], settings['token'], local_endpoint.STOP_ROUTE, {}, limit=local_endpoint.READINESS_LIMIT)
    if reply.status != 200:
        raise _fc().ControlDiagnostic('The server on this port cannot be stopped from here. It is an older version or belongs to another '
                                      'workspace. Stop it with Ctrl+C in the terminal where it runs.')
    value = json.loads(reply.body)
    if not value['stopping']:
        return {'state': 'busy', 'port': settings['port'], 'running_operations': value['running_operations']}
    end = time.monotonic() + STOP_SECONDS
    while time.monotonic() < end:
        with server_lock(root) as free:
            if free:
                return {'state': 'stopped', 'port': settings['port']}
        time.sleep(0.1)
    raise _fc().ControlDiagnostic('The server agreed to stop but still runs. Check it with setup-status.')
