#!/usr/bin/env python3
"""Extract selected token defaults from pinned source bytes, without executing source."""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True

import argparse
import hashlib
import json
from pathlib import Path
import re

from design_adoption import exact, require, flatten
from graph_document import read_json
import schema_ids

MAPPING = Path(__file__).resolve().parents[1] / 'examples/platform-design/astryx.json'


def extract(spec, pins=None):
    exact(spec,'source revision')
    source = Path(spec['source'])
    mapping = read_json(MAPPING)
    require(source.is_absolute() and source.resolve() == source and spec['revision'] == mapping['revision'],
            'Use the pinned Astryx packages/core/src directory')
    content = {}
    for path, expected in mapping['files'].items():
        file = source / path
        require(file.resolve() == file and file.is_file(), 'Missing pinned source')
        raw = file.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == expected,'Changed Astryx input')
        if pins is not None:
            pins.append(dict(path=str(file),sha256=expected))
        content[path] = raw.decode()
    text = content['theme/tokens.stylex.ts']
    modes = {'Light':{}, 'Dark':{}}
    for name in ('accent','on-accent','background-body','background-surface','text-primary','error','on-error'):
        pair = re.search(r"'--color-" + name + r"': 'light-dark\((#\w{6}), (#\w{6})\)'", text)
        require(pair, 'Expected light and dark colors')
        for tokens, color in zip(modes.values(),pair.groups()):
            tokens.setdefault('color',{})[name] = {'$type':'color','$value':color}
    for name in ('size-element-sm','size-element-md','size-element-lg','radius-element','spacing-6'):
        unit = re.search(r"'--" + name + r"': '([0-9.]+)(px|rem)'",text)
        require(unit,'Expected fixed element dimensions')
        value = float(unit[1]) * (16 if unit[2] == 'rem' else 1)
        for tokens in modes.values():
            group, field = name.split('-',1)
            tokens.setdefault(group,{})[field] = {'$type':'number','$value':value}
    for variant in mapping['props']['variant']:
        require(re.search(r'^  ' + variant + r': \{',content['Button/Button.tsx'],re.M), 'Button API changed')
    for table in modes.values():
        table['button'] = {'primary':{'$type':'color','$value':'{color.accent}'}}
    return {'mapping':mapping,'modes':modes}


def binding_plan(preview, readback):
    lab = readback['component_lab']
    require(lab['revision'] == preview['mapping']['revision'] and lab.get('instances'), 'Read the matching component revision')
    bindings = []
    for row in lab['variants']:
        users = [item['id'] for item in lab['instances'] if item['main'] == row['id']]
        if not users:
            continue
        for item in row.get('binding_candidates',[]):
            bindings.append(dict(item, main=row['id'], instances=users))
    require({'color','backgroundColor','height','borderRadius','gap'} <= {b['field'] for b in bindings},
            'Read all requested button, text, surface and spacing consumers')
    return dict(collection='Astryx · ' + lab['revision'][:12], modes=preview['modes'], bindings=bindings)


def change_plan(preview, readback, source, changed):
    """Accept one literal token change and preserve the exact remaining code."""
    before = source.read_text()
    after = changed.read_text()
    data = readback['adoption']
    require(data['collection_id'] and data['consumers'], 'Read bound consumers before a code update')
    definitions = {key:(kind,value) for key,kind,value in flatten(preview['modes']['Light'])}
    for name,(kind,_) in definitions.items():
        if kind != 'COLOR' or not name.startswith('color/'):
            continue
        prefix = "'--" + name.replace('/','-') + "': 'light-dark("
        match = re.search(re.escape(prefix)+r'(#[0-9A-Fa-f]{6}), (#[0-9A-Fa-f]{6})',after)
        if not match:
            continue
        for index, mode in enumerate(('Light','Dark'),1):
            start,end = match.span(index)
            if after == before or after[:start] != before[:start] or after[end:] != before[end:]:
                continue
            item, = [entry for entry in data['inventory'] if entry['name'] == name]
            mode_id, = [row['modeId'] for row in data['modes'] if row['name']==mode]
            old = dict((k,v) for k,_,v in flatten(preview['modes'][mode]))[name]
            require(item['type'] == kind and item['current'] and all(abs(item['values'][mode_id].get(k,1)-v) < 1e-6 for k,v in old.items()),
                    'The observed source value has changed')
            value = next(flatten({'new':{'$type':'color','$value':match[index]}}))[2]
            require(old != value, 'No token change')
            return dict(variable_id=item['id'], mode_id=mode_id, before=old, after=value)
    raise ValueError('One supported color literal may change at a time')


def check_inputs(plan):
    source = plan['code_inputs']
    exact(source,'lab files')
    expected = []
    preview = extract(source['lab'],expected)
    files = source['files']
    count = 4 if 'variableedit' in plan else 3
    require(isinstance(files,list) and len(files)==count and files[:2] == expected, 'Pin source and observed input files')
    for item in files[2:]:
        exact(item,'path sha256')
        path = Path(item['path'])
        require(path.is_absolute() and path.resolve() == path and path.is_file() and
                hashlib.sha256(path.read_bytes()).hexdigest() == item['sha256'], 'Source or observation changed')
    observation = read_json(files[2]['path'])
    require((observation['fileKey'],observation['pageId']) == (plan['file_key'],plan['page_id']), 'Observed scope differs')
    if count == 3:
        require(plan['adoption'] == binding_plan(preview,observation), 'Consumer plan differs from observations')
    else:
        actual = change_plan(preview,observation,Path(files[0]['path']),Path(files[3]['path']))
        require(actual == plan['variableedit'], 'Source update differs from review')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source','file-key','page-id','out'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--readback',type=Path)
    parser.add_argument('--changed-tokens',type=Path)
    args = parser.parse_args()
    spec = {'source':str(Path(args.source).resolve()),'revision':read_json(MAPPING)['revision']}
    pins = []
    preview = extract(spec,pins)
    plan = dict(schema=schema_ids.ID['nativeEditPlan'], file_key=args.file_key, page_id=args.page_id, component_lab=spec)
    if args.changed_tokens and not args.readback:
        parser.error('A readback is required for code changes')
    if args.readback:
        readback = read_json(args.readback)
        require((readback.get('fileKey'),readback.get('pageId')) == (args.file_key,args.page_id),
                'Readback does not match the selected scope')
        for file in [args.readback, args.changed_tokens]:
            if file:
                pins.append(dict(path=str(file.resolve()),sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
        del plan['component_lab']
        plan['code_inputs'] = dict(lab=spec,files=pins)
        if args.changed_tokens:
            edit = change_plan(preview,readback,Path(spec['source'])/'theme/tokens.stylex.ts',args.changed_tokens)
            plan['variableedit'] = edit
            preview['change'] = edit
        else:
            plan['adoption'] = binding_plan(preview,readback)
            preview['bindings'] = plan['adoption']['bindings']
    from native_edit import validate_plan
    validate_plan(plan)
    with Path(args.out).open('x') as stream:
        json.dump(plan,stream,indent=2)
    print(json.dumps(preview,indent=2))


if __name__ == '__main__':
    main()
