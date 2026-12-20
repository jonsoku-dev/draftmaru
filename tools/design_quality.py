#!/usr/bin/env python3
"""Design quality gate for authored native review layouts.

Objective defects (contrast, off-canvas, text overlap/overflow, tiny text, control size/overlap, invisible or unreadable controls)
are errors and block review packaging. Heuristics (placeholder bars, missing roles, ornament
weight, no visual anchor, monotone centering, type scale, density) are warnings only.
Reads JSON and optional local font files; never writes to Figma or the layout.
"""
import argparse
import colorsys
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys

import color_values
from design_directions import normalize_layer_containers
import local_endpoint
import runtime_limits
import schema_ids

SCHEMA = 'figma-flow-design-quality-v1'
LAYOUT_SCHEMA = 'figma-flow-authored-native-layout-v1'
ROLES = {'background', 'surface', 'illustration', 'image', 'divider', 'ornament', 'frame'}
BLEED_ROLES = {'background', 'ornament', 'illustration', 'image'}
VISUAL_ROLES = {'illustration', 'image'}
CANVAS_SLACK = 4
OVERLAP_SHARE = .05
MIN_TEXT = 12
CONTROL_MIN_H = {'mobile': 44, 'desktop': 36}
CONTROL_MIN_W = 44
CONTROL_FILL_MIN = 1.25  # below this a button fill is indistinguishable from what it sits on
BAR_THICKNESS = 64
BAR_RATIO = 6
ORNAMENT_COUNT = 8
ORNAMENT_SHARE = .25
DENSITY_MIN = .12
CJK = re.compile('[ᄀ-ᇿ　-ヿ㄰-㆏㐀-鿿가-힯＀-￯]')

FIX = {
    'contrast': '글자색 또는 배경 역할의 HEX를 조정하거나 텍스트를 대비가 충분한 면 위로 옮기세요.',
    'off-canvas': '좌표와 크기를 프레임 안으로 줄이세요. 의도한 bleed라면 background·ornament·illustration·image 역할을 선언하세요.',
    'text-overlap': '텍스트 박스를 세로로 분리하거나 한쪽 문장을 줄이세요.',
    'text-overflow': '박스의 w/h를 늘리거나 줄을 바꾸거나 글자 크기를 한 단계 낮추세요.',
    'text-overflow-estimated': '글꼴 파일(fonts/sources.json)과 Pillow가 있는 환경에서 다시 실행하거나 박스에 여유를 두세요.',
    'tiny-text': '글자 크기를 12 이상으로 올리세요.',
    'control-size': '버튼 영역을 모바일 높이 44, 데스크톱 높이 36, 너비 44 이상으로 키우세요.',
    'control-text-overlap': '버튼 주변 텍스트를 옮기세요. 버튼 라벨은 컨트롤이 직접 그립니다.',
    'control-invisible': '버튼 fill을 놓인 배경과 구분되는 색상 역할로 바꾸세요.',
    'control-label-contrast': '버튼 ink와 fill의 대비를 4.5:1 이상(24px 이상은 3:1)으로 맞추세요.',
    'placeholder-bar': '막대를 지우거나 의미 있는 형태(타원 조명, 라운드 도형, 이미지)로 바꾸고, 진짜 구분선이면 role "divider"를 선언하세요.',
    'missing-role': 'background·surface·illustration·image·divider·ornament·frame 중 하나를 선언하세요. 고를 역할이 없으면 레이어가 필요한지 다시 보세요.',
    'ornament-heavy': '장식을 줄이고 구조를 이루는 도형은 frame·surface 역할로 선언하세요.',
    'no-visual-anchor': '진입 화면에 탐색용 이미지 자산, illustration 도형 구성(타원·라운드 도형) 또는 그라디언트를 추가하세요.',
    'all-centered': '텍스트 열을 한쪽으로 정렬하거나 시각적 중심과 비대칭으로 배치하세요.',
    'type-scale': '글자 크기를 3–5단계로 정리하세요.',
    'low-density': '시각적 중심을 키우거나 내용을 보강하세요.',
    'contrast-unknown': '고정된 실제 이미지 자산과 원래 레이어 합성 결과로 대비를 측정하세요. 측정이 불가능하면 실제 렌더를 확인하고 한계를 기록하세요.',
    'missing-layout-grid': '화면 프레임에 반응형 columns layout_grids(데스크톱 12열/태블릿 8열/모바일 4열)와 8px spatial grid를 선언하세요.',
    'low-autolayout-coverage': '카드·목록·폼 그룹을 VERTICAL/HORIZONTAL/GRID auto-layout 컨테이너로 선언해 수동 절대 좌표를 줄이세요.',
    'repeated-uncomponentized-pattern': '반복되는 동일 구조·크기 요소는 component_id 또는 variants 기반 컴포넌트로 통합하세요.',
    'off-8px-grid': '주요 간격(gap/padding)과 배치 좌표를 8px(보조 4px) spatial grid 배수로 정렬하세요.',
    'magic-number-proliferation': '임의 간격·패딩 수치를 일관된 디자인 토큰 스케일(4/8/12/16/24/32 등)로 통합하세요.',
    'weak-type-hierarchy': '제목과 본문 글자 크기 대비를 1.5배 이상으로 벌리고 본문 행간(leading/size)을 1.25–1.75 범위로 조정하세요.',
    'text-overcrowding': '텍스트 영역 비율(55% 초과)을 줄이고 핵심 문구만 남겨 카드·여백으로 분리하세요.',
    'ai-slop-pattern': '천편일률적인 동일 크기 카드 나열, 보라·인디고 계열 그라디언트, 과도한 그림자·큰 모서리 반경 반복을 줄이고 명확한 위계를 부여하세요.',
    'whitespace-imbalance': '여백(Negative Space) 비율을 20%–88% 범위로 맞춰 답답한 과밀 또는 빈약한 공백을 해소하세요.',
    'weak-cta-hierarchy': '화면당 주 CTA 강조 색상은 하나로 통일하고 배경 대비 3.0:1 이상 및 보조 버튼 대비 뚜렷한 크기 위계를 확보하세요.',
}


def _rgb(hex_value):
    raw = str(hex_value)
    stripped = raw.lstrip('#')
    if len(stripped) != 6:
        raise ValueError('색상 HEX 형식 오류: ' + raw)
    try:
        parsed = color_values.parse_hex_rgb(f'#{stripped}')
    except ValueError as exc:
        raise ValueError('색상 HEX 형식 오류: ' + raw) from exc
    return parsed['r'], parsed['g'], parsed['b']


def _luminance(rgb):
    r, g, b = (color_values.srgb_channel_to_linear(c) for c in rgb)
    return .2126 * r + .7152 * g + .0722 * b


def contrast_ratio(a, b):
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + .05) / (lb + .05)


def _finite_float(value, name='numeric value'):
    if not color_values.is_finite_number(value):
        raise ValueError(f'유효하지 않은 {name}: {value!r}')
    return float(value)


def _box(layer):
    return (
        _finite_float(layer['x'], 'x'),
        _finite_float(layer['y'], 'y'),
        _finite_float(layer['w'], 'w'),
        _finite_float(layer['h'], 'h'),
    )


def _intersection(a, b):
    w, h = color_values.rect_intersection(a, b)
    return w * h


def _covers(layer, px, py):
    x, y, w, h = _box(layer)
    if layer['kind'] == 'ellipse':
        rx, ry = w / 2, h / 2
        return rx > 0 and ry > 0 and ((px - x - rx) / rx) ** 2 + ((py - y - ry) / ry) ** 2 <= 1
    return x <= px <= x + w and y <= py <= y + h


_SHA256_RE = local_endpoint.SHA256_ANYCASE_RE
_UNSUPPORTED_TRANSFORM_KEYS = ('transform', 'imageTransform', 'gradientTransform', 'crop', 'cropTransform', 'objectPosition', 'filters')


class _PixelContrast:
    """Conservative authored-raster compositor; never treats a screenshot receipt as proof."""

    def __init__(self, layout_dir, assets, colors, state, *, asset_cache=None, layer_boxes=None, pillow=None):
        self.dir = Path(layout_dir).resolve() if layout_dir else None
        self.assets, self.colors, self.state = assets, colors, state
        self.cache = {} if asset_cache is None else asset_cache
        self._color_cache = {}
        self._region_colors_cache = {}
        self._layer_boxes = {} if layer_boxes is None else layer_boxes
        self.pillow = pillow
        if self.dir and self.pillow is None:
            try:
                from PIL import Image, ImageDraw, ImageChops
                self.pillow = (Image, ImageDraw, ImageChops)
            except ImportError:
                pass

    def _layer_box(self, layer):
        key = id(layer)
        box = self._layer_boxes.get(key)
        if box is None:
            box = _box(layer)
            self._layer_boxes[key] = box
        return box

    def _asset(self, name):
        record = self.assets.get(name)
        if not isinstance(record, dict) or record.get('reference') or not isinstance(record.get('path'), str) or not _SHA256_RE.fullmatch(str(record.get('sha256', ''))):
            raise ValueError('Missing pinned non-reference raster asset: ' + str(name))
        path = self.dir / record['path']
        if path.is_symlink() or not path.resolve().is_relative_to(self.dir) or not path.is_file() or path.stat().st_size > runtime_limits.EVIDENCE['maxFileBytes']:
            raise ValueError('Raster asset must be a bounded owned regular file: ' + str(name))
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != record['sha256'].lower():
            raise ValueError('Raster asset SHA-256 mismatch: ' + str(name))
        cache_key = (name, digest)
        if cache_key in self.cache:
            return self.cache[cache_key]
        Image = self.pillow[0]
        with Image.open(io.BytesIO(raw)) as source:
            if source.width * source.height > runtime_limits.EVIDENCE['maxQualityImagePixels'] or getattr(source, 'n_frames', 1) != 1:
                raise ValueError('Unsupported raster dimensions or animation: ' + str(name))
            if source.mode not in ('RGB', 'RGBA', 'L', 'LA', 'P') or source.info.get('icc_profile') or source.info.get('gamma', .45455) != .45455 or source.getexif().get(274, 1) != 1:
                raise ValueError('Unsupported raster color profile, mode or orientation: ' + str(name))
            image = source.convert('RGBA')
        self.cache[cache_key] = image
        return image

    def _color(self, role):
        cached = self._color_cache.get(role)
        if cached is None:
            cached = tuple(round(channel * 255) for channel in _rgb(self.colors[role]))
            self._color_cache[role] = cached
        return cached

    def _validate_layer(self, layer):
        x, y, width, height = self._layer_box(layer)
        if not all(math.isfinite(v) for v in (x, y, width, height)) or width <= 0 or height <= 0:
            raise ValueError('Invalid layer geometry')
        opacity = layer.get('opacity', 1)
        if type(opacity) not in (int, float) or not math.isfinite(opacity) or not 0 <= opacity <= 1:
            raise ValueError('Invalid authored opacity')
        if opacity == 0:
            return x, y, width, height, 0
        for key in _UNSUPPORTED_TRANSFORM_KEYS:
            if key in layer:
                raise ValueError('Unsupported authored transform: ' + key)
        if layer.get('rotation', 0) != 0 or layer.get('blendMode', 'NORMAL') != 'NORMAL' or layer.get('effects') or layer.get('shadows') or 'stroke' in layer or 'stroke_width' in layer:
            raise ValueError('Unsupported authored transform, blend, effects or stroke')
        return x, y, width, height, opacity

    def _mask(self, layer, region):
        Image, ImageDraw, _ = self.pillow
        left, top, right, bottom = region
        x, y, width, height = self._layer_box(layer)
        mask = Image.new('L', (right-left, bottom-top), 0)
        # Pixel centers define the authored raster grid; the text crop rounds outward.
        box = (math.ceil(x-left-.5), math.ceil(y-top-.5), math.ceil(x+width-left-.5)-1, math.ceil(y+height-top-.5)-1)
        if box[2] >= box[0] and box[3] >= box[1]:
            ImageDraw.Draw(mask).rectangle(box, fill=255)
        return mask

    def _paint(self, layer, region):
        Image, _, ImageChops = self.pillow
        left, top, right, bottom = region
        size = (right-left, bottom-top)
        x, y, width, height, opacity = self._validate_layer(layer)
        if opacity == 0:
            return Image.new('RGBA', size)
        kind = layer.get('kind')
        if kind == 'rect':
            if layer.get('radius', 0) != 0:
                raise ValueError('Rounded background edges require a matching raster asset')
            tile = Image.new('RGBA', size, self._color(layer['fill']) + (255,))
        elif kind == 'image':
            source = self._asset(layer.get('asset'))
            fit = layer.get('fit', 'FIT')
            if fit not in ('FIT','FILL','CROP'):
                raise ValueError('Unsupported authored raster fit: ' + str(fit))
            scale = (min if fit == 'FIT' else max)(width/source.width, height/source.height)
            origin_x, origin_y = x+(width-source.width*scale)/2, y+(height-source.height*scale)/2
            tile = source.transform(size, Image.Transform.AFFINE, (1/scale,0,(left-origin_x)/scale,0,1/scale,(top-origin_y)/scale), Image.Resampling.BILINEAR, fillcolor=(0,0,0,0))
        elif kind == 'gradient':
            stops = layer.get('stops')
            horizontal = layer.get('direction','vertical') == 'horizontal'
            if layer.get('direction','vertical') not in ('horizontal','vertical') or not isinstance(stops,list) or len(stops)<2:
                raise ValueError('Unsupported authored gradient')
            parsed=[]
            for stop in stops:
                position, alpha = stop.get('position'), stop.get('opacity')
                if type(position) not in (int,float) or type(alpha) not in (int,float) or not 0<=position<=1 or not 0<=alpha<=1 or parsed and position<parsed[-1][0]:
                    raise ValueError('Invalid authored gradient stop')
                parsed.append((position,_rgb(stop['color']),alpha))
            pixels=[]
            length=size[0] if horizontal else size[1]
            for index in range(length):
                position=((left+index+.5-x)/width) if horizontal else ((top+index+.5-y)/height)
                first, last = parsed[0], parsed[-1]
                for before, after in zip(parsed,parsed[1:]):
                    if before[0] <= position <= after[0]:
                        first,last=before,after
                        break
                if position<=parsed[0][0]:first=last=parsed[0]
                if position>=parsed[-1][0]:first=last=parsed[-1]
                amount=0 if first[0]==last[0] else (position-first[0])/(last[0]-first[0])
                alpha=first[2]*(1-amount)+last[2]*amount
                rgb=tuple(round((first[1][c]*first[2]*(1-amount)+last[1][c]*last[2]*amount)/alpha*255) if alpha else 0 for c in range(3))
                pixels.append(rgb+(round(alpha*255),))
            tile=Image.new('RGBA',(length,1) if horizontal else (1,length));tile.putdata(pixels)
            tile=tile.resize(size,Image.Resampling.NEAREST)
        else:
            raise ValueError('Unsupported authored background shape: ' + str(kind))
        alpha=ImageChops.multiply(tile.getchannel('A'),self._mask(layer,region))
        if opacity!=1:
            alpha=alpha.point(lambda value: round(value*opacity))
        tile.putalpha(alpha)
        return tile

    def _solid_rect_colors(self, intersecting, region, size):
        """Fast path when every intersecting layer is a valid non-image rect and the result is uniform."""
        bg_color = self._color(self.state['bg'])
        if not intersecting:
            return (bg_color,)
        left, top, _, _ = region
        width_px, height_px = size
        top_full_color = bg_color
        has_partial_above_full = False
        for layer in intersecting:
            x, y, width, height, opacity = self._validate_layer(layer)
            if opacity == 0:
                continue
            if layer.get('kind') != 'rect':
                return None
            if layer.get('radius', 0) != 0:
                raise ValueError('Rounded background edges require a matching raster asset')
            fill_color = self._color(layer['fill'])
            x0 = math.ceil(x - left - .5)
            y0 = math.ceil(y - top - .5)
            x1 = math.ceil(x + width - left - .5) - 1
            y1 = math.ceil(y + height - top - .5) - 1
            if x1 < x0 or y1 < y0:
                continue
            if opacity == 1 and x0 <= 0 and y0 <= 0 and x1 >= width_px - 1 and y1 >= height_px - 1:
                top_full_color = fill_color
                has_partial_above_full = False
            else:
                has_partial_above_full = True
        return None if has_partial_above_full else (top_full_color,)

    def measure(self, layers, text, ink):
        unknown=lambda reason:{'method':'unresolved-authored-background','reason':str(reason),'min_ratio':None}
        if not self.dir:
            return unknown('Local authored layout directory is required')
        if not self.pillow:
            return unknown('Optional Pillow raster measurement is unavailable')
        try:
            x,y,width,height=_box(text)
            if not all(math.isfinite(v)for v in(x,y,width,height)) or width<=0 or height<=0 or x<0 or y<0 or x+width>float(self.state['width']) or y+height>float(self.state['height']):
                raise ValueError('Text bounds leave the declared canvas')
            if text.get('opacity',1)!=1:
                raise ValueError('Unsupported text opacity')
            region=(math.floor(x),math.floor(y),math.ceil(x+width),math.ceil(y+height))
            size=(region[2]-region[0],region[3]-region[1])
            if size[0]*size[1]>runtime_limits.EVIDENCE['maxThumbnailPixels']:
                raise ValueError('Text raster bounds exceed the conservative measurement budget')
            text_box = (x, y, width, height)
            intersecting = []
            has_image = False
            for layer in layers:
                kind = layer.get('kind')
                if kind == 'text':
                    continue
                if _intersection(self._layer_box(layer), text_box):
                    intersecting.append(layer)
                    if kind == 'image':
                        has_image = True
            cache_key = None if has_image else (region, tuple(id(layer) for layer in intersecting))
            colors = self._region_colors_cache.get(cache_key) if cache_key is not None else None
            if colors is None:
                if not has_image:
                    colors = self._solid_rect_colors(intersecting, region, size)
                if colors is None:
                    image=self.pillow[0].new('RGBA',size,self._color(self.state['bg'])+(255,))
                    for layer in intersecting:
                        image=self.pillow[0].alpha_composite(image,self._paint(layer,region))
                    if image.getchannel('A').getextrema()!=(255,255):
                        raise ValueError('Composite background is not fully covered and opaque')
                    # Deduplicating colors does not skip any covered pixel; all distinct pixels participate.
                    rgb_image=image.convert('RGB')
                    data=rgb_image.get_flattened_data() if hasattr(rgb_image,'get_flattened_data') else rgb_image.getdata()
                    colors=frozenset(data)
                if cache_key is not None:
                    self._region_colors_cache[cache_key] = colors
            ratio=min(contrast_ratio(ink,tuple(c/255 for c in color))for color in colors)
            return {'method':'pinned-raster-composite-all-bounding-pixels','min_ratio':ratio,'pixels':size[0]*size[1],
                    'bounds':list(region),'sampling':'Pillow bilinear raster scaling; premultiplied-sRGB gradient stops; outward text crop'}
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as error:
            return unknown(error)


class _Fonts:
    """Resolve candidate font roles to local files via <layout_dir>/fonts/sources.json."""

    def __init__(self, layout_dir):
        self.dir = Path(layout_dir) if layout_dir else None
        self.sources = {}
        self.cache = {}
        if self.dir and (self.dir / 'fonts/sources.json').is_file():
            try:
                self.sources = json.loads((self.dir / 'fonts/sources.json').read_text())
            except (OSError, ValueError):
                self.sources = {}

    def get(self, role, size):
        family, style = role.get('family'), role.get('style', 'Regular')
        record = self.sources.get(family) if isinstance(self.sources, dict) else None
        if isinstance(record, dict) and 'styles' in record:
            record = record['styles'].get(style) if isinstance(record['styles'], dict) else None
        if not isinstance(record, dict) or not record.get('file'):
            return None
        settings = role.get('variationSettings', {})
        key = (family, style, size, tuple(sorted(settings.items())))
        if key not in self.cache:
            self.cache[key] = None
            try:
                from PIL import ImageFont
                path = (self.dir / record['file']).resolve()
                index = record.get('index', 0)
                font = ImageFont.truetype(str(path), max(1, round(size)), index=index)
                if settings:
                    from fontTools.ttLib import TTFont
                    with TTFont(path, fontNumber=index, lazy=True) as face:
                        axes = face['fvar'].axes
                        if set(settings) - {axis.axisTag for axis in axes}:
                            return None
                        font.set_variation_by_axes([settings.get(axis.axisTag, axis.defaultValue) for axis in axes])
                elif font.getname()[1].casefold() != style.casefold():
                    # Use the requested face; a regular face cannot certify that a bold label fits.
                    font.set_variation_by_name(style)
                self.cache[key] = font
            except (ImportError, OSError, ValueError, TypeError, KeyError, AttributeError):
                pass
        return self.cache[key]


def _wrap_lines(value, width, measure):
    lines = 0
    longest = 0.0
    for paragraph in str(value).split('\n'):
        line = ''
        for word in re.findall(r'\S+\s*', paragraph) or ['']:
            if measure((line + word).rstrip()) <= width:
                line += word
                continue
            if line.strip():
                lines += 1
                longest = max(longest, measure(line.rstrip()))
                line = ''
            for char in word:
                if line and measure((line + char).rstrip()) > width:
                    lines += 1
                    longest = max(longest, measure(line.rstrip()))
                    line = ''
                line += char
        lines += 1
        longest = max(longest, measure(line.rstrip()))
    return lines, longest


def _estimate(text, size):
    return sum((1.0 if CJK.match(ch) else .56) * size for ch in text)


class _State:
    def __init__(self, report, candidate, viewport, state_id, state, colors, fonts, entry, strict_fonts, variants=None, pixel_contrast=None, expert=False, aesthetic=False):
        self.report, self.candidate, self.viewport, self.state_id = report, candidate, viewport, state_id
        self.variants = variants or {}
        self.expert = bool(expert)
        self.aesthetic = bool(aesthetic)
        self.state, self.colors, self.fonts, self.entry = state, colors, fonts, entry
        self.width = _finite_float(state['width'], 'state width')
        self.height = _finite_float(state['height'], 'state height')
        self.layers = [l for l in state.get('layers', []) if isinstance(l, dict)]
        self.texts = [l for l in self.layers if l.get('kind') == 'text']
        self.shapes = [l for l in self.layers if l.get('kind') != 'text']
        self._rgb_cache = {}
        self._boxes = {id(l): _box(l) for l in self.layers if all(k in l for k in ('x', 'y', 'w', 'h'))}
        self._text_boxes = [self._boxes[id(t)] for t in self.texts]
        self.metrics = {'text_measurement': 'none'}
        self.strict_fonts = strict_fonts
        self.pixel_contrast = pixel_contrast or _PixelContrast(None, {}, colors, state, layer_boxes=self._boxes)
        if self.pixel_contrast._layer_boxes is not self._boxes:
            self.pixel_contrast._layer_boxes.update(self._boxes)

    def add(self, severity, code, layer, message):
        self.report[severity + 's'].append({'code': code, 'severity': severity, 'candidate': self.candidate['id'],
                                            'viewport': self.viewport, 'state': self.state_id, 'layer': layer,
                                            'message': message, 'fix': FIX[code]})

    def color(self, name):
        cached = self._rgb_cache.get(name)
        if cached is not None:
            return cached
        if name not in self.colors:
            raise ValueError('선언되지 않은 색상 역할: %s/%s' % (self.candidate['id'], name))
        cached = _rgb(self.colors[name])
        self._rgb_cache[name] = cached
        return cached

    def run(self):
        self.contrast()
        self.canvas()
        self.text_boxes()
        self.controls()
        self.bars_and_roles()
        self.composition()
        if self.expert:
            self.expert_checks()
        if self.aesthetic:
            self.aesthetic_checks()
        return self.metrics

    def expert_checks(self):
        self.metrics['expert_architecture'] = _compute_expert_architecture(self.state, self.layers, self._boxes, warn=self.add)

    def aesthetic_checks(self):
        self.metrics['aesthetic_quality'] = _compute_aesthetic_quality(
            self.state, self.candidate, self.viewport, self.layers, self._boxes, self.colors,
            self.entry, variants=self.variants, warn=self.add,
        )

    # -- objective checks -------------------------------------------------
    def background_under(self, index, px, py):
        """Composite every shape below layer `index` covering (px, py); None if an image/gradient decides it."""
        stack = []
        for layer in reversed(self.layers[:index]):
            if layer.get('kind') == 'text' or not _covers(layer, px, py):
                continue
            if layer.get('kind') in ('image', 'gradient'):
                return None
            if layer.get('kind') not in ('rect', 'ellipse'):
                continue
            opacity = _finite_float(layer.get('opacity', 1), 'layer opacity')
            stack.append((self.color(layer['fill']), opacity))
            if opacity >= 1:
                break
        else:
            stack.append((self.color(self.state['bg']), 1.0))
        base = stack[-1][0]  # always opaque: the break above or the state background
        for rgb, opacity in reversed(stack[:-1]):
            base = tuple(o * opacity + b * (1 - opacity) for o, b in zip(rgb, base))
        return base

    def contrast(self):
        worst = None
        measurements = {}
        for index, layer in enumerate(self.layers):
            if layer.get('kind') != 'text' or not str(layer.get('value', '')).strip():
                continue
            x, y, w, h = _box(layer)
            bg = self.background_under(index, x + w / 2, y + h / 2)
            ratio = contrast_ratio(self.color(layer['ink']), bg) if bg is not None else None
            raster = any(previous.get('kind') in ('image','gradient') and _intersection(_box(previous),(x,y,w,h))>0 for previous in self.layers[:index])
            if raster:
                measured = self.pixel_contrast.measure(self.layers[:index], layer, self.color(layer['ink']))
                measurements[layer['id']] = measured
                if measured['min_ratio'] is not None:
                    ratio = min(ratio, measured['min_ratio']) if ratio is not None else measured['min_ratio']
                else:
                    self.add('warning','contrast-unknown',layer['id'],'실제 배경 픽셀 대비를 확정할 수 없습니다: '+measured['reason'])
            elif bg is None:
                self.add('warning','contrast-unknown',layer['id'],'배경을 확정할 수 없습니다.')
            else:
                measurements[layer['id']] = {'method':'authored-solid-center','min_ratio':round(ratio,5)}
            if ratio is None:
                continue
            worst = ratio if worst is None else min(worst, ratio)
            size_val = _finite_float(layer.get('size', 0), 'text size')
            need = 3.0 if size_val >= 24 else 4.5
            if ratio < need:
                self.add('error', 'contrast', layer['id'], '텍스트와 배경의 대비가 %.2f:1로 기준 %.1f:1보다 낮습니다.' % (ratio, need))
        self.metrics['min_contrast'] = round(worst, 2) if worst is not None else None
        self.metrics['contrast_measurements'] = measurements

    def canvas(self):
        containers, owners = {}, {}
        if self.state.get('containers'):
            try:
                targets = [*self.layers,
                           *({'id': key, **dict(zip(('x', 'y', 'w', 'h'), box))} for key, box in (self.state.get('control_boxes') or {}).items()),
                           *({'id': key, **dict(zip(('x', 'y', 'w', 'h'), button.get('box', [])))} for key, button in (self.state.get('product_buttons') or {}).items() if isinstance(button, dict))]
                normalized = normalize_layer_containers({**self.state, 'layers': targets})
                containers = {item['key']: item for item in normalized['containers']}
                owners = {child: item['key'] for item in containers.values() for child in item['children']}
            except (ValueError, TypeError):
                # Invalid declarations grant no exception to the ordinary off-canvas check.
                pass

        def inside_scroll(layer):
            projected = list(_box(layer))
            owner = owners.get(layer['id'])
            while owner is not None:
                item = containers[owner]
                if item['kind'] == 'frame' and item.get('clip') is True:
                    clip = list(item['box'])
                    parent = item.get('parent')
                    while parent is not None:
                        ancestor = containers[parent]
                        if ancestor['kind'] == 'frame':
                            clip[0] += ancestor['box'][0]
                            clip[1] += ancestor['box'][1]
                        parent = ancestor.get('parent')
                    for position, size, axis in ((0, 2, 'horizontal'), (1, 3, 'vertical')):
                        if projected[position] < clip[position] - CANVAS_SLACK or projected[position] + projected[size] > clip[position] + clip[size] + CANVAS_SLACK:
                            if item.get('scroll') not in (axis, 'both'):
                                return False
                            # Only this canvas check projects scroll viewports; every other check keeps raw boxes.
                            projected[position], projected[size] = clip[position], clip[size]
                owner = item.get('parent')
            x, y, w, h = projected
            return max(-x, -y, x + w - self.width, y + h - self.height) <= CANVAS_SLACK

        for layer in self.layers:
            if not all(k in layer for k in ('x', 'y', 'w', 'h')):
                continue
            x, y, w, h = _box(layer)
            outside = max(-x, -y, x + w - self.width, y + h - self.height)
            if outside > CANVAS_SLACK and not inside_scroll(layer):
                bleed = layer.get('kind') != 'text' and layer.get('role') in BLEED_ROLES
                self.add('warning' if bleed else 'error', 'off-canvas', layer['id'],
                         '레이어가 프레임 밖으로 %gpx 나갑니다.' % round(outside, 1))

    def text_boxes(self):
        text_boxes = self._text_boxes
        for i, a in enumerate(self.texts):
            ba = text_boxes[i]
            area_a = ba[2] * ba[3]
            for j in range(i + 1, len(self.texts)):
                bb = text_boxes[j]
                smaller = min(area_a, bb[2] * bb[3])
                if smaller > 0 and _intersection(ba, bb) > OVERLAP_SHARE * smaller:
                    self.add('error', 'text-overlap', self.texts[j]['id'], '텍스트 "%s"와 "%s"의 박스가 겹칩니다.' % (a['id'], self.texts[j]['id']))
        measured = estimated = 0
        for layer in self.texts:
            size = _finite_float(layer.get('size', 0), 'text size')
            if size < MIN_TEXT:
                self.add('error', 'tiny-text', layer['id'], '글자 크기 %g가 최소 %d보다 작습니다.' % (size, MIN_TEXT))
            value = str(layer.get('value', ''))
            if not value.strip() or size <= 0:
                continue
            font_role = self.candidate.get('fonts', {}).get(layer.get('font', 'body'), {})
            font = self.fonts.get(font_role, size)
            if font is not None:
                def glyph_width(text):
                    return font.getlength(text) * size / font.size
                measured += 1
            else:
                def glyph_width(text, size=size):
                    return _estimate(text, size)
                estimated += 1
            x, y, w, h = _box(layer)
            raw_leading = layer.get('leading')
            leading = _finite_float(raw_leading, 'text leading') if raw_leading is not None else size * 1.2
            tracking = _finite_float(layer.get('letter_spacing', 0), 'text letter_spacing')
            def measure(text):
                return glyph_width(text) + max(0, len(text) - 1) * tracking
            lines, longest = _wrap_lines(value, w + .5, measure)
            if lines * leading > h + 1 or longest > w + .5 or ('max_lines' in layer and lines > layer['max_lines']):
                if font is not None:
                    self.add('error', 'text-overflow', layer['id'], '텍스트가 %d줄(%gpx)로 박스 높이 %gpx를 넘습니다.' % (lines, lines * leading, h))
                else:
                    self.add('warning', 'text-overflow-estimated', layer['id'], '추정 폭으로 %d줄(%gpx)이 되어 박스 높이 %gpx를 넘을 수 있습니다.' % (lines, lines * leading, h))
        self.metrics['text_measurement'] = 'measured' if measured and not estimated else 'estimated' if estimated and not measured else 'mixed' if measured else 'none'

    def controls(self):
        min_h = CONTROL_MIN_H.get(self.viewport, 44)
        controls = [(key, box, self.variants.get(key)) for key, box in (self.state.get('control_boxes') or {}).items()]
        controls.extend((key, spec.get('box'), spec.get('variant')) for key, spec in (self.state.get('product_buttons') or {}).items() if isinstance(spec, dict))
        for control_id, box, variant in controls:
            if not (isinstance(box, list) and len(box) == 4):
                continue
            bx = tuple(_finite_float(v, f'control box {control_id}') for v in box)
            if bx[3] < min_h or bx[2] < CONTROL_MIN_W:
                self.add('error', 'control-size', control_id, '버튼 영역 %gx%g가 최소 %dx%d보다 작습니다.' % (bx[2], bx[3], CONTROL_MIN_W, min_h))
            for layer, tbox in zip(self.texts, self._text_boxes):
                if _intersection(bx, tbox) > 0:
                    self.add('error', 'control-text-overlap', control_id, '버튼 영역이 텍스트 "%s"와 겹칩니다.' % layer['id'])
            self.control_colors(control_id, bx, variant)

    def control_colors(self, control_id, bx, variant):
        """A button must read against its own label and against what it sits on.

        The variant a control uses lives in the annotations; without them only a
        defect shared by every declared variant is certain enough to block.
        """
        styles = (self.candidate.get('control_styles') or {}).get(self.viewport) or {}
        known = styles.get(variant)
        rows = [known] if isinstance(known, dict) else [s for s in styles.values() if isinstance(s, dict)]
        rows = [s for s in rows if 'fill' in s and (s['fill'] is None or s['fill'] in self.colors) and s.get('ink') in self.colors]
        if not rows:
            return
        bg = self.background_under(len(self.layers), bx[0] + bx[2] / 2, bx[1] + bx[3] / 2)
        labels, fills = [], []
        for style in rows:
            fill = self.color(style['fill']) if style['fill'] is not None else None
            style_font_size = style.get('fontSize')
            need = 3.0 if (_finite_float(style_font_size, 'control fontSize') if style_font_size is not None else 0.0) >= 24 else 4.5
            if fill is None:
                px = _finite_float(style.get('paddingX', 0), 'control paddingX')
                py = _finite_float(style.get('paddingY', 0), 'control paddingY')
                label = dict(x=bx[0]+px, y=bx[1]+py, w=bx[2]-2*px, h=bx[3]-2*py)
                measured = self.pixel_contrast.measure(self.layers, label, self.color(style['ink']))
                self.metrics.setdefault('contrast_measurements', {})[control_id+'.label'] = measured
                ratio = measured['min_ratio']
                if ratio is None:
                    raster = any(l.get('kind') in ('image','gradient') and _intersection(_box(l), bx)>0 for l in self.layers)
                    ratio = contrast_ratio(self.color(style['ink']), bg) if bg is not None and not raster else None
                    if ratio is None:
                        self.add('warning', 'contrast-unknown', control_id, '실제 버튼 배경 픽셀 대비를 확정할 수 없습니다: '+measured['reason'])
                if ratio is not None:
                    labels.append((ratio, need))
            else:
                labels.append((contrast_ratio(self.color(style['ink']), fill), need))
            if bg is not None:
                # An outlined control can have the same surface as its container.
                stroke = style.get('stroke')
                stroke_w = _finite_float(style.get('stroke_width', 1), 'control stroke_width')
                if stroke in self.colors and stroke_w >= 1 and contrast_ratio(self.color(stroke), bg) >= 3:
                    fills.append(contrast_ratio(self.color(stroke), bg))
                elif fill is not None:
                    fills.append(contrast_ratio(fill, bg))
        if labels and all(ratio < need for ratio, need in labels):
            ratio, need = max(labels)
            self.add('error', 'control-label-contrast', control_id, '버튼 글자와 버튼 색의 대비가 %.2f:1로 기준 %.1f:1보다 낮습니다.' % (ratio, need))
        if fills and all(ratio < CONTROL_FILL_MIN for ratio in fills):
            self.add('error', 'control-invisible', control_id, '버튼 색이 놓인 배경과 %.2f:1로 거의 같아 버튼이 보이지 않습니다.' % max(fills))

    # -- heuristic warnings -----------------------------------------------
    def bars_and_roles(self):
        frame_area = self.width * self.height
        ornament_count = 0
        ornament_area = 0.0
        blockers = [_box(l) for l in self.layers if l.get('kind') in ('text', 'image')]
        for layer in self.shapes:
            role = layer.get('role')
            if role is None:
                self.add('warning', 'missing-role', layer['id'], '도형 레이어에 role이 없습니다.')
            elif role not in ROLES:
                self.add('warning', 'missing-role', layer['id'], '알 수 없는 role "%s"입니다.' % role)
            if role in (None, 'ornament') and all(k in layer for k in ('w', 'h')):
                x, y, w, h = _box(layer)
                ornament_count += 1
                ornament_area += max(w, 0) * max(h, 0)
                thin, long = min(w, h), max(w, h)
                if (layer.get('kind') == 'rect' and thin > 0 and thin <= BAR_THICKNESS and long / thin >= BAR_RATIO
                        and not any(_intersection((x, y, w, h), b) > 0 for b in blockers)):
                    self.add('warning', 'placeholder-bar', layer['id'],
                             '%gx%g 단색 막대가 의미 없이 놓여 placeholder처럼 보입니다.' % (w, h))
        if ornament_count > ORNAMENT_COUNT or (frame_area and ornament_area / frame_area > ORNAMENT_SHARE):
            self.add('warning', 'ornament-heavy', None, '역할 없는·장식 도형이 %d개, 프레임의 %d%%를 차지합니다.'
                     % (ornament_count, round(100 * ornament_area / frame_area) if frame_area else 0))
        self.metrics['ornament_count'] = ornament_count
        self.metrics['ornament_share'] = round(ornament_area / frame_area, 3) if frame_area else 0

    def composition(self):
        visual = [l for l in self.shapes if l.get('kind') in ('image', 'gradient', 'ellipse') or l.get('role') in VISUAL_ROLES]
        if self.entry and not visual:
            self.add('warning', 'no-visual-anchor', None, '진입 화면에 이미지·일러스트·타원·그라디언트 같은 시각적 중심이 없습니다.')
        texts = [l for l in self.texts if str(l.get('value', '')).strip()]
        if len(texts) >= 3 and all(l.get('align') == 'center' for l in texts):
            centers = [_finite_float(l['x'], 'text x') + _finite_float(l['w'], 'text w') / 2 for l in texts]
            if max(centers) - min(centers) <= 2:
                self.add('warning', 'all-centered', None, '텍스트 %d개가 모두 같은 축에 가운데 정렬되어 있습니다.' % len(texts))
        sizes = sorted({_finite_float(l.get('size', 0), 'text size') for l in texts})
        if texts and (len(sizes) <= 2 or len(sizes) > 6):
            self.add('warning', 'type-scale', None, '서로 다른 글자 크기가 %d개입니다(권장 3–5).' % len(sizes))
        frame_area = self.width * self.height
        area = sum(_box(l)[2] * _box(l)[3] for l in texts + visual)
        density = min(area / frame_area, 1) if frame_area else 0
        if density < DENSITY_MIN:
            self.add('warning', 'low-density', None, '텍스트와 시각 요소가 프레임의 %d%%만 차지합니다.' % round(100 * density))
        self.metrics.update(type_sizes=[round(s, 2) for s in sizes], density=round(density, 3), visual_layers=len(visual))


def _candidates(layout):
    rows = layout.get('candidates')
    if isinstance(rows, dict):
        rows = [dict(row, id=row.get('id', key)) for key, row in rows.items()]
    if not isinstance(rows, list) or not rows:
        raise ValueError('authored native layout에 candidates가 없습니다.')
    return rows


def _variants(candidate, layout_dir):
    """control id -> visual variant, read from the annotations beside the candidate graph when present."""
    path = (candidate.get('graph') or {}).get('path')
    if not layout_dir or not isinstance(path, str):
        return {}
    try:
        notes = json.loads((Path(layout_dir) / path).with_name('annotations.json').read_text())
    except (OSError, ValueError):
        return {}
    result = {}
    for note in notes if isinstance(notes, list) else []:
        if isinstance(note, dict) and isinstance(note.get('visual_variant'), str):
            for control_id in [note.get('control_id')] + list(note.get('control_ids') or []):
                if isinstance(control_id, str):
                    result[control_id] = note['visual_variant']
    return result


def _compute_expert_architecture(state, layers, boxes, warn=None):
    """Compute per-state expert Figma architecture metrics and optional warnings."""
    raw_grids = state.get('layout_grids')
    has_grid = isinstance(raw_grids, list) and len(raw_grids) > 0
    containers = [c for c in (state.get('containers') or []) if isinstance(c, dict)]
    auto_containers = [c for c in containers if c.get('kind') == 'auto-layout']
    grid_containers = [c for c in auto_containers if (c.get('layout') or {}).get('direction') == 'GRID']
    covered_ids = {cid for c in auto_containers for cid in (c.get('children') or ())}
    non_bg = [l for l in layers if l.get('role') != 'background']
    total_items = len(non_bg)
    auto_covered = sum(1 for l in non_bg if l.get('id') in covered_ids)
    auto_ratio = round(min(1.0, auto_covered / total_items), 3) if total_items else 1.0

    align_ok = 0
    align_total = 0
    first_off_grid = None

    def on_grid(val):
        return abs(val - round(val / 8.0) * 8.0) <= 0.5 or (val <= 20 and abs(val - round(val / 4.0) * 4.0) <= 0.5)

    for layer in non_bg:
        if layer.get('role') in BLEED_ROLES:
            continue
        for coord in ('x', 'y'):
            val = layer.get(coord)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                align_total += 1
                if on_grid(float(val)):
                    align_ok += 1
                elif first_off_grid is None:
                    first_off_grid = layer.get('id', 'layer')

    spacing_values = set()
    bounds_count = 0
    effect_styled_count = 0
    auto_solve_count = 0
    for container in auto_containers:
        layout = container.get('layout') or {}
        if container.get('origin') is not None or container.get('auto_solve') is not None:
            auto_solve_count += 1
        if any(container.get(k) is not None or layout.get(k) is not None for k in ('min_width', 'max_width', 'min_height', 'max_height', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight')):
            bounds_count += 1
        if container.get('effectStyleId') or (isinstance(container.get('effects'), list) and container['effects']):
            effect_styled_count += 1
        for key in ('gap', 'row_gap', 'column_gap', 'counter_gap'):
            val = layout.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val > 0:
                rval = round(float(val), 1)
                spacing_values.add(rval)
                align_total += 1
                if on_grid(rval):
                    align_ok += 1
                elif first_off_grid is None:
                    first_off_grid = container.get('key', 'container')
        pad = layout.get('padding')
        if isinstance(pad, list):
            for val in pad:
                if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val > 0:
                    rval = round(float(val), 1)
                    spacing_values.add(rval)
                    align_total += 1
                    if on_grid(rval):
                        align_ok += 1
                    elif first_off_grid is None:
                        first_off_grid = container.get('key', 'container')

    if not auto_containers and len(non_bg) >= 2:
        ordered_y = sorted((boxes[id(l)], l.get('id', '')) for l in non_bg if id(l) in boxes)
        for idx in range(1, len(ordered_y)):
            delta = round(ordered_y[idx][0][1] - (ordered_y[idx - 1][0][1] + ordered_y[idx - 1][0][3]), 1)
            if 0 < delta < 200:
                spacing_values.add(delta)

    align_ratio = round(align_ok / align_total, 3) if align_total else 1.0

    pattern_groups = {}
    for layer in non_bg:
        if layer.get('role') in ('background', 'divider') or any(k in layer for k in ('component_id', 'component', 'variant')):
            continue
        lid = id(layer)
        if lid not in boxes:
            continue
        _lx, _ly, lw, lh = boxes[lid]
        sig = (layer.get('kind'), int(round(lw / 4.0) * 4), int(round(lh / 4.0) * 4), layer.get('fill') or layer.get('ink') or layer.get('role') or '')
        pattern_groups.setdefault(sig, []).append(layer.get('id', 'layer'))
    repeated = [ids for ids in pattern_groups.values() if len(ids) >= 3]
    repeated_count = len(repeated)

    effect_styled_count += sum(1 for layer in non_bg if layer.get('effectStyleId') or (isinstance(layer.get('effects'), list) and layer['effects']))
    result = {
        'has_layout_grid': has_grid,
        'layout_grid_count': len(raw_grids) if isinstance(raw_grids, list) else 0,
        'autolayout_coverage': auto_ratio,
        'autolayout_container_count': len(auto_containers),
        'grid_container_count': len(grid_containers),
        'grid_8px_alignment_ratio': align_ratio,
        'repeated_uncomponentized_groups': repeated_count,
        'distinct_spacing_sizes': len(spacing_values),
        'responsive_bounds_count': bounds_count,
        'effect_styled_count': effect_styled_count,
        'auto_solve_container_count': auto_solve_count,
        'has_explicit_mode': bool(state.get('explicit_mode')),
    }
    if warn is not None:
        if not has_grid:
            warn('warning', 'missing-layout-grid', 'screen', '화면에 반응형 컬럼·공간 layout_grids가 선언되지 않았습니다.')
        if total_items >= 3 and auto_ratio < 0.5:
            warn('warning', 'low-autolayout-coverage', 'screen', '요소의 Auto Layout 커버리지(%.0f%%)가 기준 50%%보다 낮습니다.' % (auto_ratio * 100))
        if repeated_count > 0:
            warn('warning', 'repeated-uncomponentized-pattern', repeated[0][0], '반복되는 동일 구조 패턴 %d개 그룹이 컴포넌트로 추출되지 않았습니다.' % repeated_count)
        if align_total >= 4 and align_ratio < 0.75:
            warn('warning', 'off-8px-grid', first_off_grid or 'screen', '8px 공간 그리드 정렬 비율(%.0f%%)이 기준 75%%보다 낮습니다.' % (align_ratio * 100))
        if len(spacing_values) > 8:
            warn('warning', 'magic-number-proliferation', 'screen', '고유 간격·패딩 수치가 %d종으로 과다하여 스케일 토큰 정리가 필요합니다.' % len(spacing_values))
    return result


_AESTHETIC_WARNING_CODES = (
    'weak-type-hierarchy',
    'text-overcrowding',
    'ai-slop-pattern',
    'whitespace-imbalance',
    'weak-cta-hierarchy',
)
_EXPERT_WARNING_CODES = (
    'missing-layout-grid',
    'low-autolayout-coverage',
    'repeated-uncomponentized-pattern',
    'off-8px-grid',
    'magic-number-proliferation',
)


def _safe_rgb(colors, value):
    if isinstance(value, str) and value in colors:
        try:
            return _rgb(colors[value])
        except ValueError:
            return None
    if isinstance(value, str) and value.startswith('#') and len(value) == 7:
        try:
            return _rgb(value)
        except ValueError:
            return None
    return None


def _is_violet_slop_rgb(rgb):
    if not rgb:
        return False
    h, _l, s = colorsys.rgb_to_hls(*rgb)
    hue_deg = h * 360.0
    return 230.0 <= hue_deg <= 295.0 and s >= 0.45


def _occupied_ratio_grid(width, height, boxes):
    if width <= 0 or height <= 0 or not boxes:
        return 0.0
    cols, rows = 32, 32
    mask = [0] * rows
    cw, ch = width / cols, height / rows
    for bx, by, bw, bh in boxes:
        if bw <= 0 or bh <= 0:
            continue
        c0 = max(0, min(cols - 1, int(bx / cw)))
        c1 = max(0, min(cols - 1, int((bx + bw - 1e-6) / cw)))
        r0 = max(0, min(rows - 1, int(by / ch)))
        r1 = max(0, min(rows - 1, int((by + bh - 1e-6) / ch)))
        row_bits = ((1 << (c1 - c0 + 1)) - 1) << c0
        for r in range(r0, r1 + 1):
            mask[r] |= row_bits
    return sum(m.bit_count() for m in mask) / float(cols * rows)


def _collect_state_controls(state, variants, candidate=None):
    cand_variants = (candidate.get('variants') or {}) if isinstance(candidate, dict) else {}
    vmap = variants or {}
    controls = [(key, box, vmap.get(key) or cand_variants.get(key)) for key, box in (state.get('control_boxes') or {}).items()]
    for key, spec in (state.get('product_buttons') or {}).items():
        if isinstance(spec, dict):
            controls.append((key, spec.get('box'), spec.get('variant')))
    return controls


def _compute_aesthetic_quality(state, candidate, viewport, layers, boxes, colors, entry, variants=None, warn=None):
    """Compute quantitative anti-slop aesthetic metrics, warnings, and structured remediations."""
    width = float(state.get('width') or 0)
    height = float(state.get('height') or 0)
    frame_area = max(width * height, 1.0)
    texts = [l for l in layers if l.get('kind') == 'text' and str(l.get('value', '')).strip()]
    non_bg = [l for l in layers if l.get('role') != 'background']
    remediations = []

    def record(code, category, priority, target_layer, message, metric, observed, target, affected=None):
        if warn is not None:
            warn('warning', code, target_layer, message)
        remediations.append({
            'code': code,
            'category': category,
            'priority': priority,
            'count': len(affected) if affected else 1,
            'layers': list(affected) if affected else ([target_layer] if target_layer else []),
            'metric': metric,
            'observed': observed,
            'target': target,
            'fix': FIX[code],
        })

    # 1. Typography hierarchy & line-height rhythm + text overcrowding
    sizes = [float(l['size']) for l in texts if isinstance(l.get('size'), (int, float)) and not isinstance(l.get('size'), bool) and math.isfinite(l['size']) and l['size'] > 0]
    type_contrast = round(max(sizes) / min(sizes), 3) if len(sizes) >= 2 else 1.0
    bad_leading = []
    for t in texts:
        tsize = t.get('size')
        tlead = t.get('leading')
        if isinstance(tsize, (int, float)) and isinstance(tlead, (int, float)) and not isinstance(tsize, bool) and not isinstance(tlead, bool) and tsize > 0 and math.isfinite(tlead):
            ratio = float(tlead) / float(tsize)
            if (tsize <= 20 and (ratio < 1.15 or ratio > 2.0)) or (tsize > 20 and (ratio < 0.95 or ratio > 1.7)):
                bad_leading.append(t.get('id', 'text'))
    weak_type = (len(texts) >= 2 and type_contrast < 1.5) or bool(bad_leading)
    if weak_type:
        layer_id = bad_leading[0] if bad_leading else (texts[0].get('id', 'screen') if texts else 'screen')
        msg = (
            '제목/본문 글자 크기 대비(%.2fx)가 낮거나 행간 비율이 부자연스럽습니다.' % type_contrast
            if len(texts) >= 2 and type_contrast < 1.5
            else '텍스트 %s의 행간 비율이 가독 권장 범위를 벗어났습니다.' % layer_id
        )
        record('weak-type-hierarchy', 'typography', 'high', layer_id, msg, 'type_contrast_ratio', type_contrast, '>= 1.5', bad_leading or [t.get('id', 'text') for t in texts[:3]])

    text_area = sum(boxes[id(t)][2] * boxes[id(t)][3] for t in texts if id(t) in boxes)
    text_density = round(min(1.0, text_area / frame_area), 3)
    if text_density > 0.55:
        record('text-overcrowding', 'typography', 'medium', 'screen', '텍스트 면적이 프레임의 %.0f%%를 차지해 시각적으로 과밀합니다.' % (text_density * 100), 'text_density', text_density, '<= 0.55', [t.get('id', 'text') for t in texts[:4]])

    # 2. Anti-slop cliché pattern signals
    card_groups = {}
    shadow_layers = []
    surface_radii = []
    violet_slop_layers = []
    for layer in non_bg:
        role = layer.get('role')
        if layer.get('kind') in ('rect', 'frame') and role in ('surface', 'frame', None) and id(layer) in boxes:
            _lx, _ly, lw, lh = boxes[id(layer)]
            sig = (int(round(lw / 8.0) * 8), int(round(lh / 8.0) * 8), layer.get('fill') or '', round(float(layer.get('radius') or 0), 1))
            card_groups.setdefault(sig, []).append(layer.get('id', 'layer'))
        has_legacy_shadows = isinstance(layer.get('shadows'), list) and bool(layer['shadows'])
        has_effect_shadows = any(
            isinstance(eff, dict) and eff.get('type') in ('DROP_SHADOW', 'INNER_SHADOW') and eff.get('visible', True) is not False
            for eff in (layer.get('effects') or ())
        )
        if has_legacy_shadows or has_effect_shadows:
            shadow_layers.append(layer.get('id', 'layer'))
        if layer.get('kind') == 'rect' and role in ('surface', 'frame'):
            surface_radii.append(float(layer.get('radius') or 0))
        if layer.get('kind') == 'gradient':
            for stop in layer.get('stops') or ():
                if isinstance(stop, dict) and _is_violet_slop_rgb(_safe_rgb(colors, stop.get('color'))):
                    violet_slop_layers.append(layer.get('id', 'gradient'))
                    break
        elif _is_violet_slop_rgb(_safe_rgb(colors, layer.get('fill'))):
            violet_slop_layers.append(layer.get('id', 'layer'))

    for container in (state.get('containers') or ()):
        if not isinstance(container, dict):
            continue
        has_c_legacy = isinstance(container.get('shadows'), list) and bool(container['shadows'])
        has_c_effect = any(
            isinstance(eff, dict) and eff.get('type') in ('DROP_SHADOW', 'INNER_SHADOW') and eff.get('visible', True) is not False
            for eff in (container.get('effects') or ())
        )
        if has_c_legacy or has_c_effect:
            shadow_layers.append(container.get('key', 'container'))

    uniform_cards = max((ids for ids in card_groups.values()), key=len, default=[])
    uniform_large_radius = (
        len(surface_radii) >= 4
        and sum(1 for r in surface_radii if r >= 12) >= len(surface_radii) * 0.8
        and len({round(r) for r in surface_radii}) == 1
    )
    slop_reasons = []
    if len(uniform_cards) >= 4:
        slop_reasons.append('균일 카드 %d개 반복' % len(uniform_cards))
    if violet_slop_layers and (any(l.get('kind') == 'gradient' for l in non_bg) or len(shadow_layers) >= 4 or uniform_large_radius):
        slop_reasons.append('보라·인디고 계열 그라디언트/글로우 편중')
    if len(shadow_layers) >= 6:
        slop_reasons.append('과도한 그림자 레이어(%d개)' % len(shadow_layers))
    if uniform_large_radius and len(uniform_cards) >= 3:
        slop_reasons.append('모든 카드에 동일한 큰 반경(%dpx) 반복' % round(surface_radii[0]))

    if slop_reasons:
        affected = (uniform_cards[:4] if len(uniform_cards) >= 4 else violet_slop_layers[:4] or shadow_layers[:4])
        record('ai-slop-pattern', 'anti-slop', 'medium', affected[0] if affected else 'screen', 'AI 템플릿 전형 패턴이 감지되었습니다(%s).' % ', '.join(slop_reasons), 'slop_signal_count', len(slop_reasons), '0', affected)

    # 3. Whitespace / negative space balance via union bitmask grid
    controls = _collect_state_controls(state, variants, candidate=candidate)
    occ_boxes = [boxes[id(l)] for l in non_bg if id(l) in boxes]
    for _cid, box, _var in controls:
        if isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in box):
            occ_boxes.append((float(box[0]), float(box[1]), float(box[2]), float(box[3])))
    whitespace_ratio = round(max(0.0, 1.0 - _occupied_ratio_grid(width, height, occ_boxes)), 3)
    if whitespace_ratio < 0.20 or (entry and (non_bg or controls) and whitespace_ratio > 0.88):
        msg = (
            '여백 비율(%.0f%%)이 20%% 미만으로 화면이 과밀합니다.' % (whitespace_ratio * 100)
            if whitespace_ratio < 0.20
            else '진입 화면 여백 비율(%.0f%%)이 88%%를 넘어 시각적 밀도가 부족합니다.' % (whitespace_ratio * 100)
        )
        record('whitespace-imbalance', 'balance', 'medium', 'screen', msg, 'whitespace_ratio', whitespace_ratio, '0.20..0.88', [])

    # 4. Primary CTA focal prominence
    cta_styles = (candidate.get('control_styles') or {}).get(viewport) or {}
    bg_rgb = _safe_rgb(colors, state.get('bg'))
    primary_ctas = []
    weak_ctas = []
    cta_areas = []
    for cid, box, variant in controls:
        if not (isinstance(box, list) and len(box) == 4):
            continue
        style = cta_styles.get(variant) if isinstance(variant, str) else None
        if not isinstance(style, dict) and len(cta_styles) == 1:
            only_style = next(iter(cta_styles.values()))
            style = only_style if isinstance(only_style, dict) else None
        area = max(0.0, float(box[2])) * max(0.0, float(box[3]))
        fill_name = style.get('fill') if isinstance(style, dict) else None
        fill_rgb = _safe_rgb(colors, fill_name)
        cr = round(contrast_ratio(fill_rgb, bg_rgb), 2) if (fill_rgb and bg_rgb) else None
        v_low = str(variant or '').casefold()
        is_secondary_hint = any(tok in v_low for tok in ('secondary', 'ghost', 'outline', 'subtle', 'text', 'link'))
        is_primary_fill = bool(fill_name) and not is_secondary_hint and (cr is None or cr >= 2.5)
        cta_areas.append((cid, area, is_primary_fill, fill_name, cr))
        if is_primary_fill:
            primary_ctas.append((cid, fill_name, area))
        elif fill_rgb and bg_rgb and cr is not None and cr < 3.0 and any(tok in v_low for tok in ('primary', 'cta', 'submit', 'main')):
            weak_ctas.append(cid)

    cta_problem = None
    if len(primary_ctas) >= 2 and len({f for _id, f, _a in primary_ctas}) == 1:
        cta_problem = ('중요도 강조 CTA 버튼 %d개(%s)가 동일 강조 색상을 공유해 시선이 분산됩니다.' % (len(primary_ctas), ', '.join(c[0] for c in primary_ctas[:3])), [c[0] for c in primary_ctas])
    elif weak_ctas:
        cta_problem = ('주 CTA 버튼(%s)과 배경의 대비가 3.0:1 미만으로 시인성이 약합니다.' % weak_ctas[0], weak_ctas)
    elif primary_ctas and len(cta_areas) >= 2:
        max_sec_area = max((a for _cid, a, isp, _f, _c in cta_areas if not isp), default=0.0)
        max_pri_area = max(a for _cid, _f, a in primary_ctas)
        if max_sec_area > 0 and max_pri_area < max_sec_area * 0.85:
            cta_problem = ('주 CTA 크기가 보조 컨트롤보다 작아 시각적 우선순위가 약합니다.', [c[0] for c in primary_ctas])
    if cta_problem:
        msg, affected = cta_problem
        record('weak-cta-hierarchy', 'hierarchy', 'high', affected[0], msg, 'primary_cta_count', len(primary_ctas), '1 distinct prominent CTA', affected)

    return {
        'type_contrast_ratio': type_contrast,
        'text_density': text_density,
        'whitespace_ratio': whitespace_ratio,
        'uniform_card_cluster': len(uniform_cards),
        'shadow_layer_count': len(shadow_layers),
        'primary_cta_count': len(primary_ctas),
        'remediations': remediations,
    }


def _summarize_aesthetic_rows(rows):
    n = len(rows)
    remediations = [item for r in rows for item in r.get('remediations', ())]
    return {
        'screen_count': n,
        'avg_type_contrast_ratio': round(sum(r['type_contrast_ratio'] for r in rows) / n, 3) if n else 0.0,
        'max_text_density': max((r['text_density'] for r in rows), default=0.0),
        'avg_whitespace_ratio': round(sum(r['whitespace_ratio'] for r in rows) / n, 3) if n else 0.0,
        'max_uniform_card_cluster': max((r['uniform_card_cluster'] for r in rows), default=0),
        'max_shadow_layer_count': max((r['shadow_layer_count'] for r in rows), default=0),
        'remediations': remediations,
    }


def _summarize_expert_rows(expert_rows):
    n = len(expert_rows)
    return {
        'screen_count': n,
        'layout_grid_coverage': round(sum(1 for r in expert_rows if r['has_layout_grid']) / n, 3) if n else 0.0,
        'autolayout_coverage': round(sum(r['autolayout_coverage'] for r in expert_rows) / n, 3) if n else 0.0,
        'grid_8px_alignment_ratio': round(sum(r['grid_8px_alignment_ratio'] for r in expert_rows) / n, 3) if n else 0.0,
        'grid_container_count': sum(r['grid_container_count'] for r in expert_rows),
        'repeated_uncomponentized_groups': sum(r['repeated_uncomponentized_groups'] for r in expert_rows),
        'max_distinct_spacing_sizes': max((r['distinct_spacing_sizes'] for r in expert_rows), default=0),
        'responsive_bounds_count': sum(r.get('responsive_bounds_count', 0) for r in expert_rows),
        'effect_styled_count': sum(r.get('effect_styled_count', 0) for r in expert_rows),
        'auto_solve_container_count': sum(r.get('auto_solve_container_count', 0) for r in expert_rows),
        'multi_mode_enabled': any(r.get('has_explicit_mode') for r in expert_rows),
    }


def evaluate(layout, layout_dir=None, strict=False, expert=False, aesthetic=False):
    if not isinstance(layout, dict) or layout.get('schema') not in (LAYOUT_SCHEMA, schema_ids.ID['authoredNativeProduction']):
        raise ValueError('schema %s의 authored native layout이 필요합니다.' % LAYOUT_SCHEMA)
    expert_mode = bool(expert or layout.get('expert_architecture') is True)
    aesthetic_mode = bool(aesthetic or expert_mode or layout.get('aesthetic_gate') is True or layout.get('aesthetic_quality') is True)
    report = {'schema': SCHEMA, 'passed': False, 'strict': bool(strict), 'errors': [], 'warnings': [], 'metrics': {}}
    fonts = _Fonts(layout_dir)
    asset_cache = {}
    pillow = None
    if layout_dir:
        try:
            from PIL import Image, ImageDraw, ImageChops
            pillow = (Image, ImageDraw, ImageChops)
        except ImportError:
            pass
    for candidate in _candidates(layout):
        colors = candidate.get('colors') or {}
        variants = _variants(candidate, layout_dir)
        for viewport, states in (candidate.get('state_layouts') or {}).items():
            for index, (state_id, state) in enumerate(states.items()):
                checker = _State(
                    report, candidate, viewport, state_id, state, colors, fonts, index == 0, strict, variants,
                    _PixelContrast(layout_dir, layout.get('assets', {}), colors, state, asset_cache=asset_cache, pillow=pillow),
                    expert=expert_mode,
                    aesthetic=aesthetic_mode,
                )
                report['metrics']['%s/%s/%s' % (candidate['id'], viewport, state_id)] = checker.run()
    if expert_mode:
        expert_rows = [m['expert_architecture'] for m in report['metrics'].values() if isinstance(m.get('expert_architecture'), dict)]
        report['expert_architecture'] = _summarize_expert_rows(expert_rows)
        report['expert_summary'] = {
            'enabled': True,
            'expert_warnings': sum(1 for w in report['warnings'] if w['code'] in _EXPERT_WARNING_CODES),
        }
    if aesthetic_mode:
        aesthetic_rows = [m['aesthetic_quality'] for m in report['metrics'].values() if isinstance(m.get('aesthetic_quality'), dict)]
        report['aesthetic_quality'] = _summarize_aesthetic_rows(aesthetic_rows)
        report['aesthetic_summary'] = {
            'enabled': True,
            'aesthetic_warnings': sum(1 for w in report['warnings'] if w['code'] in _AESTHETIC_WARNING_CODES),
        }
    report['passed'] = not report['errors'] and not (strict and report['warnings'])
    report['summary'] = summarize(report)
    return report


def expert_metrics(layout, layout_dir=None):
    """Evaluate read-only senior Figma architecture coverage metrics without mutating default evaluate() output."""
    if not isinstance(layout, dict) or layout.get('schema') not in (LAYOUT_SCHEMA, schema_ids.ID['authoredNativeProduction']):
        raise ValueError('schema %s의 authored native layout이 필요합니다.' % LAYOUT_SCHEMA)
    expert_rows = []
    for candidate in _candidates(layout):
        for _viewport, states in (candidate.get('state_layouts') or {}).items():
            for _state_id, state in states.items():
                layers = [l for l in state.get('layers', []) if isinstance(l, dict)]
                boxes = {id(l): _box(l) for l in layers if all(k in l for k in ('x', 'y', 'w', 'h'))}
                expert_rows.append(_compute_expert_architecture(state, layers, boxes))
    return _summarize_expert_rows(expert_rows)


def aesthetic_metrics(layout, layout_dir=None):
    """Evaluate read-only quantitative anti-slop aesthetic metrics without mutating default evaluate() output."""
    if not isinstance(layout, dict) or layout.get('schema') not in (LAYOUT_SCHEMA, schema_ids.ID['authoredNativeProduction']):
        raise ValueError('schema %s의 authored native layout이 필요합니다.' % LAYOUT_SCHEMA)
    rows = []
    for candidate in _candidates(layout):
        colors = candidate.get('colors') or {}
        variants = _variants(candidate, layout_dir)
        for viewport, states in (candidate.get('state_layouts') or {}).items():
            for index, (_state_id, state) in enumerate(states.items()):
                layers = [l for l in state.get('layers', []) if isinstance(l, dict)]
                boxes = {id(l): _box(l) for l in layers if all(k in l for k in ('x', 'y', 'w', 'h'))}
                rows.append(_compute_aesthetic_quality(state, candidate, viewport, layers, boxes, colors, index == 0, variants=variants))
    return _summarize_aesthetic_rows(rows)


def summarize(report):
    def count(items):
        result = {}
        for item in items:
            result[item['code']] = result.get(item['code'], 0) + 1
        return result
    return {'errors': len(report['errors']), 'warnings': len(report['warnings']),
            'error_codes': count(report['errors']), 'warning_codes': count(report['warnings'])}


def run(path, strict=False, project_root=None, expert=False, aesthetic=False):
    path = Path(path)
    root = Path(project_root).resolve() if project_root else path.parent
    if project_root and not path.resolve().is_relative_to(root):
        raise ValueError('Layout must belong to its declared project root')
    return evaluate(json.loads(path.read_text()), layout_dir=root, strict=strict, expert=expert, aesthetic=aesthetic)


def manifest_layout(manifest):
    """The immutable native layout a direction review manifest pins."""
    import design_directions
    data = design_directions.validate_draft(Path(manifest), require_agent_review=False, require_native_review=False)['data']
    record = data.get('native_layout') or data.get('native_target', {}).get('layout')
    if not record:
        raise ValueError('검토 매니페스트에 authored native layout이 고정되어 있지 않습니다.')
    return design_directions.current(record, Path(data['project_root']).resolve()).resolve()


def blocking_summary(report, report_path):
    codes = ', '.join('%s %d' % item for item in sorted(report['summary']['error_codes'].items()))
    return '디자인 품질 관문 오류 %d건(%s) — 고치기 전에는 검토 패키지를 만들지 않습니다. 보고서: %s' % (
        report['summary']['errors'], codes, report_path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--layout', type=Path, required=True)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--project-root', type=Path, help='Owning project root for nested production layouts and pinned assets')
    parser.add_argument('--workspace', type=Path, help='Optional private workspace to forward quality metrics when enabled')
    parser.add_argument('--strict', action='store_true', help='경고도 실패로 처리')
    parser.add_argument('--expert', action='store_true', help='시니어 Figma 아키텍처 및 미학 품질 기준 검사 포함')
    parser.add_argument('--aesthetic', action='store_true', help='Anti-Slop 정량 미학 품질 게이트 검사 포함')
    args = parser.parse_args(argv)
    try:
        report = run(args.layout, strict=args.strict, project_root=args.project_root, expert=args.expert, aesthetic=args.aesthetic)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({'passed': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    if args.workspace:
        try:
            import metrics
            metrics.emit_cli_source_event(args.workspace, 'quality', {
                'passed': bool(report['passed']),
                'strict': bool(args.strict),
                'errors': int(report['summary']['errors']),
                'warnings': int(report['summary']['warnings']),
                'expert_warnings': int((report.get('expert_summary') or {}).get('expert_warnings', 0)),
                'aesthetic_warnings': int((report.get('aesthetic_summary') or {}).get('aesthetic_warnings', 0)),
            })
        except Exception:
            pass
    text = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    print(text, end='')
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
