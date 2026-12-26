"""Guess the Auto Layout of a frame from the places of its layers."""
import math

import color_values

_OVERLAP_TOLERANCE = 1.5
_MOVE_TOLERANCE = 2.0
_node_box = color_values.extract_box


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


def infer_auto_layout(frame, children):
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
    rows = [sorted(row, key=lambda it: it[1][0]) for row in rows]
    lines = [[box for _, box in row] for row in rows]

    x0 = min(b[0] for _, b in items)
    y0 = min(b[1] for _, b in items)
    x1 = max(b[0] + b[2] for _, b in items)
    y1 = max(b[1] + b[3] for _, b in items)
    fbox = fbox or (x0, y0, x1 - x0, y1 - y0)
    pad_top = max(0, round(y0 - fbox[1]))
    pad_left = max(0, round(x0 - fbox[0]))
    pad_right = max(0, round((fbox[0] + fbox[2]) - x1))
    pad_bottom = max(0, round((fbox[1] + fbox[3]) - y1))
    conversion = {
        'frame_id': frame['id'],
        'frame_name': str(frame.get('name') or 'Frame')[:80],
        'before_layout_mode': 'NONE',
        'padding': [pad_top, pad_right, pad_bottom, pad_left],
        'ordered_children': [cid for row in rows for cid, _ in row],
        # The run compares these places again, so that it does not take back a move that someone made after the reading.
        'before_places': [[node['id'], *(node.get(field) for field in ('x', 'y', 'width', 'height'))] for node in (frame, *children)],
    }

    if len(rows) >= 2 and len(rows[0]) >= 2 and len({len(r) for r in rows}) == 1:
        gaps, steady = [], True
        for axis, tracks, before, after, extent in ((0, list(zip(*lines)), pad_left, pad_right, x1 - x0), (1, lines, pad_top, pad_bottom, y1 - y0)):
            # Figma makes all tracks of a new grid equal, so the gap is what an equal step leaves.
            starts = [[box[axis] for box in track] for track in tracks]
            gap = max(0, round(len(tracks) * (starts[-1][0] - starts[0][0]) / (len(tracks) - 1) - extent))
            step = (fbox[axis + 2] - before - after + gap) / len(tracks)
            steady = steady and all(abs(fbox[axis] + before + at * step - start) <= _MOVE_TOLERANCE for at, track in enumerate(starts) for start in track)
            gaps.append(gap)
        if steady:
            return {**conversion, 'direction': 'GRID', 'grid_columns': len(rows[0]), 'grid_rows': len(rows), 'gap': gaps[0], 'column_gap': gaps[0], 'row_gap': gaps[1]}

    if any(len(row) >= 2 for row in rows):
        gaps = [max(0, round(box[0] - (last[0] + last[2]))) for line in lines for last, box in zip(line, line[1:])]
        conversion.update(direction='HORIZONTAL', gap=round(sum(gaps) / len(gaps)))
        if len(rows) == 1:
            return _steady(conversion, fbox, lines)
        # Wrapped multi-row horizontal flow
        between = [min(b[1] for b in line) - max(b[1] + b[3] for b in above) for above, line in zip(lines, lines[1:])]
        if min(between) < -_OVERLAP_TOLERANCE:
            return None
        spaces = [max(0, round(space)) for space in between]
        return _steady({**conversion, 'wrap': True, 'counter_axis_spacing': round(sum(spaces) / len(spaces))}, fbox, lines)

    # Check single-column vertical flow
    boxes = [box for _, box in sorted_y]
    if max(b[0] for b in boxes) - min(b[0] for b in boxes) > max(32.0, min(b[2] for b in boxes)):
        return None
    gaps = [max(0, round(box[1] - (last[1] + last[3]))) for last, box in zip(boxes, boxes[1:])]
    return _steady({**conversion, 'direction': 'VERTICAL', 'gap': round(sum(gaps) / len(gaps))}, fbox, [boxes])
