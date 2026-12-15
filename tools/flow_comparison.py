"""Describe two validated reads of the same flow, without publishing native identities."""
from datetime import datetime
import math
import re

MAX_DETAILS = 50
METRICS = ('x', 'y', 'width', 'height', 'fontSize')


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _issues(before, after):
    return {
        'opened': sorted(set(after) - set(before)),
        'resolved': sorted(set(before) - set(after)),
        'remaining': sorted(set(before) & set(after)),
    }


def _names(screen):
    result = {}
    for element in screen['elements']:
        text = element.get('text', {}).get('characters') or element.get('name')
        result[element['id']] = text[:96] if isinstance(text, str) else None
    return result


def _layers(before, after, labels, old_mains, new_mains):
    """Parent-relative positions are comparable only while the parent stays the same."""
    changes = []
    omitted = 0

    def add(node, field, earlier=None, later=None):
        nonlocal omitted
        if len(changes) >= MAX_DETAILS:
            omitted += 1
            return
        element = node.get('elementId')
        if element not in labels:
            element = None
        changes.append({'element': element, 'label': labels.get(element), 'field': field,
                        'before': earlier, 'after': later})

    positioned = 0
    unavailable = set()
    for key, node in before.items():
        current = after.get(key)
        if current is None:
            add(node, 'removed')
            continue
        if node.get('elementId') != current.get('elementId'):
            add(node, 'replaced')
            continue
        moved_parent = node['parentId'] != current['parentId']
        if moved_parent:
            add(node, 'reparented')
        if key in old_mains and key in new_mains and old_mains[key] != new_mains[key]:
            add(node, 'main')
        if not moved_parent and all(_number(n.get(k)) for n in (node, current) for k in ('x', 'y')):
            positioned += 1
        for field in METRICS:
            if moved_parent and field in ('x', 'y'):
                continue
            a, b = node.get(field), current.get(field)
            if field == 'fontSize' and (node['type'] != 'TEXT' or current['type'] != 'TEXT'):
                continue
            if not (_number(a) and _number(b)):
                unavailable.add(field)
            elif abs(a - b) > .01:
                add(node, field, a, b)
        for field in ('type', 'fillTypes', 'effectTypes', 'isMask'):
            if field not in node or field not in current:
                unavailable.add(field)
                continue
            if node[field] == current[field]:
                continue
            a, b = node[field], current[field]
            if field == 'isMask':
                if type(a) is not bool or type(b) is not bool:
                    raise ValueError('Invalid mask evidence')
            else:
                for value in (a, b):
                    values = [value] if field == 'type' else value
                    if not isinstance(values, list) or not all(isinstance(v, str) and re.fullmatch('[A-Z_]{1,64}', v) for v in values):
                        raise ValueError('Invalid layer type evidence')
            add(node, field, a, b)
    for key, node in after.items():
        if key not in before:
            add(node, 'added')
    geometry = 'unavailable' if not positioned else 'full' if positioned == len(before) == len(after) else 'partial'
    return {'geometry': geometry, 'unavailable_fields': sorted(unavailable), 'changes': changes, 'omitted': omitted}


def _main_map(read):
    return {m['instance_id']: m['main_id'] for row in read['web_design']['screens']
            for m in (row.get('component_mains') or []) if m.get('instance_id') and m.get('main_id')}


def compare(screens, before, after, notes=None):
    old_read, new_read = before.source, after.source
    old_report, report = before.report, after.report
    if (any(r.get('readback_scope') != 'screens' for r in (old_read, new_read))
            or any(old_read[key] != new_read[key] for key in ('fileKey', 'pageId', 'schema'))
            or old_read['native_edit']['plan_sha256'] != new_read['native_edit']['plan_sha256']):
        raise ValueError('Compare two screen-scoped reads of the same plan, file and page')
    def stamp(read):
        return datetime.fromisoformat(read['observed_at'].replace('Z', '+00:00'))
    if stamp(old_read) >= stamp(new_read):
        raise ValueError('The baseline must have been observed before the current read')

    old_mains, new_mains = _main_map(old_read), _main_map(new_read)
    global_issues = _issues(old_report['issues'], report['issues'])
    summary = {'observed_at': old_read['observed_at'], 'entry': old_report['entry'], 'changed': [],
               'global': global_issues, **dict.fromkeys(global_issues, 0)}
    report['comparison'] = summary
    labels = {sid: _names(screen) for sid, screen in screens.items()}
    current = {s['id']: s for s in report['screens']}
    for previous in old_report['screens']:
        sid = previous['id']
        screen = current[sid]
        geometry = screen.get('text_geometry', {}).get('status')
        if geometry == 'unavailable' and previous.get('text_geometry', {}).get('status') in ('current', 'failed', 'unverified'):
            if 'text_geometry_unverified' not in screen['issues']:
                screen['issues'].append('text_geometry_unverified')
            if screen['status'] == 'current':
                screen['status'] = 'unverified'
        detail = {'status': previous['status'], 'changes': [], 'notes': [], 'omitted': 0, 'geometry': 'unavailable', 'unavailable_fields': []}
        if sid in before.owned and sid in after.owned:
            detail.update(_layers(before.owned[sid], after.owned[sid], labels[sid], old_mains, new_mains))
            if detail['changes'] and screen['status'] == previous['status'] == 'current':
                screen['issues'].append('evidence_conflict')
                screen['status'] = 'unverified'
        changed = bool(detail['changes']) or previous['status'] != screen['status']
        old_links = {edge['id']: edge['status'] for edge in previous['links']}
        for link in screen['links']:
            link['previous_status'] = old_links[link['id']]
            changed |= link['previous_status'] != link['status']
        differences = _issues(previous['issues'], screen['issues'])
        if geometry not in ('current', 'failed'):
            inconclusive = [code for code in differences['resolved'] if code.startswith('text_')]
            if inconclusive:
                detail['inconclusive'] = inconclusive
                differences['resolved'] = [code for code in differences['resolved'] if code not in inconclusive]
                changed = True
        for key, codes in differences.items():
            summary[key] += int(bool(codes))
        if changed or differences['opened'] or differences['resolved']:
            summary['changed'].append(sid)
        screen['comparison'] = {**detail, **differences}

    if notes is not None:
        if (notes['graph_sha256'], notes['initial_read_sha256'], notes['final_read_sha256']) != (
                report['graph_sha256'], before.sha256, after.sha256):
            raise ValueError('Adjustment notes do not match the exact graph and both reads')
        seen = set()
        for row in notes['after_import']:
            sid, element, delta = row['screen'], row['element'], row['delta_x']
            if (sid not in labels or element not in labels[sid] or not _number(delta) or not delta
                    or (sid, element) in seen or sid not in summary['changed']):
                raise ValueError('Adjustment notes must identify a changed screen and a unique graph element')
            seen.add((sid, element))
            current[sid]['comparison']['notes'].append(
                {'element': element, 'label': labels[sid][element], 'delta_x': delta})
