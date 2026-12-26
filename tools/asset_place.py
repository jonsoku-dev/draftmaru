"""Validate signed asset requests and embed bounded local asset bytes."""

import base64
from contextlib import ExitStack
import copy
import hashlib
import json
from pathlib import Path
import os
import re
import stat
from urllib.parse import parse_qs, urlsplit
import xml.etree.ElementTree as ET

import local_endpoint
from runtime_limits import LIMITS
from web_design import image_signature, valid_png, validate_svg

NODE_ID = local_endpoint.NODE_ID_RE
KEY = re.compile(r'[A-Za-z0-9_-]{1,128}\Z')
SHA256 = local_endpoint.SHA256_RE
FORMAT_SUFFIXES = {'svg': {'.svg'}, 'png': {'.png'}, 'jpeg': {'.jpg', '.jpeg'}}
COMPONENT_KINDS = ('component', 'component_set')
PLACE_LIMITS = LIMITS['assetExchange']['place']
MAX_ITEMS = PLACE_LIMITS['maxItems']
MAX_BYTES = PLACE_LIMITS['maxInputBytes']
MAX_RASTER_DIMENSION = PLACE_LIMITS['maxRasterDimension']


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _label(value, limit=200):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def _shape(value, required, optional=()):
    return isinstance(value, dict) and set(required) <= value.keys() <= set(required) | set(optional)


def _number(value, lower, upper):
    return type(value) in (int, float) and lower <= value <= upper


def _link(value):
    if not _label(value, 2048) or any(ord(char) < 33 for char in value):
        raise ValueError('Expected a Figma Design node link')
    url = urlsplit(value)
    path = re.fullmatch(r'/(?:design|file)/([A-Za-z0-9_-]{1,128})(?:/[^/]+)?/?', url.path)
    ids = parse_qs(url.query, keep_blank_values=True).get('node-id', [])
    if url.scheme != 'https' or url.netloc not in ('figma.com', 'www.figma.com') or not path or len(ids) != 1:
        raise ValueError('Expected a Figma Design node link')
    node_id = ids[0].replace('-', ':')
    if not _matches(NODE_ID, node_id):
        raise ValueError('Figma link needs a node-id')
    return {'file_key': path.group(1), 'node_id': node_id}


def _validate_source(source):
    kind = source.get('kind') if isinstance(source, dict) else None
    if kind in COMPONENT_KINDS:
        required = ('kind', 'name', 'key', 'fingerprint')
        if kind == 'component_set':
            required += ('variant_key',)
        if (not _shape(source, required, ('node_id', 'library')) or not _label(source['name'])
                or any(not _matches(KEY, source[field]) for field in required if field.endswith('key'))
                or ('library' in source and not _label(source['library']))
                or ('node_id' in source and not _matches(NODE_ID, source['node_id']))):
            raise ValueError('Component source needs an exact observed name, key and, for a set, variant key')
        observed = source['fingerprint']
        if (not _shape(observed, ('width', 'height', 'variant_properties'))
                or not all(_number(observed[key], 0, PLACE_LIMITS['maxDimension']) for key in ('width', 'height'))
                or not isinstance(observed['variant_properties'], dict)
                or len(observed['variant_properties']) > 32
                or any(not _label(key) or not isinstance(value, str) or len(value) > 200
                       for key, value in observed['variant_properties'].items())):
            raise ValueError('Component fingerprint must be the bounded native width, height and variant properties')
        return
    if not isinstance(kind, str) or kind not in FORMAT_SUFFIXES or not _shape(source, ('kind', 'path', 'sha256')):
        raise ValueError('Asset source must be a supported component, set, SVG, PNG or JPEG')
    path = source['path']
    if (not _label(path, 512) or '\\' in path or ':' in path
            or any(ord(char) < 32 or ord(char) == 127 for char in path)
            or any(part in ('', '.', '..') or part.startswith('.') for part in path.split('/'))
            or Path(path).suffix.lower() not in FORMAT_SUFFIXES[kind]
            or not _matches(SHA256, source['sha256'])):
        raise ValueError('Asset needs a safe relative path, matching format extension and pinned SHA-256')


def _validate_item(mode, item):
    if mode == 'find':
        if _shape(item, ('id', 'name')) and _label(item['name']):
            return
        if (_shape(item, ('id', 'kind', 'key'), ('library',)) and item['kind'] in COMPONENT_KINDS
                and _matches(KEY, item['key']) and ('library' not in item or _label(item['library']))):
            return
        if _shape(item, ('id', 'url')):
            _link(item['url'])
            return
        raise ValueError('Find item needs a local name, Figma node link or exact published kind and key')

    required = ('id', 'parent_id')
    if (not _shape(item, required, ('target_id', 'before', 'source', 'position', 'crop', 'properties'))
            or not _matches(NODE_ID, item['parent_id'])
            or ('target_id' in item and not _matches(NODE_ID, item['target_id']))):
        raise ValueError('Place item needs an exact parent and optional target node ID')
    if set(item) <= {*required, 'target_id'}:
        return
    before = item.get('before')
    if (not _shape(before, ('parent', 'children', 'target')) or not isinstance(before['parent'], dict)
            or before['parent'].get('id') != item['parent_id'] or not isinstance(before['children'], list)
            or len(before['children']) > 128
            or ('target_id' in item and (not isinstance(before['target'], dict)
                                         or before['target'].get('id') != item['target_id']))
            or ('target_id' not in item and before['target'] is not None)):
        raise ValueError('Apply requires a before snapshot from the scoped place read')
    try:
        json.dumps(before, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError('The before snapshot must be finite JSON') from error
    _validate_source(item.get('source'))
    kind = item['source']['kind']
    if 'target_id' in item:
        allowed_target = {
            'png': ('RECTANGLE', 'FRAME'), 'jpeg': ('RECTANGLE', 'FRAME'), 'svg': ('FRAME',),
            'component': ('INSTANCE',), 'component_set': ('INSTANCE',),
        }
        if 'position' in item or before['target'].get('type') not in allowed_target[kind]:
            raise ValueError('Replacement requires a compatible signed target and retains its observed position')
    else:
        position = item.get('position')
        if (not _shape(position, ('x', 'y', 'width', 'height'))
                or any(not _number(position[field], -PLACE_LIMITS['maxAbsPosition'], PLACE_LIMITS['maxAbsPosition'])
                       for field in ('x', 'y'))
                or any(not _number(position[field], 0.01, PLACE_LIMITS['maxDimension']) for field in ('width', 'height'))):
            raise ValueError('Insert needs a bounded parent-relative x, y, width and height')
    if 'crop' in item:
        crop = item['crop']
        if (kind not in ('png', 'jpeg') or not isinstance(crop, list) or len(crop) != 2
                or not all(isinstance(row, list) and len(row) == 3 and all(_number(value, -10, 10) for value in row)
                           for row in crop)
                or abs(crop[0][0] * crop[1][1] - crop[0][1] * crop[1][0]) < 0.000001):
            raise ValueError('Raster crop needs a finite, non-singular 2×3 Figma image transform')
    if 'properties' in item:
        properties = item['properties']
        if (kind not in COMPONENT_KINDS or not isinstance(properties, dict) or len(properties) > 32
                or any(not _label(key) or not (type(value) is bool or isinstance(value, str) and len(value) <= 500)
                       for key, value in properties.items())):
            raise ValueError('Component property overrides need exact native names and bounded string or boolean values')


def validate_place(exchange):
    """Return the validated authoring variant without reading any files."""
    if (not _shape(exchange, ('mode', 'items')) or exchange['mode'] not in ('find', 'place')
            or not isinstance(exchange['items'], list) or not 1 <= len(exchange['items']) <= MAX_ITEMS):
        raise ValueError('Asset find or place requires one to thirty-two items')
    seen = set()
    targets = set()
    for item in exchange['items']:
        if not isinstance(item, dict) or not _matches(KEY, item.get('id')) or item['id'] in seen:
            raise ValueError('Asset items require unique stable IDs')
        seen.add(item['id'])
        _validate_item(exchange['mode'], item)
        if 'source' in item and 'target_id' in item:
            if item['target_id'] in targets:
                raise ValueError('One replacement per native target')
            targets.add(item['target_id'])
    return exchange


def _local_bytes(root, relative, limit):
    """Open each path component without following symlinks, including on a concurrent rename."""
    parts = relative.split('/')
    with ExitStack() as stack:
        def keep(fd):
            stack.callback(os.close, fd)
            return fd

        try:
            directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            directory = keep(os.open(root, directory_flags))
            for part in parts[:-1]:
                directory = keep(os.open(part, directory_flags, dir_fd=directory))
            fd = keep(os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory))
            observed = os.fstat(fd)
            if not stat.S_ISREG(observed.st_mode) or not 1 <= observed.st_size <= limit:
                raise ValueError('Asset must be a bounded non-empty regular file')
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                data = stream.read(limit + 1)
        except OSError as error:
            raise ValueError('Asset must exist under the plan directory without symbolic links') from error
    if len(data) != observed.st_size:
        raise ValueError('Asset size changed while preparing the plan')
    return data


def _jpeg_dimensions(data):
    if not data.endswith(b'\xff\xd9'):
        return None
    offset = 2
    dimensions = None
    while offset < len(data) - 2 and data[offset] == 0xff:
        while offset < len(data) and data[offset] == 0xff:
            offset += 1
        if offset + 3 > len(data):
            return None
        marker = data[offset]
        length = int.from_bytes(data[offset + 1:offset + 3], 'big')
        end = offset + 1 + length
        if length < 2 or end > len(data) - 2:
            return None
        if marker in (0xc0, 0xc1, 0xc2) and length >= 8:
            height = int.from_bytes(data[offset + 4:offset + 6], 'big')
            width = int.from_bytes(data[offset + 6:offset + 8], 'big')
            dimensions = (width, height)
        if marker == 0xda:
            return dimensions
        offset = end
    return None


def _validate_bytes(kind, data):
    if kind == 'svg':
        try:
            svg = data.decode('utf-8')
        except UnicodeDecodeError as error:
            raise ValueError('SVG asset must be UTF-8') from error
        # The shared rules know only the long form of a color. Figma reads #fff as well.
        validate_svg(re.sub(r'''(["'])#([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])\1''', r'\1#\2\2\3\3\4\4\1', svg))
        namespace = '{http://www.w3.org/2000/svg}'
        for node in ET.fromstring(svg).iter():
            if (node.tag.startswith('{') and not node.tag.startswith(namespace)
                    or any('}' in key for key in node.attrib)
                    or node.tail and node.tail.strip()):
                raise ValueError('SVG cannot contain foreign namespaces, namespaced attributes or trailing text')
        return
    dimensions = None
    if image_signature(data, 'image/' + kind):
        if kind == 'png' and valid_png(data):
            dimensions = (int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big'))
        elif kind == 'jpeg':
            dimensions = _jpeg_dimensions(data)
    if dimensions is None or not all(1 <= side <= MAX_RASTER_DIMENSION for side in dimensions):
        raise ValueError(f'Raster signature, structure or image dimensions are invalid (maximum {MAX_RASTER_DIMENSION} px per side)')


def prepare_place(exchange, source_dir):
    """Produce a detached runtime variant with embedded bytes and scoped Figma node IDs."""
    runtime = copy.deepcopy(validate_place(exchange))
    total = 0
    for item in runtime['items']:
        if 'url' in item:
            item.update(_link(item.pop('url')))
        source = item.get('source')
        if not source or 'path' not in source:
            continue
        data = _local_bytes(Path(source_dir).resolve(), source.pop('path'), MAX_BYTES - total)
        if hashlib.sha256(data).hexdigest() != source['sha256']:
            raise ValueError('Local asset differs from its signed SHA-256')
        _validate_bytes(source['kind'], data)
        total += len(data)
        source['bytes_base64'] = base64.b64encode(data).decode('ascii')
    return runtime
