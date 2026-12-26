"""Parse, normalize, and evaluate native mobile view hierarchies and PNG captures."""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
import zlib

import runtime_limits

MAX_XML_BYTES = 4 * 1024 * 1024
MAX_TREE_NODES = 4096
MAX_STEP_ISSUES = 256
DEFAULT_EDGE_TOLERANCE_PX = 0
DEFAULT_CLIP_TOLERANCE_PX = 2
DEFAULT_OVERLAP_TOLERANCE_PX = 2
# What evaluate_step reads from the checks of a step.
CHECK_LISTS = ('expect_text', 'expect_id', 'forbid_text', 'allow_ellipsis', 'allow_small_targets', 'protected_ids', 'allow_unsafe_area')
CHECK_KEYS = {
    *CHECK_LISTS, 'require_tree', 'check_offscreen', 'check_clipping', 'check_overlap',
    'edge_tolerance_px', 'clip_tolerance_px', 'overlap_tolerance_px',
    'check_touch_targets', 'min_touch_target_pt', 'platform',
    'check_keyboard_occlusion', 'keyboard_height_px', 'check_safe_area', 'safe_area_insets', 'page_status',
}
# A touch at a place or an element.
TOUCH_ACTIONS = ('tap', 'long_press', 'input_text')
# When nothing changes after one of these, nothing shows that it did anything.
EFFECT_ACTIONS = (*TOUCH_ACTIONS, 'scroll', 'swipe', 'back')
# The one rule for a result: "failed" when a check found something, "unverified" when a check that the plan asked for could not run,
# and "passed" only when all of them ran.
EXIT_CODES = {'passed': 0, 'failed': 1, 'unverified': 3}
# What a step can lack, and how to get it.
UNOBSERVED = {
    'view-tree': 'There is no view tree of the app, so nothing shows that the app is on the screen or what it says. iOS: use app.xctest in an app spec, or '
                 'agent_port in a device matrix. Android: name app.package, and close the window that covers the app. Web: the page is empty, so open another address or raise wait_sec. When the step needs no '
                 'content, for example because it closes the app, set the check "require_tree": false and look at the screenshot.',
    'whole-tree': f'The screen has more than {MAX_TREE_NODES} elements, and the rest was not checked. Check a screen with less content.',
    'app': 'Nothing shows that the app still runs. Name it with app.bundle_id (iOS) or app.package (Android), and make sure that simctl or adb reaches the '
           'device, or use an agent that gives the view tree.',
    'touch-effect': 'The screen was the same after the step, so nothing shows that it did anything. For a touch, name the element with target, or scroll to it '
                    'first. For a scroll or a swipe, start on content that can still move. Raise wait_sec when the app answers later.',
    'page-status': 'There is no HTTP status of the page. Only a page of a web server has one, and only Chrome or a WebView of version 109 or later tells it. '
                   'Remove the check page_status when the step is not about such a page.',
    'page': 'The browser did not open this address, for example because it is a download or a link to another app. The step shows the page from before.',
    'keyboard': 'A keyboard can be open, but its place is not known. Use an agent_port, or give keyboard_height_px.',
    'safe-area': 'The safe area of the device is not known. Give safe_area_insets.',
    'density': 'The pixel density of the device is not known, so the size of a touch target in dp is not known either. Give the target its density: '
               'the number of "adb shell wm density", divided by 160.',
}

_PNG_HEADER = b'\x89PNG\r\n\x1a\n'
_BOUNDS_RE = re.compile(r'-?\d+')
_UNSAFE_XML_RE = re.compile(rb'<!(?:DOCTYPE|ENTITY)\b', re.IGNORECASE)
_ANDROID_STOPPED_RE = re.compile(rb'resource-id="android:id/aerr_')
_ANDROID_HOME_RE = re.compile(rb'package="[^"]*launcher', re.IGNORECASE)


def validate_png(image: bytes) -> tuple[int, int]:
    """Validate a complete PNG image and return ``(width, height)`` in pixels."""
    if not isinstance(image, (bytes, bytearray)) or len(image) < 33 or not bytes(image).startswith(_PNG_HEADER):
        raise ValueError('Invalid PNG screen image')
    raw = bytes(image)
    if raw[12:16] != b'IHDR':
        raise ValueError('Missing PNG header chunk')
    width = int.from_bytes(raw[16:20], 'big')
    height = int.from_bytes(raw[20:24], 'big')
    if width <= 0 or height <= 0:
        raise ValueError('Invalid PNG screen dimensions')
    cursor = 8
    pixels = False
    while cursor + 12 <= len(raw):
        size = int.from_bytes(raw[cursor:cursor + 4], 'big')
        if size > len(raw) - cursor - 12:
            raise ValueError('Truncated PNG chunk')
        chunk_type = raw[cursor + 4:cursor + 8]
        chunk = raw[cursor + 4:cursor + 8 + size]
        crc = raw[cursor + 8 + size:cursor + 12 + size]
        if zlib.crc32(chunk) != int.from_bytes(crc, 'big'):
            raise ValueError('Damaged PNG chunk checksum')
        cursor += size + 12
        if chunk_type == b'IDAT' and size > 0:
            pixels = True
        elif chunk_type == b'IEND':
            if size == 0 and pixels and cursor == len(raw):
                return width, height
            raise ValueError('Malformed PNG end chunk')
    raise ValueError('Incomplete PNG screen image')


def _has_ellipsis(value: str) -> bool:
    stripped = value.strip()
    return bool(stripped) and (stripped.endswith('\u2026') or stripped.endswith('...'))


def _coerce_bounds(value) -> list[int | float] | None:
    if isinstance(value, dict):
        keys = ('x', 'y', 'width', 'height')
        if all(k in value and type(value[k]) in (int, float) and math.isfinite(value[k]) for k in keys):
            x, y, w, h = value['x'], value['y'], value['width'], value['height']
            return [x, y, x + w, y + h]
        return None
    if isinstance(value, (list, tuple)) and len(value) == 4 and all(
            type(v) in (int, float) and math.isfinite(v) for v in value):
        return list(value)
    return None


def _parse_android_bounds(text: str | None) -> list[int] | None:
    if not text:
        return None
    numbers = _BOUNDS_RE.findall(text)
    if len(numbers) != 4:
        return None
    return [int(value) for value in numbers]


def parse_android_hierarchy(raw: bytes, package: str) -> list[dict]:
    """Parse ``uiautomator dump`` XML into normalized tree nodes scoped to ``package``."""
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError('Android hierarchy payload must be bytes')
    data = bytes(raw)
    if len(data) > MAX_XML_BYTES:
        raise ValueError('Android hierarchy XML exceeds size limit')
    if _UNSAFE_XML_RE.search(data):
        raise ValueError('Unsafe XML declarations are rejected')
    if not isinstance(package, str) or not package:
        raise ValueError('Android package name required for hierarchy scoping')
    start = data.find(b'<hierarchy')
    end = data.find(b'</hierarchy>', start) if start >= 0 else -1
    if start < 0 or end < 0:
        raise ValueError('Android hierarchy unavailable')
    xml_slice = data[start:end + len(b'</hierarchy>')]
    try:
        root = ET.fromstring(xml_slice)
    except ET.ParseError as exc:
        raise ValueError('Invalid Android hierarchy XML') from exc

    preorder: list[ET.Element] = []
    walk_stack = [root]
    while walk_stack:
        elem = walk_stack.pop()
        preorder.append(elem)
        walk_stack.extend(elem)

    descendant_has_text: dict[int, bool] = {}
    for elem in reversed(preorder):
        for child in elem:
            child_has_own = child.tag == 'node' and bool((child.attrib.get('text') or '').strip())
            if child_has_own or descendant_has_text.get(id(child), False):
                descendant_has_text[id(elem)] = True
                break

    nodes: list[dict] = []
    stack: list[tuple[ET.Element, list[int] | None]] = [(child, None) for child in reversed(list(root))]
    while stack and len(nodes) < MAX_TREE_NODES:
        child, parent_bounds = stack.pop()
        if child.tag != 'node':
            for grand in reversed(list(child)):
                stack.append((grand, parent_bounds))
            continue
        row = child.attrib
        bounds = _parse_android_bounds(row.get('bounds'))
        if row.get('package') == package and bounds is not None:
            text = row.get('text') or ''
            label = row.get('content-desc') or ''
            nodes.append({
                'index': len(nodes),
                'id': row.get('resource-id') or '',
                'text': text,
                'label': label,
                'class_name': row.get('class') or '',
                'bounds': bounds,
                'parent_bounds': list(parent_bounds) if parent_bounds is not None else None,
                'clickable': row.get('clickable', '').lower() == 'true',
                'enabled': row.get('enabled', 'true').lower() != 'false',
                'visible': row.get('visible-to-user', 'true').lower() != 'false',
                'clipped': False,
                'truncated': _has_ellipsis(text) or _has_ellipsis(label),
                'is_leaf_text': bool(text.strip()) and not descendant_has_text.get(id(child), False),
            })
        next_parent = bounds if bounds is not None else parent_bounds
        for grand in reversed(list(child)):
            stack.append((grand, next_parent))

    return nodes


def android_app_gone(raw: bytes, nodes: list[dict]) -> str | None:
    """What Android shows in place of the app: its dialog for an app that ``stopped`` or hangs, or the ``home`` screen."""
    if nodes:
        return None
    return 'stopped' if _ANDROID_STOPPED_RE.search(raw) else 'home' if _ANDROID_HOME_RE.search(raw) else None


def ios_app_gone(services: bytes | str, bundle_id: str) -> str | None:
    """``stopped`` when the services of a simulator (``launchctl list``) do not have the app, ``unknown`` when this is no list of them.

    A running app is there also behind another one."""
    text = services if isinstance(services, str) else services.decode('utf-8', 'replace')
    if not text.startswith('PID'):
        return 'unknown'
    return None if f'UIKitApplication:{bundle_id}[' in text else 'stopped'


def android_process_gone(processes: bytes, package: str) -> str | None:
    """The same for the processes of an Android device (``ps -A -o NAME``)."""
    names = processes.decode('utf-8', 'replace').split()
    if names[:1] != ['NAME']:
        return 'unknown'
    return None if any(name.split(':')[0] == package for name in names) else 'stopped'


def verdict(steps: list[dict]) -> str:
    if any(row['failures'] for row in steps):
        return 'failed'
    return 'unverified' if any(row.get('unobserved') for row in steps) else 'passed'


def normalize_ios_tree(raw_nodes: list[dict]) -> list[dict]:
    """Normalize an XCUITest / accessibility node list to the common schema."""
    if not isinstance(raw_nodes, list):
        raise ValueError('iOS view tree must be a list of nodes')
    if len(raw_nodes) > MAX_TREE_NODES:
        raise ValueError('iOS view tree exceeds node limit')
    normalized: list[dict] = []
    for index, item in enumerate(raw_nodes):
        if not isinstance(item, dict):
            raise ValueError('Each iOS view tree entry must be an object')
        bounds = _coerce_bounds(item.get('bounds') if 'bounds' in item else item.get('frame'))
        if bounds is None:
            raise ValueError('iOS view tree entry requires numeric bounds or frame')
        raw_text = item.get('text') if 'text' in item else item.get('value', '')
        text = raw_text if isinstance(raw_text, str) else ''
        raw_label = item.get('label', '')
        label = raw_label if isinstance(raw_label, str) else ''
        raw_id = item.get('id') if 'id' in item else item.get('identifier', '')
        node_id = raw_id if isinstance(raw_id, str) else ''
        raw_class = item.get('class_name') if 'class_name' in item else item.get('elementType', '')
        class_name = raw_class if isinstance(raw_class, str) else ''
        parent_raw = item.get('parent_bounds')
        parent_bounds = _coerce_bounds(parent_raw) if parent_raw is not None else None
        clickable = bool(item['clickable']) if 'clickable' in item else bool(item.get('hittable', False))
        entry = {
            'index': index,
            'id': node_id,
            'text': text,
            'label': label,
            'class_name': class_name,
            'bounds': bounds,
            'parent_bounds': parent_bounds,
            'clickable': clickable,
            'enabled': bool(item.get('enabled', True)),
            'visible': bool(item.get('visible', True)),
            'clipped': bool(item.get('clipped', False)),
            'truncated': bool(item.get('truncated', False)) or _has_ellipsis(text) or _has_ellipsis(label),
            'is_leaf_text': bool(item['is_leaf_text']) if 'is_leaf_text' in item else bool(text.strip()),
        }
        for optional_key in ('semantic_id', 'framework', 'role', 'computed_style', 'touch_target_pt'):
            if optional_key in item and item[optional_key] is not None:
                entry[optional_key] = item[optional_key]
        normalized.append(entry)
    return normalized


def _matches_id(node_id: str, expected: str) -> bool:
    return bool(expected) and (node_id == expected or node_id.endswith(':id/' + expected))


def _matches_selector(node: dict, selector: dict) -> bool:
    if 'id' in selector:
        want = selector['id']
        semantic = node.get('semantic_id') or ''
        if not (_matches_id(node['id'], want) or _matches_id(semantic, want)):
            return False
    if 'text' in selector and node['text'] != selector['text']:
        return False
    if 'label' in selector and node['label'] != selector['label']:
        return False
    if 'text_contains' in selector:
        needle = selector['text_contains']
        if needle not in node['text'] and needle not in node['label']:
            return False
    return True


def find_target_node(nodes: list[dict] | None, selector: dict) -> dict:
    """Resolve one visible target node matching ``selector``."""
    if not isinstance(selector, dict) or not any(
            key in selector for key in ('id', 'text', 'label', 'text_contains')):
        raise ValueError('Target selector requires at least one matching key')
    if nodes is None:
        raise ValueError(f'Target element not found: {selector}. The device gave no view tree.')
    matches = [node for node in nodes if node.get('visible', True) and _matches_selector(node, selector)]
    if 'occurrence' in selector:
        occurrence = selector['occurrence']
        if type(occurrence) is not int:
            raise ValueError('Selector occurrence must be an integer. A negative one counts from the end')
        if not -len(matches) <= occurrence < len(matches):
            raise ValueError(f'Target element not found: {selector}')
        return matches[occurrence]
    if not matches:
        raise ValueError(f'Target element not found: {selector}')
    if len(matches) > 1:
        raise ValueError('Ambiguous target selector')
    return matches[0]


def _box_contains(outer: list[int | float], inner: list[int | float]) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def _issue(code: str, **detail) -> dict:
    return {'code': code, **detail}


def _number_or(value, default: int | float) -> int | float:
    if value is None:
        return default
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError('Tolerance must be a non-negative finite number')
    return value


def evaluate_step(nodes: list[dict] | None, screen_size: tuple[int, int], step: dict) -> dict:
    """Evaluate expected checks and layout health invariants for one verification step."""
    width, height = screen_size
    if width <= 0 or height <= 0:
        raise ValueError('Screen dimensions must be positive')
    checks = step.get('checks') or {}
    issues: list[dict] = []
    failures: list[str] = []
    unobserved: list[dict] = []

    def missing(code: str) -> None:
        unobserved.append({'code': code, 'how': UNOBSERVED[code]})

    def fail(code: str, **detail) -> None:
        if code not in failures:
            failures.append(code)
        if len(issues) < MAX_STEP_ISSUES:
            issues.append(_issue(code, **detail))

    # Another window, such as a permission request, can cover the app. Back can close it on purpose, and so can a later step that needs no view tree.
    if step.get('app_gone') == 'stopped' or step.get('app_gone') == 'home' and (
            step.get('action') in ('launch', 'open_url') or step.get('action') != 'back' and checks.get('require_tree') is not False):
        fail('app-not-visible', detail='The app is not on the screen. It stopped, or it needs a longer wait_sec.')

    page_status = step.get('page_status')
    expected_status = checks.get('page_status')
    if page_status == 0 or expected_status and page_status is None:
        missing('page-status')
    elif page_status is not None and (page_status != expected_status if expected_status else page_status == 'no-page' or page_status >= 400):
        fail(f'page-error:{page_status}', detail='The web server answered with an error, or not at all. If the step is about an error page, '
                                                 'give the check page_status with its number.')
    if step.get('not_opened'):
        missing('page')
    if step.get('unchanged'):
        missing('touch-effect')

    content_checks = any(checks.get(key) for key in (
        'expect_text', 'expect_id', 'forbid_text', 'check_offscreen', 'check_clipping', 'check_overlap',
        'check_touch_targets', 'check_keyboard_occlusion', 'check_safe_area'))
    if not nodes and (content_checks or checks.get('require_tree') is not False):
        missing('view-tree')
    elif not nodes and step.get('app_gone') == 'unknown':
        missing('app')
    if nodes is None:
        if checks.get('expect_text') or checks.get('expect_id') or checks.get('forbid_text') or checks.get('require_tree') is True:
            fail('tree-unobserved', detail='Native view hierarchy was not observed for tree assertions.')
        return {
            'tree_status': 'unobserved',
            'node_count': 0,
            'screen': [width, height],
            'issues': issues,
            'failures': sorted(failures),
            'warnings': ['tree-unobserved'],
            'unobserved': unobserved,
        }
    if len(nodes) >= MAX_TREE_NODES:
        missing('whole-tree')

    visible_nodes = [node for node in nodes if node.get('visible', True)]
    for needle in checks.get('expect_text', ()):
        if not any(needle in node['text'] or needle in node['label'] for node in visible_nodes):
            fail('missing-text:' + needle, expected=needle)

    expect_ids = list(checks.get('expect_id', ()))
    for want_id in expect_ids:
        if not any(_matches_id(node['id'], want_id) for node in visible_nodes):
            fail('missing-id:' + want_id, expected=want_id)

    for needle in checks.get('forbid_text', ()):
        for node in visible_nodes:
            if needle in node['text'] or needle in node['label']:
                fail('forbidden-text:' + needle, index=node['index'], text=node['text'], label=node['label'], forbidden=needle)
                break

    edge_tol = _number_or(checks.get('edge_tolerance_px'), DEFAULT_EDGE_TOLERANCE_PX)
    clip_tol = _number_or(checks.get('clip_tolerance_px'), DEFAULT_CLIP_TOLERANCE_PX)
    overlap_tol = _number_or(checks.get('overlap_tolerance_px'), DEFAULT_OVERLAP_TOLERANCE_PX)
    check_offscreen = checks.get('check_offscreen', True)
    check_clipping = checks.get('check_clipping', True)
    check_overlap = checks.get('check_overlap', True)
    allow_ellipsis = set(checks.get('allow_ellipsis', ()))

    for node in visible_nodes:
        left, top, right, bottom = node['bounds']
        named = bool((node['text'] or '').strip() or (node['label'] or '').strip() or (node['id'] or '').strip())
        # The user can scroll to web content outside the window.
        highest, lowest, leftmost, rightmost = node.get('scroll_range') or (math.inf, -math.inf, math.inf, -math.inf)
        if check_offscreen and named:
            if right <= left or bottom <= top:
                fail('zero-area', index=node['index'], id=node['id'], text=node['text'], bounds=node['bounds'])
            elif (left < min(0, leftmost) - edge_tol or top < min(0, highest) - edge_tol
                  or right > max(width, rightmost) + edge_tol or bottom > max(height, lowest) + edge_tol):
                fail('offscreen', index=node['index'], id=node['id'], text=node['text'], bounds=node['bounds'])
        if check_clipping:
            truncated = bool(node.get('truncated')) and node['text'] not in allow_ellipsis and node['label'] not in allow_ellipsis
            parent = node.get('parent_bounds')
            parent_overflow = (
                named and right > left and bottom > top and parent is not None
                and parent[2] > parent[0] and parent[3] > parent[1]
                and (left < min(parent[0], leftmost) - clip_tol or top < min(parent[1], highest) - clip_tol
                     or right > max(parent[2], rightmost) + clip_tol or bottom > max(parent[3], lowest) + clip_tol)
            )
            if node.get('clipped') is True or truncated or parent_overflow:
                fail('clipped', index=node['index'], id=node['id'], text=node['text'],
                     bounds=node['bounds'], parent_bounds=parent)

    if check_overlap:
        text_leaves = [
            node for node in visible_nodes
            if node.get('is_leaf_text') and (node['text'] or '').strip()
            and node['bounds'][2] > node['bounds'][0] and node['bounds'][3] > node['bounds'][1]
        ]
        ordered = sorted(text_leaves, key=lambda item: (item['bounds'][1], item['bounds'][0], item['index']))
        count = len(ordered)
        overlap_cap = max(1, MAX_STEP_ISSUES - len(issues))
        overlap_hits: list[tuple[int, int, dict, dict]] = []
        for i in range(count):
            first = ordered[i]
            ax1, ay1, ax2, ay2 = first['bounds']
            first_parent = first.get('parent_bounds')
            for j in range(i + 1, count):
                second = ordered[j]
                bx1, by1, bx2, by2 = second['bounds']
                if ay2 - by1 <= overlap_tol:
                    break
                if min(ax2, bx2) - max(ax1, bx1) <= overlap_tol:
                    continue
                if min(ay2, by2) - max(ay1, by1) <= overlap_tol:
                    continue
                different_container = first_parent != second.get('parent_bounds')
                strict_nest = (
                    (_box_contains(first['bounds'], second['bounds']) or _box_contains(second['bounds'], first['bounds']))
                    and different_container
                )
                if strict_nest:
                    continue
                a, b = (first, second) if first['index'] <= second['index'] else (second, first)
                overlap_hits.append((a['index'], b['index'], a, b))
                if len(overlap_hits) >= overlap_cap:
                    break
            if len(overlap_hits) >= overlap_cap:
                break
        overlap_hits.sort(key=lambda item: (item[0], item[1]))
        for _, _, a, b in overlap_hits:
            fail('overlap', first_index=a['index'], second_index=b['index'],
                 first_text=a['text'], second_text=b['text'],
                 first_bounds=a['bounds'], second_bounds=b['bounds'])

    if checks.get('check_touch_targets', False):
        farm_limits = runtime_limits.LIMITS['deviceFarm']
        platform = str(step.get('platform') or checks.get('platform') or 'ios').casefold()
        density = step.get('density', 1.0)
        if density is None:
            missing('density')
            density = 1.0
        if type(density) not in (int, float) or not math.isfinite(density) or density <= 0:
            raise ValueError('Device density must be positive')
        default_min_pt = float(farm_limits['minAndroidTouchTargetDp'] if platform == 'android' else farm_limits['minIosTouchTargetPt'])
        min_pt = float(_number_or(checks.get('min_touch_target_pt'), default_min_pt))
        allow_small = set(checks.get('allow_small_targets', ()))
        for node in visible_nodes:
            if not node.get('clickable') or not node.get('enabled', True):
                continue
            semantic = str(node.get('semantic_id') or node.get('id') or '')
            if node['id'] in allow_small or semantic in allow_small or node['text'] in allow_small:
                continue
            left, top, right, bottom = node['bounds']
            w_pt = max(0.0, float(right - left)) / float(density)
            h_pt = max(0.0, float(bottom - top)) / float(density)
            if w_pt < min_pt or h_pt < min_pt:
                fail(
                    'small-touch-target',
                    index=node['index'],
                    id=node['id'],
                    semantic_id=semantic,
                    text=node['text'],
                    bounds=node['bounds'],
                    width_pt=round(w_pt, 2),
                    height_pt=round(h_pt, 2),
                    min_pt=min_pt,
                )

    if checks.get('check_keyboard_occlusion', False):
        reported = step.get('keyboard_bounds', 'unknown')  # None says that no keyboard is open.
        kb_bounds = _coerce_bounds(reported)
        if kb_bounds is None and checks.get('keyboard_height_px') is not None:
            kb_h = _number_or(checks.get('keyboard_height_px'), 0)
            if kb_h > 0:
                kb_bounds = [0, max(0, height - kb_h), width, height]
        if kb_bounds is None and reported is not None and checks.get('keyboard_height_px') is None:
            missing('keyboard')
        if kb_bounds is not None and kb_bounds[2] > kb_bounds[0] and kb_bounds[3] > kb_bounds[1]:
            protected_ids = set(checks.get('protected_ids', ()))
            for node in visible_nodes:
                if not node.get('clickable') and node.get('id') not in protected_ids and node.get('semantic_id') not in protected_ids:
                    continue
                nx1, ny1, nx2, ny2 = node['bounds']
                if min(nx2, kb_bounds[2]) - max(nx1, kb_bounds[0]) > overlap_tol and min(ny2, kb_bounds[3]) - max(ny1, kb_bounds[1]) > overlap_tol:
                    fail(
                        'keyboard-occlusion',
                        index=node['index'],
                        id=node['id'],
                        semantic_id=node.get('semantic_id') or node['id'],
                        text=node['text'],
                        bounds=node['bounds'],
                        keyboard_bounds=kb_bounds,
                    )

    if checks.get('check_safe_area', False):
        insets = step.get('safe_area_insets') or checks.get('safe_area_insets') or {}
        if not insets:
            missing('safe-area')
        if isinstance(insets, dict):
            top_inset = float(_number_or(insets.get('top'), 0))
            bottom_inset = float(_number_or(insets.get('bottom'), 0))
            left_inset = float(_number_or(insets.get('left'), 0))
            right_inset = float(_number_or(insets.get('right'), 0))
            allow_unsafe = set(checks.get('allow_unsafe_area', ()))
            safe_left = left_inset - edge_tol
            safe_top = top_inset - edge_tol
            safe_right = width - right_inset + edge_tol
            safe_bottom = height - bottom_inset + edge_tol
            for node in visible_nodes:
                named = bool((node['text'] or '').strip() or (node['label'] or '').strip() or (node['id'] or '').strip())
                if not named:
                    continue
                semantic = str(node.get('semantic_id') or node.get('id') or '')
                if node['id'] in allow_unsafe or semantic in allow_unsafe or node['text'] in allow_unsafe:
                    continue
                nx1, ny1, nx2, ny2 = node['bounds']
                if nx2 <= nx1 or ny2 <= ny1:
                    continue
                if nx1 < safe_left or ny1 < safe_top or nx2 > safe_right or ny2 > safe_bottom:
                    fail(
                        'safe-area-violation',
                        index=node['index'],
                        id=node['id'],
                        semantic_id=semantic,
                        text=node['text'],
                        bounds=node['bounds'],
                        safe_area_insets={'top': top_inset, 'right': right_inset, 'bottom': bottom_inset, 'left': left_inset},
                    )

    return {
        'tree_status': 'observed',
        'node_count': len(nodes),
        'screen': [width, height],
        'issues': issues,
        'failures': sorted(failures),
        'warnings': [] if nodes else ['empty-tree'],
        'unobserved': unobserved,
    }
