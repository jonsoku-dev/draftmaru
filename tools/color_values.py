"""Shared stdlib-only numeric, color, and bounding-box geometry helpers."""
import math
import re
import sys

HEX_COLOR_RE = re.compile(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?')
HEX_COLOR_OPAQUE_RE = re.compile(r'#[0-9a-fA-F]{6}')
_HEX_RGB_RE = HEX_COLOR_RE
_FLOAT_MAX_INT_BITS = sys.float_info.max_exp


def is_finite_number(value):
    """Return True for finite int/float values (excluding booleans and huge ints)."""
    t = type(value)
    if t is float:
        return math.isfinite(value)
    if t is int:
        if value.bit_length() < _FLOAT_MAX_INT_BITS:
            return True
        try:
            return math.isfinite(value)
        except OverflowError:
            return False
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def srgb_channel_to_linear(channel):
    """Convert normalized sRGB channel value in [0, 1] to linear light."""
    c = float(channel)
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def parse_hex_rgb(hex_str, *, include_alpha=False):
    """Parse '#rrggbb' or '#rrggbbaa' into normalized channel floats in [0, 1]."""
    if not isinstance(hex_str, str) or _HEX_RGB_RE.fullmatch(hex_str) is None:
        raise ValueError(f'Invalid hex color: {hex_str!r}')
    if len(hex_str) == 7 and not include_alpha:
        return {
            'r': int(hex_str[1:3], 16) / 255,
            'g': int(hex_str[3:5], 16) / 255,
            'b': int(hex_str[5:7], 16) / 255,
        }
    return {
        'r': int(hex_str[1:3], 16) / 255,
        'g': int(hex_str[3:5], 16) / 255,
        'b': int(hex_str[5:7], 16) / 255,
        'a': int(hex_str[7:9], 16) / 255 if len(hex_str) == 9 else 1,
    }


def srgb_to_hex(color):
    """Convert normalized RGBA/RGB dict {'r','g','b'[,'a']} into lowercase '#rrggbb' or '#rrggbbaa'."""
    if not isinstance(color, dict) or not all(is_finite_number(color.get(k)) and 0 <= color[k] <= 1 for k in ('r', 'g', 'b')):
        raise ValueError('Expected normalized RGB channels in [0, 1]')
    alpha = color.get('a', 1)
    if not is_finite_number(alpha) or not (0 <= alpha <= 1):
        raise ValueError('Expected normalized alpha in [0, 1]')
    encoded = [int(round(float(color[k]) * 255)) for k in ('r', 'g', 'b')]
    alpha_u8 = int(round(float(alpha) * 255))
    if alpha_u8 != 255:
        encoded.append(alpha_u8)
    return '#' + ''.join(f'{c:02x}' for c in encoded)


def rgb_close(a, b, tol=1e-3):
    """Return True when two RGB dicts match within absolute tolerance."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    return all(
        is_finite_number(a.get(k)) and is_finite_number(b.get(k))
        and math.isclose(float(a[k]), float(b[k]), rel_tol=0.0, abs_tol=tol)
        for k in ('r', 'g', 'b')
    )


def rgba_close(a, b, tol=1e-3):
    """Return True when two RGBA dicts match within absolute tolerance (default alpha 1)."""
    if not rgb_close(a, b, tol=tol):
        return False
    aa = a.get('a', 1)
    ba = b.get('a', 1)
    return is_finite_number(aa) and is_finite_number(ba) and math.isclose(float(aa), float(ba), rel_tol=0.0, abs_tol=tol)


def is_valid_rgba(value, *, require_opaque=False):
    """Return True for a normalized Figma RGB/RGBA dict with channels in [0, 1]."""
    if not isinstance(value, dict) or not ({'r', 'g', 'b'} <= set(value) <= {'r', 'g', 'b', 'a'}):
        return False
    if any(not is_finite_number(value[k]) or not 0 <= value[k] <= 1 for k in value):
        return False
    return value.get('a', 1) == 1 if require_opaque else True


def rects_overlap(a, b, eps=0.0):
    """Return True when two (x, y, width, height) tuples or dicts overlap beyond eps."""
    if isinstance(a, dict):
        ax, ay, aw, ah = a['x'], a['y'], a['width'], a['height']
    else:
        ax, ay, aw, ah = a
    if isinstance(b, dict):
        bx, by, bw, bh = b['x'], b['y'], b['width'], b['height']
    else:
        bx, by, bw, bh = b
    return (
        ax + eps < bx + bw
        and bx + eps < ax + aw
        and ay + eps < by + bh
        and by + eps < ay + ah
    )


def rect_intersection(a, b, *, x_key='x', y_key='y', w_key='width', h_key='height'):
    """Return clamped non-negative (width, height) of the intersection of two boxes."""
    if isinstance(a, dict):
        ax, ay, aw, ah = float(a[x_key]), float(a[y_key]), float(a[w_key]), float(a[h_key])
    else:
        ax, ay, aw, ah = (float(v) for v in a)
    if isinstance(b, dict):
        bx, by, bw, bh = float(b[x_key]), float(b[y_key]), float(b[w_key]), float(b[h_key])
    else:
        bx, by, bw, bh = (float(v) for v in b)
    width = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    height = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    return width, height


def extract_box(node, *, w_key='width', h_key='height'):
    """Extract (x, y, width, height) floats from a node or its absoluteBoundingBox."""
    if not isinstance(node, dict):
        return None
    box = node.get('absoluteBoundingBox') if isinstance(node.get('absoluteBoundingBox'), dict) else None
    vals = []
    for k in ('x', 'y', w_key, h_key):
        raw = node.get(k)
        if not is_finite_number(raw) and box is not None:
            raw = box.get(k)
        if not is_finite_number(raw):
            return None
        vals.append(float(raw))
    return tuple(vals)
