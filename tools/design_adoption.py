"""Compile a bounded DTCG subset and ID-pinned prototype changes for native-edit."""
import re

import color_values
from graph_design_system import SUPPORTED_PROPERTY_TYPES, _validate_property, _validate_value
import local_endpoint

KEY = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}')
FIELDS = {'backgroundColor', 'color', 'borderRadius', 'gap', 'width', 'height',
          'paddingLeft', 'paddingRight', 'paddingTop', 'paddingBottom'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def exact(row, keys):
    require(isinstance(row, dict) and set(row) == set(keys.split()), f'Expected fields {keys}')


def flatten(group, prefix='', inherited=None):
    require(isinstance(group, dict) and group and len(prefix) <= 120, 'Bounded token group required')
    kind = group.get('$type', inherited)
    require(kind in (None, 'color', 'number', 'dimension'), 'Expected color, number or px dimension')
    if '$value' in group:
        require(prefix and kind and set(group) <= {'$type', '$value'}, 'Typed token required')
        value = group['$value']
        native = 'COLOR' if kind == 'color' else 'FLOAT'
        if isinstance(value, str) and value.startswith('{') and value.endswith('}'):
            value = {'alias': value[1:-1].replace('.', '/')}
        else:
            if kind == 'color' and isinstance(value, str) and color_values.HEX_COLOR_OPAQUE_RE.fullmatch(value):
                value = color_values.parse_hex_rgb(value)
            elif kind == 'color' and isinstance(value, dict) and 'colorSpace' in value:
                require(set(value) <= {'colorSpace', 'components', 'alpha'} and value['colorSpace'] == 'srgb'
                        and isinstance(value.get('components'), list) and len(value['components']) == 3,
                        'Expected opaque sRGB components')
                value = dict(zip('rgb', value['components']), a=value.get('alpha', 1))
            elif kind == 'dimension':
                exact(value, 'unit value')
                require(value['unit'] == 'px', 'Only px dimensions are supported')
                value = value['value']
            _validate_value(native, value, prefix)
            if native == 'COLOR':
                value = dict(value, a=1)
        yield prefix, native, value
        return
    for name, row in group.items():
        if name == '$type':
            continue
        require(KEY.fullmatch(name), 'Use ASCII token path segments')
        yield from flatten(row, prefix + '/' + name if prefix else name, kind)


def compile_adoption(data, node_id):
    exact(data, 'collection modes bindings')
    name = data['collection']
    require(isinstance(name, str) and 0 < len(name.strip()) <= 100, 'Expected a page-owned collection name')
    modes = data['modes']
    require(isinstance(modes, dict) and 1 <= len(modes) <= 4, 'Declare 1 to 4 variable modes')
    require(all(isinstance(m, str) and KEY.fullmatch(m) for m in modes), 'Mode names must match token key format')
    if set(modes) == {'Light', 'Dark'}:
        ordered_modes = ['Light', 'Dark']
    elif set(modes) == {'Light'}:
        ordered_modes = ['Light']
    else:
        ordered_modes = list(modes)
    tokens = {}
    resolved = {}
    for mode in ordered_modes:
        values = {key: (kind, value) for key, kind, value in flatten(modes[mode])}
        require(0 < len(values) <= 128 and (not tokens or tokens.keys() == values.keys()), 'Mode token set differs')
        for key, (kind, value) in values.items():
            token = tokens.setdefault(key, dict(name=key, type=kind, values={}))
            require(token['type'] == kind, 'Mode token type differs')
            token['values'][mode] = value
            seen = set()
            while isinstance(value, dict) and 'alias' in value:
                target = value['alias']
                require(target not in seen and target in values and values[target][0] == kind,
                        'Alias missing, cyclic or incompatible')
                seen.add(target)
                value = values[target][1]
            resolved[key, mode] = value
    bindings = data['bindings']
    require(isinstance(bindings, list) and 1 <= len(bindings) <= 128, 'Declare 1 to 128 main bindings')
    seen = set()
    for row in bindings:
        exact(row, 'main node instances field token before')
        instances = row['instances']
        require(isinstance(instances, list) and len(instances) <= 128 and
                all(isinstance(i, str) and node_id.fullmatch(i) for i in [row['main'], row['node'], *instances])
                and len(set(instances)) == len(instances), 'Exact main, layer and instance IDs required')
        field, key = row['field'], row['token']
        require(isinstance(field, str) and field in FIELDS,
                'Use borderRadius for cornerRadius (FLOAT, COMPONENT/FRAME/RECTANGLE). Unsupported binding field')
        require(isinstance(key, str) and key in tokens and (row['node'], field) not in seen, 'Unknown token or duplicate field')
        seen.add((row['node'], field))
        kind = tokens[key]['type']
        require(SUPPORTED_PROPERTY_TYPES[field] == kind, f'{field} expects {SUPPORTED_PROPERTY_TYPES[field]}')
        _validate_value(kind, row['before'], field)
        for mode in ordered_modes:
            _validate_property(field, kind, resolved[key, mode])
            if field in ('width', 'height'):
                require(resolved[key, mode] > 0, 'Positive fixed size required')
    return dict(collection=name, modes=ordered_modes, tokens=list(tokens.values()), bindings=bindings)


def validate_prototype(data, node_id):
    recovery = isinstance(data, dict) and 'recovery' in data
    exact(data, 'key label start frames actions' + (' recovery' if recovery else ''))
    require(isinstance(data['key'], str) and KEY.fullmatch(data['key']) and isinstance(data['label'], str)
            and 0 < len(data['label'].strip()) <= 120, 'Use an ASCII key and a separate display label')
    frames = data['frames']
    require(isinstance(frames, list) and 1 <= len(frames) <= 64 and data['start'] in frames and
            all(isinstance(i, str) and node_id.fullmatch(i) for i in frames) and len(set(frames)) == len(frames),
            'Exact root frame IDs required')
    actions = data['actions']
    require(isinstance(actions, list) and 1 <= len(actions) <= 128, 'Bounded actions required')
    if recovery:
        exact(data['recovery'], 'before failed after')
        require(len(actions) == 1 and isinstance(actions[0], dict) and actions[0].get('before') == []
                and all(isinstance(v, str) and local_endpoint.OP_ID_RE.fullmatch(v) for v in data['recovery'].values()),
                'Recovery requires one originally empty control and three operation IDs')
    seen = set()
    for action in actions:
        require(isinstance(action, dict), 'Scoped prototype action required')
        kind = action.get('action')
        if kind in ('SET_VARIABLE', 'CONDITIONAL'):
            exact(action, 'frame source before action target variable value' + (' otherwise' if kind == 'CONDITIONAL' else ''))
            require(isinstance(action['variable'], str) and 0 < len(action['variable']) <= 180, 'Actual variable ID required')
            _validate_value('FLOAT', action['value'], 'prototype')
            if kind == 'CONDITIONAL':
                require(action['otherwise'] in frames, 'Conditional needs a declared alternative')
        else:
            exact(action, 'frame source before action target')
        source, target = action['source'], action['target']
        require(isinstance(source, str) and node_id.fullmatch(source) and source not in seen and
                action['frame'] in frames and isinstance(action['before'], list), 'Pin unique controls and observed reactions')
        seen.add(source)
        require((kind in ('NAVIGATE', 'OVERLAY', 'CONDITIONAL') and target in frames)
                or (kind in ('CLOSE', 'BACK', 'SET_VARIABLE') and target is None), 'Unsupported prototype action or destination')
