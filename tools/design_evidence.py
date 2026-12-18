#!/usr/bin/env python3
"""Summarize a pinned operation without inferring acceptance from transport success."""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
from pathlib import Path
import re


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
    elif name == 'decode_json':
        from graph_document import decode_json as _mod
    elif name == 'private_io':
        import private_io as _mod
    elif name == 'base64':
        import base64 as _mod
    else:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    globals()[name] = _mod
    return _mod


def drift_kind(row):
    reason = row.get('reason', '').lower()
    if 'overlap' in reason:
        return 'overlap'
    if row.get('reflowed'):
        return 'wrapping'
    if 'space' in reason or 'fit' in reason or 'taller' in reason:
        return 'possible-clipping'
    if reason or any(abs(row.get(field,0)) > 1 for field in ('offset_x','offset_y')):
        return 'position'
    if 'offset_x' in row and 'offset_y' in row and row.get('native_width',0) <= row.get('observed_width',0):
        return 'text-fitting'
    return 'review-width'


def claims(data):
    result = {}
    adoption = data.get('adoption')
    if adoption:
        inventory = adoption['inventory']
        uses = adoption['consumers']
        result.update(tokens_resolved=adoption['tokens_resolved'], created=adoption['variables_created'],
                      inventory=len(inventory), bindings=sum(bool(row.get('binding')) for row in uses),
                      effective_values=bool(uses) and all(row['linked'] or row['override'] for row in uses),
                      live=bool(inventory and adoption['collection_id'] and uses) and
                      any(row.get('linked') and not row.get('instance') for row in uses) and
                      all(row['id'] and row['current'] for row in inventory) and
                      all(row['binding'] and row['linked'] or row['override'] for row in uses))
    lab = data.get('component_lab')
    if lab and 'variants' in lab:
        mains = {row['id'] for row in lab['variants']}
        instances = lab['instances']
        result.update(masters=len(mains), variants=sum(row['name'].startswith('Variant=') for row in lab['variants']),
                      nested=sum(bool(row['ancestors']) for row in instances),
                      main_links=bool(instances) and all(row['main'] in mains for row in instances),
                      live_bindings=lab['live_bindings'])
    flow = data.get('prototype_flow')
    if flow:
        result['saved_reactions'] = bool(flow.get('start') and flow.get('actions') and
                                         all(row['current'] for row in flow['actions']))
    review = data.get('platform_review')
    if review:
        result.update(status=review['status'], conflicts=len(review['conflicts']), revalidate=review['revalidate'],
                      attached={k:v['result'] for k,v in review.get('evidence',{}).items()})
    return result


def _terminal_result(root, operation_id, state):
    if not re.fullmatch('[a-f0-9]{32}',operation_id):
        raise ValueError('Exact operation required')
    ws = _lazy('workspace')
    ctrl = _lazy('control')
    root = ws.private_dir(root)
    directory = ws.private_dir(ws.child(root,'.control'))
    operation = ctrl._read_request(directory, operation_id)
    if operation['state'] != state or not operation.get('readback'):
        raise ValueError('Expected a terminal ' + state + ' readback. Resolve uncertain writes with scoped discovery.')
    path = ws.child(directory,'readbacks/' + operation_id + '.json')
    raw = ws.regular(path, private=True, limit=ctrl.MAX_READBACK).read_bytes()
    receipt = ws.read(ws.child(directory,'receipts/' + operation_id + '.json'),private=True)
    if receipt != operation:
        raise ValueError('Terminal receipt differs from the selected operation')
    keys = ('id','claim_id','session_id','file_key','page_id','revision')
    payload = {key:operation[key] for key in keys}
    payload.update(status=state, readback_json=raw.decode())
    if state == 'error':
        payload['error'] = operation['error']
    if operation.get('change_fence') is not None:
        payload['change_fence'] = operation['change_fence']
    if (operation.get('result_payload_sha256') != ws.digest(json.dumps(payload,sort_keys=True,separators=(',',':')).encode())
            or not any(event.get('phase') == 'native-started' for event in operation.get('phase_events',[]))):
        raise ValueError('Missing native start or modified readback')
    return operation, raw, _lazy('decode_json')(raw)


def observed_operation(root, operation_id):
    operation, raw, data = _terminal_result(root, operation_id, 'ok')
    row = _lazy('control').task(root,operation)
    if row['kind'] != 'native-edit':
        raise ValueError('Expected an admitted native-edit task')
    edit = data['native_edit']
    if ((data['fileKey'],data['pageId']) != (row['fileKey'],row['pageId']) or
            edit['plan_sha256'] != row['input_pins']['--plan'] or edit['operation'] != operation['operation']):
        raise ValueError('Wrong task, scope or plan')
    return operation,row,raw,data


def recovery_reactions(root, plan):
    """Bind a legacy orphan to the same admitted input across generator upgrades."""
    ws = _lazy('workspace')
    flow = plan['prototype_flow']
    ids = flow['recovery']
    before, _, first = _terminal_result(root, ids['before'], 'ok')
    failed, _, error = _terminal_result(root, ids['failed'], 'error')
    after, _, last = _terminal_result(root, ids['after'], 'ok')
    if (not before['completed_at'] < failed['created_at'] <= failed['completed_at'] < after['created_at']
            or failed['operation'] != 'apply' or error.get('error') != 'Reaction getter differs'
            or failed['error'] != error['error'] or error.get('status') != 'failed'):
        raise ValueError('Expected a read, failed reaction write and subsequent read')
    for request, data in ((before, first), (failed, error), (after, last)):
        if (any(request[key] != failed[key] for key in ('key','revision','file_key','page_id'))
                or (request['file_key'], request['page_id']) != (plan['file_key'], plan['page_id'])
                or (data['fileKey'], data['pageId']) != (plan['file_key'], plan['page_id'])):
            raise ValueError('Recovery task, revision or scope changed')
    rows = [row for row in ws.current(root, repair=False)['tasks']
            if row['key'] == failed['key'] and row['kind'] == 'native-edit']
    if (len(rows) != 1 or rows[0]['generator_args'][:1] != ['--plan']
            or (rows[0]['fileKey'], rows[0]['pageId']) != (plan['file_key'], plan['page_id'])):
        raise ValueError('Original prototype task required')
    row = rows[0]
    raw = ws.regular(Path(row['generator_args'][1]), limit=128_000).read_bytes()
    pin = ws.digest(raw)
    original = _lazy('decode_json')(raw)['prototype_flow']
    edge, = flow['actions']
    if (pin != row['input_pins']['--plan'] or 'recovery' in original or edge not in original['actions']
            or {**original, 'actions':[edge], 'recovery':ids} != flow):
        raise ValueError('Recovery differs from the original prototype plan')

    def reactions(request, data):
        edit = data['native_edit']
        if (request['operation'] != 'read' or edit['operation'] != 'read' or edit['plan_sha256'] != pin):
            raise ValueError('Original input and read required')
        action, = [a for a in data['prototype_flow']['actions'] if a['source'] == edge['source']]
        return action['reactions']

    observed = reactions(after, last)
    if reactions(before, first) != [] or not observed:
        raise ValueError('No orphaned reaction to restore')
    return observed


def summarize(root, operation_id, out, write_id=None):
    ws = _lazy('workspace')
    ctrl = _lazy('control')
    pio = _lazy('private_io')
    operation,row,raw,data = observed_operation(root,operation_id)
    edit = data['native_edit']
    observed = claims(data)
    setup = ctrl.prepared_status(root,row['key'],operation['revision'])
    result = {'authored':{'plan_sha256':edit['plan_sha256'],'revision':operation['revision']},
              'rendered':[], 'readback':{'sha256':hashlib.sha256(raw).hexdigest(),'checks':observed},
              'present':{'launched':'unverified','scenario':'unverified'}, 'acceptance':'pending',
              'target':{'page':row['pageId'],'task':row['key']}, 'version':ctrl.LOADED_VERSION,
              'write':edit['applied'], 'next_action':'read-current' if edit['applied'] else 'compare-evidence'}
    result['workspace'] = {key:setup[key] for key in ('plugin_id','server_online','expected_generation',
                                                      'loaded_generation','state','current_revision')}
    result['context'] = {'file_sha256':ws.digest(row['fileKey'].encode()), 'page':row['pageId']}
    if write_id:
        write, _, write_raw, written = observed_operation(root, write_id)
        if (operation['operation'] != 'read' or write['operation'] != 'apply' or
                not written['native_edit'].get('applied') or write['completed_at'] >= operation['completed_at'] or
                any(write[k] != operation[k] for k in ('key','revision','file_key','page_id'))):
            raise ValueError('Apply and later read must share task, scope and revision')
        result['write'] = True
        result['apply'] = {'sha256':ws.digest(write_raw),'checks':claims(written)}
    if setup['state'] != 'prepared':
        result['next_action'] = setup['next_action']
    out.mkdir(mode=0o700,exist_ok=False)
    for index,screen in enumerate(data.get('web_design',{}).get('screens',[])):
        drifts = [drift_kind(d) for d in screen.get('layout_drifts',[])]
        item = {'screen':screen.get('screen_id'), 'text_fitting':drifts.count('text-fitting'),
                'review':[d for d in drifts if d != 'text-fitting']}
        preview = screen.get('preview')
        if preview:
            png = _lazy('base64').b64decode(preview['data'],validate=True)
            if preview['mimeType'] != 'image/png' or not png.startswith(b'\x89PNG\r\n\x1a\n'):
                raise ValueError('Malformed preview')
            item.update(attachment=f'screen-{index}.png',sha256=hashlib.sha256(png).hexdigest())
            pio.atomic_write(out/item['attachment'],png)
        result['rendered'].append(item)
    result['rendered'].sort(key=lambda r:-len(r['review']))
    pio.atomic_write_json(out/'manifest.json',result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--id',required=True)
    parser.add_argument('--write-id')
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    _lazy('control').require_work_current(args.workspace)
    value = summarize(args.workspace,args.id,args.out,args.write_id)
    print(json.dumps(value,ensure_ascii=False))
