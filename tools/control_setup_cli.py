"""Setup diagnostics, prepared status, first-read probe, and figma_control CLI."""
import argparse
import json
import os
from pathlib import Path
import shlex
import stat
import sys
import time
import re
import graph_document
import local_endpoint
import private_io
import relay_view
import runtime_limits
import schema_ids

def _fc():
    import figma_control  # registers itself under this name even when it runs as the command
    return figma_control


def next_setup_step(result):
    """Pick the first incomplete setup step from observed facts (pure; no I/O)."""
    needs_choice = not result.get('workspace') and len(result.get('registered_workspaces', [])) > 1
    facts = {**result, 'no_uncertain_operations': not result.get('uncertain_operations'),
             'server_current': not result.get('server_stale'),
             'manifest_synced': result.get('manifest_synced') and result.get('runtime_current', True),
             'port_available': result.get('port_listener') != 'foreign-or-unauthorized',
             'workspace_available': result.get('workspace_initialized') or needs_choice,
             'workspace_choice_resolved': not needs_choice}
    values = {'workspace': shlex.quote(result['workspace']) if result.get('workspace') else '<WORKSPACE>',
              'control_port': result.get('control_port') or _fc().local_endpoint.DEFAULT_PORTS['control'],
              'profile_target': next((' --session-id ' + shlex.quote(row['session_id'])
                                      for row in result.get('connected_sessions', [])
                                      if not row['profile_confirmed'] and row.get('session_id')), '')}
    step = next(step for step in _fc().SETUP_STEPS if step['blocked_by'] is None or not facts.get(step['blocked_by']))
    return {'next_action': step['action'],
            'next_command': step['command'].format(**values) if step['command'] else None,
            'guidance': step['guidance']}


def setup_status(root=None):
    """Strictly read-only setup continuity check across PC workspace registry and live server."""
    discovered = _fc().workspace_registry.discover_workspaces()
    target = _fc().workspace_registry.resolve_workspace(root, discovered=discovered)
    result = {
        'schema': 'draftmaru-setup-status-v1',
        'registered_workspaces': discovered,
        'workspace': str(target) if target else None,
        'plugin_id': None,
        'alias': None,
        'manifest_path': None,
        'manifest_name': None,
        'expected_generation': None,
        'control_port': None,
        'port_listener': 'none',
        'workspace_initialized': False,
        'control_enabled': False,
        'manifest_synced': False,
        'runtime_current': False,
        'stale_tasks': [],
        'server_running': False,
        'server_stale': False,
        'plugin_connected': False,
        'connected_session_count': 0,
        'connected_sessions': [],
        'stale_session_count': 0,
        'stale_sessions': [],
        'profile_confirmed': False,
        'profile': None,
        'context_fingerprint': None,
        'uncertain_operations': 0,
        'already_configured': False,
        'ready_for_work': False,
    }
    if target is None:
        result.update(_fc().next_setup_step(result))
        if not discovered:
            result['guidance'] = 'No registered Draftmaru workspace was found on this PC.'
            if _fc().workspace_registry.load_registry()['workspaces']:
                result.update(next_action='recover-registration', next_command=None,
                              guidance='A workspace was registered here, but no valid one is left. Check the original plugin ID and manifest, and look for a full backup of the folder.')
        return result

    info = next((row for row in discovered if row['path'] == str(target)), None)
    if info is None:
        info = _fc().workspace_registry.inspect_workspace_dir(target)
    if info.get('valid'):
        result['workspace'] = info['path']
        result['workspace_initialized'] = True
        result['plugin_id'] = info['plugin_id']
        result['alias'] = info.get('alias')
        result['manifest_path'] = str(Path(info['path']) / 'manifest.json')
        try:
            manifest_doc = _fc().workspace.read(Path(info['path']) / 'manifest.json', private=True)
            result['manifest_name'] = manifest_doc.get('name')
        except (OSError, ValueError):
            result['manifest_name'] = None
        try:
            catalogue = _fc().workspace.current(Path(info['path']), repair=False)
            published = catalogue.get('runtime') or {}
            # Tasks that the last refresh could not make again. They do not run, and nothing else waits for them.
            result['stale_tasks'] = [row['key'] for row in catalogue['tasks'] if row.get('kept_for') == published.get('implementation')]
            result['expected_generation'] = published.get('generation')
            # Plans and prepared tasks are pinned to the plugin code, so an update of Draftmaru needs one refresh. A release that
            # changes no code needs it too, because the server compares the version as well.
            result['runtime_current'] = (published.get('version'), published.get('implementation')) == (
                _fc().LOADED_VERSION, _fc()._loaded_native_implementation())
        except (OSError, ValueError):
            result['expected_generation'] = None

    if not result['workspace_initialized'] and ((target / 'identity.json').exists() or any(
            row['path'] == str(target) for row in _fc().workspace_registry.load_registry()['workspaces'])):
        result.update(next_action='recover-registration', next_command=None,
                      guidance='Check the manifest and the plugin ID in the registered folder. Keep the registration and the files.')
        return result
    ctrl_val = None
    if result['workspace_initialized']:
        try:
            ctrl_val = _fc().config(target)
            result['control_enabled'] = True
            result['control_port'] = ctrl_val['port']
            result['manifest_synced'] = _fc().control_embedded_in_manifest(target, ctrl_val)
        except (OSError, ValueError):
            ctrl_val = None

    _, uncertain_count = _fc()._peek_active_and_uncertain(target)
    result['uncertain_operations'] = uncertain_count

    if ctrl_val is not None:
        listener_state, r_data = _fc().local_endpoint.probe_port_listener(ctrl_val['port'], ctrl_val['token'])
        expected = _fc().readiness()
        if listener_state == 'foreign-or-unauthorized':
            result['port_listener'] = 'foreign-or-unauthorized'
        elif listener_state == 'outdated':
            result['port_listener'] = 'stale-build'
            result['server_stale'] = True
        elif r_data is not None:
            if all(r_data.get(k) == expected[k] for k in ('schema', 'protocol', 'version', 'implementation')):
                result['port_listener'] = 'matching-workspace'
                result['server_running'] = True
                result['plugin_connected'] = r_data.get('native_status') == 'current-self-reported'
            else:
                result['port_listener'] = 'stale-build'
                result['server_stale'] = True
        else:
            result['port_listener'] = 'none'

    if result['server_running']:
        try:
            sess_reply = _fc().relay_request(target, 'sessions')
            sessions_list = sess_reply.get('sessions') if sess_reply.get('state') == 'ok' else []
            stale_rows = [row for row in sessions_list if row.get('native_status') != 'current-self-reported']
            if stale_rows:
                expected_gen = None
                try:
                    expected_gen = (_fc().workspace.current(target, repair=False).get('runtime') or {}).get('generation')
                except (OSError, ValueError):
                    expected_gen = None
                result['stale_session_count'] = len(stale_rows)
                result['stale_sessions'] = [
                    {
                        'session_id': row.get('session_id'),
                        'file_key': row.get('file_key'),
                        'page_id': row.get('page_id'),
                        'native_status': row.get('native_status'),
                        'observed_generation': row.get('native_generation') or row.get('generation') or (row.get('runtime') or {}).get('generation'),
                        'expected_generation': expected_gen,
                    }
                    for row in stale_rows
                ]
            if result['plugin_connected'] and sessions_list:
                result['connected_session_count'] = len(sessions_list)
                result['connected_sessions'] = [
                    {
                        'session_id': row.get('session_id'),
                        'file_key': row.get('file_key'),
                        'file_name': row.get('file_name'),
                        'page_id': row.get('page_id'),
                        'page_name': row.get('page_name'),
                        'native_status': row.get('native_status'),
                        'native_generation': row.get('native_generation') or row.get('generation'),
                        'activity_state': row.get('activity_state'),
                        'last_poll_age_seconds': row.get('last_poll_age_seconds'),
                        'selection_total': row.get('selection_total'),
                        'profile_confirmed': bool(isinstance(row.get('profile'), dict) and row['profile'].get('needsSetup') is False),
                        'active_operation': row.get('active_operation'),
                        'locale': row.get('locale'),
                    }
                    for row in sessions_list
                ]
                unconfirmed = [
                    row for row in sessions_list
                    if not (isinstance(row.get('profile'), dict) and row['profile'].get('needsSetup') is False)
                ]
                primary = unconfirmed[0] if unconfirmed else sessions_list[0]
                result['profile'] = primary.get('profile')
                result['context_fingerprint'] = primary.get('context_fingerprint')
                result['profile_confirmed'] = not unconfirmed
        except (OSError, ValueError):
            pass

    already_configured = result['workspace_initialized'] and result['control_enabled'] and result['manifest_synced']
    ready_for_work = (
        already_configured
        and result['runtime_current']
        and result['server_running']
        and result['plugin_connected']
        and result['profile_confirmed']
        and result['uncertain_operations'] == 0
    )
    result['already_configured'] = already_configured
    result['ready_for_work'] = ready_for_work

    result.update(_fc().next_setup_step(result))
    return result



def prepared_status(root, key, revision):
    """Private response for Codex. Never accept a write or echo identifiers on stderr."""
    _fc().checked(_fc().identity, key, 'task key')
    if not isinstance(revision, str) or not re.fullmatch('[0-9a-f]{64}', revision):
        raise _fc().ControlDiagnostic('Exact task revision SHA256 required')
    root = _fc().workspace.private_dir(root)
    catalogue = _fc().workspace.current(root, repair=False)
    row = next((r for r in catalogue['tasks'] if r['key'] == key), None)
    setup = _fc().setup_status(root)
    observed = _fc().local_endpoint.probe_workspace(root) if setup['server_running'] else {}
    actual = (observed or {}).get('observed_native') or {}
    expected = catalogue.get('runtime') or {}
    # Each open file has its own panel, so the panel of another file does not stand for this task.
    panels = [p for p in setup.get('connected_sessions', ()) if row and p['file_key'] == row.get('fileKey')]
    panels = [p for p in panels if p['page_id'] == row.get('pageId')] or panels
    loaded = [p['native_generation'] for p in panels] or [actual.get('generation')]
    loaded = expected.get('generation') if expected.get('generation') in loaded else loaded[0]
    result = dict(key=key, plugin_id=setup['plugin_id'], version=expected.get('version'),
                  server_online=setup['server_running'], expected_generation=expected.get('generation'),
                  loaded_generation=loaded, supplied_revision=revision,
                  current_revision=row['revision'] if row else None, page_id=row.get('pageId') if row else None,
                  write='not-attempted', checks='not-run')
    if not row:
        state, action = 'missing-key', 'list-prepared-tasks'
    elif row['revision'] != revision:
        state, action = 'revision-mismatch', 'compare-plan-and-revision'
    elif not setup['server_running'] or not setup['workspace_initialized']:
        state, action = 'offline', setup['next_action']
    elif actual != expected or loaded != expected.get('generation') or not setup['plugin_connected']:
        state, action = 'awaiting-runtime', 'reopen-same-plugin'
    elif not setup['ready_for_work']:
        state, action = 'blocked', setup['next_action']
    else:
        _fc().workspace.task_artifacts(root,row)
        state, action = 'prepared', 'require-startup-and-read'
    return dict(result,state=state,next_action=action)

def require_work_current(root, *, recovery_scope=None, file_key=None):
    report = _fc()._lazy_module('plugin_startup').require_current(root, apply=False, recovery_scope=recovery_scope, file_key=file_key)
    review = (report.get('status') == 'review-ready' and
              report.get('codex', {}).get('upstream', {}).get('provenanceMode') == 'canonical-review')
    if report.get('status') == 'ready-unverified-source':
        # A ZIP copy, private mirror or offline install works; the user only learns its release source went unchecked.
        codex = report.get('codex', {})
        print(f"Draftmaru: this install was not checked against its release source ({codex.get('reason', 'unreachable')}). "
              f"{codex.get('action', '')}".rstrip(), file=sys.stderr)
        return report
    if report.get('status') != 'ready' and not review:
        raise _fc().ControlDiagnostic('Draftmaru startup blocked. Run plugin_startup.py require --workspace WORKSPACE --figma-access allowed and follow its recovery guidance.')
    return report


def require_watch_current(root, file_key, page_id):
    _fc().require_work_current(root, file_key=file_key)
    _fc().require_scope_ready(root, file_key, page_id)


def run_control_operation(root, key, operation, file_key, page_id, revision, timeout, *,
                          focus_page=False, no_wait=False, viewer_options=None, **admission):
    recovery_scope = None
    if operation == 'read':
        pending = _fc().uncertainties(Path(root) / '.control', persist=False)['operations']
        if pending:
            request = dict(key=key, revision=revision, operation=operation, file_key=file_key, page_id=page_id)
            row = _fc().task(root, request)
            if any(_fc().recovery_task_matches(request, row, original) for original in pending.values()):
                recovery_scope = (file_key, page_id)
    _fc().require_work_current(root, recovery_scope=recovery_scope, file_key=file_key)
    _fc().require_ready(root, key, operation, file_key, page_id, revision,
                  focus_page=focus_page, viewer_options=viewer_options)
    value = _fc().enqueue(root, key, operation, file_key, page_id, revision, timeout,
                    focus_page=focus_page, viewer_options=viewer_options, **admission)
    if not no_wait:
        value = _fc().wait_for_operation(root, value['id'])
    return value


def first_read(root=None, *, file_key=None, page_id=None, timeout=30):
    if (file_key is None) != (page_id is None):
        raise _fc().ControlDiagnostic('Pass --file-key and --page-id together.')
    if file_key is not None:
        _fc().scope(file_key, page_id, '0' * 64)
    if not 1 <= timeout <= runtime_limits.LIMITS['control']['maxWaitSeconds']:
        raise _fc().ControlDiagnostic('Choose a valid first-read timeout in seconds.')

    setup = _fc().setup_status(root)
    base = {'schema': 'draftmaru-first-read-v1', 'workspace': setup['workspace']}
    if not setup['already_configured'] or not setup['server_running']:
        return {**base, 'state': 'action-required', 'next_action': setup['next_action'],
                'next_command': setup['next_command'], 'guidance': setup['guidance'],
                'registered_workspaces': setup['registered_workspaces']}

    root = Path(setup['workspace'])
    live = [row for row in _fc().relay_request(root, 'sessions').get('sessions', [])
            if row['native_status'] == 'current-self-reported']
    matches = [row for row in live if file_key is None or (row['file_key'], row['page_id']) == (file_key, page_id)]
    available = [{key: row[key] for key in ('file_key', 'page_id', 'session_id')} for row in live]
    if not matches:
        return {**base, 'state': 'action-required', 'next_action': 'open-target-page', 'sessions': available,
                'guidance': 'Open the same registered Draftmaru on the target Figma Design page. Reopen it if already running.'}
    if len(matches) > 1:
        return {**base, 'state': 'action-required', 'next_action': 'choose-target-page', 'sessions': available,
                'guidance': 'Pass the target --file-key and --page-id. If several sessions share that page, close the extra Draftmaru panels.'}

    target = matches[0]
    file_key, page_id = target['file_key'], target['page_id']
    resume = shlex.join([sys.executable, '-B', str(Path(__file__).resolve().with_name('figma_control.py')), 'first-read',
                         '--workspace', str(root), '--file-key', file_key, '--page-id', page_id,
                         '--timeout', str(timeout)])
    base.update(file_key=file_key, page_id=page_id, next_command=resume)
    if target['selection_total'] != 1 or len(target['selection']) != 1:
        return {**base, 'state': 'action-required', 'next_action': 'select-one-node',
                'guidance': 'Select one node on the target Figma Design page, then rerun first-read.'}

    node_id = target['selection'][0]['id']
    options = _fc().operation_options('selection-info', {'geometry_node_ids': [node_id]})
    key = 'first-read-' + _fc().workspace.digest(f'{file_key}/{page_id}'.encode())[:40]
    task_args = ['--file-key', file_key, '--page-id', page_id]
    catalogue = _fc().workspace.current(root, repair=False)
    row = next((item for item in catalogue['tasks'] if item['key'] == key), None)
    if row is None:
        _fc().require_work_current(root)
        prepared = _fc().workspace.prepare(root, key, 'First selected-node read', 'discover', task_args, infer_thread=False)
        return {**base, 'state': 'action-required', 'next_action': 'reopen-same-plugin',
                'guidance': 'Close and reopen the same registered Draftmaru on the target page, then rerun first-read.',
                'task_key': key, 'revision': prepared['revision']}
    if (row['kind'], row.get('fileKey'), row.get('pageId'), row.get('generator_args')) != (
            'discover', file_key, page_id, task_args):
        raise _fc().ControlDiagnostic('The first-read task key is already in use by a different task. Inspect the workspace task list.')

    revision = row['revision']
    operation = _fc().run_control_operation(root, key, 'selection-info', file_key, page_id, revision, timeout,
                                      viewer_options=options)
    base.update(task_key=key, revision=revision, operation_id=operation['id'])
    if operation['state'] != 'ok':
        return {**base, 'state': operation['state'],
                'guidance': 'Check the operation status and reselect a node on the target page before retrying.'}

    result = _fc().workspace.read(operation['readback'], private=True, limit=_fc().MAX_READBACK)
    geometry = result.get('geometry', {})
    nodes = geometry.get('nodes') if isinstance(geometry, dict) else None
    node = nodes[0] if isinstance(nodes, list) and len(nodes) == 1 and isinstance(nodes[0], dict) else {}
    box = node.get('absoluteBoundingBox')
    limit = runtime_limits.LIMITS['geometry']['maxAbsCoordinate']
    if ((operation['session_id'], result.get('schema'), result.get('operation'), result.get('fileKey'), result.get('pageId')) !=
            (target['session_id'], schema_ids.ID['viewerResult'], 'selection-info', file_key, page_id)
            or not any(event['phase'] == 'native-started' for event in operation['journal']['phases'])
            or result.get('selection_included') is not False
            or not isinstance(geometry, dict) or geometry.get('coordinate_space') != 'page-absolute-axis-aligned'
            or (node.get('id'), node.get('status')) != (node_id, 'observed')
            or not isinstance(box, dict) or set(box) != {'x', 'y', 'width', 'height'}
            or any(type(value) not in (int, float) or not -limit <= value <= limit for value in box.values())
            or box['width'] < 0 or box['height'] < 0):
        return {**base, 'state': 'unverified',
                'guidance': 'The reply did not confirm the chosen session, page, and node bounds. Check the selected node and rerun first-read.'}
    return {**base, 'state': 'ok', 'next_command': None, 'session_id': operation['session_id'], 'runtime': catalogue['runtime'],
            'node_id': node_id, 'absolute_bounding_box': box, 'readback': operation['readback']}


def _read_payload_file(path, limit):
    """The bytes are signed and then change the design, so nobody else may be able to swap them."""
    if Path(path).is_symlink():
        raise _fc().ControlDiagnostic('Dynamic plan payload file must not be a symlink; pass the real path')
    # Non-blocking, because opening a pipe would wait for a writer before its type can be checked.
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise _fc().ControlDiagnostic('Dynamic plan payload file must be a regular file; use - for stdin')
        if info.st_mode & stat.S_IWOTH:
            raise _fc().ControlDiagnostic('Dynamic plan payload file is writable by every user; run chmod o-w on it')
        return stream.read(limit + 1)


def _plan_payload(kind, inline, path):
    limit = runtime_limits.LIMITS['dynamicPlan']['maxPayloadBytes']
    try:
        if path is None:
            raw = inline.encode()
        elif path == '-':
            raw = sys.stdin.buffer.read(limit + 1)
        else:
            raw = _read_payload_file(path, limit)
    except OSError as error:
        raise _fc().ControlDiagnostic(f'Dynamic plan payload file cannot be read: {error.strerror}') from None
    if len(raw) > limit:
        raise _fc().ControlDiagnostic(f'Dynamic plan payload exceeds {limit} bytes')
    try:
        payload = graph_document.decode_json(raw)
    except (ValueError, RecursionError):
        raise _fc().ControlDiagnostic('Dynamic plan payload is not valid JSON') from None
    try:
        _fc()._lazy_module('dynamic_plan').validate_kind_payload(kind, payload)
    except ValueError as error:
        raise _fc().ControlDiagnostic(str(error)) from None
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    raw_argv = sys.argv[1:] if argv is None else list(argv)
    if raw_argv and raw_argv[0] == 'metrics':
        _fc()._lazy_module('metrics_cli').register_metrics_subparser(commands)
    else:
        commands.add_parser('metrics', help='Inspect PC-local metrics and configure optional delivery')
    setup_cmd = commands.add_parser('setup-status', help='Check existing PC workspace and connection status without re-configuring')
    setup_cmd.add_argument('--workspace', type=Path)
    setup_cmd.add_argument('--key')
    setup_cmd.add_argument('--expected-revision')
    first_cmd = commands.add_parser('first-read', help='Prepare and verify the first selected-node read in the registered Figma plugin')
    first_cmd.add_argument('--workspace', type=Path)
    first_cmd.add_argument('--file-key', help='Exact Figma file key when more than one page is connected')
    first_cmd.add_argument('--page-id', help='Exact Figma page ID to use with --file-key')
    first_cmd.add_argument('--timeout', type=float, default=30, help='Seconds to wait for the live read (default: 30)')
    for name in ('enable', 'serve', 'stop', 'run', 'plan-run', 'status', 'sessions', 'context', 'profile', 'changes'):
        command = commands.add_parser(name)
        command.add_argument('--workspace', type=Path, required=True)
        if name == 'enable':
            command.add_argument('--port', type=int, required=True)
            command.add_argument('--refresh', action='store_true', help='Refresh workspace automatically if control config is not yet embedded')
        elif name == 'plan-run':
            command.add_argument('--kind', choices=_fc()._DYNAMIC_PLAN_KINDS, required=True)
            command.add_argument('--file-key', help='Exact Figma file key (auto-selected when one live session is open)')
            command.add_argument('--page-id', help='Exact Figma page ID (auto-selected when one live session is open)')
            source = command.add_mutually_exclusive_group()
            source.add_argument('--payload-json', default='{}')
            source.add_argument('--payload-file', metavar='PATH', help='Read the JSON payload from a file, or from stdin with -')
            command.add_argument('--timeout', type=float, default=None)
            command.add_argument('--persist', action='store_true')
        elif name == 'status':
            command.add_argument('--id')
            command.add_argument('--file-key', help='Inspect the latest operation state for a specific Figma file key')
        elif name == 'context':
            command.add_argument('--file-key', help='Filter active context by Figma file key')
            command.add_argument('--session-id', help='Filter active context by plugin session ID')
        elif name == 'changes':
            command.add_argument('--file-key', required=True)
            command.add_argument('--page-id', required=True)
            command.add_argument('--cursor', help='JSON resume cursor returned by a previous changes query')
            command.add_argument('--timeout', type=float, default=0, help='Long-poll up to 60 seconds for new changes')
        elif name == 'profile':
            command.add_argument('action', choices=('get', 'set', 'status'))
            command.add_argument('--plan', choices=sorted(_fc().PROFILE_PLANS))
            command.add_argument('--seat', choices=sorted(_fc().PROFILE_SEATS))
            command.add_argument('--request-id')
            command.add_argument('--expected-context')
            command.add_argument('--file-key', help='Target a specific open Figma file key')
            command.add_argument('--session-id', help='Target a specific plugin session ID')
            command.add_argument('--timeout', type=float, default=30)
        elif name == 'run':
            for field in ('key', 'file-key', 'page-id', 'expected-revision'):
                command.add_argument('--' + field, required=True)
            command.add_argument('--operation', choices=sorted(set.union(*_fc().OPERATIONS.values())), required=True)
            command.add_argument('--timeout', type=float, default=120)
            command.add_argument('--fresh', action='store_true', help='Import the source as a new page')
            command.add_argument('--plan-sha256', help='Apply part of a plan: its hash, together with --selected-id. Leave out both to apply every change')
            command.add_argument('--handoff-manifest-sha256', help='Pin selected-node evidence to an existing project manifest')
            command.add_argument('--selected-id', action='append', dest='selected_ids', help='A changed row to apply, together with --plan-sha256. Repeat it for more rows')
            command.add_argument('--node-id')
            command.add_argument('--language')
            command.add_argument('--include-text', action='store_true')
            command.add_argument('--geometry-node-id', action='append', dest='geometry_node_ids')
            command.add_argument('--inspect-node-id', action='append', dest='inspect_node_ids')
            command.add_argument('--field', action='append', dest='inspect_fields', choices=sorted(relay_view.INSPECT_FIELDS))
            command.add_argument('--execution-id')
            command.add_argument('--state-id')
            command.add_argument('--no-wait', action='store_true', help='Return after queueing on a compatible running server')
            command.add_argument('--focus-page', action='store_true', help='Focus the exact signed task page within the current file')
    args = parser.parse_args(argv)
    try:
        if args.command == 'metrics':
            code, output_text = _fc()._lazy_module('metrics_cli').run_metrics_cli(args, live_state_fn=_fc()._live_metrics_state)
            print(output_text, end='')
            return code
        if args.command == 'setup-status':
            selected = args.key is not None or args.expected_revision is not None
            if selected and not (args.workspace and args.key and args.expected_revision):
                raise _fc().ControlDiagnostic('A check of a prepared task requires --workspace, --key and --expected-revision')
            value = _fc().prepared_status(args.workspace,args.key,args.expected_revision) if selected else _fc().setup_status(args.workspace)
            print(json.dumps(value, ensure_ascii=True, allow_nan=False))
            return 0
        if args.command == 'first-read':
            value = _fc().first_read(args.workspace, file_key=args.file_key, page_id=args.page_id, timeout=args.timeout)
            print(json.dumps(value, ensure_ascii=True, allow_nan=False))
            return 0 if value['state'] == 'ok' else 2
        # A workspace that lost only its identity still has a server to stop and operations to show.
        if not any((args.workspace.expanduser() / name).exists() for name in ('identity.json', 'control.json')):
            raise _fc().ControlDiagnostic('Command rejected: the --workspace folder does not exist or has no Draftmaru workspace. Check the path. '
                                          'figma_control.py setup-status --workspace WORKSPACE names the next step.')
        if args.command == 'stop':  # A server also stops through a symlink to its workspace.
            args.workspace = args.workspace.expanduser().resolve()
        args.workspace = _fc().checked(_fc().workspace.private_dir, args.workspace)
        if args.command == 'enable':
            value = _fc().enable(args.workspace, args.port, refresh=args.refresh)
        elif args.command == 'serve':
            _fc().serve(args.workspace)
            return 0
        elif args.command == 'stop':
            value = _fc().stop_server(args.workspace)
            print(json.dumps(value, ensure_ascii=True, allow_nan=False))
            return 2 if value['state'] == 'busy' else 0
        elif args.command == 'plan-run':
            plan_payload = _plan_payload(args.kind, args.payload_json, args.payload_file)
            target_file = args.file_key
            target_page = args.page_id
            if not target_file or not target_page:
                sess_reply = _fc().relay_request(args.workspace, 'sessions')
                rows = [r for r in (sess_reply.get('sessions') or []) if r.get('native_status') == 'current-self-reported']
                if target_file:
                    rows = [r for r in rows if r.get('file_key') == target_file]
                if target_page:
                    rows = [r for r in rows if r.get('page_id') == target_page]
                if len(rows) == 0:
                    value = {
                        'state': 'blocked',
                        'next_action': 'no-live-session',
                        'execution_mode': 'v2-dynamic-plan',
                        'reopen_required': False,
                        'guidance': 'No live Figma session matched; open the registered Draftmaru plugin or specify --file-key and --page-id.',
                    }
                    print(json.dumps(value, ensure_ascii=True, allow_nan=False))
                    return 2
                if len(rows) > 1:
                    value = {
                        'state': 'blocked',
                        'next_action': 'choose-target-page',
                        'execution_mode': 'v2-dynamic-plan',
                        'reopen_required': False,
                        'sessions': [
                            {'session_id': r.get('session_id'), 'file_key': r.get('file_key'), 'page_id': r.get('page_id')}
                            for r in rows
                        ],
                        'guidance': 'Multiple live sessions are open; pass exact --file-key and --page-id to target one.',
                    }
                    print(json.dumps(value, ensure_ascii=True, allow_nan=False))
                    return 2
                target_file = rows[0]['file_key']
                target_page = rows[0]['page_id']
            _fc().scope(target_file, target_page, '0' * 64)
            value = _fc().run_dynamic_plan(
                args.workspace,
                kind=args.kind,
                file_key=target_file,
                page_id=target_page,
                payload=plan_payload,
                timeout=args.timeout,
                persist=args.persist,
            )
            value.setdefault('execution_mode', 'v2-dynamic-plan')
            value.setdefault('reopen_required', False)
            value.setdefault('target', {
                'file_key': target_file,
                'page_id': target_page,
                'session_id': value.get('session_id'),
                'expected_generation': (_fc().workspace.current(args.workspace, repair=False).get('runtime') or {}).get('generation'),
            })
            print(json.dumps(value, ensure_ascii=True, allow_nan=False))
            # The transport is ok for every handled batch, also when the batch itself was rejected or rolled back.
            batch_ok = args.kind != 'design-ops' or (
                (value.get('result') or {}).get('status') in _fc()._lazy_module('dynamic_plan').DESIGN_OPS_SUCCESS)
            return 0 if value.get('state') == 'ok' and batch_ok else 2
        elif args.command == 'status':
            value = _fc().status(args.workspace, args.id, file_key=args.file_key)
        elif args.command == 'sessions':
            value = _fc().relay_request(args.workspace, 'sessions')
        elif args.command == 'context':
            value = _fc().relay_request(args.workspace, 'context', file_key=args.file_key, session_id=args.session_id)
        elif args.command == 'changes':
            try:
                cursor = json.loads(args.cursor) if args.cursor else None
            except ValueError:
                raise _fc().ControlDiagnostic('--cursor must be the JSON that a previous changes query returned') from None
            if not 0 <= args.timeout <= 60:
                raise _fc().ControlDiagnostic('Changes timeout must be between 0 and 60 seconds')
            _fc().require_watch_current(args.workspace, args.file_key, args.page_id)
            value = _fc().change_request(args.workspace, args.file_key, args.page_id,
                                   cursor=cursor, timeout=args.timeout)
        elif args.command == 'profile':
            if args.action == 'get':
                value = _fc().relay_request(args.workspace, 'profile-get', file_key=args.file_key, session_id=args.session_id)
            elif args.action == 'status':
                if not args.request_id:
                    raise _fc().ControlDiagnostic('Profile status requires --request-id')
                value = _fc().relay_request(args.workspace, 'profile-status', request_id=args.request_id)
            else:
                max_wait = runtime_limits.LIMITS['control']['maxWaitSeconds']
                if not args.plan or not args.seat or not args.expected_context or not 1 <= args.timeout <= max_wait:
                    raise _fc().ControlDiagnostic('Profile set requires --plan, --seat, --expected-context and a valid timeout')
                value = _fc().relay_request(args.workspace, 'profile-set', profile={'plan': args.plan, 'seat': args.seat},
                                      expected_context=args.expected_context, file_key=args.file_key, session_id=args.session_id)
                if value.get('state') == 'pending':
                    deadline = time.time() + args.timeout
                    while value.get('state') == 'pending' and time.time() < deadline:
                        time.sleep(.25)
                        value = _fc().relay_request(args.workspace, 'profile-status', request_id=value['request_id'])
        else:
            viewer_options = {}
            if args.operation != 'selection-info' and (args.inspect_node_ids or args.inspect_fields):
                raise _fc().ControlDiagnostic('Property reads require selection-info')
            if args.operation not in _fc().CAROUSEL_OPERATIONS and (args.execution_id is not None or args.state_id is not None):
                raise _fc().ControlDiagnostic('Carousel flags do not match the selected operation')
            if args.operation == 'select-node':
                if args.language is not None or args.include_text or args.geometry_node_ids: raise _fc().ControlDiagnostic('Viewer flags do not match select-node')
                viewer_options = {'node_id': args.node_id}
            elif args.operation == 'viewer-language':
                if args.node_id is not None or args.include_text or args.geometry_node_ids: raise _fc().ControlDiagnostic('Viewer flags do not match viewer-language')
                viewer_options = {'language': args.language}
            elif args.operation == 'selection-info':
                if args.node_id is not None or args.language is not None: raise _fc().ControlDiagnostic('Viewer flags do not match selection-info')
                if args.geometry_node_ids is not None and args.include_text:
                    raise _fc().ControlDiagnostic('Geometry-only selection-info cannot include text')
                viewer_options = {'include_text': args.include_text}
                if args.geometry_node_ids is not None: viewer_options['geometry_node_ids'] = args.geometry_node_ids
                if args.inspect_node_ids: viewer_options['inspect_node_ids'] = args.inspect_node_ids
                if args.inspect_fields: viewer_options['fields'] = args.inspect_fields
            elif args.operation == 'viewer-history':
                if args.node_id is not None or args.language is not None or args.include_text or args.geometry_node_ids:
                    raise _fc().ControlDiagnostic('Viewer flags do not match viewer-history')
            elif args.operation in _fc().CAROUSEL_OPERATIONS:
                if args.node_id is not None or args.language is not None or args.include_text or args.geometry_node_ids:
                    raise _fc().ControlDiagnostic('Viewer flags do not match carousel operation')
                viewer_options = {'execution_id': args.execution_id, 'state_id': args.state_id}
            elif args.node_id is not None or args.language is not None or args.include_text or args.geometry_node_ids:
                raise _fc().ControlDiagnostic('Viewer flags do not match the selected operation')
            value = _fc().run_control_operation(
                args.workspace, args.key, args.operation, args.file_key, args.page_id, args.expected_revision, args.timeout,
                focus_page=args.focus_page, fresh=args.fresh, selected_ids=args.selected_ids, plan_sha256=args.plan_sha256,
                no_wait=args.no_wait,
                handoff_manifest_sha256=args.handoff_manifest_sha256,
                viewer_options=viewer_options if args.operation in relay_view.OPERATIONS | _fc().CAROUSEL_OPERATIONS else None)
        print(json.dumps(value, ensure_ascii=True, allow_nan=False))
        return 2 if value.get('state') in {'error', 'uncertain', 'expired', 'scope-changed', 'unconfirmed', 'offline', 'stale-native', 'busy'} else 0
    except _fc().ControlDiagnostic as error:
        print('figma-control: ' + str(error), file=sys.stderr)
        return 2
    except (ValueError, OSError, KeyError, TypeError) as error:
        print('figma-control: ' + (private_io.disk_refusal(error) or
              'rejected; inspect private configuration, task revision, scope and operation status'), file=sys.stderr)
        return 2
