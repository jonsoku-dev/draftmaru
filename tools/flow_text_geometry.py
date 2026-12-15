"""Check parent-relative native line boxes against the captured screen."""
from bisect import insort
from collections import defaultdict
import math


EDGE_TOLERANCE = .5
ALIGNMENT_TOLERANCE = 4
MAX_OVERLAP_DETAILS = 50
EDGE_NAMES = {'left': '왼쪽', 'right': '오른쪽', 'top': '위쪽', 'bottom': '아래쪽'}


def _measurable(node, parent):
    values = (node.get('x'), node.get('y'), node.get('width'), node.get('height'),
              parent.get('width'), parent.get('height'))
    return (all(type(v) in (int, float) and math.isfinite(v) for v in values)
            and min(values[2:]) > 0)


def _anchors(labels, elements, siblings, texts, screen):
    """Derive horizontal guides from the original insets and observed advances.

    A repeated description column moves together. The widest constrained run
    determines its legal start, never the readback's reported x coordinate.
    """
    anchors, columns = {}, defaultdict(list)
    for _, label in labels:
        rows = texts[label['id']]
        style = label['text']
        align = style.get('textAlign') or style.get('textAlignHorizontal') or 'left'
        if label['kind'] != 'text' or str(align).lower() not in ('left', 'start') or len(rows) != 1:
            continue
        owner = (label.get('path') or [None])[-1]
        parent = elements.get(owner)
        container = parent['box'] if parent else dict(screen['layout'], x=0, y=0)
        width = rows[0].get('width')
        if type(width) not in (int, float) or not math.isfinite(width) or width <= 0:
            continue
        box = label['box']
        start, end = box['x'], box['x'] + box['width']
        low, high = container['x'], container['x'] + container['width']
        if start < low or end > high + .01:
            continue
        for other in siblings[owner]:
            if other['y'] >= box['y'] + box['height'] or other['y'] + other['height'] <= box['y']:
                continue
            edge = other['x'] + other['width']
            if edge <= start:
                low = max(low, edge)
            if other['x'] >= end:
                high = min(high, other['x'])
        before, after = start - low, high - end
        spare = high - low - width
        if spare < 0:
            continue
        inset = max(0, min(before, after, spare / 2))
        font_size = style.get('fontSize', 0)
        if before < 2 * after and abs(before - after) > .01 and min(before, spare - before) >= font_size / 2:
            target = start
        else:
            target = max(low + inset, min(start, high - width - inset))
        anchors[label['id']] = target - container['x']
        if parent and low > container['x'] and high == container['x'] + container['width']:
            key = (tuple(parent.get('path', [])), start, container['x'], low, high,
                   style.get('fontFamily'), str(style.get('fontWeight')), font_size,
                   style.get('lineHeight'), style.get('letterSpacing'), style.get('color'))
            columns[key].append((owner, label['id']))
    for column in columns.values():
        if len({owner for owner, _ in column}) > 1:
            target = min(anchors[key] for _, key in column)
            for _, key in column:
                anchors[key] = target
    return anchors


def _check_label(label, container, anchors, node, parent):
    component = label['kind'] == 'component'
    if component:
        box = label.get('props', {}).get('labelBox') or dict(container, x=0, y=0)
        left, top = box['x'], box['y']
    else:
        box = label['box']
        left, top = box['x'] - container['x'], box['y'] - container['y']
    right = container['width'] - left - box['width']
    bottom = container['height'] - top - box['height']
    free_x, free_y = parent['width'] - node['width'], parent['height'] - node['height']
    x, y = node['x'], node['y']
    for edge, inset, outside in (('left', left, -x), ('right', right, x - free_x),
                                 ('top', top, -y), ('bottom', bottom, y - free_y)):
        # Preserve only the overhang actually present on this source edge.
        allowed = max(0, -inset)
        if outside > allowed + EDGE_TOLERANCE:
            px = round(outside, 3)
            yield dict(issue='text_overflow', edge=edge, px=px,
                       message=f'부모 영역 {EDGE_NAMES[edge]}으로 {px:g} px 넘침')

    style = label['text']
    align = str(style.get('textAlign') or style.get('textAlignHorizontal')).lower()
    if component:
        expected_x = free_x / 2 if align == 'center' else free_x - right if align == 'right' else left
        expected_y = free_y / 2 if abs(top - bottom) <= 2 else top if top < bottom else free_y - bottom
    else:
        expected_x = left + (box['width'] - node['width']) * {'center': .5, 'right': 1}.get(align, 0)
        expected_x = anchors.get(label['id'], expected_x)
        # The browser range excludes leading. Center a single native line on the observed glyphs.
        expected_y = top
        if not any(c in style['characters'] for c in '\r\n'):
            expected_y = min(free_y, max(0, top + (box['height'] - node['height']) / 2))
    for axis, insets, room, actual, expected in (('x', (left, right), free_x, x, expected_x),
                                                 ('y', (top, bottom), free_y, y, expected_y)):
        if min(insets) >= -.01 and room >= 0 and abs(actual - expected) > ALIGNMENT_TOLERANCE:
            yield dict(issue='text_misaligned', axis=axis, expected=round(expected, 3), actual=round(actual, 3),
                       message=f'부모 기준 {axis} 위치 {actual:g} px · 예상 {expected:g} px')


def _intersection(a, b):
    width = min(a['x'] + a['width'], b['x'] + b['width']) - max(a['x'], b['x'])
    height = min(a['y'] + a['height'], b['y'] + b['height']) - max(a['y'], b['y'])
    if width > EDGE_TOLERANCE and height > EDGE_TOLERANCE:
        return width, height


def _new_overlaps(group):
    """Sweep along the more varied axis so separated rows or columns stop early."""
    axis = max(('y', 'x'), key=lambda key: len({node[key] for _, _, node in group}))
    size = 'height' if axis == 'y' else 'width'
    group.sort(key=lambda row: row[2][axis])
    for i, (index, box, node) in enumerate(group):
        end = node[axis] + node[size]
        for j in range(i + 1, len(group)):
            peer, other_box, other = group[j]
            if end - other[axis] <= EDGE_TOLERANCE:
                break
            overlap = _intersection(node, other)
            if overlap and not _intersection(box, other_box):
                yield min(index, peer), max(index, peer), *overlap


def _report_overlaps(groups, result):
    details = []
    count = 0
    for group in groups:
        if len(group) < 2:
            continue
        for pair in _new_overlaps(group):
            count += 1
            if len(details) < MAX_OVERLAP_DETAILS or pair < details[-1]:
                insort(details, pair)
                if len(details) > MAX_OVERLAP_DETAILS:
                    details.pop()
    for index, peer, width, height in details:
        x, y = round(width, 3), round(height, 3)
        result['findings'].append(dict(element=index, peer=peer, issue='text_overlap',
                                       overlap_x=x, overlap_y=y,
                                       message=f'원본 요소 {index}번과 {peer}번의 텍스트 상자 겹침 · 가로 {x:g} px · 세로 {y:g} px'))
    if count > len(details):
        result['overlap_omitted'] = count - len(details)


def inspect_text_geometry(screen, frame, members):
    """Use graph ordinals in diagnostics. Never publish native identities or layer strings."""
    elements = {e['id']: e for e in screen['elements']}
    labels = [(i, e) for i, e in enumerate(screen['elements'], 1)
              if e['kind'] == 'text' or (e['kind'] == 'component' and e.get('text'))]
    result = dict(expected=len(labels), measured=0, status='unavailable', findings=[])
    if not labels:
        result['status'] = 'not_applicable'
        return result
    if not any(node.get('elementId') for node in members.values()):
        return result
    texts, siblings = defaultdict(list), defaultdict(list)
    for node in members.values():
        if node['type'] == 'TEXT':
            texts[node.get('elementId')].append(node)
    for e in screen['elements']:
        siblings[(e.get('path') or [None])[-1]].append(e['box'])

    anchors = _anchors(labels, elements, siblings, texts, screen)
    groups = defaultdict(list)
    for index, label in labels:
        rows = texts[label['id']]
        node = rows[0] if len(rows) == 1 else {}
        parent = members.get(node.get('parentId'), {})
        owner = (label.get('path') or [None])[-1]
        if label['kind'] == 'component':
            container = label['box']
            matched = parent.get('type') in ('COMPONENT', 'INSTANCE') and parent.get('elementId') == label['id']
        elif owner:
            container = elements[owner]['box']
            matched = parent.get('type') == 'FRAME' and parent.get('elementId') == owner
        else:
            container = dict(screen['layout'], x=0, y=0)
            matched = parent.get('id') == frame
        if not matched or not _measurable(node, parent):
            result['findings'].append(dict(element=index, issue='text_geometry_unverified',
                                           message='텍스트와 부모 연결, 좌표 및 크기를 다시 읽으세요.'))
            continue
        result['measured'] += 1
        if label['kind'] == 'text':
            groups[owner, node['parentId']].append((index, label['box'], node))
        for finding in _check_label(label, container, anchors, node, parent):
            result['findings'].append(dict(element=index, **finding))
    _report_overlaps(groups.values(), result)
    result['status'] = ('unverified' if result['measured'] != result['expected']
                        else 'failed' if result['findings'] else 'current')
    return result
