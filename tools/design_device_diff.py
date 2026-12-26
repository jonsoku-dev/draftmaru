#!/usr/bin/env python3
"""Tri-layer Design-vs-Device diff engine and cryptographic release sign-off for Draftmaru v2.

Layer 1: Token & style fidelity (CIEDE2000 perceptual color, typography size, padding, radius, layout delta).
Layer 2: Layout & accessibility health (clipping, overlap, offscreen, 44pt/48dp touch targets, keyboard occlusion, safe area).
Layer 3: Platform-aware visual diff (OS chrome masking, block-wise SSIM, diff bounding boxes, RGBA heatmap PNG in blob store).
"""
from __future__ import annotations

if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import bisect
import fnmatch
import hashlib
import hmac
import json
import math
from pathlib import Path
import re
import secrets
import sys
import time

import blob_store
from device_diff_imaging import ciede2000, diff_visual_frames, issue_fingerprint, parse_color
# Not used here: 2.4.0 promised that callers can keep importing these from this module.
from device_diff_imaging import decode_png_rgba, encode_png_rgba, rgb_to_lab  # noqa: F401
import figma_workspace
import local_endpoint
import native_app_tree
import private_io
import runtime_limits
import schema_ids

_ALLOWED_VERDICTS = ('fix-required', 'platform-variance', 'approved')
_KEY_BYTES = 32


def _diff_limits():
    return runtime_limits.LIMITS['designDeviceDiff']


def _node_bounds(node: dict) -> list[float] | None:
    bounds = node.get('bounds')
    if isinstance(bounds, (list, tuple)) and len(bounds) == 4:
        return [float(bounds[0]), float(bounds[1]), float(bounds[2]), float(bounds[3])]
    if all(k in node and type(node[k]) in (int, float) for k in ('x', 'y', 'width', 'height')):
        x, y, w, h = float(node['x']), float(node['y']), float(node['width']), float(node['height'])
        return [x, y, x + w, y + h]
    return None


def _placed_in_frame(figma_frame: dict, nodes: list) -> list:
    """A native read gives x and y inside the parent, so take the place in the frame from the canvas."""
    def boxed(node):
        box = node.get('absoluteBoundingBox') if isinstance(node, dict) else None
        return isinstance(box, dict) and all(type(box.get(key)) in (int, float) for key in ('x', 'y', 'width', 'height'))
    boxes = {node['id']: node for node in nodes if boxed(node) and node.get('id')}
    outer = [node for node in boxes.values() if node.get('parentId') not in boxes]
    # A single outer layer is the screen itself, unless it is a child of the frame or has another size.
    screen = [node for node in outer if len(outer) == 1 and node.get('parentId') != figma_frame.get('id')
              and all(figma_frame.get(key) in (None, node['absoluteBoundingBox'][key]) for key in ('width', 'height'))]
    root = next((node for node in (figma_frame, boxes.get(figma_frame.get('id')), *screen) if boxed(node)), None)
    if root is None:
        return nodes
    origin = root['absoluteBoundingBox']
    placed = []
    for node in nodes:
        if isinstance(node, dict) and node.get('id') in boxes and not node.get('bounds'):
            box = node['absoluteBoundingBox']
            x, y = box['x'] - origin['x'], box['y'] - origin['y']
            node = {**node, 'bounds': [x, y, x + box['width'], y + box['height']]}
        placed.append(node)
    return placed


def _given_key(node: dict) -> str:
    """The element ID that somebody gave the layer or the element."""
    name = node.get('name')
    named = name[3:] if isinstance(name, str) and name.startswith('id:') else None
    keys = ('semantic_id', 'semanticKey', 'semanticId', 'testID', 'testTag', 'accessibilityIdentifier', 'data-testid')
    for val in (*(node.get(key) for key in keys), named):
        if isinstance(val, str) and val.strip():
            s = val.strip()
            return s.split(':id/', 1)[1] if ':id/' in s else s
    return ''


def _node_semantic_key(node: dict) -> str:
    # Every Figma node has an id, so a layer named "id:..." must come first.
    return _given_key(node) or _given_key({'semantic_id': node.get('id')})


def _node_text(node: dict) -> str:
    for key in ('text', 'characters', 'label'):
        val = node.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ''


def match_nodes(
    figma_nodes: list[dict],
    device_nodes: list[dict] | None,
    *,
    figma_screen: tuple[float, float],
    device_screen: tuple[float, float],
) -> dict:
    """Match Figma elements to normalized device elements (semantic ID -> exact text -> heuristic)."""
    if device_nodes is None:
        return {'matched': [], 'unmatched_figma': list(figma_nodes), 'unmatched_device': []}

    f_items = [(i, node) for i, node in enumerate(figma_nodes) if isinstance(node, dict)]
    d_items = [(j, node) for j, node in enumerate(device_nodes) if isinstance(node, dict) and node.get('visible', True)]
    used_f: set[int] = set()
    used_d: set[int] = set()
    matched: list[dict] = []

    # Tier 1: exact semantic identifier match
    d_by_sem: dict[str, list[tuple[int, dict]]] = {}
    for j, dnode in d_items:
        sk = _node_semantic_key(dnode)
        if sk:
            d_by_sem.setdefault(sk, []).append((j, dnode))
    for i, fnode in f_items:
        fk = _node_semantic_key(fnode)
        if not fk or fk not in d_by_sem:
            continue
        candidates = [(j, dn) for j, dn in d_by_sem[fk] if j not in used_d]
        if candidates:
            j, dnode = candidates[0]
            used_f.add(i)
            used_d.add(j)
            matched.append({'figma': fnode, 'device': dnode, 'matched_by': 'semantic-id', 'confidence': 1.0})

    # Tier 2: unique normalized text match
    d_by_text: dict[str, list[tuple[int, dict]]] = {}
    for j, dnode in d_items:
        if j in used_d:
            continue
        txt = _node_text(dnode).casefold()
        if txt:
            d_by_text.setdefault(txt, []).append((j, dnode))
    f_text_counts: dict[str, int] = {}
    for i, fnode in f_items:
        if i in used_f:
            continue
        txt = _node_text(fnode).casefold()
        if txt:
            f_text_counts[txt] = f_text_counts.get(txt, 0) + 1
    for i, fnode in f_items:
        if i in used_f:
            continue
        txt = _node_text(fnode).casefold()
        if not txt or f_text_counts.get(txt, 0) != 1:
            continue
        candidates = [(j, dn) for j, dn in d_by_text.get(txt, []) if j not in used_d]
        if len(candidates) == 1:
            j, dnode = candidates[0]
            used_f.add(i)
            used_d.add(j)
            matched.append({'figma': fnode, 'device': dnode, 'matched_by': 'text-exact', 'confidence': 0.9})

    # Tier 3: relative normalized geometry fallback (explicitly tagged heuristic)
    fw, fh = max(1.0, float(figma_screen[0])), max(1.0, float(figma_screen[1]))
    dw, dh = max(1.0, float(device_screen[0])), max(1.0, float(device_screen[1]))
    d_geom: list[tuple[int, float, float, float, float, dict]] = []
    for j, dnode in d_items:
        if j in used_d:
            continue
        db = _node_bounds(dnode)
        if db is None:
            continue
        d_geom.append((
            j,
            ((db[0] + db[2]) * 0.5) / dw,
            ((db[1] + db[3]) * 0.5) / dh,
            max(0.0, db[2] - db[0]) / dw,
            max(0.0, db[3] - db[1]) / dh,
            dnode,
        ))
    hypot = math.hypot
    pairs: list[tuple[float, int, int, dict, dict]] = []
    for i, fnode in f_items:
        if i in used_f:
            continue
        fb = _node_bounds(fnode)
        if fb is None:
            continue
        fnx, fny = ((fb[0] + fb[2]) * 0.5) / fw, ((fb[1] + fb[3]) * 0.5) / fh
        fnw, fnh = max(0.0, fb[2] - fb[0]) / fw, max(0.0, fb[3] - fb[1]) / fh
        for j, dnx, dny, dnw, dnh, dnode in d_geom:
            if abs(fnx - dnx) > 0.18 or abs(fny - dny) > 0.18:
                continue
            dist = hypot(fnx - dnx, fny - dny) + 0.5 * hypot(fnw - dnw, fnh - dnh)
            if dist <= 0.18:
                score = max(0.0, round(0.84 - dist * 2.0, 3))
                pairs.append((score, i, j, fnode, dnode))
    pairs.sort(key=lambda item: (-item[0], item[1], item[2]))
    for score, i, j, fnode, dnode in pairs:
        if i in used_f or j in used_d:
            continue
        used_f.add(i)
        used_d.add(j)
        matched.append({'figma': fnode, 'device': dnode, 'matched_by': 'heuristic', 'confidence': score})

    return {
        'matched': matched,
        'unmatched_figma': [node for i, node in f_items if i not in used_f],
        'unmatched_device': [node for j, node in d_items if j not in used_d],
    }


def _layers_not_found(figma_nodes: list, unmatched: list[dict], device_nodes: list) -> list[str]:
    """The visible texts and named layers of the design that no element of the device shows. A plain box or group has nothing to look for."""
    layers = {node['id']: node for node in figma_nodes if isinstance(node, dict) and node.get('id')}

    def plain(text: str) -> str:
        return ' '.join(text.split()).casefold()[:160]  # A web page gives the first 160 characters of a text.
    # A button of the app is often one element, where the design has a frame and a text in it. A row can read its texts as one: "Total, 12 EUR".
    seen = {plain(part) for node in device_nodes if isinstance(node, dict) and node.get('visible', True)
            for text in (str(node.get('text') or ''), str(node.get('label') or '')) for part in (text, *re.split('[,\n]', text))}

    def hidden(node: dict | None) -> bool:
        passed = set()
        while node and node.get('id') not in passed:
            if node.get('visible') is False:
                return True
            passed.add(node.get('id'))
            node = layers.get(node.get('parentId'))
        return False
    # Draftmaru gives its own layers a semanticKey, which the app does not have to know.
    return [_node_text(node) or _given_key(node) for node in unmatched
            if (_given_key({**node, 'semanticKey': None}) or _node_text(node) and plain(_node_text(node)) not in seen) and not hidden(node)]


_STYLE_KEYS = ('color_hex', 'textColor', 'color', 'fills', 'background_hex', 'backgroundColor', 'background', 'font_size_px', 'fontSize',
               'corner_radius', 'cornerRadius', 'padding')


def _has_style(node: dict) -> bool:
    style = node['style'] if isinstance(node.get('style'), dict) else node
    return any(style.get(key) for key in _STYLE_KEYS)


def diff_tokens_and_styles(
    matched_pairs: list[dict],
    *,
    platform: str,
    axis: dict | None = None,
    density: float = 1.0,
    tolerances: dict | None = None,
) -> list[dict]:
    """Layer 1: compare colors (CIEDE2000), typography, padding, radius, and bounds."""
    limits = _diff_limits()
    tol = tolerances or {}
    max_de = float(tol.get('color_delta_e', limits['defaultColorDeltaE']))
    max_font = float(tol.get('font_tolerance_px', limits['defaultFontTolerancePx']))
    max_layout = float(tol.get('layout_tolerance_pt', limits['defaultLayoutTolerancePt']))
    max_issues = int(limits['maxIssuesPerTarget'])
    issues: list[dict] = []

    def emit(code: str, severity: str, fnode: dict, dnode: dict, **detail) -> None:
        if len(issues) >= max_issues:
            return
        semantic_id = _node_semantic_key(fnode) or _node_semantic_key(dnode) or str(fnode.get('id') or dnode.get('index') or '')
        issues.append({
            'layer': 'tokens-style',
            'code': code,
            'severity': severity,
            'fingerprint': issue_fingerprint('tokens-style', code, platform, semantic_id, axis),
            'figma_node_id': fnode.get('id', ''),
            'semantic_id': semantic_id,
            'device_index': dnode.get('index'),
            'bounds': dnode.get('bounds'),
            'verdict': 'fix-required',
            **detail,
        })

    for pair in matched_pairs:
        fnode = pair['figma']
        dnode = pair['device']
        fstyle = fnode.get('style') if isinstance(fnode.get('style'), dict) else fnode
        dstyle = dnode.get('computed_style')
        if isinstance(dstyle, dict):
            # The fills of a box are its background, those of a text or an icon its color.
            is_box = fnode.get('type') in ('FRAME', 'COMPONENT', 'INSTANCE', 'RECTANGLE')
            box_fills, own_fills = (fstyle.get('fills'), None) if is_box else (None, fstyle.get('fills'))
            f_fg = parse_color(fstyle.get('color_hex') or fstyle.get('textColor') or fstyle.get('color') or own_fills)
            d_fg = parse_color(dstyle.get('color_hex'))
            if f_fg and d_fg:
                de = round(ciede2000(f_fg, d_fg), 3)
                if de > max_de:
                    emit('color-drift', 'error', fnode, dnode, delta_e=de, expected=f_fg, actual=d_fg, threshold=max_de)

            f_bg = parse_color(fstyle.get('background_hex') or fstyle.get('backgroundColor') or fstyle.get('background') or box_fills)
            d_bg = parse_color(dstyle.get('background_hex'))
            if f_bg and d_bg:
                bg_de = round(ciede2000(f_bg, d_bg), 3)
                if bg_de > max_de:
                    emit('background-drift', 'error', fnode, dnode, delta_e=bg_de, expected=f_bg, actual=d_bg, threshold=max_de)

            f_font = fstyle.get('font_size_px', fstyle.get('fontSize'))
            d_font = dstyle.get('font_size_px')
            if type(f_font) in (int, float) and type(d_font) in (int, float):
                font_scale = float((axis or {}).get('font_scale') or 1.0) if type((axis or {}).get('font_scale')) in (int, float) else 1.0
                expected_font = float(f_font) * font_scale
                delta_f = round(abs(float(d_font) - expected_font), 3)
                if delta_f > max_font:
                    emit('font-size-drift', 'error', fnode, dnode, delta_px=delta_f, expected=expected_font, actual=float(d_font), threshold=max_font)

            f_rad = fstyle.get('corner_radius', fstyle.get('cornerRadius'))
            d_rad = dstyle.get('corner_radius')
            if type(f_rad) in (int, float) and type(d_rad) in (int, float):
                delta_r = round(abs(float(d_rad) - float(f_rad)), 3)
                if delta_r > max_layout:
                    emit('radius-drift', 'warning', fnode, dnode, delta_pt=delta_r, expected=float(f_rad), actual=float(d_rad), threshold=max_layout)

            f_pad = fstyle.get('padding')
            if f_pad is None and fstyle.get('layoutMode') not in (None, 'NONE'):
                f_pad = {side: fstyle.get(f'padding{side.title()}') for side in ('top', 'right', 'bottom', 'left')}
            d_pad = dstyle.get('padding')
            if isinstance(f_pad, dict) and isinstance(d_pad, dict):
                diffs = {}
                for side in ('top', 'right', 'bottom', 'left'):
                    if type(f_pad.get(side)) in (int, float) and type(d_pad.get(side)) in (int, float):
                        dval = round(abs(float(d_pad[side]) - float(f_pad[side])), 3)
                        if dval > max_layout:
                            diffs[side] = {'expected': float(f_pad[side]), 'actual': float(d_pad[side]), 'delta': dval}
                if diffs:
                    emit('padding-drift', 'warning', fnode, dnode, sides=diffs, threshold=max_layout)

        fb = _node_bounds(fnode)
        db = _node_bounds(dnode)
        if fb and db:
            fw_pt = float(fb[2] - fb[0])
            fh_pt = float(fb[3] - fb[1])
            dw_pt = float(db[2] - db[0]) / float(density)
            dh_pt = float(db[3] - db[1]) / float(density)
            dw_delta = round(abs(dw_pt - fw_pt), 3)
            dh_delta = round(abs(dh_pt - fh_pt), 3)
            if dw_delta > max_layout or dh_delta > max_layout:
                emit(
                    'size-drift',
                    'warning',
                    fnode,
                    dnode,
                    expected_pt=[round(fw_pt, 2), round(fh_pt, 2)],
                    actual_pt=[round(dw_pt, 2), round(dh_pt, 2)],
                    threshold=max_layout,
                )

    return issues


def diff_layout_and_a11y(
    device_observation: dict,
    *,
    platform: str,
    axis: dict | None = None,
    matched_by_device_index: dict[int, dict] | None = None,
) -> list[dict]:
    """Layer 2: convert layout and accessibility health issues into fingerprinted diff items."""
    raw_issues = device_observation.get('issues') or []
    max_issues = int(_diff_limits()['maxIssuesPerTarget'])
    out: list[dict] = []
    for row in raw_issues[:max_issues]:
        if not isinstance(row, dict):
            continue
        code = str(row.get('code') or 'layout-issue')
        dev_idx = row.get('index', row.get('first_index'))
        pair = (matched_by_device_index or {}).get(dev_idx) if dev_idx is not None else None
        figma_node_id = pair['figma'].get('id', '') if pair else ''
        semantic_id = str(row.get('semantic_id') or row.get('id') or row.get('expected') or f'idx-{dev_idx}')
        key = f"{semantic_id}+{row['second_index']}" if 'second_index' in row else semantic_id
        out.append({
            'layer': 'layout-a11y',
            'code': code,
            'severity': 'error',
            'fingerprint': issue_fingerprint('layout-a11y', code, platform, key, axis),
            'figma_node_id': figma_node_id,
            'semantic_id': semantic_id,
            'device_index': dev_idx,
            'bounds': row.get('bounds') or row.get('first_bounds'),
            'verdict': 'fix-required',
            'detail': row,
        })
    return out


def _verdicts_path(workspace) -> Path:
    return figma_workspace.private_dir(workspace) / '.control' / 'verdicts.json'


def _verdicts_limit() -> int:
    return int(_diff_limits()['maxStudioBodyBytes']) * 4


def load_verdicts(workspace) -> dict[str, dict]:
    """Load persisted per-fingerprint reviewer verdicts from ``.control/verdicts.json``."""
    path = _verdicts_path(workspace)
    if not path.exists():
        return {}
    data = private_io.read_private_json(path, limit=_verdicts_limit(), label='Device review verdicts')
    entries = data.get('verdicts')
    return dict(entries) if isinstance(entries, dict) else {}


def record_verdict(
    workspace,
    *,
    fingerprint: str,
    status: str,
    reason: str = '',
    reviewer: str = 'codex-user',
    platform: str | None = None,
    axis: dict | None = None,
) -> dict:
    """Persist an approval/waiver/fix decision for a diff issue fingerprint."""
    if not isinstance(fingerprint, str) or not fingerprint.strip():
        raise ValueError('Verdict fingerprint must be non-empty')
    if status not in _ALLOWED_VERDICTS:
        raise ValueError(f'Unsupported verdict status: {status}')
    path = _verdicts_path(workspace)
    max_kept = int(_diff_limits()['maxVerdictsRetained'])
    entry = {
        'fingerprint': fingerprint.strip(),
        'status': status,
        'reason': str(reason or '').strip(),
        'reviewer': str(reviewer or 'codex-user').strip(),
        'platform': platform,
        'axis': axis or {},
        'updated_at': time.time(),
    }
    def document(count):
        return {'schema': schema_ids.ID['variancePolicy'], 'verdicts': dict(newest[:count])}

    with private_io.locked_update(path):
        existing = load_verdicts(workspace)
        existing[entry['fingerprint']] = entry
        newest = sorted(existing.items(), key=lambda kv: kv[1].get('updated_at', 0.0), reverse=True)[:max_kept]
        # load_verdicts refuses a larger file, so the oldest verdicts go when the file gets too large.
        kept = bisect.bisect_right(range(1, len(newest) + 1), _verdicts_limit(), key=lambda count: len(private_io.json_bytes(document(count))))
        if not kept:
            raise ValueError('The reason of this verdict is too long')
        private_io.atomic_write_json(path, document(kept))
    return entry


def default_variance_policy() -> dict:
    """Built-in starter platform variance rules (explicitly surfaced as acceptable OS variance)."""
    return {
        'schema': schema_ids.ID['variancePolicy'],
        'rules': [
            {
                'id': 'builtin-ax-large-size-drift',
                'code': 'size-drift',
                'font_scale_min': 1.25,
                'status': 'platform-variance',
                'reason': 'Dynamic Type / large font scale expands text containers safely without clipping',
            }
        ],
    }


def apply_variance_policy(
    issues: list[dict],
    *,
    policy: dict | None = None,
    verdicts: dict[str, dict] | None = None,
    platform: str,
    axis: dict | None = None,
) -> tuple[list[dict], dict]:
    """Classify diff issues using explicit user verdicts first, then variance policy rules."""
    rules = (policy or {}).get('rules', [])
    verdict_map = verdicts or {}
    font_scale_raw = (axis or {}).get('font_scale')
    font_scale_val = float(font_scale_raw) if type(font_scale_raw) in (int, float) else 1.0
    classified: list[dict] = []
    counts = {'fix-required': 0, 'platform-variance': 0, 'approved': 0}

    for item in issues:
        row = dict(item)
        fp = row.get('fingerprint', '')
        if fp in verdict_map:
            v = verdict_map[fp]
            row['verdict'] = v['status']
            row['verdict_source'] = 'reviewer-waiver'
            row['verdict_reason'] = v.get('reason', '')
            row['reviewer'] = v.get('reviewer', '')
        else:
            for rule in rules:
                if rule.get('platform') and rule['platform'] != platform:
                    continue
                if rule.get('code') and rule['code'] != row.get('code'):
                    continue
                if rule.get('semantic_id_glob') and not fnmatch.fnmatchcase(str(row.get('semantic_id', '')), rule['semantic_id_glob']):
                    continue
                if rule.get('font_scale_min') is not None and font_scale_val < float(rule['font_scale_min']):
                    continue
                row['verdict'] = rule.get('status', 'platform-variance')
                row['verdict_source'] = 'variance-policy'
                row['policy_rule_id'] = rule.get('id', 'rule')
                row['verdict_reason'] = rule.get('reason', '')
                break
        vstat = row.get('verdict', 'fix-required')
        counts[vstat] = counts.get(vstat, 0) + 1
        classified.append(row)

    return classified, counts


def apply_verdicts(workspace, report: dict) -> dict:
    """The report with the verdicts that were stored after it was made."""
    if not report.get('issues'):
        return {**report, 'status': _status(report, report.get('counts') or {})}
    issues, counts = apply_variance_policy(
        report['issues'], verdicts=load_verdicts(workspace), platform=report.get('platform', ''), axis=report.get('axis'))
    for row in issues:
        row['attribution'] = _classify_attribution(row, tree_observed=bool(report.get('tree_observed')))
    return {**report, 'status': _status(report, counts), 'counts': counts, 'issues': issues}


# What a comparison can lack, and how to get it.
_UNOBSERVED = {
    'view-tree': 'The device observation has no nodes, so no value and no layout was compared. Take it from a run with a view tree. '
                 'To compare only the pictures, give a Figma frame with an empty nodes list.',
    'matching-elements': 'No design element was found on the device, so no value was compared. Check that both show the same screen, and name the layers '
                         'as the elements of the app: "id:" and the element ID.',
    'design-layers': 'Some layers of the design were not found on the device, and this report of an earlier version does not name them. Compare again.',
    'picture': 'Only one of the two pictures was there, so they were not compared. Give both --figma-png and --device-png, or leave out both to compare only the values.',
    'viewport-aspect-mismatch': 'The pictures were not compared, because the Figma frame has another shape than the device screen. '
                                'Use a frame of that size, or leave out the pictures to compare only the values.',
}


def unobserved(report: dict) -> list[dict]:
    """What a comparison could not look at. A report of an earlier version does not name it, but has the facts."""
    if 'unobserved' in report:
        return report['unobserved']
    visual, matching = report.get('visual') or {}, report.get('matching') or {}
    # A design without elements asks only for the comparison of the pictures.
    needs_elements = matching.get('unmatched_figma') or not visual or visual.get('skipped_reason')
    codes = [visual['skipped_reason']] if visual.get('skipped_reason') else []
    if needs_elements and not report.get('tree_observed'):
        codes.append('view-tree')
    elif needs_elements and matching.get('matched_count') == 0:
        codes.append('matching-elements')
    elif matching.get('unmatched_figma'):
        codes.append('design-layers')
    # A run on a device always names its picture, so that one alone asks for nothing.
    if (report.get('preflight') or {}).get('capture_status') == 'partial' and (report.get('figma_screenshot_sha256') or not report.get('device_screenshot_sha256')):
        codes.append('picture')
    return [{'code': code, 'how': _UNOBSERVED[code]} for code in codes]


def _status(report: dict, counts: dict) -> str:
    if counts.get('fix-required'):
        return 'failed'
    return 'unverified' if unobserved(report) else 'passed'


_VERIFICATION_VERDICT_KEYS = (
    'overlay_placed',
    'overlay_toggled',
    'overlay_cleared',
    'source_frame_immutable',
    'jump_verified',
    'signoff_verified',
)
_OBSERVATION_LIMIT_CODES = frozenset({
    'tree-unobserved',
    'viewport-aspect-mismatch',
    'capture-missing',
    'dom-snapshot-missing',
})
_ASPECT_RATIO_MISMATCH_THRESHOLD = 0.15


def _check_not_control_envelope(doc: dict, label: str) -> None:
    if isinstance(doc, dict) and 'result' in doc and ('plan_id' in doc or 'operation_id' in doc) and 'nodes' not in doc:
        raise ValueError(
            f'{label} appears to be an outer CLI control envelope '
            '(contains result with plan_id/operation_id and no top-level nodes); '
            'pass its inner .readback or .result object instead'
        )


def _extract_figma_screen(figma_frame: dict) -> tuple[float, float]:
    for key in ('screen', 'size'):
        val = figma_frame.get(key)
        if isinstance(val, (list, tuple)) and len(val) == 2:
            w, h = val[0], val[1]
            if type(w) in (int, float) and type(h) in (int, float) and w > 0 and h > 0:
                return (float(w), float(h))
    fw, fh = figma_frame.get('width'), figma_frame.get('height')
    if type(fw) in (int, float) and type(fh) in (int, float) and fw > 0 and fh > 0:
        return (float(fw), float(fh))
    bbox = figma_frame.get('absoluteBoundingBox')
    if isinstance(bbox, dict):
        bw, bh = bbox.get('width'), bbox.get('height')
        if type(bw) in (int, float) and type(bh) in (int, float) and bw > 0 and bh > 0:
            return (float(bw), float(bh))
    return (390.0, 844.0)


def _design_source(figma_frame: dict, device_observation: dict) -> dict:
    """Where the design and both screenshots are: the review studio shows, opens and signs them."""
    found = {
        'figma_file_key': figma_frame.get('figma_file_key') or figma_frame.get('fileKey') or figma_frame.get('file_key'),
        'figma_page_id': figma_frame.get('figma_page_id') or figma_frame.get('pageId') or figma_frame.get('page_id'),
        'figma_revision': figma_frame.get('figma_revision') or figma_frame.get('revision'),
        'graph_sha256': figma_frame.get('graph_sha256'),
        'figma_screenshot_sha256': figma_frame.get('screenshot_sha256'),
        'device_screenshot_sha256': device_observation.get('screenshot_sha256'),
    }
    return {key: value for key, value in found.items() if value}


def _classify_attribution(issue: dict, *, tree_observed: bool) -> str:
    code = str(issue.get('code') or '')
    verdict = str(issue.get('verdict') or 'fix-required')
    if code in _OBSERVATION_LIMIT_CODES:
        return 'observation_limit'
    if verdict == 'platform-variance' or issue.get('verdict_source') == 'variance-policy':
        return 'platform_difference'
    if verdict == 'approved':
        return 'platform_difference'
    if not tree_observed and issue.get('layer') == 'visual':
        return 'observation_limit'
    if verdict == 'fix-required':
        if issue.get('figma_node_id'):
            return 'product_defect'
        return 'action_required'
    return 'unattributed'


def compare_design_and_device(
    workspace: str | Path | None,
    *,
    figma_frame: dict,
    device_observation: dict,
    figma_png: bytes | None = None,
    device_png: bytes | None = None,
    policy: dict | None = None,
    tolerances: dict | None = None,
) -> dict:
    """Run all three comparison layers between one Figma frame and one device observation."""
    if not isinstance(figma_frame, dict):
        raise ValueError('figma_frame must be a JSON object')
    if not isinstance(device_observation, dict):
        raise ValueError('device_observation must be a JSON object')
    if isinstance(device_observation.get('runs'), list):
        raise ValueError('device_observation is the report of a whole run. Take one step of it, the one that shows the screen of the Figma frame: runs[0].steps[0]')
    _check_not_control_envelope(figma_frame, 'figma_frame')
    _check_not_control_envelope(device_observation, 'device_observation')
    if not isinstance(figma_frame.get('nodes'), list) and not isinstance(figma_frame.get('elements'), list):
        raise ValueError('figma_frame must contain a nodes or elements list')

    platform = str(device_observation.get('platform') or 'ios').casefold()
    axis = device_observation.get('axis') or {}
    density = float(device_observation.get('density') or 1.0)
    figma_screen = _extract_figma_screen(figma_frame)
    device_screen = tuple(device_observation.get('screen') or [390, 844])

    figma_nodes = figma_frame.get('nodes') if isinstance(figma_frame.get('nodes'), list) else figma_frame.get('elements', [])
    figma_nodes = _placed_in_frame(figma_frame, figma_nodes)
    device_nodes = device_observation.get('nodes')
    match_res = match_nodes(figma_nodes, device_nodes, figma_screen=figma_screen, device_screen=device_screen)

    matched_by_dev = {
        pair['device']['index']: pair
        for pair in match_res['matched']
        if isinstance(pair.get('device'), dict) and pair['device'].get('index') is not None
    }
    layer1 = diff_tokens_and_styles(
        match_res['matched'],
        platform=platform,
        axis=axis,
        density=density,
        tolerances=tolerances,
    )
    layer2 = diff_layout_and_a11y(
        device_observation,
        platform=platform,
        axis=axis,
        matched_by_device_index=matched_by_dev,
    )

    asked_pictures = figma_png is not None or device_png is not None or bool(figma_frame.get('screenshot_sha256'))
    if device_png is None and workspace is not None and device_observation.get('screenshot_sha256'):
        device_png = blob_store.get_blob(workspace, device_observation['screenshot_sha256'])
    if figma_png is None and workspace is not None and figma_frame.get('screenshot_sha256'):
        figma_png = blob_store.get_blob(workspace, figma_frame['screenshot_sha256'])

    f_aspect = float(figma_screen[0]) / max(1.0, float(figma_screen[1]))
    d_aspect = float(device_screen[0]) / max(1.0, float(device_screen[1]))
    aspect_ratio_delta = round(abs(f_aspect - d_aspect) / max(f_aspect, d_aspect, 1e-6), 4)
    viewport_match = aspect_ratio_delta <= _ASPECT_RATIO_MISMATCH_THRESHOLD
    dpr_consistent = density > 0 and (
        abs((float(device_screen[0]) / density) - float(figma_screen[0])) / max(1.0, float(figma_screen[0])) <= 0.25
        if viewport_match else False
    )

    visual = None
    layer3: list[dict] = []
    if figma_png is not None and device_png is not None:
        if not viewport_match:
            visual = {
                'skipped_reason': 'viewport-aspect-mismatch',
                'aspect_ratio_delta': aspect_ratio_delta,
                'figma_screen': list(figma_screen),
                'device_screen': list(device_observation.get('screen') or []),
                'issues': [],
            }
            layer3 = [{
                'layer': 'visual',
                'code': 'viewport-aspect-mismatch',
                'severity': 'warning',
                'fingerprint': issue_fingerprint('visual', 'viewport-aspect-mismatch', platform, f'{int(figma_screen[0])}x{int(figma_screen[1])}', axis),
                'figma_node_id': '',
                'semantic_id': 'screen',
                'bounds': None,
                'verdict': 'platform-variance',
                'aspect_ratio_delta': aspect_ratio_delta,
            }]
        else:
            visual = diff_visual_frames(
                figma_png,
                device_png,
                chrome_masks=device_observation.get('chrome_masks') or [],
                device_screen=(int(device_screen[0]), int(device_screen[1])),
                workspace=workspace,
                platform=platform,
                axis=axis,
                ssim_threshold=float((tolerances or {}).get('ssim_threshold', 0.96)),
            )
            layer3 = visual['issues']

    tree_observed = device_observation.get('tree_status') == 'observed' or device_nodes is not None
    if not tree_observed:
        layer2 = list(layer2) + [{
            'layer': 'layout-a11y',
            'code': 'tree-unobserved',
            'severity': 'warning',
            'fingerprint': issue_fingerprint('layout-a11y', 'tree-unobserved', platform, 'screen', axis),
            'figma_node_id': '',
            'semantic_id': 'screen',
            'bounds': None,
            'verdict': 'platform-variance',
        }]

    all_issues = layer1 + layer2 + layer3
    verdicts = load_verdicts(workspace) if workspace is not None else {}
    if figma_frame.get('id'):
        # Screens share names, positions and sizes, so a verdict has to name the frame it was given for.
        for row in all_issues:
            shared = verdicts.get(row['fingerprint'], {})
            row['fingerprint'] = hashlib.sha256(f"{figma_frame['id']} {row['fingerprint']}".encode('utf-8')).hexdigest()[:24]
            if shared.get('status') == 'fix-required':
                verdicts.setdefault(row['fingerprint'], shared)  # an earlier release stored it without the frame
    classified, counts = apply_variance_policy(
        all_issues,
        policy=policy if policy is not None else default_variance_policy(),
        verdicts=verdicts,
        platform=platform,
        axis=axis,
    )
    for row in classified:
        row['attribution'] = _classify_attribution(row, tree_observed=tree_observed)

    if figma_png is not None and device_png is not None:
        capture_status = 'observed'
    elif figma_png is not None or device_png is not None:
        capture_status = 'partial'
    else:
        capture_status = 'missing'

    match_coverage_ratio = round(len(match_res['matched']) / max(1, len(figma_nodes)), 4) if figma_nodes else 1.0
    preflight = {
        'capture_status': capture_status,
        'structure_status': 'observed' if tree_observed else 'unobserved',
        'viewport_match': viewport_match,
        'aspect_ratio_delta': aspect_ratio_delta,
        'dpr_consistent': dpr_consistent,
        'match_coverage_ratio': match_coverage_ratio,
        'nesting_policy': 'flat-leaf-preferred',
    }

    report = {
        'schema': schema_ids.ID['designDeviceDiff'],
        'run_id': device_observation.get('run_id', platform),
        'platform': platform,
        'axis': axis,
        'figma_frame_id': figma_frame.get('id', ''),
        'figma_frame_name': figma_frame.get('name', ''),
        **_design_source(figma_frame, device_observation),
        'device_screen': list(device_observation.get('screen') or []),
        'tree_observed': tree_observed,
        'preflight': preflight,
        'matching': {
            'matched_count': len(match_res['matched']),
            'semantic_matches': sum(1 for m in match_res['matched'] if m['matched_by'] == 'semantic-id'),
            'heuristic_matches': sum(1 for m in match_res['matched'] if m['matched_by'] == 'heuristic'),
            'unmatched_figma': len(match_res['unmatched_figma']),
            'unmatched_device': len(match_res['unmatched_device']),
            'pairs': [
                {
                    'figma_node_id': m['figma'].get('id', ''),
                    'semantic_id': _node_semantic_key(m['figma']) or _node_semantic_key(m['device']),
                    'device_index': m['device'].get('index'),
                    'matched_by': m['matched_by'],
                    'confidence': m['confidence'],
                    'figma_bounds': _node_bounds(m['figma']),
                    'device_bounds': _node_bounds(m['device']),
                }
                for m in match_res['matched']
            ],
        },
        'visual': visual,
        'counts': counts,
        'issues': classified,
    }
    lacks = [item for item in unobserved(report) if item['code'] not in ('design-layers', 'picture')]
    not_found = _layers_not_found(figma_nodes, match_res['unmatched_figma'], device_nodes or []) if tree_observed and match_res['matched'] else []
    if not_found:
        names = ', '.join(repr(name[:40]) for name in not_found[:10]) + (f' and {len(not_found) - 10} more' if len(not_found) > 10 else '')
        lacks.append({'code': 'design-layers', 'how': f'{len(not_found)} layers of the design were not found on the device: {names}. Check that both show the same '
                                                      'screen. Name a layer "id:" and the element ID when its text differs, and leave out what the app does not draw, such as a status bar.'})
    no_style = sum(_has_style(pair['figma']) and not isinstance(pair['device'].get('computed_style'), dict) for pair in match_res['matched'])
    if no_style and (visual is None or visual.get('skipped_reason')):
        lacks.append({'code': 'style-values', 'how': f'{no_style} elements of the device do not say their color, font or padding, so these values were not compared. '
                                                     'Give both pictures, or take the observation from a web page or an agent that gives computed_style.'})
    absent = [option for option, png in (('--figma-png', figma_png), ('--device-png', device_png)) if png is None]
    if asked_pictures and absent:
        lacks.append({'code': 'picture', 'how': f'The pictures were not compared, because {" and ".join(absent)} is missing. Give it, or leave out both pictures to compare only the values.'})
    # What the device run itself could not observe is missing here too, but without elements in the design nobody needs the view tree.
    report['unobserved'] = lacks + [item for item in device_observation.get('unobserved') or () if item['code'] != 'view-tree']
    return {**report, 'status': _status(report, counts)}


def _signoff_hmac_keys(workspace) -> list[bytes]:
    """The signing key first, then the one a receipt from before the control server was set up may carry."""
    keys = []
    endpoint = local_endpoint.read_endpoint(workspace)
    if endpoint is not None:
        keys.append(hashlib.sha256(('draftmaru-signoff:' + endpoint[1]).encode('ascii')).digest())
    key_path = figma_workspace.private_dir(workspace) / '.control' / 'signoff.key'
    if key_path.is_symlink():
        raise ValueError('Refusing symlink signoff key')
    if key_path.exists():
        keys.append(bytes.fromhex(key_path.read_text(encoding='ascii').strip()))
    elif not keys:
        raw_hex = secrets.token_hex(_KEY_BYTES)
        private_io.ensure_private_parent(key_path)
        private_io.atomic_write(key_path, (raw_hex + '\n').encode('ascii'), create_parent=True, mode=private_io.PRIVATE_FILE_MODE)
        keys.append(bytes.fromhex(raw_hex))
    return keys


def _release_gate(targets: list[dict]) -> str:
    found = {row.get('status') for row in targets}
    return 'blocked' if 'failed' in found else 'approved' if found == {'passed'} else 'unverified'


def create_signoff(
    workspace,
    *,
    figma_file_key: str,
    figma_page_id: str,
    figma_revision: str,
    graph_sha256: str,
    target_diffs: list[dict],
    reviewer: str = 'codex-user',
    notes: str = '',
    verification_verdicts: dict | None = None,
) -> dict:
    """Create a cryptographic release sign-off receipt binding Figma revision and device diffs."""
    if not isinstance(figma_file_key, str) or not figma_file_key.strip():
        raise ValueError('Sign-off requires figma_file_key')
    if not isinstance(figma_page_id, str) or not figma_page_id.strip():
        raise ValueError('Sign-off requires figma_page_id')
    if not isinstance(figma_revision, str) or not figma_revision.strip():
        raise ValueError('Sign-off requires figma_revision')
    if not isinstance(graph_sha256, str) or not graph_sha256.strip():
        raise ValueError('Sign-off requires graph_sha256')
    if not isinstance(target_diffs, list) or not target_diffs:
        raise ValueError('Sign-off requires at least one target diff')
    target_diffs = [apply_verdicts(workspace, row) for row in target_diffs]

    normalized_verdicts = {
        key: bool((verification_verdicts or {}).get(key, False))
        for key in _VERIFICATION_VERDICT_KEYS
    }
    payload = {
        'schema': schema_ids.ID['releaseSignoff'],
        'figma_file_key': figma_file_key,
        'figma_page_id': figma_page_id,
        'figma_revision': figma_revision,
        'graph_sha256': graph_sha256,
        'reviewer': reviewer,
        'notes': notes,
        'release_gate': _release_gate(target_diffs),
        'verdicts': normalized_verdicts,
        'created_at': time.time(),
        'targets': [
            {
                'run_id': row.get('run_id'),
                'platform': row.get('platform'),
                'axis': row.get('axis', {}),
                'status': row.get('status'),
                'tree_observed': bool(row.get('tree_observed')),
                'unobserved': [item['code'] for item in unobserved(row)],
                'counts': row.get('counts', {}),
                'heatmap_sha256': (row.get('visual') or {}).get('heatmap_sha256'),
                'mean_ssim': (row.get('visual') or {}).get('mean_ssim'),
                'diff_sha256': hashlib.sha256(
                    json.dumps(row.get('issues', []), ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('utf-8')
                ).hexdigest(),
            }
            for row in target_diffs
        ],
    }
    canonical = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('utf-8')
    payload_sha256 = hashlib.sha256(canonical).hexdigest()
    signature = hmac.new(_signoff_hmac_keys(workspace)[0], canonical, hashlib.sha256).hexdigest()
    return {
        **payload,
        'payload_sha256': payload_sha256,
        'signature_hmac_sha256': signature,
    }


def verify_signoff(
    workspace,
    receipt: dict,
    *,
    expected_figma_revision: str | None = None,
    expected_graph_sha256: str | None = None,
) -> dict:
    """Verify integrity, signature, and optional Figma revision binding on a sign-off receipt."""
    if not isinstance(receipt, dict) or receipt.get('schema') != schema_ids.ID['releaseSignoff']:
        raise ValueError('Invalid release sign-off receipt schema')
    payload = {k: v for k, v in receipt.items() if k not in ('payload_sha256', 'signature_hmac_sha256')}
    canonical = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('utf-8')
    computed_sha = hashlib.sha256(canonical).hexdigest()
    if not hmac.compare_digest(computed_sha, str(receipt.get('payload_sha256') or '')):
        raise ValueError('Sign-off receipt payload digest mismatch')
    signature = str(receipt.get('signature_hmac_sha256') or '')
    if not any(hmac.compare_digest(hmac.new(key, canonical, hashlib.sha256).hexdigest(), signature) for key in _signoff_hmac_keys(workspace)):
        raise ValueError('Sign-off receipt HMAC signature invalid')
    if expected_figma_revision is not None and receipt.get('figma_revision') != expected_figma_revision:
        raise ValueError('Sign-off receipt Figma revision mismatch')
    if expected_graph_sha256 is not None and receipt.get('graph_sha256') != expected_graph_sha256:
        raise ValueError('Sign-off receipt canonical graph digest mismatch')
    raw_verdicts = receipt.get('verdicts') if isinstance(receipt.get('verdicts'), dict) else {}
    verdicts_out = {
        key: (True if key == 'signoff_verified' else bool(raw_verdicts.get(key, False)))
        for key in _VERIFICATION_VERDICT_KEYS
    }
    # An earlier version approved a receipt although one of its targets was not observed.
    gates = (receipt.get('release_gate'), _release_gate(receipt.get('targets') or []))
    return {
        'verified': True,
        'release_gate': next((gate for gate in ('blocked', 'unverified') if gate in gates), receipt.get('release_gate')),
        'figma_revision': receipt.get('figma_revision'),
        'graph_sha256': receipt.get('graph_sha256'),
        'payload_sha256': computed_sha,
        'verdicts': verdicts_out,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    cmp_cmd = sub.add_parser('compare', help='Compare Figma frame JSON/PNG against device observation')
    cmp_cmd.add_argument('--workspace', type=Path)
    cmp_cmd.add_argument('--figma-json', type=Path, required=True)
    cmp_cmd.add_argument('--device-json', type=Path, required=True)
    cmp_cmd.add_argument('--figma-png', type=Path)
    cmp_cmd.add_argument('--device-png', type=Path)
    cmp_cmd.add_argument('--out', type=Path)

    waive_cmd = sub.add_parser('waive', help='Record verdict for an issue fingerprint')
    waive_cmd.add_argument('--workspace', type=Path, required=True)
    waive_cmd.add_argument('--fingerprint', required=True)
    waive_cmd.add_argument('--status', choices=_ALLOWED_VERDICTS, required=True)
    waive_cmd.add_argument('--reason', default='')
    waive_cmd.add_argument('--reviewer', default='codex-user')

    verify_cmd = sub.add_parser('verify-signoff', help='Verify a signoff JSON receipt')
    verify_cmd.add_argument('--workspace', type=Path, required=True)
    verify_cmd.add_argument('--receipt', type=Path, required=True)
    verify_cmd.add_argument('--expected-revision')
    verify_cmd.add_argument('--expected-graph-sha256')

    args = parser.parse_args(argv)
    try:
        if args.command == 'compare':
            figma_frame = json.loads(args.figma_json.read_bytes())
            device_obs = json.loads(args.device_json.read_bytes())
            f_png = args.figma_png.read_bytes() if args.figma_png else None
            d_png = args.device_png.read_bytes() if args.device_png else None
            res = compare_design_and_device(args.workspace, figma_frame=figma_frame, device_observation=device_obs,
                                            figma_png=f_png, device_png=d_png)
            if args.out is not None:
                private_io.atomic_write_json(args.out, res)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            for item in res['unobserved']:
                print(f"design-device-diff: not observed: {item['code']}. {item['how']}", file=sys.stderr)
            return native_app_tree.EXIT_CODES[res['status']]
        if args.command == 'waive':
            entry = record_verdict(args.workspace, fingerprint=args.fingerprint, status=args.status,
                                   reason=args.reason, reviewer=args.reviewer)
            print(json.dumps(entry, ensure_ascii=False, indent=2))
            return 0
        receipt = json.loads(args.receipt.read_bytes())
        res = verify_signoff(args.workspace, receipt, expected_figma_revision=args.expected_revision,
                             expected_graph_sha256=args.expected_graph_sha256)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return {'approved': 0, 'unverified': native_app_tree.EXIT_CODES['unverified']}.get(res['release_gate'], 1)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f'design-device-diff: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
