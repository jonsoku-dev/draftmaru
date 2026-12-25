"""What makes two cards look the same, for the plan and for the check of a refactor."""
import hashlib
import json
from pathlib import Path

import figma_refactor_layout

# Two cards are the same when all that the reading says about them is the same, except for this.
_NOT_SHOWN = frozenset((
    'id', 'parentId', 'name', 'key', 'semanticKey', 'frameKey', 'refactorTargetKey', 'x', 'y', 'absoluteBoundingBox', 'annotationCategoryId',
    'overrides', 'componentPropertyReferences', 'resolvedVariableModes', 'unavailable_fields',
))
# The place of a card in its parent. The run gives it to the instance again.
_PLACED = frozenset((
    'place', 'constraints', 'layoutPositioning', 'layoutSizingHorizontal', 'layoutSizingVertical', 'primaryAxisSizingMode', 'counterAxisSizingMode',
    'gridRowSpan', 'gridColumnSpan', 'gridChildHorizontalAlign', 'gridChildVerticalAlign',
))
_CONTAINERS = ('FRAME', 'GROUP', 'COMPONENT', 'INSTANCE')


def _rounded(value):
    if isinstance(value, float):
        return round(value, 3) + 0.0
    if isinstance(value, dict):
        return {key: _rounded(item) for key, item in value.items()}
    return [_rounded(item) for item in value] if isinstance(value, list) else value


def _without(value, names):
    return {key: item for key, item in value.items() if key not in names}


def look(node, children_map, depth=0, flows=False):
    """All that must be the same in two cards. An instance has its own place, and its own text and visibility of a direct child."""
    own = node.get('look') or {}
    seen = {**own, **node}
    left_out = set(_NOT_SHOWN)
    size = list(own.get('size') or ())
    # A property gives one style to the whole text, so a text with more styles stays part of the look.
    free_text = depth == 1 and node.get('type') == 'TEXT' and len(own.get('runs') or node.get('textSegments') or ()) < 2 and not node.get('hyperlink')
    resize = seen.get('textAutoResize', 'WIDTH_AND_HEIGHT') if free_text else None
    # What Figma works out from the text and from Auto Layout follows them in the instance too.
    for axis, (side, sizing, texts) in enumerate((('width', 'layoutSizingHorizontal', ('WIDTH_AND_HEIGHT',)), ('height', 'layoutSizingVertical', ('WIDTH_AND_HEIGHT', 'HEIGHT')))):
        if seen.get(sizing) in ('HUG', 'FILL') or resize in texts:
            left_out.add(side)
            size[axis:axis + 1] = [None]
    own = {**own, 'size': size}
    if not depth:
        left_out |= {*_PLACED, 'annotations', 'reactions'}
    elif flows and seen.get('layoutPositioning') != 'ABSOLUTE':
        own['place'] = [line[:2] for line in own.get('place') or ()]
    if depth == 1:
        left_out.add('visible')
    if free_text:
        left_out.add('characters')
        node = {**node, 'textSegments': [_without(run, ('characters', 'start', 'end')) for run in node.get('textSegments') or ()]}
    flows = seen.get('layoutMode') in ('HORIZONTAL', 'VERTICAL')
    return [_rounded(_without(node, {*left_out, 'look'})), _rounded(_without(own, left_out)), [look(child, children_map, depth + 1, flows) for child in children_map.get(node['id'], [])]]


def link_targets(nodes, by_id):
    """Each layer that a prototype link or a text link opens or a pattern shows, with the layers around it. The link would open the hidden card."""
    found = set()

    def collect(value):
        for key, item in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
            if key in ('destinationId', 'sourceNodeId') or (key == 'value' and isinstance(value, dict) and value.get('type') == 'NODE'):
                while item in by_id and item not in found:
                    found.add(item)
                    item = by_id[item].get('parentId')
            else:
                collect(item)
    for node in nodes:
        collect([node.get(field) for field in ('reactions', 'hyperlink', 'fills', 'strokes', 'look')])
    return found


def _difference(before, after, at=''):
    """The first value that is lost or different, or nothing. The run may add a variable or a style."""
    if all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in (before, after)):
        return '' if abs(before - after) <= 0.002 else at
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted({*before, *after}):
            old, new = before.get(key), after.get(key)
            if key == 'boundVariables':
                old, new = old or {}, {field: value for field, value in (new or {}).items() if field in (old or {})}
            elif key.endswith('StyleId') and not old:
                continue
            found = _difference(old, new, at or key)
            if found:
                return found
        return ''
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return next(filter(None, (_difference(old, new, at) for old, new in zip(before, after))), '')
    return '' if before == after else at


def _lost_look(before, after, children_before, children_after, replaced, left_out=frozenset(), left_out_inside=frozenset()):
    """What an instance shows in another way than the card. The type of a container says nothing about its look."""
    known = {key for key in before if key in after} - _NOT_SHOWN - {'look', 'annotations'} - ({'type'} if {before.get('type'), after.get('type')} <= set(_CONTAINERS) else set())
    lost = _difference({key: before[key] for key in known - left_out}, {key: after[key] for key in known - left_out}) or _difference(_without(before['look'], left_out), _without(after['look'], left_out))
    if lost:
        return f"{lost} of {before.get('name') or before['id']}"
    old = [child for child in children_before.get(before['id'], []) if child['id'] not in replaced]
    new = children_after.get(after['id'], [])
    if len(old) != len(new):
        return f"layers of {before.get('name') or before['id']}"
    return next(filter(None, (_lost_look(one, two, children_before, children_after, replaced, left_out_inside, left_out_inside) for one, two in zip(old, new))), '')


def by_parent(nodes):
    children = {}
    for node in nodes:
        children.setdefault(node.get('parentId'), []).append(node)
    return children


def card_errors(ref, post_readback, instances_by_target):
    """Compare each instance with its card: as the plan read it, or the hidden card that the run left when that file is gone."""
    after = {}
    for node in [*((post_readback.get('expert_readback') or {}).get('nodes') or []), *post_readback['nodes']]:
        after[node['id']] = {**after.get(node['id'], {}), **node}
    children_after = by_parent(after.values())
    planned = {}
    try:
        raw = Path(ref['readback_path']).read_bytes()
        if hashlib.sha256(raw).hexdigest() == ref['readback_sha256']:
            planned = {node['id']: node for node in json.loads(raw)['nodes']}
    except (OSError, KeyError):
        pass
    children_planned = by_parent(planned.values())
    converted = {conv['frame_id'] for conv in ref['auto_layout_conversions']}
    for target, found in instances_by_target.items():
        inst, card = after[found['id']], planned.get(target) or {}
        children, replaced, left_out, left_out_inside = children_planned, (), frozenset(), frozenset()
        if 'look' not in card:
            card, children, replaced = after.get(target) or {}, children_after, instances_by_target
            left_out = _PLACED | {'visible'}
            if 'FILL' in (card.get('layoutSizingHorizontal'), card.get('layoutSizingVertical')):
                # The hidden card filled what was left beside the other hidden cards.
                left_out_inside = frozenset(('width', 'height', 'size', 'place'))
                left_out |= left_out_inside
        if 'look' not in card or 'look' not in inst:
            yield f'old-reading-read-the-page-again: {target}'
            continue
        if card.get('parentId') in converted:
            # Auto Layout may move a layer by this much. The plan accepted it.
            left_out |= _PLACED
            places = [(row['look'].get('place') or [[0, 0, 0]] * 2) for row in (card, inst)]
            if children is children_planned and any(abs(old[2] - new[2]) > figma_refactor_layout._MOVE_TOLERANCE + 0.01 or _difference(old[:2], new[:2], 'place') for old, new in zip(*places)):
                yield f'card-changed: {target}: place'
        lost = 'parent' if card.get('parentId') != inst.get('parentId') else _lost_look(card, inst, children, children_after, replaced, left_out, left_out_inside)
        if lost:
            yield f'card-changed: {target}: {lost}'
