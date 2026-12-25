#!/usr/bin/env python3
"""Diagnose existing Figma Design files and plan rollback-safe senior refactors."""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import color_values
import graph_document
import local_endpoint
import native_schema
import private_io
import runtime_limits
import schema_ids
import token_code_scope

ID_RE = local_endpoint.NODE_ID_RE
_NUMERIC_LAYOUT_FIELDS = (
    'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
    'itemSpacing', 'counterAxisSpacing', 'gridRowGap', 'gridColumnGap',
    'cornerRadius', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight',
)
_OVERLAP_TOLERANCE = 1.5
_MOVE_TOLERANCE = 2.0


def _limits():
    return runtime_limits.LIMITS['refactor']


_finite = color_values.is_finite_number


_node_box = color_values.extract_box


def _inside_instance(node, by_id):
    cur = node
    seen = set()
    while cur and isinstance(cur, dict):
        pid = cur.get('parentId')
        if not pid or pid in seen:
            break
        seen.add(pid)
        parent = by_id.get(pid)
        if not parent:
            break
        if parent.get('type') == 'INSTANCE':
            return True
        cur = parent
    return False


def _infer_color_role(nodes_for_color, field, idx):
    if field == 'strokes':
        return f'color/stroke-{idx}', ['STROKE_COLOR']
    types = {n.get('type') for n in nodes_for_color}
    if types == {'TEXT'}:
        return f'color/ink-{idx}', ['TEXT_FILL']
    if 'TEXT' in types:
        return f'color/ink-{idx}', ['TEXT_FILL', 'FRAME_FILL', 'SHAPE_FILL']
    return f'color/surface-{idx}', ['FRAME_FILL', 'SHAPE_FILL']


def _css_var(token_name):
    return f'var({token_code_scope.css_custom_property_name(token_name)})'


def _children_overlap(boxes):
    ordered = sorted(boxes, key=lambda b: b[0])
    for i in range(len(ordered)):
        ax, _ay, aw, _ah = ordered[i]
        ax2 = ax + aw - _OVERLAP_TOLERANCE
        for j in range(i + 1, len(ordered)):
            if ordered[j][0] >= ax2:
                break
            if color_values.rects_overlap(ordered[i], ordered[j], eps=_OVERLAP_TOLERANCE):
                return True
    return False


def _page_box(node):
    """The box on the page. The x and y of a native read count from the parent, so they cannot place a frame and its layers together."""
    return _node_box({**node, **(node.get('absoluteBoundingBox') or {})})


def _steady(conversion, frame_box, lines):
    """The conversion with the alignment that leaves each layer in its place, or None. `lines` are the boxes in each row, or in the column."""
    top, right, bottom, left = conversion['padding']
    main, cross = (1, 0) if conversion['direction'] == 'VERTICAL' else (0, 1)
    start, across, gap = frame_box[main] + (left, top)[main], frame_box[cross] + (left, top)[cross], conversion['gap']
    used = [sum(box[main + 2] for box in line) + gap * (len(line) - 1) for line in lines]
    if conversion.get('wrap'):
        # Rounded spacing must not send the last layer of a row to the next one.
        right = min(right, math.floor(frame_box[2] - left - max(used)))
        room = frame_box[2] - left - right
        if right < 0 or any(length + gap + line[0][2] <= room for length, line in zip(used, lines[1:])):
            return None
        conversion['padding'][1] = right
    fits = {'MIN', 'CENTER', 'MAX'}
    for line in lines:
        at, thickness = start, max(box[cross + 2] for box in line) if conversion.get('wrap') else frame_box[cross + 2] - (left + right, top + bottom)[cross]
        for box in line:
            free = thickness - box[cross + 2]
            fits &= {align for align, offset in (('MIN', 0), ('CENTER', free / 2), ('MAX', free))
                     if abs(at - box[main]) <= _MOVE_TOLERANCE and abs(across + offset - box[cross]) <= _MOVE_TOLERANCE}
            at += box[main + 2] + gap
        across += thickness + conversion.get('counter_axis_spacing', 0)
    if not fits:
        return None
    return conversion if 'MIN' in fits else {**conversion, 'counter_axis_align': 'CENTER' if 'CENTER' in fits else 'MAX'}


def _infer_auto_layout(frame, children):
    """Classify non-overlapping children into HORIZONTAL, VERTICAL, or GRID auto-layout."""
    fbox = _page_box(frame)
    if fbox and abs(fbox[2] - (_node_box(frame) or fbox)[2]) > _MOVE_TOLERANCE:
        return None  # In a turned frame, a row on the page is not a row in the frame.
    items = []
    for child in children:
        cbox = _page_box(child)
        if cbox is None or cbox[2] <= 0 or cbox[3] <= 0:
            return None
        items.append((child['id'], cbox))
    if len(items) < 2:
        return None
    if _children_overlap([b for _, b in items]):
        return None

    # Cluster rows by top-y (tolerance 6px)
    sorted_y = sorted(items, key=lambda it: (it[1][1], it[1][0]))
    rows = []
    for cid, box in sorted_y:
        if rows and abs(box[1] - rows[-1][0][1][1]) <= 6.0:
            rows[-1].append((cid, box))
        else:
            rows.append([(cid, box)])

    x0 = min(b[0] for _, b in items)
    y0 = min(b[1] for _, b in items)
    x1 = max(b[0] + b[2] for _, b in items)
    y1 = max(b[1] + b[3] for _, b in items)
    fbox = fbox or (x0, y0, x1 - x0, y1 - y0)
    pad_top = max(0, round(y0 - fbox[1]))
    pad_left = max(0, round(x0 - fbox[0]))
    pad_right = max(0, round((fbox[0] + fbox[2]) - x1))
    pad_bottom = max(0, round((fbox[1] + fbox[3]) - y1))

    if len(rows) >= 2 and all(len(r) >= 2 for r in rows) and len({len(r) for r in rows}) == 1:
        grid = [sorted(row, key=lambda it: it[1][0]) for row in rows]
        gaps, steady = [], True
        for axis, lines, before, after, extent in ((0, list(zip(*grid)), pad_left, pad_right, x1 - x0), (1, grid, pad_top, pad_bottom, y1 - y0)):
            # Figma makes all tracks of a new grid equal, so the gap is what an equal step leaves.
            starts = [[box[axis] for _, box in line] for line in lines]
            gap = max(0, round(len(lines) * (starts[-1][0] - starts[0][0]) / (len(lines) - 1) - extent))
            step = (fbox[axis + 2] - before - after + gap) / len(lines)
            steady = steady and all(abs(fbox[axis] + before + at * step - start) <= _MOVE_TOLERANCE for at, line in enumerate(starts) for start in line)
            gaps.append(gap)
        if steady:
            return {
                'frame_id': frame['id'],
                'frame_name': str(frame.get('name') or 'Frame')[:80],
                'before_layout_mode': 'NONE',
                'direction': 'GRID',
                'grid_columns': len(grid[0]),
                'grid_rows': len(grid),
                'padding': [pad_top, pad_right, pad_bottom, pad_left],
                'gap': gaps[0],
                'column_gap': gaps[0],
                'row_gap': gaps[1],
                'ordered_children': [cid for row in grid for cid, _ in row],
            }

    if len(rows) == 1:
        srow = sorted(rows[0], key=lambda it: it[1][0])
        gaps = [max(0, round(srow[k][1][0] - (srow[k - 1][1][0] + srow[k - 1][1][2]))) for k in range(1, len(srow))]
        return _steady({
            'frame_id': frame['id'],
            'frame_name': str(frame.get('name') or 'Frame')[:80],
            'before_layout_mode': 'NONE',
            'direction': 'HORIZONTAL',
            'padding': [pad_top, pad_right, pad_bottom, pad_left],
            'gap': round(sum(gaps) / len(gaps)) if gaps else 0,
            'ordered_children': [cid for cid, _ in srow],
        }, fbox, [[box for _, box in srow]])

    # Wrapped multi-row horizontal flow when at least one row holds >=2 non-overlapping items
    if len(rows) >= 2 and any(len(r) >= 2 for r in rows):
        row_gaps = []
        col_gaps = []
        ordered = []
        valid_rows = True
        for r_idx, row in enumerate(rows):
            srow = sorted(row, key=lambda it: it[1][0])
            ordered.extend(cid for cid, _ in srow)
            for k in range(1, len(srow)):
                col_gaps.append(max(0, round(srow[k][1][0] - (srow[k - 1][1][0] + srow[k - 1][1][2]))))
            if r_idx > 0:
                prev_bottom = max(b[1] + b[3] for _, b in rows[r_idx - 1])
                cur_top = min(b[1] for _, b in srow)
                if cur_top < prev_bottom - _OVERLAP_TOLERANCE:
                    valid_rows = False
                    break
                row_gaps.append(max(0, round(cur_top - prev_bottom)))
        if valid_rows:
            return _steady({
                'frame_id': frame['id'],
                'frame_name': str(frame.get('name') or 'Frame')[:80],
                'before_layout_mode': 'NONE',
                'direction': 'HORIZONTAL',
                'wrap': True,
                'padding': [pad_top, pad_right, pad_bottom, pad_left],
                'gap': round(sum(col_gaps) / len(col_gaps)) if col_gaps else 0,
                'counter_axis_spacing': round(sum(row_gaps) / len(row_gaps)) if row_gaps else 0,
                'ordered_children': ordered,
            }, fbox, [[box for _, box in sorted(row, key=lambda it: it[1][0])] for row in rows])

    # Check single-column vertical flow
    max_x_spread = max(b[0] for _, b in items) - min(b[0] for _, b in items)
    min_width = min(b[2] for _, b in items)
    if all(len(r) == 1 for r in rows) and max_x_spread <= max(32.0, min_width):
        gaps = [max(0, round(sorted_y[k][1][1] - (sorted_y[k - 1][1][1] + sorted_y[k - 1][1][3]))) for k in range(1, len(sorted_y))]
        return _steady({
            'frame_id': frame['id'],
            'frame_name': str(frame.get('name') or 'Frame')[:80],
            'before_layout_mode': 'NONE',
            'direction': 'VERTICAL',
            'padding': [pad_top, pad_right, pad_bottom, pad_left],
            'gap': round(sum(gaps) / len(gaps)) if gaps else 0,
            'ordered_children': [cid for cid, _ in sorted_y],
        }, fbox, [[box for _, box in sorted_y]])
    return None


def _unique_prop_name(used, raw_name):
    base = re.sub(r'[^A-Za-z0-9_ -]+', '', str(raw_name or 'prop')).strip() or 'prop'
    base = base[:48]
    candidate = base
    suffix = 2
    while candidate in used:
        candidate = f'{base}_{suffix}'
        suffix += 1
    used.add(candidate)
    return candidate


def _style_prop_key(props_dict, raw_name):
    if raw_name in props_dict:
        return raw_name
    prefix = raw_name + '#'
    for k in props_dict:
        if isinstance(k, str) and k.startswith(prefix):
            return k
    return None


def _diagnose_variables(nodes, by_id, min_repeat, cap_vars):
    color_clusters = {}
    float_clusters = {}
    for n in nodes:
        if n.get('type') in ('DOCUMENT', 'PAGE', 'COMPONENT_SET') or n.get('visible') is False or _inside_instance(n, by_id):
            continue
        bound = n.get('boundVariables') if isinstance(n.get('boundVariables'), dict) else {}
        for field in ('fills', 'strokes'):
            if (field == 'fills' and n.get('fillStyleId')) or (field == 'strokes' and n.get('strokeStyleId')):
                continue
            paints = n.get(field)
            if not isinstance(paints, list):
                continue
            for idx, p in enumerate(paints):
                if not isinstance(p, dict) or p.get('type') != 'SOLID' or p.get('visible') is False:
                    continue
                if isinstance(p.get('boundVariables'), dict) and p['boundVariables'].get('color'):
                    continue
                c = p.get('color')
                if not isinstance(c, dict) or not all(_finite(c.get(k)) for k in ('r', 'g', 'b')):
                    continue
                op = float(p.get('opacity', 1))
                if not math.isfinite(op) or op <= 0:
                    continue
                sig = (field, round(float(c['r']), 4), round(float(c['g']), 4), round(float(c['b']), 4), round(op, 3))
                entry = color_clusters.setdefault(sig, {'color': {'r': sig[1], 'g': sig[2], 'b': sig[3], 'a': sig[4]}, 'nodes': [], 'bindings': []})
                entry['nodes'].append(n)
                entry['bindings'].append({'node_id': n['id'], 'field': field, 'paint_index': idx, 'before': entry['color']})

        for field in _NUMERIC_LAYOUT_FIELDS:
            if field in ('paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'itemSpacing') and n.get('layoutMode') not in ('HORIZONTAL', 'VERTICAL', 'GRID'):
                continue
            if field == 'counterAxisSpacing' and (n.get('layoutMode') not in ('HORIZONTAL', 'VERTICAL') or n.get('layoutWrap') != 'WRAP'):
                continue
            if field in ('gridRowGap', 'gridColumnGap') and n.get('layoutMode') != 'GRID':
                continue
            if bound.get(field):
                continue
            val = n.get(field)
            if _finite(val) and val > 0:
                rval = round(float(val), 2)
                if field == 'cornerRadius':
                    kind, scope = 'radius', 'CORNER_RADIUS'
                elif field in ('minWidth', 'maxWidth', 'minHeight', 'maxHeight'):
                    kind, scope = 'sizing', 'WIDTH_HEIGHT'
                else:
                    kind, scope = 'space', 'GAP'
                entry = float_clusters.setdefault((kind, rval), {'value': rval, 'kind': kind, 'scope': scope, 'bindings': []})
                entry['bindings'].append({'node_id': n['id'], 'field': field, 'before': rval})

    variable_promotions = []
    sorted_colors = sorted(
        ((k, v) for k, v in color_clusters.items() if len(v['bindings']) >= min_repeat),
        key=lambda kv: (-len(kv[1]['bindings']), kv[0]),
    )
    for idx, ((field, *_rest), data) in enumerate(sorted_colors, start=1):
        name, scopes = _infer_color_role(data['nodes'], field, idx)
        variable_promotions.append({
            'token_name': name,
            'type': 'COLOR',
            'value': data['color'],
            'scopes': scopes,
            'code_syntax': _css_var(name),
            'bindings': data['bindings'],
        })
    sorted_floats = sorted(
        ((k, v) for k, v in float_clusters.items() if len(v['bindings']) >= min_repeat),
        key=lambda kv: (-len(kv[1]['bindings']), kv[0]),
    )
    for (kind, rval), data in sorted_floats:
        slug = str(int(rval)) if float(rval).is_integer() else str(rval).replace('.', '_')
        name = f'{kind}/{slug}'
        variable_promotions.append({
            'token_name': name,
            'type': 'FLOAT',
            'value': rval,
            'scopes': [data['scope']],
            'code_syntax': _css_var(name),
            'bindings': data['bindings'],
        })
    return variable_promotions[:cap_vars]


def _fits_a_plain_text_style(node):
    """The new style sets font, size, line height and letter spacing, and Figma resets the rest on the layer."""
    mixed = node.get('unavailable_fields') or {}
    return (node.get('textCase', 'ORIGINAL') == 'ORIGINAL' and node.get('textDecoration', 'NONE') == 'NONE' and not node.get('paragraphSpacing')
            and not any(field in mixed for field in ('lineHeight', 'letterSpacing', 'paragraphSpacing', 'textCase', 'textDecoration')))


def _diagnose_styles(nodes, by_id, min_repeat, cap_text_styles, cap_effect_styles, cap_grid_styles):
    text_style_buckets = {}
    effect_style_buckets = {}
    grid_style_buckets = {}
    for n in nodes:
        if n.get('type') in ('DOCUMENT', 'PAGE', 'COMPONENT_SET') or n.get('visible') is False or _inside_instance(n, by_id):
            continue
        if n.get('type') == 'TEXT' and not n.get('textStyleId') and _fits_a_plain_text_style(n):
            fn = n.get('fontName')
            fs = n.get('fontSize')
            if isinstance(fn, dict) and isinstance(fn.get('family'), str) and fn['family'] and isinstance(fn.get('style'), str) and fn['style'] and _finite(fs) and fs > 0:
                lh = n.get('lineHeight') if isinstance(n.get('lineHeight'), dict) else None
                ls = n.get('letterSpacing') if isinstance(n.get('letterSpacing'), dict) else None
                sig = (
                    fn['family'], fn['style'], round(float(fs), 2),
                    json.dumps(lh, sort_keys=True, separators=(',', ':')) if lh else '',
                    json.dumps(ls, sort_keys=True, separators=(',', ':')) if ls else '',
                )
                text_style_buckets.setdefault(sig, {'fontName': {'family': fn['family'], 'style': fn['style']}, 'fontSize': round(float(fs), 2), 'lineHeight': lh, 'letterSpacing': ls, 'nodes': []})['nodes'].append(n)
        if not n.get('effectStyleId'):
            effects = native_schema.literal_effects_for_style(n.get('effects'))
            if effects and any(e.get('visible', True) is not False for e in effects):
                esig = json.dumps(effects, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
                effect_style_buckets.setdefault(esig, {'effects': graph_document.clone_json(effects), 'nodes': []})['nodes'].append(n)
        if n.get('type') == 'FRAME' and not n.get('gridStyleId') and isinstance(n.get('layoutGrids'), list) and n['layoutGrids'] and all(isinstance(g, dict) for g in n['layoutGrids']):
            gsig = json.dumps(n['layoutGrids'], sort_keys=True, separators=(',', ':'), ensure_ascii=False)
            grid_style_buckets.setdefault(gsig, {'layoutGrids': graph_document.clone_json(n['layoutGrids']), 'nodes': []})['nodes'].append(n)

    text_style_promotions = []
    for idx, (_sig, bucket) in enumerate(sorted(((k, v) for k, v in text_style_buckets.items() if len(v['nodes']) >= min_repeat), key=lambda kv: (-len(kv[1]['nodes']), kv[0])), start=1):
        fam_slug = re.sub(r'[^A-Za-z0-9_-]+', '', bucket['fontName']['family']) or 'Type'
        size_val = bucket['fontSize']
        size_slug = str(int(size_val)) if float(size_val).is_integer() else str(size_val).replace('.', '_')
        entry = {
            'style_name': f'Refactored/Type/{fam_slug}_{size_slug}_{idx}',
            'fontName': bucket['fontName'],
            'fontSize': bucket['fontSize'],
            'node_ids': [row['id'] for row in bucket['nodes']],
        }
        if bucket['lineHeight'] is not None:
            entry['lineHeight'] = graph_document.clone_json(bucket['lineHeight'])
        if bucket['letterSpacing'] is not None:
            entry['letterSpacing'] = graph_document.clone_json(bucket['letterSpacing'])
        text_style_promotions.append(entry)
    text_style_promotions = text_style_promotions[:cap_text_styles]

    effect_style_promotions = []
    for idx, (_sig, bucket) in enumerate(sorted(((k, v) for k, v in effect_style_buckets.items() if len(v['nodes']) >= min_repeat), key=lambda kv: (-len(kv[1]['nodes']), kv[0])), start=1):
        effect_type = str(bucket['effects'][0].get('type') or 'EFFECT')
        effect_style_promotions.append({
            'style_name': f'Refactored/Effect/{effect_type}_{idx}',
            'effects': bucket['effects'],
            'node_ids': [row['id'] for row in bucket['nodes']],
        })
    effect_style_promotions = effect_style_promotions[:cap_effect_styles]

    grid_style_promotions = []
    for idx, (_sig, bucket) in enumerate(sorted(((k, v) for k, v in grid_style_buckets.items() if len(v['nodes']) >= min_repeat), key=lambda kv: (-len(kv[1]['nodes']), kv[0])), start=1):
        pattern = str(bucket['layoutGrids'][0].get('pattern') or 'GRID')
        grid_style_promotions.append({
            'style_name': f'Refactored/Grid/{pattern}_{idx}',
            'layoutGrids': bucket['layoutGrids'],
            'node_ids': [row['id'] for row in bucket['nodes']],
        })
    grid_style_promotions = grid_style_promotions[:cap_grid_styles]
    return text_style_promotions, effect_style_promotions, grid_style_promotions


# An instance can only change the text and the visibility of a direct child. All else must be the same.
_LOOK_FIELDS = (
    *_NUMERIC_LAYOUT_FIELDS, 'type', 'fills', 'strokes', 'strokeWeight', 'effects', 'opacity', 'clipsContent', 'explicitVariableModes', 'mainComponentId',
    'topLeftRadius', 'topRightRadius', 'bottomLeftRadius', 'bottomRightRadius', 'layoutMode', 'layoutWrap', 'primaryAxisAlignItems', 'counterAxisAlignItems',
    'fontName', 'fontSize', 'lineHeight', 'letterSpacing', 'paragraphSpacing', 'textCase', 'textDecoration', 'textAlignHorizontal', 'textAlignVertical',
)


def _look(node, children_map, depth=0):
    fields = _LOOK_FIELDS if depth < 2 else (*_LOOK_FIELDS, 'characters', 'visible', 'textSegments')
    size = [round(side / 8) for side in (_node_box(node) or (0, 0, 0, 0))[2:]] if depth else None
    return [size, [node.get(field) for field in fields], [_look(child, children_map, depth + 1) for child in children_map.get(node['id'], [])]]


def _diagnose_components(nodes, by_id, children_map, page_id, min_repeat, cap_comps):
    pattern_buckets = {}
    for n in nodes:
        if n.get('type') not in ('FRAME', 'GROUP') or n.get('visible') is False or _inside_instance(n, by_id):
            continue
        parent = by_id.get(n.get('parentId'))
        if parent and parent.get('type') in ('COMPONENT', 'COMPONENT_SET'):
            continue
        if n.get('parentId') == page_id or not children_map.get(n['id']):
            continue
        box = _node_box(n)
        if not box or box[2] <= 0 or box[3] <= 0:
            continue
        sig = (n.get('type'), n.get('layoutMode', 'NONE'), int(round(box[2] / 4.0) * 4), int(round(box[3] / 4.0) * 4), len(children_map[n['id']]), json.dumps(_look(n, children_map), sort_keys=True))
        pattern_buckets.setdefault(sig, []).append((box[1], box[0], n))

    component_extractions = []
    swapped_node_ids = set()
    for idx, (_sig, rows) in enumerate(sorted(pattern_buckets.items(), key=lambda kv: (-len(kv[1]), kv[0])), start=1):
        if len(rows) < min_repeat or len(component_extractions) >= cap_comps:
            continue
        rows.sort(key=lambda r: (r[0], r[1], r[2]['id']))
        template = rows[0][2]
        t_children = children_map.get(template['id'], [])
        template_texts = [c.get('characters', '') for c in t_children if c.get('type') == 'TEXT']
        candidate_members = [m for _y, _x, m in rows[1:] if m['id'] not in swapped_node_ids]
        used_prop_names = set()
        comp_props = []
        text_prop_by_child_idx = {}
        bool_prop_by_child_idx = {}
        for c_idx, t_child in enumerate(t_children):
            member_children = [children_map.get(m['id'], []) for m in candidate_members]
            if t_child.get('type') == 'TEXT':
                t_val = t_child.get('characters', '')
                if any(c_idx < len(mc) and mc[c_idx].get('type') == 'TEXT' and mc[c_idx].get('characters', '') != t_val for mc in member_children):
                    pname = _unique_prop_name(used_prop_names, t_child.get('name') or f'label_{c_idx + 1}')
                    comp_props.append({'name': pname, 'type': 'TEXT', 'child_index': c_idx, 'default_value': t_val})
                    text_prop_by_child_idx[c_idx] = pname
            if 'visible' in t_child or any(c_idx < len(mc) and 'visible' in mc[c_idx] for mc in member_children):
                t_vis = bool(t_child.get('visible', True))
                if any(c_idx < len(mc) and bool(mc[c_idx].get('visible', True)) != t_vis for mc in member_children):
                    pname = _unique_prop_name(used_prop_names, f"show_{t_child.get('name') or f'layer_{c_idx + 1}'}")
                    comp_props.append({'name': pname, 'type': 'BOOLEAN', 'child_index': c_idx, 'default_value': t_vis})
                    bool_prop_by_child_idx[c_idx] = pname
        targets = []
        for _y, _x, member in rows[1:]:
            if member['id'] in swapped_node_ids:
                continue
            member_box = _node_box(member)
            m_children = children_map.get(member['id'], [])
            member_texts = [c.get('characters', '') for c in m_children if c.get('type') == 'TEXT']
            prop_values = {}
            for c_idx, pname in text_prop_by_child_idx.items():
                if c_idx < len(m_children) and m_children[c_idx].get('type') == 'TEXT':
                    val = m_children[c_idx].get('characters', '')
                    if val != t_children[c_idx].get('characters', ''):
                        prop_values[pname] = val
            for c_idx, pname in bool_prop_by_child_idx.items():
                if c_idx < len(m_children):
                    val = bool(m_children[c_idx].get('visible', True))
                    if val != bool(t_children[c_idx].get('visible', True)):
                        prop_values[pname] = val
            targets.append({
                'node_id': member['id'],
                'parent_id': member.get('parentId'),
                'x': member_box[0],
                'y': member_box[1],
                'width': member_box[2],
                'height': member_box[3],
                'text_overrides': [
                    {'index': t_idx, 'characters': txt}
                    for t_idx, txt in enumerate(member_texts)
                    if t_idx < len(template_texts) and txt != template_texts[t_idx]
                ],
                **({'property_values': prop_values} if prop_values else {}),
            })
            swapped_node_ids.add(member['id'])
        if targets:
            tbox = _node_box(template)
            component_extractions.append({
                'component_name': f'Refactored/{template.get("name") or "Group"}_{idx}',
                'template_node_id': template['id'],
                'template_parent_id': template.get('parentId'),
                'before_type': template['type'],
                'width': tbox[2],
                'height': tbox[3],
                **({'component_properties': comp_props} if comp_props else {}),
                'instance_targets': targets,
            })
    return component_extractions, swapped_node_ids


def _diagnose_auto_layout(nodes, by_id, children_map, swapped_node_ids, cap_layouts):
    auto_layout_conversions = []
    skipped_reasons = []
    for n in nodes:
        if len(auto_layout_conversions) >= cap_layouts:
            break
        if n.get('type') != 'FRAME' or n.get('layoutMode', 'NONE') != 'NONE' or n.get('visible') is False:
            continue
        if n['id'] in swapped_node_ids or _inside_instance(n, by_id):
            continue
        ch = [c for c in children_map.get(n['id'], []) if c.get('visible') is not False]
        if len(ch) < 2 or len(ch) > 32:
            continue
        if any(c.get('isMask') for c in ch):
            skipped_reasons.append({'frame_id': n['id'], 'reason': 'contains-mask'})
            continue
        inferred = _infer_auto_layout(n, ch)
        if inferred is None:
            skipped_reasons.append({'frame_id': n['id'], 'reason': 'overlapping-or-irregular'})
        else:
            auto_layout_conversions.append(inferred)
    return auto_layout_conversions, skipped_reasons


def _check_not_control_envelope(doc, label='readback'):
    if isinstance(doc, dict) and 'result' in doc and ('plan_id' in doc or 'operation_id' in doc) and 'nodes' not in doc:
        raise ValueError(
            f'Refactor {label} appears to be an outer CLI control envelope '
            '(contains result with plan_id/operation_id and no top-level nodes); '
            'unwrap and pass its inner .readback or .result object instead'
        )


def _normalize_effect_for_compare(effect):
    color = effect.get('color')
    norm_color = None
    if isinstance(color, dict):
        norm_color = {channel: round(float(color.get(channel, channel == 'a')), 4) for channel in 'rgba'}
    elif isinstance(color, str):
        hx = color.lstrip('#')
        norm_color = {**{channel: round(int(hx[at:at + 2], 16) / 255.0, 4) for channel, at in (('r', 0), ('g', 2), ('b', 4))}, 'a': 1.0}
    offset = effect.get('offset') if isinstance(effect.get('offset'), dict) else None
    norm_offset = (
        {'x': round(float(offset.get('x', 0.0)), 4), 'y': round(float(offset.get('y', 0.0)), 4)}
        if offset is not None else None
    )
    return {
        'type': effect.get('type'),
        'visible': bool(effect.get('visible', True)),
        'radius': round(float(effect.get('radius', 0.0)), 4),
        'spread': round(float(effect.get('spread', 0.0)), 4) if 'spread' in effect else None,
        'offset': norm_offset,
        'color': norm_color,
        'opacity': round(float(effect['opacity']), 4) if 'opacity' in effect and _finite(effect['opacity']) else None,
        'blendMode': effect.get('blendMode'),
        'showShadowBehindNode': bool(effect['showShadowBehindNode']) if 'showShadowBehindNode' in effect else None,
    }


def _normalized_effects_list(effects):
    literals = native_schema.literal_effects_for_style(effects)
    if literals is None:
        return None
    return [_normalize_effect_for_compare(e) for e in literals]


def _undo_guidance(plan_doc):
    file_key = (plan_doc or {}).get('file_key') or 'FILE_KEY'
    page_id = (plan_doc or {}).get('page_id') or 'PAGE_ID'
    return {
        'target': f'{file_key}/{page_id}',
        'user_undo_instruction': (
            f'To revert this refactor, press Undo (Cmd+Z / Ctrl+Z) in Figma Design on page {page_id} '
            'and confirm any promoted styles/variables created at file scope are removed.'
        ),
        'next_readback_command': (
            f'python3 -B tools/figma_control.py plan-run --workspace WORKSPACE '
            f'--kind fast-read --file-key {file_key} --page-id {page_id} --payload-json \'{{}}\''
        ),
        'next_verify_command': (
            'python3 -B tools/figma_refactor.py verify-restore '
            '--baseline BASELINE_READBACK.json --readback POST_UNDO_READBACK.json '
            '--plan REFACTOR_PLAN.json --apply-result APPLY_RESULT.json'
        ),
    }


def diagnose(readback, min_repeat=3, max_promotions=None, max_extractions=None, max_conversions=None, max_text_styles=None, max_effect_styles=None, max_grid_styles=None):
    """Analyze a Figma readback into bounded Scoped Variable, Style, ComponentSet, and Auto Layout refactors."""
    _check_not_control_envelope(readback, 'readback')
    if not isinstance(readback, dict) or not isinstance(readback.get('nodes'), list):
        raise ValueError('Refactor diagnosis requires a discovery readback with nodes')
    if type(min_repeat) is not int or min_repeat < 2:
        raise ValueError('min_repeat must be an integer >= 2')

    limits = _limits()
    cap_vars = min(int(max_promotions) if max_promotions is not None else limits['maxVariablePromotions'], limits['maxVariablePromotions'])
    cap_comps = min(int(max_extractions) if max_extractions is not None else limits['maxComponentExtractions'], limits['maxComponentExtractions'])
    cap_layouts = min(int(max_conversions) if max_conversions is not None else limits['maxAutoLayoutConversions'], limits['maxAutoLayoutConversions'])
    cap_text_styles = min(int(max_text_styles) if max_text_styles is not None else limits['maxTextStylePromotions'], limits['maxTextStylePromotions'])
    cap_effect_styles = min(int(max_effect_styles) if max_effect_styles is not None else limits['maxEffectStylePromotions'], limits['maxEffectStylePromotions'])
    cap_grid_styles = min(int(max_grid_styles) if max_grid_styles is not None else limits['maxGridStylePromotions'], limits['maxGridStylePromotions'])

    nodes = [n for n in readback['nodes'] if isinstance(n, dict) and isinstance(n.get('id'), str)]
    by_id = {n['id']: n for n in nodes}
    children_map = {}
    for n in nodes:
        pid = n.get('parentId')
        if pid:
            children_map.setdefault(pid, []).append(n)

    variable_promotions = _diagnose_variables(nodes, by_id, min_repeat, cap_vars)
    text_style_promotions, effect_style_promotions, grid_style_promotions = _diagnose_styles(
        nodes, by_id, min_repeat, cap_text_styles, cap_effect_styles, cap_grid_styles
    )
    page_id = readback.get('pageId') or readback.get('page_id')
    component_extractions, swapped_node_ids = _diagnose_components(
        nodes, by_id, children_map, page_id, min_repeat, cap_comps
    )
    auto_layout_conversions, skipped_reasons = _diagnose_auto_layout(
        nodes, by_id, children_map, swapped_node_ids, cap_layouts
    )

    return {
        'schema': schema_ids.ID['nativeRefactorPlan'],
        'summary': {
            'variable_promotions': len(variable_promotions),
            'variable_bindings': sum(len(v['bindings']) for v in variable_promotions),
            'text_style_promotions': len(text_style_promotions),
            'effect_style_promotions': len(effect_style_promotions),
            'grid_style_promotions': len(grid_style_promotions),
            'component_extractions': len(component_extractions),
            'instance_swaps': sum(len(c['instance_targets']) for c in component_extractions),
            'auto_layout_conversions': len(auto_layout_conversions),
            'skipped_frames': len(skipped_reasons),
        },
        'variable_promotions': variable_promotions,
        'text_style_promotions': text_style_promotions,
        'effect_style_promotions': effect_style_promotions,
        'grid_style_promotions': grid_style_promotions,
        'component_extractions': component_extractions,
        'auto_layout_conversions': auto_layout_conversions,
        'skipped_reasons': skipped_reasons,
    }


def validate_refactor_plan(refactor):
    if not isinstance(refactor, dict) or refactor.get('schema') != schema_ids.ID['nativeRefactorPlan']:
        raise ValueError('Explicit native refactor schema required')
    limits = _limits()
    promotions = refactor.get('variable_promotions')
    extractions = refactor.get('component_extractions')
    conversions = refactor.get('auto_layout_conversions')
    text_promos = refactor.get('text_style_promotions', [])
    effect_promos = refactor.get('effect_style_promotions', [])
    grid_promos = refactor.get('grid_style_promotions', [])
    if not isinstance(promotions, list) or len(promotions) > limits['maxVariablePromotions']:
        raise ValueError('Bounded variable_promotions list required')
    if not isinstance(extractions, list) or len(extractions) > limits['maxComponentExtractions']:
        raise ValueError('Bounded component_extractions list required')
    if not isinstance(conversions, list) or len(conversions) > limits['maxAutoLayoutConversions']:
        raise ValueError('Bounded auto_layout_conversions list required')
    if not isinstance(text_promos, list) or len(text_promos) > limits['maxTextStylePromotions']:
        raise ValueError('Bounded text_style_promotions list required')
    if not isinstance(effect_promos, list) or len(effect_promos) > limits['maxEffectStylePromotions']:
        raise ValueError('Bounded effect_style_promotions list required')
    if not isinstance(grid_promos, list) or len(grid_promos) > limits['maxGridStylePromotions']:
        raise ValueError('Bounded grid_style_promotions list required')
    if not any((promotions, extractions, conversions, text_promos, effect_promos, grid_promos)):
        raise ValueError('Refactor plan must include at least one refactor operation')
    if not local_endpoint.SHA256_RE.fullmatch(str(refactor.get('readback_sha256', ''))):
        raise ValueError('Refactor plan requires readback_sha256')
    seen_bindings = set()
    for promo in promotions:
        if (not isinstance(promo, dict) or not isinstance(promo.get('token_name'), str)
                or promo.get('type') not in ('COLOR', 'FLOAT')
                or 'value' not in promo
                or not isinstance(promo.get('bindings'), list) or not promo['bindings']):
            raise ValueError('Invalid variable_promotion entry')
        if promo['type'] == 'FLOAT' and (not _finite(promo['value']) or promo['value'] < 0):
            raise ValueError('Invalid variable_promotion FLOAT value')
        if promo['type'] == 'COLOR' and (
                not isinstance(promo['value'], dict)
                or not set(promo['value']) <= {'r', 'g', 'b', 'a'}
                or not all(_finite(promo['value'].get(k)) and 0 <= promo['value'][k] <= 1 for k in ('r', 'g', 'b'))
                or ('a' in promo['value'] and (not _finite(promo['value']['a']) or not 0 <= promo['value']['a'] <= 1))):
            raise ValueError('Invalid variable_promotion COLOR value')
        for b in promo['bindings']:
            if not isinstance(b, dict) or not ID_RE.fullmatch(str(b.get('node_id', ''))) or not isinstance(b.get('field'), str) or 'before' not in b:
                raise ValueError('Invalid variable_promotion binding')
            paint_index = b.get('paint_index', 0)
            if type(paint_index) is not int or paint_index < 0:
                raise ValueError('Invalid variable_promotion binding paint_index')
            target_key = (b['node_id'], b['field'], paint_index)
            if target_key in seen_bindings:
                raise ValueError(f'Duplicate variable_promotion target binding: {b["node_id"]}.{b["field"]}')
            seen_bindings.add(target_key)
    for tp in text_promos:
        fn = tp.get('fontName') if isinstance(tp, dict) else None
        if (not isinstance(tp, dict) or not isinstance(tp.get('style_name'), str) or not tp['style_name'].strip()
                or not isinstance(fn, dict) or not isinstance(fn.get('family'), str) or not fn['family']
                or not isinstance(fn.get('style'), str) or not fn['style']
                or not _finite(tp.get('fontSize')) or tp['fontSize'] <= 0
                or not isinstance(tp.get('node_ids'), list) or not tp['node_ids']
                or any(not ID_RE.fullmatch(str(nid)) for nid in tp['node_ids'])):
            raise ValueError('Invalid text_style_promotion entry')
    for ep in effect_promos:
        if (not isinstance(ep, dict) or not isinstance(ep.get('style_name'), str) or not ep['style_name'].strip()
                or not isinstance(ep.get('effects'), list) or not ep['effects']
                or not isinstance(ep.get('node_ids'), list) or not ep['node_ids']
                or any(not ID_RE.fullmatch(str(nid)) for nid in ep['node_ids'])):
            raise ValueError('Invalid effect_style_promotion entry')
        native_schema.validate_effects(ep['effects'], f"effect_style_promotions[{ep['style_name']}]", allow_hex_color=True, require_shadow_fields=False)
    for gp in grid_promos:
        if (not isinstance(gp, dict) or not isinstance(gp.get('style_name'), str) or not gp['style_name'].strip()
                or not isinstance(gp.get('layoutGrids'), list) or not gp['layoutGrids']
                or not isinstance(gp.get('node_ids'), list) or not gp['node_ids']
                or any(not ID_RE.fullmatch(str(nid)) for nid in gp['node_ids'])):
            raise ValueError('Invalid grid_style_promotion entry')
        native_schema.normalize_layout_grids(gp['layoutGrids'])
    for ext in extractions:
        if not isinstance(ext, dict) or not ID_RE.fullmatch(str(ext.get('template_node_id', ''))) or not isinstance(ext.get('instance_targets'), list) or not ext['instance_targets']:
            raise ValueError('Invalid component_extraction entry')
        for dim_key in ('width', 'height'):
            if dim_key in ext and (not _finite(ext[dim_key]) or ext[dim_key] <= 0):
                raise ValueError(f'Invalid component_extraction {dim_key}')
        for prop in ext.get('component_properties') or []:
            if (not isinstance(prop, dict) or not isinstance(prop.get('name'), str) or not prop['name'].strip()
                    or prop.get('type') not in ('TEXT', 'BOOLEAN', 'INSTANCE_SWAP')
                    or type(prop.get('child_index')) is not int or prop['child_index'] < 0
                    or (prop['type'] in ('TEXT', 'INSTANCE_SWAP') and not isinstance(prop.get('default_value'), str))
                    or (prop['type'] == 'BOOLEAN' and not isinstance(prop.get('default_value'), bool))):
                raise ValueError('Invalid component_property definition')
        for tgt in ext['instance_targets']:
            if not isinstance(tgt, dict) or not ID_RE.fullmatch(str(tgt.get('node_id', ''))):
                raise ValueError('Invalid component_extraction target')
    for conv in conversions:
        if not isinstance(conv, dict) or not ID_RE.fullmatch(str(conv.get('frame_id', ''))) or conv.get('direction') not in ('HORIZONTAL', 'VERTICAL', 'GRID'):
            raise ValueError('Invalid auto_layout_conversion entry')
        if conv.get('before_layout_mode') != 'NONE' or not isinstance(conv.get('ordered_children'), list) or len(conv['ordered_children']) < 2:
            raise ValueError('Auto layout conversion requires freeform NONE frame and >= 2 ordered_children')
        if 'padding' in conv:
            pad = conv['padding']
            if not isinstance(pad, list) or len(pad) != 4 or any(not _finite(v) or v < 0 for v in pad):
                raise ValueError('Invalid auto_layout_conversion padding')
        for g_key in ('grid_columns', 'grid_rows'):
            if g_key in conv and (type(conv[g_key]) is not int or not 1 <= conv[g_key] <= 64):
                raise ValueError(f'Invalid auto_layout_conversion {g_key}')
        for num_key in ('gap', 'counter_axis_spacing', 'column_gap', 'row_gap', 'min_width', 'max_width', 'min_height', 'max_height'):
            if num_key in conv and (not _finite(conv[num_key]) or conv[num_key] < 0):
                raise ValueError(f'Invalid auto_layout_conversion {num_key}')


def plan(readback, file_key, page_id, out=None, min_repeat=3, collection_name='Refactored Tokens', readback_path=None):
    """Build a rollback-safe native-edit refactor plan JSON from a discovery readback."""
    _check_not_control_envelope(readback, 'readback')
    if not isinstance(file_key, str) or not local_endpoint.FILE_KEY_SLUG_RE.fullmatch(file_key):
        raise ValueError('Valid file_key required')
    if not isinstance(page_id, str) or not ID_RE.fullmatch(page_id):
        raise ValueError('Valid page_id required')
    if readback_path is not None:
        rb_source = Path(readback_path)
        if rb_source.is_symlink() or not rb_source.is_file() or private_io.has_user_symlink_ancestor(rb_source):
            raise ValueError('Refactor readback_path must be a regular local file without symlink ancestors')
        raw_bytes = rb_source.resolve().read_bytes()
        readback_sha = hashlib.sha256(raw_bytes).hexdigest()
    else:
        readback_sha = hashlib.sha256(json.dumps(readback, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()

    diag = diagnose(readback, min_repeat=min_repeat)
    refactor_body = {
        'schema': schema_ids.ID['nativeRefactorPlan'],
        'readback_sha256': readback_sha,
        **({'readback_path': str(Path(readback_path).resolve())} if readback_path is not None else {}),
        'collection_name': str(collection_name or 'Refactored Tokens')[:100],
        'variable_promotions': diag['variable_promotions'],
        'text_style_promotions': diag['text_style_promotions'],
        'effect_style_promotions': diag['effect_style_promotions'],
        'grid_style_promotions': diag['grid_style_promotions'],
        'component_extractions': diag['component_extractions'],
        'auto_layout_conversions': diag['auto_layout_conversions'],
    }
    validate_refactor_plan(refactor_body)
    full_plan = {
        'schema': schema_ids.ID['nativeEditPlan'],
        'file_key': file_key,
        'page_id': page_id,
        'refactor': refactor_body,
    }
    if out is not None:
        private_io.atomic_write_json(Path(out), full_plan)
    return full_plan


def verify(plan_doc, post_readback, apply_result=None):
    """Verify post-apply Figma readback matches every planned refactor target."""
    _check_not_control_envelope(post_readback, 'post_readback')
    validate_refactor_plan(plan_doc.get('refactor', {}))
    ref = plan_doc['refactor']
    if not isinstance(post_readback, dict) or not isinstance(post_readback.get('nodes'), list):
        raise ValueError('Post-apply discovery readback with nodes required')
    merged_nodes = list(post_readback['nodes'])
    expert_nodes = (post_readback.get('expert_readback') or {}).get('nodes')
    if isinstance(expert_nodes, list):
        merged_nodes.extend(expert_nodes)
    by_id = {n['id']: n for n in merged_nodes if isinstance(n, dict) and isinstance(n.get('id'), str)}
    variables = [v for v in (post_readback.get('variables') or []) if isinstance(v, dict) and isinstance(v.get('name'), str)]
    collection_names = {c['id']: c.get('name') for c in (post_readback.get('collections') or [])}
    # Two collections can hold the same token name. The one of this plan comes last and wins.
    variables.sort(key=lambda v: collection_names.get(v.get('variableCollectionId')) == ref.get('collection_name'))
    vars_by_name = {v['name']: v for v in variables}
    errors = []
    checks = []

    for promo in ref['variable_promotions']:
        var = vars_by_name.get(promo['token_name'])
        if not var:
            errors.append(f"missing-promoted-variable: {promo['token_name']}")
            continue
        vid = var['id']
        for b in promo['bindings']:
            node = by_id.get(b['node_id'])
            if not node:
                errors.append(f"missing-bound-node: {b['node_id']}")
                continue
            field = b['field']
            if field in ('fills', 'strokes'):
                paints = node.get(field) or []
                p_idx = b.get('paint_index', 0)
                alias = paints[p_idx].get('boundVariables', {}).get('color') if p_idx < len(paints) else None
            else:
                alias = (node.get('boundVariables') or {}).get(field)
            if isinstance(alias, list):
                alias = alias[0] if alias else None
            if not isinstance(alias, dict) or alias.get('id') != vid:
                errors.append(f"unbound-refactored-property: {b['node_id']}.{field}")
            else:
                checks.append({'kind': 'variable-binding', 'node_id': b['node_id'], 'field': field, 'variable_id': vid, 'status': 'match'})

    instances_by_target = {}
    for n in merged_nodes:
        if not isinstance(n, dict) or n.get('type') != 'INSTANCE':
            continue
        tk = (
            n.get('refactorTargetKey')
            or (n.get('declared_metadata') or {}).get('refactorTargetKey')
            or (n.get('pluginData') or {}).get('refactorTargetKey')
        )
        if tk:
            instances_by_target[tk] = n
    for receipt_src in (apply_result, post_readback):
        if not isinstance(receipt_src, dict):
            continue
        for item in (receipt_src.get('refactor') or {}).get('instances', []) or []:
            if not isinstance(item, dict):
                continue
            src_tgt = item.get('source_target')
            inst_id = item.get('instance_id')
            if isinstance(src_tgt, str) and isinstance(inst_id, str) and inst_id in by_id and src_tgt not in instances_by_target:
                instances_by_target[src_tgt] = by_id[inst_id]
    for ext in ref['component_extractions']:
        comp_props = ext.get('component_properties') or []
        for tgt in ext['instance_targets']:
            inst = instances_by_target.get(tgt['node_id'])
            if not inst:
                errors.append(f"missing-extracted-instance: {tgt['node_id']}")
                continue
            checks.append({'kind': 'component-instance', 'source_target': tgt['node_id'], 'instance_id': inst['id'], 'status': 'match'})
            inst_props = inst.get('componentProperties')
            if comp_props and isinstance(inst_props, dict):
                pvals = tgt.get('property_values') or {}
                for prop in comp_props:
                    pkey = _style_prop_key(inst_props, prop['name'])
                    if not pkey:
                        errors.append(f"missing-component-property: {inst['id']}.{prop['name']}")
                        continue
                    if prop['name'] in pvals:
                        actual_val = inst_props[pkey].get('value') if isinstance(inst_props[pkey], dict) else inst_props[pkey]
                        if actual_val != pvals[prop['name']]:
                            errors.append(f"mismatched-component-property-value: {inst['id']}.{prop['name']}")
                    checks.append({'kind': 'component-property', 'instance_id': inst['id'], 'property': prop['name'], 'status': 'match'})

    styles_by_id = {}
    for style_row in (post_readback.get('styles') or []) + ((post_readback.get('expert_readback') or {}).get('styles') or []):
        if isinstance(style_row, dict) and isinstance(style_row.get('id'), str):
            styles_by_id[style_row['id']] = style_row
    styles_present = 'styles' in post_readback and isinstance(post_readback.get('styles'), list)
    applied_effect_style_ids = {}
    for receipt_src in (apply_result, post_readback):
        if not isinstance(receipt_src, dict):
            continue
        for item in (receipt_src.get('refactor') or {}).get('effect_styles', []) or []:
            if isinstance(item, dict) and isinstance(item.get('style_name'), str):
                sid_val = item.get('style_id') or item.get('id')
                if isinstance(sid_val, str) and sid_val and item['style_name'] not in applied_effect_style_ids:
                    applied_effect_style_ids[item['style_name']] = sid_val
    for style_kind, list_key, field_key in (
        ('text-style', 'text_style_promotions', 'textStyleId'),
        ('effect-style', 'effect_style_promotions', 'effectStyleId'),
        ('grid-style', 'grid_style_promotions', 'gridStyleId'),
    ):
        for promo in ref.get(list_key) or []:
            if style_kind == 'effect-style':
                expected_effects_norm = _normalized_effects_list(promo.get('effects'))
                promo_sids = {}
                for nid in promo['node_ids']:
                    node = by_id.get(nid)
                    sid = node.get(field_key) if node else None
                    if not node or not isinstance(sid, str) or not sid:
                        errors.append(f"missing-promoted-{style_kind}: {nid}")
                        continue
                    promo_sids[nid] = sid
                if not promo_sids:
                    continue
                unique_sids = sorted(set(promo_sids.values()))
                if len(unique_sids) != 1:
                    errors.append(f"split-effect-style-ids: {promo['style_name']} ({', '.join(unique_sids)})")
                    continue
                shared_sid = unique_sids[0]
                expected_sid = applied_effect_style_ids.get(promo['style_name'])
                if expected_sid and shared_sid != expected_sid:
                    errors.append(f"mismatched-applied-effect-style-id: {promo['style_name']} (got {shared_sid}, expected {expected_sid})")
                    continue
                if styles_present and shared_sid not in styles_by_id:
                    errors.append(f"missing-effect-style-definition: {promo['style_name']} ({shared_sid})")
                    continue
                style_row = styles_by_id.get(shared_sid)
                if style_row is not None:
                    if style_row.get('name') != promo['style_name']:
                        errors.append(f"mismatched-promoted-{style_kind}-name: {promo['style_name']}")
                        continue
                    if 'effects' in style_row:
                        actual_style_effects = _normalized_effects_list(style_row.get('effects'))
                        if actual_style_effects != expected_effects_norm:
                            errors.append(f"mismatched-effect-style-definition: {promo['style_name']} ({shared_sid})")
                            continue
                order_mismatch = False
                for nid in promo['node_ids']:
                    node = by_id.get(nid)
                    if node and isinstance(node.get('effects'), list) and node['effects']:
                        actual_node_effects = _normalized_effects_list(node['effects'])
                        if actual_node_effects != expected_effects_norm:
                            errors.append(f"mismatched-effect-style-node-effects: {nid}")
                            order_mismatch = True
                if order_mismatch:
                    continue
                for nid in promo['node_ids']:
                    checks.append({'kind': style_kind, 'node_id': nid, 'style_id': shared_sid, 'status': 'match'})
                continue
            for nid in promo['node_ids']:
                node = by_id.get(nid)
                sid = node.get(field_key) if node else None
                if not node or not isinstance(sid, str) or not sid:
                    errors.append(f"missing-promoted-{style_kind}: {nid}")
                    continue
                if sid in styles_by_id and styles_by_id[sid].get('name') != promo['style_name']:
                    errors.append(f"mismatched-promoted-{style_kind}-name: {nid}")
                    continue
                checks.append({'kind': style_kind, 'node_id': nid, 'style_id': sid, 'status': 'match'})

    for conv in ref['auto_layout_conversions']:
        frame = by_id.get(conv['frame_id'])
        if not frame or frame.get('layoutMode') != conv['direction']:
            errors.append(f"unconverted-autolayout: {conv['frame_id']}")
            continue
        layout_ok = True
        if conv.get('wrap') is True and 'layoutWrap' in frame and frame.get('layoutWrap') != 'WRAP':
            errors.append(f"autolayout-wrap-mismatch: {conv['frame_id']}")
            layout_ok = False
        if 'counter_axis_spacing' in conv and 'counterAxisSpacing' in frame:
            if not _finite(frame['counterAxisSpacing']) or abs(frame['counterAxisSpacing'] - conv['counter_axis_spacing']) > 0.01:
                errors.append(f"autolayout-counter-spacing-mismatch: {conv['frame_id']}")
                layout_ok = False
        if conv['direction'] == 'GRID':
            if 'grid_columns' in conv and 'gridColumnCount' in frame and frame.get('gridColumnCount') != conv['grid_columns']:
                errors.append(f"autolayout-grid-columns-mismatch: {conv['frame_id']}")
                layout_ok = False
            if 'grid_rows' in conv and 'gridRowCount' in frame and frame.get('gridRowCount') != conv['grid_rows']:
                errors.append(f"autolayout-grid-rows-mismatch: {conv['frame_id']}")
                layout_ok = False
            exp_col_gap = conv.get('column_gap', conv.get('gap'))
            exp_row_gap = conv.get('row_gap', conv.get('gap'))
            if exp_col_gap is not None and 'gridColumnGap' in frame and (not _finite(frame['gridColumnGap']) or abs(frame['gridColumnGap'] - exp_col_gap) > 0.01):
                errors.append(f"autolayout-grid-column-gap-mismatch: {conv['frame_id']}")
                layout_ok = False
            if exp_row_gap is not None and 'gridRowGap' in frame and (not _finite(frame['gridRowGap']) or abs(frame['gridRowGap'] - exp_row_gap) > 0.01):
                errors.append(f"autolayout-grid-row-gap-mismatch: {conv['frame_id']}")
                layout_ok = False
        elif 'gap' in conv and 'itemSpacing' in frame:
            if not _finite(frame['itemSpacing']) or abs(frame['itemSpacing'] - conv['gap']) > 0.01:
                errors.append(f"autolayout-gap-mismatch: {conv['frame_id']}")
                layout_ok = False
        if isinstance(conv.get('padding'), list) and len(conv['padding']) == 4:
            for pad_val, figma_key in zip(conv['padding'], ('paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft')):
                if figma_key in frame and (not _finite(frame[figma_key]) or abs(frame[figma_key] - pad_val) > 0.01):
                    errors.append(f"autolayout-{figma_key}-mismatch: {conv['frame_id']}")
                    layout_ok = False
        for plan_key, figma_key in (('primary_axis_align', 'primaryAxisAlignItems'), ('counter_axis_align', 'counterAxisAlignItems'),
                                    ('sizing_horizontal', 'layoutSizingHorizontal'), ('sizing_vertical', 'layoutSizingVertical')):
            if plan_key in conv and figma_key in frame and frame.get(figma_key) != conv[plan_key]:
                errors.append(f"autolayout-{figma_key}-mismatch: {conv['frame_id']}")
                layout_ok = False
        for plan_key, figma_key in (('min_width', 'minWidth'), ('max_width', 'maxWidth'), ('min_height', 'minHeight'), ('max_height', 'maxHeight')):
            if plan_key in conv and figma_key in frame:
                if not _finite(frame[figma_key]) or abs(frame[figma_key] - conv[plan_key]) > 0.01:
                    errors.append(f"autolayout-{figma_key}-mismatch: {conv['frame_id']}")
                    layout_ok = False
        if layout_ok:
            checks.append({'kind': 'auto-layout', 'frame_id': conv['frame_id'], 'layoutMode': frame.get('layoutMode'), 'status': 'match'})

    return {
        'ok': not errors,
        'passed': not errors,
        'summary': {'checks': len(checks), 'errors': len(errors)},
        'checks': checks,
        'errors': errors,
        'undo_guidance': _undo_guidance(plan_doc),
    }


_RESTORE_PROP_FIELDS = (
    'x', 'y', 'width', 'height', 'visible', 'opacity', 'cornerRadius',
    'fills', 'strokes', 'characters', 'fontName', 'fontSize', 'lineHeight',
    'letterSpacing', 'layoutMode', 'layoutWrap', 'itemSpacing',
    'counterAxisSpacing', 'paddingTop', 'paddingRight', 'paddingBottom',
    'paddingLeft', 'layoutGrids',
)
_RESTORE_REF_FIELDS = (
    'fillStyleId', 'strokeStyleId', 'textStyleId', 'effectStyleId',
    'gridStyleId', 'boundVariables',
)


def _inventory_resource_ids(doc):
    inv = doc.get('document_inventory') if isinstance(doc, dict) else None
    if not isinstance(inv, dict):
        return None
    out = set()
    for bucket in ('styles', 'collections', 'variables'):
        for item in inv.get(bucket) or []:
            if isinstance(item, dict) and isinstance(item.get('id'), str):
                out.add((bucket, item['id']))
    return out


def verify_restore(baseline, readback, plan_doc=None, apply_result=None):
    """Compare a post-undo readback against baseline across node_properties, references, and file_global_resources."""
    _check_not_control_envelope(baseline, 'baseline')
    _check_not_control_envelope(readback, 'readback')
    if not isinstance(baseline, dict) or not isinstance(baseline.get('nodes'), list):
        raise ValueError('verify_restore requires baseline readback with nodes')
    if not isinstance(readback, dict) or not isinstance(readback.get('nodes'), list):
        raise ValueError('verify_restore requires post-undo readback with nodes')

    base_by_id = {n['id']: n for n in baseline['nodes'] if isinstance(n, dict) and isinstance(n.get('id'), str)}
    cur_by_id = {n['id']: n for n in readback['nodes'] if isinstance(n, dict) and isinstance(n.get('id'), str)}
    errors = []
    prop_diffs = []
    ref_diffs = []

    for nid, bnode in base_by_id.items():
        cnode = cur_by_id.get(nid)
        if cnode is None:
            prop_diffs.append({'node_id': nid, 'issue': 'missing-baseline-node'})
            errors.append(f'missing-baseline-node: {nid}')
            continue
        for field in _RESTORE_PROP_FIELDS:
            if field in bnode or field in cnode:
                if bnode.get(field) != cnode.get(field):
                    prop_diffs.append({'node_id': nid, 'field': field, 'issue': 'property-mismatch'})
                    errors.append(f'restore-property-mismatch: {nid}.{field}')
        if 'effects' in bnode or 'effects' in cnode:
            b_eff = _normalized_effects_list(bnode.get('effects')) if bnode.get('effects') else []
            c_eff = _normalized_effects_list(cnode.get('effects')) if cnode.get('effects') else []
            if b_eff is None or c_eff is None:
                if bnode.get('effects') != cnode.get('effects'):
                    prop_diffs.append({'node_id': nid, 'field': 'effects', 'issue': 'effects-mismatch'})
                    errors.append(f'restore-effects-mismatch: {nid}')
            elif b_eff != c_eff:
                prop_diffs.append({'node_id': nid, 'field': 'effects', 'issue': 'effects-order-or-field-mismatch'})
                errors.append(f'restore-effects-mismatch: {nid}')
        for rfield in _RESTORE_REF_FIELDS:
            if rfield in bnode or rfield in cnode:
                if (bnode.get(rfield) or ('' if rfield != 'boundVariables' else {})) != (cnode.get(rfield) or ('' if rfield != 'boundVariables' else {})):
                    ref_diffs.append({'node_id': nid, 'field': rfield, 'issue': 'reference-mismatch'})
                    errors.append(f'restore-reference-mismatch: {nid}.{rfield}')

    extra_node_ids = sorted(set(cur_by_id) - set(base_by_id))
    for nid in extra_node_ids:
        prop_diffs.append({'node_id': nid, 'issue': 'extra-node-retained'})
        errors.append(f'restore-extra-node: {nid}')

    base_inv = _inventory_resource_ids(baseline)
    cur_inv = _inventory_resource_ids(readback)
    tracked_created = set()
    if isinstance(apply_result, dict):
        ref_res = apply_result.get('refactor') or {}
        if isinstance(ref_res.get('collection_id'), str) and ref_res['collection_id']:
            tracked_created.add(('collections', ref_res['collection_id']))
        for key in ('text_styles', 'effect_styles', 'grid_styles'):
            for item in ref_res.get(key) or []:
                if isinstance(item, dict):
                    sid = item.get('style_id') or item.get('id')
                    if isinstance(sid, str) and sid:
                        tracked_created.add(('styles', sid))

    if base_inv is None or cur_inv is None:
        global_status = 'inventory_unobserved'
        removed_ids = []
        retained_orphans = []
    else:
        tracked_created -= base_inv  # the run used these styles again and did not make them
        candidates = tracked_created | (cur_inv - base_inv)
        retained_orphans = sorted(f'{b}:{rid}' for (b, rid) in (candidates & cur_inv))
        removed_ids = sorted(f'{b}:{rid}' for (b, rid) in (tracked_created - cur_inv))
        if retained_orphans:
            global_status = 'retained_orphan'
            for item in retained_orphans:
                errors.append(f'retained-orphan-resource: {item}')
        else:
            global_status = 'removed'

    node_status = 'restored' if not prop_diffs else 'mismatch'
    ref_status = 'restored' if not ref_diffs else 'mismatch'
    passed = not prop_diffs and not ref_diffs and global_status != 'retained_orphan'
    return {
        'ok': passed,
        'passed': passed,
        'status': 'restored' if (passed and global_status == 'removed') else ('partial' if passed else 'failed'),
        'node_properties': {'status': node_status, 'diffs': prop_diffs},
        'references': {'status': ref_status, 'diffs': ref_diffs},
        'file_global_resources': {
            'status': global_status,
            'removed': removed_ids,
            'retained_orphans': retained_orphans,
        },
        'errors': errors,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p_diag = sub.add_parser('diagnose')
    p_diag.add_argument('--readback', type=Path, required=True)
    p_diag.add_argument('--min-repeat', type=int, default=3)

    p_plan = sub.add_parser('plan')
    p_plan.add_argument('--readback', type=Path, required=True)
    p_plan.add_argument('--file-key', required=True)
    p_plan.add_argument('--page-id', required=True)
    p_plan.add_argument('--out', type=Path, required=True)
    p_plan.add_argument('--min-repeat', type=int, default=3)
    p_plan.add_argument('--collection-name', default='Refactored Tokens')

    p_ver = sub.add_parser('verify')
    p_ver.add_argument('--plan', type=Path, required=True)
    p_ver.add_argument('--readback', type=Path, required=True)
    p_ver.add_argument('--apply-result', type=Path)

    p_rst = sub.add_parser('verify-restore')
    p_rst.add_argument('--baseline', type=Path, required=True)
    p_rst.add_argument('--readback', type=Path, required=True)
    p_rst.add_argument('--plan', type=Path)
    p_rst.add_argument('--apply-result', type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == 'diagnose':
            rb = graph_document.read_json(args.readback)
            res = diagnose(rb, min_repeat=args.min_repeat)
        elif args.command == 'plan':
            rb = graph_document.read_json(args.readback)
            res = plan(rb, args.file_key, args.page_id, out=args.out, min_repeat=args.min_repeat, collection_name=args.collection_name, readback_path=args.readback)
        elif args.command == 'verify-restore':
            base_doc = graph_document.read_json(args.baseline)
            rb = graph_document.read_json(args.readback)
            p_doc = graph_document.read_json(args.plan) if args.plan is not None else None
            apply_res = graph_document.read_json(args.apply_result) if args.apply_result is not None else None
            res = verify_restore(base_doc, rb, plan_doc=p_doc, apply_result=apply_res)
        else:
            p_doc = graph_document.read_json(args.plan)
            rb = graph_document.read_json(args.readback)
            apply_res = graph_document.read_json(args.apply_result) if args.apply_result is not None else None
            res = verify(p_doc, rb, apply_result=apply_res)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if (res.get('passed', True) if args.command in ('verify', 'verify-restore') else True) else 1
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({'passed': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
