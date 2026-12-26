"""The content of a screen pattern: what a file replaces, which parts an empty list leaves out and what is still sample text."""
from __future__ import annotations

from collections import Counter
import copy
import json
import re

# An empty list leaves out the part of the page that it fills: pattern -> list in the content -> names of that part.
PARTS = {
    'dashboard': {'dashboard.kpis': ('Key figures',), 'dashboard.values': ('Sales',), 'dashboard.kilns': ('In progress',), 'dashboard.todo': ('Tasks', 'Before you leave'), 'orders': ('Latest orders',)},
    'table': {'table.events': ('History',)},
    'settings': {'settings.hours': ('Hours',), 'settings.toggles': ('Switches',)},
    'detail': {'detail.facts': ('Facts',)},
    'checkout': {'checkout.options': ('Delivery',), 'checkout.lines': ('Lines',)},
    'search': {'search.groups': ('Filters',)},
    'landing': {'classes': ('Classes',), 'landing.how': ('How it works',)},
    'article': {'article.others': ('More',), 'article.data': ('Firing',)},
    'pricing': {'pricing.questions': ('Before you decide',), 'pricing.rows': ('Facts',)},
    'profile': {'classes': ('Next class',), 'profile.stats': ('Numbers',), 'profile.links': ('Links',), 'profile.pieces': ('Shelf',)},
}
# Their parts take measures from the rows, so they are built with sample rows before they go.
MEASURED = {'dashboard.kpis', 'dashboard.values', 'orders', 'classes', 'profile.pieces'}


def merge(base, over, path=''):
    """``over`` on top of ``base``; lists are replaced as a whole."""
    for kind, name in ((dict, 'an object'), (list, 'a list')):
        if isinstance(base, kind) and not isinstance(over, kind):
            raise ValueError(f'{path or "the content"} must be {name}')
    if not isinstance(base, dict):
        return over
    # An empty object, such as "images", takes any name.
    unknown = sorted(set(over) - set(base)) if base else []
    if unknown:
        raise ValueError(f'unknown content {", ".join(unknown)}; known here: {", ".join(base)}')
    return {**base, **{key: merge(base.get(key), value, f'{path}.{key}' if path else key) for key, value in over.items()}}


def rows(value, path=''):
    """``(path, value)`` of everything in the content that is not an object."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from rows(item, f'{path}.{key}' if path else key)
    else:
        yield path, value


def _refill(words, path, sample):
    *above, last = path.split('.')
    (words[above[0]] if above else words)[last] = (sample[above[0]] if above else sample)[last]


def refilled(name, words, content, sample):
    """The words with sample rows in every list that is empty to leave out a part of the screen."""
    words = copy.deepcopy(words)
    for path, value in rows(content or {}):
        if value == [] and path in PARTS.get(name, {}):
            _refill(words, path, sample)
    return words


def left_out(name, words, content, sample):
    """``(names of the parts to leave out, empty lists that the screen has to live with)``."""
    empty = {path for path, value in rows(content or {}) if value == []}
    parts = []
    for path in empty & PARTS.get(name, {}).keys():
        parts += PARTS[name][path]
        if path in MEASURED:
            _refill(words, path, sample)
    return parts, sorted(empty - (MEASURED & PARTS.get(name, {}).keys()))


def without(layer, names):
    """The layer without the frames of these names, or None when nothing else was in it."""
    kept = []
    for child in layer.get('children', []):
        gone = child['type'] == 'FRAME' and child['name'] in names
        made = None if gone else without(child, names) if child.get('children') else child
        if made is not None:
            kept.append(made)
        elif kept and kept[-1]['name'] == 'Divider':
            kept.pop()  # The rule belonged to what follows it.
    # Nor does an introduction stay behind alone.
    return None if layer.get('children') and all(child['name'] == 'Intro' for child in kept) and len(kept) < len(layer['children']) else {**layer, 'children': kept}


def in_place(layer, whole):
    """The layer with every child at the place that it has in the whole screen, so that its key does not become the key of a part that is left out."""
    if 'children' not in layer:
        return layer
    free, after, children = list(enumerate(whole.get('children', []))), len(whole.get('children', [])), []
    for child in layer['children']:
        found = next((row for row in free if all(row[1].get(field) == child.get(field) for field in ('type', 'name'))), None)
        if found:
            free.remove(found)
            children.append({**in_place(child, found[1]), '_at': found[0]})
        else:
            children.append({**child, '_at': after})
            after += 1
    return {**layer, 'children': children}


def in_order(parts, wanted):
    """The parts of a page that the content names under "sections", in that order."""
    parts = [part for part in parts if part]
    if not wanted:
        return parts
    named = {part['name'].casefold(): part for part in parts}
    if unknown := [name for name in wanted if not isinstance(name, str) or name.casefold() not in named]:
        raise ValueError(f'no section {", ".join(map(str, unknown))}; this screen has {", ".join(part["name"] for part in parts)}')
    return [named[name.casefold()] for name in dict.fromkeys(wanted)]


def _texts(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _texts(item)
    elif isinstance(value, str) and re.search(r'[^\W\d_]{2}', value):
        yield ' '.join(value.split())


def sample_note(name, layers, content, sample):
    """What the screens of the pattern ``name`` still show from the sample business, by content key; None when nothing is left."""
    own = {path for path, _ in rows(content or {})}
    # A word that several screens share counts for the key of this one.
    places = sorted(((path.split('.')[0], value) for path, value in rows(sample) if path not in own), key=lambda place: place[0] == name)
    source = {text: key for key, value in places if key not in ('images', 'art', 'sections') for text in _texts(value)}
    shown = {text for layer in layers for text in _texts(layer)} - set(_texts(content or {}))
    left = Counter(source[text] for text in shown & source.keys())
    drawn = sum(json.dumps(layer).count('"type": "SVG"') for layer in layers)
    if not left and not drawn:
        return None
    parts = [f'{sum(left.values())} texts from the sample pottery studio (content keys {", ".join(f"{key} {count}" for key, count in left.most_common())})'] if left else []
    if drawn:
        parts.append(f'{drawn} drawings that stand in for pictures (content key images)')
    return f'the screen still shows {" and ".join(parts)}; replace them with --content before it goes to a customer'
