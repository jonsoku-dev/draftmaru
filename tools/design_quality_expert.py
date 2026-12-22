"""Expert Figma architecture and anti-slop aesthetic checks for design_quality."""
import colorsys
import math
from pathlib import Path
import re
import sys

import color_values
import schema_ids


def _facade():
    mod = sys.modules.get('design_quality')
    if mod is not None:
        return mod
    main = sys.modules.get('__main__')
    if main is not None and getattr(main, '__file__', None):
        if Path(main.__file__).resolve().name == 'design_quality.py':
            return main
    import design_quality as mod
    return mod


EXPERT_FIX = {
    'missing-layout-grid': '화면 프레임에 반응형 columns layout_grids(데스크톱 12열/태블릿 8열/모바일 4열)와 8px spatial grid를 선언하세요.',
    'low-autolayout-coverage': '카드·목록·폼 그룹을 VERTICAL/HORIZONTAL/GRID auto-layout 컨테이너로 선언해 수동 절대 좌표를 줄이세요.',
    'repeated-uncomponentized-pattern': '반복되는 동일 구조·크기 요소는 component_id 또는 variants 기반 컴포넌트로 통합하세요.',
    'off-8px-grid': '주요 간격(gap/padding)과 배치 좌표를 8px(보조 4px) spatial grid 배수로 정렬하세요.',
    'magic-number-proliferation': '임의 간격·패딩 수치를 일관된 디자인 토큰 스케일(4/8/12/16/24/32 등)로 통합하세요.',
    'text-reflow-overlap-risk': '텍스트가 1줄 늘어날 때 겹치지 않도록 VERTICAL hug Auto Layout 컨테이너로 묶거나 세로 간격·하단 고정 요소 위치를 조정하세요.',
    'weak-type-hierarchy': '제목과 본문 글자 크기 대비를 1.5배 이상으로 벌리고 본문 행간(leading/size)을 1.25–1.75 범위로 조정하세요.',
    'text-overcrowding': '텍스트 영역 비율(55% 초과)을 줄이고 핵심 문구만 남겨 카드·여백으로 분리하세요.',
    'ai-slop-pattern': '천편일률적인 동일 크기 카드 나열, 보라·인디고 계열 그라디언트, 과도한 그림자·큰 모서리 반경 반복을 줄이고 명확한 위계를 부여하세요.',
    'whitespace-imbalance': '여백(Negative Space) 비율을 20%–88% 범위로 맞춰 답답한 과밀 또는 빈약한 공백을 해소하세요.',
    'weak-cta-hierarchy': '화면당 주 CTA 강조 색상은 하나로 통일하고 배경 대비 3.0:1 이상 및 보조 버튼 대비 뚜렷한 크기 위계를 확보하세요.',
}


# -- surface kind -------------------------------------------------------
# anchor/density: campaign composition rules. tells: template clichés that are normal structure on a product screen.
# sizes: allowed count of distinct type sizes. small_step/step: least ratio between neighbouring sizes up to/above 20px.
# whitespace: least free share of the frame.
SURFACE_RULES = {
    'marketing': {'anchor': True, 'density': True, 'tells': True, 'sizes': (3, 6), 'small_step': 1.1, 'step': 1.25, 'whitespace': .20},
    'game': {'anchor': True, 'density': True, 'tells': False, 'sizes': (2, 6), 'small_step': 1.05, 'step': 1.125, 'whitespace': .05},
    'product': {'anchor': False, 'density': False, 'tells': False, 'sizes': (2, 6), 'small_step': 1.05, 'step': 1.125, 'whitespace': .10},
    'form': {'anchor': False, 'density': False, 'tells': False, 'sizes': (2, 6), 'small_step': 1.05, 'step': 1.125, 'whitespace': .10},
    'data': {'anchor': False, 'density': False, 'tells': False, 'sizes': (2, 6), 'small_step': 1.05, 'step': 1.125, 'whitespace': .05},
}
DISPLAY_SIZE = {'mobile': 34, 'desktop': 44}  # worded copy this large is a campaign headline; page titles stop at 40
_FIELD_LABEL = re.compile(
    r'(e-?mail( address)?|password|username|user id|(first|last|full) name|phone( number)?|address|card number|cvc|expiry date'
    r'|이메일( 주소)?|비밀번호( 확인)?|아이디|이름|전화번호|휴대폰( 번호)?|주소|카드 번호|メールアドレス|パスワード|お名前|電話番号)\s*[*:]?', re.I)
_AUTH_WORD = re.compile(r'(sign|log) ?(in|up)|create (an )?account|register|로그인|회원가입|가입하기|ログイン|新規登録', re.I)
# A bare 1-2 digit number is a page, day or step, so a value needs a unit, a sign, a separator or three digits.
_DATA_VALUE = re.compile(
    r'(?=.*(\d[.,]\d|\d{3}|[%$€£¥₩+−▲▼]|\d\s*[a-z가-힣件人円]))'
    r'[~≈+\-−▲▼±]?\s*[$€£¥₩]?\s*\d[\d,.]*\s*(%|[kmb]|만|억|원|건|명|개|회|円|件|人|ms|s|[kmgt]b)?', re.I)
_GAME_TOKEN = re.compile(r'(hp|mp|xp|exp|score|lv\.?|level|stage|wave|combo|점수|레벨|체력|스테이지|콤보)[\s.:]*[\d/,%]*|game over|press start', re.I)


def _surface_evidence(state, viewport):
    """The kind this screen shows by itself, or None when nothing on it decides."""
    texts = [l for l in state.get('layers') or () if isinstance(l, dict) and l.get('kind') == 'text']
    values = [str(l.get('value', '')).strip() for l in texts]
    if sum(bool(_GAME_TOKEN.fullmatch(v)) for v in values) >= 2:
        return 'game'
    least = DISPLAY_SIZE.get(viewport, 44)
    # A large figure ("₩48만", "128 orders") is data; only worded copy is a headline.
    display = any(color_values.is_finite_number(l.get('size')) and l['size'] >= least and re.search(r'[^\W\d_]{2}', v)
                  and not _DATA_VALUE.fullmatch(v) for l, v in zip(texts, values))
    if display and any(l.get('kind') in ('image', 'gradient', 'ellipse') or l.get('role') in ('illustration', 'image')
                       for l in state.get('layers') or () if isinstance(l, dict)):
        return 'marketing'
    fields = sum(bool(_FIELD_LABEL.fullmatch(v)) for v in values)
    if fields >= 2 or fields and any(_AUTH_WORD.fullmatch(v) for v in values):
        return 'form'
    if display:  # before the values: a landing page may show three statistics and no picture
        return 'marketing'
    if sum(bool(_DATA_VALUE.fullmatch(v)) for v in values) >= 3:
        return 'data'
    if len(state.get('control_boxes') or ()) + len(state.get('product_buttons') or ()) >= 3:
        return 'product'
    return None


def surface_kind(layout, candidate, viewport, state, entry_state):
    """Return (kind, source): explicit `surface_kind` on state, candidate or layout wins, then evidence, then the entry screen."""
    for owner in (state, candidate, layout):
        kind = owner.get('surface_kind')
        if kind is not None:
            if kind not in SURFACE_RULES:
                raise ValueError('surface_kind는 %s 중 하나여야 합니다: %r' % ('·'.join(SURFACE_RULES), kind))
            return kind, 'explicit'
    kind = _surface_evidence(state, viewport)
    if kind is None and entry_state is not state:
        kind = _surface_evidence(entry_state, viewport)
    return (kind, 'inferred') if kind else ('marketing', 'default')


# -- content and composition helpers ------------------------------------
_PLACEHOLDER_COPY = re.compile(
    r'\blorem ipsum\b|\bdolor sit amet\b|\b(?:asdf|qwer|zxcv)|ㅁㄴㅇㄹ|가나다라마바사|あいうえお'
    r'|\b(?:your|insert) (?:text|copy|title|content) here\b|\b(?:placeholder|dummy|sample|test) (?:text|copy|string)s?\b'
    r'|^(?:test(?:ing)?|테스트|テスト|dummy|todo|tbd|xxx+)[\s\d_.\-]*$'
    r'|^(?P<stub>text|title|heading|subtitle|label|button|텍스트|제목|버튼|라벨)(?:[\s_-]+(?:(?P=stub)|\d+))+$', re.I)


def is_placeholder_copy(value):
    return bool(_PLACEHOLDER_COPY.search(str(value).strip()))


def _is_full_bleed(layer, box, width, height):
    """Ground, not content: a surface spanning one whole frame axis, or any shape covering the whole frame."""
    if layer.get('kind') == 'text':
        return False
    x, y, w, h = box
    spans = (min(x + w, width) - max(x, 0) >= .98 * width, min(y + h, height) - max(y, 0) >= .98 * height)
    return all(spans) or any(spans) and layer.get('role') in ('surface', 'frame')


def union_area(boxes, width, height):
    """Area of the boxes inside the frame, counting overlaps once."""
    clipped = [(max(x, 0), max(y, 0), min(x + w, width), min(y + h, height)) for x, y, w, h in boxes]
    clipped = [b for b in clipped if b[2] > b[0] and b[3] > b[1]]
    edges = sorted({v for b in clipped for v in (b[1], b[3])})
    total = 0.0
    for top, bottom in zip(edges, edges[1:]):
        reach = 0.0
        for left, right in sorted((b[0], b[2]) for b in clipped if b[1] <= top and b[3] >= bottom):
            total += max(0.0, right - max(left, reach)) * (bottom - top)
            reach = max(reach, right)
    return total


def muddy_type_step(sizes, rules):
    """First neighbouring pair of sizes too close to read as two levels; large steps get 1px of rounding slack."""
    for small, large in zip(sizes, sizes[1:]):
        if large < (small * rules['small_step'] if large <= 20 else small * rules['step'] - 1):
            return small, large
    return None


def _compute_expert_architecture(state, layers, boxes, warn=None, legacy=False):
    """Compute per-state expert Figma architecture metrics and optional warnings."""
    raw_grids = state.get('layout_grids')
    # The plugin adds its default column grid when the key is absent; only a declared empty list turns it off.
    has_grid = isinstance(raw_grids, list) and len(raw_grids) > 0 or not legacy and raw_grids is None
    containers = [c for c in (state.get('containers') or []) if isinstance(c, dict)]
    auto_containers = [c for c in containers if c.get('kind') == 'auto-layout']
    grid_containers = [c for c in auto_containers if (c.get('layout') or {}).get('direction') == 'GRID']
    covered_ids = {cid for c in auto_containers for cid in (c.get('children') or ())}
    non_bg = [l for l in layers if l.get('role') != 'background']
    total_items = len(non_bg)
    auto_covered = sum(1 for l in non_bg if l.get('id') in covered_ids)
    auto_ratio = round(min(1.0, auto_covered / total_items), 3) if total_items else 1.0

    align_ok = 0
    align_total = 0
    first_off_grid = None

    def on_grid(val):
        return abs(val - round(val / 8.0) * 8.0) <= 0.5 or (val <= 20 and abs(val - round(val / 4.0) * 4.0) <= 0.5)

    for layer in non_bg:
        if layer.get('role') in _facade().BLEED_ROLES:
            continue
        for coord in ('x', 'y'):
            val = layer.get(coord)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                align_total += 1
                if on_grid(float(val)):
                    align_ok += 1
                elif first_off_grid is None:
                    first_off_grid = layer.get('id', 'layer')

    spacing_values = set()
    bounds_count = 0
    effect_styled_count = 0
    auto_solve_count = 0
    for container in auto_containers:
        layout = container.get('layout') or {}
        if container.get('origin') is not None or container.get('auto_solve') is not None:
            auto_solve_count += 1
        if any(container.get(k) is not None or layout.get(k) is not None for k in ('min_width', 'max_width', 'min_height', 'max_height', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight')):
            bounds_count += 1
        if container.get('effectStyleId') or (isinstance(container.get('effects'), list) and container['effects']):
            effect_styled_count += 1
        for key in ('gap', 'row_gap', 'column_gap', 'counter_gap'):
            val = layout.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val > 0:
                rval = round(float(val), 1)
                spacing_values.add(rval)
                align_total += 1
                if on_grid(rval):
                    align_ok += 1
                elif first_off_grid is None:
                    first_off_grid = container.get('key', 'container')
        pad = layout.get('padding')
        if isinstance(pad, list):
            for val in pad:
                if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val > 0:
                    rval = round(float(val), 1)
                    spacing_values.add(rval)
                    align_total += 1
                    if on_grid(rval):
                        align_ok += 1
                    elif first_off_grid is None:
                        first_off_grid = container.get('key', 'container')

    if not auto_containers and len(non_bg) >= 2:
        ordered_y = sorted((boxes[id(l)], l.get('id', '')) for l in non_bg if id(l) in boxes)
        for idx in range(1, len(ordered_y)):
            delta = round(ordered_y[idx][0][1] - (ordered_y[idx - 1][0][1] + ordered_y[idx - 1][0][3]), 1)
            if 0 < delta < 200:
                spacing_values.add(delta)

    align_ratio = round(align_ok / align_total, 3) if align_total else 1.0

    pattern_groups = {}
    for layer in non_bg:
        if layer.get('role') in ('background', 'divider') or any(k in layer for k in ('component_id', 'component', 'variant')):
            continue
        if layer.get('kind') == 'text' and not legacy:
            continue
        lid = id(layer)
        if lid not in boxes:
            continue
        _lx, _ly, lw, lh = boxes[lid]
        sig = (layer.get('kind'), int(round(lw / 4.0) * 4), int(round(lh / 4.0) * 4), layer.get('fill') or layer.get('ink') or layer.get('role') or '')
        pattern_groups.setdefault(sig, []).append(layer.get('id', 'layer'))
    repeated = [ids for ids in pattern_groups.values() if len(ids) >= 3]
    repeated_count = len(repeated)

    effect_styled_count += sum(1 for layer in non_bg if layer.get('effectStyleId') or (isinstance(layer.get('effects'), list) and layer['effects']))

    # Deterministic +1 line vertical text-expansion reflow simulation.
    container_by_key = {c.get('key'): c for c in containers if isinstance(c.get('key'), str)}
    parent_of = {}
    for c in containers:
        ckey = c.get('key')
        if not isinstance(ckey, str):
            continue
        for child_id in (c.get('children') or ()):
            if isinstance(child_id, str):
                parent_of[child_id] = ckey

    def _descendant_layer_ids(item_id, seen=None):
        seen = seen if seen is not None else set()
        if item_id in seen:
            return []
        seen.add(item_id)
        container = container_by_key.get(item_id)
        if not container:
            return [item_id]
        found = []
        for child_id in (container.get('children') or ()):
            if isinstance(child_id, str):
                found.extend(_descendant_layer_ids(child_id, seen))
        return found

    def _shifted_downstream(layer_id):
        shifted = set()
        cur = layer_id
        visited = set()
        while cur in parent_of and cur not in visited:
            visited.add(cur)
            pkey = parent_of[cur]
            p = container_by_key.get(pkey)
            if p and p.get('kind') == 'auto-layout':
                playout = p.get('layout') or {}
                if playout.get('direction') == 'VERTICAL' and playout.get('height') == 'hug':
                    kids = [k for k in (p.get('children') or ()) if isinstance(k, str)]
                    if cur in kids:
                        for sib in kids[kids.index(cur) + 1:]:
                            shifted.update(_descendant_layer_ids(sib))
            cur = pkey
        return shifted

    layer_by_id = {l.get('id'): l for l in layers if isinstance(l.get('id'), str) and id(l) in boxes}
    targets = [(lid, boxes[id(layer)]) for lid, layer in layer_by_id.items() if layer.get('kind') == 'text']
    for cid, cbox in (state.get('control_boxes') or {}).items():
        if isinstance(cbox, list) and len(cbox) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in cbox):
            targets.append((cid, tuple(float(v) for v in cbox)))
    for cid, spec in (state.get('product_buttons') or {}).items():
        cbox = spec.get('box') if isinstance(spec, dict) else None
        if isinstance(cbox, list) and len(cbox) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in cbox):
            targets.append((cid, tuple(float(v) for v in cbox)))

    reflow_risks = []
    seen_pairs = set()
    for layer in layers:
        if layer.get('kind') != 'text' or id(layer) not in boxes:
            continue
        lid = layer.get('id')
        if not isinstance(lid, str):
            continue
        value = str(layer.get('value', '')).strip()
        if not value or layer.get('max_lines') == 1 or legacy and len(value.split()) < 2:
            continue
        tx, ty, tw, th = boxes[id(layer)]
        if tw < 96:
            continue
        raw_leading = layer.get('leading')
        if raw_leading is not None:
            leading = _facade()._finite_float(raw_leading, 'text leading')
        else:
            leading = _facade()._finite_float(layer.get('size', 0), 'text size') * 1.2
        if leading <= 0:
            continue
        if not legacy:
            size = _facade()._finite_float(layer.get('size', 0), 'text size')
            tracking = _facade()._finite_float(layer.get('letter_spacing', 0), 'text letter_spacing')
            lines, _longest = _facade()._wrap_lines(value, tw + .5, lambda part: _facade()._estimate(part, size) + max(0, len(part) - 1) * tracking)
            # A one-line label does not wrap, and a box with a spare line absorbs the growth.
            if lines < 2 or (lines + 1) * leading <= th + 1:
                continue
        shifted_ids = _shifted_downstream(lid)
        moving = [(lid, (tx, ty, tw, th), (tx, ty, tw, th + leading))]
        for sid in shifted_ids:
            slayer = layer_by_id.get(sid)
            if slayer is not None:
                sx, sy, sw, sh = boxes[id(slayer)]
                moving.append((sid, (sx, sy, sw, sh), (sx, sy + leading, sw, sh)))
        for src_id, orig_s, sim_s in moving:
            mx, my, mw, mh = orig_s
            sx, sy, sw, sh = sim_s
            for tgt_id, (ox, oy, ow, oh) in targets:
                if tgt_id == lid or tgt_id == src_id or tgt_id in shifted_ids:
                    continue
                if oy < my:
                    continue
                h_overlap = min(sx + sw, ox + ow) - max(sx, ox)
                if h_overlap <= 0:
                    continue
                orig_v = max(0.0, min(my + mh, oy + oh) - max(my, oy))
                sim_v = max(0.0, min(sy + sh, oy + oh) - max(sy, oy))
                if sim_v > orig_v + 0.5:
                    pair = (lid, tgt_id)
                    if pair not in seen_pairs:
                        seen_pairs.add(pair)
                        reflow_risks.append({
                            'source': lid,
                            'target': tgt_id,
                            'simulated_overlap_px': round(sim_v, 1),
                        })

    result = {
        'has_layout_grid': has_grid,
        'layout_grid_count': len(raw_grids) if isinstance(raw_grids, list) else 0,
        'autolayout_coverage': auto_ratio,
        'autolayout_container_count': len(auto_containers),
        'grid_container_count': len(grid_containers),
        'grid_8px_alignment_ratio': align_ratio,
        'repeated_uncomponentized_groups': repeated_count,
        'distinct_spacing_sizes': len(spacing_values),
        'responsive_bounds_count': bounds_count,
        'effect_styled_count': effect_styled_count,
        'auto_solve_container_count': auto_solve_count,
        'has_explicit_mode': bool(state.get('explicit_mode')),
        'reflow_overlap_risk_count': len(reflow_risks),
        'reflow_overlap_risks': reflow_risks,
    }
    if warn is not None:
        if not has_grid:
            warn('warning', 'missing-layout-grid', 'screen', '화면에 반응형 컬럼·공간 layout_grids가 선언되지 않았습니다.' if legacy
                 else 'layout_grids가 비어 있어 플러그인이 넣는 기본 컬럼 그리드까지 꺼집니다.')
        if total_items >= 3 and auto_ratio < 0.5:
            warn('warning', 'low-autolayout-coverage', 'screen', '요소의 Auto Layout 커버리지(%.0f%%)가 기준 50%%보다 낮습니다.' % (auto_ratio * 100))
        if repeated_count > 0:
            warn('warning', 'repeated-uncomponentized-pattern', repeated[0][0], '반복되는 동일 구조 패턴 %d개 그룹이 컴포넌트로 추출되지 않았습니다.' % repeated_count)
        if align_total >= 4 and align_ratio < 0.75:
            warn('warning', 'off-8px-grid', first_off_grid or 'screen', '8px 공간 그리드 정렬 비율(%.0f%%)이 기준 75%%보다 낮습니다.' % (align_ratio * 100))
        if len(spacing_values) > 8:
            warn('warning', 'magic-number-proliferation', 'screen', '고유 간격·패딩 수치가 %d종으로 과다하여 스케일 토큰 정리가 필요합니다.' % len(spacing_values))
        for risk in reflow_risks:
            warn('warning', 'text-reflow-overlap-risk', risk['source'],
                 '텍스트 "%s"가 1줄 늘어날 때 "%s"와 약 %gpx 겹칠 위험이 있습니다.' % (
                     risk['source'], risk['target'], risk['simulated_overlap_px']))
    return result


_AESTHETIC_WARNING_CODES = (
    'weak-type-hierarchy',
    'text-overcrowding',
    'ai-slop-pattern',
    'whitespace-imbalance',
    'weak-cta-hierarchy',
)
_EXPERT_WARNING_CODES = (
    'missing-layout-grid',
    'low-autolayout-coverage',
    'repeated-uncomponentized-pattern',
    'off-8px-grid',
    'magic-number-proliferation',
    'text-reflow-overlap-risk',
)


def _safe_rgb(colors, value):
    if isinstance(value, str) and value in colors:
        try:
            return _facade()._rgb(colors[value])
        except ValueError:
            return None
    if isinstance(value, str) and value.startswith('#') and len(value) == 7:
        try:
            return _facade()._rgb(value)
        except ValueError:
            return None
    return None


def _is_violet_slop_rgb(rgb):
    if not rgb:
        return False
    h, _l, s = colorsys.rgb_to_hls(*rgb)
    hue_deg = h * 360.0
    return 230.0 <= hue_deg <= 295.0 and s >= 0.45


def _is_stock_cream(rgb):
    if not rgb:
        return False
    hue, light, _s = colorsys.rgb_to_hls(*rgb)
    return 25 <= hue * 360 <= 65 and light >= .84 and .015 <= max(rgb) - min(rgb) <= .13


def _is_stock_clay(rgb):
    # Starts at 5 degrees so a plain danger red on a warm canvas is not read as terracotta.
    if not rgb:
        return False
    hue, light, saturation = colorsys.rgb_to_hls(*rgb)
    return 5 <= hue * 360 <= 45 and .25 <= light <= .62 and .35 <= saturation <= .8


def _eyebrow_ids(texts, boxes):
    """Small tracked or upper-case labels sitting directly on a worded heading, and the number of such headings."""
    def worded(layer):
        return re.search(r'[^\W\d_]{2}', str(layer.get('value', '')))
    headings = [l for l in texts if color_values.is_finite_number(l.get('size')) and l['size'] >= 20 and id(l) in boxes and worded(l)]
    found = []
    for layer in texts:
        size, value = layer.get('size'), str(layer.get('value', '')).strip()
        tracking = layer.get('letter_spacing', 0)
        if not color_values.is_finite_number(size) or size > 16 or len(value) > 40 or id(layer) not in boxes or not worded(layer):
            continue
        if not (value.isupper() or color_values.is_finite_number(tracking) and tracking >= .04 * size):
            continue
        x, y, w, h = boxes[id(layer)]
        for heading in headings:
            hx, hy, hw, _hh = boxes[id(heading)]
            aligned = abs(hx - x) <= 8 or abs(hx + hw / 2 - x - w / 2) <= 8
            if heading['size'] >= 1.4 * size and aligned and -4 <= hy - (y + h) <= 32:
                found.append(layer.get('id', 'text'))
                break
    return found, len(headings)


_SECTION_NUMBER = re.compile(r'(?:no\.?\s*)?(0\d)(?:\s*[/.·:|)—–-]?\s*[^\W\d].*)?', re.I)


def _stock_look_signals(state, texts, layers, boxes, colors, control_fills, tells):
    """Generated-page clichés beyond violet gradients: [(reason, layer ids)]."""
    signals = []
    if tells:
        eyebrows, headings = _eyebrow_ids(texts, boxes)
        # One named kicker is a system; more than one per three sections is a reflex.
        if len(eyebrows) >= 3 and len(eyebrows) > math.ceil(headings / 3):
            signals.append(('제목 %d개 중 %d개 위에 소제목 라벨 반복' % (headings, len(eyebrows)), eyebrows))
        numbered = {}
        for layer in texts:
            match = _SECTION_NUMBER.fullmatch(str(layer.get('value', '')).strip())
            if match:
                numbered.setdefault(match.group(1), layer.get('id', 'text'))
        if {'01', '02', '03'} <= numbered.keys():
            signals.append(('01/02/03 섹션 번호 장식', [numbered[key] for key in sorted(numbered)]))
    grounds = [state.get('bg')] + [l.get('fill') for l in layers if l.get('role') in ('background', 'surface') and id(l) in boxes
                                   and _is_full_bleed(l, boxes[id(l)], float(state.get('width') or 0), float(state.get('height') or 0))]
    if any(_is_stock_cream(_safe_rgb(colors, ground)) for ground in grounds):
        frame = float(state.get('width') or 0) * float(state.get('height') or 0)
        clay = [l.get('id', 'layer') for l in layers if l.get('kind') != 'text' and id(l) in boxes
                and boxes[id(l)][2] * boxes[id(l)][3] >= .01 * frame and _is_stock_clay(_safe_rgb(colors, l.get('fill')))]
        clay += [cid for cid, fill in control_fills if _is_stock_clay(_safe_rgb(colors, fill))]
        if clay:
            signals.append(('크림 바탕과 테라코타·황토 강조색의 기본 조합', clay))
    return signals


def _occupied_ratio_grid(width, height, boxes):
    if width <= 0 or height <= 0 or not boxes:
        return 0.0
    cols, rows = 32, 32
    mask = [0] * rows
    cw, ch = width / cols, height / rows
    for bx, by, bw, bh in boxes:
        if bw <= 0 or bh <= 0:
            continue
        c0 = max(0, min(cols - 1, int(bx / cw)))
        c1 = max(0, min(cols - 1, int((bx + bw - 1e-6) / cw)))
        r0 = max(0, min(rows - 1, int(by / ch)))
        r1 = max(0, min(rows - 1, int((by + bh - 1e-6) / ch)))
        row_bits = ((1 << (c1 - c0 + 1)) - 1) << c0
        for r in range(r0, r1 + 1):
            mask[r] |= row_bits
    return sum(m.bit_count() for m in mask) / float(cols * rows)


def _collect_state_controls(state, variants, candidate=None):
    cand_variants = (candidate.get('variants') or {}) if isinstance(candidate, dict) else {}
    vmap = variants or {}
    controls = [(key, box, vmap.get(key) or cand_variants.get(key)) for key, box in (state.get('control_boxes') or {}).items()]
    for key, spec in (state.get('product_buttons') or {}).items():
        if isinstance(spec, dict):
            controls.append((key, spec.get('box'), spec.get('variant')))
    return controls


def _compute_aesthetic_quality(state, candidate, viewport, layers, boxes, colors, entry, variants=None, warn=None, kind='marketing', legacy=False):
    """Compute quantitative anti-slop aesthetic metrics, warnings, and structured remediations."""
    width = float(state.get('width') or 0)
    height = float(state.get('height') or 0)
    frame_area = max(width * height, 1.0)
    texts = [l for l in layers if l.get('kind') == 'text' and str(l.get('value', '')).strip()]
    non_bg = [l for l in layers if l.get('role') != 'background']
    remediations = []
    rules = SURFACE_RULES[kind]

    def record(code, category, priority, target_layer, message, metric, observed, target, affected=None):
        if warn is not None:
            warn('warning', code, target_layer, message)
        remediations.append({
            'code': code,
            'category': category,
            'priority': priority,
            'count': len(affected) if affected else 1,
            'layers': list(affected) if affected else ([target_layer] if target_layer else []),
            'metric': metric,
            'observed': observed,
            'target': target,
            'fix': _facade().FIX[code],
        })

    # 1. Typography hierarchy & line-height rhythm + text overcrowding
    sizes = [float(l['size']) for l in texts if isinstance(l.get('size'), (int, float)) and not isinstance(l.get('size'), bool) and math.isfinite(l['size']) and l['size'] > 0]
    type_contrast = round(max(sizes) / min(sizes), 3) if len(sizes) >= 2 else 1.0
    bad_leading = []
    for t in texts:
        tsize = t.get('size')
        tlead = t.get('leading')
        if isinstance(tsize, (int, float)) and isinstance(tlead, (int, float)) and not isinstance(tsize, bool) and not isinstance(tlead, bool) and tsize > 0 and math.isfinite(tlead):
            ratio = float(tlead) / float(tsize)
            if (tsize <= 20 and (ratio < 1.15 or ratio > 2.0)) or (tsize > 20 and (ratio < 0.95 or ratio > 1.7)):
                bad_leading.append(t.get('id', 'text'))
    bad_tracking = [] if legacy else [
        t.get('id', 'text') for t in texts
        if color_values.is_finite_number(t.get('size')) and t['size'] > 0 and color_values.is_finite_number(t.get('letter_spacing'))
        and not -.08 <= t['letter_spacing'] / t['size'] <= (.25 if str(t.get('value', '')).isupper() else .12 if t['size'] <= 16 else .06)
    ]
    weak_type = (len(texts) >= 2 and type_contrast < 1.5) or bool(bad_leading)
    if bad_tracking and not weak_type:
        record('weak-type-hierarchy', 'typography', 'high', bad_tracking[0], '텍스트 %s의 자간이 글자 크기에 비해 지나쳐 낱말이 흩어지거나 뭉칩니다.' % bad_tracking[0],
               'letter_spacing_em', len(bad_tracking), '-0.08..0.06em (16px 이하 0.12em, 대문자 0.25em까지)', bad_tracking)
    if weak_type:
        layer_id = bad_leading[0] if bad_leading else (texts[0].get('id', 'screen') if texts else 'screen')
        msg = (
            '제목/본문 글자 크기 대비(%.2fx)가 낮거나 행간 비율이 부자연스럽습니다.' % type_contrast
            if len(texts) >= 2 and type_contrast < 1.5
            else '텍스트 %s의 행간 비율이 가독 권장 범위를 벗어났습니다.' % layer_id
        )
        record('weak-type-hierarchy', 'typography', 'high', layer_id, msg, 'type_contrast_ratio', type_contrast, '>= 1.5', bad_leading or [t.get('id', 'text') for t in texts[:3]])

    text_area = sum(boxes[id(t)][2] * boxes[id(t)][3] for t in texts if id(t) in boxes)
    text_density = round(min(1.0, text_area / frame_area), 3)
    if text_density > 0.55:
        record('text-overcrowding', 'typography', 'medium', 'screen', '텍스트 면적이 프레임의 %.0f%%를 차지해 시각적으로 과밀합니다.' % (text_density * 100), 'text_density', text_density, '<= 0.55', [t.get('id', 'text') for t in texts[:4]])

    # 2. Anti-slop cliché pattern signals
    card_groups = {}
    shadow_layers = []
    surface_radii = []
    violet_slop_layers = []
    for layer in non_bg:
        role = layer.get('role')
        if layer.get('kind') in ('rect', 'frame') and role in ('surface', 'frame', None) and id(layer) in boxes:
            _lx, _ly, lw, lh = boxes[id(layer)]
            sig = (int(round(lw / 8.0) * 8), int(round(lh / 8.0) * 8), layer.get('fill') or '', round(float(layer.get('radius') or 0), 1))
            card_groups.setdefault(sig, []).append(layer.get('id', 'layer'))
        has_legacy_shadows = isinstance(layer.get('shadows'), list) and bool(layer['shadows'])
        has_effect_shadows = any(
            isinstance(eff, dict) and eff.get('type') in ('DROP_SHADOW', 'INNER_SHADOW') and eff.get('visible', True) is not False
            for eff in (layer.get('effects') or ())
        )
        if has_legacy_shadows or has_effect_shadows:
            shadow_layers.append(layer.get('id', 'layer'))
        if layer.get('kind') == 'rect' and role in ('surface', 'frame'):
            surface_radii.append(float(layer.get('radius') or 0))
        if layer.get('kind') == 'gradient':
            for stop in layer.get('stops') or ():
                if isinstance(stop, dict) and _is_violet_slop_rgb(_safe_rgb(colors, stop.get('color'))):
                    violet_slop_layers.append(layer.get('id', 'gradient'))
                    break
        elif _is_violet_slop_rgb(_safe_rgb(colors, layer.get('fill'))):
            violet_slop_layers.append(layer.get('id', 'layer'))

    for container in (state.get('containers') or ()):
        if not isinstance(container, dict):
            continue
        has_c_legacy = isinstance(container.get('shadows'), list) and bool(container['shadows'])
        has_c_effect = any(
            isinstance(eff, dict) and eff.get('type') in ('DROP_SHADOW', 'INNER_SHADOW') and eff.get('visible', True) is not False
            for eff in (container.get('effects') or ())
        )
        if has_c_legacy or has_c_effect:
            shadow_layers.append(container.get('key', 'container'))

    uniform_cards = max((ids for ids in card_groups.values()), key=len, default=[])
    uniform_large_radius = (
        len(surface_radii) >= 4
        and sum(1 for r in surface_radii if r >= 12) >= len(surface_radii) * 0.8
        and len({round(r) for r in surface_radii}) == 1
    )
    slop_reasons = []
    if len(uniform_cards) >= 4 and rules['tells']:
        slop_reasons.append('균일 카드 %d개 반복' % len(uniform_cards))
    if violet_slop_layers and (any(l.get('kind') == 'gradient' for l in non_bg) or len(shadow_layers) >= 4 or uniform_large_radius):
        slop_reasons.append('보라·인디고 계열 그라디언트/글로우 편중')
    if len(shadow_layers) >= 6:
        slop_reasons.append('과도한 그림자 레이어(%d개)' % len(shadow_layers))
    if uniform_large_radius and len(uniform_cards) >= 3 and rules['tells']:
        slop_reasons.append('모든 카드에 동일한 큰 반경(%dpx) 반복' % round(surface_radii[0]))

    controls = _collect_state_controls(state, variants, candidate=candidate)
    stock_layers = []
    if not legacy:
        styles = (candidate.get('control_styles') or {}).get(viewport) or {}
        fills = [(cid, (styles.get(variant) or {}).get('fill')) for cid, _box, variant in controls if isinstance(variant, str)]
        for reason, ids in _stock_look_signals(state, texts, non_bg, boxes, colors, fills, rules['tells']):
            slop_reasons.append(reason)
            stock_layers.extend(ids)
    if slop_reasons:
        affected = (uniform_cards[:4] if len(uniform_cards) >= 4 and rules['tells'] else violet_slop_layers[:4] or stock_layers[:4] or shadow_layers[:4])
        record('ai-slop-pattern', 'anti-slop', 'medium', affected[0] if affected else 'screen', 'AI 템플릿 전형 패턴이 감지되었습니다(%s).' % ', '.join(slop_reasons), 'slop_signal_count', len(slop_reasons), '0', affected)

    # 3. Whitespace / negative space balance via union bitmask grid
    occ_boxes = [boxes[id(l)] for l in non_bg if id(l) in boxes and (legacy or not _is_full_bleed(l, boxes[id(l)], width, height))]
    for _cid, box, _var in controls:
        if isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in box):
            occ_boxes.append((float(box[0]), float(box[1]), float(box[2]), float(box[3])))
    whitespace_ratio = round(max(0.0, 1.0 - _occupied_ratio_grid(width, height, occ_boxes)), 3)
    least = rules['whitespace']
    if whitespace_ratio < least or (entry and rules['density'] and (non_bg or controls) and whitespace_ratio > 0.88):
        msg = (
            '여백 비율(%.0f%%)이 %.0f%% 미만으로 화면이 과밀합니다.' % (whitespace_ratio * 100, least * 100)
            if whitespace_ratio < least
            else '진입 화면 여백 비율(%.0f%%)이 88%%를 넘어 시각적 밀도가 부족합니다.' % (whitespace_ratio * 100)
        )
        record('whitespace-imbalance', 'balance', 'medium', 'screen', msg, 'whitespace_ratio', whitespace_ratio, '%.2f..0.88' % least, [])

    # 4. Primary CTA focal prominence
    cta_styles = (candidate.get('control_styles') or {}).get(viewport) or {}
    bg_rgb = _safe_rgb(colors, state.get('bg'))
    primary_ctas = []
    weak_ctas = []
    cta_areas = []
    for cid, box, variant in controls:
        if not (isinstance(box, list) and len(box) == 4):
            continue
        style = cta_styles.get(variant) if isinstance(variant, str) else None
        if not isinstance(style, dict) and len(cta_styles) == 1:
            only_style = next(iter(cta_styles.values()))
            style = only_style if isinstance(only_style, dict) else None
        area = max(0.0, float(box[2])) * max(0.0, float(box[3]))
        fill_name = style.get('fill') if isinstance(style, dict) else None
        fill_rgb = _safe_rgb(colors, fill_name)
        cr = round(_facade().contrast_ratio(fill_rgb, bg_rgb), 2) if (fill_rgb and bg_rgb) else None
        v_low = str(variant or '').casefold()
        is_secondary_hint = any(tok in v_low for tok in ('secondary', 'ghost', 'outline', 'subtle', 'text', 'link'))
        is_primary_fill = bool(fill_name) and not is_secondary_hint and (cr is None or cr >= 2.5)
        cta_areas.append((cid, area, is_primary_fill, fill_name, cr))
        if is_primary_fill:
            primary_ctas.append((cid, fill_name, area))
        elif fill_rgb and bg_rgb and cr is not None and cr < 3.0 and any(tok in v_low for tok in ('primary', 'cta', 'submit', 'main')):
            weak_ctas.append(cid)

    cta_problem = None
    if len(primary_ctas) >= 2 and len({f for _id, f, _a in primary_ctas}) == 1:
        cta_problem = ('중요도 강조 CTA 버튼 %d개(%s)가 동일 강조 색상을 공유해 시선이 분산됩니다.' % (len(primary_ctas), ', '.join(c[0] for c in primary_ctas[:3])), [c[0] for c in primary_ctas])
    elif weak_ctas:
        cta_problem = ('주 CTA 버튼(%s)과 배경의 대비가 3.0:1 미만으로 시인성이 약합니다.' % weak_ctas[0], weak_ctas)
    elif primary_ctas and len(cta_areas) >= 2:
        max_sec_area = max((a for _cid, a, isp, _f, _c in cta_areas if not isp), default=0.0)
        max_pri_area = max(a for _cid, _f, a in primary_ctas)
        if max_sec_area > 0 and max_pri_area < max_sec_area * 0.85:
            cta_problem = ('주 CTA 크기가 보조 컨트롤보다 작아 시각적 우선순위가 약합니다.', [c[0] for c in primary_ctas])
    if cta_problem:
        msg, affected = cta_problem
        record('weak-cta-hierarchy', 'hierarchy', 'high', affected[0], msg, 'primary_cta_count', len(primary_ctas), '1 distinct prominent CTA', affected)

    return {
        'type_contrast_ratio': type_contrast,
        'text_density': text_density,
        'whitespace_ratio': whitespace_ratio,
        'uniform_card_cluster': len(uniform_cards),
        'shadow_layer_count': len(shadow_layers),
        'primary_cta_count': len(primary_ctas),
        'remediations': remediations,
    }


def _summarize_aesthetic_rows(rows):
    n = len(rows)
    remediations = [item for r in rows for item in r.get('remediations', ())]
    return {
        'screen_count': n,
        'avg_type_contrast_ratio': round(sum(r['type_contrast_ratio'] for r in rows) / n, 3) if n else 0.0,
        'max_text_density': max((r['text_density'] for r in rows), default=0.0),
        'avg_whitespace_ratio': round(sum(r['whitespace_ratio'] for r in rows) / n, 3) if n else 0.0,
        'max_uniform_card_cluster': max((r['uniform_card_cluster'] for r in rows), default=0),
        'max_shadow_layer_count': max((r['shadow_layer_count'] for r in rows), default=0),
        'remediations': remediations,
    }


def _summarize_expert_rows(expert_rows):
    n = len(expert_rows)
    return {
        'screen_count': n,
        'layout_grid_coverage': round(sum(1 for r in expert_rows if r['has_layout_grid']) / n, 3) if n else 0.0,
        'autolayout_coverage': round(sum(r['autolayout_coverage'] for r in expert_rows) / n, 3) if n else 0.0,
        'grid_8px_alignment_ratio': round(sum(r['grid_8px_alignment_ratio'] for r in expert_rows) / n, 3) if n else 0.0,
        'grid_container_count': sum(r['grid_container_count'] for r in expert_rows),
        'repeated_uncomponentized_groups': sum(r['repeated_uncomponentized_groups'] for r in expert_rows),
        'max_distinct_spacing_sizes': max((r['distinct_spacing_sizes'] for r in expert_rows), default=0),
        'responsive_bounds_count': sum(r.get('responsive_bounds_count', 0) for r in expert_rows),
        'effect_styled_count': sum(r.get('effect_styled_count', 0) for r in expert_rows),
        'auto_solve_container_count': sum(r.get('auto_solve_container_count', 0) for r in expert_rows),
        'multi_mode_enabled': any(r.get('has_explicit_mode') for r in expert_rows),
        'reflow_overlap_risk_count': sum(r.get('reflow_overlap_risk_count', 0) for r in expert_rows),
    }



def expert_metrics(layout, layout_dir=None):
    """Evaluate read-only senior Figma architecture coverage metrics without mutating default evaluate() output."""
    if not isinstance(layout, dict) or layout.get('schema') not in (_facade().LAYOUT_SCHEMA, schema_ids.ID['authoredNativeProduction']):
        raise ValueError('schema %s의 authored native layout이 필요합니다.' % _facade().LAYOUT_SCHEMA)
    expert_rows = []
    for candidate in _facade()._candidates(layout):
        for _viewport, states in (candidate.get('state_layouts') or {}).items():
            for _state_id, state in states.items():
                layers = [l for l in state.get('layers', []) if isinstance(l, dict)]
                boxes = {id(l): _facade()._box(l) for l in layers if all(k in l for k in ('x', 'y', 'w', 'h'))}
                expert_rows.append(_compute_expert_architecture(state, layers, boxes))
    return _summarize_expert_rows(expert_rows)


def aesthetic_metrics(layout, layout_dir=None):
    """Evaluate read-only quantitative anti-slop aesthetic metrics without mutating default evaluate() output."""
    if not isinstance(layout, dict) or layout.get('schema') not in (_facade().LAYOUT_SCHEMA, schema_ids.ID['authoredNativeProduction']):
        raise ValueError('schema %s의 authored native layout이 필요합니다.' % _facade().LAYOUT_SCHEMA)
    rows = []
    for candidate in _facade()._candidates(layout):
        colors = candidate.get('colors') or {}
        variants = _facade()._variants(candidate, layout_dir)
        for viewport, states in (candidate.get('state_layouts') or {}).items():
            for index, (_state_id, state) in enumerate(states.items()):
                layers = [l for l in state.get('layers', []) if isinstance(l, dict)]
                boxes = {id(l): _facade()._box(l) for l in layers if all(k in l for k in ('x', 'y', 'w', 'h'))}
                rows.append(_compute_aesthetic_quality(state, candidate, viewport, layers, boxes, colors, index == 0, variants=variants,
                                                       kind=surface_kind(layout, candidate, viewport, state, next(iter(states.values())))[0]))
    return _summarize_aesthetic_rows(rows)

