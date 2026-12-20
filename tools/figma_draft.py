#!/usr/bin/env python3
"""Prepare and verify exploratory Figma directions. Never selects or approves one."""
import argparse
import copy
import base64
from datetime import datetime, timezone
import hashlib
from html import escape
import json
import math
import os
from pathlib import Path
import re
import sys

TOOLS=Path(__file__).resolve().parent
if str(TOOLS) not in sys.path: sys.path.insert(0,str(TOOLS))
import schema_ids
import color_values
from graph_document import canonical_sha256, clone_json, decode_json
import local_endpoint
import native_schema
import private_io


def _lazy(name):
    value = globals().get(name)
    if value is None:
        return __getattr__(name)
    return value


def _build_draft_receiver():
    from http.server import BaseHTTPRequestHandler

    class DraftReceiver(BaseHTTPRequestHandler):
        def do_OPTIONS(self):
            self.send_response(204);self.send_header('Access-Control-Allow-Origin','*');self.send_header('Access-Control-Allow-Headers','Authorization,Content-Type');self.send_header('Access-Control-Allow-Methods','POST,OPTIONS');self.end_headers()
        def do_POST(self):
            import hmac
            try:
                if self.path!='/draft-readback'or self.headers.get('Host')!=local_endpoint.host_header(self.server.server_port)or not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+self.server.capability):raise ValueError('Exact paired local draft endpoint required')
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<MAX_DRAFT_BODY_BYTES or self.headers.get('Transfer-Encoding'):raise ValueError('Bounded draft JSON required')
                raw=json.loads(self.rfile.read(length));packet=json.loads(self.server.packet.read_text())
                if not raw.get('fileKey')or packet['fileKey']and raw.get('fileKey')!=packet['fileKey']or raw.get('instance_sha256')!=packet['instance_sha256'] or raw.get('packet_sha256')!=packet['packet_sha256']:raise ValueError('Exact prepared direction-review packet required')
                stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');folder=self.server.output/stamp;write_json(folder/'readback.json',raw)
                report=verify_native_review(packet['manifest'],folder/'readback.json');write_json(folder/'receipt.json',report)
                write_json(self.server.output/'latest.json',{'folder':str(folder),'passed':report['passed'],'packet_sha256':packet['packet_sha256']})
                status=200 if report['passed']else 409
            except(ValueError,OSError,TypeError,KeyError)as error:report={'passed':False,'errors':[str(error)]};status=409
            body=json.dumps(report,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Access-Control-Allow-Origin','*');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

    return DraftReceiver


def __getattr__(name):
    if name == 'design_directions':
        import design_directions as _mod
    elif name == 'design_quality':
        import design_quality as _mod
    elif name == 'annotation_contract':
        import annotation_contract as _mod
    elif name == 'report_css':
        from report_appearance import report_css as _mod
    elif name == 'embedded_asset_warnings':
        from embedded_assets import embedded_asset_warnings as _mod
    elif name == 'render_panel':
        from plugin_panel import render_panel as _mod
    elif name == 'SECTION_TITLES':
        from specification_contract import SECTION_TITLES as _mod
    elif name == 'spec_label_prelude':
        from specification_contract import spec_label_prelude as _mod
    elif name == 'audit_draft_foundations':
        from draft_foundation_audit import audit_draft_foundations as _mod
    elif name == 'foundation_bindings':
        from draft_token_plan import foundation_bindings as _mod
    elif name == 'HTTPServer':
        from http.server import HTTPServer as _mod
    elif name == 'BaseHTTPRequestHandler':
        from http.server import BaseHTTPRequestHandler as _mod
    elif name == 'DraftReceiver':
        _mod = _build_draft_receiver()
    else:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    globals()[name] = _mod
    return _mod

PLUGIN=TOOLS.parent
HELPERS=('native_style_token_helpers.js','semantic_tokens.js','native_annotations.js','native_semantic_read.js','foundation_palette.js','design_note_board.js')
REVIEW_CATALOG='locales/review.json'
PRIVATE=Path.home()/'Library/Application Support/Figma Flow/night-editions'


def review_renderer_sources(review_source):
    sources = (*HELPERS, 'direction_review.js')
    return (*sources, REVIEW_CATALOG) if 'FLOW_REVIEW_NATIVE_MESSAGES' in review_source else sources


def read_review_renderer_sources():
    bridge = PLUGIN / 'figma-bridge'
    renderer = (bridge / 'direction_review.js').read_bytes()
    return {name: renderer if name == 'direction_review.js' else (bridge / name).read_bytes()
            for name in review_renderer_sources(renderer.decode())}


def review_renderer_hash(sources):
    return canonical_sha({name: sha(value) for name, value in sources.items()})


def review_locale(packet):
    section_titles = _lazy('SECTION_TITLES')
    locales = set()
    for candidate in packet.get('candidates', []):
        locale = candidate.get('graph', {}).get('specification_locale')
        locales.add(locale if isinstance(locale, str) and locale in section_titles else 'ko')
    return next(iter(locales)) if len(locales) == 1 else 'ko'


def review_text(catalog, key, locale, **params):
    return re.sub(r'\{(\w+)\}', lambda match: str(params.get(match[1], match[0])), catalog[key][locale])


def review_page_name(packet, catalog=None, *, localized=True):
    if catalog is None:
        catalog = json.loads((PLUGIN / 'figma-bridge' / REVIEW_CATALOG).read_bytes())
    locale = review_locale(packet) if localized else 'ko'
    mode = 'pageProduction' if packet.get('scope') == 'selected-production' else 'pageDraft'
    prefix = review_text(catalog, 'review.native.' + mode, locale)
    candidates = packet['candidates']
    title = candidates[0]['title'] if len(candidates) == 1 else review_text(catalog, 'review.native.pageCompare', locale)
    return ' · '.join((prefix, title, packet['packet_sha256'][:8]))


def sha(raw): return hashlib.sha256(raw).hexdigest()
def review_plugin_code(packet_json, helpers, review_source, *, catalog=None):
    """Keep const DRAFT first so workspace review parsing can raw-decode the packet."""
    production = ('var FLOW_PRODUCTION_SCHEMA = ' + json.dumps(PRODUCTION_SCHEMA) + ';\n'
                  'var FLOW_PRODUCTION_READBACK = ' + json.dumps(PRODUCTION_READBACK) + ';\n')
    localization = ''
    if REVIEW_CATALOG in review_renderer_sources(review_source):
        if catalog is None:
            catalog = json.loads((PLUGIN / 'figma-bridge' / REVIEW_CATALOG).read_bytes())
        native = {key: values for key, values in catalog.items() if key.startswith('review.native.')}
        localization = 'var FLOW_REVIEW_NATIVE_MESSAGES = ' + json.dumps(native, ensure_ascii=True, separators=(',', ':')) + ';\n'
    return 'const DRAFT=' + packet_json + ';\n' + _lazy('spec_label_prelude')() + production + localization + helpers + '\n' + review_source

def canonical_sha(value): return canonical_sha256(value, ensure_ascii=False)
def now(): return datetime.now(timezone.utc).isoformat()
def write_json(path,value): path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2))


def checked_review(manifest):
    directions = _lazy('design_directions')
    result=directions.validate_draft(Path(manifest),require_native_review=False)
    data=result['data']
    counts = (1,) if data.get('mode') == 'direct' else (2, 3)
    if data.get('scope')!='exploratory-only' or len(data['candidates']) not in counts:
        raise ValueError('Checked exploratory candidate count differs from the requested direction mode')
    for candidate in data['candidates']:
        for field in ('source','review','product_graph'):
            directions.current(candidate[field])
        for preview in candidate['previews']: directions.current(preview['file'])
    return data




BASE_LAYER=('id','kind','x','y','w','h')
LAYER_FIELDS={'text':BASE_LAYER+('value','size','leading','ink','font','align','letter_spacing','max_lines'),
              'rect':BASE_LAYER+('fill','radius','stroke','stroke_width','opacity','role','shadows','effects'),
              'ellipse':BASE_LAYER+('fill','stroke','stroke_width','opacity','role','shadows','effects'),
              'gradient':BASE_LAYER+('direction','stops','opacity','role'),
              'image':BASE_LAYER+('asset','fit','opacity','role')}
EFFECT_TYPES=native_schema.EFFECT_TYPES
EFFECT_ALLOWED_KEYS=set(native_schema.EFFECT_ALLOWED_KEYS)
LAYER_ROLES={'background','surface','illustration','image','divider','ornament','frame'}
IMAGE_FITS={'FILL','FIT','CROP','TILE'}
FIGMA_IMAGE_SIDE_LIMIT=4096
MAX_REFERENCE_BASE64=16_000_000
MAX_REFERENCE_PIXELS=16_000_000
MAX_THUMBNAIL_BYTES=256_000
MAX_DRAFT_BODY_BYTES=25_000_000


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
        if layer.get('asset')not in assets:raise ValueError('Pinned raster asset required at '+where)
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
            or icon.get('placement') not in ('before', 'after')
            or any(not _finite(icon.get(k)) or icon[k] <= 0 for k in ('width', 'height'))
            or not _finite(icon.get('gap')) or icon['gap'] < 0):
        raise ValueError('Pinned non-reference raster control icon with placement/width/height/gap required: ' + key)
    if _finite(style.get('maxWidth')) and _finite(style.get('paddingX')) and icon['width'] + icon['gap'] >= style['maxWidth'] - 2 * style['paddingX']:
        raise ValueError('Control icon leaves no padded label width: ' + key)


def _box_target(cid, box):
    if isinstance(box, (list, tuple)) and len(box) == 4:
        return {'id': cid, 'x': box[0], 'y': box[1], 'w': box[2], 'h': box[3]}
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
                        _lazy('design_directions').normalize_layout_grids(l['layout_grids'], l.get('width'))
                    except (ValueError, TypeError) as error:
                        problems.append(key + ': invalid layout_grids: ' + str(error))
                if 'containers' in l:
                    try:
                        directions = _lazy('design_directions')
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
                controls=set(l.get('control_boxes')or{});seen=set()
                products = l.get("product_buttons") or {}
                if not isinstance(products, dict):
                    problems.append(key + ": product_buttons must be an object")
                    products = {}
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


def _hex_map(value):
    """Compare color roles by name and value; HEX letter case is not a different color."""
    return {k:v.lower()for k,v in value.items()}if isinstance(value,dict)and all(isinstance(v,str)for v in value.values())else value


PRODUCTION_SCHEMA = 'figma-flow-native-selected-production-v1'
PRODUCTION_READBACK = 'figma-flow-native-selected-production-readback-v1'


def _production_diff(before, after, path=()):
    if before == after:
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        return [change for key in sorted(set(before) | set(after))
                for change in _production_diff(before.get(key), after.get(key), (*path, key))]
    return [{'path': list(path), 'before': before, 'after': after}]


def _production_layer_map(candidate, entry_state=None):
    candidate = clone_json(candidate)
    candidate.pop('graph', None)
    if 'layouts' in candidate:
        if not entry_state or any(layout != candidate['state_layouts'][viewport][entry_state] for viewport,layout in candidate['layouts'].items()):
            raise ValueError('Entry layouts mirror must equal canonical state layout')
        candidate.pop('layouts')
    for layouts in candidate['state_layouts'].values():
        for layout in layouts.values():
            rows = layout['layers']
            if len({row['id'] for row in rows}) != len(rows):
                raise ValueError('Unique selected-production layer IDs required')
            layout['layers'] = {row['id']: row for row in rows}
    return candidate


def _observed_production_geometry(request, path, expected):
    """Check a declared subpixel correction against its pinned actual DOM observation."""
    try:
        record = request['measurements'][path[1] + '|' + path[2]]
        data = json.loads(_lazy('design_directions').current(record['source']).read_text())
        if data.get('viewport') != path[1] or data.get('state') not in path[2]:
            return False
        if len(path) == 6 and path[3] == 'layers':
            identity = record.get('layer_ids', {}).get(path[4], path[4])
            layers = data['layers'] + [{**row, 'id':row['id']+'-raster'} for row in data.get('svg_layers', [])]
            layer = next(row for row in layers if row['id'] == identity)
            actual = layer.get(path[5])
            return actual == expected or _finite(actual) and _finite(expected) and abs(actual-expected) <= .01
        if len(path) == 5 and path[3] == 'control_boxes':
            return data['control_boxes'][path[4]] == expected
        if len(path) == 4 and path[3] in ('width','height'):
            return data[path[3]] == expected
    except (KeyError, ValueError, OSError, StopIteration, TypeError):
        return False
    return False


def _selected_production_inputs(selected, reviewed, authored, layout_path, graph_path, request_path):
    if not request_path or not graph_path:
        raise ValueError('Selected production requires pinned --change-request and --product-graph')
    directions = _lazy('design_directions')
    request = decode_json(Path(request_path).read_text())
    original_layout = directions.current(reviewed.get('native_layout') or reviewed['native_target']['layout'], Path(reviewed['project_root']))
    original = decode_json(original_layout.read_text())
    old = next(row for row in original['candidates'] if row['id'] == selected['candidate_id'])
    if authored.get('schema') != schema_ids.ID['authoredNativeProduction'] or authored.get('scope') != 'selected-production' or len(authored.get('candidates', [])) != 1:
        raise ValueError('Distinct single-candidate selected-production authored layout required')
    candidate = authored['candidates'][0]
    provenance = {'path': selected['selection_path'], 'sha256': selected['selection_sha256'],
                  'candidate_id': selected['candidate_id'], 'candidate_sha256': selected['candidate_sha256'],
                  'review_layout_sha256': sha(original_layout.read_bytes())}
    if authored.get('sourceSelection') != provenance or candidate.get('id') != selected['candidate_id']:
        raise ValueError('Production layout source selection differs from actual chosen candidate')
    graph_pin = directions.pin(graph_path)
    expected = {'schema': 'figma-flow-selected-production-change-v1', 'selection': {'path': selected['selection_path'], 'sha256': selected['selection_sha256']},
                'candidate_id': selected['candidate_id'], 'reviewed_layout': {'path': str(original_layout.resolve()), 'sha256': provenance['review_layout_sha256']},
                'production_layout': {'path': str(layout_path), 'sha256': sha(layout_path.read_bytes())}, 'production_graph': graph_pin}
    if any(request.get(key) != value for key, value in expected.items()):
        raise ValueError('Exact selected-production change-request source pins required')
    if not isinstance(request.get('categories'), list) or not request['categories'] or set(request['categories']) - {'contrast', 'sync'}:
        raise ValueError('Only explicitly authorized contrast/sync categories are supported')
    user = request.get('user', {})
    user_path = Path(user.get('path', '')).resolve()
    if not user_path.is_relative_to(directions.user_record_root().resolve()) or user_path.is_symlink() or not user_path.is_file():
        raise ValueError('Actual managed user turn required for production revision')
    message = next((row for row in directions._messages(user_path) if row['prefix_length'] == user.get('prefix_length')), None)
    directive = user.get('directive')
    human = selected.get('human', {})
    if (user_path != Path(human.get('path', '')).resolve()
            or user.get('prefix_length') < human.get('prefix_length', float('inf'))):
        raise ValueError('Production revision must come from the selected user conversation')

    if not message or message['role'] != 'user' or message['prefix_sha256'] != user.get('prefix_sha256') or not isinstance(directive, str) or len(directive.strip()) < 20 or directive not in message['text']:
        raise ValueError('Managed user prefix and literal production directive do not match')
    if any(not re.search(r'contrast|대비|명암|가독' if category == 'contrast' else r'sync|동기화|양방향|연동', directive, re.I)
           for category in request['categories']):
        raise ValueError('Managed directive must explicitly authorize each production change category')

    graph = decode_json(Path(graph_path).read_text())
    previous_graph = decode_json(directions.current(selected['product_graph']).read_text())
    if {k:v for k,v in graph.items() if k not in ('design_foundations','design_system')} != {k:v for k,v in previous_graph.items() if k not in ('design_foundations','design_system')}:
        raise ValueError('Selected graph nodes, edges, actions and prototype semantics must stay unchanged')
    if 'design_system' in graph:
        if 'sync' not in request['categories'] or 'design_system' in previous_graph and graph['design_system'] != previous_graph['design_system']:
            raise ValueError('Only explicitly authorized addition of selected-component design_system is supported')
        from graph_design_system import resolve_design_system
        resolve_design_system(graph)
        mains = {f"{selected['candidate_id']}.{viewport}.component.{variant}" for viewport,styles in candidate['control_styles'].items() for variant in styles}
        instances = {f"{selected['candidate_id']}.{edge['viewport']}.{edge['source_state']}.{edge['control_id']}" for edge in graph['draft_prototype']['bindings']}
        instances.update('review.palette.'+selected['candidate_id']+'.'+sample['component'] for sample in graph['design_foundations']['palette']['samples'])
        for component in graph['design_system']['components'].values():
            native = component.get('native', {})
            if not native.get('mainKeys') or not native.get('instanceKeys') or not set(native['mainKeys']) <= mains or not set(native['instanceKeys']) <= instances:
                raise ValueError('Production sync scope must use only selected candidate native component/instance keys')
    if candidate.get('graph') != graph_pin:
        raise ValueError('Production candidate must pin its actual production graph')
    prototype = graph['draft_prototype']
    entries = [state['id'] for state in prototype['states'] if state.get('entry')]
    entry = prototype.get('entry_state') or (entries[0] if len(entries) == 1 else prototype['states'][0]['id'])
    normalized_old, normalized_new = _production_layer_map(old, entry), _production_layer_map(candidate, entry)
    actual = _production_diff(normalized_old, normalized_new)
    declarations = request.get('changes')
    if not isinstance(declarations, list) or len({tuple(row.get('path', [])) for row in declarations}) != len(declarations):
        raise ValueError('Unique complete production delta declarations required')
    declared = {tuple(row['path']): row for row in declarations}
    if {tuple(row['path']) for row in actual} != set(declared):
        raise ValueError('Production deltas differ from declared authorization')
    new_rects = {}
    removed_surfaces = set()
    for delta in actual:
        path = tuple(delta['path']); declaration = declared[path]
        if any(declaration.get(key) != delta[key] for key in ('before', 'after')) or declaration.get('category') not in request['categories']:
            raise ValueError('Exact authorized before/after/category required')
        if declaration['category'] != 'contrast':
            raise ValueError('Sync authority does not permit visual layout edits')
        if len(path) in (5, 6) and path[0] == 'state_layouts' and path[3] == 'layers':
            viewport, state_id, layer_id = path[1], path[2], path[4]
            old_layout = old['state_layouts'][viewport][state_id]
            new_layout = candidate['state_layouts'][viewport][state_id]
            old_layers = {row['id']:row for row in old_layout['layers']}
            layer = next((row for row in new_layout['layers'] if row['id'] == layer_id), None)
            if layer is None:
                previous = old_layers.get(layer_id, {})
                if len(path) != 5 or previous.get('kind') != 'rect' or previous.get('role') != 'surface':
                    raise ValueError('Only obsolete contrast surface rectangles may be removed')
                removed_surfaces.add((viewport, state_id, layer_id))
                continue
            if len(path) == 5:
                if delta['before'] is not None or layer.get('kind') not in ('rect', 'gradient') or layer.get('role') not in ('surface','background'):
                    raise ValueError('Only a declared contrast surface may be added')
                if layer['kind'] == 'rect' and (layer.get('opacity', 1) != 1 or layer.get('fill') not in candidate['colors']):
                    raise ValueError('A backing RECT requires an opaque named fill')
                if layer['kind'] == 'gradient':
                    check_layer(layer, candidate['colors'], authored['assets'], 'authorized contrast gradient')

                targets = declaration.get('text_ids', [])
                if not targets or any(key not in old_layers or old_layers[key]['kind'] != 'text' for key in targets):
                    raise ValueError('New backing RECT must name existing text targets')
                bleed = 1 if layer.get('role') == 'background' else 0
                if layer['x'] < -bleed or layer['y'] < -bleed or layer['x'] + layer['w'] > new_layout['width']+bleed or layer['y'] + layer['h'] > new_layout['height']+bleed:
                    raise ValueError('Backing RECT exceeds its selected screen')
                for key in targets:
                    if not any(row['id'] == key for row in new_layout['layers']): raise ValueError('Selected original text cannot be removed')
                    text = old_layers[key]
                    if not (layer['x'] <= text['x'] and layer['y'] <= text['y'] and layer['x']+layer['w'] >= text['x']+text['w'] and layer['y']+layer['h'] >= text['y']+text['h']):
                        raise ValueError('Backing RECT must cover its exact existing text bounds')
                    if new_layout['layers'].index(layer) >= next(i for i,row in enumerate(new_layout['layers']) if row['id'] == key):
                        raise ValueError('Backing RECT must render behind its text')
                if layer['kind'] == 'rect':
                    new_rects[f"{selected['candidate_id']}.{viewport}.{state_id}.{layer_id}"] = layer['fill']
            elif path[-1] in ('x','y','w','h','leading') and _finite(delta['before']) and _finite(delta['after']) and abs(delta['before'] - delta['after']) <= 1 and _observed_production_geometry(request, path, delta['after']):
                pass
            elif (layer['kind'] == 'text' and path[-1] == 'w' and old_layers[layer_id].get('align', 'left') == 'left'
                  and 0 < delta['after'] <= delta['before']):
                pass
            elif not ((layer['kind'] == 'text' and path[-1] == 'ink') or (layer['kind'] in ('rect','ellipse') and path[-1] in ('fill','stroke','opacity'))):
                raise ValueError('Only existing text/backing contrast fields may change')
        elif len(path) == 2 and path[0] == 'references':
            if path[1] not in ('desktop','mobile') or not authored['assets'].get(delta['after'], {}).get('reference'):
                raise ValueError('Only pinned viewport reference screenshots may change')
        elif len(path) == 4 and path[0] == 'state_layouts' and path[3] in ('width','height') and _finite(delta['before']) and _finite(delta['after']) and abs(delta['before'] - delta['after']) <= 1 and _observed_production_geometry(request, path, delta['after']):
            pass
        elif len(path) == 4 and path[0] == 'state_layouts' and path[3] == 'control_boxes':
            raise ValueError('Individual measured control boxes must remain named')
        elif len(path) == 5 and path[0] == 'state_layouts' and path[3] == 'control_boxes' and all(_finite(a) and _finite(b) and abs(a-b)<=1 for a,b in zip(delta['before'],delta['after'])) and len(delta['before'])==len(delta['after'])==4 and _observed_production_geometry(request, path, delta['after']):
            pass
        elif not (len(path) == 4 and path[0] == 'control_styles' and path[-1] in ('fill','ink','stroke')):
            raise ValueError('Selected production cannot change art, text, fonts, geometry or behavior')
    for viewport, layouts in old['state_layouts'].items():
        for state_id, layout in layouts.items():
            old_ids = [row['id'] for row in layout['layers'] if (viewport, state_id, row['id']) not in removed_surfaces]
            if [row['id'] for row in candidate['state_layouts'][viewport][state_id]['layers'] if row['id'] in old_ids] != old_ids:
                raise ValueError('Original selected layers and relative order must remain intact')
    old_foundations = previous_graph['design_foundations']; new_foundations = graph['design_foundations']
    if {k:v for k,v in old_foundations.items() if k != 'roles'} != {k:v for k,v in new_foundations.items() if k != 'roles'} or len(old_foundations['roles']) != len(new_foundations['roles']):
        raise ValueError('Only new actual color consumers may extend selected foundations')
    for before, after in zip(old_foundations['roles'], new_foundations['roles']):
        b, a = copy.deepcopy(before), copy.deepcopy(after)
        old_bindings = b.get('native', {}).pop('bindings', []); new_bindings = a.get('native', {}).pop('bindings', [])
        if b != a or new_bindings[:len(old_bindings)] != old_bindings:
            raise ValueError('Selected foundation values and original consumers must be preserved')
        for binding in new_bindings[len(old_bindings):]:
            if before['kind'] != 'color' or binding.get('field') != 'fills' or new_rects.get(binding.get('key')) != before['token'].split('/')[-1]:
                raise ValueError('New foundation consumers must be authorized backing RECT fills')
    reference_changes = request.get('reference_assets', {})
    for name, asset in authored.get('assets', {}).items():
        previous = original['assets'].get(name)
        actual_path = (layout_path.parent/asset['path']).resolve()
        previous_path = (original_layout.parent/previous['path']).resolve() if previous else None
        if previous and {k:v for k,v in asset.items() if k != 'path'} == {k:v for k,v in previous.items() if k != 'path'}:
            continue
        if not previous or not previous.get('reference') or asset.get('reference') is not True or 'contrast' not in request['categories']:
            raise ValueError('Production must reuse the exact previously reviewed art assets')
        if {k:v for k,v in asset.items() if k not in ('path','sha256')} != {k:v for k,v in previous.items() if k not in ('path','sha256')}:
            raise ValueError('Reference replacement may only change screenshot file/hash')
        if reference_changes.get(name) != {'before':directions.pin(previous_path),'after':directions.pin(actual_path)}:
            raise ValueError('Exact original/new screenshot reference pins required')
    if any(name not in authored['assets'] or not authored['assets'][name].get('reference') for name in reference_changes):
        raise ValueError('Reference authority cannot replace campaign art')
    return provenance, graph_pin, directions.pin(request_path)


def _reachable(edges, starts):
    found, todo = set(starts), list(starts)
    while todo:
        for other in edges.get(todo.pop(), ()):
            if other not in found:
                found.add(other)
                todo.append(other)
    return found


def _review_prototype(graph, *, complete=False):
    prototype = graph.get('draft_prototype')
    if not isinstance(prototype, dict) or not prototype.get('states') or not prototype.get('bindings'):
        raise ValueError('Canonical native draft prototype states/returns required')
    states = {state['id']: state for state in prototype['states']}
    if len(states) != len(prototype['states']):
        raise ValueError('Unique canonical review states required')
    marked = [key for key, state in states.items() if state.get('entry')]
    entry = prototype.get('entry_state') or (marked[0] if marked else next(iter(states)))
    if len(marked) > 1 or entry not in states:
        raise ValueError('Unambiguous declared entry state required')
    starts = prototype.get('entry_states', [entry])
    if (not isinstance(starts, list) or any(not isinstance(key, str) or not key.strip() or key not in states for key in starts)
            or len(set(starts)) != len(starts) or entry not in starts):
        raise ValueError('Unique existing entry_states including entry_state required')
    notes = _lazy('annotation_contract').derive_notes(graph)
    controls = {(note['action'], note['control_id']): note for note in notes if note['kind'] == 'action'}
    nodes = {node['id']: node for node in graph['nodes']}
    for state in states.values():
        if nodes.get(state['id'], {}).get('type') != 'state' or nodes.get(state['screen'], {}).get('type') != 'screen':
            raise ValueError('State/screen must be canonical')
    action_notes = {}
    for edge in prototype['bindings']:
        src, dst = edge['source_state'], edge['target_state']
        if src == dst:
            raise ValueError('Native NAVIGATE requires a different target state: ' + src)
        if src not in states or dst not in states or edge['viewport'] not in ('desktop', 'mobile'):
            raise ValueError('Canonical per-viewport prototype edge required')
        note = controls.get((edge['action'], edge['control_id']))
        if not note:
            raise ValueError('Control does not match canonical annotation')
        action_notes[edge['action'] + '|' + edge['control_id']] = note
    for viewport in ('desktop', 'mobile'):
        forward, reverse = {}, {}
        for edge in prototype['bindings']:
            if edge['viewport'] == viewport:
                forward.setdefault(edge['source_state'], []).append(edge['target_state'])
                reverse.setdefault(edge['target_state'], []).append(edge['source_state'])
        if _reachable(forward, starts) != set(states) or _reachable(reverse, starts) != set(states):
            raise ValueError('Every canonical state must be reachable from and return to a declared entry state in each viewport')
        if complete:
            for start in starts:
                reachable = _reachable(forward, [start])
                if len(reachable) < 2 or not reachable <= _reachable(reverse, [start]):
                    raise ValueError(f'{viewport}: every flow needs a click path and return to its own start: {start}')
    return states, entry, starts, notes, action_notes


def _review_specifications(graph, digest=None):
    from specification_contract import derive_specifications
    rows = derive_specifications(graph, source_graph_sha256=digest)
    if any(spec['trace']['status'] != 'complete' for spec in rows):
        raise ValueError('Readable specifications need current graph requirement, acceptance and test links before native preparation')
    return {spec['id']: spec for spec in rows}


def _shared_component_roles(graph, source, states, nodes):
    foundations = graph['design_foundations']
    samples = foundations['palette']['samples']
    if len(samples) < 2 or len({sample['component'] for sample in samples}) != len(samples):
        raise ValueError('Design-to-app review requires a shared component palette with distinct examples')
    for sample in samples:
        action = nodes[sample['action']]
        if (nodes[sample['component']]['type'] != 'component' or action['type'] != 'action'
                or sample['variant'] != action['annotation']['visual_variant'] or sample['state'] not in states):
            raise ValueError('Component palette must reference canonical actions, variants and states')
    variants = {sample['variant'] for sample in samples}
    roles = {role['token']: role['kind'] for role in foundations['roles']}
    bound = {(target['key'], roles[role['token']]) for role in _lazy('foundation_bindings')(source, graph)
             for target in role['bindings']}
    for viewport in ('desktop', 'mobile'):
        for variant in source['control_styles'][viewport]:
            main = f"{source['id']}.{viewport}.component.{variant}"
            if variant not in variants or (main, 'spacing') not in bound or (main + '.label', 'typography') not in bound:
                raise ValueError('Shared component needs palette, spacing and typography roles: ' + main)
    return bound


def require_complete_flow(graph, source):
    if not source:
        raise ValueError('Design-to-app review requires a pinned, authored native layout')
    try:
        states, _, _, notes, action_notes = _review_prototype(graph, complete=True)
        specs = _review_specifications(graph)
        nodes = {node['id']: node for node in graph['nodes']}
        screens = {note['id'] for note in notes if note['kind'] == 'screen'}
        if len(screens) < 2 or screens != {state['screen'] for state in states.values()}:
            raise ValueError('Design-to-app prototype must cover every screen and at least two distinct screens')
        if set(states) != {key for key, node in nodes.items() if node['type'] == 'state'}:
            raise ValueError('Design-to-app prototype omits canonical states')
        bound = _shared_component_roles(graph, source, states, nodes)
        required = {(node['id'], target) for node in nodes.values() if node['type'] == 'action'
                    for target in node.get('target_ids', []) if target in screens or target in states}
        for viewport in ('desktop', 'mobile'):
            layouts = source['state_layouts'][viewport]
            if set(layouts) != set(states):
                raise ValueError('Exact canonical states required in every viewport')
            covered, destinations = set(), set()
            for edge in graph['draft_prototype']['bindings']:
                if edge['viewport'] != viewport:
                    continue
                src, dst = edge['source_state'], edge['target_state']
                action = nodes[edge['action']]
                note = action_notes[edge['action'] + '|' + edge['control_id']]
                targets = {dst, states[dst]['screen']} & set(action['target_ids'])
                if (note['screen_id'] != states[src]['screen'] or action.get('source_state', src) != src or not targets
                        or edge['control_id'] not in layouts[src]['control_boxes']):
                    raise ValueError('Prototype control must follow its canonical source and destination: ' + note['id'])
                covered.add(note['id'])
                destinations.update((edge['action'], target) for target in targets)
            for state, layout in layouts.items():
                key = f"{source['id']}.{viewport}.{state}."
                if not any(layer['kind'] == 'text' and (key + layer['id'], 'typography') in bound for layer in layout['layers']):
                    raise ValueError('Each screen needs editable text using shared typography: ' + key)
                for control, button in layout.get('product_buttons', {}).items():
                    spec = specs.get(button.get('specification_id'), {})
                    if (spec.get('kind') != 'action' or spec['target_id'] != control
                            or spec['screen_id'] != states[state]['screen']):
                        raise ValueError('Product button needs a linked current-screen specification: ' + control)
                    covered.add(spec['id'])
            missing = set(specs) - screens - covered
            if missing:
                raise ValueError(f'{viewport}: unrepresented graph actions: ' + ', '.join(sorted(missing)))
            if required - destinations:
                raise ValueError(f'{viewport}: missing prototype destinations: {sorted(required - destinations)}')
    except (KeyError, AttributeError, TypeError, IndexError) as error:
        raise ValueError(f'Incomplete canonical design-to-app graph or native layout: {error}') from error


def make_packet(manifest,layout_path=None,file_key=None,*,selection_path=None,product_graph=None,change_request=None):
    directions = _lazy('design_directions')
    quality_mod = _lazy('design_quality')
    selected = directions.require_selected(selection_path) if selection_path else None
    if selected:
        if manifest and Path(manifest).resolve() != Path(selected['draft_path']).resolve(): raise ValueError('Production selection and review manifest differ')
        manifest = selected['draft_path']
    data=checked_review(manifest)
    reviewed = data
    app_review = directions._app_review(reviewed)
    if selected:
        data = copy.deepcopy(data); data['candidates'] = [row for row in data['candidates'] if row['id'] == selected['candidate_id']]
    packet_hash=directions.review_packet_sha256(reviewed)
    content=decode_json(directions.current(data['content']).read_text())
    root=Path(data['project_root']).resolve();layout_record=data.get('native_layout')or data.get('native_target',{}).get('layout')
    if not layout_record:raise ValueError('Checked review must pin its owned authored native layout before packaging')
    pinned_layout=directions.current(layout_record,root).resolve()
    layout_path=Path(layout_path or pinned_layout).resolve()
    if not selected and layout_path!=pinned_layout:raise ValueError('Explicit layout differs from immutable reviewed layout pin')
    if root not in layout_path.parents: raise ValueError('Authored layout must belong to the reviewed project')
    authored=decode_json(layout_path.read_text());layout_hash=sha(layout_path.read_bytes())
    if not selected and (authored.get('schema')!=quality_mod.LAYOUT_SCHEMA or authored.get('scope')!='exploratory-only'):raise ValueError('Explicit exploratory native layout required')
    provenance = graph_pin = request_pin = None
    if selected:
        provenance, graph_pin, request_pin = _selected_production_inputs(selected, reviewed, authored, layout_path, product_graph, change_request)
        quality = quality_mod.evaluate(authored, layout_dir=root)
        if not quality['passed']:
            raise ValueError(quality_mod.blocking_summary(quality, layout_path))

        data['candidates'][0]['product_graph'] = graph_pin
        source = authored['candidates'][0]
        for preview in data['candidates'][0]['previews']:
            name = source.get('references', {}).get(preview['viewport'])
            if name not in authored['assets'] or authored['assets'][name].get('reference') is not True: raise ValueError('Production reference screenshot required')
            preview['file'] = directions.pin((layout_path.parent/authored['assets'][name]['path']).resolve())
    problems=layout_errors(authored)
    if problems:raise ValueError('Authored layout invalid ('+str(len(problems))+'):\n- '+'\n- '.join(problems))
    target=data.get('native_target',{'mode':'current-design-file'})
    if target.get('mode')not in ('current-design-file','exact-file'):raise ValueError('Explicit current-design-file or exact-file native target required')
    if target['mode']=='exact-file':
        if file_key and file_key!=target.get('file_key'):raise ValueError('Explicit target differs from reviewed exact file')
        file_key=target.get('file_key')
    if file_key and not local_endpoint.FILE_KEY_SLUG_RE.fullmatch(file_key):raise ValueError('Safe exact target file key required')
    prepared_target={'mode':'exact-file','file_key':file_key}if file_key else{'mode':'current-design-file'}
    native_candidates={c['id']:c for c in authored['candidates']}
    if set(native_candidates)!={c['id']for c in data['candidates']}:raise ValueError('Layout candidate identities must match reviewed candidates')
    candidates=[];assets={};pins=[]
    for candidate in data['candidates']:
        graph=decode_json(directions.current(candidate['product_graph']).read_text());prototype=graph.get('draft_prototype')
        states, entry, entry_states, notes, action_notes = _review_prototype(graph)
        if app_review:
            prototype = {**prototype, 'entry_states': entry_states}
        foundations=graph['design_foundations']
        if len((foundations.get('palette')or{}).get('samples')or[])<2:raise ValueError('Documented primary/secondary samples required: '+candidate['id'])
        colors={r['token'].split('/')[-1]:r['value']for r in foundations['roles']if r['kind']=='color'}
        source=native_candidates[candidate['id']]
        if source['graph']['sha256']!=candidate['product_graph']['sha256']or _hex_map(source.get('colors'))!=_hex_map(colors):raise ValueError('Authored layout graph/color roles mismatch')
        if not source.get('fonts')or not source.get('control_styles'):raise ValueError('Exact configured native fonts/control styles required')
        specification_rows={}
        if data.get('mode') in ('direct', 'compare'):
            specification_rows = _review_specifications(graph, candidate['product_graph']['sha256'])
        for viewport in ('desktop','mobile'):
            for state_id,layout in(source.get('state_layouts',{}).get(viewport,{})or{}).items():
                for control_id,button in(layout.get('product_buttons')or{}).items():
                    if 'specification_id' not in button:continue
                    spec_id=button['specification_id']
                    if not isinstance(spec_id,str) or not spec_id.strip():raise ValueError('Nonempty product button specification_id required: '+control_id)
                    spec=specification_rows.get(spec_id)
                    bound=any(edge['action']==spec_id or edge['control_id']==control_id for edge in prototype['bindings'])
                    if not spec or spec.get('screen_id')!=states[state_id]['screen'] or spec.get('kind')!='action' or spec.get('meaning',{}).get('action')!=spec_id or spec.get('target_id')!=control_id or bound:raise ValueError('Product button specification must reference its unbound current-screen graph action: '+control_id)
        for viewport in ('desktop','mobile'):
            if set(source['state_layouts'][viewport])!=set(states):raise ValueError('Exact canonical states required in every viewport')
            for state_id,state_layout in source['state_layouts'][viewport].items():
                if 'layout_grids' in state_layout:
                    state_layout['layout_grids'] = directions.normalize_layout_grids(state_layout['layout_grids'], state_layout.get('width'))
                if 'containers' in state_layout:
                    targets = _container_targets(state_layout)
                    if any(isinstance(c, dict) and ('origin' in c or (isinstance(c.get('layout'), dict) and c['layout'].get('auto_solve'))) for c in state_layout['containers']):
                        solved = directions.solve_container_geometry({**state_layout, 'layers': targets})
                        solved_by_id = {row['id']: row for row in solved['layers']}
                        for layer in state_layout['layers']:
                            row = solved_by_id.get(layer['id'])
                            if row is not None:
                                layer['x'] = row['x']
                                layer['y'] = row['y']
                        for cid in list(state_layout['control_boxes']):
                            row = solved_by_id.get(cid)
                            if row is not None:
                                state_layout['control_boxes'][cid] = [row['x'], row['y'], row['w'], row['h']]
                        for cid, button in (state_layout.get('product_buttons') or {}).items():
                            row = solved_by_id.get(cid)
                            if row is not None:
                                button['box'] = [row['x'], row['y'], row['w'], row['h']]
                        state_layout['containers'] = directions.normalize_layer_containers(solved)['containers']
                    else:
                        state_layout['containers'] = directions.normalize_layer_containers({**state_layout, 'layers': targets})['containers']
                expected_controls={e['control_id']for e in prototype['bindings']if e['viewport']==viewport and e['source_state']==state_id}
                if set(state_layout['control_boxes'])!=expected_controls:raise ValueError('Exact state control layout required')
                if not any(l['kind']=='text'for l in state_layout['layers']):raise ValueError('Editable text required; screenshots-only review is invalid')
                for layer in state_layout['layers']:
                    check_layer(layer,source['colors'],authored['assets'],f"{candidate['id']}.{viewport}.{state_id}")
                    if layer['kind']=='image'and authored['assets'][layer['asset']].get('reference'):raise ValueError('Browser screenshots may only be separate labeled references')
        refs={}
        for preview in candidate['previews']:
            names=[name for name,record in authored['assets'].items()if record.get('reference')and record['sha256']==preview['file']['sha256']]
            if len(names)!=1:raise ValueError('Exact labeled raster reference required')
            refs[preview['viewport']]=names[0]
        c={**source,'id':candidate['id'],'title':candidate['title'],'sha256':candidate['sha256'],'graph':graph,'notes':notes,'action_notes':action_notes,'action_labels':{node['id']:node['title']for node in graph['nodes']if node['type']=='action'},'foundations':foundations,'colors':colors,'prototype':prototype,'entry_state':entry,'entry_states':entry_states,'references':refs}
        if data.get('mode') in ('direct', 'compare'):
            c['specifications'] = specification_rows
        c['foundationBindings'] = _lazy('foundation_bindings')(source, graph)
        candidates.append(c)
    used_assets = None
    if selected:
        used_assets = {name for candidate in candidates for name in candidate['references'].values()}
        for candidate in candidates:
            used_assets.update(layer['asset'] for layouts in candidate['state_layouts'].values() for layout in layouts.values() for layer in layout['layers'] if layer['kind'] == 'image')
            used_assets.update(style['icon']['asset'] for styles in candidate['control_styles'].values() for style in styles.values() if style.get('icon'))
    for name,record in authored['assets'].items():
        if used_assets is not None and name not in used_assets: continue
        path=(layout_path.parent/record['path']).resolve()
        if root not in path.parents or path.is_symlink()or not path.is_file():raise ValueError('Pinned owned draft asset required')
        raw=path.read_bytes()
        if sha(raw)!=record['sha256']:raise ValueError('Pinned owned draft asset required')
        _check_native_raster(raw, name)
        assets[name]=base64.b64encode(raw).decode();pins.append({'path':str(path),'sha256':record['sha256']})
    importer_hash = review_renderer_hash(read_review_renderer_sources())
    instance_hash=canonical_sha({'packet':packet_hash,'layout':layout_hash,'fileKey':file_key,'importer':importer_hash})
    packet = {'schema':schema_ids.ID['nativeDirectionReview'],'scope':'exploratory-only','production_admitted':False,'fileKey':file_key,'prepared_target':prepared_target,'instance_sha256':instance_hash,'importer_sha256':importer_hash,'layout_sha256':layout_hash,'layout_pin':{'path':str(layout_path),'sha256':layout_hash},'packet_sha256':packet_hash,'manifest':str(Path(manifest).resolve()),'candidate_pins':{c['id']:c['sha256']for c in candidates},'content':content,'candidates':candidates,'assets':assets,'input_pins':pins,'prepared_at':now(),'execution_status':'prepared-not-executed','boundary':'Reference images are raster; authored titles/body/controls/role palette are native editable nodes. No approval, final asset batch or reservation.'}
    token_modes = authored.get('token_modes') if 'token_modes' in authored else authored.get('modes')
    if token_modes:
        packet['modes'] = list(token_modes)
    if app_review:
        packet['require_complete_flow'] = True
    if selected:
        packet.update(schema=PRODUCTION_SCHEMA, scope='selected-production', production_admitted=True,
            sourceSelection=provenance, production_graph=graph_pin, change_request=request_pin,
            excluded_candidates=[row['id'] for row in reviewed['candidates'] if row['id'] != selected['candidate_id']],
            boundary='Selected production authoring from exact reviewed art/layout plus pinned authorized contrast changes. Native readback is required; not a new design approval.')
        packet['packet_sha256'] = canonical_sha({'review': packet_hash, 'selection': provenance, 'graph': graph_pin, 'changes': request_pin})
        packet['instance_sha256'] = canonical_sha({'packet': packet['packet_sha256'], 'layout': layout_hash, 'fileKey': file_key, 'importer': importer_hash})
    return packet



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
        if not observed or sha(observed) != sha(expected):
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
            _lazy('design_quality')._intersection(tuple(authored[field] for field in ('x', 'y', 'w', 'h')), control_source) == 0)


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
    if node.get('type') != 'RECTANGLE' or node.get('parentId') != parent.get('id') or box is None:
        add('control-icon-missing', 'Read the pinned raster icon inside the reusable control.')
        return findings
    findings.extend(_native_visibility_findings(node, key + '.icon'))
    fills = node.get('fills')
    paint = fills[0] if isinstance(fills, list) and len(fills) == 1 and isinstance(fills[0], dict) else {}
    if (paint.get('type') != 'IMAGE' or not paint.get('imageHash') or paint.get('scaleMode') != 'FIT'
            or paint.get('visible', True) is not True or paint.get('opacity', 1) != 1
            or node.get('controlIconAsset') != spec['asset']):
        add('control-icon-asset', 'Restore the exact pinned raster IMAGE paint with FIT scale mode.')
    try:
        observed = base64.b64decode(node.get('iconImageBytes', ''), validate=True)
        expected = base64.b64decode((assets or {})[spec['asset']], validate=True)
        if not observed or sha(observed) != sha(expected):
            raise ValueError('Raster bytes differ')
    except (ValueError, TypeError, KeyError):
        add('control-icon-asset', 'Read actual image bytes matching the pinned packet asset.')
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
        expected_grids = _lazy('design_directions').normalize_layout_grids(layout['layout_grids'], layout.get('width'))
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
        allows_bleed = not is_text and layer.get("role") in _lazy('design_quality').BLEED_ROLES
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

    quality_mod = _lazy('design_quality')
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

def _attested_review_packet(manifest_path, raw):
    packet = make_packet(manifest_path, raw.get('layout_pin', {}).get('path'), raw.get('prepared_target', {}).get('file_key'))
    # The sidecar preserves the actual selected manifest bytes and its original human hash.
    sidecar = Path(manifest_path).resolve().parent / 'renderer-snapshot.json'
    if not sidecar.exists():
        return packet
    directions = _lazy('design_directions')
    snapshot = json.loads(directions.current(directions.pin(sidecar)).read_text())
    source_records = snapshot.get('sources', {})
    if (snapshot.get('schema') != schema_ids.ID['nativeRendererSnapshot']
            or not isinstance(source_records, dict) or 'direction_review.js' not in source_records):
        raise ValueError('Exact historical renderer source set required')
    renderer = directions.current(source_records['direction_review.js']).read_bytes()
    names = review_renderer_sources(renderer.decode())
    if set(source_records) != set(names):
        raise ValueError('Exact historical renderer source set required')
    sources = {name: directions.current(source_records[name]).read_bytes() for name in names}
    original = json.loads(directions.current(snapshot['packet']).read_text())
    if original.get('schema') != schema_ids.ID['nativeDirectionReview'] or original.get('scope') != 'exploratory-only' or original.get('production_admitted') is not False:
        raise ValueError('Historical snapshot must be an original exploratory review packet')
    if original['importer_sha256'] != review_renderer_hash(sources):
        raise ValueError('Historical renderer implementation digest differs from exact archived sources')
    catalog = json.loads(sources[REVIEW_CATALOG]) if REVIEW_CATALOG in sources else None
    code = review_plugin_code(json.dumps(original, ensure_ascii=False), '\n'.join(sources[name].decode() for name in HELPERS), renderer.decode(), catalog=catalog)
    if directions.current(snapshot['code']).read_bytes() != code.encode():
        raise ValueError('Historical generated code does not exactly contain its attested packet and sources')
    instance = canonical_sha({'packet':original['packet_sha256'],'layout':original['layout_sha256'],'fileKey':original['fileKey'],'importer':original['importer_sha256']})
    if original['instance_sha256'] != instance:
        raise ValueError('Historical renderer instance digest is invalid')
    packet['prepared_at'] = original['prepared_at']
    ignored = {'importer_sha256', 'instance_sha256'}
    if {k:v for k,v in packet.items() if k not in ignored} != {k:v for k,v in original.items() if k not in ignored}:
        raise ValueError('Historical renderer logical candidate/layout/font/art/graph contract differs from current reviewed inputs')
    if raw.get('instance_sha256') != instance:
        raise ValueError('Actual readback does not belong to the attested original renderer')
    return original


def _verify_draft_flow_starts(packet,readback,keyed):
    expected={keyed.get(f"{candidate['id']}.{viewport}.{state}",{}).get('id')
        for candidate in packet['candidates']
        for viewport in (('desktop','mobile') if 'entry_states' in candidate['prototype'] else ('desktop',))
        for state in candidate.get('entry_states',[candidate['entry_state']])}
    starts=readback.get('flowStartingPoints')
    if not isinstance(starts,list) or any(not isinstance(item,dict) or not isinstance(item.get('nodeId'),str) for item in starts):
        raise ValueError('Actual Figma flow starting point readback required')
    if None in expected or len(starts)!=len(expected) or {item['nodeId'] for item in starts}!=expected:
        raise ValueError('Actual Figma flow starting points must match declared entry states and viewports')


def _verify_complete_review(packet, raw, keyed):
    schema = PRODUCTION_READBACK if packet['scope'] == 'selected-production' else schema_ids.ID['nativeDirectionReadback']
    if (raw.get('schema') != schema or raw.get('selectedPageIds') != [raw['pageId']] or 'pages' in raw
            or raw.get('coverage') != {'profile': 'full', 'complete': True}
            or raw['coverage']['complete'] is not True or not raw.get('observed_at')
            or any(raw.get(field) != packet[field] for field in ('prepared_target', 'layout_pin', 'layout_sha256'))):
        raise ValueError('Complete native review requires the full read of the pinned layout and owning page')
    for candidate in packet['candidates']:
        if 'entry_states' not in candidate['prototype'] or not candidate.get('specifications'):
            raise ValueError('Design-to-app review requires both viewport starts and connected specifications')
        require_complete_flow(candidate['graph'], candidate)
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


def _verify_native_packet(packet,readback_path,*,complete_flow=False):
    report={'passed':False,'errors':[],'scope':packet['scope'],'production_admitted':packet['production_admitted'],'evidence':'supplied-native-readback-not-origin-authentication','screens':[],'layout_findings':[],'annotation_checks':[],'foundation_checks':[],'prototype_checks':[],'return_checks':[],'design_note_board_checks':[],'dev_mode_required':False}
    try:
        raw=json.loads(Path(readback_path).read_text())
        if isinstance(raw,dict) and raw.get('schema')==schema_ids.ID['nativeGeometryFailure']:
            raise ValueError('Native geometry failure diagnostics are not an admissible readback')
        nodes, keyed = _native_readback_nodes(raw, packet)
        if not raw.get('fileKey')or packet['fileKey']and raw.get('fileKey')!=packet['fileKey']or raw.get('instance_sha256')!=packet['instance_sha256'] or raw.get('packet_sha256')!=packet['packet_sha256'] or raw.get('candidate_pins')!=packet['candidate_pins'] or raw.get('scope')!=packet['scope']or raw.get('production_admitted')is not packet['production_admitted'] or raw.get('approved')is True: raise ValueError('Exact current checked draft inputs/file/scope required')
        if packet['scope'] == 'selected-production':
            if raw.get('schema') != PRODUCTION_READBACK or raw.get('sourceSelection') != packet['sourceSelection'] or raw.get('production_graph') != packet['production_graph'] or raw.get('change_request') != packet['change_request']:
                raise ValueError('Selected production native source/scope attestation missing')
            if set(raw.get('noteFrames', {})) != set(packet['candidate_pins']) or set(raw.get('palettes', {})) != set(packet['candidate_pins']):
                raise ValueError('Production page must contain only selected candidate notes and palette')
            for node in nodes.values():
                key = node.get('semanticKey') or node.get('key') or ''
                if any(key.startswith(other+'.') or key.startswith('review.palette.'+other+'.') for other in packet['excluded_candidates']):
                    raise ValueError('Unselected candidate found in production page')
        page=nodes.get(raw.get('pageId'),{});report.update(file_key=raw['fileKey'],page_id=raw['pageId'],packet_sha256=raw['packet_sha256'])
        if page.get('type')!='PAGE' or raw.get('page_owner')!=packet['instance_sha256']: raise ValueError('Owned draft root page required')
        complete_flow = complete_flow or packet.get('require_complete_flow') is True
        if complete_flow:
            _verify_complete_review(packet, raw, keyed)
        for candidate in packet['candidates']:
            for viewport in ('desktop', 'mobile'):
                for state in candidate['prototype']['states']:
                    key = f"{candidate['id']}.{viewport}.{state['id']}"
                    frame = keyed.get(key)
                    if not frame or frame.get('type') != 'FRAME':
                        report['layout_findings'].append({
                            'code': 'frame-missing', 'layer': key,
                            'message': 'Read the actual editable screen frame inside the owned review page.',
                        })
                        continue
                    if frame and frame.get('type') == 'FRAME':
                        report['layout_findings'].extend(
                            native_screen_findings(candidate, viewport, state['id'], frame, keyed, page_id=raw['pageId'], assets=packet.get('assets', {}))
                        )
        for candidate in packet['candidates']:
            for viewport, styles in candidate['control_styles'].items():
                for variant, style in styles.items():
                    key = candidate['id'] + '.' + viewport + '.component.' + variant
                    report['layout_findings'].extend(_native_control_fill_findings(keyed.get(key, {}), style, key))
            for sample in candidate.get('foundations', {}).get('palette', {}).get('samples', []):
                style = candidate['control_styles']['desktop'][sample['variant']]
                key = 'review.palette.' + candidate['id'] + '.' + sample['component']
                parent = keyed.get(key, {})
                report['layout_findings'].extend(_native_control_fill_findings(parent, style, key))
                main_key = candidate['id'] + '.desktop.component.' + sample['variant']
                report['layout_findings'].extend(_native_palette_label_findings(parent, keyed.get(key + '.label', {}), keyed.get(main_key, {}), keyed.get(main_key + '.label', {}), keyed.get(candidate['id'] + '.desktop.component-set', {}), candidate['action_labels'][sample['action']], key))
                if style.get('icon'):
                    report['layout_findings'].extend(_native_control_icon_findings(parent, keyed.get(key + '.label', {}), keyed.get(key + '.icon'), style, key, packet.get('assets', {})))
        if report['layout_findings']:
            report['errors'].extend(
                f"{finding['layer']}: {finding['code']}: {finding['message']}"
                for finding in report['layout_findings']
            )
            return report
        _verify_draft_flow_starts(packet,raw,keyed)
        for candidate in packet['candidates']:
            notes={n['id']:n for n in candidate['notes']};states={s['id']:s for s in candidate['prototype']['states']}
            for viewport in ('desktop','mobile'):
                for state in states.values():
                    key=f"{candidate['id']}.{viewport}.{state['id']}";node=keyed.get(key)
                    if not node or node.get('type')!='FRAME': raise ValueError('Actual editable draft frame missing: '+key)
                    for layer in candidate['state_layouts'][viewport][state['id']]['layers']:
                        actual=keyed.get(key+'.'+layer['id'])
                        if layer['kind']=='text':
                            expected_font=candidate['fonts'][layer.get('font','body')];actual_font=(actual or{}).get('fontName',{})
                            if not actual or actual.get('type')!='TEXT'or actual.get('characters')!=layer['value']or any(actual_font.get(field)!=expected_font[field]for field in ('family','style'))or any(actual_font.get('variationSettings',{}).get(axis)!=value for axis,value in expected_font.get('variationSettings',{}).items())or abs(actual.get('fontSize',0)-layer['size'])>.001:raise ValueError('Actual editable text/font differs from authored layout: '+key+'.'+layer['id'])
                        elif layer['kind']in('rect','ellipse'):
                            expected_type='RECTANGLE'if layer['kind']=='rect'else'ELLIPSE'
                            if not actual or actual.get('type')!=expected_type:raise ValueError('Actual editable native shape missing: '+key+'.'+layer['id'])
                            checks=[('opacity',layer.get('opacity',1))]
                            if layer['kind']=='rect'and layer.get('radius'):checks.append(('cornerRadius',layer['radius']))
                            if 'stroke'in layer:checks.append(('strokeWeight',layer['stroke_width']))
                            for field,expected in checks:
                                observed=actual.get(field,1 if field=='opacity'else None)
                                if not _finite(observed)or abs(observed-expected)>.001:raise ValueError('Native shape '+field+' differs from authored layout: '+key+'.'+layer['id'])
                            if 'stroke'in layer and not any(paint.get('type')=='SOLID'and paint.get('visible',True)for paint in actual.get('strokes',[])or[]):raise ValueError('Native shape stroke missing: '+key+'.'+layer['id'])
                        elif layer['kind']=='gradient':
                            fills=(actual or{}).get('fills');paint=fills[0]if isinstance(fills,list)and fills and isinstance(fills[0],dict)else{}
                            if paint.get('type')!='GRADIENT_LINEAR'or len(paint.get('gradientStops',[]))!=len(layer['stops']):raise ValueError('Editable native source gradient missing')
                            for stop,expected in zip(paint['gradientStops'],layer['stops']):
                                rgb_value={k:int(expected['color'][offset:offset+2],16)/255 for k,offset in [('r',1),('g',3),('b',5)]};rgb_value['a']=expected['opacity']
                                if abs(stop['position']-expected['position'])>.0001 or any(abs(stop['color'][k]-v)>.0001 for k,v in rgb_value.items()):raise ValueError('Native gradient differs from authored source stops')
                    note = notes[state['screen']]
                    spec = candidate['specifications'][note['id']] if 'specifications' in candidate else None
                    check_note(node,note,spec,packet['instance_sha256'],raw);report['screens'].append({'key':key,'id':node['id'],'viewport':viewport,'state':state['id']})
                for edge in [e for e in candidate['prototype']['bindings']if e['viewport']==viewport]:
                    src=f"{candidate['id']}.{viewport}.{edge['source_state']}";target=keyed[f"{candidate['id']}.{viewport}.{edge['target_state']}"]
                    node=keyed.get(src+'.'+edge['control_id']);note=candidate['action_notes'][edge['action']+'|'+edge['control_id']]
                    if not node or node.get('type')!='INSTANCE' or nodes.get(node.get('mainComponentId'),{}).get('type')!='COMPONENT': raise ValueError('Real reusable control missing')
                    spec = candidate['specifications'][note['id']] if 'specifications' in candidate else None
                    check_note(node,note,spec,packet['instance_sha256'],raw);report['annotation_checks'].append({'key':node['semanticKey'],'action':edge['action'],'states':note['functional_states']})
                    actions=[a for r in node.get('reactions',[])for a in r.get('actions',[])if r.get('trigger',{}).get('type')=='ON_CLICK']
                    if complete_flow and (len(actions) != 1 or len(node['reactions']) != 1
                                          or node.get('componentSetId') != keyed[f"{candidate['id']}.{viewport}.component-set"]['id']):
                        raise ValueError('Expected one native click on the declared component instance: ' + node['semanticKey'])
                    if not any(a.get('type')=='NODE'and a.get('navigation')=='NAVIGATE'and a.get('destinationId')==target['id']for a in actions): raise ValueError('Exact native click destination missing: '+node['semanticKey'])
                    item={'source':node['id'],'destination':target['id'],'action':edge['action']};report['prototype_checks'].append(item)
                    if edge['target_state'] in candidate.get('entry_states',[candidate['entry_state']]):report['return_checks'].append(item)
            palette=raw.get('palettes',{}).get(candidate['id'],{})
            if not palette.get('libraryId')in nodes or not nodes[palette['libraryId']].get('visible',True):raise ValueError('Visible role palette missing')
            if len(palette.get('samples',[]))<2:raise ValueError('Documented primary/secondary samples required')
            for sample in palette['samples']:
                if nodes.get(sample.get('instanceId'),{}).get('type')!='INSTANCE' or not sample.get('action')or not sample.get('state')or not sample.get('useCases'):raise ValueError('Real meaningful palette sample missing')
            note_board=raw.get('noteFrames',{}).get(candidate['id'],{})
            board_node=nodes.get(note_board.get('boardId'),{})
            if board_node.get('type')!='FRAME'or board_node.get('visible')is False or board_node.get('layoutMode')!='VERTICAL':raise ValueError('Ordinary Design-mode note board missing')
            if 'specifications' in candidate:
                box = _native_box(board_node)
                if box is None:
                    raise ValueError('Readable specification board bounds unavailable')
                for other in packet['candidates']:
                    for viewport in ('desktop', 'mobile'):
                        for state in other['prototype']['states']:
                            art = _native_box(keyed.get(f"{other['id']}.{viewport}.{state['id']}"))
                            if art is None:
                                raise ValueError('Artwork bounds unavailable for specification placement')
                            if box[0] < art[0] + art[2] and art[0] < box[0] + box[2] and box[1] < art[1] + art[3] and art[1] < box[1] + box[3]:
                                raise ValueError('Readable specification board overlaps artwork')
            entries={entry['targetId']:entry for entry in note_board.get('entries',[])}
            targets=[]
            for viewport in ('desktop','mobile'):
                for state in states.values():targets.append((keyed[f"{candidate['id']}.{viewport}.{state['id']}"],notes[state['screen']]))
                for edge in [e for e in candidate['prototype']['bindings']if e['viewport']==viewport]:targets.append((keyed[f"{candidate['id']}.{viewport}.{edge['source_state']}."+edge['control_id']],candidate['action_notes'][edge['action']+'|'+edge['control_id']]))
                for state in states.values():
                    for control_id,button in (candidate['state_layouts'][viewport][state['id']].get('product_buttons') or {}).items():
                        if button.get('specification_id'):
                            target=keyed[f"{candidate['id']}.{viewport}.{state['id']}.{control_id}"]
                            spec=candidate['specifications'][button['specification_id']]
                            _verify_static_product_button(target,spec,packet['instance_sha256'],raw,nodes)
                            targets.append((target,{'id':spec['id']}))
            if complete_flow and (len(entries) != len(note_board['entries']) or len(entries) != len(targets)
                                  or _native_visibility_findings(board_node, board_node['id'])):
                raise ValueError('Expected one visible linked specification per screen and control')
            for target,note in targets:
                entry=entries.get(target['id'],{});text=nodes.get(entry.get('textNodeId'),{})
                if text.get('type')!='TEXT'or text.get('visible')is False or text.get('fontSize',0)<14 or text.get('parentId')!=board_node['id']:raise ValueError('Readable ordinary Design note text missing')
                if complete_flow:
                    binding = target['specification']['human_annotation']['board']
                    rect = _native_box(text)
                    if (target.get('specification_status') != 'observed' or 'annotations' in target.get('unavailable_fields', {})
                            or binding['textNodeId'] != text['id'] or binding['boardId'] != board_node['id']
                            or _native_visibility_findings(text, target['id']) or not rect or min(rect[:2]) < 0
                            or rect[0] + rect[2] > board_node['width'] + 1):
                        raise ValueError('Connected annotation and visible specification must reference the same target: ' + target['id'])
                if 'specifications' in candidate:
                    spec = candidate['specifications'][note['id']]
                    if text.get('characters') != spec['title'] + '\n' + spec['display_text']:
                        raise ValueError('Visible Design specification differs from current graph meaning')
                else:
                    for field in ('purpose','behavior','result','journey','action'):
                        if note.get(field)and note[field]not in text.get('characters',''):raise ValueError('Visible Design note omits source meaning')
                link=text.get('hyperlink')
                if not isinstance(link,dict)or link.get('type')!='NODE'or link.get('value')!=target['id']:raise ValueError('Actual same-file Design target hyperlink missing')
                if text.get('y',0)+text.get('height',0)>board_node.get('height',0)-board_node.get('paddingBottom',0)+1:raise ValueError('Ordinary note board clips readable text')
            report['design_note_board_checks'].append({'candidate':candidate['id'],'board_id':board_node['id'],'linked_targets':len(targets),'design_url':'https://www.figma.com/design/'+raw['fileKey']+'?node-id='+board_node['id'].replace(':','-')})
            audit=_lazy('audit_draft_foundations')(raw,candidate,production_packet=packet if packet["scope"] == "selected-production" else None);report['foundation_checks'].append(audit)
            if not audit.get('passed',audit.get('ok')):raise ValueError('Actual draft foundations: '+'; '.join(audit.get('errors',[])))
        if not raw.get('variables')or not raw.get('collections')or not raw.get('textStyles'):raise ValueError('Actual native variables and typography styles required')
        variable_ids={v['id']for v in raw['variables']}
        for n in nodes.values():
            if n.get('type')=='PAGE':continue
            for field in('fills','strokes'):
                for paint in n.get(field,[])if isinstance(n.get(field),list)else[]:
                    if paint.get('type')=='SOLID'and paint.get('visible',True)and paint.get('opacity',1)>0:
                        alias=paint.get('boundVariables',{}).get('color',{})
                        if alias.get('id')not in variable_ids:raise ValueError('Unbound visible solid paint: '+n['id'])
            if n.get('type')=='TEXT'and n.get('characters'):
                alias=n.get('boundVariables',{}).get('fontSize',{})
                if isinstance(alias,list):alias=alias[0]if len(alias)==1 else{}
                if alias.get('id')not in variable_ids:raise ValueError('Native typography role unbound: '+n['id'])
        report['source_readback']={'path':str(Path(readback_path).resolve()),'sha256':sha(Path(readback_path).read_bytes())}
        report['layout_sha256']=packet['layout_sha256']
        report['design_url']='https://www.figma.com/design/'+raw['fileKey']+'?node-id='+raw['pageId'].replace(':','-')
        report['passed']=True;report['observed_at']=raw.get('observed_at');report['received_at']=now()
    except (ValueError,KeyError,TypeError,OSError,IndexError,AttributeError)as error:report['errors'].append(str(error))
    return report


def verify_native_review(manifest_path,readback_path,*,require_complete_flow=False):
    try:
        raw = json.loads(Path(readback_path).read_text())
        if raw.get('schema') == schema_ids.ID['nativeGeometryFailure']:
            raise ValueError('Native geometry failure diagnostics are not an admissible readback')
        return _verify_native_packet(_attested_review_packet(manifest_path, raw), readback_path,
                                     complete_flow=require_complete_flow)
    except (ValueError,KeyError,TypeError,OSError,IndexError,AttributeError) as error:
        return {'passed':False,'scope':'exploratory-only','production_admitted':False,'errors':[str(error)]}


def verify_native_production(packet_path,readback_path):
    try:
        declared = json.loads(Path(packet_path).read_text())
        if declared.get('schema') != PRODUCTION_SCHEMA: raise ValueError('Distinct selected production packet required')
        packet = make_packet(declared['manifest'], declared['layout_pin']['path'], declared['fileKey'],
            selection_path=declared['sourceSelection']['path'],product_graph=declared['production_graph']['path'],change_request=declared['change_request']['path'])
        packet['prepared_at'] = declared['prepared_at']
        if packet != declared: raise ValueError('Prepared production packet differs from current admitted source pins')
        report = _verify_native_packet(packet, readback_path)
        report['schema'] = 'figma-flow-native-selected-production-verification-v1'
        report['source_packet'] = _lazy('design_directions').pin(packet_path)
        report['sourceSelection'] = packet['sourceSelection']
        return report
    except (ValueError,KeyError,TypeError,OSError,IndexError,AttributeError) as error:
        return {'passed':False,'scope':'selected-production','production_admitted':True,'errors':[str(error)]}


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
        prefix = '[figma-flow:' + node.get('semanticKey', '') + '] '
        if any(item.get('label', '').startswith(prefix) for item in node.get('annotations', [])):
            raise ValueError('Owned technical annotation still overlays its artwork target')
        return
    text='\n'.join(a.get('label','')for a in node.get('annotations',[]))
    for field in('purpose','behavior','result','journey','first_action','action'):
        if note.get(field)and note[field]not in text:raise ValueError('Canonical native annotation field missing: '+field)
    for state in note.get('functional_states',[]):
        if state not in text:raise ValueError('Canonical native functional state missing')


def prepare(manifest,out,register=False,port=local_endpoint.DEFAULT_PORTS['draftReview'],layout_path=None,file_key=None,plugin_id=None,night_demo=False,*,selection_path=None,product_graph=None,change_request=None):
    if register and not night_demo:raise ValueError('No implicit NIGHT registration: use an explicit task demo or the normal portable local plugin package.')
    if register:
        allowed_file = os.environ.get('FIGMA_FLOW_NIGHT_FILE_KEY')
        assigned_id = os.environ.get('FIGMA_FLOW_NIGHT_PLUGIN_ID')
        if not allowed_file or not assigned_id:
            raise ValueError('Set the owned NIGHT demo file key and plugin ID before private registration')
        if file_key not in (None, allowed_file) or plugin_id not in (None, assigned_id):
            raise ValueError('Task-owned NIGHT registration cannot target another file or plugin')
        file_key, plugin_id = allowed_file, assigned_id
    if selection_path and register: raise ValueError('Selected production cannot use exploratory demo registration')
    packet=make_packet(manifest,layout_path,file_key,selection_path=selection_path,product_graph=product_graph,change_request=change_request)
    sources = read_review_renderer_sources()
    if packet['importer_sha256'] != review_renderer_hash(sources):
        raise ValueError('Review renderer sources changed during preparation')
    if not selection_path:
        admission=_lazy('design_directions').admit_native_draft(Path(manifest))
        if admission['packet_sha256']!=packet['packet_sha256']:raise ValueError('Draft admission packet mismatch')
    if not isinstance(plugin_id,str) or not re.fullmatch(r'[0-9]+',plugin_id):raise ValueError('Supply the numeric local plugin ID assigned by Figma; a demo plugin identity cannot be used implicitly')
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=True)
    write_json(out/'packet.json',packet)
    helpers = '\n'.join(sources[name].decode() for name in HELPERS)
    payload_json = json.dumps(packet, ensure_ascii=False)
    warnings = _lazy('embedded_asset_warnings')(payload_json, packet['assets'].values())
    catalog = json.loads(sources[REVIEW_CATALOG])
    code = review_plugin_code(payload_json, helpers, sources['direction_review.js'].decode(), catalog=catalog)
    portable=out/'plugin';portable.mkdir(exist_ok=True)
    locale = review_locale(packet)
    plugin_label = 'review.native.pluginProduction' if selection_path else 'review.native.pluginReview'
    plugin_name = ('NIGHT' if register else 'Figma Flow') + ' · ' + review_text(catalog, plugin_label, locale)
    manifest_data={'name':plugin_name,'id':plugin_id,'api':'1.0.0','editorType':['figma'],'main':'code.js','ui':'ui.html','documentAccess':'dynamic-page','enablePrivatePluginApi':True,'networkAccess':{'allowedDomains':['none']}}
    for name,value in{'code.js':code,'ui.html':ui_html(night_demo=night_demo,review=packet),'manifest.json':json.dumps(manifest_data,ensure_ascii=False,indent=2)}.items():(portable/name).write_text(value)
    zip_name='Figma-Selected-Production.zip'if selection_path else'NIGHT-Figma-Draft-Review.zip'if night_demo else'Figma-Direction-Review.zip'
    import zipfile
    with zipfile.ZipFile(out/zip_name,'w',zipfile.ZIP_DEFLATED)as z:
        for path in portable.iterdir():z.write(path,path.name)
    if register:
        import secrets
        import shutil
        pair=PRIVATE/'draft-pair';pair.mkdir(parents=True,exist_ok=True,mode=0o700);token_path=pair/'capability'
        if not token_path.exists():private_io.write_private_new(token_path, secrets.token_hex(32))
        private=PRIVATE/'plugin';private.mkdir(parents=True,exist_ok=True,mode=0o700)
        for path in portable.iterdir():private_io.atomic_write(private/path.name, path.read_bytes())
        manifest_data['networkAccess']['devAllowedDomains']=[local_endpoint.origin(port)]
        private_io.atomic_write(private/'manifest.json', json.dumps(manifest_data,ensure_ascii=False,indent=2).encode('utf-8'))
        private_io.atomic_write(private/'ui.html', ui_html({'url':local_endpoint.origin(port)+'/draft-readback','capability':token_path.read_text().strip()},night_demo=True,review=packet).encode('utf-8'))
    instructions = out / review_text(catalog, 'review.native.guideFile', locale)
    guide_key = 'review.native.guideProduction' if selection_path else 'review.native.guideReview'
    instructions.write_text(review_text(catalog, guide_key, locale,
        make=review_text(catalog, 'review.make', locale),
        notes=review_text(catalog, 'review.native.noteTitle', locale),
        save=review_text(catalog, 'review.save', locale)) + '\n', encoding='utf-8')
    write_json(out/'prepared.json',{'status':'prepared-not-executed','packet_sha256':packet['packet_sha256'],'fileKey':packet['fileKey'],'production_admitted':packet['production_admitted'],'scope':packet['scope'],'manifest':str(portable/'manifest.json'),'registered':register,'warnings':warnings})
    return {'manifest':str((PRIVATE/'plugin/manifest.json')if register else portable/'manifest.json'),'packet':str(out/'packet.json'),'zip':str(out/zip_name),'status':'prepared-not-executed','warnings':warnings}


def review_thumbnails(review, candidate):
    """Only decode the packet's raster references; never read paths or fetch URLs."""
    from io import BytesIO
    try:
        from PIL import Image
    except ImportError:
        return []
    if not review or review.get('schema') not in (schema_ids.ID['nativeDirectionReview'], PRODUCTION_SCHEMA):
        return []
    thumbnails = []
    for viewport in ('desktop', 'mobile'):
        name = candidate.get('references', {}).get(viewport)
        encoded = review.get('assets', {}).get(name)
        if not isinstance(encoded, str) or len(encoded) > MAX_REFERENCE_BASE64:
            continue
        try:
            raw = base64.b64decode(encoded, validate=True)
            with Image.open(BytesIO(raw)) as image:
                if image.format != 'PNG' or image.width * image.height > MAX_REFERENCE_PIXELS:
                    continue
                image.thumbnail((640, 360), Image.Resampling.LANCZOS)
                output = BytesIO()
                image.convert('RGBA').save(output, format='PNG', optimize=True)
            if output.tell() <= MAX_THUMBNAIL_BYTES:
                thumbnails.append((viewport, base64.b64encode(output.getvalue()).decode('ascii')))
        except (ValueError, OSError, Image.DecompressionBombError):
            continue
    return thumbnails


def ui_html(pair=None, night_demo=False, review=None):
    if review and review.get('scope') == 'selected-production':
        if pair or night_demo: raise ValueError('Selected production is not an exploratory receiver/demo')
        from plugin_panel import render_app
        candidate = review['candidates'][0]
        previews = [{'viewport':viewport,'src':'data:image/png;base64,'+data} for viewport,data in review_thumbnails(review,candidate)]
        model = {'candidates':[{'title':candidate['title'],'previews':previews}], 'pair':None,
                 'filePinned':bool(review.get('fileKey')), 'pageName':review_page_name(review),
                 'selectedProduction':True,'scope':review['scope'],'sourceSelection':review['sourceSelection']}
        return render_app('review',model).replace('</head>','<script>\nconst PAIR = null;\n</script></head>',1)
    messages = json.loads((PLUGIN / 'figma-bridge' / REVIEW_CATALOG).read_bytes())

    def text(key, **params):
        return escape(review_text(messages, 'review.' + key, 'ko', **params))

    def localized(tag, key, **params):
        attributes = ' data-i18n="review.' + key + '"'
        if params:
            attributes += ' data-i18n-params="' + escape(json.dumps(params, ensure_ascii=False), quote=True) + '"'
        return '<' + tag + attributes + '>' + text(key, **params) + '</' + tag + '>'

    candidates = review.get('candidates', []) if review else []
    context = localized('h1', 'heading', count=len(candidates)) if candidates else localized('h1', 'emptyHeading')
    context += '<p>' + escape(' · '.join(str(candidate['title']) for candidate in candidates)) + '</p>' if candidates else localized('p', 'emptyNames')
    target = localized('span', 'exactFile' if review and review.get('fileKey') else 'currentFile')
    page = localized('span', 'reviewPage')
    if review and review.get('packet_sha256'):
        native_page = review_page_name(review, messages)
        page = localized('span', 'pageLabel') + ': <span>' + escape(native_page) + '</span>'
    references = []
    for candidate in candidates:
        title = str(candidate['title'])
        previews = []
        for viewport, encoded in review_thumbnails(review, candidate):
            params = escape(json.dumps({'name': title, 'viewport': messages['review.' + viewport]['ko']}, ensure_ascii=False), quote=True)
            previews.append('<figure><img loading="lazy" src="data:image/png;base64,' + encoded + '" alt="' + text('previewAlt', name=title, viewport=messages['review.' + viewport]['ko']) + '" data-preview-name="' + escape(title, quote=True) + '" data-preview-viewport="' + viewport + '" data-i18n-alt="review.previewAlt" data-i18n-params="' + params + '"><figcaption><span data-i18n="review.previewLabel" data-preview-label="' + viewport + '">' + text('previewLabel', viewport=messages['review.' + viewport]['ko']) + '</span></figcaption></figure>')
        references.append('<article class="review-reference panel-preview"><h3>' + escape(title) + '</h3><div class="review-previews">' + (''.join(previews) or localized('p', 'noPreview')) + '</div></article>')
    pair_json = json.dumps(pair).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    html = '''<!doctype html><html lang="ko" data-flow-view="review"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>/* FIGMA_FLOW_PANEL_CSS */
/* REVIEW_STYLES */</style>
<body class="panel">
<!-- FLOW_SHELL -->
<main class="workspace">
<section class="intro">__REVIEW_CONTEXT__</section>
<div class="review-references">__REFERENCES__</div>
<section class="work-section"><h2 data-i18n="review.createStep">__CREATE_STEP__</h2><p class="metadata">__REVIEW_SCOPE__</p><p data-i18n="review.createBody">__CREATE_BODY__</p><div class="actions"><button class="primary" id="make" data-i18n-aria="review.make" aria-label="__MAKE__">__MAKE__</button></div></section>
<section class="work-section"><h2 class="review-step" data-i18n="review.readStep">__READ_STEP__</h2><!-- FLOW_STATUS --><details class="details" id="status-details" hidden><summary data-i18n="review.details">__DETAILS__</summary><pre id="status"></pre></details></section>
<section class="work-section"><h2 data-i18n="review.saveStep">__SAVE_STEP__</h2>__SAVE_BODY__<div class="actions"><button class="secondary" id="save" disabled data-i18n-aria="review.save" aria-label="__SAVE__">__SAVE__</button></div></section>
<p class="metadata" data-i18n="review.boundary">__BOUNDARY__</p>
</main>
<script>
const PAIR = __PAIR__;
const t = (key, params) => FlowUI.t('review.' + key, params);
let result = null;
let resultKind = null;
let receiptOutcome = null;
let receiptDetails = '';
let persistenceFailed = false;
let nativeBusy = false;
let currentStatus = ['ready', 'readyTitle', 'readyBody', ''];
const makeButton = document.getElementById('make');
const saveButton = document.getElementById('save');
const status = document.getElementById('status');
const statusDetails = document.getElementById('status-details');
const localeSelect = document.getElementById('workspace-locale');
function showStatus(state, title, body, details = '') {
  currentStatus = [state, title, body, details];
  FlowPanel.status({region:'status-panel',title:'status-title',body:'status-body',state,titleText:t(title),bodyText:t(body)});
  const detailText = typeof details === 'string' ? details : FlowUI.t(details.key);
  status.textContent = detailText;
  statusDetails.hidden = !detailText;
}
function setBusy(busy) {
  if (typeof busy === 'boolean') nativeBusy = busy;
  const waiting = nativeBusy || (PAIR && resultKind === 'readback' && receiptOutcome === null && !persistenceFailed);
  makeButton.disabled = !!waiting;
  makeButton.textContent = t(waiting ? 'makeBusy' : 'make');
  makeButton.setAttribute('aria-label', makeButton.textContent);
}
function refreshLocale() {
  FlowUI.apply();
  localeSelect.value = FlowUI.locale;
  setBusy();
  saveButton.textContent = t(resultKind === 'failure' ? 'saveFailure' : 'save');
  saveButton.setAttribute('aria-label', saveButton.textContent);
  showStatus(...currentStatus);
  document.querySelectorAll('[data-preview-viewport]').forEach(image => {
    const viewport = t(image.dataset.previewViewport);
    const params = {name:image.dataset.previewName, viewport};
    image.dataset.i18nParams = JSON.stringify(params);
    image.setAttribute('alt', t('previewAlt', params));
  });
  document.querySelectorAll('[data-preview-label]').forEach(label => {
    const params = {viewport:t(label.dataset.previewLabel)};
    label.dataset.i18nParams = JSON.stringify(params);
    label.textContent = t('previewLabel', params);
  });
}
window.addEventListener('flow:locale', refreshLocale);
function showReadbackStatus() {
  if (receiptOutcome !== null) {
    showStatus(receiptOutcome ? 'success' : 'error', receiptOutcome ? 'verifiedTitle' : 'rejectedTitle',
      receiptOutcome ? 'verifiedBody' : 'rejectedBody', receiptDetails);
  } else {
    showStatus(PAIR ? 'busy' : 'success', PAIR ? 'sendingTitle' : 'readTitle', PAIR ? 'sendingBody' : 'readBody');
  }
}
makeButton.onclick = () => {
  result = null;
  resultKind = null;
  receiptOutcome = null;
  receiptDetails = '';
  persistenceFailed = false;
  setBusy(true);
  saveButton.disabled = true;
  saveButton.className = 'secondary';
  makeButton.className = 'primary';
  saveButton.textContent = t('save');
  saveButton.setAttribute('aria-label', saveButton.textContent);
  showStatus('busy', 'creatingTitle', 'creatingBody');
  parent.postMessage({pluginMessage: {type: 'draft-review', locale: FlowUI.locale}}, '*');
};
saveButton.onclick = () => {
  if (!result) return;
  const anchor = document.createElement('a');
  const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], {type: 'application/json'}));
  anchor.href = url;
  anchor.download = resultKind === 'failure' ? 'figma-direction-review-failure.json' : 'figma-direction-review-readback.json';
  anchor.click();
  URL.revokeObjectURL(url);
};
window.onmessage = async event => {
  const message = event.data && event.data.pluginMessage;
  if (!message) return;
  if (message.type === 'status') {
    setBusy(!!message.busy);
    const details = message.messageKey ? {key: message.messageKey} : message.message;
    if (resultKind === 'failure' || persistenceFailed) return;
    if (resultKind === 'readback' && receiptOutcome !== null) {
      showReadbackStatus();
    } else if (message.state === 'error') {
      showStatus('error', resultKind === 'readback' ? 'rejectedTitle' : 'generationFailed', 'errorBody', details);
    } else if (resultKind === 'readback') {
      showReadbackStatus();
    } else if (message.busy) {
      showStatus('busy', 'creatingTitle', 'creatingBody', details);
    } else {
      showStatus('ready', 'createdTitle', 'readyBody', details);
    }
    return;
  }
  if (message.type === 'geometry-failure') {
    const diagnostic = message.data;
    if (!diagnostic || diagnostic.schema !== 'figma-flow-native-geometry-failure-v1' || diagnostic.passed !== false) return;
    result = diagnostic;
    resultKind = 'failure';
    saveButton.disabled = false;
    saveButton.className = 'primary';
    makeButton.className = 'secondary';
    saveButton.textContent = t('saveFailure');
    saveButton.setAttribute('aria-label', saveButton.textContent);
    showStatus('error', 'geometryTitle', 'geometryBody', JSON.stringify(diagnostic, null, 2));
    return;
  }
  if (message.type !== 'readback') return;
  result = message.data;
  resultKind = 'readback';
  saveButton.disabled = false;
  saveButton.className = 'primary';
  makeButton.className = 'secondary';
  saveButton.textContent = t('save');
  saveButton.setAttribute('aria-label', saveButton.textContent);
  showReadbackStatus();
  setBusy();
  if (!PAIR) return;
  try {
    const response = await fetch(PAIR.url, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + PAIR.capability},
      body: JSON.stringify(message.data)
    });
    const receipt = await response.json();
    if (!response.ok && receipt.passed !== false) throw Error(receipt.errors?.join('; ') || receipt.error || response.status);
    receiptOutcome = response.ok && receipt.passed === true;
    receiptDetails = receiptOutcome ? '' : JSON.stringify(receipt, null, 2);
    setBusy();
    showReadbackStatus();
    parent.postMessage({pluginMessage: {type: 'receipt', passed: receipt.passed, locale: FlowUI.locale}}, '*');
  } catch (error) {
    persistenceFailed = true;
    setBusy();
    showStatus('error', 'deliveryTitle', 'deliveryBody', String(error));
  }
};
refreshLocale();
</script></body></html>'''
    filled = (html.replace('/* REVIEW_STYLES */', _lazy('report_css')('draft')).replace('__PAIR__', pair_json).replace('__REVIEW_SCOPE__', target + ' / ' + page)
              .replace('__REVIEW_CONTEXT__', context).replace('__REFERENCES__', ''.join(references))
              .replace('__SAVE_BODY__', localized('p', 'saveBodyPaired' if pair else 'saveBodyPortable'))
              .replace('__CREATE_STEP__', text('createStep')).replace('__CREATE_BODY__', text('createBody'))
              .replace('__MAKE__', text('make')).replace('__READ_STEP__', text('readStep'))
              .replace('__DETAILS__', text('details')).replace('__SAVE_STEP__', text('saveStep'))
              .replace('__SAVE__', text('save')).replace('__BOUNDARY__', text('boundary')))
    return _lazy('render_panel')(filled)


def main():
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
    build=commands.add_parser('prepare');build.add_argument('--manifest',type=Path);build.add_argument('--out',type=Path,required=True);build.add_argument('--register-night',action='store_true');build.add_argument('--port',type=int,default=local_endpoint.DEFAULT_PORTS['draftReview']);build.add_argument('--layout',type=Path);build.add_argument('--file-key');build.add_argument('--plugin-id');build.add_argument('--selection',type=Path);build.add_argument('--product-graph',type=Path);build.add_argument('--change-request',type=Path)
    verify=commands.add_parser('verify');verify.add_argument('--manifest',type=Path,required=True);verify.add_argument('--readback',type=Path,required=True)
    production=commands.add_parser('verify-production');production.add_argument('--packet',type=Path,required=True);production.add_argument('--readback',type=Path,required=True)
    serve=commands.add_parser('serve');serve.add_argument('--packet',type=Path,required=True);serve.add_argument('--out',type=Path,required=True);serve.add_argument('--port',type=int,default=local_endpoint.DEFAULT_PORTS['draftReview']);serve.add_argument('--pair-dir',type=Path,required=True)
    args=parser.parse_args()
    try:
        _run(parser,args)
    except (OSError,ValueError,KeyError,TypeError)as exc:
        print(json.dumps({'passed':False,'error':str(exc)},ensure_ascii=False),file=sys.stderr);sys.exit(1)


def _run(parser,args):
    if args.command=='prepare':print(json.dumps(prepare(args.manifest,args.out,args.register_night,args.port,args.layout,args.file_key,args.plugin_id,night_demo=args.register_night,selection_path=args.selection,product_graph=args.product_graph,change_request=args.change_request),ensure_ascii=False))
    elif args.command=='verify-production':
        result=verify_native_production(args.packet,args.readback);print(json.dumps(result,ensure_ascii=False,indent=2));sys.exit(0 if result['passed']else 2)
    elif args.command=='verify':
        result=verify_native_review(args.manifest,args.readback);print(json.dumps(result,ensure_ascii=False,indent=2));sys.exit(0 if result['passed']else 2)
    else:
        packet=json.loads(args.packet.read_text());current=make_packet(packet['manifest'],packet['layout_pin']['path'],packet['fileKey'])
        if {k:v for k,v in packet.items() if k!='prepared_at'}!={k:v for k,v in current.items() if k!='prepared_at'}:
            parser.error('Prepared draft packet no longer matches the reviewed layout, importer, target or inputs')
        capability=(args.pair_dir/'capability').read_text().strip()
        if not re.fullmatch(r'[0-9a-f]{64}', capability):parser.error('Valid local pairing is required')
        args.out.mkdir(parents=True,exist_ok=True)
        with _lazy('HTTPServer')((local_endpoint.BIND_HOST,args.port),_lazy('DraftReceiver'))as server:
            server.packet=args.packet.resolve();server.output=args.out.resolve();server.capability=capability;print('Figma draft-only receiver '+str(args.port),flush=True);server.serve_forever()


if __name__=='__main__':main()
