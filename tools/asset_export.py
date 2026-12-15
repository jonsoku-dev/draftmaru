"""Validate the export variant of a signed native-edit plan."""
import re

if __package__:
    from .runtime_limits import LIMITS
else:
    from runtime_limits import LIMITS


EXPORT_LIMITS = LIMITS['assetExchange']['export']
_NODE_ID = re.compile(r'I?\d+:\d+(?:;\d+:\d+)*', re.ASCII)
_FILENAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}')
_DEVICE = re.compile(r'CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]', re.IGNORECASE)
_EXTENSIONS = {'SVG': ('svg',), 'PNG': ('png',), 'JPG': ('jpg', 'jpeg'), 'PDF': ('pdf',)}
_REQUIRED = {'node_id', 'filename', 'format'}
_CONSTRAINTS = {'scale', 'width', 'height'}


def validate_export(exchange):
    if (not isinstance(exchange, dict) or exchange.keys() != {'mode', 'selection', 'items'}
            or exchange['mode'] != 'export' or exchange['selection'] not in ('ids', 'current')
            or not isinstance(exchange['items'], list)
            or not 1 <= len(exchange['items']) <= EXPORT_LIMITS['maxItems']):
        raise ValueError(f"Asset export requires ids or current selection and 1 to {EXPORT_LIMITS['maxItems']} pinned items")

    filenames = set()
    for item in exchange['items']:
        if (not isinstance(item, dict) or not _REQUIRED <= item.keys()
                or item.keys() - _REQUIRED - _CONSTRAINTS):
            raise ValueError('Each asset export item needs node_id, filename, and format')
        node_id, filename, export_format = item['node_id'], item['filename'], item['format']
        if not isinstance(node_id, str) or len(node_id) > 200 or not _NODE_ID.fullmatch(node_id):
            raise ValueError('Asset export requires an exact native node ID')
        if not isinstance(export_format, str) or export_format not in _EXTENSIONS:
            raise ValueError('Asset export format must be SVG, PNG, JPG, or PDF')
        if (not isinstance(filename, str) or not _FILENAME.fullmatch(filename)
                or '.' not in filename or _DEVICE.fullmatch(filename.split('.')[0])
                or filename.rsplit('.', 1)[1].lower() not in _EXTENSIONS[export_format]
                or filename.lower() in filenames):
            raise ValueError('Asset export requires unique portable filenames matching their formats')
        filenames.add(filename.lower())

        constraints = item.keys() & _CONSTRAINTS
        if not constraints:
            continue
        if len(constraints) != 1 or export_format not in ('PNG', 'JPG'):
            raise ValueError('Only PNG and JPG accept a single scale, width, or height')
        field = next(iter(constraints))
        value = item[field]
        if field == 'scale':
            if type(value) not in (int, float) or not 0 < value <= 4:
                raise ValueError('Asset export scale must be greater than zero and at most four')
        elif (type(value) not in (int, float) or not 1 <= value <= EXPORT_LIMITS['maxRasterDimension']
              or value != int(value)):
            raise ValueError(f"Asset export width and height must be whole numbers from 1 to {EXPORT_LIMITS['maxRasterDimension']}")
