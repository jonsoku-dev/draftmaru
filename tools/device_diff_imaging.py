"""Imaging, PNG codec, SWAR pixel helpers, color delta, and Layer 3 visual diff for design_device_diff."""
from __future__ import annotations

import hashlib
import io
import json
import math
from pathlib import Path
import re
import struct
import zlib

try:
    from PIL import Image, ImageChops
except ImportError:
    Image = ImageChops = None

import blob_store
import color_values
import native_app_tree
import runtime_limits

_PNG_SIG = b'\x89PNG\r\n\x1a\n'
_HEX_RE = re.compile(r'#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})')
_RGB_RE = re.compile(r'rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)(?:\s*,\s*([0-9.]+))?\s*\)')
_SSIM_TILE = 8
_PIXEL_DELTA_THRESHOLD = 18
_SSIM_C1, _SSIM_C2 = (0.01 * 255.0) ** 2, (0.03 * 255.0) ** 2
_LUM_R, _LUM_G, _LUM_B = ([weight * value for value in range(256)] for weight in (0.299, 0.587, 0.114))
# Heat map color for each difference of a pixel, and last for a masked pixel.
_MASKED = 256
_HEAT = [bytes(4) if delta <= _PIXEL_DELTA_THRESHOLD else bytes((239, 68, 68, min(220, 96 + (delta >> 1))))
         for delta in range(256)] + [b'\x38\xbd\xf8\x48']
# Scores that are kept for equal tiles, at most about 4 MiB. Later tiles are scored again, which changes the time and not the result.
_MAX_SCORED_TILES = 4096
_SWAR_HI_BASE = 511
_MAX_SWAR_CACHE = 64
_SWAR_MASK_CACHE: dict[tuple[int, int], tuple[int, int, int, int]] = {}
_SWAR_UP_MASK_CACHE: dict[int, tuple[int, int]] = {}


def issue_fingerprint(layer: str, code: str, platform: str, key: str, axis: dict | None) -> str:
    axis_key = ','.join(f'{k}={axis[k]}' for k in sorted(axis or {}))
    raw = json.dumps([layer, code, platform, key, axis_key], ensure_ascii=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()[:24]


def _max_pixels() -> int:
    return int(runtime_limits.LIMITS['designDeviceDiff']['maxHeatmapPixels'])


def _swar_up_decode_row(row_mv: memoryview, prev_int: int) -> tuple[int, bytes]:
    stride = len(row_mv)
    pair = _SWAR_UP_MASK_CACHE.get(stride)
    if pair is None:
        if len(_SWAR_UP_MASK_CACHE) >= _MAX_SWAR_CACHE:
            _SWAR_UP_MASK_CACHE.clear()
        pairs = (stride + 1) // 2
        mask_lo = int.from_bytes((b'\xff\x00' * pairs)[:stride], 'little')
        mask_hi = int.from_bytes((b'\x00\xff' * pairs)[:stride], 'little')
        pair = (mask_lo, mask_hi)
        _SWAR_UP_MASK_CACHE[stride] = pair
    mask_lo, mask_hi = pair
    cur = int.from_bytes(row_mv, 'little')
    out_int = (((cur & mask_lo) + (prev_int & mask_lo)) & mask_lo) | (
        ((cur & mask_hi) + (prev_int & mask_hi)) & mask_hi
    )
    return out_int, out_int.to_bytes(stride, 'little')


def _swar_has_exceeding_byte(mv_a: bytes | bytearray | memoryview, mv_b: bytes | bytearray | memoryview, threshold: int) -> bool:
    """Return True iff any byte index ``i`` satisfies ``abs(mv_a[i] - mv_b[i]) > threshold``."""
    n = len(mv_a)
    entry = _SWAR_MASK_CACHE.get((n, threshold))
    if entry is None:
        if len(_SWAR_MASK_CACHE) >= _MAX_SWAR_CACHE:
            _SWAR_MASK_CACHE.clear()
        pairs = (n + 1) // 2
        m_lane = int.from_bytes((b'\xff\x00' * pairs)[:n], 'little')
        bias_0200 = int.from_bytes(b'\x00\x02' * pairs, 'little')
        hi_add = int.from_bytes(struct.pack('<H', _SWAR_HI_BASE - threshold) * pairs, 'little')
        flag_0400 = int.from_bytes(b'\x00\x04' * pairs, 'little')
        entry = (m_lane, bias_0200, hi_add, flag_0400)
        _SWAR_MASK_CACHE[(n, threshold)] = entry
    m_lane, bias_0200, hi_add, flag_0400 = entry
    ia = int.from_bytes(mv_a, 'little')
    ib = int.from_bytes(mv_b, 'little')
    ae = ia & m_lane
    be = ib & m_lane
    if (((bias_0200 | ae) - be + hi_add) | ((bias_0200 | be) - ae + hi_add)) & flag_0400:
        return True
    if n < 2:
        return False
    ao = (ia >> 8) & m_lane
    bo = (ib >> 8) & m_lane
    return bool((((bias_0200 | ao) - bo + hi_add) | ((bias_0200 | bo) - ao + hi_add)) & flag_0400)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_rgba(raw: bytes) -> tuple[int, int, bytearray]:
    """Decode PNG bytes into ``(width, height, rgba_bytearray)`` using Pillow or pure stdlib."""
    native_app_tree.validate_png(raw)
    if Image is not None:
        with Image.open(io.BytesIO(raw)) as img:
            conv = img.convert('RGBA')
            w, h = conv.size
            if w * h > _max_pixels():
                raise ValueError('PNG exceeds maximum pixel limit')
            return w, h, bytearray(conv.tobytes())

    cursor = 8
    width = height = bit_depth = color_type = interlace = 0
    idat = bytearray()
    while cursor + 12 <= len(raw):
        size = int.from_bytes(raw[cursor:cursor + 4], 'big')
        ctype = raw[cursor + 4:cursor + 8]
        data = raw[cursor + 8:cursor + 8 + size]
        cursor += size + 12
        if ctype == b'IHDR':
            width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack('!IIBBBBB', data)
        elif ctype == b'IDAT':
            idat.extend(data)
        elif ctype == b'IEND':
            break
    if width * height > _max_pixels():
        raise ValueError('PNG exceeds maximum pixel limit')
    if bit_depth != 8 or interlace != 0 or color_type not in (0, 2, 4, 6):
        raise ValueError(f'Pure-Python PNG decoder requires 8-bit non-interlaced PNG (got depth={bit_depth}, type={color_type})')

    bpp_map = {0: 1, 2: 3, 4: 2, 6: 4}
    bpp = bpp_map[color_type]
    stride = width * bpp
    decomp = zlib.decompress(bytes(idat))
    expected = (stride + 1) * height
    if len(decomp) < expected:
        raise ValueError('Truncated PNG pixel data')

    mv_decomp = memoryview(decomp)
    prev: bytes | bytearray = bytes(stride)
    prev_int: int | None = 0
    rgba = bytearray(width * height * 4)
    out_idx = 0
    src_idx = 0
    for _y in range(height):
        ftype = decomp[src_idx]
        src_idx += 1
        row_mv = mv_decomp[src_idx:src_idx + stride]
        src_idx += stride
        if ftype == 0:
            row: bytes | bytearray | memoryview = row_mv
            prev_int = None
        elif ftype == 2:
            if prev_int is None:
                prev_int = int.from_bytes(prev, 'little')
            prev_int, row = _swar_up_decode_row(row_mv, prev_int)
        else:
            row = bytearray(row_mv)
            prev_int = None
            if ftype == 1:
                for i in range(bpp, stride):
                    row[i] = (row[i] + row[i - bpp]) & 0xFF
            elif ftype == 3:
                for i in range(stride):
                    left = row[i - bpp] if i >= bpp else 0
                    row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
            elif ftype == 4:
                for i in range(stride):
                    left = row[i - bpp] if i >= bpp else 0
                    up = prev[i]
                    up_left = prev[i - bpp] if i >= bpp else 0
                    row[i] = (row[i] + _paeth(left, up, up_left)) & 0xFF
            else:
                raise ValueError(f'Unsupported PNG scanline filter: {ftype}')
        prev = row
        if color_type == 6:
            rgba[out_idx:out_idx + width * 4] = row
            out_idx += width * 4
        elif color_type == 2:
            for px in range(0, stride, 3):
                rgba[out_idx] = row[px]
                rgba[out_idx + 1] = row[px + 1]
                rgba[out_idx + 2] = row[px + 2]
                rgba[out_idx + 3] = 255
                out_idx += 4
        elif color_type == 0:
            for px in range(stride):
                v = row[px]
                rgba[out_idx] = rgba[out_idx + 1] = rgba[out_idx + 2] = v
                rgba[out_idx + 3] = 255
                out_idx += 4
        else:
            for px in range(0, stride, 2):
                v, a = row[px], row[px + 1]
                rgba[out_idx] = rgba[out_idx + 1] = rgba[out_idx + 2] = v
                rgba[out_idx + 3] = a
                out_idx += 4
    return width, height, rgba


def encode_png_rgba(width: int, height: int, rgba: bytes | bytearray) -> bytes:
    """Encode an RGBA pixel buffer into compressed PNG bytes."""
    if width <= 0 or height <= 0 or len(rgba) != width * height * 4:
        raise ValueError('Invalid RGBA buffer dimensions for PNG encoding')
    if Image is not None:
        img = Image.frombytes('RGBA', (width, height), bytes(rgba))
        buf = io.BytesIO()
        img.save(buf, format='PNG', compress_level=1)
        return buf.getvalue()

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack('!I', len(payload)) + tag + payload + struct.pack('!I', zlib.crc32(tag + payload) & 0xFFFFFFFF)

    stride = width * 4
    scanlines = bytearray((stride + 1) * height)
    mv = memoryview(rgba)
    dst = 0
    src = 0
    for _y in range(height):
        scanlines[dst] = 0
        scanlines[dst + 1:dst + 1 + stride] = mv[src:src + stride]
        dst += 1 + stride
        src += stride
    ihdr = struct.pack('!IIBBBBB', width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(scanlines), level=1)
    return _PNG_SIG + chunk(b'IHDR', ihdr) + chunk(b'IDAT', idat) + chunk(b'IEND', b'')


def _resize_rgba_nearest(src: bytearray, sw: int, sh: int, dw: int, dh: int) -> bytearray:
    if (sw, sh) == (dw, dh):
        return src
    if Image is not None:
        img = Image.frombytes('RGBA', (sw, sh), bytes(src)).resize((dw, dh))
        return bytearray(img.tobytes())
    dst = bytearray(dw * dh * 4)
    for y in range(dh):
        sy = min(sh - 1, (y * sh) // dh)
        s_row = sy * sw * 4
        d_row = y * dw * 4
        for x in range(dw):
            sx = min(sw - 1, (x * sw) // dw)
            si = s_row + sx * 4
            di = d_row + x * 4
            dst[di:di + 4] = src[si:si + 4]
    return dst


def _paint_alpha(paint: dict) -> float:
    if paint.get('visible') is False:
        return 0.0
    color = paint.get('color', paint)
    if isinstance(color, str):
        css, digits = _RGB_RE.fullmatch(color.strip()), _HEX_RE.fullmatch(color.strip())
        own = float(css[4] or 1) if css else int(digits[1][6:] or 'ff', 16) / 255 if digits else None
    else:
        own = color.get('a') if isinstance(color, dict) else None
    alpha = 1.0
    for part in (paint.get('opacity'), own):
        if type(part) in (int, float):
            alpha *= max(0.0, min(1.0, part))
    return alpha


def parse_color(value) -> tuple[int, int, int] | None:
    """Parse hex, css rgb()/rgba(), or Figma normalized ``{r, g, b}`` float colors."""
    if isinstance(value, dict):
        # Figma reports a missing background as transparent black.
        if _paint_alpha(value) == 0:
            return None
        if all(k in value and type(value[k]) in (int, float) for k in ('r', 'g', 'b')):
            r, g, b = value['r'], value['g'], value['b']
            scale = 255.0 if max(r, g, b) <= 1.0 else 1.0
            return (
                max(0, min(255, round(r * scale))),
                max(0, min(255, round(g * scale))),
                max(0, min(255, round(b * scale))),
            )
        if 'color' in value:
            return parse_color(value['color'])
        return None
    if isinstance(value, list):
        # The last paint is on top. Each one lets the paints below show through by its opacity.
        mixed, uncovered = [0.0, 0.0, 0.0], 1.0
        for paint in reversed(value):
            alpha = _paint_alpha(paint) if isinstance(paint, dict) else 0.0
            if alpha == 0:
                continue
            color = parse_color(paint)
            if color is None:
                return None  # A gradient or an image has no single colour.
            mixed = [total + uncovered * alpha * channel for total, channel in zip(mixed, color)]
            uncovered *= 1 - alpha
            if uncovered == 0:
                break
        return tuple(round(channel / (1 - uncovered)) for channel in mixed) if uncovered < 1 else None
    if not isinstance(value, str):
        return None
    s = value.strip()
    m = _HEX_RE.fullmatch(s)
    if m:
        h = m.group(1)
        if len(h) == 3:
            return int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16)
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    m = _RGB_RE.fullmatch(s)
    # A browser reports a missing background as transparent black.
    if m and float(m.group(4) or 1) > 0:
        return (
            max(0, min(255, round(float(m.group(1))))),
            max(0, min(255, round(float(m.group(2))))),
            max(0, min(255, round(float(m.group(3))))),
        )
    return None


def _srgb_to_linear(channel_u8: int) -> float:
    return color_values.srgb_channel_to_linear(channel_u8 / 255.0)


def rgb_to_lab(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    """Convert sRGB (0..255) to CIE L*a*b* (D65 2-degree standard observer)."""
    r, g, b = (_srgb_to_linear(ch) for ch in rgb)
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = (0.2126729 * r + 0.7151522 * g + 0.0721750 * b) / 1.00000
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1.0 / 3.0) if t > 0.008856 else (7.787 * t + 16.0 / 116.0)

    fx, fy, fz = f(x), f(y), f(z)
    return 116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)


def ciede2000(rgb1: tuple[int, int, int], rgb2: tuple[int, int, int]) -> float:
    """Compute perceptual CIEDE2000 color difference between two sRGB triples."""
    l1, a1, b1 = rgb_to_lab(rgb1)
    l2, a2, b2 = rgb_to_lab(rgb2)
    c1 = math.hypot(a1, b1)
    c2 = math.hypot(a2, b2)
    c_bar = 0.5 * (c1 + c2)
    c_bar7 = c_bar ** 7
    pow25_7 = 25.0 ** 7
    g = 0.5 * (1.0 - math.sqrt(c_bar7 / (c_bar7 + pow25_7)))
    a1_p = (1.0 + g) * a1
    a2_p = (1.0 + g) * a2
    c1_p = math.hypot(a1_p, b1)
    c2_p = math.hypot(a2_p, b2)

    def hp_fn(ap: float, b: float) -> float:
        if ap == 0.0 and b == 0.0:
            return 0.0
        deg = math.degrees(math.atan2(b, ap))
        return deg if deg >= 0.0 else deg + 360.0

    h1_p = hp_fn(a1_p, b1)
    h2_p = hp_fn(a2_p, b2)

    dl_p = l2 - l1
    dc_p = c2_p - c1_p
    if c1_p * c2_p == 0.0:
        dh_p = 0.0
    elif abs(h2_p - h1_p) <= 180.0:
        dh_p = h2_p - h1_p
    elif h2_p - h1_p > 180.0:
        dh_p = h2_p - h1_p - 360.0
    else:
        dh_p = h2_p - h1_p + 360.0

    d_h_p = 2.0 * math.sqrt(c1_p * c2_p) * math.sin(math.radians(dh_p * 0.5))
    l_bar_p = 0.5 * (l1 + l2)
    c_bar_p = 0.5 * (c1_p + c2_p)

    if c1_p * c2_p == 0.0:
        h_bar_p = h1_p + h2_p
    elif abs(h1_p - h2_p) <= 180.0:
        h_bar_p = 0.5 * (h1_p + h2_p)
    elif h1_p + h2_p < 360.0:
        h_bar_p = 0.5 * (h1_p + h2_p + 360.0)
    else:
        h_bar_p = 0.5 * (h1_p + h2_p - 360.0)

    t = (
        1.0
        - 0.17 * math.cos(math.radians(h_bar_p - 30.0))
        + 0.24 * math.cos(math.radians(2.0 * h_bar_p))
        + 0.32 * math.cos(math.radians(3.0 * h_bar_p + 6.0))
        - 0.20 * math.cos(math.radians(4.0 * h_bar_p - 63.0))
    )
    delta_theta = 30.0 * math.exp(-(((h_bar_p - 275.0) / 25.0) ** 2))
    c_bar_p7 = c_bar_p ** 7
    r_c = 2.0 * math.sqrt(c_bar_p7 / (c_bar_p7 + pow25_7))
    l_term = (l_bar_p - 50.0) ** 2
    s_l = 1.0 + (0.015 * l_term) / math.sqrt(20.0 + l_term)
    s_c = 1.0 + 0.045 * c_bar_p
    s_h = 1.0 + 0.015 * c_bar_p * t
    r_t = -math.sin(math.radians(2.0 * delta_theta)) * r_c
    return math.sqrt(
        (dl_p / s_l) ** 2
        + (dc_p / s_c) ** 2
        + (d_h_p / s_h) ** 2
        + r_t * (dc_p / s_c) * (d_h_p / s_h)
    )


def _normalize_masks(masks: list | None, width: int, height: int, src_w: int, src_h: int) -> list[tuple[int, int, int, int]]:
    out: list[tuple[int, int, int, int]] = []
    sx = float(width) / float(max(1, src_w))
    sy = float(height) / float(max(1, src_h))
    for item in masks or ():
        if isinstance(item, (list, tuple)) and len(item) == 4:
            x1, y1, x2, y2 = int(round(item[0] * sx)), int(round(item[1] * sy)), int(round(item[2] * sx)), int(round(item[3] * sy))
        elif isinstance(item, dict) and all(k in item for k in ('x', 'y', 'width', 'height')):
            x1 = int(round(item['x'] * sx))
            y1 = int(round(item['y'] * sy))
            x2 = int(round((item['x'] + item['width']) * sx))
            y2 = int(round((item['y'] + item['height']) * sy))
        else:
            continue
        x1 = max(0, min(width, x1))
        y1 = max(0, min(height, y1))
        x2 = max(0, min(width, x2))
        y2 = max(0, min(height, y2))
        if x2 > x1 and y2 > y1:
            out.append((x1, y1, x2, y2))
    return out


def _coalesce_diff_boxes(raw_tiles: list[dict], tile_size: int) -> list[dict]:
    """Merge 8-connected diff tiles into component-level bounding boxes."""
    if not raw_tiles:
        return []
    by_grid = {(box['bounds'][0] // tile_size, box['bounds'][1] // tile_size): box for box in raw_tiles}
    visited: set[tuple[int, int]] = set()
    merged: list[dict] = []
    for cell in sorted(by_grid, key=lambda c: (c[1], c[0])):
        if cell in visited:
            continue
        stack = [cell]
        visited.add(cell)
        min_x1, min_y1, max_x2, max_y2 = by_grid[cell]['bounds']
        min_ssim = by_grid[cell]['ssim']
        total_px = 0
        count = 0
        while stack:
            gx, gy = stack.pop()
            box = by_grid[(gx, gy)]
            x1, y1, x2, y2 = box['bounds']
            if x1 < min_x1:
                min_x1 = x1
            if x2 > max_x2:
                max_x2 = x2
            if y2 > max_y2:
                max_y2 = y2
            if box['ssim'] < min_ssim:
                min_ssim = box['ssim']
            total_px += box['diff_pixels']
            count += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nb = (gx + dx, gy + dy)
                    if nb in by_grid and nb not in visited:
                        visited.add(nb)
                        stack.append(nb)
        merged.append({
            'bounds': [min_x1, min_y1, max_x2, max_y2],
            'ssim': round(min_ssim, 4),
            'diff_pixels': total_px,
            'tile_count': count,
        })
    merged.sort(key=lambda b: (b['bounds'][1], b['bounds'][0]))
    return merged


def _score_tile(one: bytes, two: bytes, deltas: bytes | None, hidden: bytes | None) -> tuple[float, int, int, bytes | None]:
    """Return the SSIM, changed pixels, visible pixels and heat map bytes (None when nothing changed) of one tile."""
    pixels = list(zip(one[::4], one[1::4], one[2::4], two[::4], two[1::4], two[2::4]))
    same = one == two
    if deltas is None and not same:
        deltas = [max(abs(r - r2), abs(g - g2), abs(b - b2)) for r, g, b, r2, g2, b2 in pixels]
    if hidden is not None:
        pixels = [pixel for pixel, skip in zip(pixels, hidden) if not skip]
        if not same:
            deltas = [_MASKED if skip else delta for delta, skip in zip(deltas, hidden)]
    n = len(pixels)
    xs = [_LUM_R[r] + _LUM_G[g] + _LUM_B[b] for r, g, b, _, _, _ in pixels]
    ys = xs if same else [_LUM_R[r] + _LUM_G[g] + _LUM_B[b] for _, _, _, r, g, b in pixels]
    mux, muy = sum(xs) / n, sum(ys) / n
    vx = sum([(v - mux) ** 2 for v in xs]) / n
    vy = vx if same else sum([(v - muy) ** 2 for v in ys]) / n
    cov = sum([(x - mux) * (y - muy) for x, y in zip(xs, ys)]) / n
    num = (2.0 * mux * muy + _SSIM_C1) * (2.0 * cov + _SSIM_C2)
    den = (mux * mux + muy * muy + _SSIM_C1) * (vx + vy + _SSIM_C2)
    ssim = max(-1.0, min(1.0, num / den))
    changed = 0 if same else sum([_PIXEL_DELTA_THRESHOLD < delta < _MASKED for delta in deltas])
    return ssim, changed, n, b''.join([_HEAT[delta] for delta in deltas]) if changed else None


def _diff_tiles(
    w: int, h: int, one: bytearray, two: bytearray, masks: list[tuple[int, int, int, int]],
    ssim_threshold: float, max_diff_pixel_ratio: float,
) -> tuple[list[float], list[dict], int, int, bytearray]:
    """Compare 8x8 tiles. Return their SSIMs, the boxes that differ, changed and visible pixels, and the heat map."""
    size, stride = _SSIM_TILE, w * 4
    mask_map, heatmap = bytearray(w * h), bytearray(w * h * 4)
    for x1, y1, x2, y2 in masks:
        for y in range(y1, y2):
            mask_map[y * w + x1:y * w + x2] = b'\x01' * (x2 - x1)
            heatmap[(y * w + x1) * 4:(y * w + x2) * 4] = _HEAT[_MASKED] * (x2 - x1)

    # Largest channel difference of each pixel, and 1 where it is over the threshold.
    most = exceeds = None
    if Image is not None:
        frames = [Image.frombytes('RGBA', (w, h), bytes(rgba)).convert('RGB') for rgba in (one, two)]
        red, green, blue = ImageChops.difference(*frames).split()
        most = ImageChops.lighter(ImageChops.lighter(red, green), blue).tobytes()
        exceeds = most.translate(bytes(_PIXEL_DELTA_THRESHOLD + 1) + b'\x01' * (255 - _PIXEL_DELTA_THRESHOLD))

    ssims: list[float] = []
    boxes: list[dict] = []
    changed = visible = 0
    # Screens repeat the same background and letters, so each different pair of tiles is scored once.
    scored: dict[tuple, tuple] = {}
    for top in range(0, h, size):
        bottom = min(h, top + size)
        rows = range(top, bottom)
        masked = 1 in mask_map[top * w:bottom * w]
        if not masked:
            band_one, band_two = one[top * stride:bottom * stride], two[top * stride:bottom * stride]
            if band_one == band_two or not (
                1 in exceeds[top * w:bottom * w] if exceeds is not None
                else _swar_has_exceeding_byte(band_one, band_two, _PIXEL_DELTA_THRESHOLD)
            ):
                ssims.extend([1.0] * ((w + size - 1) // size))
                visible += len(rows) * w
                continue
            if exceeds is not None:
                # One row that is 1 in each column with a change, so a narrow change costs one look per tile.
                columns = 0
                for y in rows:
                    columns |= int.from_bytes(exceeds[y * w:(y + 1) * w], 'little')
                columns = columns.to_bytes(w, 'little')
        for left in range(0, w, size):
            right = min(w, left + size)
            wide = right - left
            hidden = None
            if masked:
                hidden = b''.join([mask_map[y * w + left:y * w + right] for y in rows])
                if 0 not in hidden:
                    continue
                if 1 not in hidden:
                    hidden = None
            elif exceeds is not None and 1 not in columns[left:right]:
                ssims.append(1.0)
                visible += wide * len(rows)
                continue
            tile_one = b''.join([one[y * stride + left * 4:y * stride + right * 4] for y in rows])
            tile_two = b''.join([two[y * stride + left * 4:y * stride + right * 4] for y in rows])
            if not masked and exceeds is None and not _swar_has_exceeding_byte(tile_one, tile_two, _PIXEL_DELTA_THRESHOLD):
                ssims.append(1.0)
                visible += wide * len(rows)
                continue
            key = tile_one, tile_two, hidden
            score = scored.get(key)
            if score is None:
                deltas = None if most is None else b''.join([most[y * w + left:y * w + right] for y in rows])
                score = _score_tile(tile_one, tile_two, deltas, hidden)
                if len(scored) < _MAX_SCORED_TILES:
                    scored[key] = score
            ssim, count, n, heat = score
            ssims.append(ssim)
            visible += n
            changed += count
            if heat is not None:
                for row, y in enumerate(rows):
                    heatmap[y * stride + left * 4:y * stride + right * 4] = heat[row * wide * 4:(row + 1) * wide * 4]
            if count and (ssim < ssim_threshold or count / n > max_diff_pixel_ratio):
                boxes.append({'bounds': [left, top, right, bottom], 'ssim': round(ssim, 4), 'diff_pixels': count})
    return ssims, boxes, changed, visible, heatmap


def diff_visual_frames(
    figma_png: bytes,
    device_png: bytes,
    *,
    chrome_masks: list | None = None,
    device_screen: tuple[int, int] | None = None,
    workspace: str | Path | None = None,
    platform: str = 'generic',
    axis: dict | None = None,
    ssim_threshold: float = 0.96,
    max_diff_pixel_ratio: float = 0.005,
) -> dict:
    """Layer 3: compute OS-chrome-masked block SSIM, diff bounding boxes, and RGBA heatmap PNG."""
    fw, fh, f_rgba = decode_png_rgba(figma_png)
    dw, dh, d_rgba_raw = decode_png_rgba(device_png)
    d_rgba = _resize_rgba_nearest(d_rgba_raw, dw, dh, fw, fh)

    src_w, src_h = device_screen if device_screen else (dw, dh)
    scaled_masks = _normalize_masks(chrome_masks, fw, fh, int(src_w), int(src_h))

    tile_ssims, raw_boxes, diff_pixels, unmasked_count, heatmap = _diff_tiles(
        fw, fh, f_rgba, d_rgba, scaled_masks, ssim_threshold, max_diff_pixel_ratio,
    )
    diff_boxes = _coalesce_diff_boxes(raw_boxes, _SSIM_TILE)
    mean_ssim = round(sum(tile_ssims) / len(tile_ssims), 5) if tile_ssims else 1.0
    diff_ratio = round(diff_pixels / max(1, unmasked_count), 6)
    heatmap_png = encode_png_rgba(fw, fh, heatmap)
    heatmap_sha = hashlib.sha256(heatmap_png).hexdigest()
    if workspace is not None:
        blob_store.put_blob(workspace, heatmap_png, media_type='image/png')

    issues: list[dict] = []
    box = diff_boxes[0]['bounds'] if diff_boxes else [0, 0, fw, fh]
    if (mean_ssim < ssim_threshold and diff_pixels > 0) or diff_ratio > max_diff_pixel_ratio:
        issues.append({
            'layer': 'visual',
            'code': 'visual-regression',
            'severity': 'error',
            'fingerprint': issue_fingerprint('visual', 'visual-regression', platform, f'{fw}x{fh}', axis),
            'figma_node_id': '',
            'semantic_id': 'screen',
            # Device pixels, like the bounds of every other issue; diff_boxes stay in the pixels of the Figma picture.
            'bounds': [round(value * scale) for value, scale in zip(box, (src_w / fw, src_h / fh) * 2)],
            'verdict': 'fix-required',
            'mean_ssim': mean_ssim,
            'diff_pixel_ratio': diff_ratio,
        })

    return {
        'dimensions': [fw, fh],
        'source_device_dimensions': [dw, dh],
        'mean_ssim': mean_ssim,
        'diff_pixel_ratio': diff_ratio,
        'diff_pixels': diff_pixels,
        'unmasked_pixels': unmasked_count,
        'masked_pixels': fw * fh - unmasked_count,
        'chrome_masks_applied': [[x1, y1, x2, y2] for x1, y1, x2, y2 in scaled_masks],
        'diff_boxes': diff_boxes,
        'heatmap_sha256': heatmap_sha,
        'issues': issues,
    }
