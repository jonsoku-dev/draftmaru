"""Workspace CLI, task listing, activity journal, refresh, and retirement helpers."""
import argparse
try:
    import fcntl
except ImportError:
    fcntl = None
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid


def _ws():
    mod = sys.modules.get('figma_workspace')
    if mod is not None:
        return mod
    main = sys.modules.get('__main__')
    if main is not None and getattr(main, '__file__', None):
        if Path(main.__file__).resolve().name == 'figma_workspace.py':
            return main
    import figma_workspace as mod
    return mod


def list_tasks(workspace):
    with _ws().locked(workspace) as workspace:
        catalogue = _ws().current(workspace)
        return {'manifest': str(workspace / 'manifest.json'), 'plugin_id': catalogue['plugin_id'],
            'tasks': [{key: task.get(key) for key in ('key', 'title', 'project', 'kind', 'threadId', 'fileKey', 'pageId', 'revision')} for task in catalogue['tasks']]}


def activity(workspace, file_key, page_id):
    """Read bounded task and canonical operation activity for one exact Figma scope."""
    import figma_control

    root = _ws().private_dir(workspace)
    if not re.fullmatch(r'[A-Za-z0-9]{1,128}', str(file_key)) or not _ws().local_endpoint.PAGE_ID_RE.fullmatch(str(page_id)):
        raise ValueError('Exact Figma file key and numeric page ID required')
    with _ws().locked(root):
        catalogue = _ws().current(root, repair=False)
        tasks = [row for row in catalogue['tasks']
                 if row.get('fileKey') in (None, file_key) and row.get('pageId') in (None, page_id)]
        freshness = [_ws().task_input_freshness(root, row) for row in tasks if row.get('input_record')]
        requests_dir = _ws().child(root, '.control/requests')
        rows = []
        if requests_dir.exists():
            requests_dir = _ws().private_dir(requests_dir)
            for path in sorted(requests_dir.glob('*.json'), key=lambda item: item.stat().st_mtime_ns, reverse=True):
                if not re.fullmatch(r'[a-f0-9]{32}\.json', path.name):
                    continue
                request = _ws().read(path, private=True, limit=_ws().MAX_REQUEST)
                if (request.get('schema') != figma_control.SCHEMA or request.get('id') != path.stem
                        or request.get('file_key') != file_key or request.get('page_id') != page_id
                        or request.get('operation') not in set().union(*figma_control.OPERATIONS.values())):
                    continue
                journal = figma_control.journal_history(request)
                rows.append({'taskKey': request['key'], 'revision': request['revision'],
                    'operation': request['operation'], 'operationId': request['id'],
                    'state': request.get('state', 'unknown'), 'classification': journal['classification'],
                    'phase': journal['phase'], 'phases': journal['phases']})
                if len(rows) >= 80:
                    break
        states, phases, classifications = {}, {}, {}
        for row in rows:
            for counts, value in ((states, row['state']), (phases, row['phase']), (classifications, row['classification'])):
                counts[value] = counts.get(value, 0) + 1
        active = next((row for row in rows if row['state'] in {'claimed', 'pending', 'uncertain'}), None)
        stale = next((row for row in freshness if row['status'] == 'stale'), None)
        next_action = ('resolve-uncertain-operation' if active and active['state'] == 'uncertain' else
                       'wait-for-native-operation' if active else
                       'refresh-stale-task-inputs' if stale else
                       'open-matching-task' if tasks else 'prepare-task-for-scope')
        related = []
        by_key = {row['key']: row for row in tasks}
        for row in tasks:
            for edge in row.get('depends_on', []):
                target = by_key.get(edge.get('task_key'))
                related.append({'taskKey': row['key'], 'relatedTaskKey': edge['task_key'],
                    'revision': edge['revision'], 'relation': edge['relation'], 'artifact': edge['artifact'],
                    'artifactSha256': edge['artifact_sha256'], 'available': target is not None or
                    any(item.get('key') == edge['task_key'] and item.get('revision') == edge['revision']
                        for item in _ws().dependency_history(root)[0])})
        result = {'scope': {'fileKey': file_key, 'pageId': page_id, 'runtime': catalogue.get('runtime')},
            'taskCounts': {'total': len(tasks)},
            'tasks': [{'key': row['key'], 'title': row['title'], 'kind': row['kind'], 'revision': row['revision'],
                'project': row.get('project'), 'fileKey': row.get('fileKey'), 'pageId': row.get('pageId'),
                'dependsOn': row.get('depends_on', [])} for row in tasks],
            'operationCounts': {'state': states, 'phase': phases, 'classification': classifications},
            'operations': list(reversed(rows)), 'inputFreshness': freshness,
            'relatedTasks': related, 'nextAction': next_action,
            'clientStorageHistory': {'available': False, 'reason': 'Run the signed discover viewer-history operation to retrieve native file-scoped clientStorage records.'}}
        return result


def history_detail(workspace, file_key, page_id, operation_id, task_key, revision):
    """Return existing exact-scope, read-only operation detail and safe evidence projection."""
    import figma_control
    import operation_detail

    root = _ws().private_dir(workspace)
    if not re.fullmatch(r'[A-Za-z0-9]{1,128}', str(file_key)) or not _ws().local_endpoint.PAGE_ID_RE.fullmatch(str(page_id)):
        raise ValueError('Exact Figma file key and numeric page ID required')
    if not _ws().local_endpoint.OP_ID_RE.fullmatch(str(operation_id)):
        raise ValueError('Exact control operation ID required')
    with _ws().locked(root):
        catalogue = _ws().current(root, repair=False)
        request_path = _ws().child(root, '.control/requests/' + operation_id + '.json')
        request = _ws().read(request_path, private=True, limit=_ws().MAX_REQUEST)
        session_id = request.get('session_id')
        runtime = catalogue['runtime']
    if not isinstance(session_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', session_id):
        session_id = 'codex-query'
    try:
        return operation_detail.build_operation_detail(root, {'session_id': session_id,
            'file_key': file_key, 'page_id': page_id, 'runtime': runtime,
            'operation_id': operation_id, 'task_key': task_key, 'revision': revision},
            control_schema=figma_control.SCHEMA, journal_history_fn=figma_control.journal_history,
            conflict_detail_fn=figma_control.conflict_detail)
    except (operation_detail.OperationNotFoundError, operation_detail.OperationRejectedError) as error:
        raise ValueError('Operation detail rejected: ' + error.reason) from error


def refresh(workspace, alias=None):
    """Publish the plugin code of this version, with the prepared tasks made again for it, so one reopening in Figma is enough."""
    alias = _ws().validate_alias(alias) if alias is not None else None
    with _ws().locked(workspace) as root:
        before = _ws().current(root)
        implementation = _ws().trusted_sources()
    previous_generation = before.get('generation')
    kept = {}
    if before['tasks']:
        kept = _ws().replay_batch(workspace, before, implementation, keep_failed=True)['kept']
    with _ws().locked(workspace) as root:
        updated = cat = _ws().current(root)
        if not before['tasks'] or alias is not None:
            updated = _ws().publish(root, cat, alias=alias)
        active_alias = _ws()._read_workspace_alias(root)
        ret = _ws()._LAST_PUBLICATION_RETENTION.get(str(root), {})
        return {
            'manifest': str(root / 'manifest.json'),
            'manifest_name': _ws().workspace_manifest_name(active_alias),
            'alias': active_alias,
            'generation': updated['generation'],
            'previous_generation': previous_generation,
            'expected_generation': updated['generation'],
            'reopen_required': True,
            'added_generation': ret.get('added_generation', updated['generation']),
            'preserved_generations': ret.get('preserved_generations', []),
            'pruned_generations': ret.get('pruned_generations', []),
            'tasks': len(updated['tasks']),
            **({'stale_tasks': kept,
                'action': 'These prepared tasks could not be made for this version and do not run. Everything else works. Prepare them '
                          'again from their inputs, or remove them with figma_workspace.py retire.'} if kept else {}),
        }


def retire(workspace, tasks):
    selection = _ws().read(tasks, limit=32768)
    if not isinstance(selection, dict) or set(selection) != {'schema', 'tasks'} or selection['schema'] != 'draftmaru-workspace-retirement-v1':
        raise ValueError('Invalid retirement selection schema')
    selected = selection['tasks']
    if not isinstance(selected, list) or not 1 <= len(selected) <= 128:
        raise ValueError('Retirement requires 1 to 128 exact task revisions')
    expected = {}
    for row in selected:
        if not isinstance(row, dict) or set(row) != {'key', 'revision'}:
            raise ValueError('Invalid retirement task row')
        key, revision = row['key'], row['revision']
        if not isinstance(key, str) or not re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*', key) or len(key) > 64 or key in expected or not isinstance(revision, str) or not _ws().local_endpoint.SHA256_RE.fullmatch(revision):
            raise ValueError('Invalid or duplicate retirement key or revision')
        expected[key] = revision
    with _ws().locked(workspace) as root:
        catalogue = _ws().current(root, repair=False)
        rows = {row['key']: row for row in catalogue['tasks']}
        if any(key not in rows or rows[key]['revision'] != revision for key, revision in expected.items()):
            raise ValueError('Retirement conflict: unknown task or stale revision; list the workspace')
        _ws().require_idle_publication(root)
        directory = _ws().child(root, '.control')
        marker = _ws().child(root, '.control/uncertainty.json')
        if marker.exists():
            CONTROL_SCHEMA = _ws().local_endpoint.CONTROL_SCHEMA
            pending = _ws().read(marker, private=True, limit=1_000_000)
            if not isinstance(pending, dict) or pending.get('schema') != CONTROL_SCHEMA or not isinstance(pending.get('operations'), dict):
                raise ValueError('Invalid private uncertainty marker')
            uncertain = bool(pending['operations'])
        else:
            uncertain = any(request.get('state') == 'uncertain' and request.get('operation') != 'read'
                for request in (_ws().read(path, private=True, limit=_ws().MAX_REQUEST) for path in _ws().child(directory, 'requests').glob('*.json')))
        if uncertain:
            raise ValueError('Retirement blocked: native mutation remains uncertain; re-read the native state')
        remaining = [row for row in catalogue['tasks'] if row['key'] not in expected]
        for row in remaining:
            _ws().published_artifacts(root, row, _ws().trusted_sources())
        record = {'schema': _ws().RETIREMENT_RECORD_SCHEMA,
            'created_at': datetime.now(timezone.utc).isoformat(), 'before_generation': catalogue['generation'],
            'catalogue_before': catalogue, 'retired_tasks': [rows[key] for key in expected]}
        records = _ws().private_dir(_ws().child(root, '.retired'), create=True)
        record_path = records / (uuid.uuid4().hex + '.json')
        if _ws().private_io.has_user_symlink_ancestor(record_path):
            raise ValueError('Refusing symlink ancestor for retirement record')
        _ws().private_io.write_private_new(record_path.parent.resolve(strict=True) / record_path.name, _ws().encode(record))
        before = _ws().regular(root / 'catalogue.json', private=True).read_bytes()
        manifest_before = _ws().regular(root / 'manifest.json', private=True).read_bytes()
        try:
            result = _ws().publish(root, {**catalogue, 'tasks': remaining})
        except Exception:
            # The manifest is the commit point; retain the intent record on failure.
            if _ws().regular(root / 'manifest.json', private=True).read_bytes() == manifest_before:
                _ws().atomic(root / 'catalogue.json', before)
            raise
        ret = _ws()._LAST_PUBLICATION_RETENTION.get(str(root), {})
        return {'retired': selected, 'record': str(record_path), 'generation': result['generation'],
            'previous_generation': catalogue['generation'], 'expected_generation': result['generation'],
            'reopen_required': True,
            'added_generation': ret.get('added_generation', result['generation']),
            'preserved_generations': ret.get('preserved_generations', []),
            'pruned_generations': ret.get('pruned_generations', []),
            'manifest': str(root / 'manifest.json')}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('init', allow_abbrev=False)
    create.add_argument('--workspace', required=True)
    identity = create.add_mutually_exclusive_group(required=True)
    identity.add_argument('--id-from', help='manifest.json that Figma made with its New plugin dialog')
    identity.add_argument('--new-id', action='store_true', help='make an ID here; an existing workspace keeps its own')
    create.add_argument('--alias')
    remember = commands.add_parser('remember', allow_abbrev=False, help='Remember this workspace on this PC')
    remember.add_argument('--workspace', type=Path, required=True)
    remember.add_argument('--default', dest='set_default', action='store_true', help='Select it as the PC default')
    remember.add_argument('--alias')
    build = commands.add_parser('prepare', allow_abbrev=False)
    for option in ('workspace', 'key', 'title', 'kind'):
        build.add_argument('--' + option, required=True)
    build.add_argument('--project')
    build.add_argument('--thread-id')
    build.add_argument('--replace-expected')
    build.add_argument('--depends-on')
    _ws()._add_prepare_input_args(build)
    build.add_argument('--preview', action='store_true', help='Preview generation churn without publishing')
    refreshing = commands.add_parser('refresh', allow_abbrev=False)
    refreshing.add_argument('--workspace', required=True)
    refreshing.add_argument('--alias')
    replaying = commands.add_parser('replay', allow_abbrev=False)
    for option in ('workspace', 'key', 'expected-revision'):
        replaying.add_argument('--' + option, required=True)
    replaying_batch = commands.add_parser('replay-batch', allow_abbrev=False)
    replaying_batch.add_argument('--workspace', required=True)
    replaying_batch.add_argument('--catalogue')
    replaying_batch.add_argument('--expected-implementation')
    listing = commands.add_parser('list', allow_abbrev=False)
    listing.add_argument('--workspace', required=True)
    reporting = commands.add_parser('activity', allow_abbrev=False)
    reporting.add_argument('--workspace', required=True)
    reporting.add_argument('--file-key', required=True)
    reporting.add_argument('--page-id', required=True)
    detail = commands.add_parser('history-detail', allow_abbrev=False)
    for option in ('workspace', 'file-key', 'page-id', 'operation-id', 'task-key', 'revision'):
        detail.add_argument('--' + option, required=True)
    retiring = commands.add_parser('retire', allow_abbrev=False)
    retiring.add_argument('--workspace', required=True)
    retiring.add_argument('--tasks', required=True)
    values = list(sys.argv[1:] if argv is None else argv)
    separator = values.index('--') if '--' in values else len(values)
    args = parser.parse_args(values[:separator])
    if os.name != 'posix' or fcntl is None:
        print('figma-workspace: private workspaces need macOS or Linux. On Windows, use WSL2: docs/installation.md#windows', file=sys.stderr)
        return 2
    try:
        if args.command == 'init':
            if separator != len(values):
                raise ValueError('init does not accept generator arguments')
            result = _ws().init(args.workspace, args.id_from, alias=args.alias)
        elif args.command == 'remember':
            if separator != len(values):
                raise ValueError('remember does not accept generator arguments')
            alias_val = _ws().validate_alias(args.alias) if args.alias is not None else None
            if not _ws().workspace_registry.register_workspace(args.workspace, set_default=args.set_default):
                raise ValueError('Cannot remember workspace. Check its initialized files and the privacy and validity of the PC registry.')
            result = {'remembered': True, 'workspace': str(args.workspace.resolve()), **({'alias': alias_val} if alias_val else {})}
            if alias_val and _ws().workspace_registry.inspect_workspace_dir(args.workspace).get('alias') != alias_val:
                result.update(_ws().refresh(args.workspace, alias=alias_val))
        elif args.command == 'refresh':
            if separator != len(values):
                raise ValueError('refresh does not accept generator arguments')
            result = _ws().refresh(args.workspace, alias=args.alias)
        elif args.command == 'replay':
            if separator != len(values):
                raise ValueError('replay does not accept new generator arguments')
            result = _ws().replay(args.workspace, args.key, args.expected_revision)
        elif args.command == 'replay-batch':
            if separator != len(values):
                raise ValueError('replay-batch does not accept new generator arguments')
            ws_root = _ws().private_dir(args.workspace)
            expected_impl = args.expected_implementation or _ws().trusted_sources()
            if args.catalogue:
                expected_catalogue = _ws().read(Path(args.catalogue), private=True, limit=1_000_000)
            else:
                with _ws().locked(ws_root) as root:
                    expected_catalogue = _ws().current(root, repair=False)
            result = _ws().replay_batch(args.workspace, expected_catalogue, expected_impl)
        elif args.command == 'retire':
            if separator != len(values):
                raise ValueError('retire does not accept generator arguments')
            result = _ws().retire(args.workspace, args.tasks)
        elif args.command == 'activity':
            if separator != len(values):
                raise ValueError('activity does not accept generator arguments')
            result = _ws().activity(args.workspace, args.file_key, args.page_id)
        elif args.command == 'history-detail':
            if separator != len(values):
                raise ValueError('history-detail does not accept generator arguments')
            result = _ws().history_detail(args.workspace, args.file_key, args.page_id,
                args.operation_id, args.task_key, args.revision)
        elif args.command == 'prepare':
            if separator == len(values):
                raise ValueError('prepare requires literal -- before trusted generator flags')
            result = _ws().prepare(args.workspace, args.key, args.title, args.kind, values[separator + 1:], args.project, args.thread_id, args.replace_expected,
                depends_on=_ws().read(args.depends_on, limit=1_000_000) if args.depends_on else None,
                input_record=_ws().read(args.input_record, limit=1_000_000) if args.input_record else None,
                input_root=args.input_root,
                preview=args.preview)
        else:
            if separator != len(values):
                raise ValueError('list does not accept generator arguments')
            result = _ws().list_tasks(args.workspace)
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except ValueError as error:
        print('figma-workspace: ' + str(error), file=sys.stderr)
        return 2
    except (OSError, KeyError, TypeError, subprocess.TimeoutExpired):
        print('figma-workspace: preparation rejected; verify private ownership, exact arguments, source admission and current revision', file=sys.stderr)
        return 2
