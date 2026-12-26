#!/usr/bin/env python3
"""Bind reviewed browser observations and pinned local images to a canonical graph."""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import base64
import binascii
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import unquote_to_bytes, urlsplit

from web_design import MAX_EMBEDDED_BYTES, image_signature, validate_graph, validate_svg
from web_design_media import apply_svg_silhouette, figma_shows, fit_svg, normalize_svg, picture_size, place_css_svg, redraw_picture, repeat_svg, svg_stretches, turn_svg, video_signature
import private_io
import runtime_limits


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write_asset(output, name, content):
    rel = Path('assets') / name
    asset_dir = private_io.resolve_within(output.parent, rel.parent, message='Canvas asset directory must stay inside the graph directory')
    asset_dir.mkdir(parents=True, exist_ok=True)
    file = private_io.resolve_within(output.parent, rel, message='Canvas asset must stay inside the graph directory')
    if file.exists():
        if not file.is_file() or sha(file.read_bytes()) != sha(content):
            raise ValueError('Canvas asset path already contains different bytes')
    else:
        private_io.write_private_new(file.resolve(), content)
    return rel.as_posix()


INLINE_TYPES = {'image/svg+xml': 'svg', 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp'}
REDRAWN = ('image/webp', 'image/avif', 'image/gif')


def inline_asset(url, output):
    """Bind a picture that the page carries in its own data: URL. There is nothing to fetch."""
    header, comma, payload = url.partition(',')
    mime = header[5:].split(';')[0].strip().lower()
    if not comma or len(payload) > 4 * runtime_limits.WEB_DESIGN['maxPreviewBytes']:
        return {'status': 'unavailable', 'reason': 'unsupported data URL'}
    content = unquote_to_bytes(payload)
    if header.lower().endswith(';base64'):
        try:
            content = base64.b64decode(b''.join(content.split()) + b'=' * (-len(b''.join(content.split())) % 4), validate=True)
        except binascii.Error:
            return {'status': 'unavailable', 'reason': 'unsupported data URL'}
    if mime != 'image/svg+xml':  # A browser goes by the bytes of any other picture, not by its type.
        mime = next((known for known in INLINE_TYPES if image_signature(content, known)), mime)
        if content[:4] == b'GIF8' or content[4:8] == b'ftyp':
            content, mime = redraw_picture(content) or (content, mime)
    if mime not in INLINE_TYPES or len(content) > runtime_limits.WEB_DESIGN['maxPreviewBytes']:
        return {'status': 'unavailable', 'reason': 'unsupported data URL'}
    digest = sha(content)
    return {'path': write_asset(output, f'inline-{digest}.{INLINE_TYPES[mime]}', content), 'sha256': digest, 'mimeType': mime}


def fit_pictures(nodes, output):
    """Make pictures smaller until the page fits into one import: at first to twice the size that the page shows, then further.

    What is still too much becomes a gap, the largest picture first. Returns the IDs of the screens with smaller pictures.
    """
    uses, sizes, fixed = {}, {}, set()
    for screen in nodes:
        for element in screen.get('elements', []) if screen['type'] == 'screen' else []:
            for key in ('asset', 'fallbackAsset'):
                if asset := element.get(key):
                    sizes[asset['sha256']] = (output.parent / asset['path']).stat().st_size
                    uses.setdefault(asset['sha256'], []).append((screen['id'], element))
                    if element['kind'] != 'image' or 'tileScale' in element:
                        fixed.add(asset['sha256'])
    total, changed = sum(sizes.values()), set()
    for ratio in (2, 1, .5):
        for digest in sorted(uses.keys() - fixed, key=sizes.get, reverse=True):
            if total <= MAX_EMBEDDED_BYTES:
                return changed
            asset = uses[digest][0][1]['asset']
            content = (output.parent / asset['path']).read_bytes()
            width, height = picture_size(content) or (0, 0)
            if not width:
                continue
            share = max(max(element['box']['width'] / width, element['box']['height'] / height) for _, element in uses[digest]) * ratio
            smaller = redraw_picture(content, max(1, width * share), max(1, height * share))
            if not smaller or len(smaller[0]) >= sizes[digest]:
                continue
            total += len(smaller[0]) - sizes[digest]
            sizes[digest] = len(smaller[0])
            name = sha(smaller[0])
            path = write_asset(output, f'picture-{name}.{INLINE_TYPES[smaller[1]]}', smaller[0])
            for screen_id, element in uses[digest]:
                element['asset'] = {'path': path, 'sha256': name, 'mimeType': smaller[1]}
                changed.add(screen_id)
    for digest in sorted(uses, key=sizes.get, reverse=True):
        if total <= MAX_EMBEDDED_BYTES:
            break
        total -= sizes[digest]
        for _, element in uses[digest]:
            marker = gap(element, 'all pictures together are too large for one import')
            element.clear()
            element.update(marker)
    return changed


def fit_figma_limits(capture):
    """Cut frames that reach past the Figma limits far outside the screen, and leave out other layers that do.

    A page can hold a decoration that is a million pixels wide while an animation runs. The screen clips it, so the cut
    does not show. Returns the cut frames and the layers left out, each with its ID and measurements.
    """
    screen, limits = capture['screen'], runtime_limits.WEB_DESIGN
    size, far = limits['maxDimension'], limits['maxAbsPosition']
    cut, left_out, dropped = [], [], set()

    def excess(box):
        values = [box.get(key) for key in ('x', 'y', 'width', 'height')] if isinstance(box, dict) else [None]
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
            return False  # The validation refuses it.
        return max(abs(values[0]), abs(values[1])) > far or max(values[2:]) > size

    def note(rows, item):
        box = item['box']
        rows.append({'elementId': item['id'], 'reason':
                     f"larger than Figma allows: {box['width']:.0f}x{box['height']:.0f} px at {box['x']:.0f}, {box['y']:.0f}; "
                     f"the limit is {size} px and position {far}"[:160]})

    for item in screen['elements']:
        if not excess(item.get('box')):
            continue
        if item.get('kind') != 'frame':
            note(left_out, item)
            dropped.add(item['id'])
            continue
        note(cut, item)
        box = item['box'] = dict(item['box'])
        for start, length, extent in (('x', 'width', screen['layout']['width']), ('y', 'height', screen['layout']['height'])):
            if abs(box[start]) <= far and box[length] <= size:
                continue
            # Edges, borders and corners near the screen stay where they are.
            margin = max(0, min(4096, (size - extent) / 2))
            low, high = (min(max(edge, -margin), extent + margin) for edge in (box[start], box[start] + box[length]))
            box[start], box[length] = low, max(1, high - low)
    before = [0]
    for item in screen['elements']:
        before.append(before[-1] + (item['id'] in dropped))
    screen['elements'] = [item for item in screen['elements'] if item['id'] not in dropped]
    for kind in ('images', 'canvases'):
        kept = []
        for item in capture.get(kind, []):
            if excess(item.get('box')):
                note(left_out, item)
                continue
            if type(item.get('position')) is int and 0 <= item['position'] < len(before):
                item['position'] -= before[item['position']]
            kept.append(item)
        if kind in capture:
            capture[kind] = kept
    leave_out(capture, left_out)
    return cut, left_out


def turn_image(box, turn):
    """The turn of a picture around its own center, and its box before the turn."""
    a, b, c, d, e, f = turn['matrix']
    ox, oy = turn['pivot']
    x, y = box['x'] + box['width'] / 2 - ox, box['y'] + box['height'] / 2 - oy
    return [round(value, 6) for value in (a, b, c, d)], {
        **box, 'x': round(a * x + c * y + e + ox - box['width'] / 2, 2), 'y': round(b * x + d * y + f + oy - box['height'] / 2, 2)}


def figma_picture(asset, content, output):
    """The file to import for a picture. Figma takes no WebP, no AVIF and no side above 4096 px, so such a picture is drawn anew."""
    if asset['mimeType'] in ('image/png', 'image/jpeg') and image_signature(content, asset['mimeType']) and figma_shows(content):
        return {key: asset[key] for key in ('path', 'sha256', 'mimeType')}
    drawn = redraw_picture(content) if asset['mimeType'] in REDRAWN or image_signature(content, asset['mimeType']) else None
    if not drawn:
        return None
    digest = sha(drawn[0])
    return {'path': write_asset(output, f'picture-{digest}.{INLINE_TYPES[drawn[1]]}', drawn[0]), 'sha256': digest, 'mimeType': drawn[1]}


def leave_out(capture, rows):
    """Record layers that the graph does not hold, so the import names them."""
    coverage = capture.get('coverage')
    if not rows or not isinstance(coverage, dict):
        return
    coverage['omissions'] = [*coverage.get('omissions', []), *rows][:64]
    coverage['reasons'] = sorted({*coverage['reasons'], 'unsupported content omitted'})
    coverage['complete'] = False
    if (coverage.get('lastText') or {}).get('elementId') in {row['elementId'] for row in rows}:
        coverage['lastText'] = None


def gap(item, reason):
    """The marker that the import puts in the place of something it cannot bring over."""
    return {'id': item['id'], 'kind': 'annotation', 'path': item['path'], 'box': item['box'], 'label': reason[:160]}


def drop_refused_vectors(capture):
    """One SVG that the graph rules refuse must not stop the whole page."""
    rows, elements = [], capture['screen']['elements']
    for index, item in enumerate(elements):
        if item.get('kind') == 'vector':
            try:
                validate_svg(item.get('svg'))
            except (ValueError, TypeError) as error:
                rows.append({'elementId': item['id'], 'reason': f'SVG refused: {error}'[:160]})
                elements[index] = gap(item, rows[-1]['reason'])
    leave_out(capture, rows)
    return rows


def bind_screens(captures, graph_id, title, output, asset_index=None, *, responsive=False, auto_layout_grids=False, component_library_section=False):
    output = Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise ValueError('Choose a new graph output; keep the original observation.')
    bindings = {}
    if asset_index is not None:
        data = json.loads(Path(asset_index).read_bytes())
        records = data.get('assets', []) if isinstance(data, dict) else data
        if not isinstance(records, list):
            raise ValueError('Media index must contain an assets list')
        for asset in records:
            uri = (asset['origin'], asset['requestTarget'])
            if uri in bindings:
                raise ValueError('Ambiguous image binding')
            target = urlsplit(asset['requestTarget'])
            if asset.get('status') == 'unavailable':
                bindings[uri] = asset
                continue
            if target.scheme or target.netloc:
                if target.scheme not in ('http', 'https') or not target.netloc or target.username or target.password:
                    raise ValueError('External media request must be an absolute HTTP(S) URL without credentials')
                if asset.get('fetchUrl') != asset['requestTarget'] or asset.get('fetchStatus') != 200:
                    raise ValueError('External media must pin the exact successful request URL without redirects')
            bindings[uri] = asset
    nodes, edges, merged_tokens, changed = [], [], {}, []
    for path in captures:
        raw = Path(path).read_bytes()
        capture = json.loads(raw)
        if isinstance(capture.get('web_tokens'), dict):
            for tok_name, tok_spec in capture['web_tokens'].items():
                if len(merged_tokens) >= 256 and tok_name not in merged_tokens:
                    break
                if isinstance(tok_name, str) and isinstance(tok_spec, dict) and tok_name not in merged_tokens:
                    merged_tokens[tok_name] = tok_spec
        screen = capture['screen']
        screen_id = screen['id']
        canvases = capture.get('canvases', [])
        if not isinstance(canvases, list):
            raise ValueError('Canvas observations must be a list')
        if any(not isinstance(e.get('path'), list) for e in [*screen['elements'], *capture['images'], *canvases]):
            raise ValueError('Capture did not retain ancestor paths; remeasure this screen.')
        if any(node['id'] == screen_id for node in nodes):
            raise ValueError('Duplicate captured screen ID')
        cut, left_out = fit_figma_limits(capture)
        left_out += drop_refused_vectors(capture)
        canvases = capture.get('canvases', [])
        changed += [{'screen': screen_id, 'action': action, **row} for action, rows in (('cut', cut), ('left out', left_out)) for row in rows]
        # The paint list keeps DOM order, including images at the same index.
        omissions = Counter()
        bound_media = []
        canvas_observations = []
        limitations = list(capture.get('limitations', []))
        limitations += [f"{row['elementId']} cut outside the screen: {row['reason']}" for row in cut]
        # Insert from the back. An insert at a shared index lands before the earlier one, so ties go last-painted first.
        media_candidates = [item for _, item in sorted(
            enumerate([*capture['images'], *canvases]),
            key=lambda pair: (pair[1].get('position', -1), pair[1].get('paintOrder', pair[0])), reverse=True)]
        drawn_once = 'repeated CSS background drawn once'

        def leave_gap(item, reason):
            omissions[reason] += 1
            # A tracking pixel needs no marker.
            if min(item['box']['width'], item['box']['height']) >= 4:
                screen['elements'].insert(item['position'], gap(item, reason))

        for item in media_candidates:
            if 'canvas' in item:
                canvas = item.get('canvas')
                if not isinstance(canvas, dict) or canvas.get('status') != 'captured':
                    reason = canvas.get('reason', 'canvas pixels unavailable') if isinstance(canvas, dict) else 'canvas pixels unavailable'
                    leave_gap(item, {'svg': 'SVG has no vector form: ', 'canvas': 'canvas pixels unavailable: '}.get(item.get('sourceRole', 'canvas'), '') + reason)
                    canvas_observations.append({'id': item.get('id'), 'status': 'unavailable', 'reason': reason})
                    continue
                data_url = canvas.get('dataUrl')
                prefix = 'data:image/png;base64,'
                if not isinstance(data_url, str) or not data_url.startswith(prefix):
                    raise ValueError('Captured canvas must contain a PNG data URL')
                if len(data_url) - len(prefix) > 4 * ((8_000_000 + 2) // 3):
                    raise ValueError('Encoded canvas PNG exceeds the 8 MB limit')
                try:
                    content = base64.b64decode(data_url[len(prefix):], validate=True)
                except (ValueError, binascii.Error) as error:
                    raise ValueError('Captured canvas PNG base64 is invalid') from error
                if len(content) > runtime_limits.WEB_DESIGN['maxPreviewBytes'] or not image_signature(content, 'image/png'):
                    raise ValueError('Captured canvas PNG is invalid or exceeds 8 MB')
                digest = sha(content)
                rel = write_asset(output, f'canvas-{digest}.png', content)
                layer = {k: item[k] for k in ('id', 'box', 'paint', 'path')}
                layer.update(kind='image', objectFit=item.get('objectFit', 'contain'), sourceRole=item.get('sourceRole', 'canvas'),
                             sourceDimensions={'width': canvas.get('width'), 'height': canvas.get('height')},
                             sourcePixelRatio={'x': canvas.get('pixelRatioX'), 'y': canvas.get('pixelRatioY')},
                             asset={'path': rel, 'sha256': digest, 'mimeType': 'image/png'})
                if canvas.get('originalDimensions'):
                    layer['originalCanvasDimensions'] = canvas['originalDimensions']
                screen['elements'].insert(item['position'], layer)
                canvas_observations.append({'id': item.get('id'), 'status': 'captured', 'captureMode': canvas.get('captureMode'),
                    'dimensions': {'width': canvas.get('width'), 'height': canvas.get('height')},
                    'devicePixelRatio': canvas.get('devicePixelRatio'), 'pixelRatioX': canvas.get('pixelRatioX'),
                    'pixelRatioY': canvas.get('pixelRatioY'), 'sha256': digest,
                    **({'originalDimensions': canvas['originalDimensions']} if canvas.get('originalDimensions') else {}),
                    **({'screenshotExtent': canvas['screenshotExtent'], 'screenshotCrop': canvas['screenshotCrop']}
                       if canvas.get('screenshotExtent') and canvas.get('screenshotCrop') else {}),
                    **({'screenshotSha256': canvas['screenshotSha256']} if canvas.get('screenshotSha256') else {})})
                continue
            request_target = item['requestTarget']
            bound_fallback = None
            if not request_target:
                if item.get('mediaKind') == 'video-poster':
                    omissions['video poster absent; generated frame fallback is used'] += 1
                else:
                    leave_gap(item, 'media request unavailable')
                continue
            key = capture['origin'], request_target
            inline = request_target.startswith('data:')
            asset = inline_asset(request_target, output) if inline else bindings.get(key)
            if asset is None:
                target = urlsplit(request_target)
                origin = urlsplit(capture['origin'])
                if (target.scheme, target.netloc) == (origin.scheme, origin.netloc) and target.path.startswith('/') and not target.fragment:
                    asset = bindings.get((capture['origin'], target.path + (('?' + target.query) if target.query else '')))
            if not asset:
                leave_gap(item, 'unbound external media' if urlsplit(request_target).scheme and urlsplit(request_target).netloc != urlsplit(capture['origin']).netloc else 'unbound local image')
                continue
            if asset.get('status') == 'unavailable':
                leave_gap(item, 'unavailable media: ' + asset.get('reason', 'fetch failed'))
                continue
            target = urlsplit(item['requestTarget'])
            origin = urlsplit(capture['origin'])
            external = bool(target.scheme or target.netloc) and (target.scheme, target.netloc) != (origin.scheme, origin.netloc)
            # The index check above has refused every external request that is not a plain HTTP(S) URL.
            if not inline and (target.fragment or not external and not target.path.startswith('/')):
                raise ValueError('Expected a root-relative or exact external media request without a fragment')
            file = private_io.resolve_within(output.parent, asset['path'], message='Image binding must stay inside the graph asset directory')
            content = file.read_bytes()
            if sha(content) != asset['sha256']:
                raise ValueError('Media content does not match declared SHA-256')
            if asset.get('sourcePath'):
                source_file = private_io.resolve_within(output.parent, asset['sourcePath'], message='Original media bytes must stay inside the graph asset directory')
                if not source_file.is_file() or sha(source_file.read_bytes()) != asset.get('sourceSha256'):
                    raise ValueError('Original media bytes do not match their source SHA-256')
            layer = {k: item[k] for k in ('id', 'box', 'paint', 'path')}
            layer['paint'] = dict(layer.get('paint') or {})
            if asset.get('mediaKind') == 'video':
                if not video_signature(content, asset['mimeType']):
                    leave_gap(item, 'unsupported video signature')
                    continue
                derived = asset.get('derivedAsset')
                if not isinstance(derived, dict) or derived.get('status') != 'available':
                    leave_gap(item, 'video derivative unavailable')
                    continue
                derived_file = private_io.resolve_within(output.parent, derived['path'], message='Video derivative must stay inside the graph asset directory')
                derived_bytes = derived_file.read_bytes()
                if derived['mimeType'] != 'video/mp4' or sha(derived_bytes) != derived['sha256'] or not video_signature(derived_bytes, derived['mimeType']):
                    raise ValueError('Video derivative does not match its pinned MP4 bytes')
                fallback = asset.get('fallbackAsset')
                if not isinstance(fallback, dict) or fallback.get('status') != 'available':
                    leave_gap(item, 'video fallback unavailable')
                    continue
                poster_target = item.get('fallbackRequestTarget')
                if poster_target:
                    poster = bindings.get((capture['origin'], poster_target))
                    if not poster or poster.get('status') != 'available':
                        omissions['video poster unavailable; generated frame fallback used'] += 1
                    else:
                        poster_file = private_io.resolve_within(output.parent, poster['path'], message='Video fallback must stay inside the graph asset directory')
                        still = figma_picture(poster, poster_file.read_bytes(), output)
                        if still:
                            fallback = still
                        else:
                            omissions['unsupported video poster type; generated frame fallback used'] += 1
                fallback_file = private_io.resolve_within(output.parent, fallback['path'], message='Video fallback must stay inside the graph asset directory')
                fallback_bytes = fallback_file.read_bytes()
                if sha(fallback_bytes) != fallback['sha256'] or not image_signature(fallback_bytes, fallback['mimeType']):
                    raise ValueError('Video fallback does not match its pinned PNG bytes')
                layer.update(
                    kind='video',
                    asset={k: derived[k] for k in ('path', 'sha256', 'mimeType')},
                    fallbackAsset={k: fallback[k] for k in ('path', 'sha256', 'mimeType')},
                )
                bound_fallback = fallback
            elif asset['mimeType'] == 'image/svg+xml':
                try:
                    svg = normalize_svg(content)
                    original = private_io.resolve_within(output.parent, asset['sourcePath'], message='Original media bytes must stay inside the graph asset directory').read_bytes() if asset.get('sourcePath') else content
                    if re.search(rb'<(?:\w+:)?filter\b|\bfilter\s*[:=]', original) and 'filter inside an SVG' not in limitations:
                        limitations.append('filter inside an SVG')
                    if b'mix-blend-mode' in original and 'blend mode inside an SVG' not in limitations:
                        limitations.append('blend mode inside an SVG')
                    if item.get('mediaKind') == 'mask':
                        # Only the shape of a mask counts, so its own color becomes the page's color.
                        svg = svg.replace('"currentColor"', '"#000000"')
                    silhouette = layer['paint'].get('svgSilhouetteColor')
                    if layer['paint'].get('cssFilter') and silhouette:
                        filtered = apply_svg_silhouette(svg, silhouette)
                        if filtered is None:
                            layer['paint'].pop('svgSilhouetteColor', None)
                            message = 'unsupported CSS filter on SVG paint'
                            if message not in limitations:
                                limitations.append(message)
                        else:
                            svg = filtered
                    elif layer['paint'].get('cssFilter'):
                        if 'unsupported CSS filter chain' not in limitations:
                            limitations.append('unsupported CSS filter chain')
                    if item.get('cssPlacement'):
                        layer['box'] = place_css_svg(svg, item['box'], item['cssPlacement']) or item['box']
                    repeat = item.get('repeat')
                    if repeat and repeat.get('tile'):
                        layer['box'] = repeat['tile']
                    stretch = svg_stretches(original, item.get('objectFit') == 'contain' or item.get('svgFit') == 'cover')
                    svg = fit_svg(svg, layer['box'], 'stretch' if stretch else item.get('svgFit', 'contain'))
                    if repeat:
                        copies = repeat_svg(svg, layer['box'], repeat)
                        if copies and (copies[1] == layer['box'] or not item.get('turn')):
                            svg, layer['box'] = copies
                        elif drawn_once not in limitations:
                            limitations.append(drawn_once)
                    if item.get('turn'):
                        svg, layer['box'] = turn_svg(svg, layer['box'], item['turn'])
                    svg = validate_svg(svg)
                except (UnicodeDecodeError, ValueError):
                    leave_gap(item, 'unsupported SVG media')
                    continue
                layer.update(kind='vector', svg=svg)
            elif item.get('mediaKind') == 'mask':
                leave_gap(item, 'CSS mask picture is not an SVG')
                continue
            elif (drawn := figma_picture(asset, content, output)):
                if layer['paint'].get('cssFilter'):
                    layer['paint'].pop('svgSilhouetteColor', None)
                    message = 'unsupported CSS filter on raster media'
                    if message not in limitations:
                        limitations.append(message)
                if item.get('turn'):
                    layer['turn'], layer['box'] = turn_image(item['box'], item['turn'])
                if item.get('repeat') and 'tileScale' not in item and drawn_once not in limitations:
                    limitations.append(drawn_once)
                layer.update(kind='image', objectFit=item.get('objectFit', 'cover'), **({'tileScale': item['tileScale']} if 'tileScale' in item else {}),
                             asset=drawn)
            else:
                leave_gap(item, 'unsupported media type or signature')
                continue
            if not inline and (target.scheme or target.netloc):
                pin = {'requestTarget': item['requestTarget'], 'path': asset['path'],
                       'sha256': asset['sha256'], 'mimeType': asset['mimeType'],
                       'responseMimeType': asset.get('responseMimeType', asset['mimeType'])}
                if asset.get('mediaKind') == 'video':
                    pin['fallbackAsset'] = {k: bound_fallback[k] for k in ('path', 'sha256', 'mimeType')}
                    pin['sourceAsset'] = {k: asset[k] for k in ('path', 'sha256', 'mimeType')}
                    pin['asset'] = {k: asset['derivedAsset'][k] for k in ('path', 'sha256', 'mimeType')}
                    pin['encoding'] = asset['derivedAsset']['encoding']
                if asset.get('sourcePath'):
                    pin.update(sourcePath=asset['sourcePath'], sourceSha256=asset['sourceSha256'])
                bound_media.append(pin)
            screen['elements'].insert(item['position'], layer)
        if capture.get('coverage') is not None:
            screen['coverage'] = capture['coverage']
        evidence_id = 'OBS-' + screen_id
        nodes += [
            screen,
            {
                'id': evidence_id,
                'type': 'reference',
                'title': screen['title'] + ' browser observation',
                'status': 'observed',
                'detail': 'Browser measurement of rendered geometry, CSS and visible text.',
                'capture_sha256': sha(raw),
                'observed_at': capture['observedAt'],
                'origin': capture['origin'],
                'page_path': capture['pathname'],
                'extent': capture['extent'],
                'viewport': capture['viewport'],
                **({'coverage': capture['coverage']} if capture.get('coverage') is not None else {}),
                'limitations': limitations,
                'omitted_images': dict(omissions),
                'bound_media': bound_media,
                'canvas_observations': canvas_observations,
            },
        ]
        edges.append({'from': screen_id, 'to': evidence_id, 'type': 'sourced from'})
    smaller = fit_pictures(nodes, output)
    for screen_id in smaller:
        next(node for node in nodes if node['id'] == 'OBS-' + screen_id)['limitations'].append('pictures made smaller to fit into one import')
    graph = {'version': 1, 'id': graph_id, 'title': title, 'nodes': nodes, 'edges': edges}
    if merged_tokens:
        graph['web_tokens'] = merged_tokens
    if auto_layout_grids:
        graph['auto_layout_grids'] = True
    if component_library_section:
        graph['component_library_section'] = True
    if responsive:
        from web_route_graph import link_viewports
        link_viewports(graph)
    else:
        validate_graph(graph)
    private_io.write_private_new(output.parent.resolve(strict=True) / output.name, json.dumps(graph, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    return {'graph': str(output), 'sha256': sha(output.read_bytes()), 'screens': len(captures),
            **({'changed_layers': changed} if changed else {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path, action='append', required=True)
    parser.add_argument('--assets', type=Path)
    parser.add_argument('--id', required=True)
    parser.add_argument('--title', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--responsive', action='store_true', help='Link each route to its observed viewport screens.')
    parser.add_argument('--auto-layout-grids', action='store_true', help='Enable Auto Layout GRID inference flags on the source graph.')
    parser.add_argument('--component-library-section', action='store_true', help='Organize imported main components in a dedicated Figma section.')
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                bind_screens(
                    args.capture,
                    args.id,
                    args.title,
                    args.out,
                    args.assets,
                    responsive=args.responsive,
                    auto_layout_grids=args.auto_layout_grids,
                    component_library_section=args.component_library_section,
                ),
                ensure_ascii=False,
            )
        )
    except (ValueError, TypeError, KeyError, OSError) as error:
        parser.exit(2, f'web-design-source: {error}\n')


if __name__ == '__main__':
    main()
