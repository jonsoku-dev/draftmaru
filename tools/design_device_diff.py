#!/usr/bin/env python3
"""Tri-layer Design-vs-Device diff engine and cryptographic release sign-off for Figma Flow v2.

Layer 1: Token & style fidelity (CIEDE2000 perceptual color, typography size, padding, radius, layout delta).
Layer 2: Layout & accessibility health (clipping, overlap, offscreen, 44pt/48dp touch targets, keyboard occlusion, safe area).
Layer 3: Platform-aware visual diff (OS chrome masking, block-wise SSIM, diff bounding boxes, RGBA heatmap PNG in blob store).
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import hmac
import io
import json
import math
from pathlib import Path
import re
import secrets
import struct
import sys
import time
import zlib

try:
    from PIL import Image, ImageChops
except ImportError:
    Image = None
    ImageChops = None

import blob_store
import figma_workspace
import local_endpoint
import native_app_tree
import private_io
import runtime_limits
import schema_ids

_PNG_SIG = b'\x89PNG\r\n\x1a\n'
_HEX_RE = re.compile(r'#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})')
_RGB_RE = re.compile(r'rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)(?:\s*,\s*([0-9.]+))?\s*\)')
_ALLOWED_VERDICTS = ('fix-required', 'platform-variance', 'approved')
_SSIM_TILE = 8
_PIXEL_DELTA_THRESHOLD = 18
_KEY_BYTES = 32
_SWAR_HI_BASE = 511
_MAX_SWAR_CACHE = 64
_SWAR_MASK_CACHE: dict[tuple[int, int], tuple[int, int, int, int]] = {}
_SWAR_UP_MASK_CACHE: dict[int, tuple[int, int]] = {}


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


def _swar_has_exceeding_byte(mv_a: memoryview, mv_b: memoryview, threshold: int) -> bool:
    """Return True iff any byte index ``i`` satisfies ``abs(mv_a[i] - mv_b[i]) > threshold``."""
    n = len(mv_a)
    if n == 0:
        return False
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


def _diff_limits():
    return runtime_limits.LIMITS['designDeviceDiff']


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
            max_px = int(_diff_limits()['maxHeatmapPixels'])
            if w * h > max_px:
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
    max_px = int(_diff_limits()['maxHeatmapPixels'])
    if width * height > max_px:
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


def parse_color(value) -> tuple[int, int, int] | None:
    """Parse hex, css rgb()/rgba(), or Figma normalized ``{r, g, b}`` float colors."""
    if isinstance(value, dict):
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
    if isinstance(value, list) and value:
        first = value[0]
        if isinstance(first, dict) and first.get('visible', True) is not False:
            return parse_color(first)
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
    if m:
        return (
            max(0, min(255, round(float(m.group(1))))),
            max(0, min(255, round(float(m.group(2))))),
            max(0, min(255, round(float(m.group(3))))),
        )
    return None


def _srgb_to_linear(channel_u8: int) -> float:
    c = channel_u8 / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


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


def _node_bounds(node: dict) -> list[float] | None:
    bounds = node.get('bounds')
    if isinstance(bounds, (list, tuple)) and len(bounds) == 4:
        return [float(bounds[0]), float(bounds[1]), float(bounds[2]), float(bounds[3])]
    if all(k in node and type(node[k]) in (int, float) for k in ('x', 'y', 'width', 'height')):
        x, y, w, h = float(node['x']), float(node['y']), float(node['width']), float(node['height'])
        return [x, y, x + w, y + h]
    return None


def _node_semantic_key(node: dict) -> str:
    for key in ('semantic_id', 'semanticKey', 'semanticId', 'testID', 'testTag', 'accessibilityIdentifier', 'data-testid', 'id'):
        val = node.get(key)
        if isinstance(val, str) and val.strip():
            s = val.strip()
            return s.split(':id/', 1)[1] if ':id/' in s else s
    name = node.get('name')
    if isinstance(name, str) and name.startswith('id:'):
        return name[3:].strip()
    return ''


def _node_text(node: dict) -> str:
    for key in ('text', 'characters', 'label'):
        val = node.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ''


def _fingerprint(layer: str, code: str, platform: str, key: str, axis: dict | None) -> str:
    axis_key = ','.join(f'{k}={axis[k]}' for k in sorted(axis or {}))
    raw = json.dumps([layer, code, platform, key, axis_key], ensure_ascii=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()[:24]


def match_nodes(
    figma_nodes: list[dict],
    device_nodes: list[dict] | None,
    *,
    figma_screen: tuple[float, float],
    device_screen: tuple[float, float],
) -> dict:
    """Match Figma elements to normalized device elements (semantic ID -> exact text -> heuristic)."""
    if device_nodes is None:
        return {'matched': [], 'unmatched_figma': list(figma_nodes), 'unmatched_device': []}

    f_items = [(i, node) for i, node in enumerate(figma_nodes) if isinstance(node, dict)]
    d_items = [(j, node) for j, node in enumerate(device_nodes) if isinstance(node, dict) and node.get('visible', True)]
    used_f: set[int] = set()
    used_d: set[int] = set()
    matched: list[dict] = []

    # Tier 1: exact semantic identifier match
    d_by_sem: dict[str, list[tuple[int, dict]]] = {}
    for j, dnode in d_items:
        sk = _node_semantic_key(dnode)
        if sk:
            d_by_sem.setdefault(sk, []).append((j, dnode))
    for i, fnode in f_items:
        fk = _node_semantic_key(fnode)
        if not fk or fk not in d_by_sem:
            continue
        candidates = [(j, dn) for j, dn in d_by_sem[fk] if j not in used_d]
        if candidates:
            j, dnode = candidates[0]
            used_f.add(i)
            used_d.add(j)
            matched.append({'figma': fnode, 'device': dnode, 'matched_by': 'semantic-id', 'confidence': 1.0})

    # Tier 2: unique normalized text match
    d_by_text: dict[str, list[tuple[int, dict]]] = {}
    for j, dnode in d_items:
        if j in used_d:
            continue
        txt = _node_text(dnode).casefold()
        if txt:
            d_by_text.setdefault(txt, []).append((j, dnode))
    f_text_counts: dict[str, int] = {}
    for i, fnode in f_items:
        if i in used_f:
            continue
        txt = _node_text(fnode).casefold()
        if txt:
            f_text_counts[txt] = f_text_counts.get(txt, 0) + 1
    for i, fnode in f_items:
        if i in used_f:
            continue
        txt = _node_text(fnode).casefold()
        if not txt or f_text_counts.get(txt, 0) != 1:
            continue
        candidates = [(j, dn) for j, dn in d_by_text.get(txt, []) if j not in used_d]
        if len(candidates) == 1:
            j, dnode = candidates[0]
            used_f.add(i)
            used_d.add(j)
            matched.append({'figma': fnode, 'device': dnode, 'matched_by': 'text-exact', 'confidence': 0.9})

    # Tier 3: relative normalized geometry fallback (explicitly tagged heuristic)
    fw, fh = max(1.0, float(figma_screen[0])), max(1.0, float(figma_screen[1]))
    dw, dh = max(1.0, float(device_screen[0])), max(1.0, float(device_screen[1]))
    d_geom: list[tuple[int, float, float, float, float, dict]] = []
    for j, dnode in d_items:
        if j in used_d:
            continue
        db = _node_bounds(dnode)
        if db is None:
            continue
        d_geom.append((
            j,
            ((db[0] + db[2]) * 0.5) / dw,
            ((db[1] + db[3]) * 0.5) / dh,
            max(0.0, db[2] - db[0]) / dw,
            max(0.0, db[3] - db[1]) / dh,
            dnode,
        ))
    hypot = math.hypot
    pairs: list[tuple[float, int, int, dict, dict]] = []
    for i, fnode in f_items:
        if i in used_f:
            continue
        fb = _node_bounds(fnode)
        if fb is None:
            continue
        fnx, fny = ((fb[0] + fb[2]) * 0.5) / fw, ((fb[1] + fb[3]) * 0.5) / fh
        fnw, fnh = max(0.0, fb[2] - fb[0]) / fw, max(0.0, fb[3] - fb[1]) / fh
        for j, dnx, dny, dnw, dnh, dnode in d_geom:
            if abs(fnx - dnx) > 0.18 or abs(fny - dny) > 0.18:
                continue
            dist = hypot(fnx - dnx, fny - dny) + 0.5 * hypot(fnw - dnw, fnh - dnh)
            if dist <= 0.18:
                score = max(0.0, round(0.84 - dist * 2.0, 3))
                pairs.append((score, i, j, fnode, dnode))
    pairs.sort(key=lambda item: (-item[0], item[1], item[2]))
    for score, i, j, fnode, dnode in pairs:
        if i in used_f or j in used_d:
            continue
        used_f.add(i)
        used_d.add(j)
        matched.append({'figma': fnode, 'device': dnode, 'matched_by': 'heuristic', 'confidence': score})

    return {
        'matched': matched,
        'unmatched_figma': [node for i, node in f_items if i not in used_f],
        'unmatched_device': [node for j, node in d_items if j not in used_d],
    }


def diff_tokens_and_styles(
    matched_pairs: list[dict],
    *,
    platform: str,
    axis: dict | None = None,
    density: float = 1.0,
    tolerances: dict | None = None,
) -> list[dict]:
    """Layer 1: compare colors (CIEDE2000), typography, padding, radius, and bounds."""
    limits = _diff_limits()
    tol = tolerances or {}
    max_de = float(tol.get('color_delta_e', limits['defaultColorDeltaE']))
    max_font = float(tol.get('font_tolerance_px', limits['defaultFontTolerancePx']))
    max_layout = float(tol.get('layout_tolerance_pt', limits['defaultLayoutTolerancePt']))
    max_issues = int(limits['maxIssuesPerTarget'])
    issues: list[dict] = []

    def emit(code: str, severity: str, fnode: dict, dnode: dict, **detail) -> None:
        if len(issues) >= max_issues:
            return
        semantic_id = _node_semantic_key(fnode) or _node_semantic_key(dnode) or str(fnode.get('id') or dnode.get('index') or '')
        issues.append({
            'layer': 'tokens-style',
            'code': code,
            'severity': severity,
            'fingerprint': _fingerprint('tokens-style', code, platform, semantic_id, axis),
            'figma_node_id': fnode.get('id', ''),
            'semantic_id': semantic_id,
            'device_index': dnode.get('index'),
            'bounds': dnode.get('bounds'),
            'verdict': 'fix-required',
            **detail,
        })

    for pair in matched_pairs:
        fnode = pair['figma']
        dnode = pair['device']
        fstyle = fnode.get('style') if isinstance(fnode.get('style'), dict) else fnode
        dstyle = dnode.get('computed_style')
        if isinstance(dstyle, dict):
            f_fg = parse_color(fstyle.get('color_hex') or fstyle.get('textColor') or fstyle.get('color') or fstyle.get('fills'))
            d_fg = parse_color(dstyle.get('color_hex'))
            if f_fg and d_fg:
                de = round(ciede2000(f_fg, d_fg), 3)
                if de > max_de:
                    emit('color-drift', 'error', fnode, dnode, delta_e=de, expected=f_fg, actual=d_fg, threshold=max_de)

            f_bg = parse_color(fstyle.get('background_hex') or fstyle.get('backgroundColor') or fstyle.get('background'))
            d_bg = parse_color(dstyle.get('background_hex'))
            if f_bg and d_bg:
                bg_de = round(ciede2000(f_bg, d_bg), 3)
                if bg_de > max_de:
                    emit('background-drift', 'error', fnode, dnode, delta_e=bg_de, expected=f_bg, actual=d_bg, threshold=max_de)

            f_font = fstyle.get('font_size_px', fstyle.get('fontSize'))
            d_font = dstyle.get('font_size_px')
            if type(f_font) in (int, float) and type(d_font) in (int, float):
                font_scale = float((axis or {}).get('font_scale') or 1.0) if type((axis or {}).get('font_scale')) in (int, float) else 1.0
                expected_font = float(f_font) * font_scale
                delta_f = round(abs(float(d_font) - expected_font), 3)
                if delta_f > max_font:
                    emit('font-size-drift', 'error', fnode, dnode, delta_px=delta_f, expected=expected_font, actual=float(d_font), threshold=max_font)

            f_rad = fstyle.get('corner_radius', fstyle.get('cornerRadius'))
            d_rad = dstyle.get('corner_radius')
            if type(f_rad) in (int, float) and type(d_rad) in (int, float):
                delta_r = round(abs(float(d_rad) - float(f_rad)), 3)
                if delta_r > max_layout:
                    emit('radius-drift', 'warning', fnode, dnode, delta_pt=delta_r, expected=float(f_rad), actual=float(d_rad), threshold=max_layout)

            f_pad = fstyle.get('padding')
            d_pad = dstyle.get('padding')
            if isinstance(f_pad, dict) and isinstance(d_pad, dict):
                diffs = {}
                for side in ('top', 'right', 'bottom', 'left'):
                    if type(f_pad.get(side)) in (int, float) and type(d_pad.get(side)) in (int, float):
                        dval = round(abs(float(d_pad[side]) - float(f_pad[side])), 3)
                        if dval > max_layout:
                            diffs[side] = {'expected': float(f_pad[side]), 'actual': float(d_pad[side]), 'delta': dval}
                if diffs:
                    emit('padding-drift', 'warning', fnode, dnode, sides=diffs, threshold=max_layout)

        fb = _node_bounds(fnode)
        db = _node_bounds(dnode)
        if fb and db:
            fw_pt = float(fb[2] - fb[0])
            fh_pt = float(fb[3] - fb[1])
            dw_pt = float(db[2] - db[0]) / float(density)
            dh_pt = float(db[3] - db[1]) / float(density)
            dw_delta = round(abs(dw_pt - fw_pt), 3)
            dh_delta = round(abs(dh_pt - fh_pt), 3)
            if dw_delta > max_layout or dh_delta > max_layout:
                emit(
                    'size-drift',
                    'warning',
                    fnode,
                    dnode,
                    expected_pt=[round(fw_pt, 2), round(fh_pt, 2)],
                    actual_pt=[round(dw_pt, 2), round(dh_pt, 2)],
                    threshold=max_layout,
                )

    return issues


def diff_layout_and_a11y(
    device_observation: dict,
    *,
    platform: str,
    axis: dict | None = None,
    matched_by_device_index: dict[int, dict] | None = None,
) -> list[dict]:
    """Layer 2: convert layout and accessibility health issues into fingerprinted diff items."""
    raw_issues = device_observation.get('issues') or []
    max_issues = int(_diff_limits()['maxIssuesPerTarget'])
    out: list[dict] = []
    for row in raw_issues[:max_issues]:
        if not isinstance(row, dict):
            continue
        code = str(row.get('code') or 'layout-issue')
        dev_idx = row.get('index', row.get('first_index'))
        pair = (matched_by_device_index or {}).get(dev_idx) if dev_idx is not None else None
        figma_node_id = pair['figma'].get('id', '') if pair else ''
        semantic_id = str(row.get('semantic_id') or row.get('id') or row.get('expected') or f'idx-{dev_idx}')
        out.append({
            'layer': 'layout-a11y',
            'code': code,
            'severity': 'error',
            'fingerprint': _fingerprint('layout-a11y', code, platform, semantic_id, axis),
            'figma_node_id': figma_node_id,
            'semantic_id': semantic_id,
            'device_index': dev_idx,
            'bounds': row.get('bounds') or row.get('first_bounds'),
            'verdict': 'fix-required',
            'detail': row,
        })
    return out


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
            if y1 < min_y1:
                min_y1 = y1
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

    mask_map = bytearray(fw * fh)
    masked_rows: set[int] = set()
    heatmap = bytearray(fw * fh * 4)
    mask_rgba = b'\x38\xbd\xf8\x48'
    masked_count = 0
    for x1, y1, x2, y2 in scaled_masks:
        span_len = x2 - x1
        span_mask = b'\x01' * span_len
        span_heat = mask_rgba * span_len
        for y in range(y1, y2):
            masked_rows.add(y)
            off = y * fw
            mask_map[off + x1:off + x2] = span_mask
            heatmap[(off + x1) * 4:(off + x2) * 4] = span_heat

    # Fast band/tile SSIM (8x8 non-overlapping tiles) using C/SWAR sub-threshold AA early-skip.
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    tile = _SSIM_TILE
    row_bytes = fw * 4
    f_mv = memoryview(f_rgba)
    d_mv = memoryview(d_rgba)
    m_mv = memoryview(mask_map)
    tiles_per_row = (fw + tile - 1) // tile

    exceed_mv: memoryview | None = None
    zero_band: memoryview | None = None
    if Image is not None and ImageChops is not None:
        f_rgb = Image.frombytes('RGBA', (fw, fh), bytes(f_rgba)).convert('RGB')
        d_rgb = Image.frombytes('RGBA', (fw, fh), bytes(d_rgba)).convert('RGB')
        r_d, g_d, b_d = ImageChops.difference(f_rgb, d_rgb).split()
        max_ch = ImageChops.lighter(ImageChops.lighter(r_d, g_d), b_d)
        lut = [0] * (_PIXEL_DELTA_THRESHOLD + 1) + [1] * (255 - _PIXEL_DELTA_THRESHOLD)
        exceed_mv = memoryview(max_ch.point(lut).tobytes())
        zero_band = memoryview(bytes(tile * fw))

    tile_ssims: list[float] = []
    diff_boxes: list[dict] = []
    unmasked_count = 0
    diff_pixels = 0

    for ty in range(0, fh, tile):
        ty_end = min(fh, ty + tile)
        band_has_mask = any(y in masked_rows for y in range(ty, ty_end))
        band_start = ty * row_bytes
        band_end = ty_end * row_bytes
        if not band_has_mask:
            band_px = (ty_end - ty) * fw
            if f_mv[band_start:band_end] == d_mv[band_start:band_end]:
                tile_ssims.extend([1.0] * tiles_per_row)
                unmasked_count += band_px
                continue
            if exceed_mv is not None:
                band_exceeds = exceed_mv[ty * fw:ty_end * fw] != zero_band[:band_px]
            else:
                band_exceeds = _swar_has_exceeding_byte(f_mv[band_start:band_end], d_mv[band_start:band_end], _PIXEL_DELTA_THRESHOLD)
            if not band_exceeds:
                tile_ssims.extend([1.0] * tiles_per_row)
                unmasked_count += band_px
                continue

        for tx in range(0, fw, tile):
            tx_end = min(fw, tx + tile)
            tile_w = tx_end - tx
            tile_h = ty_end - ty

            if not band_has_mask:
                if exceed_mv is not None:
                    zero_row = zero_band[:tile_w]
                    same_tile = True
                    for py in range(ty, ty_end):
                        px_off = py * fw
                        if exceed_mv[px_off + tx:px_off + tx_end] != zero_row:
                            same_tile = False
                            break
                else:
                    same_tile = True
                    x0_b = tx * 4
                    x1_b = tx_end * 4
                    for py in range(ty, ty_end):
                        row_b = py * row_bytes
                        if _swar_has_exceeding_byte(f_mv[row_b + x0_b:row_b + x1_b], d_mv[row_b + x0_b:row_b + x1_b], _PIXEL_DELTA_THRESHOLD):
                            same_tile = False
                            break
                if same_tile:
                    tile_ssims.append(1.0)
                    unmasked_count += tile_w * tile_h
                    continue

            xs: list[float] = []
            ys: list[float] = []
            tile_diff = 0
            for py in range(ty, ty_end):
                row_off = py * fw
                if band_has_mask:
                    mask_slice = m_mv[row_off + tx:row_off + tx_end]
                    if 1 not in mask_slice:
                        r0 = (row_off + tx) * 4
                        r1 = (row_off + tx_end) * 4
                        if f_mv[r0:r1] == d_mv[r0:r1]:
                            unmasked_count += tile_w
                            for px in range(tx, tx_end):
                                p = (row_off + px) * 4
                                lum = 0.299 * f_rgba[p] + 0.587 * f_rgba[p + 1] + 0.114 * f_rgba[p + 2]
                                xs.append(lum)
                                ys.append(lum)
                            continue
                for px in range(tx, tx_end):
                    i = row_off + px
                    if mask_map[i]:
                        masked_count += 1
                        continue
                    unmasked_count += 1
                    p = i * 4
                    rf, gf, bf = f_rgba[p], f_rgba[p + 1], f_rgba[p + 2]
                    rd, gd, bd = d_rgba[p], d_rgba[p + 1], d_rgba[p + 2]
                    xs.append(0.299 * rf + 0.587 * gf + 0.114 * bf)
                    ys.append(0.299 * rd + 0.587 * gd + 0.114 * bd)
                    max_delta = max(abs(rf - rd), abs(gf - gd), abs(bf - bd))
                    if max_delta > _PIXEL_DELTA_THRESHOLD:
                        diff_pixels += 1
                        tile_diff += 1
                        heatmap[p] = 239
                        heatmap[p + 1] = 68
                        heatmap[p + 2] = 68
                        heatmap[p + 3] = min(220, 96 + (max_delta >> 1))

            n = len(xs)
            if n == 0:
                continue
            mux = sum(xs) / n
            muy = sum(ys) / n
            vx = sum((v - mux) ** 2 for v in xs) / n
            vy = sum((v - muy) ** 2 for v in ys) / n
            cov = sum((a - mux) * (b - muy) for a, b in zip(xs, ys)) / n
            num = (2.0 * mux * muy + c1) * (2.0 * cov + c2)
            den = (mux * mux + muy * muy + c1) * (vx + vy + c2)
            ssim_val = 1.0 if den == 0.0 else max(-1.0, min(1.0, num / den))
            tile_ssims.append(ssim_val)
            if tile_diff > 0 and (ssim_val < ssim_threshold or (tile_diff / n) > max_diff_pixel_ratio):
                diff_boxes.append({
                    'bounds': [tx, ty, tx_end, ty_end],
                    'ssim': round(ssim_val, 4),
                    'diff_pixels': tile_diff,
                })

    diff_boxes = _coalesce_diff_boxes(diff_boxes, tile)
    mean_ssim = round(sum(tile_ssims) / len(tile_ssims), 5) if tile_ssims else 1.0
    diff_ratio = round(diff_pixels / max(1, unmasked_count), 6)
    heatmap_png = encode_png_rgba(fw, fh, heatmap)
    heatmap_sha = hashlib.sha256(heatmap_png).hexdigest()
    if workspace is not None:
        blob_store.put_blob(workspace, heatmap_png, media_type='image/png')

    issues: list[dict] = []
    if (mean_ssim < ssim_threshold and diff_pixels > 0) or diff_ratio > max_diff_pixel_ratio:
        issues.append({
            'layer': 'visual',
            'code': 'visual-regression',
            'severity': 'error',
            'fingerprint': _fingerprint('visual', 'visual-regression', platform, f'{fw}x{fh}', axis),
            'figma_node_id': '',
            'semantic_id': 'screen',
            'bounds': diff_boxes[0]['bounds'] if diff_boxes else [0, 0, fw, fh],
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
        'masked_pixels': masked_count,
        'chrome_masks_applied': [[x1, y1, x2, y2] for x1, y1, x2, y2 in scaled_masks],
        'diff_boxes': diff_boxes,
        'heatmap_sha256': heatmap_sha,
        'issues': issues,
    }


def _verdicts_path(workspace) -> Path:
    return figma_workspace.private_dir(workspace) / '.control' / 'verdicts.json'


def load_verdicts(workspace) -> dict[str, dict]:
    """Load persisted per-fingerprint reviewer verdicts from ``.control/verdicts.json``."""
    path = _verdicts_path(workspace)
    if not path.exists():
        return {}
    limit = int(_diff_limits()['maxStudioBodyBytes']) * 4
    data = private_io.read_private_json(path, limit=limit, label='Device review verdicts')
    entries = data.get('verdicts')
    return dict(entries) if isinstance(entries, dict) else {}


def record_verdict(
    workspace,
    *,
    fingerprint: str,
    status: str,
    reason: str = '',
    reviewer: str = 'codex-user',
    platform: str | None = None,
    axis: dict | None = None,
) -> dict:
    """Persist an approval/waiver/fix decision for a diff issue fingerprint."""
    if not isinstance(fingerprint, str) or not fingerprint.strip():
        raise ValueError('Verdict fingerprint must be non-empty')
    if status not in _ALLOWED_VERDICTS:
        raise ValueError(f'Unsupported verdict status: {status}')
    path = _verdicts_path(workspace)
    existing = load_verdicts(workspace)
    max_kept = int(_diff_limits()['maxVerdictsRetained'])
    entry = {
        'fingerprint': fingerprint.strip(),
        'status': status,
        'reason': str(reason or '').strip(),
        'reviewer': str(reviewer or 'codex-user').strip(),
        'platform': platform,
        'axis': axis or {},
        'updated_at': time.time(),
    }
    existing[entry['fingerprint']] = entry
    if len(existing) > max_kept:
        ordered = sorted(existing.items(), key=lambda kv: kv[1].get('updated_at', 0.0), reverse=True)[:max_kept]
        existing = dict(ordered)
    private_io.atomic_write_json(path, {'schema': schema_ids.ID['variancePolicy'], 'verdicts': existing})
    return entry


def default_variance_policy() -> dict:
    """Built-in starter platform variance rules (explicitly surfaced as acceptable OS variance)."""
    return {
        'schema': schema_ids.ID['variancePolicy'],
        'rules': [
            {
                'id': 'builtin-ax-large-size-drift',
                'code': 'size-drift',
                'font_scale_min': 1.25,
                'status': 'platform-variance',
                'reason': 'Dynamic Type / large font scale expands text containers safely without clipping',
            }
        ],
    }


def apply_variance_policy(
    issues: list[dict],
    *,
    policy: dict | None = None,
    verdicts: dict[str, dict] | None = None,
    platform: str,
    axis: dict | None = None,
) -> tuple[list[dict], dict]:
    """Classify diff issues using explicit user verdicts first, then variance policy rules."""
    rules = (policy or {}).get('rules', [])
    verdict_map = verdicts or {}
    font_scale_raw = (axis or {}).get('font_scale')
    font_scale_val = float(font_scale_raw) if type(font_scale_raw) in (int, float) else 1.0
    classified: list[dict] = []
    counts = {'fix-required': 0, 'platform-variance': 0, 'approved': 0}

    for item in issues:
        row = dict(item)
        fp = row.get('fingerprint', '')
        if fp in verdict_map:
            v = verdict_map[fp]
            row['verdict'] = v['status']
            row['verdict_source'] = 'reviewer-waiver'
            row['verdict_reason'] = v.get('reason', '')
            row['reviewer'] = v.get('reviewer', '')
        else:
            for rule in rules:
                if rule.get('platform') and rule['platform'] != platform:
                    continue
                if rule.get('code') and rule['code'] != row.get('code'):
                    continue
                if rule.get('semantic_id_glob') and not fnmatch.fnmatchcase(str(row.get('semantic_id', '')), rule['semantic_id_glob']):
                    continue
                if rule.get('font_scale_min') is not None and font_scale_val < float(rule['font_scale_min']):
                    continue
                row['verdict'] = rule.get('status', 'platform-variance')
                row['verdict_source'] = 'variance-policy'
                row['policy_rule_id'] = rule.get('id', 'rule')
                row['verdict_reason'] = rule.get('reason', '')
                break
        vstat = row.get('verdict', 'fix-required')
        counts[vstat] = counts.get(vstat, 0) + 1
        classified.append(row)

    return classified, counts


def compare_design_and_device(
    workspace: str | Path | None,
    *,
    figma_frame: dict,
    device_observation: dict,
    figma_png: bytes | None = None,
    device_png: bytes | None = None,
    policy: dict | None = None,
    tolerances: dict | None = None,
) -> dict:
    """Run all three comparison layers between one Figma frame and one device observation."""
    platform = str(device_observation.get('platform') or 'ios').casefold()
    axis = device_observation.get('axis') or {}
    density = float(device_observation.get('density') or 1.0)
    figma_screen = tuple(figma_frame.get('screen') or figma_frame.get('size') or [390, 844])
    device_screen = tuple(device_observation.get('screen') or [390, 844])

    figma_nodes = figma_frame.get('nodes') or figma_frame.get('elements') or []
    device_nodes = device_observation.get('nodes')
    match_res = match_nodes(figma_nodes, device_nodes, figma_screen=figma_screen, device_screen=device_screen)

    matched_by_dev = {
        pair['device']['index']: pair
        for pair in match_res['matched']
        if isinstance(pair.get('device'), dict) and pair['device'].get('index') is not None
    }
    layer1 = diff_tokens_and_styles(
        match_res['matched'],
        platform=platform,
        axis=axis,
        density=density,
        tolerances=tolerances,
    )
    layer2 = diff_layout_and_a11y(
        device_observation,
        platform=platform,
        axis=axis,
        matched_by_device_index=matched_by_dev,
    )

    if device_png is None and workspace is not None and device_observation.get('screenshot_sha256'):
        device_png = blob_store.get_blob(workspace, device_observation['screenshot_sha256'])
    if figma_png is None and workspace is not None and figma_frame.get('screenshot_sha256'):
        figma_png = blob_store.get_blob(workspace, figma_frame['screenshot_sha256'])

    visual = None
    layer3: list[dict] = []
    if figma_png is not None and device_png is not None:
        visual = diff_visual_frames(
            figma_png,
            device_png,
            chrome_masks=device_observation.get('chrome_masks') or [],
            device_screen=(int(device_screen[0]), int(device_screen[1])),
            workspace=workspace,
            platform=platform,
            axis=axis,
            ssim_threshold=float((tolerances or {}).get('ssim_threshold', 0.96)),
        )
        layer3 = visual['issues']

    all_issues = layer1 + layer2 + layer3
    verdicts = load_verdicts(workspace) if workspace is not None else {}
    classified, counts = apply_variance_policy(
        all_issues,
        policy=policy if policy is not None else default_variance_policy(),
        verdicts=verdicts,
        platform=platform,
        axis=axis,
    )

    tree_observed = device_observation.get('tree_status') == 'observed' or device_nodes is not None
    status = 'unverified' if not tree_observed and visual is None else ('passed' if counts['fix-required'] == 0 else 'failed')
    return {
        'schema': schema_ids.ID['designDeviceDiff'],
        'run_id': device_observation.get('run_id', platform),
        'platform': platform,
        'axis': axis,
        'figma_frame_id': figma_frame.get('id', ''),
        'figma_frame_name': figma_frame.get('name', ''),
        'status': status,
        'tree_observed': tree_observed,
        'matching': {
            'matched_count': len(match_res['matched']),
            'semantic_matches': sum(1 for m in match_res['matched'] if m['matched_by'] == 'semantic-id'),
            'heuristic_matches': sum(1 for m in match_res['matched'] if m['matched_by'] == 'heuristic'),
            'unmatched_figma': len(match_res['unmatched_figma']),
            'unmatched_device': len(match_res['unmatched_device']),
            'pairs': [
                {
                    'figma_node_id': m['figma'].get('id', ''),
                    'semantic_id': _node_semantic_key(m['figma']) or _node_semantic_key(m['device']),
                    'device_index': m['device'].get('index'),
                    'matched_by': m['matched_by'],
                    'confidence': m['confidence'],
                    'figma_bounds': _node_bounds(m['figma']),
                    'device_bounds': _node_bounds(m['device']),
                }
                for m in match_res['matched']
            ],
        },
        'visual': visual,
        'counts': counts,
        'issues': classified,
    }


def _signoff_hmac_key(workspace) -> bytes:
    endpoint = local_endpoint.read_endpoint(workspace)
    if endpoint is not None:
        return hashlib.sha256(('figma-flow-signoff:' + endpoint[1]).encode('ascii')).digest()
    ws = figma_workspace.private_dir(workspace)
    key_path = ws / '.control' / 'signoff.key'
    if key_path.exists():
        if key_path.is_symlink():
            raise ValueError('Refusing symlink signoff key')
        text = key_path.read_text(encoding='ascii').strip()
        return bytes.fromhex(text)
    raw_hex = secrets.token_hex(_KEY_BYTES)
    private_io.atomic_write(key_path, (raw_hex + '\n').encode('ascii'), create_parent=True, mode=private_io.PRIVATE_FILE_MODE)
    return bytes.fromhex(raw_hex)


def create_signoff(
    workspace,
    *,
    figma_file_key: str,
    figma_page_id: str,
    figma_revision: str,
    graph_sha256: str,
    target_diffs: list[dict],
    reviewer: str = 'codex-user',
    notes: str = '',
) -> dict:
    """Create a cryptographic release sign-off receipt binding Figma revision and device diffs."""
    if not isinstance(figma_file_key, str) or not figma_file_key.strip():
        raise ValueError('Sign-off requires figma_file_key')
    if not isinstance(figma_page_id, str) or not figma_page_id.strip():
        raise ValueError('Sign-off requires figma_page_id')
    if not isinstance(figma_revision, str) or not figma_revision.strip():
        raise ValueError('Sign-off requires figma_revision')
    if not isinstance(graph_sha256, str) or not graph_sha256.strip():
        raise ValueError('Sign-off requires graph_sha256')
    if not isinstance(target_diffs, list) or not target_diffs:
        raise ValueError('Sign-off requires at least one target diff')

    total_fix_required = sum(int((row.get('counts') or {}).get('fix-required', 0)) for row in target_diffs)
    observed_any = any(bool(row.get('tree_observed')) or row.get('visual') is not None for row in target_diffs)
    if total_fix_required > 0:
        gate = 'blocked'
    elif observed_any:
        gate = 'approved'
    else:
        gate = 'unverified'

    payload = {
        'schema': schema_ids.ID['releaseSignoff'],
        'figma_file_key': figma_file_key,
        'figma_page_id': figma_page_id,
        'figma_revision': figma_revision,
        'graph_sha256': graph_sha256,
        'reviewer': reviewer,
        'notes': notes,
        'release_gate': gate,
        'created_at': time.time(),
        'targets': [
            {
                'run_id': row.get('run_id'),
                'platform': row.get('platform'),
                'axis': row.get('axis', {}),
                'status': row.get('status'),
                'tree_observed': bool(row.get('tree_observed')),
                'counts': row.get('counts', {}),
                'heatmap_sha256': (row.get('visual') or {}).get('heatmap_sha256'),
                'mean_ssim': (row.get('visual') or {}).get('mean_ssim'),
                'diff_sha256': hashlib.sha256(
                    json.dumps(row.get('issues', []), ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('utf-8')
                ).hexdigest(),
            }
            for row in target_diffs
        ],
    }
    canonical = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('utf-8')
    payload_sha256 = hashlib.sha256(canonical).hexdigest()
    key = _signoff_hmac_key(workspace)
    signature = hmac.new(key, canonical, hashlib.sha256).hexdigest()
    return {
        **payload,
        'payload_sha256': payload_sha256,
        'signature_hmac_sha256': signature,
    }


def verify_signoff(
    workspace,
    receipt: dict,
    *,
    expected_figma_revision: str | None = None,
    expected_graph_sha256: str | None = None,
) -> dict:
    """Verify integrity, signature, and optional Figma revision binding on a sign-off receipt."""
    if not isinstance(receipt, dict) or receipt.get('schema') != schema_ids.ID['releaseSignoff']:
        raise ValueError('Invalid release sign-off receipt schema')
    payload = {k: v for k, v in receipt.items() if k not in ('payload_sha256', 'signature_hmac_sha256')}
    canonical = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('utf-8')
    computed_sha = hashlib.sha256(canonical).hexdigest()
    if not hmac.compare_digest(computed_sha, str(receipt.get('payload_sha256') or '')):
        raise ValueError('Sign-off receipt payload digest mismatch')
    key = _signoff_hmac_key(workspace)
    expected_sig = hmac.new(key, canonical, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, str(receipt.get('signature_hmac_sha256') or '')):
        raise ValueError('Sign-off receipt HMAC signature invalid')
    if expected_figma_revision is not None and receipt.get('figma_revision') != expected_figma_revision:
        raise ValueError('Sign-off receipt Figma revision mismatch')
    if expected_graph_sha256 is not None and receipt.get('graph_sha256') != expected_graph_sha256:
        raise ValueError('Sign-off receipt canonical graph digest mismatch')
    return {
        'verified': True,
        'release_gate': receipt.get('release_gate'),
        'figma_revision': receipt.get('figma_revision'),
        'graph_sha256': receipt.get('graph_sha256'),
        'payload_sha256': computed_sha,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    cmp_cmd = sub.add_parser('compare', help='Compare Figma frame JSON/PNG against device observation')
    cmp_cmd.add_argument('--workspace', type=Path)
    cmp_cmd.add_argument('--figma-json', type=Path, required=True)
    cmp_cmd.add_argument('--device-json', type=Path, required=True)
    cmp_cmd.add_argument('--figma-png', type=Path)
    cmp_cmd.add_argument('--device-png', type=Path)
    cmp_cmd.add_argument('--out', type=Path)

    waive_cmd = sub.add_parser('waive', help='Record verdict for an issue fingerprint')
    waive_cmd.add_argument('--workspace', type=Path, required=True)
    waive_cmd.add_argument('--fingerprint', required=True)
    waive_cmd.add_argument('--status', choices=_ALLOWED_VERDICTS, required=True)
    waive_cmd.add_argument('--reason', default='')
    waive_cmd.add_argument('--reviewer', default='codex-user')

    verify_cmd = sub.add_parser('verify-signoff', help='Verify a signoff JSON receipt')
    verify_cmd.add_argument('--workspace', type=Path, required=True)
    verify_cmd.add_argument('--receipt', type=Path, required=True)
    verify_cmd.add_argument('--expected-revision')
    verify_cmd.add_argument('--expected-graph-sha256')

    args = parser.parse_args(argv)
    try:
        if args.command == 'compare':
            figma_frame = json.loads(args.figma_json.read_bytes())
            device_obs = json.loads(args.device_json.read_bytes())
            f_png = args.figma_png.read_bytes() if args.figma_png else None
            d_png = args.device_png.read_bytes() if args.device_png else None
            res = compare_design_and_device(args.workspace, figma_frame=figma_frame, device_observation=device_obs,
                                            figma_png=f_png, device_png=d_png)
            if args.out is not None:
                private_io.atomic_write_json(args.out, res)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res['status'] != 'failed' else 1
        if args.command == 'waive':
            entry = record_verdict(args.workspace, fingerprint=args.fingerprint, status=args.status,
                                   reason=args.reason, reviewer=args.reviewer)
            print(json.dumps(entry, ensure_ascii=False, indent=2))
            return 0
        receipt = json.loads(args.receipt.read_bytes())
        res = verify_signoff(args.workspace, receipt, expected_figma_revision=args.expected_revision,
                             expected_graph_sha256=args.expected_graph_sha256)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f'design-device-diff: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
