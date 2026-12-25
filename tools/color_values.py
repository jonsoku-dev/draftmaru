"""Shared stdlib-only numeric, color, and bounding-box geometry helpers."""
import math
import re
import sys

HEX_COLOR_RE = re.compile(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?')
HEX_COLOR_OPAQUE_RE = re.compile(r'#[0-9a-fA-F]{6}')
_HEX_RGB_RE = HEX_COLOR_RE
# The color names of CSS.
COLOR_NAMES = dict(pair.split(':') for pair in (
    'aliceblue:f0f8ff antiquewhite:faebd7 aqua:00ffff aquamarine:7fffd4 azure:f0ffff beige:f5f5dc bisque:ffe4c4 black:000000 blanchedalmond:ffebcd blue:0000ff '
    'blueviolet:8a2be2 brown:a52a2a burlywood:deb887 cadetblue:5f9ea0 chartreuse:7fff00 chocolate:d2691e coral:ff7f50 cornflowerblue:6495ed cornsilk:fff8dc crimson:dc143c '
    'cyan:00ffff darkblue:00008b darkcyan:008b8b darkgoldenrod:b8860b darkgray:a9a9a9 darkgreen:006400 darkgrey:a9a9a9 darkkhaki:bdb76b darkmagenta:8b008b '
    'darkolivegreen:556b2f darkorange:ff8c00 darkorchid:9932cc darkred:8b0000 darksalmon:e9967a darkseagreen:8fbc8f darkslateblue:483d8b darkslategray:2f4f4f '
    'darkslategrey:2f4f4f darkturquoise:00ced1 darkviolet:9400d3 deeppink:ff1493 deepskyblue:00bfff dimgray:696969 dimgrey:696969 dodgerblue:1e90ff firebrick:b22222 '
    'floralwhite:fffaf0 forestgreen:228b22 fuchsia:ff00ff gainsboro:dcdcdc ghostwhite:f8f8ff gold:ffd700 goldenrod:daa520 gray:808080 green:008000 greenyellow:adff2f '
    'grey:808080 honeydew:f0fff0 hotpink:ff69b4 indianred:cd5c5c indigo:4b0082 ivory:fffff0 khaki:f0e68c lavender:e6e6fa lavenderblush:fff0f5 lawngreen:7cfc00 '
    'lemonchiffon:fffacd lightblue:add8e6 lightcoral:f08080 lightcyan:e0ffff lightgoldenrodyellow:fafad2 lightgray:d3d3d3 lightgreen:90ee90 lightgrey:d3d3d3 '
    'lightpink:ffb6c1 lightsalmon:ffa07a lightseagreen:20b2aa lightskyblue:87cefa lightslategray:778899 lightslategrey:778899 lightsteelblue:b0c4de lightyellow:ffffe0 '
    'lime:00ff00 limegreen:32cd32 linen:faf0e6 magenta:ff00ff maroon:800000 mediumaquamarine:66cdaa mediumblue:0000cd mediumorchid:ba55d3 mediumpurple:9370db '
    'mediumseagreen:3cb371 mediumslateblue:7b68ee mediumspringgreen:00fa9a mediumturquoise:48d1cc mediumvioletred:c71585 midnightblue:191970 mintcream:f5fffa '
    'mistyrose:ffe4e1 moccasin:ffe4b5 navajowhite:ffdead navy:000080 oldlace:fdf5e6 olive:808000 olivedrab:6b8e23 orange:ffa500 orangered:ff4500 orchid:da70d6 '
    'palegoldenrod:eee8aa palegreen:98fb98 paleturquoise:afeeee palevioletred:db7093 papayawhip:ffefd5 peachpuff:ffdab9 peru:cd853f pink:ffc0cb plum:dda0dd '
    'powderblue:b0e0e6 purple:800080 rebeccapurple:663399 red:ff0000 rosybrown:bc8f8f royalblue:4169e1 saddlebrown:8b4513 salmon:fa8072 sandybrown:f4a460 seagreen:2e8b57 '
    'seashell:fff5ee sienna:a0522d silver:c0c0c0 skyblue:87ceeb slateblue:6a5acd slategray:708090 slategrey:708090 snow:fffafa springgreen:00ff7f steelblue:4682b4 '
    'tan:d2b48c teal:008080 thistle:d8bfd8 tomato:ff6347 turquoise:40e0d0 violet:ee82ee wheat:f5deb3 white:ffffff whitesmoke:f5f5f5 yellow:ffff00 yellowgreen:9acd32 '
).split())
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
