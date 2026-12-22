"""How wide text is and where its lines end.

Figma breaks Korean and Japanese between any two characters and has no setting to keep words whole. The kit therefore
measures text before it is drawn and puts line breaks at word spaces (Korean) or between phrases (Japanese) where a line
would otherwise split a word. The same measuring sizes table columns after their content.
"""
from __future__ import annotations

import math
import re

# Advance of the characters 32 to 126 in hundredths of an em, regular weight, measured in the font files.
INTER = ('28 29 47 63 64 98 64 30 36 36 50 66 29 46 29 36 63 41 61 62 65 59 62 57 62 62 29 30 66 66 66 51 97 69 65 73 72 60 59 75 74 27 57 67 57 90 75 76 64 76 64 64 65 74 69 99 68 68 63 36 36 36 47 46 32 '
         '56 61 57 61 58 37 61 59 24 24 55 24 88 59 60 61 61 38 53 33 59 56 82 55 56 55 43 33 43 66')
NOTO = ('22 32 47 56 56 92 68 28 34 34 47 56 28 35 28 39 56 56 56 56 56 56 56 56 56 56 28 28 56 56 56 47 95 61 66 64 69 59 55 69 73 29 54 65 54 81 72 74 63 74 64 60 60 72 57 88 57 53 60 34 39 34 56 56 61 '
        '56 62 51 62 55 32 56 61 28 28 55 28 93 61 61 62 62 39 47 38 61 52 80 50 52 48 34 27 34 56')
TABLES = {name: {chr(32 + at): int(value) / 100 for at, value in enumerate(row.split())} for name, row in (('latin', INTER), ('cjk', NOTO))}
OTHER = {'–': .54, '—': .95, '’': .28, '‘': .28, '“': .47, '”': .47, '·': .4, '°': .42, '€': .62, '¥': .56, '…': .95, '£': .6}
HEAVY = {'Medium': 1.015, 'SemiBold': 1.035, 'Semi Bold': 1.035, 'Bold': 1.045, 'ExtraBold': 1.06, 'Extra Bold': 1.06}
KANA_SMALL = set('ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮー々')
CLOSING = set('、。，．！？」』）〉》】〕ー〜…,.!?)”’')


def advance(text, style, script='latin'):
    """Width of one line in pixels."""
    table = TABLES['latin' if script == 'latin' else 'cjk']
    size, track = style['fontSize'], style['letterSpacing']['value'] / 100
    hangul = 1 if 'Serif' in style['fontName']['family'] else .92
    total = sum(table.get(c) or OTHER.get(c) or (hangul if '가' <= c <= '힣' else 1 if c >= '⺀' else .6) for c in text)
    # An unknown heading face can be wider than the measured ones; the Latin serif in use is narrower.
    return size * (total * HEAVY.get(style['fontName']['style'], 1) + track * len(text))


def width(text, style, script='latin'):
    return max((advance(line, style, script) for line in str(text).split('\n')), default=0)


def _phrases(text):
    """Japanese text cut where a reader pauses: after punctuation, and where kana ends and a new word begins."""
    parts, start = [], 0
    for at in range(1, len(text)):
        before, here = text[at - 1], text[at]
        if here in CLOSING or here in KANA_SMALL or before in '「『（〈《':
            continue
        kana, pause = '぀' <= before <= 'ゟ', before in '、。，！？」』） '
        if pause or kana and not '぀' <= here <= 'ゟ' or here in '「『（' :
            parts.append(text[start:at])
            start = at
    return [*parts, text[start:]]


def _joined(parts):
    """Phrases with their describing words: a title may not break between 割れた and 器."""
    out = []
    for part in parts:
        if out and out[-1][-1] in 'たるいなの':
            out[-1] += part
        else:
            out.append(part)
    return out


def _fill(parts, limit, measure):
    """Greedy lines from unbreakable parts."""
    lines = ['']
    for part in parts:
        if lines[-1] and measure((lines[-1] + part).rstrip()) > limit:
            lines.append('')
        lines[-1] += part
    return [line.rstrip() for line in lines]


def _broken_by_character(text, limit, measure):
    lines = ['']
    for at, c in enumerate(text):
        if lines[-1] and c not in CLOSING and measure(lines[-1] + c) > limit:
            lines.append('')
        lines[-1] += c
    return lines


def wrap(text, style, room, script, balance=False):
    """``text`` with line breaks for a column ``room`` wide. Latin text comes back unchanged: Figma keeps its words whole."""
    if script == 'latin' or room <= 0:
        return text
    measure = lambda line: advance(line, style, script)
    # Fonts differ a little from the measured one; a line that ends early is better than a single word on the next.
    limit = room * (.95 if balance else .97)
    out = []
    for line in str(text).split('\n'):
        if measure(line) <= limit:
            out.append(line)
            continue
        sentences = re.findall(r'.+?[.。!?！？]+[」』”]?\s*|.+$', line) if balance else []
        if len(sentences) > 1:
            # A title or quote of two sentences reads best when the second starts a line, unless that costs more than one.
            own = [part for sentence in sentences for part in wrap(sentence.rstrip(), style, room, script, True).split('\n')]
            if len(own) <= math.ceil(measure(line) / limit) + 1:
                out += own
                continue
        if script == 'ko' or re.fullmatch(r'[\x00-\x7f]+', line):
            parts = re.findall(r'\S+\s*', line)
        else:
            parts = _phrases(line)
            # A word that describes the next one stays with it, unless the two are too wide for the column.
            joined = _joined(parts)
            if all(measure(part) <= limit for part in joined):
                parts = joined
            plain = _broken_by_character(line, limit, measure)
            # Running text may break anywhere in Japanese; only a stray ending is worth a change.
            if not balance and len(plain[-1]) >= 4:
                out.append(line)
                continue
        if len(parts) < 2 or any(measure(part.rstrip()) > limit for part in parts):
            out.append(line)
            continue
        lines = _fill(parts, limit, measure)
        # Narrow the measure while the count of lines holds: titles become even, other text only loses a stray last word.
        goal = .8 if balance else .3
        narrow = limit
        while len(lines) > 1 and measure(lines[-1]) < goal * max(map(measure, lines)) and narrow > limit * .55:
            narrow -= limit * .02
            tried = _fill(parts, narrow, measure)
            if len(tried) > len(lines) or any(measure(part.rstrip()) > narrow for part in parts):
                break
            lines = tried
        out += lines
    return '\n'.join(out)


# Widths of layers ---------------------------------------------------------------------------------------

def _pads(layer, kit):
    pad = layer.get('padding', 0)
    pad = [kit.plain(side) for side in (pad if isinstance(pad, list) else [pad])]
    return {1: pad * 4, 2: pad * 2, 4: pad}[len(pad)]


def _characters(layer, values):
    name = layer.get('_link', {}).get('characters')
    return str((values or {}).get(name, layer['text']))


def _shown(layer, values):
    name = layer.get('_link', {}).get('visible')
    return (values or {}).get(name, layer.get('visible', True)) is not False


def _side(layer, kit):
    """Given width: a number, 'fill', or None for hug."""
    value = layer['size'][0] if 'size' in layer else layer.get('w')
    value = kit.plain(value) if isinstance(value, dict) else value
    return None if value == 'hug' else value


def _inside(layer, kit, values):
    """The layer to lay out and the property values that hold in it: for an instance its component."""
    if layer['type'] != 'INSTANCE':
        return layer, values
    # A swapped part has the width of what was swapped in.
    path = (values or {}).get(layer.get('_link', {}).get('mainComponent'), layer['component'])
    main = kit.made.get(path)
    return ({**main, **{key: layer[key] for key in ('w', 'size') if key in layer}}, {**kit.defaults.get(path, {}), **layer.get('_values', {})}) if main else (layer, values)


def _line(layer, kit, values):
    return width(_characters(layer, values), kit.theme['type'][layer['textStyle'][len('craft.t/'):]], kit.script)


def natural(layer, kit, values=None):
    """Width a layer takes when nothing holds it."""
    given = _side(layer, kit)
    if isinstance(given, (int, float)):
        return given
    if layer['type'] == 'TEXT':
        return min(_line(layer, kit, values), layer.get('maxWidth', 1e9))
    layer, values = _inside(layer, kit, values)
    given = _side(layer, kit)
    if isinstance(given, (int, float)):
        return given
    children = [child for child in layer.get('children', []) if _shown(child, values) and child.get('layoutPositioning') != 'ABSOLUTE']
    if not children:
        return layer.get('minWidth', 0)
    pads, gap = _pads(layer, kit), layer.get('gap', 0)
    gap = kit.plain(gap[0] if isinstance(gap, list) else gap)
    widths = [natural(child, kit, values) for child in children]
    whole = sum(widths) + gap * (len(widths) - 1) if layer.get('layout') == 'row' else max(widths)
    return max(layer.get('minWidth', 0), whole + pads[1] + pads[3])


def settle(layer, room, kit, values=None, holder=None):
    """Walk down from a known width and break the lines of every text that has more than one."""
    if not _shown(layer, values):
        return
    given = _side(layer, kit)
    wide = room if given == 'fill' else given if given is not None else min(natural(layer, kit, values), layer.get('maxWidth', 1e9))
    wide = min(wide, layer.get('maxWidth', 1e9))
    if layer['type'] == 'TEXT':
        # A hugging text with a maximum breaks too, once it is longer than that.
        held = given is not None or _line(layer, kit, values) > layer.get('maxWidth', 1e9)
        if held and layer.get('maxLines') != 1:
            name = layer.get('_link', {}).get('characters')
            text, style = _characters(layer, values), layer['textStyle'][len('craft.t/'):]
            done = wrap(text, kit.theme['type'][style], wide, kit.script, style.startswith(('display', 'heading')))
            if done != text and holder is None:
                layer['text'] = done
            elif name and holder is not None and done != holder.get('_values', {}).get(name, kit.broken.get(holder['component'], {}).get(name, text)):
                holder.setdefault('_values', {})[name] = done
        return
    if layer['type'] == 'INSTANCE':
        # Text of an instance inside an instance has no property on the outside.
        if values is not None or layer['component'] not in kit.made:
            return
        holder = layer
        layer, values = _inside(layer, kit, values)
    children = [child for child in layer.get('children', []) if _shown(child, values)]
    pads, gap = _pads(layer, kit), layer.get('gap', 0)
    inner = wide - pads[1] - pads[3]
    if layer.get('layout') == 'grid':
        gap = kit.plain(gap[1] if isinstance(gap, list) else gap)
        sizes = layer['gridColumnSizes']
        fixed = sum(size['value'] for size in sizes if size['type'] == 'FIXED')
        share = (inner - fixed - gap * (len(sizes) - 1)) / max(1, sum(size['type'] == 'FLEX' for size in sizes))
        for child in children:
            at, span = child['gridCell'][1], child.get('gridColumnSpan', 1)
            settle(child, sum(size['value'] if size['type'] == 'FIXED' else share for size in sizes[at:at + span]) + gap * (span - 1), kit, values, holder)
        return
    flowing = [child for child in children if child.get('layoutPositioning') != 'ABSOLUTE']
    if layer.get('layout') == 'row':
        gap = kit.plain(gap[0] if isinstance(gap, list) else gap)
        fills = [child for child in flowing if _side(child, kit) == 'fill']
        taken = sum(natural(child, kit, values) for child in flowing if _side(child, kit) != 'fill') + gap * max(0, len(flowing) - 1)
        for child in flowing:
            settle(child, max(0, inner - taken) / max(1, len(fills)), kit, values, holder)
    else:
        for child in flowing:
            settle(child, inner, kit, values, holder)
