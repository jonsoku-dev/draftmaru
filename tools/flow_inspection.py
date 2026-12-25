"""Compare supplied Web Design READ evidence locally. This does not authenticate or approve it."""
import base64
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import math
from pathlib import Path
from typing import NamedTuple
import re

import runtime_limits
import schema_ids
import web_design
from flow_text_geometry import inspect_text_geometry
from graph_document import decode_json


KINDS = ('tabs', 'disclosure', 'carousel')
ROUTES = ('hotspots', 'controls', 'reactions')


def _read(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('Expected a bounded regular local file')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('File exceeds the size limit')
    return data


def _rows(value):
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise ValueError('Expected native readback rows')
    return value


def _index(rows, key):
    groups = defaultdict(list)
    for row in _rows(rows):
        if not isinstance(row.get(key), str) or not row[key]:
            raise ValueError('Missing readback identity')
        groups[row[key]].append(row)
    return groups


def _same_box(actual, expected):
    return isinstance(actual, dict) and all(
        type(actual.get(k)) in (int, float) and abs(actual[k] - v) <= .01 for k, v in expected.items())


def _connected(members, frame, page):
    root = members.get(frame, {})
    if root.get('type') != 'FRAME' or root.get('parentId') != page or page in members:
        return False
    children = defaultdict(set)
    for node in members.values():
        children[node.get('parentId')].add(node['id'])
    return _reached(frame, children) == members.keys()


def _frames(report, screens, read, receipt):
    groups = _index(receipt.get('screens', []), 'screen_id')
    if groups.keys() != screens.keys() or any(len(group) != 1 for group in groups.values()):
        report['issues'].append('screen_scope')
    scoped = read.get('readback_scope') == 'screens' and read['schema'] == schema_ids.ID['webScreenDiscovery']
    nodes = _index(read.get('nodes', []), 'id') if scoped else {}
    by_key = _index([group[0] for group in nodes.values() if len(group) == 1], 'screenKey')
    prefix = report['graph_id'] + '/'
    if not nodes or len(nodes) != len(read['nodes']) or by_key.keys() - {prefix + sid for sid in screens}:
        report['issues'].append('node_scope')

    frames, owned, masters, families = {}, {}, set(), {}
    for sid, screen in screens.items():
        row = groups[sid][0] if len(groups[sid]) == 1 else {}
        status = row.get('status')
        frame = row.get('frame_id')
        out = {'id': sid, 'title': screen['title'], 'status': 'unverified', 'issues': [],
               'instances': 0, 'masters': 0, 'links': []}
        report['screens'].append(out)
        if status == 'missing' and frame is None and not by_key.get(prefix + sid):
            out.update(status='missing', issues=['frame_missing'])
            continue
        members = {n['id']: n for n in by_key[prefix + sid]}
        if not _connected(members, frame, read['pageId']):
            out['issues'].append('frame_mapping' if members else 'node_scope')
            continue
        for n in members.values():
            if any(type(n[k]) not in (int, float) or not math.isfinite(n[k])
                   for k in ('x', 'y', 'fontSize') if k in n):
                out['issues'].append('geometry_invalid')
                break
        geometry = inspect_text_geometry(screen, frame, members)
        out['text_geometry'] = geometry
        out['issues'].extend(dict.fromkeys(f['issue'] for f in geometry['findings']))
        frames[sid] = frame
        owned[sid] = members
        local_masters = {n['id'] for n in members.values() if n['type'] == 'COMPONENT'}
        masters.update(local_masters)
        out['masters'] = len(local_masters)
        expected = {e['id']: (e['kind'], e.get('componentKey'), e['box']['height'])
                    for e in screen['elements'] if e['kind'] == 'component'
                    or (e['kind'] == 'image' and e.get('componentKey'))}
        # The mark of something that was not imported is no part of the design, and its main can lie in another import.
        marks = {e['id'] for e in screen['elements'] if e['kind'] == 'annotation'}
        components = [n for n in members.values() if n['type'] in ('COMPONENT', 'INSTANCE') and n.get('elementId') not in marks]
        if expected and Counter(n.get('elementId') for n in components) != Counter(expected.keys()):
            out['issues'].append('component_mapping')
        for node in components:
            families[node['id']] = expected.get(node.get('elementId'))
        viewport = {key: screen['layout'][key] for key in ('width', 'height')}
        editable = sum(n['type'] in ('FRAME', 'RECTANGLE', 'TEXT', 'COMPONENT', 'INSTANCE')
                       for n in members.values()) - 1
        if status == 'changed':
            out['status'] = 'changed'
            out['issues'].append('frame_changed')
        elif (status == 'current' and _same_box(members[frame], viewport) and _same_box(row.get('viewport'), viewport)
              and isinstance(row.get('scene_fingerprint'), str) and row['scene_fingerprint']
              and type(row.get('editable_node_count')) is int
              and editable == row['editable_node_count']):
            out['status'] = 'current'
        else:
            out['issues'].append('frame_mapping')

    for out in report['screens']:
        sid = out['id']
        if sid not in owned:
            continue
        marks = {e['id'] for e in screens[sid]['elements'] if e['kind'] == 'annotation'}
        marked = {n['id'] for n in owned[sid].values() if n.get('elementId') in marks}
        instances = {n['id'] for n in owned[sid].values() if n['type'] == 'INSTANCE'} - marked
        out['instances'] = len(instances)
        mains = groups[sid][0].get('component_mains')
        if isinstance(mains, list):
            mains = [m for m in mains if not isinstance(m, dict) or m.get('instance_id') not in marked]
            # A main in the component section lies in no screen. The bridge names the section, and all its instances must be one family.
            for m in mains:
                if isinstance(m, dict) and m.get('section_id') and m.get('main_id') not in families:
                    families[m['main_id']] = families.get(m.get('instance_id'))
                    masters.add(m['main_id'])
                    out['masters'] += 1
        if (not isinstance(mains, list) or len(mains) != len(instances)
                or {m.get('instance_id') for m in _rows(mains)} != instances
                or any(m.get('main_id') not in masters or families[m['instance_id']] != families[m['main_id']]
                       for m in mains)):
            if 'component_mapping' not in out['issues']:
                out['issues'].append('component_mapping')
        if out['issues'] and out['status'] == 'current':
            out['status'] = 'unverified'
    return frames, owned


def _route_matches(route, hit, edge, contract, state, screen, nodes, source, target):
    trigger = edge['trigger']
    boundary = edge['from'] == edge['to']
    node = nodes.get(hit.get('node_id'))
    if (not node or hit.get('status') != 'current' or hit.get('input') != trigger
            or hit.get('boundary') is not boundary or hit.get('destination_id') != (None if boundary else target)
            or not {'trigger', 'timeout', 'destination_id', 'transition'} <= hit.keys()):
        return False
    drag = trigger.startswith('swipe_')
    timer = trigger == 'autoplay'
    event = 'AFTER_TIMEOUT' if timer else 'ON_DRAG' if drag else 'ON_CLICK'
    timeout = contract['autoplay']['intervalMs'] / 1000 if timer and not boundary else None
    if hit['trigger'] != (None if boundary else event) or hit['timeout'] != timeout:
        return False
    transition = hit['transition']
    if drag and not boundary:
        if (not isinstance(transition, dict) or transition.get('type') != 'PUSH'
                or transition.get('direction') != ('LEFT' if trigger == 'swipe_left' else 'RIGHT')
                or not isinstance(transition.get('easing'), dict)
                or transition['easing'].get('type') != 'EASE_OUT'
                or transition.get('matchLayers', False) is not False
                or type(transition.get('duration')) not in (int, float)
                or not .2995 <= transition['duration'] <= .3005):
            return False
    elif transition is not None:
        return False
    if timer:
        return route == 'reactions' and node['id'] == source
    if trigger in ('next', 'previous'):
        element = contract['controls'][trigger + 'ElementId']
        return route == 'controls' and hit.get('element_id') == element == node.get('elementId')
    if drag:
        rail = state['railBounds']
        half = int(rail['width'] / 2 + .5)
        left = trigger == 'swipe_right'
        if hit.get('side') != ('left' if left else 'right'):
            return False
        box = dict(rail, x=rail['x'] + (0 if left else half), width=half if left else rail['width'] - half)
    else:
        box = next(e['box'] for e in screen['elements'] if e['id'] == edge['controlElementId'])
    return (route == 'hotspots' and node['type'] == 'FRAME' and node['parentId'] == source
            and _same_box(hit, box) and _same_box(node, {k: box[k] for k in ('width', 'height', 'x', 'y')
                                                        if k in ('width', 'height') or k in node}))


def _reached(entry, adjacency):
    seen, pending = {entry}, [entry]
    while pending:
        for target in adjacency[pending.pop()] - seen:
            seen.add(target)
            pending.append(target)
    return seen


def _links(report, screens, contract, flow, frames, owned):
    results = {s['id']: s for s in report['screens']}
    states = {s['id']: s for s in contract['states']}
    groups = _index(flow.get('states', []), 'state_id')
    scope = (flow.get('frame_key') == contract['frameKey'] and flow.get('initial_state') == contract['initialState']
             and all(flow.get(k) == contract.get(k) for k in ('wrap', 'autoplay')))
    if not scope or groups.keys() != states.keys():
        report['issues'].append('interaction_scope')
    if flow.get('status') != 'current':
        report['issues'].append('interaction_changed')

    actual, hits, node_counts = {}, defaultdict(list), Counter()
    expected = {e['id']: e['from'] for e in contract['transitions']}
    for key, state in states.items():
        sid = state['screenId']
        issues = results[sid]['issues']
        row = groups[key][0] if len(groups[key]) == 1 else {}
        if (not scope or sid not in frames or row.get('screen_id') != sid or row.get('frame_id') != frames[sid]
                or not all(isinstance(row.get(route), list) for route in ROUTES)):
            issues.append('state_mapping')
            continue
        actual[key] = frames[sid]
        if row.get('status') != 'current':
            issues.append('state_changed')
        for route in ROUTES:
            for hit in _rows(row[route]):
                edge_id = hit.get('edge_id')
                if expected.get(edge_id) != key and 'edge_unexpected' not in issues:
                    issues.append('edge_unexpected')
                hits[edge_id].append((key, route, hit))
                node_counts[hit.get('node_id')] += 1

    first = contract['initialState']
    start = flow.get('flow_start', {})
    if (first in actual and flow.get('flow_start_node_id') == start.get('node_id') == actual[first]
            and start.get('status') == 'current'):
        report['entry'] = states[first]['screenId']
    else:
        report['issues'].append('entry_missing')

    forward, reverse = defaultdict(set), defaultdict(set)
    for edge in contract['transitions']:
        key, dest = edge['from'], edge['to']
        sid, target = states[key]['screenId'], states[dest]['screenId']
        candidates = hits[edge['id']]
        status, issue = 'unverified', 'edge_unverified'
        if key in actual and dest in actual and edge['observed']:
            if not candidates:
                status, issue = 'missing', 'edge_missing'
            elif len(candidates) != 1 or node_counts[candidates[0][2].get('node_id')] > 1:
                status, issue = 'changed', 'edge_duplicate'
            else:
                owner, route, hit = candidates[0]
                if owner == key and _route_matches(route, hit, edge, contract, states[key], screens[sid],
                                                    owned[sid], actual[key], actual[dest]):
                    status, issue = 'current', None
                    forward[sid].add(target)
                    reverse[target].add(sid)
                else:
                    status, issue = 'changed', 'edge_changed'
        if issue and issue not in results[sid]['issues']:
            results[sid]['issues'].append(issue)
        control = edge.get('controlElementId')
        label = next((item.get('text', {}).get('characters') for item in screens[sid]['elements']
                      if item['id'] == control), None) if control else None
        label = label or edge.get('itemLabel') or states[dest].get('label') or edge['trigger']
        results[sid]['links'].append({'id': edge['id'], 'target': target, 'label': label, 'status': status})
    if report['entry']:
        for graph, issue in ((forward, 'unreachable'), (reverse, 'no_return')):
            reached = _reached(report['entry'], graph)
            for state in states.values():
                if state['screenId'] not in reached:
                    results[state['screenId']]['issues'].append(issue)


def _attach_previews(root, screens, contract, results):
    edges = {edge['id']: edge for edge in contract['transitions']}
    for state in contract['states']:
        pin = state['capture']
        data = _read(root / pin['path'], web_design.WL['maxPreviewBytes'])
        if hashlib.sha256(data).hexdigest() != pin['sha256'] or not web_design.valid_png(data):
            raise ValueError('Captured preview changed during inspection')
        sid = state['screenId']
        results[sid]['preview'] = base64.b64encode(data).decode('ascii')
        layout = screens[sid]['layout']
        width, height = layout['width'], layout['height']
        pixels = (int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big'))
        # An unrelated crop or a viewport of a long page cannot locate a control.
        if pixels[0] * height != pixels[1] * width:
            continue
        boxes = {e['id']: e['box'] for e in screens[sid]['elements']}
        for link in results[sid]['links']:
            edge = edges[link['id']]
            if link['status'] != 'current' or edge['trigger'] != 'click':
                continue
            box = boxes[edge['controlElementId']]
            if (box['x'] >= 0 and box['y'] >= 0 and box['x'] + box['width'] <= width
                    and box['y'] + box['height'] <= height):
                link['area'] = [round(100 * box[key] / size, 5)
                                for key, size in (('x', width), ('y', height), ('width', width), ('height', height))]


class _Read(NamedTuple):
    source: dict
    sha256: str
    report: dict
    owned: dict


def _inspect_read(read_path, screens, graph, digest):
    raw = _read(Path(read_path).expanduser(), runtime_limits.EVIDENCE['maxFileBytes'])
    read = decode_json(raw)
    native, receipt = read['native_edit'], read['web_design']
    scoped = read.get('schema') == schema_ids.ID['webScreenDiscovery']
    if (native.get('operation') != 'read' or native.get('applied') is not False
            or not re.fullmatch('[0-9a-f]{64}', native.get('plan_sha256', ''))
            or read.get('schema') not in (schema_ids.ID['webScreenDiscovery'], schema_ids.ID['graphNativeDiscovery'])
            or receipt.get('schema') != schema_ids.ID['webDesignReceipt']
            or receipt.get('graph_id') != graph['id'] or receipt.get('graph_sha256') != digest
            or ((scoped or 'graph_sha256' in read) and read.get('graph_sha256') != digest)
            or not all(isinstance(read.get(k), str) and read[k].strip() for k in ('fileKey', 'pageId'))
            or datetime.fromisoformat(read['observed_at'].replace('Z', '+00:00')).tzinfo is None):
        raise ValueError('Expected a native Web Design READ for this exact graph')
    kind = next((k for k in KINDS if k in graph), 'static')
    report = {'title': graph['title'], 'graph_id': graph['id'], 'graph_sha256': digest,
              'kind': kind, 'observed_at': read['observed_at'], 'entry': None, 'issues': [], 'screens': []}
    frames, owned = _frames(report, screens, read, receipt)
    if any(k in receipt and k != kind for k in KINDS):
        report['issues'].append('interaction_scope')
    if kind != 'static':
        _links(report, screens, graph[kind], receipt.get(kind, {}), frames, owned)
    return _Read(read, hashlib.sha256(raw).hexdigest(), report, owned)


def inspect_flow(graph_path, readback_path, *, include_previews=False, baseline_path=None, notes_path=None,
                 require_text_geometry=False):
    """Inspect local evidence without contacting Figma or exposing native node identities."""
    if notes_path is not None and baseline_path is None:
        raise ValueError('Adjustment notes require a baseline read')
    path = Path(graph_path).expanduser().absolute()
    raw = _read(path, web_design.WL['maxGraphBytes'])
    digest = hashlib.sha256(raw).hexdigest()
    graph = decode_json(raw)
    try:
        screens = {s['id']: s for s in web_design.validate_graph(graph)}
        web_design.validate_interaction_evidence(path, graph)
        current = _inspect_read(readback_path, screens, graph, digest)
        report = current.report
        if require_text_geometry:
            for item in report['screens']:
                if item.get('text_geometry', {}).get('status') == 'unavailable':
                    item['issues'].append('text_geometry_unverified')
                    if item['status'] == 'current':
                        item['status'] = 'unverified'
        if baseline_path is not None:
            from flow_comparison import compare
            previous = _inspect_read(baseline_path, screens, graph, digest)
            if any(item.source['schema'] != schema_ids.ID['webScreenDiscovery'] for item in (previous, current)):
                raise ValueError('Comparisons require screen-scoped READ results')
            notes = None
            if notes_path is not None:
                notes = decode_json(_read(Path(notes_path).expanduser(), web_design.WL['maxGraphBytes']))
                if not isinstance(notes, dict) or not isinstance(notes.get('after_import'), list):
                    raise ValueError('Invalid adjustment record')
            compare(screens, previous, current, notes)
        if include_previews and report['kind'] != 'static':
            _attach_previews(path.parent, screens, graph[report['kind']], {s['id']: s for s in report['screens']})
        return report
    except (KeyError, AttributeError, TypeError, IndexError, OverflowError) as exc:
        raise ValueError('Malformed Web Design graph or readback') from exc
