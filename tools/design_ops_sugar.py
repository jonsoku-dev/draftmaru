"""Expand the short design-ops notation to the canonical property values of the contract."""
from __future__ import annotations

import math
import re

import color_values
import design_craft
from design_ops_types import REF_KEYS, contract, listing, nearest, show

LAYOUTS = {'row': 'HORIZONTAL', 'column': 'VERTICAL', 'grid': 'GRID', 'none': 'NONE'}
JUSTIFY = {'start': 'MIN', 'center': 'CENTER', 'end': 'MAX', 'between': 'SPACE_BETWEEN',
           'evenly': 'SPACE_EVENLY', 'around': 'SPACE_AROUND'}
ALIGN = {'start': 'MIN', 'center': 'CENTER', 'end': 'MAX', 'baseline': 'BASELINE'}
GRADIENTS = {'linear': 'GRADIENT_LINEAR', 'radial': 'GRADIENT_RADIAL', 'angular': 'GRADIENT_ANGULAR',
             'diamond': 'GRADIENT_DIAMOND'}
EASINGS = {'ease-in': 'EASE_IN', 'ease-out': 'EASE_OUT', 'ease-in-out': 'EASE_IN_AND_OUT', 'linear': 'LINEAR',
           'ease-in-back': 'EASE_IN_BACK', 'ease-out-back': 'EASE_OUT_BACK', 'ease-in-out-back': 'EASE_IN_AND_OUT_BACK',
           'gentle': 'GENTLE', 'quick': 'QUICK', 'bouncy': 'BOUNCY', 'slow': 'SLOW', 'hold': 'HOLD'}
TRIGGERS = {'click': 'ON_CLICK', 'hover': 'ON_HOVER', 'press': 'ON_PRESS', 'drag': 'ON_DRAG', 'after': 'AFTER_TIMEOUT',
            'mouse-up': 'MOUSE_UP', 'mouse-down': 'MOUSE_DOWN', 'mouse-enter': 'MOUSE_ENTER',
            'mouse-leave': 'MOUSE_LEAVE', 'key': 'ON_KEY_DOWN', 'media-hit': 'ON_MEDIA_HIT', 'media-end': 'ON_MEDIA_END'}
NAVIGATION = {'navigate': 'NAVIGATE', 'overlay': 'OVERLAY', 'swap': 'SWAP', 'scroll': 'SCROLL_TO', 'change': 'CHANGE_TO'}
TRANSITIONS = {'smart': 'SMART_ANIMATE', 'dissolve': 'DISSOLVE', 'scroll': 'SCROLL_ANIMATE'}
MOVES = {'move-in': 'MOVE_IN', 'move-out': 'MOVE_OUT', 'push': 'PUSH', 'slide-in': 'SLIDE_IN', 'slide-out': 'SLIDE_OUT'}
DIRECTIONS = {'left': 'LEFT', 'right': 'RIGHT', 'top': 'TOP', 'up': 'TOP', 'bottom': 'BOTTOM', 'down': 'BOTTOM'}
RADII = ('topLeftRadius', 'topRightRadius', 'bottomRightRadius', 'bottomLeftRadius')
PADDINGS = ('paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft')
PAINT_PROPS = ('fills', 'strokes', 'backgrounds', 'prototypeBackgrounds', 'paints')

# Sugar key -> one line for the catalog.
SUGAR = {
    'text': 'characters, e.g. "Save"',
    'w': 'number | "hug" | "fill" (also on width)', 'h': 'number | "hug" | "fill" (also on height)', 'size': '[w, h]',
    'layout': '"row" | "column" | "grid" | "none"', 'gap': 'n | "auto" | [main, cross]; in a grid layout n | [row, column]',
    'padding': 'n | [v, h] | [t, r, b, l]',
    'justify': 'primary axis: start center end between evenly around', 'align': 'counter axis: start center end baseline',
    'radius': 'n | [tl, tr, br, bl]',
    'fill': 'colour | gradient | image | {"$var": ...}, or a list of them (same as fills)',
    'stroke': '{"color", "width", "align": "inside"|"center"|"outside", "dash": [4, 4]} or a colour',
    'shadow': 'theme token name | {"y", "blur", "color", "x", "spread", "inner"} | a list of them',
    'font': '"Inter/Semi Bold"', 'typography': 'type token name from the theme',
}
_BEZIER = re.compile(r'cubic-bezier\(\s*([^)]+)\)', re.I)


class Skip(Exception):
    """The value was reported as an error and cannot be expanded further."""


def is_ref(value):
    return isinstance(value, dict) and len(value) == 1 and next(iter(value)) in REF_KEYS


def is_var(value):
    return is_ref(value) and '$var' in value


def number(value):
    return color_values.is_finite_number(value)


def parse_color(text):
    """Return ``{r, g, b, a}`` for a hex or oklch() string, or None. ``design_craft`` owns the conversion."""
    try:
        return {key: round(channel, 6) for key, channel in design_craft.rgba(text).items()}
    except ValueError:
        return None


def _color(value, path, error):
    parsed = parse_color(value)
    if parsed is None:
        error(path, f'{show(value)} is not a colour; use "#RRGGBB", "#RRGGBBAA" or "oklch(L C H / a)"')
        raise Skip
    return parsed


def rgba(value, path, error):
    """Expand a colour field that keeps its alpha channel."""
    if isinstance(value, str):
        return _color(value, path, error)
    if isinstance(value, dict) and set(value) == {'r', 'g', 'b'}:
        return {**value, 'a': 1}
    return value


def solid(value, path, error, extra=None):
    """Build a SOLID paint. Alpha moves to the paint opacity because the API rejects ``color.a``."""
    result = {'type': 'SOLID', **(extra or {})}
    if is_var(value):
        result['color'] = value
        return result
    parsed = _color(value, path, error)
    alpha = parsed.pop('a')
    result['color'] = parsed
    if alpha != 1 and number(result.get('opacity', 1)):  # the typings check names an opacity of another type
        result['opacity'] = round(alpha * result.get('opacity', 1), 6)
    return result


def _stops(value, path, error):
    if not isinstance(value, list) or len(value) < 2:
        error(path, 'a gradient needs at least two stops: [["#000", 0], ["#fff", 1]]')
        raise Skip
    result = []
    for index, stop in enumerate(value):
        where = f'{path}[{index}]'
        if isinstance(stop, list) and len(stop) == 2:
            stop = {'color': stop[0], 'position': stop[1]}
        elif isinstance(stop, str) or is_var(stop):
            stop = {'color': stop, 'position': round(index / (len(value) - 1), 6)}
        if not isinstance(stop, dict) or 'color' not in stop:
            error(where, 'expected [colour, position]')
            raise Skip
        result.append({**stop, 'color': rgba(stop['color'], f'{where}.color', error)})
    return result


def _gradient_transform(kind, value, path, error):
    """Map the unit square of the layer to the gradient. Angles follow CSS: 90 is to the right, 180 is down."""
    angle = value.get('angle', 180 if kind == 'linear' else 0)
    center, radius = value.get('center', [.5, .5]), value.get('radius', [.5, .5])
    radius = [radius, radius] if number(radius) else radius
    pairs = all(isinstance(pair, list) and len(pair) == 2 and all(map(number, pair)) for pair in (center, radius))
    if not number(angle) or not pairs or min(radius) <= 0:
        error(path, 'angle needs degrees; center needs [x, y]; radius needs a positive number or [rx, ry]')
        raise Skip
    turn = math.radians(angle - 90 if kind == 'linear' else angle)
    cos, sin = math.cos(turn), math.sin(turn)
    if kind == 'linear':
        length = abs(cos) + abs(sin)
        rows = [[cos / length, sin / length], [-sin / length, cos / length]]
        center = [.5, .5]
    else:
        rows = [[cos / (2 * radius[0]), sin / (2 * radius[0])], [-sin / (2 * radius[1]), cos / (2 * radius[1])]]
    return [[round(a, 6) + 0.0, round(b, 6) + 0.0, round(.5 - a * center[0] - b * center[1], 6) + 0.0] for a, b in rows]


def paint(value, path, error):
    if isinstance(value, str) or is_var(value):
        return solid(value, path, error)
    if isinstance(value, dict) and value.get('type') == 'PATTERN' and 'sourceNodeId' in value:
        return {**value, 'sourceNodeId': as_ref(value['sourceNodeId'])}
    if not isinstance(value, dict) or 'type' in value and 'color' not in value and 'gradientStops' not in value:
        return value
    if value.get('type') == 'SOLID' or 'type' not in value and 'color' in value:
        extra = {key: entry for key, entry in value.items() if key not in ('color', 'type')}
        if isinstance(value['color'], str) or is_var(value['color']):
            return solid(value['color'], f'{path}.color', error, extra)
        return {'type': 'SOLID', **value}
    if 'gradientStops' in value:
        return {**value, 'gradientStops': _stops(value['gradientStops'], f'{path}.gradientStops', error)}
    kind = next((name for name in GRADIENTS if name in value), None)
    if kind:
        allowed = {kind, 'angle', 'opacity', 'visible', 'blendMode'} | (set() if kind == 'linear' else {'center', 'radius'})
        for key in set(value) - allowed:
            error(f'{path}.{key}', f'unknown gradient key; allowed: {listing(sorted(allowed))}{nearest(key, allowed)}')
        return {'type': GRADIENTS[kind], 'gradientTransform': _gradient_transform(kind, value, path, error),
                'gradientStops': _stops(value[kind], f'{path}.{kind}', error),
                **{key: value[key] for key in ('opacity', 'visible', 'blendMode') if key in value}}
    for kind, field in (('image', 'imageHash'), ('video', 'videoHash')):
        if kind in value:
            rest = {key: entry for key, entry in value.items() if key not in (kind, 'fit')}
            return {'type': kind.upper(), 'scaleMode': str(value.get('fit', 'FILL')).upper(),
                    field: {'$' + kind: value[kind]}, **rest}
    if 'type' in value:
        return value  # the typings check names the allowed types
    error(path, 'unknown paint; use a colour, {"linear"|"radial"|"angular"|"diamond": stops}, '
                '{"image"|"video": asset} or a canonical paint with "type"')
    raise Skip


def paints(value, path, error):
    if not isinstance(value, list):
        return [paint(value, path, error)]
    return [paint(item, f'{path}[{index}]', error) for index, item in enumerate(value)]


def effect(value, path, error):
    """Expand a shadow or fill the defaults that Figma requires on each effect."""
    if not isinstance(value, dict):
        error(path, 'expected an effect object')
        raise Skip
    result = dict(value)
    if 'type' not in result:
        allowed = {'x', 'y', 'blur', 'spread', 'color', 'inner', 'visible', 'blendMode'}
        for key in set(result) - allowed:
            error(f'{path}.{key}', f'unknown shadow key; allowed: {listing(sorted(allowed))}{nearest(key, allowed)}')
        inner = result.pop('inner', False)
        result = {'type': 'INNER_SHADOW' if inner else 'DROP_SHADOW', 'color': result.get('color', '#00000040'),
                  'offset': {'x': result.get('x', 0), 'y': result.get('y', 0)}, 'radius': result.get('blur', 0),
                  **{key: result[key] for key in ('spread', 'visible', 'blendMode') if key in result}}
    result.setdefault('visible', True)
    kind = result['type']
    if kind in ('DROP_SHADOW', 'INNER_SHADOW', 'NOISE'):
        result.setdefault('blendMode', 'NORMAL')
    if kind in ('DROP_SHADOW', 'INNER_SHADOW'):
        result.setdefault('offset', {'x': 0, 'y': 0})
    if kind in ('LAYER_BLUR', 'BACKGROUND_BLUR'):
        result.setdefault('blurType', 'NORMAL')
    for key in ('color', 'secondaryColor'):
        if key in result:
            result[key] = rgba(result[key], f'{path}.{key}', error)
    return result


def effects(value, path, error):
    items = value if isinstance(value, list) else [value]
    return [effect(item, f'{path}[{index}]' if isinstance(value, list) else path, error) for index, item in enumerate(items)]


def easing(value, path, error):
    if not isinstance(value, (str, list)):
        return value
    if isinstance(value, str):
        kind = EASINGS.get(value.lower().replace('_', '-')) or (value if value in EASINGS.values() else None)
        if kind:
            return {'type': kind}
        match = _BEZIER.fullmatch(value.strip())
        try:
            value = [float(part) for part in match[1].split(',')] if match else None
        except ValueError:
            value = None
    if isinstance(value, list) and len(value) == 4 and all(map(number, value)):
        return {'type': 'CUSTOM_CUBIC_BEZIER', 'easingFunctionCubicBezier': dict(zip(('x1', 'y1', 'x2', 'y2'), value))}
    error(path, f'unknown easing; use {listing(EASINGS)} or cubic-bezier(x1, y1, x2, y2)')
    raise Skip


def _choice(value, table, path, error):
    """Accept a sugar word or the canonical enum value."""
    if isinstance(value, str) and value.lower() in table:
        return table[value.lower()]
    if value in table.values():
        return value
    error(path, f'{show(value)} is not allowed; use one of {listing(table)}{nearest(value, table)}')
    raise Skip


def _seconds(value, path, error):
    if not number(value) or value < 0:
        error(path, 'needs milliseconds as a number of at least 0')
        raise Skip
    return round(value / 1000, 6)


def _transition(value, path, error):
    name = value.get('animate')
    if name in (None, 'instant', 'none'):
        for key in ('duration', 'easing', 'matchLayers'):
            if key in value:
                error(f'{path}.{key}', 'needs "animate"; an instant change has no transition')
        return None
    base = {'easing': easing(value.get('easing', 'ease-out'), f'{path}.easing', error),
            'duration': _seconds(value.get('duration', 300), f'{path}.duration', error)}
    if str(name) in TRANSITIONS:
        return {'type': TRANSITIONS[name], **base}
    head, _, direction = str(name).rpartition('-')
    if head in MOVES and direction in DIRECTIONS:
        return {'type': MOVES[head], 'direction': DIRECTIONS[direction], 'matchLayers': bool(value.get('matchLayers', False)), **base}
    options = [*TRANSITIONS, *(f'{move}-left' for move in MOVES), 'instant']
    error(f'{path}.animate', f'{show(name)} is not a transition; use {listing(options)} '
                             f'(directions: left, right, top, bottom){nearest(name, options)}')
    raise Skip


# What names an action -> the keys that go with it.
_ACTIONS = {'to': ('navigation', 'offset', 'animate', 'duration', 'easing', 'matchLayers', 'preserveScrollPosition',
                   'resetScrollPosition', 'resetVideoPosition', 'resetInteractiveComponents'),
            'url': ('newTab',), 'set': ('value',), 'collection': ('mode',), 'action': ()}
_ACTION_KEYS = tuple(key for name, keys in _ACTIONS.items() for key in (name, *keys))
_REACTION_KEYS = ('on', 'delay', 'keys', 'device', 'time', 'actions', *_ACTION_KEYS)


def _action(value, path, error):
    """Build the one action that the sugar describes."""
    if not isinstance(value, dict):
        error(path, f'needs an object, got {show(value)}')
        raise Skip
    name = next((name for name in _ACTIONS if name in value), None)
    for key in value:
        if key not in _ACTION_KEYS:
            error(f'{path}.{key}', f'unknown action key; allowed: {listing(_ACTION_KEYS)}{nearest(key, _ACTION_KEYS)}')
        elif name and key not in (name, *_ACTIONS[name]) and value[key] is not None:
            error(f'{path}.{key}', f'does nothing beside "{name}"; an item of "actions" holds one action, so give each its own item')
    if 'to' in value:
        action = {'type': 'NODE', 'destinationId': as_ref(value['to']),
                  'navigation': _choice(value.get('navigation', 'navigate'), NAVIGATION, f'{path}.navigation', error),
                  'transition': _transition(value, path, error)}
        if 'offset' in value:
            offset = value['offset']
            action['overlayRelativePosition'] = dict(zip('xy', offset)) if isinstance(offset, list) else offset
        for key in ('preserveScrollPosition', 'resetScrollPosition', 'resetVideoPosition', 'resetInteractiveComponents'):
            if key in value:
                action[key] = value[key]
        return action
    if 'url' in value:
        return {'type': 'URL', 'url': value['url'], **({'openInNewTab': value['newTab']} if 'newTab' in value else {})}
    if 'set' in value:
        return {'type': 'SET_VARIABLE', 'variableId': as_ref(value['set'], '$var'),
                'variableValue': variable_data(value.get('value'), f'{path}.value', error)}
    if 'mode' in value and 'collection' in value:
        return {'type': 'SET_VARIABLE_MODE', 'variableCollectionId': as_ref(value['collection']), 'variableModeId': value['mode']}
    if value.get('action') in ('back', 'close'):
        return {'type': value['action'].upper()}
    error(path, 'needs one of "to", "url", "set" with "value", "collection" with "mode", "action": "back"|"close", or "actions"')
    raise Skip


def variable_data(value, path, error):
    if isinstance(value, dict) and not is_ref(value) and ('type' in value or 'value' in value):
        return value
    if is_var(value):
        return {'type': 'VARIABLE_ALIAS', 'value': value}
    color = parse_color(value)
    if color:
        return {'type': 'COLOR', 'resolvedType': 'COLOR', 'value': color}
    kind = 'BOOLEAN' if isinstance(value, bool) else 'FLOAT' if number(value) else 'STRING' if isinstance(value, str) else None
    if kind is None:
        error(path, 'needs a boolean, number, string, colour or {"$var": ...}')
        raise Skip
    return {'type': kind, 'resolvedType': kind, 'value': value}


def as_ref(value, key='$ref'):
    return {key: value} if isinstance(value, str) else value


def reaction(value, path, error):
    """Expand one interaction. Sugar times are milliseconds; the Plugin API takes seconds."""
    if not isinstance(value, dict) or 'trigger' in value:
        return value
    for key in value:
        if key not in _REACTION_KEYS:
            error(f'{path}.{key}', f'unknown reaction key; allowed: {listing(_REACTION_KEYS)}{nearest(key, _REACTION_KEYS)}')
    kind = _choice(value.get('on', 'click'), TRIGGERS, f'{path}.on', error)
    trigger = {'type': kind}
    if kind == 'AFTER_TIMEOUT':
        trigger['timeout'] = _seconds(value.get('delay', 800), f'{path}.delay', error)
    elif kind.startswith('MOUSE_'):
        trigger['delay'] = _seconds(value.get('delay', 0), f'{path}.delay', error)
        if kind in ('MOUSE_ENTER', 'MOUSE_LEAVE'):
            trigger['deprecatedVersion'] = False
    elif 'delay' in value:
        error(f'{path}.delay', 'only "after" and the mouse triggers have a delay')
    if kind == 'ON_KEY_DOWN':
        trigger.update(device=value.get('device', 'KEYBOARD'), keyCodes=value.get('keys', []))
        if not trigger['keyCodes']:
            error(f'{path}.keys', 'the key trigger needs "keys": a list of key codes')
    if kind == 'ON_MEDIA_HIT':
        trigger['mediaHitTime'] = _seconds(value.get('time', 0), f'{path}.time', error)
    own = {key: value[key] for key in _ACTION_KEYS if key in value}
    actions = value['actions'] if 'actions' in value else [own]
    if not isinstance(actions, list) or not actions:
        error(f'{path}.actions', 'needs a non-empty list')
        raise Skip
    for key in own if 'actions' in value else ():
        if own[key] is not None:
            error(f'{path}.{key}', 'belongs inside an item of "actions"')
    return {'trigger': trigger, 'actions': [
        item if isinstance(item, dict) and 'type' in item else _action(item, f'{path}.actions[{index}]' if 'actions' in value else path, error)
        for index, item in enumerate(actions)]}


def reactions(value, path, error):
    items = value if isinstance(value, list) else [value]
    return [reaction(item, f'{path}[{index}]', error) for index, item in enumerate(items)]


def _measure(value, path, error, auto):
    if number(value):
        return {'value': value, 'unit': 'PIXELS'}
    if isinstance(value, str):
        if auto and value.lower() == 'auto':
            return {'unit': 'AUTO'}
        match = re.fullmatch(r'(-?\d+(?:\.\d+)?)(%|px)', value.strip())
        if match:
            return {'value': float(match[1]), 'unit': 'PERCENT' if match[2] == '%' else 'PIXELS'}
        error(path, f'''{show(value)} is not a measure; use a pixel number, "120%"{' or "auto"' if auto else ''}''')
        raise Skip
    return value


def _sides(value, names, forms, path, error):
    """Spread a scalar or a short list over four side properties."""
    if not isinstance(value, list):
        return dict.fromkeys(names, value)
    if len(value) not in forms:
        error(path, f"needs a number or a list of {' or '.join(map(str, forms))} numbers")
        raise Skip
    return dict(zip(names, value if len(value) == 4 else value * 2))


def _stroke(value, path, error):
    if not isinstance(value, dict) or not {'color', 'width', 'align', 'dash'} & set(value) or 'type' in value:
        return {'strokes': paints(value, path, error)}
    allowed = ('color', 'width', 'align', 'dash')
    for key in value:
        if key not in allowed:
            error(f'{path}.{key}', f'unknown stroke key; allowed: {listing(allowed)}{nearest(key, allowed)}')
    result = {}
    if 'color' in value:
        result['strokes'] = paints(value['color'], f'{path}.color', error)
    if 'width' in value:
        width = value['width']
        result.update(_sides(width, ('strokeTopWeight', 'strokeRightWeight', 'strokeBottomWeight', 'strokeLeftWeight'),
                             (4,), f'{path}.width', error) if isinstance(width, list) else {'strokeWeight': width})
    if 'align' in value:
        result['strokeAlign'] = _choice(value['align'], {name: name.upper() for name in ('inside', 'center', 'outside')},
                                        f'{path}.align', error)
    if 'dash' in value:
        result['dashPattern'] = value['dash']
    return result


def _theme(name, theme, kind, path, error):
    """Resolve a craft token through ``design_craft``, the owner of theme names."""
    if theme is None:
        error(path, f'the {kind} token {show(name)} needs a "theme" in the document')
        raise Skip
    try:
        return design_craft.resolve(theme, name if kind == 'type' or name.startswith('shadow/') else f'shadow/{name}')
    except (KeyError, ValueError) as problem:
        error(path, f'theme has no {kind} token {show(name)}: {problem}')
        raise Skip from None


def _axis(key, value, path, error):
    side, sizing = ('width', 'layoutSizingHorizontal') if key == 'w' else ('height', 'layoutSizingVertical')
    if value in ('hug', 'fill'):
        return {sizing: value.upper()}
    if number(value) or is_var(value):
        return {side: value}
    error(path, f'{show(value)} is not a size; use a number, "hug" or "fill"')
    raise Skip


def _expand(key, value, layout, theme, path, error):
    if key == 'text':
        return {'characters': value}
    if key in ('w', 'h'):
        return _axis(key, value, path, error)
    if key in ('width', 'height') and isinstance(value, str):
        return _axis(key[0], value, path, error)
    if key == 'size':
        if not isinstance(value, list) or len(value) != 2:
            error(path, 'needs [w, h]')
            raise Skip
        return {**_axis('w', value[0], f'{path}[0]', error), **_axis('h', value[1], f'{path}[1]', error)}
    if key == 'layout':
        return {'layoutMode': _choice(value, LAYOUTS, path, error)}
    if key == 'gap':
        pair = value if isinstance(value, list) else [value, value]
        if len(pair) != 2:
            error(path, 'needs a number or [main, cross]')
            raise Skip
        if layout == 'GRID':
            return {'gridRowGap': pair[0], 'gridColumnGap': pair[1]}
        if value == 'auto':
            return {'primaryAxisAlignItems': 'SPACE_BETWEEN'}
        return {'itemSpacing': pair[0], **({'counterAxisSpacing': pair[1]} if isinstance(value, list) else {})}
    if key == 'padding':
        return _sides(value, PADDINGS, (2, 4), path, error)
    if key == 'radius':
        return _sides(value, RADII, (4,), path, error) if isinstance(value, list) else {'cornerRadius': value}
    if key == 'justify':
        return {'primaryAxisAlignItems': _choice(value, JUSTIFY, path, error)}
    if key == 'align':
        return {'counterAxisAlignItems': _choice(value, ALIGN, path, error)}
    if key == 'fill':
        return {'fills': paints(value, path, error)}
    if key == 'stroke':
        return _stroke(value, path, error)
    if key == 'shadow':
        return {'effects': effects(_theme(value, theme, 'shadow', path, error) if isinstance(value, str) else value, path, error)}
    if key == 'typography':
        return expand(_theme(value, theme, 'type', path, error), theme, path, error)
    if key == 'font':
        family, _, style = value.partition('/') if isinstance(value, str) else ('', '', '')
        if not family.strip():
            error(path, 'needs "Family/Style", for example "Inter/Semi Bold"')
            raise Skip
        return {'fontName': {'family': family.strip(), 'style': style.strip() or 'Regular'}}
    if key in PAINT_PROPS:
        return {key: paints(value, path, error)}
    if key == 'effects':
        return {key: effects(value, path, error)}
    if key == 'reactions':
        return {key: reactions(value, path, error)}
    if key == 'vectorNetwork' and isinstance(value, dict) and isinstance(value.get('regions'), list):
        return {key: {**value, 'regions': [{**row, 'fills': paints(row['fills'], f'{path}.regions[{index}].fills', error)}
                                           if isinstance(row, dict) and 'fills' in row else row for index, row in enumerate(value['regions'])]}}
    if key == 'textDecorationColor':
        if isinstance(value, str) and value.lower() == 'auto':
            return {key: {'value': 'AUTO'}}
        inner = value['value'] if isinstance(value, dict) and 'value' in value else value
        return {key: value if inner in (None, 'AUTO') else {'value': paint(inner, path, error)}}
    if key == 'layoutGrids':
        rows = value if isinstance(value, list) else [value]
        return {key: [{**row, 'color': rgba(row['color'], f'{path}[{index}].color', error)}
                      if isinstance(row, dict) and 'color' in row else row for index, row in enumerate(rows)]}
    if key == 'lineHeight' and not is_ref(value):
        return {key: _measure(value, path, error, True)}
    if key == 'letterSpacing' and not is_ref(value):
        return {key: _measure(value, path, error, False)}
    if key in ('textStyle', 'fillStyle', 'strokeStyle', 'effectStyle', 'gridStyle'):
        return {key: as_ref(value, '$style')}
    if key == 'flowStartingPoints' and isinstance(value, list):
        return {key: [{'nodeId': as_ref(row.get('to', row.get('nodeId'))), 'name': row.get('name', 'Flow')}
                      if isinstance(row, dict) else row for row in value]}
    return {key: value}


def known_prop(key):
    table = contract()
    return key in SUGAR or key in table['props'] or key in table['styleProps'] or key in table['textRangeProps']


def expand(props, theme, path, error):
    """Return canonical properties. A later key wins over an earlier one, as in a JSON object."""
    result, binds = {}, {}
    layout = props.get('layoutMode') or LAYOUTS.get(str(props.get('layout')).lower())
    bindable = {*contract()['bindable']['node'], *contract()['bindable']['text']}
    for key, value in props.items():
        try:
            expanded = _expand(key, value, layout, theme, f'{path}.{key}', error)
        except Skip:
            continue
        for name, entry in expanded.items():
            if is_var(entry) and name in bindable:
                binds[name] = entry
            else:
                result[name] = entry
                binds.pop(name, None)
    if isinstance(result.get('bind'), dict):
        binds = {**binds, **result['bind']}
    if binds:
        result['bind'] = binds
    return result


def keyframe_value(value):
    if isinstance(value, bool):
        return {'type': 'BOOL', 'value': value}
    if number(value):
        return {'type': 'FLOAT', 'value': value}
    if isinstance(value, list) and len(value) == 2 and all(map(number, value)):
        return {'type': 'VECTOR', 'value': dict(zip('xy', value))}
    color = parse_color(value)
    return {'type': 'COLOR', 'value': color} if color else value


def keyframe_track(value, path, error):
    """Expand ``[[seconds, value, easing?], ...]`` or complete a canonical track."""
    if isinstance(value, list):
        value = {'keyframes': value}
    if not isinstance(value, dict) or not isinstance(value.get('keyframes'), list):
        error(path, 'needs {"keyframes": [[seconds, value, easing?], ...]}')
        raise Skip
    frames = []
    for index, frame in enumerate(value['keyframes']):
        where = f'{path}.keyframes[{index}]'
        if isinstance(frame, list) and len(frame) in (2, 3):
            frame = dict(zip(('timelinePosition', 'value', 'easing'), frame))
        if isinstance(frame, dict):
            frame = {**frame, 'value': keyframe_value(frame.get('value'))}
            if 'easing' in frame:
                frame['easing'] = easing(frame['easing'], f'{where}.easing', error)
        frames.append(frame)
    result = {**value, 'keyframes': frames}
    if 'baseValue' in result:
        result['baseValue'] = keyframe_value(result['baseValue'])
    return result


def keyframe_field(value):
    """``"OPACITY"`` is short for the PROPERTY field of that name."""
    if isinstance(value, str):
        return {'type': 'PROPERTY', 'name': value.upper().replace('-', '_')}
    return value


def variable_value(value, kind, path, error):
    """Expand one variable value. Colours become RGBA and easing words become MotionEasing."""
    if kind == 'COLOR':
        if isinstance(value, dict) and set(value) == {'color', 'opacity'}:
            return {**value, 'color': rgba(value['color'], f'{path}.color', error)}
        return rgba(value, path, error)
    if kind == 'EASING':
        return easing(value, path, error)
    return value

