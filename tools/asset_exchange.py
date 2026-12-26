#!/usr/bin/env python3
"""Save, inspect and selectively apply a receipt-bound Figma asset export."""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import base64
import fcntl
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import asset_exchange_io as asset_io
from asset_export import EXPORT_LIMITS, validate_export
import figma_workspace as workspace
from graph_document import contract, decode_json
import local_endpoint
import schema_ids
from web_design_media import CAPTURE_INDEX_SCHEMA, MAX_MEDIA_BYTES, MAX_VIDEO_BYTES

CONSUMER_SCHEMA = 'draftmaru-asset-consumers-v1'
MAX_CAPTURE_URL_CHARS = 8192
MEDIA_TYPES = {'image/png': 'image', 'image/jpeg': 'image', 'image/webp': 'image', 'image/svg+xml': 'image',
               'video/mp4': 'video', 'video/webm': 'video', 'video/quicktime': 'video'}
HEX_SHA = local_endpoint.SHA256_RE
OPERATION_ID = local_endpoint.OP_ID_RE
CLAIM_FIELDS = ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')
METADATA_FIELDS = ('node_type', 'main_component', 'main_component_status', 'variant_properties',
                   'component_properties', 'overrides',
                   'explicit_variable_modes', 'resolved_variable_modes', 'image_refs',
                   'image_refs_complete', 'unavailable_fields')
COMPARE_METADATA = METADATA_FIELDS[:-2]
COMPARE_FIELDS = ('node_id', 'main_component_key', 'visual_bytes', *COMPARE_METADATA)
MAX_EXPORT_READBACK_BYTES = EXPORT_LIMITS['maxReadbackBytes']
MAX_LAYER_DIMENSION = EXPORT_LIMITS['maxLayerDimension']


def accepted_export(root, operation_id, key, file_key, page_id, revision):
    """Resolve only the normal control store and its current signed task admission."""
    local_endpoint.scope(file_key, page_id, revision)
    if not OPERATION_ID.fullmatch(operation_id):
        raise ValueError('Exact native control operation ID required')
    parts = Path(root).expanduser().absolute().parts[1:]
    if '..' in parts:
        raise ValueError('Workspace path must be explicit without traversal')
    with asset_io.directory(parts) as root_fd, workspace.locked(root) as root:
        workspace.private_dir(workspace.child(root, '.control'))
        filename = operation_id + '.json'
        records = []
        for folder in ('requests', 'receipts'):
            workspace.private_dir(workspace.child(root, f'.control/{folder}'))
            with asset_io.directory(('.control', folder), start=root_fd) as parent:
                records.append(decode_json(asset_io.read_file(parent, filename, workspace.MAX_REQUEST, private=True)[0]))
        request, receipt = records
        expected = {'schema': local_endpoint.CONTROL_SCHEMA, 'id': operation_id, 'key': key, 'operation': 'read',
                    'file_key': file_key, 'page_id': page_id, 'revision': revision, 'state': 'ok',
                    'evidence': 'authenticated-running-plugin-result; not independent origin authentication'}
        if (not isinstance(receipt, dict) or request != receipt
                or any(receipt.get(field) != value for field, value in expected.items())):
            raise ValueError('No matching successful terminal export in this workspace')
        local_endpoint.validate_lifecycle(receipt)
        if [event['phase'] for event in receipt['phase_events']][-1:] != ['result-received']:
            raise ValueError('Export is missing its terminal native result event')
        if not OPERATION_ID.fullmatch(receipt.get('claim_id', '')):
            raise ValueError('Export is missing its native claim')
        local_endpoint.identity(receipt.get('session_id'), 'plugin session')
        task = next((row for row in workspace.current(root, repair=False)['tasks']
                     if (row['key'], row['revision']) == (key, revision)), None)
        if not task or (task['kind'], task.get('fileKey'), task.get('pageId')) != ('native-edit', file_key, page_id):
            raise ValueError('Export task is stale or outside the exact signed file/page scope')
        bundle = workspace.task_artifacts(root, task)
        plan_raw = workspace.regular(bundle / 'native-edit-plan.json', private=True, limit=128_000).read_bytes()
        plan_sha = workspace.digest(plan_raw)
        if plan_sha != task.get('input_pins', {}).get('--plan'):
            raise ValueError('Export plan differs from its signed source pin')
        plan = decode_json(plan_raw)
        if (not isinstance(plan, dict) or set(plan) != {'schema', 'file_key', 'page_id', 'asset_exchange'}
                or (plan['schema'], plan['file_key'], plan['page_id']) != (
                    schema_ids.ID['nativeEditPlan'], file_key, page_id)):
            raise ValueError('Signed plan lacks the exact asset exchange scope')
        exchange = plan['asset_exchange']
        validate_export(exchange)
        if receipt.get('readback') != str(root / '.control' / 'readbacks' / filename):
            raise ValueError('Terminal export points outside its canonical readback')
        workspace.private_dir(workspace.child(root, '.control/readbacks'))
        with asset_io.directory(('.control', 'readbacks'), start=root_fd) as parent:
            raw = asset_io.read_file(parent, filename, MAX_EXPORT_READBACK_BYTES, private=True)[0]
        payload = {field: receipt[field] for field in CLAIM_FIELDS}
        payload.update(status='ok', readback_json=raw.decode('utf-8'))
        # The plugin adds this field when nothing changed on the page during the read.
        if 'change_fence' in receipt:
            payload['change_fence'] = receipt['change_fence']
        accepted_sha = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if not hmac.compare_digest(accepted_sha, str(receipt.get('result_payload_sha256', ''))):
            raise ValueError('Native asset bytes differ from the accepted control result')
        readback = decode_json(raw)
    native = readback.get('native_edit') if isinstance(readback, dict) else None
    if (not isinstance(native, dict) or native.get('applied') is not False
            or native.get('plan_sha256') != plan_sha or native.get('operation') != 'read'
            or any(readback.get(field) != value for field, value in {
                'schema': schema_ids.ID['assetReadback'], 'mode': 'export', 'fileKey': file_key,
                'pageId': page_id, 'plan_sha256': plan_sha}.items())):
        raise ValueError('Native export readback scope, operation or plan hash differs')
    rows = readback.get('items')
    if not isinstance(rows, list) or len(rows) != len(exchange['items']):
        raise ValueError('Native export rows differ from the signed item sequence')
    identities = ('node_id', 'filename', 'format')
    byte_budget = EXPORT_LIMITS['maxBase64Chars']
    for pinned, row in zip(exchange['items'], rows):
        if (not isinstance(row, dict) or row.get('status') not in ('ok', 'error')
                or any(row.get(field) != pinned[field] for field in identities)):
            raise ValueError('Native export row identity differs from the signed item')
        if row['status'] == 'ok':
            encoded = row.get('bytes_base64')
            if not isinstance(encoded, str) or len(encoded) > byte_budget:
                raise ValueError('Native export exceeds its aggregate base64 bound or has no bytes')
            byte_budget -= len(encoded)
    source = {'operation_id': operation_id, 'task': key, 'file_key': file_key, 'page_id': page_id,
              'project': task.get('project', ''), 'revision': revision,
              'plan_sha256': plan_sha, 'readback_sha256': workspace.digest(raw)}
    assets, contents = {}, {}
    for row in rows:
        projected = {field: row[field] for field in (*identities, 'status')}
        try:
            if row['status'] == 'error':
                if not all(isinstance(row.get(field), str) and 0 < len(row[field]) <= 512
                           for field in ('stage', 'reason')) or 'bytes_base64' in row:
                    raise ValueError('Malformed native item failure')
                projected.update(stage=row['stage'], reason=row['reason'])
            else:
                data = base64.b64decode(row['bytes_base64'], validate=True)
                if base64.b64encode(data).decode('ascii') != row['bytes_base64']:
                    raise ValueError('Noncanonical export byte encoding')
                layer = row.get('layer_size')
                metadata = row.get('metadata')
                if (not isinstance(layer, dict) or set(layer) != {'width', 'height'}
                        or any(type(value) not in (int, float) or not 0 <= value <= MAX_LAYER_DIMENSION
                               or not math.isfinite(value)
                               for value in layer.values()) or not isinstance(metadata, dict)):
                    raise ValueError('Native layer dimensions and metadata required')
                output_size = asset_io.measure(data, row['format'])
                projected.update(sha256=workspace.digest(data), size_bytes=len(data), output_size=output_size,
                                 layer_size=layer, metadata={field: metadata[field]
                                                           for field in METADATA_FIELDS if field in metadata})
                contents[row['filename']] = data
        except ValueError as error:
            projected.update(status='error', stage='validate-bytes', reason=str(error))
        assets[row['filename']] = projected
    return source, assets, contents, task.get('input_summary', [])


def sha256(value):
    return isinstance(value, str) and HEX_SHA.fullmatch(value)


def local_bytes(root_fd, path, limit):
    parts = asset_io.path_parts(path)
    with asset_io.directory(parts[:-1], start=root_fd) as parent:
        return asset_io.read_file(parent, parts[-1], limit)[0]


def validate_pin(pin):
    if not isinstance(pin, dict) or set(pin) != {'path', 'sha256'} or not sha256(pin['sha256']):
        raise ValueError('Expected a project-relative path and SHA-256 pin')
    asset_io.path_parts(pin['path'])


def pinned_json(root_fd, pin, label):
    validate_pin(pin)
    raw = local_bytes(root_fd, pin['path'], 8_000_000)
    if workspace.digest(raw) != pin['sha256']:
        raise ValueError(f'{label} changed after consumer mapping')
    try:
        return decode_json(raw)
    except (ValueError, RecursionError):
        raise ValueError(f'Invalid {label.lower()} JSON') from None


def capture_url(value):
    if (not isinstance(value, str) or not 0 < len(value) <= MAX_CAPTURE_URL_CHARS
            or any(ord(char) <= 32 or ord(char) == 127 or char == '\\' for char in value)):
        raise ValueError('Invalid capture URL')
    try:
        return urlsplit(value)
    except ValueError:
        raise ValueError('Invalid capture URL') from None


def capture_origin(parts):
    host = parts.hostname or ''
    if parts.scheme not in ('http', 'https') or not re.fullmatch(r'[a-zA-Z0-9.:-]+', host):
        raise ValueError('Capture provenance requires an HTTP(S) origin')
    try:
        port = parts.port
    except ValueError:
        raise ValueError('Invalid capture origin port') from None
    host = f'[{host}]' if ':' in host else host
    return f'{parts.scheme}://{host}' + (f':{port}' if port is not None else '')


def capture_sources(root_fd, index_pin, graph, graph_pin):
    sources = {}
    requests = {}

    def add(pin, owner_path, *, origin, target=None, screens=(), references=()):
        if not isinstance(pin, dict) or not sha256(pin.get('sha256')):
            raise ValueError('Capture media requires a local path and SHA-256')
        path = '/'.join([*asset_io.path_parts(owner_path)[:-1], *asset_io.path_parts(pin.get('path'))])
        asset_io.path_parts(path)
        mime = pin.get('mimeType')
        kind = MEDIA_TYPES.get(mime) if isinstance(mime, str) else None
        if kind is None or pin.get('mediaKind', kind) != kind:
            raise ValueError('Unsupported or inconsistent capture media type')
        digest = pin['sha256']
        origins = {origin}
        if target is not None:
            request = capture_url(target)
            if request.username is not None or request.password is not None or request.fragment:
                raise ValueError('Invalid capture media request')
            origins.add(capture_origin(request))
            request_key = (origin, target)
            if requests.setdefault(request_key, (digest, mime)) != (digest, mime):
                raise ValueError('Conflicting media pins for one capture request')
        entry = sources.setdefault(path.casefold(), {
            'path': path, 'sha256': digest, 'mimeType': mime, 'mediaKind': kind,
            'origins': set(), 'screens': set(), 'references': set(), 'license_status': 'unverified',
        })
        if (entry['path'], entry['sha256'], entry['mimeType']) != (path, digest, mime):
            raise ValueError('Conflicting media pins for one local path')
        entry['origins'].update(origins)
        entry['screens'].update(screens)
        entry['references'].update(references)

    if index_pin is not None:
        index = pinned_json(root_fd, index_pin, 'Capture index')
        if (not isinstance(index, dict) or index.get('schema') != CAPTURE_INDEX_SCHEMA
                or not isinstance(index.get('assets'), list)):
            raise ValueError(f'Expected a {CAPTURE_INDEX_SCHEMA} index')
        seen = set()
        for row in index['assets']:
            if not isinstance(row, dict) or row.get('status') not in ('available', 'unavailable'):
                raise ValueError('Invalid capture index record')
            origin = capture_origin(capture_url(row.get('origin')))
            target = row.get('requestTarget')
            if not isinstance(target, str) or not target:
                raise ValueError('Capture index record requires a request target')
            key = origin, target
            if key in seen:
                raise ValueError('Duplicate capture index request')
            seen.add(key)
            if row['status'] == 'unavailable':
                continue
            if (row.get('fetchUrl') != target or type(row.get('fetchStatus')) is not int
                    or row['fetchStatus'] != 200):
                raise ValueError('Capture index requires the exact successful media request')
            add(row, index_pin['path'], origin=origin, target=target)

    if graph is not None:
        nodes = {node['id']: node for node in graph['nodes']}
        observations = {}
        for edge in graph['edges']:
            screen, reference = nodes[edge['from']], nodes[edge['to']]
            if (edge['type'] == 'sourced from' and screen['type'] == 'screen'
                    and reference['type'] == 'reference' and reference.get('status') == 'observed'
                    and 'capture_sha256' in reference):
                if not sha256(reference['capture_sha256']):
                    raise ValueError('Invalid graph capture SHA-256')
                if not all(re.fullmatch(r'[\w.:-]{1,164}', node['id']) for node in (screen, reference)):
                    raise ValueError('Expected bounded screen and reference identifiers in capture graph')
                observations.setdefault(reference['id'], set()).add(screen['id'])
        for reference_id, screens in observations.items():
            reference = nodes[reference_id]
            origin = capture_origin(capture_url(reference.get('origin')))
            bound_media = reference.get('bound_media', [])
            if not isinstance(bound_media, list):
                raise ValueError('Graph capture bound_media must be a list')
            for pin in bound_media:
                if not isinstance(pin, dict) or not isinstance(pin.get('requestTarget'), str):
                    raise ValueError('Graph capture media requires a request target')
                add(pin, graph_pin['path'], origin=origin, target=pin['requestTarget'],
                    screens=screens, references=(reference_id,))
            for screen_id in screens:
                layers = nodes[screen_id].get('elements', [])
                if not isinstance(layers, list) or any(not isinstance(layer, dict) for layer in layers):
                    raise ValueError('Graph capture elements must be a list of objects')
                for layer in layers:
                    for key in ('asset', 'fallbackAsset'):
                        if key in layer:
                            add(layer[key], graph_pin['path'], origin=origin,
                                screens=(screen_id,), references=(reference_id,))
    return sources


def verify_capture_bytes(root_fd, evidence):
    mime, kind = evidence['mimeType'], evidence['mediaKind']
    raw = local_bytes(root_fd, evidence['path'], MAX_VIDEO_BYTES if kind == 'video' else MAX_MEDIA_BYTES)
    if workspace.digest(raw) != evidence['sha256']:
        raise ValueError('Captured media bytes differ from their SHA-256 pin')
    if mime == 'image/svg+xml':
        from web_design import validate_svg
        try:
            validate_svg(raw.decode('utf-8'))
        except ValueError:
            raise ValueError('Captured media does not match its SVG type') from None
    elif kind == 'video':
        from web_design_source import video_signature
        if not video_signature(raw, mime):
            raise ValueError('Captured media does not match its declared type')
    else:
        from web_design import image_signature
        if not image_signature(raw, mime):
            raise ValueError('Captured media does not match its declared type')


def consumer_inventory(root_fd, mapping, assets):
    raw = local_bytes(root_fd, mapping, 256_000)
    value = decode_json(raw)
    if (not isinstance(value, dict) or value.keys() - {'schema', 'consumers', 'graph', 'capture_index'}
            or value.get('schema') != CONSUMER_SCHEMA or not isinstance(value.get('consumers'), list)
            or not 1 <= len(value['consumers']) <= 256):
        raise ValueError('Expected a bounded asset consumer mapping')
    graph_pin = value.get('graph')
    graph = None
    graph_nodes = None
    if 'graph' in value:
        graph = pinned_json(root_fd, graph_pin, 'Canonical graph')
        errors, _ = contract.validate_graph(graph)
        if errors:
            raise ValueError('Invalid canonical graph')
        graph_nodes = {node['id']: node for node in graph['nodes']}
    index_pin = value.get('capture_index')
    if 'capture_index' in value and index_pin is None:
        raise ValueError('Expected a project-relative capture index pin')
    consumers = {}
    paths = set()
    required = {'id', 'filename', 'path', 'baseline_sha256'}
    optional = {'screen', 'reference', 'license'}
    for row in value['consumers']:
        if not isinstance(row, dict) or not required <= row.keys() or row.keys() - required - optional - {'source_asset'}:
            raise ValueError('Consumer rows require id, filename, path and baseline_sha256')
        key, filename, path, baseline = (row[field] for field in ('id', 'filename', 'path', 'baseline_sha256'))
        if (not isinstance(key, str) or not asset_io.SAFE_NAME.fullmatch(key) or key in consumers
                or not isinstance(filename, str) or baseline is not None and not sha256(baseline)):
            raise ValueError('Invalid consumer identity, filename or baseline')
        # A subset export may omit unselected rows, so their format comes from the mapped filename.
        export_format = assets[filename]['format'] if filename in assets else asset_io.filename_format(filename)
        asset_io.check_filename(filename, export_format)
        asset_io.check_filename(asset_io.path_parts(path)[-1], export_format)
        if path.casefold() in paths:
            raise ValueError('Consumer destinations must be unique')
        for field in row.keys() & optional:
            string = row[field]
            if not isinstance(string, str) or not 0 < len(string) <= 256 or any(ord(c) < 32 for c in string):
                raise ValueError('Consumer screen, reference and license require bounded text')
            if graph_nodes is not None and field in ('screen', 'reference'):
                if string not in graph_nodes or graph_nodes[string]['type'] != field:
                    raise ValueError(f'Consumer {key} {field} must name a graph {field} node')
        paths.add(path.casefold())
        consumers[key] = row
    if index_pin is not None or any('source_asset' in row for row in consumers.values()):
        sources = capture_sources(root_fd, index_pin, graph, graph_pin)
        protected = set(sources) | {mapping.casefold()}
        protected.update(pin['path'].casefold() for pin in (index_pin, graph_pin) if pin is not None)
        if paths & protected:
            raise ValueError('Consumer destinations overlap captured media or pinned input paths')
        verified = {}
        for row in consumers.values():
            if 'source_asset' not in row:
                continue
            pin = row['source_asset']
            validate_pin(pin)
            path = pin['path']
            evidence = sources.get(path.casefold())
            if not evidence or (evidence['path'], evidence['sha256']) != (path, pin['sha256']):
                raise ValueError('Consumer source asset must match pinned capture media by path and SHA-256')
            if path not in verified:
                verify_capture_bytes(root_fd, evidence)
                verified[path] = {key: sorted(item) if isinstance(item, set) else item
                                  for key, item in evidence.items()}
            row['source_evidence'] = verified[path]
    return consumers, workspace.digest(raw), graph_pin, index_pin


def compare_exports(previous, current, consumers):
    def observations(asset):
        asset = asset or {}
        metadata = asset.get('metadata', {})
        unavailable = metadata.get('unavailable_fields', [])
        fields = {field: metadata[field] for field in COMPARE_METADATA
                  if field in metadata and field not in unavailable}
        if 'node_id' in asset:
            fields['node_id'] = asset['node_id']
        if 'sha256' in asset:
            fields['visual_bytes'] = asset['sha256']
        if metadata.get('image_refs_complete') is not True:
            fields.pop('image_refs', None)
        if 'main_component' in fields:
            main = fields['main_component']
            if isinstance(main, dict) and 'key' in main:
                fields['main_component_key'] = main['key']
            elif main is None:
                fields['main_component_key'] = None
        return fields

    for filename in sorted(previous.keys() | current.keys()):
        old, new = previous.get(filename), current.get(filename)
        before, after = observations(old), observations(new)
        changed = {field: before[field] != after[field] if field in before and field in after else None
                   for field in COMPARE_FIELDS}
        if old is None:
            status = 'new'
        elif new is None:
            status = 'removed'
        elif any(changed.values()):
            status = 'changed'
        elif changed['visual_bytes'] is None:
            status = 'unavailable'
        else:
            status = 'unchanged'
        yield {'filename': filename, 'status': status, 'old': old, 'new': new,
               'changed': changed, 'unavailable': {
                   'old': [field for field in COMPARE_FIELDS if field not in before],
                   'new': [field for field in COMPARE_FIELDS if field not in after],
               }, 'consumers': [row for row in consumers.values() if row['filename'] == filename]}


def target_result(root_fd, target, assets, contents, *, write):
    filename = target['filename']
    if filename not in contents:
        item = assets.get(filename)
        failure = ({'stage': item['stage'], 'reason': item['reason']} if item else
                   {'stage': 'select-input', 'reason': 'Selected consumer file is absent from this export'})
        return {**target, 'status': 'error', **failure}
    parts = asset_io.path_parts(target['path'])
    try:
        with asset_io.directory(parts[:-1], start=root_fd) as parent:
            fcntl.flock(parent, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            published = asset_io.publish(parent, parts[-1], contents[filename], target['baseline_sha256'], write=write)
    except (OSError, ValueError) as error:
        return {**target, 'status': 'error', 'stage': 'publish',
                'reason': error.strerror if isinstance(error, OSError) else str(error)}
    # current_sha256 is the disk state when this call finished, the same value as after_sha256.
    return {**target, **published, 'current_sha256': published['after_sha256'],
            'desired_sha256': workspace.digest(contents[filename])}


def outcome(total, failed):
    return 'none' if not total else 'complete' if not failed else 'failed' if failed == total else 'partial'


def summarize(report):
    items = {row['filename']: row['status'] for row in report['items']}
    failed_items = sum(status == 'error' for status in items.values())
    targets = report.get('targets', [])
    tally = {status: sum(row['status'] == status for row in targets) for status in ('conflict', 'error')}
    failed = sum(tally.values())
    summary = {'items': {'total': len(items), 'ok': len(items) - failed_items, 'error': failed_items,
                         'outcome': outcome(len(items), failed_items)},
               'targets': {'total': len(targets), 'succeeded': len(targets) - failed, **tally,
                           'outcome': outcome(len(targets), failed)}}
    if 'consumers' in report:
        inputs = [{'ok': 'available', 'error': 'error'}.get(items.get(row['filename']), 'absent')
                  for row in report['consumers']]
        summary['inputs'] = {'total': len(inputs), **{key: inputs.count(key) for key in ('available', 'error', 'absent')}}
    return summary


def execute(args):
    source, assets, contents, input_inventory = accepted_export(
        args.workspace, args.operation_id, args.task, args.file_key, args.page_id, args.expected_revision)
    report = {'source': source, 'items': list(assets.values()), 'admitted_input_inventory': input_inventory}
    previous_source, previous_assets = None, {}
    if getattr(args, 'previous_operation_id', None) is not None:
        if args.previous_operation_id == args.operation_id:
            raise ValueError('Previous and current exports require distinct operation IDs')
        previous_source, previous_assets, _, _ = accepted_export(
            args.workspace, args.previous_operation_id, args.previous_task or args.task,
            args.file_key, args.page_id, args.previous_revision or args.expected_revision)
        if previous_source['project'] != source['project']:
            raise ValueError('Previous export is outside the signed project scope')
        report['previous_source'] = previous_source
    if args.command == 'save':
        with asset_io.root_directory(args.out, write=True) as root_fd:
            report['targets'] = [target_result(root_fd, {'filename': name, 'path': name, 'baseline_sha256': None},
                                               assets, contents, write=True) for name in assets]
    elif args.command != 'index' or args.mapping is not None or args.project is not None:
        if args.mapping is None or args.project is None:
            raise ValueError('--project and --mapping are required together')
        with asset_io.root_directory(args.project, write=args.command == 'apply') as root_fd:
            consumers, mapping_sha, graph_pin, index_pin = consumer_inventory(root_fd, args.mapping, previous_assets | assets)
            report.update(consumers=list(consumers.values()), mapping_sha256=mapping_sha, graph=graph_pin)
            if index_pin is not None:
                report['capture_index'] = index_pin
            if args.command == 'index':
                return report, 0
            selected = sorted(args.select)
            if len(set(selected)) != len(selected) or not set(selected) <= consumers.keys():
                raise ValueError('Select distinct known consumer IDs')
            rebaseline = sorted(args.rebaseline)
            if len(set(rebaseline)) != len(rebaseline) or not set(rebaseline) <= set(selected):
                raise ValueError('Rebaseline requires distinct selected consumer IDs')
            targets = {key: consumers[key].copy() for key in selected}
            for key in rebaseline:
                filename = targets[key]['filename']
                baseline = previous_assets.get(filename, {}).get('sha256')
                if baseline is None or filename not in contents:
                    raise ValueError(f'Rebaseline for {key} requires validated bytes in both exports for {filename}')
                targets[key]['baseline_sha256'] = baseline
            root_info = os.fstat(root_fd)
            reviewed = workspace.digest(workspace.encode({
                'source': source, 'previous_source': previous_source, 'mapping': mapping_sha,
                'selected': selected, 'rebaseline': rebaseline,
                'project': [root_info.st_dev, root_info.st_ino],
            }))
            if args.command == 'apply' and not hmac.compare_digest(args.reviewed_sha256, reviewed):
                raise ValueError('Apply requires the preview SHA of the exact receipts, mapping, root, selection and baselines')
            if args.command != 'apply':
                report['comparison'] = list(compare_exports(previous_assets, assets, consumers))
            if args.command != 'diff':
                report['reviewed_sha256'] = reviewed
            report['targets'] = [target_result(root_fd, target, assets, contents, write=args.command == 'apply')
                                 for target in targets.values()]
    failed = any(row['status'] in ('error', 'conflict') for row in report.get('targets', []))
    return report, 2 if failed else 0


def main(argv=None):
    exits = ('Exit status 2 means the run was refused or a saved, previewed or applied target ended in conflict or '
             'error. index and diff without --select only read and exit 0 even when export items failed; read '
             'summary.items.outcome (complete, partial, failed or none) for completeness.')
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False, epilog=exits)
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('index', 'save', 'diff', 'preview', 'apply'):
        action = sub.add_parser(command, allow_abbrev=False, epilog=exits)
        for field in ('workspace', 'operation-id', 'task', 'file-key', 'page-id', 'expected-revision'):
            action.add_argument('--' + field, required=True)
        if command == 'save':
            action.add_argument('--out', required=True, help='Existing output directory; existing bytes are preserved')
        else:
            action.add_argument('--project', required=command != 'index', help='Existing consumer project root')
            action.add_argument('--mapping', required=command != 'index', help='Mapping JSON relative to --project')
        if command in ('diff', 'preview', 'apply'):
            action.add_argument('--previous-operation-id', required=command == 'diff',
                                help='Earlier terminal export in the same workspace, file and page')
            action.add_argument('--previous-task', help='Earlier signed task key (defaults to --task)')
            action.add_argument('--previous-revision', help='Earlier signed task revision (defaults to --expected-revision)')
            action.add_argument('--select', action='append', default=[], required=command != 'diff',
                                help='Consumer ID to check or apply, repeatable')
            action.add_argument('--rebaseline', action='append', default=[], metavar='CONSUMER',
                                help='Use the previous export SHA as this selected consumer’s baseline, repeatable')
        if command == 'apply':
            action.add_argument('--reviewed-sha256', required=True)
    args = parser.parse_args(argv)
    if (args.command in ('diff', 'preview', 'apply') and args.previous_operation_id is None
            and (args.previous_task is not None or args.previous_revision is not None or args.rebaseline)):
        parser.error('--previous-task, --previous-revision and --rebaseline require --previous-operation-id')
    try:
        report, code = execute(args)
        report = {'summary': summarize(report), **report}
    except (ValueError, OSError, TypeError, KeyError, RecursionError) as error:
        parser.exit(2, f'Asset exchange could not run. {error}\n')
    print(json.dumps(report, ensure_ascii=True, allow_nan=False, indent=2))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
