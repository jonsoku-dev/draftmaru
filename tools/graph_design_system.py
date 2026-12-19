#!/usr/bin/env python3
"""Resolve canonical graph tokens and export their exact values for native/web use."""
import copy
from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
import re
import struct
import sys
from pathlib import Path
import tempfile

from graph_document import decode_json
from conditional_publish import PublishConflict, publish, root_directory
import runtime_limits

MAX_SELECTOR_LEN = 1024


class LoadedGraph(dict):
    """Graph data carrying the hash of the exact source bytes, outside its schema."""


_GRAPH_JSON = json.JSONEncoder(ensure_ascii=False, indent=2, allow_nan=False)


def _encode(value):
    return (_GRAPH_JSON.encode(value) + '\n').encode('utf-8')


def _clone_json(value):
    t = type(value)
    if t is str or t is int or t is float or t is bool or value is None:
        return value
    if t is dict or isinstance(value, dict):
        return {k: _clone_json(v) for k, v in value.items()}
    if t is list or isinstance(value, list):
        return [_clone_json(item) for item in value]
    return copy.deepcopy(value)


def load_graph_bytes(raw, source_sha256=None):
    graph = LoadedGraph(decode_json(raw))
    graph.source_sha256 = hashlib.sha256(raw).hexdigest() if source_sha256 is None else source_sha256
    return graph


def load_graph(path):
    raw = Path(path).read_bytes()
    return load_graph_bytes(raw)


_FLOAT32_STRUCT = struct.Struct('<f')
_FLOAT_MAX_INT_BITS = sys.float_info.max_exp
_CTRL_CHAR_RE = re.compile(r'[\x00-\x1f]')
_FONT_FAMILY_BAD_RE = re.compile(r'[,;:{}\\\"\'<>/]')
_INSTANCE_SWAP_RE = re.compile(r'[A-Za-z0-9_.:/-]+')
_SELECTOR_RE = re.compile(r'[A-Za-z0-9_#.*:(), >+~-]+')
_CAMEL_RE = re.compile(r'[A-Z]')


def _copy_token_value(value):
    return dict(value) if isinstance(value, dict) else value


def _number(value):
    t = type(value)
    if t is float:
        return math.isfinite(value)
    if t is int:
        if value.bit_length() < _FLOAT_MAX_INT_BITS:
            return True
        try:
            return math.isfinite(value)
        except OverflowError:
            return False
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _utf16_len(text):
    return len(text.encode('utf-16-le', 'surrogatepass')) // 2


def _float32(value):
    try:
        return _FLOAT32_STRUCT.unpack(_FLOAT32_STRUCT.pack(value))[0]
    except (OverflowError, struct.error):
        return value


def _is_valid_color(value):
    if not isinstance(value, dict):
        return False
    n = len(value)
    if n == 3:
        if 'r' not in value or 'g' not in value or 'b' not in value:
            return False
    elif n == 4:
        if 'r' not in value or 'g' not in value or 'b' not in value or 'a' not in value:
            return False
        a = value['a']
        if not (_number(a) and a == 1):
            return False
    else:
        return False
    r, g, b = value['r'], value['g'], value['b']
    return (
        _number(r) and 0 <= r <= 1 and
        _number(g) and 0 <= g <= 1 and
        _number(b) and 0 <= b <= 1
    )


def same_value(first, second):
    t1, t2 = type(first), type(second)
    if (t1 is bool) != (t2 is bool):
        return False
    if t1 is dict or t2 is dict or (isinstance(first, dict) and isinstance(second, dict)):
        if (isinstance(first, dict) and isinstance(second, dict)
                and 'r' in first and 'g' in first and 'b' in first
                and 'r' in second and 'g' in second and 'b' in second):
            if not (_is_valid_color(first) and _is_valid_color(second)):
                return False
            return (
                abs(first['r'] - second['r']) <= 1e-6 and
                abs(first['g'] - second['g']) <= 1e-6 and
                abs(first['b'] - second['b']) <= 1e-6
            )
        return first == second
    if first == second:
        return True
    # Figma keeps numbers at 32-bit precision, so 12.1 reads back as 12.100000381469727.
    return _number(first) and _number(second) and _float32(first) == _float32(second)


def _validate_value(kind, value, name):
    if kind == 'FLOAT':
        valid = _number(value)
    elif kind == 'COLOR':
        valid = _is_valid_color(value)
    elif kind == 'STRING':
        valid = isinstance(value, str) and bool(value.strip()) and not _CTRL_CHAR_RE.search(value)
    elif kind == 'BOOLEAN':
        valid = type(value) is bool
    else:
        valid = False
    if not valid:
        raise ValueError(f'invalid {kind} token value: {name}')


_FLOAT_PROPERTIES = {'fontSize', 'paddingLeft', 'paddingRight', 'paddingTop', 'paddingBottom',
                     'gap', 'gridRowGap', 'gridColumnGap', 'counterAxisSpacing',
                     'borderWidth', 'borderRadius', 'width', 'height', 'minWidth', 'minHeight'}
_COLOR_PROPERTIES = {'color', 'backgroundColor', 'borderColor'}
_SECRET_VALUE_RE = re.compile(
    r'(?i)(?:sk-[a-z0-9]{16,}|ghp_[a-z0-9]{16,}|figd_[a-z0-9_-]{16,}|bearer\s+[a-z0-9._-]{16,}|-----begin [a-z ]*private key-----)'
)
SUPPORTED_PROPERTY_TYPES = {**dict.fromkeys(_FLOAT_PROPERTIES, 'FLOAT'),
                            **dict.fromkeys(_COLOR_PROPERTIES, 'COLOR'),
                            'fontFamily': 'STRING',
                            'visible': 'BOOLEAN',
                            'characters': 'STRING',
                            'instanceSwap': 'STRING'}
_CSS_PROPERTY_NAMES = {
    **{prop: _CAMEL_RE.sub(lambda match: '-' + match[0].lower(), prop) for prop in SUPPORTED_PROPERTY_TYPES},
    'borderStyle': 'border-style',
}


def _validate_property(prop, kind, value):
    expected_kind = SUPPORTED_PROPERTY_TYPES.get(prop)
    if expected_kind is None:
        raise ValueError(f'unsupported component property: {prop}')
    valid = kind == expected_kind
    if prop in _FLOAT_PROPERTIES:
        valid = valid and value >= 0 and (prop != 'fontSize' or value > 0)
    elif prop == 'fontFamily':
        valid = (valid and value == value.strip() and _utf16_len(value) <= 200
                 and not _FONT_FAMILY_BAD_RE.search(value))
    elif prop == 'characters':
        valid = (valid and len(value) <= runtime_limits.LIMITS['componentFields']['maxTextLength']
                 and not _SECRET_VALUE_RE.search(value))
    elif prop == 'instanceSwap':
        valid = (valid and value == value.strip() and len(value) <= 200 and
                 bool(_INSTANCE_SWAP_RE.fullmatch(value)) and
                 not value.lower().startswith(('http:', 'https:')))
    elif prop == 'visible':
        valid = valid and type(value) is bool
    if not valid:
        raise ValueError(f'invalid component property value: {prop}')


def _mui_value(prop, value):
    if prop in _FLOAT_PROPERTIES:
        return f'{value}px'
    if prop in _COLOR_PROPERTIES:
        return 'rgba(' + ', '.join(str(value[c] * 255) for c in 'rgb') + ', 1)'
    return value


def _stylesheet(declarations, mui_components):
    rules = []
    for name, component in declarations.items():
        if 'web' not in component:
            continue
        web = component['web']
        selector = web.get('selector') if isinstance(web, dict) else None
        if (not isinstance(selector, str) or not selector.strip() or len(selector) > MAX_SELECTOR_LEN or
                not _SELECTOR_RE.fullmatch(selector)):
            raise ValueError(f'invalid web selector: {name}')
        if '(' in selector or ')' in selector:
            depth = 0
            for char in selector:
                depth += (char == '(') - (char == ')')
                if depth < 0:
                    raise ValueError(f'invalid web selector: {name}')
            if depth:
                raise ValueError(f'invalid web selector: {name}')
        css_items = []
        for prop, value in mui_components[name].items():
            if prop in {'characters', 'instanceSwap'}:
                continue
            if prop == 'visible':
                if value is False:
                    css_items.append('display: none')
                continue
            if prop == 'fontFamily':
                stack = []
                pairs = {')': '(', ']': '['}
                for char in value:
                    if char in '([':
                        stack.append(char)
                    elif char in ')]':
                        if not stack or stack[-1] != pairs[char]:
                            raise ValueError(f'invalid web fontFamily: {name}')
                        stack.pop()
                if stack:
                    raise ValueError(f'invalid web fontFamily: {name}')
            css_name = _CSS_PROPERTY_NAMES.get(prop)
            if css_name is None:
                css_name = _CAMEL_RE.sub(lambda match: '-' + match[0].lower(), prop)
            css_items.append(css_name + ': ' + value)
        if css_items:
            rules.append(selector + ' { ' + '; '.join(css_items) + '; }')
    return '\n'.join(rules)


def _display(kind, value):
    if kind == 'FLOAT':
        return f'{value}px'
    if kind == 'COLOR':
        return '#' + ''.join(f'{round(value[c] * 255):02x}' for c in 'rgb')
    return value


def resolve_design_system(graph):
    design = graph.get('design_system')
    if not isinstance(design, dict) or design.get('version') != 1:
        raise ValueError('design_system version 1 is required')
    definitions, declarations = design.get('tokens'), design.get('components')
    if not isinstance(definitions, dict) or not definitions or not isinstance(declarations, dict):
        raise ValueError('design_system requires tokens and components maps')
    values, roots = {}, {}

    def resolve(start_name):
        path = []
        visiting = set()
        current = start_name
        while True:
            if not isinstance(current, str) or not current or current not in definitions:
                raise ValueError(f'unknown token: {current}')
            if current in visiting:
                raise ValueError(f'token alias cycle: {current}')
            if current in values:
                break
            token = definitions[current]
            if not isinstance(token, dict) or (('value' in token) == ('alias' in token)):
                raise ValueError(f'token requires exactly one value or alias: {current}')
            if 'alias' in token:
                visiting.add(current)
                path.append(current)
                current = token['alias']
            else:
                _validate_value(token.get('type'), token['value'], current)
                values[current], roots[current] = _copy_token_value(token['value']), current
                break
        while path:
            name = path.pop()
            target = definitions[name]['alias']
            if definitions[name].get('type') != definitions[target]['type']:
                raise ValueError(f'token alias type mismatch: {name}')
            values[name], roots[name] = _copy_token_value(values[target]), roots[target]

    for name in definitions:
        resolve(name)
    components = {}
    for name, component in declarations.items():
        if not isinstance(name, str) or not name or not isinstance(component, dict) or not isinstance(component.get('properties'), dict):
            raise ValueError('components require named properties maps')
        comp_props = {}
        for prop, ref in component['properties'].items():
            if not isinstance(ref, str) or ref not in values:
                resolve(ref)
            val = values[ref]
            _validate_property(prop, definitions[ref]['type'], val)
            comp_props[prop] = _copy_token_value(val)
        components[name] = comp_props
    mui_components = {}
    for name, properties in components.items():
        mui_props = {prop: _mui_value(prop, value) for prop, value in properties.items()}
        if 'borderWidth' in properties:
            mui_props['borderStyle'] = 'solid'
        mui_components[name] = mui_props
    if 'design_foundations' in graph:
        raw_foundations = graph['design_foundations']
        foundations = {} if raw_foundations == {} else _clone_json(raw_foundations)
    else:
        foundations = {}
    for role in foundations.get('roles', []):
        name = role.get('token')
        namespace = design.get('foundationNamespace')
        if namespace and name not in values:
            name = namespace.rstrip('/') + '/' + str(name)
        if name in values:
            kind, value = definitions[name]['type'], _copy_token_value(values[name])
            role.setdefault('native', {}).update(type=kind, value=value)
            role['value'] = _display(kind, value)
            if 'source_values' in role:
                role['source_values'] = [role['value']]
            if 'alias' in definitions[name]:
                role['alias'] = definitions[name]['alias']
            else:
                role.pop('alias', None)
    graph_sha = getattr(graph, 'source_sha256', None)
    if graph_sha is None:
        graph_sha = hashlib.sha256(_encode(graph)).hexdigest()
    return {'graphSha256': graph_sha,
            'tokens': values, 'components': components, 'muiComponents': mui_components, 'primitiveRoots': roots,
            'designFoundations': foundations, 'graphStylesheet': _stylesheet(declarations, mui_components)}


def _atomic_write(path, raw, *, mode=None):
    path = Path(path)
    mode = (path.stat().st_mode & 0o777 if path.exists() else 0o644) if mode is None else mode
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def _locked_graph(path):
    # Keep the lock inode: unlinking it would allow concurrent independent locks.
    with path.with_name(path.name + '.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _check_web_path(graph_path, out):
    if Path(out).resolve() in {graph_path, graph_path.with_name(graph_path.name + '.lock')}:
        raise ValueError('web module must not overwrite graph or its lock')


def _emit_web_module_locked(graph_path, out):
    result = resolve_design_system(load_graph(graph_path))
    _atomic_write(out, web_module_source(result).encode('utf-8'))
    return result


def _has_proto_key(value):
    if isinstance(value, dict):
        return '__proto__' in value or any(_has_proto_key(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_proto_key(item) for item in value)
    return False


def _js_value(value):
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if _has_proto_key(value):
        return f'JSON.parse({json.dumps(encoded, ensure_ascii=False)})'
    return encoded


def web_module_source(result):
    """Render the generated web module from one already-resolved graph snapshot."""
    return '// Generated from the canonical graph; do not edit.\n' + ''.join(
        f'export const {name} = {_js_value(result[name])};\n'
        for name in ('graphSha256', 'tokens', 'components', 'muiComponents', 'primitiveRoots', 'graphStylesheet'))


def emit_web_module(graph_path, out, *, expected_sha256=None):
    path = Path(graph_path).resolve()
    _check_web_path(path, out)
    with _locked_graph(path):
        if expected_sha256 is not None and load_graph(path).source_sha256 != expected_sha256:
            raise ValueError('stale graph: expected SHA256 does not match')
        return _emit_web_module_locked(path, out)


def read_web_module(path):
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return None


def recover_web_module(graph_path, out, *, graph_sha256, before_web_sha256, projection):
    path = Path(graph_path).resolve()
    _check_web_path(path, out)
    with _locked_graph(path):
        graph = load_graph(path)
        if graph.source_sha256 != graph_sha256:
            raise ValueError('stale recovery: graph drifted; export again')
        canonical = web_module_source(resolve_design_system(graph)).encode('utf-8')
        if canonical != projection:
            raise ValueError('staged projection differs from canonical graph')
        target = Path(out)
        parent = target.parent.resolve()
        try:
            with root_directory(parent, write=True) as directory:
                result = publish(directory, target.name, projection, before_web_sha256,
                                 write=True, new_mode=0o644, temporary_prefix='.graph-recovery-')
        except PublishConflict as error:
            raise ValueError(f'stale web projection: review the retained file at {parent / error.recovery_path}') from error
        if result['status'] == 'conflict':
            raise ValueError(f"stale web projection: {result['reason']}")


def update_graph_values(graph_path, updates, expected_sha256, *, web_module=None,
                        expected_web_sha256=None, on_graph_accepted=None):
    """Hold CAS lock through optional web publication; publication errors leave graph canonical.

    All writers must use this API. A caller publishing two files must retain its
    recovery journal because a crash can leave the module behind the graph.
    Record acceptance under the lock after the graph write and before web publication.
    """
    path = Path(graph_path).resolve()
    if not isinstance(updates, dict) or (not updates and web_module is None):
        raise ValueError('updates must be a nonempty token/value map unless publishing web')
    if web_module is not None:
        _check_web_path(path, web_module)
    with _locked_graph(path):
        graph = load_graph(path)
        if graph.source_sha256 != expected_sha256:
            raise ValueError('stale graph: expected SHA256 does not match')
        if expected_web_sha256 is not None:
            web_before = read_web_module(web_module) if web_module is not None else None
            if web_before is None or hashlib.sha256(web_before).hexdigest() != expected_web_sha256:
                raise ValueError('stale web projection: expected SHA256 does not match')
        before = resolve_design_system(graph)
        if not updates:
            if on_graph_accepted is not None:
                on_graph_accepted(graph.source_sha256)
            return _emit_web_module_locked(path, web_module)
        writes = {}
        for name, value in updates.items():
            if name not in before['primitiveRoots']:
                raise ValueError(f'unknown token: {name}')
            root = before['primitiveRoots'][name]
            _validate_value(graph['design_system']['tokens'][root]['type'], value, root)
            if root in writes and not same_value(writes[root], value):
                raise ValueError(f'conflicting alias updates: {root}')
            writes[root] = value
        for root, value in writes.items():
            graph['design_system']['tokens'][root]['value'] = _copy_token_value(value)
        resolved = resolve_design_system(graph)
        if 'design_foundations' in graph:
            graph['design_foundations'] = resolved['designFoundations']
        raw = _encode(graph)
        new_sha = hashlib.sha256(raw).hexdigest()
        _atomic_write(path, raw)
        if on_graph_accepted is not None:
            on_graph_accepted(new_sha)
        if web_module is not None:
            return _emit_web_module_locked(path, web_module)
        resolved['graphSha256'] = new_sha
        return resolved
