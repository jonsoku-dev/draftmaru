"""Draw the expanded layers of a design-ops document as HTML with the auto-layout rules mapped to flex and grid."""
from __future__ import annotations

import base64
import hashlib
import html
import json
import math
import re
from xml.etree import ElementTree

from design_preview_model import FLOW, SIDES

NOTICE = 'Approximate preview drawn by a browser. It is not a Figma render and not evidence of what Figma shows.'
WEIGHTS = (('thin', 100), ('extra light', 200), ('extralight', 200), ('light', 300), ('regular', 400), ('medium', 500), ('semi', 600), ('demi', 600),
           ('extra bold', 800), ('extrabold', 800), ('black', 900), ('heavy', 900), ('bold', 700))
# Han characters differ between Korean, Japanese and Chinese faces, so the fallback follows the script of the family.
LOCAL = {'ja': ('"Hiragino Sans", "Yu Gothic", ', '"Hiragino Mincho ProN", "Yu Mincho", '), 'ko': ('"Apple SD Gothic Neo", "Malgun Gothic", ', '"AppleMyungjo", "Batang", '), 'zh': ('"PingFang SC", "Microsoft YaHei", ', '"Songti SC", "SimSun", ')}
LATIN = ('-apple-system, "SF Pro Text", "Segoe UI", ', '"Charter", "Georgia", ')
MONO = 'ui-monospace, "SF Mono", "Menlo", "Consolas", monospace'
JUSTIFY = {'MIN': 'flex-start', 'CENTER': 'center', 'MAX': 'flex-end', 'SPACE_BETWEEN': 'space-between', 'SPACE_EVENLY': 'space-evenly',
           'SPACE_AROUND': 'space-around', 'BASELINE': 'baseline'}
BLEND = {'PASS_THROUGH': None, 'NORMAL': None, 'LINEAR_BURN': 'color-burn', 'LINEAR_DODGE': 'plus-lighter'}
CASES = {'UPPER': 'text-transform:uppercase', 'LOWER': 'text-transform:lowercase', 'TITLE': 'text-transform:capitalize',
         'SMALL_CAPS': 'font-variant-caps:small-caps', 'SMALL_CAPS_FORCED': 'font-variant-caps:all-small-caps'}
SHAPES = ('VECTOR', 'STAR', 'POLYGON', 'LINE')


def px(value):
    return f'{round(float(value), 3):g}px'


def rgba(color, opacity=1):
    r, g, b = (round(min(1, max(0, color[key])) * 255) for key in 'rgb')
    alpha = round(color.get('a', 1) * opacity, 4)
    return f'rgb({r},{g},{b})' if alpha >= 1 else f'rgba({r},{g},{b},{alpha:g})'


def weight_of(style):
    lower = style.lower()
    return next((number for word, number in WEIGHTS if word in lower), 400)


def script_of(name):
    """Language tag of a font family by its name."""
    found = re.search(r'\b(jp|kr|sc|tc)\b|hiragino|mincho|gothic neo|myeongjo|pretendard', name.lower())
    return {'jp': 'ja', 'hiragino': 'ja', 'mincho': 'ja', 'kr': 'ko', 'gothic neo': 'ko', 'myeongjo': 'ko', 'pretendard': 'ko', 'sc': 'zh', 'tc': 'zh'}[found[0]] if found else 'en'


def family_of(name):
    lower = name.lower()
    if 'mono' in lower or 'code' in lower:
        return f'"{name}", {MONO}'
    serif = re.search(r'serif|mincho|myeongjo|batang|garamond|playfair|newsreader|lora|fraunces', lower) and 'sans' not in lower
    own = LOCAL.get(script_of(name), ('', ''))[bool(serif)]
    return f'"{name}", {own or LATIN[bool(serif)]}{"serif" if serif else "sans-serif"}'


def _invert(matrix):
    (a, b, c), (d, e, f) = matrix
    det = a * e - b * d or 1e-9
    return [e / det, -d / det, -b / det, a / det, (b * f - c * e) / det, (c * d - a * f) / det]


def _svg_url(body, box='0 0 1 1'):
    text = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{box}" preserveAspectRatio="none">{body}</svg>'
    return 'url("data:image/svg+xml;base64,' + base64.b64encode(text.encode()).decode() + '")'


class Painter:
    """Writes HTML for views and remembers each drawn view by its index for the measurement."""

    def __init__(self, doc):
        self.doc, self.drawn = doc, []
        self.serial = 0

    # Paint ------------------------------------------------------------------------------------------

    def gradient(self, paint, name):
        """SVG gradient definition in the unit square; the matrix maps the layer to the gradient, so its inverse is used."""
        stops = ''.join(f'<stop offset="{stop["position"]}" stop-color="{rgba({**stop["color"], "a": 1})}" stop-opacity="{stop["color"]["a"] * paint.get("opacity", 1):g}"/>'
                        for stop in paint['gradientStops'])
        matrix = ' '.join(f'{value:g}' for value in _invert(paint.get('gradientTransform') or [[1, 0, 0], [0, 1, 0]]))
        if paint['type'] == 'GRADIENT_LINEAR':
            return f'<linearGradient id="{name}" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="1" y2="0" gradientTransform="matrix({matrix})">{stops}</linearGradient>'
        if paint['type'] != 'GRADIENT_RADIAL':
            self.doc.note(f"{paint['type'].lower().replace('_', ' ')} is drawn as a radial gradient")
        return f'<radialGradient id="{name}" gradientUnits="userSpaceOnUse" cx=".5" cy=".5" r=".5" gradientTransform="matrix({matrix})">{stops}</radialGradient>'

    def _image(self, paint):
        asset = self.doc.assets.get((paint.get('imageHash') or {}).get('$image')) if isinstance(paint.get('imageHash'), dict) else None
        if asset is None:
            self.doc.note('An image fill without a file in this document is drawn as a grey block')
            return 'linear-gradient(#c9ccd1,#c9ccd1)', 'auto'
        kind = 'png' if asset['base64'].startswith('iVBOR') else 'gif' if asset['base64'].startswith('R0lGO') else 'jpeg'
        size = {'FILL': 'cover', 'FIT': 'contain', 'CROP': 'cover'}.get(paint.get('scaleMode'), 'auto')
        return f'url(data:image/{kind};base64,{asset["base64"]})', size

    def background(self, view):
        """CSS for the fills. Paints with their own blend mode or a translucent image become separate layers."""
        layers, extra = [], []
        for paint in view.paints('fills'):
            kind, opacity = paint['type'], paint.get('opacity', 1)
            if kind == 'SOLID':
                color = rgba(paint['color'], opacity)
                image, size = f'linear-gradient({color},{color})', 'auto'
            elif kind.startswith('GRADIENT'):
                image, size = _svg_url(f'<defs>{self.gradient(paint, "g")}</defs><rect width="1" height="1" fill="url(#g)"/>'), '100% 100%'
            elif kind == 'IMAGE':
                image, size = self._image(paint)
            else:
                self.doc.note(f'{kind.lower()} fills are not shown')
                continue
            blend = BLEND.get(paint.get('blendMode', 'NORMAL'), paint.get('blendMode', '').lower().replace('_', '-'))
            repeat = 'repeat' if paint.get('scaleMode') == 'TILE' else 'no-repeat'
            if blend or kind == 'IMAGE' and opacity < 1 or extra:
                extra.append(f'<i class="f" style="background:{image} center/{size} {repeat};opacity:{opacity:g}{";mix-blend-mode:" + blend if blend else ""}"></i>')
            else:
                layers.insert(0, f'{image} center/{size} {repeat}')
        return (f'background:{",".join(layers)}' if layers else ''), ''.join(extra)

    def _outline(self, view, radius):
        """Strokes take no room in auto layout, so they are an overlay, not a CSS border."""
        paints, sides = view.paints('strokes'), view.stroke_sides()
        if not paints or not any(sides):
            return ''
        color = rgba(paints[-1]['color'], paints[-1].get('opacity', 1)) if paints[-1]['type'] == 'SOLID' else '#888'
        if paints[-1]['type'] != 'SOLID':
            self.doc.note('Gradient strokes on boxes are drawn in one grey')
        align = view.get('strokeAlign', 'INSIDE')
        grow = {'INSIDE': 0, 'CENTER': .5, 'OUTSIDE': 1}[align]
        inset = ' '.join(px(-side * grow) for side in sides)
        curve = '50%' if radius == '50%' else ' '.join(px(corner + max(sides) * grow if corner else 0) for corner in view.corners())
        dash = 'dashed' if view.get('dashPattern') else 'solid'
        return f'<i class="s" style="inset:{inset};border-style:{dash};border-color:{color};border-width:{" ".join(map(px, sides))};border-radius:{curve}"></i>'

    def _effects(self, view, filled):
        boxes, filters, back = [], [], ''
        for effect in view.effects():
            kind = effect['type']
            if kind in ('DROP_SHADOW', 'INNER_SHADOW'):
                at = f"{px(effect['offset']['x'])} {px(effect['offset']['y'])} {px(effect['radius'])}"
                color = rgba(effect['color'])
                if kind == 'INNER_SHADOW':
                    boxes.append(f"inset {at} {px(effect.get('spread', 0))} {color}")
                elif filled:
                    boxes.append(f"{at} {px(effect.get('spread', 0))} {color}")
                else:
                    filters.append(f"drop-shadow({px(effect['offset']['x'])} {px(effect['offset']['y'])} {px(effect['radius'] / 2)} {color})")
            elif kind == 'LAYER_BLUR':
                filters.append(f"blur({px(effect['radius'] / 2)})")
            elif kind == 'BACKGROUND_BLUR':
                back = f"backdrop-filter:blur({px(effect['radius'] / 2)})"
            else:
                self.doc.note(f"{kind.lower().replace('_', ' ')} effects are not shown")
        return [f'box-shadow:{",".join(boxes)}' if boxes else '', f'filter:{" ".join(filters)}' if filters else '', back]

    # Boxes ------------------------------------------------------------------------------------------

    @staticmethod
    def sizing(view):
        """Resolved sizing per axis: FIXED, HUG or FILL."""
        flow, result = view.flow(), []
        for axis, side in (('layoutSizingHorizontal', 'width'), ('layoutSizingVertical', 'height')):
            given = view.get(axis)
            if given is None:
                if view.type == 'TEXT':
                    mode = view.get('textAutoResize', 'WIDTH_AND_HEIGHT')
                    given = 'HUG' if mode == 'WIDTH_AND_HEIGHT' or mode == 'HEIGHT' and side == 'height' else 'FIXED'
                elif view.type == 'COMPONENT_SET':
                    given = 'HUG'
                else:
                    given = 'HUG' if flow and view.get(side) is None else 'FIXED'
            result.append(given)
        return result

    def _limits(self, view):
        return [f'{css}:{px(value)}' for name, css in (('minWidth', 'min-width'), ('maxWidth', 'max-width'), ('minHeight', 'min-height'), ('maxHeight', 'max-height'))
                if (value := view.get(name)) is not None]

    def _fixed(self, view, index):
        """Width (0) or height (1) of a layer with a fixed size."""
        size = view.get(('width', 'height')[index])
        if size is not None:
            return size
        return (self.natural(view)[index] if view.type in ('VECTOR', 'SVG') else 0 if view.type == 'LINE' and index else 100) * view.grown

    def _around(self, view):
        """Left, top, right and bottom of a layer in a group, or None when only the browser knows its size."""
        if view.type == 'GROUP':
            boxes = [self._around(child) for child in view.children if child.shown()]
            if view.get('rotation') or not boxes or None in boxes:
                return None
            return [pick(sides) for pick, sides in zip((min, min, max, max), zip(*boxes))]
        if self.sizing(view) != ['FIXED', 'FIXED']:
            return None
        width, height = self._fixed(view, 0), self._fixed(view, 1)
        x, y, turn = view.get('x', 0), view.get('y', 0), math.radians(view.get('rotation') or 0)
        corners = [(x + u * math.cos(turn) + v * math.sin(turn), y - u * math.sin(turn) + v * math.cos(turn)) for u in (0, width) for v in (0, height)]
        return [pick(sides) for pick in (min, max) for sides in zip(*corners)]

    def placed(self, view, parent):
        """Position and size of a layer inside its parent."""
        css = self._limits(view)
        flow = parent.flow() if parent else None
        absolute = parent is not None and (flow is None and parent.type != 'COMPONENT_SET' or view.get('layoutPositioning') == 'ABSOLUTE')
        sizing = self.sizing(view)
        if parent is None:
            sizing = ['HUG' if item == 'FILL' else item for item in sizing]
        if absolute:
            css += ['position:absolute', *self._pinned(view, parent)]
        for index, (side, item) in enumerate(zip(('width', 'height'), sizing)):
            main = flow == ('HORIZONTAL', 'VERTICAL')[index]
            low = f'min-{side}'
            if absolute and any(row.startswith('right:' if side == 'width' else 'bottom:') for row in css) and any(row.startswith('left:' if side == 'width' else 'top:') for row in css):
                continue
            if item == 'FIXED':
                css.append(f'{side}:{px(self._fixed(view, index))}')
                if main:
                    css.append('flex:none')
            elif item == 'HUG':
                css.append(f'{side}:{"max-content" if side == "width" else "auto"}')
                if main:
                    css.append('flex:none')
            elif flow == 'GRID':
                css.append(f'{"justify" if side == "width" else "align"}-self:stretch')
                css.append(f'{low}:0')
            elif main:
                css.append('flex:1 1 0px')
                if view.get('minWidth' if side == 'width' else 'minHeight') is None:
                    css.append(f'{low}:0')
            elif view.get('maxWidth' if side == 'width' else 'maxHeight') is not None and side == 'width':
                css.append('width:100%')
            else:
                css.append('align-self:stretch')
        grow = view.get('layoutGrow')
        if grow == 1 and 'flex:1 1 0px' not in css and not absolute:
            css.append('flex:1 1 0px')
        if view.get('layoutAlign') == 'STRETCH' and not absolute:
            css.append('align-self:stretch')
        if flow == 'GRID' and not absolute:
            cell = view.get('gridCell')
            row, column = (f'{at + 1} / ' if cell else '' for at in (cell or (0, 0)))
            css.append(f'grid-row:{row}span {view.get("gridRowSpan", 1)};grid-column:{column}span {view.get("gridColumnSpan", 1)}')
            for name, target in (('gridChildHorizontalAlign', 'justify-self'), ('gridChildVerticalAlign', 'align-self')):
                if view.get(name, 'AUTO') != 'AUTO':
                    css.append(f'{target}:{ {"MIN": "start", "CENTER": "center", "MAX": "end"}[view.get(name)] }')
        if view.get('rotation'):
            css.append(f"transform:rotate({-view.get('rotation'):g}deg);transform-origin:0 0")
        return css

    def _extent(self, layer, side):
        """Width or height a layer was drawn with; one that fills a stack has the size of the stack without its padding."""
        axis, along, pads = ('Horizontal', 'HORIZONTAL', ('Left', 'Right')) if side == 'width' else ('Vertical', 'VERTICAL', ('Top', 'Bottom'))
        taken = 0
        while layer.props.get(f'layoutSizing{axis}') == 'FILL' and layer.parent:
            layer = layer.parent
            if layer.props.get('layoutMode') in (along, 'GRID', None):
                return None
            for name in (f'padding{pad}' for pad in pads):
                taken += self.doc.resolve(layer.bind[name], {}) or 0 if name in layer.bind else layer.props.get(name, 0)
        whole = layer.props.get(side)
        return whole - taken if isinstance(whole, (int, float)) else None

    def _pinned(self, view, parent):
        """Coordinates of an absolute layer. Constraints count only where the sizes of the original are known."""
        x, y, rule = view.get('x', 0), view.get('y', 0), view.get('constraints') or {}
        source = parent.main if parent.main is not None else parent.layer
        drawing = view.type in ('VECTOR', 'SVG') and rule
        result = []
        for at, side, near, far, axis in ((x, 'width', 'left', 'right', 'horizontal'), (y, 'height', 'top', 'bottom', 'vertical')):
            kind, whole, own = rule.get(axis, 'MIN'), self._extent(source, side), self._fixed(view, side == 'height') if drawing else view.get(side)
            known = isinstance(whole, (int, float)) and isinstance(own, (int, float))
            whole = whole * parent.scale if known else whole
            if kind != 'MIN' and not known:
                self.doc.note(f"The {axis} constraint {kind} of {view.name!r} is ignored; the preview does not know the original size")
            if kind == 'MIN' or not known:
                result.append(f'{near}:{px(at)}')
            elif kind == 'MAX':
                result.append(f'{far}:{px(whole - at - own)}')
            elif kind == 'STRETCH':
                result += [f'{near}:{px(at)}', f'{far}:{px(whole - at - own)}']
            elif kind == 'CENTER':
                result.append(f'{near}:calc(50% + {px(at - whole / 2)})')
            else:
                result += [f'{near}:{at / whole * 100:.4f}%', f'{far}:{(whole - at - own) / whole * 100:.4f}%']
        return result

    def _container(self, view):
        flow = view.flow()
        pads = [view.get(f'padding{side}', 0) for side in SIDES]
        css = [f'padding:{" ".join(map(px, pads))}'] if any(pads) and flow else []
        if view.type == 'COMPONENT_SET' and not flow:
            grid = view.grid or {'columns': 4, 'gap': 24, 'padding': 24}
            gap = grid['gap'] if isinstance(grid['gap'], list) else [grid['gap']] * 2
            return [f"display:grid;grid-template-columns:repeat({grid['columns']},max-content);gap:{px(gap[0])} {px(gap[1])};padding:{px(grid['padding'])};align-items:start;justify-items:start"]
        if flow == 'GRID':
            for name, count, target in (('gridColumnSizes', 'gridColumnCount', 'columns'), ('gridRowSizes', 'gridRowCount', 'rows')):
                tracks = view.get(name) or [{'type': 'FLEX'}] * (view.get(count) or 1)
                hug = self.sizing(view)[0 if target == 'columns' else 1] == 'HUG'
                sizes = [px(track['value']) if track['type'] == 'FIXED' else 'max-content' if track['type'] == 'HUG' or hug and target == 'columns' else 'auto' if hug else f"minmax(0,{track.get('value', 1):g}fr)" for track in tracks]
                css.append(f'grid-template-{target}:{" ".join(sizes)}')
            css.append(f"display:grid;gap:{px(view.get('gridRowGap', 0))} {px(view.get('gridColumnGap', 0))};align-items:start;justify-items:start")
        elif flow:
            wrap = view.get('layoutWrap') == 'WRAP'
            gap = max(0, view.get('itemSpacing', 0)) if view.get('primaryAxisAlignItems') != 'SPACE_BETWEEN' else 0
            cross = view.cross_gap()
            lines, columns = (cross if wrap else gap, gap) if flow == 'HORIZONTAL' else (gap, cross if wrap else gap)
            css.append(f"display:flex;flex-direction:{'row' if flow == 'HORIZONTAL' else 'column'};gap:{px(lines)} {px(columns)}")
            css.append(f"justify-content:{JUSTIFY[view.get('primaryAxisAlignItems', 'MIN')]};align-items:{JUSTIFY[view.get('counterAxisAlignItems', 'MIN')]}")
            if wrap:
                css.append(f"flex-wrap:wrap;align-content:{'space-between' if view.get('counterAxisAlignContent') == 'SPACE_BETWEEN' else 'flex-start'}")
        return css

    def draw(self, view, parent=None, order=0):
        if not view.shown():
            return ''
        index = len(self.drawn)
        self.drawn.append((view, parent))
        around = None
        if view.type == 'GROUP' and parent is not None and parent.flow() and view.get('layoutPositioning') != 'ABSOLUTE':
            around = self._around(view)
            if around:
                left, top, right, bottom = around
                view.props.update(width=right - left, height=bottom - top)
                if sum(not {'x', 'y'} & child.props.keys() for child in view.children) > 1:
                    self.doc.note(f'Layers of the group {view.name!r} have no position, so they are drawn on top of each other')
            else:
                self.doc.note(f'The size of the group {view.name!r} is not known, so it takes no space in the preview')
        css = self.placed(view, parent)
        if parent is not None and (gap := parent.get('itemSpacing', 0)) and gap < 0 and order and parent.flow() in FLOW[:2]:
            css.append(f"margin-{'left' if parent.flow() == 'HORIZONTAL' else 'top'}:{px(gap)}")
        if parent is not None and parent.get('itemReverseZIndex'):
            css.append(f'z-index:{100 - order}')
        if view.get('opacity', 1) != 1:
            css.append(f"opacity:{view.get('opacity'):g}")
        blend = BLEND.get(view.get('blendMode', 'NORMAL'), view.get('blendMode', '').lower().replace('_', '-'))
        if blend:
            css.append(f'mix-blend-mode:{blend}')
        if view.type in ('TEXT', 'TEXT_PATH'):
            return self._text(view, css, index)
        if view.type == 'SVG':
            return f'<div data-i="{index}" class="v" style="{";".join(css)}">{self._svg(view)}</div>'
        if view.type in SHAPES or view.type == 'ELLIPSE' and view.get('arcData'):
            return self._shape(view, css, index)
        paint, extra = self.background(view)
        corners = view.corners()
        radius = '50%' if view.type == 'ELLIPSE' else ' '.join(map(px, corners)) if any(corners) else ''
        css += [paint, f'border-radius:{radius}' if radius else '', *self._effects(view, bool(paint or extra)), *self._container(view)]
        if view.get('isMask'):
            self.doc.note('Masks are not applied')
            css.append('display:none')
        # Figma clips new frames unless told otherwise.
        clips = view.get('clipsContent', view.type in ('FRAME', 'COMPONENT', 'INSTANCE'))
        if clips and view.type != 'GROUP':
            # Outside strokes belong to the frame itself and are never clipped by it.
            grow = {'OUTSIDE': 1, 'CENTER': .5}.get(view.get('strokeAlign'), 0) if view.paints('strokes') else 0
            css.append('overflow:clip' + (f';overflow-clip-margin:{px(max(view.stroke_sides()) * grow)}' if grow else ''))
        children = ''.join(self.draw(child, view, at) for at, child in enumerate(view.children))
        outline = self._outline(view, radius)
        if around:
            children = f'<div style="position:absolute;left:{px(-left)};top:{px(-top)}">{children}</div>'
        elif view.type == 'GROUP':
            css = [row for row in css if not row.startswith(('width', 'height'))] + ['left:0;top:0']
        return f'<div data-i="{index}" style="{html.escape(";".join(filter(None, css)))}">{extra}{children}{outline}</div>'

    # Shapes -----------------------------------------------------------------------------------------

    def natural(self, view):
        if view.type == 'SVG':
            given = ElementTree.fromstring(view.svg).attrib
            # A percentage is not a size of its own.
            size = [re.match(r'\s*(\d*\.?\d+)(?![\d.]*\s*%)', given.get(name, '')) for name in ('width', 'height')]
            box = re.fullmatch(r'\s*' + r'[\s,]+'.join([r'(-?\d*\.?\d+)'] * 4) + r'\s*', given.get('viewBox', ''))
            parts = [float(part) for part in box.groups()] if box else [0, 0, 100, 100]
            return [float(hit[1]) if hit else parts[at + 2] for at, hit in enumerate(size)]
        numbers = [float(part) for part in re.findall(r'-?\d*\.?\d+(?:e-?\d+)?', self._path(view))]
        return [max(numbers[at::2], default=0) - min(numbers[at::2], default=0) for at in (0, 1)]

    def _svg(self, view):
        """An SVG can come from anywhere, and as an image it can neither run a script nor load a file."""
        width, height = self.natural(view)
        root = ElementTree.fromstring(view.svg)
        for name in ('width', 'height'):
            root.attrib.pop(name, None)
        root.attrib.setdefault('viewBox', f'0 0 {width:g} {height:g}')
        root.set('preserveAspectRatio', 'none')
        if root.tag == 'svg':
            root.set('xmlns', 'http://www.w3.org/2000/svg')
        return f'<img alt="" src="data:image/svg+xml;base64,{base64.b64encode(ElementTree.tostring(root)).decode()}">'

    def _path(self, view):
        if view.get('vectorPaths'):
            return ' '.join(row['data'] for row in view.get('vectorPaths'))
        network = view.get('vectorNetwork')
        if network:
            points, parts = network['vertices'], []
            for row in network['segments']:
                a, b = points[row['start']], points[row['end']]
                t, u = row.get('tangentStart') or {'x': 0, 'y': 0}, row.get('tangentEnd') or {'x': 0, 'y': 0}
                parts.append(f"M {a['x']} {a['y']} C {a['x'] + t['x']} {a['y'] + t['y']} {b['x'] + u['x']} {b['y'] + u['y']} {b['x']} {b['y']}")
            return ' '.join(parts)
        return ''

    def _shape(self, view, css, index):
        """Vector-like layers as SVG. Strokes keep their width when the layer is resized, as in Figma."""
        kind = view.type
        width, height = view.get('width', 100), view.get('height', 0 if kind == 'LINE' else 100)
        if kind == 'VECTOR':
            width, height = self.natural(view)
            data = self._path(view)
        elif kind == 'LINE':
            data = f'M 0 0 L {width} 0'
        elif kind == 'ELLIPSE':
            data = self._arc(view.get('arcData'), width, height)
        else:
            count = view.get('pointCount', 5 if kind == 'STAR' else 3)
            inner = view.get('innerRadius', .382) if kind == 'STAR' else None
            steps = count * (2 if inner else 1)
            points = [(.5 + .5 * (inner if inner and at % 2 else 1) * math.sin(2 * math.pi * at / steps), .5 - .5 * (inner if inner and at % 2 else 1) * math.cos(2 * math.pi * at / steps)) for at in range(steps)]
            data = 'M ' + ' L '.join(f'{x * width:.3f} {y * height:.3f}' for x, y in points) + ' Z'
        defs, marks = '', ''
        box = (max(width, .01), max(height, .01))
        for name in ('fills', 'strokes'):
            for paint in view.paints(name):
                self.serial += 1
                if paint['type'] == 'SOLID':
                    ink = rgba(paint['color'], paint.get('opacity', 1))
                elif paint['type'].startswith('GRADIENT'):
                    defs += self.gradient(paint, f'g{self.serial}').replace('userSpaceOnUse', 'objectBoundingBox')
                    ink = f'url(#g{self.serial})'
                else:
                    continue
                if name == 'fills':
                    rule = 'evenodd' if (view.get('vectorPaths') or [{}])[0].get('windingRule') == 'EVENODD' else 'nonzero'
                    if (view.get('vectorPaths') or [{}])[0].get('windingRule') != 'NONE' and kind != 'LINE':
                        marks += f'<path d="{data}" fill="{ink}" fill-rule="{rule}"/>'
                else:
                    cap = {'ROUND': 'round', 'SQUARE': 'square'}.get(view.get('strokeCap'), 'butt')
                    join = {'ROUND': 'round', 'BEVEL': 'bevel'}.get(view.get('strokeJoin'), 'miter')
                    dash = f' stroke-dasharray="{" ".join(map(str, view.get("dashPattern")))}"' if view.get('dashPattern') else ''
                    marks += f'<path d="{data}" fill="none" stroke="{ink}" stroke-width="{view.get("strokeWeight", 1):g}" stroke-linecap="{cap}" stroke-linejoin="{join}" vector-effect="non-scaling-stroke"{dash}/>'
        body = f'<svg width="100%" height="100%" viewBox="0 0 {box[0]:g} {box[1]:g}" preserveAspectRatio="none" overflow="visible">{f"<defs>{defs}</defs>" if defs else ""}{marks}</svg>'
        return f'<div data-i="{index}" class="v" style="{";".join(filter(None, [*css, *self._effects(view, False)]))}">{body}</div>'

    @staticmethod
    def _arc(arc, width, height):
        start, end, hole = arc['startingAngle'], arc['endingAngle'], arc.get('innerRadius', 0)
        end = min(end, start + 2 * math.pi - 1e-3)
        at = lambda angle, share: f'{width / 2 * (1 + share * math.cos(angle)):.3f} {height / 2 * (1 + share * math.sin(angle)):.3f}'
        big = int(end - start > math.pi)
        outer = f'M {at(start, 1)} A {width / 2} {height / 2} 0 {big} 1 {at(end, 1)}'
        if not hole:
            return f'{outer} L {width / 2} {height / 2} Z'
        return f'{outer} L {at(end, hole)} A {width / 2 * hole} {height / 2 * hole} 0 {big} 0 {at(start, hole)} Z'

    # Text -------------------------------------------------------------------------------------------

    def _run(self, text, props, tag='span', index=None):
        font, line, track = props['fontName'], props['lineHeight'], props['letterSpacing']
        size = props['fontSize']
        style = font.get('style', 'Regular')
        css = [f'font-family:{family_of(font["family"])}', f'font-weight:{weight_of(style)}', f'font-size:{px(size)}']
        if 'italic' in style.lower():
            css.append('font-style:italic')
        if isinstance(line, (int, float)):
            line = {'unit': 'PIXELS', 'value': line}
        css.append('line-height:' + ('normal' if line['unit'] == 'AUTO' else px(line['value']) if line['unit'] == 'PIXELS' else f"{line['value'] / 100:g}"))
        if isinstance(track, (int, float)):
            track = {'unit': 'PIXELS', 'value': track}
        if track and track['value']:
            css.append('letter-spacing:' + (px(track['value']) if track['unit'] == 'PIXELS' else f"{track['value'] / 100:g}em"))
        if props.get('textCase') in CASES:
            css.append(CASES[props['textCase']])
        if props.get('textDecoration') in ('UNDERLINE', 'STRIKETHROUGH'):
            css.append('text-decoration:' + ('underline' if props['textDecoration'] == 'UNDERLINE' else 'line-through'))
        paints = props.get('fills') or []
        if not paints:
            css.append('color:transparent')
        elif paints[-1]['type'] == 'SOLID':
            css.append('color:' + rgba(paints[-1]['color'], paints[-1].get('opacity', 1)))
        elif 'gradientStops' in paints[-1]:
            image = _svg_url(f'<defs>{self.gradient(paints[-1], "g")}</defs><rect width="1" height="1" fill="url(#g)"/>')
            css.append(f'background:{image} 0 0/100% 100%;-webkit-background-clip:text;color:transparent')
        return css, html.escape(text)

    def _text(self, view, css, index):
        runs = view.segments()
        base, _ = self._run('', runs[0][3])
        css += base
        sizing = self.sizing(view)
        lines = view.get('maxLines') if view.get('textTruncation') == 'ENDING' else None
        css.append(f"text-align:{ {'CENTER': 'center', 'RIGHT': 'right', 'JUSTIFIED': 'justify'}.get(view.get('textAlignHorizontal'), 'left') }")
        css.append('white-space:' + ('pre' if sizing[0] == 'HUG' and view.get('maxWidth') is None else 'pre-wrap'))
        wrap = {'BALANCE': 'balance', 'PRETTY': 'pretty'}.get(view.get('textWrapStyle'))
        if wrap:
            css.append(f'text-wrap-style:{wrap}')
        if view.get('leadingTrim') == 'CAP_HEIGHT':
            css.append('text-box:trim-both cap alphabetic')
        parts = []
        for start, end, text, props in runs:
            own, content = self._run(text, props)
            if (props.get('listOptions') or {}).get('type', 'NONE') != 'NONE':
                self.doc.note('The bullets and numbers of lists are not drawn')
            different = [row for row in own if row not in base]
            parts.append(f'<span style="{html.escape(";".join(different))}">{content}</span>' if different else content)
        body = ''.join(parts)
        if lines:
            css.append(f'display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:{lines};overflow:hidden')
        elif sizing[1] != 'HUG':
            spot = {'CENTER': 'center', 'BOTTOM': 'flex-end'}.get(view.get('textAlignVertical'), 'flex-start')
            css.append(f'display:flex;flex-direction:column;justify-content:{spot}')
            body = f'<span>{body}</span>'
        return f'<div data-i="{index}" class="t" style="{html.escape(";".join(css))}">{body}</div>'


STYLE = '''*{box-sizing:border-box}html,body{margin:0}body{font:13px/1.5 system-ui,sans-serif;color:#222;background:#e6e7ea;-webkit-font-smoothing:antialiased;
-webkit-print-color-adjust:exact}.root{position:relative;isolation:isolate;width:max-content}.root div{position:relative}.root i{position:absolute;pointer-events:none;display:block}
.root .s{border-style:solid}.root .f{inset:0;border-radius:inherit}.root .t{overflow-wrap:break-word;word-break:normal;font-kerning:normal}
.root .v svg{display:block;position:absolute;inset:0;min-width:1px;min-height:1px}.root .v img{position:absolute;inset:0;width:100%;height:100%}header{padding:16px 24px;background:#fff7d6;border-bottom:1px solid #e3d9a8}figure{margin:32px 24px}figcaption{margin:0 0 8px}
body.one>header,body.one figcaption,body.one figure:not(.on){display:none}body.one figure{margin:0}body.one{background:transparent}'''

MEASURE = '''const only=new URLSearchParams(location.hash.slice(1)).get('node');
if(only!==null){document.body.classList.add('one');document.getElementById('n'+only)?.classList.add('on')}
document.fonts.ready.then(()=>{if(!location.search.includes('measure'))return;
const boxes={};for(const el of document.querySelectorAll('[data-i]')){const r=el.getBoundingClientRect(),q=el.closest('.root').getBoundingClientRect();
let turned=false;for(let e=el;e&&!e.matches('.root');e=e.parentElement)turned||=getComputedStyle(e).transform!=='none';
const s=getComputedStyle(el),side=(name,outer)=>turned?parseFloat(s[name])||0:outer;boxes[el.dataset.i]=[r.x-q.x,r.y-q.y,side('width',r.width),side('height',r.height)].map(v=>Math.round(v*1000)/1000)}
const c=document.createElement('canvas').getContext('2d'),w=f=>{c.font='72px '+f;return c.measureText('mmmmmmmmmmlliWQ@가あ').width};
const missing=FONTS.filter(f=>['monospace','serif'].every(g=>w(JSON.stringify(f)+','+g)===w(g)));
const pre=document.createElement('pre');pre.id='measured';pre.textContent=JSON.stringify({boxes,missing});document.body.appendChild(pre)});'''


def page(painter, roots, title, faces=()):
    """``roots`` is a list of ``(name, html)``. The hash ``#node=2`` shows one root alone, for the screenshot."""
    fonts = sorted({run[3]['fontName']['family'] for view, _ in painter.drawn if view.type == 'TEXT' for run in view.segments()})
    figures = ''.join(f'<figure id="n{at}"><figcaption>{html.escape(name)}</figcaption><div class="root">{body}</div></figure>' for at, (name, body) in enumerate(roots))
    # Font names come from the document. Escaped, they stay strings, and the policy allows no script but this one.
    script = MEASURE.replace('FONTS', json.dumps(fonts, ensure_ascii=False).replace('<', '\\u003c'))
    policy = "default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; script-src 'sha256-" \
             + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() + "'"
    face = ''.join(f'@font-face{{font-family:{json.dumps(family, ensure_ascii=False)};src:url("{url}");font-weight:100 900}}' for family, url in faces).replace('<', r'\3c ')
    lang = next((tag for tag in map(script_of, fonts) if tag != 'en'), 'en')
    return f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{policy}"><title>{html.escape(title)} (approximate preview)</title><style>{face}{STYLE}</style></head>' \
           f'<body><header><b>{html.escape(title)}</b><br>{NOTICE}</header>{figures}<script>{script}</script></body></html>'
