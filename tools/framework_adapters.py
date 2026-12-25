"""Unified cross-platform UI tree & computed-style adapters for Draftmaru v2."""
from __future__ import annotations

import math
import re

import runtime_limits

FRAMEWORKS = (
    'swiftui',
    'uikit',
    'compose',
    'android-view',
    'react-native',
    'flutter',
    'web',
    'unknown',
)

ROLES = (
    'button',
    'text',
    'input',
    'image',
    'nav',
    'tab',
    'modal',
    'list',
    'container',
    'unknown',
)

_SEMANTIC_ID_KEYS = (
    'semantic_id',
    'semanticId',
    'semanticKey',
    'testID',
    'testId',
    'test_id',
    'testTag',
    'accessibilityIdentifier',
    'semanticsIdentifier',
    'data-testid',
    'data_testid',
    'identifier',
    'id',
)


def _max_tree_nodes() -> int:
    return int(runtime_limits.LIMITS['deviceFarm']['maxTreeNodes'])


def _coerce_bounds(value) -> list[int | float] | None:
    if isinstance(value, dict):
        if all(key in value for key in ('x', 'y', 'width', 'height')):
            x, y, w, h = value['x'], value['y'], value['width'], value['height']
            if all(type(num) in (int, float) and math.isfinite(num) for num in (x, y, w, h)):
                return [x, y, x + w, y + h]
        if all(key in value for key in ('left', 'top', 'right', 'bottom')):
            coords = (value['left'], value['top'], value['right'], value['bottom'])
            if all(type(num) in (int, float) and math.isfinite(num) for num in coords):
                return list(coords)
        return None
    if isinstance(value, (list, tuple)) and len(value) == 4:
        if all(type(num) in (int, float) and math.isfinite(num) for num in value):
            return list(value)
    return None


def _strip_android_package_prefix(identifier: str) -> str:
    if ':id/' in identifier:
        return identifier.split(':id/', 1)[1].strip()
    return identifier.strip()


def extract_semantic_key(node: dict) -> str:
    """Extract the canonical cross-platform semantic identifier from a raw or normalized node."""
    if not isinstance(node, dict):
        return ''
    for key in _SEMANTIC_ID_KEYS:
        raw = node.get(key)
        if isinstance(raw, str) and raw.strip():
            return _strip_android_package_prefix(raw)
    props = node.get('props')
    if isinstance(props, dict):
        for key in _SEMANTIC_ID_KEYS:
            raw = props.get(key)
            if isinstance(raw, str) and raw.strip():
                return _strip_android_package_prefix(raw)
    return ''


def _infer_framework_from_node(node: dict, platform: str) -> str:
    explicit = node.get('framework')
    if isinstance(explicit, str) and explicit in FRAMEWORKS and explicit != 'unknown':
        return explicit
    cls = str(node.get('class_name') or node.get('elementType') or node.get('class') or '').casefold()
    raw_id = str(node.get('id') or node.get('identifier') or '')
    if 'flutter' in cls or node.get('semanticsIdentifier') or 'semantics' in cls:
        return 'flutter'
    if 'rct' in cls or 'react' in cls or isinstance(node.get('testID'), str):
        return 'react-native'
    if 'compose' in cls or isinstance(node.get('testTag'), str):
        return 'compose'
    if 'swiftui' in cls:
        return 'swiftui'
    if platform == 'web' or cls.startswith('html') or 'data-testid' in node:
        return 'web'
    if platform == 'ios':
        if 'ui' in cls or cls.startswith('xcuielement'):
            return 'uikit'
        return 'swiftui' if cls else 'uikit'
    if platform == 'android':
        if raw_id or 'android.' in cls or 'androidx.' in cls:
            return 'android-view'
    return 'unknown'


def detect_framework(nodes: list[dict] | None, platform: str, hint: str | None = None) -> str:
    """Detect the dominant UI framework across raw or normalized tree nodes."""
    if isinstance(hint, str) and hint in FRAMEWORKS and hint != 'unknown':
        return hint
    if platform == 'web':
        return 'web'
    if not nodes:
        if platform == 'ios':
            return 'uikit'
        if platform == 'android':
            return 'android-view'
        return 'unknown'
    counts: dict[str, int] = {}
    for node in nodes:
        if not isinstance(node, dict):
            continue
        fw = _infer_framework_from_node(node, platform)
        if fw != 'unknown':
            weight = 3 if fw in ('compose', 'react-native', 'flutter', 'swiftui') else 1
            counts[fw] = counts.get(fw, 0) + weight
    if not counts:
        return 'uikit' if platform == 'ios' else ('android-view' if platform == 'android' else 'unknown')
    return max(counts.items(), key=lambda item: (item[1], item[0]))[0]


def infer_role(node: dict) -> str:
    """Map raw framework element types/tags to a uniform semantic UI role."""
    explicit = node.get('role')
    if isinstance(explicit, str) and explicit in ROLES and explicit != 'unknown':
        return explicit
    cls = str(node.get('class_name') or node.get('elementType') or node.get('tag') or '').casefold()
    if any(token in cls for token in ('textfield', 'textinput', 'edittext', 'input', 'textarea', 'searchbar')):
        return 'input'
    if any(token in cls for token in ('button', 'cta', 'touchable', 'pressable')):
        return 'button'
    if any(token in cls for token in ('navigationbar', 'topappbar', 'appbar', 'header', 'nav')):
        return 'nav'
    if any(token in cls for token in ('recyclerview', 'listview', 'scrollview', 'flatlist', 'collection', 'table')):
        return 'list'
    if any(token in cls for token in ('tabbar', 'bottomnavigation', 'tab')):
        return 'tab'
    if any(token in cls for token in ('dialog', 'modal', 'sheet', 'alert', 'popup')):
        return 'modal'
    if any(token in cls for token in ('imageview', 'image', 'icon', 'svg', 'img')):
        return 'image'
    if any(token in cls for token in ('textview', 'statictext', 'text', 'label', 'heading', 'span')) or cls.rpartition('.')[2] == 'p':
        return 'text'
    if node.get('clickable') or node.get('hittable'):
        return 'button'
    if (node.get('text') or node.get('characters') or '').strip():
        return 'text'
    if any(token in cls for token in ('view', 'group', 'layout', 'box', 'frame', 'div', 'section', 'column', 'row')):
        return 'container'
    return 'unknown'


def _finite_number(value) -> float | None:
    if isinstance(value, str) and re.fullmatch(r'-?\d+(\.\d+)?px', value):  # The way a browser reports a length.
        return float(value[:-2])
    if type(value) in (int, float) and math.isfinite(value):
        return float(value)
    return None


def normalize_computed_style(raw_style) -> dict | None:
    """Normalize observed device computed styles when present; never synthesize missing data."""
    if not isinstance(raw_style, dict) or not raw_style:
        return None
    out: dict = {}
    font_size = _finite_number(raw_style.get('font_size_px', raw_style.get('fontSizePx', raw_style.get('fontSize'))))
    if font_size is not None and font_size >= 0:
        out['font_size_px'] = round(font_size, 3)

    for src_key, dst_key in (
        ('color_hex', 'color_hex'),
        ('textColor', 'color_hex'),
        ('color', 'color_hex'),
        ('background_hex', 'background_hex'),
        ('backgroundColor', 'background_hex'),
        ('background', 'background_hex'),
    ):
        val = raw_style.get(src_key)
        if dst_key not in out and isinstance(val, str) and val.strip():
            out[dst_key] = val.strip()

    padding = raw_style.get('padding')
    if isinstance(padding, dict):
        norm_pad = {}
        for side in ('top', 'right', 'bottom', 'left'):
            num = _finite_number(padding.get(side))
            if num is not None:
                norm_pad[side] = round(num, 3)
        if norm_pad:
            out['padding'] = norm_pad
    elif isinstance(padding, (list, tuple)) and len(padding) == 4:
        nums = [_finite_number(v) for v in padding]
        if all(num is not None for num in nums):
            out['padding'] = {
                'top': round(nums[0], 3),
                'right': round(nums[1], 3),
                'bottom': round(nums[2], 3),
                'left': round(nums[3], 3),
            }

    radius = _finite_number(raw_style.get('corner_radius', raw_style.get('cornerRadius', raw_style.get('borderRadius'))))
    if radius is not None and radius >= 0:
        out['corner_radius'] = round(radius, 3)

    line_count = raw_style.get('line_count', raw_style.get('lineCount'))
    if type(line_count) is int and line_count >= 0:
        out['line_count'] = line_count

    if 'ellipsized' in raw_style:
        out['ellipsized'] = bool(raw_style.get('ellipsized'))

    font_weight = raw_style.get('font_weight', raw_style.get('fontWeight'))
    if isinstance(font_weight, (str, int, float)) and not isinstance(font_weight, bool):
        out['font_weight'] = font_weight

    return out or None


def normalize_node(
    raw: dict,
    *,
    platform: str,
    framework: str | None = None,
    density: float = 1.0,
    index: int = 0,
) -> dict:
    """Normalize a single UI element from any supported mobile or web framework."""
    if not isinstance(raw, dict):
        raise ValueError('Framework adapter node must be an object')
    bounds = _coerce_bounds(raw.get('bounds') if 'bounds' in raw else raw.get('frame', raw.get('rect')))
    if bounds is None:
        raise ValueError('Framework adapter node requires numeric bounds/frame/rect')
    if type(density) not in (int, float) or not math.isfinite(density) or density <= 0:
        raise ValueError('Device density must be a positive finite number')

    raw_parent = raw.get('parent_bounds') if 'parent_bounds' in raw else raw.get('parentFrame')
    parent_bounds = _coerce_bounds(raw_parent) if raw_parent is not None else None

    raw_text = raw.get('text')
    if raw_text is None:
        raw_text = raw.get('value', raw.get('innerText', ''))
    text = raw_text if isinstance(raw_text, str) else ''

    raw_label = raw.get('label', raw.get('contentDesc', raw.get('ariaLabel', '')))
    label = raw_label if isinstance(raw_label, str) else ''

    raw_id = raw.get('id')
    if raw_id is None:
        for id_key in ('identifier', 'resourceId', 'accessibilityIdentifier', 'testID', 'testTag', 'semanticsIdentifier', 'data-testid'):
            if isinstance(raw.get(id_key), str) and raw.get(id_key):
                raw_id = raw.get(id_key)
                break
    node_id = raw_id if isinstance(raw_id, str) else ''

    raw_class = raw.get('class_name') if 'class_name' in raw else raw.get('elementType', raw.get('tag', ''))
    class_name = raw_class if isinstance(raw_class, str) else ''

    semantic_id = extract_semantic_key(raw) or _strip_android_package_prefix(node_id)
    clickable = bool(raw.get('clickable')) if 'clickable' in raw else bool(raw.get('hittable', False))
    truncated = bool(raw.get('truncated', False))
    if not truncated:
        stripped = (text or label).strip()
        truncated = bool(stripped) and (stripped.endswith('\u2026') or stripped.endswith('...'))

    computed_style = normalize_computed_style(raw.get('computed_style') or raw.get('style'))
    if computed_style and computed_style.get('ellipsized') is True:
        truncated = True

    width_pt = round(max(0.0, float(bounds[2] - bounds[0])) / float(density), 2)
    height_pt = round(max(0.0, float(bounds[3] - bounds[1])) / float(density), 2)
    detected_fw = framework if framework and framework in FRAMEWORKS else _infer_framework_from_node(raw, platform)

    out = {
        'index': raw.get('index', index) if type(raw.get('index')) is int else index,
        'id': node_id,
        'semantic_id': semantic_id,
        'framework': detected_fw,
        'role': infer_role({**raw, 'class_name': class_name, 'text': text, 'clickable': clickable}),
        'text': text,
        'label': label,
        'class_name': class_name,
        'bounds': bounds,
        'parent_bounds': parent_bounds,
        'touch_target_pt': [width_pt, height_pt],
        'clickable': clickable,
        'enabled': bool(raw.get('enabled', True)),
        'visible': bool(raw.get('visible', True)),
        'clipped': bool(raw.get('clipped', False)),
        'truncated': truncated,
        'is_leaf_text': bool(raw.get('is_leaf_text', bool(text.strip()))),
        'computed_style': computed_style,
    }
    if raw.get('scroll_range') is not None:
        out['scroll_range'] = raw['scroll_range']
    return out


def normalize_tree(
    raw_nodes: list[dict] | None,
    *,
    platform: str,
    framework: str | None = None,
    density: float = 1.0,
) -> tuple[str, list[dict] | None]:
    """Normalize an observed UI hierarchy across frameworks; preserves ``None`` as unobserved."""
    if raw_nodes is None:
        return detect_framework(None, platform, hint=framework), None
    if not isinstance(raw_nodes, list):
        raise ValueError('UI tree must be a list of nodes or None')
    max_nodes = _max_tree_nodes()
    if len(raw_nodes) > max_nodes:
        raise ValueError(f'UI tree exceeds maximum node limit ({max_nodes})')
    resolved_fw = detect_framework(raw_nodes, platform, hint=framework)
    normalized = [
        normalize_node(item, platform=platform, framework=resolved_fw, density=density, index=idx)
        for idx, item in enumerate(raw_nodes)
    ]
    return resolved_fw, normalized


def _device_pixels(rect, dpr: float):
    """A browser measures in CSS pixels, but the screenshot and the other platforms use device pixels."""
    box = _coerce_bounds(rect)
    return box and [value * dpr for value in box]


# Whether a touch at a place misses every element with this box because the window or a scroll area cuts it off.
# A touch between two lines of a text, or on the label of a hidden field, works on the elements around it.
TOUCH_MISSED_EXPR = (
    "(function(x,y,box){var hits=document.elementsFromPoint(x,y);var at=Array.from(document.querySelectorAll('*')).filter(function(e){"
    "var r=e.getBoundingClientRect();return [r.left,r.top,r.right,r.bottom].every(function(v,i){return Math.abs(v-box[i])<2;});});"
    "return at.length>0&&!at.some(function(e){e=e.closest('label')||e.parentElement||e;"
    "for(var s;e.parentElement&&(!/auto|scroll/.test((s=getComputedStyle(e)).overflow)||s.pointerEvents==='none');)e=e.parentElement;"
    "return hits.some(function(hit){return e.contains(hit);});});})"
)


def normalize_cdp_dom(
    cdp_nodes: list[dict] | None,
    *,
    viewport: tuple[int, int] | None = None,
    dpr: float = 1.0,
) -> list[dict] | None:
    """Normalize DOM + ``getComputedStyle`` records collected over Chrome DevTools Protocol."""
    if cdp_nodes is None:
        return None
    if not isinstance(cdp_nodes, list):
        raise ValueError('CDP DOM node payload must be a list or None')
    max_nodes = _max_tree_nodes()
    if len(cdp_nodes) > max_nodes:
        raise ValueError(f'CDP DOM node payload exceeds limit ({max_nodes})')
    if type(dpr) not in (int, float) or not math.isfinite(dpr) or dpr <= 0:
        raise ValueError('CDP device pixel ratio must be positive')
    normalized: list[dict] = []
    for idx, item in enumerate(cdp_nodes):
        if not isinstance(item, dict):
            raise ValueError('CDP DOM entry must be an object')
        rect = item.get('rect') or item.get('bounds') or item.get('frame')
        if rect is None:
            continue
        rect = _device_pixels(rect, dpr)
        style = item.get('computedStyle') or item.get('computed_style') or {}
        if isinstance(style, dict) and item.get('textOverflow') == 'ellipsis':
            style = {**style, 'ellipsized': True}
        parent_rect = _device_pixels(item.get('parentRect') or item.get('parent_bounds'), dpr)
        if parent_rect is None and viewport is not None:
            parent_rect = [0, 0, viewport[0], viewport[1]]
        clickable = bool(item.get('clickable'))
        tag = str(item.get('tag') or item.get('tagName') or '').casefold()
        if not clickable and tag in ('button', 'a', 'input', 'select', 'textarea'):
            clickable = True
        enriched = {
            'index': idx,
            'id': item.get('testId') or item.get('data-testid') or item.get('id') or item.get('selector') or '',
            'data-testid': item.get('testId') or item.get('data-testid') or '',
            'text': item.get('text') or '',
            'label': item.get('ariaLabel') or item.get('label') or '',
            'class_name': f'html.{tag}' if tag else (item.get('class_name') or 'html.element'),
            'framework': 'web',
            'bounds': rect,
            'parent_bounds': parent_rect,
            'scroll_range': item.get('scrollRange') and [value * dpr for value in item['scrollRange']],
            'clickable': clickable,
            'enabled': bool(item.get('enabled', True)),
            'visible': bool(item.get('visible', True)),
            'clipped': bool(item.get('clipped', False)),
            'truncated': bool(item.get('truncated', False)),
            'is_leaf_text': bool(item.get('isLeafText', bool(str(item.get('text') or '').strip()))),
            'computed_style': style,
        }
        normalized.append(normalize_node(enriched, platform='web', framework='web', density=1.0, index=idx))
    return normalized
