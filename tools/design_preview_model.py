"""Play a compiled design-ops payload on an in-memory layer tree and expand its instances.

Only what a picture needs is modelled: layers, variables per mode, styles, components with properties and
instances. Everything that cannot be shown is collected in ``notes`` instead of being guessed.
"""
from __future__ import annotations

import copy
import re

from design_lint_snapshot import cut_text, utf16

SIDES = ('Top', 'Right', 'Bottom', 'Left')
STROKES = tuple(f'stroke{side}Weight' for side in SIDES)
CORNERS = ('topLeftRadius', 'topRightRadius', 'bottomRightRadius', 'bottomLeftRadius')
FLOW = ('HORIZONTAL', 'VERTICAL', 'GRID')
TYPE_PROPS = ('fontName', 'fontSize', 'lineHeight', 'letterSpacing', 'textCase', 'textDecoration', 'leadingTrim', 'textWrapStyle',
              'paragraphSpacing', 'paragraphIndent', 'listSpacing', 'listOptions')
TEXT_DEFAULTS = {'fontName': {'family': 'Inter', 'style': 'Regular'}, 'fontSize': 12, 'lineHeight': {'unit': 'AUTO'},
                 'letterSpacing': {'unit': 'PERCENT', 'value': 0}, 'textCase': 'ORIGINAL', 'textDecoration': 'NONE'}
BLACK = [{'type': 'SOLID', 'color': {'r': 0, 'g': 0, 'b': 0}}]
WHITE = [{'type': 'SOLID', 'color': {'r': 1, 'g': 1, 'b': 1}}]
GREY = [{'type': 'SOLID', 'color': {'r': .85, 'g': .85, 'b': .85}}]
FIRST_FILLS = {'TEXT': BLACK, 'FRAME': WHITE, 'COMPONENT': [], 'RECTANGLE': GREY, 'ELLIPSE': GREY, 'POLYGON': GREY, 'STAR': GREY,
               'SECTION': WHITE}
SCALED = ('width', 'height', 'x', 'y', 'fontSize', 'itemSpacing', 'counterAxisSpacing', 'cornerRadius', 'strokeWeight', 'minWidth', 'maxWidth',
          'minHeight', 'maxHeight', 'gridRowGap', 'gridColumnGap', *CORNERS, *STROKES, *(f'padding{side}' for side in SIDES))
WHOLE = {'cornerRadius': CORNERS, 'strokeWeight': STROKES}
STYLED = {'fills': 'fillStyle', 'strokes': 'strokeStyle', 'effects': 'effectStyle'}
REFERENCE = {'visible': 'visible', 'characters': 'characters', 'mainComponent': 'main'}
SILENT = {'annotation-category', 'annotation-category-delete', 'aspect-lock', 'data-set', 'dev-resource-add', 'dev-resource-delete',
          'dev-resource-edit', 'select', 'style-move', 'thumbnail', 'version-save'}


def text_of(value):
    """The bare name inside ``{"$var": name}`` and its relatives."""
    return next(iter(value.values())) if isinstance(value, dict) and len(value) == 1 and next(iter(value)).startswith('$') else value


def overlaid(base, base_bind, own, own_bind):
    """The properties and bindings of ``base`` with the own ones on top.

    A paint or effect that is set by hand takes the place of the style below it, and one radius or weight that of the single corners or sides.
    """
    gone = {*own, *(style for field, style in STYLED.items() if field in own), *(part for whole, parts in WHOLE.items() if whole in own or whole in own_bind for part in parts)}
    left = lambda row: {name: value for name, value in row.items() if name not in gone}
    return {**left(base), **own}, {**left(base_bind), **own_bind}


def scaled(props, by):
    """New values in place of the old ones, because a clone shares them with its source."""
    grown = lambda row, names: {**row, **{name: row[name] * by for name in names if isinstance(row.get(name), (int, float))}}
    made = grown(props, SCALED)
    for name in ('lineHeight', 'letterSpacing'):
        if isinstance(props.get(name), dict) and props[name].get('unit') == 'PIXELS':
            made[name] = grown(props[name], ('value',))
    if props.get('effects'):
        made['effects'] = [{**grown(row, ('radius', 'spread')), **({'offset': grown(row['offset'], 'xy')} if 'offset' in row else {})} for row in props['effects']]
    return made


def resized(layer, by):
    """Properties and text ranges of a layer at another scale."""
    props = layer.props
    if layer.type == 'TEXT' and not props.get('textStyle') and 'fontSize' not in layer.bind:
        props = {'fontSize': TEXT_DEFAULTS['fontSize'], **props}
    return scaled(props, by), [(start, end, scaled(own, by)) for start, end, own in layer.ranges]


class Layer:
    def __init__(self, uid, kind, parent=None):
        self.id, self.type, self.parent = uid, kind, parent
        self.children, self.props, self.bind, self.modes = [], {}, {}, {}
        self.refs, self.defs, self.values = {}, {}, {}
        self.ranges, self.main, self.svg, self.grid = [], None, None, None
        self.scale = 1  # of what an instance takes from its component, and of a size that is not among the properties
        self.inside = {}  # path below an instance -> what a later operation set there

    @property
    def name(self):
        return self.props.get('name') or (self.props.get('characters', '')[:40] if self.type == 'TEXT' else self.type.title())

    def owner(self):
        """The layer that holds the property definitions: the set of a variant, else the component."""
        return self.parent if self.parent and self.parent.type == 'COMPONENT_SET' else self

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


class Variable:
    def __init__(self, uid, name, kind, collection):
        self.id, self.name, self.kind, self.collection, self.values = uid, name, kind, collection, {}


class Collection:
    def __init__(self, uid, name, modes):
        self.id, self.name, self.modes = uid, name, modes


class Style:
    def __init__(self, uid, kind, name):
        self.id, self.kind, self.name, self.props, self.bind = uid, kind, name, {}, {}


def variant_of(name):
    return dict(part.split('=', 1) for part in re.split(r',\s*', name) if '=' in part)


class Document:
    def __init__(self, payload):
        self.assets = payload.get('assets', {})
        self.page = Layer('0:1', 'PAGE')
        self.names = {'page': self.page}
        self.variables, self.styles, self.collections, self.notes = [], [], [], []
        self.keys = {}
        self.count = 1
        for op in payload['ops']:
            self._run(op)

    def note(self, text):
        if text not in self.notes:
            self.notes.append(text)

    def _run(self, op):
        handler = getattr(self, '_op_' + op['op'].replace('-', '_'), None)
        if handler is None:
            if op['op'] not in SILENT:
                self.note(f"{op['op']} is not shown in the preview")
            return
        try:
            handler(op)
        except KeyError as missing:
            self.note(f"{op['op']} needs {missing.args[0]!r} from the open file; skipped")

    def _uid(self, prefix='1:'):
        self.count += 1
        return f'{prefix}{self.count}'

    # References -------------------------------------------------------------------------------------

    def layer(self, value):
        name = text_of(value)
        found = self.names.get(name)
        if isinstance(found, Layer):
            return found
        raise KeyError(name)

    def _targets(self, op):
        return [self.layer(name) for name in op.get('targets') or [op['target']]]

    def _find(self, value, rows, label):
        name = text_of(value)
        found = self.names.get(name)
        if found in rows:
            return found
        hit = next((row for row in rows if name in (row.id, label(row))), None)
        if hit is None:
            raise KeyError(name)
        return hit

    def variable(self, value):
        return self._find(value, self.variables, lambda row: f'{row.collection.name}/{row.name}')

    def style(self, value):
        return self._find(value, self.styles, lambda row: row.name)

    def known_style(self, value):
        """The style that a layer or a part of a text names, or None with a note."""
        try:
            return self.style(value)
        except KeyError as missing:
            self.note(f'style {missing.args[0]!r} is not in this document')

    def collection(self, value):
        return self._find(value, self.collections, lambda row: row.name)

    def resolve(self, variable, modes, depth=0):
        """Value of a variable where ``modes`` are the explicit modes around a layer."""
        mode = modes.get(variable.collection.id, variable.collection.modes[0])
        value = variable.values.get(mode, next(iter(variable.values.values()), None))
        if isinstance(value, dict) and '$var' in value and depth < 12:
            try:
                target = self.variable(value)
            except KeyError as missing:
                self.note(f"variable {missing.args[0]!r} is not in this document{'; drawn in magenta' if variable.kind == 'COLOR' else ''}")
                return None
            return self.resolve(target, modes, depth + 1)
        return value

    # Layers -----------------------------------------------------------------------------------------

    def _assign(self, layer, props):
        for name, value in (props or {}).items():
            if name == 'bind':
                continue
            if name == 'modes':
                for collection, mode in value.items():
                    layer.modes[self.collection(collection).id] = mode
                continue
            if name == 'componentPropertyReferences':
                layer.refs = {field: text_of(key) for field, key in (value or {}).items()}
                continue
            if name == 'textStyle':
                for other in TYPE_PROPS:
                    layer.props.pop(other, None)
                    layer.bind.pop(other, None)
            if name == 'characters':
                layer.ranges = []
            if name in ('vectorPaths', 'vectorNetwork'):
                layer.scale = 1  # a new drawing has its own size
            if name in STYLED and STYLED[name] not in props:
                layer.props.pop(STYLED[name], None)
            for other in WHOLE.get(name, ()):
                layer.props.pop(other, None)
                layer.bind.pop(other, None)
            if name in ('width', 'height'):
                axis = 'layoutSizingHorizontal' if name == 'width' else 'layoutSizingVertical'
                if axis in layer.props and axis not in props:
                    layer.props[axis] = 'FIXED'
            layer.bind.pop(name, None)
            layer.props[name] = value
        for name, value in ((props or {}).get('bind') or {}).items():
            layer.bind.pop(name, None)
            if value is not None:
                layer.bind[name] = self.variable(value)
                for other in WHOLE.get(name, ()):
                    layer.props.pop(other, None)
                    layer.bind.pop(other, None)

    def _place(self, layer, parent, index=None):
        if layer.parent:
            layer.parent.children.remove(layer)
        layer.parent = parent
        parent.children.insert(len(parent.children) if index is None else index, layer)

    def _made(self, op, kind, parent=None):
        layer = Layer(self._uid(), kind)
        if op.get('as'):
            self.names[op['as']] = layer
        self._place(layer, parent or self.layer(op.get('parent', 'page')), op.get('index'))
        return layer

    def _op_create(self, op):
        kind = op['type']
        if kind in ('PAGE', 'PAGE_DIVIDER'):
            layer = Layer(self._uid(), 'PAGE')
            self.names[op.get('as') or layer.id] = layer
            return
        layer = self._made(op, kind)
        if kind == 'SVG':
            layer.svg = op['svg']
        elif kind == 'INSTANCE':
            try:
                layer.main = self._component(op['component'])
            except KeyError as missing:
                self.note(f'component {missing.args[0]!r} is not in this document; drawn as an empty box')
                layer.main = Layer(missing.args[0], 'COMPONENT')
                layer.main.props = {'name': missing.args[0], 'fills': GREY}
        elif kind == 'TEXT_PATH':
            self.note('Text on a path is drawn as a straight line')
        if kind in FIRST_FILLS:
            layer.props['fills'] = FIRST_FILLS[kind]
        self._assign(layer, op.get('props'))

    def _component(self, value):
        found = self.layer(value)
        return found.children[0] if found.type == 'COMPONENT_SET' else found

    def _op_set(self, op):
        for name in op.get('targets') or [op['target']]:
            self._assign(self._inside(name) or self.layer(name), op['props'])

    def _inside(self, name):
        """Where the changes of "button/Icon", a layer inside the instance "button", are kept until the instance is drawn."""
        at = name.rfind('/')
        while name not in self.names and at > 0:
            top = self.names.get(name[:at])
            if isinstance(top, Layer) and top.type == 'INSTANCE':
                return top.inside.setdefault(name[at + 1:], Layer('', ''))
            at = name.rfind('/', 0, at)
        return None

    def _op_move(self, op):
        """The layers land side by side in the given order; a position counts the other children, as in the bridge."""
        parent, layers = self.layer(op['parent']), self._targets(op)
        rest = [child for child in parent.children if child not in layers]
        index = op.get('index', len(rest))
        if 'before' in op or 'after' in op:
            index = rest.index(self.layer(op.get('before') or op['after'])) + ('after' in op)
        for layer in layers:
            layer.parent.children.remove(layer)
        for offset, layer in enumerate(layers):
            layer.parent = parent
            parent.children.insert(index + offset, layer)

    def _copy(self, layer, parent):
        made = Layer(self._uid(), layer.type, parent)
        for name in ('props', 'bind', 'modes', 'refs', 'defs', 'values', 'ranges', 'grid', 'scale'):
            setattr(made, name, copy.copy(getattr(layer, name)))
        made.inside = {path: self._copy(row, None) for path, row in layer.inside.items()}
        made.main, made.svg = layer.main, layer.svg
        made.children = [self._copy(child, made) for child in layer.children]
        return made

    def _op_clone(self, op):
        source = self.layer(op['target'])
        made = self._copy(source, None)
        beside = None if 'parent' in op else source.parent.children.index(source) + 1
        self._place(made, self.layer(op['parent']) if 'parent' in op else source.parent, op.get('index', beside))
        self.names[op['as']] = made
        self._assign(made, op.get('props'))

    def _op_delete(self, op):
        for layer in self._targets(op):
            if layer.parent and layer in layer.parent.children:
                layer.parent.children.remove(layer)

    def _combine(self, op, kind):
        layers = self._targets(op)
        parent = self.layer(op['parent']) if 'parent' in op else layers[0].parent
        # Without an index the result takes the place of the topmost source, as in the bridge.
        above = max((parent.children.index(layer) + 1 for layer in layers if layer.parent is parent), default=None)
        made = self._made({**op, 'index': op.get('index', above)}, kind, parent)
        for layer in layers:
            self._place(layer, made)
        self._assign(made, op.get('props'))
        return made

    def _op_group(self, op):
        self._combine(op, 'GROUP')

    def _op_flatten(self, op):
        self._combine(op, 'GROUP')

    def _op_boolean(self, op):
        self.note('Boolean operations are drawn as their separate shapes')
        self._combine(op, 'GROUP')

    def _op_transform_group(self, op):
        self.note('Transform modifiers (repeat, skew) are not shown')
        self._combine(op, 'GROUP')

    def _op_ungroup(self, op):
        group = self.layer(op['target'])
        at = group.parent.children.index(group)
        for offset, child in enumerate(list(group.children)):
            self._place(child, group.parent, at + offset)
        group.parent.children.remove(group)

    def _op_outline_stroke(self, op):
        self.note('An outlined stroke is drawn as the layer it comes from')
        self.names[op['as']] = self.layer(op['target'])

    def _op_rescale(self, op):
        for top in self._targets(op):
            stays = {name: top.props[name] for name in ('x', 'y') if name in top.props}
            self._rescale(top, op['scale'])
            top.props.update(stays)

    @staticmethod
    def _rescale(top, by):
        for layer in top.walk():
            layer.props, layer.ranges = resized(layer, by)
            layer.scale *= by
            for own in layer.inside.values():
                own.props = scaled(own.props, by)

    def _op_text_range(self, op):
        layer = self.layer(op['target'])
        text = layer.props.get('characters', '')
        for row in op['ranges']:
            spans = self._matches(text, row['match'], row.get('occurrence', 1)) if 'match' in row else [(row['start'], row['end'])]
            layer.ranges += [(start, end, row['props']) for start, end in spans]

    @staticmethod
    def _matches(text, wanted, which):
        spans = [(utf16(text[:hit.start()]), utf16(text[:hit.end()])) for hit in re.finditer(re.escape(wanted), text)]
        return spans if which == 'all' else spans[which - 1:which]

    def _op_text_edit(self, op):
        layer = self.layer(op['target'])
        for edit in op['edits']:
            text = layer.props.get('characters', '')
            if 'insert' in edit:
                at = edit.get('at', utf16(text))
                spans, new = [(at, at)], edit['insert']
            elif 'delete' in edit:
                spans, new = [edit['delete']], ''
            else:
                spans, new = self._matches(text, edit['replace'], edit.get('occurrence', 1)), edit['with']
            # New text takes the style of the text before it, unless the edit says AFTER or replaces text.
            joins = 'insert' in edit and edit.get('style') != 'AFTER'
            for start, end in reversed(spans):
                shift = utf16(new) - (end - start)
                move = lambda at: at if at < start or at == start and not (joins and start) else max(start, at + shift)
                layer.ranges = [(move(a), move(b), props) for a, b, props in layer.ranges]
                text = cut_text(text, 0, start) + new + cut_text(text, end, None)
            layer.props['characters'] = text

    # Components -------------------------------------------------------------------------------------

    def _op_component_from(self, op):
        layer = self.layer(op['target'])
        layer.type = 'COMPONENT'
        self.names[op['as']] = layer
        self._assign(layer, op.get('props'))

    def _op_variants(self, op):
        layers = self._targets(op)
        parent = self.layer(op['parent']) if 'parent' in op else layers[0].parent
        made = self._made(op, 'COMPONENT_SET', parent)
        for layer in layers:
            self._place(layer, made)
        made.grid = {'columns': max(1, round(len(layers) ** .5)), 'gap': 24, 'padding': 24, **op.get('grid', {})}
        self._assign(made, op.get('props'))

    def _op_prop_add(self, op):
        owner = self.layer(op['target'])
        fallback = {'BOOLEAN': True, 'TEXT': ''}.get(op['type'])
        owner.defs[op['name']] = {'type': op['type'], 'default': op.get('default', fallback)}
        if op.get('as'):
            self.names[op['as']] = op['name']
        for row in op.get('apply', []):
            self.layer(row['target']).refs[row['field']] = op['name']

    def _op_prop_edit(self, op):
        owner, name = self.layer(op['target']), self._property(op['name'])
        value = op.get('value', {})
        if 'defaultValue' in value:
            owner.defs[name]['default'] = value['defaultValue']
        if 'name' in value:
            owner.defs[value['name']] = owner.defs.pop(name)
            for layer in owner.walk():
                layer.refs = {field: value['name'] if key == name else key for field, key in layer.refs.items()}

    def _op_prop_delete(self, op):
        owner, name = self.layer(op['target']), self._property(op['name'])
        owner.defs.pop(name, None)
        for layer in owner.walk():
            layer.refs = {field: key for field, key in layer.refs.items() if key != name}

    def _property(self, name):
        found = self.names.get(name)
        return re.sub(r'#-?\d+:-?\d+$', '', found if isinstance(found, str) else name)

    def _op_instance_props(self, op):
        for layer in self._targets(op):
            layer.values.update({self._property(name): value for name, value in op['values'].items()})

    def _op_instance_swap(self, op):
        for layer in self._targets(op):
            layer.main = self._component(op['component'])

    def _op_instance_reset(self, op):
        for layer in self._targets(op):
            layer.values, layer.inside = {}, {}
            layer.props = {name: value for name, value in layer.props.items() if name in ('name', 'x', 'y', 'width', 'height') or 'Sizing' in name}

    def _op_instance_detach(self, op):
        layer = self.layer(op['target'])
        main, values = self.source(layer)
        if layer.inside:
            self.note('Changes inside an instance are not drawn after it is detached')
        layer.type, layer.main = 'FRAME', None
        layer.props, layer.bind = overlaid(scaled(main.props, layer.scale), main.bind, layer.props, layer.bind)
        layer.children = [self._copy(child, layer) for child in main.children]
        if layer.scale != 1:
            for child in layer.children:
                self._rescale(child, layer.scale)
        for child in layer.walk():
            for field, key in child.refs.items():
                if field != 'mainComponent' and key in values:
                    child.props[field] = values[key]
        self.names[op['as']] = layer

    def _op_slot_create(self, op):
        layer = self._made({'as': op['as']}, 'SLOT', self.layer(op['target']))
        self._assign(layer, op.get('props'))

    def source(self, layer, outer=None):
        """Main component and property values of an instance, after swaps and variant choices."""
        main = layer.main
        if outer is not None and 'mainComponent' in layer.refs and outer.get(layer.refs['mainComponent']) is not None:
            try:
                main = self._component(outer[layer.refs['mainComponent']])
            except KeyError as missing:
                self.note(f'component {missing.args[0]!r} is not in this document; the one it replaces is drawn')
        owner = main.owner()
        values = {**{name: row['default'] for name, row in owner.defs.items()}, **(layer.values if owner is layer.main.owner() else {})}
        if owner.type == 'COMPONENT_SET':
            wanted = {**variant_of(main.name), **{name: value for name, value in values.items() if name in variant_of(main.name)}}
            main = next((item for item in owner.children if variant_of(item.name) == wanted), main)
        return main, values

    # Styles and variables ---------------------------------------------------------------------------

    def _named(self, rows, name):
        return next((row for row in rows if row.name == name), None)

    def _op_style_create(self, op):
        style = next((row for row in self.styles if row.name == op['name'] and row.kind == op['kind']), None)
        if style is None:
            style = Style(self._uid('S:'), op['kind'], op['name'])
            self.styles.append(style)
        if op.get('as'):
            self.names[op['as']] = style
        self._style_props(style, op.get('props'))

    def _style_props(self, style, props):
        style.props.update({name: value for name, value in (props or {}).items() if name != 'bind'})
        for name, value in ((props or {}).get('bind') or {}).items():
            style.bind.pop(name, None)
            if value is not None:
                style.bind[name] = self.variable(value)

    def _op_style_set(self, op):
        style = self.style(op['style'])
        style.name = op['props'].get('name', style.name)
        self._style_props(style, op['props'])

    def _op_style_delete(self, op):
        self.styles.remove(self.style(op['style']))

    def _op_collection_create(self, op):
        found = self._named(self.collections, op['name'])
        if found is None:
            found = Collection(self._uid('VariableCollectionId:'), op['name'], list(op.get('modes') or ['Mode 1']))
            self.collections.append(found)
        if op.get('as'):
            self.names[op['as']] = found

    def _op_mode_add(self, op):
        modes = self.collection(op['collection']).modes
        if op['name'] not in modes:
            modes.append(op['name'])

    def _mode(self, op):
        """The collection, when it has the mode; one of the open file can have modes that the document does not name."""
        collection = self.collection(op['collection'])
        if op['mode'] not in collection.modes:
            raise KeyError(op['mode'])
        return collection

    def _op_mode_rename(self, op):
        collection = self._mode(op)
        collection.modes[collection.modes.index(op['mode'])] = op['name']
        for row in self.variables:
            if row.collection is collection and op['mode'] in row.values:
                row.values[op['name']] = row.values.pop(op['mode'])

    def _op_mode_remove(self, op):
        self._mode(op).modes.remove(op['mode'])

    def _op_variable_create(self, op):
        collection = self.collection(op['collection'])
        found = next((row for row in self.variables if row.collection is collection and row.name == op['name']), None)
        if found is None:
            found = Variable(self._uid('VariableID:'), op['name'], op['type'], collection)
            self.variables.append(found)
        if op.get('as'):
            self.names[op['as']] = found
        self._values(found, op.get('values'))

    def _values(self, variable, values):
        for mode, value in (values or {}).items():
            if isinstance(value, dict) and '$text' in value:
                value = value['$color' if variable.kind == 'COLOR' else '$text']
            for name in variable.collection.modes if mode == '*' else [mode]:
                variable.values[name] = value

    def _op_variable_set(self, op):
        found = self.variable(op['variable'])
        found.name = op.get('name', found.name)
        self._values(found, op.get('values'))

    def _op_variable_delete(self, op):
        self.variables.remove(self.variable(op['variable']))

    # Expansion --------------------------------------------------------------------------------------

    def expand(self, layer, modes=None, values=None, prefix='', inside=None, scale=1):
        """The layer as it is drawn: instances filled in, component properties and variable modes applied."""
        return View(self, layer, modes or {}, values, prefix, inside or {}, scale)


class View:
    """One drawn layer. ``get`` reads a property after bindings, styles, modes and overrides."""

    def __init__(self, doc, layer, modes, values, prefix, inside, scale):
        self.doc, self.layer, self.type, self.name = doc, layer, layer.type, layer.name
        self.id = f'I{prefix};{layer.id}' if prefix else layer.id
        # A layer in a scaled instance has the size that its component gives it, times ``scale``.
        self.props, self.ranges = (dict(layer.props), layer.ranges) if scale == 1 else resized(layer, scale)
        self.bind, self.scale = dict(layer.bind), scale
        self.svg, self.grid, self.main, self.values = layer.svg, layer.grid, None, None
        self.grown = scale * layer.scale
        explicit, inner, rows = layer.modes, values, layer.children
        if values is not None:
            for field, key in layer.refs.items():
                if field in ('visible', 'characters') and key in values:
                    if field == 'characters' and values[key] != self.props.get('characters'):
                        self.ranges = []
                    self.props[field] = values[key]
        if layer.type == 'COMPONENT':
            inner = {name: row['default'] for name, row in layer.owner().defs.items()}
        if layer.type == 'INSTANCE':
            self.main, inner = doc.source(layer, values)
            self.values = inner
            own = self.props
            self.scale *= layer.scale
            self.grown *= self.main.scale
            self.props, self.bind = overlaid(scaled(self.main.props, self.scale), self.main.bind, own, self.bind)
            self.props['name'] = layer.props.get('name', self.main.owner().name)
            for axis, side in (('layoutSizingHorizontal', 'width'), ('layoutSizingVertical', 'height')):
                if side in own and axis not in own:
                    self.props[axis] = 'FIXED'
            for name in ('x', 'y', 'description', 'layoutPositioning', 'constraints'):
                if name not in own:
                    self.props.pop(name, None)
            explicit = {**self.main.modes, **explicit}
            rows, prefix = self.main.children, self.id.lstrip('I')
            self.name = self.props['name']
        # What is set on this layer from outside its instance; the outermost instance was changed last.
        for own in inside.pop('', ()):
            if own.props.get('textStyle'):
                self.props = {name: value for name, value in self.props.items() if name not in TYPE_PROPS}
            self.props, self.bind = overlaid(self.props, self.bind, own.props, own.bind)
            explicit = {**explicit, **own.modes}
        for path, own in layer.inside.items():
            if scale != 1:
                own = copy.copy(own)
                own.props = scaled(own.props, scale)
            inside[path] = [own, *inside.get(path, ())]
        self.modes = {**modes, **explicit}
        self.style = {}
        for kind in ('textStyle', 'fillStyle', 'strokeStyle', 'effectStyle'):
            if self.props.get(kind) and (style := doc.known_style(self.props[kind])):
                self.style[kind] = style
        self.children = [doc.expand(child, self.modes, inner, prefix, self._below(inside, child.name), self.scale) for child in rows]

    @staticmethod
    def _below(inside, name):
        """The part of ``inside`` that concerns a child. A path may leave out the layers at its start."""
        return {**inside, **{path[len(name) + 1:]: rows for path, rows in inside.items() if path == name or path.startswith(f'{name}/')}} if inside else {}

    def get(self, name, default=None):
        if name in self.bind:
            value = self.doc.resolve(self.bind[name], self.modes)
            if value is not None:
                return value
        if name in self.props:
            return self.props[name]
        source = self.style.get(STYLED.get(name, 'textStyle'))
        return self._styled(source, name, default) if source else default

    def _styled(self, style, name, default=None):
        """A field of a style, which can come from a variable."""
        if name in style.bind and (value := self.doc.resolve(style.bind[name], self.modes)) is not None:
            return value
        return style.props.get('paints' if name in ('fills', 'strokes') else name, default)

    def _bound(self, reference):
        """Value of a variable that a part of a text names, or None with a note."""
        try:
            return self.doc.resolve(self.doc.variable(reference), self.modes)
        except KeyError as missing:
            self.doc.note(f'variable {missing.args[0]!r} is not in this document')

    def flow(self):
        mode = self.get('layoutMode', 'NONE')
        return mode if mode in FLOW else None

    def cross_gap(self):
        """Space between the lines of a wrapping row. Without one of its own it follows the space between the items."""
        own = self.get('counterAxisSpacing')
        return self.get('itemSpacing', 0) if own is None else own

    def shown(self):
        return self.get('visible', True) is not False

    def color(self, value):
        """``(r, g, b, a, variable id or None)`` of a colour field."""
        source = None
        if isinstance(value, dict) and '$var' in value:
            try:
                variable = self.doc.variable(value)
            except KeyError as missing:
                self.doc.note(f'variable {missing.args[0]!r} is not in this document; drawn in magenta')
                return 1, 0, 1, 1, None
            source, value = variable.id, self.doc.resolve(variable, self.modes)
            if isinstance(value, dict) and 'color' in value and 'opacity' in value:
                r, g, b, a, _ = self.color(value['color'])
                share = value['opacity']
                if isinstance(share, dict):
                    try:
                        share = self.doc.resolve(self.doc.variable(share), self.modes)
                    except KeyError as missing:
                        self.doc.note(f'variable {missing.args[0]!r} is not in this document; drawn opaque')
                        share = None
                # Figma keeps this opacity as a percentage.
                value = {'r': r, 'g': g, 'b': b, 'a': a if share is None else share / 100}
        if not isinstance(value, dict) or 'r' not in value:
            return 1, 0, 1, 1, source
        return value['r'], value['g'], value['b'], value.get('a', 1), source

    def paints(self, name):
        """Visible paints with resolved colours, bottom first."""
        own = self.style.get(STYLED[name])
        value = own.props.get('paints') if own else self.get(name)
        return self.resolved(value or [])

    def resolved(self, rows):
        result = []
        for paint in rows:
            if not isinstance(paint, dict) or paint.get('visible') is False:
                continue
            paint = dict(paint)
            if paint.get('type') == 'SOLID':
                r, g, b, a, source = self.color(paint.get('color'))
                paint['color'] = {'r': r, 'g': g, 'b': b}
                paint['opacity'] = paint.get('opacity', 1) * a
                if source:
                    paint['boundVariables'] = {'color': {'type': 'VARIABLE_ALIAS', 'id': source}}
            elif 'gradientStops' in paint:
                stops = []
                for stop in paint['gradientStops']:
                    r, g, b, a, _ = self.color(stop['color'])
                    stops.append({'position': stop['position'], 'color': {'r': r, 'g': g, 'b': b, 'a': a}})
                paint['gradientStops'] = stops
            result.append(paint)
        return result

    def effects(self):
        own = self.style.get('effectStyle')
        rows = own.props.get('effects') if own else self.get('effects')
        result = []
        for effect in rows or []:
            if effect.get('visible') is False:
                continue
            if 'color' in effect:
                r, g, b, a, _ = self.color(effect['color'])
                effect = {**effect, 'color': {'r': r, 'g': g, 'b': b, 'a': a}}
            result.append(effect)
        return result

    def corners(self):
        whole = self.get('cornerRadius', 0)
        return [self.get(name, whole) for name in CORNERS]

    def stroke_sides(self):
        whole = self.get('strokeWeight', 1)
        return [self.get(name, whole) for name in STROKES]

    def segments(self):
        """``[(start, end, text, props)]`` where props are the type settings of that run and the offsets count UTF-16 units, as in Figma."""
        text = str(self.get('characters', ''))
        base = {name: self.get(name, TEXT_DEFAULTS.get(name)) for name in TYPE_PROPS}
        base['fills'] = self.paints('fills')
        base.update({name: self.style.get(name) for name in ('textStyle', 'fillStyle')})
        whole = utf16(text)
        cuts = sorted({0, whole, *(at for start, end, _ in self.ranges for at in (start, end) if 0 <= at <= whole)})
        result = []
        for start, end in zip(cuts, cuts[1:]):
            props = dict(base)
            for a, b, extra in self.ranges:
                if a <= start and end <= b:
                    if 'textStyle' in extra and (style := self.doc.known_style(extra['textStyle'])):
                        props.update({name: self._styled(style, name, TEXT_DEFAULTS.get(name)) for name in TYPE_PROPS}, textStyle=style)
                    props.update({name: value for name, value in extra.items() if name not in ('fills', 'textStyle', 'bind', 'fillStyle')})
                    props.update({name: value for name, item in extra.get('bind', {}).items()
                                  if name in TYPE_PROPS and item is not None and (value := self._bound(item)) is not None})
                    if 'fills' in extra:
                        props.update(fills=self.resolved(extra['fills']), fillStyle=None)
                    if extra.get('fillStyle') and (style := self.doc.known_style(extra['fillStyle'])):
                        props.update(fills=self.resolved(style.props.get('paints') or []), fillStyle=style)
            result.append((start, end, cut_text(text, start, end), props))
        return result or [(0, 0, '', base)]
