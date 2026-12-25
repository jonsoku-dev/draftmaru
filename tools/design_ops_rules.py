"""The rules of each design-ops operation: what it needs, what it makes and what stops existing."""
from __future__ import annotations

import json
import re

from design_ops_sugar import EASINGS, Skip, easing, is_ref, is_var, number, parse_color, variable_value
from design_ops_types import check_number, listing, nearest, show
from design_ops_values import KEY_REF, Node, Values, utf16
import runtime_limits

LIMITS = runtime_limits.LIMITS['designOps']
MAX_ERRORS = 40
SCOPES = {
    'COLOR': 'ALL_SCOPES ALL_FILLS FRAME_FILL SHAPE_FILL TEXT_FILL STROKE_COLOR EFFECT_COLOR',
    'FLOAT': 'ALL_SCOPES TEXT_CONTENT CORNER_RADIUS WIDTH_HEIGHT GAP STROKE_FLOAT EFFECT_FLOAT OPACITY COLOR_OPACITY FONT_WEIGHT '
             'FONT_SIZE LINE_HEIGHT LETTER_SPACING PARAGRAPH_SPACING PARAGRAPH_INDENT',
    'STRING': 'ALL_SCOPES TEXT_CONTENT FONT_FAMILY FONT_STYLE'}
APPLY_FIELDS = {'BOOLEAN': ('visible', None), 'TEXT': ('characters', ('TEXT', 'TEXT_PATH')), 'INSTANCE_SWAP': ('mainComponent', ('INSTANCE',))}
RESULT_TYPES = {'group': 'GROUP', 'flatten': 'VECTOR', 'boolean': 'BOOLEAN_OPERATION', 'outline-stroke': 'VECTOR',
                'transform-group': 'TRANSFORM_GROUP', 'component-from': 'COMPONENT', 'variants': 'COMPONENT_SET',
                'instance-detach': 'FRAME', 'slot-create': 'SLOT'}
CREATED_TYPES = {'SVG': 'FRAME', 'PAGE_DIVIDER': 'PAGE'}


class Rules(Values):
    def __init__(self):
        super().__init__()
        self.keys = set()
        self.made = []  # ("as" or None, Node) in document order

    def _operation(self, op, path):
        if len(self.errors) > MAX_ERRORS:
            return
        name = op['op']
        spec = self.contract['ops'][name]
        for field in ('props', 'values', 'ranges', 'track', 'expect', 'config', 'style', 'variable', 'collection'):
            if field in op:
                kind = field if field in ('style', 'variable', 'collection') else None
                op[field] = self._local(op[field], kind, ('ANIMATION',) if name.startswith('motion') else (op.get('kind'),)) if kind else self._swap_locals(op[field])
        for field in spec['req']:
            options = field.split('|')
            present = [item for item in options if item in op]
            if not present:
                self.error(path, f"'{name}' needs {' or '.join(options)}")
                return
            if len(present) > 1:
                self.error(path, f"takes only one of {' and '.join(present)}")
                return
        for field, allowed in spec.get('enum', {}).items():
            if field in op and op[field] not in allowed:
                self.error(f'{path}.{field}', f'{show(op[field])} is not allowed; use one of {listing(allowed)}{nearest(op[field], allowed)}')
                return
        self._simple_fields(op, path)
        nodes = self._targets(op, path, spec)
        if nodes is None:
            return
        handler = getattr(self, '_op_' + name.replace('-', '_'), None)
        if handler:
            handler(op, path, nodes)
        elif spec.get('makes') == 'node':
            self._make(op, path, nodes)

    def _simple_fields(self, op, path):
        for field in ('index', 'segment'):
            if field in op and (type(op[field]) is not int or op[field] < 0):
                self.error(f'{path}.{field}', f'needs a whole number of at least 0, got {show(op[field])}')
        for field in ('name', 'title', 'label', 'svg', 'key', 'namespace', 'mode', 'animation', 'id', 'folder'):
            if field in op and (not isinstance(op[field], str) or not op[field].strip()) and not (field == 'name' and op['op'] == 'dev-resource-edit'):
                self.error(f'{path}.{field}', f'needs a non-empty string, got {show(op[field])}')
        for field in ('description',) if op['op'] != 'data-set' else ():
            if field in op and not isinstance(op[field], str):
                self.error(f'{path}.{field}', f'needs a string, got {show(op[field])}')
        for field in ('hidden', 'locked', 'keepPosition'):
            if field in op and not isinstance(op[field], bool):
                self.error(f'{path}.{field}', 'needs true or false')
        for field in ('url', 'newUrl'):
            if field in op:
                self._url(op[field], f'{path}.{field}')
        if isinstance(op.get('key'), str) and self.contract['ops'][op['op']].get('makes') == 'node':
            if op['key'] in self.keys:
                self.error(f'{path}.key', f"'{op['key']}' is used twice; a key names one layer on the page")
            self.keys.add(op['key'])

    def _targets(self, op, path, spec):
        """Resolve target or targets. Returns None when a target is wrong."""
        if 'targets' in op:
            targets = op['targets']
            if not isinstance(targets, list) or not targets and op['op'] != 'select':
                self.error(f'{path}.targets', 'needs a non-empty list')
                return None
            if len(targets) > LIMITS['maxTargetsPerOp']:
                self.error(f'{path}.targets', f"has {len(targets)} targets; the limit is {LIMITS['maxTargetsPerOp']}")
                return None
            if len({json.dumps(item) for item in targets}) != len(targets):
                self.error(f'{path}.targets', 'lists the same layer twice')
            nodes = [self.node(item, f'{path}.targets[{index}]', spec.get('on')) for index, item in enumerate(targets)]
        elif 'target' in op:
            if op['op'] == 'thumbnail' and op['target'] is None:
                return []
            if op['op'] == 'data-set' and self.refs.get(str(op['target']), {}).get('kind') in ('style', 'variable', 'collection'):
                return []
            nodes = [self.node(op['target'], f'{path}.target', spec.get('on'))]
        else:
            return []
        return None if None in nodes else nodes

    def _parent(self, op, path, kind):
        """Resolve the parent and check that it can hold ``kind``."""
        if 'parent' not in op:
            return self.nodes['page']
        parent = self.node(op['parent'], f'{path}.parent')
        if parent is None:
            return None
        where = f'{path}.parent'
        holder = parent.kind
        if holder == 'INSTANCE':
            self.error(where, 'the layers of an instance are sealed; use instance-props, or put content in one of its slots')
        elif holder and holder not in self.contract['nodeTypes']['containers']:
            self.error(where, f"{holder} cannot hold children; use {listing(self.contract['nodeTypes']['containers'])}")
        elif kind == 'SECTION' and holder not in (None, 'PAGE', 'SECTION'):
            self.error(where, 'a SECTION can only be inside a page or another section')
        elif kind == 'PAGE':
            self.error(where, 'a page has no parent; remove it')
        elif holder == 'COMPONENT_SET' and kind != 'COMPONENT' and kind:
            self.error(where, 'a component set holds only components')
        elif kind in ('COMPONENT', 'COMPONENT_SET'):
            above = parent
            while above:
                if above.kind in ('COMPONENT', 'INSTANCE') or above.kind == 'COMPONENT_SET' and kind == 'COMPONENT_SET':
                    self.error(where, f'a {kind} cannot be inside a {above.kind}; create an instance there')
                    break
                above = above.parent
        else:
            return parent
        return parent if not self.errors or self.errors[-1]['path'] != where else None

    def _made(self, op, path, node):
        node.keyed = 'key' in op
        self._enter_grid(node, op['op'] == 'create')
        self.props(op, path, [node])
        if node.kind == 'TEXT' and node.fresh and not node.keyed and 'characters' not in {**node.props, **(node.props.get('bind') or {})}:
            node.props['characters'] = ''
        self.made.append((op.get('as'), node))
        if 'as' in op:
            self.declare(op['as'], path, 'node', node=node)

    def _make(self, op, path, nodes):
        """Operations that turn existing layers into a new one."""
        name = op['op']
        kind = RESULT_TYPES[name]
        if name in ('group', 'flatten', 'boolean', 'transform-group', 'variants'):
            parent = self._parent(op, path, kind) if 'parent' in op else nodes[0].parent
            if name == 'boolean' and len(nodes) < 2:
                self.error(f'{path}.targets', 'needs at least two layers')
            for index, (node, target) in enumerate(zip(nodes, op.get('targets') or [op.get('target')])):
                where = f'{path}.targets[{index}]' if 'targets' in op else f'{path}.target'
                if self._holds(node, parent, where, target) or any(self._holds(node, other.parent, where, target) for other in nodes if other is not node):
                    return
        else:
            parent = nodes[0].parent if name != 'slot-create' else nodes[0]
        made = Node(kind, parent, fresh=name in ('group', 'variants', 'flatten', 'boolean', 'transform-group'))
        if name == 'variants':
            made.properties = dict.fromkeys(self._variants(op, path, nodes), 'VARIANT')
        if name == 'transform-group':
            self.types.check(op['modifiers'], 'TransformModifier[]', f'{path}.modifiers', self.error, self.reference)
            if op['modifiers'] == []:
                self.error(f'{path}.modifiers', 'needs at least one modifier')
        if name == 'component-from':
            above = parent
            while above:
                if above.kind in ('COMPONENT', 'COMPONENT_SET', 'INSTANCE'):
                    self.error(f'{path}.target', f'is inside a {above.kind}; Figma cannot make a component there')
                    break
                above = above.parent
            made.props, made.fresh = dict(nodes[0].props), nodes[0].fresh
            made.cells, made.whole, made.source = nodes[0].cells, nodes[0].whole, nodes[0].source
        self._made(op, path, made)
        for node in nodes:
            if name in ('group', 'boolean', 'transform-group', 'variants'):
                node.parent = made
            elif name in ('flatten', 'component-from', 'instance-detach'):
                node.gone = f"{path} ({name}) replaced it{' with ' + show(op['as']) if 'as' in op else ''}"
                for other in self._known_nodes():
                    if other.parent is node:
                        if name == 'flatten':
                            other.gone = node.gone
                        else:
                            other.parent = made

    def _holds(self, node, above, path, target):
        while above:
            if above is node:
                self.error(path, f"'{target}' holds another layer of this operation; use layers that lie beside each other")
                return True
            above = above.parent
        return False

    def _known_nodes(self):
        return [*(ref['node'] for ref in self.refs.values() if ref['kind'] == 'node'), *self.nodes.values()]

    def _variants(self, op, path, nodes):
        grid = op.get('grid')
        if grid is not None:
            if not isinstance(grid, dict) or set(grid) - {'columns', 'gap', 'padding'}:
                self.error(f'{path}.grid', 'takes columns, gap and padding')
            else:
                for key, item in grid.items():
                    if not number(item) or item < (1 if key == 'columns' else 0) or key == 'columns' and type(item) is not int:
                        self.error(f'{path}.grid.{key}', 'needs a whole number of at least 1' if key == 'columns' else 'needs a number of at least 0')
        names = {}
        for node, target in zip(nodes, op['targets']):
            name = node.props.get('name')
            if not isinstance(name, str) or not name:
                continue
            pairs = [part.split('=', 1) for part in name.split(',')]
            if any(len(pair) != 2 or not pair[0].strip() or not pair[1].strip() for pair in pairs):
                self.error(f'{path}.targets', f"'{target}' is named {show(name)}; a variant needs \"Property=Value, Property=Value\"")
                continue
            fields = tuple(sorted(pair[0].strip() for pair in pairs))
            value = tuple(sorted((pair[0].strip(), pair[1].strip()) for pair in pairs))
            if names and fields != next(iter(names.values()))[1]:
                self.error(f'{path}.targets', f"'{target}' has properties {listing(fields)}; every variant needs {listing(next(iter(names.values()))[1])}")
            elif value in names:
                self.error(f'{path}.targets', f"'{target}' and '{names[value][0]}' are the same variant")
            names[value] = (target, fields)
        return next(iter(names.values()))[1] if names else ()

    def _op_create(self, op, path, _nodes):
        kind = op['type']
        types = self.contract['nodeTypes']['creatable']
        if kind not in types:
            made_by = {'GROUP': 'group', 'BOOLEAN_OPERATION': 'boolean', 'COMPONENT_SET': 'variants', 'SLOT': 'slot-create',
                       'TRANSFORM_GROUP': 'transform-group'}.get(str(kind))
            hint = f"; use the '{made_by}' operation" if made_by else nearest(kind, types)
            self.error(f'{path}.type', f'{show(kind)} cannot be created here; types: {listing(types)}{hint}')
            return
        for field, owners in (('svg', ('SVG',)), ('component', ('INSTANCE',)), ('vector', ('TEXT_PATH',)),
                              ('segment', ('TEXT_PATH',)), ('offset', ('TEXT_PATH',))):
            if (field in op) != (kind in owners):
                self.error(f'{path}.{field}', f"{'is only for' if field in op else 'is required for'} {owners[0]}")
                return
        parent = self._parent(op, path, 'PAGE' if kind == 'PAGE_DIVIDER' else kind) if 'parent' in op else (
            None if kind in ('PAGE', 'PAGE_DIVIDER') else self.nodes['page'])
        if parent is None and 'parent' in op:
            parent = Node()
        if kind == 'SVG':
            self._svg(op['svg'], f'{path}.svg')
        if kind == 'INSTANCE':
            self._component(op['component'], f'{path}.component')
            above = parent
            source = self.refs.get(op['component'], {}).get('node') if isinstance(op['component'], str) else None
            while above:
                if source is not None and above in (source, source.parent) and above.kind in ('COMPONENT', 'COMPONENT_SET'):
                    self.error(f'{path}.component', 'a component cannot contain an instance of itself')
                    break
                above = above.parent
        if kind == 'TEXT_PATH':
            source = self.node(op['vector'], f'{path}.vector', ('VECTOR', 'RECTANGLE', 'ELLIPSE', 'POLYGON', 'STAR', 'LINE'))
            if number(op['offset']):
                check_number(op['offset'], 0, 1, False, f'{path}.offset', self.error)
            else:
                self.error(f'{path}.offset', 'needs a number between 0 and 1')
            if source:
                source.gone = f'{path} turned it into text on a path'
        if kind == 'PAGE_DIVIDER' and (name := op.get('props', {}).get('name')) is not None and not re.fullmatch(r'\*+|–+|—+|-+| +', str(name)):
            self.error(f'{path}.props.name', 'a page divider is named with only "-", "*" or spaces')
        made = Node(CREATED_TYPES.get(kind, kind), parent, fresh=kind not in ('INSTANCE', 'SVG'), props={'layoutMode': 'NONE'} if kind == 'SVG' else None)
        if kind == 'INSTANCE' and isinstance(op['component'], str):
            made.source = self.refs.get(op['component'], {}).get('node')
        self._made(op, path, made)

    def _svg(self, text, path):
        import xml.etree.ElementTree as ElementTree
        if not isinstance(text, str):
            return
        if re.search(r'<!(DOCTYPE|ENTITY)', text, re.I):
            self.error(path, 'cannot contain a DOCTYPE or entities')
            return
        try:
            root = ElementTree.fromstring(text)
        except ElementTree.ParseError as problem:
            self.error(path, f'is not well-formed: {problem}')
            return
        if root.tag.rpartition('}')[2] != 'svg':
            self.error(path, 'needs an <svg> root element')

    def _component(self, value, path):
        if isinstance(value, str) and value.startswith('key:'):
            if not KEY_REF.fullmatch(value):
                self.error(path, '"key:" needs the 40-digit hexadecimal library key')
            return
        self.node(value, path, ('COMPONENT', 'COMPONENT_SET'))

    def _op_set(self, op, path, nodes):
        self.props(op, path, nodes)
        if not op['props']:
            self.error(f'{path}.props', 'is empty')
        for name, value in (op.get('expect') or {}).items() if isinstance(op.get('expect', {}), dict) else ():
            if name not in self.contract['props']:
                self._unknown_prop(name, f'{path}.expect.{name}', self.contract['props'])
            else:
                self.value(name, value, {**self.contract['props'][name], 'nullable': True}, f'{path}.expect.{name}')
        if 'expect' in op and not isinstance(op['expect'], dict):
            self.error(f'{path}.expect', 'needs {"property": current value}')

    def _op_move(self, op, path, nodes):
        if sum(field in op for field in ('index', 'before', 'after')) > 1:
            self.error(path, 'takes only one of index, before and after')
        for node, target in zip(nodes, op.get('targets') or [op.get('target')]):
            parent = self._parent(op, path, node.kind)
            if parent is None:
                return
            above = parent
            while above:
                if above is node:
                    self.error(f'{path}.parent', f"'{target}' cannot move into itself")
                    return
                above = above.parent
            for field in ('before', 'after'):
                sibling = self.node(op[field], f'{path}.{field}') if field in op else None
                if sibling and sibling.parent and sibling.parent is not parent:
                    self.error(f'{path}.{field}', f"'{op[field]}' is not a child of '{op['parent']}'")
                elif sibling is node:
                    self.error(f'{path}.{field}', 'names a layer that moves')
            if node.parent is not parent:
                self._leave_grid(node.parent)
                node.parent = parent
                self._enter_grid(node, node.fresh and {node.props.get(name, 1) for name in ('gridRowSpan', 'gridColumnSpan')} == {1})

    @staticmethod
    def _leave_grid(grid):
        if grid is not None and grid.props.get('gridAutoTracks') == 'ROWS':
            Values._forget_cells(grid)  # an empty row goes, and the rows below it move up

    def _op_page_move(self, op, path, nodes):
        for field in ('before', 'after'):
            sibling = self.node(op[field], f'{path}.{field}', ('PAGE',)) if field in op else None
            if sibling is nodes[0]:
                self.error(f'{path}.{field}', 'names the page that moves')

    def _op_clone(self, op, path, nodes):
        source = nodes[0]
        kind = 'FRAME' if source.kind == 'SLOT' else source.kind
        parent = self._parent(op, path, kind) if 'parent' in op else source.parent
        made = Node(kind, parent, source.fresh, dict(source.props))
        made.source, made.properties = source.source, source.properties and dict(source.properties)
        made.whole = False
        self._made(op, path, made)

    def _op_delete(self, op, path, nodes):
        for node, target in zip(nodes, op.get('targets') or [op.get('target')]):
            if target == 'page':
                self.error(path, "cannot delete the plan's own page")
            node.gone = f'{path} deletes it'

    def _op_ungroup(self, op, path, nodes):
        node = nodes[0]
        node.gone = f'{path} ungrouped it'
        for other in self._known_nodes():
            if other.parent is node:
                other.parent = node.parent

    def _op_rescale(self, op, path, _nodes):
        if number(op['scale']):
            check_number(op['scale'], .01, None, False, f'{path}.scale', self.error)
        else:
            self.error(f'{path}.scale', 'needs a number')

    def _op_reorder_tracks(self, op, path, nodes):
        indices, to = op['from'], op['to']
        if not isinstance(indices, list) or not indices or any(type(item) is not int or item < 0 for item in indices):
            self.error(f'{path}.from', 'needs track indices counted from 0')
            return
        if type(to) is not int or to < 0:
            self.error(f'{path}.to', 'needs an index counted from 0, in the original order')
            return
        if nodes[0].layout() not in (None, 'GRID'):
            self.error(f'{path}.target', 'needs a grid')
        count = nodes[0].props.get('gridRowCount' if op['axis'] == 'ROWS' else 'gridColumnCount')
        if type(count) is int and (max(indices) >= count or to > count):
            self.error(path, f'the grid has {count} {op["axis"].lower()}')
        self._forget_cells(nodes[0])

    def _range_props(self, props, path, node, whole):
        table = {**self.contract['props'], 'listOptions': {'value': 'json', 'shape': 'TextListOptions'}, 'indentation': {'value': 'number'}}
        for name, value in props.items():
            where = f'{path}.{name}'
            if name not in self.contract['textRangeProps']:
                self.error(where, f"cannot be set on a text range; allowed: {listing(self.contract['textRangeProps'], 40)}"
                                  f"{nearest(name, self.contract['textRangeProps'])}")
            elif node.kind == 'TEXT_PATH' and name in table and 'TEXT_PATH' not in table[name].get('on', ('TEXT_PATH',)) or (
                    node.kind == 'TEXT_PATH' and name in ('listOptions', 'indentation')):
                self.error(where, 'does not exist on TEXT_PATH')
            elif name == 'bind':
                self._bindings(value, where, [item for item in self.contract['bindable']['text']
                                              if whole or not item.startswith('paragraph')])
            else:
                self.value(name, value, table[name], where)

    def _op_text_range(self, op, path, nodes):
        text = nodes[0].props.get('characters')
        if not isinstance(op['ranges'], list) or not op['ranges']:
            self.error(f'{path}.ranges', 'needs a non-empty list')
            return
        for index, row in enumerate(op['ranges']):
            where = f'{path}.ranges[{index}]'
            if not isinstance(row, dict) or not isinstance(row.get('props'), dict) or not row['props']:
                self.error(where, 'needs {"start", "end", "props"} or {"match", "occurrence", "props"}')
                continue
            whole = False
            if 'match' in row and not {'start', 'end'} & set(row):
                self._match(row, 'match', text, where)
            elif 'match' not in row and self._span([row.get('start'), row.get('end')], text, where):
                whole = isinstance(text, str) and row['start'] == 0 and row['end'] == utf16(text)
            elif 'match' in row:
                self.error(where, 'takes either start and end, or match')
            self._range_props(row['props'], f'{where}.props', nodes[0], whole)

    def _span(self, span, text, path):
        if not isinstance(span, list) or len(span) != 2 or any(type(item) is not int or item < 0 for item in span) or span[0] >= span[1]:
            self.error(path, 'needs start and end as whole numbers with start < end')
            return False
        if isinstance(text, str) and span[1] > utf16(text):
            self.error(path, f'end {span[1]} is past the text, which has {utf16(text)} characters')
            return False
        return True

    def _match(self, row, field, text, path):
        wanted, occurrence = row[field], row.get('occurrence')
        if not isinstance(wanted, str) or not wanted:
            self.error(f'{path}.{field}', 'needs a non-empty string')
        elif occurrence is None:
            # Figma sees the text of an existing layer; there the bridge refuses the same ambiguity.
            if isinstance(text, str) and (count := text.count(wanted)) != 1:
                self.error(f'{path}.{field}', f'{show(wanted)} occurs {count} times in {show(text)}'
                           + (f'; give "occurrence": 1 to {count} or "all"' if count else ''))
        elif occurrence != 'all' and (type(occurrence) is not int or occurrence < 1):
            self.error(f'{path}.occurrence', 'needs "all" or a whole number of at least 1')
        elif isinstance(text, str) and text.count(wanted) < (1 if occurrence == 'all' else occurrence):
            self.error(f'{path}.{field}', f'{show(wanted)} occurs {text.count(wanted)} times in {show(text)}')

    def _op_text_edit(self, op, path, nodes):
        text = nodes[0].props.get('characters')
        if not isinstance(op['edits'], list) or not op['edits']:
            self.error(f'{path}.edits', 'needs a non-empty list')
            return
        forms = {'insert': {'insert', 'at', 'style'}, 'delete': {'delete'}, 'replace': {'replace', 'with', 'occurrence'}}
        for index, edit in enumerate(op['edits']):
            where = f'{path}.edits[{index}]'
            kind = next((name for name in forms if isinstance(edit, dict) and name in edit), None)
            if kind is None or set(edit) - forms[kind]:
                self.error(where, 'needs {"insert", "at", "style"?}, {"delete": [start, end]} or {"replace", "with", "occurrence"?}')
                continue
            if kind == 'insert':
                limit = utf16(text) if isinstance(text, str) else None
                at = edit.get('at', 0)
                if type(at) is not int or at < 0 or limit is not None and at > limit:
                    self.error(f'{where}.at', f"needs a position from 0{f' to {limit}' if limit is not None else ''}")
                if not isinstance(edit['insert'], str) or not edit['insert']:
                    self.error(f'{where}.insert', 'needs a non-empty string')
                if edit.get('style', 'BEFORE') not in ('BEFORE', 'AFTER'):
                    self.error(f'{where}.style', 'needs "BEFORE" or "AFTER"')
            elif kind == 'delete':
                self._span(edit['delete'], text, f'{where}.delete')
            else:
                self._match(edit, 'replace', text, where)
                if not isinstance(edit.get('with'), str):
                    self.error(f'{where}.with', 'needs a string')
            text = None  # later positions depend on the text after this edit
        nodes[0].props.pop('characters', None)

    # Component properties --------------------------------------------------------------------------

    def _op_prop_add(self, op, path, nodes):
        kind, node = op['type'], nodes[0]
        if node.kind == 'COMPONENT' and node.parent and node.parent.kind == 'COMPONENT_SET':
            self.error(f'{path}.target', 'is a variant; add the property to its component set')
        if kind == 'VARIANT' and node.kind == 'COMPONENT':
            self.error(f'{path}.type', 'VARIANT properties belong to a component set; combine components with "variants"')
        if node.properties is not None and isinstance(op['name'], str):
            if op['name'] in node.properties and (op.get('ifExists', 'error') == 'error' or node.properties[op['name']] != kind):
                self.error(f'{path}.name', f"{show(op['name'])} is already a {node.properties[op['name']]} property of '{op['target']}'; use another name")
            else:
                node.properties[op['name']] = kind
        self._default(op, 'default', kind, path, required=kind in ('VARIANT', 'INSTANCE_SWAP'))
        if 'options' in op:
            self.types.check(op['options'], 'ComponentPropertyOptions', f'{path}.options', self.error, self.reference)
            for key, kinds in (('preferredValues', ('INSTANCE_SWAP', 'SLOT')), ('slotSettings', ('SLOT',)), ('description', ('SLOT',))):
                if isinstance(op['options'], dict) and key in op['options'] and kind not in kinds:
                    self.error(f'{path}.options.{key}', f"is only for {' and '.join(kinds)} properties")
        rows = op.get('apply', [])
        if not isinstance(rows, list):
            self.error(f'{path}.apply', 'needs a list of {"target", "field"}')
            rows = []
        for index, row in enumerate(rows):
            where = f'{path}.apply[{index}]'
            if not isinstance(row, dict) or set(row) != {'target', 'field'}:
                self.error(where, 'needs {"target", "field"}')
                continue
            wanted = APPLY_FIELDS.get(kind)
            if wanted is None:
                self.error(where, f'{kind} properties are not applied to layers')
            elif row['field'] != wanted[0]:
                self.error(f'{where}.field', f"a {kind} property drives '{wanted[0]}'")
            else:
                layer = self.node(row['target'], f'{where}.target', wanted[1])
                above = layer.parent if layer else None
                while above and above is not node:
                    above = above.parent
                if layer and layer.fresh and above is not node:
                    self.error(f'{where}.target', f"is not inside '{op['target']}'")
        if 'as' in op:
            self.declare(op['as'], path, 'property', type=kind)

    def _default(self, op, field, kind, path, required=False):
        where = f'{path}.{field}'
        if field not in op:
            if required:
                self.error(path, f"a {kind} property needs '{field}'")
            return
        value = op[field]
        if is_var(value):
            self.named(value, 'variable', where, ('BOOLEAN' if kind == 'BOOLEAN' else 'STRING',))
        elif kind == 'BOOLEAN' and not isinstance(value, bool):
            self.error(where, 'needs true or false')
        elif kind in ('TEXT', 'VARIANT') and not isinstance(value, str):
            self.error(where, 'needs a string')
        elif kind == 'INSTANCE_SWAP':
            self._component(value['$ref'] if is_ref(value) and '$ref' in value else value, where)
        elif kind == 'SLOT' and value != '':
            self.error(where, 'a SLOT property has no default')

    def _op_prop_delete(self, _op, _path, nodes):
        nodes[0].properties = None

    def _op_prop_edit(self, op, path, nodes):
        nodes[0].properties = None
        if 'value' not in op:
            self.error(path, "needs 'value': {name, defaultValue, preferredValues, description, slotSettings}")
            return
        shape = ("{name?: string; defaultValue?: string | boolean | VariableAlias; preferredValues?: InstanceSwapPreferredValue[]; "
                 "description?: string; slotSettings?: SlotSettings}")
        self.types.check(op['value'], shape, f'{path}.value', self.error, self.reference)
        if op['value'] == {}:
            self.error(f'{path}.value', 'is empty')

    def _op_instance_swap(self, op, path, nodes):
        self._component(op['component'], f'{path}.component')
        for node in nodes:
            node.source = self.refs.get(op['component'], {}).get('node') if isinstance(op['component'], str) else None

    def _op_instance_props(self, op, path, nodes):
        if not isinstance(op['values'], dict) or not op['values']:
            self.error(f'{path}.values', 'needs {"Property": value}')
            return
        self.types.check(op['values'], '{[name: string]: string | boolean | VariableAlias}', f'{path}.values', self.error, self.reference)
        for node in nodes:
            source = node.source and (node.source.parent if node.source.parent and node.source.parent.kind == 'COMPONENT_SET' else node.source)
            if not source or not source.fresh or source.keyed or node.source.keyed or source.properties is None:
                continue
            for name in op['values']:
                if re.sub(r'#-?\d+:-?\d+$', '', name) not in source.properties and self.refs.get(name, {}).get('kind') != 'property':
                    self.error(f'{path}.values.{name}', f'the component has no such property; it has {listing(source.properties) or "none"}{nearest(name, source.properties)}')

    # Styles ----------------------------------------------------------------------------------------

    def _style_props(self, op, path, kind):
        props = op.get('props')
        if props is None:
            return
        table = self.contract['styleProps']
        if kind == 'PAINT' and 'fills' in props:
            props['paints'] = props.pop('fills')
        for name, value in list(props.items()):
            where = f'{path}.props.{name}'
            if name == 'bind':
                if kind not in ('TEXT', None):
                    self.error(where, 'only text styles bind fields; put {"$var"} in the paint, effect or grid')
                else:
                    self._bindings(value, where, self.contract['bindable']['text'])
            elif name not in table:
                self.error(where, f'unknown style property{nearest(name, table)}')
            elif kind and kind not in table[name]['on']:
                self.error(where, f"does not exist on a {kind} style; it works on {listing(table[name]['on'])}")
            else:
                self.value(name, value, table[name], where)

    def _op_style_create(self, op, path, _nodes):
        self._style_props(op, path, op['kind'])
        self._name(op, path, 'style', op['name'], type=op['kind'])

    def _name(self, op, path, kind, name, **info):
        """Declare a style, variable or collection so that later operations can use its name."""
        if not isinstance(name, str):
            return
        made = self.names.setdefault((kind, name), [])
        if made and (kind != 'style' or any(self.refs.get(item, {}).get('type') == info['type'] for item in made)):
            self.error(f'{path}.name', f'this batch already creates a {kind} named {show(name)}')
            return
        if 'as' not in op:
            op['as'] = f'auto/{kind}-{self.at + 1}'
        self.declare(op['as'], path, kind, **info)
        made.append(op['as'])

    def _op_style_set(self, op, path, _nodes):
        ref = self.named(op['style'], 'style', f'{path}.style')
        self._style_props(op, path, ref and ref['type'])

    def _op_style_delete(self, op, path, _nodes):
        self.named(op['style'], 'style', f'{path}.style')

    def _op_style_move(self, op, path, _nodes):
        after = op.get('after')
        if 'folder' in op:
            if after is not None and not isinstance(after, str):
                self.error(f'{path}.after', 'needs a folder name or null')
            return
        self.named(op['style'], 'style', f'{path}.style', (op['kind'],))
        if after is not None:
            self.named(after, 'style', f'{path}.after', (op['kind'],))

    # Variables -------------------------------------------------------------------------------------

    def _op_collection_create(self, op, path, _nodes):
        modes = op.get('modes', ['Mode 1'])
        if not isinstance(modes, list) or not modes or any(not isinstance(item, str) or not item.strip() for item in modes) or len(set(modes)) != len(modes):
            self.error(f'{path}.modes', 'needs a list of different mode names')
            modes = ['Mode 1']
        # A reused collection keeps the modes it has, which only Figma knows. An updated one can have more than the document names.
        self._name(op, path, 'collection', op['name'], modes=None if op.get('ifExists') == 'reuse' else list(modes), more=op.get('ifExists') == 'update', title=op['name'])

    def _op_collection_extend(self, op, path, _nodes):
        ref = self.named(op['collection'], 'collection', f'{path}.collection', library=True)
        if 'as' in op or ref:
            self._name(op, path, 'collection', op['name'], modes=list(ref['modes']) if ref and ref['modes'] is not None else None, more=bool(ref and ref['more']), title=op['name'])

    def _collection(self, op, path):
        """Return the modes of the collection when the batch created it."""
        ref = self.named(op['collection'], 'collection', f'{path}.collection')
        return ref['modes'] if ref else None

    def _op_collection_set(self, op, path, _nodes):
        self._collection(op, path)

    _op_collection_delete = _op_collection_set

    def _op_mode_add(self, op, path, _nodes):
        modes = self._collection(op, path)
        if modes is not None:
            if op['name'] not in modes:
                modes.append(op['name'])
            elif op.get('ifExists', 'error') == 'error':
                self.error(f'{path}.name', f"mode '{op['name']}' already exists")

    def _op_mode_rename(self, op, path, _nodes):
        modes = self._collection(op, path)
        if modes is not None:
            if op['mode'] not in modes:
                self.error(f'{path}.mode', f"no mode '{op['mode']}'; modes: {listing(modes)}{nearest(op['mode'], modes)}")
            else:
                modes[modes.index(op['mode'])] = op['name']

    def _op_mode_remove(self, op, path, _nodes):
        modes = self._collection(op, path)
        if modes is not None and op['mode'] not in modes:
            self.error(f'{path}.mode', f"no mode '{op['mode']}'; modes: {listing(modes)}{nearest(op['mode'], modes)}")

    def _variable_fields(self, op, path, kind, ref):
        modes = ref and ref['modes']
        shape = {'COLOR': 'RGBA | VariableAlias | VariableComposedColor', 'FLOAT': 'number | VariableAlias', 'STRING': 'string | VariableAlias',
                 'BOOLEAN': 'boolean | VariableAlias', 'EASING': 'MotionEasing | VariableAlias', 'TIMING': 'number | VariableAlias'}.get(kind, 'VariableValue')
        values = op.get('values')
        if isinstance(values, dict):
            if '*' in values and len(values) > 1:
                self.error(f'{path}.values', '"*" sets every mode; do not mix it with mode names')
            elif '*' in values and modes and len(modes) > 1 and not ref['more']:
                op['values'] = values = dict.fromkeys(modes, values['*'])
            for mode, value in values.items():
                where = f'{path}.values.{mode}'
                if modes and mode != '*' and mode not in modes:
                    self.error(where, f"the collection has no mode '{mode}'; modes: {listing(modes)}{nearest(mode, modes)}")
                self.types.check(value, shape, where, self.error, lambda at, key, name, _: self.named(name, 'variable', at, (
                    'FLOAT' if at.endswith('.opacity') else kind,) if kind else None))
            if modes and '*' not in values and (missing := [mode for mode in modes if mode not in values]) and op['op'] == 'variable-create':
                self.warn('missing-mode-value', f'{path}.values', f'no value for {listing(missing)}; the first value is used there too')
        if 'scopes' in op:
            self.types.check(op['scopes'], 'VariableScope[]', f'{path}.scopes', self.error, self.reference)
            scopes = op['scopes'] if isinstance(op['scopes'], list) else []
            allowed = SCOPES.get(kind, 'ALL_SCOPES').split() if kind else None
            for scope in scopes:
                if allowed and scope not in allowed:
                    self.error(f'{path}.scopes', f'{scope} does not fit a {kind} variable; use {listing(allowed)}')
            if 'ALL_SCOPES' in scopes and len(scopes) > 1:
                self.error(f'{path}.scopes', 'ALL_SCOPES cannot be combined with other scopes')
            if 'ALL_FILLS' in scopes and {'FRAME_FILL', 'SHAPE_FILL', 'TEXT_FILL'} & set(scopes):
                self.error(f'{path}.scopes', 'ALL_FILLS already contains the other fill scopes')
        if 'codeSyntax' in op:
            self.types.check(op['codeSyntax'], "{WEB?: string | null; ANDROID?: string | null; iOS?: string | null}", f'{path}.codeSyntax', self.error, self.reference)
        if isinstance(op.get('name'), str) and re.search(r'[.{}]', op['name']):
            self.error(f'{path}.name', 'a variable name cannot contain ".", "{" or "}"; group with "/"')

    def _op_variable_create(self, op, path, _nodes):
        ref = self.named(op['collection'], 'collection', f'{path}.collection')
        self._variable_fields(op, path, op['type'], ref)
        title = ref['title'] if ref else op['collection'] if isinstance(op['collection'], str) else ''
        self._name(op, path, 'variable', f"{title}/{op['name']}", type=op['type'], modes=ref and ref['modes'], more=bool(ref and ref['more']))

    def _op_variable_set(self, op, path, _nodes):
        modes = op.get('clearOverrides')
        if not (modes is None or isinstance(modes, bool) or isinstance(modes, list) and all(isinstance(mode, str) for mode in modes)):
            self.error(f'{path}.clearOverrides', 'needs true, or a list of extended modes such as ["Brand B/Dark"]')
        ref = self.named(op['variable'], 'variable', f'{path}.variable')
        kind, values = ref and ref['type'], op['values'] if isinstance(op.get('values'), dict) else {}
        try:
            for mode, value in values.items():
                values[mode] = variable_value(value, kind, f'{path}.values.{mode}', self.error)
        except Skip:
            return
        self._variable_fields(op, path, kind, ref)
        if not kind:
            # Only Figma knows whether this variable holds a text or a colour, so a text that reads as a colour goes there in both forms.
            for mode, value in values.items():
                if isinstance(value, str) and (color := parse_color(value)):
                    values[mode] = {'$text': value, '$color': color}
        if not set(op) - {'op', 'variable'}:
            self.error(path, 'changes nothing')

    def _op_variable_delete(self, op, path, _nodes):
        self.named(op['variable'], 'variable', f'{path}.variable')

    # Motion ----------------------------------------------------------------------------------------

    def _op_motion_track(self, op, path, nodes):
        self.types.check(op['field'], 'KeyframeField', f'{path}.field', self.error, self.reference)
        track = op['track']
        if not isinstance(track, dict):
            return
        self.types.check(track, 'ManualKeyframeTrackInput', f'{path}.track', self.error, self.reference)
        frames = track.get('keyframes')
        if isinstance(frames, list):
            if not frames:
                self.error(f'{path}.track.keyframes', 'needs at least one keyframe')
            times = [frame.get('timelinePosition') for frame in frames if isinstance(frame, dict)]
            if all(map(number, times)) and any(a >= b for a, b in zip(times, times[1:])):
                self.error(f'{path}.track.keyframes', 'positions are seconds and must increase')
            if times and all(map(number, times)) and times[-1] > 60:
                self.warn('long-timeline', f'{path}.track.keyframes', 'positions are seconds, not milliseconds')
            self._animated_3d(nodes, op['field'], frames, path)
        self._animated(nodes, op['field'], path)

    def _animated_3d(self, nodes, field, frames, path):
        """The fields of a 3D transform and its scene take plain numbers, and a transform must be there to turn."""
        name = field.get('name') if isinstance(field, dict) else None
        if not isinstance(name, str) or not name.startswith(('TRANSFORM_3D_', 'SCENE_3D_')):
            return
        for index, frame in enumerate(frames):
            value = frame.get('value') if isinstance(frame, dict) else None
            if isinstance(value, dict) and value.get('type') != 'FLOAT':
                self.error(f'{path}.track.keyframes[{index}].value', f'{name} needs a number')
            elif isinstance(value, dict) and name == 'SCENE_3D_PERSPECTIVE' and number(value.get('value')):
                check_number(value['value'], 0, None, False, f'{path}.track.keyframes[{index}].value', self.error)
        if name.startswith('TRANSFORM_3D_') and any(node.fresh and not node.keyed and (node.props.get('transform3d') or {}).get('type') != 'FIXED_ORDER' for node in nodes):
            self.error(f'{path}.field', f'{name} needs a layer with "transform3d" of type FIXED_ORDER')

    def _animated(self, nodes, field, path):
        """An indexed field needs a paint or effect at that index."""
        if not isinstance(field, dict) or field.get('type') != 'INDEXED_ITEM':
            return
        for node in nodes:
            items = node.props.get(field.get('collection'))
            if isinstance(items, list) and type(field.get('index')) is int and field['index'] >= len(items):
                self.error(f'{path}.field.index', f"there is no {field['collection']}[{field['index']}]")

    def _op_motion_track_remove(self, op, path, _nodes):
        self.types.check(op['field'], 'KeyframeField', f'{path}.field', self.error, self.reference)

    def _motion_config(self, op, path):
        if 'config' in op:
            if isinstance(op['config'], dict) and isinstance(op['config'].get('props'), dict):
                op['config']['props'] = {key: easing(value, f'{path}.config.props.{key}', self.error) if isinstance(value, str) and value in EASINGS else value
                                         for key, value in op['config']['props'].items()}
            self.types.check(op['config'], 'AnimationStyleConfiguration', f'{path}.config', self.error, self.reference)

    def _op_motion_apply(self, op, path, _nodes):
        style = op['style']
        ref = self.refs.get(style) if isinstance(style, str) else None
        if ref and (ref['kind'] != 'style' or ref['type'] != 'ANIMATION'):
            self.error(f'{path}.style', f"'{style}' is not an animation style")
        elif not ref and not is_ref(style) and (not isinstance(style, str) or not style):
            self.error(f'{path}.style', 'needs the styleId or name of an animation style')
        self._motion_config(op, path)
        if 'as' in op:
            self.declare(op['as'], path, 'motion')

    def _op_motion_duration(self, op, path, _nodes):
        if type(op['timeline']) not in (int, str):
            self.error(f'{path}.timeline', 'needs a timeline index (0 for the first) or id')
        if not number(op['duration']) or op['duration'] <= 0:
            self.error(f'{path}.duration', 'needs seconds greater than 0')

    def _op_motion_entry_add(self, op, path, _nodes):
        self.named(op['style'], 'style', f'{path}.style', ('ANIMATION',))
        if 'props' in op:
            self.types.check(op['props'], '{[key: string]: AnimationStylePropValue}', f'{path}.props', self.error, self.reference)
        self._motion_config(op, path)
        if isinstance(op.get('config'), dict) and set(op['config']) - {'props'}:
            self.error(f'{path}.config', 'an animation style entry takes props only')
        if 'as' in op:
            self.declare(op['as'], path, 'motion')

    def _op_motion_entry_remove(self, op, path, _nodes):
        self.named(op['style'], 'style', f'{path}.style', ('ANIMATION',))

    # Handoff and file ------------------------------------------------------------------------------

    def _op_annotation_category(self, op, path, _nodes):
        self.types.check(op['color'], 'AnnotationCategoryColor', f'{path}.color', self.error, self.reference)
        if 'as' in op:
            self.declare(op['as'], path, 'annotation category')

    def _op_dev_resource_edit(self, op, path, _nodes):
        if not {'newUrl', 'name'} & set(op):
            self.error(path, 'needs newUrl or name')

    def _op_data_set(self, op, path, _nodes):
        if isinstance(op['namespace'], str) and not re.fullmatch(r'[A-Za-z0-9_.]{3,}', op['namespace']):
            self.error(f'{path}.namespace', 'needs at least 3 letters or digits')

    def _op_select(self, op, path, nodes):
        if 'textRange' in op:
            if len(nodes) != 1 or nodes[0].kind not in (None, 'TEXT'):
                self.error(f'{path}.textRange', 'needs exactly one TEXT target')
            else:
                span = op['textRange'] if isinstance(op['textRange'], dict) else {}
                self._span([span.get('start'), span.get('end')], nodes[0].props.get('characters'), f'{path}.textRange')
        if 'zoom' in op and not isinstance(op['zoom'], bool):
            self.error(f'{path}.zoom', 'needs true or false')
