"""Validation helpers for canonical web-design graphs, layouts, paint, media, and interactions."""
import hashlib
import json
import math
from pathlib import Path
import re
import sys

SCRIPT_ROOT = Path(__file__).resolve().parents[1] / 'skills/draftmaru/scripts'
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))
from graph import validate_graph as validate_canonical_graph
import color_values
import local_endpoint
import native_schema
import runtime_limits
from web_design_media import valid_png, validate_svg

WL = runtime_limits.WEB_DESIGN
CAROUSEL_TRIGGERS = {'next', 'previous', 'swipe_left', 'swipe_right', 'autoplay'}
KINDS = {'frame', 'text', 'component', 'image', 'video', 'vector', 'annotation'}
COLORS = color_values.HEX_COLOR_RE
# The names of the CSS blend modes in Figma.
BLEND_MODES = {
    'MULTIPLY', 'SCREEN', 'OVERLAY', 'DARKEN', 'LIGHTEN', 'COLOR_DODGE', 'COLOR_BURN', 'HARD_LIGHT', 'SOFT_LIGHT', 'DIFFERENCE', 'EXCLUSION',
    'HUE', 'SATURATION', 'COLOR', 'LUMINOSITY', 'LINEAR_DODGE',
}
SEMANTIC_FIELDS = frozenset((
    'summary', 'purpose', 'journey', 'first_action', 'behavior',
    'precondition', 'result', 'failure_limits', 'platform_scope', 'source',
))
_ALLOWED_LAYOUT_HINTS = frozenset((
    'mode', 'direction', 'wrap', 'gap', 'counterGap', 'columnGap', 'rowGap',
    'gridColumns', 'gridRowCount', 'gridColumnSizes', 'gridRowSizes',
    'primaryAxisAlignItems', 'counterAxisAlignItems', 'layoutSizingHorizontal', 'layoutSizingVertical',
    'padding', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight',
))
_LAYOUT_HINT_MODES = frozenset(('FLEX', 'GRID'))
_LAYOUT_HINT_DIRECTIONS = frozenset(('HORIZONTAL', 'VERTICAL', 'GRID'))
_PRIMARY_AXIS_ALIGNS = frozenset(('MIN', 'CENTER', 'MAX', 'SPACE_BETWEEN'))
_COUNTER_AXIS_ALIGNS = frozenset(('MIN', 'CENTER', 'MAX', 'BASELINE'))
_LAYOUT_SIZINGS = frozenset(('FIXED', 'HUG', 'FILL'))
_GRID_TRACK_TYPES = frozenset(('FLEX', 'FIXED', 'HUG'))
_WEB_TOKEN_NAME_RE = re.compile(r'--[A-Za-z0-9_-]{1,80}')
_ALLOWED_SPEC_LOCALES = frozenset(('ko', 'en', 'ja'))
_MAX_SEMANTIC_FIELD_CHARS = 4000

def _box(box):
    if (
        not isinstance(box, dict)
        or set(box) != {'x', 'y', 'width', 'height'}
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in box.values())
        or abs(box['x']) > WL['maxAbsPosition']
        or abs(box['y']) > WL['maxAbsPosition']
        or box['width'] < 0
        or box['height'] < 0
        or box['width'] > WL['maxDimension']
        or box['height'] > WL['maxDimension']
    ):
        raise ValueError('Finite bounded viewport-relative element bounds required. Wait until the page stops moving, then capture it again')


def _validate_web_layout_grids(grids):
    if not isinstance(grids, list) or len(grids) > 8:
        raise ValueError('WEB screen layoutGrids must be a list of at most 8 grids')
    for grid in grids:
        if not isinstance(grid, dict):
            raise ValueError('Invalid WEB layoutGrids pattern')
        pat = str(grid.get('pattern', '')).upper()
        if pat not in native_schema.GRID_PATTERNS:
            raise ValueError('Invalid WEB layoutGrids pattern')
        if pat == 'GRID':
            sec = grid.get('sectionSize', 8)
            if type(sec) not in (int, float) or not math.isfinite(sec) or sec <= 0:
                raise ValueError('Invalid WEB GRID layoutGrids sectionSize')
        else:
            count = grid.get('count')
            gutter = grid.get('gutterSize', 16)
            offset = grid.get('offset', 0)
            if type(count) is not int or count < 1 or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in (gutter, offset)):
                raise ValueError('Invalid WEB COLUMNS/ROWS layoutGrids geometry')


def _validate_layout_hints(element):
    if 'layoutHints' not in element:
        return
    hints = element['layoutHints']
    if element.get('kind') != 'frame' or not isinstance(hints, dict) or not (hints.keys() <= _ALLOWED_LAYOUT_HINTS) or hints.get('mode') not in _LAYOUT_HINT_MODES:
        raise ValueError('Invalid element layoutHints declaration')
    if 'direction' in hints and hints['direction'] not in _LAYOUT_HINT_DIRECTIONS:
        raise ValueError('Invalid layoutHints direction')
    if 'wrap' in hints and not isinstance(hints['wrap'], bool):
        raise ValueError('Invalid layoutHints wrap flag')
    if 'gridColumns' in hints and (type(hints['gridColumns']) is not int or not 1 <= hints['gridColumns'] <= 64):
        raise ValueError('Invalid layoutHints gridColumns')
    if 'gridRowCount' in hints and (type(hints['gridRowCount']) is not int or not 1 <= hints['gridRowCount'] <= 64):
        raise ValueError('Invalid layoutHints gridRowCount')
    if 'primaryAxisAlignItems' in hints and hints['primaryAxisAlignItems'] not in _PRIMARY_AXIS_ALIGNS:
        raise ValueError('Invalid layoutHints primaryAxisAlignItems')
    if 'counterAxisAlignItems' in hints and hints['counterAxisAlignItems'] not in _COUNTER_AXIS_ALIGNS:
        raise ValueError('Invalid layoutHints counterAxisAlignItems')
    for sizing_key in ('layoutSizingHorizontal', 'layoutSizingVertical'):
        if sizing_key in hints and hints[sizing_key] not in _LAYOUT_SIZINGS:
            raise ValueError(f'Invalid layoutHints {sizing_key}')
    for track_key in ('gridColumnSizes', 'gridRowSizes'):
        if track_key in hints:
            tracks = hints[track_key]
            if not isinstance(tracks, list) or not 1 <= len(tracks) <= 64:
                raise ValueError(f'Invalid layoutHints {track_key}')
            for track in tracks:
                if (not isinstance(track, dict) or not (set(track) <= {'type', 'value'})
                        or track.get('type') not in _GRID_TRACK_TYPES):
                    raise ValueError(f'Invalid layoutHints {track_key} entry')
                if 'value' in track and (type(track['value']) not in (int, float) or not math.isfinite(track['value']) or track['value'] <= 0):
                    raise ValueError(f'Invalid layoutHints {track_key} track value')
    if 'padding' in hints:
        pad = hints['padding']
        if not isinstance(pad, list) or len(pad) != 4 or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in pad):
            raise ValueError('Invalid layoutHints padding')
    for key in ('gap', 'counterGap', 'columnGap', 'rowGap'):
        if key in hints and (type(hints[key]) not in (int, float) or not math.isfinite(hints[key]) or hints[key] < 0):
            raise ValueError(f'Invalid layoutHints {key}')
    native_schema.validate_dimension_bounds(hints, label='layoutHints')


def _validate_gradient_stops(stops, context):
    if not isinstance(stops, list) or not 2 <= len(stops) <= 16:
        raise ValueError(f'{context} requires two to sixteen stops')
    previous = -1
    for stop in stops:
        if (not isinstance(stop, dict) or set(stop) != {'position', 'color'}
                or type(stop['position']) not in (int, float) or not math.isfinite(stop['position'])
                or not 0 <= stop['position'] <= 1 or stop['position'] < previous
                or not isinstance(stop['color'], str) or not COLORS.fullmatch(stop['color'])):
            raise ValueError(f'{context} stops must use sorted normalized literal colors')
        previous = stop['position']


def _validate_web_tokens(graph, web_token_modes):
    if 'web_token_modes' in graph:
        if (
            not isinstance(web_token_modes, list)
            or not 1 <= len(web_token_modes) <= 16
            or any(not isinstance(m, str) or not m.strip() or len(m) > 64 for m in web_token_modes)
            or len(set(web_token_modes)) != len(web_token_modes)
        ):
            raise ValueError('web_token_modes must be 1 to 16 unique non-empty mode names')
    if 'web_tokens' not in graph:
        return
    tokens = graph['web_tokens']
    if not isinstance(tokens, dict) or len(tokens) > 256:
        raise ValueError('web_tokens must be a bounded object of at most 256 CSS tokens')

    def _valid_web_tok_val(tok_type, raw_v):
        if tok_type == 'color':
            return isinstance(raw_v, str) and COLORS.fullmatch(raw_v) is not None
        if tok_type in ('dimension', 'number'):
            return type(raw_v) in (int, float) and math.isfinite(raw_v) and raw_v >= 0
        if tok_type in ('string', 'fontFamily'):
            return isinstance(raw_v, str) and bool(raw_v.strip()) and len(raw_v) <= 160
        return False

    for tname, tspec in tokens.items():
        if not isinstance(tname, str) or not _WEB_TOKEN_NAME_RE.fullmatch(tname) or not isinstance(tspec, dict):
            raise ValueError('web_tokens keys must be bounded CSS custom properties')
        ttype, tval = tspec.get('type'), tspec.get('value')
        if ttype not in ('color', 'dimension', 'number', 'string', 'fontFamily'):
            raise ValueError(f'Unsupported web_tokens type: {tname}')
        if not _valid_web_tok_val(ttype, tval):
            msg_kind = 'color' if ttype == 'color' else 'numeric' if ttype in ('dimension', 'number') else 'string'
            raise ValueError(f'Invalid web_tokens {msg_kind} value: {tname}')
        if 'scopes' in tspec:
            scopes = tspec['scopes']
            if not isinstance(scopes, list) or not scopes or len(scopes) > 16 or any(not isinstance(s, str) or not s.strip() for s in scopes):
                raise ValueError(f'Invalid web_tokens scopes: {tname}')
        vbm = tspec.get('valuesByMode', tspec.get('values_by_mode'))
        if vbm is not None:
            if not isinstance(vbm, dict) or not vbm or len(vbm) > 16:
                raise ValueError(f'Invalid web_tokens valuesByMode: {tname}')
            for mname, mval in vbm.items():
                if not isinstance(mname, str) or not mname.strip() or (web_token_modes is not None and mname not in web_token_modes):
                    raise ValueError(f'Unknown web_tokens mode {mname!r} in {tname}')
                if not _valid_web_tok_val(ttype, mval):
                    raise ValueError(f'Invalid web_tokens mode value in {tname}[{mname}]')


def _validate_element_text(e):
    if e.get('kind') in ('text', 'component') and e.get('text') is not None:
        text = e.get('text')
        if not isinstance(text, dict) or set(text) - {
            'characters',
            'fontFamily',
            'fontSize',
            'fontWeight',
            'lineHeight',
            'letterSpacing',
            'breakBefore',
            'textAlign',
            'textAlignHorizontal',
            'color',
            'linearGradient',
            'paintApproximation',
            'italic',
            'textDecoration',
        }:
            raise ValueError('Unsupported observed text fields')
        if e.get('kind') == 'text' and not isinstance(text.get('characters'), str):
            raise ValueError('Text characters required')
        if 'breakBefore' in text and (e.get('kind') != 'text'
                or text['breakBefore'] not in ('space', 'none', 'hard')):
            raise ValueError('Invalid captured text break')
        if text.get('italic', True) is not True or text.get('textDecoration', 'underline') not in ('underline', 'line-through'):
            raise ValueError('Unsupported text slant or line')
        for key in ('fontSize', 'fontWeight', 'lineHeight', 'letterSpacing'):
            if key in text and (
                type(text[key]) not in (int, float)
                and not (key == 'fontWeight' and isinstance(text[key], str) and text[key].isdigit())
                or not math.isfinite(float(text[key]))
            ):
                raise ValueError(f'Finite text {key} required')
        if 'color' in text and text['color'] is not None and not COLORS.fullmatch(text['color']):
            raise ValueError('Text color must be a literal hex color')
        if 'paintApproximation' in text and text['paintApproximation'] != 'first-gradient-stop':
            raise ValueError('Unsupported text paint approximation')
        gradient = text.get('linearGradient')
        if gradient is not None and ('color' in text or 'paintApproximation' in text):
            raise ValueError('Text gradient paint cannot mix with solid text paint')
        if text.get('paintApproximation') and not isinstance(text.get('color'), str):
            raise ValueError('Text paint approximation needs a visible representative color')
        if gradient is not None:
            if (not isinstance(gradient, dict) or set(gradient) != {'angle', 'stops'}
                or type(gradient['angle']) not in (int, float) or not math.isfinite(gradient['angle'])
                or not isinstance(gradient['stops'], list) or not 2 <= len(gradient['stops']) <= 16):
                raise ValueError('Text linear gradient needs a finite angle and two to sixteen stops')
            _validate_gradient_stops(gradient['stops'], 'Text linear gradient')


def _validate_element_media(e, require_embedded):
    scale = e.get('tileScale')
    tiled = e['kind'] == 'image' and e.get('objectFit') == 'tile' and type(scale) in (int, float) and 0 < scale <= 100
    if e['kind'] in ('image', 'video') and not tiled and (scale is not None or e.get('objectFit', 'cover') not in ('cover', 'contain')):
        raise ValueError('Image objectFit must be cover or contain, or tile with a scale')
    if e['kind'] == 'vector':
        validate_svg(e.get('svg'))
    if e['kind'] == 'image':
        asset = e.get('asset')
        if (
            not isinstance(asset, dict)
            or set(asset) != {'path', 'sha256', 'mimeType'}
            or asset['mimeType'] not in ('image/png', 'image/jpeg', 'image/webp')
            or not local_endpoint.SHA256_RE.fullmatch(str(asset['sha256']))
            or not isinstance(asset['path'], str)
            or any(char in asset['path'] for char in ':\\\0\n\r')
            or Path(asset['path']).is_absolute()
            or '..' in Path(asset['path']).parts
            or not Path(asset['path']).parts
        ):
            raise ValueError('Image needs a hash-pinned local raster asset')
        if require_embedded:
            raise ValueError(
                'Raster bytes are loaded from pinned local paths during native preparation'
            )
    if e['kind'] == 'video':
        def media_ref(value, mime_types):
            return (isinstance(value, dict) and set(value) == {'path', 'sha256', 'mimeType'}
                and value['mimeType'] in mime_types and local_endpoint.SHA256_RE.fullmatch(str(value['sha256']))
                and isinstance(value['path'], str) and not Path(value['path']).is_absolute()
                and '..' not in Path(value['path']).parts and bool(Path(value['path']).parts)
                and not any(char in value['path'] for char in ':\\\0\n\r'))
        if not media_ref(e.get('asset'), {'video/mp4', 'video/webm'}) or not media_ref(e.get('fallbackAsset'), {'image/png', 'image/jpeg', 'image/webp'}):
            raise ValueError('Video needs hash-pinned MP4/WebM bytes and a supported raster fallback')


def _radial_geometry(gradient):
    """The center lies inside the box, or both radii say how far the colors reach."""
    radii = [gradient[key] for key in ('radiusX', 'radiusY') if key in gradient]
    low, high = (-100, 100) if radii else (0, 1)
    values = [gradient.get('centerX'), gradient.get('centerY'), *radii]
    return (len(radii) in (0, 2) and all(type(value) in (int, float) and math.isfinite(value) for value in values)
            and all(low <= value <= high for value in values[:2]) and all(0 < value <= 100 for value in radii))


def _validate_element_paint(e):
    paint = e.get('paint', {})
    if not isinstance(paint, dict) or set(paint) - {
        'background',
        'color',
        'borderColor',
        'borderWidth',
        'borderRadius',
        'cornerRadii',
        'opacity',
        'radialGradient',
        'linearGradient',
        'effects',
        'alphaMask',
        'alphaMasks',
        'alphaMaskComposite',
        'cssFilter',
        'svgSilhouetteColor',
        'borderSides',
        'borderSideColors',
        'blendMode',
    }:
        raise ValueError('Unsupported paint fields')
    if 'blendMode' in paint and paint['blendMode'] not in BLEND_MODES:
        raise ValueError('Unsupported blend mode')
    turn = e.get('turn')
    if 'turn' in e and (
        e.get('kind') != 'image' or not isinstance(turn, list) or len(turn) != 4
        or any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 100 for v in turn)
    ):
        raise ValueError('A turned image needs four bounded numbers')
    # Present keys must hold values, matching the native bridge (null is not absent).
    sides = paint.get('borderSides')
    if 'borderSides' in paint and (
        not isinstance(sides, dict) or set(sides) != {'top', 'right', 'bottom', 'left'}
        or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 128 for v in sides.values())
        or not any(sides.values()) or 'borderWidth' in paint or not paint.get('borderColor')
    ):
        raise ValueError('Directional borders need four bounded side widths and one border color')
    side_colors = paint.get('borderSideColors')
    if 'borderSideColors' in paint and (
        sides is None or not isinstance(side_colors, dict) or set(side_colors) != set(sides)
        or any((side_colors[k] is None) != (sides[k] == 0) for k in sides)
        or any(v is not None and (not isinstance(v, str) or not COLORS.fullmatch(v)) for v in side_colors.values())
    ):
        raise ValueError('Directional border colors need one literal color per painted side')
    for key in ('background', 'color', 'borderColor'):
        if paint.get(key) is not None and not COLORS.fullmatch(paint[key]):
            raise ValueError('Paint must use literal hex colors')
    bounds = {'borderWidth': 128, 'borderRadius': 1_000_000_000, 'opacity': 1}
    for key, maximum in bounds.items():
        if key in paint and (
            type(paint[key]) not in (int, float)
            or not math.isfinite(paint[key])
            or paint[key] < 0
            or paint[key] > maximum
        ):
            raise ValueError(f'Finite bounded {key} required')
    corners = paint.get('cornerRadii')
    if 'cornerRadii' in paint and (
        not isinstance(corners, list) or len(corners) != 4 or 'borderRadius' in paint
        or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= WL['maxDimension'] for v in corners)
    ):
        raise ValueError('Four bounded corner radii required')
    css_filter = paint.get('cssFilter')
    if css_filter is not None:
        names = {'brightness', 'contrast', 'saturate', 'grayscale', 'sepia', 'invert', 'opacity', 'hue-rotate'}
        if e.get('kind') not in {'image', 'vector'} or not isinstance(css_filter, list) or not 1 <= len(css_filter) <= 16:
            raise ValueError('Bounded CSS color filter chain required on media')
        for operation in css_filter:
            if not isinstance(operation, dict) or set(operation) != {'name', 'value'} or operation.get('name') not in names:
                raise ValueError('CSS color filters need a known operation and numeric value')
            value = operation.get('value')
            if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > WL['maxNumericValue']:
                raise ValueError('CSS color filter value must be finite and bounded')
            if operation['name'] in {'grayscale', 'sepia', 'invert', 'opacity'} and not 0 <= value <= 1:
                raise ValueError('CSS amount filter must be between zero and one')
            if operation['name'] in {'brightness', 'contrast', 'saturate'} and value < 0:
                raise ValueError('CSS color filter amount cannot be negative')
    silhouette = paint.get('svgSilhouetteColor')
    if silhouette is not None and (
        e.get('kind') != 'vector' or css_filter is None or not color_values.HEX_COLOR_OPAQUE_RE.fullmatch(str(silhouette))
        or not any(item['name'] == 'brightness' and item['value'] == 0 for item in css_filter)
        or any(item['name'] == 'opacity' for item in css_filter)
    ):
        raise ValueError('SVG silhouette color requires a brightness-zero vector filter')
    gradient = paint.get('radialGradient')
    if gradient is not None:
        if (
            not isinstance(gradient, dict)
            or set(gradient) - {'radiusX', 'radiusY'} != {'centerX', 'centerY', 'stops'}
            or not _radial_geometry(gradient)
            or not isinstance(gradient['stops'], list)
            or not 2 <= len(gradient['stops']) <= 16
        ):
            raise ValueError('Radial gradient requires normalized center and two to sixteen stops')
        _validate_gradient_stops(gradient['stops'], 'Radial gradient')
    linear = paint.get('linearGradient')
    if linear is not None:
        if (
            not isinstance(linear, dict) or set(linear) != {'angle', 'stops'} or gradient is not None
            or type(linear['angle']) not in (int, float) or not math.isfinite(linear['angle']) or not 0 <= linear['angle'] <= 360
            or not isinstance(linear['stops'], list) or not 2 <= len(linear['stops']) <= 16
        ):
            raise ValueError('Linear gradient requires an angle and two to sixteen stops')
        _validate_gradient_stops(linear['stops'], 'Linear gradient')
    effects = paint.get('effects', [])
    if not isinstance(effects, list) or len(effects) > 8:
        raise ValueError('At most eight bounded native effects are supported')
    for effect in effects:
        if not isinstance(effect, dict) or effect.get('type') not in {'DROP_SHADOW', 'INNER_SHADOW', 'LAYER_BLUR', 'BACKGROUND_BLUR'}:
            raise ValueError('Unsupported native effect')
        if effect['type'] in {'LAYER_BLUR', 'BACKGROUND_BLUR'}:
            if set(effect) != {'type', 'radius'} or type(effect['radius']) not in (int, float) or not math.isfinite(effect['radius']) or not 0 <= effect['radius'] <= 100:
                raise ValueError('Blur effect radius must be between 0 and 100')
        elif (
            set(effect) != {'type', 'x', 'y', 'blur', 'spread', 'color'}
            or any(type(effect[k]) not in (int, float) or not math.isfinite(effect[k]) or abs(effect[k]) > WL['maxEffectOffset'] for k in ('x', 'y', 'blur', 'spread'))
            or effect['blur'] < 0 or not isinstance(effect['color'], str) or not COLORS.fullmatch(effect['color'])
        ):
            raise ValueError('Shadow needs bounded geometry and a literal color')
    mask = paint.get('alphaMask')
    if mask is not None:
        if (not isinstance(mask, dict) or set(mask) != {'angle', 'stops'}
            or mask['angle'] not in {90, 180}
            or not isinstance(mask['stops'], list) or not 2 <= len(mask['stops']) <= 16):
            raise ValueError('Linear alpha mask needs an angle of 90 or 180 and two to sixteen stops')
        _validate_gradient_stops(mask['stops'], 'Linear alpha mask')
    mask_layers = paint.get('alphaMasks')
    if mask_layers is not None:
        if paint.get('alphaMaskComposite') != 'intersect' or mask is not None or not isinstance(mask_layers, list) or not 1 <= len(mask_layers) <= 8:
            raise ValueError('Intersecting CSS alpha masks require one to eight mask layers')
        for layer in mask_layers:
            if not isinstance(layer, dict) or layer.get('kind') not in {'linear', 'radial'}:
                raise ValueError('CSS alpha mask needs a supported linear or radial layer')
            keys = {'kind', 'stops', 'angle'} if layer['kind'] == 'linear' else {'kind', 'stops', 'centerX', 'centerY'}
            if set(layer) - ({'radiusX', 'radiusY'} if layer['kind'] == 'radial' else set()) != keys or not isinstance(layer['stops'], list) or not 2 <= len(layer['stops']) <= 16:
                raise ValueError('CSS alpha mask needs bounded gradient stops and geometry')
            if layer['kind'] == 'linear' and layer['angle'] not in {90, 180}:
                raise ValueError('Linear alpha mask angle must be 90 or 180 degrees')
            if layer['kind'] == 'radial' and not _radial_geometry(layer):
                raise ValueError('Radial alpha mask center must be normalized')
            _validate_gradient_stops(layer['stops'], 'CSS alpha mask')
    elif 'alphaMaskComposite' in paint:
        raise ValueError('CSS alpha mask composite requires mask layers')


def validate_graph(graph, require_embedded=False):
    errors, _ = validate_canonical_graph(graph)
    if errors:
        raise ValueError('Invalid canonical graph: ' + '; '.join(errors[:3]))
    if (
        not isinstance(graph, dict)
        or set(graph) - {
            'version', 'id', 'title', 'nodes', 'edges', 'carousel', 'tabs', 'disclosure',
            'web_tokens', 'web_token_modes', 'auto_layout_grids', 'component_library_section',
            'specification_locale', 'annotation_authority',
        }
        or not {'version', 'id', 'title', 'nodes', 'edges'} <= graph.keys()
        or graph.get('version') != 1
        or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,79}', str(graph.get('id', '')))
        or not isinstance(graph.get('title'), str)
        or not graph['title'].strip()
        or len(graph['title']) > 160
    ):
        raise ValueError('Versioned web design graph with stable id required')
    nodes = graph['nodes']
    edges = graph['edges']
    if (
        not isinstance(nodes, list)
        or not isinstance(edges, list)
        or not 1 <= len(nodes) <= WL['maxGraphNodes']
        or len(edges) > WL['maxGraphEdges']
    ):
        raise ValueError('Bounded canonical graph nodes and edges required')
    node_ids = set()
    for node in nodes:
        if (
            not isinstance(node, dict)
            or not isinstance(node.get('id'), str)
            or not node['id']
            or len(node['id']) > 160
            or not isinstance(node.get('type'), str)
            or not node['type']
            or not isinstance(node.get('title'), str)
            or not node['title'].strip()
        ):
            raise ValueError('Canonical graph nodes need stable ID, type and title')
        node_ids.add(node['id'])
    for edge in edges:
        if (
            not isinstance(edge, dict)
            or set(edge) != {'from', 'to', 'type'}
            or edge.get('from') not in node_ids
            or edge.get('to') not in node_ids
            or not isinstance(edge.get('type'), str)
            or not edge['type'].strip()
            or len(edge['type']) > 120
        ):
            raise ValueError('Canonical graph edges must connect declared node IDs')
    carousel = graph.get('carousel')
    for flag in ('auto_layout_grids', 'component_library_section'):
        if flag in graph and not isinstance(graph[flag], bool):
            raise ValueError(f'{flag} must be boolean')
    if 'specification_locale' in graph and graph['specification_locale'] not in _ALLOWED_SPEC_LOCALES:
        raise ValueError('specification_locale must be ko, en or ja')
    if 'annotation_authority' in graph:
        auth = graph['annotation_authority']
        if not ((isinstance(auth, str) and auth.strip()) or isinstance(auth, dict)):
            raise ValueError('annotation_authority must be a non-empty string or object')
    web_token_modes = graph.get('web_token_modes')
    _validate_web_tokens(graph, web_token_modes)
    screens = [
        node for node in nodes if node.get('type') == 'screen' and node.get('id', '').startswith('WEB-')
    ]
    if not 1 <= len(screens) <= 256:
        raise ValueError('Source graph requires one to 256 WEB screen nodes')
    for screen in screens:
        if set(screen) - ({'id', 'type', 'title', 'detail', 'status', 'layout', 'elements', 'coverage', 'annotation', 'annotation_authority'} | SEMANTIC_FIELDS):
            raise ValueError('Unsupported WEB screen fields')
        for field in SEMANTIC_FIELDS:
            if field in screen and (not isinstance(screen[field], str) or not screen[field].strip() or len(screen[field]) > _MAX_SEMANTIC_FIELD_CHARS):
                raise ValueError(f'Invalid WEB screen semantic field: {field}')
        if 'annotation' in screen and not isinstance(screen['annotation'], dict):
            raise ValueError('WEB screen annotation must be an object')
        if 'annotation_authority' in screen:
            auth = screen['annotation_authority']
            if not ((isinstance(auth, str) and auth.strip()) or isinstance(auth, dict)):
                raise ValueError('WEB screen annotation_authority must be a non-empty string or object')
        layout = screen.get('layout')
        elements = screen.get('elements')
        if (
            not isinstance(layout, dict)
            or set(layout) - {'width', 'height', 'background', 'layoutGrids', 'explicit_mode'}
            or any(
                type(layout.get(k)) not in (int, float)
                or not math.isfinite(layout[k])
                or layout[k] <= 0
                or layout[k] > WL['maxDimension']
                for k in ('width', 'height')
            )
        ):
            raise ValueError('Finite bounded actual viewport dimensions required')
        if 'layoutGrids' in layout:
            _validate_web_layout_grids(layout['layoutGrids'])
        if 'explicit_mode' in layout:
            exp_mode = layout['explicit_mode']
            if not isinstance(exp_mode, str) or not exp_mode.strip() or (web_token_modes is not None and exp_mode not in web_token_modes):
                raise ValueError('Invalid WEB screen layout explicit_mode')
        if layout.get('background') is not None and not COLORS.fullmatch(layout['background']):
            raise ValueError('Hex screen background required')
        if not isinstance(elements, list) or len(elements) > WL['maxElements']:
            raise ValueError('Bounded flat screen element list required')
        element_ids = set()
        for e in elements:
            if (
                not isinstance(e, dict)
                or e.get('kind') not in KINDS
                or not isinstance(e.get('id'), str)
                or not e['id']
                or len(e['id']) > 120
            ):
                raise ValueError('Stable typed element id required')
            if e['id'] in element_ids:
                raise ValueError('Duplicate screen element ID')
            element_ids.add(e['id'])
            if 'name' in e and (not isinstance(e['name'], str) or len(e['name']) > 100):
                raise ValueError('Layer name must be a bounded string')
            if 'componentKey' in e:
                key = e['componentKey']
                valid_component = e['kind'] == 'component' and isinstance(key, str) and 0 < len(key) <= 160
                valid_image = e['kind'] == 'image' and isinstance(key, str) and re.fullmatch(
                    r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', key
                )
                if not (valid_component or valid_image):
                    raise ValueError('Image and component family keys must be bounded stable strings')
            if 'clipsContent' in e and (e['kind'] != 'frame' or type(e['clipsContent']) is not bool):
                raise ValueError('Only frames can clip their children')
            if 'path' in e and (
                not isinstance(e['path'], list)
                or len(e['path']) > 64
                or any(not isinstance(part, str) or not part or len(part) > 120 for part in e['path'])
            ):
                raise ValueError('Bounded ancestor path required')
            _validate_element_text(e)
            _box(e.get('box'))
            _validate_layout_hints(e)
            label_box = e.get('props', {}).get('labelBox') if isinstance(e.get('props', {}), dict) else None
            if label_box is not None:
                _box(label_box)
                if (
                    e.get('kind') != 'component'
                    or label_box['x'] < 0
                    or label_box['y'] < 0
                    or label_box['x'] + label_box['width'] > e['box']['width'] + 1
                    or label_box['y'] + label_box['height'] > e['box']['height'] + 1
                ):
                    raise ValueError('Component labelBox must fit its observed component bounds')
            if e['kind'] == 'text' and (
                not isinstance(e.get('text'), dict)
                or not isinstance(e['text'].get('characters'), str)
                or len(e['text']['characters']) > WL['maxTextCharacters']
            ):
                raise ValueError('Bounded text characters required')
            _validate_element_media(e, require_embedded)
            _validate_element_paint(e)
        if 'coverage' in screen:
            validate_coverage(screen['coverage'], layout, element_ids)
        frame_ids = {element['id'] for element in elements if element['kind'] == 'frame'}
        for element in elements:
            path = element.get('path', [])
            if any(frame_id not in frame_ids for frame_id in path) or element['id'] in path:
                raise ValueError('Element path must name existing ancestor frame IDs')
    if sum(graph.get(k) is not None for k in ('carousel', 'tabs', 'disclosure')) > 1:
        raise ValueError('A canonical web graph owns at most one observed interaction')
    if carousel is not None:
        validate_carousel(carousel, screens)
    if graph.get('tabs') is not None:
        validate_tabs(graph['tabs'], screens)
    if 'disclosure' in graph:
        validate_disclosure(graph['disclosure'], screens)
    validate_image_component_families(screens)
    return screens


def validate_coverage(coverage, layout, element_ids):
    """Requested and applied capture range, with the reasons a range is partial."""
    keys = {'requestedExtent', 'extent', 'width', 'height', 'documentHeight', 'complete', 'reasons', 'lastText'}
    if (not isinstance(coverage, dict) or not keys <= coverage.keys() or set(coverage) - keys - {'omissions'}
            or coverage['requestedExtent'] not in ('viewport', 'document') or coverage['extent'] not in ('viewport', 'document')
            or type(coverage['complete']) is not bool
            or any(type(coverage[k]) not in (int, float) or not math.isfinite(coverage[k]) or coverage[k] < 0
                   for k in ('width', 'height', 'documentHeight'))
            or coverage['height'] != layout['height']
            or not isinstance(coverage['reasons'], list) or len(coverage['reasons']) > 16
            or any(not isinstance(r, str) or not r or len(r) > 160 for r in coverage['reasons'])
            or coverage['complete'] != (not coverage['reasons'])):
        raise ValueError('Capture coverage needs the applied extent, height and the reasons it is partial')
    last = coverage['lastText']
    if last is not None and (not isinstance(last, dict) or set(last) != {'elementId', 'bottom'}
                             or last['elementId'] not in element_ids
                             or type(last['bottom']) not in (int, float) or not math.isfinite(last['bottom'])):
        raise ValueError('Coverage last text must name a captured element')
    omissions = coverage.get('omissions', [])
    if (not isinstance(omissions, list) or len(omissions) > 64
            or any(not isinstance(row, dict) or set(row) != {'elementId', 'reason'}
                   or not isinstance(row['elementId'], str) or not isinstance(row['reason'], str)
                   or not 0 < len(row['reason']) <= 160 for row in omissions)):
        raise ValueError('Coverage omissions need an element ID and a bounded reason')


def image_component_signature(screen, element):
    by_id = {candidate['id']: candidate for candidate in screen['elements']}
    ancestors = []
    for frame_id in element.get('path', []):
        frame = by_id[frame_id]
        ancestors.append({
            'box': frame['box'],
            'clipsContent': frame.get('clipsContent', False),
            'paint': frame.get('paint', {}),
        })
    visible = {
        'asset': {'sha256': element['asset']['sha256'], 'mimeType': element['asset']['mimeType']},
        'objectFit': element.get('objectFit', 'cover'),
        'size': {'width': element['box']['width'], 'height': element['box']['height']},
        'paint': element.get('paint', {}),
        'ancestors': ancestors,
    }
    return json.dumps(visible, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))


def validate_image_component_families(screens):
    families = {}
    for screen in screens:
        for element in screen['elements']:
            key = element.get('componentKey')
            if element['kind'] == 'image' and key:
                families.setdefault(key, []).append((screen['id'], image_component_signature(screen, element)))
    for key, occurrences in families.items():
        screen_ids = [screen_id for screen_id, _ in occurrences]
        signatures = {signature for _, signature in occurrences}
        if len(occurrences) < 2 or len(set(screen_ids)) != len(screen_ids) or len(signatures) != 1:
            raise ValueError(f'Image component family {key} must repeat once per screen with identical appearance')


def derive_repeated_carousel_images(graph):
    """Assign component identity only to identical image occurrences in every carousel state."""
    carousel = graph.get('carousel')
    screens = {node['id']: node for node in graph['nodes'] if node.get('type') == 'screen'}
    selected = [screens[state['screenId']] for state in carousel['states']]
    grouped = []
    for screen in selected:
        per_signature = {}
        for element in screen['elements']:
            if element['kind'] == 'image':
                signature = image_component_signature(screen, element)
                per_signature.setdefault(signature, []).append(element)
        grouped.append(per_signature)
    common = set.intersection(*(set(groups) for groups in grouped)) if grouped else set()
    assigned = 0
    for signature in sorted(common):
        elements = [groups[signature][0] for groups in grouped if len(groups[signature]) == 1]
        if len(elements) != len(selected) or any('componentKey' in element for element in elements):
            continue
        identity = json.dumps({
            'graphId': graph['id'],
            'frameKey': carousel['frameKey'],
            'signature': signature,
        }, sort_keys=True, separators=(',', ':'))
        key = 'carousel-image-' + hashlib.sha256(identity.encode('utf-8')).hexdigest()[:32]
        for element in elements:
            element['componentKey'] = key
        assigned += 1
    return assigned


def validate_capture_source(source, label):
    if (not isinstance(source, dict) or set(source) != {'url', 'title', 'browser', 'viewport', 'dpr', 'capturedAt'}
            or not isinstance(source['url'], str) or not re.fullmatch(r'https?://[^\s]{1,500}', source['url'])
            or not isinstance(source['title'], str) or not source['title'].strip() or len(source['title']) > 160
            or not isinstance(source['browser'], str) or not source['browser'].strip() or len(source['browser']) > 120
            or not isinstance(source['viewport'], dict) or set(source['viewport']) != {'width', 'height'}
            or any(type(source['viewport'][key]) is not int or not 1 <= source['viewport'][key] <= WL['maxDimension'] for key in ('width', 'height'))
            or type(source['dpr']) not in (int, float) or not math.isfinite(source['dpr']) or not 0.1 <= source['dpr'] <= 8
            or not isinstance(source['capturedAt'], str) or len(source['capturedAt']) > 64):
        raise ValueError(label + ' source must pin its page, browser, viewport, DPR, and capture time')


def _evidence_pin(value):
    return (isinstance(value, dict) and set(value) == {'path', 'sha256'}
            and isinstance(value['path'], str) and value['path'] and len(value['path']) <= 500
            and local_endpoint.SHA256_RE.fullmatch(str(value['sha256'])) is not None)


TAB_KEY = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}')


def validate_tabs(tabs, screens):
    """Validate click-selected panel states. Only observed browser transitions are allowed."""
    key = lambda value: isinstance(value, str) and TAB_KEY.fullmatch(value) is not None
    if (not isinstance(tabs, dict)
            or set(tabs) != {'frameKey', 'source', 'states', 'initialState', 'transitions'}
            or not key(tabs['frameKey'])):
        raise ValueError('Tabs need a stable frame key and an observed state contract')
    validate_capture_source(tabs['source'], 'Tabs')
    states = tabs['states']
    if not isinstance(states, list) or not 2 <= len(states) <= 16:
        raise ValueError('Tabs require two to sixteen observed panel states')
    by_screen = {screen['id']: screen for screen in screens}
    state_screens, contents = {}, set()
    for index, state in enumerate(states):
        if (not isinstance(state, dict) or set(state) != {'id', 'screenId', 'index', 'label', 'contentSha256', 'capture'}
                or not key(state['id'])
                or state['id'] in state_screens or type(state['index']) is not int or state['index'] != index
                or state['screenId'] not in by_screen or state['screenId'] in state_screens.values()
                or not isinstance(state['label'], str) or not state['label'].strip() or len(state['label']) > 160
                or not re.fullmatch(r'[a-f0-9]{64}', str(state['contentSha256'])) or state['contentSha256'] in contents
                or not _evidence_pin(state['capture'])):
            raise ValueError('Tab states need unique screens, panel content hashes, labels, and screenshot pins')
        state_screens[state['id']] = state['screenId']
        contents.add(state['contentSha256'])
    if tabs['initialState'] not in state_screens:
        raise ValueError('Tabs must name their observed initial state')
    transitions = tabs['transitions']
    if not isinstance(transitions, list) or not 1 <= len(transitions) <= 80:
        raise ValueError('Tabs need a bounded list of observed transitions')
    ids, sources, reached = set(), set(), {tabs['initialState']}
    targets = json.loads(Path(__file__).with_name('web-interaction-contract.json').read_bytes())['tabs']
    for edge in transitions:
        if (not isinstance(edge, dict)
                or set(edge) != {'id', 'from', 'to', 'trigger', 'controlElementId', 'observed', 'evidence'}
                or not key(edge['id']) or edge['id'] in ids
                or edge['from'] not in state_screens or edge['to'] not in state_screens or edge['from'] == edge['to']
                or edge['trigger'] != 'click' or edge['observed'] is not True or not _evidence_pin(edge['evidence'])
                or not isinstance(edge['controlElementId'], str)):
            raise ValueError('Tab transitions must be observed clicks between two different states with screenshot evidence')
        control = (edge['from'], edge['controlElementId'])
        if control in sources:
            raise ValueError('A tab control can lead to only one observed destination')
        source_screen = by_screen[state_screens[edge['from']]]
        layout = source_screen['layout']
        if not any(element['id'] == edge['controlElementId']
                   and (element['kind'] in targets['elementKinds'] or (element['kind'] == 'component' and element.get('componentKey') in targets['componentKeys']))
                   and element['box']['x'] >= 0 and element['box']['y'] >= 0
                   and element['box']['width'] > 0 and element['box']['height'] > 0
                   and element['box']['x'] + element['box']['width'] <= layout['width'] + 1
                   and element['box']['y'] + element['box']['height'] <= layout['height'] + 1
                   for element in source_screen['elements']):
            raise ValueError('Tab transitions must start at a captured frame inside the source state screen')
        ids.add(edge['id'])
        sources.add(control)
        reached.add(edge['to'])
    if reached != set(state_screens):
        raise ValueError('Every tab state must be the initial state or an observed destination')
    for state in states:
        screen = by_screen[state['screenId']]
        layout = screen['layout']
        viewport = tabs['source']['viewport']
        # A whole-document state keeps its own measured height; a viewport state matches the browser.
        document = screen.get('coverage', {}).get('extent') == 'document'
        if ((layout['height'] < viewport['height'] if document else layout['height'] != viewport['height'])
                or not 0 <= viewport['width'] - layout['width'] <= 24):
            raise ValueError('Captured tab screens must match the browser viewport, allowing only a scrollbar gutter')
    return tabs


def validate_disclosure(disclosure, screens):
    """Validate single-collapsible disclosure states and observed open, close, and switch clicks."""
    key = lambda value: isinstance(value, str) and TAB_KEY.fullmatch(value) is not None
    if (not isinstance(disclosure, dict)
            or set(disclosure) != {'frameKey', 'mode', 'items', 'source', 'states', 'initialState', 'transitions'}
            or not key(disclosure['frameKey'])
            or disclosure['mode'] != 'single-collapsible'):
        raise ValueError('Disclosure needs a stable frame key, single-collapsible mode, and an observed state contract')
    items = disclosure['items']
    if (not isinstance(items, list) or not 2 <= len(items) <= 16
            or any(not isinstance(item, str) or not item.strip() or len(item) > 160 for item in items)
            or len(set(items)) != len(items)):
        raise ValueError('Disclosure requires two to sixteen unique bounded item labels')
    items_set = set(items)
    validate_capture_source(disclosure['source'], 'Disclosure')
    states = disclosure['states']
    if not isinstance(states, list) or not 2 <= len(states) <= 16:
        raise ValueError('Disclosure requires two to sixteen observed states')
    by_screen = {screen['id']: screen for screen in screens}
    state_screens, states_by_id, contents, expanded_items = {}, {}, set(), set()
    for index, state in enumerate(states):
        if (not isinstance(state, dict)
                or set(state) != {'id', 'screenId', 'index', 'label', 'expandedItem', 'answerSha256', 'contentSha256', 'capture'}
                or not key(state['id']) or state['id'] in state_screens
                or type(state['index']) is not int or state['index'] != index
                or not isinstance(state['screenId'], str)
                or state['screenId'] not in by_screen or state['screenId'] in state_screens.values()
                or not isinstance(state['label'], str) or not state['label'].strip() or len(state['label']) > 160
                or not isinstance(state['contentSha256'], str)
                or not re.fullmatch(r'[a-f0-9]{64}', state['contentSha256']) or state['contentSha256'] in contents
                or not _evidence_pin(state['capture'])):
            raise ValueError('Disclosure states need unique screens, content hashes, labels, and screenshot pins')
        expanded = state['expandedItem']
        answer_sha = state['answerSha256']
        if expanded is None:
            if answer_sha is not None:
                raise ValueError('Closed disclosure state cannot carry an expanded answer hash')
        elif (not isinstance(expanded, str) or expanded not in items_set
              or state['label'] != expanded
              or not isinstance(answer_sha, str) or not re.fullmatch(r'[a-f0-9]{64}', answer_sha)):
            raise ValueError('Expanded disclosure state must match a declared item label and pin its answer hash')
        if expanded in expanded_items:
            raise ValueError('Single-collapsible disclosure states cannot repeat an expanded item or closed state')
        state_screens[state['id']] = state['screenId']
        states_by_id[state['id']] = state
        contents.add(state['contentSha256'])
        expanded_items.add(expanded)
    if not isinstance(disclosure['initialState'], str) or disclosure['initialState'] not in state_screens:
        raise ValueError('Disclosure must name its observed initial state')
    transitions = disclosure['transitions']
    if not isinstance(transitions, list) or not 1 <= len(transitions) <= 80:
        raise ValueError('Disclosure needs a bounded list of observed transitions')
    ids, controls, item_clicks = set(), set(), set()
    outgoing = {state_id: [] for state_id in state_screens}
    for edge in transitions:
        if (not isinstance(edge, dict)
                or set(edge) != {'id', 'from', 'to', 'trigger', 'action', 'itemLabel', 'autoClosedItem', 'controlElementId', 'observed', 'evidence'}
                or not key(edge['id']) or edge['id'] in ids
                or not isinstance(edge['from'], str) or not isinstance(edge['to'], str)
                or edge['from'] not in state_screens or edge['to'] not in state_screens or edge['from'] == edge['to']
                or edge['trigger'] != 'click' or edge['observed'] is not True or not _evidence_pin(edge['evidence'])
                or not isinstance(edge['itemLabel'], str) or edge['itemLabel'] not in items_set
                or not isinstance(edge['controlElementId'], str) or not edge['controlElementId']):
            raise ValueError('Disclosure transitions must be observed clicks between two different states with screenshot evidence')
        src_exp = states_by_id[edge['from']]['expandedItem']
        dst_exp = states_by_id[edge['to']]['expandedItem']
        action = edge['action']
        item_label = edge['itemLabel']
        auto_closed = edge['autoClosedItem']
        valid_action = (
            (action == 'open' and src_exp is None and dst_exp == item_label and auto_closed is None)
            or (action == 'close' and src_exp == item_label and dst_exp is None and auto_closed is None)
            or (action == 'switch' and src_exp is not None and src_exp != item_label
                and dst_exp == item_label and isinstance(auto_closed, str) and auto_closed == src_exp)
        )
        if not valid_action:
            raise ValueError('Disclosure transition action and autoClosedItem must match source and destination expanded items')
        control = (edge['from'], edge['controlElementId'])
        item_click = (edge['from'], item_label)
        if control in controls or item_click in item_clicks:
            raise ValueError('Each disclosure state can have at most one observed transition per trigger control and item')
        source_screen = by_screen[state_screens[edge['from']]]
        layout = source_screen['layout']
        if not any(element['id'] == edge['controlElementId'] and element['kind'] == 'frame'
                   and element['box']['x'] >= 0 and element['box']['y'] >= 0
                   and element['box']['width'] > 0 and element['box']['height'] > 0
                   and element['box']['x'] + element['box']['width'] <= layout['width'] + 1
                   and element['box']['y'] + element['box']['height'] <= layout['height'] + 1
                   for element in source_screen['elements']):
            raise ValueError('Disclosure transitions must start at a captured frame inside the source state screen')
        ids.add(edge['id'])
        controls.add(control)
        item_clicks.add(item_click)
        outgoing[edge['from']].append(edge['to'])
    reached = {disclosure['initialState']}
    queue = [disclosure['initialState']]
    while queue:
        current = queue.pop()
        for nxt in outgoing[current]:
            if nxt not in reached:
                reached.add(nxt)
                queue.append(nxt)
    if reached != set(state_screens):
        raise ValueError('Every disclosure state must be reachable from the observed initial state')
    for state in states:
        layout = by_screen[state['screenId']]['layout']
        viewport = disclosure['source']['viewport']
        if layout['height'] != viewport['height'] or not 0 <= viewport['width'] - layout['width'] <= 24:
            raise ValueError('Captured disclosure screens must match the browser viewport, allowing only a scrollbar gutter')
    return disclosure


def validate_carousel(carousel, screens):
    """Validate a finite, ordered carousel and its explicit deterministic edges."""
    required = {'frameKey', 'states', 'initialState', 'autoplay', 'wrap', 'transitions', 'source'}
    optional = {'controls', 'label'}
    if (not isinstance(carousel, dict) or not required <= carousel.keys()
            or carousel.keys() - required - optional
            or not isinstance(carousel['frameKey'], str)
            or not TAB_KEY.fullmatch(carousel['frameKey'])):
        raise ValueError('carousel.frameKey requires [A-Za-z0-9][A-Za-z0-9_.:-]{0,119}, put translated text in label')
    if 'label' in carousel and (not isinstance(carousel['label'], str) or not 1 <= len(carousel['label'].strip()) <= 120):
        raise ValueError('carousel.label requires 1 to 120 visible characters')
    validate_capture_source(carousel['source'], 'Carousel')
    states = carousel['states']
    if not isinstance(states, list) or not 2 <= len(states) <= 16:
        raise ValueError('Carousel requires two to sixteen ordered states')
    state_ids, screen_ids = set(), set()
    for index, state in enumerate(states):
        if (not isinstance(state, dict) or set(state) != {'id', 'screenId', 'index', 'railBounds', 'capture'}
                or not isinstance(state['id'], str) or not TAB_KEY.fullmatch(state['id'])
                or not isinstance(state['screenId'], str) or not re.fullmatch(r'WEB-[A-Za-z0-9_.:-]{1,120}', state['screenId'])
                or type(state['index']) is not int or state['index'] != index
                or state['id'] in state_ids or state['screenId'] in screen_ids):
            raise ValueError('Carousel states need unique IDs, screens, and consecutive ordered indices')
        _box(state['railBounds'])
        state_ids.add(state['id'])
        screen_ids.add(state['screenId'])
    wrap = carousel['wrap']
    if (not isinstance(carousel['initialState'], str) or carousel['initialState'] not in state_ids
            or not isinstance(wrap, dict) or set(wrap) != {'manual', 'autoplay'}
            or any(type(value) is not bool for value in wrap.values())):
        raise ValueError('Carousel initial state and trigger-specific wrap settings must be declared')
    autoplay = carousel['autoplay']
    if (not isinstance(autoplay, dict) or set(autoplay) != {'enabled', 'intervalMs'}
            or type(autoplay['enabled']) is not bool or type(autoplay['intervalMs']) is not int
            or not WL['autoplayMinMs'] <= autoplay['intervalMs'] <= WL['autoplayMaxMs']):
        raise ValueError(f"Carousel autoplay interval must be bounded from {WL['autoplayMinMs']} to {WL['autoplayMaxMs']} ms")
    transitions = carousel['transitions']
    if not isinstance(transitions, list) or not 1 <= len(transitions) <= 80:
        raise ValueError('Carousel transitions must be a bounded explicit edge list')
    seen_ids, pairs, triggers = set(), set(), set()
    state_order = [state['id'] for state in states]
    for transition in transitions:
        if (not isinstance(transition, dict) or set(transition) - {'id', 'from', 'trigger', 'to', 'evidence', 'observed'}
                or not {'id', 'from', 'trigger', 'to', 'observed'} <= transition.keys()
                or not isinstance(transition['id'], str) or not TAB_KEY.fullmatch(transition['id'])
                or transition['id'] in seen_ids
                or not all(isinstance(transition[field], str) for field in ('from', 'to', 'trigger'))
                or transition['from'] not in state_ids or transition['to'] not in state_ids
                or transition['trigger'] not in CAROUSEL_TRIGGERS):
            raise ValueError('Carousel transitions need unique IDs and declared state/trigger endpoints')
        if type(transition['observed']) is not bool:
            raise ValueError('Carousel transition observation status must be boolean')
        if transition['observed'] and 'evidence' not in transition:
            raise ValueError('Observed carousel transitions need a concrete evidence reference')
        evidence = transition.get('evidence')
        if transition['observed'] and (not isinstance(evidence, dict) or set(evidence) != {'path', 'sha256'}
                or not isinstance(evidence['path'], str) or not evidence['path'] or len(evidence['path']) > 500
                or not local_endpoint.SHA256_RE.fullmatch(str(evidence['sha256']))):
            raise ValueError('Observed carousel transitions need a screenshot path and SHA-256 receipt')
        if evidence is not None and not transition['observed']:
            raise ValueError('Inferred carousel transitions cannot claim observed screenshot evidence')
        seen_ids.add(transition['id'])
        pair = (transition['from'], transition['trigger'])
        if pair in pairs:
            raise ValueError('Carousel must have at most one deterministic edge per state and trigger')
        pairs.add(pair)
        triggers.add(transition['trigger'])
        index = state_order.index(transition['from'])
        forward = transition['trigger'] in {'next', 'swipe_left', 'autoplay'}
        target_index = (index + (1 if forward else -1)) % len(states)
        does_wrap = wrap['autoplay'] if transition['trigger'] == 'autoplay' else wrap['manual']
        if not does_wrap and ((forward and index == len(states) - 1) or (not forward and index == 0)):
            target_index = index
        if transition['to'] != state_order[target_index]:
            raise ValueError('Carousel transition destination must match its declared order and wrap behavior')
    if autoplay['enabled'] != ('autoplay' in triggers):
        raise ValueError('Enabled carousel autoplay requires explicit autoplay edges, and disabled autoplay forbids them')
    if any((state_id, trigger) not in pairs for state_id in state_ids for trigger in triggers):
        raise ValueError('Every carousel state requires one edge for every declared trigger')
    controls = carousel.get('controls', {})
    if (not isinstance(controls, dict) or controls.get('nextElementId') is not None and controls.get('nextElementId') == controls.get('previousElementId')
            or set(controls) - {'nextElementId', 'previousElementId'}
            or any(not isinstance(value, str) or not value for value in controls.values())):
        raise ValueError('Carousel controls must reference captured next/previous elements')
    if (('nextElementId' in controls and 'next' not in triggers)
            or ('previousElementId' in controls and 'previous' not in triggers)):
        raise ValueError('Each captured carousel control requires its matching transition edges')
    if (('next' in triggers and not controls.get('nextElementId'))
            or ('previous' in triggers and not controls.get('previousElementId'))):
        raise ValueError('Next and previous transitions require their captured controls')
    if screens is not None:
        by_screen = {screen['id']: screen for screen in screens}
        if not screen_ids <= by_screen.keys():
            raise ValueError('Carousel state screens must exist in the canonical graph')
        for state in states:
            bounds = state['railBounds']
            layout = by_screen[state['screenId']]['layout']
            if (bounds['x'] < 0 or bounds['y'] < 0 or bounds['width'] <= 0 or bounds['height'] <= 0
                    or bounds['x'] + bounds['width'] > layout['width']
                    or bounds['y'] + bounds['height'] > layout['height']):
                raise ValueError('Carousel rail bounds must fit each captured screen viewport')
            capture = state.get('capture')
            if (not isinstance(capture, dict) or set(capture) != {'path', 'sha256'}
                    or not isinstance(capture['path'], str) or not capture['path'] or len(capture['path']) > 500
                    or not local_endpoint.SHA256_RE.fullmatch(str(capture['sha256']))):
                raise ValueError('Each carousel state needs a screenshot path and SHA-256 capture pin')
        if controls:
            if any(any(value not in {element['id'] for element in by_screen[key]['elements']} for key in screen_ids)
                   for value in controls.values()):
                raise ValueError('Carousel controls must reference elements captured in every state screen')
    return carousel


def validate_interaction_evidence(graph_path, graph):
    interaction = graph.get('carousel') or graph.get('tabs') or graph.get('disclosure')
    if interaction is None:
        return
    root = Path(graph_path).resolve().parent
    pins = [state['capture'] for state in interaction['states']]
    pins.extend(edge['evidence'] for edge in interaction['transitions'] if edge['observed'])
    unique = {}
    total = 0
    for pin in pins:
        relative = Path(pin['path'])
        if (relative.is_absolute() or '..' in relative.parts or not relative.parts
                or any(char in pin['path'] for char in ':\\\0\n\r')):
            raise ValueError('Interaction evidence paths must stay relative to the canonical graph')
        candidate = root
        for part in relative.parts:
            candidate = candidate / part
            if candidate.is_symlink():
                raise ValueError('Interaction evidence path cannot cross a symbolic link')
        if not candidate.is_file() or not candidate.resolve().is_relative_to(root):
            raise ValueError('Pinned interaction evidence file is missing or outside the graph directory')
        data = candidate.read_bytes()
        if len(data) > WL['maxPreviewBytes'] or not valid_png(data):
            raise ValueError('Interaction evidence must be a bounded PNG screenshot')
        if hashlib.sha256(data).hexdigest() != pin['sha256']:
            raise ValueError('Pinned interaction evidence SHA-256 changed')
        if pin['sha256'] not in unique:
            unique[pin['sha256']] = len(data)
            total += len(data)
            if total > WL['maxPreviewBytes']:
                raise ValueError('Unique interaction screenshots exceed the 8 MB evidence limit')
