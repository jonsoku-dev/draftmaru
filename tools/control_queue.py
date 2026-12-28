"""Readiness checks, operation queue slots, active index recovery, and metrics hooks."""
import json
from pathlib import Path
import re
import secrets
import time
import hmac
import graph_document
import relay_view
import runtime_limits
import schema_ids

def _fc():
    import figma_control  # registers itself under this name even when it runs as the command
    return figma_control


def require_ready(root, key, operation, file_key, page_id, revision, *, focus_page=False, viewer_options=None):
    root = _fc().workspace.private_dir(root)
    task_request = {'key': key, 'operation': operation, 'file_key': file_key,
                    'page_id': page_id, 'revision': revision, 'focus_page': focus_page}
    if operation in relay_view.OPERATIONS | _fc().CAROUSEL_OPERATIONS:
        task_request['viewer_options'] = checked(_fc().operation_options, operation, viewer_options or {})
    row = _fc().task(root, task_request)
    _fc().require_scope_ready(root, file_key, page_id, focus_page=focus_page, kind=row['kind'], operation=operation)


def require_scope_ready(root, file_key, page_id, *, focus_page=False, kind=None, operation=None):
    scope(file_key, page_id, '0' * 64)
    settings = _fc().config(_fc().workspace.private_dir(root))
    repair = '; restart only this workspace\'s existing serve command using the current installed plugin root'
    try:
        reply = _fc().local_endpoint.request(settings['port'], settings['token'], 'POST', _fc().local_endpoint.READINESS_ROUTE,
                                       _fc().workspace.encode({'file_key': file_key, 'page_id': page_id, 'focus_page': focus_page}), limit=_fc().MAX_READINESS)
        if reply.status != 200:
            raise _fc().ReadinessError(f'Control readiness rejected (HTTP {reply.status})' + repair)
        length = reply.content_length
        if length is not None and (not re.fullmatch(r'[0-9]{1,9}', length) or int(length) > _fc().MAX_READINESS):
            raise _fc().ReadinessError('Control readiness response is oversized or malformed' + repair)
        raw = reply.body
        if len(raw) > _fc().MAX_READINESS:
            raise _fc().ReadinessError('Control readiness response is oversized' + repair)
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError):
            raise _fc().ReadinessError('Control readiness response is malformed' + repair) from None
        expected = _fc().readiness()
        if not isinstance(value, dict) or set(value) != set(expected):
            raise _fc().ReadinessError('Control readiness response has an unsupported format' + repair)
        if any(value[field] != expected[field] for field in ('schema', 'protocol', 'version', 'implementation')):
            raise _fc().ReadinessError('Control server loaded version or implementation differs from this CLI' + repair)
        capabilities = value['operations']
        if (not isinstance(capabilities, dict) or not all(isinstance(kind, str) and isinstance(operations, list)
                and all(isinstance(item, str) for item in operations) for kind, operations in capabilities.items())):
            raise _fc().ReadinessError('Control readiness capabilities are malformed' + repair)
        if operation is not None and operation not in capabilities.get(kind, []):
            raise _fc().ReadinessError('Control server does not support the requested task kind and operation' + repair)
        if (value.get('native_status') != 'current-self-reported' or
                not value.get('expected_native') or value['expected_native'] != value.get('observed_native') or
                value['expected_native'] != _fc().workspace.current(root, repair=False).get('runtime')):
            expected_native = _fc().workspace.current(root, repair=False).get('runtime') or {}
            observed = value.get('observed_native')
            def generation(runtime):
                value = runtime.get('generation') if isinstance(runtime, dict) else None
                return value if isinstance(value, str) and re.fullmatch('[0-9a-f]{32}', value) else 'unknown'
            raise _fc().ReadinessError('Native plugin runtime is stale or unknown; reopen the SAME registered Draftmaru plugin'
                                 f' (server=online, expected={generation(expected_native)}, observed={generation(observed)}). '
                                 'Repeat the startup check and read before applying.')
    except ConnectionRefusedError:
        raise _fc().ReadinessError('Control server is not running' + repair) from None
    except TimeoutError:
        raise _fc().ReadinessError('Control readiness timed out' + repair) from None
    except (OSError, _fc()._http_exception()):
        raise _fc().ReadinessError('Control readiness connection failed' + repair) from None


def config(root):
    if not (root / 'control.json').expanduser().exists():
        raise _fc().ControlDiagnostic('Control is not enabled in this workspace. figma_control.py setup-status --workspace WORKSPACE names the next step.')
    value = _fc().workspace.read(root / 'control.json', private=True, limit=4096)
    if set(value) != {'schema', 'port', 'token'} or value['schema'] != _fc().SCHEMA or not re.fullmatch(r'[a-f0-9]{64}', str(value['token'])):
        raise ValueError('Invalid private control configuration')
    _fc().workspace.checked_port(value['port'])
    return value


# The claim, the phases and an error of the plugin are added to the file later. JSON writes one character in up to six bytes.
ANSWER_ROOM = 2048 + 6 * runtime_limits.LIMITS['control']['maxErrorChars']


def state_dir(root):
    directory = _fc().workspace.private_dir(root / '.control', create=True)
    for name in ('requests', 'receipts', 'readbacks'):
        _fc().workspace.private_dir(directory / name, create=True)
    return directory


identity = _fc().local_endpoint.identity


def checked(check, *values):
    """Run a check of command arguments and show its reason. Such a reason never contains the value."""
    try:
        return check(*values)
    except ValueError as error:
        raise _fc().ControlDiagnostic(str(error)) from None


def scope(file_key, page_id, revision):
    checked(_fc().local_endpoint.scope, file_key, page_id, revision)


def exact_file_key(value):
    checked(_fc().local_endpoint.exact_file_key, value)


def handoff_request_signature(root, request):
    fields = ('id', 'key', 'operation', 'file_key', 'page_id', 'revision', 'handoff_manifest_sha256')
    pins = {key: request[key] for key in fields}
    return _fc().workspace.sign_catalogue(root, {'handoff_request': pins})['signature']


def task(root, request):
    catalogue = _fc().workspace.current(root, repair=False)
    matches = [row for row in catalogue['tasks'] if row['key'] == request['key']]
    if len(matches) != 1 or matches[0]['revision'] != request['revision']:
        reason = 'Missing prepared task key' if not matches else 'Prepared task revision mismatch'
        raise _fc().ControlDiagnostic(reason + '. Run figma_workspace.py list --workspace WORKSPACE, '
            'compare the supplied --expected-revision with the listed revision and scope in Codex. '
            'Use --replace-expected only for an approved replacement. Do not retry a write blindly.')
    row = matches[0]
    if request['operation'] not in _fc().OPERATIONS.get(row['kind'], set()):
        raise _fc().ControlDiagnostic('Operation is not admitted for this task kind')
    if 'fresh' in request and (not isinstance(request['fresh'], bool) or request['fresh'] and request['operation'] != 'import'):
        raise ValueError('Fresh import flag is invalid for this operation')
    selection = request.get('selection')
    if selection is not None and (request['operation'] != 'apply' or not isinstance(selection, dict)
            or row['kind'] != 'sync'
            or set(selection) != {'protocol', 'plan_sha256', 'selected_ids'} or selection.get('protocol') != 2
            or not isinstance(selection.get('plan_sha256'), str) or not re.fullmatch(r'[a-f0-9]{64}', selection['plan_sha256'])
            or not isinstance(selection.get('selected_ids'), list) or not 0 < len(selection['selected_ids']) <= 500
            or len(set(selection['selected_ids'])) != len(selection['selected_ids'])
            or any(not isinstance(item, str) or not re.fullmatch(r'[^\x00-\x1f]{1,240}', item) for item in selection['selected_ids'])):
        raise _fc().ControlDiagnostic('Partial apply selection is malformed, or the task is not a sync task')
    if request['operation'] in relay_view.OPERATIONS | _fc().CAROUSEL_OPERATIONS:
        if request.get('viewer_options') != _fc().operation_options(request['operation'], request.get('viewer_options', {})):
            raise ValueError('Viewer options are malformed')
    elif request.get('viewer_options') is not None:
        raise ValueError('Viewer options are not admitted for this operation')
    for field, argument in (('fileKey', 'file_key'), ('pageId', 'page_id')):
        if row.get(field) is not None and row[field] != request[argument]:
            raise _fc().ControlDiagnostic('Prepared task scope differs from command scope. Compare signed ' + field +
                                    ' with figma_control.py context in the selected tab before writing.')
    if 'handoff_manifest_sha256' in request and (
            not isinstance(request['handoff_manifest_sha256'], str)
            or not re.fullmatch(r'[a-f0-9]{64}', request['handoff_manifest_sha256'])
            or (request['operation'], request.get('viewer_options')) != ('selection-info', {'include_text': False})
            or (row['kind'], row.get('fileKey'), row.get('pageId')) != ('discover', request['file_key'], request['page_id'])):
        raise _fc().ControlDiagnostic('Handoff requires a manifest SHA-256 and a selected-node read on an exact prepared file and page')
    if 'handoff_manifest_sha256' in request and not hmac.compare_digest(
            str(request.get('handoff_request_signature', '')), _fc().handoff_request_signature(root, request)):
        raise ValueError('Handoff request signature mismatch')
    if not isinstance(request.get('focus_page', False), bool):
        raise ValueError('Page focus must be an explicit boolean')
    if request.get('focus_page') and (row.get('fileKey') != request['file_key'] or row.get('pageId') != request['page_id']):
        raise _fc().ControlDiagnostic('Page focus requires exact signed task file and page pins')
    try:
        bundle = _fc().workspace.task_artifacts(root, row)
    except _fc().workspace.StaleTaskInputsError as err:
        raise _fc().ControlDiagnostic(str(err)) from None
    if request['operation'] == 'sync':
        # The compiler seals this capability into the generated import UI.
        if not (bundle / 'code.js').read_text(encoding='utf-8').startswith('const LOCAL_SYNC = '):
            raise _fc().ControlDiagnostic('Import task has no paired app sync capability')
    return row


def save(directory, request):
    if request['state'] == 'uncertain' and request['operation'] not in _fc().READ_ONLY_OPERATIONS:
        pending = _fc().uncertainties(directory)
        pending['operations'][request['id']] = request.copy()
        _fc().workspace.atomic(directory / 'uncertainty.json', _fc().workspace.encode(pending))
    _fc().workspace.atomic(directory / 'requests' / (request['id'] + '.json'), _fc().workspace.encode(request))
    if request['state'] in _fc().TERMINAL:
        _fc().workspace.atomic(directory / 'receipts' / (request['id'] + '.json'), _fc().workspace.encode(request))


def uncertainties(directory, *, persist=True):
    path = directory / 'uncertainty.json'
    if path.exists():
        pending = _fc().workspace.read(path, private=True, limit=1_000_000)
        if pending.get('schema') != _fc().SCHEMA or not isinstance(pending.get('operations'), dict):
            raise ValueError('Invalid private uncertainty marker')
        return pending
    # Upgrade existing queues without losing uncertainty hidden by a later read.
    operations = {}
    for path in (directory / 'requests').glob('*.json'):
        request = _fc().workspace.read(path, private=True, limit=_fc().workspace.MAX_REQUEST)
        if request.get('state') == 'uncertain' and request.get('operation') not in _fc().READ_ONLY_OPERATIONS:
            operations[request['id']] = request
    pending = {'schema': _fc().SCHEMA, 'operations': operations}
    if persist:
        _fc().workspace.atomic(directory / 'uncertainty.json', _fc().workspace.encode(pending))
    return pending


def uncertainties_for_file(directory, file_key):
    return {
        op_id: op for op_id, op in _fc().uncertainties(directory)['operations'].items()
        if op.get('file_key') in {None, file_key}
    }


def _asset_find_recovery(root, request, row, data, original):
    """Reconcile only the published-key observations pinned by the original find."""
    if (root is None or request['operation'] != 'read' or request.get('error')
            or original.get('operation') != 'apply' or original.get('state') != 'uncertain'
            or any(request[field] != original.get(field) for field in ('key', 'revision', 'file_key', 'page_id'))):
        return False
    scope = (request['file_key'], request['page_id'])
    if (row['kind'] != 'native-edit' or (row.get('fileKey'), row.get('pageId')) != scope
            or (data.get('fileKey'), data.get('pageId')) != scope or data.get('mode') != 'find'
            or set(data) != {'schema', 'fileKey', 'pageId', 'mode', 'plan_sha256', 'native_edit', 'items'}):
        return False
    history = _fc().journal_history(original)
    if (history['phase'] != 'uncertain' or not any(event['phase'] == 'native-started' for event in history['phases'])
            or _fc().journal_history(request)['phase'] != 'native-started'):
        return False

    from asset_place import NODE_ID, validate_place
    from graph_document import decode_json

    try:
        # The result has already admitted this exact task through the signed current catalogue.
        try:
            bundle = _fc().workspace.task_artifacts(root, row)
        except _fc().workspace.StaleTaskInputsError as err:
            raise _fc().ControlDiagnostic(str(err)) from None
        raw = _fc().workspace.regular(bundle / 'native-edit-plan.json', private=True, limit=128_000).read_bytes()
        plan_sha = _fc().workspace.digest(raw)
        native = data['native_edit']
        if (plan_sha != row.get('input_pins', {}).get('--plan') or data['plan_sha256'] != plan_sha
                or not isinstance(native, dict) or set(native) != {'plan_sha256', 'applied', 'operation'}
                or (native['plan_sha256'], native['operation']) != (plan_sha, 'read') or native['applied'] is not False):
            return False
        plan = decode_json(raw)
        if (not isinstance(plan, dict) or set(plan) != {'schema', 'file_key', 'page_id', 'asset_exchange'}
                or plan['schema'] != schema_ids.ID['nativeEditPlan'] or (plan['file_key'], plan['page_id']) != scope):
            return False
        exchange = validate_place(plan['asset_exchange'])
    except (OSError, ValueError, RecursionError):
        return False
    items, observed = exchange['items'], data['items']
    if exchange['mode'] != 'find' or not isinstance(observed, list) or len(items) != len(observed):
        return False
    for item, found in zip(items, observed):
        if ('key' not in item or not isinstance(found, dict)
                or set(found) != {'id', 'status', 'stage', 'node_id', 'sources'}
                or (found['id'], found['status'], found['stage']) != (item['id'], 'ok', 'find')
                or not isinstance(found['node_id'], str) or not NODE_ID.fullmatch(found['node_id'])):
            return False
        sources = found['sources']
        if not isinstance(sources, list) or len(sources) != 1 or not isinstance(sources[0], dict):
            return False
        source = sources[0]
        if ((source.get('kind'), source.get('key'), source.get('node_id'))
                != (item['kind'], item['key'], found['node_id']) or source.get('imported') is not False
                or source.get('library_scope') not in ('local', 'published')
                or any(source.get(field) for field in ('error', 'partial', 'truncated', 'variants_truncated'))):
            return False
    return True


def same_tab_restarted(old, new):
    """A plugin names its Figma tab at the end of its session. One tab runs one plugin, so the older session has ended."""
    tabs = [re.search(r'-tab[0-9]+$', value or '') for value in (old, new)]
    return old != new and all(tabs) and tabs[0].group() == tabs[1].group()


def recovery_task_matches(request, row, original):
    scope = (request['file_key'], request['page_id'])
    return (request['operation'] == 'read' and scope == (original.get('file_key'), original.get('page_id'))
            and ((request['key'], request['revision']) == (original.get('key'), original.get('revision'))
                 or (row['kind'] == 'discover' and (row.get('fileKey'), row.get('pageId')) == scope)))


def recovery_read(request, row, data, original, *, root=None):
    """A signed read of the original scope can reconcile an uncertain operation."""
    if data.get('schema') == schema_ids.ID['assetReadback']:
        return _fc()._asset_find_recovery(root, request, row, data, original)
    if not _fc().recovery_task_matches(request, row, original):
        return False
    if (str(original.get('operation')).startswith('dynamic-plan:') and original.get('session_id') != request.get('session_id')
            and not same_tab_restarted(original.get('session_id'), request.get('session_id'))
            and time.time() < (original.get('expires_at') or 0)):
        return False  # the window that took the batch can still be drawing it
    same_task = (request['key'], request['revision']) == (original.get('key'), original.get('revision'))
    if data.get('error') or data.get('status') not in (None, 'ok', 'success') or data.get('rollback_conflicts'):
        return False
    if data.get('schema') == schema_ids.ID['webScreenDiscovery']:
        edit, web = data.get('native_edit'), data.get('web_design')
        if not (same_task and row['kind'] == 'native-edit' and isinstance(edit, dict)
                and isinstance(web, dict) and data.get('readback_scope') == 'screens'
                and data.get('fileKey') == original['file_key'] and data.get('pageId') == original['page_id']
                and edit.get('operation') == 'read' and edit.get('applied') is False
                and isinstance(edit.get('plan_sha256'), str)
                and edit['plan_sha256'] == row.get('input_pins', {}).get('--plan')
                and isinstance(web.get('graph_sha256'), str) and data.get('graph_sha256') == web['graph_sha256']
                and isinstance(data.get('nodes'), list) and isinstance(web.get('screens'), list)
                and web['screens']):
            return False
        return all(isinstance(screen, dict) and screen.get('status') in ('current', 'missing')
                   and (screen['status'] == 'missing' or bool(screen.get('frame_id'))) for screen in web['screens'])
    if data.get('schema') == schema_ids.ID['graphNativeDiscovery']:
        return (row['kind'] == 'discover' and data.get('fileKey') == original['file_key'] and data.get('pageId') == original['page_id']
                and isinstance(data.get('allowed_page_ids'), list) and original['page_id'] in data['allowed_page_ids']
                and all(isinstance(data.get(key), list) for key in ('nodes', 'variables', 'collections')))
    if data.get('schema') == schema_ids.ID['graphTokenReadback']:
        return (row['kind'] == 'sync' and data.get('operation') == 'inspect' and data.get('file_key') == original['file_key']
                and data.get('page_id') == original['page_id'] and all(isinstance(data.get(key), list) for key in ('tokens', 'components')))
    return (row['kind'] == 'import' and data.get('format') == schema_ids.ID['readback'] and data.get('evidence') == 'observed-plugin-api-readback'
            and data.get('fileKey') == original['file_key'] and isinstance(data.get('pages'), list)
            and any(isinstance(page, dict) and page.get('id') == original['page_id'] for page in data['pages'])
            and all(isinstance(data.get(key), list) for key in ('variables', 'collections')))


LIFECYCLE_FIELDS = _fc().local_endpoint.LIFECYCLE_FIELDS
PHASES = _fc().local_endpoint.PHASES
lifecycle_present = _fc().local_endpoint.lifecycle_present
validate_lifecycle = _fc().local_endpoint.validate_lifecycle


def record_phase(request, phase):
    if phase not in PHASES:
        raise ValueError('Invalid operation lifecycle')
    if not lifecycle_present(request):
        request['lifecycle_version'] = 1
        request['operation_id'] = request['id']
        request['phase_events'] = []
        request['recovery_of'] = None
    else:
        validate_lifecycle(request)
    request['phase_events'].append({'phase': phase, 'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'source': 'server'})


def journal_history(request):
    """Safe history lookup. Legacy requests stay unknown instead of inventing phases."""
    if not isinstance(request, dict):
        raise ValueError('Invalid operation journal')
    identity = request.get('id')
    if not isinstance(identity, str) or not re.fullmatch(r'[a-f0-9]{32}', identity):
        identity = None
    if not lifecycle_present(request):
        return {'operation_id': identity, 'classification': 'legacy', 'phase': 'unknown', 'phases': []}
    try:
        validate_lifecycle(request)
    except ValueError:
        return {'operation_id': None, 'classification': 'unknown', 'phase': 'unknown', 'phases': []}
    phases = [{'phase': event['phase'], 'time': event['time']} for event in request['phase_events']]
    return {'operation_id': request['operation_id'], 'classification': 'recorded', 'phase': phases[-1]['phase'] if phases else 'unknown', 'phases': phases}


def conflict_detail(readback):
    """Explicit conflict lookup. It does not overwrite the observed value or offer a rerun."""
    if not isinstance(readback, dict):
        raise ValueError('Invalid conflict detail')
    native = readback.get('native_edit')
    if not isinstance(native, dict):
        raise ValueError('Invalid conflict detail')
    plan = native.get('plan_sha256')
    conflicts = readback.get('rollback_conflicts')
    operations = native.get('operations')
    if not isinstance(plan, str) or not re.fullmatch(r'[a-f0-9]{64}', plan) or not isinstance(conflicts, list) or not conflicts or not isinstance(operations, list):
        raise ValueError('Invalid conflict detail')
    rows = []
    for conflict in conflicts:
        if not isinstance(conflict, dict):
            raise ValueError('Invalid conflict detail')
        target = conflict.get('node_id') or conflict.get('variable_id')
        if not isinstance(target, str) or not target:
            raise ValueError('Invalid conflict detail')
        match = None
        for operation in operations:
            if not isinstance(operation, dict):
                continue
            same_target = (conflict.get('node_id') and operation.get('node_id') == conflict.get('node_id')) or (conflict.get('variable_id') and operation.get('variable_id') == conflict.get('variable_id'))
            same_field = 'field' not in conflict or operation.get('field') == conflict.get('field')
            if same_target and same_field:
                match = operation
                break
        if match is None:
            raise ValueError('Invalid conflict detail')

        def take(key):
            if key in conflict:
                return conflict[key]
            if key in match:
                return match[key]
            raise ValueError('Invalid conflict detail')

        field = take('field')
        before = take('before')
        after = take('after')
        observed = take('observed')
        reason = conflict.get('reason')
        if not isinstance(field, str) or not field or not isinstance(reason, str) or not reason or conflict.get('plan_sha256') not in (None, plan):
            raise ValueError('Invalid conflict detail')
        rows.append({'target': target, 'field': field, 'before': graph_document.clone_json(before), 'after': graph_document.clone_json(after), 'observed': graph_document.clone_json(observed), 'rollback': reason, 'plan_sha256': plan})
    return {'plan_sha256': plan, 'actions': ['save-evidence', 'read-scope'], 'conflicts': rows}


def _peek_active_operations(root):
    """Strictly read-only listing of non-terminal operations across files without creating files."""
    directory = Path(root) / '.control'
    try:
        _, by_file, mode = _fc()._load_active_index(directory)
        extra = _fc()._displaced_ids(directory, set(by_file.values()), mode) if mode in ('held', 'draining') else []
    except (OSError, ValueError):
        return []
    now = time.time()
    rows = []
    for file_key, oid in by_file.items():
        try:
            req = _fc()._read_slot(directory, file_key, oid)
        except (OSError, ValueError):
            continue
        if req['state'] not in _fc().TERMINAL and req['deadline'] > now:
            rows.append(req)
    for oid in extra:
        if not isinstance(oid, str) or not re.fullmatch(r'[a-f0-9]{32}', oid):
            continue
        try:
            req = _fc()._read_request(directory, oid)
        except (OSError, ValueError):
            continue
        if req.get('state') in ('pending', 'claimed') and now < req.get('deadline', 0):
            rows.append(req)
    rows.sort(key=lambda item: item.get('created_at', 0))
    return rows


def _peek_active_and_uncertain(root):
    """Strictly read-only inspection of active and uncertain state without creating files."""
    directory = Path(root) / '.control'
    if not directory.is_dir():
        return None, 0
    uncertain_count = 0
    uncertain_path = directory / 'uncertainty.json'
    if uncertain_path.is_file() and not uncertain_path.is_symlink():
        try:
            data = _fc().workspace.read(uncertain_path, private=True, limit=1_000_000)
            if isinstance(data.get('operations'), dict):
                uncertain_count = len(data['operations'])
        except (OSError, ValueError):
            pass
    rows = _fc()._peek_active_operations(root)
    return (rows[0] if rows else None), uncertain_count


def _live_metrics_state(root):
    """Compute headless plugin/operation health without mutating workspace files."""
    key = str(Path(root).resolve())
    now = time.time()
    client = _fc()._native_client(key)
    seen_at = client.get('seen_at') if isinstance(client, dict) else None
    last_seen_age = round(max(0.0, now - seen_at), 3) if isinstance(seen_at, (int, float)) else -1.0
    plugin_online = bool(isinstance(seen_at, (int, float)) and now - seen_at <= _fc().RELAY_TTL)
    runtime_status = 'offline'
    runtime_current = False
    if plugin_online:
        try:
            native = _fc().native_state(root)
            runtime_status = native.get('native_status') or 'unverified'
            runtime_current = runtime_status == 'current-self-reported'
        except (OSError, ValueError):
            runtime_status = 'unverified'
    active_req, uncertain_count = _fc()._peek_active_and_uncertain(root)
    active_state = 'idle'
    active_age = 0.0
    if isinstance(active_req, dict) and active_req.get('state') not in _fc().TERMINAL:
        active_state = str(active_req.get('state') or 'pending')
        created = active_req.get('created_at')
        if isinstance(created, (int, float)):
            active_age = round(max(0.0, now - created), 3)
    with _fc().RELAY_LOCK:
        relay_state = _fc().RELAY_STATES.get(key) or {}
        live_sessions = _fc()._live_relay_sessions(relay_state, now, _fc()._running_plans(key)) if relay_state else []
    profile_needs_setup = any(
        isinstance(ctx.get('profile'), dict) and ctx['profile'].get('needsSetup') is True
        for ctx in live_sessions
    )
    return {
        'plugin_online': plugin_online,
        'plugin_last_seen_age_seconds': last_seen_age,
        'runtime_status': runtime_status,
        'plugin_runtime_current': runtime_current,
        'active_operation_state': active_state,
        'active_operation_age_seconds': active_age,
        'uncertain_operations': uncertain_count,
        'profile_needs_setup': profile_needs_setup,
    }


def _collect_live_gauges(root):
    MetricSample = _fc()._lazy_module('MetricSample')
    state = _fc()._live_metrics_state(root)
    return [MetricSample(name='draftmaru_' + name, kind='gauge', value=float(state[name]), labels=labels, source='operations')
            for name, labels in (('plugin_online', {'runtime_status': state['runtime_status']}),
                                 ('plugin_last_seen_age_seconds', {}),
                                 ('plugin_runtime_current', {}),
                                 ('active_operation_age_seconds', {'state': state['active_operation_state']}),
                                 ('uncertain_operations', {}),
                                 ('profile_needs_setup', {}))]


def get_metrics_hub(root, *, start_workers=True):
    key = str(Path(root).resolve())
    with _fc().METRICS_HUBS_LOCK:
        hub = _fc().METRICS_HUBS.get(key)
        if hub is None:
            hub = _fc()._lazy_module('metrics').MetricsHub(key, start_workers=start_workers)
            hub.register_gauge_collector(lambda: _fc()._collect_live_gauges(key))
            _fc().METRICS_HUBS[key] = hub
        return hub


def _record_metrics_source(root, source_id, payload):
    try:
        hub = _fc().get_metrics_hub(root, start_workers=True)
        if hub.source_enabled(source_id):
            hub.record_source(source_id, payload)
    except Exception:
        pass


def _record_operation_terminal(root, request, *, task_kind='unknown', readback_bytes=None, route='normal', readback=None):
    try:
        hub = _fc().get_metrics_hub(root, start_workers=True)
        _fc()._lazy_module('metrics_retouch').record_receipt(hub, request, readback)
        if not hub.source_enabled('operations'):
            return
        created = request.get('created_at')
        claimed = request.get('claimed_at')
        completed = request.get('completed_at')
        queue_ms = (claimed - created) * 1000.0 if isinstance(created, (int, float)) and isinstance(claimed, (int, float)) else None
        plugin_ms = (completed - claimed) * 1000.0 if isinstance(claimed, (int, float)) and isinstance(completed, (int, float)) else None
        e2e_ms = (completed - created) * 1000.0 if isinstance(created, (int, float)) and isinstance(completed, (int, float)) else None
        known_secrets = ()
        if readback is not None:
            try:
                known_secrets = (_fc().config(Path(root))['token'], request.get('claim_id'), request.get('session_id'))
            except (OSError, ValueError):
                readback = None
        context = {
            'file_key': request.get('file_key'),
            'page_id': request.get('page_id'),
            'readback': readback,
            'secrets': known_secrets,
        }
        hub.record_source('operations', {
            'event': 'operation_terminal',
            'task_kind': task_kind,
            'operation': request.get('operation', 'unknown'),
            'state': request.get('state', 'unknown'),
            'queue_ms': queue_ms,
            'plugin_ms': plugin_ms,
            'e2e_ms': e2e_ms,
            'readback_bytes': readback_bytes,
            'route': route,
            'file_key': request.get('file_key'),
            'page_id': request.get('page_id'),
            'task_key': request.get('key'),
        }, local_context=context)
    except Exception:
        pass


UNANSWERED = ('Figma took the task and has not answered in time. macOS almost stops Figma while the screen is locked or other windows cover it. '
              'Unlock the screen, show the Figma window and wait until Draftmaru has finished. A late answer of a write still counts: '
              'figma_control.py status --workspace WORKSPACE --id ID shows it.')


def _expire_if_due(directory, request):
    if request and request['state'] not in _fc().TERMINAL and time.time() >= request['deadline']:
        request.update(state='uncertain' if request['state'] == 'claimed' else 'expired', completed_at=time.time())
        if request['state'] == 'uncertain':
            request['error'] = UNANSWERED
            if lifecycle_present(request):
                _fc().record_phase(request, 'uncertain')
        _fc().save(directory, request)
        _fc()._record_operation_terminal(directory.parent, request, task_kind='unknown')
    return request


def _read_request(directory, oid):
    req = _fc().workspace.read(directory / 'requests' / (oid + '.json'), private=True, limit=_fc().workspace.MAX_REQUEST)
    if not isinstance(req, dict) or req.get('id') != oid:
        raise ValueError('Invalid operation record')
    return req


def _read_slot(directory, file_key, oid):
    req = _fc()._read_request(directory, oid)
    if req.get('file_key') != file_key:
        raise ValueError('Operation pointer does not match the request')
    if not isinstance(req.get('state'), str):
        raise ValueError('Invalid active operation state')
    if req['state'] not in _fc().TERMINAL and (
            req.get('state') not in ('pending', 'claimed') or not isinstance(req.get('deadline'), (int, float))):
        raise ValueError('Invalid active operation state')
    return req


def _load_active_index(directory):
    path = directory / 'active.json'
    if not path.exists():
        return None, {}, False
    pointer = _fc().workspace.read(path, private=True, limit=_fc().ACTIVE_MAP_BYTES)
    if not isinstance(pointer, dict) or pointer.get('version', 1) not in (1, 2):
        raise ValueError('Invalid operation pointer')
    latest_id = pointer.get('id')
    if latest_id is not None and (not isinstance(latest_id, str) or not re.fullmatch(r'[a-f0-9]{32}', latest_id)):
        raise ValueError('Invalid operation pointer')
    by_file = pointer.get('by_file')
    if by_file is None:
        by_file = {}
    if not isinstance(by_file, dict) or len(by_file) > _fc().MAX_ACTIVE_FILES:
        raise ValueError('Invalid operation pointer')
    for file_key, oid in by_file.items():
        if (not isinstance(file_key, str) or not _fc().FILE_KEY.fullmatch(file_key) or
                not isinstance(oid, str) or not re.fullmatch(r'[a-f0-9]{32}', oid)):
            raise ValueError('Invalid operation pointer')
    if latest_id is not None and latest_id not in by_file.values():
        # Older pointers store only the latest ID. Recover its file without rewriting the index.
        req = _fc()._read_request(directory, latest_id)
        key = req.get('file_key')
        if (not isinstance(key, str) or not _fc().FILE_KEY.fullmatch(key) or
                key in by_file or len(by_file) >= _fc().MAX_ACTIVE_FILES):
            raise ValueError('Invalid operation pointer')
        by_file[key] = latest_id
    recovery = None
    if pointer.get('version', 1) == 1 and len(by_file) == _fc().MAX_ACTIVE_FILES:
        recovery = pointer.get('legacy_recovery', 'unchecked')
        if recovery not in ('unchecked', 'held', 'draining'):
            raise ValueError('Invalid legacy recovery marker')
    return latest_id, by_file, recovery


def _read_active_map(directory):
    latest, by_file, _ = _fc()._load_active_index(directory)
    return latest, by_file


def _write_active_map(directory, by_file, latest_id):
    if len(by_file) > _fc().MAX_ACTIVE_FILES:
        raise ValueError('Active file index exceeds capacity')
    _fc().workspace.atomic(directory / 'active.json', _fc().workspace.encode({'id': latest_id, 'by_file': by_file, 'version': 2}))


def _settled_requests(directory, by_file):
    return {oid: _fc()._expire_if_due(directory, _fc()._read_slot(directory, key, oid))
            for key, oid in by_file.items()}


LEGACY_RECOVERY = ('Legacy file index has displaced requests. Check figma_control.py status --workspace WORKSPACE '
                   'after existing operations finish or reach their deadlines. Read the affected scope before '
                   'resubmitting an uncertain write.')


def _displaced_ids(directory, indexed, mode):
    if mode == 'unchecked':
        return (p.stem for p in (directory / 'requests').glob('*.json') if p.stem not in indexed)
    ids = _fc().workspace.read(directory / 'legacy-backlog.json', private=True)
    if not isinstance(ids, list):
        raise ValueError('Invalid legacy recovery list')
    return ids


def _recover_legacy_index(directory, latest, by_file, mode):
    """An older release with a full queue could drop a live pointer. Caller holds the workspace lock."""
    indexed = _fc()._settled_requests(directory, by_file)
    displaced = []
    for oid in _fc()._displaced_ids(directory, indexed, mode):
        if not isinstance(oid, str) or not re.fullmatch(r'[a-f0-9]{32}', oid) or oid in indexed:
            raise ValueError('Invalid displaced operation ID')
        req = _fc()._read_request(directory, oid)
        if req.get('state') in _fc().TERMINAL:
            continue
        if (req.get('state') not in ('pending', 'claimed') or not isinstance(req.get('file_key'), str)
                or not _fc().FILE_KEY.fullmatch(req['file_key'])):
            raise ValueError('Invalid displaced operation')
        req = _fc()._expire_if_due(directory, req)
        if req['state'] not in _fc().TERMINAL:
            displaced.append(req)

    if displaced:
        live = _fc()._live_rows([*indexed.values(), *displaced])
        restored = {req['file_key']: req['id'] for req in live}
        if len(live) > _fc().MAX_ACTIVE_FILES or len(restored) != len(live):
            # Retain only the displaced IDs for subsequent status calls. Existing unique claims can drain.
            next_mode = 'draining' if len(restored) == len(live) else 'held'
            if mode == 'unchecked':
                _fc().workspace.atomic(directory / 'legacy-backlog.json', _fc().workspace.encode([r['id'] for r in displaced]))
            if mode != next_mode:
                _fc().workspace.atomic(directory / 'active.json', _fc().workspace.encode({
                    'id': latest, 'by_file': by_file, 'legacy_recovery': next_mode}))
            return latest, by_file, displaced
        for key, oid in sorted(by_file.items(), key=lambda item: (
                item[1] == latest, indexed[item[1]].get('created_at', 0)), reverse=True):
            if len(restored) == _fc().MAX_ACTIVE_FILES:
                break
            restored.setdefault(key, oid)
        by_file = restored
        if latest not in by_file.values():
            latest = live[-1]['id']
    _fc()._write_active_map(directory, by_file, latest)
    if mode != 'unchecked':
        (directory / 'legacy-backlog.json').unlink(missing_ok=True)
    return latest, by_file, []


def _admission_index(directory):
    latest, by_file, legacy = _fc()._load_active_index(directory)
    if legacy:
        return _fc()._recover_legacy_index(directory, latest, by_file, legacy)
    return latest, by_file, []


def _reserve_slot(directory, by_file, file_key):
    if file_key in by_file or len(by_file) < _fc().MAX_ACTIVE_FILES:
        return
    rows = _fc()._settled_requests(directory, by_file)
    terminal = (req for req in rows.values() if req['state'] in _fc().TERMINAL)
    oldest = min(terminal, key=lambda req: req.get('created_at', 0), default=None)
    if oldest is None:
        raise _fc().ControlDiagnostic(
            f'All {_fc().MAX_ACTIVE_FILES} file slots are active. Run figma_control.py status --workspace WORKSPACE '
            'and wait for a file operation to finish before submitting a new file.')
    del by_file[oldest['file_key']]


def _current_slot(directory, by_file, file_key):
    oid = by_file.get(file_key)
    return _fc()._expire_if_due(directory, _fc()._read_slot(directory, file_key, oid)) if oid else None


def _claim_for_payload(directory, payload):
    _, by_file, legacy = _fc()._load_active_index(directory)
    if legacy and by_file.get(payload['file_key']) != payload['id']:
        if not isinstance(payload['id'], str) or not re.fullmatch(r'[a-f0-9]{32}', payload['id']):
            raise ValueError('Invalid operation ID')
        return _fc()._expire_if_due(directory, _fc()._read_slot(directory, payload['file_key'], payload['id']))
    return _fc()._current_slot(directory, by_file, payload['file_key'])


def active_for_file(directory, file_key):
    _, by_file = _fc()._read_active_map(directory)
    return _fc()._current_slot(directory, by_file, file_key)


def _live_rows(requests):
    return sorted((r for r in requests if r['state'] not in _fc().TERMINAL), key=lambda r: r.get('created_at', 0))


def active(directory, *, file_key=None):
    if file_key is not None:
        return _fc().active_for_file(directory, file_key)
    latest_id, by_file = _fc()._read_active_map(directory)
    return _fc()._settled_requests(directory, by_file).get(latest_id)


def control_embedded_in_manifest(root, control_value):
    """Return True when manifest.json and its main code.js already embed control_value."""
    try:
        root = Path(root).expanduser().resolve()
        manifest_path = root / 'manifest.json'
        manifest = _fc().workspace.read(manifest_path, limit=128 * 1024)
        expected_origin = _fc().local_endpoint.origin(control_value['port'])
        allowed = manifest.get('networkAccess', {}).get('devAllowedDomains', [])
        if not isinstance(allowed, list) or expected_origin not in allowed:
            return False
        main_rel = manifest.get('main')
        if not isinstance(main_rel, str) or not main_rel:
            return False
        main_path = (root / main_rel).resolve()
        if not main_path.is_relative_to(root) or not main_path.is_file():
            return False
        expected_snippet = (
            'const WORKSPACE_CONTROL_CONFIG = '
            + json.dumps({'url': expected_origin, 'token': control_value['token']}, ensure_ascii=True)
            + ';'
        )
        return expected_snippet in main_path.read_text(encoding='utf-8')
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def enable(root, port, *, refresh=False):
    port = checked(_fc().workspace.checked_port, port)
    with _fc().workspace.locked(root) as root:
        _fc().workspace.current(root)
        _fc().state_dir(root)
        if (root / 'control.json').exists():
            value = _fc().config(root)
            if value['port'] != port:
                with _fc().server_lock(root) as free:
                    if not free:
                        raise _fc().ControlDiagnostic(f'The server of this workspace runs on port {value["port"]}. '
                                                      'Stop it with figma_control.py stop, then set the new port.')
                    value = {**value, 'port': port}
                    _fc().workspace.atomic(root / 'control.json', _fc().workspace.encode(value))
        else:
            value = {'schema': _fc().SCHEMA, 'port': port, 'token': secrets.token_hex(32)}
            _fc().workspace.atomic(root / 'control.json', _fc().workspace.encode(value))
        needs_refresh = not _fc().control_embedded_in_manifest(root, value)
    did_refresh = False
    if refresh and needs_refresh:
        _fc().workspace.refresh(root)
        needs_refresh = not _fc().control_embedded_in_manifest(root, value)
        did_refresh = True
    return {'enabled': True, 'port': port, 'refresh_required': needs_refresh, 'refreshed': did_refresh}


def enqueue(root, key, operation, file_key, page_id, revision, timeout, *, focus_page=False, fresh=False, selected_ids=None, plan_sha256=None, viewer_options=None, handoff_manifest_sha256=None):
    scope(file_key, page_id, revision)
    max_wait = runtime_limits.LIMITS['control']['maxWaitSeconds']
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 1 <= timeout <= max_wait:
        raise _fc().ControlDiagnostic(f'Timeout must be between 1 and {max_wait} seconds')
    with _fc().workspace.locked(root) as root:
        _fc().config(root)
        directory = _fc().state_dir(root)
        _, by_file, displaced = _fc()._admission_index(directory)
        if displaced:
            raise _fc().ControlDiagnostic(LEGACY_RECOVERY)
        previous = _fc()._current_slot(directory, by_file, file_key)
        if previous and previous['state'] not in _fc().TERMINAL:
            raise _fc().ControlDiagnostic(
                'An operation is already active for this file. Run figma_control.py status --workspace WORKSPACE '
                '--file-key FILE_KEY and wait for the active operation to finish.')
        if operation not in _fc().READ_ONLY_OPERATIONS and _fc().uncertainties_for_file(directory, file_key):
            raise _fc().ControlDiagnostic(
                'Previous claimed operation is uncertain. Run figma_control.py status --workspace WORKSPACE '
                '--file-key FILE_KEY. Run a prepared --operation read for the affected file and page and reconcile '
                'the result before submitting another write.')
        if not isinstance(fresh, bool) or (fresh and operation != 'import'):
            raise _fc().ControlDiagnostic('Fresh import is available only for import operations')
        selection = None
        if selected_ids is not None or plan_sha256 is not None:
            if operation != 'apply' or not isinstance(plan_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', plan_sha256):
                raise _fc().ControlDiagnostic(
                    '--selected-id and --plan-sha256 work only together, with --operation apply and the exact 64-character plan hash. '
                    'To apply every change, leave out both.')
            if not selected_ids:
                raise _fc().ControlDiagnostic(
                    '--plan-sha256 needs at least one --selected-id, because it applies part of a plan. To apply every change, leave out both.')
            if not isinstance(selected_ids, list) or len(selected_ids) > 500 or any(
                    not isinstance(item, str) or not re.fullmatch(r'[^\x00-\x1f]{1,240}', item) for item in selected_ids) or len(set(selected_ids)) != len(selected_ids):
                raise _fc().ControlDiagnostic('Partial apply requires unique bounded selected IDs')
            selection = {'protocol': 2, 'plan_sha256': plan_sha256, 'selected_ids': selected_ids}
        request = {'schema': _fc().SCHEMA, 'id': secrets.token_hex(16), 'key': key, 'operation': operation,
                   'file_key': file_key, 'page_id': page_id, 'revision': revision,
                   'focus_page': focus_page,
                   'created_at': time.time(), 'deadline': time.time() + timeout, 'state': 'pending'}
        if fresh: request['fresh'] = True
        if selection: request['selection'] = selection
        if operation in relay_view.OPERATIONS | _fc().CAROUSEL_OPERATIONS:
            request['viewer_options'] = _fc().operation_options(operation, viewer_options or {})
        elif viewer_options is not None:
            raise ValueError('Viewer options are available only for viewer operations')
        if handoff_manifest_sha256 is not None:
            request['handoff_manifest_sha256'] = handoff_manifest_sha256
            request['handoff_request_signature'] = _fc().handoff_request_signature(root, request)
        _fc().task(root, request)
        _fc().record_phase(request, 'queued')
        if len(_fc().workspace.encode(request)) > _fc().workspace.MAX_REQUEST - ANSWER_ROOM:
            raise _fc().ControlDiagnostic(
                'The selected rows are too long for one request. Apply them in parts: pass fewer --selected-id rows. After each part, '
                'read the page again and prepare the sync task again with that readback; the old plan no longer matches. '
                'To apply every change, leave out --selected-id.')
        _fc()._reserve_slot(directory, by_file, file_key)
        _fc().save(directory, request)
        by_file[file_key] = request['id']
        _fc()._write_active_map(directory, by_file, request['id'])
    _fc()._wake_poll_holds(file_key)
    return request
