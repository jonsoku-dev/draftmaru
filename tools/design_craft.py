#!/usr/bin/env python3
"""Craft engine: one brand colour in, a complete and contrast-proven token set out.

The scales come from ``library/design-ops/craft.json`` (source and access date per rule); what screens showed to be missing,
such as figures, selected states and tints that are still the brand, is added here with its reason next to it.
Contrast is proven, not hoped for: a semantic role walks its ramp until the final 8-bit colours pass on
every surface the role may sit on, and ``theme()`` refuses to return a set with a failing pair.
Reads JSON only; never talks to Figma.
"""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
import difflib
import functools
import json
import math
from pathlib import Path
import re

import color_values

CRAFT_PATH = Path(__file__).resolve().parents[1] / 'library' / 'design-ops' / 'craft.json'
THEME_SCHEMA = 'draftmaru-craft-theme-v1'
STATUS = ('success', 'warning', 'danger', 'info')
_OKLCH_RE = re.compile(r'oklch\(\s*([\d.]+%?)\s+([\d.]+)\s+(-?[\d.]+)(?:deg)?\s*(?:/\s*([\d.]+%?)\s*)?\)', re.I)


@functools.cache
def craft():
    return json.loads(CRAFT_PATH.read_text(encoding='utf-8'))


def surfaces():
    """Surfaces a theme can be made for. The lint knows more, for example ``graphic`` for a poster."""
    return [name for name, spec in craft()['profiles']['surface'].items() if not spec.get('lintOnly')]


# --- colour -----------------------------------------------------------------------------------------

def _ratio(raw):
    return float(raw[:-1]) / 100 if raw.endswith('%') else float(raw)


def parse_color(value):
    """'#RGB', '#RRGGBB', '#RRGGBBAA' or 'oklch(L C H / a)' -> (r, g, b, a) in 0..1, mapped into sRGB."""
    text = value.strip() if isinstance(value, str) else ''
    match = _OKLCH_RE.fullmatch(text)
    if match:
        rgb = oklch_to_rgb(min(1, _ratio(match[1])), float(match[2]), float(match[3]))
        return (*rgb, min(1, _ratio(match[4])) if match[4] else 1.0)
    if re.fullmatch(r'#[0-9a-fA-F]{3}', text):
        text = '#' + ''.join(c * 2 for c in text[1:])
    rgba = color_values.parse_hex_rgb(text, include_alpha=True)
    return tuple(float(rgba[k]) for k in 'rgba')


def to_hex(rgb, alpha=1.0):
    return color_values.srgb_to_hex({'r': rgb[0], 'g': rgb[1], 'b': rgb[2], 'a': alpha})


def rgb_to_oklch(rgb):
    r, g, b = (color_values.srgb_channel_to_linear(c) for c in rgb[:3])
    l = math.cbrt(.4122214708 * r + .5363325363 * g + .0514459929 * b)
    m = math.cbrt(.2119034982 * r + .6806995451 * g + .1073969566 * b)
    s = math.cbrt(.0883024619 * r + .2817188376 * g + .6299787005 * b)
    a = 1.9779984951 * l - 2.4285922050 * m + .4505937099 * s
    bb = .0259040371 * l + .7827717662 * m - .8086757660 * s
    return (.2104542553 * l + .7936177850 * m - .0040720468 * s, math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360)


def _linear(lightness, chroma, hue):
    a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
    l = (lightness + .3963377774 * a + .2158037573 * b) ** 3
    m = (lightness - .1055613458 * a - .0638541728 * b) ** 3
    s = (lightness - .0894841775 * a - 1.2914855480 * b) ** 3
    return (4.0767416621 * l - 3.3077115913 * m + .2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - .3413193965 * s,
            -.0041960863 * l - .7034186147 * m + 1.7076147010 * s)


def max_chroma(lightness, hue):
    """Largest chroma inside sRGB at this lightness and hue."""
    low, high = 0.0, .4
    for _ in range(24):
        mid = (low + high) / 2
        if all(-1e-6 <= c <= 1 + 1e-6 for c in _linear(lightness, mid, hue)):
            low = mid
        else:
            high = mid
    return low


def oklch_to_rgb(lightness, chroma, hue):
    """Gamut mapping holds lightness and hue and gives up chroma (CSS Color 4)."""
    linear = _linear(lightness, min(chroma, max_chroma(lightness, hue)), hue)
    clipped = (min(1.0, max(0.0, c)) for c in linear)
    return tuple(min(1.0, 12.92 * c if c <= .0031308 else 1.055 * c ** (1 / 2.4) - .055) for c in clipped)


def luminance(rgb):
    r, g, b = (color_values.srgb_channel_to_linear(c) for c in rgb[:3])
    return .2126 * r + .7152 * g + .0722 * b


def contrast(first, second):
    """WCAG 2.2 contrast of a colour (hex or rgb tuple) on an opaque background; a translucent first colour is laid over it."""
    top, below = (parse_color(c) if isinstance(c, str) else c for c in (first, second))
    if len(below) > 3 and below[3] < 1:
        raise ValueError('The background is translucent; give the colour that is seen, with what lies behind it')
    if len(top) > 3 and top[3] < 1:
        top = [t * top[3] + b * (1 - top[3]) for t, b in zip(top[:3], below)]
    a, b = luminance(top), luminance(below)
    return (max(a, b) + .05) / (min(a, b) + .05)


def _hue_drift(hue):
    points = sorted((float(k), v) for k, v in craft()['color']['hueDrift']['degrees'].items())
    points = [(points[-1][0] - 360, points[-1][1]), *points, (points[0][0] + 360, points[0][1])]
    for (h0, d0), (h1, d1) in zip(points, points[1:]):
        if h0 <= hue <= h1:
            return d0 + (d1 - d0) * (hue - h0) / (h1 - h0)
    return 0.0


def _anchored(curve, index, value):
    """Stretch a falling lightness curve so that curve[index] == value and the ends stay put."""
    first, last, middle = curve[0], curve[-1], curve[index]
    head = [value if index == 0 else first + (v - first) * (value - first) / (middle - first) for v in curve[:index]]
    tail = [last + (v - last) * (value - last) / (middle - last) for v in curve[index + 1:]]
    return [*head, value, *tail]


def ramp(seed):
    """12 steps through the exact seed colour. Returns ({step: hex}, anchor step)."""
    spec = craft()['color']
    lightness, chroma, hue = rgb_to_oklch(parse_color(seed))
    curve, steps = spec['lightness'], spec['steps']
    index = min(range(len(curve)), key=lambda i: abs(curve[i] - lightness))
    grey = chroma < spec['achromatic']
    # Chroma follows the published share-of-peak curve. A seed off that curve (a vivid yellow is already a tint)
    # pulls its neighbours along, fading out over six steps, so the ramp has no dip next to the brand colour.
    peak = chroma if grey else min(chroma / spec['chroma'][index], max(chroma, spec['peakChroma']))
    pull = 1 if grey else chroma / (peak * spec['chroma'][index])
    drift = 0 if grey else _hue_drift(hue)
    out = {}
    for i, level in enumerate(_anchored(curve, index, lightness)):
        distance = abs(i - index)
        share = spec['chroma'][i] * (1 + (pull - 1) * max(0, 1 - distance / 6))
        out[steps[i]] = to_hex(oklch_to_rgb(level, min(share * peak, max(peak, chroma)), hue + drift * (i - index) / (len(curve) - 1)))
    out[steps[index]] = to_hex(parse_color(seed))
    return out, steps[index]


def neutral_ramp(brand):
    """Greys tinted with the brand hue, plus pure white as step 0."""
    spec = craft()['color']
    _, chroma, hue = rgb_to_oklch(parse_color(brand))
    tint = 0 if chroma < spec['achromatic'] else spec['neutralTint']
    return {0: '#ffffff', **{step: to_hex(oklch_to_rgb(level, tint * share, hue))
                             for step, level, share in zip(spec['steps'], spec['neutralLightness'], spec['neutralChroma'])}}


def _walk(family, start, darker):
    steps = craft()['color']['steps']
    index = steps.index(start)
    return [f'{family}/{s}' for s in (steps[index:] if darker else steps[index::-1])]


def _solid(primitives, family, anchor, mode, rule, surface):
    """Pick fill, hover, pressed and label so the label passes on all three states."""
    steps = craft()['color']['steps']
    white, dark = 'neutral/0', 'neutral/1000'
    start = steps.index(anchor)
    white_first = contrast(primitives[f'{family}/{anchor}'], primitives[white]) >= 3
    nearest = sorted(range(len(steps)), key=lambda i: (abs(i - start), -i))
    options = [(white, [i for i in range(start, len(steps))]), (dark, nearest)] if white_first else [(dark, nearest)]
    options.append((white, nearest))
    directions = (1, -1) if mode == 'light' else (-1, 1)
    for need_surface in ((True, False) if mode == 'dark' else (False,)):
        for label, indexes in options:
            for i in indexes:
                for d in directions:
                    if not 0 <= i + 2 * d < len(steps):
                        continue
                    trio = [f'{family}/{steps[i + d * k]}' for k in range(3)]
                    if any(contrast(primitives[t], primitives[label]) < rule['label'] for t in trio):
                        continue
                    if need_surface and contrast(primitives[trio[0]], primitives[surface]) < rule['darkSurface']:
                        continue
                    return trio, label
    raise ValueError(f'No {family} fill carries a readable label in {mode} mode')


def _semantic(primitives, anchors, mode):
    """Role -> primitive name for one mode; each role walks its ramp until every declared pair passes."""
    roles, out = craft()['roles'], {}
    for name, role in roles.items():
        family = role['family']
        if 'solid' in role:
            trio, label = _solid(primitives, family, anchors[family], mode, role['solid'], out['bg/surface'])
            base = name.removesuffix('/fill')
            out.update(zip((f'{base}/fill', f'{base}/fill-hover', f'{base}/fill-pressed', f'{base}/on-fill'), (*trio, label)))
            continue
        start = role[mode]
        pairs = role.get('on', {})
        candidates = [f'{family}/{start}'] if start == 0 else _walk(family, start, darker=mode == 'light')
        for step in candidates:
            if all(contrast(primitives[step], primitives[out[bg]]) >= need for bg, need in pairs.items()):
                out[name] = step
                break
        else:
            raise ValueError(f'No {family} step satisfies {name} in {mode} mode')
    out['shadow/ambient'], out['shadow/key'], out['overlay/scrim'] = (f'{n}-{mode}' for n in ('shadow/ambient', 'shadow/key', 'scrim'))
    return out


INK = ['TEXT_FILL', 'SHAPE_FILL', 'STROKE_COLOR']
SHAPE = ['FRAME_FILL', 'SHAPE_FILL', 'STROKE_COLOR']
EXTRA_SCOPES = {**dict.fromkeys(('selected/text', 'selected/on-solid', 'check/on-fill', 'band/on-fill', 'inverse/ink', 'inverse/disabled-ink'), INK),
                **dict.fromkeys(('selected/solid', 'selected/edge', 'check/fill', 'check/edge', 'accent/mark', 'brand/mark'), SHAPE)}


def scopes(role):
    roles = craft()['roles']
    if role in EXTRA_SCOPES:
        return EXTRA_SCOPES[role]
    if role.startswith('shadow/'):
        return ['EFFECT_COLOR']
    if role.endswith('/on-fill'):
        return ['TEXT_FILL', 'SHAPE_FILL', 'STROKE_COLOR']
    return roles[role]['scopes'] if role in roles else ['FRAME_FILL', 'SHAPE_FILL']


def check_contrast(theme_dict):
    """Every declared foreground/background pair with its measured ratio."""
    rows = []
    for mode, semantic in theme_dict['color'].items():
        pairs = [(name, bg, need) for name, role in craft()['roles'].items() for bg, need in role.get('on', {}).items()]
        for base in ('accent', *STATUS):
            pairs += [(f'{base}/on-fill', f'{base}/{fill}', craft()['roles'][f'{base}/fill']['solid']['label'])
                      for fill in ('fill', 'fill-hover', 'fill-pressed')]
        for fg, bg, need in pairs:
            value = contrast(theme_dict['primitives'][semantic[fg]], theme_dict['primitives'][semantic[bg]])
            rows.append({'mode': mode, 'foreground': fg, 'background': bg, 'ratio': math.floor(value * 100) / 100, 'min': need, 'ok': value >= need})
    return rows


# --- type, radius, shadow, grid ---------------------------------------------------------------------

def _band(bands, size):
    return next(b for b in bands if size <= b['to'])


def leading_spec(script):
    return craft()['type']['leading'][craft()['profiles']['script'][script]['leading']]


def leading(size, script='latin', paragraph=True):
    """Line height in px: ratio by size and script, snapped, never outside the lint band."""
    spec = leading_spec(script)
    band = _band(spec['bands'], size)
    snapped = max(1, round(size * band['paragraph' if paragraph else 'ui'] / spec['snap'])) * spec['snap']
    low, high = band['lint']
    if low <= snapped / size <= high:
        return snapped
    return round(size * min(high, max(low, snapped / size)))


def tracking(size, script='latin', family=''):
    """Letter spacing in em."""
    if family.startswith('SF '):  # SF carries its own size-specific tracking table
        return 0.0
    spec = craft()['type']['tracking'][script]
    if 'formula' in spec:
        f = spec['formula']
        return round(f['a'] + f['b'] * math.exp(f['c'] * size), 3)
    return next(value for top, value in spec['bands'] if size <= top)


def _font(fonts, role, script):
    spec = craft()['type']
    chosen = fonts if isinstance(fonts, str) else (fonts or {}).get('heading' if role in ('display', 'heading', 'metric') else 'body')
    if chosen is None and isinstance(fonts, dict):
        chosen = fonts.get('body') or fonts.get('heading')
    chosen = chosen or spec['fonts'][script]
    family, styles = (chosen, {}) if isinstance(chosen, str) else (chosen['family'], chosen.get('styles', {}))
    names = {**spec['styleNames']['default'], **spec['styleNames'].get(family, {}), **{str(k): v for k, v in styles.items()}}
    return family, names


def type_scale(surface, script, platform, fonts=None):
    spec = craft()['type']
    table = spec['platform'].get(platform) if surface in ('product', 'mobile') else None
    weights = spec['weights'][craft()['profiles']['script'][script]['leading']]
    out = {}
    for name, entry in (table or spec['surface'][surface]).items():
        size, line, track = (list(entry) + [None, None])[:3] if isinstance(entry, list) else (entry, None, None)
        role = name.split('/')[0]
        family, names = _font(fonts, role, script)
        if line is None or script != 'latin':
            line = leading(size, script, paragraph=role == 'body')
        em = tracking(size, script, family) if track is None or script != 'latin' else track / size
        out[name] = {'fontName': {'family': family, 'style': names[str(weights[role])]}, 'fontSize': size,
                     'lineHeight': {'unit': 'PIXELS', 'value': line},
                     'letterSpacing': {'unit': 'PERCENT', 'value': round(em * 100, 1)}}
    return out


def shadow_effects(level, color=lambda layer: layer):
    layers = craft()['shadow']['levels'][level]
    return [{'type': 'DROP_SHADOW', 'color': color(layer), 'offset': {'x': x, 'y': y}, 'radius': blur, 'spread': 0,
             'visible': True, 'blendMode': 'NORMAL'} for layer, (x, y, blur) in zip(('ambient', 'key'), layers)]


def rgba(value):
    r, g, b, a = parse_color(value)
    return {'r': r, 'g': g, 'b': b, 'a': a}


# Role -> (size, Latin line height, weight). A label never stands smaller than the body text next to it, a key figure is
# clearly larger than the title of its page.
TYPE = {
    'product': {'metric/lg': (40, 44, 'strong'), 'metric/md': (32, 36, 'strong'), 'metric/unit': (18, 24, 'medium')},
    'mobile': {'metric/lg': (32, 36, 'strong'), 'metric/md': (28, 32, 'strong'), 'metric/unit': (16, 20, 'medium'), 'label/md': (16, 24, 'medium')},
    'marketing': {'metric/lg': (64, 68, 'strong'), 'metric/md': (40, 44, 'strong'), 'label/md': (16, 24, 'medium'), 'label/sm': (14, 20, 'medium')},
    'data': {},
}


def _grids(platform):
    out = {}
    for name, spec in craft()['grid'][platform].items():
        columns, gutter, margin = spec['columns'], spec['gutter'], spec['margin']
        limit = spec.get('max')
        grid = {'pattern': 'COLUMNS', 'count': columns, 'gutterSize': gutter, 'visible': False,
                'color': {'r': 1, 'g': 0, 'b': 0, 'a': .08}}
        if limit and spec['frame'] - 2 * margin > limit:
            grid.update(alignment='CENTER', sectionSize=(limit - gutter * (columns - 1)) / columns)
        else:
            grid.update(alignment='STRETCH', offset=margin)
        out[name] = {'minWidth': spec['min'], 'frame': spec['frame'], 'layoutGrids': [grid]}
    return out


# --- voice and component roles ---------------------------------------------------------------------

# A voice is what stays recognisable when the colour is taken away: heading face, weight, corners, warmth of the greys, tint.
# ``neutral`` is (chroma, hue) of the greys; without it they take the hue of the brand. ``tint`` scales the pale brand surfaces.
VOICES = {
    'plain': {'about': 'Sans headings, 6 px controls, greys with a trace of the brand. For tools people use all day.'},
    'craft': {'about': 'Serif headings, nearly square corners, warm paper greys. For makers, food, books and culture.',
              'heading': {'latin': ('Newsreader', 'Medium'), 'ko': ('Noto Serif KR', 'SemiBold'), 'ja': ('Noto Serif JP', 'SemiBold')},
              'radius': {'badge': 2, 'tag': 2, 'control': 2, 'card': 2, 'dialog': 4}, 'neutral': (.014, 78), 'tint': .8},
    'bold': {'about': 'Extra-bold headings, generous corners, a strong tint. For launches, sport and young brands.',
             'weight': {'latin': 'Extra Bold', 'ko': 'ExtraBold', 'ja': 'ExtraBold'}, 'radius': {'badge': 6, 'tag': 8, 'control': 10, 'card': 16, 'dialog': 24}, 'tint': 1.7},
    'soft': {'about': 'Medium headings, round controls, cool greys. For care, wellness and family services.',
             'weight': {'latin': 'Medium', 'ko': 'Medium', 'ja': 'Medium'}, 'radius': {'badge': 999, 'tag': 999, 'control': 999, 'card': 20, 'dialog': 28}, 'neutral': (.012, 255), 'tint': 1.2},
}


def _tone(lightness, chroma, hue):
    return to_hex(oklch_to_rgb(lightness, chroma, hue))


def _type(theme_dict, fonts, voice):
    """Complete the scale: names as large as the text they stand in, figures, the word mark, and leading for dense scripts."""
    rows, surface, script = (theme_dict[key] for key in ('type', 'surface', 'script'))
    family, names = _font(fonts, 'body', script)
    weights = {'medium': '500', 'strong': '600' if script == 'latin' else '700'}

    def entry(size, line, weight):
        return {'fontName': {'family': family, 'style': names[weights[weight]]}, 'fontSize': size, 'lineHeight': {'unit': 'PIXELS', 'value': line},
                'letterSpacing': {'unit': 'PERCENT', 'value': round(tracking(size, script, family) * 100, 1)}}

    for name, (size, line, weight) in TYPE.get(surface, {}).items():
        if theme_dict['platform'] != 'web' and name in rows:
            continue  # The platform has published this size.
        rows[name] = entry(size, leading(size, script, False) if script != 'latin' and name.startswith('label') else line, weight)
        if name.startswith('metric'):
            # The wide setting of Japanese text pulls figures apart.
            rows[name]['letterSpacing'] = {'unit': 'PERCENT', 'value': round(tracking(size, 'latin') * 100, 1)}
    for name, row in rows.items():
        if script == 'ko' and row['fontSize'] >= 40 and not name.startswith('metric'):
            # Hangul syllables are spaced for text; from 40 px up the gaps between them show.
            row['letterSpacing'] = {'unit': 'PERCENT', 'value': -1.5}
        if name.startswith('body') and 18 < row['fontSize'] <= 20:
            # Text for reading: 20 on 32 in every script.
            row['lineHeight']['value'] = round(row['fontSize'] * .8) * 2
    rows['body/md-strong'] = {**rows['body/md'], 'fontName': {'family': rows['body/md']['fontName']['family'], 'style': names['500']}}
    heading = next(row for name, row in rows.items() if name.startswith('heading'))
    rows['brand/md'] = {**entry(18, 24, 'strong'), **({'fontName': dict(heading['fontName'])} if {'heading', 'weight'} & set(VOICES[voice]) else {})}
    for name, row in rows.items():
        # On the style: on a layer it would detach the layer from its style.
        row['textWrapStyle'] = 'BALANCE' if name.startswith(('display', 'heading')) else 'PRETTY'


def _tint(theme_dict, voice):
    """Greys and pale brand surfaces: white cards need a page they can stand on, and a pale brand must still be the brand."""
    prims, anchors = theme_dict['primitives'], theme_dict['anchors']
    own_light, chroma, hue = rgb_to_oklch(parse_color(theme_dict['brand']))
    grey = chroma < craft()['color']['achromatic']
    own = VOICES[voice].get('neutral')
    for name in [name for name in prims if name.startswith('neutral/') and name != 'neutral/0']:
        lightness, tint, tone = rgb_to_oklch(parse_color(prims[name]))
        if own:
            tint, tone = own[0] * (.5 if lightness > .9 else 1), own[1]
        prims[name] = _tone({'neutral/50': .969, 'neutral/100': .945}.get(name, lightness), tint, tone)
    prims['neutral/25'], prims['neutral/850'] = _tone(.972, *(own and (own[0] * .4, own[1]) or ((0, 0) if grey else (.003, hue)))), _tone(.255, *(own or ((0, 0) if grey else (.009, hue))))
    if grey:
        return True
    strength = VOICES[voice].get('tint', 1)
    # A tint keeps a share of the chroma of the brand, so that a muted green does not turn to mint nor a neon one to glare.
    for step, lightness, share, top in ((50, .974, .13, .026), (100, .944, .25, .05), (200, .895, .4, .08)):
        if anchors['brand'] != step:
            tone = hue if own_light > .8 else rgb_to_oklch(parse_color(prims[f'brand/{step}']))[2]
            prims[f'brand/{step}'] = _tone(lightness - (.02 if strength > 1.5 else 0), min(top, share * chroma * (1.5 if own_light > .8 else 1)) * strength, tone)
    return False


def _family_fills(theme_dict, family, mode, surface, exact=False):
    """Fill, hover and pressed one small step apart, always in the same direction, with one label for all three."""
    prims, roles = theme_dict['primitives'], theme_dict['color'][mode]
    base = {'brand': 'accent'}.get(family, family)
    seed = prims[f'{family}/{theme_dict["anchors"][family]}']
    own, chroma, hue = rgb_to_oklch(parse_color(seed))
    lightness, step = own, -.07 if own < .3 else .04
    if exact and (mode == 'light' or contrast(seed, prims[surface]) >= 3):
        # The colour stays and the label gives way. Between white and the darkest grey lies a band where only black is readable.
        label = next(name for name in ('neutral/0', 'neutral/1000', 'neutral/black') if contrast(seed, prims.get(name, '#000000')) >= 4.5)
        if label == 'neutral/black':
            prims[label] = '#000000'
        step = step if label == 'neutral/0' else -.04
    # A mid or dark brand keeps its white label in both modes: the fill moves only as far as the label needs, and in dark
    # mode no darker than what still stands off the page. A light brand keeps its own colour and a dark label.
    elif contrast(seed, prims['neutral/0']) >= 3:
        label, top = 'neutral/0', own if mode == 'light' else .7
        lightness = next(level for level in (top - .002 * at for at in range(300)) if contrast(_tone(level, chroma, hue), prims[label]) >= 4.6)
        if mode == 'dark' and contrast(_tone(lightness, chroma, hue), prims[surface]) < 3:
            raise ValueError(f'No {family} fill stands off the page in dark mode')
        step = -.07 if lightness < .3 else .04
    else:
        label = 'neutral/1000'
    for at, suffix in enumerate(('fill', 'fill-hover', 'fill-pressed')):
        name = roles[f'{base}/{suffix}'] = f'{family}/{suffix}-{mode}'
        prims[name] = seed if at == 0 and lightness == own else _tone(lightness - step * at, chroma, hue)
        if contrast(prims[name], prims[label]) < 4.5:
            raise ValueError(f'No {family} fill carries a readable label in {mode} mode')
    roles[f'{base}/on-fill'] = label


def _neutral_brand(theme_dict):
    """Black and grey brands: in dark mode the accent is near white with dark text, not a middle grey that looks switched off."""
    if dark := theme_dict['color'].get('dark'):
        dark.update({'accent/fill': 'neutral/100', 'accent/fill-hover': 'neutral/200', 'accent/fill-pressed': 'neutral/300', 'accent/on-fill': 'neutral/1000', 'accent/text': 'neutral/100',
                     'accent/subtle': 'neutral/800', 'accent/border': 'neutral/600', 'border/focus': 'neutral/200'})
    if light := theme_dict['color'].get('light'):
        light.update({'accent/subtle': 'neutral/200', 'accent/text': 'neutral/950', 'accent/border': 'neutral/400', 'border/focus': 'neutral/900'})
        if contrast(theme_dict['brand'], '#ffffff') < 2:
            # A white brand has no button on a white page; ink stands in for it.
            light.update({'accent/fill': 'neutral/950', 'accent/fill-hover': 'neutral/900', 'accent/fill-pressed': 'neutral/800', 'accent/on-fill': 'neutral/0'})


def _repair(theme_dict):
    """Move a role along its ramp until every declared pair passes on the adjusted colours."""
    steps = craft()['color']['steps']
    for _ in range(40):
        failed = [row for row in check_contrast(theme_dict) if not row['ok']]
        if not failed:
            return
        for row in failed:
            family, step = theme_dict['color'][row['mode']][row['foreground']].split('/')
            at = steps.index(int(step)) + (1 if row['mode'] == 'light' else -1) if step.isdigit() and int(step) in steps else -1
            if 0 <= at < len(steps):
                theme_dict['color'][row['mode']][row['foreground']] = f'{family}/{steps[at]}'
    raise ValueError(f'Contrast proof failed: {failed[0]}')


def _mix(first, second, share):
    """``share`` of the first colour laid over the second."""
    one, two = (parse_color(color) for color in (first, second))
    return to_hex(tuple(a * share + b * (1 - share) for a, b in zip(one[:3], two[:3])))


def _extra_roles(theme_dict, grey, close_to_danger):
    steps = craft()['color']['steps']
    anchor = f'brand/{theme_dict["anchors"]["brand"]}'
    own_light, _, own_hue = rgb_to_oklch(parse_color(theme_dict['brand']))
    needs = craft()['roles']['accent/text']['on']
    for mode, roles in theme_dict['color'].items():
        prims, light = theme_dict['primitives'], mode == 'light'
        apart = lambda first, second: contrast(prims[first], prims[second])
        ink = 'neutral/900' if light else 'neutral/100'
        # Links wear the brand itself where it can be read. A yellow has no readable step that is still yellow, so ink stands in.
        if not grey and all(apart(anchor, roles[ground]) >= need for ground, need in needs.items()):
            roles['accent/text'] = anchor
        elif light and own_light > .75 and 55 < own_hue < 115:
            roles['accent/text'] = ink
        seen = lambda name: all(apart(name, roles[ground]) >= 3 for ground in ('bg/surface', 'bg/canvas'))
        pale = not seen(roles['accent/fill'])
        # Lines and dots in the brand colour; one that vanishes on the page gives way to the readable text colour.
        roles['accent/mark'] = roles['accent/text'] if pale else roles['accent/fill']
        # The sign keeps the exact brand colour as long as it can be told from the page.
        roles['brand/mark'] = anchor if apart(anchor, roles['bg/surface']) >= (1.25 if light else 3) else ink if grey else roles['accent/fill']
        roles.update({'selected/fill': roles['accent/subtle'], 'selected/text': roles['accent/text'], 'selected/solid': roles['accent/fill'], 'selected/edge': roles['accent/mark']})
        family, step = roles['accent/text'].split('/')
        if step.isdigit() and int(step) in steps:
            # A strong tint can be too dark for the accent text of a white page; the next readable step takes over.
            at = steps.index(int(step))
            for level in steps[at:] if light else steps[at::-1]:
                roles['selected/text'] = f'{family}/{level}'
                if apart(roles['selected/text'], roles['selected/fill']) >= 4.5:
                    break
        label = lambda fill: roles['accent/on-fill'] if fill == roles['accent/fill'] else 'neutral/0' if apart('neutral/0', fill) >= 3 else 'neutral/1000'
        roles['selected/on-solid'] = label(roles['selected/solid'])
        # Form controls: next to a red brand they go neutral, because red in a form is an error. So does the focus ring.
        roles.update({f'check/{name}': roles[f'selected/{old}'] for name, old in (('fill', 'solid'), ('edge', 'edge'), ('on-fill', 'on-solid'))})
        if close_to_danger:
            roles.update({'border/focus': ink, 'check/fill': ink, 'check/edge': ink, 'check/on-fill': label(ink)})
        lightness, chroma, hue = rgb_to_oklch(parse_color(prims[roles['check/fill']]))
        for at, name in enumerate(('hover', 'pressed'), 1):
            prims[f'check/{name}-{mode}'] = _tone(lightness + (.06 if lightness < .35 else -.04) * at, chroma, hue)
            roles[f'check/fill-{name}'] = f'check/{name}-{mode}'
        # Bars: the period in question at full strength, the others as a lighter mix that still stands off the card at night.
        strong = roles['accent/mark'] if light else roles['accent/text']
        roles['chart/strong'], roles['chart/quiet'] = strong, f'chart/quiet-{mode}'
        # At night a bright brand is mixed down until the bar is only just clear of the surface, so that the current one still leads.
        mixes = [_mix(prims[roles['accent/mark']], prims[roles['bg/surface']], share / 100) for share in ((42,) if light else range(30, 90, 5))]
        prims[f'chart/quiet-{mode}'] = next((one for one in mixes if light or contrast(one, prims[roles['bg/surface']]) >= 3), mixes[-1])
        for name, share in (('hover', .1), ('pressed', .18)):
            prims[f'event/{name}-{mode}'] = _mix(prims[roles['accent/mark']], prims[roles['accent/subtle']], share)
            roles[f'event/{name}'] = f'event/{name}-{mode}'
        # The knob of a switch is light in both modes; only an almost white track turns it dark.
        roles['control/thumb'] = 'neutral/0'
        roles['control/raised'] = 'neutral/0' if light else 'neutral/600'
        roles['fill/hover'] = 'neutral/25' if light else 'neutral/850'
        # A full-width band in the brand colour, and the button that stands on it.
        band, on = roles['band/fill'], roles['band/on-fill'] = roles['accent/fill'], roles['accent/on-fill']
        shades = {'fill': on}
        for name, share in (('fill-hover', .92), ('fill-pressed', .84), ('disabled', .16), ('disabled-ink', .6)):
            prims[f'inverse/{name}-{mode}'] = _mix(prims[on], prims[band], share)
            shades[name] = f'inverse/{name}-{mode}'
        level, chroma, hue = rgb_to_oklch(parse_color(prims[band]))
        away = -.01 if luminance(parse_color(prims[on])) > luminance(parse_color(prims[band])) else .01
        while contrast(_tone(level, chroma, hue), prims[shades['fill-pressed']]) < 4.5 and 0 < level < 1:
            level += away
        prims[f'inverse/ink-{mode}'], shades['ink'] = _tone(level, chroma, hue), f'inverse/ink-{mode}'
        roles.update({f'inverse/{name}': value for name, value in shades.items()})


# --- theme ------------------------------------------------------------------------------------------

def theme(brand, *, surface='product', script='latin', platform='web', modes=('light', 'dark'), fonts=None, density=None, prefix=None, voice='plain', exact_brand=False):
    """Complete token set from one brand colour, the same one the component kit and the screen patterns draw with.

    ``fonts`` wins over the face of the voice. ``exact_brand`` keeps the brand colour on buttons and changes their label
    instead. Raises ValueError on unknown options.
    """
    data = craft()
    density = density or data['profiles']['surface'].get(surface, {}).get('density')
    for label, value, allowed in (('voice', voice, VOICES), ('surface', surface, surfaces()), ('script', script, data['profiles']['script']),
                                  ('platform', platform, data['profiles']['platform']),
                                  ('density', density, [k for k in data['space']['density'] if k != 'basis'])):
        if value not in allowed:
            raise ValueError(f'Unknown {label} {value!r}; use one of {", ".join(allowed)}')
    modes = tuple(modes)
    if not modes or len(set(modes)) != len(modes) or not set(modes) <= {'light', 'dark'}:
        raise ValueError('modes must be a non-empty selection of light and dark')
    rgb = parse_color(brand)
    if rgb[3] < 1:
        raise ValueError('The brand colour must be opaque')
    brand = to_hex(rgb)
    spec = data['color']
    seeds = {'brand': brand, **{name: to_hex(oklch_to_rgb(s['L'], spec['statusChroma'] * max_chroma(s['L'], s['h']), s['h']))
                                for name, s in spec['status'].items()}}
    primitives, anchors, notes = {}, {}, []
    neutral = neutral_ramp(brand)
    primitives.update({f'neutral/{step}': value for step, value in neutral.items()})
    for family, seed in seeds.items():
        steps, anchors[family] = ramp(seed)
        primitives.update({f'{family}/{step}': value for step, value in steps.items()})
    ink = parse_color(neutral[1000])
    for mode in modes:
        base = ink if mode == 'light' else (0, 0, 0)
        for layer, alpha in data['shadow']['alpha'][mode].items():
            primitives[f'shadow/{layer}-{mode}'] = to_hex(base, alpha)
        primitives[f'scrim-{mode}'] = to_hex(base, .5 if mode == 'light' else .65)
    _, brand_chroma, brand_hue = rgb_to_oklch(rgb)
    for name in STATUS:
        gap = abs((brand_hue - spec['status'][name]['h'] + 180) % 360 - 180)
        if brand_chroma >= .08 and gap < 20:
            notes.append(f'Brand hue is close to {name}: always pair {name} with an icon or label.')
    look = VOICES[voice]
    if fonts is None and ('heading' in look or 'weight' in look):
        family, style = look['heading'][script] if 'heading' in look else (data['type']['fonts'][script], look['weight'][script])
        fonts = {'body': data['type']['fonts'][script], 'heading': {'family': family, 'styles': {'600': style, '700': style}}}
    radii = data['radius']
    roles = {**radii['roles'], **radii['platformRoles'].get(platform, {})}
    out = {
        'schema': THEME_SCHEMA, 'brand': brand, 'surface': surface, 'script': script, 'platform': platform, 'density': density,
        'modes': list(modes), 'anchors': anchors, 'primitives': primitives,
        'color': {mode: _semantic(primitives, anchors, mode) for mode in modes},
        'type': type_scale(surface, script, platform, fonts),
        'space': {f'space/{v}': v for v in data['space']['scale']},
        'size': dict(data['space']['density'][density]),
        'radius': {**{f'radius/{v}': v for v in radii['scale']}, 'radius/full': radii['full'], **{f'radius/{k}': v for k, v in {**roles, **look.get('radius', {})}.items()}},
        'cornerSmoothing': radii['smoothing'].get(platform, 0),
        'shadow': list(data['shadow']['levels']),
        'motion': {name: {'durationMs': data['motion']['duration'][name], 'easing': data['motion']['easing'][curve]}
                   for name, curve in data['motion']['use'].items()},
        'grid': _grids(platform), 'notes': notes, 'voice': voice,
        'prefix': default_prefix(surface) if prefix is None else prefix.strip(),
    }
    _type(out, fonts, voice)
    grey = _tint(out, voice)
    if grey:
        _neutral_brand(out)
    for mode in modes:
        for family in ('danger', *(() if grey else ('brand',))):
            _family_fills(out, family, mode, out['color'][mode]['bg/surface'], exact_brand and family == 'brand')
    danger = spec['status']['danger']['h']
    _extra_roles(out, grey, brand_chroma >= .08 and abs((brand_hue - danger + 180) % 360 - 180) < 15)
    _repair(out)
    for mode in modes:
        fill = primitives[out['color'][mode]['accent/fill']]
        if fill != brand:
            notes.append(f'{mode}: accent/fill uses {fill} instead of the brand colour {brand}, so that buttons can be read and stand off the page.'
                         + ('' if exact_brand or grey else ' --exact-brand keeps the colour and changes the label.'))
    failed = [row for row in check_contrast(out) if not row['ok']]
    if failed:
        raise ValueError(f'Contrast proof failed: {failed[0]}')
    return out


def resolve(theme_dict, name, mode=None):
    """Token name -> value: hex, number, Figma text props, effect list, layout grids or motion pair."""
    mode = mode or theme_dict['modes'][0]
    semantic = theme_dict['color'][mode]
    key = re.sub(r'^(color|type|size)/', '', name.strip(), flags=re.I)
    prims = theme_dict['primitives']
    if key in semantic:
        return prims[semantic[key]]
    for group in ('space', 'size', 'radius', 'type'):
        if key in theme_dict[group]:
            return theme_dict[group][key]
    if key in prims:
        return prims[key]
    group, _, leaf = key.partition('/')
    if key in theme_dict['shadow']:
        group, leaf = 'shadow', key  # the sugar form shadow: "md"
    if group == 'shadow' and leaf in theme_dict['shadow']:
        return shadow_effects(leaf, lambda layer: rgba(prims[semantic[f'shadow/{layer}']]))
    if group in ('motion', 'grid') and leaf in theme_dict[group]:
        return theme_dict[group][leaf]
    known = [*semantic, *prims, *theme_dict['space'], *theme_dict['size'], *theme_dict['radius'], *theme_dict['type'],
             *(f'{g}/{k}' for g in ('shadow', 'motion', 'grid') for k in theme_dict[g])]
    close = difflib.get_close_matches(key, known, 3, .5)
    raise KeyError(f'Unknown token {name!r}' + (f'; did you mean {", ".join(close)}?' if close else ''))


# --- design-ops output ------------------------------------------------------------------------------

def default_prefix(surface):
    """Surfaces have different type sizes, so each has its own set. A plain "Color" could be a collection of the client."""
    return 'Kit' if surface == 'product' else f'Kit {surface}'


def _collections(prefix):
    lead = f'{prefix.strip()} ' if prefix.strip() else ''
    return {kind: f'{lead}{kind}' for kind in ('Primitives', 'Color', 'Dimension')}


def _dimension_scopes(name):
    group = name.split('/')[0]
    return ['CORNER_RADIUS'] if group == 'radius' else ['WIDTH_HEIGHT'] if group in ('control', 'row') else ['GAP']


def to_ops(theme_dict, prefix=None):
    """design-ops document: hidden primitives, aliased light/dark semantics with scopes, text, effect and grid styles."""
    prefix = (theme_dict.get('prefix', '') if prefix is None else prefix).strip()
    names = _collections(prefix)
    folder = f'{prefix}/' if prefix else ''
    prims, modes = theme_dict['primitives'], theme_dict['modes']
    ops = [{'op': 'collection-create', 'as': 'craft.primitives', 'name': names['Primitives'], 'modes': ['Value'], 'hidden': True}]
    ops += [{'op': 'variable-create', 'as': f'craft.p/{name}', 'collection': 'craft.primitives', 'name': name, 'type': 'COLOR',
             'values': {'*': value}, 'scopes': [], 'hidden': True} for name, value in prims.items()]
    ops.append({'op': 'collection-create', 'as': 'craft.color', 'name': names['Color'], 'modes': [m.capitalize() for m in modes]})
    ops += [{'op': 'variable-create', 'as': f'craft.c/{role}', 'collection': 'craft.color', 'name': role, 'type': 'COLOR',
             'values': {m.capitalize(): {'$var': f'craft.p/{theme_dict["color"][m][role]}'} for m in modes}, 'scopes': scopes(role)}
            for role in theme_dict['color'][modes[0]]]
    ops.append({'op': 'collection-create', 'as': 'craft.dimension', 'name': names['Dimension'], 'modes': ['Value']})
    ops += [{'op': 'variable-create', 'as': f'craft.d/{name}', 'collection': 'craft.dimension', 'name': name, 'type': 'FLOAT',
             'values': {'*': value}, 'scopes': _dimension_scopes(name)}
            for group in ('space', 'size', 'radius') for name, value in theme_dict[group].items()]
    ops += [{'op': 'style-create', 'kind': 'TEXT', 'as': f'craft.t/{name}', 'name': f'{folder}{name}', 'props': dict(props)}
            for name, props in theme_dict['type'].items()]
    ops += [{'op': 'style-create', 'kind': 'EFFECT', 'as': f'craft.e/{level}', 'name': f'{folder}shadow/{level}',
             'props': {'effects': shadow_effects(level, lambda layer: {'$var': f'craft.c/shadow/{layer}'})}} for level in theme_dict['shadow']]
    ops += [{'op': 'style-create', 'kind': 'GRID', 'as': f'craft.g/{name}', 'name': f'{folder}grid/{name}',
             'props': {'layoutGrids': grid['layoutGrids']}} for name, grid in theme_dict['grid'].items()]
    # By name, so that a second run with another brand colour updates the set instead of adding a copy.
    return {'ops': [{**op, 'ifExists': 'update'} for op in ops]}


def tokens(theme_dict, prefix=None, mode=None):
    """Flat token list for the linter: ref usable as {"$var": ref}, name, type, scopes, the value of ``mode`` and of every mode."""
    names, mode = _collections(theme_dict.get('prefix', '') if prefix is None else prefix), mode or theme_dict['modes'][0]
    prims = theme_dict['primitives']
    out = [{'ref': f'{names["Color"]}/{role}', 'name': role, 'type': 'COLOR', 'value': prims[prim], 'scopes': scopes(role), 'collection': names['Color'],
            'values': {m.capitalize(): prims[theme_dict['color'][m][role]] for m in theme_dict['modes']}}
           for role, prim in theme_dict['color'][mode].items()]
    out += [{'ref': f'{names["Dimension"]}/{name}', 'name': name, 'type': 'FLOAT', 'value': value, 'scopes': _dimension_scopes(name)}
            for group in ('space', 'size', 'radius') for name, value in theme_dict[group].items()]
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    for name, text in (('theme', 'print the full token set'), ('ops', 'print a design-ops document that creates it'),
                       ('check-contrast', 'print every proven colour pair, or the contrast of two colours')):
        sub = commands.add_parser(name, help=text)
        sub.add_argument('--brand', required=name != 'check-contrast')
        for option in ('surface', 'script', 'platform'):
            sub.add_argument(f'--{option}', choices=surfaces() if option == 'surface' else list(craft()['profiles'][option]),
                             default={'surface': 'product', 'script': 'latin', 'platform': 'web'}[option])
        sub.add_argument('--voice', default='plain', choices=VOICES, help='; '.join(f'{name}: {voice["about"]}' for name, voice in VOICES.items()))
        sub.add_argument('--exact-brand', action='store_true', help='keep the brand colour on buttons; their label turns dark where white cannot be read')
        sub.add_argument('--density', choices=[k for k in craft()['space']['density'] if k != 'basis'])
        sub.add_argument('--modes', default='light,dark')
        sub.add_argument('--single-mode', dest='modes', choices=('light', 'dark'), default=argparse.SUPPRESS, help='this colour mode only, for a file whose Figma plan allows one mode (Starter); the same option as in the kit and the patterns')
        sub.add_argument('--font', help='body family'), sub.add_argument('--heading-font')
        if name != 'check-contrast':
            sub.add_argument('--prefix', help='name before every collection and style (default: Kit and the surface; "" for none); the theme file remembers it')
        if name == 'check-contrast':
            sub.add_argument('colors', nargs='*', metavar='COLOR', help='foreground and background')
    args = parser.parse_args(argv)
    try:
        if args.command == 'check-contrast' and args.colors:
            if len(args.colors) != 2:
                parser.error('check-contrast takes exactly two colours')
            value = contrast(*args.colors)
            print(json.dumps({'ratio': math.floor(value * 100) / 100, 'text': value >= 4.5, 'largeText': value >= 3, 'ui': value >= 3}))
            return 0 if value >= 4.5 else 1
        if not args.brand:
            parser.error('--brand or two colours are required')
        fonts = {k: v for k, v in (('body', args.font), ('heading', args.heading_font or args.font)) if v} or None
        result = theme(args.brand, surface=args.surface, script=args.script, platform=args.platform,
                       modes=args.modes.split(','), fonts=fonts, density=args.density, prefix=getattr(args, 'prefix', None), voice=args.voice, exact_brand=args.exact_brand)
    except ValueError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2
    output = {'theme': lambda: result, 'ops': lambda: to_ops(result), 'check-contrast': lambda: check_contrast(result)}
    print(json.dumps(output[args.command](), ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
