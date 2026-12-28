"""Validate native export bytes and publish files relative to opened directories."""
import math
from pathlib import Path
import re

from asset_export import EXPORT_LIMITS
import conditional_publish
from conditional_publish import directory, read_file, root_directory  # re-exported to asset_exchange and traceable_handoff
from web_design_media import SVG_ATTRS, valid_png

MAX_ASSET_BYTES = EXPORT_LIMITS['maxItemBytes']
EXTENSIONS = {'PNG': {'.png'}, 'JPG': {'.jpg', '.jpeg'}, 'SVG': {'.svg'}, 'PDF': {'.pdf'}}
SAFE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')
SVG_NS = '{http://www.w3.org/2000/svg}'
NUMBER = r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?'
LOCAL_REF = re.compile(r'url\(#([A-Za-z_][A-Za-z0-9_.-]{0,127})\)')
SVG_RESOURCE_TYPES = {'clip-path': frozenset({'clipPath'}), 'mask': frozenset({'mask'}),
                      'filter': frozenset({'filter'})}
SVG_PAINT_TYPES = frozenset({'linearGradient', 'radialGradient'})


def path_parts(value):
    if not isinstance(value, str) or len(value) > 512:
        raise ValueError('Expected a bounded project-relative path')
    parts = value.split('/')
    if any(not SAFE_NAME.fullmatch(part) for part in parts):
        raise ValueError('Expected safe relative path components without traversal')
    return parts


def check_filename(filename, format):
    if (not isinstance(filename, str) or not SAFE_NAME.fullmatch(filename) or format not in EXTENSIONS
            or Path(filename).suffix.lower() not in EXTENSIONS[format]):
        raise ValueError('Asset requires a safe basename matching its format')


def filename_format(filename):
    suffix = Path(filename).suffix.lower()
    return next((name for name, suffixes in EXTENSIONS.items() if suffix in suffixes), None)


def svg_size(data):
    import xml.etree.ElementTree as ET
    text = data.decode('utf-8-sig')
    text = re.sub(r'\A<\?xml version=(?:\'1\.0\'|"1\.0")(?: encoding=(?:\'UTF-8\'|"UTF-8"))?\s*\?>',
                  '', text, count=1, flags=re.I)
    text = re.sub(r'<!--(?:[^-]|-(?!-))*-->', '', text)
    if '<!' in text or '<?' in text:
        raise ValueError('SVG declarations, processing instructions and entities are unsupported')
    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        raise ValueError('Malformed SVG') from error
    if root.tag != SVG_NS + 'svg':
        raise ValueError('Standalone SVG root and namespace required')
    definitions = {}
    references = set()
    geometry = {'path', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon', 'g'}
    resources = {'clipPath', 'mask', 'linearGradient', 'radialGradient', 'filter'}
    filter_primitives = {
        'feFlood': {'flood-opacity', 'flood-color', 'result'},
        'feBlend': {'mode', 'in', 'in2', 'result'},
        'feColorMatrix': {'type', 'values', 'in', 'result'},
        'feOffset': {'dx', 'dy', 'in', 'result'},
        'feGaussianBlur': {'stdDeviation', 'in', 'result'},
        'feComposite': {'operator', 'in', 'in2', 'k1', 'k2', 'k3', 'k4', 'result'},
    }
    parent = {child: node for node in root.iter() for child in node}
    for count, node in enumerate(root.iter(), 1):
        tag = node.tag.removeprefix(SVG_NS)
        parent_tag = parent[node].tag.removeprefix(SVG_NS) if node in parent else None
        if (count > EXPORT_LIMITS['maxSvgElements'] or node.tag != SVG_NS + tag or node.text and node.text.strip()
                or node.tail and node.tail.strip()):
            raise ValueError('SVG must contain bounded standalone vector geometry')
        if tag == 'svg':
            allowed = SVG_ATTRS[tag] | {'preserveAspectRatio', 'version'}
            valid_parent = node is root
        elif tag in geometry:
            allowed = SVG_ATTRS[tag] | {'id', 'transform', 'fill-opacity', 'stroke-opacity', 'clip-rule',
                'fill-rule', 'stroke-width', 'stroke-linecap', 'stroke-linejoin', 'stroke-miterlimit',
                'stroke-dasharray', 'stroke-dashoffset', 'clip-path', 'mask', 'filter', 'vector-effect'}
            valid_parent = parent_tag in {'svg', 'g', 'clipPath', 'mask'}
        elif tag == 'defs':
            allowed, valid_parent = set(), parent_tag == 'svg'
        elif tag in resources:
            allowed = SVG_ATTRS.get(tag, {'id', 'x', 'y', 'width', 'height'}) | {
                'gradientTransform', 'spreadMethod', 'clipPathUnits', 'maskUnits', 'maskContentUnits',
                'filterUnits', 'primitiveUnits', 'color-interpolation-filters', 'style'}
            valid_parent = parent_tag == 'defs'
        elif tag == 'stop':
            allowed, valid_parent = SVG_ATTRS[tag], parent_tag in {'linearGradient', 'radialGradient'}
        else:
            allowed, valid_parent = filter_primitives.get(tag, set()), tag in filter_primitives and parent_tag == 'filter'
        if not valid_parent or node.attrib.keys() - allowed:
            raise ValueError('SVG contains unsupported element or attribute')
        identity = node.get('id')
        if identity is not None:
            if identity in definitions or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]{0,127}', identity):
                raise ValueError('SVG IDs must be unique bounded local identifiers')
            definitions[identity] = tag
        for name, value in node.attrib.items():
            if name == 'style' and not (tag == 'mask' and re.fullmatch(r'mask-type:\s*(?:alpha|luminance);?', value)):
                raise ValueError('SVG styles other than literal native mask types are unsupported')
            if (name in SVG_RESOURCE_TYPES and value != 'none'
                    or name in {'fill', 'stroke'} and value.startswith('url(')):
                match = LOCAL_REF.fullmatch(value)
                if not match or (name in SVG_RESOURCE_TYPES and any(
                        ancestor.tag in {SVG_NS + 'clipPath', SVG_NS + 'mask'}
                        for ancestor in svg_ancestors(node, parent))):
                    raise ValueError('SVG references must target local, nonrecursive resources')
                references.add((match[1], SVG_RESOURCE_TYPES.get(name, SVG_PAINT_TYPES)))
            elif re.search(r'url\s*\(|[:\\<>@]', value, re.I) and name != 'style':
                raise ValueError('SVG contains a nonlocal or unsupported value')
    if any(definitions.get(identity) not in kinds for identity, kinds in references):
        raise ValueError('SVG references must resolve to the expected resource type')
    sizes = [root.get('width'), root.get('height')]
    if sizes == [None, None]:
        parts = re.split(r'[ ,\s]+', root.get('viewBox', '').strip())
        sizes = parts[2:] if len(parts) == 4 and all(re.fullmatch(NUMBER, part) for part in parts) else []
    if len(sizes) != 2 or any(not size or not re.fullmatch(NUMBER + r'(?:px)?', size) for size in sizes):
        raise ValueError('SVG requires a numeric viewport or viewBox')
    return [float(size.removesuffix('px')) for size in sizes], 'px'


def svg_ancestors(node, parent):
    while node in parent:
        node = parent[node]
        yield node


def jpeg_size(data):
    if not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9'):
        raise ValueError('Invalid JPEG framing')
    offset, dimensions, scanned = 2, None, False
    marker_pattern = re.compile(rb'\xff+([^\xff])')
    while offset + 4 < len(data) and data[offset] == 255:
        offset += 1
        while offset < len(data) and data[offset] == 255:
            offset += 1
        if offset + 3 > len(data):
            break
        marker = data[offset]
        size = int.from_bytes(data[offset + 1:offset + 3], 'big')
        end = offset + 1 + size
        if size < 2 or end >= len(data) - 1:
            break
        body = data[offset + 3:end]
        if 0xc0 <= marker <= 0xcf and marker not in {0xc4, 0xc8, 0xcc}:
            if (marker not in {0xc0, 0xc1, 0xc2} or dimensions or size < 11
                    or data[offset + 8] == 0 or size != 8 + data[offset + 8] * 3):
                break
            dimensions = [int.from_bytes(data[offset + p:offset + p + 2], 'big') for p in (6, 4)]
        elif marker == 0xc4:
            if not body:
                break
            pos = 0
            while pos < len(body):
                if pos + 17 > len(body) or (body[pos] >> 4) > 1 or (body[pos] & 0x0f) > 3:
                    break
                total = sum(body[pos + 1:pos + 17])
                if pos + 17 + total > len(body):
                    break
                pos += 17 + total
            if pos != len(body):
                break
        elif marker == 0xdb:
            if not body:
                break
            pos = 0
            while pos < len(body):
                pq, tq = body[pos] >> 4, body[pos] & 0x0f
                step = 65 if pq == 0 else 129 if pq == 1 else 0
                if not step or tq > 3 or pos + step > len(body):
                    break
                pos += step
            if pos != len(body):
                break
        if marker == 0xda and dimensions and end < len(data) - 2:
            for next_marker in marker_pattern.finditer(data, end):
                kind = next_marker[1][0]
                if kind == 0 or 0xd0 <= kind <= 0xd7:
                    continue
                scanned = scanned or next_marker.start() > end
                if kind == 0xd9 and scanned and next_marker.end() == len(data):
                    return dimensions, 'px'
                end = next_marker.start()
                break
        offset = end
    raise ValueError('JPEG frame dimensions and scan required')


def pdf_size(data):
    ending = re.search(rb'startxref\s+(\d{1,9})\s+%%EOF\s*\Z', data)
    if not re.match(rb'%PDF-[12]\.[0-9][\r\n]', data) or not ending:
        raise ValueError('Invalid PDF framing')
    xref = int(ending[1])
    table = re.match(rb'xref\s+0\s+(\d{1,5})[^\S\r\n]*[\r\n]+', data[xref:])
    if not table or xref >= ending.start():
        raise ValueError('PDF requires a traditional cross-reference table')
    cursor = xref + table.end()
    pages, objects = [], {}
    for index in range(int(table[1])):
        entry = re.match(rb'(\d{10}) (\d{5}) ([nf])[^\S\r\n]*[\r\n]+', data[cursor:cursor + 24])
        if not entry:
            raise ValueError('Malformed PDF cross-reference entry')
        cursor += entry.end()
        if entry[3] == b'f':
            continue
        offset = int(entry[1])
        obj = re.match(fr'{index}\s+{int(entry[2])}\s+obj\b'.encode(), data[offset:offset + 64])
        if not obj or offset >= xref:
            raise ValueError('Invalid PDF object offset')
        start = offset + obj.end()
        end = re.compile(rb'\b(?:endobj|stream)\b').search(data, start, xref)
        if not end:
            raise ValueError('Malformed PDF object')
        dictionary = objects[index] = data[start:end.start()]
        if re.search(rb'/Type\s*/Page\b', dictionary):
            pages.append(dictionary)
    if not re.match(rb'trailer\s*<<', data[cursor:]) or len(pages) != 1:
        raise ValueError('PDF requires one directly sized page')
    # A page takes its boxes and its rotation from the page tree above when it has none of its own.
    page, above, seen = pages[0], pages[0], set()
    while (parent := re.search(rb'/Parent\s+(\d+)\s+\d+\s+R\b', above)) and (number := int(parent[1])) in objects and number not in seen:
        seen.add(number)
        above = objects[number]
        page += b''.join(found[0] for key in (b'CropBox', b'MediaBox', b'Rotate') if b'/' + key not in page
                         and (found := re.search(rb'/' + key + rb'\s*(?:\[[^\]]*\]|-?\d+)', above)))
    box = 'CropBox' if b'/CropBox' in page else 'MediaBox'
    coordinates = re.findall(fr'/{box}\s*\[\s*({NUMBER})\s+({NUMBER})\s+({NUMBER})\s+({NUMBER})\s*\]'.encode(), page)
    if len(coordinates) != 1 or re.search(rb'/(?:Rotate(?!\s+0\b)|UserUnit)\b', page):
        raise ValueError('Unsupported PDF page box, rotation or units')
    left, bottom, right, top = map(float, coordinates[0])
    return [right - left, top - bottom], 'pt'


def measure(data, format):
    if not 0 < len(data) <= MAX_ASSET_BYTES:
        raise ValueError('Export exceeds the per-item byte bound or is empty')
    if format == 'PNG' and valid_png(data):
        dimensions = [int.from_bytes(data[offset:offset + 4], 'big') for offset in (16, 20)]
        unit = 'px'
    elif format == 'JPG':
        dimensions, unit = jpeg_size(data)
    elif format == 'SVG':
        dimensions, unit = svg_size(data)
    elif format == 'PDF':
        dimensions, unit = pdf_size(data)
    else:
        raise ValueError('Invalid or unsupported export format')
    if any(not math.isfinite(size) or not 0 < size <= EXPORT_LIMITS['maxOutputDimension'] for size in dimensions):
        raise ValueError('Export dimensions are outside supported bounds')
    return dict(zip(('width', 'height', 'unit'), (*dimensions, unit)))


def publish(parent, name, data, baseline, *, write):
    return conditional_publish.publish(parent, name, data, baseline, write=write, limit=MAX_ASSET_BYTES,
                                       new_mode=0o600, temporary_prefix='.asset-exchange-')
