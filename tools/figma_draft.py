#!/usr/bin/env python3
"""Prepare and verify exploratory Figma directions. Never selects or approves one."""
import argparse
import copy
import base64
from datetime import datetime, timezone
import hashlib
from html import escape
import json
import math
import os
from pathlib import Path
import re
import sys

TOOLS=Path(__file__).resolve().parent
if str(TOOLS) not in sys.path: sys.path.insert(0,str(TOOLS))
import schema_ids
import color_values
from graph_document import canonical_sha256, clone_json, decode_json
import local_endpoint
import native_schema
import private_io


def _lazy(name):
    value = globals().get(name)
    if value is None:
        return __getattr__(name)
    return value


from draft_bundle_compiler import (
    _attested_review_packet, _build_draft_receiver, prepare, read_review_renderer_sources,
    review_locale, review_page_name, review_plugin_code, review_renderer_hash,
    review_renderer_sources, review_text, review_thumbnails,
)
from draft_layout_checks import (
    BASE_LAYER, EFFECT_ALLOWED_KEYS, EFFECT_TYPES, FIGMA_IMAGE_SIDE_LIMIT, IMAGE_FITS,
    LAYER_FIELDS, LAYER_ROLES, _box_target, _check_native_raster, _container_targets, _finite,
    _native_authored_image_findings, _native_box, _native_control_fill_findings,
    _check_icon_proportions, _native_control_icon_findings, _native_effect_findings, _native_leading,
    _native_palette_label_findings, _native_pixels, _native_readback_nodes,
    _native_shadow_findings, _native_single_line_allocation_ceil,
    _native_single_line_height_ceil, _native_text_findings, _native_visibility_findings,
    _verify_complete_review, _verify_draft_flow_starts, _verify_static_product_button,
    check_control_icon, check_effects, check_layer, check_note, check_shadows, layout_errors,
    native_screen_findings,
)

def __getattr__(name):
    if name == 'design_directions':
        import design_directions as _mod
    elif name == 'design_quality':
        import design_quality as _mod
    elif name == 'annotation_contract':
        import annotation_contract as _mod
    elif name == 'report_css':
        from report_appearance import report_css as _mod
    elif name == 'embedded_asset_warnings':
        from embedded_assets import embedded_asset_warnings as _mod
    elif name == 'render_panel':
        from plugin_panel import render_panel as _mod
    elif name == 'SECTION_TITLES':
        from specification_contract import SECTION_TITLES as _mod
    elif name == 'spec_label_prelude':
        from specification_contract import spec_label_prelude as _mod
    elif name == 'audit_draft_foundations':
        from draft_foundation_audit import audit_draft_foundations as _mod
    elif name == 'foundation_bindings':
        from draft_token_plan import foundation_bindings as _mod
    elif name == 'HTTPServer':
        from http.server import HTTPServer as _mod
    elif name == 'BaseHTTPRequestHandler':
        from http.server import BaseHTTPRequestHandler as _mod
    elif name == 'DraftReceiver':
        _mod = _build_draft_receiver()
    else:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    globals()[name] = _mod
    return _mod

PLUGIN=TOOLS.parent
HELPERS=('native_style_token_helpers.js','semantic_tokens.js','native_annotations.js','native_semantic_read.js','foundation_palette.js','design_note_board.js')
REVIEW_CATALOG='locales/review.json'
PRIVATE=Path.home()/'Library/Application Support/Figma Flow/night-editions'


def sha(raw): return hashlib.sha256(raw).hexdigest()
def canonical_sha(value): return canonical_sha256(value, ensure_ascii=False)
def now(): return datetime.now(timezone.utc).isoformat()
def write_json(path,value): path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2))


def checked_review(manifest):
    directions = _lazy('design_directions')
    result=directions.validate_draft(Path(manifest),require_native_review=False)
    data=result['data']
    counts = (1,) if data.get('mode') == 'direct' else (2, 3)
    if data.get('scope')!='exploratory-only' or len(data['candidates']) not in counts:
        raise ValueError('Checked exploratory candidate count differs from the requested direction mode')
    for candidate in data['candidates']:
        for field in ('source','review','product_graph'):
            directions.current(candidate[field])
        for preview in candidate['previews']: directions.current(preview['file'])
    return data


MAX_REFERENCE_BASE64=16_000_000
MAX_REFERENCE_PIXELS=16_000_000
MAX_THUMBNAIL_BYTES=256_000
MAX_DRAFT_BODY_BYTES=25_000_000


def _hex_map(value):
    """Compare color roles by name and value; HEX letter case is not a different color."""
    return {k:v.lower()for k,v in value.items()}if isinstance(value,dict)and all(isinstance(v,str)for v in value.values())else value


PRODUCTION_SCHEMA = 'figma-flow-native-selected-production-v1'
PRODUCTION_READBACK = 'figma-flow-native-selected-production-readback-v1'


def _production_diff(before, after, path=()):
    if before == after:
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        return [change for key in sorted(set(before) | set(after))
                for change in _production_diff(before.get(key), after.get(key), (*path, key))]
    return [{'path': list(path), 'before': before, 'after': after}]


def _production_layer_map(candidate, entry_state=None):
    candidate = clone_json(candidate)
    candidate.pop('graph', None)
    if 'layouts' in candidate:
        if not entry_state or any(layout != candidate['state_layouts'][viewport][entry_state] for viewport,layout in candidate['layouts'].items()):
            raise ValueError('Entry layouts mirror must equal canonical state layout')
        candidate.pop('layouts')
    for layouts in candidate['state_layouts'].values():
        for layout in layouts.values():
            rows = layout['layers']
            if len({row['id'] for row in rows}) != len(rows):
                raise ValueError('Unique selected-production layer IDs required')
            layout['layers'] = {row['id']: row for row in rows}
    return candidate


def _observed_production_geometry(request, path, expected):
    """Check a declared subpixel correction against its pinned actual DOM observation."""
    try:
        record = request['measurements'][path[1] + '|' + path[2]]
        data = json.loads(_lazy('design_directions').current(record['source']).read_text())
        if data.get('viewport') != path[1] or data.get('state') not in path[2]:
            return False
        if len(path) == 6 and path[3] == 'layers':
            identity = record.get('layer_ids', {}).get(path[4], path[4])
            layers = data['layers'] + [{**row, 'id':row['id']+'-raster'} for row in data.get('svg_layers', [])]
            layer = next(row for row in layers if row['id'] == identity)
            actual = layer.get(path[5])
            return actual == expected or _finite(actual) and _finite(expected) and abs(actual-expected) <= .01
        if len(path) == 5 and path[3] == 'control_boxes':
            return data['control_boxes'][path[4]] == expected
        if len(path) == 4 and path[3] in ('width','height'):
            return data[path[3]] == expected
    except (KeyError, ValueError, OSError, StopIteration, TypeError):
        return False
    return False


def _selected_production_inputs(selected, reviewed, authored, layout_path, graph_path, request_path):
    if not request_path or not graph_path:
        raise ValueError('Selected production requires pinned --change-request and --product-graph')
    directions = _lazy('design_directions')
    request = decode_json(Path(request_path).read_text())
    original_layout = directions.current(reviewed.get('native_layout') or reviewed['native_target']['layout'], Path(reviewed['project_root']))
    original = decode_json(original_layout.read_text())
    old = next(row for row in original['candidates'] if row['id'] == selected['candidate_id'])
    if authored.get('schema') != schema_ids.ID['authoredNativeProduction'] or authored.get('scope') != 'selected-production' or len(authored.get('candidates', [])) != 1:
        raise ValueError('Distinct single-candidate selected-production authored layout required')
    candidate = authored['candidates'][0]
    provenance = {'path': selected['selection_path'], 'sha256': selected['selection_sha256'],
                  'candidate_id': selected['candidate_id'], 'candidate_sha256': selected['candidate_sha256'],
                  'review_layout_sha256': sha(original_layout.read_bytes())}
    if authored.get('sourceSelection') != provenance or candidate.get('id') != selected['candidate_id']:
        raise ValueError('Production layout source selection differs from actual chosen candidate')
    graph_pin = directions.pin(graph_path)
    expected = {'schema': 'figma-flow-selected-production-change-v1', 'selection': {'path': selected['selection_path'], 'sha256': selected['selection_sha256']},
                'candidate_id': selected['candidate_id'], 'reviewed_layout': {'path': str(original_layout.resolve()), 'sha256': provenance['review_layout_sha256']},
                'production_layout': {'path': str(layout_path), 'sha256': sha(layout_path.read_bytes())}, 'production_graph': graph_pin}
    if any(request.get(key) != value for key, value in expected.items()):
        raise ValueError('Exact selected-production change-request source pins required')
    if not isinstance(request.get('categories'), list) or not request['categories'] or set(request['categories']) - {'contrast', 'sync'}:
        raise ValueError('Only explicitly authorized contrast/sync categories are supported')
    user = request.get('user', {})
    user_path = Path(user.get('path', '')).resolve()
    if not user_path.is_relative_to(directions.user_record_root().resolve()) or user_path.is_symlink() or not user_path.is_file():
        raise ValueError('Actual managed user turn required for production revision')
    message = next((row for row in directions._messages(user_path) if row['prefix_length'] == user.get('prefix_length')), None)
    directive = user.get('directive')
    human = selected.get('human', {})
    if (user_path != Path(human.get('path', '')).resolve()
            or user.get('prefix_length') < human.get('prefix_length', float('inf'))):
        raise ValueError('Production revision must come from the selected user conversation')

    if not message or message['role'] != 'user' or message['prefix_sha256'] != user.get('prefix_sha256') or not isinstance(directive, str) or len(directive.strip()) < 20 or directive not in message['text']:
        raise ValueError('Managed user prefix and literal production directive do not match')
    if any(not re.search(r'contrast|대비|명암|가독' if category == 'contrast' else r'sync|동기화|양방향|연동', directive, re.I)
           for category in request['categories']):
        raise ValueError('Managed directive must explicitly authorize each production change category')

    graph = decode_json(Path(graph_path).read_text())
    previous_graph = decode_json(directions.current(selected['product_graph']).read_text())
    if {k:v for k,v in graph.items() if k not in ('design_foundations','design_system')} != {k:v for k,v in previous_graph.items() if k not in ('design_foundations','design_system')}:
        raise ValueError('Selected graph nodes, edges, actions and prototype semantics must stay unchanged')
    if 'design_system' in graph:
        if 'sync' not in request['categories'] or 'design_system' in previous_graph and graph['design_system'] != previous_graph['design_system']:
            raise ValueError('Only explicitly authorized addition of selected-component design_system is supported')
        from graph_design_system import resolve_design_system
        resolve_design_system(graph)
        mains = {f"{selected['candidate_id']}.{viewport}.component.{variant}" for viewport,styles in candidate['control_styles'].items() for variant in styles}
        instances = {f"{selected['candidate_id']}.{edge['viewport']}.{edge['source_state']}.{edge['control_id']}" for edge in graph['draft_prototype']['bindings']}
        instances.update('review.palette.'+selected['candidate_id']+'.'+sample['component'] for sample in graph['design_foundations']['palette']['samples'])
        for component in graph['design_system']['components'].values():
            native = component.get('native', {})
            if not native.get('mainKeys') or not native.get('instanceKeys') or not set(native['mainKeys']) <= mains or not set(native['instanceKeys']) <= instances:
                raise ValueError('Production sync scope must use only selected candidate native component/instance keys')
    if candidate.get('graph') != graph_pin:
        raise ValueError('Production candidate must pin its actual production graph')
    prototype = graph['draft_prototype']
    entries = [state['id'] for state in prototype['states'] if state.get('entry')]
    entry = prototype.get('entry_state') or (entries[0] if len(entries) == 1 else prototype['states'][0]['id'])
    normalized_old, normalized_new = _production_layer_map(old, entry), _production_layer_map(candidate, entry)
    actual = _production_diff(normalized_old, normalized_new)
    declarations = request.get('changes')
    if not isinstance(declarations, list) or len({tuple(row.get('path', [])) for row in declarations}) != len(declarations):
        raise ValueError('Unique complete production delta declarations required')
    declared = {tuple(row['path']): row for row in declarations}
    if {tuple(row['path']) for row in actual} != set(declared):
        raise ValueError('Production deltas differ from declared authorization')
    new_rects = {}
    removed_surfaces = set()
    for delta in actual:
        path = tuple(delta['path']); declaration = declared[path]
        if any(declaration.get(key) != delta[key] for key in ('before', 'after')) or declaration.get('category') not in request['categories']:
            raise ValueError('Exact authorized before/after/category required')
        if declaration['category'] != 'contrast':
            raise ValueError('Sync authority does not permit visual layout edits')
        if len(path) in (5, 6) and path[0] == 'state_layouts' and path[3] == 'layers':
            viewport, state_id, layer_id = path[1], path[2], path[4]
            old_layout = old['state_layouts'][viewport][state_id]
            new_layout = candidate['state_layouts'][viewport][state_id]
            old_layers = {row['id']:row for row in old_layout['layers']}
            layer = next((row for row in new_layout['layers'] if row['id'] == layer_id), None)
            if layer is None:
                previous = old_layers.get(layer_id, {})
                if len(path) != 5 or previous.get('kind') != 'rect' or previous.get('role') != 'surface':
                    raise ValueError('Only obsolete contrast surface rectangles may be removed')
                removed_surfaces.add((viewport, state_id, layer_id))
                continue
            if len(path) == 5:
                if delta['before'] is not None or layer.get('kind') not in ('rect', 'gradient') or layer.get('role') not in ('surface','background'):
                    raise ValueError('Only a declared contrast surface may be added')
                if layer['kind'] == 'rect' and (layer.get('opacity', 1) != 1 or layer.get('fill') not in candidate['colors']):
                    raise ValueError('A backing RECT requires an opaque named fill')
                if layer['kind'] == 'gradient':
                    check_layer(layer, candidate['colors'], authored['assets'], 'authorized contrast gradient')

                targets = declaration.get('text_ids', [])
                if not targets or any(key not in old_layers or old_layers[key]['kind'] != 'text' for key in targets):
                    raise ValueError('New backing RECT must name existing text targets')
                bleed = 1 if layer.get('role') == 'background' else 0
                if layer['x'] < -bleed or layer['y'] < -bleed or layer['x'] + layer['w'] > new_layout['width']+bleed or layer['y'] + layer['h'] > new_layout['height']+bleed:
                    raise ValueError('Backing RECT exceeds its selected screen')
                for key in targets:
                    if not any(row['id'] == key for row in new_layout['layers']): raise ValueError('Selected original text cannot be removed')
                    text = old_layers[key]
                    if not (layer['x'] <= text['x'] and layer['y'] <= text['y'] and layer['x']+layer['w'] >= text['x']+text['w'] and layer['y']+layer['h'] >= text['y']+text['h']):
                        raise ValueError('Backing RECT must cover its exact existing text bounds')
                    if new_layout['layers'].index(layer) >= next(i for i,row in enumerate(new_layout['layers']) if row['id'] == key):
                        raise ValueError('Backing RECT must render behind its text')
                if layer['kind'] == 'rect':
                    new_rects[f"{selected['candidate_id']}.{viewport}.{state_id}.{layer_id}"] = layer['fill']
            elif path[-1] in ('x','y','w','h','leading') and _finite(delta['before']) and _finite(delta['after']) and abs(delta['before'] - delta['after']) <= 1 and _observed_production_geometry(request, path, delta['after']):
                pass
            elif (layer['kind'] == 'text' and path[-1] == 'w' and old_layers[layer_id].get('align', 'left') == 'left'
                  and 0 < delta['after'] <= delta['before']):
                pass
            elif not ((layer['kind'] == 'text' and path[-1] == 'ink') or (layer['kind'] in ('rect','ellipse') and path[-1] in ('fill','stroke','opacity'))):
                raise ValueError('Only existing text/backing contrast fields may change')
        elif len(path) == 2 and path[0] == 'references':
            if path[1] not in ('desktop','mobile') or not authored['assets'].get(delta['after'], {}).get('reference'):
                raise ValueError('Only pinned viewport reference screenshots may change')
        elif len(path) == 4 and path[0] == 'state_layouts' and path[3] in ('width','height') and _finite(delta['before']) and _finite(delta['after']) and abs(delta['before'] - delta['after']) <= 1 and _observed_production_geometry(request, path, delta['after']):
            pass
        elif len(path) == 4 and path[0] == 'state_layouts' and path[3] == 'control_boxes':
            raise ValueError('Individual measured control boxes must remain named')
        elif len(path) == 5 and path[0] == 'state_layouts' and path[3] == 'control_boxes' and all(_finite(a) and _finite(b) and abs(a-b)<=1 for a,b in zip(delta['before'],delta['after'])) and len(delta['before'])==len(delta['after'])==4 and _observed_production_geometry(request, path, delta['after']):
            pass
        elif not (len(path) == 4 and path[0] == 'control_styles' and path[-1] in ('fill','ink','stroke')):
            raise ValueError('Selected production cannot change art, text, fonts, geometry or behavior')
    for viewport, layouts in old['state_layouts'].items():
        for state_id, layout in layouts.items():
            old_ids = [row['id'] for row in layout['layers'] if (viewport, state_id, row['id']) not in removed_surfaces]
            if [row['id'] for row in candidate['state_layouts'][viewport][state_id]['layers'] if row['id'] in old_ids] != old_ids:
                raise ValueError('Original selected layers and relative order must remain intact')
    old_foundations = previous_graph['design_foundations']; new_foundations = graph['design_foundations']
    if {k:v for k,v in old_foundations.items() if k != 'roles'} != {k:v for k,v in new_foundations.items() if k != 'roles'} or len(old_foundations['roles']) != len(new_foundations['roles']):
        raise ValueError('Only new actual color consumers may extend selected foundations')
    for before, after in zip(old_foundations['roles'], new_foundations['roles']):
        b, a = copy.deepcopy(before), copy.deepcopy(after)
        old_bindings = b.get('native', {}).pop('bindings', []); new_bindings = a.get('native', {}).pop('bindings', [])
        if b != a or new_bindings[:len(old_bindings)] != old_bindings:
            raise ValueError('Selected foundation values and original consumers must be preserved')
        for binding in new_bindings[len(old_bindings):]:
            if before['kind'] != 'color' or binding.get('field') != 'fills' or new_rects.get(binding.get('key')) != before['token'].split('/')[-1]:
                raise ValueError('New foundation consumers must be authorized backing RECT fills')
    reference_changes = request.get('reference_assets', {})
    for name, asset in authored.get('assets', {}).items():
        previous = original['assets'].get(name)
        actual_path = (layout_path.parent/asset['path']).resolve()
        previous_path = (original_layout.parent/previous['path']).resolve() if previous else None
        if previous and {k:v for k,v in asset.items() if k != 'path'} == {k:v for k,v in previous.items() if k != 'path'}:
            continue
        if not previous or not previous.get('reference') or asset.get('reference') is not True or 'contrast' not in request['categories']:
            raise ValueError('Production must reuse the exact previously reviewed art assets')
        if {k:v for k,v in asset.items() if k not in ('path','sha256')} != {k:v for k,v in previous.items() if k not in ('path','sha256')}:
            raise ValueError('Reference replacement may only change screenshot file/hash')
        if reference_changes.get(name) != {'before':directions.pin(previous_path),'after':directions.pin(actual_path)}:
            raise ValueError('Exact original/new screenshot reference pins required')
    if any(name not in authored['assets'] or not authored['assets'][name].get('reference') for name in reference_changes):
        raise ValueError('Reference authority cannot replace campaign art')
    return provenance, graph_pin, directions.pin(request_path)


def _reachable(edges, starts):
    found, todo = set(starts), list(starts)
    while todo:
        for other in edges.get(todo.pop(), ()):
            if other not in found:
                found.add(other)
                todo.append(other)
    return found


def _review_prototype(graph, *, complete=False):
    prototype = graph.get('draft_prototype')
    if not isinstance(prototype, dict) or not prototype.get('states') or not prototype.get('bindings'):
        raise ValueError('Canonical native draft prototype states/returns required')
    states = {state['id']: state for state in prototype['states']}
    if len(states) != len(prototype['states']):
        raise ValueError('Unique canonical review states required')
    marked = [key for key, state in states.items() if state.get('entry')]
    entry = prototype.get('entry_state') or (marked[0] if marked else next(iter(states)))
    if len(marked) > 1 or entry not in states:
        raise ValueError('Unambiguous declared entry state required')
    starts = prototype.get('entry_states', [entry])
    if (not isinstance(starts, list) or any(not isinstance(key, str) or not key.strip() or key not in states for key in starts)
            or len(set(starts)) != len(starts) or entry not in starts):
        raise ValueError('Unique existing entry_states including entry_state required')
    notes = _lazy('annotation_contract').derive_notes(graph)
    controls = {(note['action'], note['control_id']): note for note in notes if note['kind'] == 'action'}
    nodes = {node['id']: node for node in graph['nodes']}
    for state in states.values():
        if nodes.get(state['id'], {}).get('type') != 'state' or nodes.get(state['screen'], {}).get('type') != 'screen':
            raise ValueError('State/screen must be canonical')
    action_notes = {}
    for edge in prototype['bindings']:
        src, dst = edge['source_state'], edge['target_state']
        if src == dst:
            raise ValueError('Native NAVIGATE requires a different target state: ' + src)
        if src not in states or dst not in states or edge['viewport'] not in ('desktop', 'mobile'):
            raise ValueError('Canonical per-viewport prototype edge required')
        note = controls.get((edge['action'], edge['control_id']))
        if not note:
            raise ValueError('Control does not match canonical annotation')
        action_notes[edge['action'] + '|' + edge['control_id']] = note
    for viewport in ('desktop', 'mobile'):
        forward, reverse = {}, {}
        for edge in prototype['bindings']:
            if edge['viewport'] == viewport:
                forward.setdefault(edge['source_state'], []).append(edge['target_state'])
                reverse.setdefault(edge['target_state'], []).append(edge['source_state'])
        if _reachable(forward, starts) != set(states) or _reachable(reverse, starts) != set(states):
            raise ValueError('Every canonical state must be reachable from and return to a declared entry state in each viewport')
        if complete:
            for start in starts:
                reachable = _reachable(forward, [start])
                if len(reachable) < 2 or not reachable <= _reachable(reverse, [start]):
                    raise ValueError(f'{viewport}: every flow needs a click path and return to its own start: {start}')
    return states, entry, starts, notes, action_notes


def _review_specifications(graph, digest=None):
    from specification_contract import derive_specifications
    rows = derive_specifications(graph, source_graph_sha256=digest)
    if any(spec['trace']['status'] != 'complete' for spec in rows):
        raise ValueError('Readable specifications need current graph requirement, acceptance and test links before native preparation')
    return {spec['id']: spec for spec in rows}


def _shared_component_roles(graph, source, states, nodes):
    foundations = graph['design_foundations']
    samples = foundations['palette']['samples']
    if len(samples) < 2 or len({sample['component'] for sample in samples}) != len(samples):
        raise ValueError('Design-to-app review requires a shared component palette with distinct examples')
    for sample in samples:
        action = nodes[sample['action']]
        if (nodes[sample['component']]['type'] != 'component' or action['type'] != 'action'
                or sample['variant'] != action['annotation']['visual_variant'] or sample['state'] not in states):
            raise ValueError('Component palette must reference canonical actions, variants and states')
    variants = {sample['variant'] for sample in samples}
    roles = {role['token']: role['kind'] for role in foundations['roles']}
    bound = {(target['key'], roles[role['token']]) for role in _lazy('foundation_bindings')(source, graph)
             for target in role['bindings']}
    for viewport in ('desktop', 'mobile'):
        for variant in source['control_styles'][viewport]:
            main = f"{source['id']}.{viewport}.component.{variant}"
            if variant not in variants or (main, 'spacing') not in bound or (main + '.label', 'typography') not in bound:
                raise ValueError('Shared component needs palette, spacing and typography roles: ' + main)
    return bound


def require_complete_flow(graph, source):
    if not source:
        raise ValueError('Design-to-app review requires a pinned, authored native layout')
    try:
        states, _, _, notes, action_notes = _review_prototype(graph, complete=True)
        specs = _review_specifications(graph)
        nodes = {node['id']: node for node in graph['nodes']}
        screens = {note['id'] for note in notes if note['kind'] == 'screen'}
        if len(screens) < 2 or screens != {state['screen'] for state in states.values()}:
            raise ValueError('Design-to-app prototype must cover every screen and at least two distinct screens')
        if set(states) != {key for key, node in nodes.items() if node['type'] == 'state'}:
            raise ValueError('Design-to-app prototype omits canonical states')
        bound = _shared_component_roles(graph, source, states, nodes)
        required = {(node['id'], target) for node in nodes.values() if node['type'] == 'action'
                    for target in node.get('target_ids', []) if target in screens or target in states}
        for viewport in ('desktop', 'mobile'):
            layouts = source['state_layouts'][viewport]
            if set(layouts) != set(states):
                raise ValueError('Exact canonical states required in every viewport')
            covered, destinations = set(), set()
            for edge in graph['draft_prototype']['bindings']:
                if edge['viewport'] != viewport:
                    continue
                src, dst = edge['source_state'], edge['target_state']
                action = nodes[edge['action']]
                note = action_notes[edge['action'] + '|' + edge['control_id']]
                targets = {dst, states[dst]['screen']} & set(action['target_ids'])
                if (note['screen_id'] != states[src]['screen'] or action.get('source_state', src) != src or not targets
                        or edge['control_id'] not in layouts[src]['control_boxes']):
                    raise ValueError('Prototype control must follow its canonical source and destination: ' + note['id'])
                covered.add(note['id'])
                destinations.update((edge['action'], target) for target in targets)
            for state, layout in layouts.items():
                key = f"{source['id']}.{viewport}.{state}."
                if not any(layer['kind'] == 'text' and (key + layer['id'], 'typography') in bound for layer in layout['layers']):
                    raise ValueError('Each screen needs editable text using shared typography: ' + key)
                for control, button in layout.get('product_buttons', {}).items():
                    spec = specs.get(button.get('specification_id'), {})
                    if (spec.get('kind') != 'action' or spec['target_id'] != control
                            or spec['screen_id'] != states[state]['screen']):
                        raise ValueError('Product button needs a linked current-screen specification: ' + control)
                    covered.add(spec['id'])
            missing = set(specs) - screens - covered
            if missing:
                raise ValueError(f'{viewport}: unrepresented graph actions: ' + ', '.join(sorted(missing)))
            if required - destinations:
                raise ValueError(f'{viewport}: missing prototype destinations: {sorted(required - destinations)}')
    except (KeyError, AttributeError, TypeError, IndexError) as error:
        raise ValueError(f'Incomplete canonical design-to-app graph or native layout: {error}') from error


def make_packet(manifest,layout_path=None,file_key=None,*,selection_path=None,product_graph=None,change_request=None):
    directions = _lazy('design_directions')
    quality_mod = _lazy('design_quality')
    selected = directions.require_selected(selection_path) if selection_path else None
    if selected:
        if manifest and Path(manifest).resolve() != Path(selected['draft_path']).resolve(): raise ValueError('Production selection and review manifest differ')
        manifest = selected['draft_path']
    data=checked_review(manifest)
    reviewed = data
    app_review = directions._app_review(reviewed)
    if selected:
        data = copy.deepcopy(data); data['candidates'] = [row for row in data['candidates'] if row['id'] == selected['candidate_id']]
    packet_hash=directions.review_packet_sha256(reviewed)
    content=decode_json(directions.current(data['content']).read_text())
    root=Path(data['project_root']).resolve();layout_record=data.get('native_layout')or data.get('native_target',{}).get('layout')
    if not layout_record:raise ValueError('Checked review must pin its owned authored native layout before packaging')
    pinned_layout=directions.current(layout_record,root).resolve()
    layout_path=Path(layout_path or pinned_layout).resolve()
    if not selected and layout_path!=pinned_layout:raise ValueError('Explicit layout differs from immutable reviewed layout pin')
    if root not in layout_path.parents: raise ValueError('Authored layout must belong to the reviewed project')
    authored=decode_json(layout_path.read_text());layout_hash=sha(layout_path.read_bytes())
    if not selected and (authored.get('schema')!=quality_mod.LAYOUT_SCHEMA or authored.get('scope')!='exploratory-only'):raise ValueError('Explicit exploratory native layout required')
    provenance = graph_pin = request_pin = None
    if selected:
        provenance, graph_pin, request_pin = _selected_production_inputs(selected, reviewed, authored, layout_path, product_graph, change_request)
        quality = quality_mod.evaluate(authored, layout_dir=root)
        if not quality['passed']:
            raise ValueError(quality_mod.blocking_summary(quality, layout_path))

        data['candidates'][0]['product_graph'] = graph_pin
        source = authored['candidates'][0]
        for preview in data['candidates'][0]['previews']:
            name = source.get('references', {}).get(preview['viewport'])
            if name not in authored['assets'] or authored['assets'][name].get('reference') is not True: raise ValueError('Production reference screenshot required')
            preview['file'] = directions.pin((layout_path.parent/authored['assets'][name]['path']).resolve())
    problems=layout_errors(authored)
    if problems:raise ValueError('Authored layout invalid ('+str(len(problems))+'):\n- '+'\n- '.join(problems))
    target=data.get('native_target',{'mode':'current-design-file'})
    if target.get('mode')not in ('current-design-file','exact-file'):raise ValueError('Explicit current-design-file or exact-file native target required')
    if target['mode']=='exact-file':
        if file_key and file_key!=target.get('file_key'):raise ValueError('Explicit target differs from reviewed exact file')
        file_key=target.get('file_key')
    if file_key and not local_endpoint.FILE_KEY_SLUG_RE.fullmatch(file_key):raise ValueError('Safe exact target file key required')
    prepared_target={'mode':'exact-file','file_key':file_key}if file_key else{'mode':'current-design-file'}
    native_candidates={c['id']:c for c in authored['candidates']}
    if set(native_candidates)!={c['id']for c in data['candidates']}:raise ValueError('Layout candidate identities must match reviewed candidates')
    candidates=[];assets={};pins=[]
    for candidate in data['candidates']:
        graph=decode_json(directions.current(candidate['product_graph']).read_text());prototype=graph.get('draft_prototype')
        states, entry, entry_states, notes, action_notes = _review_prototype(graph)
        if app_review:
            prototype = {**prototype, 'entry_states': entry_states}
        foundations=graph['design_foundations']
        if len((foundations.get('palette')or{}).get('samples')or[])<2:raise ValueError('Documented primary/secondary samples required: '+candidate['id'])
        colors={r['token'].split('/')[-1]:r['value']for r in foundations['roles']if r['kind']=='color'}
        source=native_candidates[candidate['id']]
        if source['graph']['sha256']!=candidate['product_graph']['sha256']or _hex_map(source.get('colors'))!=_hex_map(colors):raise ValueError('Authored layout graph/color roles mismatch')
        if not source.get('fonts')or not source.get('control_styles'):raise ValueError('Exact configured native fonts/control styles required')
        specification_rows={}
        if data.get('mode') in ('direct', 'compare'):
            specification_rows = _review_specifications(graph, candidate['product_graph']['sha256'])
        for viewport in ('desktop','mobile'):
            for state_id,layout in(source.get('state_layouts',{}).get(viewport,{})or{}).items():
                for control_id,button in(layout.get('product_buttons')or{}).items():
                    if 'specification_id' not in button:continue
                    spec_id=button['specification_id']
                    if not isinstance(spec_id,str) or not spec_id.strip():raise ValueError('Nonempty product button specification_id required: '+control_id)
                    spec=specification_rows.get(spec_id)
                    bound=any(edge['action']==spec_id or edge['control_id']==control_id for edge in prototype['bindings'])
                    if not spec or spec.get('screen_id')!=states[state_id]['screen'] or spec.get('kind')!='action' or spec.get('meaning',{}).get('action')!=spec_id or spec.get('target_id')!=control_id or bound:raise ValueError('Product button specification must reference its unbound current-screen graph action: '+control_id)
        for viewport in ('desktop','mobile'):
            if set(source['state_layouts'][viewport])!=set(states):raise ValueError('Exact canonical states required in every viewport')
            for state_id,state_layout in source['state_layouts'][viewport].items():
                if 'layout_grids' in state_layout:
                    state_layout['layout_grids'] = directions.normalize_layout_grids(state_layout['layout_grids'], state_layout.get('width'))
                if 'containers' in state_layout:
                    targets = _container_targets(state_layout)
                    if any(isinstance(c, dict) and ('origin' in c or (isinstance(c.get('layout'), dict) and c['layout'].get('auto_solve'))) for c in state_layout['containers']):
                        solved = directions.solve_container_geometry({**state_layout, 'layers': targets})
                        solved_by_id = {row['id']: row for row in solved['layers']}
                        for layer in state_layout['layers']:
                            row = solved_by_id.get(layer['id'])
                            if row is not None:
                                layer['x'] = row['x']
                                layer['y'] = row['y']
                        for cid in list(state_layout['control_boxes']):
                            row = solved_by_id.get(cid)
                            if row is not None:
                                state_layout['control_boxes'][cid] = [row['x'], row['y'], row['w'], row['h']]
                        for cid, button in (state_layout.get('product_buttons') or {}).items():
                            row = solved_by_id.get(cid)
                            if row is not None:
                                button['box'] = [row['x'], row['y'], row['w'], row['h']]
                        state_layout['containers'] = directions.normalize_layer_containers(solved)['containers']
                    else:
                        state_layout['containers'] = directions.normalize_layer_containers({**state_layout, 'layers': targets})['containers']
                expected_controls={e['control_id']for e in prototype['bindings']if e['viewport']==viewport and e['source_state']==state_id}
                if set(state_layout['control_boxes'])!=expected_controls:raise ValueError('Exact state control layout required')
                if not any(l['kind']=='text'for l in state_layout['layers']):raise ValueError('Editable text required; screenshots-only review is invalid')
                for layer in state_layout['layers']:
                    check_layer(layer,source['colors'],authored['assets'],f"{candidate['id']}.{viewport}.{state_id}")
                    if layer['kind']=='image'and authored['assets'][layer['asset']].get('reference'):raise ValueError('Browser screenshots may only be separate labeled references')
        refs={}
        for preview in candidate['previews']:
            names=[name for name,record in authored['assets'].items()if record.get('reference')and record['sha256']==preview['file']['sha256']]
            if len(names)!=1:raise ValueError('Exact labeled raster reference required')
            refs[preview['viewport']]=names[0]
        c={**source,'id':candidate['id'],'title':candidate['title'],'sha256':candidate['sha256'],'graph':graph,'notes':notes,'action_notes':action_notes,'action_labels':{node['id']:node['title']for node in graph['nodes']if node['type']=='action'},'foundations':foundations,'colors':colors,'prototype':prototype,'entry_state':entry,'entry_states':entry_states,'references':refs}
        if data.get('mode') in ('direct', 'compare'):
            c['specifications'] = specification_rows
        c['foundationBindings'] = _lazy('foundation_bindings')(source, graph)
        candidates.append(c)
    used_assets = None
    if selected:
        used_assets = {name for candidate in candidates for name in candidate['references'].values()}
        for candidate in candidates:
            used_assets.update(layer['asset'] for layouts in candidate['state_layouts'].values() for layout in layouts.values() for layer in layout['layers'] if layer['kind'] == 'image')
            used_assets.update(style['icon']['asset'] for styles in candidate['control_styles'].values() for style in styles.values() if style.get('icon'))
    for name,record in authored['assets'].items():
        if used_assets is not None and name not in used_assets: continue
        path=(layout_path.parent/record['path']).resolve()
        if root not in path.parents or path.is_symlink()or not path.is_file():raise ValueError('Pinned owned draft asset required')
        raw=path.read_bytes()
        if sha(raw)!=record['sha256']:raise ValueError('Pinned owned draft asset required')
        if path.suffix.lower()=='.svg':
            _check_icon_proportions(raw, name, candidates)
        else:
            _check_native_raster(raw, name)
        assets[name]=base64.b64encode(raw).decode();pins.append({'path':str(path),'sha256':record['sha256']})
    importer_hash = review_renderer_hash(read_review_renderer_sources())
    instance_hash=canonical_sha({'packet':packet_hash,'layout':layout_hash,'fileKey':file_key,'importer':importer_hash})
    packet = {'schema':schema_ids.ID['nativeDirectionReview'],'scope':'exploratory-only','production_admitted':False,'fileKey':file_key,'prepared_target':prepared_target,'instance_sha256':instance_hash,'importer_sha256':importer_hash,'layout_sha256':layout_hash,'layout_pin':{'path':str(layout_path),'sha256':layout_hash},'packet_sha256':packet_hash,'manifest':str(Path(manifest).resolve()),'candidate_pins':{c['id']:c['sha256']for c in candidates},'content':content,'candidates':candidates,'assets':assets,'input_pins':pins,'prepared_at':now(),'execution_status':'prepared-not-executed','boundary':'Reference images are raster; authored titles/body/controls/role palette are native editable nodes. No approval, final asset batch or reservation.'}
    token_modes = authored.get('token_modes') if 'token_modes' in authored else authored.get('modes')
    if token_modes:
        packet['modes'] = list(token_modes)
    if app_review:
        packet['require_complete_flow'] = True
    if selected:
        packet.update(schema=PRODUCTION_SCHEMA, scope='selected-production', production_admitted=True,
            sourceSelection=provenance, production_graph=graph_pin, change_request=request_pin,
            excluded_candidates=[row['id'] for row in reviewed['candidates'] if row['id'] != selected['candidate_id']],
            boundary='Selected production authoring from exact reviewed art/layout plus pinned authorized contrast changes. Native readback is required; not a new design approval.')
        packet['packet_sha256'] = canonical_sha({'review': packet_hash, 'selection': provenance, 'graph': graph_pin, 'changes': request_pin})
        packet['instance_sha256'] = canonical_sha({'packet': packet['packet_sha256'], 'layout': layout_hash, 'fileKey': file_key, 'importer': importer_hash})
    return packet


def _verify_native_packet(packet,readback_path,*,complete_flow=False):
    report={'passed':False,'errors':[],'scope':packet['scope'],'production_admitted':packet['production_admitted'],'evidence':'supplied-native-readback-not-origin-authentication','screens':[],'layout_findings':[],'annotation_checks':[],'foundation_checks':[],'prototype_checks':[],'return_checks':[],'design_note_board_checks':[],'dev_mode_required':False}
    try:
        raw=json.loads(Path(readback_path).read_text())
        if isinstance(raw,dict) and raw.get('schema')==schema_ids.ID['nativeGeometryFailure']:
            raise ValueError('Native geometry failure diagnostics are not an admissible readback')
        nodes, keyed = _native_readback_nodes(raw, packet)
        if not raw.get('fileKey')or packet['fileKey']and raw.get('fileKey')!=packet['fileKey']or raw.get('instance_sha256')!=packet['instance_sha256'] or raw.get('packet_sha256')!=packet['packet_sha256'] or raw.get('candidate_pins')!=packet['candidate_pins'] or raw.get('scope')!=packet['scope']or raw.get('production_admitted')is not packet['production_admitted'] or raw.get('approved')is True: raise ValueError('Exact current checked draft inputs/file/scope required')
        if packet['scope'] == 'selected-production':
            if raw.get('schema') != PRODUCTION_READBACK or raw.get('sourceSelection') != packet['sourceSelection'] or raw.get('production_graph') != packet['production_graph'] or raw.get('change_request') != packet['change_request']:
                raise ValueError('Selected production native source/scope attestation missing')
            if set(raw.get('noteFrames', {})) != set(packet['candidate_pins']) or set(raw.get('palettes', {})) != set(packet['candidate_pins']):
                raise ValueError('Production page must contain only selected candidate notes and palette')
            for node in nodes.values():
                key = node.get('semanticKey') or node.get('key') or ''
                if any(key.startswith(other+'.') or key.startswith('review.palette.'+other+'.') for other in packet['excluded_candidates']):
                    raise ValueError('Unselected candidate found in production page')
        page=nodes.get(raw.get('pageId'),{});report.update(file_key=raw['fileKey'],page_id=raw['pageId'],packet_sha256=raw['packet_sha256'])
        if page.get('type')!='PAGE' or raw.get('page_owner')!=packet['instance_sha256']: raise ValueError('Owned draft root page required')
        complete_flow = complete_flow or packet.get('require_complete_flow') is True
        if complete_flow:
            _verify_complete_review(packet, raw, keyed)
        for candidate in packet['candidates']:
            for viewport in ('desktop', 'mobile'):
                for state in candidate['prototype']['states']:
                    key = f"{candidate['id']}.{viewport}.{state['id']}"
                    frame = keyed.get(key)
                    if not frame or frame.get('type') != 'FRAME':
                        report['layout_findings'].append({
                            'code': 'frame-missing', 'layer': key,
                            'message': 'Read the actual editable screen frame inside the owned review page.',
                        })
                        continue
                    if frame and frame.get('type') == 'FRAME':
                        report['layout_findings'].extend(
                            native_screen_findings(candidate, viewport, state['id'], frame, keyed, page_id=raw['pageId'], assets=packet.get('assets', {}))
                        )
        for candidate in packet['candidates']:
            for viewport, styles in candidate['control_styles'].items():
                for variant, style in styles.items():
                    key = candidate['id'] + '.' + viewport + '.component.' + variant
                    report['layout_findings'].extend(_native_control_fill_findings(keyed.get(key, {}), style, key))
            for sample in candidate.get('foundations', {}).get('palette', {}).get('samples', []):
                style = candidate['control_styles']['desktop'][sample['variant']]
                key = 'review.palette.' + candidate['id'] + '.' + sample['component']
                parent = keyed.get(key, {})
                report['layout_findings'].extend(_native_control_fill_findings(parent, style, key))
                main_key = candidate['id'] + '.desktop.component.' + sample['variant']
                report['layout_findings'].extend(_native_palette_label_findings(parent, keyed.get(key + '.label', {}), keyed.get(main_key, {}), keyed.get(main_key + '.label', {}), keyed.get(candidate['id'] + '.desktop.component-set', {}), candidate['action_labels'][sample['action']], key))
                if style.get('icon'):
                    report['layout_findings'].extend(_native_control_icon_findings(parent, keyed.get(key + '.label', {}), keyed.get(key + '.icon'), style, key, packet.get('assets', {})))
        if report['layout_findings']:
            report['errors'].extend(
                f"{finding['layer']}: {finding['code']}: {finding['message']}"
                for finding in report['layout_findings']
            )
            return report
        _verify_draft_flow_starts(packet,raw,keyed)
        for candidate in packet['candidates']:
            notes={n['id']:n for n in candidate['notes']};states={s['id']:s for s in candidate['prototype']['states']}
            for viewport in ('desktop','mobile'):
                for state in states.values():
                    key=f"{candidate['id']}.{viewport}.{state['id']}";node=keyed.get(key)
                    if not node or node.get('type')!='FRAME': raise ValueError('Actual editable draft frame missing: '+key)
                    for layer in candidate['state_layouts'][viewport][state['id']]['layers']:
                        actual=keyed.get(key+'.'+layer['id'])
                        if layer['kind']=='text':
                            expected_font=candidate['fonts'][layer.get('font','body')];actual_font=(actual or{}).get('fontName',{})
                            if not actual or actual.get('type')!='TEXT'or actual.get('characters')!=layer['value']or any(actual_font.get(field)!=expected_font[field]for field in ('family','style'))or any(actual_font.get('variationSettings',{}).get(axis)!=value for axis,value in expected_font.get('variationSettings',{}).items())or abs(actual.get('fontSize',0)-layer['size'])>.001:raise ValueError('Actual editable text/font differs from authored layout: '+key+'.'+layer['id'])
                        elif layer['kind']in('rect','ellipse'):
                            expected_type='RECTANGLE'if layer['kind']=='rect'else'ELLIPSE'
                            if not actual or actual.get('type')!=expected_type:raise ValueError('Actual editable native shape missing: '+key+'.'+layer['id'])
                            checks=[('opacity',layer.get('opacity',1))]
                            if layer['kind']=='rect'and layer.get('radius'):checks.append(('cornerRadius',layer['radius']))
                            if 'stroke'in layer:checks.append(('strokeWeight',layer['stroke_width']))
                            for field,expected in checks:
                                observed=actual.get(field,1 if field=='opacity'else None)
                                if not _finite(observed)or abs(observed-expected)>.001:raise ValueError('Native shape '+field+' differs from authored layout: '+key+'.'+layer['id'])
                            if 'stroke'in layer and not any(paint.get('type')=='SOLID'and paint.get('visible',True)for paint in actual.get('strokes',[])or[]):raise ValueError('Native shape stroke missing: '+key+'.'+layer['id'])
                        elif layer['kind']=='gradient':
                            fills=(actual or{}).get('fills');paint=fills[0]if isinstance(fills,list)and fills and isinstance(fills[0],dict)else{}
                            if paint.get('type')!='GRADIENT_LINEAR'or len(paint.get('gradientStops',[]))!=len(layer['stops']):raise ValueError('Editable native source gradient missing')
                            for stop,expected in zip(paint['gradientStops'],layer['stops']):
                                rgb_value={k:int(expected['color'][offset:offset+2],16)/255 for k,offset in [('r',1),('g',3),('b',5)]};rgb_value['a']=expected['opacity']
                                if abs(stop['position']-expected['position'])>.0001 or any(abs(stop['color'][k]-v)>.0001 for k,v in rgb_value.items()):raise ValueError('Native gradient differs from authored source stops')
                    note = notes[state['screen']]
                    spec = candidate['specifications'][note['id']] if 'specifications' in candidate else None
                    check_note(node,note,spec,packet['instance_sha256'],raw);report['screens'].append({'key':key,'id':node['id'],'viewport':viewport,'state':state['id']})
                for edge in [e for e in candidate['prototype']['bindings']if e['viewport']==viewport]:
                    src=f"{candidate['id']}.{viewport}.{edge['source_state']}";target=keyed[f"{candidate['id']}.{viewport}.{edge['target_state']}"]
                    node=keyed.get(src+'.'+edge['control_id']);note=candidate['action_notes'][edge['action']+'|'+edge['control_id']]
                    if not node or node.get('type')!='INSTANCE' or nodes.get(node.get('mainComponentId'),{}).get('type')!='COMPONENT': raise ValueError('Real reusable control missing')
                    spec = candidate['specifications'][note['id']] if 'specifications' in candidate else None
                    check_note(node,note,spec,packet['instance_sha256'],raw);report['annotation_checks'].append({'key':node['semanticKey'],'action':edge['action'],'states':note['functional_states']})
                    actions=[a for r in node.get('reactions',[])for a in r.get('actions',[])if r.get('trigger',{}).get('type')=='ON_CLICK']
                    if complete_flow and (len(actions) != 1 or len(node['reactions']) != 1
                                          or node.get('componentSetId') != keyed[f"{candidate['id']}.{viewport}.component-set"]['id']):
                        raise ValueError('Expected one native click on the declared component instance: ' + node['semanticKey'])
                    if not any(a.get('type')=='NODE'and a.get('navigation')=='NAVIGATE'and a.get('destinationId')==target['id']for a in actions): raise ValueError('Exact native click destination missing: '+node['semanticKey'])
                    item={'source':node['id'],'destination':target['id'],'action':edge['action']};report['prototype_checks'].append(item)
                    if edge['target_state'] in candidate.get('entry_states',[candidate['entry_state']]):report['return_checks'].append(item)
            palette=raw.get('palettes',{}).get(candidate['id'],{})
            if not palette.get('libraryId')in nodes or not nodes[palette['libraryId']].get('visible',True):raise ValueError('Visible role palette missing')
            if len(palette.get('samples',[]))<2:raise ValueError('Documented primary/secondary samples required')
            for sample in palette['samples']:
                if nodes.get(sample.get('instanceId'),{}).get('type')!='INSTANCE' or not sample.get('action')or not sample.get('state')or not sample.get('useCases'):raise ValueError('Real meaningful palette sample missing')
            note_board=raw.get('noteFrames',{}).get(candidate['id'],{})
            board_node=nodes.get(note_board.get('boardId'),{})
            if board_node.get('type')!='FRAME'or board_node.get('visible')is False or board_node.get('layoutMode')!='VERTICAL':raise ValueError('Ordinary Design-mode note board missing')
            if 'specifications' in candidate:
                box = _native_box(board_node)
                if box is None:
                    raise ValueError('Readable specification board bounds unavailable')
                for other in packet['candidates']:
                    for viewport in ('desktop', 'mobile'):
                        for state in other['prototype']['states']:
                            art = _native_box(keyed.get(f"{other['id']}.{viewport}.{state['id']}"))
                            if art is None:
                                raise ValueError('Artwork bounds unavailable for specification placement')
                            if box[0] < art[0] + art[2] and art[0] < box[0] + box[2] and box[1] < art[1] + art[3] and art[1] < box[1] + box[3]:
                                raise ValueError('Readable specification board overlaps artwork')
            entries={entry['targetId']:entry for entry in note_board.get('entries',[])}
            targets=[]
            for viewport in ('desktop','mobile'):
                for state in states.values():targets.append((keyed[f"{candidate['id']}.{viewport}.{state['id']}"],notes[state['screen']]))
                for edge in [e for e in candidate['prototype']['bindings']if e['viewport']==viewport]:targets.append((keyed[f"{candidate['id']}.{viewport}.{edge['source_state']}."+edge['control_id']],candidate['action_notes'][edge['action']+'|'+edge['control_id']]))
                for state in states.values():
                    for control_id,button in (candidate['state_layouts'][viewport][state['id']].get('product_buttons') or {}).items():
                        if button.get('specification_id'):
                            target=keyed[f"{candidate['id']}.{viewport}.{state['id']}.{control_id}"]
                            spec=candidate['specifications'][button['specification_id']]
                            _verify_static_product_button(target,spec,packet['instance_sha256'],raw,nodes)
                            targets.append((target,{'id':spec['id']}))
            if complete_flow and (len(entries) != len(note_board['entries']) or len(entries) != len(targets)
                                  or _native_visibility_findings(board_node, board_node['id'])):
                raise ValueError('Expected one visible linked specification per screen and control')
            for target,note in targets:
                entry=entries.get(target['id'],{});text=nodes.get(entry.get('textNodeId'),{})
                if text.get('type')!='TEXT'or text.get('visible')is False or text.get('fontSize',0)<14 or text.get('parentId')!=board_node['id']:raise ValueError('Readable ordinary Design note text missing')
                if complete_flow:
                    binding = target['specification']['human_annotation']['board']
                    rect = _native_box(text)
                    if (target.get('specification_status') != 'observed' or 'annotations' in target.get('unavailable_fields', {})
                            or binding['textNodeId'] != text['id'] or binding['boardId'] != board_node['id']
                            or _native_visibility_findings(text, target['id']) or not rect or min(rect[:2]) < 0
                            or rect[0] + rect[2] > board_node['width'] + 1):
                        raise ValueError('Connected annotation and visible specification must reference the same target: ' + target['id'])
                if 'specifications' in candidate:
                    spec = candidate['specifications'][note['id']]
                    if text.get('characters') != spec['title'] + '\n' + spec['display_text']:
                        raise ValueError('Visible Design specification differs from current graph meaning')
                else:
                    for field in ('purpose','behavior','result','journey','action'):
                        if note.get(field)and note[field]not in text.get('characters',''):raise ValueError('Visible Design note omits source meaning')
                link=text.get('hyperlink')
                if not isinstance(link,dict)or link.get('type')!='NODE'or link.get('value')!=target['id']:raise ValueError('Actual same-file Design target hyperlink missing')
                if text.get('y',0)+text.get('height',0)>board_node.get('height',0)-board_node.get('paddingBottom',0)+1:raise ValueError('Ordinary note board clips readable text')
            report['design_note_board_checks'].append({'candidate':candidate['id'],'board_id':board_node['id'],'linked_targets':len(targets),'design_url':'https://www.figma.com/design/'+raw['fileKey']+'?node-id='+board_node['id'].replace(':','-')})
            audit=_lazy('audit_draft_foundations')(raw,candidate,production_packet=packet if packet["scope"] == "selected-production" else None);report['foundation_checks'].append(audit)
            if not audit.get('passed',audit.get('ok')):raise ValueError('Actual draft foundations: '+'; '.join(audit.get('errors',[])))
        if not raw.get('variables')or not raw.get('collections')or not raw.get('textStyles'):raise ValueError('Actual native variables and typography styles required')
        variable_ids={v['id']for v in raw['variables']}
        for n in nodes.values():
            if n.get('type')=='PAGE':continue
            for field in('fills','strokes'):
                for paint in n.get(field,[])if isinstance(n.get(field),list)else[]:
                    if paint.get('type')=='SOLID'and paint.get('visible',True)and paint.get('opacity',1)>0:
                        alias=paint.get('boundVariables',{}).get('color',{})
                        if alias.get('id')not in variable_ids:raise ValueError('Unbound visible solid paint: '+n['id'])
            if n.get('type')=='TEXT'and n.get('characters'):
                alias=n.get('boundVariables',{}).get('fontSize',{})
                if isinstance(alias,list):alias=alias[0]if len(alias)==1 else{}
                if alias.get('id')not in variable_ids:raise ValueError('Native typography role unbound: '+n['id'])
        report['source_readback']={'path':str(Path(readback_path).resolve()),'sha256':sha(Path(readback_path).read_bytes())}
        report['layout_sha256']=packet['layout_sha256']
        report['design_url']='https://www.figma.com/design/'+raw['fileKey']+'?node-id='+raw['pageId'].replace(':','-')
        report['passed']=True;report['observed_at']=raw.get('observed_at');report['received_at']=now()
    except (ValueError,KeyError,TypeError,OSError,IndexError,AttributeError)as error:report['errors'].append(str(error))
    return report


def verify_native_review(manifest_path,readback_path,*,require_complete_flow=False):
    try:
        raw = json.loads(Path(readback_path).read_text())
        if raw.get('schema') == schema_ids.ID['nativeGeometryFailure']:
            raise ValueError('Native geometry failure diagnostics are not an admissible readback')
        return _verify_native_packet(_attested_review_packet(manifest_path, raw), readback_path,
                                     complete_flow=require_complete_flow)
    except (ValueError,KeyError,TypeError,OSError,IndexError,AttributeError) as error:
        return {'passed':False,'scope':'exploratory-only','production_admitted':False,'errors':[str(error)]}


def verify_native_production(packet_path,readback_path):
    try:
        declared = json.loads(Path(packet_path).read_text())
        if declared.get('schema') != PRODUCTION_SCHEMA: raise ValueError('Distinct selected production packet required')
        packet = make_packet(declared['manifest'], declared['layout_pin']['path'], declared['fileKey'],
            selection_path=declared['sourceSelection']['path'],product_graph=declared['production_graph']['path'],change_request=declared['change_request']['path'])
        packet['prepared_at'] = declared['prepared_at']
        if packet != declared: raise ValueError('Prepared production packet differs from current admitted source pins')
        report = _verify_native_packet(packet, readback_path)
        report['schema'] = 'figma-flow-native-selected-production-verification-v1'
        report['source_packet'] = _lazy('design_directions').pin(packet_path)
        report['sourceSelection'] = packet['sourceSelection']
        return report
    except (ValueError,KeyError,TypeError,OSError,IndexError,AttributeError) as error:
        return {'passed':False,'scope':'selected-production','production_admitted':True,'errors':[str(error)]}


def ui_html(pair=None, night_demo=False, review=None):
    if review and review.get('scope') == 'selected-production':
        if pair or night_demo: raise ValueError('Selected production is not an exploratory receiver/demo')
        from plugin_panel import render_app
        candidate = review['candidates'][0]
        previews = [{'viewport':viewport,'src':'data:image/png;base64,'+data} for viewport,data in review_thumbnails(review,candidate)]
        model = {'candidates':[{'title':candidate['title'],'previews':previews}], 'pair':None,
                 'filePinned':bool(review.get('fileKey')), 'pageName':review_page_name(review),
                 'selectedProduction':True,'scope':review['scope'],'sourceSelection':review['sourceSelection']}
        return render_app('review',model).replace('</head>','<script>\nconst PAIR = null;\n</script></head>',1)
    messages = json.loads((PLUGIN / 'figma-bridge' / REVIEW_CATALOG).read_bytes())

    def text(key, **params):
        return escape(review_text(messages, 'review.' + key, 'ko', **params))

    def localized(tag, key, **params):
        attributes = ' data-i18n="review.' + key + '"'
        if params:
            attributes += ' data-i18n-params="' + escape(json.dumps(params, ensure_ascii=False), quote=True) + '"'
        return '<' + tag + attributes + '>' + text(key, **params) + '</' + tag + '>'

    candidates = review.get('candidates', []) if review else []
    context = localized('h1', 'heading', count=len(candidates)) if candidates else localized('h1', 'emptyHeading')
    context += '<p>' + escape(' · '.join(str(candidate['title']) for candidate in candidates)) + '</p>' if candidates else localized('p', 'emptyNames')
    target = localized('span', 'exactFile' if review and review.get('fileKey') else 'currentFile')
    page = localized('span', 'reviewPage')
    if review and review.get('packet_sha256'):
        native_page = review_page_name(review, messages)
        page = localized('span', 'pageLabel') + ': <span>' + escape(native_page) + '</span>'
    references = []
    for candidate in candidates:
        title = str(candidate['title'])
        previews = []
        for viewport, encoded in review_thumbnails(review, candidate):
            params = escape(json.dumps({'name': title, 'viewport': messages['review.' + viewport]['ko']}, ensure_ascii=False), quote=True)
            previews.append('<figure><img loading="lazy" src="data:image/png;base64,' + encoded + '" alt="' + text('previewAlt', name=title, viewport=messages['review.' + viewport]['ko']) + '" data-preview-name="' + escape(title, quote=True) + '" data-preview-viewport="' + viewport + '" data-i18n-alt="review.previewAlt" data-i18n-params="' + params + '"><figcaption><span data-i18n="review.previewLabel" data-preview-label="' + viewport + '">' + text('previewLabel', viewport=messages['review.' + viewport]['ko']) + '</span></figcaption></figure>')
        references.append('<article class="review-reference panel-preview"><h3>' + escape(title) + '</h3><div class="review-previews">' + (''.join(previews) or localized('p', 'noPreview')) + '</div></article>')
    pair_json = json.dumps(pair).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    html = '''<!doctype html><html lang="ko" data-flow-view="review"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>/* FIGMA_FLOW_PANEL_CSS */
/* REVIEW_STYLES */</style>
<body class="panel">
<!-- FLOW_SHELL -->
<main class="workspace">
<section class="intro">__REVIEW_CONTEXT__</section>
<div class="review-references">__REFERENCES__</div>
<section class="work-section"><h2 data-i18n="review.createStep">__CREATE_STEP__</h2><p class="metadata">__REVIEW_SCOPE__</p><p data-i18n="review.createBody">__CREATE_BODY__</p><div class="actions"><button class="primary" id="make" data-i18n-aria="review.make" aria-label="__MAKE__">__MAKE__</button></div></section>
<section class="work-section"><h2 class="review-step" data-i18n="review.readStep">__READ_STEP__</h2><!-- FLOW_STATUS --><details class="details" id="status-details" hidden><summary data-i18n="review.details">__DETAILS__</summary><pre id="status"></pre></details></section>
<section class="work-section"><h2 data-i18n="review.saveStep">__SAVE_STEP__</h2>__SAVE_BODY__<div class="actions"><button class="secondary" id="save" disabled data-i18n-aria="review.save" aria-label="__SAVE__">__SAVE__</button></div></section>
<p class="metadata" data-i18n="review.boundary">__BOUNDARY__</p>
</main>
<script>
const PAIR = __PAIR__;
const t = (key, params) => FlowUI.t('review.' + key, params);
let result = null;
let resultKind = null;
let receiptOutcome = null;
let receiptDetails = '';
let persistenceFailed = false;
let nativeBusy = false;
let currentStatus = ['ready', 'readyTitle', 'readyBody', ''];
const makeButton = document.getElementById('make');
const saveButton = document.getElementById('save');
const status = document.getElementById('status');
const statusDetails = document.getElementById('status-details');
const localeSelect = document.getElementById('workspace-locale');
function showStatus(state, title, body, details = '') {
  currentStatus = [state, title, body, details];
  FlowPanel.status({region:'status-panel',title:'status-title',body:'status-body',state,titleText:t(title),bodyText:t(body)});
  const detailText = typeof details === 'string' ? details : FlowUI.t(details.key);
  status.textContent = detailText;
  statusDetails.hidden = !detailText;
}
function setBusy(busy) {
  if (typeof busy === 'boolean') nativeBusy = busy;
  const waiting = nativeBusy || (PAIR && resultKind === 'readback' && receiptOutcome === null && !persistenceFailed);
  makeButton.disabled = !!waiting;
  makeButton.textContent = t(waiting ? 'makeBusy' : 'make');
  makeButton.setAttribute('aria-label', makeButton.textContent);
}
function refreshLocale() {
  FlowUI.apply();
  localeSelect.value = FlowUI.locale;
  setBusy();
  saveButton.textContent = t(resultKind === 'failure' ? 'saveFailure' : 'save');
  saveButton.setAttribute('aria-label', saveButton.textContent);
  showStatus(...currentStatus);
  document.querySelectorAll('[data-preview-viewport]').forEach(image => {
    const viewport = t(image.dataset.previewViewport);
    const params = {name:image.dataset.previewName, viewport};
    image.dataset.i18nParams = JSON.stringify(params);
    image.setAttribute('alt', t('previewAlt', params));
  });
  document.querySelectorAll('[data-preview-label]').forEach(label => {
    const params = {viewport:t(label.dataset.previewLabel)};
    label.dataset.i18nParams = JSON.stringify(params);
    label.textContent = t('previewLabel', params);
  });
}
window.addEventListener('flow:locale', refreshLocale);
function showReadbackStatus() {
  if (receiptOutcome !== null) {
    showStatus(receiptOutcome ? 'success' : 'error', receiptOutcome ? 'verifiedTitle' : 'rejectedTitle',
      receiptOutcome ? 'verifiedBody' : 'rejectedBody', receiptDetails);
  } else {
    showStatus(PAIR ? 'busy' : 'success', PAIR ? 'sendingTitle' : 'readTitle', PAIR ? 'sendingBody' : 'readBody');
  }
}
makeButton.onclick = () => {
  result = null;
  resultKind = null;
  receiptOutcome = null;
  receiptDetails = '';
  persistenceFailed = false;
  setBusy(true);
  saveButton.disabled = true;
  saveButton.className = 'secondary';
  makeButton.className = 'primary';
  saveButton.textContent = t('save');
  saveButton.setAttribute('aria-label', saveButton.textContent);
  showStatus('busy', 'creatingTitle', 'creatingBody');
  parent.postMessage({pluginMessage: {type: 'draft-review', locale: FlowUI.locale}}, '*');
};
saveButton.onclick = () => {
  if (!result) return;
  const anchor = document.createElement('a');
  const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], {type: 'application/json'}));
  anchor.href = url;
  anchor.download = resultKind === 'failure' ? 'figma-direction-review-failure.json' : 'figma-direction-review-readback.json';
  anchor.click();
  URL.revokeObjectURL(url);
};
window.onmessage = async event => {
  const message = event.data && event.data.pluginMessage;
  if (!message) return;
  if (message.type === 'status') {
    setBusy(!!message.busy);
    const details = message.messageKey ? {key: message.messageKey} : message.message;
    if (resultKind === 'failure' || persistenceFailed) return;
    if (resultKind === 'readback' && receiptOutcome !== null) {
      showReadbackStatus();
    } else if (message.state === 'error') {
      showStatus('error', resultKind === 'readback' ? 'rejectedTitle' : 'generationFailed', 'errorBody', details);
    } else if (resultKind === 'readback') {
      showReadbackStatus();
    } else if (message.busy) {
      showStatus('busy', 'creatingTitle', 'creatingBody', details);
    } else {
      showStatus('ready', 'createdTitle', 'readyBody', details);
    }
    return;
  }
  if (message.type === 'geometry-failure') {
    const diagnostic = message.data;
    if (!diagnostic || diagnostic.schema !== 'figma-flow-native-geometry-failure-v1' || diagnostic.passed !== false) return;
    result = diagnostic;
    resultKind = 'failure';
    saveButton.disabled = false;
    saveButton.className = 'primary';
    makeButton.className = 'secondary';
    saveButton.textContent = t('saveFailure');
    saveButton.setAttribute('aria-label', saveButton.textContent);
    showStatus('error', 'geometryTitle', 'geometryBody', JSON.stringify(diagnostic, null, 2));
    return;
  }
  if (message.type !== 'readback') return;
  result = message.data;
  resultKind = 'readback';
  saveButton.disabled = false;
  saveButton.className = 'primary';
  makeButton.className = 'secondary';
  saveButton.textContent = t('save');
  saveButton.setAttribute('aria-label', saveButton.textContent);
  showReadbackStatus();
  setBusy();
  if (!PAIR) return;
  try {
    const response = await fetch(PAIR.url, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + PAIR.capability},
      body: JSON.stringify(message.data)
    });
    const receipt = await response.json();
    if (!response.ok && receipt.passed !== false) throw Error(receipt.errors?.join('; ') || receipt.error || response.status);
    receiptOutcome = response.ok && receipt.passed === true;
    receiptDetails = receiptOutcome ? '' : JSON.stringify(receipt, null, 2);
    setBusy();
    showReadbackStatus();
    parent.postMessage({pluginMessage: {type: 'receipt', passed: receipt.passed, locale: FlowUI.locale}}, '*');
  } catch (error) {
    persistenceFailed = true;
    setBusy();
    showStatus('error', 'deliveryTitle', 'deliveryBody', String(error));
  }
};
refreshLocale();
</script></body></html>'''
    filled = (html.replace('/* REVIEW_STYLES */', _lazy('report_css')('draft')).replace('__PAIR__', pair_json).replace('__REVIEW_SCOPE__', target + ' / ' + page)
              .replace('__REVIEW_CONTEXT__', context).replace('__REFERENCES__', ''.join(references))
              .replace('__SAVE_BODY__', localized('p', 'saveBodyPaired' if pair else 'saveBodyPortable'))
              .replace('__CREATE_STEP__', text('createStep')).replace('__CREATE_BODY__', text('createBody'))
              .replace('__MAKE__', text('make')).replace('__READ_STEP__', text('readStep'))
              .replace('__DETAILS__', text('details')).replace('__SAVE_STEP__', text('saveStep'))
              .replace('__SAVE__', text('save')).replace('__BOUNDARY__', text('boundary')))
    return _lazy('render_panel')(filled)


def main():
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
    build=commands.add_parser('prepare');build.add_argument('--manifest',type=Path);build.add_argument('--out',type=Path,required=True);build.add_argument('--register-night',action='store_true');build.add_argument('--port',type=int,default=local_endpoint.DEFAULT_PORTS['draftReview']);build.add_argument('--layout',type=Path);build.add_argument('--file-key');build.add_argument('--plugin-id');build.add_argument('--selection',type=Path);build.add_argument('--product-graph',type=Path);build.add_argument('--change-request',type=Path)
    verify=commands.add_parser('verify');verify.add_argument('--manifest',type=Path,required=True);verify.add_argument('--readback',type=Path,required=True)
    production=commands.add_parser('verify-production');production.add_argument('--packet',type=Path,required=True);production.add_argument('--readback',type=Path,required=True)
    serve=commands.add_parser('serve');serve.add_argument('--packet',type=Path,required=True);serve.add_argument('--out',type=Path,required=True);serve.add_argument('--port',type=int,default=local_endpoint.DEFAULT_PORTS['draftReview']);serve.add_argument('--pair-dir',type=Path,required=True)
    args=parser.parse_args()
    try:
        _run(parser,args)
    except (OSError,ValueError,KeyError,TypeError)as exc:
        print(json.dumps({'passed':False,'error':str(exc)},ensure_ascii=False),file=sys.stderr);sys.exit(1)


def _run(parser,args):
    if args.command=='prepare':print(json.dumps(prepare(args.manifest,args.out,args.register_night,args.port,args.layout,args.file_key,args.plugin_id,night_demo=args.register_night,selection_path=args.selection,product_graph=args.product_graph,change_request=args.change_request),ensure_ascii=False))
    elif args.command=='verify-production':
        result=verify_native_production(args.packet,args.readback);print(json.dumps(result,ensure_ascii=False,indent=2));sys.exit(0 if result['passed']else 2)
    elif args.command=='verify':
        result=verify_native_review(args.manifest,args.readback);print(json.dumps(result,ensure_ascii=False,indent=2));sys.exit(0 if result['passed']else 2)
    else:
        packet=json.loads(args.packet.read_text());current=make_packet(packet['manifest'],packet['layout_pin']['path'],packet['fileKey'])
        if {k:v for k,v in packet.items() if k!='prepared_at'}!={k:v for k,v in current.items() if k!='prepared_at'}:
            parser.error('Prepared draft packet no longer matches the reviewed layout, importer, target or inputs')
        capability=(args.pair_dir/'capability').read_text().strip()
        if not re.fullmatch(r'[0-9a-f]{64}', capability):parser.error('Valid local pairing is required')
        args.out.mkdir(parents=True,exist_ok=True)
        with _lazy('HTTPServer')((local_endpoint.BIND_HOST,args.port),_lazy('DraftReceiver'))as server:
            server.packet=args.packet.resolve();server.output=args.out.resolve();server.capability=capability;print('Figma draft-only receiver '+str(args.port),flush=True);server.serve_forever()


if __name__=='__main__':main()
