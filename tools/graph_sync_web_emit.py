"""Web proof verification, selection manifest, panel rendering, and plugin bundle emission."""
from collections import defaultdict
import copy
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import secrets
import struct
import sys
from urllib.parse import urlsplit

from graph_design_system import (
    load_graph, resolve_design_system, emit_web_module, _encode,
    _validate_value, same_value, SUPPORTED_PROPERTY_TYPES,
)
import private_io
import schema_ids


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
    declarations = _facade().web_component_scope(graph, component_ids)
    if proof.get('schema') != 'figma-flow-graph-web-readback-v1' or proof.get('graph_sha256') != resolved['graphSha256']:
        raise ValueError('missing or stale actual web proof')
    if not isinstance(proof.get('url'), str) or not proof['url'] or not isinstance(proof.get('observed_at'), str) or not proof['observed_at']:
        raise ValueError('web proof URL and observation time required')
    if 'component_ids' in proof and (proof['component_ids'] is None or set(_facade().web_component_scope(graph, proof['component_ids'])) != set(declarations)):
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
        if proof['composition_protocol'] != _facade().WEB_COMPOSITION:
            raise ValueError('unsupported web proof composition protocol')
        sources = proof.get('sources')
        if not isinstance(sources, list) or not sources or any(not isinstance(source, dict) or not isinstance(source.get('path'), str) for source in sources):
            raise ValueError('web proof source provenance required')
        expected = _facade().combine_web_proofs(graph, [source['path'] for source in sources])
        if proof != expected:
            raise ValueError('web proof source provenance or evidence changed')
    return True


def web_probe(graph, component_ids=None):
    declarations = {key: {'selector': value['web']['selector'], 'properties': list(value['properties'])}
                    for key, value in _facade().web_component_scope(graph, component_ids).items()}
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
        proof = _facade().parse_web_proof(raw)
        if 'composition_protocol' in proof:
            raise ValueError('combine requires original actual web proof files')
        scope = proof.get('component_ids')
        _facade().verify_web_proof(graph, proof, scope)
        url = urlsplit(proof['url'])
        if url.scheme not in ('http', 'https') or not url.hostname:
            raise ValueError('actual web proof requires HTTP(S) URL')
        _facade().web_observation_time(proof['observed_at'])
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
                        'component_ids': list(_facade().web_component_scope(graph, scope))})
    latest = max(sources, key=lambda source: _facade().web_observation_time(source['observed_at']))
    result = {'schema': 'figma-flow-graph-web-readback-v1', 'graph_sha256': resolve_design_system(graph)['graphSha256'],
              'url': latest['url'], 'observed_at': latest['observed_at'], 'components': list(rows.values())}
    _facade().verify_web_proof(graph, result)
    result['sources'] = sources
    result['composition_protocol'] = _facade().WEB_COMPOSITION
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
    panel, _ = _facade()._render_graph_panel(mode, scope, plan, session)
    return panel


def _render_graph_panel(mode, scope, plan, session):
    manifest = None
    config = {'mode': mode, 'session': session or secrets.token_urlsafe(24), 'file_key': scope['file_key'], 'page_id': scope['page_id'],
              'plugin_version': _facade().read(Path(__file__).resolve().parents[1] / 'plugin.json')['version'],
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
        manifest = _facade().selection_manifest(plan)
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


def export_bundle(graph_path, out, web_module, baseline=None, pairing=None, plugin_id=None, adopt=False, import_report=None):
    graph = load_graph(graph_path)
    resolved = resolve_design_system(graph)
    if adopt:
        if baseline is None or import_report is not None:
            raise ValueError('adoption requires full native baseline without node import repair')
        plan = _facade().build_adoption_plan(graph, baseline, previous=pairing)
    elif pairing is None:
        if import_report is not None:
            raise ValueError('accepted node import requires pairing')
        plan = _facade().build_plan(graph, baseline)
    else:
        _facade().check_pairing(graph, pairing)
        plan = copy.deepcopy(pairing['plan'])
        plan.update(graph_sha256=resolved['graphSha256'], previous_graph_sha256=pairing['graph_sha256'], pairing=False)
        before = pairing['tokens']
        if import_report is not None and baseline is None:
            raise ValueError('accepted node import requires actual --native-readback')
        if baseline is not None:
            normalized = _facade().normalize(baseline, plan)
            before, _ = _facade().verify_readback(plan, normalized, identities=pairing['consumer_ids'], allow_node_edits=import_report is not None)
            if import_report is not None:
                if import_report.get('schema') != _facade().IMPORT_REPORT_SCHEMA or import_report.get('applied') is not True or import_report.get('node_edit_scope') != 'component' or import_report.get('graph_sha256_after') != resolved['graphSha256'] or import_report.get('pairing_graph_sha256') != pairing['graph_sha256'] or import_report.get('readback_sha256') != hashlib.sha256(_encode(baseline)).hexdigest():
                    raise ValueError('stale or unaccepted direct-node import report')
                effective, repairs, _ = _facade().component_node_edits(graph, pairing, normalized, before)
                if repairs != import_report.get('repair_bindings') or _facade().merge_roots(graph, pairing, effective):
                    raise ValueError('accepted direct-node repair differs from current graph')
                plan['repair_bindings'] = repairs
            _facade().verify_native_marker(baseline, pairing['graph_sha256'])
        for token in plan['tokens']:
            token.update(value=resolved['tokens'][token['key']], before=before[token['key']])
    output = Path(out)
    if output.is_symlink() or private_io.has_user_symlink_ancestor(output):
        raise ValueError('Sync output directory cannot use symbolic links')
    output.mkdir(parents=True, exist_ok=False)
    _facade().save(output / 'native-plan.json', plan)
    (output / 'web-probe.js').write_text(_facade().web_probe(graph), encoding='utf-8')
    session = secrets.token_urlsafe(24)
    panel, selection = _facade()._render_graph_panel('sync', plan, plan, session)
    (output / 'ui.html').write_text(panel, encoding='utf-8')
    bridge_dir = Path(__file__).resolve().parents[1] / 'figma-bridge'
    helpers = bridge_dir / 'native_style_token_helpers.js'
    bridge = bridge_dir / 'graph_token_sync.js'
    (output / 'code.js').write_text('const GRAPH_PANEL_SESSION = ' + json.dumps(session) + ';\nconst GRAPH_SYNC_PLAN = ' + json.dumps(plan) + ';\nconst GRAPH_SELECTION_MANIFEST = ' + json.dumps(selection) + ';\nvar GRAPH_SYNC_SCHEMA = ' + json.dumps(_facade().SCHEMA) + ';\n' + helpers.read_text(encoding='utf-8') + '\n' + bridge.read_text(encoding='utf-8'), encoding='utf-8')
    manifest = {'name': 'Graph canonical token sync', 'api': '1.0.0', 'main': 'code.js', 'ui': 'ui.html', 'editorType': ['figma'], 'documentAccess': 'dynamic-page', 'networkAccess': {'allowedDomains': ['none']}, 'enablePrivatePluginApi': True}
    if plugin_id:
        manifest['id'] = plugin_id
    _facade().save(output / 'manifest.json', manifest)
    emit_web_module(graph_path, web_module, expected_sha256=resolved['graphSha256'])
    return {'graph_sha256': resolved['graphSha256'], 'native_plan': str(output / 'native-plan.json')}


