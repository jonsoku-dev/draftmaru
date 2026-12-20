"""Shared validation and defaults for native Figma effects, shadows, layout grids, and dimension bounds."""
import color_values

EFFECT_TYPES = ('DROP_SHADOW', 'INNER_SHADOW', 'LAYER_BLUR', 'BACKGROUND_BLUR')
EFFECT_ALLOWED_KEYS = frozenset({
    'type', 'radius', 'visible', 'spread', 'offset', 'color', 'opacity', 'blendMode', 'showShadowBehindNode',
})
GRID_PATTERNS = ('COLUMNS', 'ROWS', 'GRID')
GRID_ALIGNMENTS = ('MIN', 'MAX', 'CENTER', 'STRETCH')
DESKTOP_GRID_MIN_WIDTH = 1024
TABLET_GRID_MIN_WIDTH = 640

_finite = color_values.is_finite_number


def validate_shadows(shadows, where):
    """Validate explicit CSS-like shadow definitions before native effect authoring."""
    if not isinstance(shadows, list):
        raise ValueError('shadows must be an ordered array: ' + where)
    fields = {'x', 'y', 'blur', 'spread', 'color', 'opacity'}
    for index, shadow in enumerate(shadows):
        valid = (
            isinstance(shadow, dict)
            and set(shadow) == fields
            and all(_finite(shadow[field]) for field in ('x', 'y', 'blur', 'spread', 'opacity'))
            and shadow['blur'] >= 0
            and 0 <= shadow['opacity'] <= 1
            and isinstance(shadow['color'], str)
            and color_values.HEX_COLOR_OPAQUE_RE.fullmatch(shadow['color']) is not None
        )
        if not valid:
            raise ValueError(
                f'Invalid shadows[{index}] at {where}; require finite x/y/blur/spread, blur >= 0, #RRGGBB color and opacity in [0, 1]'
            )


def validate_effects(effects, where, *, allow_hex_color=True, require_shadow_fields=True):
    """Validate generalized native effects (DROP_SHADOW, INNER_SHADOW, LAYER_BLUR, BACKGROUND_BLUR)."""
    if not isinstance(effects, list):
        raise ValueError('effects must be an ordered array: ' + where)
    for index, effect in enumerate(effects):
        if not isinstance(effect, dict) or set(effect) - EFFECT_ALLOWED_KEYS or effect.get('type') not in EFFECT_TYPES:
            raise ValueError(f'Invalid effects[{index}] type or keys at {where}')
        radius = effect.get('radius')
        if not _finite(radius) or radius < 0:
            raise ValueError(f'Invalid effects[{index}] radius at {where}')
        if 'visible' in effect and not isinstance(effect['visible'], bool):
            raise ValueError(f'Invalid effects[{index}] visible at {where}')
        if 'spread' in effect and not _finite(effect['spread']):
            raise ValueError(f'Invalid effects[{index}] spread at {where}')
        if 'blendMode' in effect and (not isinstance(effect['blendMode'], str) or not effect['blendMode']):
            raise ValueError(f'Invalid effects[{index}] blendMode at {where}')
        if 'showShadowBehindNode' in effect and not isinstance(effect['showShadowBehindNode'], bool):
            raise ValueError(f'Invalid effects[{index}] showShadowBehindNode at {where}')
        is_shadow = effect['type'] in ('DROP_SHADOW', 'INNER_SHADOW')
        if is_shadow:
            if require_shadow_fields or 'offset' in effect:
                offset = effect.get('offset')
                if not isinstance(offset, dict) or set(offset) != {'x', 'y'} or any(not _finite(offset[k]) for k in ('x', 'y')):
                    raise ValueError(f'Invalid effects[{index}] shadow offset at {where}')
            if require_shadow_fields or 'color' in effect:
                color = effect.get('color')
                if allow_hex_color and isinstance(color, str):
                    if color_values.HEX_COLOR_OPAQUE_RE.fullmatch(color) is None:
                        raise ValueError(f'Invalid effects[{index}] hex color at {where}')
                    if 'opacity' in effect and (not _finite(effect['opacity']) or not 0 <= effect['opacity'] <= 1):
                        raise ValueError(f'Invalid effects[{index}] opacity at {where}')
                elif color_values.is_valid_rgba(color):
                    if 'opacity' in effect and (not _finite(effect['opacity']) or not 0 <= effect['opacity'] <= 1):
                        raise ValueError(f'Invalid effects[{index}] opacity at {where}')
                else:
                    raise ValueError(f'Invalid effects[{index}] shadow color at {where}')
        elif require_shadow_fields and any(k in effect for k in ('offset', 'spread', 'color', 'opacity', 'showShadowBehindNode')):
            raise ValueError(f'Invalid effects[{index}] blur effect cannot declare shadow fields at {where}')


def literal_effects_for_style(effects):
    """Project native readback to a literal style without discarding live variable bindings."""
    if not isinstance(effects, list) or not effects:
        return None
    literals = []
    for effect in effects:
        if not isinstance(effect, dict) or effect.get('boundVariables', {}) != {}:
            return None
        literals.append({key: value for key, value in effect.items() if key != 'boundVariables'})
    try:
        validate_effects(literals, 'literal effect style', allow_hex_color=True, require_shadow_fields=False)
    except ValueError:
        return None
    return literals


def default_layout_grids(width):
    """Return canonical responsive column + 8px spatial grids for a screen width."""
    if not _finite(width) or width <= 0:
        return []
    if width >= DESKTOP_GRID_MIN_WIDTH:
        return [
            {'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 12, 'gutterSize': 24, 'offset': 64, 'visible': True},
            {'pattern': 'GRID', 'sectionSize': 8, 'visible': False},
        ]
    if width >= TABLET_GRID_MIN_WIDTH:
        return [
            {'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 8, 'gutterSize': 20, 'offset': 32, 'visible': True},
            {'pattern': 'GRID', 'sectionSize': 8, 'visible': False},
        ]
    return [
        {'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 4, 'gutterSize': 16, 'offset': 16, 'visible': True},
        {'pattern': 'GRID', 'sectionSize': 8, 'visible': False},
    ]


def normalize_layout_grids(raw_grids, width=None):
    """Normalize and validate screen layout_grids definitions."""
    if raw_grids is None:
        return default_layout_grids(width)
    if not isinstance(raw_grids, list):
        raise ValueError('layout_grids must be a list')
    normalized = []
    for entry in raw_grids:
        if not isinstance(entry, dict):
            raise ValueError('layout_grids entry must be an object')
        pattern = entry.get('pattern')
        if pattern is None:
            pattern = 'GRID' if ('sectionSize' in entry or 'size' in entry) and 'count' not in entry and 'columns' not in entry else 'COLUMNS'
        if not isinstance(pattern, str):
            raise ValueError('layout_grids pattern must be string')
        pattern = pattern.upper()
        if pattern not in GRID_PATTERNS:
            raise ValueError(f'Unsupported layout_grids pattern: {pattern}')
        visible = entry.get('visible', pattern != 'GRID')
        if not isinstance(visible, bool):
            raise ValueError('layout_grids visible must be boolean')
        row = {'pattern': pattern, 'visible': visible}
        if 'color' in entry:
            color = entry['color']
            if not isinstance(color, dict) or any(not _finite(color.get(ch)) or color[ch] < 0 or color[ch] > 1 for ch in ('r', 'g', 'b', 'a')):
                raise ValueError('layout_grids color must contain normalized r/g/b/a floats in [0, 1]')
            row['color'] = {ch: float(color[ch]) for ch in ('r', 'g', 'b', 'a')}
        if pattern == 'GRID':
            section_size = entry.get('sectionSize', entry.get('size', 8))
            if not _finite(section_size) or section_size <= 0:
                raise ValueError('layout_grids GRID sectionSize must be finite > 0')
            row['sectionSize'] = section_size
        else:
            count = entry.get('count', entry.get('columns'))
            if type(count) is not int or count < 1:
                raise ValueError(f'layout_grids {pattern} requires positive integer count')
            alignment = entry.get('alignment', 'STRETCH')
            if not isinstance(alignment, str) or alignment.upper() not in GRID_ALIGNMENTS:
                raise ValueError(f'Unsupported layout_grids alignment: {alignment}')
            alignment = alignment.upper()
            gutter = entry.get('gutterSize', entry.get('gutter', 16))
            offset = entry.get('offset', entry.get('margin', 0))
            if not _finite(gutter) or gutter < 0 or not _finite(offset) or offset < 0:
                raise ValueError(f'layout_grids {pattern} gutterSize and offset must be finite >= 0')
            row.update({'alignment': alignment, 'count': count, 'gutterSize': gutter, 'offset': offset})
            if alignment != 'STRETCH':
                section_size = entry.get('sectionSize', entry.get('size'))
                if not _finite(section_size) or section_size <= 0:
                    raise ValueError(f'layout_grids {pattern} alignment {alignment} requires positive sectionSize')
                row['sectionSize'] = section_size
        normalized.append(row)
    return normalized


def validate_dimension_bounds(mapping, *, keys=('minWidth', 'maxWidth', 'minHeight', 'maxHeight'), label='bounds'):
    """Validate optional nonnegative finite min/max width and height bounds."""
    if not isinstance(mapping, dict):
        return
    for key in keys:
        if key in mapping and (not _finite(mapping[key]) or mapping[key] < 0):
            raise ValueError(f'Invalid {label} {key}')
    for lo_key, hi_key in (('minWidth', 'maxWidth'), ('minHeight', 'maxHeight'), ('min_width', 'max_width'), ('min_height', 'max_height')):
        if lo_key in mapping and hi_key in mapping and mapping[lo_key] > mapping[hi_key]:
            raise ValueError(f'Invalid {label} {lo_key}/{hi_key} range')
