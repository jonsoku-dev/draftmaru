#!/usr/bin/env python3
"""Follow changes on one Design page from the conversation, optionally reading a paired task."""
if __name__ == '__main__' and not __package__:
    import sys
    sys.dont_write_bytecode = True  # Adds no file to the installed folder, also without -B.
    import host_versions
    host_versions.use_environment()

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent
SCHEMA = 'figma-flow-live-follow-v1'
CLAUDE = 'claude:'  # Its Monitor tool passes each line that this command prints to the conversation.


def _lazy(name):
    value = globals().get(name)
    if value is None:
        return __getattr__(name)
    return value


def __getattr__(name):
    if name == 'control':
        import figma_control as _mod
    elif name == 'workspace':
        import figma_workspace as _mod
    elif name == 'shutil':
        import shutil as _mod
    elif name == 'subprocess':
        import subprocess as _mod
    elif name == 'host_versions':
        import host_versions as _mod
    elif name == 'runtime_limits':
        import runtime_limits as _mod
    elif name in ('UUID', 'uuid4'):
        import uuid as _uuid
        globals()['UUID'] = _uuid.UUID
        globals()['uuid4'] = _uuid.uuid4
        return globals()[name]
    elif name in ('read_file', 'root_directory'):
        import conditional_publish as _cp
        globals()['read_file'] = _cp.read_file
        globals()['root_directory'] = _cp.root_directory
        return globals()[name]
    elif name in ('load_graph', 'read_web_module', 'resolve_design_system', 'web_module_source'):
        import graph_design_system as _gds
        globals()['load_graph'] = _gds.load_graph
        globals()['read_web_module'] = _gds.read_web_module
        globals()['resolve_design_system'] = _gds.resolve_design_system
        globals()['web_module_source'] = _gds.web_module_source
        return globals()[name]
    elif name in ('INSPECT_FIELDS', 'MAX_NODES'):
        import relay_view as _rv
        globals()['INSPECT_FIELDS'] = _rv.INSPECT_FIELDS
        globals()['MAX_NODES'] = _rv.MAX_NODES
        return globals()[name]
    elif name == 'color_values':
        import color_values as _mod
    else:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    globals()[name] = _mod
    return _mod


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save(path, data):
    ws = _lazy('workspace')
    ws.atomic(path, ws.encode(data))
    sync_directory(path.parent)


def digest(value):
    return hashlib.sha256(_lazy('workspace').encode(value)).hexdigest()


def thread_destination(enabled):
    if not enabled:
        return None
    value = os.environ.get('CODEX_THREAD_ID', '')
    if not value and os.environ.get('CLAUDE_CODE_SESSION_ID'):
        return CLAUDE + os.environ['CLAUDE_CODE_SESSION_ID']
    try:
        thread = str(_lazy('UUID')(value))
    except ValueError:
        raise ValueError('Start current-chat notifications inside the receiving Codex or Claude Code conversation.') from None
    if not _lazy('shutil').which('codex'):
        raise ValueError('Current-chat notifications require the local codex queue command.')
    return thread


@contextmanager
def exclusive(directory):
    import fcntl
    fd = os.open(directory / 'follow.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('This page already has a follower for this subscription.') from None
        yield
    finally:
        os.close(fd)


def settings(args):
    ws_mod = _lazy('workspace')
    ctrl = _lazy('control')
    ws = ws_mod.private_dir(args.workspace)
    ctrl.scope(args.file_key, args.page_id, '0'*64)
    if bool(args.read_task) != bool(args.revision):
        raise ValueError('Supply the signed read task and its revision together.')
    files = (args.graph, args.pairing, args.web_module)
    if (any(files) and not all(files)) or (any(files) and not args.read_task):
        raise ValueError('Graph preview requires --graph, --pairing, --web-module and a signed read task.')
    if args.component_edits and not all(files):
        raise ValueError('Component edits require a paired graph preview.')
    if bool(args.inspect_task) != bool(args.inspect_revision):
        raise ValueError('Specify both the discover task and its exact revision.')
    if args.include_text and not args.inspect_task:
        raise ValueError('Text detail requires a scoped inspect task.')
    if args.apply_clean and not all(files):
        raise ValueError('Clean graph publishing requires all pairing inputs.')
    catalog = ws_mod.current(ws, repair=False)
    tasks = {row['key']:row for row in catalog['tasks']}
    for key, revision, kinds in ((args.inspect_task,args.inspect_revision,{'discover'}),
                                (args.read_task,args.revision,{k for k, v in ctrl.OPERATIONS.items() if 'read' in v})):
        if not key:
            continue
        row = tasks.get(key)
        if (not row or row['revision'] != revision or row.get('fileKey') != args.file_key
                or row.get('pageId') != args.page_id or row['kind'] not in kinds):
            raise ValueError('Task must match the requested file, page, operation and revision.')
    if args.read_task:
        row = tasks[args.read_task]
        if args.pairing:
            pair = json.loads(args.pairing.read_bytes())
            plan = pair['plan']
            if (row['kind'] not in ('sync','discover') or plan.get('file_key') != args.file_key or
                    plan.get('page_id') != args.page_id):
                raise ValueError('The read task and graph pairing must describe the watched scope.')
    ctrl.require_watch_current(ws, args.file_key, args.page_id)
    return ws


def read_operation(args, key, revision, operation, options=()):
    cmd = [sys.executable, '-B', str(ROOT / 'figma_control.py'), 'run', '--workspace', str(args.workspace),
           '--key', key, '--expected-revision', revision, '--operation', operation,
           '--file-key', args.file_key, '--page-id', args.page_id, '--timeout', str(args.read_timeout), *options]
    proc = _lazy('subprocess').run(cmd, capture_output=True, text=True, timeout=args.read_timeout + 10)
    if proc.returncode:
        raise ValueError('signed-read-failed')
    receipt = json.loads(proc.stdout)
    if receipt.get('state') != 'ok' or not receipt.get('readback'):
        raise ValueError('Missing successful native readback.')
    return {'state':'read','operation_id':receipt['id'],'readback':receipt['readback'],
            'native_session':receipt.get('session_id'),
            **({'change_fence': receipt['change_fence']} if 'change_fence' in receipt else {})}


def summarize_observed_fields(readback_data, requested_fields=None):
    """Build a bounded per-node summary of requested fields without leaking unrequested text."""
    cv = _lazy('color_values')
    allowed = set(requested_fields) if requested_fields is not None else None
    summary = {}
    nodes = (readback_data or {}).get('details', {}).get('nodes', [])
    for node in nodes:
        node_id = node.get('id')
        raw_fields = node.get('fields')
        if not node_id or not isinstance(raw_fields, dict):
            continue
        item = {}
        for name, entry in raw_fields.items():
            if name == 'characters' and (allowed is None or 'characters' not in allowed):
                continue
            if allowed is not None and name not in allowed:
                continue
            if not isinstance(entry, dict) or entry.get('unavailable') or 'value' not in entry:
                continue
            value = entry['value']
            if name in ('fills', 'strokes') and isinstance(value, list):
                paints = []
                for paint in value:
                    if not isinstance(paint, dict):
                        continue
                    color = paint.get('color')
                    if paint.get('type') == 'SOLID' and isinstance(color, dict) and all(k in color for k in ('r', 'g', 'b')):
                        paints.append(cv.srgb_to_hex({'r': color['r'], 'g': color['g'], 'b': color['b']}))
                    elif isinstance(paint.get('type'), str):
                        paints.append(paint['type'])
                item[name] = paints
            else:
                item[name] = value
        summary[node_id] = item
    return summary


def attach_detail_observation(details, fallback_fields=None):
    """Parse disk details.readback into detail_readback_path and observed_fields."""
    if not isinstance(details, dict) or details.get('state') != 'read' or not details.get('readback'):
        return None, None
    path = str(details['readback'])
    fields = details.get('requested_fields')
    if fields is None:
        fields = fallback_fields
    try:
        data = json.loads(Path(path).read_bytes())
    except (OSError, ValueError, TypeError):
        return path, None
    return path, summarize_observed_fields(data, fields)


def inspect_events(args, events):
    inspect_fields = _lazy('INSPECT_FIELDS')
    max_nodes = _lazy('MAX_NODES')
    aliases = {'size': ('width','height'), 'relativeTransform': ('x','y','rotation'),
               'text': ('characters',), 'fontFamily': ('fontName',), 'fontStyle': ('fontName',)}
    ids = list(dict.fromkeys(e['node_id'] for e in events if e.get('node_id')))
    if not ids:
        return {'state':'read-required','reason':'no-node-ids'}
    fields = {'name'}
    changed = {prop for event in events for prop in [*event.get('properties', []), *event.get('unknown_properties', [])]}
    for prop in changed:
        fields.update(f for f in aliases.get(prop,(prop,)) if f in inspect_fields)
    if any(e.get('type') == 'CREATE' for e in events):
        fields.update(('width','height','x','y'))
    if not args.include_text:
        fields.discard('characters')
    options = [v for node_id in ids[:max_nodes] for v in ('--inspect-node-id',node_id)]
    options.extend(v for field in sorted(fields) for v in ('--field',field))
    if 'characters' in fields:
        options.append('--include-text')
    result = read_operation(args,args.inspect_task,args.inspect_revision,'selection-info',options)
    requested = sorted(fields)
    result.update(node_count=len(ids), observed_limit=max_nodes, omitted_node_count=max(0,len(ids)-max_nodes),
                  requested_fields=requested, unsupported_properties=sorted(changed-set(inspect_fields)-set(aliases)),
                  text_omitted='characters' not in fields and bool({'text','characters'} & changed))
    detail_path, observed = attach_detail_observation(result, requested)
    if detail_path is not None:
        result['detail_readback_path'] = detail_path
    if observed is not None:
        result['observed_fields'] = observed
    return result


def touched_roots(pairing, report, events):
    """Which proposed roots have a native property-change witness in this batch?"""
    properties = {}
    for event in events:
        if event.get('type') == 'PROPERTY_CHANGE':
            properties.setdefault(event['node_id'], set()).update(event.get('properties', []))
    declarations = {part['id']:part['properties'] for part in pairing['plan']['components']}
    names = {'backgroundColor': {'fills'}, 'color': {'fills'}, 'textColor': {'fills'},
             'borderColor': {'strokes'}, 'borderWidth': {'strokeWeight'},
             'gap': {'itemSpacing'}, 'gridRowGap': {'gridRowGap', 'gridAutoTracks'},
             'gridColumnGap': {'gridColumnGap', 'gridAutoTracks'}, 'counterAxisSpacing': {'counterAxisSpacing'},
             'gridStyleId': {'gridStyleId', 'layoutGrids'}, 'layoutGrids': {'layoutGrids', 'gridStyleId'},
             'effectStyleId': {'effectStyleId', 'effects'}, 'textStyleId': {'textStyleId'},
             'width': {'width', 'size'}, 'height': {'height', 'size'},
             'minWidth': {'minWidth', 'size'}, 'maxWidth': {'maxWidth', 'size'},
             'minHeight': {'minHeight', 'size'}, 'maxHeight': {'maxHeight', 'size'}}
    covered = set()
    for component in report['affected_components']:
        for field in component['fields']:
            consumers = {node for owner in component['main_ids'] + component['instance_ids']
                         for node in pairing['consumer_ids'].get(f"{component['component']}:{owner}:{field}", [])}
            changed = set().union(*(properties.get(node, set()) for node in consumers))
            if changed & (names.get(field, set()) | {field}):
                key = declarations[component['component']][field]
                covered.add(pairing['primitive_roots'][key])
    return covered


def read_matches_batch(args, record, batch):
    if not batch or batch.get('source_cursor') is None or record.get('native_session') != batch['scope'].get('session_id'):
        return False
    if record.get('change_fence') != {'scope': batch['scope'], 'cursor': batch['source_cursor']}:
        return False
    ctrl = _lazy('control')
    try:
        observed = ctrl.change_request(args.workspace, args.file_key, args.page_id, cursor=batch['cursor'])
    except (OSError, ValueError, ctrl.ReadinessError):
        return False
    return (observed.get('scope') == batch['scope'] and observed.get('cursor') == batch['cursor']
            and observed.get('source_cursor') == batch['source_cursor'] and not observed.get('gap')
            and not observed.get('events') and observed.get('offline') is False
            and observed.get('status') == 'available')


def recover_batch_apply(args, directory):
    import graph_sync
    ws_mod = _lazy('workspace')
    cp_root = _lazy('root_directory')
    cp_read = _lazy('read_file')

    journal = directory.resolve() / 'graph-apply' / 'recovery.json'
    report_path = journal.with_name('import-report.json')
    blocked = {'state': 'recovery-required', 'recovery': str(journal)}
    try:
        try:
            with cp_root(journal.parent) as parent:
                raw, _ = cp_read(parent, journal.name, ws_mod.MAX_BYTES, missing=True)
                if raw is None:
                    return None
                recovery = json.loads(raw)
        except FileNotFoundError:
            return None
        if (recovery['graph_path'], recovery['web_module'], recovery['projection_path']) != (
                str(args.graph.resolve()), str(args.web_module.resolve()), str(journal.with_name('web.after.mjs'))):
            raise ValueError('Local publication belongs to a different graph, web module or staging directory')
        graph_sha = hashlib.sha256(args.graph.read_bytes()).hexdigest()
        accepted = recovery.get('accepted_import_sha256')
        if not accepted and recovery['state'] == 'prepared' and graph_sha == recovery['before_sha256']:
            return None
        if not accepted:
            with cp_root(report_path.parent) as parent:
                report = json.loads(cp_read(parent, report_path.name, ws_mod.MAX_BYTES)[0])
            if recovery['state'] != 'complete' or report.get('applied') is not True:
                raise ValueError('Canonical graph publication requires accepted recovery evidence')
        graph_sync.recover_projection(journal)
        with cp_root(report_path.parent) as parent:
            report = json.loads(cp_read(parent, report_path.name, ws_mod.MAX_BYTES)[0])
        if report.get('applied') is not True or report.get('graph_sha256_after') != graph_sha:
            raise ValueError('Local publication has no applied import report')
        saved_read = directory / 'apply-read.json'
        record = ws_mod.read(saved_read, private=True) if saved_read.exists() else {}
        return {**record, 'state': 'applied', 'applied': True, 'pairing_advanced': False}
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        return {**blocked, 'reason': str(exc)[:500]}


def fresh_read(args, directory, allow_publish, events=(), live_batch=None):
    import graph_sync

    record = read_operation(args,args.read_task,args.revision,'read')
    if not args.pairing:
        return record
    pairing = json.loads(args.pairing.read_bytes())
    data = json.loads(Path(record['readback']).read_bytes())
    mode = 'component' if args.component_edits else None
    try:
        report = graph_sync.import_values(args.graph,pairing,data,args.web_module,directory/'graph-preview',
                                          apply=False,node_edit_scope=mode)
        record.update(state='preview', proposed_updates=len(report['updates']),
                      unsupported_changes=len(report['unsupported_changes']), applied=False)
        if report.get('css_diff_proposals'):
            record['css_diff_proposals'] = report['css_diff_proposals']
        if args.apply_clean and not report['updates']:
            graph = _lazy('load_graph')(args.graph)
            expected_web = _lazy('web_module_source')(_lazy('resolve_design_system')(graph)).encode('utf-8')
            if graph.source_sha256 != report['graph_sha256_before'] or _lazy('read_web_module')(args.web_module) != expected_web:
                return {**record, 'state': 'review-required', 'reason': 'current graph and web projection differ'}
        elif args.apply_clean:
            # A stale pair may still produce a useful preview. Publishing requires its unmodified pair of local files.
            clean = (allow_publish and set(report['updates']) <= touched_roots(pairing, report, events)
                     and not report['unsupported_changes'] and not report['repair_bindings']
                     and report['graph_sha256_before']==pairing['graph_sha256']
                     and hashlib.sha256(args.web_module.read_bytes()).hexdigest()==pairing.get('web_module_sha256'))
            if not clean:
                return {**record,'state':'review-required','reason':'missing change witness, gap, local drift, or unsupported changes'}
            if not read_matches_batch(args, record, live_batch):
                return {**record, 'state': 'review-required', 'reason': 'fresh read lacks a matching uninterrupted change cursor'}
            save(directory / 'apply-read.json', record)
            applied = graph_sync.import_values(args.graph,pairing,data,args.web_module,directory/'graph-apply',
                                               apply=True,node_edit_scope=mode, expected_graph_sha256=report['graph_sha256_before'],
                                               expected_web_sha256=pairing['web_module_sha256'])
            record.update(state='applied',applied=applied['applied'],pairing_advanced=False)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        if args.apply_clean:
            recovery = recover_batch_apply(args, directory)
            if recovery:
                return recovery
        record.update(state='review-required',reason=str(exc)[:500],applied=False)
    return record


def notify(thread, packet_path, count, gap, resume, properties=()):
    # No Figma-authored labels, text or excerpts are inserted into a model prompt.
    notice = (f'[Draftmaru] 감시한 Design 페이지에서 변경 {count}건을 감지했습니다.' if count else '[Draftmaru] 감시하던 페이지 연결이 바뀌었습니다.')
    fields = sorted(set(properties) & _lazy('INSPECT_FIELDS').keys())
    if fields:
        notice += ' 변경 속성: ' + ', '.join(fields) + '.'
    if gap:
        notice += ' 수신 공백이 있어 현재 상태 재확인이 필요합니다.'
    notice += f' 로컬 변경 기록: {packet_path}'
    if thread.startswith(CLAUDE):
        print(notice, flush=True)
        return {'state':'printed','consumed':False}
    sub = _lazy('subprocess')
    try:
        command = ['codex','queue','--thread',thread,'--message='+notice]
        if resume:
            command.append('--resume')
        proc = sub.run(command,
                       stdout=sub.DEVNULL, stderr=sub.PIPE, text=True, timeout=15)
    except (OSError, sub.TimeoutExpired):
        return {'state':'uncertain','consumed':False}
    if proc.returncode:
        note = _lazy('host_versions').codex_note('resume' if resume else 'queue')
        return {'state':'uncertain','consumed':False,**({'note':note} if note else {})}
    detail = proc.stderr.lower()
    if not resume:
        resume_state = 'not-requested'
    elif 'already has an active writer' in detail:
        resume_state = 'already-active'
    elif 'could not resume' in detail or 'failed to resume' in detail:
        resume_state = 'not-resumed'
    else:
        resume_state = 'request-accepted'
    return {'state':'queued','resume_requested':resume,'resume_state':resume_state,
            'cli_warning':bool(proc.stderr.strip()),'consumed':False}


def update_latest(directory, record, path):
    """Last locally read fields per node. The event journal remains the change history."""
    ws_mod = _lazy('workspace')
    output = directory / 'latest.json'
    view = ws_mod.read(output, private=True, limit=8_000_000) if output.exists() else {'nodes':{}}
    interrupted = record.get('gap') or record.get('offline') or record.get('status', 'available') != 'available'
    if (interrupted or (view.get('scope') and view['scope'] != record['scope'])
            or (view.get('cursor') and view['cursor']['epoch'] != record['cursor']['epoch'])):
        view['nodes'] = {}
    details = record.get('details') or {}
    observed = {}
    session = record['scope'].get('session_id')
    if details.get('state') == 'read' and (session is None or details.get('native_session') == session):
        data = json.loads(Path(details['readback']).read_bytes())
        if (data.get('fileKey'),data.get('pageId')) != (record['scope']['file_key'],record['scope']['page_id']):
            raise ValueError('Readback target changed before the local view was saved.')
        observed = {n['id']:n for n in data.get('details',{}).get('nodes',[])}
    for event in record['events']:
        node_id = event['node_id']
        if interrupted and node_id not in observed:
            continue
        snapshot = observed.get(node_id, {'id':node_id, 'status':'read-required'})
        if event['type'] == 'DELETE' and node_id not in observed:
            snapshot = {'id':node_id,'status':'deletion-reported'}
        view['nodes'][node_id] = {**snapshot,'cursor':record['cursor'], 'event_type':event['type'],
                                  'observed_at':record['received_at'], 'receipt':path.parent.name}
    if len(view['nodes']) > 256:
        keep = sorted(view['nodes'],key=lambda key:view['nodes'][key]['observed_at'])[-256:]
        view['nodes'] = {key:view['nodes'][key] for key in keep}
    view.update(schema='figma-flow-latest-observations-v1', scope=record['scope'], cursor=record['cursor'],
                last_event=str(path), gap=record.get('gap'), notification=record['notification'])
    save(output,view)


def invalidate_latest(directory):
    path = directory / 'latest.json'
    if path.exists():
        view = _lazy('workspace').read(path, private=True, limit=8_000_000)
        if view['nodes']:
            save(path, {**view, 'nodes': {}})


def handle_batch(args, directory, thread, batch, *, replaying=False):
    ws_mod = _lazy('workspace')
    events = batch.get('events', [])
    # Known plugin-origin traffic remains visible in the journal. It cannot drive a feedback loop.
    relevant = [event for event in events if event.get('origin') != 'draftmaru-plugin']
    if not relevant and not batch.get('gap'):
        return None
    identifier = digest((batch['scope'], batch['cursor']))
    event_dir = ws_mod.private_dir(directory / identifier, create=True)
    sync_directory(directory)
    path = event_dir / 'event.json'
    if path.exists():
        # A crash during queueing is ambiguous. Never repeat a model turn automatically.
        record = ws_mod.read(path, private=True)
    else:
        record = {'schema':SCHEMA,'scope':batch['scope'],'cursor':batch['cursor'], 'events':relevant,
                  'gap':batch.get('gap'), 'received_at':time.time(), 'notification':{'state':'pending' if thread else 'disabled'},
                  'status':batch.get('status', 'available'), 'offline':bool(batch.get('offline')),
                  'change_detected':bool(relevant)}
        save(path, record)
    record.setdefault('change_detected', bool(relevant))
    if thread and record['notification']['state'] == 'pending':
        now = time.time()
        window_path = directory/'notification-window.json'
        window = ws_mod.read(window_path,private=True) if window_path.exists() else {}
        same_burst = (not batch.get('gap') and now-window.get('last_edit',0) < 2
                      and now-window.get('last_notice',0) < 30)
        if same_burst:
            record['notification'] = {'state':'coalesced','notice':window['notice'],'consumed':False}
        else:
            record['notification'] = {'state':'uncertain','consumed':False}
            save(path, record)
            properties = [field for row in relevant for field in row.get('properties', [])]
            record['notification'] = notify(thread,path,len(relevant),bool(batch.get('gap')),args.resume_chat,properties)
            window.update(notice=identifier,last_notice=now)
        save(path, record)
        save(window_path,{**window,'last_edit':now})
    quiet = bool(thread) and thread.startswith(CLAUDE)  # What is printed becomes a prompt, so only the notice may be.
    if not quiet:
        print(json.dumps({'state':'changed','receipt':str(path),'count':len(relevant),'gap':batch.get('gap'),
                          'notification':record['notification']}, ensure_ascii=False), flush=True)
    if args.inspect_task and 'details' not in record:
        try:
            record['details'] = inspect_events(args,relevant)
        except (OSError, ValueError, KeyError, _lazy('subprocess').TimeoutExpired) as exc:
            record['details'] = {'state':'read-required','reason':str(exc)[:200]}
        fallback_fields = {prop for event in relevant for prop in event.get('properties', [])}
        if not getattr(args, 'include_text', False):
            fallback_fields.discard('characters')
        detail_path, observed = attach_detail_observation(record['details'], sorted(fallback_fields))
        if detail_path is not None:
            record['detail_readback_path'] = detail_path
            record['details'].setdefault('detail_readback_path', detail_path)
        if observed is not None:
            record['observed_fields'] = observed
            record['details'].setdefault('observed_fields', observed)
        save(path,record)
    if args.read_task and (not record.get('read') or record['read']['state'] == 'recovery-required'):
        recovered = recover_batch_apply(args, event_dir) if args.apply_clean else None
        if recovered:
            record['read'] = recovered
        else:
            if replaying:
                for name in ('graph-preview', 'graph-apply'):
                    scratch = event_dir / name
                    if scratch.exists() or scratch.is_symlink():
                        scratch.rename(event_dir / f'{name}.interrupted-{_lazy("uuid4")().hex}')
            try:
                consistent = (not replaying and not batch.get('gap') and not batch.get('offline') and
                              batch.get('status', 'available') == 'available' and
                              all(event.get('scope') == batch['scope'] for event in relevant))
                record['read'] = fresh_read(args,event_dir,consistent,relevant,batch)
            except (OSError, ValueError, KeyError, _lazy('subprocess').TimeoutExpired) as exc:
                record['read'] = {'state':'read-required','reason':type(exc).__name__}
        save(path, record)
        if not quiet:
            print(json.dumps(record['read'],ensure_ascii=False),flush=True)
        if record['read']['state'] == 'recovery-required':
            raise ValueError(f"Pending local publication needs recovery at {record['read']['recovery']}")
    if not args.read_task or not args.pairing:
        record['values_compared'] = 'not-configured'
        record['css_proposals_status'] = 'not-configured'
        record['css_diff_proposals_count'] = 0
    else:
        read_rec = record.get('read') or {}
        if read_rec.get('state') in ('preview', 'applied'):
            css_count = len(read_rec.get('css_diff_proposals') or [])
            record['values_compared'] = 'compared'
            record['css_proposals_status'] = 'proposed' if css_count > 0 else 'none-needed'
            record['css_diff_proposals_count'] = css_count
        else:
            record['values_compared'] = 'read-failed'
            record['css_proposals_status'] = 'not-configured'
            record['css_diff_proposals_count'] = 0
    save(path, record)
    update_latest(directory,record,path)
    return path


def follow(args):
    ws_mod = _lazy('workspace')
    ctrl = _lazy('control')
    ws = settings(args)
    args.workspace = ws
    thread = thread_destination(args.notify_current_chat)
    source = {'file_key':args.file_key,'page_id':args.page_id,'thread':thread,
              'read_task':args.read_task,'revision':args.revision, 'component_edits':args.component_edits,
              'inspect_task':args.inspect_task,'inspect_revision':args.inspect_revision,'resume_chat':args.resume_chat,
              'include_text':args.include_text,'apply_clean':args.apply_clean,
              'graph':str(args.graph.resolve()) if args.graph else None,
              'web_module':str(args.web_module.resolve()) if args.web_module else None,
              'pairing':str(args.pairing.resolve()) if args.pairing else None}
    directory = ws_mod.private_dir(args.state_dir or ws / '.control' / 'followers' / digest(source), create=True)
    checkpoint = directory / 'cursor.json'
    with exclusive(directory):
        instance = str(_lazy('uuid4')())
        save(directory/'running.json',{'instance':instance,'scope':{'file_key':args.file_key,'page_id':args.page_id},
             'pid':os.getpid(),'started_at':time.time(),'notify_current_chat':bool(thread),'resume_requested':args.resume_chat})
        stop = directory/'stop.json'
        cursor = None
        if checkpoint.exists():
            existing = ws_mod.read(checkpoint, private=True)
            if existing.get('source') != source:
                raise ValueError('Checkpoint belongs to a different subscription.')
            cursor = existing['cursor']
        pending = directory / 'pending.json'
        if pending.exists():
            pending_batch = ws_mod.read(pending, private=True)
            path = handle_batch(args,directory,thread,pending_batch,replaying=True)
            cursor = pending_batch['cursor']
            save(checkpoint, {'source':source,'cursor':cursor})
            pending.unlink()
            sync_directory(directory)
            if args.once and path:
                return
        announced = False
        while True:
            if stop.exists() and ws_mod.read(stop,private=True).get('instance') == instance:
                print(json.dumps({'state':'stopped','directory':str(directory)}),flush=True)
                return
            try:
                batch = ctrl.change_request(ws, args.file_key, args.page_id, cursor=cursor, timeout=args.wait if cursor else 0)
            except (OSError, ctrl.ReadinessError) as exc:
                invalidate_latest(directory)
                if args.once:
                    raise
                if announced:
                    print(json.dumps({'state':'disconnected','reason':type(exc).__name__}),flush=True)
                    announced = False
                time.sleep(1)
                continue
            if stop.exists() and ws_mod.read(stop,private=True).get('instance') == instance:
                continue
            new_cursor = batch.get('cursor')
            if not new_cursor:
                if cursor is not None and batch.get('gap'):
                    lost = {**batch, 'scope':{'file_key':args.file_key,'page_id':args.page_id},'cursor':cursor}
                    handle_batch(args,directory,thread,lost)
                    cursor = None
                    save(checkpoint,{'source':source,'cursor':None})
                    if args.once:
                        return
                if args.once and batch.get('offline'):
                    raise ValueError('Open the registered Figma plugin on the requested page.')
                time.sleep(1)
                continue
            starting = cursor is None
            if starting:
                save(checkpoint, {'source':source,'cursor':new_cursor})
                cursor = new_cursor
            state = 'offline' if batch.get('offline') else ('watching' if batch.get('status') == 'available' else 'listener-unavailable')
            if state != announced:
                if state != 'watching':
                    invalidate_latest(directory)
                print(json.dumps({'state':state,'cursor':cursor,'directory':str(directory),
                                  'notify_current_chat':bool(thread)}),flush=True)
                announced = state
            if starting:
                continue
            if not batch.get('events') and not batch.get('gap'):
                if state != 'watching':
                    time.sleep(1)
                continue
            # Collect one short edit burst. A rollover or gap is handled in a separate receipt.
            time.sleep(0.35)
            try:
                extra = ctrl.change_request(ws,args.file_key,args.page_id,cursor=new_cursor,timeout=0)
            except (OSError, ctrl.ReadinessError):
                extra = {}
            if extra.get('scope') == batch.get('scope') and not extra.get('gap'):
                if extra.get('events'):
                    batch.update(events=[*batch['events'], *extra['events']], cursor=extra['cursor'],
                                 source_cursor=extra.get('source_cursor'))
                if extra.get('status') != 'available':
                    batch['status'] = 'unavailable'
                if extra.get('offline'):
                    batch['offline'] = True
            else:
                batch['status'] = 'unavailable'
            if batch.get('offline') or batch.get('status') != 'available':
                invalidate_latest(directory)
            save(pending,batch)
            path = handle_batch(args, directory, thread, batch)
            cursor = batch['cursor']
            save(checkpoint, {'source':source,'cursor':cursor})
            pending.unlink()
            sync_directory(directory)
            if args.once and path:
                return


def manage(action, argv):
    parser = argparse.ArgumentParser(prog=f'figma_follow.py {action}')
    parser.add_argument('--state-dir',required=True,type=Path)
    if action == 'latest':
        parser.add_argument('--node-id')
    args = parser.parse_args(argv)
    ws_mod = _lazy('workspace')
    directory = ws_mod.private_dir(args.state_dir)
    if action == 'latest':
        latest_path = directory / 'latest.json'
        latest = ws_mod.read(latest_path, private=True, limit=8_000_000) if latest_path.exists() else {'nodes':{},'last_event':None}
        if args.node_id:
            latest['nodes'] = {args.node_id: latest['nodes'].get(args.node_id,{'status':'unobserved'})}
        print(json.dumps(latest,ensure_ascii=False))
        return
    running = ws_mod.read(directory/'running.json',private=True)
    try:
        with exclusive(directory):
            state = 'stopped'
    except ValueError:
        state = 'running'
        if action == 'stop':
            save(directory/'stop.json',{'instance':running['instance']})
            state = 'stop-requested'
    print(json.dumps({'state':state,'scope':running['scope'],'pid':running['pid'] if state!='stopped' else None}))


def run_preflight(action, argv):
    """Non-blocking readiness check for live watch, signed tasks, and pairing preimages."""
    parser = argparse.ArgumentParser(prog=f'figma_follow.py {action}')
    parser.add_argument('--workspace', required=True, type=Path)
    parser.add_argument('--file-key', required=True)
    parser.add_argument('--page-id', required=True)
    parser.add_argument('--inspect-task')
    parser.add_argument('--inspect-revision')
    parser.add_argument('--read-task')
    parser.add_argument('--revision')
    parser.add_argument('--graph', type=Path)
    parser.add_argument('--pairing', type=Path)
    parser.add_argument('--web-module', type=Path)
    args = parser.parse_args(argv)
    ws_mod = _lazy('workspace')
    ctrl = _lazy('control')
    checks = {}
    errors = []
    ws = None
    tasks = {}
    try:
        ctrl.scope(args.file_key, args.page_id, '0' * 64)
        ws = ws_mod.private_dir(args.workspace)
        catalog = ws_mod.current(ws, repair=False)
        tasks = {row['key']: row for row in catalog['tasks']}
        checks['workspace'] = {'ok': True}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        checks['workspace'] = {'ok': False, 'error': str(exc)}
        errors.append(f'workspace: {exc}')

    if ws is not None:
        try:
            ctrl.require_watch_current(ws, args.file_key, args.page_id)
            checks['watch'] = {'ok': True}
        except (OSError, ValueError, KeyError, ctrl.ReadinessError) as exc:
            checks['watch'] = {'ok': False, 'error': str(exc)}
            errors.append(f'watch: {exc}')
    else:
        checks['watch'] = {'ok': False, 'error': 'workspace unavailable'}

    def check_task(name, key, revision, kinds):
        if not key and not revision:
            checks[name] = {'ok': True, 'configured': False}
            return
        if bool(key) != bool(revision):
            msg = 'task key and revision must be supplied together'
            checks[name] = {'ok': False, 'configured': True, 'error': msg}
            errors.append(f'{name}: {msg}')
            return
        row = tasks.get(key)
        if (not row or row['revision'] != revision or row.get('fileKey') != args.file_key
                or row.get('pageId') != args.page_id or row['kind'] not in kinds):
            msg = 'task does not match requested file, page, operation, and revision'
            checks[name] = {'ok': False, 'configured': True, 'error': msg}
            errors.append(f'{name}: {msg}')
            return
        checks[name] = {'ok': True, 'configured': True, 'kind': row['kind']}

    check_task('inspect_task', args.inspect_task, args.inspect_revision, {'discover'})
    check_task('read_task', args.read_task, args.revision, {k for k, v in ctrl.OPERATIONS.items() if 'read' in v})

    files = (args.graph, args.pairing, args.web_module)
    if not any(files):
        checks['pairing'] = {'ok': True, 'configured': False}
    elif not all(files):
        msg = 'supply --graph, --pairing, and --web-module together'
        checks['pairing'] = {'ok': False, 'configured': True, 'error': msg}
        errors.append(f'pairing: {msg}')
    else:
        detail = {'ok': False, 'configured': True}
        try:
            for label, target in (('graph', args.graph), ('pairing', args.pairing), ('web_module', args.web_module)):
                if not target.is_file():
                    raise ValueError(f'{label} file missing: {target}')
            graph_sha = hashlib.sha256(args.graph.read_bytes()).hexdigest()
            web_sha = hashlib.sha256(args.web_module.read_bytes()).hexdigest()
            pair = json.loads(args.pairing.read_bytes())
            plan = pair.get('plan') or {}
            detail.update(graph_sha256=graph_sha, web_module_sha256=web_sha)
            if plan.get('file_key') != args.file_key or plan.get('page_id') != args.page_id:
                raise ValueError('pairing scope does not match requested file/page')
            if pair.get('graph_sha256') != graph_sha:
                raise ValueError('graph SHA-256 does not match pairing')
            if pair.get('web_module_sha256') != web_sha:
                raise ValueError('web module SHA-256 does not match pairing')
            detail['ok'] = True
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            detail['error'] = str(exc)
            errors.append(f'pairing: {exc}')
        checks['pairing'] = detail

    return {'action': action, 'ok': not errors, 'checks': checks, 'errors': errors}


def main():
    if sys.argv[1:2] in (['preflight'], ['doctor']):
        try:
            result = run_preflight(sys.argv[1], sys.argv[2:])
        except (KeyError, OSError, ValueError) as exc:
            raise SystemExit(f'figma-follow: {exc}') from None
        print(json.dumps(result, ensure_ascii=False))
        raise SystemExit(0 if result['ok'] else 2)
    if sys.argv[1:2] in (['status'],['stop'],['latest']):
        try:
            return manage(sys.argv[1],sys.argv[2:])
        except (KeyError, OSError, ValueError) as exc:
            raise SystemExit(f'figma-follow: {exc}') from None
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', required=True, type=Path)
    parser.add_argument('--file-key', required=True)
    parser.add_argument('--page-id', required=True)
    parser.add_argument('--notify-current-chat', action='store_true', help='Send a metadata-only message to this conversation: queued in Codex, printed for the Monitor tool of Claude Code.')
    parser.add_argument('--resume-chat', action='store_true', help='Also ask the running local Codex daemon to resume the thread.')
    parser.add_argument('--once', action='store_true', help='Exit after one external/unknown edit burst.')
    parser.add_argument('--wait', type=int, default=30, choices=range(1,61), metavar='SECONDS')
    parser.add_argument('--state-dir', type=Path, help='Private resumable checkpoint and event directory.')
    parser.add_argument('--inspect-task', help='Pinned discover task for fresh bounded node property reads.')
    parser.add_argument('--inspect-revision')
    parser.add_argument('--include-text', action='store_true', help='Allow local text excerpts for changed text nodes.')
    parser.add_argument('--apply-clean', action='store_true', help='Publish mapped, conflict-free values only against the unchanged graph and web pair.')
    parser.add_argument('--read-task')
    parser.add_argument('--revision')
    parser.add_argument('--read-timeout', type=int, default=120)
    parser.add_argument('--graph', type=Path)
    parser.add_argument('--pairing', type=Path)
    parser.add_argument('--web-module', type=Path)
    parser.add_argument('--component-edits', action='store_true', help='Preview direct edits on declared component roots.')
    args = parser.parse_args()
    if args.resume_chat and not args.notify_current_chat:
        parser.error('--resume-chat requires --notify-current-chat')
    max_wait = _lazy('runtime_limits').LIMITS['control']['maxWaitSeconds']
    if not 1 <= args.read_timeout <= max_wait:
        parser.error(f'read timeout must be between 1 and {max_wait} seconds')
    try:
        follow(args)
    except (KeyError, OSError, ValueError, TypeError) as exc:
        parser.exit(2, f'figma-follow: {exc}\n')


if __name__ == '__main__':
    main()
