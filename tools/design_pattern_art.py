"""Pictures for the screen patterns: thrown vessels drawn as SVG, so that a screen has real content without image files."""
from __future__ import annotations

import colorsys
import functools

import design_craft
from design_kit_core import row
from design_pattern_scenes import draw

# Height -> radius of the outline, from rim to foot, in a box 200 wide and 200 high.
SHAPES = {
    'jar': ((18, 33), (23, 34), (32, 47), (50, 71), (76, 88), (102, 92), (128, 87), (152, 69), (170, 48), (180, 42), (184, 42)),
    'bowl': ((62, 88), (78, 86), (104, 76), (130, 58), (150, 38), (158, 31), (172, 30), (176, 31)),
    'bottle': ((10, 17), (15, 13), (40, 12), (66, 15), (90, 34), (116, 58), (146, 62), (170, 50), (184, 40), (188, 39)),
    'cup': ((44, 56), (60, 56), (100, 54), (136, 49), (156, 42), (164, 34), (174, 33), (177, 33)),
    'vase': ((14, 36), (20, 30), (38, 24), (58, 34), (86, 52), (116, 56), (150, 44), (178, 32), (188, 34), (192, 34)),
    'pot': ((52, 46), (56, 48), (74, 66), (100, 78), (130, 76), (156, 60), (172, 46), (178, 45)),
    'tumbler': ((46, 47), (60, 47), (104, 45), (144, 41), (162, 36), (172, 33), (176, 33)),
    'rice': ((82, 76), (94, 75), (116, 68), (138, 52), (154, 34), (160, 27), (174, 28), (178, 29)),
}
OPEN = ('bowl', 'cup', 'tumbler', 'rice')
# Darker than any table, also the one at night: a shadow in the colour of the table by day would glow there.
SHADOW = '#14100C'
# Body glaze, second glaze or None, wall behind, table under it, and how the second glaze lies: dipped from above,
# poured over one side, or painted as rings.
GLAZES = {
    'celadon': ('#9DB9A6', '#C4D6C8', '#DDE3DC', '#C9D1C8', 'dip'), 'porcelain': ('#ECEAE4', None, '#C9CDCB', '#B3B8B6', None), 'tenmoku': ('#3A2A22', '#7A4526', '#D9D2C7', '#C2B8AA', 'dip'),
    'cobalt': ('#E9ECEC', '#36528F', '#CBD3DD', '#B4BFCC', 'rings'), 'ash': ('#B9AE97', '#8B8B73', '#E2DED4', '#CFC9BB', 'pour'), 'persimmon': ('#A6482A', '#C9713F', '#E4D8CE', '#D1C1B4', 'rings'),
    'oribe': ('#D8CFB8', '#3F6B4F', '#D6DAD0', '#C0C6BA', 'pour'), 'slate': ('#5C6970', '#87949A', '#D7DBDD', '#C1C7CA', 'dip'),
}


@functools.cache
def _brand_glaze(brand):
    """A glaze in the hue of the brand, muted as fired colours are; it ties the lead picture to the page."""
    lightness, chroma, hue = design_craft.rgb_to_oklch(design_craft.parse_color(brand))
    if chroma < .03:
        return GLAZES['porcelain'] if lightness > .3 else GLAZES['slate']
    tone = lambda light, most: design_craft.to_hex(design_craft.oklch_to_rgb(light, min(chroma, most), hue))
    return (tone(max(.42, min(.7, lightness)), .1), tone(.8, .06), tone(.9, .018), tone(.83, .024), 'dip')


def glaze_of(kit, name):
    return _brand_glaze(kit.theme['brand']) if name == 'brand' else GLAZES[name]


def _shade(color, factor):
    r, g, b = (int(color[at:at + 2], 16) / 255 for at in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb(h, min(1, max(0, l * factor)), s)
    return '#' + ''.join(f'{round(value * 255):02X}' for value in (r, g, b))


def _side(points, sign):
    """Smooth outline of one side (Catmull-Rom turned into beziers), without its first move."""
    dots = [(100 + sign * r, y) for y, r in points]
    parts = []
    for at in range(len(dots) - 1):
        before, a, b, after = dots[max(0, at - 1)], dots[at], dots[at + 1], dots[min(len(dots) - 1, at + 2)]
        parts.append(f'C {a[0] + (b[0] - before[0]) / 6:.1f} {a[1] + (b[1] - before[1]) / 6:.1f} {b[0] - (after[0] - a[0]) / 6:.1f} {b[1] - (after[1] - a[1]) / 6:.1f} {b[0]:.1f} {b[1]:.1f}')
    return parts


def _radius(points, y):
    for (y0, r0), (y1, r1) in zip(points, points[1:]):
        if y0 <= y <= y1:
            return r0 + (r1 - r0) * (y - y0) / (y1 - y0)
    return points[-1][1]


def _upper(points, edge):
    r = _radius(points, edge)
    return [row for row in points if row[0] < edge] + [(edge, r)], r


def _second(points, style, tilt, shape):
    """Marks of the second glaze."""
    top, foot = points[0], points[-1]
    tall = foot[0] - top[0]
    if style == 'rings':
        marks = []
        for share, width in (((.3, 3.2), (.36, 1.2), (.86, 1.6)) if shape not in OPEN else ((.16, 3), (.23, 1.2), (.7, 1.4))):
            y = top[0] + tall * share
            r = _radius(points, y) - .6
            marks.append(f'<path d="M {100 - r:.1f} {y:.1f} C {100 - r * .6:.1f} {y + r * tilt * 1.25:.1f} {100 + r * .6:.1f} {y + r * tilt * 1.25:.1f} {100 + r:.1f} {y:.1f}" fill="none" stroke="url(#g)" stroke-width="{width}"/>')
        return marks
    right, r = _upper(points, top[0] + tall * (.42 if style == 'dip' else .3))
    left, l = _upper(points, top[0] + tall * (.46 if style == 'dip' else .74))
    a, b = right[-1][0], left[-1][0]
    # One calm edge. A poured glaze runs across the piece and gathers in a single drop.
    if style == 'dip':
        edge = f'C {100 + r * .55:.1f} {a + r * tilt * 1.35:.1f} {100 - l * .45:.1f} {b + l * tilt * 1.35:.1f} {100 - l:.1f} {b:.1f}'
    else:
        x, y = 100 - l * .12, (a + b) / 2 + 8
        edge = (f'C {100 + r * .7:.1f} {a + 12:.1f} {x + 22:.1f} {y - 12:.1f} {x + 7:.1f} {y:.1f} C {x + 6:.1f} {y + 12:.1f} {x - 5:.1f} {y + 13:.1f} {x - 6:.1f} {y + 3:.1f} '
                f'C {x - 22:.1f} {y + 8:.1f} {100 - l * .7:.1f} {b + 5:.1f} {100 - l:.1f} {b:.1f}')
    # Wider than the piece; the outline cuts it, so that the two never part at the edge.
    return [f'<path d="M 0 0 L 200 0 L 200 {a:.1f} L {100 + r:.1f} {a:.1f} {edge} L 0 {b:.1f} Z" fill="url(#g)"/>']


@functools.cache
def vessel(shape, glaze, height):
    """SVG of one vessel standing on its shadow. The light comes from the upper left."""
    points, (body, second, *_, style) = SHAPES[shape], glaze
    top, foot = points[0], points[-1]
    tilt = .16 if shape in OPEN else .13
    right, left = _side(points, 1), _side(tuple(reversed(points)), -1)
    base = f'{100 + foot[1]:.1f} {foot[0]:.1f}'
    rounded = foot[0] + foot[1] * tilt * 1.3
    outline = f'M {100 + top[1]} {top[0]} {" ".join(right)} C {100 + foot[1]:.1f} {rounded:.1f} {100 - foot[1]:.1f} {rounded:.1f} {100 - foot[1]:.1f} {foot[0]:.1f} {" ".join(left)} Z'
    clay_top = points[-2][0] - 1
    clay = _radius(points, clay_top)
    # Shadows end inside the drawing; its edge would cut them.
    low = foot[0] + 4
    marks = [f'<ellipse cx="116" cy="{low:.1f}" rx="{min(82, max(foot[1] * 2.1, 70)):.1f}" ry="{min(199.5 - low, 15):.1f}" fill="url(#s)"/>', f'<ellipse cx="104" cy="{low - 1:.1f}" rx="{foot[1] * 1.22:.1f}" ry="{min(199 - low, 6.5):.1f}" fill="url(#s)"/>', f'<path d="{outline}" fill="url(#b)"/>']
    painted = style == 'rings'
    if second:
        marks.append(f'<g clip-path="url(#o)">{"".join(_second(points, style, tilt, shape))}</g>')
    if body != GLAZES['porcelain'][0]:
        marks.append(f'<path d="M {100 + clay:.1f} {clay_top} L {base} C {100 + foot[1]:.1f} {rounded:.1f} {100 - foot[1]:.1f} {rounded:.1f} {100 - foot[1]:.1f} {foot[0]:.1f} L {100 - clay:.1f} {clay_top} '
                     f'C {100 - clay:.1f} {clay_top + clay * tilt * 1.3:.1f} {100 + clay:.1f} {clay_top + clay * tilt * 1.3:.1f} {100 + clay:.1f} {clay_top} Z" fill="url(#c)"/>')
    marks.append(f'<path d="{outline}" fill="url(#d)"/>')
    # Where the window mirrors in the glaze.
    high = top[0] + (foot[0] - top[0]) * (.3 if shape not in ('bottle', 'vase') else .56)
    wide = _radius(points, high)
    marks.append(f'<ellipse cx="{100 - wide * .5:.1f}" cy="{high:.1f}" rx="{wide * .24:.1f}" ry="{(foot[0] - top[0]) * .14:.1f}" transform="rotate({14 if shape not in OPEN else -10} {100 - wide * .5:.1f} {high:.1f})" fill="url(#h)"/>')
    upper = body if painted or not second else second
    if shape == 'cup':
        # A round strap: dark below and inside, light where the window reaches it.
        clay_color, loop = body if painted else upper, 'M 151 74 C 188 66 194 120 147 124'
        marks[2:2] = [f'<path d="{loop}" fill="none" stroke="{_shade(clay_color, shade)}" stroke-width="{width}" stroke-linecap="round" transform="translate({dx} {dy})"/>' for shade, width, dx, dy in ((.5, 10, .6, 1), (.74, 8, 0, 0), (.95, 3, -.4, -2))]
    if shape == 'pot':
        lid = 'M 50 53 C 54 38 80 32 100 32 C 120 32 146 38 150 53 C 134 61 66 61 50 53 Z'
        marks += [f'<path d="{lid}" fill="url(#{"g" if second else "b"})"/>', f'<path d="{lid}" fill="url(#h)" opacity=".5"/>', f'<path d="M 50 53 C 66 61 134 61 150 53" fill="none" stroke="{_shade(upper, .5)}" stroke-width="1.6"/>',
                  f'<ellipse cx="100" cy="27" rx="10" ry="7.5" fill="url(#{"g" if second else "b"})"/>', f'<ellipse cx="100" cy="33.5" rx="6.5" ry="1.8" fill="{_shade(upper, .5)}"/>']
    else:
        marks += [f'<ellipse cx="100" cy="{top[0]}" rx="{top[1]}" ry="{top[1] * tilt:.1f}" fill="{_shade(upper, 1.14)}"/>', f'<ellipse cx="100" cy="{top[0] + .8}" rx="{top[1] - 2.4:.1f}" ry="{max(1, top[1] * tilt - 1.8):.1f}" fill="url(#i)"/>']

    def sweep(name, color):
        return (f'<linearGradient id="{name}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{_shade(color, .8)}"/><stop offset=".28" stop-color="{_shade(color, 1.08)}"/><stop offset=".55" stop-color="{color}"/>'
                f'<stop offset="1" stop-color="{_shade(color, .56)}"/></linearGradient>')
    shadow = SHADOW
    defs = (f'<clipPath id="o"><path d="{outline}"/></clipPath>' + sweep('b', body) + (sweep('g', second) if second else '') + sweep('c', '#A98C6E')
            + '<linearGradient id="d" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFFFFF" stop-opacity=".1"/><stop offset=".5" stop-color="#FFFFFF" stop-opacity="0"/><stop offset="1" stop-color="#14100C" stop-opacity=".3"/></linearGradient>'
            + '<radialGradient id="h"><stop offset="0" stop-color="#FFFFFF" stop-opacity=".34"/><stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/></radialGradient>'
            + f'<linearGradient id="i" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{_shade(upper, .42)}"/><stop offset="1" stop-color="{_shade(upper, .78)}"/></linearGradient>'
            + f'<radialGradient id="s"><stop offset="0" stop-color="{shadow}" stop-opacity=".46"/><stop offset=".5" stop-color="{shadow}" stop-opacity=".17"/><stop offset="1" stop-color="{shadow}" stop-opacity="0"/></radialGradient>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{height}" height="{height}" viewBox="0 0 200 200"><defs>{defs}</defs>{"".join(marks)}</svg>'


def _tones(wall, table):
    """Wall and table of a picture in both modes: a bright studio by day, the same room with the lights low at night."""
    out = {}
    for name, color, dark in (('wall', wall, .315), ('table', table, .255)):
        _, chroma, hue = design_craft.rgb_to_oklch(design_craft.parse_color(color))
        out[name] = (color, design_craft.to_hex(design_craft.oklch_to_rgb(dark, min(chroma, .02), hue)))
    return out


def scene(kit, glaze):
    """Wall and table as one gradient with a soft edge. Its colours are variables: at night the lights are low."""
    name, (_, _, wall, table, _) = glaze, glaze_of(kit, glaze)
    tones = _tones(wall, table)
    at_wall, at_table = (kit.role(f'art/{name}-{part}', *tones[part]) for part in ('wall', 'table'))
    return {'linear': [[at_wall, 0], [at_wall, .66], [at_table, .7], [at_table, 1]], 'angle': 180}


def wall(kit, glaze):
    """``(wall, table)`` as colour references, for a page part that continues the picture."""
    scene(kit, glaze)
    return kit.c(f'art/{glaze}-wall'), kit.c(f'art/{glaze}-table')


def group(kit, glaze, pots, w, h, gap=0, **props):
    """Several pieces on one table: ``(shape, glaze, share of the height)`` each. They shrink together when the width is short."""
    gap_px = kit.plain(gap)
    if isinstance(w, (int, float)):
        h_fit = (w * .96 - gap_px * (len(pots) - 1)) / sum(share for *_, share in pots)
    else:
        h_fit = h
    tall = min(h, h_fit)
    return row('Group', *(stand(kit, shape, name, round(tall * share)) for shape, name, share in pots), gap=gap, justify='center', align='end', w=w, h=h, padding=[0, 0, round(h * .13), 0], fill=scene(kit, glaze), **{'clipsContent': True, **props})


def paint(image, fit='FILL'):
    """``image`` is a name from the images of the content, or any paint."""
    return {'image': image, 'fit': fit} if isinstance(image, str) else image


def stand(kit, shape, glaze, size):
    return {'type': 'SVG', 'name': f'{glaze.capitalize()} {shape}', 'svg': vessel(shape, glaze_of(kit, glaze), size)}


def picture(kit, item, w, h, share=.8, floor=.14, **props):
    """A product picture: an image, a drawn scene, or a vessel on a table line that keeps its size when the frame grows."""
    if 'image' in item:
        return {'type': 'FRAME', 'name': item['name'], 'clipsContent': False, 'w': w, 'h': h, 'fill': paint(item['image']), **props, 'children': []}
    if 'scene' in item:
        ground, drawing = draw(item['scene'], h, kit.theme['brand'], w / h if isinstance(w, (int, float)) else 1.3)
        return row(item['name'], {'type': 'SVG', 'name': 'Scene', 'svg': drawing}, gap=0, justify='center', w=w, h=h, fill=ground, **{'clipsContent': True, **props})
    height = round(h * share)
    if isinstance(w, (int, float)):
        height = min(height, round(w * .92))
    return row(item['name'], stand(kit, item['shape'], item['glaze'], height), gap=0, justify='center', align='end', w=w, h=h, padding=[0, 0, kit.d(round(h * floor / 4) * 4), 0], fill=scene(kit, item['glaze']), **{'clipsContent': True, **props})


def component(kit, item, h, share=.8):
    """The same picture as a component, for the Picture property of cards and tiles. Each height has its own, so that the vessel fits."""
    kind = item.get('image') or item.get('scene') or f'{item["glaze"]}-{item["shape"]}'
    name = f'{kind}-{h}' if isinstance(kind, str) else f'{item["name"]}-{h}'
    # Drawn for the narrowest card it can stand in; the ground fills a wider one.
    made = picture(kit, item, round(h * 1.2), h, share)
    if 'scene' in item:
        made = {**picture(kit, item, round(h * .93), h), 'w': round(h * 1.2)}
    return kit.need_picture(name, made, f'{item["name"]}, {h}')


def blank(kit):
    """What a card shows until a picture is chosen."""
    return kit.need_picture('blank', row('Blank', kit.icon('image', 24, 'Muted', name='Sign'), gap=0, justify='center', size=[240, 160], fill=kit.c('fill/neutral'), clipsContent=True), 'Blank')
