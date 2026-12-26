"""Collect exact, public browser media requests as hash-pinned local bytes."""
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import zlib

import private_io
import runtime_limits
import schema_ids
from color_values import COLOR_NAMES, HEX_COLOR_RE

MEDIA_LIMITS = runtime_limits.LIMITS['media']
WEB_LIMITS = runtime_limits.WEB_DESIGN
FETCH_TIMEOUT_SEC = MEDIA_LIMITS['fetchTimeoutMs'] / 1000
CAPTURE_INDEX_SCHEMA = schema_ids.ID['pinnedMedia']
MAX_MEDIA_BYTES = 8_000_000
MAX_PICTURE_SIDE = runtime_limits.LIMITS['assetExchange']['place']['maxRasterDimension']
MAX_VIDEO_BYTES = 100_000_000
# The values that end a line, join two lines or fade a paint. Each pattern is the whole accepted value.
SVG_LOOK = {
    'fill-opacity': r'[\d.]+%?', 'stroke-opacity': r'[\d.]+%?', 'stroke-linecap': 'butt|round|square',
    'stroke-linejoin': 'miter|round|bevel', 'stroke-miterlimit': r'[\d.]+', 'stroke-dasharray': r'none|[\d.,\s]+',
    'stroke-dashoffset': r'-?[\d.]+(?:px)?',
}
_PAINT = {'fill', 'stroke', 'stroke-width', 'opacity', 'fill-rule', 'clip-rule', *SVG_LOOK}
_SHAPE = {*_PAINT, 'transform'}
SVG_ATTRS = {
    'svg': {'viewBox', 'width', 'height', 'xmlns', *_PAINT},
    'g': {*_SHAPE, 'clip-path'},
    'path': {'d', *_SHAPE},
    'rect': {'x', 'y', 'width', 'height', 'rx', 'ry', *_SHAPE},
    'circle': {'cx', 'cy', 'r', *_SHAPE},
    'ellipse': {'cx', 'cy', 'rx', 'ry', *_SHAPE},
    'line': {'x1', 'y1', 'x2', 'y2', *_SHAPE},
    'polyline': {'points', *_SHAPE},
    'polygon': {'points', *_SHAPE},
    'defs': set(),
    'clipPath': {'id'},
    'linearGradient': {'id', 'x1', 'y1', 'x2', 'y2', 'gradientUnits', 'gradientTransform'},
    'radialGradient': {'id', 'cx', 'cy', 'r', 'fx', 'fy', 'gradientUnits', 'gradientTransform'},
    'stop': {'offset', 'stop-color', 'stop-opacity'},
}
# Attributes that name, describe or label a shape. They change no pixel, so an icon that carries them stays usable.
SVG_LABELS = re.compile(r'(?:data|aria)-[\w.-]+|version|baseProfile|role|focusable|tabindex|space|enable-background|overflow|p-id|t|font-[\w-]+|text-[\w-]+|shape-rendering|color-interpolation-filters|mix-blend-mode|isolation|mask-type|pointer-events|cursor|display|visibility|spreadMethod')
SVG_COLOR = re.compile(r'#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\Z')


def valid_png(data):
    """Check PNG chunk bounds, CRCs, and viewport dimensions without decoding pixels."""
    if not isinstance(data, bytes) or not data.startswith(b'\x89PNG\r\n\x1a\n'):
        return False
    offset, width, height, saw_idat, saw_iend = 8, None, None, False, False
    while offset + 12 <= len(data):
        size = int.from_bytes(data[offset:offset + 4], 'big')
        chunk_type = data[offset + 4:offset + 8]
        end = offset + 8 + size
        if end + 4 > len(data):
            return False
        payload = data[offset + 8:end]
        crc = int.from_bytes(data[end:end + 4], 'big')
        if zlib.crc32(chunk_type + payload) & 0xffffffff != crc:
            return False
        if offset == 8:
            if chunk_type != b'IHDR' or size != 13:
                return False
            width = int.from_bytes(payload[:4], 'big')
            height = int.from_bytes(payload[4:8], 'big')
            if not 1 <= width <= WEB_LIMITS['maxDimension'] or not 1 <= height <= WEB_LIMITS['maxDimension']:
                return False
        elif chunk_type == b'IHDR':
            return False
        if chunk_type == b'IDAT':
            saw_idat = True
        if chunk_type == b'IEND':
            if size != 0 or end + 4 != len(data):
                return False
            saw_iend = True
            break
        offset = end + 4
    return bool(width and height and saw_idat and saw_iend)


def _without(text, start, end):
    """The text without its comments. A regular expression takes minutes on a file full of open comments."""
    first, *rest = text.split(start)
    return first + ''.join(part.partition(end)[2] for part in rest)


def svg_stretches(data, fitted):
    """preserveAspectRatio="none" stretches, as wave dividers do. `object-fit` keeps the shape of a file with its own size."""
    root = re.search(r'<svg\b[^<>]*>', _without(data.decode('utf-8'), '<!--', '-->'))
    if not root or not re.search(r'\spreserveAspectRatio\s*=\s*["\']\s*none', root[0]):
        return False
    return not (fitted and all(re.search(rf'\s{key}\s*=\s*["\']\s*[\d.]+(?:px)?\s*["\']', root[0]) for key in ('width', 'height')))


def _local(value):
    """The ID that a local reference such as url(#a) names."""
    match = re.fullmatch(r"""\s*url\(\s*["']?#([^"')]+)["']?\s*\)\s*""", value or '')
    return match and match[1]


def expand_references(root, styled):
    """Put a copy of the shape in the place of each <use>, and bring clip paths and gradients to the one place where Figma reads them."""
    import copy
    import xml.etree.ElementTree as ET
    name = lambda node: node.tag.split('}')[-1]
    href = lambda node: next((value for key, value in node.attrib.items() if key.split('}')[-1] == 'href'), '')
    space = root.tag[:-len('svg')]
    named = {node.get('id'): node for node in root.iter() if node.get('id')}
    shapes = {'path', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon'}
    total = 0

    def replace(parent, inside=()):
        nonlocal total
        for index, node in enumerate(list(parent)):
            total += 1
            if total > MEDIA_LIMITS['maxSvgElements']:
                raise ValueError('SVG contains unsupported content')
            if name(node) != 'use':
                replace(node, inside)
                continue
            key = href(node)[1:]
            target = named.get(key)
            if not href(node).startswith('#') or target is None or key in inside or name(target) not in shapes | {'g', 'use', 'a'}:
                raise ValueError('SVG contains unsupported content')
            look = {key: value for key, value in styled(node).items() if key.split('}')[-1] not in ('href', 'x', 'y', 'width', 'height', 'id', 'class')}
            place = [re.fullmatch(r'\s*(-?[\d.]+)(?:px)?\s*', node.get(axis, '0')) for axis in 'xy']
            if not all(place):
                raise ValueError('SVG contains unsupported content')
            if any(float(part[1]) for part in place):
                look['transform'] = f"{look.get('transform', '')} translate({place[0][1]} {place[1][1]})".strip()
            shape = copy.deepcopy(target)
            own = styled(shape)
            alone = {'opacity', 'clip-path', 'mask', 'filter'}
            if name(shape) in shapes and not any(key in own for key in alone & look.keys()):
                # A clip path holds plain shapes only, so the copy takes the looks of the <use> itself.
                shape.attrib = {**look, **{key: value for key, value in own.items() if key != 'id'}}
                if 'transform' in look and 'transform' in own:
                    shape.set('transform', look['transform'] + ' ' + own['transform'])
                parent[index] = shape
            else:
                shape.attrib.pop('id', None)
                parent[index] = ET.Element(space + 'g', look)
                parent[index].append(shape)
                replace(parent[index], (*inside, key))
    replace(root)

    gradients = {'linearGradient', 'radialGradient'}
    moved = [(parent, node) for parent in root.iter() for node in parent if name(node) in {'clipPath', *gradients}]
    for parent, node in moved:
        parent.remove(node)
        for _ in range(4):
            # A gradient may take its colors and its place from another one.
            source = named.get(href(node)[1:])
            if name(node) not in gradients or not href(node).startswith('#') or source is None or name(source) not in gradients:
                break
            node.attrib = {key: value for key, value in node.attrib.items() if key.split('}')[-1] != 'href'}
            for key, value in source.attrib.items():
                if key != 'id' and (key.split('}')[-1] == 'href' or key in ('gradientUnits', 'gradientTransform') or name(source) == name(node)):
                    node.attrib.setdefault(key, value)
            if not len(node):
                node.extend(copy.deepcopy(list(source)))
    for parent in list(root.iter()):
        for node in [node for node in parent if name(node) == 'defs' and parent is not root]:
            parent.remove(node)
    if moved:
        defs = root.find(space + 'defs')
        if defs is None:
            defs = ET.Element(space + 'defs')
            root.insert(0, defs)
        defs.extend(node for _, node in moved)


def _mask_bounds(look, root):
    """The box that cuts a mask off, or None when it covers the whole picture."""
    keys = ('x', 'y', 'width', 'height')
    if not any(key in look for key in keys):
        return None
    user = look.get('maskUnits') == 'userSpaceOnUse'
    x, y, width, height = [float(look[key].rstrip('%')) / (100 if look[key].endswith('%') else 1) for key in keys]
    size = [root.get(key, '').removesuffix('px') or 'nan' for key in ('width', 'height')]
    left, top, across, down = [float(part) for part in re.split(r'[\s,]+', root.get('viewBox', '').strip()) if part] or [0, 0, *map(float, size)] if user else [0, 0, 1, 1]
    if x <= left and y <= top and x + width >= left + across and y + height >= top + down:
        return None
    if not user or any(look[key].endswith('%') for key in keys):
        raise ValueError('Unsupported SVG mask bounds')
    return {key: f'{value:g}' for key, value in zip(keys, (x, y, width, height))}


def masks_to_clips(root, styled):
    """Turn each mask that only shows or hides whole shapes, as design tools export them, into a clip path."""
    import xml.etree.ElementTree as ET
    name = lambda node: node.tag.split('}')[-1]
    space = root.tag[:-len('svg')]
    clips = {}
    # Design tools often write fill-rule once, on a group around everything.
    rule = {root: styled(root).get('fill-rule')}
    for node in root.iter():
        for child in node:
            rule[child] = styled(child).get('fill-rule') or rule[node]
    # Without its blur a soft glow would be a hard patch. A drop shadow leaves the shape itself.
    blurs = {f"url(#{node.get('id')})" for node in root.iter() if name(node) == 'filter' and len(node) and name(node[-1]) == 'feGaussianBlur'}
    for parent in list(root.iter()):
        for mask in [node for node in parent if name(node) == 'mask']:
            look = styled(mask)
            alpha = look.get('mask-type') == 'alpha'
            shapes = [(node, {**({'fill': look['fill']} if 'fill' in look else {}), **styled(node)}) for node in mask]
            if not shapes or 'transform' in look or look.get('maskContentUnits') == 'objectBoundingBox' or any(
                    name(node) not in ('path', 'rect', 'circle', 'ellipse', 'polygon')
                    or not (re.fullmatch(r'black|white|#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}', style.get('fill', 'black')) if alpha
                            else re.fullmatch(r'white|#fff|#ffffff', style.get('fill', 'black'), re.I))
                    or any(key in style for key in ('opacity', 'fill-opacity', 'stroke', 'filter', 'mask', 'clip-path'))
                    for node, style in shapes):
                continue
            try:
                bounds = _mask_bounds(look, root)
            except (KeyError, ValueError):
                continue
            clip = ET.Element(space + 'clipPath', {'id': mask.get('id', '')})
            for node, style in shapes:
                for key in ('fill', 'fill-rule', 'clip-rule'):
                    node.attrib.pop(key, None)
                if rule[node]:
                    node.set('clip-rule', rule[node])
                clip.append(node)
            parent.remove(mask)
            defs = root.find(space + 'defs')
            if defs is None:
                defs = ET.Element(space + 'defs')
                root.insert(0, defs)
            defs.append(clip)
            clips[f"url(#{mask.get('id')})"] = None
            if bounds:
                edge = ET.SubElement(defs, space + 'clipPath', {'id': f"{mask.get('id')}-box"})
                ET.SubElement(edge, space + 'rect', bounds)
                clips[f"url(#{mask.get('id')})"] = f"url(#{mask.get('id')}-box)"
    for node in list(root.iter()):
        edge = clips.get(node.get('mask'))
        if node.get('mask') in clips and 'clip-path' not in styled(node) and (not edge or name(node) == 'g'):
            node.set('clip-path', node.attrib.pop('mask'))
            for child in [child for child in node if styled(child).get('filter') in blurs]:
                node.remove(child)
            if edge:
                inner = ET.Element(space + 'g', {'clip-path': edge})
                inner.extend(node)
                node[:] = [inner]


def validate_svg(svg):
    """Refuse everything but bounded native vector shapes with literal paints and local references."""
    import xml.etree.ElementTree as ET
    if not isinstance(svg, str) or len(svg) > WEB_LIMITS['maxSvgChars'] or re.search(r'<!|<\?|javascript:', svg, re.I):
        raise ValueError('Bounded standalone SVG required')
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as error:
        raise ValueError('Malformed SVG vector') from error
    if root.tag.split('}')[-1] != 'svg':
        raise ValueError('SVG root required')
    count = 0
    parents = {child: parent for parent in root.iter() for child in parent}
    clip_ids = set()
    clip_refs = set()
    gradient_ids = set()
    gradient_refs = set()
    safe_id = re.compile(r'[A-Za-z_][A-Za-z0-9_.-]{0,79}\Z')
    for node in root.iter():
        tag = node.tag.split('}')[-1]
        count += 1
        if tag not in SVG_ATTRS or count > WEB_LIMITS['maxSvgElements'] or node.text and node.text.strip():
            raise ValueError('Unsupported SVG element or text')
        parent_tag = parents.get(node).tag.split('}')[-1] if parents.get(node) is not None else None
        if tag == 'defs' and parent_tag != 'svg':
            raise ValueError('SVG definitions must be direct root children')
        if tag == 'clipPath':
            clip_id = node.attrib.get('id')
            if parent_tag != 'defs' or not clip_id or not safe_id.fullmatch(clip_id) or clip_id in clip_ids:
                raise ValueError('SVG clip paths need unique bounded local IDs')
            clip_ids.add(clip_id)
            if any(child.tag.split('}')[-1] not in {'path', 'rect', 'circle', 'ellipse', 'polygon', 'polyline'} for child in node):
                raise ValueError('Unsupported SVG clip geometry')
        if tag in {'linearGradient', 'radialGradient'}:
            gradient_id = node.attrib.get('id')
            if parent_tag != 'defs' or not gradient_id or not safe_id.fullmatch(gradient_id) or gradient_id in clip_ids or gradient_id in gradient_ids:
                raise ValueError('SVG gradients need unique bounded local IDs')
            gradient_ids.add(gradient_id)
            if node.attrib.get('gradientUnits', 'objectBoundingBox') not in {'objectBoundingBox', 'userSpaceOnUse'}:
                raise ValueError('Unsupported SVG gradient coordinate system')
            if not 1 <= len(node) <= 32 or any(child.tag.split('}')[-1] != 'stop' for child in node):
                raise ValueError('SVG gradients need one to thirty two stops')
        if tag == 'defs' and any(child.tag.split('}')[-1] not in {'clipPath', 'linearGradient', 'radialGradient'} for child in node):
            raise ValueError('Unsupported SVG definition')
        if tag == 'stop' and len(node):
            raise ValueError('SVG gradient stops cannot have child elements')
        for key, value in node.attrib.items():
            name = key.split('}')[-1]
            if name == 'clip-path':
                match = re.fullmatch(r'url\(#([A-Za-z_][A-Za-z0-9_.-]{0,79})\)', value)
                if tag != 'g' or not match:
                    raise ValueError('SVG clip path references need a local ID on a group')
                clip_refs.add(match.group(1))
                continue
            if name in {'fill', 'stroke'} and value.startswith('url('):
                match = re.fullmatch(r'url\(#([A-Za-z_][A-Za-z0-9_.-]{0,79})\)', value)
                if not match:
                    raise ValueError('SVG paint server references need a bounded local ID')
                gradient_refs.add(match.group(1))
                continue
            if (
                name not in SVG_ATTRS[tag]
                or name.lower().startswith('on')
                or re.search(r'javascript:|data:|https?:|file:', value, re.I)
            ):
                raise ValueError('Unsupported or external SVG attribute')
            if name in SVG_LOOK and not re.fullmatch(SVG_LOOK[name], value):
                raise ValueError('SVG line and opacity values must be plain numbers or keywords')
            if name in {'fill-rule', 'clip-rule'} and value not in {'evenodd', 'nonzero'}:
                raise ValueError('SVG fill and clip rules must be evenodd or nonzero')
            if name in {'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r', 'fx', 'fy'} and tag in {'linearGradient', 'radialGradient'}:
                if not re.fullmatch(r'-?(?:\d+(?:\.\d*)?|\.\d+)%?', value) or abs(float(value.rstrip('%'))) > WEB_LIMITS['maxDimension']:
                    raise ValueError('SVG gradient coordinate is outside bounded numeric values')
            if name == 'gradientUnits' and value not in {'objectBoundingBox', 'userSpaceOnUse'}:
                raise ValueError('Unsupported SVG gradient coordinate system')
            if name == 'offset':
                if not re.fullmatch(r'(?:0(?:\.\d+)?|1(?:\.0+)?|\d+(?:\.\d+)?%)', value):
                    raise ValueError('SVG gradient stop offset must be normalized')
                amount = float(value[:-1]) / 100 if value.endswith('%') else float(value)
                if not 0 <= amount <= 1:
                    raise ValueError('SVG gradient stop offset must be between zero and one')
            if name == 'stop-opacity' and (not re.fullmatch(r'(?:0(?:\.\d+)?|1(?:\.0+)?)', value) or float(value) > 1):
                raise ValueError('SVG gradient stop opacity must be between zero and one')
            if name == 'stop-color' and value.lower() not in {'black', 'white', 'currentcolor'} and not HEX_COLOR_RE.fullmatch(value):
                raise ValueError('SVG gradient stop color must be literal')
            if (
                name in {'fill', 'stroke'}
                and value.lower() not in {'none', 'currentcolor', 'black', 'white'}
                and not HEX_COLOR_RE.fullmatch(value)
            ):
                raise ValueError('SVG paint must use literal hex colors')
            if tag == 'line' and name == 'fill' and value != 'none':
                raise ValueError('SVG line fill must be none')
    if clip_refs - clip_ids or gradient_refs - gradient_ids:
        raise ValueError('SVG clip and gradient references must resolve locally')
    return svg


def normalize_svg(data):
    """Strip XML declaration/comments/metadata and emit only native vector primitives."""
    import xml.etree.ElementTree as ET
    if len(data) > WEB_LIMITS['maxSvgChars']:
        raise ValueError('SVG exceeds 200 KB')
    # Comments go first: one inside a declaration would hide it from the check below.
    text = _without(data.decode('utf-8'), '<!--', '-->')
    text = re.sub(r'<\?xml\s+[^?]*\?>', '', text, count=1, flags=re.I)
    # Drawing tools write this line by default. It names a public standard and brings nothing in.
    text = re.sub(r'<!DOCTYPE\s+svg\s+PUBLIC\s+"-//W3C//DTD SVG [^"\[]*"\s+"[^"\[]*"\s*>', '', text, count=1, flags=re.I)
    if re.search(r'<!\s*DOCTYPE|<!\s*ENTITY|<\?', text, re.I):
        raise ValueError('SVG has unsafe declarations')
    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        raise ValueError('Malformed SVG vector') from error
    if root.tag.split('}')[-1] != 'svg':
        raise ValueError('SVG root required')
    ET.register_namespace('', 'http://www.w3.org/2000/svg')
    count = 0

    def color(value):
        named = {'none': 'none', 'transparent': 'none', 'currentcolor': 'currentColor'}
        if value.lower() in named:
            return named[value.lower()]
        if value.lower() in COLOR_NAMES:
            return '#' + COLOR_NAMES[value.lower()]
        if not SVG_COLOR.fullmatch(value):
            return value
        raw = value[1:]
        if len(raw) in (3, 4):
            raw = ''.join(c * 2 for c in raw)
        return '#' + raw

    # Drawing tools export paint as style="fill:#fff" or as one class rule per shape. Both mean the same as attributes.
    rules = {}
    for sheet in [node for node in root.iter() if node.tag.split('}')[-1] == 'style']:
        for rule in _without(sheet.text or '', '/*', '*/').split('}'):
            head, brace, body = rule.rpartition('{')
            for name in head.rpartition('{')[2].split(',') if brace else ():
                if not re.fullmatch(r'\s*\.[\w-]+\s*', name):
                    raise ValueError('SVG style sheets may only name classes')
                rules.setdefault(name.strip()[1:], []).append(body)

    def styled(node):
        attrs = dict(node.attrib)
        style = attrs.pop('style', '')
        for body in [text for name in rules if name in attrs.get('class', '').split() for text in rules[name]] + [style]:
            for part in body.split(';'):
                name, colon, value = part.partition(':')
                if colon and not name.strip().startswith('-'):
                    attrs[name.strip()] = value.strip()
        return attrs

    expand_references(root, styled)
    masks_to_clips(root, styled)

    def clean(node, parent_tag=None):
        nonlocal count
        tag = node.tag.split('}')[-1]
        if tag in ('title', 'desc', 'metadata', 'style', 'filter'):
            return None
        look = styled(node)
        # What nobody sees, and a shape in <defs> that every <use> has copied.
        if parent_tag and look.get('display') == 'none' or look.get('visibility') == 'hidden' and not len(node) or parent_tag == 'defs' and tag not in {'clipPath', 'linearGradient', 'radialGradient'}:
            return None
        if tag == 'a':
            tag, look = 'g', {key: value for key, value in look.items() if key.split('}')[-1] not in ('href', 'target', 'rel', 'title', 'show')}
        count += 1
        if tag not in SVG_ATTRS or count > MEDIA_LIMITS['maxSvgElements'] or (node.text and node.text.strip()):
            raise ValueError('SVG contains unsupported content')
        attrs = {}
        for key, value in look.items():
            name = key.split('}')[-1]
            name = {'stopColor': 'stop-color', 'stopOpacity': 'stop-opacity'}.get(name, name)
            if name in ('id', 'class'):
                if name == 'id' and tag in {'clipPath', 'linearGradient', 'radialGradient'}:
                    attrs[name] = value
                continue
            # Without its soft shadow or blur an icon is still the icon. The import lists the filter as left out.
            if name == 'filter' or tag == 'svg' and name in ('preserveAspectRatio', 'x', 'y') or SVG_LABELS.fullmatch(name):
                continue
            if name in ('clip-path', 'mask') and value == 'none' or name == 'clipPathUnits' and value == 'userSpaceOnUse':
                continue
            if name == 'clip-path' or name in ('fill', 'stroke') and value.startswith('url('):
                attrs[name] = f'url(#{_local(value)})' if _local(value) else value
                continue
            if name not in SVG_ATTRS[tag] or name.lower().startswith('on') or re.search(
                r'url\s*\(|javascript:|data:|https?:|file:', value, re.I
            ):
                raise ValueError('SVG contains an unsupported or external attribute')
            faded = re.fullmatch(r'rgba?\(\s*(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})(?:[\s,/]+(\d*\.?\d+))?\s*\)', value) if name in ('fill', 'stroke', 'stop-color') and len(value) < 100 else None
            if faded:
                value = '#' + ''.join(f'{min(255, int(part)):02x}' for part in faded.groups()[:3])
                if faded.group(4) and float(faded.group(4)) < 1:
                    attrs[name.replace('-color', '') + '-opacity'] = f'{float(faded.group(4)):g}'
            if name in ('fill', 'stroke', 'stop-color'):
                value = color(value)
                if name == 'stop-color' and value == 'none':
                    value, attrs['stop-opacity'] = '#000000', '0'
            # Drawing tools write a number close to 0 as 1.2e-08.
            short = len(value) < 40 and name in {'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r', 'fx', 'fy', 'offset', 'stop-opacity'}
            exponent = short and re.fullmatch(r'(-?(?:\d+\.?\d*|\.\d+)[eE][-+]?\d+)(%?)', value)
            if exponent:
                value = f'{float(exponent[1]):.6f}{exponent[2]}'
            if name in {'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r', 'fx', 'fy'}:
                if not re.fullmatch(r'-?(?:\d+(?:\.\d*)?|\.\d+)%?', value) or abs(float(value.rstrip('%'))) > WEB_LIMITS['maxDimension']:
                    raise ValueError('SVG gradient coordinate is outside bounded numeric values')
            if name in ('offset', 'stop-opacity') and value.startswith('.'):
                value = '0' + value
            if name == 'offset' and re.fullmatch(r'\d+(?:\.\d+)?%?', value):
                value = f"{float(value.rstrip('%')) / (100 if value.endswith('%') else 1):.6f}".rstrip('0').rstrip('.')
            attrs[name] = value
        children = [result for child in list(node) if (result := clean(child, tag)) is not None]
        out = ET.Element(tag, attrs)
        out.extend(children)
        if 'clip-path' in attrs and tag not in ('g', 'svg') and parent_tag != 'clipPath':
            # Only a group can be cut, and the cut follows the transform of the shape.
            group = ET.Element('g', {key: out.attrib.pop(key) for key in ('transform', 'clip-path') if key in attrs})
            group.append(out)
            return group
        if tag == 'svg' and parent_tag:
            place = []
            for value in (node.get('x', ''), node.get('y', '')):
                # A browser takes 0 for anything that is not a length, such as an empty value or NaN.
                part = re.fullmatch(r'\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)([a-z]*|%)\s*', value, re.I)
                number = float(part[1]) if part else 0
                if '(' in value or number and part[2].lower() not in ('', 'px'):
                    raise ValueError('The position of an SVG inside an SVG must be a number')
                place.append(f'{number:.6f}'.rstrip('0').rstrip('.'))
            if place != ['0', '0']:
                group = ET.Element('g', {'transform': f'translate({place[0]} {place[1]})'})
                group.append(out)
                return group
        return out

    tree = clean(root)
    normalized = ET.tostring(tree, encoding='unicode', short_empty_elements=True)
    if len(normalized) > WEB_LIMITS['maxSvgChars']:
        raise ValueError('Normalized SVG exceeds 200 KB')
    return validate_svg(normalized)


def place_css_svg(svg, area, placement):
    """Finish a CSS background whose automatic size depends on the file: the browser only told the box and the rules."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(svg)
    size = [re.fullmatch(r'\s*([\d.]+)(?:px)?\s*', root.get(key, '')) for key in ('width', 'height')]
    view = [float(part) for part in re.findall(r'-?[\d.]+(?:e-?\d+)?', root.get('viewBox', ''))]
    natural = [float(match.group(1)) for match in size] if all(size) else view[2:]
    if len(natural) != 2 or min(natural) <= 0:
        return None
    width, height = placement['width'], placement['height']
    if width is None and height is None:
        # Without a size of its own, an SVG fills the box as far as its proportions allow.
        fill = max if placement.get('fit') == 'cover' else min
        scale = 1 if all(size) and not placement.get('fit') else fill(area['width'] / natural[0], area['height'] / natural[1])
        width, height = natural[0] * scale, natural[1] * scale
    elif width is None:
        width = height * natural[0] / natural[1]
    else:
        height = width * natural[1] / natural[0]

    def along(rule, room):
        return sum((-1 if sign == '-' else 1) * float(amount) * (room / 100 if unit == '%' else 1)
                   for sign, amount, unit in re.findall(r'([-+]?)\s*(-?[\d.]+)(%|px)', rule))
    return {'x': round(area['x'] + along(placement['position'][0], area['width'] - width), 2),
            'y': round(area['y'] + along(placement['position'][1], area['height'] - height), 2),
            'width': round(width, 2), 'height': round(height, 2)}


def fit_svg(svg, box, mode='contain'):
    """Give the SVG the measured size, so that Figma scales its line widths too. Resizing the imported frame would not."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(svg)
    size = [re.fullmatch(r'\s*([\d.]+)(?:px)?\s*', root.get(key, '')) for key in ('width', 'height')]
    view = [float(part) for part in re.findall(r'-?[\d.]+(?:e-?\d+)?', root.get('viewBox', ''))]
    if len(view) != 4 and all(size):
        view = [0, 0, *(float(match.group(1)) for match in size)]
    width, height = box['width'], box['height']
    if len(view) == 4 and view[2] > 0 and view[3] > 0:
        if mode == 'stretch':
            group = ET.Element('{http://www.w3.org/2000/svg}g' if root.tag.startswith('{') else 'g', {
                'transform': f'scale({width / view[2]:.6g} {height / view[3]:.6g}) translate({-view[0]:g} {-view[1]:g})'})
            shapes = [node for node in root if node.tag.split('}')[-1] != 'defs']
            for node in shapes:
                root.remove(node)
                group.append(node)
            root.append(group)
            view = [0, 0, width, height]
        scale = (max if mode == 'cover' else min)(width / view[2], height / view[3])
        x, y = view[0] - (width / scale - view[2]) / 2, view[1] - (height / scale - view[3]) / 2
        root.set('viewBox', ' '.join(f'{round(value, 4) + 0:g}' for value in (x, y, width / scale, height / scale)))
    root.set('width', f'{width:g}')
    root.set('height', f'{height:g}')
    return ET.tostring(root, encoding='unicode', short_empty_elements=True)


def _relative_lengths(svg):
    """Whether a shape has a length in percent, which changes when the SVG gets another size."""
    return re.search(r'="-?[\d.]+%"', re.sub(r'<(linear|radial)Gradient.*?</\1Gradient>', '', svg, flags=re.S))


def turn_svg(svg, box, turn):
    """Turn a fitted CSS picture as its box is turned. Returns the SVG and the upright box around it."""
    import xml.etree.ElementTree as ET
    a, b, c, d, e, f = turn['matrix']
    ox, oy = turn['pivot']
    points = [(a * (x - ox) + c * (y - oy) + e + ox, b * (x - ox) + d * (y - oy) + f + oy)
              for x in (box['x'], box['x'] + box['width']) for y in (box['y'], box['y'] + box['height'])]
    left, top = (min(point[axis] for point in points) for axis in (0, 1))
    width, height = (round(max(point[axis] for point in points) - low, 2) for axis, low in ((0, left), (1, top)))
    root = ET.fromstring(svg)
    view = [float(part) for part in re.findall(r'-?[\d.]+(?:e-?\d+)?', root.get('viewBox', ''))] or [0, 0, box['width'], box['height']]
    if len(view) != 4 or min(view[2:]) <= 0 or max(width, height) > WEB_LIMITS['maxDimension'] or _relative_lengths(svg):
        raise ValueError('Turned SVG has no usable size')
    scale = box['width'] / view[2]
    group = ET.Element('{http://www.w3.org/2000/svg}g' if root.tag.startswith('{') else 'g', {
        'transform': f'matrix({a:.6g} {b:.6g} {c:.6g} {d:.6g} {points[0][0] - left:.6g} {points[0][1] - top:.6g}) '
                     f'scale({scale:.6g}) translate({-view[0]:g} {-view[1]:g})'})
    for node in [node for node in root if node.tag.split('}')[-1] != 'defs']:
        root.remove(node)
        group.append(node)
    root.append(group)
    root.set('viewBox', f'0 0 {width:g} {height:g}')
    root.set('width', f'{width:g}')
    root.set('height', f'{height:g}')
    return ET.tostring(root, encoding='unicode', short_empty_elements=True), {'x': round(left, 2), 'y': round(top, 2), 'width': width, 'height': height}


def repeat_svg(svg, tile, repeat):
    """Draw the copies of a repeated CSS picture as one SVG over the whole area. Returns None when they are too many."""
    import copy
    import xml.etree.ElementTree as ET
    area = repeat['area']

    def places(start, size, low, room, again):
        if not again:
            return [start]
        first = start - math.ceil((start - low) / size - .001) * size
        return [first + index * size for index in range(math.ceil((low + room - first) / size - .001))]
    across = places(tile['x'], tile['width'], area['x'], area['width'], repeat['across'])
    down = places(tile['y'], tile['height'], area['y'], area['height'], repeat['down'])
    if len(across) * len(down) == 1:
        return svg, tile
    root = ET.fromstring(svg)
    view = [float(part) for part in re.findall(r'-?[\d.]+(?:e-?\d+)?', root.get('viewBox', ''))]
    shapes = [node for node in root if node.tag.split('}')[-1] != 'defs']
    if len(across) * len(down) > 50 or len(view) != 4 or min(view[2:]) <= 0 or _relative_lengths(svg):
        return None
    for node in shapes:
        root.remove(node)
    for x, y in ((x, y) for y in down for x in across):
        group = ET.SubElement(root, '{http://www.w3.org/2000/svg}g' if root.tag.startswith('{') else 'g', {
            'transform': f"translate({x - area['x']:.6g} {y - area['y']:.6g}) scale({tile['width'] / view[2]:.6g} {tile['height'] / view[3]:.6g}) "
                         f'translate({-view[0]:g} {-view[1]:g})'})
        group.extend(copy.deepcopy(shapes))
    root.set('viewBox', f"0 0 {area['width']:g} {area['height']:g}")
    root.set('width', f"{area['width']:g}")
    root.set('height', f"{area['height']:g}")
    try:
        return validate_svg(ET.tostring(root, encoding='unicode', short_empty_elements=True)), area
    except ValueError:
        return None


def apply_svg_silhouette(svg, color):
    """Apply a brightness-zero SVG filter result to bounded literal vector paints."""
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', str(color)):
        return None
    import xml.etree.ElementTree as ET
    root = ET.fromstring(svg)
    solid = color.lower()
    for node in root.iter():
        for key in ('fill', 'stroke', 'stop-color'):
            value = node.get(key)
            if value is None or value == 'none':
                continue
            if value.lower() == 'currentcolor' or value.startswith('url('):
                return None
            if not re.fullmatch(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?', value):
                return None
            alpha = value[-2:] if len(value) == 9 else ''
            node.set(key, solid + alpha)
    if 'fill' not in root.attrib:
        root.set('fill', solid)
    return ET.tostring(root, encoding='unicode', short_empty_elements=True)


def _no_redirect(self, req, fp, code, msg, headers, newurl):
    import urllib.error
    raise urllib.error.HTTPError(req.full_url, code, 'redirect refused', headers, fp)


def _pinned_handlers():
    """Connect only where ``_request_policy`` allows: a second DNS answer can name another address than the checked one."""
    import http.client
    import ipaddress
    import urllib.request

    def checked(base):
        class Connection(base):
            def connect(self):
                super().connect()
                address = ipaddress.ip_address(self.sock.getpeername()[0])
                if not address.is_global and not (address.is_loopback and _is_local_host(self.host)):
                    self.close()
                    raise ValueError('Media host resolved to a private address after the check')
        return Connection

    class Http(urllib.request.HTTPHandler):
        def http_open(self, request):
            return self.do_open(checked(http.client.HTTPConnection), request)

    class Https(urllib.request.HTTPSHandler):
        def https_open(self, request):
            return self.do_open(checked(http.client.HTTPSConnection), request)

    return Http, Https


def _origin_tuple(value):
    from urllib.parse import urlsplit
    parts = urlsplit(value)
    if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password
            or parts.path not in ('', '/') or parts.query or parts.fragment):
        raise ValueError('Capture origin must be a credential-free HTTP(S) origin')
    try:
        port = parts.port or (443 if parts.scheme == 'https' else 80)
    except ValueError as error:
        raise ValueError('Capture origin has an invalid port') from error
    return parts.scheme.lower(), parts.hostname.lower().rstrip('.'), port


def _is_local_host(host):
    import ipaddress
    import local_endpoint
    if host.lower().rstrip('.') == local_endpoint.ORIGIN_HOST:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _public_addresses(host, port):
    import ipaddress
    import socket
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        try:
            return [ipaddress.ip_address(row[4][0]) for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
        except OSError as error:
            raise ValueError('Media hostname did not resolve') from error


def video_signature(raw, mime):
    if mime in ('video/mp4', 'video/quicktime'):
        return len(raw) >= 12 and raw[4:8] == b'ftyp'
    return mime == 'video/webm' and raw.startswith(b'\x1a\x45\xdf\xa3')


def _detected_raster_mime(raw, response_mime):
    if response_mime not in {'image/png', 'image/jpeg', 'image/webp', 'image/avif', 'image/gif'}:
        return None
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if raw.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if len(raw) >= 12 and raw[:4] == b'RIFF' and raw[8:12] == b'WEBP':
        return 'image/webp'
    if raw[4:12] in (b'ftypavif', b'ftypavis'):
        return 'image/avif'
    if raw.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    return None


def _is_srgb(profile):
    """Whether the color profile names sRGB. A profile stores its name in one or two bytes for each letter."""
    return b'sRGB' in profile.replace(b'\0', b'')


def redraw_picture(raw, width=None, height=None):
    """A PNG or JPEG of the picture as a browser shows it, no larger than this size and the size that Figma takes. Returns None without Pillow."""
    try:
        from PIL import Image, ImageCms, ImageOps
    except ImportError:
        return None
    import io
    try:
        with Image.open(io.BytesIO(raw)) as source:
            # An animated picture arrives as its first frame.
            source.seek(0)
            profile = source.info.get('icc_profile')
            # A phone stores a photo lying and notes how to turn it.
            source = ImageOps.exif_transpose(source)
            flat = source.mode == 'P'
            mode = 'RGBA' if source.has_transparency_data else 'RGB'
            image = source.convert(mode)
            if profile and not _is_srgb(profile):
                # A photo in Display P3 would look pale in a file that counts as sRGB.
                try:
                    known = ImageCms.ImageCmsProfile(io.BytesIO(profile))
                    image = ImageCms.profileToProfile(image if known.profile.xcolor_space.strip() == 'RGB' else source, known,
                                                      ImageCms.createProfile('sRGB'), outputMode=mode)
                except (ImageCms.PyCMSError, OSError):
                    pass  # A browser ignores a broken profile too.
    except (OSError, ValueError, RuntimeError, SyntaxError, Image.DecompressionBombError):
        return None
    share = min(1, *(limit / side for limit, side in zip((width or image.width, height or image.height), image.size)), MAX_PICTURE_SIDE / max(image.size))
    if share < 1:
        image = image.resize([max(1, round(side * share)) for side in image.size])
    lossless = flat or image.mode == 'RGBA' and image.getextrema()[3][0] < 255
    out = io.BytesIO()
    if lossless:
        image.save(out, 'PNG', icc_profile=None)
    else:
        image.convert('RGB').save(out, 'JPEG', quality=88, icc_profile=None)
    return out.getvalue(), 'image/png' if lossless else 'image/jpeg'


def picture_size(raw):
    """Width and height of a picture as a browser shows it, or None without Pillow."""
    try:
        from PIL import Image
    except ImportError:
        return None
    import io
    try:
        with Image.open(io.BytesIO(raw)) as image:
            return image.size[::-1] if image.getexif().get(0x0112, 1) in (5, 6, 7, 8) else image.size
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def figma_shows(raw):
    """Whether Figma can take this PNG or JPEG as it is: upright, in sRGB and not too large. Without Pillow the answer is yes."""
    try:
        from PIL import Image
    except ImportError:
        return True
    import io
    try:
        with Image.open(io.BytesIO(raw)) as image:
            return (max(image.size) <= MAX_PICTURE_SIDE and image.mode != 'CMYK' and image.getexif().get(0x0112, 1) == 1
                    and _is_srgb(image.info.get('icc_profile') or b'sRGB'))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return True


def _request_policy(url, page_origin, reviewed_origins):
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password or parts.fragment:
        raise ValueError('Media URL must be credential-free HTTP(S) without a fragment')
    try:
        target = (parts.scheme.lower(), parts.hostname.lower().rstrip('.'), parts.port or (443 if parts.scheme == 'https' else 80))
    except ValueError as error:
        raise ValueError('Media URL has an invalid port') from error
    page = _origin_tuple(page_origin)
    if _is_local_host(target[1]):
        if target != page or page_origin not in reviewed_origins or target[2] not in {8871, 8872, 8873, 8874}:
            raise ValueError('Loopback media is allowed only at an explicitly reviewed local app origin')
        return
    addresses = _public_addresses(target[1], target[2])
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError('Private, loopback, link-local, and metadata-service media hosts are refused')


def _run_ffmpeg(command, temp, seconds, failure):
    """Write temp, or say why there is none. One clip must not lose the other media."""
    import subprocess
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=seconds)
        if not done.returncode and temp.is_file():
            return None
    except subprocess.TimeoutExpired:
        failure += f' within {seconds} seconds'
    temp.unlink(missing_ok=True)
    return {'status': 'unavailable', 'reason': failure}


def _video_fallback(source, output_dir):
    import shutil
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        return {'status': 'unavailable', 'reason': 'ffmpeg not installed'}
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    temp = output_dir / (source.stem + '.first-frame.tmp.png')
    failure = 'ffmpeg could not extract frame at 0.5 seconds'
    failed = _run_ffmpeg([
        ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-y', '-protocol_whitelist', 'file,pipe',
        '-ss', '0.5', '-i', str(source), '-frames:v', '1', '-vf',
        'scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2', '-an', '-sn', str(temp),
    ], temp, 45, failure)
    if failed:
        return failed
    raw = temp.read_bytes()
    if not raw.startswith(b'\x89PNG\r\n\x1a\n'):
        temp.unlink()
        return {'status': 'unavailable', 'reason': failure}
    width, height = struct.unpack('>II', raw[16:24])
    digest = hashlib.sha256(raw).hexdigest()
    target = output_dir / (digest + '.png')
    if not target.exists():
        temp.replace(target)
    else:
        temp.unlink(missing_ok=True)
    return {'status': 'available', 'path': target.name, 'sha256': digest, 'mimeType': 'image/png',
            'timestampSeconds': 0.5, 'width': width, 'height': height}


def _video_metadata(source):
    import shutil
    import subprocess
    ffprobe = shutil.which('ffprobe')
    if not ffprobe:
        return {'metadataStatus': 'unavailable', 'reason': 'ffprobe not installed'}
    try:
        result = subprocess.run([
            ffprobe, '-v', 'error', '-protocol_whitelist', 'file,pipe',
            '-show_entries', 'stream=codec_type,codec_name,width,height,avg_frame_rate:format=duration,size',
            '-of', 'json', str(source),
        ], capture_output=True, text=True, timeout=30, check=True)
        data = json.loads(result.stdout)
        streams = data.get('streams', [])
        stream = next((item for item in streams if item.get('codec_type') == 'video'), {})
        audio_streams = [item for item in streams if item.get('codec_type') == 'audio']
        fmt = data.get('format', {})
        return {'metadataStatus': 'available', 'codec': stream.get('codec_name'), 'width': stream.get('width'),
                'height': stream.get('height'), 'durationSeconds': float(fmt['duration']) if fmt.get('duration') else None,
                'frameRate': stream.get('avg_frame_rate'), 'audioPresent': bool(audio_streams),
                'audioCodecs': [item.get('codec_name') for item in audio_streams],
                'bytes': int(fmt['size']) if fmt.get('size') else source.stat().st_size}
    except Exception as error:
        return {'metadataStatus': 'unavailable', 'reason': type(error).__name__ + ': ' + str(error)}


def _video_derivative(source, output_dir, source_metadata):
    import shutil
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        return {'status': 'unavailable', 'reason': 'ffmpeg not installed'}
    if source_metadata.get('metadataStatus') != 'available':
        return {'status': 'unavailable', 'reason': 'source video metadata unavailable'}
    if not source_metadata['durationSeconds']:
        return {'status': 'unavailable', 'reason': 'video has no stored duration'}
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    temp = output_dir / (source.stem + '.bounded.tmp.mp4')
    command = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-y', '-protocol_whitelist', 'file,pipe',
               '-i', str(source), '-map', '0:v:0', '-map', '0:a?', '-vf',
               'scale=480:-2:force_original_aspect_ratio=decrease:force_divisible_by=2,fps=12',
               '-c:v', 'libx264', '-crf', '29', '-preset', 'slow', '-pix_fmt', 'yuv420p', '-movflags', '+faststart']
    if source_metadata.get('audioPresent'):
        command += ['-c:a', 'aac', '-b:a', '96k']
    else:
        command += ['-an']
    command.append(str(temp))
    failed = _run_ffmpeg(command, temp, 120, 'ffmpeg could not produce bounded MP4')
    if failed:
        return failed
    raw = temp.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    target = output_dir / (digest + '.mp4')
    if not target.exists():
        temp.replace(target)
    else:
        temp.unlink(missing_ok=True)
    metadata = _video_metadata(target)
    if metadata.get('metadataStatus') != 'available' or metadata.get('audioPresent') != source_metadata.get('audioPresent'):
        target.unlink(missing_ok=True)
        return {'status': 'unavailable', 'reason': 'derived video metadata failed input contract validation'}
    if metadata['width'] > 480 or not metadata['durationSeconds'] or abs(metadata['durationSeconds'] - source_metadata['durationSeconds']) > 0.08:
        target.unlink(missing_ok=True)
        return {'status': 'unavailable', 'reason': 'derived video exceeds width or duration fidelity bound'}
    return {'status': 'available', 'path': target.name, 'sha256': digest, 'mimeType': 'video/mp4',
            'bytes': len(raw), 'encoding': {'tool': 'ffmpeg', 'videoCodec': 'libx264', 'crf': 29,
                'frameRate': '12 fps', 'maxWidth': 480, 'audio': 'AAC 96 kbps preserved' if source_metadata.get('audioPresent') else 'source has no audio',
                'durationSeconds': metadata['durationSeconds'], 'width': metadata['width'], 'height': metadata['height']}}


def _fetch(url, is_video=False, page_origin=None, reviewed_origins=()):
    import urllib.request
    try:
        if not page_origin:
            raise ValueError('Capture page origin is required for media fetch policy')
        _request_policy(url, page_origin, reviewed_origins)
        no_redirect = type('NoRedirect', (urllib.request.HTTPRedirectHandler,), {'redirect_request': _no_redirect})()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), no_redirect, *_pinned_handlers())
        request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; draftmaru-reviewed-media/1.0)'})
        with opener.open(request, timeout=FETCH_TIMEOUT_SEC) as response:
            final_url = response.geturl()
            if final_url != url:
                return {'url': url, 'status': 'unavailable', 'reason': 'request redirected'}
            mime = response.headers.get_content_type().lower()
            allowed = ('video/mp4', 'video/webm', 'video/quicktime') if is_video else ('image/png', 'image/jpeg', 'image/webp', 'image/avif', 'image/gif', 'image/svg+xml')
            if mime not in allowed:
                return {'url': url, 'status': 'unavailable', 'reason': f'unsupported media type: {mime}'}
            max_bytes = MAX_VIDEO_BYTES if is_video else MAX_MEDIA_BYTES
            raw = response.read(max_bytes + 1)
            if len(raw) > max_bytes:
                return {'url': url, 'status': 'unavailable', 'reason': f'media exceeds {max_bytes // 1_000_000} MB'}
            # The bytes that the server announced and did not send. A read with a limit does not report them.
            if response.length:
                return {'url': url, 'status': 'unavailable', 'reason': 'download was incomplete'}
            response_mime = mime
            if is_video:
                if not video_signature(raw, mime):
                    return {'url': url, 'status': 'unavailable', 'reason': 'video response MIME and container signature do not match'}
            elif mime != 'image/svg+xml':
                detected = _detected_raster_mime(raw, mime)
                if not detected:
                    return {'url': url, 'status': 'unavailable', 'reason': 'image response MIME and raster signature do not match'}
                mime = detected
            source_raw = raw
            source_digest = hashlib.sha256(source_raw).hexdigest()
            if mime == 'image/svg+xml':
                try:
                    raw = normalize_svg(source_raw).encode('utf-8')
                except ValueError as error:
                    return {'url': url, 'status': 'unavailable', 'reason': f'unsupported SVG media: {error}'}
            digest = hashlib.sha256(raw).hexdigest()
            ext = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp', 'image/avif': '.avif', 'image/gif': '.gif', 'image/svg+xml': '.svg',
                   'video/mp4': '.mp4', 'video/webm': '.webm', 'video/quicktime': '.mov'}[mime]
            return {'url': url, 'status': 'available', 'fetchUrl': final_url, 'fetchStatus': response.status,
                    'mimeType': mime, 'responseMimeType': response_mime, 'sha256': digest, 'sourceSha256': source_digest,
                    'sourceBytes': source_raw if mime == 'image/svg+xml' else None,
                    'bytes': raw, 'filename': digest + ext}
    except Exception as error:
        return {'url': url, 'status': 'unavailable', 'reason': type(error).__name__ + ': ' + str(error)}


def _keep(file, raw, digest):
    """Store bytes under the name of their hash. A file with other bytes is left from an interrupted write."""
    if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
        private_io.atomic_write(file.resolve(), raw)


def collect(surveys, directory, index_path, captures=()):
    """Fetch unique observed img/video-poster/background media and retain failures."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    targets = set()
    video_targets = set()
    for path in surveys:
        survey = json.loads(Path(path).read_bytes())
        for image in survey.get('images', []):
            if image.get('url'):
                targets.add((survey['origin'], image['url']))
        for video in survey.get('videos', []):
            if video.get('url'):
                video_targets.add((survey['origin'], video['url']))
            if video.get('poster'):
                targets.add((survey['origin'], video['poster']))
        for paint in survey.get('paint', []):
            if paint.get('url'):
                targets.add((survey['origin'], paint['url']))
    for path in captures:
        capture = json.loads(Path(path).read_bytes())
        for media in capture.get('images', []):
            if media.get('requestTarget') and not media['requestTarget'].startswith('data:'):
                target = (capture['origin'], media['requestTarget'])
                (video_targets if media.get('mediaKind') == 'video' else targets).add(target)
            if media.get('fallbackRequestTarget'):
                targets.add((capture['origin'], media['fallbackRequestTarget']))
    video_targets -= targets
    reviewed_origins = {origin for origin, _ in [*targets, *video_targets]}
    for origin in reviewed_origins:
        _origin_tuple(origin)
    target_kind = {target: False for target in targets}
    target_kind.update({target: True for target in video_targets})
    target_pairs = sorted(target_kind)
    fetched = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(_fetch, url, target_kind[(origin, url)], origin, reviewed_origins): (origin, url)
                   for origin, url in target_pairs}
        for future in as_completed(futures):
            fetched[futures[future]] = future.result()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    records = []
    all_targets = sorted([*targets, *video_targets])
    for origin, url in all_targets:
        result = fetched[(origin, url)]
        record = {'origin': origin, 'requestTarget': url}
        if result['status'] == 'available':
            file = directory / result['filename']
            _keep(file, result['bytes'], result['sha256'])
            relative = file.resolve().relative_to(Path(index_path).resolve().parent)
            is_video = (origin, url) in video_targets
            record.update(fetchUrl=result['fetchUrl'], fetchStatus=result['fetchStatus'], path=relative.as_posix(),
                          sha256=result['sha256'], sourceSha256=result['sourceSha256'],
                          mimeType=result['mimeType'], mediaKind='video' if is_video else 'image', status='available')
            if is_video:
                metadata = _video_metadata(file)
                record['videoMetadata'] = metadata
                derivative = _video_derivative(file, directory / 'derivatives', metadata)
                if derivative['status'] == 'available':
                    derivative_path = directory / 'derivatives' / derivative['path']
                    derivative['path'] = derivative_path.resolve().relative_to(Path(index_path).resolve().parent).as_posix()
                    record['derivedAsset'] = derivative
                else:
                    record['derivativeStatus'] = derivative
                fallback = _video_fallback(file, directory / 'fallbacks')
                if fallback['status'] == 'available':
                    fallback_path = directory / 'fallbacks' / fallback['path']
                    fallback['path'] = fallback_path.resolve().relative_to(Path(index_path).resolve().parent).as_posix()
                    record['fallbackAsset'] = fallback
                else:
                    record['fallbackStatus'] = fallback
            if result['sourceBytes'] is not None:
                source_file = directory / 'source' / (result['sourceSha256'] + '.svg')
                source_file.parent.mkdir(parents=True, exist_ok=True)
                _keep(source_file, result['sourceBytes'], result['sourceSha256'])
                record['sourcePath'] = source_file.resolve().relative_to(Path(index_path).resolve().parent).as_posix()
        else:
            record.update(status=result['status'], reason=result['reason'])
        records.append(record)
    Path(index_path).write_text(json.dumps({'schema': CAPTURE_INDEX_SCHEMA, 'assets': records}, indent=2) + '\n')
    return {'requests': len(records), 'available': sum(r['status'] == 'available' for r in records),
            'unavailable': sum(r['status'] != 'available' for r in records), 'index': str(index_path)}


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--survey', action='append', required=True, type=Path)
    parser.add_argument('--capture', action='append', default=[], type=Path)
    parser.add_argument('--out-dir', required=True, type=Path)
    parser.add_argument('--index', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(collect(args.survey, args.out_dir, args.index, args.capture), ensure_ascii=False))


if __name__ == '__main__':
    main()
