"""Prepare a bounded, pinned Web-to-Figma native design import."""

import schema_ids
import base64
import hashlib
import copy
if __package__:
    from .graph_document import decode_json
else:
    from graph_document import decode_json

import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

SCRIPT_ROOT = Path(__file__).resolve().parents[1] / 'skills/draftmaru/scripts'
sys.path.insert(0, str(SCRIPT_ROOT))
import color_values
import private_io
import runtime_limits
from web_design_media import SVG_ATTRS, SVG_LOOK, valid_png

WL = runtime_limits.WEB_DESIGN
SCHEMA = schema_ids.ID['webDesign']
CAROUSEL_TRIGGERS = {'next', 'previous', 'swipe_left', 'swipe_right', 'autoplay'}
KINDS = {'frame', 'text', 'component', 'image', 'video', 'vector', 'annotation'}
COLORS = color_values.HEX_COLOR_RE
SEMANTIC_FIELDS = frozenset((
    'summary', 'purpose', 'journey', 'first_action', 'behavior',
    'precondition', 'result', 'failure_limits', 'platform_scope', 'source',
))

from web_design_validation import (
    _box,
    _evidence_pin,
    _validate_element_media,
    _validate_element_paint,
    _validate_element_text,
    _validate_gradient_stops,
    _validate_layout_hints,
    _validate_web_layout_grids,
    _validate_web_tokens,
    derive_repeated_carousel_images,
    image_component_signature,
    validate_capture_source,
    validate_carousel,
    validate_coverage,
    validate_disclosure,
    validate_graph,
    validate_image_component_families,
    validate_interaction_evidence,
    validate_tabs,
)




def validate_svg(svg):
    if not isinstance(svg, str) or len(svg) > WL['maxSvgChars'] or re.search(r'<!|<\?|javascript:', svg, re.I):
        raise ValueError('Bounded standalone SVG required')
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as error:
        raise ValueError('Malformed SVG vector') from error
    allowed = SVG_ATTRS
    if root.tag.split('}')[-1] != 'svg':
        raise ValueError('SVG root required')
    count = 0
    parents = {child: parent for parent in root.iter() for child in parent}
    clip_ids = set()
    clip_refs = set()
    gradient_ids = set()
    gradient_refs = set()
    safe_id = re.compile(r'[A-Za-z_][A-Za-z0-9_.-]{0,79}\Z')
    for node in root.iter():
        tag = node.tag.split('}')[-1]
        count += 1
        if tag not in allowed or count > WL['maxSvgElements'] or node.text and node.text.strip():
            raise ValueError('Unsupported SVG element or text')
        parent_tag = parents.get(node).tag.split('}')[-1] if parents.get(node) is not None else None
        if tag == 'defs' and parent_tag != 'svg':
            raise ValueError('SVG definitions must be direct root children')
        if tag == 'clipPath':
            clip_id = node.attrib.get('id')
            if parent_tag != 'defs' or not clip_id or not safe_id.fullmatch(clip_id) or clip_id in clip_ids:
                raise ValueError('SVG clip paths need unique bounded local IDs')
            clip_ids.add(clip_id)
            if any(child.tag.split('}')[-1] not in {'path', 'rect', 'circle', 'ellipse', 'polygon', 'polyline'} for child in node):
                raise ValueError('Unsupported SVG clip geometry')
        if tag in {'linearGradient', 'radialGradient'}:
            gradient_id = node.attrib.get('id')
            if parent_tag != 'defs' or not gradient_id or not safe_id.fullmatch(gradient_id) or gradient_id in clip_ids or gradient_id in gradient_ids:
                raise ValueError('SVG gradients need unique bounded local IDs')
            gradient_ids.add(gradient_id)
            if node.attrib.get('gradientUnits', 'objectBoundingBox') not in {'objectBoundingBox', 'userSpaceOnUse'}:
                raise ValueError('Unsupported SVG gradient coordinate system')
            if not 1 <= len(node) <= 32 or any(child.tag.split('}')[-1] != 'stop' for child in node):
                raise ValueError('SVG gradients need one to thirty two stops')
        if tag == 'defs' and any(child.tag.split('}')[-1] not in {'clipPath', 'linearGradient', 'radialGradient'} for child in node):
            raise ValueError('Unsupported SVG definition')
        if tag == 'stop' and len(node):
            raise ValueError('SVG gradient stops cannot have child elements')
        for key, value in node.attrib.items():
            name = key.split('}')[-1]
            if name == 'clip-path':
                match = re.fullmatch(r'url\(#([A-Za-z_][A-Za-z0-9_.-]{0,79})\)', value)
                if tag != 'g' or not match:
                    raise ValueError('SVG clip path references need a local ID on a group')
                clip_refs.add(match.group(1))
                continue
            if name in {'fill', 'stroke'} and value.startswith('url('):
                match = re.fullmatch(r'url\(#([A-Za-z_][A-Za-z0-9_.-]{0,79})\)', value)
                if not match:
                    raise ValueError('SVG paint server references need a bounded local ID')
                gradient_refs.add(match.group(1))
                continue
            if (
                name not in allowed[tag]
                or name.lower().startswith('on')
                or re.search(r'javascript:|data:|https?:|file:', value, re.I)
            ):
                raise ValueError('Unsupported or external SVG attribute')
            if name in SVG_LOOK and not re.fullmatch(SVG_LOOK[name], value):
                raise ValueError('SVG line and opacity values must be plain numbers or keywords')
            if name in {'fill-rule', 'clip-rule'} and value not in {'evenodd', 'nonzero'}:
                raise ValueError('SVG fill and clip rules must be evenodd or nonzero')
            if name in {'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r', 'fx', 'fy'} and tag in {'linearGradient', 'radialGradient'}:
                if not re.fullmatch(r'-?(?:\d+(?:\.\d*)?|\.\d+)%?', value) or abs(float(value.rstrip('%'))) > WL['maxDimension']:
                    raise ValueError('SVG gradient coordinate is outside bounded numeric values')
            if name == 'gradientUnits' and value not in {'objectBoundingBox', 'userSpaceOnUse'}:
                raise ValueError('Unsupported SVG gradient coordinate system')
            if name == 'offset':
                if not re.fullmatch(r'(?:0(?:\.\d+)?|1(?:\.0+)?|\d+(?:\.\d+)?%)', value):
                    raise ValueError('SVG gradient stop offset must be normalized')
                amount = float(value[:-1]) / 100 if value.endswith('%') else float(value)
                if not 0 <= amount <= 1:
                    raise ValueError('SVG gradient stop offset must be between zero and one')
            if name == 'stop-opacity' and (not re.fullmatch(r'(?:0(?:\.\d+)?|1(?:\.0+)?)', value) or float(value) > 1):
                raise ValueError('SVG gradient stop opacity must be between zero and one')
            if name == 'stop-color' and value.lower() not in {'black', 'white', 'currentcolor'} and not COLORS.fullmatch(value):
                raise ValueError('SVG gradient stop color must be literal')
            if (
                name in {'fill', 'stroke'}
                and value.lower() not in {'none', 'currentcolor', 'black', 'white'}
                and not COLORS.fullmatch(value)
            ):
                raise ValueError('SVG paint must use literal hex colors')
            if tag == 'line' and name == 'fill' and value != 'none':
                raise ValueError('SVG line fill must be none')
    if clip_refs - clip_ids or gradient_refs - gradient_ids:
        raise ValueError('SVG clip and gradient references must resolve locally')
    return svg


def image_signature(data, mime):
    return {
        'image/png': data.startswith(b'\x89PNG\r\n\x1a\n'),
        'image/jpeg': data.startswith(b'\xff\xd8\xff'),
        'image/webp': len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP',
    }.get(mime, False)


def video_signature(data, mime):
    return {
        'video/mp4': len(data) >= 12 and data[4:8] == b'ftyp',
        'video/webm': data.startswith(b'\x1a\x45\xdf\xa3'),
    }.get(mime, False)


def embed_local_assets(web, max_total=8_000_000):
    graph_dir = Path(web['source_graph_path']).resolve().parent
    pins = []
    total = 0
    assets = {}
    for screen in web['screens']:
        for element in screen['elements']:
            if element['kind'] not in ('image', 'video'):
                continue
            for key in (('asset', 'fallbackAsset') if element['kind'] == 'video' else ('asset',)):
                asset = element[key]
                relative = Path(asset['path'])
                path = graph_dir
                for part in relative.parts:
                    path = path / part
                    if path.is_symlink():
                        raise ValueError('Media asset path crosses a symbolic link')
                if not path.is_file() or not path.resolve().is_relative_to(graph_dir):
                    raise ValueError('Media asset must stay under the graph directory')
                data = path.read_bytes()
                valid = video_signature(data, asset['mimeType']) if key == 'asset' and element['kind'] == 'video' else image_signature(data, asset['mimeType'])
                if hashlib.sha256(data).hexdigest() != asset['sha256'] or not valid:
                    raise ValueError('Media asset hash or file signature is invalid')
                if asset['sha256'] not in assets:
                    total += len(data)
                    if len(data) > WL['maxPreviewBytes'] or total > max_total:
                        raise ValueError('Unique embedded assets exceed the 8 MB total limit')
                    assets[asset['sha256']] = base64.b64encode(data).decode('ascii')
                pins.append({'path': str(path.resolve()), 'sha256': asset['sha256']})
    web['assets'] = assets
    return pins




def _read_join_inputs(graph_path, observation_path, out_path):
    source = Path(graph_path).expanduser().absolute()
    observations_file = Path(observation_path).expanduser().absolute()
    output = Path(out_path).expanduser().absolute()
    if any(path.is_symlink() or not path.is_file() for path in (source, observations_file)):
        raise ValueError('Graph and browser observation inputs must be regular local files')
    graph_bytes, observation_bytes = source.read_bytes(), observations_file.read_bytes()
    if len(graph_bytes) > WL['maxGraphBytes'] or len(observation_bytes) > WL['maxObservationBytes']:
        raise ValueError('Bounded canonical graph and browser observation inputs required')
    graph, observations = decode_json(graph_bytes), decode_json(observation_bytes)
    if not isinstance(graph, dict) or not isinstance(observations, dict):
        raise ValueError('Canonical graph and browser observations must be JSON objects')
    if any(graph.get(key) is not None or key in graph for key in ('carousel', 'tabs', 'disclosure')):
        raise ValueError('Refusing to replace an existing canonical interaction')
    if output.parent != observations_file.parent:
        raise ValueError('Joined graph must stay beside its browser evidence so relative pins remain valid')
    return graph, observations, output


def _write_new_private_file(output: Path, payload: str, label: str) -> None:
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'Refusing to overwrite {label}: {output}')
    if output.parent.is_symlink() or private_io.has_user_symlink_ancestor(output):
        raise ValueError(f'Refusing symlinked parent directory for {label}: {output.parent}')
    private_io.write_private_new(output.parent.resolve(strict=True) / output.name, payload)


def _write_joined_graph(output, graph):
    validate_interaction_evidence(output, graph)
    payload = json.dumps(graph, ensure_ascii=False, allow_nan=False, indent=2) + '\n'
    _write_new_private_file(output, payload, 'canonical graph')
    return hashlib.sha256(output.read_bytes()).hexdigest()


def join_tab_observations(graph_path, observation_path, out_path):
    """Join observed tab clicks to an existing captured-screen graph without inferring unobserved edges."""
    graph, observations, output = _read_join_inputs(graph_path, observation_path, out_path)
    if (observations.get('schemaVersion') != 1 or not isinstance(observations.get('tabs'), dict)
            or not isinstance(observations.get('states'), list) or not isinstance(observations.get('transitions'), list)):
        raise ValueError('Versioned browser tab observations are required')
    validate_graph(graph)
    screen_ids = [state.get('id') if isinstance(state, dict) else None for state in observations['states']]
    if not 2 <= len(screen_ids) <= 16 or any(not isinstance(item, str) for item in screen_ids) or len(set(screen_ids)) != len(screen_ids):
        raise ValueError('Browser evidence must contain two to sixteen distinct tab states')
    keys = {screen_id: f'tab-{index + 1}' for index, screen_id in enumerate(screen_ids)}
    measured = observations['tabs']
    if measured.get('initialState') not in keys:
        raise ValueError('Browser evidence must name its observed initial tab state')
    transitions = []
    for index, item in enumerate(observations['transitions']):
        if not isinstance(item, dict) or item.get('from') not in keys or item.get('to') not in keys or item.get('input') != 'click':
            raise ValueError('Browser tab receipts must be clicks between known states')
        transitions.append({'id': f'edge-{index + 1}', 'from': keys[item['from']], 'to': keys[item['to']], 'trigger': 'click',
                            'controlElementId': item.get('controlElementId'), 'observed': item.get('observed'),
                            'evidence': item.get('evidence')})
    graph['tabs'] = {
        'frameKey': measured.get('frameKey'),
        'source': observations.get('source'),
        'states': [{'id': keys[state['id']], 'screenId': state['id'], 'index': index, 'label': state.get('label'),
                    'contentSha256': state.get('contentSha256'), 'capture': state.get('capture')}
                   for index, state in enumerate(observations['states'])],
        'initialState': keys[measured['initialState']],
        'transitions': transitions,
    }
    validate_graph(graph)
    graph_sha256 = _write_joined_graph(output, graph)
    return {'graph': str(output), 'state_count': len(screen_ids), 'transition_count': len(transitions),
            'graph_sha256': graph_sha256, 'status': 'compiled-not-applied'}


def join_disclosure_observations(graph_path, observation_path, out_path):
    """Join observed single-collapsible disclosure clicks to an existing captured-screen graph."""
    graph, observations, output = _read_join_inputs(graph_path, observation_path, out_path)
    if (set(observations) != {'schemaVersion', 'source', 'disclosure', 'states', 'transitions'}
            or observations.get('schemaVersion') != 1 or not isinstance(observations.get('disclosure'), dict)
            or not isinstance(observations.get('states'), list) or not isinstance(observations.get('transitions'), list)):
        raise ValueError('Versioned browser disclosure observations are required')
    validate_graph(graph)
    screen_ids = [state.get('id') if isinstance(state, dict) else None for state in observations['states']]
    if not 2 <= len(screen_ids) <= 16 or any(not isinstance(item, str) for item in screen_ids) or len(set(screen_ids)) != len(screen_ids):
        raise ValueError('Browser evidence must contain two to sixteen distinct disclosure states')
    keys = {screen_id: f'disclosure-{index + 1}' for index, screen_id in enumerate(screen_ids)}
    measured = observations['disclosure']
    if set(measured) != {'frameKey', 'mode', 'initialState', 'items'}:
        raise ValueError('Browser disclosure header must declare frameKey, mode, initialState, and items')
    if not isinstance(measured.get('initialState'), str) or measured['initialState'] not in keys:
        raise ValueError('Browser evidence must name its observed initial disclosure state')
    for state in observations['states']:
        if set(state) != {'id', 'label', 'expandedItem', 'answerSha256', 'contentSha256', 'capture'}:
            raise ValueError('Browser disclosure states need exact state, answer, content, and capture fields')
    transitions = []
    for index, item in enumerate(observations['transitions']):
        if (not isinstance(item, dict)
                or set(item) != {'from', 'to', 'input', 'action', 'itemLabel', 'autoClosedItem', 'controlElementId', 'observed', 'evidence'}
                or not isinstance(item.get('from'), str) or not isinstance(item.get('to'), str)
                or item['from'] not in keys or item['to'] not in keys or item.get('input') != 'click'):
            raise ValueError('Browser disclosure receipts must be clicks between known states')
        transitions.append({
            'id': f'edge-{index + 1}',
            'from': keys[item['from']],
            'to': keys[item['to']],
            'trigger': 'click',
            'action': item.get('action'),
            'itemLabel': item.get('itemLabel'),
            'autoClosedItem': item.get('autoClosedItem'),
            'controlElementId': item.get('controlElementId'),
            'observed': item.get('observed'),
            'evidence': item.get('evidence'),
        })
    graph['disclosure'] = {
        'frameKey': measured.get('frameKey'),
        'mode': measured.get('mode'),
        'items': measured.get('items'),
        'source': observations.get('source'),
        'states': [{
            'id': keys[state['id']],
            'screenId': state['id'],
            'index': index,
            'label': state.get('label'),
            'expandedItem': state.get('expandedItem'),
            'answerSha256': state.get('answerSha256'),
            'contentSha256': state.get('contentSha256'),
            'capture': state.get('capture'),
        } for index, state in enumerate(observations['states'])],
        'initialState': keys[measured['initialState']],
        'transitions': transitions,
    }
    validate_graph(graph)
    graph_sha256 = _write_joined_graph(output, graph)
    return {
        'graph': str(output),
        'state_count': len(screen_ids),
        'transition_count': len(transitions),
        'graph_sha256': graph_sha256,
        'status': 'compiled-not-applied',
    }


def join_carousel_observations(graph_path, observation_path, out_path):
    """Join bounded browser interaction receipts to an existing captured-screen graph."""
    graph, observations, output = _read_join_inputs(graph_path, observation_path, out_path)
    if (not isinstance(observations, dict) or observations.get('schemaVersion') != 1
            or not isinstance(observations.get('carousel'), dict)
            or not isinstance(observations.get('states'), list)
            or not isinstance(observations.get('transitions'), list)):
        raise ValueError('Versioned browser carousel observations are required')
    captured_screens = validate_graph(graph)
    measured = observations['carousel']
    state_ids = measured.get('stateIds')
    states_by_id = {state.get('id'): state for state in observations['states']
                    if isinstance(state, dict) and isinstance(state.get('id'), str)}
    if (not isinstance(state_ids, list) or not 2 <= len(state_ids) <= 16
            or any(not isinstance(state_id, str) for state_id in state_ids) or len(set(state_ids)) != len(state_ids)
            or len(observations['states']) != len(state_ids) or set(states_by_id) != set(state_ids)):
        raise ValueError('Browser evidence must contain two to sixteen ordered carousel states')
    for index, state in enumerate(observations['states']):
        if (not isinstance(state, dict) or state.get('id') != state_ids[index]
                or ('index' in state and (type(state['index']) is not int or state['index'] != index))):
            raise ValueError('Browser state records must match the declared state order and indices')
    screen_ids = {screen['id'] for screen in captured_screens}
    if not set(state_ids) <= screen_ids:
        raise ValueError('Each observed carousel state must have its captured canonical WEB screen')
    index_by_id = {screen_id: index for index, screen_id in enumerate(state_ids)}
    state_keys = {screen_id: f'feature-{index + 1}' for screen_id, index in index_by_id.items()}
    transitions = []
    for index, item in enumerate(observations['transitions']):
        if not isinstance(item, dict):
            raise ValueError('Browser transition receipt must be an object')
        source_id = item.get('from')
        target_id = item.get('to')
        raw_trigger = item.get('input')
        if type(item.get('observed')) is not bool:
            raise ValueError('Browser transition receipt must mark observed status as a boolean')
        if not all(isinstance(value, str) for value in (source_id, target_id, raw_trigger)):
            raise ValueError('Browser transition receipt must use string state and input IDs')
        trigger = {'swipe-left': 'swipe_left', 'swipe_right': 'swipe_right', 'swipe-right': 'swipe_right',
                   'swipe_left': 'swipe_left', 'next': 'next', 'previous': 'previous', 'autoplay': 'autoplay'}.get(raw_trigger)
        if source_id not in state_keys or target_id not in state_keys or trigger is None:
            raise ValueError('Browser transition receipt must name known states and supported input')
        transition = {'id': f"edge-{index + 1}", 'from': state_keys[source_id], 'to': state_keys[target_id],
                      'trigger': trigger, 'observed': item['observed']}
        evidence = item.get('evidence')
        if evidence is not None:
            transition['evidence'] = evidence
        transitions.append(transition)
    wrap = measured.get('wrap')
    if isinstance(wrap, dict):
        manual_wrap, autoplay_wrap = wrap.get('manual'), wrap.get('autoplay')
    else:
        manual_wrap, autoplay_wrap = measured.get('manualWrap'), measured.get('wrapAutoplay')
    if type(manual_wrap) is not bool or type(autoplay_wrap) is not bool:
        raise ValueError('Browser evidence must explicitly establish manual and autoplay wrap behavior')
    active_id = measured.get('initialState')
    if not isinstance(active_id, str) or active_id not in state_keys:
        raise ValueError('Browser evidence must name its observed initial state')
    rail = measured.get('rail')
    rail_bounds = rail.get('rect') if isinstance(rail, dict) else None
    autoplay_enabled = measured.get('autoplayEnabled', type(measured.get('intervalMs')) is int and measured['intervalMs'] > 0)
    if type(autoplay_enabled) is not bool:
        raise ValueError('Browser autoplay enabled state must be boolean')
    carousel = {
        'frameKey': measured.get('frameKey'),
        'source': observations.get('source'),
        'states': [{'id': state_keys[screen_id], 'screenId': screen_id, 'index': index,
                    'railBounds': rail_bounds, 'capture': states_by_id[screen_id].get('capture')}
                   for index, screen_id in enumerate(state_ids)],
        'initialState': state_keys[active_id],
        'autoplay': {'enabled': autoplay_enabled,
                     'intervalMs': measured.get('intervalMs')},
        'wrap': {'manual': manual_wrap, 'autoplay': autoplay_wrap},
        'transitions': transitions,
        **({'controls': measured['controls']} if 'controls' in measured else {}),
    }
    graph['carousel'] = carousel
    shared_image_main_count = derive_repeated_carousel_images(graph)
    screens = validate_graph(graph)
    screens_by_id = {screen['id']: screen for screen in screens}
    for state_id in state_ids:
        layout = screens_by_id[state_id]['layout']
        if (layout['width'] != observations['source'].get('viewport', {}).get('width')
                or layout['height'] != observations['source'].get('viewport', {}).get('height')):
            raise ValueError('Captured screen dimensions must match the browser observation viewport')
    if len({screen['id'] for screen in screens} & set(state_ids)) != len(state_ids):
        raise ValueError('Canonical graph carousel must resolve every captured state screen')
    graph_sha256 = _write_joined_graph(output, graph)
    return {'graph': str(output), 'state_count': len(state_ids), 'transition_count': len(transitions),
            'shared_image_main_count': shared_image_main_count,
            'graph_sha256': graph_sha256, 'status': 'compiled-not-applied'}


def build_plan(graph_path, file_key, page_id, out, screen_ids=None, preview_width=None, readback_scope='page'):
    source = Path(graph_path).expanduser().absolute()
    if source.is_symlink() or not source.is_file():
        raise ValueError('Canonical graph must be a regular local file')
    raw = source.read_bytes()
    if len(raw) > WL['maxGraphBytes']:
        raise ValueError('Bounded source graph required')
    graph = decode_json(raw)
    screens = validate_graph(graph)
    if screen_ids:
        unknown = set(screen_ids) - {screen['id'] for screen in screens}
        if unknown:
            raise ValueError('Requested WEB screen ID is not in source graph: ' + ', '.join(sorted(unknown)))
        screens = [screen for screen in screens if screen['id'] in set(screen_ids)]
    if len(screens) > 16:
        raise ValueError('Select at most sixteen screens per native edit with --screen')
    if preview_width is not None and (type(preview_width) is not int or not 360 <= preview_width <= 480):
        raise ValueError('Preview width must be between 360 and 480 pixels')
    screens = copy.deepcopy(screens)
    web = {
        'schema': SCHEMA,
        'graph_id': graph['id'],
        'graph_sha256': hashlib.sha256(raw).hexdigest(),
        'source_graph_path': str(source.resolve()),
        'screens': screens,
    }
    if graph.get('carousel') is not None:
        carousel = copy.deepcopy(graph['carousel'])
        if not {state['screenId'] for state in carousel['states']} <= {screen['id'] for screen in screens}:
            raise ValueError('Selected screens must include every carousel state')
        web['carousel'] = carousel
    if graph.get('tabs') is not None:
        if not {state['screenId'] for state in graph['tabs']['states']} <= {screen['id'] for screen in screens}:
            raise ValueError('Selected screens must include every tab state')
        web['tabs'] = copy.deepcopy(graph['tabs'])
    if graph.get('disclosure') is not None:
        if not {state['screenId'] for state in graph['disclosure']['states']} <= {screen['id'] for screen in screens}:
            raise ValueError('Selected screens must include every disclosure state')
        web['disclosure'] = copy.deepcopy(graph['disclosure'])
    for opt_key in ('web_tokens', 'web_token_modes', 'auto_layout_grids', 'component_library_section'):
        if opt_key in graph:
            web[opt_key] = copy.deepcopy(graph[opt_key])
    if readback_scope not in ('page', 'screens'):
        raise ValueError('Unknown web design readback scope')
    if readback_scope == 'screens':
        web['readback_scope'] = readback_scope
    if preview_width is not None:
        web['preview_width'] = preview_width
    plan = {
        'schema': schema_ids.ID['nativeEditPlan'],
        'file_key': file_key,
        'page_id': page_id,
        'web_design': web,
    }
    output = Path(out).expanduser().absolute()
    _write_new_private_file(
        output,
        json.dumps(plan, ensure_ascii=False, allow_nan=False, indent=2) + '\n',
        'web design plan',
    )
    return {
        'plan': str(output),
        'screen_count': len(screens),
        'graph_sha256': plan['web_design']['graph_sha256'],
        'status': 'prepared-not-executed',
    }


def preflight(stage='all', *, graph_path=None, capture_path=None, plan_path=None, receipt_path=None, screen_spec_path=None):
    """Report staged web-design input readiness and separate acceptance statuses."""
    valid_stages = ('capture', 'graph', 'apply', 'screen-spec', 'all')
    if stage not in valid_stages:
        raise ValueError(f'stage must be one of: {", ".join(valid_stages)}')
    wanted = {'capture', 'graph', 'apply', 'screen-spec'} if stage == 'all' else {stage}
    stages = {}
    errors = []
    graph_data = None
    receipt_data = None

    if 'capture' in wanted:
        if capture_path is None:
            stages['capture'] = {'ok': True, 'status': 'not-provided'}
        else:
            cp = Path(capture_path)
            if not cp.is_file():
                stages['capture'] = {'ok': False, 'status': 'missing'}
                errors.append(f'capture file missing: {cp}')
            else:
                try:
                    decode_json(cp.read_bytes())
                    stages['capture'] = {'ok': True, 'status': 'ready'}
                except (OSError, ValueError) as exc:
                    stages['capture'] = {'ok': False, 'status': 'invalid', 'error': str(exc)}
                    errors.append(f'capture invalid: {exc}')

    if 'graph' in wanted or (graph_path is not None and ('apply' in wanted or 'screen-spec' in wanted)):
        if graph_path is None:
            if 'graph' in wanted:
                stages['graph'] = {'ok': False, 'status': 'missing'}
                errors.append('graph file required')
        else:
            gp = Path(graph_path)
            if not gp.is_file():
                if 'graph' in wanted:
                    stages['graph'] = {'ok': False, 'status': 'missing'}
                    errors.append(f'graph file missing: {gp}')
            else:
                try:
                    document = decode_json(gp.read_bytes())
                    graph_data = document if isinstance(document, dict) else None
                    screens = validate_graph(document)
                    if 'graph' in wanted:
                        stages['graph'] = {'ok': True, 'status': 'ready', 'screen_count': len(screens)}
                except (OSError, ValueError) as exc:
                    if 'graph' in wanted:
                        stages['graph'] = {'ok': False, 'status': 'invalid', 'error': str(exc)}
                        errors.append(f'graph invalid: {exc}')

    if receipt_path is not None:
        rp = Path(receipt_path)
        if not rp.is_file():
            if 'apply' in wanted:
                stages['apply'] = {'ok': False, 'status': 'missing'}
                errors.append(f'receipt file missing: {rp}')
        else:
            try:
                document = decode_json(rp.read_bytes())
                if not isinstance(document, dict):
                    raise ValueError('receipt must be a JSON object')
                receipt_data = document
                if 'apply' in wanted:
                    stages['apply'] = {'ok': True, 'status': 'ready', 'screen_count': len(receipt_data.get('screens') or [])}
            except (OSError, ValueError) as exc:
                if 'apply' in wanted:
                    stages['apply'] = {'ok': False, 'status': 'invalid', 'error': str(exc)}
                    errors.append(f'receipt invalid: {exc}')
    elif 'apply' in wanted:
        if plan_path is not None and Path(plan_path).is_file():
            stages['apply'] = {'ok': True, 'status': 'plan-ready-receipt-pending'}
        else:
            stages['apply'] = {'ok': False, 'status': 'missing'}
            errors.append('apply stage requires --receipt or --plan')

    section_requested = bool(graph_data and graph_data.get('component_library_section') is True)
    if not section_requested:
        section_node_status = 'not-requested'
    elif receipt_data and receipt_data.get('section_node_id'):
        section_node_status = 'present'
    else:
        section_node_status = 'missing'

    interaction_key = next((k for k in ('carousel', 'tabs', 'disclosure') if graph_data and graph_data.get(k) is not None), None)
    if not interaction_key:
        prototype_reactions_wired = 'not-requested'
    elif receipt_data and receipt_data.get(interaction_key):
        prototype_reactions_wired = 'wired'
    else:
        prototype_reactions_wired = 'missing'

    prototype_playback_status = 'unverified'

    if screen_spec_path is not None:
        sp = Path(screen_spec_path)
        if sp.is_file() and sp.stat().st_size > 0:
            native_screen_spec_status = 'ready'
            if 'screen-spec' in wanted:
                stages['screen-spec'] = {'ok': True, 'status': 'ready'}
        else:
            native_screen_spec_status = 'missing'
            if 'screen-spec' in wanted:
                stages['screen-spec'] = {'ok': False, 'status': 'missing'}
                errors.append(f'screen-spec file missing or empty: {sp}')
    else:
        native_screen_spec_status = 'not-requested' if 'screen-spec' not in wanted else 'missing'
        if 'screen-spec' in wanted:
            stages['screen-spec'] = {'ok': False, 'status': 'missing'}
            errors.append('screen-spec stage requires --screen-spec')

    return {
        'schema': 'draftmaru-web-design-preflight-v1',
        'stage': stage,
        'ok': not errors,
        'stages': stages,
        'errors': errors,
        'section_node_status': section_node_status,
        'prototype_reactions_wired': prototype_reactions_wired,
        'prototype_playback_status': prototype_playback_status,
        'native_screen_spec_status': native_screen_spec_status,
    }


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    pf = sub.add_parser('preflight', help='Check staged readiness and separate acceptance statuses')
    pf.add_argument('--stage', choices=('capture', 'graph', 'apply', 'screen-spec', 'all'), default='all')
    pf.add_argument('--graph', type=Path)
    pf.add_argument('--capture', type=Path)
    pf.add_argument('--plan', type=Path)
    pf.add_argument('--receipt', type=Path)
    pf.add_argument('--screen-spec', type=Path)
    args = parser.parse_args(argv)
    try:
        result = preflight(
            stage=args.stage,
            graph_path=args.graph,
            capture_path=args.capture,
            plan_path=args.plan,
            receipt_path=args.receipt,
            screen_spec_path=args.screen_spec,
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ok'] else 2


if __name__ == '__main__':
    sys.exit(main())
