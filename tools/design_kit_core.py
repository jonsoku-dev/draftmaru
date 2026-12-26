"""Shared ground of the component kit and the screen patterns: tokens, icons, layer helpers and component sets.

A ``Kit`` collects design-ops. Families are built when something first uses them, so a document carries only what it needs.
Layers are plain dicts in the document format plus five private keys: ``_link`` (layer field -> component property),
``_values`` (component properties of an instance), ``_tone`` (colour of an icon), ``_as`` (a fixed name) and
``_at`` (the place among its neighbours that its name counts).
"""
from __future__ import annotations

import functools
import itertools
import json
import math
from pathlib import Path
import re

import design_craft
import design_kit_text
from design_ops_rules import LIMITS

DATA = Path(__file__).resolve().parents[1] / 'library' / 'design-ops' / 'kit'
LOCALES = {'latin': 'en', 'ko': 'ko', 'ja': 'ja'}
# Colour roles of an icon. An instance other than Default overrides the colour of the layer "Stroke" that every icon has, so the
# colour stays when the icon is swapped. No variable modes: a plan allows 1, 10 or 20 of them in a collection.
TONES = {'Default': 'icon/default', 'Muted': 'icon/muted', 'Accent': 'accent/text', 'Selected': 'selected/text', 'On accent': 'accent/on-fill', 'Inverse': 'text/inverse',
         'Disabled': 'text/disabled', 'Success': 'success/text', 'Warning': 'warning/text', 'Danger': 'danger/text', 'On danger': 'danger/on-fill', 'On selected': 'selected/on-solid', 'On check': 'check/on-fill', 'Band': 'inverse/ink', 'Band disabled': 'inverse/disabled-ink', 'On band': 'band/on-fill'}
FALLBACK = {'display/xl': 'display/lg', 'display/lg': 'display/md', 'display/md': 'heading/xl', 'metric/lg': 'heading/xl', 'metric/md': 'heading/lg',
            'metric/unit': 'heading/sm', 'heading/xl': 'heading/lg', 'body/lg': 'body/md', 'label/lg': 'label/md', 'label/sm': 'caption', 'heading/md': 'heading/sm'}
FAMILIES = {}
SHELF = 1720  # wider than any component set in the Components frame, so that it never grows over the screens beside it


def family(name, title, cell=160, group='Actions'):
    """Register a component family. The function returns nothing; it calls ``kit.variants`` or ``kit.component``."""
    def add(build):
        FAMILIES[name] = {'title': title, 'cell': cell, 'group': group, 'build': build, 'about': ' '.join(build.__doc__.split())}
        return build
    return add


@functools.cache
def data(name):
    return json.loads((DATA / f'{name}.json').read_text(encoding='utf-8'))


def slug(value):
    return re.sub(r'[^a-z0-9]+', '-', str(value).lower()).strip('-')


# Icons ------------------------------------------------------------------------------------------------

def _arc(cx, cy, r, start, end):
    """Bezier segments of a circular arc, in quarter turns at most."""
    count = max(1, math.ceil(abs(end - start) / 90))
    step = math.radians((end - start) / count)
    bend = 4 / 3 * math.tan(step / 4)
    at = math.radians(start)
    rows = [('M', cx + r * math.cos(at), cy + r * math.sin(at))]
    for _ in range(count):
        to = at + step
        rows.append(('C', cx + r * (math.cos(at) - bend * math.sin(at)), cy + r * (math.sin(at) + bend * math.cos(at)),
                     cx + r * (math.cos(to) + bend * math.sin(to)), cy + r * (math.sin(to) - bend * math.cos(to)), cx + r * math.cos(to), cy + r * math.sin(to)))
        at = to
    return rows


def _segments(command):
    kind, *raw = command.split()
    n = [float(value) for value in raw]
    if kind in 'lp':
        rows = [('M' if at == 0 else 'L', *n[at:at + 2]) for at in range(0, len(n), 2)]
        return rows + [('Z',)] if kind == 'p' else rows
    if kind == 'b':
        return [('M', *n[:2])] + [('C', *n[at:at + 6]) for at in range(2, len(n), 6)]
    if kind == 'c':
        return _arc(*n, 0, 360) + [('Z',)]
    if kind == 'a':
        return _arc(*n)
    x, y, w, h, r = n
    corners = [_arc(x + w - r, y + r, r, -90, 0), _arc(x + w - r, y + h - r, r, 0, 90), _arc(x + r, y + h - r, r, 90, 180), _arc(x + r, y + r, r, 180, 270)]
    return [row if at == 0 or row[0] != 'M' else ('L', *row[1:]) for at, row in enumerate(itertools.chain(*corners))] + [('Z',)]


def _bounds(rows):
    xs, ys, last = [], [], (0, 0)
    for row in rows:
        if row[0] == 'C':
            points = [last, *zip(row[1::2], row[2::2])]
            for step in range(1, 9):
                t = step / 8
                weights = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
                xs.append(sum(w * p[0] for w, p in zip(weights, points)))
                ys.append(sum(w * p[1] for w, p in zip(weights, points)))
        elif row[0] != 'Z':
            xs.append(row[1])
            ys.append(row[2])
        last = row[-2:] if len(row) > 2 else last
    return min(xs), min(ys), max(xs), max(ys)


@functools.cache
def outline(name):
    """``(path data moved to 0,0, x, y)`` of an icon on its 24 grid."""
    rows = [row for command in data('icons')['icons'][name] for row in _segments(command)]
    left, top, _, _ = _bounds(rows)
    parts = [' '.join([row[0], *(f'{round(value - (top if at % 2 else left), 3):g}' for at, value in enumerate(row[1:]))]) for row in rows]
    return ' '.join(parts), round(left, 3), round(top, 3)


# Layers -----------------------------------------------------------------------------------------------

def frame(name, *children, **props):
    return {'type': 'FRAME', 'name': name, 'clipsContent': False, **props, 'children': [child for child in children if child]}


def row(name, *children, gap=8, align='center', **props):
    return frame(name, *children, layout='row', gap=gap, align=align, **props)


def col(name, *children, gap=8, **props):
    return frame(name, *children, layout='column', gap=gap, **props)


class Kit:
    def __init__(self, brand='#2E6A57', surface='product', script='latin', *, prefix=None, fonts=None, density=None, locale=None, voice='plain', modes=('light', 'dark'), exact_brand=False):
        self.theme = design_craft.theme(brand, surface=surface, script=script, fonts=fonts, density=density, voice=voice, modes=modes, exact_brand=exact_brand, prefix=prefix)
        self.prefix = self.theme['prefix']
        self.surface, self.script, self.locale = surface, script, locale or LOCALES[script]
        self.words = data('text')[self.locale]
        self.size = 'Large' if surface == 'mobile' else 'Medium'
        self.library, self.icons, self.pictures, self.built, self.body = [], [], [], [], []
        self.axes, self.samples, self.aliases = {}, {}, {}
        self.tones = ({}, {})  # colour role -> icon strokes, on the page and in components
        # What a screen may set before it uses content components: the sign of the brand, the states of an order, the size of
        # product cards and how wide a message may grow.
        self.sign, self.statuses, self.card, self.chat = None, self.words['statuses'], 'Medium', 440
        # Icon and name of what people come back for: a bag in a shop, saved trips elsewhere.
        self.basket = ('bag', 'Bag')
        # Component layers and property defaults by path, for measuring instances before they exist.
        self.made, self.defaults, self.broken = {}, {}, {}

    # Token references --------------------------------------------------------------------------------

    @staticmethod
    def c(role):
        return {'$var': f'craft.c/{role}'}

    def d(self, name):
        """A dimension token; a plain number maps to the space scale when it is on it."""
        if isinstance(name, (int, float)):
            token = f'space/{name:g}'
            return {'$var': f'craft.d/{token}'} if token in self.theme['space'] else name
        return {'$var': f'craft.d/{name}'}

    def plain(self, value):
        return self.px(value['$var'][len('craft.d/'):]) if isinstance(value, dict) else value

    def px(self, name):
        return next(group[name] for group in (self.theme['space'], self.theme['size'], self.theme['radius']) if name in group)

    def curve(self, name, most):
        """A corner token, or a plain radius when a round theme would be too round for this shape."""
        return self.d(name) if self.px(name) <= most else most

    def style(self, name):
        while name not in self.theme['type']:
            name = FALLBACK[name]
        return name

    def line(self, name):
        return self.theme['type'][self.style(name)]['lineHeight']['value']

    # Layer helpers -----------------------------------------------------------------------------------

    def wide(self, text, style='body/md'):
        """Width of a text in pixels, rounded up."""
        return math.ceil(design_kit_text.width(text, self.theme['type'][self.style(style)], self.script))

    def fit(self, texts, style='body/md', extra=0):
        """Width of a cell that shows the longest of ``texts`` whole, also in a face that runs wider than the measured one."""
        widest = max(self.wide(text, style) for text in texts)
        return math.ceil(widest + max(10, widest * (.15 if self.script == 'ja' else .08))) + extra + 24

    def edge(self, margin, size):
        """Padding that puts the drawing of an icon button, not its invisible target, on a margin."""
        glyph = {'Small': 16, 'Medium': 20, 'Large': 24}[size]
        inside = (self.px({'Small': 'control/sm', 'Medium': 'control/md', 'Large': 'control/lg'}[size]) - glyph) / 2 + glyph / 8
        return max(0, round(margin - inside))

    def role(self, name, light, dark):
        """Declare a colour role outside the theme, for example the wall behind a picture, and return its reference."""
        for mode, value in (('light', light), ('dark', dark)):
            if mode not in self.theme['color']:
                continue
            self.theme['primitives'][f'{name}-{mode}'] = value
            self.theme['color'][mode][name] = f'{name}-{mode}'
        return self.c(name)

    def text(self, characters, style='body/md', color='text/primary', name=None, link=None, **props):
        layer = {'type': 'TEXT', 'name': name or str(characters)[:32] or 'Text', 'text': str(characters), 'textStyle': f'craft.t/{self.style(style)}', 'fill': self.c(color), **props}
        if link:
            layer['_link'] = {'characters': link}
        return layer

    def icon(self, glyph, size=20, tone='Default', link=None, show=None, **props):
        self.need_icon(glyph)
        layer = {'type': 'INSTANCE', 'name': props.pop('name', 'Icon'), 'component': f'icon/{glyph}', 'size': [size, size], **props}
        if tone != 'Default':
            layer['_tone'] = tone
        links = {field: key for field, key in (('mainComponent', link), ('visible', show)) if key}
        if links:
            layer['_link'] = links
        return layer

    def use(self, name, values=None, name_as=None, **axes):
        """Instance of a family; ``axes`` choose the variant, ``values`` set its properties."""
        self.need(name)
        options = self.axes[name]
        usual = lambda axis, choices: next((size for size in (self.size, 'Medium') if axis == 'Size' and size in choices), choices[0])
        chosen = {axis: axes.pop(axis, usual(axis, choices)) for axis, choices in options.items()}
        for axis, value in chosen.items():
            if value not in options[axis]:
                raise ValueError(f'{name} has no {axis} {value!r}; use one of {", ".join(options[axis])}')
        path = self.path(name, chosen)
        if path not in self.made:
            raise ValueError(f'{name} has no variant {", ".join(f"{axis}={value}" for axis, value in chosen.items())}')
        if values and self.aliases.get(name):
            other = self.aliases[name](**{slug(axis).replace('-', '_'): value for axis, value in chosen.items()})
            values = {other.get(title, title): value for title, value in values.items()}
        for value in (values or {}).values():
            if isinstance(value, str) and value.startswith('icon/'):
                self.need_icon(value[5:])
        return {'type': 'INSTANCE', 'name': name_as or FAMILIES[name]['title'], 'component': path, **axes,
                **({'_values': values} if values else {})}

    @staticmethod
    def path(name, chosen):
        return '/'.join(['kit', name, *map(slug, chosen.values())])

    def focus(self, filled=False, band=False):
        """Focus ring outside the shape; on a strong fill an inner gap keeps the ring apart from it. On a band the ring takes the colour of its text."""
        ring = {'stroke': {'color': self.c('band/on-fill' if band else 'border/focus'), 'width': 2, 'align': 'outside'}}
        if filled:
            ring['shadow'] = {'x': 0, 'y': 0, 'blur': 0, 'spread': 2, 'color': self.c('band/fill' if band else 'bg/surface'), 'inner': True}
            ring['clipsContent'] = True
        return ring

    def button(self, label, emphasis='Primary', size=None, icon=None, trailing=None, state='Default', **props):
        values = {'Label': label}
        for side, value in (('leading', icon), ('trailing', trailing)):
            if value:
                values.update({f'Show {side} icon': True, f'{side.capitalize()} icon': f'icon/{value}'})
        apart = {'Danger': 'button-danger', 'Inverse': 'button-inverse'}.get(emphasis)
        return self.use(apart or 'button', values, name_as=props.pop('name', label), Size=size or self.size, State=state, **({} if apart else {'Emphasis': emphasis}), **props)

    # Components --------------------------------------------------------------------------------------

    def need_icon(self, name):
        if name in self.icons:
            return
        path, x, y = outline(name)
        self.icons.append(name)
        self.library += self.keyed({'type': 'COMPONENT', '_as': f'icon/{name}', 'name': f'Icon/{name}', 'parent': 'kit.icons', 'size': [24, 24], 'fills': [], 'clipsContent': False,
                                    'description': f'{name.replace("-", " ").capitalize()}. 24 grid, 1.5 stroke. Recolour the layer Stroke.', 'children': [
            {'type': 'VECTOR', 'name': 'Stroke', 'x': x, 'y': y, 'vectorPaths': [{'windingRule': 'NONE', 'data': path}], 'fills': [], 'stroke': {'color': self.c(TONES['Default']), 'width': 1.5, 'align': 'center'},
             'strokeCap': 'ROUND', 'strokeJoin': 'ROUND', 'constraints': {'horizontal': 'SCALE', 'vertical': 'SCALE'}}]})

    def need_picture(self, name, layer, title):
        """A picture as a component of its own, so that a card can take it through its Picture property."""
        path = f'picture/{name}'
        if path not in self.pictures:
            self.pictures.append(path)
            self.made[path] = layer
            self.library += self.keyed({**layer, 'type': 'COMPONENT', '_as': path, 'name': f'Picture/{title}', 'parent': 'kit.pictures', 'description': f'{title}. Swap it in the Picture property of a card.'})
        return path

    def need(self, name):
        if name not in FAMILIES:
            raise ValueError(f'Unknown family {name!r}; use one of {", ".join(FAMILIES)}')
        if name not in self.built:
            self.built.append(name)
            FAMILIES[name]['build'](self)

    def component(self, name, props, make):
        """One component without variants."""
        self.axes[name] = {}
        self._default(name, props)
        self._add(name, {}, make(), links := {})
        self._properties(name, props, links)

    def variants(self, name, axes, props, make, columns=None, sample=None, only=None, alias=None):
        """A set with the combinations of ``axes`` that ``only`` lets through.

        ``sample`` gives the property values a variant shows in the documentation. All variants share the default of a property,
        so a variant with a text of its own has its own property; ``alias`` maps the common name to it for ``use``.
        """
        if both := set(axes) & {title for title, *_ in props}:
            raise ValueError(f'{name}: {sorted(both)} cannot be an axis and a property; Figma keeps one name for one property')
        self.samples[name], self.aliases[name] = sample, alias
        self.axes[name] = {axis: list(values) for axis, values in axes.items()}
        self._default(name, props)
        links, made = {}, []
        for values in itertools.product(*axes.values()):
            chosen = dict(zip(axes, values))
            if only and not only(**{slug(axis).replace('-', '_'): value for axis, value in chosen.items()}):
                continue
            self._add(name, chosen, make(**{slug(axis).replace('-', '_'): value for axis, value in chosen.items()}), links)
            made.append(self.path(name, chosen))
        meta = FAMILIES[name]
        self.library.append({'op': 'variants', 'targets': made, 'as': f'kit/{name}', 'key': self.key(f'kit/{name}'), 'parent': f'kit.home/{name}',
                             'grid': {'columns': columns or len(list(axes.values())[-1]), 'gap': 24, 'padding': 24},
                             'props': {'name': meta['title'], 'description': meta['about'], 'fill': self.c('bg/surface'), 'stroke': {'color': self.c('border/subtle'), 'width': 1},
                                       'radius': self.d('radius/card'), 'clipsContent': False}})
        self._properties(name, props, links)

    def _default(self, name, props):
        self.defaults[name], self.broken[name] = {title: default for title, _, default in props}, {}

    def _add(self, name, chosen, layer, links):
        path = self.path(name, chosen)
        self.made[path], self.defaults[path], self.broken[path] = layer, self.defaults[name], self.broken[name]
        design_kit_text.settle(layer, design_kit_text.natural(layer, self), self)
        layer = {**layer, 'type': 'COMPONENT', '_as': self.path(name, chosen), 'parent': f'kit.home/{name}',
                 'name': ', '.join(f'{axis}={value}' for axis, value in chosen.items()) or FAMILIES[name]['title']}
        if 'fill' not in layer:
            layer['fills'] = []
        if not chosen:
            layer['description'] = FAMILIES[name]['about']
        self.library += self.keyed(layer, links)

    def _properties(self, name, props, links):
        for title, kind, default in props:
            if title not in links:
                raise ValueError(f'{name}: no layer uses the property {title!r}')
            default = self._shared(self._driven(name, {row['target'] for row in links[title]}), kind, default)
            if kind == 'TEXT':
                self.broken[name][title] = default
            self.library.append({'op': 'prop-add', 'target': f'kit/{name}', 'name': title, 'type': kind, 'default': default, 'ifExists': 'update', 'apply': links.pop(title)})
        if links:
            raise ValueError(f'{name}: undeclared properties {sorted(links)}')

    def _driven(self, name, targets):
        """The layers of a component that a property drives."""
        queue = [item for item in self.library if str(item.get('as', '')).startswith(f'kit/{name}')]
        for layer in queue:
            queue += layer.get('children', [])
        return [layer for layer in queue if layer.get('as') in targets]

    def _shared(self, layers, kind, default):
        """The default that a property gives to every layer it drives: a text keeps the line breaks of the first layer that needs them."""
        if kind == 'TEXT':
            default = next((layer['text'] for layer in layers if '\n' in layer['text']), default)
        for layer in layers if kind in ('TEXT', 'BOOLEAN') else ():
            layer['text' if kind == 'TEXT' else 'visible'] = default
        return default

    # Output ------------------------------------------------------------------------------------------

    def key(self, name):
        return f'{self.prefix or "kit"}:{name}'

    def keyed(self, layer, links=None):
        """Name every layer, so that a second run updates it, and split off the instance values that follow it."""
        later, tones = [], self.tones[layer['type'] == 'COMPONENT']

        def walk(node, name):
            node = dict(node)
            node['as'] = name
            node['key'] = self.key(name)
            for field, title in node.pop('_link', {}).items():
                (links if links is not None else {}).setdefault(title, []).append({'target': name, 'field': field})
            if values := node.pop('_values', None):
                later.append({'op': 'instance-props', 'target': name, 'values': values})
            if tone := node.pop('_tone', None):
                tones.setdefault(TONES[tone], []).append(f'{name}/Stroke')
            node.pop('_as', None)
            node.pop('_at', None)
            # A size bound by itself loses HUG, FILL or the other side, so a least and a greatest size carry the token instead.
            filled = {side for child in node.get('children', []) for side in ('w', 'h') if child.get(side) == 'fill'}
            if node.get('layout') and node['type'] != 'INSTANCE' and 'h' not in filled:
                if isinstance(node.get('h'), dict):
                    node['minHeight'] = node['maxHeight'] = node.pop('h')
                elif not filled and all(isinstance(item, dict) for item in node.get('size', [0])):
                    (node['minWidth'], node['minHeight']) = (node['maxWidth'], node['maxHeight']) = node.pop('size')
            # shortcut: what is left, above all instances, gets the token's value and not a binding; bind it once the bridge keeps the other side.
            for side in {'w', 'h', 'size'} & node.keys():
                node[side] = [self.plain(item) for item in node[side]] if side == 'size' else self.plain(node[side])
            if 'children' in node:
                node['children'] = [walk(child, child.get('_as') or f'{name}/{child.get("_at", at)}{child["type"][:2].lower()}') for at, child in enumerate(node['children'])]
            return node

        root = walk(layer, layer['_as'])
        return [root, *later]

    def add(self, layer):
        """Put a finished screen or sheet on the page. Its width is known, so lines can end between words."""
        design_kit_text.settle(layer, design_kit_text.natural(layer, self), self)
        self.body += self.keyed(layer)

    def home(self, **place):
        """The one frame of a file that holds its component sets, icons and pictures; every document adds to it."""
        def group(name):
            meta = FAMILIES[name]
            # Named after its family and not after its place, so that a document with other components leaves this one alone.
            return {**col(meta['title'], self.text(meta['title'], 'heading/sm'), {**col('Source', gap=self.d(16)), '_as': f'kit.home/{name}'}, gap=self.d(12)), '_as': f'kit.library/{name}'}
        pictures = {**row('Pictures', gap=[self.d(24), self.d(24)], w=1280, layoutWrap='WRAP', align='start'), '_as': 'kit.pictures'} if self.pictures else None
        return {**col('Components', self.text('Components', 'heading/lg'), {**row('Icons', gap=[self.d(16), self.d(16)], w=960, layoutWrap='WRAP'), '_as': 'kit.icons'}, pictures, *map(group, self.built),
                      gap=self.d(40), padding=self.d(40), fill=self.c('bg/canvas'), minWidth=SHELF), '_as': 'kit.library', **place}

    def tokens(self):
        return design_craft.to_ops(self.theme)['ops']

    def recolour(self, tones):
        most = LIMITS['maxTargetsPerOp']
        return [{'op': 'set', 'targets': targets[at:at + most], 'props': {'strokes': [{'type': 'SOLID', 'color': self.c(role)}]}} for role, targets in tones.items() for at in range(0, len(targets), most)]

    def document(self, home, views):
        """The whole design-ops document. ``home`` holds the frames named ``kit.icons`` and ``kit.home/<family>``.

        Only ``views`` are rendered and read back: the component sheet is stock, and would take the place of what is new.
        """
        page, components = self.tones
        ops = [*self.tokens(), *self.keyed(home), *self.library, *self.recolour(components), *self.body, *self.recolour(page)]
        if operations(ops) > LIMITS['maxOps']:
            whole, ops = len(ops), without_unused_tokens(ops)
            self.theme['notes'].append(f'left out {whole - len(ops)} variables and styles that nothing here uses, to stay within {LIMITS["maxOps"]} operations; "design_craft.py ops" adds them')
            if (count := operations(ops)) > LIMITS['maxOps']:
                raise ValueError(f'the document has {count} operations and a batch takes {LIMITS["maxOps"]}; give the content fewer rows, or build the light and the dark screen one after the other')
        return {'ops': ops, 'render': list(views), 'inspect': list(views)}


def operations(ops):
    """Number of operations once nested children stand on their own."""
    return sum(1 + operations(op.get('children', ())) for op in ops)


def without_unused_tokens(ops):
    """The operations without the variables and styles that no layer needs, directly or through another one."""
    tokens = {op['as']: op for op in ops if op.get('op') in ('variable-create', 'style-create')}
    needed = set()

    def look(value):
        if isinstance(value, dict):
            for item in value.values():
                look(item)
        elif isinstance(value, list):
            for item in value:
                look(item)
        elif isinstance(value, str) and value in tokens and value not in needed:
            needed.add(value)
            look({key: item for key, item in tokens[value].items() if key != 'as'})

    look([op for op in ops if op.get('as') not in tokens])
    return [op for op in ops if op.get('as') not in tokens or op['as'] in needed]
