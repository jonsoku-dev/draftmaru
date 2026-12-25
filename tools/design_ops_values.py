"""What a design-ops batch knows while it is checked: names, layers, and the rules for one value.

``Values`` resolves references and checks properties against the contract, the typings and the layout
rules that Figma enforces at run time. ``design_ops_rules`` adds the rules of each operation.
"""
from __future__ import annotations

import math
import re

from design_ops_sugar import SUGAR, is_ref, is_var, number
from design_ops_types import check_number, contract, listing, nearest, show, typings

NODE_ID = re.compile(r'I?-?\d+:-?\d+(?:;-?\d+:-?\d+)*')
NAME = re.compile(r'[A-Za-z][A-Za-z0-9_./-]{0,79}')
KEY_REF = re.compile(r'key:[0-9a-fA-F]{40}')
IDS = {'variable': re.compile(r'VariableID:.+'), 'collection': re.compile(r'VariableCollectionId:.+'), 'style': re.compile(r'S:.+')}
FLOW = ('HORIZONTAL', 'VERTICAL')
AUTO_LAYOUT_PROPS = frozenset(
    'layoutWrap paddingTop paddingRight paddingBottom paddingLeft itemSpacing counterAxisSpacing primaryAxisAlignItems '
    'counterAxisAlignItems counterAxisAlignContent itemReverseZIndex strokesIncludedInLayout'.split())
GRID_PROPS = frozenset('gridRowCount gridColumnCount gridRowSizes gridColumnSizes gridAutoTracks gridItemsPositioning '
                       'gridRowGap gridColumnGap'.split())
GRID_CHILD_PROPS = frozenset('gridCell gridRowSpan gridColumnSpan gridChildHorizontalAlign gridChildVerticalAlign'.split())
# (property, minimum, maximum, whole number)
PROP_RANGES = {name: row for names, *row in (
    ('opacity cornerSmoothing innerRadius', 0, 1, False),
    ('width height', .01, None, False), ('minWidth maxWidth minHeight maxHeight', .0001, None, False),
    ('paddingTop paddingRight paddingBottom paddingLeft gridRowGap gridColumnGap counterAxisSpacing cornerRadius topLeftRadius '
     'topRightRadius bottomLeftRadius bottomRightRadius strokeWeight strokeTopWeight strokeRightWeight strokeBottomWeight '
     'strokeLeftWeight strokeMiterLimit paragraphSpacing paragraphIndent listSpacing', 0, None, False),
    ('fontSize', 1, None, False), ('gridRowCount gridColumnCount gridRowSpan gridColumnSpan maxLines', 1, None, True),
    ('pointCount', 3, None, True), ('numberOfFixedChildren indentation', 0, None, True), ('layoutGrow', 0, 1, True),
    ('scaleFactor', .01, None, False)) for name in names.split()}
BIND_TYPES = {'characters': 'STRING', 'visible': 'BOOLEAN', 'fontFamily': 'STRING', 'fontStyle': 'STRING'}


class DesignOpsError(ValueError):
    """The document cannot run. ``errors`` holds ``{op, path, message}`` rows."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__('\n'.join(f"{row['path']}: {row['message']}" for row in errors))


class Node:
    """What the batch knows about one layer. ``props`` is complete only when ``fresh`` is true."""

    def __init__(self, kind=None, parent=None, fresh=False, props=None):
        self.kind, self.parent, self.fresh, self.props = kind, parent, fresh, props or {}
        self.gone = None
        self.cells = {}  # child of a grid -> (row, column, whether Figma chose it), or None when it is not known
        self.whole = fresh  # the batch knows every child
        self.keyed = False  # an earlier run can have made it, so the file can hold more than this document says
        self.source = None  # the component of an instance
        self.properties = {}  # component properties by name, or None when the batch renames or removes some

    def layout(self):
        """Return the layout mode, or None when it is not known."""
        if 'layoutMode' in self.props:
            return self.props['layoutMode']
        if self.kind == 'INSTANCE' and self.source is not None and self.source.kind == 'COMPONENT':
            return self.source.layout()
        if self.kind in ('PAGE', 'SECTION', 'GROUP', 'TRANSFORM_GROUP', 'BOOLEAN_OPERATION') or self.fresh:
            return 'NONE'
        return None


def utf16(text):
    """JavaScript counts UTF-16 units, so ranges must too."""
    return len(text.encode('utf-16-le')) // 2

class Values:
    """Names, layers and value checks. Problems are collected, never raised."""

    def __init__(self):
        self.contract, self.types = contract(), typings()
        self.errors, self.warnings = [], []
        self.paths = []
        self.refs, self.nodes = {}, {'page': Node('PAGE')}
        self.names = {}  # (kind, name) -> "as" names of the style, variable or collection that this batch creates
        self.declared = {}
        self.assets = {}
        self.at = None
        self.hollow = []  # layers that FILL a parent that hugs

    # Reporting -------------------------------------------------------------------------------------

    def error(self, path, message):
        source = re.match(r'ops\[(\d+)\]', path)
        self.errors.append({'op': int(source[1]) if source else None, 'path': path, 'message': message})

    def warn(self, code, path, message):
        self.warnings.append({'code': code, 'path': path, 'message': message})
    # References ------------------------------------------------------------------------------------

    def _unknown(self, name, path, what, options=()):
        if name in self.declared:
            self.error(path, f"'{name}' is declared later, by {self.paths[self.declared[name]]}; move that operation up")
        else:
            self.error(path, f"unknown {what} {show(name)}{nearest(name, options or self.refs)}")

    def node(self, name, path, kinds=None):
        """Resolve a target string and return its Node, or None after reporting a problem."""
        if is_ref(name) and '$ref' in name:
            self.error(path, f"takes a plain string: {show(name['$ref'])}")
            return None
        if not isinstance(name, str):
            self.error(path, f'needs a node id such as "12:3" or a name from "as", got {show(name)}')
            return None
        if name == 'page':
            node = self.nodes['page']
        elif name == 'selection':
            node = self.nodes.setdefault(name, Node())  # what the user has selected when the batch runs
        elif NODE_ID.fullmatch(name):
            node = self.nodes.setdefault(name, Node())
        elif self._inside(name):
            node = self.nodes.setdefault(name, Node())
        elif name in self.refs:
            ref = self.refs[name]
            if ref['kind'] != 'node':
                self.error(path, f"'{name}' is a {ref['kind']}, not a layer")
                return None
            node = ref['node']
        else:
            self._unknown(name, path, 'layer')
            return None
        if node.gone:
            self.error(path, f"'{name}' no longer exists: {node.gone}")
            return None
        if kinds and node.kind and node.kind not in kinds:
            self.error(path, f"needs {' or '.join(kinds) if len(kinds) <= 6 else 'a layer that supports this'}; '{name}' is {node.kind}")
            return None
        return node

    def _inside(self, name):
        """"button/Icon" is a layer inside the instance "button"; only Figma knows which layers it has."""
        at = name.rfind('/')
        while name not in self.refs and at > 0:
            start = name[:at]
            if start in self.refs or NODE_ID.fullmatch(start):
                base = self.refs.get(start, {}).get('node') or self.nodes.get(start) or Node()
                return at + 1 < len(name) and not base.fresh and base.gone is None and self.refs.get(start, {'kind': 'node'})['kind'] == 'node'
            at = name.rfind('/', 0, at)
        return False

    def _created(self, kind, name, accept=None):
        """The ``as`` names of what this batch creates under this name. Styles of different types can share one."""
        found = self.names.get((kind, name), []) if isinstance(name, str) else []
        return [item for item in found if accept and self.refs.get(item, {}).get('type') in accept] or found

    def named(self, value, kind, path, accept=None, library=None):
        """Check a style, variable or collection reference given as a string or an object."""
        library = kind != 'collection' if library is None else library
        name = next(iter(value.values())) if is_ref(value) else value
        if not isinstance(name, str) or not name:
            self.error(path, f'needs the name, id, "key:..." or "as" name of a {kind}')
            return None
        ref = self.refs.get(name)
        if ref is None:
            local = self._created(kind, name, accept)
            if len(local) > 1:
                self.error(path, f'{len(local)} {kind}s of this batch are named {show(name)}; give the "as" name of one')
                return None
            if local:
                return self.refs[local[0]]
            if IDS[kind].fullmatch(name) or library and KEY_REF.fullmatch(name):
                return None
            if name.startswith('key:') and not library:
                self.error(path, 'a library collection has to be extended first (collection-extend), or bind its variables by "key:..."')
            elif name.startswith('key:'):
                self.error(path, '"key:" needs the 40-digit hexadecimal library key')
            elif name in self.declared or kind == 'variable' and '/' not in name:
                self._unknown(name, path, kind)
            return None
        if ref['kind'] != kind or accept and ref.get('type') not in accept:
            wanted = f"{' or '.join(accept)} {kind}" if accept else kind
            self.error(path, f"'{name}' is a {ref.get('type', '')} {ref['kind']}; this needs a {wanted}".replace('a  ', 'a '))
            return None
        return ref

    def _local(self, value, kind, accept=None):
        """Swap a path to something this batch creates for its ``as`` name, which resolves without a lookup."""
        key = next(iter(value)) if is_ref(value) else None
        name = value[key] if key else value
        local = self._created(kind, name, accept)
        if len(local) != 1 or name in self.refs:
            return value
        return {key: local[0]} if key else local[0]

    def _swap_locals(self, value, accept=None):
        if is_ref(value):
            kind = {'$var': 'variable', '$style': 'style'}.get(next(iter(value)))
            return self._local(value, kind, accept) if kind else value
        if isinstance(value, dict):
            return {key: self._swap_locals(item, (self.contract['props'].get(key, {}).get('style'),)) for key, item in value.items()}
        if isinstance(value, list):
            return [self._swap_locals(item) for item in value]
        return value

    def reference(self, path, key, name, wanted):
        """Check one ``$...`` object found inside a value."""
        if key == '$var':
            self.named(name, 'variable', path, (wanted,) if wanted else None)
        elif key == '$style':
            self.named(name, 'style', path)
        elif key in ('$image', '$video'):
            asset = self.assets.get(name)
            if asset is None or asset['kind'] != key[1:]:
                self.error(path, f'no {key[1:]} asset {show(name)}; add it to "images"{nearest(name, self.assets)}')
        elif name != 'page' and name not in self.refs and not NODE_ID.fullmatch(name) and not any(
                pattern.fullmatch(name) for pattern in IDS.values()):
            self._unknown(name, path, 'name')

    def declare(self, name, path, kind, **info):
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in ('page', 'selection'):
            self.error(f'{path}.as', 'needs 1-80 letters, digits, "_", ".", "/" or "-", starting with a letter; "page" and "selection" are reserved')
        elif name in self.refs:
            self.error(f'{path}.as', f"'{name}' is already declared by {self.refs[name]['path']}")
        else:
            self.refs[name] = {'kind': kind, 'path': path, **info}

    # Values ----------------------------------------------------------------------------------------

    def value(self, name, value, spec, path):
        """Check one canonical property value."""
        if value is None:
            if not spec.get('nullable') and name != 'bind':
                self.error(path, 'cannot be null')
            return
        kind = spec['value']
        if is_var(value) and kind != 'styleRef':
            fields = [*self.contract['bindable']['node'], *self.contract['bindable']['text']]
            self.error(path, f'Figma cannot bind a variable to {name}; bindable: {listing(fields, 40)}')
        elif kind == 'number':
            if not number(value):
                self.error(path, f'needs a number, got {show(value)}')
            elif name in PROP_RANGES:
                check_number(value, *PROP_RANGES[name], path, self.error)
        elif kind in ('string', 'boolean'):
            if not isinstance(value, str if kind == 'string' else bool):
                self.error(path, f'needs a {kind}, got {show(value)}')
            elif name == 'name' and not value:
                self.error(path, 'cannot be empty')
        elif kind == 'enum':
            if value not in spec['enum']:
                self.error(path, f"{show(value)} is not allowed; use one of {listing(spec['enum'])}{nearest(value, spec['enum'])}")
        elif kind == 'styleRef':
            if not is_ref(value) or '$style' not in value:
                self.error(path, 'needs {"$style": "Name"}')
            else:
                self.named(value, 'style', path, (spec['style'],))
        elif kind == 'bindings':
            self._bindings(value, path)
        elif kind == 'modes':
            self._modes(value, path)
        elif name == 'gridCell':
            if not isinstance(value, list) or len(value) != 2 or any(type(item) is not int or item < 0 for item in value):
                self.error(path, 'needs [row, column], both counted from 0')
        else:
            self.types.check(value, spec['shape'], path, self.error, self.reference)
            self._deep(name, value, path)

    def _bindings(self, value, path, fields=None):
        if not isinstance(value, dict) or not value:
            self.error(path, 'needs {"field": {"$var": "Collection/name"} | null}')
            return
        fields = fields or [*self.contract['bindable']['node'], *self.contract['bindable']['text']]
        for field, item in value.items():
            where = f'{path}.{field}'
            if field not in fields:
                self.error(where, f'cannot be bound; bindable: {listing(fields, 40)}{nearest(field, fields)}')
            elif item is not None and not is_var(item):
                self.error(where, 'needs {"$var": "Collection/name"} or null')
            elif item is not None:
                self.named(item, 'variable', where, (BIND_TYPES.get(field, 'FLOAT'),))

    def _modes(self, value, path):
        if not isinstance(value, dict) or not value:
            self.error(path, 'needs {"Collection": "Mode" | null}')
            return
        for name, mode in value.items():
            ref = self.named(name, 'collection', path)
            if mode is not None and not isinstance(mode, str):
                self.error(f'{path}.{name}', 'needs a mode name or null')
            elif ref and ref['modes'] is not None and mode is not None and mode not in ref['modes']:
                self.error(f'{path}.{name}', f"has no mode '{mode}'; modes: {listing(ref['modes'])}{nearest(mode, ref['modes'])}")

    def _deep(self, name, value, path):
        """Rules that the declarations cannot express."""
        if name == 'vectorNetwork' and isinstance(value, dict):
            vertices, segments, regions = (value[key] if isinstance(value.get(key), list) else [] for key in ('vertices', 'segments', 'regions'))
            count = len(vertices)
            for index, segment in enumerate(segments):
                for end in ('start', 'end'):
                    at = segment.get(end) if isinstance(segment, dict) else None
                    if type(at) is int and at >= count:
                        self.error(f'{path}.segments[{index}].{end}', f'vertex {at} does not exist; there are {count}')
            for index, region in enumerate(regions):
                for loop in region['loops'] if isinstance(region, dict) and isinstance(region.get('loops'), list) else []:
                    for at in loop if isinstance(loop, list) else []:
                        if type(at) is not int or not 0 <= at < len(segments):
                            self.error(f'{path}.regions[{index}].loops', f'segment {show(at)} does not exist; there are {len(segments)}')
        elif name == 'vectorPaths' and isinstance(value, list):
            for index, item in enumerate(value):
                self._path_data(item.get('data') if isinstance(item, dict) else None, f'{path}[{index}].data')
        elif name == 'complexStrokeProperties' and isinstance(value, dict) and value.get('brushName') == 'CUSTOM':
            self.error(f'{path}.brushName', 'custom brushes can be read but not set; use a built-in brush')
        elif name == 'transform3d' and isinstance(value, dict) and value.get('type') == 'FREEFORM':
            self.error(f'{path}.type', 'FREEFORM can be read but not set; use FIXED_ORDER')
        elif name == 'annotations' and isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, dict) and 'label' in item and 'labelMarkdown' in item:
                    self.error(f'{path}[{index}]', 'takes either label or labelMarkdown')
                elif item == {}:
                    self.error(f'{path}[{index}]', 'needs label, labelMarkdown or properties')
        elif name == 'documentationLinks' and isinstance(value, list):
            if len(value) > 1:
                self.error(path, 'Figma keeps one documentation link')
            for index, item in enumerate(value):
                self._url(item.get('uri') if isinstance(item, dict) else None, f'{path}[{index}].uri')
        elif name == 'reactions' and isinstance(value, list):
            for index, item in enumerate(value):
                self._reaction(item, f'{path}[{index}]')
        elif name == 'layoutGrids' and isinstance(value, list):
            for index, item in enumerate(value):
                for alignment, field in (('STRETCH', 'sectionSize'), ('CENTER', 'offset')):
                    if isinstance(item, dict) and item.get('alignment') == alignment and field in item:
                        self.warn('layout-grid-conflict', f'{path}[{index}].{field}', f'has no effect with "alignment": "{alignment}"')
        elif name in ('gridRowSizes', 'gridColumnSizes') and isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, dict) and item.get('type') == 'FIXED' and 'value' not in item:
                    self.error(f'{path}[{index}]', "a FIXED track needs 'value'")
        elif name == 'prototypeBackgrounds' or name == 'backgrounds' and isinstance(value, list):
            if len(value) > 1 or value and isinstance(value[0], dict) and value[0].get('type') != 'SOLID':
                self.error(path, 'takes one solid colour')
        elif name == 'relativeTransform' and isinstance(value, list) and len(value) == 2:
            if all(isinstance(row, list) and len(row) == 3 and all(map(number, row)) for row in value) and any(
                    abs(math.hypot(value[0][axis], value[1][axis]) - 1) > .01 for axis in (0, 1)):
                self.error(path, 'cannot scale; its axes must have length 1. Use w, h or rescale')
        if name in ('fills', 'strokes', 'paints') and isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, dict) and item.get('type') in ('IMAGE', 'VIDEO') and number(item.get('rotation')) and item['rotation'] % 90:
                    self.error(f'{path}[{index}].rotation', 'must be a multiple of 90')

    def _path_data(self, data, path):
        """Figma reads absolute M, L, Q, C and Z with single spaces."""
        if not isinstance(data, str):
            return
        need = {'M': 2, 'L': 2, 'Q': 4, 'C': 6, 'Z': 0}
        tokens = data.split()
        index = 0
        while index < len(tokens):
            count = need.get(tokens[index])
            if count is None:
                self.error(path, f'cannot read {show(tokens[index])}; use absolute M, L, Q, C and Z with spaces between numbers, or create an SVG')
                return
            numbers = tokens[index + 1:index + 1 + count]
            if len(numbers) < count or any(re.fullmatch(r'-?\d*\.?\d+(?:e-?\d+)?', item) is None for item in numbers):
                self.error(path, f'{tokens[index]} needs {count} numbers')
                return
            index += 1 + count
        if tokens and tokens[0] != 'M':
            self.error(path, 'must start with M')

    def _reaction(self, item, path):
        actions = item.get('actions') if isinstance(item, dict) else None
        if isinstance(item, dict) and 'action' in item:
            self.error(f'{path}.action', 'is deprecated; use "actions": [...]')
        for index, action in enumerate(actions if isinstance(actions, list) else ()):
            if not isinstance(action, dict):
                continue
            where = f'{path}.actions[{index}]'
            if action.get('type') == 'URL':
                self._url(action.get('url'), f'{where}.url')
            transition = action.get('transition')
            if isinstance(transition, dict) and action.get('navigation') == 'SCROLL_TO' and transition.get('type') not in ('SCROLL_ANIMATE', None):
                self.error(f'{where}.transition', 'scroll-to takes SCROLL_ANIMATE or null')
            if isinstance(transition, dict) and number(transition.get('duration')) and transition['duration'] > 20:
                self.warn('long-transition', f'{where}.transition.duration', 'the canonical duration is in seconds; this is very long')

    def _url(self, value, path):
        if not isinstance(value, str) or not re.fullmatch(r'(https?://|mailto:)\S+', value):
            self.error(path, 'needs an absolute http(s) or mailto URL')

    # Properties ------------------------------------------------------------------------------------

    def props(self, op, path, nodes):
        """Check node properties for every target and update what is known about them."""
        props = op.get('props')
        if props is None:
            return
        table = self.contract['props']
        self._text_hug(props, nodes, f'{path}.props')
        for name in list(props):
            where = f'{path}.props.{name}'
            if name not in table:
                self._unknown_prop(name, where, table)
                del props[name]
                continue
            for node in nodes:
                if node.kind and node.kind not in table[name]['on']:
                    refused = self.contract['refusedProps'].get(node.kind, {}).get(name)
                    self.error(where, f"cannot be set on {node.kind}: {refused}" if refused else
                               f"does not exist on {node.kind}; it works on {listing(table[name]['on'])}")
                    break
            else:
                self.value(name, props[name], table[name], where)
                if name == 'bind' and isinstance(props[name], dict):
                    self._bind_owners(props[name], nodes, where)
        order = {name: index for index, name in enumerate(table)}
        op['props'] = dict(sorted(props.items(), key=lambda item: order[item[0]]))
        for node in nodes:
            before = dict(node.props)
            node.props.update(props)
            self._layout(node, props, before, f'{path}.props', len(nodes) > 1)

    def _bind_owners(self, value, nodes, path):
        for field in value:
            owners = ('TEXT', 'TEXT_PATH') if field in ('fontFamily', 'fontStyle', 'fontWeight') else self.contract['props'].get(field, {}).get('on')
            wrong = owners and next((node.kind for node in nodes if node.kind and node.kind not in owners), None)
            if wrong:
                self.error(f'{path}.{field}', f'does not exist on {wrong}; it works on {listing(owners)}')

    def _text_hug(self, props, nodes, path):
        """Outside auto layout Figma takes no HUG for a text; its resize mode does the same. The plugin does this for existing texts."""
        wide, high = props.get('layoutSizingHorizontal'), props.get('layoutSizingVertical')
        if 'HUG' not in (wide, high) or 'FILL' in (wide, high) or any(
                node.kind != 'TEXT' or not node.fresh or node.parent is None or node.parent.layout() != 'NONE' for node in nodes):
            return
        bound = props['bind'] if isinstance(props.get('bind'), dict) else {}
        if wide == 'HUG' and (high == 'FIXED' or {'height'} & (set(props) | set(bound))):
            self.error(f'{path}.layoutSizingHorizontal', 'a text outside auto layout hugs both axes or only its height; remove "h", or give "w" a number')
        grows = wide == 'HUG' or wide is None and 'width' not in props and 'width' not in bound
        for name in ('layoutSizingHorizontal', 'layoutSizingVertical'):
            props.pop(name, None)
        props['textAutoResize'] = 'WIDTH_AND_HEIGHT' if grows else 'HEIGHT'

    def _hollow(self, made):
        """FILL inside a parent that hugs works across the flow when another child gives the parent its size."""
        for node, parent, path, side, name in self.hollow:
            across = (parent.layout() == 'HORIZONTAL') == (side == 'height')
            sized = [other for _, other in made if other.parent is parent and other is not node and other.gone is None and other.props.get('visible') is not False
                     and other.props.get('layoutPositioning') != 'ABSOLUTE' and other.props.get(name) != 'FILL']
            if not across or not sized and parent.fresh:
                self.warn('fill-in-hug', path, f'the parent hugs its content, so FILL collapses; give the parent a {side}'
                          + (', or put a layer with a size beside it' if across else ''))

    def _unknown_prop(self, name, path, table):
        excluded = self.contract['excludedProps'].get(name)
        if excluded:
            self.error(path, f'cannot be set: {excluded}')
        else:
            self.error(path, f'unknown property{nearest(name, [*table, *SUGAR])}')

    def _layout(self, node, props, before, path, many):
        """Check rules that Figma enforces at run time, as far as the batch can prove them."""
        mode = node.layout()
        parent = node.parent
        around = parent.layout() if parent else None
        known = node.props
        absolute = known.get('layoutPositioning') == 'ABSOLUTE'
        in_flow = around in (*FLOW, 'GRID')
        bound = props.get('bind') or {}
        given = {*props, *(field for field, item in bound.items() if item is not None)} if isinstance(bound, dict) else set(props)
        if node.kind == 'SLOT' and mode == 'GRID':
            self.error(f'{path}.layoutMode', 'a slot cannot use GRID')
        if mode == 'NONE' and (stray := sorted(given & (AUTO_LAYOUT_PROPS | GRID_PROPS))):
            self.error(f'{path}.{stray[0]}', f"needs auto layout; add \"layout\": \"{'grid' if stray[0] in GRID_PROPS else 'column'}\"")
        elif mode in FLOW and (stray := sorted(given & GRID_PROPS)):
            self.error(f'{path}.{stray[0]}', 'needs "layout": "grid"')
        elif mode == 'GRID' and (stray := sorted(given & {'layoutWrap', 'counterAxisAlignContent', 'itemSpacing', 'counterAxisSpacing'})):
            self.error(f'{path}.{stray[0]}', 'does not apply to a grid; use gridRowGap and gridColumnGap')
        if mode in ('VERTICAL', 'GRID') and known.get('counterAxisAlignItems') == 'BASELINE' and given & {'layoutMode', 'counterAxisAlignItems'}:
            self.error(f'{path}.counterAxisAlignItems', 'BASELINE works only in a row')
        if mode in FLOW and node.fresh and known.get('layoutWrap', 'NO_WRAP') != 'WRAP':
            for name in ('counterAxisSpacing', 'counterAxisAlignContent'):
                if name in given and known.get(name) not in (None, 'AUTO'):
                    self.error(f'{path}.{name}', 'needs "layoutWrap": "WRAP"')
        if known.get('gridAutoTracks') == 'ROWS' and 'gridRowCount' in given:
            self.error(f'{path}.gridRowCount', 'cannot be set while gridAutoTracks is ROWS')
        if mode == 'GRID':
            self._grid_tracks(node, given, path)
        elif 'layoutMode' in props:
            self._forget_cells(node)
        if 'layoutGrids' in props:
            self._guides(node, props, path)
        for axis, side in (('Horizontal', 'width'), ('Vertical', 'height')):
            name = f'layoutSizing{axis}'
            sizing = known.get(name)
            if name in props and sizing == 'FILL':
                if around == 'NONE':
                    self.error(f'{path}.{name}', 'FILL needs an auto-layout parent')
                elif absolute:
                    self.error(f'{path}.{name}', 'an ABSOLUTE layer cannot FILL')
                elif parent and parent.props.get(name) == 'HUG' and around in FLOW:
                    self.hollow.append((node, parent, f'{path}.{name}', side, name))
            elif name in props and sizing == 'HUG' and mode == 'NONE' and node.kind not in ('TEXT', None):
                self.error(f'{path}.{name}', 'HUG needs auto layout on this layer, or a TEXT layer')
            if side in given and name in given and sizing != 'FIXED' and not many:
                self.error(f'{path}.{side}', f'conflicts with {name} {sizing}')
            if mode == 'GRID' and sizing == 'HUG':
                tracks = known.get('gridColumnSizes' if side == 'width' else 'gridRowSizes')
                if tracks is None and node.fresh or any(isinstance(track, dict) and track.get('type') == 'FLEX' for track in tracks or ()):
                    self.error(f'{path}.{name if name in props else min(given)}', f'a grid with FLEX tracks cannot HUG its {side}')
            low, high = known.get(f'min{side.title()}'), known.get(f'max{side.title()}')
            if number(low) and number(high) and low > high:
                self.error(f'{path}.min{side.title()}', f'is larger than max{side.title()} ({high})')
        limits = sorted(given & {'minWidth', 'maxWidth', 'minHeight', 'maxHeight'})
        if limits and mode == 'NONE' and around == 'NONE':
            self.error(f'{path}.{limits[0]}', 'works only on auto-layout frames and their direct children')
        if absolute and 'layoutPositioning' in props and around == 'NONE':
            self.error(f'{path}.layoutPositioning', 'ABSOLUTE needs an auto-layout parent; here x and y already position the layer')
        if in_flow and not absolute and before.get('layoutPositioning') != 'ABSOLUTE' and parent.fresh:
            stray = sorted(given & {'x', 'y', 'relativeTransform'})
            if stray:
                self.error(f'{path}.{stray[0]}', 'has no effect inside auto layout; use order, gap and padding, or "layoutPositioning": "ABSOLUTE"')
            if 'constraints' in props:
                self.warn('unused-constraints', f'{path}.constraints', 'constraints apply only to ABSOLUTE layers inside auto layout')
        stray = sorted(given & GRID_CHILD_PROPS)
        if stray and around in ('NONE', *FLOW):
            self.error(f'{path}.{stray[0]}', 'needs a parent with "layout": "grid"')
        elif stray and around == 'GRID':
            self._grid_cell(node, parent, path, props)
        if node.kind == 'TEXT' and node.fresh and known.get('maxLines') is not None and known.get('textTruncation') == 'DISABLED':
            self.error(f'{path}.maxLines', 'needs "textTruncation": "ENDING"')
        if known.get('variableWidthStrokeProperties') and (known.get('complexStrokeProperties') or {}).get('type') == 'DYNAMIC':
            self.error(f'{path}.variableWidthStrokeProperties', 'cannot be combined with a DYNAMIC stroke')
        if 'devStatus' in props and parent and parent.kind not in (None, 'PAGE', 'SECTION'):
            self.error(f'{path}.devStatus', 'can only be set directly under a page or section')

    # Grids -----------------------------------------------------------------------------------------

    @staticmethod
    def _forget_cells(grid):
        """Figma places or numbers the children itself from here on."""
        grid.cells.clear()
        grid.whole = False

    @staticmethod
    def _taken(grid):
        """Return the cells in use as ``{(row, column): (layer, whether Figma chose the place)}``."""
        found = {}
        for node, place in grid.cells.items():
            spans = [node.props.get(name, 1) for name in ('gridRowSpan', 'gridColumnSpan')]
            if place and node.gone is None and node.parent is grid and node.props.get('layoutPositioning') != 'ABSOLUTE' and all(type(span) is int and span < 200 for span in spans):
                for row in range(place[0], place[0] + spans[0]):
                    for column in range(place[1], place[1] + spans[1]):
                        found.setdefault((row, column), (node, place[2]))
        return found

    def _enter_grid(self, node, known=True):
        """Figma puts a new child into the first free cell, row by row; its own cell and spans come after that."""
        grid = node.parent
        if grid is None or grid.layout() != 'GRID':
            return
        rows, columns = grid.props.get('gridRowCount'), grid.props.get('gridColumnCount')
        cell = None
        if known and grid.whole and type(columns) is int and columns > 0 and grid.props.get('gridItemsPositioning') != 'ROW_AUTO_FLOW':
            taken = self._taken(grid)
            cell = next(place for place in (divmod(index, columns) for index in range(len(taken) + 1)) if place not in taken)
            if cell[0] and grid.props.get('gridAutoTracks') != 'ROWS' and not (type(rows) is int and cell[0] < rows):
                cell = None  # the grid is full, and the typings do not say where the layer goes
        grid.whole = grid.whole and cell is not None
        grid.cells[node] = cell and (*cell, True)

    def _grid_cell(self, node, grid, path, props):
        given = [name for name in ('gridCell', 'gridRowSpan', 'gridColumnSpan') if name in props]
        if not given:
            return
        if node.props.get('layoutPositioning') == 'ABSOLUTE':
            self.error(f'{path}.{given[0]}', 'an ABSOLUTE layer takes no cell of the grid')
            return
        cell, spans = props.get('gridCell'), [node.props.get(name, 1) for name in ('gridRowSpan', 'gridColumnSpan')]
        if grid.props.get('gridItemsPositioning') == 'ROW_AUTO_FLOW':
            if cell is not None:
                self.error(f'{path}.gridCell', 'cannot be set while the grid uses ROW_AUTO_FLOW')
        elif isinstance(cell, list) and len(cell) == 2 and all(type(item) is int for item in cell):
            grid.cells[node] = (*cell, False)
        place = grid.cells.get(node)
        if any(type(span) is not int for span in spans):
            return
        for axis, (name, count_name, word) in enumerate((('gridRowSpan', 'gridRowCount', 'taller'), ('gridColumnSpan', 'gridColumnCount', 'wider'))):
            count = grid.props.get(count_name)
            if type(count) is not int or axis == 0 and grid.props.get('gridAutoTracks') == 'ROWS':
                continue
            if spans[axis] > count and name in props:
                self.error(f'{path}.{name}', f'is {word} than the grid ({count_name} {count})')
                return
            if place and place[axis] + spans[axis] > count:
                self._cell_problem(grid, place[2], f"{path}.{'gridCell' if cell is not None else name if name in props else given[0]}",
                                   f'cell {list(place[:2])} with span {spans} is outside the grid ({count_name} {count})')
                return
        if place and all(span < 200 for span in spans):
            held = grid.cells.pop(node)
            taken = self._taken(grid)
            grid.cells[node] = held
            for spot in ((row, column) for row in range(place[0], place[0] + spans[0]) for column in range(place[1], place[1] + spans[1])):
                if spot in taken:
                    self._cell_problem(grid, place[2] or taken[spot][1], f'{path}.{given[0]}', f'cell {list(spot)} is already taken')
                    return

    def _cell_problem(self, grid, chosen, path, message):
        if chosen:
            message += '; a layer without a gridCell takes the first free cell, so give every layer of this grid one'
        # A keyed grid can be in the file already, with its layers in other cells than Figma would choose now.
        if chosen and grid.keyed:
            self.warn('grid-cell-conflict', path, message)
        else:
            self.error(path, message)

    def _grid_tracks(self, node, given, path):
        known = node.props
        for axis, (count_name, sizes_name) in enumerate((('gridRowCount', 'gridRowSizes'), ('gridColumnCount', 'gridColumnSizes'))):
            count, sizes = known.get(count_name), known.get(sizes_name)
            if type(count) is not int or axis == 0 and known.get('gridAutoTracks') == 'ROWS':
                continue
            if isinstance(sizes, list) and len(sizes) != count:
                if sizes_name in given:
                    self.error(f'{path}.{sizes_name}', f'has {len(sizes)} tracks, and {count_name} is {count}')
                else:
                    known[sizes_name] = [*sizes, *[{'type': 'FLEX'}] * count][:count]  # Figma adds flexible tracks at the end
            if count_name in given and (lost := next((spot for spot in self._taken(node) if spot[axis] >= count), None)):
                self.error(f'{path}.{count_name}', f'leaves out cell {list(lost)}, which holds a layer')
        if known.get('gridItemsPositioning') == 'ROW_AUTO_FLOW':
            self._forget_cells(node)

    def _guides(self, node, props, path):
        """Layout guides that Figma ignores or cannot show at the size of the layer."""
        if props.get('gridStyle') and props['layoutGrids']:
            self.warn('layout-grid-conflict', f'{path}.layoutGrids', 'replaces the grids of gridStyle and detaches the style; give one of them')
        for index, grid in enumerate(props['layoutGrids'] if isinstance(props['layoutGrids'], list) else ()):
            if not isinstance(grid, dict) or grid.get('pattern') not in ('ROWS', 'COLUMNS'):
                continue
            side = 'width' if grid['pattern'] == 'COLUMNS' else 'height'
            size, count, gutter = node.props.get(side), grid.get('count'), grid.get('gutterSize')
            offset, section = grid.get('offset', 0), grid.get('sectionSize')
            stretch = grid.get('alignment') == 'STRETCH'
            if not all(map(number, (size, count, gutter))) or not number(offset) or node.props.get(f"layoutSizing{'Horizontal' if side == 'width' else 'Vertical'}", 'FIXED') != 'FIXED':
                continue
            used = gutter * (count - 1) + (2 * offset if stretch else 0 if grid.get('alignment') == 'CENTER' else offset)
            if stretch and used >= size:
                self.warn('layout-grid-conflict', f'{path}.layoutGrids[{index}]', f'leaves no room for the {side} of its {count} sections: gutters and offsets take {used:g} of {size:g}')
            elif not stretch and number(section) and used + section * count > size:
                self.warn('layout-grid-conflict', f'{path}.layoutGrids[{index}]', f'needs {used + section * count:g} and the layer has a {side} of {size:g}')
