#!/usr/bin/env python3
"""Find rendered pixels removed by hiding one element in bounded viewport screenshots."""
if __name__ == '__main__':
    import host_versions
    host_versions.use_environment(('PIL',))

import json
import sys


def painted_rect(paths, size, crop):
    """Return the box that disappears between the first two images, or the reason why it cannot be measured."""
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return {'reason': 'pillow-unavailable'}
    width, height = size
    crop_x, crop_y, crop_width, crop_height = crop
    images = []
    for path in paths:
        with Image.open(path) as image:
            images.append(image.convert('RGB'))
    if any(image.size != (width, height) for image in images):
        return {'reason': 'unexpected-screenshot-size'}
    left = max(0, int(crop_x))
    top = max(0, int(crop_y))
    right = min(width, int(crop_x + crop_width + 0.999999))
    bottom = min(height, int(crop_y + crop_height + 0.999999))
    if right <= left or bottom <= top:
        return {'reason': 'empty-crop'}
    before, hidden, restored = (image.crop((left, top, right, bottom)) for image in images)
    if ImageChops.difference(before, restored).getbbox():
        return {'reason': 'unstable-render'}
    ink = ImageChops.difference(before, hidden).getbbox()
    if not ink:
        return {'reason': 'empty-ink'}
    ink_left, ink_top, ink_right, ink_bottom = ink
    if ink_left == 0 or ink_top == 0 or ink_right == right - left or ink_bottom == bottom - top:
        return {'reason': 'ink-touches-crop-edge'}
    return {'paintedRect': {'x': left + ink_left, 'y': top + ink_top,
                            'width': ink_right - ink_left, 'height': ink_bottom - ink_top}}


def main():
    if len(sys.argv) != 10:
        raise SystemExit('usage: alignment_pixels.py before.png hidden.png restored.png width height crop-x crop-y crop-width crop-height')
    print(json.dumps(painted_rect(sys.argv[1:4], tuple(map(int, sys.argv[4:6])), tuple(map(float, sys.argv[6:10])))))


if __name__ == '__main__':
    main()
