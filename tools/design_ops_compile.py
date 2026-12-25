"""Compile a design-ops document to the canonical wire payload and validate it before anything is signed.

``compile_document`` flattens nested children, expands the short notation, orders references and then
checks every operation against ``library/design-ops/contract.json`` and the pinned Plugin API typings.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
import re
from typing import NamedTuple

import design_ops_sugar as sugar
from design_ops_rules import LIMITS, Rules
from design_ops_sugar import Skip, expand, is_ref, keyframe_field, keyframe_track, known_prop, number, variable_value
from design_ops_types import catalog, contract, listing, nearest, show
from design_ops_values import FLOW, DesignOpsError

# Fields of a moving render and their values, as the ExportSettings of the typings give them; None is a whole number from 0 to GIF_LOOPS.
VIDEO_FIELDS = {'fps': (12, 24, 30, 60), 'quality': ('LOW', 'MEDIUM', 'HIGH')}
GIF_LOOPS = 1000  # the limit of Figma for ExportSettingsGIF.loopCount
MOVING = {'MP4': VIDEO_FIELDS, 'WEBM': VIDEO_FIELDS, 'GIF': {'fps': (8, 12, 15, 24, 30), 'loopCount': None}}
MOVING_SCALES = (.5, .75, 1, 1.5, 2, 3, 4)
STILL = ('PNG', 'JPG', 'SVG', 'PDF')
DOCUMENT_KEYS = ('ops', 'images', 'assets', 'render', 'inspect', 'theme', 'dryRun')


class Compiled(NamedTuple):
    """``paths[i]`` is where the document declares the canonical operation ``i``."""
    payload: dict
    warnings: list
    paths: list


def _lift(raw, fields, path, error):
    """Move properties written next to the operation fields into ``props``."""
    op, props = {}, {}
    for key, value in raw.items():
        if key in fields or key in ('op', 'expect'):
            op[key] = value
        elif 'props' in fields and known_prop(key):
            props[key] = value
        elif key in contract()['excludedProps']:
            error(f'{path}.{key}', f"cannot be set: {contract()['excludedProps'][key]}")
        else:
            options = [*fields, *(contract()['props'] if 'props' in fields else ()), *(sugar.SUGAR if 'props' in fields else ())]
            error(f'{path}.{key}', f"unknown field{' for ' + repr(raw['op']) if 'op' in raw else ''}; fields: {listing(fields)}{nearest(key, options)}")
    nested = op.get('props', {})
    if not isinstance(nested, dict):
        error(f'{path}.props', 'needs an object')
        nested = {}
    if props or 'props' in op:
        op['props'] = {**props, **nested}
    return op

def _bound(props):
    return props['bind'] if isinstance(props.get('bind'), dict) else {}


def _items(op):
    """Return ``(makes, uses)``: the layers, styles, collections, modes and variables that an operation names."""
    def get(field):
        value = op.get(field)
        return str(next(iter(value.values())) if is_ref(value) else value)

    group, _, verb = op['op'].partition('-')
    makes, uses = set(), set()
    if verb == 'create' and group in ('style', 'collection'):
        makes.add((group, get('name')))
    if verb == 'create' and group == 'variable':
        makes.add(('variable', f"{get('collection')}/{get('name')}"))
    if op['op'] == 'mode-add':
        makes.add(('mode', f"{get('collection')}/{get('name')}"))
    uses |= {(field, get(field)) for field in ('style', 'variable', 'collection') if field in op}
    if 'mode' in op:
        uses.add(('mode', f"{get('collection')}/{get('mode')}"))
    if group not in ('style', 'collection', 'variable', 'mode'):
        targets = op['targets'] if isinstance(op.get('targets'), list) else []
        uses |= {('layer', name) for name in (*targets, *(op.get(field) for field in ('target', 'parent', 'component', 'before', 'after')))
                 if isinstance(name, str)}
    return makes, uses


class Compiler(Rules):
    def __init__(self, document, base):
        super().__init__()
        self.document, self.base = document, Path(base)
        self.ops, self.theme = [], None

    # Document --------------------------------------------------------------------------------------

    def run(self):
        document = self.document
        if not isinstance(document, dict):
            raise DesignOpsError([{'op': None, 'path': 'document', 'message': 'needs a JSON object with "ops"'}])
        for key in document:
            if key not in DOCUMENT_KEYS:
                self.error(key, f'unknown document key; allowed: {listing(DOCUMENT_KEYS)}{nearest(key, DOCUMENT_KEYS)}')
        self._load_theme(document.get('theme'))
        self._load_assets(document)
        raw = document.get('ops')
        if not isinstance(raw, list) or not raw:
            self.error('ops', 'needs a non-empty list of operations')
            raw = []
        for index, item in enumerate(raw):
            self._flatten(item, f'ops[{index}]', None)
        self._keep_results()
        self._hoist()
        if len(self.ops) > LIMITS['maxOps']:
            self.error('ops', f"{len(self.ops)} operations after flattening; the limit is {LIMITS['maxOps']}. Split the batch")
        for index, op in enumerate(self.ops):
            if isinstance(op.get('as'), str):
                self.declared.setdefault(op['as'], index)
        for index, op in enumerate(self.ops):
            self.at = index
            self._operation(op, self.paths[index])
        self.at = None
        self._hollow(self.made)
        payload = {'ops': self.ops}
        if self.assets:
            payload['assets'] = self.assets
        payload.update(self._views(document))
        if 'dryRun' in document:
            if not isinstance(document['dryRun'], bool):
                self.error('dryRun', 'needs true or false')
            payload['dryRun'] = document['dryRun']
        if self.errors:
            raise DesignOpsError(sorted(self.errors, key=lambda row: -1 if row['op'] is None else row['op']))
        return payload

    def _load_theme(self, value):
        if value is None:
            return
        if isinstance(value, str):
            try:
                value = json.loads((self.base / value).read_bytes())
            except (OSError, ValueError) as problem:
                self.error('theme', f'cannot read the theme file: {problem}')
                return
        if not isinstance(value, dict) or not isinstance(value.get('modes'), list):
            self.error('theme', 'needs a theme file path or the inline output of "design_craft.py theme"')
            return
        self.theme = value

    def _load_assets(self, document):
        assets = document.get('assets') or {}
        if not isinstance(assets, dict):
            self.error('assets', 'needs {"name": {"kind": "image"|"video", "base64": "..."}}')
            assets = {}
        for name, asset in assets.items():
            if not isinstance(asset, dict) or set(asset) != {'kind', 'base64'} or asset['kind'] not in ('image', 'video'):
                self.error(f'assets.{name}', 'needs {"kind": "image"|"video", "base64": "..."}')
                continue
            try:
                data = base64.b64decode(asset['base64'], validate=True)
            except (TypeError, ValueError):
                self.error(f'assets.{name}', 'base64 is not valid')
                continue
            self._asset(f'assets.{name}', name, data)
        images = document.get('images') or {}
        if not isinstance(images, dict):
            self.error('images', 'needs {"name": "path/to/file.png"}')
            return
        for name, path in images.items():
            try:
                file = self.base / path
                if file.stat().st_size > LIMITS['maxAssetBytes']:
                    self.error(f'images.{name}', f"is larger than {LIMITS['maxAssetBytes']} bytes; compress or resize it")
                    continue
                data = file.read_bytes()
            except (OSError, TypeError) as problem:
                self.error(f'images.{name}', f'cannot read the file: {problem}')
                continue
            self._asset(f'images.{name}', name, data)

    def _asset(self, path, name, data):
        import asset_place
        size = None
        if len(data) > LIMITS['maxAssetBytes']:
            self.error(path, f"is larger than {LIMITS['maxAssetBytes']} bytes; compress or resize it")
            return
        if data[4:8] == b'ftyp' or data.startswith(b'\x1aE\xdf\xa3'):
            kind = 'video'
        elif data[:4] == b'GIF8':
            kind, size = 'image', (int.from_bytes(data[6:8], 'little'), int.from_bytes(data[8:10], 'little'))
        elif data.startswith(b'\x89PNG\r\n\x1a\n') or data.startswith(b'\xff\xd8\xff'):
            kind = 'image'
            try:
                asset_place._validate_bytes('png' if data[0] == 0x89 else 'jpeg', data)
            except ValueError as problem:
                self.error(path, str(problem))
                return
        else:
            self.error(path, 'Figma takes PNG, JPEG or GIF images and MP4, MOV or WebM videos')
            return
        if size and not all(1 <= side <= asset_place.MAX_RASTER_DIMENSION for side in size):
            self.error(path, f'images can be at most {asset_place.MAX_RASTER_DIMENSION} px per side')
            return
        if name in self.assets:
            self.error(path, 'is declared twice')
        self.assets[name] = {'kind': kind, 'base64': base64.b64encode(data).decode('ascii')}

    # Flattening ------------------------------------------------------------------------------------

    def _infer(self, raw, nested):
        """Fill in ``op`` and ``type`` where the other keys leave no doubt."""
        raw = dict(raw)
        implied = next((kind for key, kind in (('text', 'TEXT'), ('characters', 'TEXT'), ('svg', 'SVG'), ('component', 'INSTANCE'),
                                               ('children', 'FRAME'), ('layout', 'FRAME')) if key in raw), None)
        if 'op' not in raw and (nested or implied or 'type' in raw):
            raw['op'] = 'create'
        if raw.get('op') == 'create' and implied:
            raw.setdefault('type', implied)
        if raw.get('op') == 'create' and isinstance(raw.get('type'), str):
            raw['type'] = raw['type'].upper().replace('-', '_')
        return raw

    def _flatten(self, raw, path, parent):
        if not isinstance(raw, dict):
            self.error(path, 'needs an object')
            return
        raw = self._infer(raw, parent is not None)
        name = raw.get('op')
        spec = self.contract['ops'].get(name) if isinstance(name, str) else None
        if spec is None:
            manual = next((row for row in catalog()['uiOnly'] if isinstance(name, str) and any(word in name for word in row['match'])), None)
            if name is None:
                self.error(path, 'needs "op"')
            elif manual and not nearest(name, self.contract['ops']):
                self.error(f'{path}.op', f"'{name}' is not possible here. {manual['feature']}: {manual['reason']}")
            else:
                self.error(f'{path}.op', f"unknown operation {show(name)}{nearest(name, self.contract['ops'])}")
            return
        if parent is not None and name != 'create':
            self.error(f'{path}.op', f"children can only be created; move '{name}' to the top level")
            return
        fields = [part for field in spec['req'] for part in field.split('|')] + spec['opt']
        op = _lift(raw, fields, path, self.error)
        children = op.pop('children', [])
        if parent is not None:
            if 'parent' in op:
                self.error(f'{path}.parent', 'is implied by the nesting; remove it')
            op['parent'] = parent
        if not isinstance(children, list):
            self.error(f'{path}.children', 'needs a list')
            children = []
        roots = spec.get('makes') == 'node'
        if 'as' not in op and (children or roots and op.get('parent', 'page') == 'page'):
            op['as'] = self._generated(op.get('type', name))
        self._expand(op, path)
        self.ops.append(op)
        self.paths.append(path)
        if children and op.get('type') not in self.contract['nodeTypes']['containers']:
            sealed = '; override an instance with instance-props or fill its slot' if op.get('type') == 'INSTANCE' else ''
            self.error(f'{path}.children', f"{op.get('type')} cannot hold children{sealed}")
            return
        for index, child in enumerate(children):
            self._flatten(child, f'{path}.children[{index}]', op['as'])

    def _generated(self, kind):
        """A readable name that no document name can take: ``auto/frame-3``."""
        return f"auto/{str(kind).lower().replace('_', '-')}-{len(self.ops) + 1}"

    def _expand(self, op, path):
        """Expand the short notation of one flattened operation."""
        kind = op.get('type')
        if 'props' in op:
            op['props'] = expand(op['props'], self.theme, f'{path}.props', self.error)
        if 'expect' in op and isinstance(op['expect'], dict):
            op['expect'] = expand(op['expect'], self.theme, f'{path}.expect', self.error)
        if op['op'] == 'create':
            props = op.setdefault('props', {})
            if kind == 'TEXT':
                self._text_box(props)
            if kind == 'FRAME' and op.get('parent', 'page') != 'page' and not {'fills', 'fillStyle', 'backgrounds'} & set(props):
                props['fills'] = []  # createFrame() paints frames white; a nested frame is a container
            if kind in ('FRAME', 'COMPONENT') and props.get('layoutMode') in FLOW:
                bound = _bound(props)
                for side, axis in (('width', 'layoutSizingHorizontal'), ('height', 'layoutSizingVertical')):
                    props.setdefault(axis, 'FIXED' if side in props or side in bound else 'HUG')
            if kind in ('FRAME', 'COMPONENT') and props.get('layoutMode') == 'GRID':
                self._grid_box(props, path)
        for field, count in (('ranges', self.contract['textRangeProps']),):
            if isinstance(op.get(field), list):
                op[field] = [self._range(row, count, f'{path}.{field}[{index}]') for index, row in enumerate(op[field])]
        try:
            if op['op'] in ('motion-track', 'motion-track-remove'):
                op['field'] = keyframe_field(op.get('field'))
            if op['op'] == 'motion-track':
                op['track'] = keyframe_track(op.get('track'), f'{path}.track', self.error)
            if op['op'] == 'variable-create' or op['op'] == 'variable-set' and 'values' in op:
                self._values(op, path)
        except Skip:
            pass
        if op['op'] == 'reorder-tracks' and isinstance(op.get('from'), int):
            op['from'] = [op['from']]

    def _range(self, row, allowed, path):
        if not isinstance(row, dict):
            return row
        fields = ('start', 'end', 'match', 'occurrence', 'props')
        row = _lift({key: value for key, value in row.items()}, fields, path, self.error)
        if isinstance(row.get('props'), dict):
            row['props'] = expand(row['props'], self.theme, f'{path}.props', self.error)
        return row

    def _grid_box(self, props, path):
        """createFrame() is 100 x 100; a grid without a size hugs its tracks, which flexible tracks cannot do."""
        bound = _bound(props)
        for side, axis, key, count in (('width', 'layoutSizingHorizontal', 'gridColumnSizes', 'gridColumnCount'),
                                       ('height', 'layoutSizingVertical', 'gridRowSizes', 'gridRowCount')):
            tracks = props.get(key)
            if isinstance(tracks, list) and tracks and not (count == 'gridRowCount' and props.get('gridAutoTracks') == 'ROWS'):
                props.setdefault(count, len(tracks))
            if side in props or side in bound or axis in props:
                continue
            if isinstance(tracks, list) and tracks and props.get(count, len(tracks)) == len(tracks) and all(isinstance(track, dict) and track.get('type') in ('FIXED', 'HUG') for track in tracks):
                props[axis] = 'HUG'
            else:
                self.error(f'{path}.props.{side}', f'a grid with flexible tracks needs "{side[0]}": a number or "fill"; or give every track in {key} the type FIXED or HUG')

    @staticmethod
    def _text_box(props):
        """Give a text layer the resize mode that its size implies."""
        bound = _bound(props)
        horizontal = props.get('layoutSizingHorizontal')
        fixed_width = 'width' in props or 'width' in bound or horizontal in ('FILL', 'FIXED')
        fixed_height = 'height' in props or 'height' in bound or props.get('layoutSizingVertical') in ('FILL', 'FIXED')
        if fixed_width or fixed_height:
            props.setdefault('textAutoResize', 'NONE' if fixed_height else 'HEIGHT')
        if props.get('maxLines') is not None:
            props.setdefault('textTruncation', 'ENDING')

    def _values(self, op, path):
        values = op.get('values')
        if values is None:
            return
        if not isinstance(values, dict) or is_ref(values) or parse_color_keys(values):
            values = {'*': values}
        kind = op.get('type')
        result = {}
        for mode, value in values.items():
            result[mode] = variable_value(value, kind, f'{path}.values.{mode}', self.error)
        op['values'] = result

    def _keep_results(self):
        """Deletes run last, so a delete of something that the batch makes again or uses later would remove the result."""
        rows = [(bool(self.contract['ops'][op['op']].get('last')), path, *_items(op), op) for op, path in zip(self.ops, self.paths)]
        for index, (last, path, _, uses, op) in enumerate(rows):
            if not last:
                continue
            doomed = {item for item in uses if op['op'] != 'mode-remove' or item[0] == 'mode'}
            for at, (other, where, makes, named, _) in enumerate(rows):
                lost = () if other else sorted(doomed & (makes | named if at > index else makes), key=str)
                if lost:
                    kind, name = lost[0]
                    self.error(path, f"deletes the {kind} {show(name)}, which {where} makes or uses. Deletes always run last, so that result would be "
                                     'lost. Delete in a batch of its own first, or change the item in place')
                    break

    def _hoist(self):
        """Move reactions and flows that name a later layer into a ``set`` at the end of the batch."""
        position = {op['as']: index for index, op in reversed(list(enumerate(self.ops))) if isinstance(op.get('as'), str)}
        late = []

        def names(value):
            if is_ref(value):
                yield next(iter(value.values()))
            elif isinstance(value, dict):
                for item in value.values():
                    yield from names(item)
            elif isinstance(value, list):
                for item in value:
                    yield from names(item)

        def target(name, index):
            """The name that this layer has at the end of the batch."""
            for op in self.ops[index + 1:]:
                if op['op'] in ('component-from', 'instance-detach') and op.get('target') == name:
                    name = op.get('as', name)
            return name

        rows = []
        for index, (op, path) in enumerate(zip(self.ops, self.paths)):
            props = op.get('props') if op['op'] in ('create', 'clone', 'set') else None
            links = [key for key in ('reactions', 'flowStartingPoints') if isinstance(props, dict)
                     and any(isinstance(name, str) and position.get(name, -1) >= index for name in names(props.get(key)))]
            targets = {'target': target(op['target'], index)} if links and 'target' in op else {}
            if links and isinstance(op.get('targets'), list):
                targets['targets'] = [target(name, index) for name in op['targets']]
            if links and op['op'] == 'set' and len(links) == len(props):
                late.append(({**op, **targets}, path))  # nothing stays behind, so the whole set waits
                continue
            rows.append((op, path))
            for key in links:
                if op['op'] != 'set' and 'as' not in op:
                    op['as'] = f'auto/link-{index + 1}'
                late.append(({'op': 'set', **(targets if op['op'] == 'set' else {'target': target(op['as'], index)}), 'props': {key: props.pop(key)}}, path))
        rows += late
        # Draftmaru runs these last, because deleting cannot be undone one by one.
        rows.sort(key=lambda row: bool(self.contract['ops'][row[0]['op']].get('last')))
        self.ops, self.paths = [row[0] for row in rows], [row[1] for row in rows]
    # Render and inspect ----------------------------------------------------------------------------

    def _roots(self):
        """What to look at afterwards: new top-level layers, and existing layers that got new children.

        A batch that only edits shows the edited layers.
        """
        def shown(node):
            return node.gone is None and node.kind not in ('PAGE', 'SLICE') and node.props.get('visible') is not False

        existing = {id(node): name for name, node in self.nodes.items() if name != 'page' and shown(node)}
        result = []
        for name, node in self.made:
            if shown(node) and node.parent is not None:
                if node.parent.kind == 'PAGE' and isinstance(name, str):
                    result.append(name)
                elif id(node.parent) in existing:
                    result.append(existing[id(node.parent)])
        if not result:
            for op in self.ops:
                targets = op.get('targets') if isinstance(op.get('targets'), list) else [op.get('target')]
                result += [name for name in targets if isinstance(name, str) and name in self.nodes and id(self.nodes[name]) in existing]
        return list(dict.fromkeys(result))

    def _views(self, document):
        result = {}
        render = document.get('render', not document.get('dryRun', False))
        if render is True:
            roots = self._roots()
            # Only Figma knows which screens hold these layers; the bridge renders each screen once.
            render = roots and [{'target': roots[0], 'screens': roots}]
            result.update({'render': render} if render else {})
        elif render:
            result['render'] = self.renders(render)
        inspect = self.inspection(document.get('inspect', True))
        if inspect:
            result['inspect'] = inspect
        return result

    def renders(self, rows):
        if not isinstance(rows, list) or len(rows) > LIMITS['maxRenders']:
            self.error('render', f"needs true or a list of at most {LIMITS['maxRenders']} renders")
            return []
        result = []
        for index, row in enumerate(rows):
            path = f'render[{index}]'
            row = {'target': row} if isinstance(row, str) else row
            allowed = ('target', 'format', 'scale', 'width', 'height', 'name', 'fps', 'quality', 'loopCount')
            if not isinstance(row, dict) or 'target' not in row:
                self.error(path, 'needs a layer or {"target", "format", "scale"|"width"|"height", "name"}')
                continue
            for key in set(row) - set(allowed):
                self.error(f'{path}.{key}', f'unknown key; allowed: {listing(allowed)}{nearest(key, allowed)}')
            node = self.node(row['target'], f'{path}.target')
            row = {**row, 'format': row.get('format', 'PNG')}
            if row['format'] not in (*STILL, *MOVING):
                self.error(f'{path}.format', f"{show(row['format'])} is not allowed; use {listing((*STILL, *MOVING))}")
            self._moving(row, node, path)
            sizes = [key for key in ('scale', 'width', 'height') if key in row]
            if len(sizes) > 1:
                self.error(path, f"takes only one of {' and '.join(sizes)}")
            for key in sizes:
                if not number(row[key]) or row[key] <= 0:
                    self.error(f'{path}.{key}', 'needs a number greater than 0')
            size = [node.props.get(key) for key in ('width', 'height')] if node else []
            if row['format'] in ('PNG', 'JPG') and len(sizes) <= 1 and all(map(number, size)) and size and all(size):
                key = sizes[0] if sizes else 'scale'
                scale = row.get(key, 1) if key == 'scale' else row[key] / size[key == 'height']
                if number(scale) and size[0] * size[1] * scale ** 2 > LIMITS['maxRenderPixels']:
                    self.error(path, f"is {round(size[0] * scale)} x {round(size[1] * scale)} px; the limit is {LIMITS['maxRenderPixels']} pixels. Lower the scale")
            result.append(row)
        return result

    def _moving(self, row, node, path):
        fields = MOVING.get(row['format'], {}) if isinstance(row['format'], str) else {}
        for name in ('fps', 'quality', 'loopCount'):
            if name in row and name not in fields:
                self.error(f'{path}.{name}', f"does not apply to {row['format']}")
            elif name in row and fields[name] is None and not (type(row[name]) is int and 0 <= row[name] <= GIF_LOOPS):
                self.error(f'{path}.{name}', f'needs a whole number from 0 (forever) to {GIF_LOOPS}')
            elif name in row and fields[name] is not None and row[name] not in fields[name]:
                self.error(f'{path}.{name}', f'needs {listing(fields[name])}')
        if not fields:
            return
        if 'scale' in row and row['scale'] not in MOVING_SCALES:
            self.error(f'{path}.scale', f"{row['format']} takes {listing(MOVING_SCALES)}; or give a width or a height")
        if node and (node.kind not in (None, 'FRAME') or node.parent and node.parent.kind not in (None, 'PAGE')):
            self.error(f'{path}.target', f"{row['format']} needs an animated frame that lies directly on a page")

    def inspection(self, value):
        if value is True or not value:
            return bool(value)
        if isinstance(value, list):
            value = {'targets': value}
        if not isinstance(value, dict) or set(value) - {'targets', 'depth', 'outline'} or not isinstance(value.get('targets'), list) or not value['targets']:
            self.error('inspect', 'needs true, a list of layers or {"targets": [...], "depth": n}')
            return False
        for index, target in enumerate(value['targets']):
            self.node(target, f'inspect.targets[{index}]')
        if 'depth' in value and (type(value['depth']) is not int or value['depth'] < 0):
            self.error('inspect.depth', 'needs a whole number of at least 0')
        if not isinstance(value.get('outline', False), bool):
            self.error('inspect.outline', 'needs true or false')
        return value


def parse_color_keys(value):
    """A dict that is one variable value, not a map of modes."""
    return set(value) in ({'r', 'g', 'b'}, {'r', 'g', 'b', 'a'}, {'color', 'opacity'}) or 'type' in value


def compile_document(document, base='.'):
    """Return the Compiled document. Raises DesignOpsError with every problem found."""
    compiler = Compiler(document, base)
    return Compiled(compiler.run(), compiler.warnings, compiler.paths)


def compile_look(*, render=(), inspect=None, reconcile=None, lists=()):
    """Build the payload of a read-only ``design-look`` plan."""
    compiler = Compiler({}, '.')
    result = {}
    if render:
        result['render'] = compiler.renders(list(render))
    if inspect:
        result['inspect'] = compiler.inspection(inspect)
    if reconcile:
        if not re.fullmatch(r'[0-9a-f]{32}', reconcile):
            compiler.error('reconcile', 'needs the 32-digit plan id that the run printed')
        result['reconcile'] = reconcile
    names = ('styles', 'variables', 'library-variables', 'components', 'all-components', 'not-imported', 'pages', 'animations', 'shaders', 'annotation-categories', 'fonts')
    for name in lists:
        if name not in names and not re.fullmatch(r'fonts:.+', name):
            compiler.error('list', f'unknown list {show(name)}; use {listing(names)} or fonts:Family{nearest(name, names)}')
    if lists:
        result['list'] = list(lists)
    if not result:
        compiler.error('look', 'needs at least one of --outline, --node, --render, --list and --reconcile')
    if compiler.errors:
        raise DesignOpsError(compiler.errors)
    return result
