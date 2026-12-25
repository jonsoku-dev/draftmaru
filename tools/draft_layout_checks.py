"""Authored draft layout validation and native Figma readback verification checks."""
import base64
import math
import re
from pathlib import Path
import sys

import color_values
import native_schema
import schema_ids


def _facade():
    mod = sys.modules.get('figma_draft')
    if mod is not None:
        return mod
    main = sys.modules.get('__main__')
    if main is not None and getattr(main, '__file__', None):
        if Path(main.__file__).resolve().name == 'figma_draft.py':
            return main
    import figma_draft as mod
    return mod


BASE_LAYER=('id','kind','x','y','w','h')
LAYER_FIELDS={'text':BASE_LAYER+('value','size','leading','ink','font','align','letter_spacing','max_lines'),
              'rect':BASE_LAYER+('fill','radius','stroke','stroke_width','opacity','role','shadows','effects'),
              'ellipse':BASE_LAYER+('fill','stroke','stroke_width','opacity','role','shadows','effects'),
              'gradient':BASE_LAYER+('direction','stops','opacity','role'),
              'image':BASE_LAYER+('asset','fit','opacity','role')}
LAYER_ROLES={'background','surface','illustration','image','divider','ornament','frame'}
IMAGE_FITS={'FILL','FIT','CROP','TILE'}
FIGMA_IMAGE_SIDE_LIMIT=4096

_finite = color_values.is_finite_number


def check_shadows(shadows, where):
    """Keep authored CSS shadow geometry explicit before constructing native effects."""
    native_schema.validate_shadows(shadows, where)


def check_effects(effects, where):
    """Validate generalized native effects (DROP_SHADOW, INNER_SHADOW, LAYER_BLUR, BACKGROUND_BLUR)."""
    native_schema.validate_effects(effects, where, allow_hex_color=True, require_shadow_fields=True)

def check_layer(layer,colors,assets,key):
    """Reject an authored layer before any Figma write unless every property is declared and in range."""
    where=key+'.'+str(layer.get('id','?'))if isinstance(layer,dict)else key
    if not isinstance(layer,dict)or layer.get('kind')not in LAYER_FIELDS:raise ValueError('Only declared native draft layer kinds allowed: '+where)
    kind=layer['kind'];extra=set(layer)-set(LAYER_FIELDS[kind])
    if extra:raise ValueError('Undeclared native draft layer property '+', '.join(sorted(extra))+' at '+where)
    if not isinstance(layer.get('id'),str)or not layer['id']or not all(_finite(layer.get(k))for k in('x','y','w','h'))or layer['w']<=0 or layer['h']<=0:raise ValueError('Finite positive native layer geometry required: '+where)
    if 'role'in layer and layer['role']not in LAYER_ROLES:raise ValueError('Unknown native layer role '+repr(layer['role'])+' at '+where)
    if 'opacity'in layer and not(_finite(layer['opacity'])and 0<layer['opacity']<=1):raise ValueError('Native layer opacity must be within (0, 1]: '+where)
    if kind == "text":
        if "leading" in layer and not (_finite(layer["leading"]) and layer["leading"] > 0):
            raise ValueError("leading must be finite and positive: " + where)
        if "letter_spacing" in layer and not _finite(layer["letter_spacing"]):
            raise ValueError("letter_spacing must be finite pixels: " + where)
        if "max_lines" in layer and not (type(layer["max_lines"]) is int and layer["max_lines"] > 0):
            raise ValueError("max_lines must be a positive integer: " + where)
        if layer.get("align", "left") not in ("left", "center", "right", "justified"):
            raise ValueError("Unsupported text alignment: " + where)
    if kind in('rect','ellipse'):
        if 'shadows' in layer and 'effects' in layer:
            raise ValueError('Declare at most one of shadows or effects at ' + where)
        if 'shadows' in layer:
            check_shadows(layer['shadows'], where)
        if 'effects' in layer:
            check_effects(layer['effects'], where)
        if layer.get('fill')not in colors:raise ValueError('Declared color role required for fill at '+where)
        thin=min(layer['w'],layer['h'])/2
        if ('stroke'in layer)!=('stroke_width'in layer):raise ValueError('stroke and stroke_width must be declared together: '+where)
        if 'stroke'in layer:
            if layer['stroke']not in colors:raise ValueError('Declared color role required for stroke at '+where)
            if not(_finite(layer['stroke_width'])and 0<layer['stroke_width']<=thin):raise ValueError('stroke_width must be within (0, min(w,h)/2]: '+where)
        if 'radius'in layer and not(_finite(layer['radius'])and 0<=layer['radius']<=thin):raise ValueError('radius must be within [0, min(w,h)/2]: '+where)
    elif kind=='image':
        if layer.get('asset')not in assets or str(assets[layer['asset']].get('path','')).lower().endswith('.svg'):raise ValueError('Pinned raster asset required at '+where)
        if 'fit'in layer and layer['fit']not in IMAGE_FITS:raise ValueError('Image fit must be one of FILL, FIT, CROP, TILE (Figma scaleMode): '+where)
    elif kind=='gradient':
        stops=layer.get('stops')
        if layer.get('direction','vertical')not in('horizontal','vertical'):raise ValueError('Gradient direction must be horizontal or vertical: '+where)
        if not isinstance(stops,list)or len(stops)<2 or not all(isinstance(stop,dict)for stop in stops):raise ValueError('Gradient needs at least two stops: '+where)
        last=0
        for stop in stops:
            if set(stop)!={'position','color','opacity'}or not isinstance(stop['color'],str)or not re.fullmatch(r'#[0-9a-fA-F]{6}',stop['color'])or not all(_finite(stop[k])and 0<=stop[k]<=1 for k in('position','opacity'))or stop['position']<last:
                raise ValueError('Gradient stops need #RRGGBB color, opacity and non-decreasing position in [0, 1]: '+where)
            last=stop['position']


def _check_icon_proportions(raw, name, candidates):
    from asset_exchange_io import svg_size
    try:
        width, height = svg_size(raw)[0]
    except ValueError as error:
        raise ValueError(f'Control icon {name!r}: {error}') from error
    for candidate in candidates:
        for styles in candidate['control_styles'].values():
            for variant, style in styles.items():
                icon = style.get('icon') or {}
                if icon.get('asset') == name and (min(width, height) <= 0 or abs(icon['width'] * height / width - icon['height']) > .01):
                    raise ValueError(f'Control icon {name!r} of {variant} needs the proportions of its SVG, {width:g}:{height:g}')


def _check_native_raster(raw, name):
    from io import BytesIO
    try:
        from PIL import Image
    except ImportError as error:
        raise ValueError('Pillow is required to validate native raster asset '+repr(name)) from error
    try:
        with Image.open(BytesIO(raw)) as image:
            image_format, width, height = image.format, image.width, image.height
    except (OSError, SyntaxError, ValueError, EOFError, Image.DecompressionBombError) as error:
        raise ValueError(f'Native raster asset {name!r} is malformed; expected a valid PNG, JPEG, or GIF') from error
    if image_format not in ('PNG', 'JPEG', 'GIF'):
        raise ValueError(f'Native raster asset {name!r} uses unsupported format {image_format or "unknown"}; Figma accepts PNG, JPEG, or GIF')
    if width > FIGMA_IMAGE_SIDE_LIMIT or height > FIGMA_IMAGE_SIDE_LIMIT:
        raise ValueError(f'Native raster asset {name!r} is {width}x{height}; Figma createImage limit is {FIGMA_IMAGE_SIDE_LIMIT} px per side')
    try:
        with Image.open(BytesIO(raw)) as image:
            image.verify()
        with Image.open(BytesIO(raw)) as image:
            image.load()
    except (OSError, SyntaxError, ValueError, EOFError, Image.DecompressionBombError) as error:
        raise ValueError(f'Native raster asset {name!r} is malformed; expected a valid PNG, JPEG, or GIF') from error


def check_control_icon(style, assets, key):
    if 'justifyContent' in style and style['justifyContent'] not in ('center', 'space-between'):
        raise ValueError('Control justifyContent must be center or space-between: ' + key)
    icon = style.get('icon')
    if icon is None:
        if style.get('justifyContent') == 'space-between':
            raise ValueError('Control space-between requires a label and icon: ' + key)
        if 'icon' in style:
            raise ValueError('Explicit control icon object required: ' + key)
        return
    if (not isinstance(icon, dict) or set(icon) != {'asset', 'placement', 'width', 'height', 'gap'}
            or icon.get('asset') not in assets or assets[icon['asset']].get('reference')
            or not str(assets[icon['asset']].get('path', '')).lower().endswith('.svg')
            or icon.get('placement') not in ('before', 'after')
            or any(not _finite(icon.get(k)) or icon[k] <= 0 for k in ('width', 'height'))
            or not _finite(icon.get('gap')) or icon['gap'] < 0):
        raise ValueError('A control icon is an editable vector: pin a non-reference .svg asset with placement/width/height/gap: ' + key)
    if _finite(style.get('maxWidth')) and _finite(style.get('paddingX')) and icon['width'] + icon['gap'] >= style['maxWidth'] - 2 * style['paddingX']:
        raise ValueError('Control icon leaves no padded label width: ' + key)


def _box_target(cid, box):
    return {'id': cid, **dict(zip(('x', 'y', 'w', 'h'), box))}


def _container_targets(state):
    targets = list(state.get('layers', ()))
    for cid, box in (state.get('control_boxes') or {}).items():
        targets.append(_box_target(cid, box))
    for cid, button in (state.get('product_buttons') or {}).items():
        targets.append(_box_target(cid, button.get('box', ())))
    return targets


def layout_errors(authored):
    """Every authored-layout problem at once (before any packet or Figma write), not only the first."""
    problems=[]
    rows=authored.get('candidates')
    rows=list(rows.values())if isinstance(rows,dict)else rows if isinstance(rows,list)else[]
    assets=authored.get('assets')if isinstance(authored.get('assets'),dict)else{}
    declared_modes=None
    if 'token_modes' in authored and 'modes' in authored:
        problems.append('Declare at most one of token_modes or modes')
    raw_modes=authored.get('token_modes') if 'token_modes' in authored else authored.get('modes')
    if raw_modes is not None:
        if (not isinstance(raw_modes,list) or not (1<=len(raw_modes)<=16)
                or any(not isinstance(m,str) or not m.strip() or m!=m.strip() or len(m)>64 for m in raw_modes)
                or len(set(raw_modes))!=len(raw_modes)):
            problems.append('token_modes must be 1..16 unique non-empty strings (<=64 chars)')
        else:
            declared_modes=list(raw_modes)
    for c in rows:
        if not isinstance(c,dict):problems.append('candidate row must be an object');continue
        cid=str(c.get('id','?'));colors=c.get('colors')if isinstance(c.get('colors'),dict)else{};fonts=c.get('fonts')if isinstance(c.get('fonts'),dict)else{}
        if not fonts.get('body'): problems.append(f'{cid}: required review annotation font role missing: body')
        for role,font in fonts.items():
            if not isinstance(font,dict)or not isinstance(font.get('family'),str)or not font['family']or not isinstance(font.get('style'),str)or not font['style']:problems.append(f'{cid}: font role {role} needs family and style')
        for viewport, styles in (c.get("control_styles") or {}).items():
            for variant, style in styles.items():
                key = f"{cid}.{viewport}.component.{variant}"
                if not isinstance(style, dict):
                    problems.append(key + ": control style must be an object")
                    continue
                try:
                    check_control_icon(style, assets, key)
                except (ValueError, TypeError) as error:
                    problems.append(str(error))
                if "shadows" in style and "effects" in style:
                    problems.append(key + ": declare at most one of shadows or effects")
                if "shadows" in style:
                    try:
                        check_shadows(style["shadows"], key)
                    except ValueError as error:
                        problems.append(str(error))
                if "effects" in style:
                    try:
                        check_effects(style["effects"], key)
                    except ValueError as error:
                        problems.append(str(error))
                if style.get("font", "body") not in fonts:
                    problems.append(key + ": unknown control font role")
                for field in ("fontSize", "minHeight", "maxWidth"):
                    if not _finite(style.get(field)) or style[field] <= 0:
                        problems.append(key + ": " + field + " must be finite and positive")
                for field in ("paddingX", "paddingY", "radius"):
                    if not _finite(style.get(field)) or style[field] < 0:
                        problems.append(key + ": " + field + " must be finite and non-negative")
                if "leading" in style and not (_finite(style["leading"]) and style["leading"] > 0):
                    problems.append(key + ": leading must be finite and positive")
                if "letter_spacing" in style and not _finite(style["letter_spacing"]):
                    problems.append(key + ": letter_spacing must be finite pixels")
                if "stroke" in style:
                    if style["stroke"] not in colors:
                        problems.append(key + ": undeclared stroke color")
                    if not _finite(style.get("stroke_width", 1)) or style.get("stroke_width", 1) <= 0:
                        problems.append(key + ": stroke_width must be finite and positive")
                elif "stroke_width" in style:
                    problems.append(key + ": stroke_width requires stroke")
        for viewport,states in(c.get('state_layouts')or{}).items():
            for state_id,l in(states or{}).items():
                key=f'{cid}.{viewport}.{state_id}'
                if not isinstance(l,dict)or not all(_finite(l.get(k))and l[k]>0 for k in('width','height')):problems.append(key+': width/height must be finite and > 0');continue
                for field in ('control_boxes', 'product_buttons'):
                    if not isinstance(l.get(field) or {}, dict):
                        problems.append(f'{key}: {field} must be an object')
                        l = {**l, field: {}}
                if 'shadows' in l and 'effects' in l:
                    problems.append(key + ': declare at most one of shadows or effects')
                if 'shadows' in l:
                    try:
                        check_shadows(l['shadows'], key)
                    except ValueError as error:
                        problems.append(str(error))
                if 'effects' in l:
                    try:
                        check_effects(l['effects'], key)
                    except ValueError as error:
                        problems.append(str(error))
                if 'explicit_mode' in l:
                    em = l['explicit_mode']
                    if not isinstance(em, str) or not em.strip() or em != em.strip():
                        problems.append(key + ': explicit_mode must be a non-empty string')
                    elif declared_modes is not None and em not in declared_modes:
                        problems.append(key + f': explicit_mode {em!r} not in declared token_modes')
                if 'layout_grids' in l:
                    try:
                        _facade()._lazy('design_directions').normalize_layout_grids(l['layout_grids'], l.get('width'))
                    except (ValueError, TypeError) as error:
                        problems.append(key + ': invalid layout_grids: ' + str(error))
                if 'containers' in l:
                    try:
                        directions = _facade()._lazy('design_directions')
                        targets = _container_targets(l)
                        solved_state = directions.solve_container_geometry({**l, 'layers': targets})
                        directions.normalize_layer_containers(solved_state)
                        for item in l['containers']:
                            if isinstance(item, dict):
                                c_where = key + '.' + str(item.get('key', '?'))
                                if 'shadows' in item and 'effects' in item:
                                    raise ValueError('Declare at most one of shadows or effects: ' + c_where)
                                if 'shadows' in item:
                                    check_shadows(item['shadows'], c_where)
                                if 'effects' in item:
                                    check_effects(item['effects'], c_where)
                    except (ValueError, TypeError) as error:
                        problems.append(key + ': invalid containers: ' + str(error))
                control_boxes = l.get('control_boxes') or {}
                for control_id, box in control_boxes.items():
                    if not isinstance(box, list) or len(box) != 4 or not all(_finite(v) for v in box) or box[2] <= 0 or box[3] <= 0:
                        problems.append(f'{key}.{control_id}: finite positive control geometry required')
                controls=set(control_boxes);seen=set()
                products = l.get("product_buttons") or {}
                for button_id, button in products.items():
                    where = key + "." + str(button_id)
                    if (
                        not isinstance(button_id, str)
                        or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", button_id)
                        or button_id in controls
                    ):
                        problems.append(where + ": unique safe product button id required")
                    if not isinstance(button, dict) or set(button) - {"box", "variant", "label", "specification_id"} or not {"box", "variant", "label"} <= set(button):
                        problems.append(where + ": product button requires box, variant and label, with optional specification_id")
                        continue
                    box = button["box"]
                    if (
                        not isinstance(box, list)
                        or len(box) != 4
                        or not all(_finite(v) for v in box)
                        or box[2] <= 0
                        or box[3] <= 0
                    ):
                        problems.append(where + ": finite positive product button geometry required")
                    if button["variant"] not in (c.get("control_styles", {}).get(viewport) or {}):
                        problems.append(where + ": unknown product button variant")
                    if not isinstance(button["label"], str) or not button["label"].strip():
                        problems.append(where + ": non-empty product button label required")
                for layer in l.get('layers')if isinstance(l.get('layers'),list)else[]:
                    try:check_layer(layer,colors,assets,key)
                    except ValueError as error:problems.append(str(error));continue
                    lid=layer['id']
                    if lid in seen:problems.append(f'{key}.{lid}: duplicate layer id')
                    if lid in controls or lid in products:problems.append(f'{key}.{lid}: layer id collides with control id')
                    seen.add(lid)
                    if layer['kind']=='text':
                        if not isinstance(layer.get('value'),str)or not layer['value'].strip()or not _finite(layer.get('size'))or layer['size']<=0:problems.append(f'{key}.{lid}: text needs a value and a positive size')
                        if(layer.get('font')or'body')not in fonts:problems.append(f"{key}.{lid}: unknown font role {layer.get('font')or'body'!r}")
                        if layer.get('ink')not in colors:problems.append(f"{key}.{lid}: undeclared ink {layer.get('ink')!r}")
    return problems


def _native_shadow_findings(node, authored, layer):
    if "shadows" not in authored:
        return []
    shadows = authored["shadows"]
    effects = node.get("effects")
    message = "Read and restore declared native DROP_SHADOW effects in authored order, including geometry, visibility and RGBA color."
    finding = {"code": "shadow-drift", "layer": layer, "message": message}
    if not isinstance(effects, list) or len(effects) != len(shadows):
        return [finding]
    for effect, shadow in zip(effects, shadows):
        if not isinstance(effect, dict):
            return [finding]
        if (
            effect.get("type") != "DROP_SHADOW"
            or effect.get("visible") is not True
            or effect.get("blendMode") != "NORMAL"
            or effect.get("showShadowBehindNode") is not True
        ):
            return [finding]
        offset = effect.get("offset")
        color = effect.get("color")
        if not isinstance(offset, dict) or not isinstance(color, dict):
            return [finding]
        geometry = (
            (offset.get("x"), shadow["x"]),
            (offset.get("y"), shadow["y"]),
            (effect.get("radius"), shadow["blur"]),
            (effect.get("spread"), shadow["spread"]),
        )
        rgba = {
            channel: int(shadow["color"][start : start + 2], 16) / 255
            for channel, start in (("r", 1), ("g", 3), ("b", 5))
        }
        rgba["a"] = shadow["opacity"]
        if any(
            not _finite(actual) or abs(actual - expected) > 0.001 for actual, expected in geometry
        ):
            return [finding]
        if any(
            not _finite(color.get(channel)) or abs(color[channel] - expected) > 0.0001
            for channel, expected in rgba.items()
        ):
            return [finding]
    return []


def _native_effect_findings(node, authored, layer):
    """Verify either legacy shadows or generalized effects (shadow + blur) against native readback."""
    if "shadows" in authored:
        return _native_shadow_findings(node, authored, layer)
    if "effects" not in authored:
        return []
    declared = authored["effects"]
    actual = node.get("effects")
    finding = {
        "code": "effect-drift",
        "layer": layer,
        "message": "Read and restore declared native effects (DROP_SHADOW, INNER_SHADOW, LAYER_BLUR, BACKGROUND_BLUR) in authored order.",
    }
    if not isinstance(actual, list) or len(actual) != len(declared):
        return [finding]
    for observed, spec in zip(actual, declared):
        if not isinstance(observed, dict):
            return [finding]
        if observed.get("type") != spec["type"] or observed.get("visible", True) is not spec.get("visible", True):
            return [finding]
        if not _finite(observed.get("radius")) or abs(observed["radius"] - spec["radius"]) > 0.001:
            return [finding]
        if spec["type"] in ("DROP_SHADOW", "INNER_SHADOW"):
            if observed.get("blendMode", "NORMAL") != spec.get("blendMode", "NORMAL"):
                return [finding]
            if observed.get("showShadowBehindNode", True) is not spec.get("showShadowBehindNode", True):
                return [finding]
            offset = observed.get("offset")
            spec_off = spec["offset"]
            if (not isinstance(offset, dict) or not _finite(offset.get("x")) or not _finite(offset.get("y"))
                    or abs(offset["x"] - spec_off["x"]) > 0.001 or abs(offset["y"] - spec_off["y"]) > 0.001):
                return [finding]
            if abs((observed.get("spread") or 0) - spec.get("spread", 0)) > 0.001:
                return [finding]
            obs_color = observed.get("color")
            if not isinstance(obs_color, dict):
                return [finding]
            spec_color = spec["color"]
            if isinstance(spec_color, str):
                rgba = {
                    channel: int(spec_color[start : start + 2], 16) / 255
                    for channel, start in (("r", 1), ("g", 3), ("b", 5))
                }
                rgba["a"] = spec.get("opacity", 1)
            else:
                rgba = {**spec_color, "a": spec_color.get("a", 1)}
            if any(not _finite(obs_color.get(ch)) or abs(obs_color[ch] - exp) > 0.0001 for ch, exp in rgba.items()):
                return [finding]
    return []

def _native_visibility_findings(node, layer):
    """Older supplied reports may omit opacity; explicit hidden/invalid values never pass."""
    visible = node.get("visible", True)
    opacity = node.get("opacity", 1)
    if visible is not True or not _finite(opacity) or not 0 < opacity <= 1:
        return [
            {
                "code": "visibility-drift",
                "layer": layer,
                "message": "Restore a visible native element with positive opacity (at most 1).",
            }
        ]
    return []


def _native_authored_image_findings(node, layer, assets, key, parent_id=None):
    findings = []
    def add(code, message):
        findings.append({'code': code, 'layer': key, 'message': message})
    if not isinstance(node, dict) or node.get('type') != 'RECTANGLE' or parent_id is not None and node.get('parentId') != parent_id:
        add('image-missing', 'Read the authored raster inside its editable native frame.')
        return findings
    findings.extend(_native_visibility_findings(node, key))
    if not _finite(node.get('opacity', 1)) or abs(node.get('opacity', 1) - layer.get('opacity', 1)) > .001:
        add('image-opacity-drift', 'Restore the authored raster opacity.')
    fills = node.get('fills')
    paint = fills[0] if isinstance(fills, list) and len(fills) == 1 and isinstance(fills[0], dict) else {}
    expected_fit = layer.get('fit', 'FIT')
    if (paint.get('type') != 'IMAGE' or not paint.get('imageHash') or paint.get('visible', True) is not True
            or not _finite(paint.get('opacity', 1)) or abs(paint.get('opacity', 1) - 1) > .001
            or paint.get('scaleMode') != expected_fit or node.get('rasterAsset') != layer.get('asset')):
        add('image-asset-drift', 'Restore the authored raster asset and exact IMAGE paint scale mode.')
    try:
        observed = base64.b64decode(node.get('rasterImageBytes', ''), validate=True)
        expected = base64.b64decode((assets or {})[layer['asset']], validate=True)
        if not observed or _facade().sha(observed) != _facade().sha(expected):
            raise ValueError('Raster bytes differ')
    except (ValueError, TypeError, KeyError):
        add('image-asset-drift', 'Read actual native image bytes matching the pinned packet asset.')
    return findings


def _native_readback_nodes(raw, packet):
    if not isinstance(raw, dict):
        raise ValueError("Native readback must be an object")
    rows = raw.get("nodes")
    if not isinstance(rows, list):
        raise ValueError("Native readback nodes must be a list")
    raster_images = raw.get("rasterImages", {})
    if not isinstance(raster_images, dict):
        raise ValueError("Native rasterImages must be an object")
    decoded_raster_images = {}
    for image_hash, encoded in raster_images.items():
        if not isinstance(image_hash, str) or not image_hash or not isinstance(encoded, str):
            raise ValueError("Native rasterImages entries require non-empty string hashes and base64 bytes")
        try:
            decoded = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError):
            raise ValueError("Native rasterImages entries must contain valid base64 bytes") from None
        if not decoded:
            raise ValueError("Native rasterImages entries must contain non-empty bytes")
        decoded_raster_images[image_hash] = (encoded, decoded)
    required_keys = set()
    if packet.get('require_complete_flow'):
        required_keys.add('review.component-library')
    for candidate in packet["candidates"]:
        for viewport in ("desktop", "mobile"):
            if packet.get('require_complete_flow'):
                required_keys.add(f"{candidate['id']}.{viewport}.component-set")
            for state in candidate["prototype"]["states"]:
                key = f"{candidate['id']}.{viewport}.{state['id']}"
                required_keys.add(key)
                layout = candidate.get("state_layouts", {}).get(viewport, {}).get(state["id"])
                if not layout:
                    continue
                required_keys.update(key + "." + layer["id"] for layer in layout["layers"])
                control_ids = set(layout.get("control_boxes") or {}) | set(
                    layout.get("product_buttons") or {}
                )
                for control_id in control_ids:
                    required_keys.update(
                        (key + "." + control_id, key + "." + control_id + ".label")
                    )
            for variant, style in candidate.get('control_styles', {}).get(viewport, {}).items():
                main_key = f"{candidate['id']}.{viewport}.component.{variant}"
                required_keys.add(main_key)
                if packet.get('require_complete_flow'):
                    required_keys.add(main_key + '.label')
                if style.get('icon'):
                    required_keys.update((main_key + '.icon', main_key + '.label'))
            for state in candidate['prototype']['states']:
                layout = candidate.get('state_layouts', {}).get(viewport, {}).get(state['id'], {})
                for control_id in set(layout.get('control_boxes') or {}) | set(layout.get('product_buttons') or {}):
                    required_keys.add(f"{candidate['id']}.{viewport}.{state['id']}.{control_id}.icon")

    for candidate in packet['candidates']:
        for sample in candidate.get('foundations', {}).get('palette', {}).get('samples', []):
            key = 'review.palette.' + candidate['id'] + '.' + sample['component']
            required_keys.update((key, key + '.label', key + '.icon'))

    nodes, keyed = {}, {}
    for source_node in rows:
        if not isinstance(source_node, dict):
            raise ValueError("Every native readback node requires a non-empty string id")
        node = dict(source_node)
        image_ref = node.get("rasterImageRef")
        if "rasterImageRef" in node:
            if not isinstance(image_ref, str) or not image_ref:
                raise ValueError("Native rasterImageRef must be a non-empty string")
            fills = node.get("fills")
            if (not isinstance(fills, list) or len(fills) != 1 or not isinstance(fills[0], dict)
                    or fills[0].get("type") != "IMAGE" or fills[0].get("imageHash") != image_ref):
                raise ValueError("Native rasterImageRef must match the node's single IMAGE paint")
            if image_ref not in decoded_raster_images:
                raise ValueError("Native rasterImageRef is missing from rasterImages")
            encoded, decoded = decoded_raster_images[image_ref]
            inline = node.get("rasterImageBytes")
            if "rasterImageBytes" in node:
                if not isinstance(inline, str):
                    raise ValueError("Native rasterImageBytes must be base64 text")
                try:
                    if base64.b64decode(inline, validate=True) != decoded:
                        raise ValueError("Native rasterImageRef conflicts with inline rasterImageBytes")
                except (ValueError, TypeError):
                    raise ValueError("Native rasterImageRef conflicts with inline rasterImageBytes") from None
            node["rasterImageBytes"] = encoded
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"]:
            raise ValueError("Every native readback node requires a non-empty string id")
        if node["id"] in nodes:
            raise ValueError("Duplicate native node id: " + node["id"])
        nodes[node["id"]] = node
        key = node.get("semanticKey")
        if key is None or key == "":
            continue
        if not isinstance(key, str):
            raise ValueError("Native semanticKey must be a string: " + node["id"])
        if key in required_keys and key in keyed:
            raise ValueError("Duplicate required native semantic key: " + key)
        keyed[key] = node
    return nodes, keyed


def _native_box(node):
    """Return only usable native geometry; mixed or missing readback values fail closed."""
    if not isinstance(node, dict):
        return None
    values = tuple(node.get(field) for field in ("x", "y", "width", "height"))
    if not all(_finite(value) for value in values):
        return None
    return values if values[2] > 0 and values[3] > 0 else None


def _native_leading(authored):
    multiplier = 1.07 if authored.get("font") == "display" else 1.55
    return authored.get("leading", math.ceil(authored["size"] * multiplier))


def _native_single_line_height_ceil(authored, actual, control_source, control_actual):
    leading = authored.get('leading')
    return (type(authored.get('max_lines')) is int and authored['max_lines'] == 1 and
            _finite(leading) and leading > 0 and leading != math.ceil(leading) and
            authored['h'] == leading and actual[3] == math.ceil(leading) and
            actual[:3] == tuple(authored[field] for field in ('x', 'y', 'w')) and
            control_actual == control_source and
            _facade()._lazy('design_quality')._intersection(tuple(authored[field] for field in ('x', 'y', 'w', 'h')), control_source) == 0)


def _native_single_line_allocation_ceil(authored, actual):
    return (type(authored.get('max_lines')) is int and authored['max_lines'] == 1 and
            _finite(authored.get('leading')) and authored['leading'] > 0 and authored['h'] == authored['leading'] and
            actual[:2] == (authored['x'], authored['y']) and
            actual[2] == math.ceil(authored['w']) and actual[3] == math.ceil(authored['h']))


def _native_pixels(value, font_size):
    if not isinstance(value, dict) or not _finite(value.get("value")):
        return None
    if value.get("unit") == "PIXELS":
        return value["value"]
    if value.get("unit") == "PERCENT":
        return value["value"] * font_size / 100
    return None


def _native_text_findings(candidate, node, authored, layer, resize_mode='HEIGHT'):
    findings = []

    def add(code, message):
        findings.append({"code": code, "layer": layer, "message": message})

    expected_font = candidate["fonts"][authored.get("font", "body")]
    observed_font = node.get("fontName")
    observed_font = observed_font if isinstance(observed_font, dict) else {}
    observed_axes = observed_font.get("variationSettings")
    observed_axes = observed_axes if isinstance(observed_axes, dict) else {}
    font_matches = (
        all(observed_font.get(field) == expected_font[field] for field in ("family", "style"))
        and all(
            observed_axes.get(axis) == value
            for axis, value in expected_font.get("variationSettings", {}).items()
        )
        and _finite(node.get("fontSize"))
        and abs(node["fontSize"] - authored["size"]) <= 0.001
    )
    if (
        node.get("type") != "TEXT"
        or node.get("characters") != authored["value"]
        or not font_matches
    ):
        add(
            "text-font-drift",
            "Restore authored editable characters, font family/style/axes and size.",
        )

    leading = _native_leading(authored)
    for field, expected in (
        ("lineHeight", leading),
        ("letterSpacing", authored.get("letter_spacing", 0)),
    ):
        pixels = _native_pixels(node.get(field), authored["size"])
        if pixels is None or abs(pixels - expected) > 0.01:
            add("text-" + field + "-drift", f"Read and restore {field} to {expected:g}px.")

    alignment = authored.get("align", "left").upper()
    if node.get("textAlignHorizontal") != alignment:
        add("text-alignment-drift", "Read and restore textAlignHorizontal=" + alignment + ".")
    if node.get("textAutoResize") != resize_mode:
        add("text-resize-drift", "Restore the authored " + resize_mode + " text auto-resize mode.")
    height = node.get("height")
    if "max_lines" in authored and _finite(height) and height > leading * authored["max_lines"] + 1:
        add(
            "text-max-lines",
            f"Rendered text exceeds max_lines={authored['max_lines']}; widen its allocation or shorten the text.",
        )
    return findings


def _native_palette_label_findings(parent, label, main, main_label, component_set, expected, key):
    main_ref = (main_label.get('componentPropertyReferences') or {}).get('characters')
    reference = (label.get('componentPropertyReferences') or {}).get('characters')
    definitions = component_set.get('componentPropertyDefinitions') or {}
    properties = parent.get('componentProperties') or {}
    actual = properties.get(main_ref, {})
    if (parent.get('type') != 'INSTANCE' or main.get('type') != 'COMPONENT'
            or parent.get('mainComponentId') != main.get('id') or main.get('componentSetId') != component_set.get('id')
            or label.get('type') != 'TEXT' or label.get('parentId') != parent.get('id') or label.get('characters') != expected
            or not isinstance(main_ref, str) or definitions.get(main_ref, {}).get('type') != 'TEXT'
            or actual.get('type') != 'TEXT' or actual.get('value') != expected
            or reference is not None and reference != main_ref):
        return [{'code': 'palette-label-drift', 'layer': key + '.label',
                 'message': 'Restore the authored action label, exact reusable main and its exposed TEXT property value.'}]
    return []


def _native_control_fill_findings(node, style, key):
    if 'fill' in style and style['fill'] is None and (node.get('fills') != [] or (node.get('boundVariables') or {}).get('fills')):
        return [{'code': 'control-fill-drift', 'layer': key, 'message': 'Explicit null control fill requires empty native fills and no fill variable.'}]
    return []


def _native_control_icon_findings(parent, label, icon_node, style, key, assets):
    spec = style.get('icon')
    if not spec:
        return []
    findings = []
    if 'justifyContent' in style and parent.get('primaryAxisAlignItems') != ('SPACE_BETWEEN' if style['justifyContent'] == 'space-between' else 'CENTER'):
        findings.append({'code': 'control-alignment-drift', 'layer': key, 'message': 'Restore the explicit control primary axis alignment.'})
    def add(code, message):
        findings.append({'code': code, 'layer': key + '.icon', 'message': message})
    if 'justifyContent' in style:
        for field, expected in [('paddingLeft', style['paddingX']), ('paddingRight', style['paddingX']), ('paddingTop', style['paddingY']), ('paddingBottom', style['paddingY'])]:
            if not _finite(parent.get(field)) or abs(parent[field] - expected) > 1:
                add('control-padding-drift', 'Restore the explicit control padding: ' + field)
    node = icon_node if isinstance(icon_node, dict) else {}
    box, label_box = _native_box(node), _native_box(label)
    if node.get('type') != 'FRAME' or node.get('parentId') != parent.get('id') or box is None:
        add('control-icon-missing', 'Read the pinned vector icon inside the reusable control.')
        return findings
    findings.extend(_native_visibility_findings(node, key + '.icon'))
    if node.get('controlIconAsset') != spec['asset'] or not (assets or {}).get(spec['asset']) or node.get('iconSource') != assets[spec['asset']]:
        add('control-icon-asset', 'Place the icon from the pinned SVG of the packet.')
    if node.get('iconShape') in (None, '', '[]') or node['iconShape'] != node.get('iconShapeAuthored'):
        add('control-icon-asset', 'Restore the vector paths and paints that the pinned SVG gave.')
    if label.get('textAutoResize') != 'WIDTH_AND_HEIGHT' or label.get('layoutSizingHorizontal') != 'HUG':
        add('control-icon-sizing', 'Restore intrinsic HUG text sizing on the reusable main, without fixed instance label widths.')
    ix, iy, iw, ih = box
    if abs(iw - spec['width']) > .01 or abs(ih - spec['height']) > .01:
        add('control-icon-geometry', 'Restore the exact icon width and height.')
    if label_box is None or label.get('parentId') != parent.get('id'):
        add('control-icon-group', 'Read the label alongside its icon in the same reusable control.')
    if label_box is not None:
        lx, ly, lw, lh = label_box
        width, height = parent.get('width'), parent.get('height')
        if not _finite(width) or not _finite(height):
            add('control-icon-geometry', 'Read finite control dimensions.')
            return findings
        gap = lx - ix - iw if spec['placement'] == 'before' else ix - lx - lw
        spacing = parent.get('itemSpacing')
        between = style.get('justifyContent') == 'space-between'
        if not _finite(spacing) or abs(spacing - spec['gap']) > .01 or (gap < spec['gap'] - 1 if between else abs(gap - spec['gap']) > 1):
            add('control-icon-gap', 'Restore the authored icon placement and gap.')
        left, right = min(ix, lx), max(ix + iw, lx + lw)
        px, py = style['paddingX'], style['paddingY']
        if (left < px - 1 or right > width - px + 1 or iy < py - 1 or iy + ih > height - py + 1
                or (abs(left - px) > 1 or abs(right - (width - px)) > 1 if between else abs((left + right) / 2 - width / 2) > 1)
                or abs(iy + ih / 2 - height / 2) > 1 or between and (abs(ly + lh / 2 - height / 2) > 1 or ly < py - 1 or ly + lh > height - py + 1)):
            add('control-icon-alignment', 'Restore the combined label/icon alignment inside the padded control.')
    return findings


def native_screen_findings(candidate, viewport, state_id, frame, keyed, page_id=None, assets=None):
    """Compare rendered native boxes with authored allocations, never estimated font widths."""
    key = f"{candidate['id']}.{viewport}.{state_id}"
    layout = candidate["state_layouts"][viewport][state_id]
    findings = []
    texts = []
    controls = []
    control_labels = []
    text_sources, control_sources = {}, {}
    container_owners = {child: item['key'] for item in layout.get('containers', []) for child in item['children']}
    by_id = {row.get('id'): row for row in keyed.values() if isinstance(row, dict)}

    def authored_parent(target_id):
        owner = container_owners.get(target_id)
        return keyed.get(key + '.' + owner, {}).get('id') if owner else frame['id']

    def add(code, layer, message):
        findings.append({"code": code, "layer": layer, "message": message})

    def screen_box(node, layer):
        actual = _native_box(node)
        if actual is None:
            add("geometry-missing", layer, "Read finite positive x/y/width/height from Figma.")
            return None
        x, y, width, height = actual
        cursor, seen = node.get('parentId'), set()
        while cursor != frame['id']:
            ancestor = by_id.get(cursor)
            if cursor in seen or ancestor is None or not all(_finite(ancestor.get(field)) for field in ('x', 'y')):
                add('parent-drift', layer, 'Read the complete authored container ancestry inside the screen.')
                return None
            seen.add(cursor)
            if ancestor.get('type') not in ('GROUP', 'BOOLEAN_OPERATION'):
                x += ancestor['x']
                y += ancestor['y']
            cursor = ancestor.get('parentId')
        return (x, y, width, height)

    def geometry(node, expected, layer, height_budget=False, parent=None):
        actual = screen_box(node, layer)
        if actual is None:
            return None
        if parent is not None and node.get("parentId") != parent:
            add("parent-drift", layer, "Restore the authored parent frame/control.")
        for index, field in enumerate(("x", "y", "width", "height")):
            overflow = field == "height" and height_budget
            differs = (
                actual[index] > expected[index] + 1
                if overflow
                else abs(actual[index] - expected[index]) > 1
            )
            if differs:
                remedy = (
                    " height budget; enlarge the allocation or fix wrapping."
                    if overflow
                    else "; restore the authored allocation."
                )
                add(
                    "text-overflow" if overflow else "geometry-drift",
                    layer,
                    f"Rendered {field} {actual[index]:g}px differs from authored {expected[index]:g}px"
                    + remedy,
                )
        return actual

    def off_canvas(box, node):
        projected = list(box)
        cursor, seen = node.get('parentId'), set()
        declarations = {keyed.get(key + '.' + item['key'], {}).get('id'): item for item in layout.get('containers', [])}
        while cursor != frame['id']:
            ancestor = by_id.get(cursor)
            if cursor in seen or ancestor is None:
                return True
            seen.add(cursor)
            if ancestor.get('clipsContent') is True:
                clip = screen_box(ancestor, key + '.container')
                if clip is None:
                    return True
                item = declarations.get(cursor, {})
                scroll = item.get('scroll', 'none')
                if (item.get('kind') != 'frame' or item.get('clip') is not True or ancestor.get('type') != 'FRAME' or
                        not isinstance(scroll, str) or ancestor.get('overflowDirection') != scroll.upper()):
                    scroll = 'none'
                for position, size, axis in ((0, 2, 'horizontal'), (1, 3, 'vertical')):
                    if projected[position] < clip[position] - 1 or projected[position] + projected[size] > clip[position] + clip[size] + 1:
                        if scroll not in (axis, 'both'):
                            return True
                        # Project through each scroll viewport without changing raw geometry or failure evidence.
                        projected[position], projected[size] = clip[position], clip[size]
            cursor = ancestor.get('parentId')
        x, y, width, height = projected
        return max(-x, -y, x + width - layout["width"], y + height - layout["height"]) > 1

    for item in layout.get('containers', []):
        name = key + '.' + item['key']
        row = keyed.get(name, {})
        expected_type = 'GROUP' if item['kind'] == 'group' else 'FRAME'
        if row.get('type') != expected_type or row.get('parentId') != authored_parent(item['key']):
            add('container-drift', name, 'Restore the declared native container type and parent.')
        findings.extend(_native_effect_findings(row, item, name))
        if 'scroll' in item and (row.get('type') != 'FRAME' or row.get('clipsContent') is not True or
                                 row.get('overflowDirection') != item['scroll'].upper()):
            add('container-scroll-drift', name, 'Restore the declared native scroll overflow and clipping getters.')
        if item['kind'] == 'auto-layout':
            declaration = item['layout']
            direction = declaration['direction']
            expected_col_gap = declaration.get('column_gap', declaration.get('gap', 0))
            expected_row_gap = declaration.get('row_gap', declaration.get('gap', 0))
            gap_mismatch = (
                (row.get('gridColumnGap') != expected_col_gap if 'gridColumnGap' in row else False) or
                (row.get('gridRowGap') != expected_row_gap if 'gridRowGap' in row else False)
            ) if direction == 'GRID' else (row.get('itemSpacing') != declaration['gap'])
            grid_count_mismatch = direction == 'GRID' and (
                ('columns' in declaration and 'gridColumnCount' in row and row.get('gridColumnCount') != declaration['columns']) or
                ('rows' in declaration and 'gridRowCount' in row and row.get('gridRowCount') != declaration['rows'])
            )
            wrap_mismatch = (
                declaration.get('wrap') is True and (
                    ('layoutWrap' in row and row.get('layoutWrap') != 'WRAP') or
                    ('counter_gap' in declaration and 'counterAxisSpacing' in row and row.get('counterAxisSpacing') != declaration['counter_gap'])
                )
            )
            bounds_mismatch = any(
                bound_key in declaration and figma_field in row and (
                    not _finite(row[figma_field]) or abs(row[figma_field] - declaration[bound_key]) > 0.001
                )
                for bound_key, figma_field in (
                    ('min_width', 'minWidth'), ('max_width', 'maxWidth'),
                    ('min_height', 'minHeight'), ('max_height', 'maxHeight'),
                )
            )
            if row.get('layoutMode') != direction or gap_mismatch or grid_count_mismatch or wrap_mismatch or bounds_mismatch or any(
                    row.get(field) != value for field, value in zip(('paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft'), declaration['padding'])):
                add('container-layout-drift', name, 'Restore the declared native Auto Layout direction, gap and padding.')
            for child in item['children']:
                child_row = keyed.get(key + '.' + child, {})
                if child_row.get('layoutPositioning') != 'AUTO':
                    add('container-flow-drift', key + '.' + child, 'Read an AUTO child participating in native Auto Layout.')

    findings.extend(_native_effect_findings(frame, layout, key))
    if 'layout_grids' in layout:
        expected_grids = _facade()._lazy('design_directions').normalize_layout_grids(layout['layout_grids'], layout.get('width'))
        if expected_grids:
            actual_grids = frame.get('layoutGrids')
            if not actual_grids and not frame.get('gridStyleId'):
                add('grid-drift', key, 'Restore declared screen layoutGrids or gridStyleId.')
            elif isinstance(actual_grids, list) and (
                len(actual_grids) != len(expected_grids) or any(
                    a.get('pattern') != b.get('pattern') or
                    (b.get('pattern') != 'GRID' and a.get('count') != b.get('count')) or
                    (b.get('pattern') == 'GRID' and a.get('sectionSize') != b.get('sectionSize'))
                    for a, b in zip(actual_grids, expected_grids)
                )
            ):
                add('grid-drift', key, 'Readback screen layoutGrids differ from declared layout_grids.')
    findings.extend(_native_visibility_findings(frame, key))
    if page_id is not None and frame.get("parentId") != page_id:
        add(
            "parent-drift",
            key,
            "Restore the authored screen directly inside the owned review page.",
        )
    if _native_box(frame) is None:
        add("geometry-missing", key, "Read finite screen x/y and positive width/height from Figma.")

    for dimension in ("width", "height"):
        observed = frame.get(dimension)
        if not _finite(observed) or abs(observed - layout[dimension]) > 1:
            add("frame-size-drift", key, "Restore authored screen width/height.")
            break

    for layer in layout["layers"]:
        name = key + "." + layer["id"]
        node = keyed.get(name)
        if not isinstance(node, dict):
            add("layer-missing", name, "Read the authored editable native layer.")
            continue
        findings.extend(_native_visibility_findings(node, name))
        if layer['kind'] == 'image':
            findings.extend(_native_authored_image_findings(node, layer, assets, name, authored_parent(layer['id'])))
        findings.extend(_native_effect_findings(node, layer, name))
        is_text = layer["kind"] == "text"
        allocation = tuple(layer[field] for field in ("x", "y", "w", "h"))
        actual = geometry(node, allocation, name, height_budget=is_text, parent=authored_parent(layer['id']))
        if is_text:
            findings.extend(_native_text_findings(candidate, node, layer, name))
            if actual is not None and node.get("visible", True):
                texts.append((name, actual))
                text_sources[name] = layer
        allows_bleed = not is_text and layer.get("role") in _facade()._lazy('design_quality').BLEED_ROLES
        if actual is not None and off_canvas(actual, node) and not allows_bleed:
            add(
                "off-canvas",
                name,
                "Rendered box leaves the screen; restore its position or enlarge the authored screen.",
            )

    control_specs = []
    for edge in candidate["prototype"]["bindings"]:
        if edge["viewport"] != viewport or edge["source_state"] != state_id:
            continue
        note = candidate["action_notes"][edge["action"] + "|" + edge["control_id"]]
        control_specs.append(
            (
                edge["control_id"],
                layout["control_boxes"][edge["control_id"]],
                note["visual_variant"],
                candidate["action_labels"][edge["action"]],
                False,
            )
        )
    for control_id, spec in (layout.get("product_buttons") or {}).items():
        control_specs.append((control_id, spec["box"], spec["variant"], spec["label"], True))

    for control_id, allocation, variant, label_value, is_product in control_specs:
        name = key + "." + control_id
        node = keyed.get(name)
        node = node if isinstance(node, dict) else {}
        findings.extend(_native_visibility_findings(node, name))
        actual = geometry(node, allocation, name, parent=authored_parent(control_id))
        if actual is not None:
            controls.append((name, actual))
            control_sources[name] = tuple(allocation)
            if off_canvas(actual, node):
                add(
                    "off-canvas",
                    name,
                    "Control leaves the screen; restore its authored allocation.",
                )

        style = candidate["control_styles"][viewport][variant]
        findings.extend(_native_effect_findings(node, style, name))
        findings.extend(_native_control_fill_findings(node, style, name))
        main = keyed.get(candidate["id"] + "." + viewport + ".component." + variant)
        main = main if isinstance(main, dict) else {}
        for bound_field in ("minHeight", "maxWidth"):
            if bound_field in main and bound_field in style and (not _finite(main[bound_field]) or abs(main[bound_field] - style[bound_field]) > 0.001):
                add("control-layout-drift", name, f"Restore component main {bound_field}={style[bound_field]}.")
        if (
            node.get("type") != "INSTANCE"
            or main.get("type") != "COMPONENT"
            or node.get("mainComponentId") != main.get("id")
        ):
            add(
                "control-source-drift",
                name,
                "Restore the reusable " + variant + " component instance.",
            )
        radius = style["radius"]
        observed_radius = node.get("cornerRadius")
        if not _finite(observed_radius) or abs(observed_radius - radius) > 0.001:
            add("control-shape-drift", name, f"Restore the authored cornerRadius={radius:g}px.")
        if "stroke" in style:
            weight = node.get("strokeWeight")
            strokes = node.get("strokes")
            has_stroke = isinstance(strokes, list) and any(
                isinstance(paint, dict)
                and paint.get("type") == "SOLID"
                and paint.get("visible", True)
                for paint in strokes
            )
            if (
                not has_stroke
                or not _finite(weight)
                or abs(weight - style.get("stroke_width", 1)) > 0.001
            ):
                add(
                    "control-shape-drift",
                    name,
                    "Restore the authored visible stroke and stroke width.",
                )
        if is_product and node.get("reactions"):
            add(
                "product-control-reaction",
                name,
                "Product preview controls must not perform review navigation.",
            )
        if 'justifyContent' in style and node.get('primaryAxisAlignItems') != ('SPACE_BETWEEN' if style['justifyContent'] == 'space-between' else 'CENTER'):
            add('control-alignment-drift', name, 'Restore the explicit control primary axis alignment.')
        padding = {
            "paddingLeft": style["paddingX"],
            "paddingRight": style["paddingX"],
            "paddingTop": style["paddingY"],
            "paddingBottom": style["paddingY"],
        }
        for field, expected in padding.items():
            observed = node.get(field)
            if not _finite(observed) or abs(observed - expected) > 1:
                add("control-padding-drift", name, "Restore " + field + "=" + str(expected) + ".")

        label_name = name + ".label"
        label = keyed.get(label_name)
        label = label if isinstance(label, dict) else {}
        label_style = {
            "value": label_value,
            "size": style["fontSize"],
            "font": style.get("font", "body"),
            "align": "center",
            "max_lines": 1,
        }
        for field in ("leading", "letter_spacing"):
            if field in style:
                label_style[field] = style[field]
        findings.extend(_native_visibility_findings(label, label_name))
        findings.extend(_native_text_findings(candidate, label, label_style, label_name, resize_mode='WIDTH_AND_HEIGHT' if style.get('icon') else 'HEIGHT'))
        if "\n" in label_value or "\r" in label_value:
            add("text-max-lines", label_name, "Control labels must contain one line of text.")
        label_box = _native_box(label)
        if label_box is None or label.get("parentId") != node.get("id"):
            add(
                "control-label-missing",
                label_name,
                "Read the editable label inside its control instance.",
            )
        elif actual is not None:
            x, y, width, height = actual
            lx, ly, lw, lh = label_box
            px, py = style["paddingX"], style["paddingY"]
            control_labels.append((label_name, (x + lx, y + ly, lw, lh)))
            if lx < px - 1 or ly < py - 1 or lx + lw > width - px + 1 or ly + lh > height - py + 1:
                add(
                    "control-label-overflow",
                    label_name,
                    "Label exceeds the padded control; enlarge the authored control or shorten the label.",
                )
            if (not style.get('icon') and abs(lx + lw / 2 - width / 2) > 1) or abs(ly + lh / 2 - height / 2) > 1:
                add(
                    "control-label-alignment",
                    label_name,
                    "Center the rendered label within its control instance.",
                )

        if style.get('icon'):
            findings.extend(_native_control_icon_findings(node, label, keyed.get(name + '.icon'), style, name, assets))
            main_key = candidate['id'] + '.' + viewport + '.component.' + variant
            findings.extend(_native_control_icon_findings(main, keyed.get(main_key + '.label', {}), keyed.get(main_key + '.icon'), style, main_key, assets))

    quality_mod = _facade()._lazy('design_quality')
    rendered_texts = texts + control_labels
    for index, (name, box) in enumerate(rendered_texts):
        for other_name, other_box in rendered_texts[index + 1 :]:
            smaller_area = min(box[2] * box[3], other_box[2] * other_box[3])
            if (
                quality_mod._intersection(box, other_box)
                > quality_mod.OVERLAP_SHARE * smaller_area
            ):
                if (name in text_sources and other_name in text_sources and
                        _native_single_line_allocation_ceil(text_sources[name], box) and
                        _native_single_line_allocation_ceil(text_sources[other_name], other_box) and
                        quality_mod._intersection(quality_mod._box(text_sources[name]), quality_mod._box(text_sources[other_name])) == 0):
                    continue
                add(
                    "text-overlap",
                    other_name,
                    "Rendered text overlaps "
                    + name
                    + "; separate their allocations or fix wrapping.",
                )
    for name, box in texts:
        for control_name, control_box in controls:
            if quality_mod._intersection(box, control_box) > 0:
                if _native_single_line_height_ceil(text_sources[name], box, control_sources[control_name], control_box):
                    continue
                add(
                    "control-text-overlap",
                    name,
                    "Rendered text intersects " + control_name + "; move text outside the control.",
                )
    return findings


def _verify_draft_flow_starts(packet,readback,keyed):
    expected={keyed.get(f"{candidate['id']}.{viewport}.{state}",{}).get('id')
        for candidate in packet['candidates']
        for viewport in (('desktop','mobile') if 'entry_states' in candidate['prototype'] else ('desktop',))
        for state in candidate.get('entry_states',[candidate['entry_state']])}
    starts=readback.get('flowStartingPoints')
    if not isinstance(starts,list) or any(not isinstance(item,dict) or not isinstance(item.get('nodeId'),str) for item in starts):
        raise ValueError('Actual prototype flow starting point readback required')
    if None in expected or len(starts)!=len(expected) or {item['nodeId'] for item in starts}!=expected:
        raise ValueError('Actual prototype flow starting points must match declared entry states and viewports')


def _verify_complete_review(packet, raw, keyed):
    schema = _facade().PRODUCTION_READBACK if packet['scope'] == 'selected-production' else schema_ids.ID['nativeDirectionReadback']
    if (raw.get('schema') != schema or raw.get('selectedPageIds') != [raw['pageId']] or 'pages' in raw
            or raw.get('coverage') != {'profile': 'full', 'complete': True}
            or raw['coverage']['complete'] is not True or not raw.get('observed_at')
            or any(raw.get(field) != packet[field] for field in ('prepared_target', 'layout_pin', 'layout_sha256'))):
        raise ValueError('Complete native review requires the full read of the pinned layout and owning page')
    for candidate in packet['candidates']:
        if 'entry_states' not in candidate['prototype'] or not candidate.get('specifications'):
            raise ValueError('Design-to-app review requires both viewport starts and connected specifications')
        _facade().require_complete_flow(candidate['graph'], candidate)
        for viewport in ('desktop', 'mobile'):
            prefix = f"{candidate['id']}.{viewport}."
            group = keyed[prefix + 'component-set']
            library = keyed['review.component-library']
            if (group['type'] != 'COMPONENT_SET' or group['parentId'] != library['id']
                    or library['type'] != 'FRAME' or library['parentId'] != raw['pageId']
                    or any(_native_visibility_findings(n, prefix) for n in (group, library))):
                raise ValueError('Shared components must belong to the visible native library: ' + prefix)
            for variant in candidate['control_styles'][viewport]:
                main = keyed[prefix + 'component.' + variant]
                if (main['type'] != 'COMPONENT' or main['parentId'] != group['id']
                        or main.get('componentSetId') != group['id'] or main['id'] not in group['componentIds']
                        or main.get('variantProperties', {}).get('Visual') != variant
                        or _native_visibility_findings(main, prefix)):
                    raise ValueError('Shared component master differs from the declared variant: ' + prefix + variant)


def _verify_static_product_button(target,specification,owner_hash,readback,nodes):
    if target.get('type')!='INSTANCE' or nodes.get(target.get('mainComponentId'),{}).get('type')!='COMPONENT' or not isinstance(target.get('reactions'),list):
        raise ValueError('Actual annotated product INSTANCE and reaction readback required: '+target.get('semanticKey',''))
    if target['reactions']:
        raise ValueError('Native product button must not acquire a prototype reaction: '+target.get('semanticKey',''))
    check_note(target,{'id':specification['id']},specification,owner_hash,readback)


def check_note(node,note,specification=None,owner_hash=None,readback=None):
    if specification is not None:
        from specification_contract import validate_specification, connected_board_reference
        from native_handoff import normalize
        current = readback or {'nodes': [node]}
        observed_nodes, parents = normalize(current)
        board_ref = connected_board_reference(observed_nodes, parents, node['id'], specification,
            page_id=current.get('pageId'), source_owner_hash=owner_hash)
        report = validate_specification(specification, node.get('specification'), native_id=node['id'],
            semantic_key=node.get('semanticKey'), source_owner_hash=owner_hash,
            annotations=node.get('annotations'), file_key=current.get('fileKey'), board_ref=board_ref)
        if not report['passed']:
            raise ValueError('Canonical readable specification differs: ' + '; '.join(report['errors'] + report['unverified']))
        prefix = '[draftmaru:' + node.get('semanticKey', '') + '] '
        if any(item.get('label', '').startswith(prefix) for item in node.get('annotations', [])):
            raise ValueError('Owned technical annotation still overlays its artwork target')
        return
    text='\n'.join(a.get('label','')for a in node.get('annotations',[]))
    for field in('purpose','behavior','result','journey','first_action','action'):
        if note.get(field)and note[field]not in text:raise ValueError('Canonical native annotation field missing: '+field)
    for state in note.get('functional_states',[]):
        if state not in text:raise ValueError('Canonical native functional state missing')
