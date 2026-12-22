"""Check JSON values against the pinned Figma Plugin API declarations.

The shapes of paints, effects, reactions, vector networks and keyframes are read from
``library/figma-api``. Nothing here repeats an enum or a field list of the typings.
"""
from __future__ import annotations

from functools import cached_property, lru_cache
import difflib
import json
from pathlib import Path
import re

import color_values
import figma_api_inventory

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / 'library' / 'design-ops' / 'contract.json'
REF_KEYS = ('$var', '$style', '$ref', '$image', '$video')

_TOKEN = re.compile(
    r"(?P<skip>\s+|//[^\n]*|/\*.*?\*/)|'(?P<str>(?:[^'\\]|\\.)*)'|(?P<num>-?\d+(?:\.\d+)?)"
    r"|(?P<id>[A-Za-z_$][\w$]*)|(?P<op>=>|[{}\[\]()<>|&:;,?=.])", re.S)
_PRIMITIVES = {'string': str, 'number': (int, float), 'boolean': bool}

# (declaration name pattern, fields, minimum, maximum, integer). Source: the doc comments of the typings.
_RANGES = tuple((re.compile(owner), frozenset(fields.split()), low, high, whole) for owner, fields, low, high, whole in (
    (r'RGBA?(WithColorSpace)?', 'r g b a', 0, 1, False),
    (r'\w*Paint|NoiseEffect\w*', 'opacity', 0, 1, False),
    (r'ColorStop|VariableWidthPoint|TextPathStartData', 'position', 0, 1, False),
    (r'VariableWidthPoint', 'width', 0, None, False),
    (r'ArcData', 'innerRadius', 0, 1, False),
    (r'\w*Effect\w*', 'radius startRadius noiseSize density', 0, None, False),
    (r'GlassEffect', 'lightIntensity refraction dispersion', 0, 1, False),
    (r'GlassEffect', 'depth', 1, None, False),
    (r'\w*LayoutGrid', 'gutterSize sectionSize', 0, None, False),
    (r'RowsColsLayoutGrid', 'count', 1, None, True),
    (r'ExportSettingsConstraints|VideoExportConstraint', 'value', .01, None, False),
    (r'(Image|Video|Pattern)Paint', 'scalingFactor', .01, None, False),
    (r'ImageFilters', 'exposure contrast saturation temperature tint highlights shadows', -1, 1, False),
    (r'DynamicStrokeProperties', 'frequency', .01, 20, False),
    (r'DynamicStrokeProperties', 'smoothen', 0, 1, False),
    (r'DynamicStrokeProperties|ScatterBrushProperties', 'wiggle gap', 0, None, False),
    (r'ScatterBrushProperties', 'sizeJitter', 0, 3, False),
    (r'ScatterBrushProperties', 'angularJitter rotation', -180, 180, False),
    (r'\w*RepeatModifier', 'count', 1, None, True),
    (r'VectorSegment', 'start end', 0, None, True),
    (r'VectorVertex', 'cornerRadius', 0, None, False),
    (r'GridTrackSize', 'value', 0, None, False),
    (r'TextPathStartData', 'segment', 0, None, True),
    (r'ManualKeyframeInput', 'timelinePosition', 0, None, False),
    (r'\w*Transition|\w*AnimationStyleConfiguration', 'duration timelineOffset', 0, None, False),
    (r'NormalizedSpring', 'bounce', 0, 1, False),
    (r'EasingFunctionBezier', 'x1 x2', 0, 1, False),
    (r'EasingFunctionSpring|PhysicalSpring', 'mass stiffness', .0001, None, False),
    (r'EasingFunctionSpring|PhysicalSpring', 'damping', 0, None, False),
    (r'Trigger', 'timeout delay mediaHitTime', 0, None, False),
    (r'Action', 'amountToSkip newTimestamp', 0, None, False),
    (r'SlotSettings', 'minChildren maxChildren', 0, None, True),
))
# Numbers and colours that figma.variables.setBoundVariableFor* or a stop alias can bind.
_BINDABLE = tuple((re.compile(owner), frozenset(fields.split()), kind) for owner, fields, kind in (
    (r'SolidPaint|ColorStop', 'color', 'COLOR'),
    (r'(Drop|Inner)ShadowEffect', 'color', 'COLOR'),
    (r'(Drop|Inner)ShadowEffect', 'radius spread', 'FLOAT'),
    (r'BlurEffect\w*', 'radius', 'FLOAT'),
    (r'RowsColsLayoutGrid', 'sectionSize count offset gutterSize', 'FLOAT'),
    (r'GridLayoutGrid', 'sectionSize', 'FLOAT'),
))


def nearest(name, options):
    """Return ``; did you mean 'x'?`` or an empty string."""
    options = [str(item) for item in options]
    lowered = {item.casefold(): item for item in options}
    wanted = str(name).casefold()
    match = [lowered[wanted]] if wanted in lowered else difflib.get_close_matches(str(name), options, 1, .55)
    if not match:
        match = [lowered[item] for item in difflib.get_close_matches(wanted, lowered, 1, .6)]
    return f"; did you mean '{match[0]}'?" if match else ''


def listing(options, limit=24):
    options = [str(item) for item in options]
    return ', '.join(options[:limit]) + (f', ... ({len(options)} total)' if len(options) > limit else '')


def show(value):
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= 80 else text[:77] + '...'


class _Parser:
    def __init__(self, text):
        self.tokens = []
        position = 0
        line = 0
        while position < len(text):
            match = _TOKEN.match(text, position)
            if match is None:
                raise ValueError(f'Unsupported declaration syntax near {text[position:position + 30]!r}')
            position = match.end()
            if match['skip'] is not None:
                line += match['skip'].count('\n')
                continue
            self.tokens.append((match.lastgroup, match[match.lastgroup], line))
        self.at = 0

    def peek(self, offset=0):
        index = self.at + offset
        return self.tokens[index] if index < len(self.tokens) else (None, None, 0)

    def take(self, value=None):
        token = self.peek()
        if value is not None and token[1] != value:
            raise ValueError(f'Expected {value!r} in declaration, found {token[1]!r}')
        self.at += 1
        return token

    def accept(self, value):
        token = self.peek()
        if token[0] == 'op' and token[1] == value:
            self.at += 1
            return True
        return False

    def type(self):
        self.accept('|')
        items = [self.intersection()]
        while self.accept('|'):
            items.append(self.intersection())
        return items[0] if len(items) == 1 else ('union', items)

    def intersection(self):
        items = [self.postfix()]
        while self.accept('&'):
            items.append(self.postfix())
        return items[0] if len(items) == 1 else ('inter', items)

    def postfix(self):
        node = self.primary()
        while self.peek()[:2] == ('op', '[') and self.peek()[2] == self.tokens[self.at - 1][2]:
            self.take()
            if self.accept(']'):
                node = ('array', node)
            else:  # an indexed access such as PluginAPI['mixed'] is never a JSON value
                self.type()
                self.take(']')
                node = ('never',)
        return node

    def primary(self):
        kind, value, _ = self.take()
        if kind == 'str':
            return ('lit', value)
        if kind == 'num':
            return ('lit', float(value) if '.' in value else int(value))
        if kind == 'id':
            if value == 'readonly':
                return self.postfix()
            if value in ('true', 'false'):
                return ('lit', value == 'true')
            args = []
            if self.accept('<'):
                args.append(self.type())
                while self.accept(','):
                    args.append(self.type())
                self.take('>')
            return ('name', value, args)
        if value == '(':
            node = self.type()
            self.take(')')
            return node
        if value == '[':
            items = []
            while not self.accept(']'):
                items.append(self.type())
                self.accept(',')
            return ('tuple', items)
        if value == '{':
            members, index = {}, None
            while not self.accept('}'):
                name, node = self.member()
                if name is None:
                    index = node
                else:
                    members[name] = node
            return ('obj', '', members, index)
        raise ValueError(f'Unsupported declaration token {value!r}')

    def member(self):
        """Parse one property. An index signature returns ``(None, (key type, value type))``."""
        if self.peek()[1] == 'readonly' and self.peek(1)[1] not in (':', '?'):
            self.take()
        kind, name, _ = self.take()
        key = None
        if (kind, name) == ('op', '['):
            kind, name, _ = self.take()
            if kind == 'id':
                separator = self.take()[1]
                key = self.type() if separator in ('in', ':') else None
                name = None
            self.take(']')
        optional = self.accept('?')
        self.take(':')
        node = self.type()
        while self.accept(';') or self.accept(','):
            pass
        return (None, (key, node)) if name is None else (name, (node, optional))


@lru_cache(maxsize=None)
def parse(text):
    return _Parser(text).type()


class Typings:
    """Structural checks over the declarations. ``extra`` adds types newer than the pinned file."""

    def __init__(self, extra=None):
        self.extra = {key: value for key, value in (extra or {}).items() if key != 'version'}
        self._resolved = {}

    @cached_property
    def index(self):
        return figma_api_inventory.MemberIndex(json.loads(figma_api_inventory.INDEX.read_bytes()))

    def named(self, name):
        """Resolve a declaration name, or return None when the typings do not have it."""
        if name not in self._resolved:
            self._resolved[name] = self._resolve(name)
        return self._resolved[name]

    def _resolve(self, name):
        rows = self.index.declarations.get(name)
        node = None
        if rows and rows[-1]['kind'] == 'TypeAliasDeclaration':
            node = parse(rows[-1]['signature'].split('=', 1)[1])
        elif rows:
            members = {}
            for row in self.index.inherited(name):
                if row['kind'] == 'PropertySignature':
                    key, member = _Parser(row['signature']).member()
                    members[key] = member
                elif row['kind'] == 'IndexSignature':
                    _, index = _Parser(row['signature']).member()
                    members[None] = index
            index = members.pop(None, None)
            node = ('obj', name, members, index)
        if name in self.extra:
            added = parse(self.extra[name])
            node = added if node is None else ('union', [node, added])
        return self._tag(node, name)

    def _tag(self, node, name):
        if node and node[0] == 'obj' and not node[1]:
            return ('obj', name, node[2], node[3])
        if node and node[0] == 'union':
            return ('union', [self._tag(item, name) for item in node[1]])
        return node

    def options(self, node):
        """Flatten a type to its non-union alternatives."""
        if node is None or node[0] == 'never':
            return []
        if node[0] == 'union':
            return [item for part in node[1] for item in self.options(part)]
        if node[0] == 'name' and node[1] not in _PRIMITIVES:
            name, args = node[1], node[2]
            if name in ('Array', 'ReadonlyArray'):
                return [('array', args[0])]
            if name in ('null', 'undefined'):
                return [('null',)] if name == 'null' else []
            if name in ('any', 'unknown', 'Object'):
                return [('any',)]
            if name == 'Partial':
                return self.options(args[0])
            if name == 'Record':
                return [('obj', '', {}, (args[0], args[1]))]
            resolved = self.named(name)
            if resolved is None:
                raise ValueError(f'Type {name} is not in the pinned typings')
            return self.options(resolved)
        if node[0] == 'inter':
            members, index = {}, None
            for part in node[1]:
                for option in self.options(part):
                    if option[0] == 'obj':
                        members.update(option[2])
                        index = index or option[3]
            return [('obj', '', members, index)]
        return [node]

    def literals(self, node):
        return [item[1] for item in self.options(node) if item[0] == 'lit']

    def check(self, value, node, path, error, reference):
        """Report each problem through ``error(path, message)`` and each reference through ``reference``.

        ``reference(path, key, name, wanted)`` receives ``$var``/``$ref``/``$style``/``$image``/``$video``.
        """
        if isinstance(node, str):
            node = parse(node)
        self._check(value, node, path, error, reference, None)

    def _check(self, value, node, path, error, reference, bindable):
        options = self.options(node)
        if isinstance(value, dict) and len(value) == 1:
            key = next(iter(value))
            if key in REF_KEYS:
                self._reference(value, key, options, path, error, reference, bindable)
                return
        kinds = {item[0] for item in options}
        if 'any' in kinds:
            return
        if value is None:
            if 'null' not in kinds:
                error(path, f'null is not allowed; expected {self.describe(node)}')
            return
        if isinstance(value, dict):
            self._check_object(value, [item for item in options if item[0] == 'obj'], node, path, error, reference)
            return
        if isinstance(value, list):
            self._check_list(value, options, node, path, error, reference)
            return
        if isinstance(value, (int, float)) and not isinstance(value, bool) and not color_values.is_finite_number(value):
            error(path, 'must be a finite number')
            return
        for item in options:
            if item[0] == 'lit' and type(item[1]) is bool and item[1] is value:
                return
            if item[0] == 'lit' and not isinstance(value, bool) and type(item[1]) is not bool and item[1] == value:
                return
            if item[0] == 'name' and isinstance(value, _PRIMITIVES[item[1]]) and (item[1] == 'boolean' or not isinstance(value, bool)):
                return
        literals = [item[1] for item in options if item[0] == 'lit']
        if literals and isinstance(value, str):
            error(path, f"'{value}' is not allowed; use one of {listing(literals)}{nearest(value, literals)}")
        else:
            error(path, f'expected {self.describe(node)}, got {show(value)}')

    def _reference(self, value, key, options, path, error, reference, bindable):
        name = value[key]
        accepts_alias = any(item[0] == 'obj' and item[1] == 'VariableAlias' for item in options)
        accepts_text = any(item[0] == 'name' and item[1] == 'string' for item in options)
        if not isinstance(name, str) or not name:
            error(path, f'{key} needs a non-empty string')
        elif key == '$var' and not (bindable or accepts_alias or path.rpartition('.')[2] == 'variableId'):
            error(path, 'Figma cannot bind a variable here')
        elif key in ('$ref', '$style') and not accepts_text:
            error(path, f'{key} is not allowed here')
        elif key in ('$image', '$video') and path.rpartition('.')[2] != {'$image': 'imageHash', '$video': 'videoHash'}[key]:
            error(path, f"{key} belongs in {'imageHash' if key == '$image' else 'videoHash'}")
        else:
            reference(path, key, name, bindable)

    def _check_list(self, value, options, node, path, error, reference):
        for item in options:
            if item[0] == 'array':
                for position, entry in enumerate(value):
                    self._check(entry, item[1], f'{path}[{position}]', error, reference, None)
                return
            if item[0] == 'tuple':
                if len(value) != len(item[1]):
                    error(path, f'needs {len(item[1])} items, got {len(value)}')
                for position, (entry, part) in enumerate(zip(value, item[1])):
                    self._check(entry, part, f'{path}[{position}]', error, reference, None)
                return
        error(path, f'expected {self.describe(node)}, got a list')

    def _narrow(self, value, objects, path, error):
        """Pick the union members that a literal field such as ``type`` selects."""
        for key in sorted({name for item in objects for name in item[2]}, key=lambda name: name != 'type'):
            allowed = {id(item): self.literals(item[2][key][0]) for item in objects if key in item[2]}
            if len(objects) < 2 or not all(allowed.get(id(item)) for item in objects) or len(set(map(tuple, allowed.values()))) < 2:
                continue
            choices = list(dict.fromkeys(choice for part in allowed.values() for choice in part))
            if key not in value:
                if all(not item[2][key][1] for item in objects):
                    error(path, f"needs '{key}': one of {listing(choices)}")
                    return None
                continue
            kept = [item for item in objects if value[key] in allowed[id(item)]]
            if not kept:
                error(f'{path}.{key}', f"{show(value[key])} is not allowed; use one of {listing(choices)}{nearest(value[key], choices)}")
                return None
            objects = kept
        return objects

    def _check_object(self, value, objects, node, path, error, reference):
        if not objects:
            error(path, f'expected {self.describe(node)}, got an object')
            return
        objects = self._narrow(value, objects, path, error)
        if objects is None:
            return
        best = None
        for item in objects:
            errors, references = [], []
            self._check_members(value, item, path, lambda *row: errors.append(row), lambda *row: references.append(row))
            if best is None or len(errors) < len(best[0]):
                best = (errors, references)
            if not errors:
                break
        for row in best[0]:
            error(*row)
        for row in best[1]:
            reference(*row)

    def _check_members(self, value, item, path, error, reference):
        _, owner, members, index = item
        for key, entry in value.items():
            where = f'{path}.{key}'
            if key in members:
                bindable = next((kind for pattern, fields, kind in _BINDABLE
                                 if key in fields and pattern.fullmatch(owner)), None)
                if owner in ('DropShadowEffect', 'InnerShadowEffect') and key == 'offset' and isinstance(entry, dict):
                    for axis in ('x', 'y'):
                        self._check(entry.get(axis), parse('number'), f'{where}.{axis}', error, reference, 'FLOAT')
                    if set(entry) != {'x', 'y'}:
                        error(where, 'needs exactly x and y')
                    continue
                self._check(entry, members[key][0], where, error, reference, bindable)
                self._range(entry, owner, key, where, error)
            elif index is not None:
                keys = self.literals(index[0]) if index[0] else []
                if keys and key not in keys:
                    error(where, f'unknown key; allowed: {listing(keys)}{nearest(key, keys)}')
                else:
                    self._check(entry, index[1], where, error, reference, None)
            else:
                error(where, f"unknown field for {owner or 'this object'}; allowed: {listing(members)}{nearest(key, members)}")
        for key, (_, optional) in members.items():
            if not optional and key not in value:
                error(path, f"{owner + ' ' if owner else ''}needs '{key}'")

    @staticmethod
    def _range(value, owner, key, path, error):
        if not color_values.is_finite_number(value):
            return
        for pattern, fields, low, high, whole in _RANGES:
            if key in fields and pattern.fullmatch(owner):
                check_number(value, low, high, whole, path, error)

    def describe(self, node):
        """One short line for an error message."""
        if isinstance(node, str):
            node = parse(node)
        if node[0] == 'union':
            return ' | '.join(dict.fromkeys(self.describe(item) for item in node[1] if item[0] != 'never'))
        if node[0] == 'lit':
            return show(node[1])
        if node[0] == 'array':
            return f'[{self.describe(node[1])}]'
        if node[0] == 'tuple':
            return f"[{', '.join(self.describe(item) for item in node[1])}]"
        if node[0] == 'name':
            if node[1] in ('Array', 'ReadonlyArray'):
                return f'[{self.describe(node[2][0])}]'
            literals = self.literals(node) if node[1] not in _PRIMITIVES and node[1] != 'any' else []
            return ' | '.join(map(show, literals)) if 0 < len(literals) <= 12 else node[1]
        if node[0] == 'obj':
            if node[1]:
                return node[1]
            fields = [f"{key}{'?' if optional else ''}: {self.describe(kind)}" for key, (kind, optional) in node[2].items()]
            return '{' + ', '.join(fields or ['...']) + '}'
        return node[0]

    def shapes(self, node):
        """List each alternative of a type with its fields, for the catalog."""
        rows = []
        for item in self.options(parse(node) if isinstance(node, str) else node):
            if item[0] == 'array':
                return self.shapes(item[1])
            if item[0] == 'lit' and len(rows) == 1 and not rows[0].endswith('}'):
                rows[0] += f' | {show(item[1])}'
            elif item[0] == 'obj':
                rows.append(f"{item[1]} {self.describe(('obj', '', item[2], item[3]))}".strip())
            elif item[0] != 'null':
                rows.append(self.describe(item))
        return rows


def check_number(value, low, high, whole, path, error):
    if whole and value != int(value):
        error(path, f'must be a whole number, got {show(value)}')
    elif (low is not None and value < low) or (high is not None and value > high):
        wanted = f'between {low} and {high}' if low is not None and high is not None else (
            f'at least {low}' if low is not None else f'at most {high}')
        error(path, f'must be {wanted}, got {show(value)}')


@lru_cache(maxsize=1)
def catalog():
    """Task groups, examples and editor-only features."""
    return json.loads(CONTRACT_PATH.with_name('catalog.json').read_bytes())


@lru_cache(maxsize=1)
def contract():
    return json.loads(CONTRACT_PATH.read_bytes())


@lru_cache(maxsize=1)
def typings():
    return Typings(contract().get('newerTypes'))
