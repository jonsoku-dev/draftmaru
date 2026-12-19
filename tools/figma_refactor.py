#!/usr/bin/env python3
"""Diagnose existing Figma Design files and plan rollback-safe senior refactors."""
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

import graph_document
import private_io
import runtime_limits
import schema_ids

ID_RE = re.compile(r'^(?:I?[0-9]+:[0-9]+)(?:;[0-9]+:[0-9]+)*$')
_NUMERIC_LAYOUT_FIELDS = ('paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'itemSpacing', 'gridRowGap', 'gridColumnGap', 'cornerRadius')
_OVERLAP_TOLERANCE = 1.5


def _limits():
    return runtime_limits.LIMITS['refactor']


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _node_box(node):
    box = node.get('absoluteBoundingBox') if isinstance(node.get('absoluteBoundingBox'), dict) else None
    vals = []
    for k in ('x', 'y', 'width', 'height'):
        raw = node.get(k)
        if not _finite(raw) and box is not None:
            raw = box.get(k)
        if not _finite(raw):
            return None
        vals.append(float(raw))
    return tuple(vals)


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
    slug = re.sub(r'[^A-Za-z0-9_-]+', '-', token_name).strip('-').lower()
    return f'var(--{slug})'


def _children_overlap(boxes):
    ordered = sorted(boxes, key=lambda b: b[0])
    for i in range(len(ordered)):
        ax, ay, aw, ah = ordered[i]
        ax2, ay2 = ax + aw - _OVERLAP_TOLERANCE, ay + ah - _OVERLAP_TOLERANCE
        for j in range(i + 1, len(ordered)):
            bx, by, bw, bh = ordered[j]
            if bx >= ax2:
                break
            if (ax + _OVERLAP_TOLERANCE < bx + bw and ay + _OVERLAP_TOLERANCE < by + bh and by + _OVERLAP_TOLERANCE < ay + ah):
                return True
    return False


def _infer_auto_layout(frame, children):
    """Classify non-overlapping children into HORIZONTAL, VERTICAL, or GRID auto-layout."""
    fbox = _node_box(frame)
    items = []
    for child in children:
        cbox = _node_box(child)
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
    if fbox:
        pad_top = max(0, round(y0 - fbox[1]))
        pad_left = max(0, round(x0 - fbox[0]))
        pad_right = max(0, round((fbox[0] + fbox[2]) - x1))
        pad_bottom = max(0, round((fbox[1] + fbox[3]) - y1))
    else:
        pad_top = pad_right = pad_bottom = pad_left = 0

    if len(rows) >= 2 and all(len(r) >= 2 for r in rows) and len({len(r) for r in rows}) == 1:
        cols = len(rows[0])
        ordered = []
        col_gaps = []
        row_gaps = []
        for row in rows:
            srow = sorted(row, key=lambda it: it[1][0])
            ordered.extend(cid for cid, _ in srow)
            for k in range(1, len(srow)):
                col_gaps.append(max(0, round(srow[k][1][0] - (srow[k - 1][1][0] + srow[k - 1][1][2]))))
        for r_idx in range(1, len(rows)):
            prev_bottom = max(b[1] + b[3] for _, b in rows[r_idx - 1])
            cur_top = min(b[1] for _, b in rows[r_idx])
            row_gaps.append(max(0, round(cur_top - prev_bottom)))
        return {
            'frame_id': frame['id'],
            'frame_name': str(frame.get('name') or 'Frame')[:80],
            'before_layout_mode': 'NONE',
            'direction': 'GRID',
            'grid_columns': cols,
            'padding': [pad_top, pad_right, pad_bottom, pad_left],
            'gap': col_gaps[0] if col_gaps else 0,
            'column_gap': round(sum(col_gaps) / len(col_gaps)) if col_gaps else 0,
            'row_gap': round(sum(row_gaps) / len(row_gaps)) if row_gaps else 0,
            'ordered_children': ordered,
        }

    if len(rows) == 1:
        srow = sorted(rows[0], key=lambda it: it[1][0])
        gaps = [max(0, round(srow[k][1][0] - (srow[k - 1][1][0] + srow[k - 1][1][2]))) for k in range(1, len(srow))]
        return {
            'frame_id': frame['id'],
            'frame_name': str(frame.get('name') or 'Frame')[:80],
            'before_layout_mode': 'NONE',
            'direction': 'HORIZONTAL',
            'padding': [pad_top, pad_right, pad_bottom, pad_left],
            'gap': round(sum(gaps) / len(gaps)) if gaps else 0,
            'ordered_children': [cid for cid, _ in srow],
        }

    # Check single-column vertical flow
    max_x_spread = max(b[0] for _, b in items) - min(b[0] for _, b in items)
    min_width = min(b[2] for _, b in items)
    if all(len(r) == 1 for r in rows) and max_x_spread <= max(32.0, min_width):
        gaps = [max(0, round(sorted_y[k][1][1] - (sorted_y[k - 1][1][1] + sorted_y[k - 1][1][3]))) for k in range(1, len(sorted_y))]
        return {
            'frame_id': frame['id'],
            'frame_name': str(frame.get('name') or 'Frame')[:80],
            'before_layout_mode': 'NONE',
            'direction': 'VERTICAL',
            'padding': [pad_top, pad_right, pad_bottom, pad_left],
            'gap': round(sum(gaps) / len(gaps)) if gaps else 0,
            'ordered_children': [cid for cid, _ in sorted_y],
        }
    return None


def diagnose(readback, min_repeat=3, max_promotions=None, max_extractions=None, max_conversions=None):
    """Analyze a Figma readback into bounded Scoped Variable, ComponentSet, and Auto Layout refactors."""
    if not isinstance(readback, dict) or not isinstance(readback.get('nodes'), list):
        raise ValueError('Refactor diagnosis requires a discovery readback with nodes')
    if type(min_repeat) is not int or min_repeat < 2:
        raise ValueError('min_repeat must be an integer >= 2')

    limits = _limits()
    cap_vars = min(int(max_promotions) if max_promotions is not None else limits['maxVariablePromotions'], limits['maxVariablePromotions'])
    cap_comps = min(int(max_extractions) if max_extractions is not None else limits['maxComponentExtractions'], limits['maxComponentExtractions'])
    cap_layouts = min(int(max_conversions) if max_conversions is not None else limits['maxAutoLayoutConversions'], limits['maxAutoLayoutConversions'])

    nodes = [n for n in readback['nodes'] if isinstance(n, dict) and isinstance(n.get('id'), str)]
    by_id = {n['id']: n for n in nodes}
    children_map = {}
    for n in nodes:
        pid = n.get('parentId')
        if pid:
            children_map.setdefault(pid, []).append(n)

    # 1) Hardcoded literals -> Scoped Variables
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
            if field in ('gridRowGap', 'gridColumnGap') and n.get('layoutMode') != 'GRID':
                continue
            if bound.get(field):
                continue
            val = n.get(field)
            if _finite(val) and val > 0:
                rval = round(float(val), 2)
                kind = 'radius' if field == 'cornerRadius' else 'space'
                scope = 'CORNER_RADIUS' if field == 'cornerRadius' else 'GAP'
                entry = float_clusters.setdefault((kind, rval), {'value': rval, 'kind': kind, 'scope': scope, 'bindings': []})
                entry['bindings'].append({'node_id': n['id'], 'field': field, 'before': rval})

    variable_promotions = []
    sorted_colors = sorted(color_clusters.items(), key=lambda kv: (-len(kv[1]['bindings']), kv[0]))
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
    sorted_floats = sorted(float_clusters.items(), key=lambda kv: (-len(kv[1]['bindings']), kv[0]))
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
    variable_promotions = variable_promotions[:cap_vars]

    # 2) Repeated uncomponentized frames/groups -> ComponentSet + Instances
    pattern_buckets = {}
    for n in nodes:
        if n.get('type') not in ('FRAME', 'GROUP') or n.get('visible') is False or _inside_instance(n, by_id):
            continue
        parent = by_id.get(n.get('parentId'))
        if parent and parent.get('type') in ('COMPONENT', 'COMPONENT_SET'):
            continue
        if n.get('parentId') == readback.get('page_id') or not children_map.get(n['id']):
            continue
        box = _node_box(n)
        if not box or box[2] <= 0 or box[3] <= 0:
            continue
        ch = children_map[n['id']]
        child_sig = tuple((c.get('type', ''), int(round((_node_box(c) or (0, 0, 0, 0))[2] / 8.0) * 8), int(round((_node_box(c) or (0, 0, 0, 0))[3] / 8.0) * 8)) for c in ch[:6])
        sig = (n.get('type'), n.get('layoutMode', 'NONE'), int(round(box[2] / 4.0) * 4), int(round(box[3] / 4.0) * 4), len(ch), child_sig)
        pattern_buckets.setdefault(sig, []).append((box[1], box[0], n))

    component_extractions = []
    swapped_node_ids = set()
    for idx, (_sig, rows) in enumerate(sorted(pattern_buckets.items(), key=lambda kv: (-len(kv[1]), kv[0])), start=1):
        if len(rows) < min_repeat or len(component_extractions) >= cap_comps:
            continue
        rows.sort(key=lambda r: (r[0], r[1], r[2]['id']))
        template = rows[0][2]
        template_texts = [c.get('characters', '') for c in children_map.get(template['id'], []) if c.get('type') == 'TEXT']
        targets = []
        for _y, _x, member in rows[1:]:
            if member['id'] in swapped_node_ids:
                continue
            member_box = _node_box(member)
            member_texts = [c.get('characters', '') for c in children_map.get(member['id'], []) if c.get('type') == 'TEXT']
            targets.append({
                'node_id': member['id'],
                'parent_id': member.get('parentId'),
                'x': member_box[0],
                'y': member_box[1],
                'width': member_box[2],
                'height': member_box[3],
                'text_overrides': [txt for t_idx, txt in enumerate(member_texts) if t_idx < len(template_texts) and txt != template_texts[t_idx]],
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
                'instance_targets': targets,
            })

    # 3) Non-overlapping freeform FRAMEs -> Auto Layout / GRID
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

    return {
        'schema': schema_ids.ID['nativeRefactorPlan'],
        'summary': {
            'variable_promotions': len(variable_promotions),
            'variable_bindings': sum(len(v['bindings']) for v in variable_promotions),
            'component_extractions': len(component_extractions),
            'instance_swaps': sum(len(c['instance_targets']) for c in component_extractions),
            'auto_layout_conversions': len(auto_layout_conversions),
            'skipped_frames': len(skipped_reasons),
        },
        'variable_promotions': variable_promotions,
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
    if not isinstance(promotions, list) or len(promotions) > limits['maxVariablePromotions']:
        raise ValueError('Bounded variable_promotions list required')
    if not isinstance(extractions, list) or len(extractions) > limits['maxComponentExtractions']:
        raise ValueError('Bounded component_extractions list required')
    if not isinstance(conversions, list) or len(conversions) > limits['maxAutoLayoutConversions']:
        raise ValueError('Bounded auto_layout_conversions list required')
    if not promotions and not extractions and not conversions:
        raise ValueError('Refactor plan must include at least one refactor operation')
    if not re.fullmatch(r'[a-f0-9]{64}', str(refactor.get('readback_sha256', ''))):
        raise ValueError('Refactor plan requires readback_sha256')
    for promo in promotions:
        if not isinstance(promo, dict) or not isinstance(promo.get('token_name'), str) or promo.get('type') not in ('COLOR', 'FLOAT') or not isinstance(promo.get('bindings'), list) or not promo['bindings']:
            raise ValueError('Invalid variable_promotion entry')
        for b in promo['bindings']:
            if not isinstance(b, dict) or not ID_RE.fullmatch(str(b.get('node_id', ''))) or not isinstance(b.get('field'), str):
                raise ValueError('Invalid variable_promotion binding')
    for ext in extractions:
        if not isinstance(ext, dict) or not ID_RE.fullmatch(str(ext.get('template_node_id', ''))) or not isinstance(ext.get('instance_targets'), list) or not ext['instance_targets']:
            raise ValueError('Invalid component_extraction entry')
        for tgt in ext['instance_targets']:
            if not isinstance(tgt, dict) or not ID_RE.fullmatch(str(tgt.get('node_id', ''))):
                raise ValueError('Invalid component_extraction target')
    for conv in conversions:
        if not isinstance(conv, dict) or not ID_RE.fullmatch(str(conv.get('frame_id', ''))) or conv.get('direction') not in ('HORIZONTAL', 'VERTICAL', 'GRID'):
            raise ValueError('Invalid auto_layout_conversion entry')
        if conv.get('before_layout_mode') != 'NONE' or not isinstance(conv.get('ordered_children'), list) or len(conv['ordered_children']) < 2:
            raise ValueError('Auto layout conversion requires freeform NONE frame and >= 2 ordered_children')


def plan(readback, file_key, page_id, out=None, min_repeat=3, collection_name='Refactored Tokens', readback_path=None):
    """Build a rollback-safe native-edit refactor plan JSON from a discovery readback."""
    if not isinstance(file_key, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', file_key):
        raise ValueError('Valid file_key required')
    if not isinstance(page_id, str) or not ID_RE.fullmatch(page_id):
        raise ValueError('Valid page_id required')
    if readback_path is not None:
        raw_bytes = Path(readback_path).resolve().read_bytes()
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


def verify(plan_doc, post_readback):
    """Verify post-apply Figma readback matches every planned refactor target."""
    validate_refactor_plan(plan_doc.get('refactor', {}))
    ref = plan_doc['refactor']
    if not isinstance(post_readback, dict) or not isinstance(post_readback.get('nodes'), list):
        raise ValueError('Post-apply discovery readback with nodes required')
    by_id = {n['id']: n for n in post_readback['nodes'] if isinstance(n, dict) and isinstance(n.get('id'), str)}
    vars_by_name = {v['name']: v for v in (post_readback.get('variables') or []) if isinstance(v, dict) and isinstance(v.get('name'), str)}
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
    for n in post_readback['nodes']:
        if not isinstance(n, dict) or n.get('type') != 'INSTANCE':
            continue
        tk = n.get('refactorTargetKey') or (n.get('declared_metadata') or {}).get('refactorTargetKey')
        if tk:
            instances_by_target[tk] = n
    for ext in ref['component_extractions']:
        for tgt in ext['instance_targets']:
            inst = instances_by_target.get(tgt['node_id'])
            if not inst:
                errors.append(f"missing-extracted-instance: {tgt['node_id']}")
            else:
                checks.append({'kind': 'component-instance', 'source_target': tgt['node_id'], 'instance_id': inst['id'], 'status': 'match'})

    for conv in ref['auto_layout_conversions']:
        frame = by_id.get(conv['frame_id'])
        if not frame or frame.get('layoutMode') != conv['direction']:
            errors.append(f"unconverted-autolayout: {conv['frame_id']}")
        else:
            checks.append({'kind': 'auto-layout', 'frame_id': conv['frame_id'], 'layoutMode': frame.get('layoutMode'), 'status': 'match'})

    return {
        'ok': not errors,
        'passed': not errors,
        'summary': {'checks': len(checks), 'errors': len(errors)},
        'checks': checks,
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

    args = parser.parse_args(argv)
    try:
        if args.command == 'diagnose':
            rb = graph_document.read_json(args.readback)
            res = diagnose(rb, min_repeat=args.min_repeat)
        elif args.command == 'plan':
            rb = graph_document.read_json(args.readback)
            res = plan(rb, args.file_key, args.page_id, out=args.out, min_repeat=args.min_repeat, collection_name=args.collection_name, readback_path=args.readback)
        else:
            p_doc = graph_document.read_json(args.plan)
            rb = graph_document.read_json(args.readback)
            res = verify(p_doc, rb)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if (res.get('passed', True) if args.command == 'verify' else True) else 1
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({'passed': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
