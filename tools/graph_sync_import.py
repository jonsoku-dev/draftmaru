"""Native readback verification, pairing, component-field commits, import, and recovery."""
import copy
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile

from conditional_publish import PublishConflict, publish, read_file, root_directory
from graph_design_system import (
    load_graph, resolve_design_system, emit_web_module, read_web_module,
    recover_web_module, _encode,
    _is_valid_color, _number, _utf16_len, _validate_value, _validate_property,
    same_value,
)
import private_io
import runtime_limits
import schema_ids
import secret_patterns

IMPORT_REPORT_SCHEMA = 'figma-flow-graph-import-report-v1'


def _facade():
    mod = sys.modules.get('graph_sync')
    if mod is not None:
        return mod
    main = sys.modules.get('__main__')
    if main is not None and getattr(main, '__file__', None):
        if Path(main.__file__).resolve().name == 'graph_sync.py':
            return main
    import graph_sync as mod
    return mod


_COMPONENT_FIELD_TYPES = {'FLOAT', 'STRING', 'TEXT', 'BOOLEAN', 'COLOR', 'INSTANCE_SWAP'}
_CTRL_CHAR_RE = re.compile(r'[\x00-\x1f]')
_INSTANCE_SWAP_RE = re.compile(r'[A-Za-z0-9_.:/-]+')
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
            _facade()._validate_component_field_value(field_type, item['before'], field_name, allowed_swap)
            _facade()._validate_component_field_value(field_type, item['after'], field_name, allowed_swap)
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
        result = _facade().commit_component_fields(spec, entry['selection'], entry['observed'])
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
    resolved = _facade().update_graph_values(graph_path, updates, expected_sha256, web_module=web_module)
    return {
        'graph_sha256': resolved['graphSha256'],
        'results': committed,
        'token_updates': updates,
        'preserved_fields': preserved,
    }


def normalize(data, plan, *, _nodes=None):
    if not isinstance(data, dict):
        raise ValueError('invalid native readback')
    if data.get('schema') == schema_ids.ID['graphTokenReadback']:
        return data
    nodes = _nodes or _facade()._NativeNodes(data.get('nodes'))
    raw_variables = data['variables']
    if not isinstance(raw_variables, list) or any(not isinstance(v, dict) or not isinstance(v.get('id'), str) for v in raw_variables):
        raise ValueError('invalid native variables list')
    variables = {v['id']: v for v in raw_variables}
    collection = _facade().unique(data.get('collections'), plan['collection_id'], 'collection')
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
                targets = _facade().consumer_targets(node, descendants, field)
                for target in targets:
                    value, binding = _facade().native_property(target, field)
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
            _facade()._record_unique(by_key, row['key'], row)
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
            _facade()._record_unique(by_node, (row['id'], row['node_id']), row)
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
    plan = copy.deepcopy(_facade().bind_adopted_plan(plan, data))
    plan.pop('repair_bindings', None)
    resolved = resolve_design_system(graph)
    definitions = graph['design_system']['tokens']
    for field, value in graph['design_system'].get('native', {}).items():
        if field in ('file_key', 'page_id', 'collection_id') and plan.get(field) != value:
            raise ValueError('plan native scope differs from graph')
    _, native_names = _facade().token_native_names(graph)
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
    tokens, identities = _facade().verify_readback(plan, data, resolved['tokens'])
    return {'schema': _facade().RECEIPT, 'graph_sha256': resolved['graphSha256'], 'tokens': tokens,
            'primitive_roots': resolved['primitiveRoots'], 'plan': plan, 'consumer_ids': identities,
            'declarations': copy.deepcopy(graph['design_system']['components']),
            'native_scope': copy.deepcopy(graph['design_system'].get('native', {}))}


def check_pairing(graph, pairing):
    resolved = resolve_design_system(graph)
    if pairing.get('schema') != _facade().RECEIPT or pairing['primitive_roots'] != resolved['primitiveRoots']:
        raise ValueError('pairing token topology changed')
    declarations = graph['design_system']['components']
    _, native_names = _facade().token_native_names(graph)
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
    current = _facade().check_pairing(graph, pairing)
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
    resolved = _facade().check_pairing(graph, pairing)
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


def verify_native_marker(data, graph_sha256, required=True):
    marker = data.get('graphSSOT', data.get('baseline'))
    if data.get('graphSSOT') is not None and data.get('baseline') is not None and data['graphSSOT'] != data['baseline']:
        raise ValueError('conflicting native graph markers')
    if (required or marker is not None) and (not isinstance(marker, dict) or marker.get('graph_sha256') != graph_sha256):
        raise ValueError('native graph marker differs from pairing')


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
    _facade().check_pairing(graph, pairing)
    if node_edit_scope not in (None, 'component'):
        raise ValueError('only explicit component scope is supported for direct node edits')
    normalized = _facade().normalize(readback, pairing['plan'])
    observed, _ = _facade().verify_readback(pairing['plan'], normalized, identities=pairing['consumer_ids'], allow_node_edits=node_edit_scope == 'component')
    _facade().verify_native_marker(readback, pairing['graph_sha256'], required=readback.get('schema') in (
        schema_ids.ID['graphTokenReadback'], schema_ids.ID['graphNativeDiscovery']))
    repairs, unsupported = [], copy.deepcopy(normalized.get('unsupported_changes', []))
    if node_edit_scope == 'component':
        observed, repairs, unsupported = _facade().component_node_edits(graph, pairing, normalized, observed)
    updates = _facade().merge_roots(graph, pairing, observed)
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
    report = {'schema': IMPORT_REPORT_SCHEMA,
              'graph_sha256_before': graph.source_sha256, 'updates': updates, 'applied': False,
              'pairing_advanced': False, 'pairing_graph_sha256': pairing['graph_sha256'],
              'readback_sha256': hashlib.sha256(_encode(readback)).hexdigest(),
              'node_edit_scope': node_edit_scope, 'repair_bindings': repairs,
              'unsupported_changes': unsupported,
              'css_diff_proposals': css_proposals,
              'affected_components': _facade().affected_component_scope(graph, pairing, updates, repairs)}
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
            _facade().update_graph_values(staged_graph, updates, graph.source_sha256)
        report['graph_sha256_after'] = emit_web_module(staged_graph, staged_web)['graphSha256']
        _facade().save(report_path, report)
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
            _facade().save(journal_path, recovery)
            accepted_report = {**report, 'applied': True}

            def record_acceptance(graph_sha256):
                if graph_sha256 != recovery['after_sha256']:
                    raise ValueError('accepted graph differs from staged import')
                recovery['accepted_import_sha256'] = _facade()._accepted_import_sha256(
                    recovery, report_path, _encode(accepted_report))
                _facade().save(journal_path, recovery)

            try:
                _facade().update_graph_values(graph_path, updates, graph.source_sha256, web_module=web_module,
                                              expected_web_sha256=expected_web_sha256, on_graph_accepted=record_acceptance)
            except ValueError:
                raise
            except Exception as error:
                # The graph remains canonical; recover its projection without rolling back another writer.
                raise RuntimeError(f'publication failed; recover canonical files using {journal_path}') from error
            report = accepted_report
            _facade().save(report_path, report)
            _facade().save(journal_path, {**recovery, 'state': 'complete'})
    return report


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
    if _facade()._accepted_import_sha256(recovery, report_path, raw) == acceptance:
        return raw
    if hashlib.sha256(raw).hexdigest() == recovery.get('import_report_sha256'):
        applied = _encode({**json.loads(raw), 'applied': True})
        if _facade()._accepted_import_sha256(recovery, report_path, applied) == acceptance:
            return applied
    raise ValueError('import report differs from accepted import evidence')


def recover_projection(journal_path):
    recovery = _facade().read(journal_path)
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
    report_bytes = (_facade()._recoverable_import_report(recovery, report_path)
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
        _facade().save(journal_path, recovery)
    return {'recovered': True, 'graph_sha256': recovery['after_sha256'], 'pairing_advanced': False}
