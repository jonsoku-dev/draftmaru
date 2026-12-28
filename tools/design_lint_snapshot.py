"""Indexed read-only view of a design-look snapshot: paint order, backdrops, controls, cards and text metrics."""
from collections import defaultdict
from functools import partial
import json
import math
import re

import design_craft as dc

CONTAINERS = {'FRAME', 'COMPONENT', 'COMPONENT_SET', 'INSTANCE', 'SLOT', 'SECTION'}
FRAMES = CONTAINERS - {'COMPONENT_SET', 'SECTION'}
BOXES = FRAMES | {'RECTANGLE'}
PAINTED = BOXES | {'ELLIPSE', 'SECTION', 'PAGE'}
GLYPHS = {'VECTOR', 'BOOLEAN_OPERATION', 'LINE', 'STAR', 'POLYGON'}
KINDS = {'button': r'\b(?:button|btn|cta)\b|버튼|ボタン', 'input': r'\b(?:input|textfield|field|select|combobox|textarea)\b|입력|入力',
         'checkbox': r'\b(?:checkbox|radio|switch|toggle)\b|체크박스|라디오', 'tab': r'\b(?:tab|chip)\b|탭|칩'}
GROUP_WORDS = re.compile(r'\b(group|row|list|bar|container|wrapper|wrap|actions|area|section|set|stack|grid|buttons|tabs|fields|inputs|label|labels|그룹|목록)\b', re.I)
# The first page of every Figma file has this id.
FIRST_PAGE = '0:1'
CLICKS = {'ON_CLICK', 'ON_PRESS', 'MOUSE_DOWN', 'MOUSE_UP', 'ON_DRAG'}


def num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def plain(value):
    """Short number for messages and fixes."""
    return int(value) if float(value).is_integer() else round(float(value), 2)


def utf16(text):
    return len(text.encode('utf-16-le', 'surrogatepass')) // 2


def cut_text(text, start, end):
    """Part of a text between two Figma offsets, which count UTF-16 units: an emoji takes two."""
    return text.encode('utf-16-le', 'surrogatepass')[start * 2:None if end is None else end * 2].decode('utf-16-le', 'replace')


def over(top, alpha, below):
    return tuple(t * alpha + b * (1 - alpha) for t, b in zip(top, below))


def rgb(color):
    return tuple(min(1.0, max(0.0, float(color.get(k, 0)))) for k in 'rgb')


def solid_paint(color, opacity=1):
    r, g, b, _ = dc.parse_color(color)
    return {'type': 'SOLID', 'color': {'r': r, 'g': g, 'b': b}, **({'opacity': opacity} if opacity != 1 else {})}


def script_of(text):
    hangul = sum('가' <= c <= '힣' or 'ᄀ' <= c <= 'ᇿ' or '㄰' <= c <= '㆏' for c in text)
    kana = sum('぀' <= c <= 'ヿ' for c in text)
    han = sum('㐀' <= c <= '鿿' for c in text)
    letters = sum(c.isalpha() for c in text) or 1
    if hangul / letters >= .2:
        return 'ko'
    return 'ja' if (kana + han) / letters >= .2 else 'latin'


def text_em(text):
    """Estimated advance width in em. shortcut: averages instead of font metrics, replace when the bridge reports line boxes."""
    total = 0.0
    for c in text:
        if '가' <= c <= '힣':
            total += .92
        elif c >= '\u2e80':
            total += 1
        else:
            total += .28 if c in " .,:;'|!iljI" else .64 if c.isupper() else .56 if c.isdigit() else .52
    return total


def turned_corners(at, turn, left, top, width, height):
    """Corners of a part of a layer that stands at ``at`` and is turned counter-clockwise around it, as in Figma."""
    sine, cosine = {0: (0, 1), 90: (1, 0), 180: (0, -1), 270: (-1, 0)}.get(turn % 360) or (math.sin(math.radians(turn)), math.cos(math.radians(turn)))
    return [(at[0] + x * cosine + y * sine, at[1] - x * sine + y * cosine)
            for x, y in ((left, top), (left + width, top), (left + width, top + height), (left, top + height))]


def box_around(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def turned_box(*place):
    """The upright box around such a part."""
    return box_around(turned_corners(*place))


def shared_area(first, *others):
    """The area that convex shapes have in common, each given by its corners in the order of `turned_corners`."""
    for shape in others:
        for (a, b), (c, d) in zip(shape, [*shape[1:], shape[0]]):
            side = [(c - a) * (y - b) - (d - b) * (x - a) for x, y in first]
            kept = []
            for i, (x, y) in enumerate(first):
                p, q, (u, v) = side[i - 1], side[i], first[i - 1]
                if (p < 0) != (q < 0):
                    kept.append((u + (x - u) * p / (p - q), v + (y - v) * p / (p - q)))
                if q >= 0:
                    kept.append((x, y))
            first = kept
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(first, [*first[1:], *first[:1]]))) / 2


class Snapshot:
    """Indexed view of the flat node list. Paint order is tree order."""

    def __init__(self, nodes):
        self.nodes = [n for n in nodes if isinstance(n, dict) and isinstance(n.get('id'), str)]
        for n in self.nodes:
            if not isinstance(n.get('type'), str):
                raise ValueError(f"snapshot row {n['id']} has no type; save it with \"design_ops.py look --node\"")
        self.by_id = {n['id']: n for n in self.nodes}
        self.order = {n['id']: i for i, n in enumerate(self.nodes)}
        self.children = defaultdict(list)
        self.box, self.shown, self.alpha, self.clip, self.cut, self.screen, self.path = {}, {}, {}, {}, {}, {}, {}
        self.modes, self.blended = {}, {}
        self.at, self.turn = {}, {}  # the corner that a layer is turned around, and its rotation on the canvas
        pages = {FIRST_PAGE, *(n['id'] for n in self.nodes if n['type'] == 'PAGE')}
        self.grounded = {}  # whether everything that can lie under a layer is in the snapshot
        for n in self.nodes:
            i, parent = n['id'], self.by_id.get(n.get('parent'))
            p = parent['id'] if parent and self.order[parent['id']] < self.order[i] else None
            base = self.at[p] if p else (0, 0)
            at = n.get('abs') or {'x': base[0] + n.get('x', 0), 'y': base[1] + n.get('y', 0)}
            self.path[i] = (*self.path[p], p) if p else ()
            # Figma counts a rotation from the frame around, not from a group.
            frame = next((a for a in reversed(self.path[i]) if self.by_id[a]['type'] not in ('GROUP', 'BOOLEAN_OPERATION')), None)
            self.at[i], self.turn[i] = (at['x'], at['y']), (self.turn[frame] if frame else 0) + (n.get('rotation') or 0)
            self.box[i] = self.part(n, 0, 0, n.get('w', 0), n.get('h', 0))
            self.alpha[i] = n.get('opacity', 1) * (self.alpha[p] if p else 1)
            self.shown[i] = n.get('visible', True) is not False and self.alpha[i] > 0 and (self.shown[p] if p else True)
            self.clip[i] = ((*self.clip[p], p) if parent.get('clips') else self.clip[p]) if p else ()
            # What scrolls into view is not cut, neither by the scrolling frame nor by the screen around it.
            self.cut[i] = (() if parent.get('overflow') else (*self.cut[p], p) if parent.get('clips') else self.cut[p]) if p else ()
            self.modes[i] = {**(self.modes[p] if p else {}), **(n.get('modes') or {})}
            self.blended[i] = n.get('blendMode', 'NORMAL') not in ('NORMAL', 'PASS_THROUGH') or bool(p and self.blended[p])
            self.grounded[i] = self.grounded[p] if p else n['type'] == 'PAGE' or n.get('parent') in pages
            above = self.screen.get(p)
            self.screen[i] = above or (i if n['type'] in CONTAINERS - {'SECTION'} else None)
            if p:
                self.children[p].append(n)
        self.painted = [n for n in self.nodes if n['type'] in PAINTED and self.shown[n['id']] and not n.get('mask') and paints(n)]
        self.texts = [n for n in self.nodes if n['type'] == 'TEXT' and self.shown[n['id']] and n.get('text', {}).get('characters', '').strip()]
        self.text_ids = {n['id'] for n in self.texts}
        self.drawing, self.art, ink = {}, set(), {}  # layers made of shapes only; the shapes of a picture, which is larger than an icon or has more colours
        for n in reversed(self.nodes):
            kids = self.kids(n)
            ink[n['id']] = {json.dumps(p.get('color') or p.get('gradientStops')) for side in ('fills', 'strokes') for p in paints(n, side)}.union(*(ink[k['id']] for k in kids))
            self.drawing[n['id']] = n['type'] in GLYPHS or n['type'] in (FRAMES | {'GROUP'}) and bool(kids) and not paints(n) and all(self.drawing.get(k['id']) for k in kids)
        for n in self.nodes:
            if n.get('parent') in self.art and n['type'] != 'INSTANCE' or self.drawing[n['id']] and n['type'] in ('FRAME', 'GROUP') and not layout_of(n) and (max(n.get('w', 0), n.get('h', 0)) > 48 or len(ink[n['id']]) > 2):
                self.art.add(n['id'])
        self._sig = {}
        self._kind = {}

    def part(self, node, *place):
        """Where a part (left, top, width, height) of a layer is on the canvas."""
        return turned_box(self.at[node['id']], self.turn[node['id']], *place)

    def corners(self, node, *part):
        return turned_corners(self.at[node['id']], self.turn[node['id']], *(part or (0, 0, node.get('w', 0), node.get('h', 0))))

    def slanted(self, node):
        """Whether the box around this layer, or around one that cuts it, also covers corners where nothing is."""
        return any(self.turn[i] % 90 for i in (node['id'], *self.clip[node['id']]))

    def local(self, i, point):
        """A place on the canvas, seen from the first corner of a layer and along its sides."""
        (x, y), (a, b) = point, self.at[i]
        return turned_corners((0, 0), -self.turn[i], x - a, y - b, 0, 0)[0]

    def holds(self, i, point, slack=0):
        x, y = self.local(i, point)
        return -slack <= x <= self.by_id[i].get('w', 0) + slack and -slack <= y <= self.by_id[i].get('h', 0) + slack

    def shared(self, one, other):
        """The visible area that two layers have in common. Each is (node, corners)."""
        return shared_area(one[1], other[1], *(self.corners(self.by_id[i]) for i in {*self.clip[one[0]['id']], *self.clip[other[0]['id']]}))

    def visible_part(self, node, box):
        """The part of a box that its clipping ancestors leave, or None."""
        x, y, right, bottom = box[0], box[1], box[0] + box[2], box[1] + box[3]
        for i in self.clip[node['id']]:
            a, b, c, d = self.box[i]
            x, y, right, bottom = max(x, a), max(y, b), min(right, a + c), min(bottom, b + d)
        return (x, y, right - x, bottom - y) if right > x and bottom > y else None

    def kids(self, node):
        return [c for c in self.children[node['id']] if self.shown[c['id']]]

    def parent(self, node):
        return self.by_id.get(node.get('parent')) if self.path[node['id']] else None

    def under(self, node):
        stack = self.kids(node)[::-1]
        while stack:
            n = stack.pop()
            yield n
            stack.extend(self.kids(n)[::-1])

    def ancestors(self, node):
        return [self.by_id[i] for i in self.path[node['id']][::-1]]

    def inner(self, node):
        """Layer inside an instance: its craft belongs to the main component."""
        return node['id'].startswith('I') or any(a['type'] == 'INSTANCE' for a in self.ancestors(node))

    def in_component(self, node):
        return any(a['type'] in ('COMPONENT', 'COMPONENT_SET') for a in (node, *self.ancestors(node)))

    def settings(self, node):
        """Component properties as {name: text}: of an instance, and of a variant from its name ("State=Disabled, Size=Small")."""
        props = {key: value.get('value') if isinstance(value, dict) else value for key, value in ((node.get('component') or {}).get('props') or {}).items()}
        variant = (node.get('component') or {}).get('mainName') if node['type'] == 'INSTANCE' else node.get('name') if node['type'] == 'COMPONENT' else None
        parts = dict(part.split('=', 1) for part in re.split(r',\s*', variant or '') if '=' in part)
        return {re.sub(r'#-?\d+:-?\d+$', '', str(key)): str(value) for key, value in {**parts, **props}.items()}

    def signature(self, node):
        key = node['id']
        if key not in self._sig:
            self._sig[key] = (node['type'], *(self.signature(c) for c in self.kids(node)))
        return self._sig[key]

    def rows(self, node, *part):
        """Painted layers that sit under this one, or under a part of it."""
        shape = self.corners(node, *part)
        x, y, w, h = box_around(shape)
        limit, skip = self.order[node['id']], node['id']
        out = []
        for n in self.painted:
            if self.order[n['id']] >= limit:
                break
            a, b, c, d = self.box[n['id']]
            if a < x + w and x < a + c and b < y + h and y < b + d and skip not in self.path[n['id']]:
                if (self.turn[n['id']] % 90 or self.turn[skip] % 90) and shared_area(shape, self.corners(n)) <= 0:
                    continue
                out.append(n)
        return out

    def backdrop(self, point, layers):
        """Possible colours at a point, whether an image is among them and whether something opaque covers the page there.

        Images count as anything from black to white."""
        colors, image, covered = [(1.0, 1.0, 1.0)], False, False
        for n in layers:
            (x, y), w, h = self.local(n['id'], point), n.get('w', 0), n.get('h', 0)
            if not (0 <= x <= w and 0 <= y <= h) or w <= 0 or h <= 0:
                continue
            if n['type'] == 'ELLIPSE' and (x / w - .5) ** 2 + (y / h - .5) ** 2 > .25:
                continue
            if any(not self.holds(c, point) for c in self.clip[n['id']]):
                continue
            for paint in paints(n):
                tops, is_image = paint_colors(paint, x / w, y / h)
                if is_image:
                    image = True
                    covered = covered or tops[0][1] * self.alpha[n['id']] >= 1
                elif all(alpha * self.alpha[n['id']] >= 1 for _, alpha in tops):
                    image, covered = False, True
                colors = [over(rgb, alpha * self.alpha[n['id']], c) for c in colors for rgb, alpha in tops]
                if len(colors) > 4:
                    colors.sort(key=dc.luminance)
                    colors = [colors[0], colors[-1]]
        return colors, image, covered

    def surface(self, node):
        """Visible container: a fill that differs from what is behind it, or a full rounded outline."""
        if node['type'] not in BOXES:
            return False
        own = solid(node)
        if paints(node) and own is None:
            return True
        x, y, w, h = self.box[node['id']]
        if own is not None:
            behind, _, _ = self.backdrop((x + w / 2, y + h / 2), self.rows(node))
            if max(abs(p - q) for p, q in zip(own, behind[0])) > .008:
                return True
        return bool(paints(node, 'strokes')) and max(radii(node)) > 0

    def card(self, node):
        x, y, w, h = self.box[node['id']]
        return (node['type'] in FRAMES and w >= 120 and h >= 72 and max(radii(node)) >= 4 and not self.kind(node)
                and self.surface(node) and any(c['type'] == 'TEXT' for c in self.under(node)))

    def kind(self, node):
        """'button', 'input', 'checkbox', 'tab', 'hotspot' or None, from component and layer names or prototype clicks."""
        key = node['id']
        if key not in self._kind:
            self._kind[key] = self._find_kind(node)
        return self._kind[key]

    def _find_kind(self, node):
        if node['type'] not in FRAMES | {'COMPONENT_SET'}:
            return None
        component = node.get('component') or {}
        parent = self.parent(node)
        if parent and parent['type'] == 'COMPONENT_SET':
            component = {**component, 'setName': parent['name']}
        for name in (component.get('setName'), component.get('mainName'), node.get('name', '')):
            words = re.sub(r'([a-z])([A-Z])', r'\1 \2', name or '').replace('_', ' ').replace('-', ' ')
            if words and not GROUP_WORDS.search(words):
                for kind, pattern in KINDS.items():
                    if re.search(pattern, words, re.I):
                        return kind
        clicks = any((r.get('trigger') or {}).get('type') in CLICKS for r in node.get('reactions') or [])
        if clicks and self.box[node['id']][3] <= 96 and not self.card(node):
            return 'hotspot'
        return 'button' if self._looks_like_button(node) else None

    def _looks_like_button(self, node):
        texts = [n for n in self.under(node) if n['type'] == 'TEXT']
        if len(texts) != 1 or not paints(node) or max(radii(node)) <= 0:
            return False
        x, y, w, h = self.box[node['id']]
        a, _, c, _ = self.box[texts[0]['id']]
        return (28 <= h <= 72 and w <= 480 and len(texts[0]['text'].get('characters', '')) <= 24 and a - x >= 8 and x + w - a - c >= 8
                and abs((a - x) - (x + w - a - c)) <= 24)

    def controls(self):
        return [n for n in self.nodes if self.shown[n['id']] and self.kind(n) and n['type'] != 'COMPONENT_SET'
                and not any(self.kind(a) and a['type'] != 'COMPONENT_SET' for a in self.ancestors(n))]


def paints(node, field='fills'):
    value = node.get(field)
    return [p for p in value if isinstance(p, dict) and p.get('visible', True) is not False and p.get('opacity', 1) > 0] if isinstance(value, list) else []


def solid(node, field='fills'):
    """The single opaque-enough solid colour of a node, or None."""
    found = paints(node, field)
    return rgb(found[-1]['color']) if found and found[-1]['type'] == 'SOLID' and isinstance(found[-1].get('color'), dict) else None


def paint_colors(paint, u=.5, v=.5):
    """[(rgb, alpha)] a paint can show at (u, v), and whether that is a guess about an image."""
    opacity = paint.get('opacity', 1)
    if paint['type'] == 'SOLID':
        return [(rgb(paint.get('color') or {}), opacity)], False
    stops = paint.get('gradientStops') or []
    if stops:
        colors = [(s.get('position', 0), rgb(s['color']), s['color'].get('a', 1) * opacity) for s in sorted(stops, key=lambda s: s.get('position', 0))]
        matrix = paint.get('gradientTransform')
        if paint['type'] != 'GRADIENT_LINEAR' or not matrix:
            return [(rgb, a) for _, rgb, a in colors], False
        t = matrix[0][0] * u + matrix[0][1] * v + matrix[0][2]
        if t <= colors[0][0]:
            return [colors[0][1:]], False
        for (p0, c0, a0), (p1, c1, a1) in zip(colors, colors[1:]):
            if t <= p1:
                k = (t - p0) / (p1 - p0) if p1 > p0 else 1
                return [(tuple(m + (n - m) * k for m, n in zip(c0, c1)), a0 + (a1 - a0) * k)], False
        return [colors[-1][1:]], False
    return [((0.0, 0.0, 0.0), opacity), ((1.0, 1.0, 1.0), opacity)], True


def radii(node):
    value = node.get('radius', 0)
    return [float(v) if num(v) else 0.0 for v in value] if isinstance(value, list) and len(value) == 4 else [float(value) if num(value) else 0.0] * 4


def shadows(node):
    return [e for e in node.get('effects') or [] if e.get('type') == 'DROP_SHADOW' and e.get('visible', True) is not False]


def layout_of(node):
    layout = node.get('layout') or {}
    return layout if layout.get('mode') in ('HORIZONTAL', 'VERTICAL') else None


def segments(node):
    text = node['text']
    rows = text.get('segments') or [{'start': 0, 'end': utf16(text['characters']), **{k: v for k, v in text.items() if k not in ('characters', 'segments')}}]
    for raw in rows:
        style = (raw.get('fontName') or {}).get('style', '')
        weight = raw.get('fontWeight') or next((w for name, w in (('Thin', 100), ('Extra Light', 200), ('Light', 300), ('Medium', 500), ('Semi', 600),
                                                                 ('Extra', 800), ('Bold', 700), ('Black', 900)) if name.lower() in style.lower()), 400)
        size = raw.get('fontSize')
        yield {**raw, 'fontSize': size if num(size) and size > 0 else 16, 'fontWeight': weight,
               'fills': raw.get('fills') if raw.get('fills') is not None else node.get('fills') or [],
               'chars': cut_text(text['characters'], raw.get('start', 0), raw.get('end'))}


def line_px(seg):
    value = seg.get('lineHeight')
    if num(value):
        return value
    value = value or {'unit': 'AUTO'}
    if value.get('unit') == 'PIXELS':
        return value['value']
    return seg['fontSize'] * (value['value'] / 100 if value.get('unit') == 'PERCENT' else 1.2)


def track_em(seg):
    value = seg.get('letterSpacing') or 0
    if num(value):
        return value / seg['fontSize']
    return value.get('value', 0) / (100 if value.get('unit') == 'PERCENT' else seg['fontSize'])


def main_size(node):
    return max(s['fontSize'] for s in segments(node))


def variable_tokens(collections):
    """Token list from ``lists.variables`` of a design-look result.

    ``at`` gives the value where these modes ({collection id: mode id}) are set, and whether it is certain. As in Figma, an alias takes the mode
    that is set for its own collection, else the first one. Without that mode, a value that depends on it is not certain."""
    rows = {v['id']: (v, c) for c in collections for v in c['variables']}
    groups = {'ALL_FILLS': ('FRAME_FILL', 'SHAPE_FILL', 'TEXT_FILL'), 'ALL_SCOPES': ('FRAME_FILL', 'SHAPE_FILL', 'TEXT_FILL', 'STROKE_COLOR', 'GAP', 'CORNER_RADIUS')}

    def value_at(value, kind, modes, seen=()):
        if isinstance(value, dict) and value.get('id') in rows and value['id'] not in seen:
            variable, collection = rows[value['id']]
            names = {mode.get('id', mode['name']): mode['name'] for mode in collection['modes']}
            each = lambda name: value_at(variable['values'].get(name), kind, modes, (*seen, value['id']))
            if modes.get(collection['id']) in names:
                return each(names[modes[collection['id']]])
            found = [each(name) for name in names.values()]
            return found[0][0], found[0][1] and (not modes or len({one for one, _ in found}) < 2)
        if kind == 'COLOR' and isinstance(value, dict) and 'r' in value:
            value = dc.to_hex(rgb(value), value.get('a', 1))
        return value if isinstance(value, str) and kind == 'COLOR' or kind == 'FLOAT' and num(value) else None, True

    out = []
    for key, (variable, _) in rows.items():
        at = partial(value_at, {'id': key}, variable['type'])
        if (first := at({})[0]) is not None:
            scopes = [s for scope in variable.get('scopes', ()) for s in groups.get(scope, (scope,))]
            out.append({'ref': key, 'name': variable['name'], 'type': variable['type'], 'value': first, 'scopes': scopes, 'at': at})
    return out
