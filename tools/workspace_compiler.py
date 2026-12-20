"""Workspace plugin compiler, atomic publisher, and replay batch runner."""
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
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


def _plan_generation_retention(workspace, new_generation=None, keep_previous=None):
    if keep_previous is None:
        keep_previous = _ws()._KEEP_PREVIOUS_GENERATIONS
    gens_root = workspace / '.generations'
    existing = []
    if gens_root.is_dir() and not gens_root.is_symlink():
        existing = [
            p for p in gens_root.iterdir()
            if p.name != new_generation and p.is_dir() and not p.is_symlink() and re.fullmatch(r'[a-f0-9]{32}', p.name)
        ]
        existing.sort(key=lambda p: p.stat().st_mtime_ns, reverse=True)
    existing_ids = [p.name for p in existing]
    kept_old = existing_ids[:keep_previous]
    pruned = existing_ids[keep_previous:]
    preserved = ([new_generation] if new_generation else []) + kept_old
    return {
        'existing_generations': existing_ids,
        'preserved_generations': preserved,
        'pruned_generations': pruned,
    }




def paired_compile(options, output, plugin_id):
    from figma_bridge import compile_plugin
    connection = _ws().read(Path(options['--paired-state']) / 'connection.json', private=True, limit=1_000_000)
    owner = connection.get('identity', {})
    if owner.get('plugin_id') != plugin_id or owner.get('resolved_sha256') != options.get('--reviewed-sha256') or owner.get('resolved_sha256') != _ws().digest(Path(options['--input']).read_bytes()):
        raise ValueError('Paired state identity or reviewed source differs from the workspace')
    if not re.fullmatch(r'[A-Za-z0-9]+', str(owner.get('file_key', ''))) or not _ws().local_endpoint.PAGE_ID_RE.fullmatch(str(owner.get('page_id', ''))):
        raise ValueError('Paired state requires exact native file and page pins')
    token = connection.get('token')
    if not isinstance(token, str) or not _ws().local_endpoint.SHA256_RE.fullmatch(token):
        raise ValueError('Invalid private paired capability')
    sync_port, preview_port = _ws().checked_port(connection['sync_port']), _ws().checked_port(connection['preview_port'])
    import http.client
    client = http.client.HTTPConnection(_ws().local_endpoint.ORIGIN_HOST, sync_port, timeout=_ws().local_endpoint.timeout_seconds('request'))
    try:
        # Invalid shape is rejected before native snapshots or project state can be applied.
        client.request('POST', '/sync', b'{}', {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        response = client.getresponse()
        body = response.read(_ws().runtime_limits.NETWORK['maxErrorResponseBytes'])
        if response.status != 409 or json.loads(body) != {'error': 'Expected the paired native snapshot.'}:
            raise ValueError('Existing paired endpoint did not authenticate the expected protocol')
    finally:
        client.close()
    project = Path(owner.get('project', '')).resolve(strict=True)
    product = options.get('--product-graph')
    if product and Path(product).resolve() != project / 'graph.json':
        raise ValueError('Paired production graph differs from its owner')
    if not options.get('--selection') and (options.get('--batch') or options.get('--asset-receipts')):
        raise ValueError('Asset receipts require selected production admission')
    config = {'url': _ws().local_endpoint.origin(sync_port) + '/sync', 'preview_url': _ws().local_endpoint.origin(preview_port) + '/',
              'file_key': owner['file_key'], 'page_id': owner['page_id'], 'token': token}
    try:
        compile_plugin(options['--input'], options['--reviewed-sha256'], output, plugin_id,
            local_sync=config, technical_existing=not options.get('--selection'), selection_path=options.get('--selection'),
            product_graph=project / 'graph.json' if options.get('--selection') else None,
            batch_path=options.get('--batch'), asset_receipts=options.get('--asset-receipts'))
    except (ValueError, OSError, TypeError, KeyError) as error:
        raise ValueError('Trusted paired generator rejected its source admission') from error
    return owner['file_key'], owner['page_id']


def _run_graph_sync(kind, options, output, plugin_id):
    import graph_sync
    try:
        if kind == 'discover':
            file_key = options.get('--file-key')
            page_id = options.get('--page-id')
            if not file_key or not page_id:
                raise ValueError('explicit native file and page IDs required')
            graph_sync.discovery_bundle(
                file_key,
                page_id,
                list(options.get('--include-page-id') or []),
                str(output),
                plugin_id,
                options.get('--api-probe'),
                options.get('--read-measure'),
            )
        else:
            graph_path = options.get('--graph')
            native_readback = options.get('--native-readback')
            pairing = graph_sync.read(options['--pairing']) if options.get('--pairing') else None
            if not graph_path or (not native_readback and not pairing):
                raise ValueError('provide --native-readback or --pairing')
            graph_sync.export_bundle(
                graph_path,
                str(output),
                str(output / 'web-module.mjs'),
                graph_sync.read(native_readback) if native_readback else None,
                pairing,
                plugin_id,
                bool(options.get('--adopt')),
                graph_sync.read(options['--import-report']) if options.get('--import-report') else None,
            )
    except (ValueError, KeyError, OSError, RuntimeError, TypeError) as error:
        raise ValueError('Trusted generator rejected the task; verify its source pins and admission requirements') from error
    return output


def generate(kind, args, options, output, plugin_id):
    file_key = page_id = None
    if kind == 'native-edit' and '--recipe' in options:
        import workspace_recipes
        bundle = workspace_recipes.prepare_relay_example(options, output, plugin_id)
    elif kind == 'native-edit' and set(options) != {'--plan'}:
        raise ValueError('Native edit requires --plan or a scoped bundled example')
    elif kind == 'import' and '--paired-state' in options:
        file_key, page_id = _ws().paired_compile(options, output, plugin_id)
        bundle = output
    elif kind in ('discover', 'sync') and _ws().ROOT == _ws()._INSTALL_ROOT:
        bundle = _ws()._run_graph_sync(kind, options, output, plugin_id)
    else:
        if kind == 'import':
            command, tail, bundle = 'figma_bridge.py', args, output
        elif kind == 'review':
            portable = []
            for option, value in options.items():
                if option not in ('--pair-dir', '--receiver-port'):
                    portable.extend([option, value])
            command, tail, bundle = 'figma_draft.py', ['prepare', *portable], output / 'plugin'
        elif kind == 'native-edit':
            command, tail, bundle = 'native_edit.py', ['prepare', *args], output
        elif kind == 'discover':
            command, tail, bundle = 'graph_sync.py', ['discover', *args], output
        else:
            command, tail, bundle = 'graph_sync.py', ['export', *args, '--web-module', str(output / 'web-module.mjs')], output
        generator_env = None
        if kind == 'native-edit' and not os.environ.get('FIGMA_FLOW_BOOKING_APK'):
            # The compiler runs in the install directory, outside the calling project's selection.
            plan = _ws().read(Path(options['--plan']))
            if isinstance(plan, dict) and isinstance(plan.get('platform_review'), dict) and plan['platform_review'].get('runs'):
                from platform_target import previous
                selected = previous('android').get('FIGMA_FLOW_BOOKING_APK')
                if selected:
                    generator_env = {**os.environ, 'FIGMA_FLOW_BOOKING_APK': selected}
        result = subprocess.run([sys.executable, '-B', str(_ws().ROOT / 'tools' / command), *tail,
            '--out', str(output), '--plugin-id', plugin_id], cwd=_ws().ROOT, capture_output=True, timeout=180,
            env=generator_env)
        if result.returncode:
            raise ValueError('Trusted generator rejected the task; verify its source pins and admission requirements')
    if kind == 'review' and ('--pair-dir' in options or '--receiver-port' in options):
        if options.get('--selection'):
            raise ValueError('Selected production uses its own verifier; exploratory receiver pairing is unsupported')
        if not options.get('--pair-dir') or not options.get('--receiver-port'):
            raise ValueError('Paired review requires both --pair-dir and --receiver-port')
        from figma_draft import ui_html
        packet = _ws().read(output / 'packet.json')
        if not packet.get('fileKey'):
            raise ValueError('Paired review requires an explicit checked Figma file target')
        pair_dir = _ws().private_dir(options['--pair-dir'])
        pair_identity = {'schema': 'figma-flow-workspace-review-pair-v1', 'plugin_id': plugin_id,
                         'fileKey': packet['fileKey'], 'packet_sha256': packet['packet_sha256'],
                         'receiver_port': int(options['--receiver-port'])}
        owner_path = pair_dir / 'identity.json'
        if owner_path.exists() and _ws().read(owner_path, private=True, limit=4096) != pair_identity:
            raise ValueError('Review pairing belongs to a different file, packet, port or plugin')
        capability = pair_dir / 'capability'
        if not capability.exists():
            _ws().atomic(capability, secrets.token_hex(32).encode())
        token = _ws().regular(capability, private=True, limit=128).read_text().strip()
        if not _ws().local_endpoint.SHA256_RE.fullmatch(token):
            raise ValueError('Invalid private review capability')
        if not owner_path.exists():
            _ws().atomic(owner_path, _ws().encode(pair_identity))
        paired = output / 'paired-plugin'
        paired.mkdir(mode=0o700)
        for name in ('code.js', 'manifest.json'):
            _ws().atomic(paired / name, _ws().regular(bundle / name).read_bytes())
        _ws().atomic(paired / 'ui.html', ui_html({'url': _ws().local_endpoint.origin(options['--receiver-port']) + '/draft-readback', 'capability': token}, review=packet).encode())
        paired_manifest = _ws().read(paired / 'manifest.json')
        paired_manifest['networkAccess']['devAllowedDomains'] = [_ws().local_endpoint.origin(options['--receiver-port'])]
        _ws().atomic(paired / 'manifest.json', _ws().encode(paired_manifest))
        bundle = paired
    manifest = _ws().read(bundle / 'manifest.json')
    if manifest.get('id') != plugin_id or manifest.get('main') != 'code.js' or manifest.get('ui') != 'ui.html' or manifest.get('api') != '1.0.0' or manifest.get('editorType') != ['figma'] or manifest.get('documentAccess') != 'dynamic-page':
        raise ValueError('Generated plugin identity or entry contract differs from this workspace')
    domains = _ws().network(manifest)
    _ws().regular(bundle / 'code.js')
    _ws().regular(bundle / 'ui.html')
    if kind == 'sync':
        data = _ws().read(output / 'native-plan.json')
        file_key, page_id, identity = data['file_key'], data['page_id'], data
    elif kind == 'review':
        data = _ws().read(output / 'packet.json')
        file_key, identity = data.get('fileKey'), {key: value for key, value in data.items() if key != 'prepared_at'}
        if '--pair-dir' in options:
            identity = {'packet': identity, 'capability_sha256': _ws().digest(_ws().regular(Path(options['--pair-dir']) / 'capability', private=True).read_bytes())}
    elif kind == 'native-edit':
        identity = _ws().read(output / 'native-edit-plan.json')
        file_key, page_id = identity['file_key'], identity['page_id']
    elif kind == 'discover':
        file_key, page_id = options.get('--file-key'), options.get('--page-id')
        identity = options
    else:
        identity = _ws().read(output / 'reviewed-payload.json')
    return bundle, file_key, page_id, domains, _ws().digest(_ws().encode(identity))




def replay_batch(workspace, expected_catalogue, expected_implementation):
    """Regenerate stale task bundles in one private batch and publish one generation."""
    import input_effect
    if not isinstance(expected_catalogue, dict) or not re.fullmatch(r'[a-f0-9]{64}', str(expected_implementation)):
        raise ValueError('A signed workspace snapshot and trusted implementation digest are required')
    expected_signature = expected_catalogue.get('signature')
    if not isinstance(expected_signature, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_signature):
        raise ValueError('A signed workspace snapshot is required')
    with _ws().locked(workspace) as root:
        catalogue = _ws().current(root, repair=False)
        if (not hmac.compare_digest(expected_signature, _ws().sign_catalogue(root, expected_catalogue)['signature'])
                or not hmac.compare_digest(expected_signature, catalogue['signature'])
                or expected_catalogue.get('generation') != catalogue['generation']
                or expected_catalogue.get('plugin_id') != catalogue['plugin_id']):
            raise ValueError('Workspace changed before native batch replay; inspect current tasks before retrying')
        if _ws().trusted_sources() != expected_implementation:
            raise ValueError('Trusted implementation changed before native batch replay')
        _ws().require_idle_publication(root)
        history, _ = _ws().dependency_history(root)
        original_tasks = catalogue['tasks']
        normalized = _ws().normalize_task_dependencies(original_tasks, history=history)
        if normalized != original_tasks:
            raise ValueError('Task dependencies changed during native batch preflight')

        admissions = {}
        for task in original_tasks:
            if 'generator_args' not in task or 'input_pins' not in task:
                raise ValueError('Legacy task has no replay arguments; prepare with original admission')
            _ws().task_artifacts(root, task)
            args, options, pins = _ws().arguments(task['kind'], task['generator_args'], create_pair=False)
            if pins != task['input_pins']:
                raise ValueError('Prepared task inputs changed; obtain fresh admission')
            record = _ws().task_input_record(root, task)
            pinned = input_effect.summarize_input_record(record) if record is not None else None
            if task.get('input_root') is not None and pinned is None:
                raise ValueError('Task input root has no admitted input record')
            payload = {'kind': task['kind'], 'args': args, 'pins': pins,
                'title': _ws().label(task['title'], 'task title', 160),
                'project': _ws().label(task.get('project'), 'project label', 120) if task.get('project') else '',
                'threadId': _ws().thread_identity(task.get('threadId')) if task.get('threadId') is not None else None}
            if 'depends_on' in task:
                payload['depends_on'] = task['depends_on']
            if pinned is not None:
                payload['input_record'] = pinned['sha256']
            if task.get('input_root') is not None:
                payload['input_root'] = str(input_effect._root(task['input_root']))
            request_sha = _ws().digest(_ws().encode(payload))
            if task.get('request_sha256') is not None and task['request_sha256'] != request_sha:
                raise ValueError('Task admission request changed; prepare a fresh admitted task')
            admissions[task['key']] = (args, options, pins, request_sha, record, pinned)

        with tempfile.TemporaryDirectory(prefix='.replay-batch-', dir=root) as temporary:
            batch = Path(temporary)
            next_tasks, staged, replayed_count = [], [], 0
            for index, task in enumerate(original_tasks):
                if task.get('generator_sha256') == expected_implementation:
                    next_tasks.append(task)
                    continue
                replayed_count += 1
                args, options, pins, request_sha, record, pinned = admissions[task['key']]
                task_stage = batch / f'task-{index:04d}'
                bundle, file_key, page_id, domains, source_sha = _ws().generate(
                    task['kind'], args, options, task_stage, catalogue['plugin_id'])
                if _ws().arguments(task['kind'], args, create_pair=False)[2] != pins:
                    raise ValueError('Task inputs changed during native batch replay')
                nested_pins = _ws().source_inputs(task_stage)
                if nested_pins != task.get('source_input_pins', []):
                    raise ValueError('Task source pins changed during native batch replay; re-admit this task')
                if file_key != task.get('fileKey') or page_id != task.get('pageId'):
                    raise ValueError('Task destination changed during native batch replay; re-admit this task')
                if task.get('input_root') is not None and input_effect.freshness(record, task['input_root'])['status'] != 'current':
                    raise ValueError('Task input sources changed during native batch replay; admit a fresh record')
                if pinned is not None:
                    _ws().atomic(bundle / 'input-record.json', pinned['bytes'])
                revision = _ws().digest(_ws().encode({'request': request_sha, 'source': source_sha,
                    'generators': expected_implementation, 'source_inputs': nested_pins}))
                if revision == task['revision']:
                    next_tasks.append({**task, 'generator_sha256': expected_implementation})
                    continue
                _ws().private_tree(task_stage)
                relative = '.tasks/' + uuid.uuid4().hex
                bundle_relative = str(bundle.relative_to(task_stage)) or '.'
                replayed = {**task, 'generator_args': args, 'input_pins': pins,
                    'source_input_pins': nested_pins, 'generator_sha256': expected_implementation,
                    'fileKey': file_key, 'pageId': page_id, 'revision': revision,
                    'request_sha256': request_sha, 'artifact_dir': relative,
                    'bundle_relative': bundle_relative, 'domains': domains,
                        'artifact_hashes': {name: _ws().digest(_ws().regular(bundle / name, private=True).read_bytes())
                        for name in _ws().DEPENDENCY_ARTIFACTS}}
                next_tasks.append(replayed)
                staged.append((task_stage, relative))

            if _ws().trusted_sources() != expected_implementation:
                raise ValueError('Trusted implementation changed during native batch replay')
            normalized = _ws().normalize_task_dependencies(next_tasks, history=history)
            if any(before.get('depends_on') != after.get('depends_on')
                   for before, after in zip(original_tasks, normalized)):
                raise ValueError('Task dependencies changed during native batch replay; re-admit dependent tasks')
            _ws().require_idle_publication(root)
            latest = _ws().current(root, repair=False)
            if (latest['generation'] != catalogue['generation']
                    or not hmac.compare_digest(latest['signature'], catalogue['signature'])):
                raise ValueError('Workspace changed during native batch replay; inspect current tasks before retrying')

            manifest_before = _ws().regular(root / 'manifest.json', private=True).read_bytes()
            catalogue_path = root / 'catalogue.json'
            catalogue_before = _ws().regular(catalogue_path, private=True).read_bytes() if catalogue_path.exists() else None
            promoted = []
            try:
                for task_stage, relative in staged:
                    destination = _ws().child(root, relative)
                    _ws().private_dir(destination.parent)
                    if destination.exists():
                        raise ValueError('Replay artifact identity collision; retry the batch')
                    os.replace(task_stage, destination)
                    promoted.append((destination, task_stage))
                published = _ws().publish(root, {**catalogue, 'tasks': normalized},
                    expected_implementation=expected_implementation)
            except Exception:
                manifest_after = _ws().regular(root / 'manifest.json', private=True).read_bytes()
                if manifest_after == manifest_before:
                    rollback_errors = []
                    for destination, task_stage in reversed(promoted):
                        if destination.exists() and not task_stage.exists():
                            try:
                                os.replace(destination, task_stage)
                            except OSError:
                                rollback_errors.append(destination.name)
                    if catalogue_before is not None:
                        _ws().atomic(catalogue_path, catalogue_before)
                    elif catalogue_path.exists():
                        catalogue_path.unlink()
                    if rollback_errors:
                        raise ValueError('Batch publication failed; staged artifacts need workspace inspection')
                    raise
                committed = _ws().current(root, repair=False)
                if (committed.get('tasks') != normalized
                        or committed.get('runtime', {}).get('implementation') != expected_implementation):
                    raise ValueError('Native batch publication outcome is uncertain; inspect the workspace before retrying')
                published = committed
            committed = _ws().current(root, repair=False)
            if (committed['generation'] != published['generation']
                    or committed.get('tasks') != normalized
                    or committed.get('runtime', {}).get('implementation') != expected_implementation):
                raise ValueError('Native batch publication did not match the validated task snapshot')
            return {'generation': committed['generation'], 'replayed': replayed_count,
                'tasks': len(normalized)}


def replay(workspace, key, expected_revision):
    with _ws().locked(workspace) as root:
        catalogue = _ws().current(root)
        row = next((row for row in catalogue['tasks'] if row['key'] == key), None)
        if not row or row['revision'] != expected_revision:
            raise ValueError('Stale task revision; list the workspace before replay')
        if 'generator_args' not in row or 'input_pins' not in row:
            raise ValueError('Legacy task has no replay arguments; prepare with original admission')
        _ws().task_artifacts(root, row)
        input_record = _ws().task_input_record(root, row)
        args = row['generator_args']
    return _ws().prepare(workspace, key, row['title'], row['kind'], args,
                   row.get('project'), row.get('threadId'), expected_revision, infer_thread=False,
                   depends_on=row.get('depends_on'), input_record=input_record, input_root=row.get('input_root'))


def task_artifacts(workspace, task):
    if _ws().task_input_freshness(workspace, task)['status'] == 'stale':
        raise _ws()._build_stale_inputs_error(
            workspace, task,
            [{'flag': 'input-record', 'basename': 'input-record.json', 'pinned_sha256': None, 'current_sha256': None}],
            stage='input-record',
        )
    try:
        _ws().check_source_pins(task.get('source_input_pins', []))
    except ValueError as err:
        if 'Source inputs changed' in str(err):
            raise _ws()._build_stale_inputs_error(
                workspace, task,
                [{'flag': 'source-pin', 'basename': 'source-inputs.json', 'pinned_sha256': None, 'current_sha256': None}],
                stage='source-pins',
            ) from None
        raise
    if 'generator_args' in task:
        _, _, pins = _ws().arguments(task['kind'], task['generator_args'], create_pair=False)
        if pins != task.get('input_pins'):
            raise _ws()._build_stale_inputs_error(workspace, task, _ws()._changed_input_pins(task, pins), stage='input-pins')
    relative = task['artifact_dir']
    if not re.fullmatch(r'\.tasks/[a-f0-9]{32}', relative):
        raise ValueError('Task artifact path escapes the private catalogue')
    folder = _ws().private_dir(_ws().child(workspace, relative))
    bundle_relative = task['bundle_relative']
    if bundle_relative not in ('.', 'plugin', 'paired-plugin'):
        raise ValueError('Unsupported task bundle entry')
    bundle = _ws().child(folder, bundle_relative)
    if set(task['artifact_hashes']) != set(_ws().DEPENDENCY_ARTIFACTS):
        raise ValueError('Prepared task artifact coverage is incomplete')
    for name, sha in task['artifact_hashes'].items():
        if name not in _ws().DEPENDENCY_ARTIFACTS or _ws().digest(_ws().regular(bundle / name, private=True).read_bytes()) != sha:
            raise ValueError('Prepared task artifacts changed; prepare a fresh admitted task')
    return bundle


def task_input_record(workspace, task):
    pin = task.get('input_record')
    if pin is None:
        return None
    if (not isinstance(pin, dict) or set(pin) != {'artifact', 'sha256'}
            or pin['artifact'] != 'input-record.json' or not isinstance(pin['sha256'], str)
            or not re.fullmatch(r'[a-f0-9]{64}', pin['sha256'])
            or not isinstance(task.get('artifact_dir'), str)
            or not re.fullmatch(r'\.tasks/[a-f0-9]{32}', task['artifact_dir'])
            or task.get('bundle_relative') not in ('.', 'plugin', 'paired-plugin')):
        raise ValueError('Invalid task input record pin')
    folder = _ws().private_dir(_ws().child(Path(workspace), task['artifact_dir']))
    raw = _ws().regular(_ws().child(folder, task['bundle_relative']) / pin['artifact'], private=True, limit=1_000_000).read_bytes()
    if _ws().digest(raw) != pin['sha256']:
        raise ValueError('Task input record changed; prepare a fresh admitted record')
    record = json.loads(raw)
    import input_effect  # Imported where a task has an input record: it is a fifth of every command's start-up.
    input_effect.summarize_input_record(record)
    return record


def task_input_freshness(workspace, task):
    """Read exact pinned input bytes without repairing state or revealing private roots."""
    result = {'taskKey': task['key'], 'revision': task['revision'], 'status': 'unverified', 'changed': []}
    record = _ws().task_input_record(workspace, task)
    if record is None or task.get('input_root') is None:
        return result
    import input_effect
    state = input_effect.freshness(record, task['input_root'])
    return {**result, 'status': state['status'],
            'changed': [input_effect._safe_ref(path) for path in state['changed']]}


def task_surface(kind, code, original_html, *, shared=False):
    """Rebuild presentation from admitted data without replacing its pinned native handler."""
    if kind == 'review':
        from figma_draft import review_page_name, review_thumbnails
        if not code.startswith('const DRAFT='):
            raise ValueError('Unknown prepared review entry')
        packet, _ = json.JSONDecoder().raw_decode(code[len('const DRAFT='):])
        pair_line = re.search(r'^const PAIR = (.*);$', original_html, re.M)
        if not pair_line:
            raise ValueError('Unknown review pairing contract')
        pair = json.loads(pair_line[1])
        candidates = []
        for candidate in packet['candidates']:
            previews = [{'viewport': viewport, 'src': 'data:image/png;base64,' + data}
                        for viewport, data in review_thumbnails(packet, candidate)]
            candidates.append({'title': candidate['title'], 'previews': previews})
        cover = [{'title': entry['title'], 'src': entry['previews'][0]['src']}
                 for entry in candidates[:2] if entry['previews']]
        model = {'candidates': candidates, 'pair': pair, 'filePinned': bool(packet.get('fileKey')),
                 'pageName': review_page_name(packet, localized='\nvar FLOW_REVIEW_NATIVE_MESSAGES = ' in code),
                 'selectedProduction': packet.get('scope') == 'selected-production', 'scope': packet['scope'], 'sourceSelection': packet.get('sourceSelection')}
        from plugin_panel import render_app
        return {'preview': cover}, render_app('review', model, shared=shared)
    if kind == 'import':
        from plugin_panel import render_app
        payload, _ = json.JSONDecoder().raw_decode(code.split('\nconst PAYLOAD = ', 1)[1])
        facts = {'productionAdmitted': bool(payload.get('native_admission') and payload.get('selected_direction')),
                 'sourceSha256': payload['source_sha256']}
        return facts, render_app('import', shared=shared)
    match = re.search(r'<script id="graph-panel-config" type="application/json">(.*?)</script>', original_html, re.S)
    if not match:
        raise ValueError('Unknown prepared graph panel')
    from plugin_panel import render_app
    return {}, render_app('graph', json.loads(match[1]), shared=shared)


def normalize_task_dependencies(tasks, dependencies=None, *, history=()):
    """Validate explicit uses-output edges. Same project does not create an edge."""
    if not isinstance(tasks, list):
        raise ValueError('Task dependency catalogue required')
    by_key = {}
    for task in tasks:
        key = task.get('key') if isinstance(task, dict) else None
        if not isinstance(key, str) or key in by_key:
            raise ValueError('duplicate or invalid task')
        by_key[key] = task
    if dependencies is not None and not isinstance(dependencies, dict):
        raise ValueError('Task dependencies must be a map')
    provided = dependencies or {}
    historical = {(row['key'], row['revision']): row for row in history}
    normalized = []
    outgoing = {}
    for task in tasks:
        explicit = task['key'] in provided or 'depends_on' in task
        raw = provided[task['key']] if task['key'] in provided else task.get('depends_on', [])
        if not isinstance(raw, list):
            raise ValueError('Task dependencies must be a list')
        edges = []
        seen = set()
        for edge in raw:
            if not isinstance(edge, dict) or set(edge) != {'task_key', 'revision', 'relation', 'artifact', 'artifact_sha256'}:
                raise ValueError('Invalid task dependency')
            target = edge['task_key']
            if any(not isinstance(edge[field], str) for field in edge):
                raise ValueError('Invalid task dependency field type')
            if not re.fullmatch(r'[a-f0-9]{64}', edge['artifact_sha256']):
                raise ValueError('Invalid task dependency artifact digest')
            if target == task['key']:
                raise ValueError(f'self edge: {task["key"]}')
            pinned = historical.get((target, edge['revision']))
            if target not in by_key and pinned is None:
                raise ValueError(f'missing target: {target}')
            if edge['relation'] != _ws().DEPENDENCY_RELATION:
                raise ValueError(f'unsupported dependency relation: {edge["relation"]}')
            if target in by_key and edge['revision'] == by_key[target].get('revision'):
                pinned = by_key[target]
            if pinned is None:
                raise ValueError(f'dependency revision is not current: {target}')
            artifact = edge['artifact']
            if not isinstance(artifact, str) or artifact not in _ws().DEPENDENCY_ARTIFACTS:
                raise ValueError(f'unregistered artifact: {artifact}')
            digest_value = edge['artifact_sha256']
            if pinned.get('artifact_hashes', {}).get(artifact) != digest_value:
                raise ValueError(f'artifact hash mismatch: {target}/{artifact}')
            identity = (target, edge['revision'], edge['relation'], artifact, digest_value)
            if identity in seen:
                raise ValueError(f'duplicate edge: {task["key"]} -> {target}')
            seen.add(identity)
            edges.append(dict(edge))
        outgoing[task['key']] = [item['task_key'] for item in edges]
        if explicit:
            stored = dict(task)
            stored['depends_on'] = edges
            normalized.append(stored)
        else:
            normalized.append(task)
    visiting, visited = set(), set()

    def walk(key):
        if key in visiting:
            raise ValueError(f'cycle: {key}')
        if key in visited:
            return
        visiting.add(key)
        for target in outgoing.get(key, []):
            walk(target)
        visiting.remove(key)
        visited.add(key)

    for key in outgoing:
        walk(key)
    return normalized


def dependency_history(workspace):
    """Use committed signed pins and retirement archives, never uncommitted generations."""
    previous = _ws().current(workspace, repair=False) if (workspace / 'manifest.json').exists() else None
    history = list(previous.get('dependency_artifacts', [])) + previous['tasks'] if previous else []
    retired = {}
    records = _ws().child(workspace, '.retired')
    if records.exists():
        entries = [_ws().read(path, private=True) for path in sorted(_ws().private_dir(records).glob('*.json'))]
        if any(not isinstance(record, dict) or not isinstance(record.get('created_at'), str) for record in entries):
            raise ValueError('Invalid retirement archive')
        for record in sorted(entries, key=lambda item: item['created_at']):
            archived = record.get('catalogue_before') if isinstance(record, dict) else None
            if (not isinstance(record, dict) or record.get('schema') != _ws().RETIREMENT_RECORD_SCHEMA
                    or not isinstance(archived, dict)
                    or archived.get('schema') != _ws().SCHEMA
                    or archived.get('plugin_id') != previous['plugin_id']
                    or archived.get('generation') != record.get('before_generation')
                    or not hmac.compare_digest(str(archived.get('signature', '')), _ws().sign_catalogue(workspace, archived)['signature'])):
                raise ValueError('Invalid retirement archive')
            rows = record.get('retired_tasks')
            if not isinstance(rows, list):
                raise ValueError('Invalid retirement archive tasks')
            for row in rows:
                if not isinstance(row, dict) or row not in archived.get('tasks', []):
                    raise ValueError('Invalid retirement archive task')
                history.append(row)
                retired[row['key']] = {'key': row['key'], 'revision': row['revision']}
    return history, retired


def load_task_dependency_fixtures(root):
    """Load the pinned legacy catalogue and the one declared uses-output edge."""
    root = Path(root)
    legacy = json.loads((root / 'tests/fixtures/rd03/legacy-tasks.json').read_text(encoding='utf-8'))
    declared = json.loads((root / 'tests/fixtures/rd03/declared-edges.json').read_text(encoding='utf-8'))
    if legacy.get('schema') != 'figma-flow-task-fixture-v1' or declared.get('schema') != 'figma-flow-task-fixture-v1':
        raise ValueError('Invalid task dependency fixture')
    return {'legacy': _ws().normalize_task_dependencies(legacy['tasks']), 'declared': _ws().normalize_task_dependencies(declared['tasks'])}


def public_task_metadata(task):
    """Copy the public task fields and explicit dependency edges. Extra edge fields stay out."""
    metadata = {key: task.get(key) for key in ('key', 'title', 'project', 'kind', 'fileKey', 'pageId', 'threadId', 'revision', 'handoff')}
    metadata['has_input_record'] = isinstance(task.get('input_record'), dict)
    summary = task.get('input_summary')
    if isinstance(summary, list) and summary:
        from input_effect import _safe_ref
        rows = []
        for row in summary:
            ref = row.get('ref') if isinstance(row, dict) else None
            if not isinstance(ref, str) or '/Users/' in ref or ref.startswith('/'):
                continue
            rows.append({**{field: row.get(field) for field in ('kind', 'status', 'digest')},
                         'ref': _safe_ref(ref), 'source': _safe_ref(row.get('source', ''))})
        if rows:
            metadata['input_summary'] = rows
    edges = task.get('depends_on')
    if not isinstance(edges, list) or not edges:
        return metadata
    safe = []
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        safe.append({field: edge[field] for field in ('task_key', 'revision', 'relation', 'artifact', 'artifact_sha256')})
    if safe:
        metadata['depends_on'] = safe
    return metadata
