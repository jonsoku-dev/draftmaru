"""Native handoff contracts, plugin bundle compilation, and readback inspection."""
import copy
import hashlib
import json
from pathlib import Path
import re
import sys

from plugin_panel import panel_messages
from specification_contract import spec_label_prelude
import local_endpoint
import schema_ids


def _facade():
    mod = sys.modules.get('figma_bridge')
    if mod is not None:
        return mod
    main = sys.modules.get('__main__')
    if main is not None and getattr(main, '__file__', None):
        if Path(main.__file__).resolve().name == 'figma_bridge.py':
            return main
    import figma_bridge as mod
    return mod


def handoff_contract(data):
    """Derive required native notes from the reviewed model, never plugin stamps."""
    notes = {}
    for screen in data['screens']:
        trace = ', '.join(map(str, screen.get('trace', []))) or 'none declared'
        notes[screen['id']] = (f"Screen {screen['id']}: {screen['title']}. Trace: {trace}. " + screen.get('annotation', '')).strip()
        for index, element in enumerate(screen['elements']):
            if element['kind'] != 'component' and not element.get('action_id') and not element.get('target_screen'):
                continue
            identity = element.get('id', f"{screen['id']}/element:{index}")
            props = data['components'][element['component']]['variants'][element['variant']] if element['kind'] == 'component' else {}
            notes[identity] = (f"Control {identity}: {element['text']}. Trace: {trace}. "
                               f"Action: {element.get('action_id') or 'none declared'}. Target: {element.get('target_screen') or 'none declared'}. "
                               f"States: {json.dumps(element.get('states', element.get('state', element.get('variant', 'none declared'))), ensure_ascii=True, sort_keys=True)}. "
                               f"Component: {element.get('component', 'none')}/{element.get('variant', 'none')}. "
                               f"Tokens: {json.dumps(props, sort_keys=True)}. " + element.get('annotation', '')).strip()
    return {'version': 1, 'required_annotations': notes, 'requires_component_usage': True,
            'requires_variable_bindings': True, 'status': 'pending_native_handoff'}

def expected_handoff(data):
    """Compile the reviewed semantic model to the shared native evidence contract."""
    screens = []
    numeric = {'radius': ['topLeftRadius', 'topRightRadius', 'bottomLeftRadius', 'bottomRightRadius'],
               'cornerRadius': ['topLeftRadius', 'topRightRadius', 'bottomLeftRadius', 'bottomRightRadius'],
               'border-radius': ['topLeftRadius', 'topRightRadius', 'bottomLeftRadius', 'bottomRightRadius'],
               'padding': ['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft'],
               'padding-inline': ['paddingLeft', 'paddingRight'], 'padding-block': ['paddingTop', 'paddingBottom'],
               'gap': ['itemSpacing'], 'row-gap': ['gridRowGap'], 'column-gap': ['gridColumnGap'],
               'counter-gap': ['counterAxisSpacing'],
               'min-width': ['minWidth'], 'max-width': ['maxWidth'],
               'min-height': ['minHeight'], 'max-height': ['maxHeight']}
    for screen in data['screens']:
        controls = []
        for index, element in enumerate(screen['elements']):
            if element['kind'] != 'component' and not element.get('action_id') and not element.get('target_screen'):
                continue
            identity = element.get('id', f"{screen['id']}/element:{index}")
            action = element.get('action_id') or element.get('target_screen')
            control = {'key': identity, 'static': not bool(action), 'token_bindings': []}
            if element.get('target_screen'):
                control['target_screen'] = element['target_screen']
            if element.get('static_annotation'):
                control['static_annotation'] = element['static_annotation']
            if action:
                states = element.get('states', element.get('state', element.get('variant')))
                control.update(action=action, states=states if isinstance(states, list) else [states] if states else [])
            if element['kind'] == 'component':
                control['component_key'] = f"component:{element['component']}/{element['variant']}"
                final_bindings = {}
                for prop, path in data['components'][element['component']]['variants'][element['variant']].items():
                    fields, label = [], False
                    kind, value = _facade().variable_value(data['tokens'][path])
                    if prop in ('background', 'color', 'borderColor', 'border-color') and kind == 'COLOR':
                        fields = ['strokes.0.color' if prop in ('borderColor', 'border-color') else 'fills.0.color']
                        label = prop == 'color'
                    elif prop in numeric and kind == 'FLOAT' and value >= 0:
                        fields = numeric[prop]
                    elif prop in ('fontSize', 'font-size') and kind == 'FLOAT' and value > 0:
                        fields, label = ['fontSize'], True
                    elif prop == 'font-family' and data['tokens'][path]['type'] == 'fontFamily':
                        fields, label = ['fontFamily'], True
                    if not fields:
                        raise ValueError(f'Native component property {prop} needs a compatible token type, not {kind} {path}')
                    for field in fields:
                        binding = {'property': field, 'variable': path.replace('.', '/')}
                        if label:
                            binding['node_key'] = identity + '/label'
                        final_bindings[(binding.get('node_key', identity), field)] = binding
                control['token_bindings'] = list(final_bindings.values())
            controls.append(control)
        screens.append({'key': screen['id'], 'static': not any(not control['static'] for control in controls), 'controls': controls})
    return {'schema': schema_ids.ID['nativeHandoff'], 'collection_key': 'token-collection',
            'variables': [{'name': path.replace('.', '/'), 'resolved_type': _facade().variable_value(token)[0]} for path, token in data['tokens'].items()],
            'screens': screens}


def first_mode_values(data):
    """Native token values of the first mode, which every new layer shows. Empty with less than two modes."""
    modes = data.get('token_modes') or []
    return {path: _facade()._expected_mode_contract(path, modes[0], data['tokens'])[1] for path in data['tokens']} if len(modes) > 1 else {}


# States that code.js accepts next to the canonical states of a family.
IMPORT_STATES = {'field': {'focus'}, 'checkbox': {'focus', 'error'}, 'radio': {'focus', 'error'}, 'table-row': {'disabled', 'hover'}}


def refuse_unimportable_declarations(components):
    """Refuse here what validateDeclaredComponentProperties in code.js would refuse only in Figma."""
    for name, component in components.items():
        family, properties = component.get('family'), component.get('properties', {}).values()
        targets = component.get('swap_targets')
        if targets == []:
            raise ValueError(f'swap_targets of {name} is empty. Name local components, or remove it')
        if family == 'table-row' and component.get('layout') != 'HORIZONTAL':
            raise ValueError(f'Component family table-row requires HORIZONTAL layout: {name}')
        if family:
            allowed = IMPORT_STATES.get(family, set()) | set(_facade().CANONICAL_COMPONENT_FAMILIES[family]['canonical_states'])
            for state in component.get('variant_axes', {}).get('state', []):
                if state not in allowed:
                    raise ValueError(f'Component family {family} has no state {state}: {name}. Use ' + ', '.join(sorted(allowed)))
        visible = {'label', *(prop['target'] for prop in properties if prop['type'] != 'BOOLEAN'), *(['field-help'] if family == 'field' else [])}
        for prop in properties:
            if prop['type'] == 'BOOLEAN' and prop['target'] not in visible:
                raise ValueError(f"BOOLEAN target {prop['target']} of {name} has no layer. Use " + ', '.join(sorted(visible)))
            if prop['type'] == 'INSTANCE_SWAP' and family == 'table-row':
                own = prop.get('allowed_components', targets) or []
                for target in own if targets is None else set(own) & set(targets):
                    if components[target].get('family', 'table-cell') != 'table-cell':
                        raise ValueError(f'A table-row can swap in only the table-cell family: {name} allows {target}')


def refuse_mixed_fonts(data, roles, base, shown):
    """code.js makes one text style for each size role, and its own texts use every one of them in the first font family."""
    families = {path: shown.get(path, token['value']) for path, token in data['tokens'].items() if token['type'] == 'fontFamily'}
    first = next(iter(families.values()), 'Inter')
    styled = {base, *(role['token'] for role in roles if role.get('styleName'))}
    for role in roles:
        if role['kind'] == 'typography' and role['native_type'] == 'STRING' and role['native_value'] != first:
            raise ValueError(f"Font family role {role['name']} uses {role['native_value']}, but other texts of size {base} use {first}. Leave out this role")
    for name, definition in data['components'].items():
        for variant, props in definition['variants'].items():
            size = (props.get('font-size') or props.get('fontSize') or base).replace('.', '/')
            family = families[props['font-family']] if 'font-family' in props else first
            if size in styled and family != first:
                raise ValueError(f'{name}/{variant} uses {family} with font size {size}, but other texts of that size use {first}. '
                                 'Give it a font size token that is not a foundation role')


def production_contract(data, graph, *, readable=False, source_graph_sha256=None):
    """Project selected graph meaning onto actual compiler-supported semantic targets."""
    from annotation_contract import derive_notes
    from design_foundations import derive_foundations, validate_foundations
    notes = derive_notes(graph)
    supported_props = {
        'background', 'color', 'borderColor', 'border-color', 'radius', 'cornerRadius', 'border-radius',
        'padding', 'padding-inline', 'padding-block', 'gap', 'row-gap', 'column-gap', 'counter-gap',
        'min-width', 'max-width', 'min-height', 'max-height',
        'fontSize', 'font-size', 'font-family',
    }
    refuse_unimportable_declarations(data['components'])
    for definition in data['components'].values():
        for props in definition['variants'].values():
            if set(props) - supported_props:
                raise ValueError('Unsupported reviewed native component properties: ' + ', '.join(sorted(set(props) - supported_props)))
            for spellings in (('fontSize', 'font-size'), ('borderColor', 'border-color')):
                if all(name in props for name in spellings):
                    raise ValueError('Set only one spelling of a native component property: ' + ' / '.join(spellings))
    plan = copy.deepcopy(derive_foundations(graph))
    report = validate_foundations(None, plan, stage='plan')
    if not report['ok']:
        raise ValueError('Selected graph foundations invalid: ' + json.dumps(report['failures']))
    graph_screens = {n['id'] for n in graph['nodes'] if n.get('type') == 'screen'}
    if {s['id'] for s in data['screens']} != graph_screens:
        raise ValueError('Resolved screens differ from selected canonical graph')
    note_map = {n['target_id']: n for n in notes}
    for screen in data['screens']:
        for index, element in enumerate(screen['elements']):
            if not element.get('action_id') and not element.get('target_screen'):
                continue
            identity = element.get('id', f"{screen['id']}/element:{index}")
            note = note_map.get(identity)
            if not note or element.get('action_id') and note.get('action') != element['action_id']:
                raise ValueError('Resolved control/action differs from selected canonical graph: ' + identity)
            element['action_id'] = note['action']
            supplied = element.get('states', [])
            if supplied and supplied != note['functional_states']:
                raise ValueError('Resolved functional states differ from selected canonical graph: ' + identity)
            element['states'] = note['functional_states']
    token_paths = {path.replace('.', '/'): path for path in data['tokens']}
    shown = first_mode_values(data)
    for role in plan['roles']:
        token = role['token'].replace('.', '/')
        if token not in token_paths:
            raise ValueError('Selected native role token missing from resolved design: ' + token)
        kind, value = _facade().variable_value(data['tokens'][token_paths[token]])
        expected_type = (role.get('native') or {}).get('type', 'COLOR' if role['kind'] == 'color' else 'FLOAT')
        if kind != expected_type or kind == 'FLOAT' and (value <= 0 if role['kind'] == 'typography' else value < 0) or kind == 'STRING' and (role['kind'] != 'typography' or not value.strip()):
            raise ValueError('Selected role has unsupported native value/type: ' + token)
        planned = (role.get('native') or {}).get('value', role.get('native_value', role.get('value')))
        if isinstance(planned, str) and kind != 'STRING':
            planned_kind = 'dimension' if re.fullmatch(r'(?:0|[0-9]+(?:\.[0-9]+)?)(?:px|rem)', planned) else data['tokens'][token_paths[token]]['type']
            try:
                _, planned = _facade().variable_value({'type': planned_kind, 'value': planned})
            except ValueError as exc:
                raise ValueError('Selected role requires an exact supported native value: ' + token) from exc
        if not _facade().same_variable_value(kind, value, planned):
            raise ValueError('Resolved token differs from selected canonical role value: ' + token)
        alias = data['tokens'][token_paths[token]].get('alias')
        if role.get('alias') and role['alias'].replace('.', '/') != (alias or '').replace('.', '/'):
            raise ValueError('Selected semantic alias differs from resolved design: ' + token)
        role.update(token=token, native_value=shown.get(token_paths[token], value), native_type=kind)
        if role.get('alias'):
            role['alias'] = role['alias'].replace('.', '/')
        if role['kind'] == 'typography' and kind == 'FLOAT':
            role['styleName'] = token
    base_type = next((role for role in plan['roles'] if role['kind'] == 'typography' and role['native_type'] == 'FLOAT'), None)
    base_space = next((role for role in plan['roles'] if role['kind'] == 'spacing' and role['native_value'] > 0), None)
    used_properties = [props for screen in data['screens'] for element in screen['elements'] if element['kind'] == 'component'
                       for props in [data['components'][element['component']]['variants'][element['variant']]]]
    def auxiliary(properties, purpose):
        for props in used_properties:
            for prop, path in props.items():
                if prop in properties:
                    scalar_type, scalar = _facade().variable_value(data['tokens'][path])
                    scalar = shown.get(path, scalar)
                    if scalar_type == 'FLOAT' and scalar > 0:
                        return {'token': path.replace('.', '/'), 'native_value': scalar}
        raise ValueError('Actual used positive numeric source ' + purpose + ' token required for native documentation')
    auxiliary_type = base_type or auxiliary({'fontSize', 'font-size'}, 'font-size')
    auxiliary_space = base_space or auxiliary({'padding', 'padding-inline', 'padding-block', 'gap', 'row-gap', 'column-gap', 'counter-gap'}, 'spacing')
    refuse_mixed_fonts(data, plan['roles'], auxiliary_type['token'], shown)
    base_ink = next((role for role in plan['roles'] if role['kind'] == 'color' and re.search(r'text|ink|foreground', role['name'] + role['token'], re.I)), next(role for role in plan['roles'] if role['kind'] == 'color'))
    for role in plan['roles']:
        consumers = []
        def add(key, field):
            item = {'key': key, 'field': field}
            if item not in consumers:
                consumers.append(item)
        for screen in data['screens']:
            if role is base_space:
                add(screen['id'], 'paddingTop')
            for index, element in enumerate(screen['elements']):
                identity = element.get('id', f"{screen['id']}/element:{index}")
                props = data['components'][element['component']]['variants'][element['variant']] if element['kind'] == 'component' else {}
                label = identity + '/label' if element['kind'] == 'component' else identity
                if role is base_type and not any(p in props for p in ('fontSize', 'font-size')):
                    add(label, 'fontSize')
                if role is base_ink and 'color' not in props:
                    add(label, 'fills')
                final_padding = {}
                for prop, path in props.items():
                    for field in {'padding':['paddingTop','paddingRight','paddingBottom','paddingLeft'], 'padding-inline':['paddingLeft','paddingRight'], 'padding-block':['paddingTop','paddingBottom'], 'gap':['itemSpacing']}.get(prop, []):
                        final_padding[field] = path
                if role is base_space and element['kind'] == 'component' and 'paddingTop' not in final_padding:
                    add(identity, 'paddingTop')
                for prop, path in props.items():
                    if path.replace('.', '/') != role['token']:
                        continue
                    if prop in ('padding', 'padding-inline', 'padding-block', 'gap'):
                        if role['kind'] == 'spacing':
                            for field, final_path in final_padding.items():
                                if final_path == path:
                                    add(identity, field)
                        continue
                    field = {'background':'fills','color':'fills','borderColor':'strokes','border-color':'strokes',
                             'fontSize':'fontSize','font-size':'fontSize','font-family':'fontFamily','padding':'paddingTop','gap':'itemSpacing',
                             'row-gap':'gridRowGap','column-gap':'gridColumnGap','counter-gap':'counterAxisSpacing',
                             'min-width':'minWidth','max-width':'maxWidth','min-height':'minHeight','max-height':'maxHeight',
                             'radius':'cornerRadius','cornerRadius':'cornerRadius','border-radius':'cornerRadius'}.get(prop)
                    supported = {
                        'color': {'fills', 'strokes'},
                        'typography': {'fontFamily'} if role['native_type'] == 'STRING' else {'fontSize'},
                        'spacing': {'paddingTop', 'itemSpacing', 'gridRowGap', 'gridColumnGap', 'counterAxisSpacing', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight'},
                        'sizing': {'minWidth', 'maxWidth', 'minHeight', 'maxHeight'},
                        'radius': {'cornerRadius'},
                    }
                    if field in supported.get(role['kind'], set()):
                        add(label if prop in ('color','fontSize','font-size','font-family') else identity, field)
        if not consumers:
            raise ValueError('Selected foundation role has no actual production-screen consumer: ' + role['token'])
        role['bindings'] = consumers
    canonical_components = {n['id'] for n in graph['nodes'] if n.get('type') == 'component'}
    for sample_index, sample in enumerate(plan['palette']['samples']):
        component, variant = sample['component'], sample['variant']
        if component not in canonical_components or variant not in data['components'].get(component, {}).get('variants', {}):
            raise ValueError('Selected palette component/variant is not authorable: ' + component + '/' + variant)
        interactive = any(e.get('component') == component and (e.get('action_id') or e.get('target_screen')) for screen in data['screens'] for e in screen['elements'])
        if interactive and (sample['action'] not in {n['id'] for n in graph['nodes'] if n.get('type') == 'action'} or sample['state'] not in {n['id'] for n in graph['nodes'] if n.get('type') == 'state'}):
            raise ValueError('Selected palette needs canonical action and functional state IDs')
        key = f'palette:{sample_index}:' + component + '/' + variant
        # code.js names one set per used axis: component-set:NAME, or component-set:NAME:AXIS when there are several.
        axis_of = {value: axis for axis, values in data['components'][component].get('variant_axes', {}).items() for value in values}
        used_axes = {axis_of.get(name, 'Variant') for name in data['components'][component]['variants']}
        set_key = 'component-set:' + component + (':' + axis_of.get(variant, 'Variant') if len(used_axes) > 1 else '')
        combination = data['components'][component].get('cartesian_axes', {}).get('map', {}).get(variant)
        if combination and not axis_of:
            # The set then has one property for each axis, not one with the variant ID.
            sample['variantValues'] = list(combination.values())
        sample.update(instanceKey=key, mainComponentKey='component:' + component + '/' + variant,
                      componentSetKey=set_key, labelKey=key + '/label', documentationKey=key + '/documentation')
    if set(data['components']) != {sample['component'] for sample in plan['palette']['samples']}:
        raise ValueError('Every resolved component requires selected discoverable palette coverage')
    plan['palette']['libraryKey'] = 'foundation-palette'
    required = {note['target_id']: '\n'.join([str(note[key]) for key in ('purpose', 'behavior', 'precondition', 'result', 'failure', 'design_choice', 'journey', 'first_action', 'action', 'visual_variant') if note.get(key)] + note.get('functional_states', [])) for note in notes}
    for screen in data['screens']:
        for index, element in enumerate(screen['elements']):
            if element['kind'] == 'component' and not element.get('action_id') and not element.get('target_screen'):
                identity = element.get('id', f"{screen['id']}/element:{index}")
                sample = next(s for s in plan['palette']['samples'] if s['component'] == element['component'])
                required[identity] = 'Use: ' + '; '.join(sample['useCases']) + '\n' + required[screen['id']]
                element['static_annotation'] = required[identity]
    result = {'roles': plan['roles'], 'auxiliary_type': auxiliary_type, 'auxiliary_space': auxiliary_space, 'samples': plan['palette']['samples'], 'expected': plan,
              'required_annotations': required, 'annotation_contract': {'mode': 'strict-creation', 'product_graph': graph, 'notes': notes}}
    if readable:
        from specification_contract import derive_specifications
        specs = derive_specifications(graph, source_graph_sha256=source_graph_sha256)
        if any(spec['trace']['status'] != 'complete' for spec in specs):
            raise ValueError('Readable specifications need canonical requirement, acceptance and test links before native preparation')
        result['specifications'] = {spec['target_id']: spec for spec in specs}
        if len(result['specifications']) != len(specs):
            raise ValueError('Ambiguous readable specification target IDs')
        result['annotation_contract']['specifications'] = {spec['id']: spec for spec in specs}
    return result


def compile_plugin(source, reviewed_sha256, out, plugin_id=None, *, local_sync=None, selection_path=None,
                   draft_only=False, product_graph=None, technical_existing=False, batch_path=None, asset_receipts=None):
    sys.path.insert(0, str(_facade().ROOT / 'tools'))
    from plugin_panel import render_panel
    from design_directions import require_selected, guard_production, pin, current
    from workflow import Event
    from embedded_assets import embedded_asset_warnings
    selected, graph, admission = None, None, None
    if technical_existing:
        if not local_sync or not plugin_id or not isinstance(local_sync.get('file_key'), str) or not local_sync['file_key'] or not local_endpoint.PAGE_ID_RE.fullmatch(str(local_sync.get('page_id', ''))):
            raise ValueError('Existing technical sync requires assigned plugin and exact native file/page pins')
    elif not draft_only:
        selected = require_selected(selection_path)
        if not product_graph or pin(product_graph)['sha256'] != selected['product_graph']['sha256']:
            raise ValueError('Production graph must match exact human-selected canonical product graph')
        admission = guard_production(selection_path, event=Event.HANDOFF_NATIVE, product_graph=product_graph,
                                     batch_path=batch_path, asset_receipts=asset_receipts)
        graph = _facade().read_json(current(selected['product_graph']))[1]
    raw, data = _facade().read_json(source)
    digest = hashlib.sha256(raw).hexdigest()
    if digest != reviewed_sha256:
        raise ValueError('Reviewed SHA256 does not match the exact input bytes; review this payload first')
    values = _facade().validate(data)
    if plugin_id is not None and not re.fullmatch(r'\d+', plugin_id):
        raise ValueError('plugin-id must be the numeric ID assigned by Figma')
    if draft_only:
        if local_sync or technical_existing:
            raise ValueError('Draft output cannot pair or write a live Figma document')
        out = Path(out)
        out.mkdir()
        (out / 'draft-preview.json').write_text(json.dumps({'design': data, 'native_verified': False, 'limitations': 'Planned only; no installable plugin, native authoring or live sync.'}, ensure_ascii=True, indent=2) + '\n')
        return {'output': str(out.resolve()), 'status': 'draft-only-no-native-authoring', 'figma_import_verified': False}
    readable = False
    if selected:
        review = json.loads(Path(selected['draft_path']).read_text())
        readable = review.get('mode') in ('direct', 'compare')
    foundation = _facade().production_contract(data, graph, readable=readable,
                                     source_graph_sha256=selected['product_graph']['sha256'] if selected else None) if graph else None
    native = _facade().handoff_contract(data)
    expected = _facade().expected_handoff(data)
    if foundation:
        native['required_annotations'] = foundation.pop('required_annotations')
        expected.update(mode='strict-creation', annotation_contract=foundation.pop('annotation_contract'), design_foundations=foundation['expected'],
                        required_annotations=native['required_annotations'])
        for screen in expected['screens']:
            for control in screen['controls']:
                if control.get('component_key') and not control['token_bindings']:
                    role = foundation['auxiliary_type']
                    control['token_bindings'].append({'node_key':control['key'] + '/label', 'property':'fontSize', 'variable':role['token']})
    if foundation:
        expected['design_note_board'] = {'required': True, 'key': 'design-note-board', 'entries': [
            {'key': key, 'target_key': key, 'label': label} for key, label in native['required_annotations'].items()]}
    specifications = foundation.pop('specifications', None) if foundation else None
    if specifications is not None:
        expected['annotation_presentation'] = 'metadata'
        expected['annotation_contract']['source_owner_hash'] = digest
        expected['design_note_board']['presentation'] = 'readable-specs'
        expected['design_note_board']['entries'] = [
            {'key': key, 'target_key': key, 'specification': spec,
             'label': spec['title'] + '\n' + spec['display_text']} for key, spec in specifications.items()]
    payload_tokens = copy.deepcopy(data['tokens'])
    for path, tok in payload_tokens.items():
        vbm = tok.get('values_by_mode')
        if isinstance(vbm, dict):
            owner_kind = values[path][0]
            converted_vbm = {}
            for mode_name, raw_mode_val in vbm.items():
                _, native_val = _facade()._native_mode_value(tok.get('type'), raw_mode_val, data['tokens'], owner_kind=owner_kind)
                converted_vbm[mode_name] = native_val
            tok['values_by_mode'] = converted_vbm
    payload_source = dict(data, tokens=payload_tokens)
    payload = dict(payload_source, source_sha256=digest, variable_values=values, first_mode_values=first_mode_values(data), native_handoff=native,
                   expected_native_handoff=expected, foundations=foundation,
                   technical_existing_only=technical_existing, selected_direction=selected, native_admission=admission)
    if specifications is not None:
        payload['specifications'] = specifications
    imported = panel_messages('import')
    locale = next((spec['locale'] for spec in (specifications or {}).values()), None)
    manifest = {'name': imported['import.bundleName'].get(locale, imported['import.bundleName']['en']), 'api': '1.0.0', 'editorType': ['figma'],
                'main': 'code.js', 'ui': 'ui.html', 'documentAccess': 'dynamic-page',
                'networkAccess': {'allowedDomains': ['none']}, 'enablePrivatePluginApi': True}
    if plugin_id:
        manifest['id'] = plugin_id
    prefix = ''
    if local_sync is not None:
        if (not plugin_id or not local_endpoint.origin_pattern('/sync').fullmatch(local_sync['url'])
                or not local_endpoint.origin_pattern('/').fullmatch(local_sync['preview_url'])):
            raise ValueError('Paired development plugin requires fixed loopback endpoints and an assigned plugin ID.')
        manifest['name'] = imported['import.pairedBundleName'].get(locale, imported['import.pairedBundleName']['ko'])
        manifest['enablePrivatePluginApi'] = True
        manifest['networkAccess']['devAllowedDomains'] = [local_sync['url'].removesuffix('/sync'), local_sync['preview_url'].rstrip('/')]
        prefix = 'const LOCAL_SYNC = ' + json.dumps(local_sync, ensure_ascii=True) + ';\n'
    payload_json = json.dumps(payload, ensure_ascii=True, allow_nan=False)
    runtime = spec_label_prelude() + f'var PX_PER_REM = {_facade().PX_PER_REM};\n'
    files = {'manifest.json': json.dumps(manifest, indent=2) + '\n',
             'reviewed-payload.json': json.dumps(payload, ensure_ascii=True, indent=2) + '\n',
             'expected-native-handoff.json': json.dumps(payload['expected_native_handoff'], ensure_ascii=True, indent=2) + '\n',
             'code.js': prefix + runtime + '\n'.join((_facade().ROOT / 'figma-bridge' / name).read_text() for name in ('native_style_token_helpers.js', 'semantic_tokens.js', 'foundation_palette.js', 'native_semantic_read.js', 'native_annotations.js', 'design_note_board.js')) + '\nconst PAYLOAD = ' + payload_json + ';\n' + (_facade().ROOT / 'figma-bridge/code.js').read_text(),
             'ui.html': render_panel((_facade().ROOT / 'figma-bridge/ui.html').read_text()),
             'README.md': (_facade().ROOT / 'figma-bridge/README.md').read_text()}
    out = Path(out)
    out.mkdir()  # A new directory is the output ownership boundary; never overwrite an existing build.
    for name, content in files.items():
        (out / name).write_text(content, encoding='utf-8')
    return {'output': str(out.resolve()), 'source_sha256': digest, 'screens': len(data['screens']),
            'variables': len(values), 'figma_import_verified': False, 'status': 'technical-existing-sync-only' if technical_existing else 'pending_native_handoff',
            'native_handoff_contract': str((out / 'expected-native-handoff.json').resolve()),
            'native_admission': admission, 'warnings': embedded_asset_warnings(payload_json),
            'manifest_identity': 'figma-assigned-id-supplied' if plugin_id else 'obtain-figma-id-before-import'}



def inspect_readback(path, source=None, expected_contract=None):
    _, data = _facade().read_json(path)
    if not isinstance(data, dict) or data.get('format') != schema_ids.ID['readback'] or not isinstance(data.get('pages'), list) or not isinstance(data.get('variables'), list):
        raise ValueError('Expected a Draftmaru readback JSON export')
    nodes, identities = [], []
    def visit(node):
        if not isinstance(node, dict):
            raise ValueError('Invalid readback node')
        nodes.append(node)
        if node.get('semantic_id'):
            identities.append(node['semantic_id'])
        for child in node.get('children', []):
            visit(child)
    for page in data['pages']:
        visit(page)
    native_ids = [node.get('id') for node in nodes]
    if any(not isinstance(identity, str) or not identity for identity in native_ids) or len(native_ids) != len(set(native_ids)):
        raise ValueError('Readback requires unique current native node IDs')
    node_ids = set(native_ids)
    if any(not isinstance(variable, dict) for variable in data['variables']):
        raise ValueError('Invalid readback variable')
    for node in nodes:
        reactions = node.get('reactions', [])
        if not isinstance(reactions, list) or any(not isinstance(reaction, dict) for reaction in reactions):
            raise ValueError('Invalid readback reaction')
        for reaction in reactions:
            actions = reaction.get('actions', [reaction.get('action')] if reaction.get('action') else [])
            if not isinstance(actions, list) or any(not isinstance(action, dict) for action in actions):
                raise ValueError('Invalid readback reaction')
    variable_ids = {variable.get('id') for variable in data['variables']}
    if None in variable_ids or len(variable_ids) != len(data['variables']):
        raise ValueError('Readback requires unique variable IDs')
    collections = data.get('collections', [])
    if not isinstance(collections, list) or any(not isinstance(collection, dict) or not isinstance(collection.get('id'), str) for collection in collections):
        raise ValueError('Readback collections require native IDs')
    if len({collection['id'] for collection in collections}) != len(collections):
        raise ValueError('Readback collection IDs must be unique')
    external_targets = []
    missing_variable_references = set()
    def variable_references(value):
        if isinstance(value, dict):
            if value.get('type') == 'VARIABLE_ALIAS' and value.get('id') not in variable_ids:
                missing_variable_references.add(str(value.get('id')))
            for child in value.values():
                variable_references(child)
        elif isinstance(value, list):
            for child in value:
                variable_references(child)
    for node in nodes:
        variable_references(node.get('boundVariables', {}))
        variable_references(node.get('fills', []))
        variable_references(node.get('strokes', []))
        for reaction in node.get('reactions', []):
            for action in reaction.get('actions', [reaction.get('action')] if reaction.get('action') else []):
                target = action.get('destinationId')
                if target and target not in node_ids:
                    external_targets.append(target)
    for variable in data['variables']:
        variable_references(variable.get('valuesByMode', {}))
    source_match = None
    origin_match = None
    import_checks = []
    missing_screens = []
    contract = _facade().read_json(expected_contract)[1] if expected_contract is not None else None
    if source:
        raw, expected = _facade().read_json(source)
        _facade().validate(expected)
        digest = hashlib.sha256(raw).hexdigest()
        collection_map = {collection['id']: collection for collection in data.get('collections', [])}
        variable_map = {variable['id']: variable for variable in data['variables']}
        sys.path.insert(0, str(_facade().ROOT / 'tools'))
        from native_handoff import evaluate
        selected_notes = contract.get('required_annotations') if isinstance(contract, dict) and contract.get('mode') == 'strict-creation' else None
        declarations = (contract or {}).get('annotation_contract', {}).get('specifications')
        specs = {value['target_id']: value for value in declarations.values()} if isinstance(declarations, dict) else None
        import_checks = [_facade().compare_import(page, expected, digest, variable_map, collection_map, selected_notes, specs, data.get('fileKey')) for page in data['pages']]
        generated = _facade().expected_handoff(expected)
        for page, check in zip(data['pages'], import_checks):
            if not check['origin_stamp_match']:
                continue
            selected = dict(data, pages=[page])
            native = evaluate(selected, contract if contract is not None else generated, page['id'])
            check['native_handoff'] = native
            if not native['passed']:
                check['status'] = _facade().comparison_status([check['status'], 'unsupported'])
                check['native_handoff_coverage'] = 'partial'
        matching = [check for check in import_checks if check['origin_stamp_match']]
        origin_match = bool(matching)
        source_match = bool(matching) and all(check['status'] == 'match' for check in matching)
        missing_screens = sorted({identity for check in matching for identity in check['missing_screens']})
    native_reports = [check['native_handoff'] for check in import_checks if 'native_handoff' in check]
    native_report = ({'status': 'passed' if all(item['passed'] for item in native_reports) else 'blocked',
                      'passed': all(item['passed'] for item in native_reports), 'page_reports': native_reports}
                     if native_reports else None)
    if expected_contract is not None:
        sys.path.insert(0, str(_facade().ROOT / 'tools'))
        from native_handoff import evaluate
        native_report = evaluate(data, contract)
        source_match = source_match is True and native_report['passed']
    return {'native_handoff': native_report, 'generated_expected_contract': _facade().expected_handoff(expected) if source else None, 'native_handoff_coverage': ('complete' if source_match else 'partial') if source else 'partial-historical-inspection',
            'pages': len(data['pages']), 'nodes': len(nodes), 'variables': len(data['variables']),
            'reactions': sum(len(node.get('reactions', [])) for node in nodes),
            'semantic_ids': identities, 'source_sha256': sorted({page.get('source_sha256', '') for page in data['pages']}),
            'matches_supplied_source': source_match, 'external_reaction_targets': sorted(set(external_targets)),
            'origin_stamp_match': origin_match, 'import_checks': import_checks,
            'current_compared_state': (_facade().comparison_status([check['status'] for check in import_checks if check['origin_stamp_match']])
                                       if origin_match else 'source-mismatch') if source else None,
            'comparison_scope': 'Required native annotations and actual main-component instance links; per-import token values/aliases in all exported collection modes, screen names, element text, native click navigation and supported component/instance variable bindings; arbitrary visual edits are not compared',
            'external_variable_references': sorted(missing_variable_references),
            'missing_screens': missing_screens,
            'evidence': 'Local inspection of supplied export; does not authenticate Figma origin'}
