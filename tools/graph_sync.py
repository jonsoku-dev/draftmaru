#!/usr/bin/env python3
"""Finite, scoped graph/native token exchange. Readbacks are evidence, not authority."""
import argparse
from collections import defaultdict
import schema_ids
import copy
from datetime import datetime
from functools import cached_property
import hashlib
import json
import math
import re
import secrets
import struct
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlsplit

from conditional_publish import PublishConflict, publish, read_file, root_directory
from graph_design_system import (
    load_graph, resolve_design_system, emit_web_module, read_web_module,
    recover_web_module, update_graph_values, web_module_source, _atomic_write, _encode,
    _float32, _is_valid_color, _number, _utf16_len, _validate_value, _validate_property,
    same_value, SUPPORTED_PROPERTY_TYPES,
)
import local_endpoint
import private_io
import runtime_limits
import secret_patterns

SCHEMA = 'figma-flow-graph-token-sync-v1'
RECEIPT = 'figma-flow-graph-pairing-v1'
WEB_COMPOSITION = 'figma-flow-web-composition-v1'
SELECTIVE_FIXTURE = schema_ids.ID['selectiveSync']


def selective_sync_condition(payload, selection):
    """Describe one explicit selection. Alias bundles cannot be split, and nothing is written."""
    if not isinstance(payload, dict) or payload.get('schema') != SELECTIVE_FIXTURE:
        raise ValueError('Invalid selective sync fixture')
    if not isinstance(selection, list) or not selection:
        raise ValueError('empty selection')
    independent = payload['independent']
    alias_keys = list(payload['alias_bundle']['keys'])
    targets = list(payload['alias_bundle']['targets'])
    bundle = {'partial_allowed': False, 'keys': alias_keys, 'targets': targets}
    if any(key in alias_keys for key in selection) and set(selection) != set(alias_keys):
        raise ValueError('partial alias bundle')
    if set(selection) == set(alias_keys):
        return {'applied': [{'key': key} for key in alias_keys], 'preserved': [], 'alias_bundle': bundle}
    keys = [item['key'] for item in independent]
    if any(key not in keys for key in selection) or len(selection) != len(set(selection)):
        raise ValueError('unknown selection')
    by_key = {item['key']: item for item in independent}
    return {
        'applied': [{'key': key, 'value': by_key[key]['after']} for key in selection],
        'preserved': [{'key': key, 'value': by_key[key]['before']} for key in keys if key not in selection],
        'alias_bundle': bundle,
    }


def load_selective_sync_fixture(root):
    """Read the pinned partial-apply fixture and its selection condition."""
    payload = json.loads((Path(root) / 'tests/fixtures/rd04/partial-apply.json').read_text(encoding='utf-8'))
    return {**payload, 'condition': selective_sync_condition(payload, payload['selection'])}


def serialize_selection(payload, selection):
    """Serialize stable token identities and the alias bundle without writing values."""
    condition = selective_sync_condition(payload, selection)
    selected = {item['key'] for item in condition['applied']}
    alias_keys = list(payload['alias_bundle']['keys'])
    if set(selection) == set(alias_keys):
        selected = set(alias_keys)

    def identity(kind, key):
        body = json.dumps({'key': key, 'kind': kind}, sort_keys=True, separators=(',', ':')).encode()
        return hashlib.sha256(body).hexdigest()

    bundle_id = identity('bundle', '|'.join(alias_keys))
    changes = []
    for item in payload['independent']:
        changes.append({'identity': identity('token', item['key']), 'kind': 'token', 'key': item['key'],
            'bundle': None, 'selected': item['key'] in selected})
    for key in alias_keys:
        changes.append({'identity': identity('token', key), 'kind': 'token', 'key': key,
            'bundle': bundle_id, 'selected': key in selected})
    plan_body = json.dumps([
        {'bundle': row['bundle'], 'identity': row['identity'], 'key': row['key'], 'kind': row['kind']}
        for row in changes
    ], sort_keys=True, separators=(',', ':')).encode()
    document = {'schema': 'figma-flow-selection-v1', 'plan_sha256': hashlib.sha256(plan_body).hexdigest(), 'changes': changes}
    return {'document': document, 'serialized': json.dumps(document, sort_keys=True, separators=(',', ':'))}


def commit_selective_apply(payload, selection, observed):
    """Write one validated selection. A stale before value leaves every observed value unchanged."""
    if not isinstance(observed, dict):
        raise ValueError('selective apply requires observed values')
    document = serialize_selection(payload, selection)['document']
    selected = [row for row in document['changes'] if row['selected']]
    if not selected:
        raise ValueError('empty selection')
    independent = {item['key']: item for item in payload['independent']}
    alias_keys = set(payload['alias_bundle']['keys'])
    for row in selected:
        item = independent.get(row['key'])
        if item is not None and observed.get(row['key']) != item['before']:
            raise ValueError(f'stale before value: {row["key"]}')
        if item is None and row['key'] not in alias_keys:
            raise ValueError('unknown selection')
    values = dict(observed)
    applied = []
    for row in selected:
        item = independent.get(row['key'])
        if item is not None:
            values[row['key']] = item['after']
            applied.append({'key': row['key'], 'value': values[row['key']]})
        else:
            applied.append({'key': row['key']})
    skipped = [{'key': row['key']} for row in document['changes'] if not row['selected']]
    return {
        'applied': applied,
        'skipped': skipped,
        'values': values,
        'readback': dict(values),
        'baseline': {item['key']: item['value'] for item in applied if 'value' in item},
        'plan_sha256': document['plan_sha256'],
        'full_apply': not skipped,
    }


_COMPONENT_FIELD_TYPES = {'FLOAT', 'STRING', 'TEXT', 'BOOLEAN', 'COLOR', 'INSTANCE_SWAP'}
_CTRL_CHAR_RE = re.compile(r'[\x00-\x1f]')
_INSTANCE_SWAP_RE = re.compile(r'[A-Za-z0-9_.:/-]+')
_NATIVE_NAMESPACE_RE = re.compile(r'ssot/[A-Za-z0-9][A-Za-z0-9_-]*')
_NATIVE_TOKEN_NAME_RE = re.compile(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*')
_SECRET_FIELD_RE = secret_patterns.CREDENTIAL_VALUE_RE


def _validate_component_field_value(field_type, value, field, allowed_swap_ids=None):
    if field_type == 'BOOLEAN':
        valid = type(value) is bool
    elif field_type == 'FLOAT':
        valid = _number(value)
    elif field_type == 'STRING':
        valid = isinstance(value, str) and bool(value.strip()) and not _CTRL_CHAR_RE.search(value)
    elif field_type == 'TEXT':
        valid = (isinstance(value, str) and bool(value.strip())
                 and _utf16_len(value) <= runtime_limits.LIMITS['componentFields']['maxTextLength']
                 and not _CTRL_CHAR_RE.search(value) and not _SECRET_FIELD_RE.search(value))
    elif field_type == 'INSTANCE_SWAP':
        valid = (isinstance(value, str) and value == value.strip() and bool(value) and len(value) <= 200 and
                 bool(_INSTANCE_SWAP_RE.fullmatch(value)) and not value.lower().startswith(('http:', 'https:')))
        if not valid:
            raise ValueError(f'invalid component field value: {field}')
        if allowed_swap_ids is not None and value not in allowed_swap_ids:
            raise ValueError(f'disallowed swap target: {field}')
        return
    elif field_type == 'COLOR':
        valid = _is_valid_color(value)
    else:
        raise ValueError(f'unsupported component field type: {field_type}')
    if not valid:
        raise ValueError(f'invalid component field value: {field}')


def commit_component_fields(spec, selection, observed):
    """Apply a whole shared-token or declared component property field selection without creating another component."""
    if not isinstance(spec, dict) or spec.get('schema') != schema_ids.ID['componentField']:
        raise ValueError('Invalid component field selection')
    if not isinstance(observed, dict):
        raise ValueError('component field selection requires observed values')
    if not isinstance(selection, list) or not selection:
        raise ValueError('empty selection')
    component = spec.get('component')
    fields = spec.get('fields')
    if (not isinstance(component, dict) or any(not isinstance(component.get(k), str) or not component.get(k).strip()
            for k in ('id', 'node_id', 'main_component_id')) or not isinstance(fields, list) or not fields):
        raise ValueError('Invalid component field selection')
    by_field, groups, seen_property_keys = {}, {}, set()
    for item in fields:
        if not isinstance(item, dict) or not isinstance(item.get('field'), str) or not item['field'].strip():
            raise ValueError('Invalid component field selection')
        field_name = item['field']
        if field_name in by_field:
            raise ValueError('duplicate component field')
        if 'before' not in item or 'after' not in item:
            raise ValueError(f'missing before/after value: {field_name}')
        property_key = item.get('property_key')
        if property_key is not None:
            parts = property_key.split('#', 1) if isinstance(property_key, str) else []
            if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
                raise ValueError(f'invalid component property key: {field_name}')
            if property_key in seen_property_keys:
                raise ValueError('duplicate component property key')
            seen_property_keys.add(property_key)
        field_type = item.get('type')
        allowed_swap = item.get('allowed_swap_ids')
        if allowed_swap is not None:
            if (field_type != 'INSTANCE_SWAP' or not isinstance(allowed_swap, list) or not allowed_swap or
                    any(not isinstance(s, str) or s != s.strip() or not s or not re.fullmatch(r'[A-Za-z0-9_.:/-]+', s)
                        or s.lower().startswith(('http:', 'https:')) for s in allowed_swap)):
                raise ValueError(f'invalid swap target allowlist: {field_name}')
        if field_type is not None:
            if field_type not in _COMPONENT_FIELD_TYPES:
                raise ValueError(f'unsupported component field type: {field_type}')
            _validate_component_field_value(field_type, item['before'], field_name, allowed_swap)
            _validate_component_field_value(field_type, item['after'], field_name, allowed_swap)
        token_key = item.get('token')
        if 'token' in item and token_key is not None:
            if not isinstance(token_key, str) or not token_key.strip():
                raise ValueError(f'invalid component field token: {field_name}')
            group_id = ('token', token_key)
        else:
            group_id = ('field', field_name)
        by_field[field_name] = item
        groups.setdefault(group_id, []).append(field_name)
    if any(field not in by_field for field in selection) or len(selection) != len(set(selection)):
        raise ValueError('unknown component field')
    chosen = set(selection)
    for members in groups.values():
        picked = [field for field in members if field in chosen]
        if picked and len(picked) != len(members):
            raise ValueError('partial component closure')
    for field in selection:
        if field not in observed or not same_value(observed[field], by_field[field]['before']):
            raise ValueError(f'stale before value: {field}')
    values = copy.deepcopy(observed)
    applied = []
    for item in fields:
        if item['field'] not in chosen:
            continue
        values[item['field']] = copy.deepcopy(item['after'])
        entry = {'id': component['id'], 'field': item['field'], 'value': copy.deepcopy(values[item['field']])}
        if item.get('property_key') is not None:
            entry['property_key'] = item['property_key']
        applied.append(entry)
    skipped = [{'field': item['field']} for item in fields if item['field'] not in chosen]
    return {
        'node_id': component['node_id'],
        'main_component_id': component['main_component_id'],
        'applied': applied,
        'skipped': skipped,
        'values': values,
        'readback': copy.deepcopy(values),
        'baseline': {item['field']: copy.deepcopy(item['value']) for item in applied},
        'full_apply': not skipped,
    }


def sync_selected_component_fields(graph_path, selections, expected_sha256, *, web_module=None):
    """Apply selected component-field CAS commits to canonical graph tokens and optional web ESM output."""
    if not isinstance(selections, list) or not selections:
        raise ValueError('empty component field selections')
    committed = []
    updates = {}
    preserved = []
    for entry in selections:
        if not isinstance(entry, dict) or any(k not in entry for k in ('spec', 'selection', 'observed')):
            raise ValueError('component field entry requires spec, selection, and observed')
        spec = entry['spec']
        result = commit_component_fields(spec, entry['selection'], entry['observed'])
        by_field = {item['field']: item for item in spec['fields']}
        for item in result['applied']:
            token = by_field[item['field']].get('token')
            if token is not None:
                if token in updates and not same_value(updates[token], item['value']):
                    raise ValueError(f'conflicting selected token update: {token}')
                updates[token] = copy.deepcopy(item['value'])
        for skipped in result['skipped']:
            preserved.append({'id': spec['component']['id'], 'node_id': result['node_id'], 'field': skipped['field']})
        committed.append(result)
    resolved = update_graph_values(graph_path, updates, expected_sha256, web_module=web_module)
    return {
        'graph_sha256': resolved['graphSha256'],
        'results': committed,
        'token_updates': updates,
        'preserved_fields': preserved,
    }


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path, value):
    _atomic_write(path, _encode(value))


def unique(items, key, label):
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError(f'invalid native {label} list')
    matches = [item for item in items if item.get('id') == key or item.get('semanticKey') == key]
    if len(matches) != 1:
        raise ValueError(f'missing or ambiguous {label}: {key}')
    return matches[0]


def _record_unique(index, key, row):
    index[key] = None if key in index else row


_NATIVE_FIELDS = {'gap': 'itemSpacing', 'borderWidth': 'strokeWeight'}
_CANONICAL_FIELDS = {native: field for field, native in _NATIVE_FIELDS.items()}
_CANONICAL_FIELDS.update(strokes='borderColor', cornerRadius='borderRadius', topLeftRadius='borderRadius',
                         topRightRadius='borderRadius', bottomLeftRadius='borderRadius', bottomRightRadius='borderRadius')
_TEXT_FIELDS = {'fontFamily', 'fontSize', 'color', 'characters'}


class _NativeNodes:
    def __init__(self, nodes):
        if not isinstance(nodes, list) or any(not isinstance(node, dict) for node in nodes):
            raise ValueError('invalid native nodes list')
        self.rows = nodes
        self.matches = {}
        self.by_id = {}
        for node in nodes:
            identity, semantic = node.get('id'), node.get('semanticKey')
            if 'id' in node:
                self.by_id[identity] = node
            if isinstance(identity, str):
                _record_unique(self.matches, identity, node)
            if isinstance(semantic, str) and semantic != identity:
                _record_unique(self.matches, semantic, node)

    @cached_property
    def children(self):
        positions = defaultdict(list)
        for i, node in enumerate(self.rows):
            parent = node.get('parentId')
            if isinstance(parent, str):
                positions[parent].append(i)
        return positions

    def lookup(self, key, label):
        node = self.matches.get(key)
        if node is None:
            raise ValueError(f'missing or ambiguous {label}: {key}')
        return node

    def descendants(self, node, scoped_properties=None):
        if scoped_properties is not None and _TEXT_FIELDS.isdisjoint(scoped_properties) and 'instanceSwap' not in scoped_properties:
            return []
        if node['id'] not in self.children:
            return []
        result = []
        frontier = {node['id']}
        visited = set()
        while frontier:
            if visited.intersection(frontier):
                raise ValueError('native node parent cycle')
            visited.update(frontier)
            positions = sorted(i for key in frontier for i in self.children.get(key, ()))
            level = [self.rows[i] for i in positions]
            result.extend(level)
            frontier = {child['id'] for child in level}
        return result


def _plan_components(graph, nodes):
    components = []
    for key, declaration in graph['design_system']['components'].items():
        native = declaration['native']
        components.append({'id': key, 'properties': declaration['properties'],
            'main_keys': [nodes.lookup(k, 'main')['id'] for k in native['mainKeys']],
            'instance_keys': [nodes.lookup(k, 'instance')['id'] for k in native['instanceKeys']]})
    return components


def token_native_names(graph, require_namespace=False):
    design = graph['design_system']
    namespace = design.get('namespace')
    if namespace is None and design.get('id'):
        if not isinstance(design['id'], str):
            raise ValueError('invalid design system ID')
        namespace = 'ssot/' + design['id']
    if namespace is None:
        if require_namespace:
            raise ValueError('adoption requires design_system.id or namespace')
        return None, {key: key for key in design['tokens']}
    namespace = namespace.rstrip('/') if isinstance(namespace, str) else ''
    if not _NATIVE_NAMESPACE_RE.fullmatch(namespace):
        raise ValueError('invalid design system native namespace')
    # Figma groups nested token names with slashes. The graph retains its authored keys.
    names = {key: namespace + '/' + key.removeprefix(namespace + '/').replace('.', '/') for key in design['tokens']}
    if any(not _NATIVE_TOKEN_NAME_RE.fullmatch(name) for name in names.values()) or len(set(names.values())) != len(names):
        raise ValueError('invalid or duplicate native token names')
    return namespace, names


def plan_scope(graph, baseline, plan, *, _nodes=None):
    declared = graph['design_system'].get('native', {})
    pages = declared.get('allowed_page_ids', [plan['page_id']])
    pages_set = set(pages) if isinstance(pages, list) else set()
    if not isinstance(pages, list) or not pages or len(pages_set) != len(pages) or not all(isinstance(page, str) and page for page in pages) or plan['page_id'] not in pages_set:
        raise ValueError('explicit allowed native page IDs required')
    if baseline.get('schema') == schema_ids.ID['graphNativeDiscovery'] and set(baseline.get('allowed_page_ids', [])) != pages_set:
        raise ValueError('discovery allowed pages differ from graph native scope')
    plan['allowed_page_ids'] = pages
    plan['node_page_ids'] = {}
    nodes = _nodes.by_id if _nodes is not None else {node['id']: node for node in baseline['nodes']}
    for component in plan['components']:
        for identity in component['main_keys'] + component['instance_keys']:
            cursor, seen = identity, set()
            while cursor in nodes and cursor not in pages_set:
                if cursor in seen:
                    raise ValueError('native node parent cycle')
                seen.add(cursor)
                cursor = nodes[cursor].get('parentId')
            if cursor not in pages_set:
                raise ValueError(f'component outside allowed native pages: {identity}')
            plan['node_page_ids'][identity] = cursor


def consumer_targets(node, descendants, field):
    if field not in SUPPORTED_PROPERTY_TYPES:
        raise ValueError(f'unsupported native component property: {field}')
    if field in _TEXT_FIELDS:
        return [target for target in [node] + descendants if target['type'] == 'TEXT']
    if field == 'instanceSwap':
        if isinstance(node.get('componentProperties'), dict) and any(
                isinstance(prop, dict) and prop.get('type') == 'INSTANCE_SWAP'
                for prop in node['componentProperties'].values()):
            return [node]
        nested = [target for target in descendants if target.get('type') == 'INSTANCE']
        return nested if nested else [node]
    return [node]


def native_property(node, field):
    """Read one supported canonical property, rejecting lossy native projections."""
    if not isinstance(node, dict):
        raise ValueError('invalid native node')
    if field not in SUPPORTED_PROPERTY_TYPES:
        raise ValueError(f'unsupported native component property: {field}')
    if 'boundVariables' in node and not isinstance(node['boundVariables'], dict):
        raise ValueError(f'invalid native boundVariables: {node.get("id")}')
    bound = node.get('boundVariables', {})
    if field in {'backgroundColor', 'color', 'borderColor'}:
        paint_field = 'strokes' if field == 'borderColor' else 'fills'
        if node.get('strokeStyleId' if field == 'borderColor' else 'fillStyleId'):
            raise ValueError(f'style-backed native paint is unsupported: {node["id"]}.{field}')
        paints = node.get(paint_field)
        if (not isinstance(paints, list) or len(paints) != 1 or not isinstance(paints[0], dict)
                or paints[0].get('type') != 'SOLID' or paints[0].get('visible') is False
                or not _number(paints[0].get('opacity', 1)) or paints[0].get('opacity', 1) != 1
                or not isinstance(paints[0].get('color'), dict)):
            raise ValueError(f'unsupported or mixed native paint: {node["id"]}.{field}')
        paint = paints[0]
        value = {**paint['color'], 'a': 1}
        if 'boundVariables' in paint and paint['boundVariables'] is not None and not isinstance(paint['boundVariables'], dict):
            raise ValueError(f'invalid native paint boundVariables: {node["id"]}.{field}')
        binding = (paint.get('boundVariables') or {}).get('color', bound.get(paint_field))
    elif field == 'borderRadius':
        corners = ['topLeftRadius', 'topRightRadius', 'bottomLeftRadius', 'bottomRightRadius']
        values = [node.get(corner, node.get('cornerRadius')) for corner in corners]
        if any(value is not None and not _number(value) for value in values) or any(value != values[0] for value in values):
            raise ValueError(f'mixed native corner radii: {node["id"]}')
        value = values[0]
        bindings = [bound.get(corner, bound.get('cornerRadius')) for corner in corners]
        if any(binding != bindings[0] for binding in bindings):
            raise ValueError(f'mixed native corner bindings: {node["id"]}')
        binding = bindings[0]
    elif field == 'instanceSwap':
        if 'componentProperties' in node and node['componentProperties'] is not None and not isinstance(node['componentProperties'], dict):
            raise ValueError(f'invalid native componentProperties: {node["id"]}')
        swap_props = [prop for prop in (node.get('componentProperties') or {}).values()
                      if isinstance(prop, dict) and prop.get('type') == 'INSTANCE_SWAP']
        if len(swap_props) == 1:
            value = swap_props[0].get('value')
            if 'boundVariables' in swap_props[0] and swap_props[0]['boundVariables'] is not None and not isinstance(swap_props[0]['boundVariables'], dict):
                raise ValueError(f'invalid native swap boundVariables: {node["id"]}')
            binding = (swap_props[0].get('boundVariables') or {}).get('value')
        elif len(swap_props) > 1:
            raise ValueError(f'ambiguous native instanceSwap properties: {node["id"]}')
        elif node.get('type') == 'INSTANCE' and isinstance(node.get('mainComponentId'), str):
            value = node.get('mainComponentId')
            binding = bound.get('componentProperties')
        else:
            raise ValueError(f'missing native instanceSwap: {node["id"]}')
    elif field == 'visible':
        value = node.get('visible', True)
        binding = bound.get('visible')
    else:
        native_field = _NATIVE_FIELDS.get(field, field)
        if field in {'width', 'height'} and node.get('layoutSizingHorizontal' if field == 'width' else 'layoutSizingVertical') != 'FIXED':
            raise ValueError(f'native {field} requires fixed layout sizing')
        if field == 'fontFamily':
            if 'nativeFontFamily' in node:
                value = node.get('nativeFontFamily')
            else:
                font_name = node.get('fontName')
                if font_name is not None and not isinstance(font_name, dict):
                    raise ValueError(f'invalid native fontName: {node.get("id")}')
                value = (font_name or {}).get('family')
        else:
            value = node.get(native_field)
        binding = bound.get(native_field)
    if isinstance(binding, list):
        if not binding or any(item != binding[0] for item in binding):
            raise ValueError('mixed native bindings')
        binding = binding[0]
    if binding is not None and (not isinstance(binding, dict) or binding.get('type') != 'VARIABLE_ALIAS' or not isinstance(binding.get('id'), str) or not binding['id']):
        raise ValueError('unsupported native binding')
    _validate_value(SUPPORTED_PROPERTY_TYPES[field], value, field)
    _validate_property(field, SUPPORTED_PROPERTY_TYPES[field], value)
    return value, binding


def declared_binding_collection(graph, baseline, *, nodes=None):
    """Infer ownership solely from the exact fields admitted for migration."""
    variables = {variable['id']: variable for variable in baseline['variables']}
    nodes = nodes or _NativeNodes(baseline['nodes'])
    collections = set()
    for declaration in graph['design_system']['components'].values():
        native = declaration['native']
        for key in native['mainKeys'] + native['instanceKeys']:
            node = nodes.lookup(key, 'component')
            descendants = nodes.descendants(node)
            for field in declaration['properties']:
                targets = consumer_targets(node, descendants, field)
                if not targets:
                    raise ValueError('adoption requires actual consumers')
                for target in targets:
                    _, binding = native_property(target, field)
                    if binding is None:
                        continue
                    if binding['id'] not in variables:
                        raise ValueError('adoption requires actual existing binding variable')
                    collections.add(variables[binding['id']]['variableCollectionId'])
    if not collections and graph['design_system'].get('native', {}).get('collection_id'):
        return graph['design_system']['native']['collection_id']
    if not collections:
        raise ValueError('declared migration fields must share one exact native collection. '
                         'No binding found. Preview native-edit adoption with actual main and instance IDs for first binding.')
    if len(collections) != 1:
        raise ValueError('declared migration fields must share one exact native collection')
    return next(iter(collections))


def build_adoption_plan(graph, baseline, previous=None):
    """Explicitly migrate declared consumers onto new, independently owned tokens."""
    resolved = resolve_design_system(graph)
    definitions = graph['design_system']['tokens']
    namespace, native_names = token_native_names(graph, require_namespace=True)
    existing_names = {variable['name'] for variable in baseline['variables']}
    existing_tokens = {}
    if previous is None:
        if existing_names.intersection(native_names.values()):
            raise ValueError('adoption tokens already exist; pair their actual identities instead')
    else:
        if previous.get('schema') != RECEIPT:
            raise ValueError('previous pairing receipt required for topology extension')
        existing_tokens = {token['key']: token for token in previous['plan']['tokens']}
        if not set(existing_tokens) <= set(definitions):
            raise ValueError('extension cannot remove owned tokens')
        if previous.get('native_scope', {}) != graph['design_system'].get('native', {}):
            raise ValueError('extension cannot change native page or collection scope')
        prior_components = previous['declarations']
        declarations = graph['design_system']['components']
        if not set(prior_components) <= set(declarations):
            raise ValueError('extension cannot remove existing components')
        for key, old in prior_components.items():
            current = declarations[key]
            if old.get('native') != current.get('native') or old.get('web') != current.get('web') or any(current['properties'].get(field) != token for field, token in old['properties'].items()):
                raise ValueError('extension cannot change existing component mappings')
        verify_readback(previous['plan'], normalize(baseline, previous['plan']), previous['tokens'], previous['consumer_ids'])
        previous_names = {token['variable_id']: token['variable_name'] for token in existing_tokens.values()}
        for key, old in existing_tokens.items():
            chain, cursor = [], key
            while True:
                chain.append(native_names[cursor])
                if 'alias' not in definitions[cursor]:
                    break
                cursor = definitions[cursor]['alias']
            if old['variable_name'] != native_names[key] or old['type'] != definitions[key]['type'] or chain != [previous_names.get(identity) for identity in old['alias_chain']] or not same_value(resolved['tokens'][key], previous['tokens'][key]):
                raise ValueError('extension cannot change existing owned token values or topology')
        for key in set(definitions) - set(existing_tokens):
            if native_names[key] in existing_names:
                raise ValueError('new extension token name already exists')
    scope = graph['design_system'].get('native', {})
    collections = baseline['collections']
    nodes = _NativeNodes(baseline['nodes'])
    collection_id = declared_binding_collection(graph, baseline, nodes=nodes)
    if scope.get('collection_id', collection_id) != collection_id:
        raise ValueError('declared migration collection differs from graph scope')
    collection = unique(collections, collection_id, 'collection')
    if baseline.get('schema') == schema_ids.ID['graphNativeDiscovery']:
        owner = collection.get('owner')
        if not isinstance(owner, dict) or owner.get('pageId') != baseline.get('pageId') or owner.get('collectionId') != collection_id:
            raise ValueError('native collection ownership mismatch')
    if len(collection['modes']) != 1:
        raise ValueError('single native mode required')
    mode = collection['defaultModeId']
    plan = {'schema': SCHEMA, 'graph_sha256': resolved['graphSha256'], 'pairing': True,
            'previous_graph_sha256': None, 'adopt': True,
            'file_key': baseline.get('fileKey'), 'page_id': baseline.get('pageId'),
            'collection_id': collection_id, 'tokens': [], 'components': [], 'migrations': [], 'namespace': namespace, 'system_id': namespace.split('/', 1)[1]}
    for field in ('file_key', 'page_id', 'collection_id'):
        if not plan[field] or field in scope and scope[field] != plan[field]:
            raise ValueError(f'wrong native {field}')
    # The old page marker is an explicit CAS pin when replacing an earlier pairing.
    marker = baseline.get('graphSSOT', baseline.get('baseline'))
    if isinstance(marker, dict):
        if marker.get('page_id') != plan['page_id'] or marker.get('collection_id') != collection_id:
            raise ValueError('adoption marker scope mismatch')
        plan['previous_graph_sha256'] = marker.get('graph_sha256')
    if previous is not None and plan['previous_graph_sha256'] != previous['graph_sha256']:
        raise ValueError('extension requires exact current pairing marker')
    for key, definition in definitions.items():
        if key in existing_tokens:
            plan['tokens'].append({**copy.deepcopy(existing_tokens[key]), 'value': resolved['tokens'][key], 'before': previous['tokens'][key]})
            continue
        chain, cursor = [], key
        while True:
            chain.append(cursor)
            if 'alias' not in definitions[cursor]:
                break
            cursor = definitions[cursor]['alias']
        plan['tokens'].append({'key': key, 'type': definition['type'], 'value': resolved['tokens'][key],
            'variable_name': native_names[key], 'create': True, 'root_variable_name': native_names[chain[-1]],
            'alias_chain_names': [native_names[name] for name in chain]})
    plan['components'] = _plan_components(graph, nodes)
    plan_scope(graph, baseline, plan, _nodes=nodes)
    mains = {identity for component in plan['components'] for identity in component['main_keys']}
    admitted_instances = {identity for component in plan['components'] for identity in component['instance_keys']}
    for node in baseline['nodes']:
        if node.get('type') == 'INSTANCE' and node.get('mainComponentId') in mains and node['id'] not in admitted_instances:
            raise ValueError('adoption main has undeclared instance consumer')
    actual = normalize(baseline, {**plan, 'tokens': []}, _nodes=nodes)
    assigned = set()
    actual_by_node = {}
    for group in actual['components']:
        actual_by_node[(group['id'], group['node_id'])] = group
        for consumer in group['consumers']:
            identity = (consumer['node_id'], consumer['field'])
            if identity in assigned:
                raise ValueError('overlapping component field assignments are unsupported')
            assigned.add(identity)
    variables = {variable['id']: variable for variable in baseline['variables']}
    for component in plan['components']:
        main_keys = set(component['main_keys'])
        prev_props = previous['declarations'].get(component['id'], {}).get('properties', {}) if previous is not None else None
        for node_id in component['main_keys'] + component['instance_keys']:
            group = actual_by_node[(component['id'], node_id)]
            main = node_id in main_keys
            if group['type'] != ('COMPONENT' if main else 'INSTANCE') or group['main_component_id'] not in main_keys:
                raise ValueError('adoption component source mismatch')
            consumers_by_field = {}
            for consumer in group['consumers']:
                c_field = consumer['field']
                bucket = consumers_by_field.get(c_field)
                if bucket is None:
                    consumers_by_field[c_field] = [consumer]
                else:
                    bucket.append(consumer)
            for field, key in component['properties'].items():
                if prev_props is not None and field in prev_props:
                    continue
                if key in existing_tokens:
                    raise ValueError('new migration properties require a new dedicated token')
                consumers = consumers_by_field.get(field)
                if not consumers:
                    raise ValueError('adoption requires actual consumers')
                for consumer in consumers:
                    binding = consumer.get('binding')
                    if binding is None:
                        plan['migrations'].append({'node_id': consumer['node_id'], 'field': field,
                            'before_variable_id': None, 'before_value': consumer['value'], 'token': key})
                        continue
                    if not isinstance(binding, dict) or binding.get('type') != 'VARIABLE_ALIAS':
                        raise ValueError('adoption requires valid old binding')
                    variable_id, seen = binding['id'], set()
                    while True:
                        if variable_id in seen or variable_id not in variables:
                            raise ValueError('invalid old native alias chain')
                        seen.add(variable_id)
                        variable = variables[variable_id]
                        if variable['variableCollectionId'] != collection_id or variable['resolvedType'] != definitions[key]['type']:
                            raise ValueError('old binding scope/type mismatch')
                        value = variable['valuesByMode'][mode]
                        if not isinstance(value, dict) or value.get('type') != 'VARIABLE_ALIAS':
                            break
                        variable_id = value['id']
                    if not same_value(value, consumer['value']):
                        raise ValueError('old native binding/getter mismatch')
                    _validate_value(definitions[key]['type'], value, key)
                    plan['migrations'].append({'node_id': consumer['node_id'], 'field': field,
                        'before_variable_id': binding['id'], 'before_value': value, 'token': key})
    return plan


def bind_adopted_plan(plan, data):
    """Replace creation declarations with IDs observed after native migration."""
    if "status" in data or data.get("migration_pending"):
        raise ValueError("native readback reports failed or pending migration")
    if not any(token.get('create') for token in plan['tokens']):
        return plan
    bound = copy.deepcopy(plan)
    actual = {token['key']: token for token in data['tokens']}
    if len(actual) != len(plan['tokens']):
        raise ValueError('adopted token coverage mismatch')
    names = {token['variable_id']: token['variable_name'] for token in actual.values()}
    if len(names) != len(actual) or len(set(names.values())) != len(actual):
        raise ValueError('ambiguous adopted token identities')
    for token in bound['tokens']:
        if not token.get('create'):
            continue
        observed = actual.get(token['key'])
        if not observed or observed.get('variable_name') != token['variable_name'] or observed.get('type') != token['type']:
            raise ValueError('adopted token name/type mismatch')
        chain = observed.get('alias_chain', [])
        if [names.get(identity) for identity in chain] != token['alias_chain_names'] or names.get(observed.get('root_variable_id')) != token['root_variable_name']:
            raise ValueError('adopted alias topology mismatch')
        token.update({field: observed[field] for field in ('variable_id', 'root_variable_id', 'alias_chain')})
        token['before'] = observed['resolved']
        for field in ('create', 'root_variable_name', 'alias_chain_names'):
            token.pop(field, None)
    bound.pop('migrations', None)
    bound.pop('adopt', None)
    return bound


def build_plan(graph, baseline, adopt=False):
    """Pin actual identities and alias edges from the full native getter."""
    if adopt:
        return build_adoption_plan(graph, baseline)
    resolved = resolve_design_system(graph)
    definitions = graph['design_system']['tokens']
    variables = baseline['variables']
    namespace, native_names = token_native_names(graph)
    by_name = {}
    for variable in variables:
        if isinstance(variable.get('name'), str):
            _record_unique(by_name, variable['name'], variable)
    named = {}
    for key in definitions:
        found = by_name.get(native_names[key])
        if found is None:
            raise ValueError(f'missing or ambiguous native token: {key}')
        named[key] = found
    collection_ids = {v['variableCollectionId'] for v in named.values()}
    if len(collection_ids) != 1:
        raise ValueError('canonical tokens must share one native collection')
    collection_id = next(iter(collection_ids))
    collection = unique(baseline['collections'], collection_id, 'collection')
    if len(collection['modes']) != 1:
        raise ValueError('single native mode required')
    mode = collection['defaultModeId']
    plan = {'schema': SCHEMA, 'graph_sha256': resolved['graphSha256'],
            'previous_graph_sha256': None, 'pairing': True,
            'file_key': baseline.get('fileKey'), 'page_id': baseline.get('pageId'),
            'collection_id': collection_id, 'tokens': [], 'components': []}
    if not plan['file_key'] or not plan['page_id']:
        raise ValueError('actual file/page identity required')
    declared_scope = graph['design_system'].get('native', {})
    for field in ('file_key', 'page_id', 'collection_id'):
        if field in declared_scope and declared_scope[field] != plan[field]:
            raise ValueError(f'wrong native {field}')
    for key, definition in definitions.items():
        item = named[key]
        chain, cursor = [], key
        while True:
            current = named[cursor]
            if current.get('resolvedType') != definitions[cursor]['type']:
                raise ValueError(f'native token type mismatch: {cursor}')
            chain.append(current['id'])
            value = current['valuesByMode'][mode]
            alias = definitions[cursor].get('alias')
            if alias is None:
                if not same_value(value, resolved['tokens'][cursor]):
                    raise ValueError(f'native token value mismatch: {cursor}')
                break
            if (not isinstance(value, dict) or len(value) != 2 or
                    value.get('type') != 'VARIABLE_ALIAS' or value.get('id') != named[alias]['id']):
                raise ValueError(f'alias topology mismatch: {cursor}')
            cursor = alias
        plan['tokens'].append({'key': key, 'type': definition['type'], 'value': resolved['tokens'][key],
            'before': resolved['tokens'][key], 'variable_id': item['id'], 'variable_name': native_names[key],
            'root_variable_id': chain[-1], 'alias_chain': chain})
    nodes = _NativeNodes(baseline['nodes'])
    plan['components'] = _plan_components(graph, nodes)
    plan_scope(graph, baseline, plan, _nodes=nodes)
    actual = normalize(baseline, plan, _nodes=nodes)
    del nodes
    verify_readback(plan, actual, resolved['tokens'])
    reject_shared_consumers(baseline, plan, actual)
    return plan


def reject_shared_consumers(baseline, plan, actual):
    allowed = {(consumer['node_id'], consumer['field']) for component in actual['components'] for consumer in component['consumers']}
    roots = {token['root_variable_id'] for token in plan['tokens']}
    variables = {variable['id']: variable for variable in baseline['variables']}
    collection_id = plan['collection_id']
    collection = unique(baseline['collections'], collection_id, 'collection')
    mode = collection['defaultModeId']
    root_cache = {}

    def root_of(identity):
        cached = root_cache.get(identity, ...)
        if cached is not ...:
            return cached
        seen = set()
        trail = []
        current = identity
        resolved_root = None
        while current in variables:
            cached = root_cache.get(current, ...)
            if cached is not ...:
                resolved_root = cached
                break
            if current in seen:
                raise ValueError('native alias cycle')
            seen.add(current)
            trail.append(current)
            variable = variables[current]
            if variable['variableCollectionId'] != collection_id:
                resolved_root = None
                break
            value = variable['valuesByMode'][mode]
            if not isinstance(value, dict) or value.get('type') != 'VARIABLE_ALIAS':
                resolved_root = current
                break
            current = value['id']
        for step in trail:
            root_cache[step] = resolved_root
        return resolved_root

    for node in baseline['nodes']:
        if not isinstance(node, dict):
            raise ValueError('invalid native node')
        has_bv = 'boundVariables' in node
        has_fills = 'fills' in node
        has_strokes = 'strokes' in node
        if not (has_bv or has_fills or has_strokes):
            continue
        bv = node.get('boundVariables') if has_bv else None
        if has_bv and not isinstance(bv, dict):
            raise ValueError('invalid native boundVariables')
        paint_bindings = None
        if has_fills or has_strokes:
            for paint_field in ('fills', 'strokes'):
                paints = node.get(paint_field)
                if paints is None:
                    continue
                if not isinstance(paints, list):
                    raise ValueError('invalid native paints')
                for paint in paints:
                    if not isinstance(paint, dict):
                        raise ValueError('invalid native paint')
                    paint_bound = paint.get('boundVariables')
                    if paint_bound is not None and not isinstance(paint_bound, dict):
                        raise ValueError('invalid native boundVariables')
                    if isinstance(paint_bound, dict) and paint_bound.get('color'):
                        if paint_bindings is None:
                            paint_bindings = []
                        paint_bindings.append((paint_field, paint_bound['color']))
        if not bv and not paint_bindings:
            continue
        node_id = node['id']
        fill = 'color' if node['type'] == 'TEXT' else 'backgroundColor'
        sources = (bv.items(), paint_bindings) if (bv and paint_bindings) else (bv.items(),) if bv else (paint_bindings,)
        for source in sources:
            for field, bindings in source:
                canonical = fill if field == 'fills' else _CANONICAL_FIELDS.get(field, field)
                for binding in bindings if isinstance(bindings, list) else (bindings,):
                    if isinstance(binding, dict) and binding.get('type') == 'VARIABLE_ALIAS' and root_of(binding['id']) in roots and (node_id, canonical) not in allowed:
                        raise ValueError(f'shared native token has undeclared consumer: {node_id}.{field}; use explicit adoption')


def normalize(data, plan, *, _nodes=None):
    if not isinstance(data, dict):
        raise ValueError('invalid native readback')
    if data.get('schema') == schema_ids.ID['graphTokenReadback']:
        return data
    nodes = _nodes or _NativeNodes(data.get('nodes'))
    raw_variables = data['variables']
    if not isinstance(raw_variables, list) or any(not isinstance(v, dict) or not isinstance(v.get('id'), str) for v in raw_variables):
        raise ValueError('invalid native variables list')
    variables = {v['id']: v for v in raw_variables}
    collection = unique(data.get('collections'), plan['collection_id'], 'collection')
    if not isinstance(collection.get('modes'), list) or not isinstance(collection.get('defaultModeId'), str):
        raise ValueError('invalid native collection')
    mode = collection['defaultModeId']
    result = {'file_key': data.get('fileKey'), 'page_id': data.get('pageId'),
              'collection_id': collection['id'], 'tokens': [], 'components': []}
    for token in plan['tokens']:
        variable = variables[token['variable_id']]
        chain, current = [], variable
        while True:
            if current['id'] in chain:
                raise ValueError('native alias cycle')
            chain.append(current['id'])
            values_by_mode = current.get('valuesByMode')
            if not isinstance(values_by_mode, dict):
                raise ValueError('invalid native variable valuesByMode')
            value = values_by_mode[mode]
            if not isinstance(value, dict) or value.get('type') != 'VARIABLE_ALIAS':
                break
            current = variables[value['id']]
        result['tokens'].append({'key': token['key'], 'variable_id': variable['id'],
            'variable_name': variable['name'], 'type': variable['resolvedType'],
            'root_variable_id': current['id'], 'alias_chain': chain, 'resolved': value})
    for component in plan['components']:
        for key in component['main_keys'] + component['instance_keys']:
            node = nodes.lookup(key, 'component')
            descendants = nodes.descendants(node, component['properties'] if _nodes is not None else None)
            consumers = []
            for field in component['properties']:
                targets = consumer_targets(node, descendants, field)
                for target in targets:
                    value, binding = native_property(target, field)
                    consumers.append({'node_id': target['id'], 'field': field, 'value': value, 'binding': binding})
            result['components'].append({'id': component['id'], 'node_id': node['id'], 'type': node['type'],
                'main_component_id': node.get('mainComponentId', node['id']),
                'page_id': plan.get('node_page_ids', {}).get(node['id']), 'consumers': consumers})
    return result


def verify_readback(plan, data, expected=None, identities=None, allow_node_edits=False):
    if not isinstance(data, dict):
        raise ValueError('invalid native readback')
    if 'status' in data or data.get('migration_pending'):
        raise ValueError('native readback reports failed or pending migration')
    for field in ('file_key', 'page_id', 'collection_id'):
        if data.get(field) != plan[field]:
            raise ValueError(f'wrong native {field}')
    token_rows = data.get('tokens', [])
    if not isinstance(token_rows, list) or any(not isinstance(row, dict) for row in token_rows):
        raise ValueError('invalid native tokens list')
    if len(token_rows) != len(plan['tokens']):
        raise ValueError('native token coverage mismatch')
    by_key = {}
    for row in token_rows:
        if isinstance(row.get('key'), str):
            _record_unique(by_key, row['key'], row)
    observed, root_values, tokens = {}, {}, {}
    for token in plan['tokens']:
        tokens.setdefault(token['key'], token)
        actual = by_key.get(token['key'])
        if actual is None:
            raise ValueError('native token coverage mismatch')
        for field in ('variable_id', 'variable_name', 'type', 'root_variable_id', 'alias_chain'):
            if actual.get(field) != token[field]:
                raise ValueError(f'native alias/identity mismatch: {token["key"]}.{field}')
        _validate_value(token['type'], actual['resolved'], token['key'])
        root = token['root_variable_id']
        if root in root_values and not same_value(root_values[root], actual['resolved']):
            raise ValueError('inconsistent native alias root values')
        root_values[root] = actual['resolved']
        observed[token['key']] = actual['resolved']
        if expected is not None and not same_value(actual['resolved'], expected[token['key']]):
            raise ValueError(f'native value mismatch: {token["key"]}')
    component_rows = data.get('components', [])
    if not isinstance(component_rows, list) or any(not isinstance(row, dict) for row in component_rows):
        raise ValueError('invalid native components list')
    by_node = {}
    for row in component_rows:
        if isinstance(row.get('id'), str) and isinstance(row.get('node_id'), str):
            _record_unique(by_node, (row['id'], row['node_id']), row)
    expected_nodes = set()
    consumer_ids = {}
    node_page_ids = plan.get('node_page_ids')
    for component in plan['components']:
        comp_mains = component['main_keys']
        comp_instances = component['instance_keys']
        if not comp_mains or not comp_instances:
            raise ValueError('main and instance scope required')
        comp_id = component['id']
        main_keys = set(comp_mains)
        comp_props = component['properties'].items()
        for key in comp_mains + comp_instances:
            node_key = (comp_id, key)
            expected_nodes.add(node_key)
            actual = by_node.get(node_key)
            if actual is None:
                raise ValueError('native component coverage mismatch')
            if node_page_ids and actual.get('page_id') != node_page_ids[key]:
                raise ValueError('native component page mismatch')
            is_main = key in main_keys
            if actual.get('type') != ('COMPONENT' if is_main else 'INSTANCE') or actual.get('main_component_id') not in main_keys:
                raise ValueError('native main/instance identity mismatch')
            consumers_list = actual.get('consumers', [])
            if not isinstance(consumers_list, list) or any(not isinstance(consumer, dict) for consumer in consumers_list):
                raise ValueError('invalid native consumers list')
            by_field = {}
            for consumer in consumers_list:
                c_field = consumer.get('field')
                if isinstance(c_field, str):
                    bucket = by_field.get(c_field)
                    if bucket is None:
                        by_field[c_field] = [consumer]
                    else:
                        bucket.append(consumer)
            for field, token_key in comp_props:
                consumers = by_field.get(field)
                if not consumers:
                    raise ValueError(f'missing native consumer: {key}.{field}')
                if len(consumers) == 1:
                    ids = [consumers[0]['node_id']]
                else:
                    ids = [c['node_id'] for c in consumers]
                    ids.sort()
                identity_key = f'{comp_id}:{key}:{field}'
                if identities is not None and identities.get(identity_key) != ids:
                    raise ValueError('native consumer identity changed')
                consumer_ids[identity_key] = ids
                token = tokens[token_key]
                token_type = token['type']
                token_var_id = token['variable_id']
                expected_value = observed[token_key]
                for consumer in consumers:
                    binding = consumer.get('binding')
                    if binding is not None and (not isinstance(binding, dict) or binding.get('type') != 'VARIABLE_ALIAS' or not isinstance(binding.get('id'), str) or not binding['id']):
                        raise ValueError('invalid native consumer binding')
                    value = consumer.get('value')
                    _validate_value(token_type, value, token_key)
                    _validate_property(field, token_type, value)
                    if consumer.get('token', token_key) != token_key or ('root_value' in consumer and not same_value(consumer['root_value'], expected_value)):
                        raise ValueError('native consumer token/root observation mismatch')
                    if not allow_node_edits and (binding is None or binding['id'] != token_var_id or len(binding) != 2 or not same_value(value, expected_value)):
                        raise ValueError(f'native binding/getter mismatch: {key}.{field}')
    if len(component_rows) != len(expected_nodes):
        raise ValueError('unexpected native component scope')
    return observed, consumer_ids


def receipt(graph, plan, data):
    if data.get('partial_apply'):
        raise ValueError('partial apply cannot certify a complete pairing')
    plan = copy.deepcopy(bind_adopted_plan(plan, data))
    plan.pop('repair_bindings', None)
    resolved = resolve_design_system(graph)
    definitions = graph['design_system']['tokens']
    for field, value in graph['design_system'].get('native', {}).items():
        if field in ('file_key', 'page_id', 'collection_id') and plan.get(field) != value:
            raise ValueError('plan native scope differs from graph')
    _, native_names = token_native_names(graph)
    token_map = {token['key']: token for token in plan['tokens']}
    if set(token_map) != set(definitions):
        raise ValueError('plan token topology differs from graph')
    for key, token in token_map.items():
        if token['variable_name'] != native_names[key]:
            raise ValueError('plan native token namespace differs from graph')
        chain, cursor = [], key
        while True:
            chain.append(token_map[cursor]['variable_id'])
            if 'alias' not in definitions[cursor]:
                break
            cursor = definitions[cursor]['alias']
        if token['type'] != definitions[key]['type'] or token['alias_chain'] != chain or token['root_variable_id'] != chain[-1]:
            raise ValueError('plan alias topology differs from graph')
    components = graph['design_system']['components']
    if len(plan['components']) != len(components) or any(c['id'] not in components or c['properties'] != components[c['id']]['properties'] for c in plan['components']):
        raise ValueError('plan component properties differ from graph')
    tokens, identities = verify_readback(plan, data, resolved['tokens'])
    return {'schema': RECEIPT, 'graph_sha256': resolved['graphSha256'], 'tokens': tokens,
            'primitive_roots': resolved['primitiveRoots'], 'plan': plan, 'consumer_ids': identities,
            'declarations': copy.deepcopy(graph['design_system']['components']),
            'native_scope': copy.deepcopy(graph['design_system'].get('native', {}))}


def check_pairing(graph, pairing):
    resolved = resolve_design_system(graph)
    if pairing.get('schema') != RECEIPT or pairing['primitive_roots'] != resolved['primitiveRoots']:
        raise ValueError('pairing token topology changed')
    declarations = graph['design_system']['components']
    _, native_names = token_native_names(graph)
    if any(token['variable_name'] != native_names.get(token['key']) for token in pairing['plan']['tokens']):
        raise ValueError('pairing native namespace changed')
    if pairing.get('native_scope', {}) != graph['design_system'].get('native', {}):
        raise ValueError('pairing native scope changed')
    if set(declarations) != {c['id'] for c in pairing['plan']['components']}:
        raise ValueError('pairing component topology changed')
    if pairing.get('declarations') != declarations:
        raise ValueError('pairing native/web declarations changed')
    for component in pairing['plan']['components']:
        if declarations[component['id']]['properties'] != component['properties']:
            raise ValueError('pairing component properties changed')
    return resolved


def merge_roots(graph, pairing, observed):
    current = check_pairing(graph, pairing)
    updates = {}
    for key, root in current['primitiveRoots'].items():
        base, local, remote = pairing['tokens'][key], current['tokens'][key], observed[key]
        if not same_value(remote, base) and not same_value(local, base) and not same_value(local, remote):
            raise ValueError(f'divergent same-token edit: {root}')
        if not same_value(remote, base):
            if root in updates and not same_value(updates[root], remote):
                raise ValueError(f'conflicting native aliases: {root}')
            updates[root] = remote
    return {k: v for k, v in updates.items() if not same_value(current['tokens'][k], v)}


def component_node_edits(graph, pairing, data, observed):
    """Promote explicit, unambiguous direct edits to the shared component roots."""
    resolved = check_pairing(graph, pairing)
    plan = pairing['plan']
    token_map = {token['key']: token for token in plan['tokens']}
    declarations_by_id = {component['id']: component for component in plan['components']}
    direct, repairs = {}, {}
    unsupported = copy.deepcopy(data.get('unsupported_changes', []))
    for group in data['components']:
        declaration = declarations_by_id[group['id']]
        unsupported.extend(copy.deepcopy(group.get('unsupported_changes', [])))
        for consumer in group['consumers']:
            field = consumer['field']
            if field not in declaration['properties']:
                unsupported.append({'node_id': consumer['node_id'], 'field': field, 'reason': 'unmapped component property; no graph promotion'})
                continue
            key = declaration['properties'][field]
            token = token_map[key]
            binding = consumer.get('binding')
            if (isinstance(binding, dict) and len(binding) == 2 and binding.get('type') == 'VARIABLE_ALIAS'
                    and binding.get('id') == token['variable_id'] and same_value(consumer['value'], observed[key])):
                continue
            root = resolved['primitiveRoots'][key]
            value = consumer['value']
            if root in direct and not same_value(direct[root], value):
                raise ValueError(f'conflicting direct node edits for token: {root}')
            direct[root] = value
            identity = (consumer['node_id'], field)
            repair = {'node_id': consumer['node_id'], 'field': field, 'token': key,
                      'before_variable_id': binding['id'] if binding else None, 'before_value': value}
            if identity in repairs and repairs[identity] != repair:
                raise ValueError('conflicting direct node repair scope')
            repairs[identity] = repair
    effective = copy.deepcopy(observed)
    for root, value in direct.items():
        base, variable = pairing['tokens'][root], observed[root]
        if not same_value(variable, base) and not same_value(variable, value):
            raise ValueError(f'divergent variable and direct node edits: {root}')
        for key, primitive in resolved['primitiveRoots'].items():
            if primitive == root:
                effective[key] = value
    return effective, list(repairs.values()), unsupported


def affected_component_scope(graph, pairing, updates, repairs):
    resolved = resolve_design_system(graph)
    roots = set(updates) | {resolved['primitiveRoots'][repair['token']] for repair in repairs}
    affected = []
    for component in pairing['plan']['components']:
        fields = [field for field, key in component['properties'].items() if resolved['primitiveRoots'][key] in roots]
        if fields:
            declaration = graph['design_system']['components'][component['id']]
            affected.append({'component': component['id'], 'fields': fields,
                'main_ids': component['main_keys'], 'instance_ids': component['instance_keys'],
                'page_ids': {identity: pairing['plan'].get('node_page_ids', {}).get(identity) for identity in component['main_keys'] + component['instance_keys']},
                'web_selector': declaration.get('web', {}).get('selector')})
    return affected


def web_component_scope(graph, component_ids=None):
    declarations = {key: value for key, value in graph['design_system']['components'].items() if value.get('web', {}).get('selector')}
    if component_ids is None:
        return declarations
    if (not isinstance(component_ids, (list, tuple)) or not component_ids or
            any(not isinstance(key, str) or key not in declarations for key in component_ids) or
            len(set(component_ids)) != len(component_ids)):
        raise ValueError('web component scope must be a nonempty unique list of known web components')
    return {key: declarations[key] for key in component_ids}


def verify_web_proof(graph, proof, component_ids=None):
    resolved = resolve_design_system(graph)
    declarations = web_component_scope(graph, component_ids)
    if proof.get('schema') != 'figma-flow-graph-web-readback-v1' or proof.get('graph_sha256') != resolved['graphSha256']:
        raise ValueError('missing or stale actual web proof')
    if not isinstance(proof.get('url'), str) or not proof['url'] or not isinstance(proof.get('observed_at'), str) or not proof['observed_at']:
        raise ValueError('web proof URL and observation time required')
    if 'component_ids' in proof and (proof['component_ids'] is None or set(web_component_scope(graph, proof['component_ids'])) != set(declarations)):
        raise ValueError('web proof declared scope mismatch')
    components = proof.get('components', [])
    if not isinstance(components, list) or any(not isinstance(row, dict) for row in components) or len(components) != len(declarations):
        raise ValueError('web proof component coverage mismatch')
    for key, declaration in declarations.items():
        matches = [component for component in components if component.get('id') == key]
        if len(matches) != 1:
            raise ValueError('web proof component coverage mismatch')
        actual = matches[0]
        if actual.get('selector') != declaration['web']['selector'] or actual.get('graph_sha256') != resolved['graphSha256']:
            raise ValueError('web proof selector or graph identity mismatch')
        properties = actual.get('properties')
        if not isinstance(properties, dict) or not set(resolved['components'][key]) <= set(properties):
            raise ValueError('web proof property coverage mismatch')
        for field, value in resolved['components'][key].items():
            observed = properties[field]
            if SUPPORTED_PROPERTY_TYPES[field] == 'FLOAT':
                try:
                    numeric = not isinstance(observed, bool) and isinstance(observed, (int, float)) and math.isfinite(observed)
                except OverflowError:
                    numeric = False
                if not numeric:
                    raise ValueError(f'web proof requires measured numeric pixels: {key}.{field}')
            if SUPPORTED_PROPERTY_TYPES[field] == 'COLOR':
                _validate_value('COLOR', observed, field)
                # Browser computed RGB serializes channels at 8-bit precision.
                same = all(math.isclose(observed[channel], value[channel], rel_tol=0, abs_tol=0.5 / 255 + 1e-6) for channel in 'rgb')
            elif SUPPORTED_PROPERTY_TYPES[field] == 'FLOAT':
                same = observed == value
                if not same:
                    try:
                        # Typed OM can expose the browser's exact float32 representation.
                        same = observed == struct.unpack('f', struct.pack('f', value))[0]
                    except OverflowError:
                        same = False
            elif SUPPORTED_PROPERTY_TYPES[field] == 'BOOLEAN':
                same = isinstance(observed, bool) and observed is value
            else:
                same = observed == value
            if not same:
                raise ValueError(f'web measured property mismatch: {key}.{field}')
    if 'composition_protocol' in proof:
        if proof['composition_protocol'] != WEB_COMPOSITION:
            raise ValueError('unsupported web proof composition protocol')
        sources = proof.get('sources')
        if not isinstance(sources, list) or not sources or any(not isinstance(source, dict) or not isinstance(source.get('path'), str) for source in sources):
            raise ValueError('web proof source provenance required')
        expected = combine_web_proofs(graph, [source['path'] for source in sources])
        if proof != expected:
            raise ValueError('web proof source provenance or evidence changed')
    return True


def web_probe(graph, component_ids=None):
    declarations = {key: {'selector': value['web']['selector'], 'properties': list(value['properties'])}
                    for key, value in web_component_scope(graph, component_ids).items()}
    return r"""(() => {
  const declarations = %s;
  const components = Object.entries(declarations).map(([id, declaration]) => {
    const elements = document.querySelectorAll(declaration.selector);
    if (elements.length !== 1) throw Error('Missing or ambiguous web selector: ' + declaration.selector);
    const element = elements[0], style = getComputedStyle(element), properties = {};
    let typedStyle;
    try { typedStyle = element.computedStyleMap?.(); } catch {}
    if (%s && !declaration.properties.includes('visible') && (!Array.from(element.getClientRects()).some(rect => rect.width > 0 && rect.height > 0) || ['hidden', 'collapse'].includes(style.visibility) || style.display === 'none')) throw Error('Web component is not rendered: ' + id + ' (' + declaration.selector + ')');
    for (const field of declaration.properties) {
      const cssField = field === 'gridRowGap' || field === 'counterAxisSpacing' ? 'row-gap' : (field === 'gridColumnGap' ? 'column-gap' : null);
      const value = cssField === 'row-gap' ? (style.rowGap ?? style[field]) : (cssField === 'column-gap' ? (style.columnGap ?? style[field]) : style[field]);
      if (['backgroundColor', 'color', 'borderColor'].includes(field)) {
        const channels = value.match(/^rgba?\(([^)]+)\)$/)?.[1].split(',').map(part => Number(part.trim()));
        if (!channels || ![3, 4].includes(channels.length) || channels.some(channel => !Number.isFinite(channel))) throw Error('Unsupported computed color: ' + value);
        properties[field] = {r: channels[0] / 255, g: channels[1] / 255, b: channels[2] / 255, a: channels[3] ?? 1};
      }
      else if (field === 'fontFamily') properties[field] = value.split(',')[0].trim().replace(/^['"]|['"]$/g, '');
      else if (field === 'visible') properties[field] = !element.hidden && style.display !== 'none' && !['hidden', 'collapse'].includes(style.visibility);
      else if (field === 'characters') properties[field] = ('value' in element && ['INPUT', 'TEXTAREA'].includes(element.tagName) ? String(element.value) : (element.textContent || '')).trim();
      else if (field === 'instanceSwap') properties[field] = (element.getAttribute('data-component-swap') || element.getAttribute('data-swap-target') || '').trim();
      else {
        let typed;
        if (!['width', 'height'].includes(field)) {
          try { typed = typedStyle?.get(cssField || field.replace(/[A-Z]/g, letter => '-' + letter.toLowerCase())); } catch {}
        }
        if (typed?.unit === 'px' && Number.isFinite(typed.value)) properties[field] = typed.value;
        else if (/^-?(?:\d+\.?\d*|\.\d+)px$/.test(value)) properties[field] = Number(value.slice(0, -2));
        else properties[field] = value;
      }
    }
    return {id, selector: declaration.selector, graph_sha256: element.getAttribute('data-graph-sha'), properties};
  });
  const hashes = [...new Set(components.map(component => component.graph_sha256))];
  return {schema: 'figma-flow-graph-web-readback-v1', graph_sha256: hashes.length === 1 ? hashes[0] : null,
    components, observed_at: new Date().toISOString(), url: location.href,
    viewport: {width: innerWidth, height: innerHeight, device_pixel_ratio: devicePixelRatio}%s};
})()
""" % (json.dumps(declarations), 'true' if component_ids is not None else 'false', ', component_ids: ' + json.dumps(list(component_ids)) if component_ids is not None else '')


def web_observation_time(value):
    if not isinstance(value, str):
        raise ValueError('web observation time must include timezone')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError('web observation time must include timezone')
    return parsed


def parse_web_proof(raw):
    proof = json.loads(raw)
    if isinstance(proof, str):
        proof = json.loads(proof)
    if not isinstance(proof, dict):
        raise ValueError('web proof must be a JSON object or one JSON string wrapper')
    return proof


def combine_web_proofs(graph, proof_paths):
    if not proof_paths:
        raise ValueError('at least one actual web proof required')
    rows, sources = {}, []
    for path in proof_paths:
        path = Path(path).resolve()
        raw = path.read_bytes()
        proof = parse_web_proof(raw)
        if 'composition_protocol' in proof:
            raise ValueError('combine requires original actual web proof files')
        scope = proof.get('component_ids')
        verify_web_proof(graph, proof, scope)
        url = urlsplit(proof['url'])
        if url.scheme not in ('http', 'https') or not url.hostname:
            raise ValueError('actual web proof requires HTTP(S) URL')
        web_observation_time(proof['observed_at'])
        viewport = proof.get('viewport')
        if not isinstance(viewport, dict) or any(type(viewport.get(key)) not in (int, float) or not math.isfinite(viewport[key]) or viewport[key] <= 0 for key in ('width', 'height')):
            raise ValueError('actual web proof requires measured viewport dimensions')
        if 'device_pixel_ratio' in viewport and (type(viewport['device_pixel_ratio']) not in (int, float) or not math.isfinite(viewport['device_pixel_ratio']) or viewport['device_pixel_ratio'] <= 0):
            raise ValueError('invalid actual device pixel ratio')
        for row in proof['components']:
            if row['id'] in rows and rows[row['id']] != row:
                raise ValueError('conflicting duplicate web component observation: ' + row['id'])
            rows[row['id']] = copy.deepcopy(row)
        sources.append({'path': str(path), 'sha256': hashlib.sha256(raw).hexdigest(),
                        'url': proof['url'], 'observed_at': proof['observed_at'],
                        'viewport': copy.deepcopy(viewport),
                        'component_ids': list(web_component_scope(graph, scope))})
    latest = max(sources, key=lambda source: web_observation_time(source['observed_at']))
    result = {'schema': 'figma-flow-graph-web-readback-v1', 'graph_sha256': resolve_design_system(graph)['graphSha256'],
              'url': latest['url'], 'observed_at': latest['observed_at'], 'components': list(rows.values())}
    verify_web_proof(graph, result)
    result['sources'] = sources
    result['composition_protocol'] = WEB_COMPOSITION
    return result


def _flat_identity(*pairs):
    """SHA-256 of `_encode(dict(pairs))`, built directly when every value is a string."""
    if all(type(value) is str for _, value in pairs):
        body = ',\n'.join(f'  "{key}": {_json_string(value)}' for key, value in pairs)
        raw = ('{\n' + body + '\n}\n').encode('utf-8')
    else:
        raw = _encode(dict(pairs))
    return hashlib.sha256(raw).hexdigest()


_json_string = json.encoder.encode_basestring
_sha256 = hashlib.sha256


def selection_manifest(plan):
    """Host-owned identities and indivisible root/consumer closure for the exact plan."""
    identity = _flat_identity
    json_str = _json_string
    sha256 = _sha256
    encode, shown = json.JSONEncoder(ensure_ascii=False).encode, {}

    def display_value(value):
        if isinstance(value, (dict, list)) or value == 0:  # 0.0 == -0.0 but they print differently
            return encode(value)
        key = (type(value), value)
        if key not in shown:
            shown[key] = encode(value)
        return shown[key]
    roots = {}
    for token in plan['tokens']:
        root = token.get('root_variable_id') or token.get('root_variable_name')
        roots.setdefault(root, []).append(token)
    groups = []
    by_key = defaultdict(list)
    for root, tokens in roots.items():
        token = tokens[0]
        if not token.get('create') and same_value(token.get('before'), token['value']):
            continue
        consumers = []
        if len(tokens) == 1:
            key = token['key']
            keys = [key]
            groups.append((root, tokens, keys, consumers))
            by_key[key].append(consumers)
        else:
            keys = sorted(item['key'] for item in tokens)
            groups.append((root, tokens, keys, consumers))
            for key in set(keys):
                by_key[key].append(consumers)
    comp_targets = {}
    comp_json = {}
    field_json = {}
    if groups:
        for component in plan['components']:
            for field, key in component['properties'].items():
                buckets = by_key.get(key)
                if buckets is not None:
                    for consumers in buckets:
                        consumers.append((component, field))
    changes = []
    append_change = changes.append
    for root, tokens, keys, consumers in groups:
        token = tokens[0]
        if type(root) is str:
            root_json = json_str(root)
            group_id = sha256(f'{{\n  "root": {root_json}\n}}\n'.encode('utf-8')).hexdigest()
            token_id = sha256(f'{{\n  "kind": "token",\n  "root": {root_json}\n}}\n'.encode('utf-8')).hexdigest()
        else:
            group_id = identity(('root', root))
            token_id = identity(('kind', 'token'), ('root', root))
        before_s = display_value(token.get('before'))
        after_s = display_value(token['value'])
        root_token = token if len(tokens) == 1 else next((item for item in tokens if item.get('variable_id') == root), token)
        targets = []
        append_change({'group': group_id, 'token_keys': keys, 'root': root,
                       'before': before_s, 'after': after_s, 'identity': token_id,
                       'kind': 'token', 'name': root_token.get('variable_name', root), 'targets': targets})
        for component, field in consumers:
            comp_id = component['id']
            name = comp_id + '.' + field
            targets.append(name)
            if type(comp_id) is str and type(field) is str:
                cj = comp_json.get(comp_id)
                if cj is None:
                    cj = json_str(comp_id)
                    comp_json[comp_id] = cj
                fj = field_json.get(field)
                if fj is None:
                    fj = json_str(field)
                    field_json[field] = fj
                cf_id = sha256(
                    f'{{\n  "kind": "component_field",\n  "component": {cj},\n  "field": {fj}\n}}\n'.encode('utf-8')
                ).hexdigest()
            else:
                cf_id = identity(('kind', 'component_field'), ('component', comp_id), ('field', field))
            ct = comp_targets.get(comp_id)
            if ct is None:
                ct = component['main_keys'] + component['instance_keys']
                comp_targets[comp_id] = ct
            append_change({'group': group_id, 'token_keys': keys, 'root': root,
                           'before': before_s, 'after': after_s, 'identity': cf_id,
                           'kind': 'component_field', 'component_id': comp_id, 'field': field,
                           'name': name, 'targets': list(ct)})
    return {'schema': schema_ids.ID['selectionV2'], 'plan_sha256': sha256(_encode(plan)).hexdigest(), 'changes': changes}


def graph_panel(mode, scope, plan=None, session=None):
    panel, _ = _render_graph_panel(mode, scope, plan, session)
    return panel


def _render_graph_panel(mode, scope, plan, session):
    manifest = None
    config = {'mode': mode, 'session': session or secrets.token_urlsafe(24), 'file_key': scope['file_key'], 'page_id': scope['page_id'],
              'plugin_version': read(Path(__file__).resolve().parents[1] / 'plugin.json')['version'],
              'pages': scope.get('allowed_page_ids', [scope['page_id']])}
    for key in ('web_screen_receipt', 'asset_receipt'):
        if key in scope:
            config[key] = scope[key]
    if plan is not None:
        mains = sorted({key for component in plan['components'] for key in component['main_keys']})
        instances = sorted({key for component in plan['components'] for key in component['instance_keys']})
        updated_roots = {token.get('root_variable_id', token.get('root_variable_name'))
                         for token in plan['tokens']
                         if not token.get('create') and not same_value(token.get('before'), token['value'])}
        manifest = selection_manifest(plan)
        config.update(collection_id=plan['collection_id'], graph_sha256=plan['graph_sha256'],
            main_ids=mains, instance_ids=instances, changes=manifest['changes'],
            selection_manifest=manifest,
            components=[{'id': component['id'], 'fields': list(component['properties']),
                         'mains': len(component['main_keys']), 'instances': len(component['instance_keys'])}
                        for component in plan['components']],
            stats={'tokens': len(plan['tokens']), 'components': len(plan['components']),
                   'mains': len(mains), 'instances': len(instances), 'updates': len(updated_roots),
                   'creates': sum(bool(token.get('create')) for token in plan['tokens']),
                   'bindings': len(plan.get('migrations', [])) + len(plan.get('repair_bindings', []))})
    if mode == 'discovery' and scope.get('api_probe'):
        config['api_probe'] = scope['api_probe']
    template = (Path(__file__).resolve().parents[1] / 'figma-bridge' / 'graph-panel.html').read_text(encoding='utf-8')
    data = json.dumps(config, ensure_ascii=False, allow_nan=False).replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')
    from plugin_panel import render_panel
    panel = render_panel(template).replace('__GRAPH_PANEL_CONFIG__', data)
    if config.get('api_probe'):
        panel = panel.replace("byId('summary-read').hidden = !discovery;",
                              "byId('summary-read').hidden = !discovery || !!config.api_probe;")
    return panel, manifest


def verify_native_marker(data, graph_sha256, required=True):
    marker = data.get('graphSSOT', data.get('baseline'))
    if data.get('graphSSOT') is not None and data.get('baseline') is not None and data['graphSSOT'] != data['baseline']:
        raise ValueError('conflicting native graph markers')
    if (required or marker is not None) and (not isinstance(marker, dict) or marker.get('graph_sha256') != graph_sha256):
        raise ValueError('native graph marker differs from pairing')


def export_bundle(graph_path, out, web_module, baseline=None, pairing=None, plugin_id=None, adopt=False, import_report=None):
    graph = load_graph(graph_path)
    resolved = resolve_design_system(graph)
    if adopt:
        if baseline is None or import_report is not None:
            raise ValueError('adoption requires full native baseline without node import repair')
        plan = build_adoption_plan(graph, baseline, previous=pairing)
    elif pairing is None:
        if import_report is not None:
            raise ValueError('accepted node import requires pairing')
        plan = build_plan(graph, baseline)
    else:
        check_pairing(graph, pairing)
        plan = copy.deepcopy(pairing['plan'])
        plan.update(graph_sha256=resolved['graphSha256'], previous_graph_sha256=pairing['graph_sha256'], pairing=False)
        before = pairing['tokens']
        if import_report is not None and baseline is None:
            raise ValueError('accepted node import requires actual --native-readback')
        if baseline is not None:
            normalized = normalize(baseline, plan)
            before, _ = verify_readback(plan, normalized, identities=pairing['consumer_ids'], allow_node_edits=import_report is not None)
            if import_report is not None:
                if import_report.get('schema') != 'figma-flow-graph-import-report-v1' or import_report.get('applied') is not True or import_report.get('node_edit_scope') != 'component' or import_report.get('graph_sha256_after') != resolved['graphSha256'] or import_report.get('pairing_graph_sha256') != pairing['graph_sha256'] or import_report.get('readback_sha256') != hashlib.sha256(_encode(baseline)).hexdigest():
                    raise ValueError('stale or unaccepted direct-node import report')
                effective, repairs, _ = component_node_edits(graph, pairing, normalized, before)
                if repairs != import_report.get('repair_bindings') or merge_roots(graph, pairing, effective):
                    raise ValueError('accepted direct-node repair differs from current graph')
                plan['repair_bindings'] = repairs
            verify_native_marker(baseline, pairing['graph_sha256'])
        for token in plan['tokens']:
            token.update(value=resolved['tokens'][token['key']], before=before[token['key']])
    output = Path(out)
    if output.is_symlink() or private_io.has_user_symlink_ancestor(output):
        raise ValueError('Sync output directory cannot use symbolic links')
    output.mkdir(parents=True, exist_ok=False)
    save(output / 'native-plan.json', plan)
    (output / 'web-probe.js').write_text(web_probe(graph), encoding='utf-8')
    session = secrets.token_urlsafe(24)
    panel, selection = _render_graph_panel('sync', plan, plan, session)
    (output / 'ui.html').write_text(panel, encoding='utf-8')
    bridge_dir = Path(__file__).resolve().parents[1] / 'figma-bridge'
    helpers = bridge_dir / 'native_style_token_helpers.js'
    bridge = bridge_dir / 'graph_token_sync.js'
    (output / 'code.js').write_text('const GRAPH_PANEL_SESSION = ' + json.dumps(session) + ';\nconst GRAPH_SYNC_PLAN = ' + json.dumps(plan) + ';\nconst GRAPH_SELECTION_MANIFEST = ' + json.dumps(selection) + ';\nvar GRAPH_SYNC_SCHEMA = ' + json.dumps(SCHEMA) + ';\n' + helpers.read_text(encoding='utf-8') + '\n' + bridge.read_text(encoding='utf-8'), encoding='utf-8')
    manifest = {'name': 'Graph canonical token sync', 'api': '1.0.0', 'main': 'code.js', 'ui': 'ui.html', 'editorType': ['figma'], 'documentAccess': 'dynamic-page', 'networkAccess': {'allowedDomains': ['none']}, 'enablePrivatePluginApi': True}
    if plugin_id:
        manifest['id'] = plugin_id
    save(output / 'manifest.json', manifest)
    emit_web_module(graph_path, web_module, expected_sha256=resolved['graphSha256'])
    return {'graph_sha256': resolved['graphSha256'], 'native_plan': str(output / 'native-plan.json')}


def import_values(graph_path, pairing, readback, web_module, out, apply=False, node_edit_scope=None, *,
                  expected_graph_sha256=None, expected_web_sha256=None):
    if not isinstance(readback, dict):
        raise ValueError('invalid native readback')
    if readback.get('partial_apply'):
        raise ValueError('partial apply is not native edit intent; export again with its full readback')
    if Path(graph_path).resolve() == Path(web_module).resolve():
        raise ValueError('web module must not overwrite graph')
    graph = load_graph(graph_path)
    if expected_graph_sha256 is not None and graph.source_sha256 != expected_graph_sha256:
        raise ValueError('stale graph: preview no longer matches')
    check_pairing(graph, pairing)
    if node_edit_scope not in (None, 'component'):
        raise ValueError('only explicit component scope is supported for direct node edits')
    normalized = normalize(readback, pairing['plan'])
    observed, _ = verify_readback(pairing['plan'], normalized, identities=pairing['consumer_ids'], allow_node_edits=node_edit_scope == 'component')
    verify_native_marker(readback, pairing['graph_sha256'], required=readback.get('schema') in (
        schema_ids.ID['graphTokenReadback'], schema_ids.ID['graphNativeDiscovery']))
    repairs, unsupported = [], copy.deepcopy(normalized.get('unsupported_changes', []))
    if node_edit_scope == 'component':
        observed, repairs, unsupported = component_node_edits(graph, pairing, normalized, observed)
    updates = merge_roots(graph, pairing, observed)
    output = Path(out)
    if output.is_symlink() or private_io.has_user_symlink_ancestor(output):
        raise ValueError('Sync output directory cannot use symbolic links')
    output.mkdir(parents=True, exist_ok=False)
    from token_code_scope import build_css_diff_proposals
    readback_syntax = {}
    for var in readback.get('variables', []) if isinstance(readback, dict) else ():
        if not isinstance(var, dict):
            continue
        web_syntax = (var.get('codeSyntax') or {}).get('WEB') if isinstance(var.get('codeSyntax'), dict) else None
        if isinstance(var.get('name'), str) and web_syntax:
            readback_syntax[var['name'].replace('/', '.')] = web_syntax
            readback_syntax[var['name']] = web_syntax
    css_proposals = build_css_diff_proposals(updates, token_specs=graph.get('design_system', {}).get('tokens'), code_syntax_map=readback_syntax)
    report = {'schema': 'figma-flow-graph-import-report-v1',
              'graph_sha256_before': graph.source_sha256, 'updates': updates, 'applied': False,
              'pairing_advanced': False, 'pairing_graph_sha256': pairing['graph_sha256'],
              'readback_sha256': hashlib.sha256(_encode(readback)).hexdigest(),
              'node_edit_scope': node_edit_scope, 'repair_bindings': repairs,
              'unsupported_changes': unsupported,
              'css_diff_proposals': css_proposals,
              'affected_components': affected_component_scope(graph, pairing, updates, repairs)}
    report_path = output.resolve() / 'import-report.json'
    # Validate and generate everything before changing canonical files.
    with tempfile.TemporaryDirectory(dir=output) as temporary:
        staged_graph = Path(temporary) / 'graph.json'
        staged_web = Path(temporary) / 'tokens.mjs'
        graph_source = Path(graph_path)
        if graph_source.is_symlink() or not graph_source.is_file() or private_io.has_user_symlink_ancestor(graph_source):
            raise ValueError('Source canonical graph must be a regular local file without symlink ancestors')
        graph_before = graph_source.read_bytes()
        if hashlib.sha256(graph_before).hexdigest() != graph.source_sha256:
            raise ValueError('stale graph: preview no longer matches')
        staged_graph.write_bytes(graph_before)
        if updates:
            update_graph_values(staged_graph, updates, graph.source_sha256)
        report['graph_sha256_after'] = emit_web_module(staged_graph, staged_web)['graphSha256']
        save(report_path, report)
        if apply:
            print(json.dumps({'applying_component_scope': report['affected_components'], 'unsupported_changes': unsupported}, ensure_ascii=False), file=sys.stderr)
            web_before = read_web_module(web_module)
            web_before_sha256 = None if web_before is None else hashlib.sha256(web_before).hexdigest()
            if expected_web_sha256 is not None and web_before_sha256 != expected_web_sha256:
                raise ValueError('stale web projection: expected SHA256 does not match')
            projection = output / 'web.after.mjs'
            projection.write_bytes(staged_web.read_bytes())
            recovery = {'graph_path': str(Path(graph_path).resolve()),
                'web_module': str(Path(web_module).resolve()), 'before_sha256': graph.source_sha256,
                'after_sha256': report['graph_sha256_after'], 'projection_path': str(projection.resolve()),
                'projection_sha256': hashlib.sha256(projection.read_bytes()).hexdigest(),
                'web_before_sha256': web_before_sha256, 'state': 'prepared',
                'import_report_sha256': hashlib.sha256(_encode(report)).hexdigest()}
            (output / 'graph.before.json').write_bytes(graph_before)
            if web_before is not None:
                (output / 'web.before.mjs').write_bytes(web_before)
            journal_path = output / 'recovery.json'
            save(journal_path, recovery)
            accepted_report = {**report, 'applied': True}

            def record_acceptance(graph_sha256):
                if graph_sha256 != recovery['after_sha256']:
                    raise ValueError('accepted graph differs from staged import')
                recovery['accepted_import_sha256'] = _accepted_import_sha256(
                    recovery, report_path, _encode(accepted_report))
                save(journal_path, recovery)

            try:
                update_graph_values(graph_path, updates, graph.source_sha256, web_module=web_module,
                                    expected_web_sha256=expected_web_sha256, on_graph_accepted=record_acceptance)
            except ValueError:
                raise
            except Exception as error:
                # The graph remains canonical; recover its projection without rolling back another writer.
                raise RuntimeError(f'publication failed; recover canonical files using {journal_path}') from error
            report = accepted_report
            save(report_path, report)
            save(journal_path, {**recovery, 'state': 'complete'})
    return report


def discovery_bundle(file_key, page_id, include_page_ids, out, plugin_id=None, api_probe_path=None, read_measure=None):
    pages = list(dict.fromkeys([page_id] + include_page_ids))
    if not file_key or not page_id or not all(pages):
        raise ValueError('explicit native file and page IDs required')
    if read_measure is not None and (api_probe_path is not None or read_measure not in ('timing', 'getter-counts')):
        raise ValueError('--read-measure is timing or getter-counts on a full discovery task')
    output = Path(out)
    if output.is_symlink() or private_io.has_user_symlink_ancestor(output):
        raise ValueError('Sync output directory cannot use symbolic links')
    output.mkdir(parents=True, exist_ok=False)
    session = secrets.token_urlsafe(24)
    probe_config = None
    if api_probe_path is not None:
        if include_page_ids:
            raise ValueError('--api-probe is limited to the explicitly selected current page')
        path = Path(api_probe_path)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
            raise ValueError('--api-probe must be a bounded regular selection file without symlinks')
        from native_api_probe import prepare as prepare_native_api_probe
        request = json.loads(path.read_text(encoding='utf-8'))
        probe_config = prepare_native_api_probe(request, file_key=file_key, page_id=page_id)
        selection = {'file_key': file_key, 'page_id': page_id, 'allowed_page_ids': pages}
        source = 'const GRAPH_PANEL_SESSION = ' + json.dumps(session) + ';\n'
        source += 'const DISCOVERY_SCOPE = ' + json.dumps(selection) + ';\n'
        source += 'const NATIVE_API_PROBE_CONFIG = ' + json.dumps(probe_config, ensure_ascii=True, allow_nan=False) + ';\n'
        source += '\n' + (Path(__file__).resolve().parents[1] / 'figma-bridge' / 'native_api_probe.js').read_text(encoding='utf-8')
    else:
        from specification_contract import spec_label_prelude
        source = spec_label_prelude() + (Path(__file__).resolve().parents[1] / 'figma-bridge' / 'native_semantic_read.js').read_text()
        source += '\nconst GRAPH_PANEL_SESSION = ' + json.dumps(session) + ';\n'
        source += '\nconst DISCOVERY_SCOPE = ' + json.dumps({'file_key': file_key, 'page_id': page_id, 'allowed_page_ids': pages}) + ';\n'
    if probe_config:
        source += r"""
figma.showUI(__html__, /* flow-window discovery */ {width: 440, height: 390, themeColors: true});
let discoveryBusy = false;
figma.ui.onmessage = async message => {
  if (message?.type !== 'read' || message.session !== GRAPH_PANEL_SESSION || discoveryBusy) return;
  discoveryBusy = true;
  figma.ui.postMessage({session: GRAPH_PANEL_SESSION, state: 'busy', operation: 'read'});
  try {
    const readback = await discoverSelectedNativeApi(figma, DISCOVERY_SCOPE, NATIVE_API_PROBE_CONFIG);
    figma.ui.postMessage({session: GRAPH_PANEL_SESSION, operation: 'read', readback});
  } catch (error) {
    const detail = String(error?.message || error).slice(0, 1200);
    figma.ui.postMessage({session: GRAPH_PANEL_SESSION, operation: 'read', error: detail, readback: {
      schema: 'figma-flow-graph-native-discovery-v1', status: 'failed', error: detail,
      fileKey: figma.fileKey, pageId: figma.currentPage.id, expected_scope: DISCOVERY_SCOPE,
      observed_at: new Date().toISOString()}});
  }
  finally { discoveryBusy = false; }
};
"""
    else:
        source += r"""
async function discoverGraphNative(figma, scope) {
  if (figma.fileKey !== scope.file_key || figma.currentPage.id !== scope.page_id) throw Error('Wrong native discovery file or main page');
  const result = {schema: 'figma-flow-graph-native-discovery-v1', fileKey: figma.fileKey,
    pageId: scope.page_id, allowed_page_ids: scope.allowed_page_ids, collections: [], variables: [], nodes: [], rasterImages: Object.create(null), observed_at: new Date().toISOString()};
  const collections = new Map(), variables = new Map();
  for (const pageId of scope.allowed_page_ids) {
    const page = await figma.getNodeByIdAsync(pageId);
    if (!page || page.type !== 'PAGE') throw Error('Missing admitted discovery page: ' + pageId);
    const actual = requireFullNativeRead(await readNativeSemantics(figma, page));
    const nativeNodes = new Map([page, ...page.findAll(() => true)].map(node => [node.id, node]));
    const cloneVal = value => value === undefined ? undefined : JSON.parse(JSON.stringify(value));
    for (const row of actual.nodes) {
      const node = nativeNodes.get(row.id);
      if (!node) continue;
      for (const field of ['strokeWeight', 'layoutGrids', 'gridStyleId', 'effectStyleId', 'layoutWrap', 'counterAxisSpacing', 'gridRowGap', 'gridColumnGap', 'gridRowCount', 'gridColumnCount', 'layoutSizingHorizontal', 'layoutSizingVertical', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight']) {
        if (field in node && typeof node[field] !== 'symbol' && row[field] === undefined) {
          try { row[field] = cloneVal(node[field]); } catch (_) {}
        }
      }
      if (node.type === 'TEXT' && node.characters.length) {
        const families = [...new Set(node.getRangeAllFontNames(0, node.characters.length).map(font => font.family))];
        if (families.length === 1) row.nativeFontFamily = families[0];
        const familyBinding = node.getRangeBoundVariable(0, node.characters.length, 'fontFamily');
        if (typeof familyBinding === 'symbol') throw Error('Mixed native font-family binding: ' + node.id);
        row.boundVariables = {...row.boundVariables, fontFamily: familyBinding || undefined};
      }
    }
    result.nodes.push(...actual.nodes);
    mergeNativeRasterImages(result.rasterImages, actual.rasterImages);
    if (typeof figma.variables?.getVariableByIdAsync === 'function') {
      for (const variable of actual.variables) {
        if (!variable || !variable.id) continue;
        try {
          const nativeVar = await figma.variables.getVariableByIdAsync(variable.id);
          if (nativeVar) {
            if (Array.isArray(nativeVar.scopes) && !Array.isArray(variable.scopes)) variable.scopes = cloneVal(nativeVar.scopes);
            if (nativeVar.codeSyntax && typeof nativeVar.codeSyntax === 'object' && !variable.codeSyntax) variable.codeSyntax = cloneVal(nativeVar.codeSyntax);
            if (typeof nativeVar.hiddenFromPublishing === 'boolean' && variable.hiddenFromPublishing === undefined) variable.hiddenFromPublishing = nativeVar.hiddenFromPublishing;
          }
        } catch (_) {}
      }
    }
    for (const variable of actual.variables) variables.set(variable.id, variable);
    for (const collection of actual.collections) {
      const native = await figma.variables.getVariableCollectionByIdAsync(collection.id);
      collections.set(collection.id, {...collection, owner: JSON.parse(native.getPluginData('bloomSemanticTokens') || 'null')});
    }
    if (pageId === scope.page_id) result.graphSSOT = JSON.parse(page.getPluginData('graphSSOT') || 'null');
  }
  result.collections = [...collections.values()]; result.variables = [...variables.values()];
  if (figma.fileKey !== scope.file_key || figma.currentPage.id !== scope.page_id) throw Error('Discovery scope changed during read');
  return result;
}
async function discoverGraphSummary(figma, scope) {
  const checkScope = () => {
    if (figma.fileKey !== scope.file_key || figma.currentPage.id !== scope.page_id) throw Error('Wrong native discovery file or main page');
  };
  checkScope();
  const page = await figma.getNodeByIdAsync(scope.page_id);
  if (!page || page.type !== 'PAGE') throw Error('Missing admitted discovery page: ' + scope.page_id);
  await page.loadAsync();
  const nodeIds = [page, ...page.findAll(() => true)].map(node => node.id);
  const summary = await readNativeSemantics(figma, page, {profile: 'summary', nodeIds, fields: ['width', 'height']});
  checkScope();
  return {...summary, fileKey: figma.fileKey, pageId: scope.page_id, expected_scope: scope,
    coverage: {...summary.coverage, pageIds: [scope.page_id]}, observed_at: new Date().toISOString()};
}
figma.showUI(__html__, /* flow-window discovery */ {width: 440, height: 390, themeColors: true});
let discoveryBusy = false;
figma.ui.onmessage = async message => {
  if (!['read', 'native-summary'].includes(message?.type) || message.session !== GRAPH_PANEL_SESSION || discoveryBusy) return;
  const operation = message.type;
  discoveryBusy = true;
  figma.ui.postMessage({session: GRAPH_PANEL_SESSION, state: 'busy', operation});
  try {
    figma.ui.postMessage({session: GRAPH_PANEL_SESSION, operation,
      readback: await (operation === 'native-summary' ? discoverGraphSummary : discoverGraphNative)(figma, DISCOVERY_SCOPE)});
  } catch (error) {
    const detail = String(error?.message || error).slice(0, 1200);
    const safely = getter => {try {return getter() ?? null;} catch (_) {return null;}};
    figma.ui.postMessage({session: GRAPH_PANEL_SESSION, operation, error: detail, readback: {
      schema: 'figma-flow-graph-native-discovery-v1', status: 'failed', error: detail,
      fileKey: safely(() => figma.fileKey), pageId: safely(() => figma.currentPage.id),
      expected_scope: DISCOVERY_SCOPE, observed_at: new Date().toISOString()}});
  }
  finally { discoveryBusy = false; }
};
"""
    if read_measure is not None:
        source += '\n' + (Path(__file__).resolve().parents[1] / 'figma-bridge' / 'native_read_measurement.js').read_text(encoding='utf-8')
        source += '\ninstallNativeReadMeasurement(' + json.dumps(read_measure) + ');\n'
    (output / 'code.js').write_text(source, encoding='utf-8')
    scope = {'file_key': file_key, 'page_id': page_id, 'allowed_page_ids': pages}
    if probe_config:
        scope['api_probe'] = {'selected_nodes': len(probe_config['targets']),
                              'planned_getters': probe_config['budget']['planned_getters']}
    (output / 'ui.html').write_text(graph_panel('discovery', scope, session=session), encoding='utf-8')
    manifest = {'name': 'Graph scoped native discovery', 'api': '1.0.0', 'main': 'code.js', 'ui': 'ui.html',
                'editorType': ['figma'], 'documentAccess': 'dynamic-page', 'networkAccess': {'allowedDomains': ['none']}}
    if api_probe_path is None:
        manifest['enablePrivatePluginApi'] = True
    if plugin_id:
        manifest['id'] = plugin_id
    save(output / 'manifest.json', manifest)
    return {'discovery_plugin': str(output / 'manifest.json'), 'allowed_page_ids': pages}


def _accepted_import_sha256(recovery, report_path, report_bytes):
    transaction = {key: recovery[key] for key in sorted(recovery)
                   if key not in {'state', 'accepted_import_sha256'}}
    evidence = [transaction, str(report_path), hashlib.sha256(report_bytes).hexdigest()]
    return hashlib.sha256(_encode(evidence)).hexdigest()


def _recoverable_import_report(recovery, report_path):
    with root_directory(report_path.parent) as directory:
        raw, _ = read_file(directory, report_path.name, missing=True)
    if raw is None:
        raise ValueError('accepted import report is missing')
    acceptance = recovery['accepted_import_sha256']
    if _accepted_import_sha256(recovery, report_path, raw) == acceptance:
        return raw
    if hashlib.sha256(raw).hexdigest() == recovery.get('import_report_sha256'):
        applied = _encode({**json.loads(raw), 'applied': True})
        if _accepted_import_sha256(recovery, report_path, applied) == acceptance:
            return applied
    raise ValueError('import report differs from accepted import evidence')


def recover_projection(journal_path):
    recovery = read(journal_path)
    graph_path, web_module = Path(recovery['graph_path']), Path(recovery['web_module'])
    if graph_path.resolve() == web_module.resolve():
        raise ValueError('web module must not overwrite graph')
    projection = Path(recovery['projection_path']).read_bytes()
    if hashlib.sha256(projection).hexdigest() != recovery['projection_sha256']:
        raise ValueError('staged web projection hash mismatch')
    if 'web_before_sha256' not in recovery:
        original = read_web_module(Path(journal_path).with_name('web.before.mjs'))
        recovery['web_before_sha256'] = None if original is None else hashlib.sha256(original).hexdigest()
    report_path = Path(journal_path).resolve().with_name('import-report.json')
    report_bytes = (_recoverable_import_report(recovery, report_path)
                    if 'accepted_import_sha256' in recovery else None)
    recover_web_module(graph_path, web_module, graph_sha256=recovery['after_sha256'],
                       before_web_sha256=recovery['web_before_sha256'], projection=projection)
    if report_bytes is not None:
        try:
            with root_directory(report_path.parent, write=True) as directory:
                result = publish(directory, report_path.name, report_bytes, recovery['import_report_sha256'],
                                 write=True, temporary_prefix='.import-recovery-')
        except PublishConflict as error:
            raise ValueError(f'import report changed; review the retained file at {report_path.parent / error.recovery_path}') from error
        if result['status'] == 'conflict':
            raise ValueError(f"import report changed: {result['reason']}")
    if recovery['state'] != 'complete':
        recovery['state'] = 'complete'
        save(journal_path, recovery)
    return {'recovered': True, 'graph_sha256': recovery['after_sha256'], 'pairing_advanced': False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('export', 'pair', 'import', 'status'):
        p = sub.add_parser(command)
        p.add_argument('--graph', required=True)
        if command in ('export', 'import', 'status'):
            p.add_argument('--pairing')
        if command in ('pair', 'import', 'status'):
            p.add_argument('--readback', required=command != 'status')
        if command != 'status':
            p.add_argument('--out', required=True)
        if command in ('export', 'import', 'pair'):
            p.add_argument('--web-module', required=command != 'pair')
        if command == 'pair':
            p.add_argument('--plan')
            p.add_argument('--web-proof')
        if command == 'export':
            p.add_argument('--native-readback')
            p.add_argument('--plugin-id')
            p.add_argument('--adopt', action='store_true', help='Explicitly create or extend scoped graph tokens; existing systems require their previous pairing')
            p.add_argument('--import-report', help='Applied component node-edit report authorizing repairs for this exact native readback')
        if command == 'import':
            p.add_argument('--apply', action='store_true')
            p.add_argument('--node-edit-scope', choices=['component'], help='Promote consistent mapped main/instance edits to shared component tokens; unmapped fields are reported, per-instance variants are unsupported')
    discovery_parser = sub.add_parser('discover')
    discovery_parser.add_argument('--file-key', required=True)
    discovery_parser.add_argument('--page-id', required=True)
    discovery_parser.add_argument('--include-page-id', action='append', default=[])
    discovery_parser.add_argument('--api-probe', help=('Prepared bounded selection JSON. Create it with '
        '`python3 tools/native_api_probe.py prepare --selection SELECTION.json --file-key KEY --page-id PAGE '
        '--candidate-offset 0 --out probe-selection.json`; prepare later batches at offsets 16, 32, ... '
        'with `--previous-readback` from the last saved readback. Submit it through the registered workspace: '
        '`python3 tools/figma_workspace.py prepare --workspace WORKSPACE --key probe-0 --title "API probe 0" '
        '--kind discover -- --file-key KEY --page-id PAGE --api-probe probe-selection.json`. Reads only '
        'explicit nodes and unresolved safe properties.'))
    discovery_parser.add_argument('--read-measure', choices=['timing', 'getter-counts'],
        help='Benchmark-only task: wrap the full reader with a clock (timing) or a Proxy call counter (getter-counts)')
    discovery_parser.add_argument('--plugin-id')
    discovery_parser.add_argument('--out', required=True)
    recovery_parser = sub.add_parser('recover')
    recovery_parser.add_argument('--recovery', required=True)
    for command in ('probe', 'combine-web'):
        p = sub.add_parser(command)
        p.add_argument('--graph', required=True)
        p.add_argument('--out', required=True)
        if command == 'probe':
            p.add_argument('--component', action='append')
        else:
            p.add_argument('--proof', action='append', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'discover':
            print(json.dumps(discovery_bundle(args.file_key, args.page_id, args.include_page_id, args.out,
                                              args.plugin_id, args.api_probe, args.read_measure)))
            return 0
        if args.command == 'recover':
            print(json.dumps(recover_projection(args.recovery)))
            return 0
        graph = load_graph(args.graph)
        if args.command in ('probe', 'combine-web'):
            output = Path(args.out)
            value = web_probe(graph, args.component) if args.command == 'probe' else _encode(combine_web_proofs(graph, args.proof)).decode('utf-8')
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open('x', encoding='utf-8') as stream:
                stream.write(value)
            print(json.dumps({'output': str(output), 'kind': 'read-only-probe' if args.command == 'probe' else 'verified-supplied-composite'}))
            return 0
        pairing = read(args.pairing) if getattr(args, 'pairing', None) else None
        if args.command == 'export':
            if not args.native_readback and not pairing:
                raise ValueError('provide --native-readback or --pairing')
            result = export_bundle(args.graph, args.out, args.web_module,
                read(args.native_readback) if args.native_readback else None, pairing, args.plugin_id, args.adopt, read(args.import_report) if args.import_report else None)
        elif args.command == 'pair':
            data = read(args.readback)
            if data.get('schema') != schema_ids.ID['graphTokenReadback']:
                raise ValueError('pair requires actual focused native getter readback')
            # Recover exact plan topology from full native baseline or prior export alongside readback.
            plan_path = Path(args.plan) if args.plan else Path(args.readback).parent / 'native-plan.json'
            if not plan_path.exists():
                raise ValueError('pair requires native-plan.json beside readback')
            plan = read(plan_path)
            if plan['graph_sha256'] != graph.source_sha256:
                raise ValueError('stale graph: export again before pairing')
            marker = data.get('baseline')
            if not isinstance(marker, dict) or marker.get('graph_sha256') != graph.source_sha256 or marker.get('page_id') != plan['page_id'] or marker.get('collection_id') != plan['collection_id']:
                raise ValueError('pair requires actual applied native graph marker')
            result = receipt(graph, plan, data)
            has_web = any(component.get('web', {}).get('selector') for component in graph['design_system']['components'].values())
            if has_web and (not args.web_module or not args.web_proof):
                raise ValueError('web components require --web-module and actual --web-proof')
            if args.web_proof:
                proof = parse_web_proof(Path(args.web_proof).read_bytes())
                verify_web_proof(graph, proof)
                result['web_proof'] = proof
            if args.web_module:
                expected_web = web_module_source(resolve_design_system(graph)).encode('utf-8')
                actual_web = Path(args.web_module).read_bytes()
                if expected_web != actual_web:
                    raise ValueError('generated web module differs from graph')
                result['web_module_sha256'] = hashlib.sha256(actual_web).hexdigest()
            protected = {Path(args.graph).resolve(), Path(args.readback).resolve(), plan_path.resolve()}
            protected.update(Path(path).resolve() for path in (args.web_module, args.web_proof) if path)
            if Path(args.out).resolve() in protected:
                raise ValueError('pairing receipt must not overwrite graph or evidence')
            save(args.out, result)
            result = {'graph_sha256': result['graph_sha256'], 'pairing': args.out, 'web_artifact_verified': bool(args.web_module)}
        elif args.command == 'import':
            if pairing is None:
                raise ValueError('--pairing required')
            result = import_values(args.graph, pairing, read(args.readback), args.web_module, args.out, args.apply, args.node_edit_scope)
        else:
            result = {'graph_sha256': graph.source_sha256, 'paired': pairing is not None}
            if pairing:
                resolved = check_pairing(graph, pairing)
                result['graph_matches_pairing'] = graph.source_sha256 == pairing['graph_sha256']
                if args.readback:
                    observed, _ = verify_readback(pairing['plan'], normalize(read(args.readback), pairing['plan']), identities=pairing['consumer_ids'])
                    result['native_matches_graph'] = (
                        set(observed) == set(resolved['tokens'])
                        and all(same_value(observed[k], resolved['tokens'][k]) for k in resolved['tokens'])
                    )
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (ValueError, KeyError, OSError, RuntimeError, TypeError, OverflowError) as error:
        print(f'graph_sync: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
