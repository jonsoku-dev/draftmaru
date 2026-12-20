#!/usr/bin/env python3
"""Compile a pinned, reviewed design-system payload into a local Figma plugin."""
import argparse
import copy
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import re
import sys

import color_values
import local_endpoint
import runtime_limits
import schema_ids
import secret_patterns

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 2_000_000
MAX_TREE_NODES = 1000
PX_PER_REM = 16

FAMILY_CONTRACT = json.loads((ROOT / 'library/component-families.json').read_bytes())
CANONICAL_COMPONENT_FAMILIES = FAMILY_CONTRACT['families']

_SECRET_TEXT_PATTERNS = secret_patterns.SECRET_TEXT_PATTERNS


_MAX_TEXT_LENGTH = runtime_limits.LIMITS['componentFields']['maxTextLength']
_CTRL_CHAR_RE = re.compile(r'[\x00-\x08\x0b-\x1f]')
_DIMENSION_RE = re.compile(r'(?:0|[0-9]+(?:\.[0-9]+)?)(?:px|rem)')
_COLOR_HEX_RE = color_values.HEX_COLOR_RE
_TOKEN_PATH_RE = re.compile(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*')
_IDENT_RE = re.compile(r'[A-Za-z0-9_-]+')
_TARGET_ID_RE = re.compile(r'[A-Za-z][A-Za-z0-9_-]*')
_REF_KEYS = frozenset({'component', 'variant'})
_PROP_REQUIRED = frozenset({'type', 'target', 'default_value'})
_PROP_ALLOWED_BASE = _PROP_REQUIRED | {'name'}
_PROP_ALLOWED_SWAP = _PROP_ALLOWED_BASE | {'preferred_values', 'allowed_components'}

from figma_bridge_handoff import (
    compile_plugin,
    expected_handoff,
    handoff_contract,
    inspect_readback,
    production_contract,
)


def reject_secret_like_text(value, context='component property'):
    if (not isinstance(value, str)
            or len(value) > _MAX_TEXT_LENGTH
            or _CTRL_CHAR_RE.search(value) is not None):
        raise ValueError(f'Invalid text value in {context}')
    for pattern in _SECRET_TEXT_PATTERNS:
        if pattern.search(value):
            raise ValueError(f'Secret, credential, or private path text is forbidden in {context}')
    return value


def read_json(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError('Input must be a regular JSON file of at most 2 MB')
    raw = path.read_bytes()
    return raw, json.loads(raw, parse_constant=lambda value: (_ for _ in ()).throw(ValueError('Non-finite JSON number')))


def dimension_px(value):
    """Convert one px/rem token using the bridge ratio. Callers own unit checks."""
    if not isinstance(value, str) or _DIMENSION_RE.fullmatch(value) is None:
        raise ValueError(f'Unsupported dimension: {value!r}')
    return float(value[:-3]) * PX_PER_REM if value.endswith('rem') else float(value[:-2])


def dimension_source(px, unit):
    """Inverse of dimension_px for a preserved px or rem unit."""
    if unit not in ('px', 'rem'):
        raise ValueError(f'Unsupported dimension unit: {unit!r}')
    amount = Decimal(str(px)) / (PX_PER_REM if unit == 'rem' else 1)
    return format(amount, 'f') + unit


def variable_value(token):
    kind, value = token.get('type'), token.get('value')
    if kind == 'color' and isinstance(value, str) and _COLOR_HEX_RE.fullmatch(value) is not None:
        return 'COLOR', color_values.parse_hex_rgb(value, include_alpha=True)
    if kind == 'dimension' and isinstance(value, str) and _DIMENSION_RE.fullmatch(value) is not None:
        return 'FLOAT', float(value[:-3]) * PX_PER_REM if value.endswith('rem') else float(value[:-2])
    if kind == 'boolean' and isinstance(value, bool):
        return 'BOOLEAN', value
    if kind == 'number' and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return 'FLOAT', value
    if kind in ('fontFamily', 'string') and isinstance(value, str) and value:
        return 'STRING', value
    raise ValueError(f'Unsupported token value/type: {kind!r}')


def _native_mode_value(token_type, raw_val, tokens, owner_kind=None):
    """Convert a per-mode value or alias into a validated Figma variable mode entry."""
    expected_kind = owner_kind or variable_value({'type': token_type, 'value': raw_val if not isinstance(raw_val, dict) else tokens_fallback_sample(token_type)})[0]
    if isinstance(raw_val, dict) and set(raw_val.keys()) == {'alias'} and isinstance(raw_val.get('alias'), str):
        target_path = raw_val['alias']
        if target_path not in tokens:
            raise ValueError(f'Unknown alias target in values_by_mode: {target_path}')
        target_kind, _ = variable_value(tokens[target_path])
        if target_kind != expected_kind:
            raise ValueError(f'Alias type mismatch in values_by_mode: {target_path}')
        return expected_kind, {'alias': target_path}
    if token_type == 'color' and isinstance(raw_val, dict) and {'r', 'g', 'b'} <= raw_val.keys() <= {'r', 'g', 'b', 'a'}:
        if all(isinstance(raw_val[k], (int, float)) and not isinstance(raw_val[k], bool) and math.isfinite(raw_val[k]) and 0 <= raw_val[k] <= 1 for k in raw_val):
            return 'COLOR', {'r': float(raw_val['r']), 'g': float(raw_val['g']), 'b': float(raw_val['b']), 'a': float(raw_val.get('a', 1))}
    if token_type == 'dimension' and isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool) and math.isfinite(raw_val) and raw_val >= 0:
        return 'FLOAT', float(raw_val)
    kind, converted = variable_value({'type': token_type, 'value': raw_val})
    if kind != expected_kind:
        raise ValueError(f'Mode value kind mismatch: expected {expected_kind}, got {kind}')
    return kind, converted


def tokens_fallback_sample(token_type):
    if token_type == 'color':
        return '#000000'
    if token_type == 'dimension':
        return '0px'
    if token_type == 'boolean':
        return False
    if token_type == 'number':
        return 0
    return 'a'


def _expected_mode_contract(path, mode_name, tokens):
    curr_path = path
    first_alias = None
    seen = set()
    while curr_path not in seen:
        seen.add(curr_path)
        tok = tokens.get(curr_path)
        if not isinstance(tok, dict):
            break
        vbm = tok.get('values_by_mode')
        has_mode = isinstance(vbm, dict) and isinstance(mode_name, str) and mode_name in vbm
        raw_entry = vbm[mode_name] if has_mode else None
        if has_mode and isinstance(raw_entry, dict) and isinstance(raw_entry.get('alias'), str):
            next_alias = raw_entry['alias']
            if curr_path == path:
                first_alias = next_alias
            curr_path = next_alias
            continue
        if has_mode:
            owner_kind, _ = variable_value(tok)
            _, mode_val = _native_mode_value(tok.get('type'), raw_entry, tokens, owner_kind=owner_kind)
            return first_alias, mode_val
        base_alias = tok.get('alias')
        if base_alias:
            if curr_path == path:
                first_alias = base_alias
            curr_path = base_alias
            continue
        _, base_val = variable_value(tok)
        return first_alias, base_val
    return first_alias, variable_value(tokens[path])[1]


def validate_component_properties(components, screens):
    """Validate the bounded local property/slot contract before native writes."""
    def reference(value):
        if (not isinstance(value, dict) or value.keys() != _REF_KEYS
                or not isinstance(value.get('component'), str) or not isinstance(value.get('variant'), str)
                or value['variant'] not in components.get(value['component'], {}).get('variants', {})):
            raise ValueError('Component property swap must reference an existing local component variant')
        return value['component']

    dependencies = {name: set() for name in components}
    allowed_swap_sets = {}
    for name, component in components.items():
        if 'family' in component:
            family_id = component['family']
            if not isinstance(family_id, str) or family_id not in CANONICAL_COMPONENT_FAMILIES:
                raise ValueError(f'Unsupported component family on {name}: {family_id!r}')
        if 'layout' in component:
            layout_mode = component['layout']
            if layout_mode not in ('VERTICAL', 'HORIZONTAL', 'GRID'):
                raise ValueError(f'Component layout must be VERTICAL, HORIZONTAL, or GRID: {name}')
            req_layout = CANONICAL_COMPONENT_FAMILIES.get(component.get('family'), {}).get('required_layout')
            if req_layout and layout_mode != req_layout:
                raise ValueError(f'Component family {component["family"]} requires {req_layout} layout')
        component_swap_targets = None
        if 'swap_targets' in component:
            raw_targets = component['swap_targets']
            if (not isinstance(raw_targets, list) or len(raw_targets) > 32
                    or any(not isinstance(item, str) or item not in components for item in raw_targets)):
                raise ValueError(f'Component swap_targets must list existing local components: {name}')
            component_swap_targets = set(raw_targets)
        explicit_slots = set()
        if 'slots' in component:
            raw_slots = component['slots']
            if (not isinstance(raw_slots, list) or len(raw_slots) > 32
                    or any(not isinstance(slot, str) or _TARGET_ID_RE.fullmatch(slot) is None for slot in raw_slots)):
                raise ValueError(f'Component slots must be valid target identifiers: {name}')
            explicit_slots = set(raw_slots)
        properties = component.get('properties', {})
        if not isinstance(properties, dict) or len(properties) > 32:
            raise ValueError('Component properties must be a mapping of at most 32 declarations')
        swaps = set()
        text_targets = set()
        targets = set()
        axes = component.get('variant_axes', {'Variant': list(component['variants'])})
        cartesian_axes = (component.get('cartesian_axes') or {}).get('axes') or {}
        axis_names = set(axes) | set(cartesian_axes) | {'Variant'}
        for prop_id, prop in properties.items():
            if not isinstance(prop_id, str) or not prop_id.strip() or '#' in prop_id or prop_id == '문구':
                raise ValueError('Component property identifiers must be nonempty names without #')
            if not isinstance(prop, dict) or prop.get('type') not in ('TEXT', 'BOOLEAN', 'INSTANCE_SWAP'):
                raise ValueError('Declared component properties support TEXT, BOOLEAN, and INSTANCE_SWAP only')
            allowed = _PROP_ALLOWED_SWAP if prop['type'] == 'INSTANCE_SWAP' else _PROP_ALLOWED_BASE
            if not (_PROP_REQUIRED <= prop.keys() <= allowed) or not isinstance(prop['target'], str) or _TARGET_ID_RE.fullmatch(prop['target']) is None:
                raise ValueError('Component properties require type, target and default_value')
            display = prop.get('name', prop_id)
            if not isinstance(display, str) or not display.strip() or '#' in display or display == '문구':
                raise ValueError('Component property names must be nonempty native display names without #')
            if prop_id in axis_names or display in axis_names:
                raise ValueError('Component property names must not collide with variant axes')
            identity = (prop['type'], prop['target'])
            if identity in targets:
                raise ValueError('Only one component property can bind each target field')
            targets.add(identity)
            if prop['type'] == 'TEXT':
                if not isinstance(prop['default_value'], str):
                    raise ValueError('TEXT component property defaults must be strings')
                reject_secret_like_text(prop['default_value'], f'{name}.{prop_id}.default_value')
                if prop['target'] != 'label':
                    text_targets.add(prop['target'])
            elif prop['type'] == 'BOOLEAN':
                if not isinstance(prop['default_value'], bool):
                    raise ValueError('BOOLEAN component property defaults must be booleans')
            else:
                if prop['target'] == 'label':
                    raise ValueError('INSTANCE_SWAP target must be a named slot, not label')
                swaps.add(prop['target'])
                prop_allowed = None
                if 'allowed_components' in prop:
                    raw_allowed = prop['allowed_components']
                    if (not isinstance(raw_allowed, list) or not raw_allowed or len(raw_allowed) > 32
                            or any(not isinstance(item, str) or item not in components for item in raw_allowed)):
                        raise ValueError('Swap allowed_components must be a nonempty list of local components')
                    prop_allowed = set(raw_allowed)
                effective_allowed = component_swap_targets if prop_allowed is None else (
                    prop_allowed if component_swap_targets is None else (component_swap_targets & prop_allowed)
                )
                default_comp = reference(prop['default_value'])
                dependencies[name].add(default_comp)
                preferred = prop.get('preferred_values', [])
                if not isinstance(preferred, list) or len(preferred) > 100:
                    raise ValueError('Swap preferred_values must be a bounded list of local variant references')
                preferred_comps = set()
                for value in preferred:
                    comp = reference(value)
                    dependencies[name].add(comp)
                    preferred_comps.add(comp)
                if effective_allowed is None and preferred_comps:
                    effective_allowed = preferred_comps
                if effective_allowed is not None:
                    if default_comp not in effective_allowed or (preferred_comps and not preferred_comps <= effective_allowed):
                        raise ValueError(f'Swap target outside allowed range on {name}.{prop_id}')
                allowed_swap_sets[(name, prop_id)] = effective_allowed
        if swaps & text_targets:
            raise ValueError('Component property target cannot be both TEXT and INSTANCE_SWAP')
        if 'exposed_instances' in component:
            raw_exposed = component['exposed_instances']
            if (not isinstance(raw_exposed, list) or len(raw_exposed) > 32
                    or len(set(raw_exposed)) != len(raw_exposed)
                    or any(not isinstance(slot, str) or slot not in swaps for slot in raw_exposed)):
                raise ValueError(f'exposed_instances must reference declared INSTANCE_SWAP slots on {name}')
        family_slots = set(CANONICAL_COMPONENT_FAMILIES.get(component.get('family'), {}).get('canonical_text_slots', ()))
        valid_boolean_targets = swaps | text_targets | family_slots | explicit_slots | {'label'}
        for prop in properties.values():
            if prop['type'] == 'BOOLEAN' and prop['target'] not in valid_boolean_targets:
                raise ValueError('BOOLEAN target must be label or a declared instance-swap/text slot')
    for screen in screens:
        for element in screen.get('elements', []):
            if 'property_values' not in element:
                continue
            overrides = element['property_values']
            comp_name = element.get('component')
            properties = components.get(comp_name, {}).get('properties', {})
            if element.get('kind') != 'component' or not isinstance(overrides, dict) or set(overrides) - set(properties):
                raise ValueError('Instance property_values must name declared component properties')
            for prop_id, value in overrides.items():
                prop = properties[prop_id]
                if prop['type'] == 'TEXT':
                    if not isinstance(value, str):
                        raise ValueError('TEXT instance override must be a string')
                    reject_secret_like_text(value, f'{comp_name}.{prop_id}.property_values')
                elif prop['type'] == 'BOOLEAN':
                    if not isinstance(value, bool):
                        raise ValueError('BOOLEAN instance override must be a boolean')
                else:
                    target_comp = reference(value)
                    effective_allowed = allowed_swap_sets.get((comp_name, prop_id))
                    if effective_allowed is not None and target_comp not in effective_allowed:
                        raise ValueError(f'Instance swap override outside allowed range: {comp_name}.{prop_id} -> {target_comp}')
                    dependencies[comp_name].add(target_comp)
    visiting, done = set(), set()
    def visit(name):
        if name in visiting:
            raise ValueError('Recursive component property swap dependencies are unsupported')
        if name in done:
            return
        visiting.add(name)
        for dependency in dependencies[name]:
            visit(dependency)
        visiting.remove(name)
        done.add(name)
    for name in components:
        visit(name)


def validate(data):
    if not isinstance(data, dict) or data.get('version') != 1:
        raise ValueError('Expected resolved design-system version 1')
    tokens, components, screens = (data.get(key) for key in ('tokens', 'components', 'screens'))
    if not isinstance(tokens, dict) or not tokens or len(tokens) > 500:
        raise ValueError('Expected 1..500 resolved tokens')
    if not isinstance(components, dict) or not components or len(components) > 100:
        raise ValueError('Expected 1..100 component definitions')
    if not isinstance(screens, list) or not 1 <= len(screens) <= 100:
        raise ValueError('Expected 1..100 screens')
    token_modes = data.get('token_modes')
    if 'token_modes' in data and token_modes is not None:
        if (not isinstance(token_modes, list) or not (1 <= len(token_modes) <= 16)
                or any(not isinstance(m, str) or not m.strip() for m in token_modes)
                or len(set(token_modes)) != len(token_modes)):
            raise ValueError('token_modes must be 1..16 unique non-empty strings')
    values = {}
    for name, token in tokens.items():
        if not isinstance(name, str) or _TOKEN_PATH_RE.fullmatch(name) is None or not isinstance(token, dict):
            raise ValueError('Token paths must be dot-separated identifiers')
        values[name] = variable_value(token)
    for name, token in tokens.items():
        alias = token.get('alias')
        seen = {name}
        while alias:
            if alias not in tokens or alias in seen or values[alias][0] != values[name][0]:
                raise ValueError(f'Invalid or cyclic variable alias for {name}')
            if values[alias][1] != values[name][1]:
                raise ValueError(f'Alias value differs from resolved value for {name}')
            seen.add(alias)
            alias = tokens[alias].get('alias')
        if 'values_by_mode' in token and token['values_by_mode'] is not None:
            vbm = token['values_by_mode']
            if not isinstance(vbm, dict) or not vbm:
                raise ValueError(f'Token values_by_mode must be a non-empty object for {name}')
            for mode_name, raw_mode_val in vbm.items():
                if not isinstance(mode_name, str) or not mode_name.strip():
                    raise ValueError(f'Invalid mode name in values_by_mode for {name}')
                if token_modes is not None and mode_name not in token_modes:
                    raise ValueError(f'Unknown mode {mode_name!r} in values_by_mode for {name}')
                _, converted = _native_mode_value(token.get('type'), raw_mode_val, tokens, owner_kind=values[name][0])
                if isinstance(converted, dict) and 'alias' in converted:
                    curr = converted['alias']
                    mode_seen = {name}
                    while curr:
                        if curr not in tokens or curr in mode_seen or values[curr][0] != values[name][0]:
                            raise ValueError(f'Invalid or cyclic mode alias for {name}[{mode_name}]')
                        mode_seen.add(curr)
                        curr_vbm = tokens[curr].get('values_by_mode')
                        if isinstance(curr_vbm, dict) and mode_name in curr_vbm and isinstance(curr_vbm[mode_name], dict) and 'alias' in curr_vbm[mode_name]:
                            curr = curr_vbm[mode_name]['alias']
                        else:
                            curr = tokens[curr].get('alias')
    variants_count = 0
    for name, component in components.items():
        if not isinstance(name, str) or _IDENT_RE.fullmatch(name) is None or not isinstance(component, dict) or not isinstance(component.get('variants'), dict) or not component['variants']:
            raise ValueError('Components require named variants')
        if 'effects' in component:
            from design_system import _validate_effects
            _validate_effects(component['effects'], name)
        for variant, props in component['variants'].items():
            variants_count += 1
            if not isinstance(variant, str) or _IDENT_RE.fullmatch(variant) is None or not isinstance(props, dict) or any(not isinstance(path, str) or path not in tokens for path in props.values()):
                raise ValueError('Every component variant property must reference a resolved token')
    if variants_count > 200:
        raise ValueError('At most 200 component variants are supported')
    ids = set()
    for screen in screens:
        if not isinstance(screen, dict) or not isinstance(screen.get('id'), str) or not screen['id'] or screen['id'] in ids:
            raise ValueError('Screens require unique semantic IDs')
        ids.add(screen['id'])
    all_ids = set(ids)
    count = 0
    for screen in screens:
        if not isinstance(screen.get('title'), str) or not isinstance(screen.get('elements'), list):
            raise ValueError('Screens require title and elements')
        if 'annotation' in screen and not isinstance(screen['annotation'], str):
            raise ValueError('Annotations must be plain text')
        if 'explicit_mode' in screen:
            explicit_mode = screen['explicit_mode']
            if not isinstance(explicit_mode, str) or not explicit_mode.strip():
                raise ValueError(f"invalid explicit_mode: {screen['id']}")
            if token_modes is not None and explicit_mode not in token_modes:
                raise ValueError(f"unknown explicit_mode in {screen['id']}: {explicit_mode}")
        if 'effects' in screen:
            from design_system import _validate_effects
            _validate_effects(screen['effects'], screen['id'])
        if 'layout_grids' in screen:
            from design_directions import normalize_layout_grids
            normalize_layout_grids(screen['layout_grids'])
        for index, element in enumerate(screen['elements']):
            count += 1
            if not isinstance(element, dict) or element.get('kind') not in ('heading', 'text', 'component') or not isinstance(element.get('text'), str):
                raise ValueError('Elements require kind heading/text/component and plain text')
            identity = element.get('id', f"{screen['id']}/element:{index}")
            if not isinstance(identity, str) or not identity or identity in all_ids:
                raise ValueError('Element semantic IDs must be globally unique')
            all_ids.add(identity)
            if 'target_screen' in element and element['target_screen'] not in ids:
                raise ValueError('Prototype target_screen must reference an existing screen')
            if 'annotation' in element and not isinstance(element['annotation'], str):
                raise ValueError('Annotations must be plain text')
            if 'action_id' in element and not isinstance(element['action_id'], str):
                raise ValueError('Action IDs must be strings')
            if element['kind'] == 'component':
                component = components.get(element.get('component'), {})
                if element.get('variant') not in component.get('variants', {}):
                    raise ValueError('Component elements must reference an existing component variant')
    if count > MAX_TREE_NODES:
        raise ValueError(f'At most {MAX_TREE_NODES} screen elements are supported')
    if 'componentFamilies' in data:
        families = data['componentFamilies']
        if not isinstance(families, list) or not 1 <= len(families) <= 32:
            raise ValueError('componentFamilies must be a nonempty list of at most 32 declarations')
        seen_families = set()
        for entry in families:
            if (not isinstance(entry, dict) or entry.get('version') != 1
                    or entry.get('id') not in CANONICAL_COMPONENT_FAMILIES or entry['id'] in seen_families):
                raise ValueError('Invalid or unsupported componentFamilies declaration')
            seen_families.add(entry['id'])
    validate_component_properties(components, screens)
    return values



def comparison_status(statuses):
    return next((status for status in ('changed', 'missing', 'unsupported') if status in statuses), 'match')


def observed_token(variable, mode, variables, collection_id, seen=()):
    if variable['id'] in seen:
        return 'unsupported', None
    if variable.get('variableCollectionId') != collection_id:
        return 'unsupported', None
    values = variable.get('valuesByMode')
    if not isinstance(values, dict) or mode not in values:
        return 'missing', None
    value = values[mode]
    if isinstance(value, dict) and value.get('type') == 'VARIABLE_ALIAS':
        target = variables.get(value.get('id'))
        return observed_token(target, mode, variables, collection_id, (*seen, variable['id'])) if target else ('unsupported', None)
    return 'match', value


def same_variable_value(kind, expected, actual):
    if kind == 'FLOAT':
        return isinstance(actual, (int, float)) and not isinstance(actual, bool) and math.isclose(expected, actual, rel_tol=1e-7, abs_tol=1e-7)
    if kind == 'COLOR':
        return isinstance(actual, dict) and all(isinstance(actual.get(key, 1 if key == 'a' else None), (int, float)) and
            math.isclose(value, actual.get(key, 1 if key == 'a' else None), rel_tol=1e-7, abs_tol=1e-7) for key, value in expected.items())
    return type(actual) is type(expected) and actual == expected


def compare_declared_component_properties(page, expected):
    """Check observed definitions, live references and instance targets against source."""
    nodes, parents, identities = [], {}, {}
    def mapping(value):
        return value if isinstance(value, dict) else {}
    def collect(node, parent=None):
        nodes.append(node)
        parents[node.get('id')] = parent
        identities.setdefault(node.get('semantic_id'), []).append(node)
        for child in node.get('children', []):
            collect(child, node)
    collect(page)
    def find(identity):
        matches = identities.get(identity, [])
        return matches[0] if len(matches) == 1 else None
    def resolve(ref):
        return find(f"component:{ref['component']}/{ref['variant']}")
    def target_suffix(definition, prop):
        if prop['target'] == 'label':
            return '/label'
        if prop['type'] == 'TEXT':
            return '/text:' + prop['target']
        if prop['type'] == 'INSTANCE_SWAP':
            return '/slot:' + prop['target']
        swap_targets = {item['target'] for item in definition.get('properties', {}).values() if item.get('type') == 'INSTANCE_SWAP'}
        return ('/slot:' if prop['target'] in swap_targets else '/text:') + prop['target']
    def target(node, definition, prop, identity):
        child = find(identity + target_suffix(definition, prop))
        return child if child and node and any(item.get('id') == child.get('id') for item in node.get('children', [])) else None
    checks = []
    def record(identity, name, scope, passed, actual=None):
        checks.append({'semantic_id': identity, 'property': name, 'scope': scope,
                       'status': 'match' if passed else 'changed', 'current_value': actual})
    for name, definition in expected['components'].items():
        properties = definition.get('properties', {})
        for variant in definition['variants']:
            identity = f'component:{name}/{variant}'
            main = find(identity)
            parent = parents.get(main.get('id')) if main else None
            owner = parent if parent and parent.get('type') == 'COMPONENT_SET' else main
            declared_meta = mapping((main or {}).get('declared_metadata'))
            declared_keys = mapping(declared_meta.get('declared_property_keys'))
            declared_contracts = mapping(declared_meta.get('declared_property_contracts'))
            distinct_keys = len(set(declared_keys.values())) == len(declared_keys)
            definitions = mapping((owner or {}).get('componentPropertyDefinitions'))
            for prop_id, prop in properties.items():
                display = prop.get('name', prop_id)
                key = declared_keys.get(prop_id)
                actual = mapping(definitions.get(key))
                raw_contract = declared_contracts.get(prop_id)
                contract_ok = raw_contract is None or (
                    isinstance(raw_contract, dict)
                    and raw_contract.get('id', prop_id) == prop_id
                    and raw_contract.get('name') == display
                    and raw_contract.get('actual_key') == key
                    and raw_contract.get('type', prop['type']) == prop['type']
                )
                valid_key = isinstance(key, str) and 0 < key.find('#') < len(key) - 1
                ref = resolve(prop['default_value']) if prop['type'] == 'INSTANCE_SWAP' else None
                value = prop['default_value'] if prop['type'] in ('BOOLEAN', 'TEXT') else (ref or {}).get('id')
                key_ok = bool(valid_key and distinct_keys and key in definitions and contract_ok)
                record(identity, prop_id, 'definition', bool(main and main.get('type') == 'COMPONENT' and key_ok and actual.get('type') == prop['type']), actual)
                record(identity, prop_id, 'default', value is not None and type(actual.get('defaultValue')) is type(value) and actual.get('defaultValue') == value, actual.get('defaultValue'))
                if prop['type'] == 'INSTANCE_SWAP':
                    preferred = [{'type': 'COMPONENT', 'key': (resolve(item) or {}).get('component_key')} for item in prop.get('preferred_values', [])]
                    record(identity, prop_id, 'preferred-values', all(item['key'] for item in preferred) and actual.get('preferredValues', []) == preferred, actual.get('preferredValues'))
                child = target(main, definition, prop, identity)
                field = 'characters' if prop['type'] == 'TEXT' else ('visible' if prop['type'] == 'BOOLEAN' else 'mainComponent')
                reference = mapping((child or {}).get('componentPropertyReferences')).get(field)
                record(identity, prop_id, 'layer-reference', bool(child and key and reference == key), reference)
                obs_field = 'characters' if prop['type'] == 'TEXT' else ('visible' if prop['type'] == 'BOOLEAN' else 'main_component_id')
                observed = (child or {}).get(obs_field)
                expected_child_val = main.get('children', [{}])[0].get('characters') if (prop['type'] == 'TEXT' and prop['target'] == 'label' and value == '' and main) else value
                type_ok = (child.get('type') == 'TEXT' if prop['type'] == 'TEXT' else (True if prop['type'] == 'BOOLEAN' else child.get('type') == 'INSTANCE')) if child else False
                passed = child and expected_child_val is not None and type(observed) is type(expected_child_val) and observed == expected_child_val and type_ok
                record(identity, prop_id, 'actual-target', bool(passed), observed)
                if prop['type'] == 'INSTANCE_SWAP' and prop['target'] in definition.get('exposed_instances', []) and child and 'isExposedInstance' in child:
                    record(identity, prop_id, 'exposed-instance', child.get('isExposedInstance') is True, child.get('isExposedInstance'))
    for screen in expected['screens']:
        for index, element in enumerate(screen['elements']):
            if element['kind'] != 'component':
                continue
            identity = element.get('id', f"{screen['id']}/element:{index}")
            instance = find(identity)
            definition = expected['components'][element['component']]
            main = resolve({'component': element['component'], 'variant': element['variant']})
            for prop_id, prop in definition.get('properties', {}).items():
                key = mapping(mapping((main or {}).get('declared_metadata')).get('declared_property_keys')).get(prop_id)
                actual = mapping(mapping((instance or {}).get('componentProperties')).get(key))
                has_override = prop_id in element.get('property_values', {})
                requested = element.get('property_values', {}).get(prop_id, element['text'] if (prop['type'] == 'TEXT' and prop['target'] == 'label') else prop['default_value'])
                if has_override and prop['type'] == 'TEXT' and prop['target'] == 'label':
                    requested = element['property_values'][prop_id]
                value = requested if prop['type'] in ('BOOLEAN', 'TEXT') else (resolve(requested) or {}).get('id')
                passed = instance and main and instance.get('type') == 'INSTANCE' and instance.get('main_component_id') == main.get('id') and actual.get('type') == prop['type'] and value is not None and type(actual.get('value')) is type(value) and actual.get('value') == value
                record(identity, prop_id, 'instance-value', bool(passed), actual.get('value'))
                child = target(instance, definition, prop, identity)
                obs_field = 'characters' if prop['type'] == 'TEXT' else ('visible' if prop['type'] == 'BOOLEAN' else 'main_component_id')
                observed = (child or {}).get(obs_field)
                type_ok = (child.get('type') == 'TEXT' if prop['type'] == 'TEXT' else (True if prop['type'] == 'BOOLEAN' else child.get('type') == 'INSTANCE')) if child else False
                passed = child and value is not None and type(observed) is type(value) and observed == value and type_ok
                record(identity, prop_id, 'instance-target', bool(passed), observed)
    return checks


def compare_import(page, expected, digest, variables, collections, required_annotations=None, specifications=None, file_key=None):
    """Compare only this page and its declared collection; a stamp is not current-state evidence."""
    stamped = page.get('source_sha256') or page.get('declared_metadata', {}).get('source_sha256')
    result = {'page_id': page['id'], 'current_name': page.get('name'), 'source_sha256': stamped,
              'origin_stamp_match': stamped == digest}
    if stamped != digest:
        return dict(result, status='source-mismatch', current_state='not-compared')
    semantic = {}
    def collect(node, instance_label=None):
        identity = node.get('semantic_id') or node.get('declared_metadata', {}).get('semantic_id')
        # Instances inherit the main component's metadata. Only the explicitly retagged
        # label belongs to the instance and must still be checked for text and bindings.
        if instance_label is None or identity == instance_label or isinstance(identity, str) and (
                identity.startswith(instance_label.removesuffix('/label') + '/slot:')
                or identity.startswith(instance_label.removesuffix('/label') + '/text:')):
            semantic.setdefault(identity, []).append(node)
        if node.get('type') == 'INSTANCE' and instance_label is None:
            instance_label = (identity or '') + '/label'
        for child in node.get('children', []):
            collect(child, instance_label)
    collect(page)
    def find(identity):
        candidates = semantic.get(identity, [])
        return (candidates[0], 'match') if len(candidates) == 1 else (None, 'unsupported' if candidates else 'missing')
    screens, elements = [], []
    for screen in expected['screens']:
        node, state = find(screen['id'])
        check = {'semantic_id': screen['id'], 'status': state, 'current_name': node.get('name') if node else None,
                 'expected_name': f"{screen['id']} · {screen['title']}"}
        if node:
            check['node_id'] = node['id']
            check['status'] = 'match' if node.get('name') == check['expected_name'] and node.get('type') == 'FRAME' else 'changed'
        screens.append(check)
        for index, element in enumerate(screen['elements']):
            identity = element.get('id', f"{screen['id']}/element:{index}")
            source_node, source_state = find(identity)
            item = {'semantic_id': identity, 'status': source_state, 'expected_text': element['text'],
                    'current_name': source_node.get('name') if source_node else None,
                    'declared_action_id': element.get('action_id'), 'action_execution': 'not-observed',
                    'expected_target_screen': element.get('target_screen')}
            if source_node:
                item['node_id'] = source_node['id']
                label = source_node
                if element['kind'] == 'component':
                    label, label_state = find(identity + '/label')
                else:
                    label_state = 'match'
                item['current_text'] = label.get('characters') if label else None
                text_state = label_state if not label else ('unsupported' if not isinstance(label.get('characters'), str) else
                             'match' if label['characters'] == element['text'] else 'changed')
                item['text_status'] = text_state
                reactions = source_node.get('reactions')
                actual_targets = []
                if isinstance(reactions, list):
                    for reaction in reactions:
                        if (reaction.get('trigger') or {}).get('type') != 'ON_CLICK':
                            continue
                        for action in reaction.get('actions', [reaction.get('action')] if reaction.get('action') else []):
                            if action.get('type') == 'NODE' and action.get('navigation') == 'NAVIGATE':
                                actual_targets.append(action.get('destinationId'))
                target, target_state = find(element['target_screen']) if element.get('target_screen') else (None, 'match')
                expected_targets = [target['id']] if target else []
                item['expected_native_targets'] = expected_targets
                item['current_native_targets'] = actual_targets
                item['navigation_status'] = target_state if target_state != 'match' else ('unsupported' if not isinstance(reactions, list) else
                                            'match' if actual_targets == expected_targets else 'changed')
                item['status'] = comparison_status([text_state, item['navigation_status']])
            elements.append(item)
    collection_id = page.get('declared_metadata', {}).get('collection_id') or page.get('collection_id')
    collection = collections.get(collection_id)
    owned_variables = [variable for variable in variables.values() if variable.get('variableCollectionId') == collection_id]
    # Compare only bindings the bridge attempts to create, including instance overrides.
    bindings = []
    numeric = {'radius': ['cornerRadius'], 'cornerRadius': ['cornerRadius'], 'border-radius': ['cornerRadius'],
               'padding': ['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft'],
               'padding-inline': ['paddingLeft', 'paddingRight'], 'padding-block': ['paddingTop', 'paddingBottom'],
               'gap': ['itemSpacing'], 'row-gap': ['gridRowGap'], 'column-gap': ['gridColumnGap'],
               'counter-gap': ['counterAxisSpacing'],
               'min-width': ['minWidth'], 'max-width': ['maxWidth'],
               'min-height': ['minHeight'], 'max-height': ['maxHeight']}
    def check_bindings(identity, props):
        targets = {}
        for prop, path in props.items():
            kind, value = variable_value(expected['tokens'][path])
            if prop in ('background', 'color', 'borderColor', 'border-color') and kind == 'COLOR':
                targets[(identity + '/label' if prop == 'color' else identity, 'strokes' if prop in ('borderColor', 'border-color') else 'fills', 'color')] = path
            elif prop in numeric and kind == 'FLOAT' and value >= 0:
                for field in numeric[prop]:
                    targets[(identity, 'boundVariables', field)] = path
            elif prop in ('fontSize', 'font-size') and kind == 'FLOAT' and value > 0:
                targets[(identity + '/label', 'boundVariables', 'fontSize')] = path
            elif prop == 'font-family' and expected['tokens'][path]['type'] == 'fontFamily':
                targets[(identity + '/label', 'boundVariables', 'fontFamily')] = path
        for (node_id, container, field), path in targets.items():
            node, state = find(node_id)
            candidates = [variable for variable in owned_variables if (variable.get('semantic_id') or variable.get('declared_metadata', {}).get('semantic_id')) == path]
            actual = None
            if state == 'match' and len(candidates) != 1:
                state = 'missing' if not candidates else 'unsupported'
            elif state == 'match':
                value = node.get(container)
                if container == 'boundVariables':
                    actual = value.get(field) if isinstance(value, dict) else None
                    if node.get('type') == 'TEXT' and field in ('fontSize', 'fontFamily') and isinstance(actual, list):
                        if len(actual) == 1:
                            actual = actual[0]
                        else:
                            state = 'unsupported'
                    if field == 'cornerRadius' and isinstance(value, dict):
                        corners = ('topLeftRadius', 'topRightRadius', 'bottomLeftRadius', 'bottomRightRadius')
                        if any(corner in value for corner in corners):
                            actual = {corner: value.get(corner) for corner in corners}
                            expected_id = candidates[0]['id']
                            state = ('missing' if any(actual[corner] is None for corner in corners) else
                                     'match' if all(isinstance(actual[corner], dict) and
                                                    actual[corner].get('type') == 'VARIABLE_ALIAS' and
                                                    actual[corner].get('id') == expected_id for corner in corners) else 'changed')
                elif isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict):
                    paint_bindings = value[0].get('boundVariables')
                    actual = paint_bindings.get(field) if isinstance(paint_bindings, dict) else None
                elif value and (not isinstance(value, list) or len(value) != 1):
                    state = 'unsupported'
                if state == 'match' and not (container == 'boundVariables' and field == 'cornerRadius' and
                                             isinstance(actual, dict) and 'topLeftRadius' in actual):
                    state = ('missing' if actual is None else 'match' if isinstance(actual, dict) and
                             actual.get('type') == 'VARIABLE_ALIAS' and actual.get('id') == candidates[0]['id'] else 'changed')
            bindings.append({'semantic_id': node_id, 'property': container + '.' + field, 'token': path,
                             'status': state, 'current_binding': actual})
    for name, component in expected['components'].items():
        for variant, props in component['variants'].items():
            check_bindings(f'component:{name}/{variant}', props)
    for screen in expected['screens']:
        for index, element in enumerate(screen['elements']):
            if element['kind'] == 'component':
                identity = element.get('id', f"{screen['id']}/element:{index}")
                check_bindings(identity, expected['components'][element['component']]['variants'][element['variant']])
    tokens = []
    for path, token in expected['tokens'].items():
        candidates = [variable for variable in owned_variables if variable.get('semantic_id') == path or variable.get('declared_metadata', {}).get('semantic_id') == path]
        kind, expected_value = variable_value(token)
        check = {'token': path, 'expected_value': expected_value, 'expected_alias': token.get('alias'),
                 'status': 'missing' if not candidates or not collection else 'unsupported' if len(candidates) != 1 else 'match'}
        if check['status'] != 'match':
            tokens.append(check)
            continue
        variable = candidates[0]
        check.update(variable_id=variable['id'], current_name=variable.get('name'), current_type=variable.get('resolvedType'),
                     current_values_by_mode=variable.get('valuesByMode'), modes={})
        states = ['match' if variable.get('resolvedType') == kind and variable.get('name') == path.replace('.', '/') else 'changed']
        mode_ids = {mode.get('modeId') for mode in collection.get('modes', []) if isinstance(mode, dict)}
        mode_ids.update(variable.get('valuesByMode', {}))
        mode_ids.add(collection.get('defaultModeId'))
        if None in mode_ids:
            mode_ids.remove(None)
            states.append('unsupported')
        if not mode_ids:
            states.append('missing')
        mode_names_by_id = {
            m.get('modeId'): m.get('name')
            for m in (collection.get('modes') or [])
            if isinstance(m, dict) and m.get('modeId') and isinstance(m.get('name'), str)
        }
        for mode in sorted(mode_ids):
            mode_name = mode_names_by_id.get(mode)
            mode_alias, mode_expected_value = _expected_mode_contract(path, mode_name, expected['tokens'])
            mode_alias_targets = (
                [
                    candidate for candidate in owned_variables
                    if candidate.get('semantic_id') == mode_alias
                    or candidate.get('declared_metadata', {}).get('semantic_id') == mode_alias
                ]
                if mode_alias else []
            )
            raw = variable.get('valuesByMode', {}).get(mode)
            raw_alias = raw.get('id') if isinstance(raw, dict) and raw.get('type') == 'VARIABLE_ALIAS' else None
            alias_state = ('missing' if len(mode_alias_targets) != 1 else 'match' if raw_alias == mode_alias_targets[0]['id'] else 'changed') if mode_alias else ('changed' if raw_alias else 'match')
            value_state, observed = observed_token(variable, mode, variables, collection_id)
            if value_state == 'match' and not same_variable_value(kind, mode_expected_value, observed):
                value_state = 'changed'
            state = comparison_status([alias_state, value_state])
            check['modes'][mode] = {'status': state, 'alias_status': alias_state, 'value_status': value_state,
                                    'current_alias_id': raw_alias, 'current_resolved_value': observed}
            states.append(state)
        check['status'] = comparison_status(states)
        tokens.append(check)
    annotations, component_usage = [], []
    required = handoff_contract(expected)['required_annotations']
    if required_annotations is not None:
        if (not isinstance(required_annotations, dict) or not required.keys() <= required_annotations.keys() or
                not all(isinstance(note, str) and note.strip() for note in required_annotations.values())):
            raise ValueError('Strict creation contract must supply text for every required annotation')
        required = required_annotations
    for identity, note in required.items():
        node, state = find(identity)
        labels = [item.get('label') for item in node.get('annotations', []) if isinstance(item, dict)] if node else []
        matched = note in labels
        if specifications is not None and node:
            spec = specifications.get(identity)
            if spec is not None:
                from specification_contract import validate_specification, connected_board_reference
                from native_handoff import normalize
                current_nodes, current_parents = normalize({'pages': [page]})
                board_ref = connected_board_reference(current_nodes, current_parents, node['id'], spec,
                    page_id=page['id'], source_owner_hash=digest)
                matched = validate_specification(spec, node.get('specification'), native_id=node['id'],
                    semantic_key=identity, source_owner_hash=digest, annotations=node.get('annotations'),
                    file_key=file_key, board_ref=board_ref)['passed']
            else:
                matched = node.get('declared_metadata', {}).get('technical_annotation') == note
            matched = matched and note not in labels
        annotations.append({'semantic_id': identity, 'status': state if state != 'match' else
                            'match' if matched else 'missing'})
    for screen in expected['screens']:
        for index, element in enumerate(screen['elements']):
            if element['kind'] != 'component':
                continue
            identity = element.get('id', f"{screen['id']}/element:{index}")
            node, state = find(identity)
            main, main_state = find(f"component:{element['component']}/{element['variant']}")
            component_usage.append({'semantic_id': identity, 'status': comparison_status([state, main_state])
                if state != 'match' or main_state != 'match' else 'match' if node.get('type') == 'INSTANCE' and
                main.get('type') == 'COMPONENT' and node.get('main_component_id') == main['id'] else 'changed'})
    native_coverage = 'complete' if component_usage and all(any(
        check['semantic_id'] in (item['semantic_id'], item['semantic_id'] + '/label') for check in bindings)
        for item in component_usage) else 'partial'
    component_properties = compare_declared_component_properties(page, expected)
    status = comparison_status([check['status'] for check in [*screens, *elements, *tokens, *bindings, *annotations, *component_usage, *component_properties]] +
                               (['unsupported'] if native_coverage != 'complete' else []))
    return dict(result, status=status, current_state=status, collection_id=collection_id,
                screen_checks=screens, element_checks=elements, token_checks=tokens, binding_checks=bindings,
                annotation_checks=annotations, component_usage_checks=component_usage, component_property_checks=component_properties,
                native_handoff_coverage='complete' if native_coverage == 'complete' and all(
                    check['status'] == 'match' for check in [*annotations, *component_usage, *bindings, *component_properties]) else 'partial',
                missing_screens=[check['semantic_id'] for check in screens if check['status'] == 'missing'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path)
    parser.add_argument('--reviewed-sha256')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--plugin-id')
    parser.add_argument('--selection', type=Path)
    parser.add_argument('--product-graph', type=Path)
    parser.add_argument('--draft-only', action='store_true')
    parser.add_argument('--batch', type=Path)
    parser.add_argument('--asset-receipts', type=Path)
    parser.add_argument('--inspect-readback', '--check-readback', type=Path)
    parser.add_argument('--require-match', action='store_true')
    parser.add_argument('--expected', type=Path, help='Additional native-ID-pinned handoff contract for native_handoff.evaluate')
    args = parser.parse_args()
    try:
        if args.expected and not args.inspect_readback:
            raise ValueError('--expected requires --inspect-readback')
        if args.require_match and (not args.inspect_readback or not args.input):
            raise ValueError('--require-match requires --inspect-readback and --input')
        if args.inspect_readback:
            if any((args.out, args.reviewed_sha256, args.plugin_id)):
                raise ValueError('Use --inspect-readback separately from compilation; --input can specify the known resolved source')
            result = inspect_readback(args.inspect_readback, args.input, args.expected)
        else:
            if not all((args.input, args.out, args.reviewed_sha256)):
                raise ValueError('Compilation requires --input, --reviewed-sha256 and a fresh --out directory')
            result = compile_plugin(args.input, args.reviewed_sha256, args.out, args.plugin_id, selection_path=args.selection, product_graph=args.product_graph, draft_only=args.draft_only, batch_path=args.batch, asset_receipts=args.asset_receipts)
        print(json.dumps(result, ensure_ascii=True))
        if args.require_match and result['matches_supplied_source'] is not True:
            return 1
    except (ValueError, OSError, TypeError, RecursionError) as error:
        print(f'figma-bridge: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
