"""Drawn pictures for content that is not pottery: landscapes for travel, sheets and boards for software.

A landscape is three times as wide as it is high with its subject in the middle, so a frame of any width crops it well. A window
of a product cannot be cropped: it is drawn anew for each shape of frame.
"""
from __future__ import annotations

import functools
import math

import design_craft

W, H = 600, 200
# Sky from top to horizon, then the layers from far to near.
SCENES = {
    'coast': {'sky': ('#A9C6D6', '#F1E4D3'), 'sun': (330, 92, 15, '#FFF4DC'), 'sea': ('#6F9FB0', '#2F6478', 112), 'hills': (('#8AA79F', 104, 14, 210, 3.6), ('#3F5F57', 186, 26, 170, 1.2))},
    'mountain': {'sky': ('#B9CCDD', '#EDE9E4'), 'peaks': (('#8FA3B5', 128, 78, 96), ('#5D7488', 150, 62, 128)), 'hills': (('#3E5A52', 164, 12, 190, .5), ('#263E39', 186, 14, 150, 2.2))},
    'lake': {'sky': ('#D8B8A6', '#F3DFC6'), 'sun': (276, 84, 12, '#FFF1D2'), 'peaks': (('#A08A92', 116, 46, 118),), 'sea': ('#C9A89A', '#6B6A7C', 116), 'hills': (('#3B4350', 194, 16, 230, .9),)},
    'forest': {'sky': ('#C7D3C2', '#EEF0E2'), 'hills': (('#9DB39A', 104, 14, 170, .2), ('#6A8B70', 128, 16, 150, 1.9)), 'trees': (('#3F6250', 168, 46, 22), ('#23423A', 202, 62, 31))},
    'desert': {'sky': ('#E9C9A8', '#F8E8D2'), 'sun': (352, 60, 13, '#FFF6E4'), 'hills': (('#D9A06F', 116, 20, 260, .6), ('#BC7648', 148, 26, 210, 2.4), ('#8A4B31', 186, 22, 260, 4.4))},
    'island': {'sky': ('#8FC7CF', '#E4F1E9'), 'sun': (244, 58, 12, '#FFFBEA'), 'sea': ('#59AEB4', '#1F7480', 118), 'isle': ('#3E6B55', 118, 96, 44), 'hills': (('#E9D7B4', 194, 10, 260, 1.1),)},
    'city': {'sky': ('#4A5273', '#D9A38F'), 'sun': (308, 116, 17, '#FCE3C0'), 'towers': (('#6B6480', 150, 74, 26), ('#363A55', 184, 92, 34))},
    'snow': {'sky': ('#BFD0E2', '#F2F3F6'), 'peaks': (('#A9BBD0', 120, 60, 110),), 'hills': (('#DDE6F0', 136, 16, 220, 1.4), ('#F7F9FC', 172, 18, 260, 3.1)), 'trees': (('#43576B', 158, 26, 58),)},
    'report': {'sheet': 'report'}, 'board': {'sheet': 'board'}, 'funnel': {'sheet': 'funnel'}, 'calendar': {'sheet': 'calendar'}, 'ledger': {'sheet': 'ledger'}, 'map': {'sheet': 'map'}, 'chat': {'sheet': 'chat'}, 'form': {'sheet': 'form'},
}


def _hill(color, y, high, length, phase):
    points = [(x, y - high * (.6 * math.sin(x / length * 2 * math.pi + phase) + .4 * math.sin(x / length * 3.7 + phase * 2))) for x in range(0, W + 1, 12)]
    return f'<path d="M 0 {H} L {" L ".join(f"{x} {value:.1f}" for x, value in points)} L {W} {H} Z" fill="{color}"/>'


def _peaks(color, y, high, wide):
    points, x, at = [(0, y)], -wide * .3, 0
    while x < W:
        tall = high * (1, .62, .86, .5)[at % 4]
        points += [(x + wide * .5, y - tall), (x + wide * .62, y - tall * .78), (x + wide, y - high * .12)]
        x, at = x + wide * .92, at + 1
    return f'<path d="M 0 {H} L {" L ".join(f"{max(0, px):.1f} {py:.1f}" for px, py in points)} L {W} {H} Z" fill="{color}"/>'


def _trees(color, y, high, apart):
    out = []
    for at in range(W // apart + 2):
        tall = high * (.72 + .28 * math.sin(at * 2.4))
        x = at * apart + 6 * math.sin(at * 5.1)
        half = tall * .26
        out.append(f'M {x:.1f} {y - tall:.1f} L {x + half:.1f} {y - tall * .4:.1f} L {x + half * .6:.1f} {y - tall * .42:.1f} L {x + half * 1.3:.1f} {y:.1f} L {x - half * 1.3:.1f} {y:.1f} L {x - half * .6:.1f} {y - tall * .42:.1f} L {x - half:.1f} {y - tall * .4:.1f} Z')
    return f'<path d="{" ".join(out)}" fill="{color}"/>' + (f'<rect y="{y - 1}" width="{W}" height="{H - y + 1}" fill="{color}"/>' if y < H else '')


def _towers(color, y, high, wide):
    boxes = []
    for at in range(W // wide + 1):
        tall = high * (.45 + .55 * abs(math.sin(at * 1.7 + high)))
        boxes.append(f'<rect x="{at * wide}" y="{y - tall:.1f}" width="{wide * (.96 if at % 3 else .7):.1f}" height="{H - y + tall:.1f}"/>')
    return f'<g fill="{color}">{"".join(boxes)}</g>'


def _landscape(spec):
    top, low = spec['sky']
    parts = [f'<rect width="{W}" height="{H}" fill="url(#sky)"/>']
    defs = f'<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/><stop offset=".62" stop-color="{low}"/></linearGradient>'
    if 'sun' in spec:
        x, y, r, color = spec['sun']
        defs += f'<radialGradient id="glow"><stop offset="0" stop-color="{color}" stop-opacity=".7"/><stop offset="1" stop-color="{color}" stop-opacity="0"/></radialGradient>'
        parts += [f'<circle cx="{x}" cy="{y}" r="{r * 4}" fill="url(#glow)"/>', f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}"/>']
    parts += [_peaks(*row) for row in spec.get('peaks', ())]
    parts += [_towers(*row) for row in spec.get('towers', ())]
    hills = list(spec.get('hills', ()))
    if 'sea' in spec:
        near, far, y = spec['sea']
        defs += f'<linearGradient id="sea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{near}"/><stop offset="1" stop-color="{far}"/></linearGradient>'
        if len(hills) > 1:
            parts.append(_hill(*hills.pop(0)))
        if 'isle' in spec:
            color, base, half, tall = spec['isle']
            parts.append(f'<path d="M {300 - half} {base} C {300 - half * .5:.0f} {base - tall * .5:.0f} {300 - half * .3:.0f} {base - tall} 300 {base - tall} C {300 + half * .4:.0f} {base - tall} {300 + half * .5:.0f} {base - tall * .3:.0f} {300 + half} {base} Z" fill="{color}"/>')
        parts.append(f'<rect y="{y}" width="{W}" height="{H - y}" fill="url(#sea)"/>')
        x = spec['sun'][0]
        # The light on the water gets wider towards the viewer.
        parts += [f'<rect x="{x - wide / 2 + shift}" y="{y + 5 + at * 8}" width="{wide}" height="1.6" rx=".8" fill="{spec["sun"][3]}" opacity="{.6 - at * .07:.2f}"/>' for at, (wide, shift) in enumerate(((26, 0), (38, 3), (30, -5), (52, 2), (40, 6), (62, -3)))]
    parts += [_hill(*row) for row in hills] + [_trees(*row) for row in spec.get('trees', ())]
    return low, defs, parts


def _sheet(kind, brand, aspect):
    """A window of the product on a ground in a tint of the brand, whole in a frame of any shape: 12 % of air on every side."""
    _, chroma, hue = design_craft.rgb_to_oklch(design_craft.parse_color(brand))
    tone = lambda light, most: design_craft.to_hex(design_craft.oklch_to_rgb(light, min(chroma, most), hue))
    ground, strong, soft, pale = tone(.9, .04), tone(.52, .14), tone(.76, .08), tone(.945, .02)
    ink, mid, faint, line = tone(.32, .03), tone(.62, .02), tone(.8, .012), tone(.91, .008)
    wide = max(120, H * aspect)
    h, w = H * .76, min(wide * .76, H * .76 * 1.7)
    x, y = (wide - w) / 2, (H - h) / 2
    box = lambda left, top, wide, high, fill, r=2: f'<rect x="{left:.1f}" y="{top:.1f}" width="{wide:.1f}" height="{high:.1f}" rx="{r}" fill="{fill}"/>'
    pad = 14
    left, top, room, deep = x + pad, y + pad + 26, w - 2 * pad, h - 2 * pad - 26
    parts = [f'<rect x="{x:.1f}" y="{y + 5:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" fill="{tone(.5, .06)}" opacity=".16"/>', f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" fill="#FFFFFF" stroke="{tone(.82, .03)}" stroke-width="1"/>',
             box(left, y + pad, min(56, room * .5), 6, ink, 3), box(left, y + pad + 11, min(84, room * .75), 4, faint)]
    if kind == 'report':
        step = room / 7
        parts += [box(left + at * step, top + deep * (1 - tall), step * .64, deep * tall, strong if at == 5 else soft) for at, tall in enumerate((.42, .58, .52, .73, .65, 1, .82))]
    elif kind == 'board':
        count = 3 if room > 130 else 2
        step = (room + 6) / count
        for at, cards in enumerate(((26, 34), (34, 26), (26, 26))[:count]):
            at_top = top
            parts.append(box(left + at * step, top, step - 6, deep, pale, 4))
            for card, high in enumerate(cards):
                parts += [box(left + at * step + 4, at_top + 4, step - 14, high, '#FFFFFF', 3), box(left + at * step + 8, at_top + 10, step * .5, 4, strong if (at, card) == (1, 0) else mid), box(left + at * step + 8, at_top + 18, step * .32, 3, line)]
                at_top += high + 4
    elif kind == 'funnel':
        parts += [box(left + room * (1 - share) / 2, top + at * deep / 4, room * share, deep / 4 - 5, tone(.52 + at * .09, .14), 3) for at, share in enumerate((1, .75, .54, .33))]
    elif kind == 'calendar':
        count = 7 if room > 130 else 5
        across, down = room / count, deep / 4
        parts += [box(left + column * across, top + line_ * down, across - 4, down - 4, strong if (line_, column) == (1, 3) else soft if (line_ * 7 + column) % 5 == 2 else pale, 3) for line_ in range(4) for column in range(count)]
    elif kind == 'ledger':
        down = deep / 5
        for at in range(5):
            high = top + at * down
            parts += [box(left, high + 2, 10, 10, strong if at == 1 else pale, 3), box(left + 16, high + 5, room * (.34 + .1 * (at * 2 % 3)), 4, mid), box(left + room - 24, high + 5, 24, 4, ink), *([box(left, high + down - 4, room, .8, line, 0)] if at < 4 else [])]
    elif kind == 'map':
        parts += [box(left, top, room, deep, pale, 4), f'<path d="M {left:.1f} {top + deep * .62:.1f} C {left + room * .3:.1f} {top + deep * .3:.1f} {left + room * .5:.1f} {top + deep * .85:.1f} {left + room:.1f} {top + deep * .3:.1f}" fill="none" stroke="#FFFFFF" stroke-width="8"/>',
                  f'<path d="M {left + room * .35:.1f} {top:.1f} L {left + room * .52:.1f} {top + deep:.1f}" stroke="#FFFFFF" stroke-width="5"/>']
        parts += [f'<circle cx="{left + room * px:.1f}" cy="{top + deep * py:.1f}" r="{r}" fill="{strong}"/><circle cx="{left + room * px:.1f}" cy="{top + deep * py:.1f}" r="{r * .4:.1f}" fill="#FFFFFF"/>' for px, py, r in ((.22, .3, 6), (.64, .56, 9), (.84, .24, 5))]
    elif kind == 'chat':
        parts += [box(left if at % 2 == 0 else left + room * (1 - share), top + at * deep / 4, room * share, deep / 4 - 6, strong if at % 2 else pale, 8) for at, share in enumerate((.62, .5, .76, .4))]
    else:
        down = deep / 3
        for at in range(3):
            parts += [box(left, top + at * down, 36, 4, mid), f'<rect x="{left:.1f}" y="{top + 8 + at * down:.1f}" width="{room:.1f}" height="{down - 16:.1f}" rx="4" fill="#FFFFFF" stroke="{strong if at == 1 else line}" stroke-width="{1.6 if at == 1 else 1}"/>', box(left + 7, top + 6 + at * down + down / 2 - 8, room * (.42 - at * .08), 4, faint)]
    return ground, '', parts, wide


@functools.cache
def _drawing(name, brand, aspect):
    if name not in SCENES:
        raise ValueError(f'Unknown scene {name!r}; use one of {", ".join(SCENES)}')
    spec = SCENES[name]
    return _sheet(spec['sheet'], brand, aspect) if 'sheet' in spec else (*_landscape(spec), W)


def draw(name, height, brand, aspect=1.3):
    """``(ground colour, SVG)`` for a frame ``aspect`` times as wide as it is high. The ground continues the picture where the frame is wider still."""
    ground, defs, parts, wide = _drawing(name, brand, round(aspect, 2))
    return ground, f'<svg xmlns="http://www.w3.org/2000/svg" width="{round(height * wide / H)}" height="{height}" viewBox="0 0 {wide:g} {H}"><defs>{defs}</defs>{"".join(parts)}</svg>'
