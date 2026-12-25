#!/usr/bin/env python3
"""Look at a design-ops document without Figma: HTML, PNG, layer measurements and an offline craft lint.

The picture is an approximation made by a browser. Use it to judge composition before a run; only a render
from Figma shows the real result. PNG and measurements need an installed Chrome or Chromium (or CHROME_BIN).
"""
from __future__ import annotations

import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import itertools
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import time
import zlib

import design_ops_compile
from design_lint_snapshot import turned_box
from design_ops_values import DesignOpsError
from design_preview_html import NOTICE, Painter, page, weight_of
from design_preview_model import Document, variant_of

# MacAppCodeSignClone hard-links the installed Chrome into a temp folder; its cleanup can kill another start.
# The memory limit is for tiles: with the usual one, a page of photos at --scale 3 is left blank further down, without an error.
# The profile is thrown away, so the browser must not ask for the user's keychain.
FLAGS = ('--headless=new', '--use-mock-keychain', '--password-store=basic', '--disable-features=MacAppCodeSignClone', '--disable-gpu', '--disable-background-networking', '--disable-component-update', '--disable-sync',
         '--disable-default-apps', '--disable-extensions', '--no-first-run', '--no-default-browser-check', '--hide-scrollbars',
         '--force-gpu-mem-available-mb=4096')
# Lets the page finish measuring.
MEASURING = ('--virtual-time-budget=8000', '--dump-dom')
CHROME_SECONDS = 40
# In a window of a few dozen pixels Chrome sometimes waits forever for a frame, so a small layer is taken in a larger window and cut out.
SMALLEST_WINDOW = 400


def find_chrome():
    configured = os.environ.get('CHROME_BIN')
    if configured:
        return configured if Path(configured).is_file() else None
    found = shutil.which('google-chrome') or shutil.which('chromium') or shutil.which('chromium-browser')
    if found:
        return found
    mac = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    return str(mac) if mac.is_file() else None


def _chrome(binary, url, *extra, image=None):
    """Return the page that ``--dump-dom`` prints, once it and the PNG file ``image`` are complete."""
    def complete():
        page_done = '--dump-dom' not in extra or printed.read_bytes().rstrip().endswith(b'</html>')
        return page_done and (image is None or image.is_file() and image.read_bytes().endswith(b'IEND\xaeB`\x82'))

    # A cold start next to other browsers can hang or end in Chrome's own watchdog; a later start with a new profile works.
    for _ in range(4):
        with tempfile.TemporaryDirectory(prefix='design-preview-chrome-', ignore_cleanup_errors=True) as profile:
            printed, problems = Path(profile, 'printed'), Path(profile, 'problems')
            if image is not None:
                image.unlink(missing_ok=True)
            with printed.open('wb') as out, problems.open('wb') as errors:
                process = subprocess.Popen([binary, *FLAGS, f'--user-data-dir={profile}', *extra, url], stdout=out, stderr=errors)
            # The first start of an installed Chrome can deliver everything and then hang while it closes, so the result counts, not the exit.
            limit = time.monotonic() + CHROME_SECONDS
            try:
                while process.poll() is None and not complete() and time.monotonic() < limit:
                    time.sleep(.02)
                code = process.poll()
            finally:
                process.kill()
                process.wait()
            if complete():
                return printed.read_text(encoding='utf-8')
            said = problems.read_text(encoding='utf-8', errors='replace').strip()[-400:]
        reason = f'gave no answer in {CHROME_SECONDS} seconds' if code is None else f'stopped with code {code}: {said}'
    raise OSError(f'Chrome {reason}')


def _cut(path, width, height):
    """Keep the top left of a PNG by Chrome, or a whole side where the size is None. Its row filters only look up and left, so shortened rows stay valid."""
    data = path.read_bytes()
    full, tall, depth, colour, _, _, interlaced = struct.unpack('>IIBBBBB', data[16:29])
    if depth != 8 or colour not in (2, 6) or interlaced:
        raise OSError('Chrome wrote a PNG of an unknown kind')
    width, height = width or full, height or tall
    pixel, packed, at = {2: 3, 6: 4}[colour], b'', 8
    while at < len(data):
        size, kind = struct.unpack('>I4s', data[at:at + 8])
        if kind == b'IDAT':
            packed += data[at + 8:at + 8 + size]
        at += size + 12
    rows, line = zlib.decompress(packed), full * pixel + 1
    cut = b''.join(rows[row * line:row * line + width * pixel + 1] for row in range(height))
    parts = (b'IHDR' + struct.pack('>II', width, height) + data[24:29], b'IDAT' + zlib.compress(cut), b'IEND')
    path.write_bytes(data[:8] + b''.join(struct.pack('>I', len(part) - 4) + part + struct.pack('>I', zlib.crc32(part)) for part in parts))


def _label(path):
    """Write the notice into the PNG itself, so that the file cannot pass as a Figma render."""
    data = path.read_bytes()
    body = b'tEXtComment\0' + NOTICE.encode('latin-1')
    chunk = struct.pack('>I', len(body) - 4) + body + struct.pack('>I', zlib.crc32(body))
    path.write_bytes(data[:33] + chunk + data[33:])


def _slug(name):
    return re.sub(r'[^\w.-]+', '-', name).strip('-.')[:60] or 'layer'


def _boxed(value):
    return value if value % 1 else int(value)


def snapshot(painter, boxes):
    """Rows in the format of the bridge's ``inspect``, with sizes measured in the browser.

    The browser gives the outer box of a turned layer. Figma gives the corner that it is turned around, and a rotation from the frame around, not from a group.
    shortcut: a slanted layer keeps the corner of the outer box, like turned_box, which counts it as upright.
    """
    rows, place = [], {}
    for index, (view, parent) in enumerate(painter.drawn):
        x, y, w, h = boxes[str(index)]
        above, left, top, turn, frame = place.get(id(parent), (painter.doc.page.id, 0, 0, 0, 0))
        turn += view.get('rotation') or 0
        if turn % 180 == 90 and not view.get('rotation'):
            w, h = h, w  # the page measures only a layer with its own rotation without it
        a, b, _, _ = turned_box((0, 0), turn, 0, 0, w, h)
        x, y = round(x - a, 3), round(y - b, 3)
        place[id(view)] = (view.id, x, y, turn, frame if view.type == 'GROUP' else turn)
        kind = 'FRAME' if view.type == 'SVG' else view.type
        row = {'id': view.id, 'parent': above, 'type': kind, 'name': view.name, 'x': _boxed(round(x - left, 3)), 'y': _boxed(round(y - top, 3)),
               'w': _boxed(w), 'h': _boxed(h), 'abs': {'x': _boxed(x), 'y': _boxed(y)}}
        if turn != frame:
            row['rotation'] = turn - frame
        for name in ('opacity', 'minWidth', 'maxWidth', 'minHeight', 'maxHeight'):
            if view.get(name) not in (None, 1 if name == 'opacity' else 0):
                row[name] = view.get(name)
        flow = view.flow()
        if flow:
            pad = [view.get(f'padding{side}', 0) for side in ('Top', 'Right', 'Bottom', 'Left')]
            row['layout'] = ({'mode': 'GRID', 'rows': view.get('gridRowCount', 1), 'columns': view.get('gridColumnCount', 1), 'rowGap': view.get('gridRowGap', 0),
                              'columnGap': view.get('gridColumnGap', 0), 'pad': pad} if flow == 'GRID' else
                             {'mode': flow, 'gap': view.get('itemSpacing', 0), 'pad': pad, 'primary': view.get('primaryAxisAlignItems', 'MIN'),
                              'counter': view.get('counterAxisAlignItems', 'MIN')})
            if view.get('layoutWrap') == 'WRAP':
                row['layout'].update(wrap=True, crossGap=view.cross_gap())
        if flow or parent is not None and parent.flow():
            sizing = Painter.sizing(view)
            if sizing != ['FIXED', 'FIXED']:
                row['sizing'] = dict(zip('hv', sizing))
        if parent is not None and parent.flow() and view.get('layoutPositioning') == 'ABSOLUTE':
            row['absolute'] = True
        if view.type not in ('SVG', 'GROUP'):
            for name in ('fills', 'strokes'):
                if paints := view.paints(name):
                    row[name] = paints
        if row.get('strokes'):
            sides = view.stroke_sides()
            row['strokeWeight'] = sides[0] if len(set(sides)) == 1 else sides
            row['strokeAlign'] = view.get('strokeAlign', 'INSIDE')
        if effects := view.effects():
            row['effects'] = effects
        corners = view.corners()
        if any(corners):
            row['radius'] = corners[0] if len(set(corners)) == 1 else corners
        if view.get('clipsContent', view.type in ('FRAME', 'COMPONENT', 'INSTANCE')) and view.type != 'SVG':
            row['clips'] = True
        if view.get('overflowDirection', 'NONE') != 'NONE':
            row['overflow'] = view.get('overflowDirection')
        if view.get('blendMode', 'NORMAL') not in ('NORMAL', 'PASS_THROUGH'):
            row['blendMode'] = view.get('blendMode')
        if view.get('isMask'):
            row['mask'] = view.get('maskType', True)
        # A drawing made with --mode has the mode around it, so the first layer carries it.
        if modes := view.modes if parent is None else view.layer.modes:
            row['modes'] = dict(modes)
        if view.type == 'TEXT':
            row['text'] = _text(view)
        styles = {name[:-5]: style.id for name, style in view.style.items()}
        if styles:
            row['styles'] = styles
        if view.bind:
            row['bound'] = {name: variable.id for name, variable in view.bind.items()}
        if view.type == 'INSTANCE':
            owner = view.main.owner()
            row['component'] = {'props': {**variant_of(view.main.name), **view.values}, 'main': view.main.id, 'mainName': view.main.name, **({'setName': owner.name} if owner is not view.main else {})}
        elif view.type in ('COMPONENT', 'COMPONENT_SET') and view.layer.defs:
            row['props'] = {name: {'type': item['type'], 'defaultValue': item['default']} for name, item in view.layer.defs.items()}
        if view.get('reactions'):
            row['reactions'] = view.get('reactions')
        rows.append(row)
    return rows


def _text(view):
    text = {'characters': str(view.get('characters', '')), 'align': view.get('textAlignHorizontal', 'LEFT'), 'valign': view.get('textAlignVertical', 'TOP'),
            'autoResize': view.get('textAutoResize', 'WIDTH_AND_HEIGHT'), 'segments': []}
    if view.get('textTruncation') == 'ENDING':
        text['truncation'] = 'ENDING'
    if view.get('maxLines') is not None:
        text['maxLines'] = view.get('maxLines')
    for start, end, chars, props in view.segments():
        if chars:
            row = {'start': start, 'end': end, 'fontWeight': weight_of(props['fontName'].get('style', '')), 'fills': props['fills'],
                   **{name: props[name] for name in ('fontSize', 'fontName', 'lineHeight', 'letterSpacing')}}
            if props.get('textCase') not in (None, 'ORIGINAL'):
                row['textCase'] = props['textCase']
            if props['textStyle']:
                row['textStyleId'] = props['textStyle'].id
            if props['fillStyle']:
                row['fillStyleId'] = props['fillStyle'].id
            text['segments'].append(row)
    return text


def preview(document, base='.', *, mode=None, node=None):
    """Compile and expand. Returns ``(painter, [(name, html)], notes)``."""
    payload = design_ops_compile.compile_document(document, base).payload
    doc = Document(payload)
    modes = {}
    if mode:
        modes = {row.id: name for row in doc.collections for name in row.modes if name.lower() == mode.lower()}
        if not modes:
            raise ValueError(f'No collection of this document has the mode {mode!r}')
    if node:
        roots = [layer for layer in doc.page.walk() if layer is not doc.page and node in (layer.name, layer.id)] or (
            [doc.names[node]] if node in doc.names and doc.names[node] in list(doc.page.walk()) else [])
        if not roots:
            raise ValueError(f'No layer is named {node!r}; top layers: ' + ', '.join(layer.name for layer in doc.page.children))
        roots = roots[:1]
    else:
        roots = [layer for layer in doc.page.children if layer.props.get('visible') is not False]
    painter = Painter(doc)
    figures = [(layer.name, painter.draw(doc.expand(layer, modes))) for layer in roots]
    return painter, figures, doc.notes


def render(document, out, base='.', *, mode=None, node=None, png=True, scale=1, title='Design preview', faces=()):
    """Write ``preview.html``, one PNG per top layer and ``snapshot.json``. Returns what was made."""
    painter, figures, notes = preview(document, base, mode=mode, node=node)
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    suffix = f".{mode.lower().replace('/', '-')}" if mode else ''
    target = out / f'preview{suffix}.html'
    target.write_text(page(painter, figures, title, faces), encoding='utf-8')
    result = {'approximation': NOTICE, 'html': str(target), 'images': [], 'notes': notes}
    if not png:
        return result, None
    binary = find_chrome()
    if binary is None:
        notes.append('No Chrome or Chromium found, so there are no PNG files, no measurements and no lint. Open the HTML file, or set CHROME_BIN.')
        return result, None
    dom = _chrome(binary, target.as_uri() + '?measure', '--window-size=2400,1600', *MEASURING)
    found = re.search(r'<pre id="measured">(.*?)</pre>', dom, re.S)
    if not found:
        raise OSError('Chrome returned no measurements')
    measured = json.loads(found[1].replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>'))
    if measured['missing']:
        notes.append(f"Not installed here, drawn with a substitute: {', '.join(measured['missing'])}. Line breaks can differ in Figma.")
    rows = snapshot(painter, measured['boxes'])
    result['snapshot'] = str(out / f'snapshot{suffix}.json')
    Path(result['snapshot']).write_text(json.dumps({'approximation': NOTICE, 'nodes': rows}, ensure_ascii=False), encoding='utf-8')
    tops = [row for row in rows if row['parent'] == painter.doc.page.id or row is rows[0]]
    used, jobs = set(), []
    for index, (name, _) in enumerate(figures):
        slug = _slug(name)
        numbered = (slug if number == 1 else f'{slug}-{number}' for number in itertools.count(1))
        # Many file systems, also the usual one of macOS, take "Home" and "home" for the same file.
        file = next(item for item in numbered if item.casefold() not in used)
        used.add(file.casefold())
        jobs.append((index, out / f'{file}{suffix}.png', tops[index]))

    def shoot(job):
        index, path, row = job
        width, height = max(1, round(row['w'] + .49)), max(1, round(row['h'] + .49))
        window = max(width, SMALLEST_WINDOW), max(height, SMALLEST_WINDOW)
        _chrome(binary, f'{target.as_uri()}#node={index}', f'--window-size={window[0]},{window[1]}', f'--force-device-scale-factor={scale}', f'--screenshot={path}', image=path)
        if window != (width, height):
            # Chrome rounds, and takes no scale below 0.5.
            _cut(path, *(None if side >= SMALLEST_WINDOW else math.floor(side * max(scale, .5) + .5) for side in (width, height)))
        _label(path)
        return {'name': row['name'], 'path': str(path), 'width': width, 'height': height}

    with ThreadPoolExecutor(4) as pool:
        result['images'] = list(pool.map(shoot, jobs))
    return result, rows


def main(argv=None):
    parser = argparse.ArgumentParser(prog='design_preview.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('file', metavar='FILE', help='design-ops document, or "-" for standard input')
    parser.add_argument('--out', type=Path, required=True, metavar='DIR')
    parser.add_argument('--mode', help='variable mode to draw, for example Dark')
    parser.add_argument('--node', metavar='NAME', help='draw only this layer (layer name or "as" name)')
    parser.add_argument('--scale', type=float, default=1, help='pixel density of the PNG (default 1)')
    parser.add_argument('--html-only', action='store_true', help='do not start a browser')
    parser.add_argument('--font', action='append', default=[], metavar='FAMILY=FILE', help='use this font file for a family that is not installed')
    parser.add_argument('--lint', action='store_true', help='check the measured layers with design_lint')
    parser.add_argument('--profile', help='lint profile (default: product)')
    args = parser.parse_args(argv)
    if args.lint and args.html_only:
        parser.error('--lint needs the measurements of a browser; leave out --html-only')
    try:
        raw = sys.stdin.buffer.read() if args.file == '-' else Path(args.file).read_bytes()
        base = Path.cwd() if args.file == '-' else Path(args.file).resolve().parent
        document = json.loads(raw)
        faces = [(family, 'data:font/sfnt;base64,' + base64.b64encode(Path(path).read_bytes()).decode()) for family, _, path in (item.partition('=') for item in args.font)]
        result, rows = render(document, args.out, base, mode=args.mode, node=args.node, png=not args.html_only, scale=args.scale,
                              title='standard input' if args.file == '-' else Path(args.file).stem, faces=faces)
        if args.lint and rows:
            import design_lint
            theme = document.get('theme')
            theme = json.loads((base / theme).read_bytes()) if isinstance(theme, str) else theme
            result['lint'] = design_lint.lint_snapshot(rows, profile=args.profile or 'product', theme=theme)
    except DesignOpsError as problem:
        print(json.dumps({'status': 'invalid', 'errors': problem.errors[:40]}, ensure_ascii=False, indent=1))
        return 1
    except (OSError, ValueError) as problem:
        print(f'error: {problem}', file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
