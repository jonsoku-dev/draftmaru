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
