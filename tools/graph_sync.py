#!/usr/bin/env python3
"""Finite, scoped graph/native token exchange. Readbacks are evidence, not authority."""
import argparse
from collections import defaultdict
import schema_ids
import copy
from functools import cached_property
import hashlib
import json
import math
import re
import secrets
from pathlib import Path
import sys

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

from graph_sync_import import (
    IMPORT_REPORT_SCHEMA,
    _COMPONENT_FIELD_TYPES,
    _CTRL_CHAR_RE,
    _INSTANCE_SWAP_RE,
    _SECRET_FIELD_RE,
    _accepted_import_sha256,
    _recoverable_import_report,
    _validate_component_field_value,
    affected_component_scope,
    check_pairing,
    commit_component_fields,
    component_node_edits,
    import_values,
    merge_roots,
    normalize,
    receipt,
    recover_projection,
    sync_selected_component_fields,
    verify_native_marker,
    verify_readback,
)
from graph_sync_web_emit import (
    _flat_identity,
    _json_string,
    _render_graph_panel,
    _sha256,
    combine_web_proofs,
    export_bundle,
    graph_panel,
    parse_web_proof,
    selection_manifest,
    web_component_scope,
    web_observation_time,
    web_probe,
    verify_web_proof,
)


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


_NATIVE_NAMESPACE_RE = re.compile(r'ssot/[A-Za-z0-9][A-Za-z0-9_-]*')
_NATIVE_TOKEN_NAME_RE = re.compile(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*')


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
