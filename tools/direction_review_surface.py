"""Produce a portable, non-mutating review of candidate evidence. No browser is needed."""
from report_appearance import graphic, report_css
import base64
import hashlib
from html import escape
from io import BytesIO
if __package__:
    from .graph_document import decode_json
else:
    from graph_document import decode_json

import os
from pathlib import Path
import tempfile

from PIL import Image, ImageDraw
from annotation_contract import derive_notes
from design_foundations import derive_foundations
from workflow import State

REVIEW_SURFACE_VERSION = 2
REVIEW_LOCALES = Path(__file__).resolve().parents[1] / 'figma-bridge/locales/review.json'


def _read(record):
    path = Path(record['path'])
    if path.is_symlink() or not path.is_file():
        raise ValueError('Regular pinned review input required')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != record['sha256']:
        raise ValueError('Review input changed: ' + record['path'])
    return data


def _write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


_SHRUNK = {}


def _shrunk(card_id, preview, sizes, quality):
    """The embedded JPEG and the sheet thumbnail of one pinned preview. One review renders the same previews several times."""
    data = _read(preview['file'])
    key = (preview['file']['sha256'], preview['width'], preview['height'], *sizes['embed'], *sizes['sheet'], quality)
    if key not in _SHRUNK:
        with Image.open(BytesIO(data)) as src:
            if src.size != (preview['width'], preview['height']):
                raise ValueError('Review viewport size changed: ' + card_id)
            thumb = src.convert('RGB')
        thumb.thumbnail(tuple(sizes['embed']), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        thumb.save(buffer, 'JPEG', quality=quality, optimize=True)
        url = 'data:image/jpeg;base64,' + base64.b64encode(buffer.getvalue()).decode()
        thumb.thumbnail(tuple(sizes['sheet']), Image.Resampling.LANCZOS)
        if len(_SHRUNK) >= 32:
            _SHRUNK.clear()
        _SHRUNK[key] = url, thumb
    return _SHRUNK[key]


def _render(data, out):
    """Validate pinned inputs, then write the human-facing HTML and image together."""
    out = Path(out)
    state = State(data['workflow_state'])
    candidates = data['candidates']
    graphs = [decode_json(_read(candidate['product_graph'])) for candidate in candidates]
    version = data.get('review_surface_version', 1)
    if type(version) is not int or version not in (1, REVIEW_SURFACE_VERSION):
        raise ValueError('Unknown review surface rendering version')
    catalog = decode_json(REVIEW_LOCALES.read_bytes())
    languages = catalog['review.galleryV2.direct']
    locale = 'ko'
    if version == REVIEW_SURFACE_VERSION:
        declared = [graph.get('specification_locale') for graph in graphs]
        locales = {value if isinstance(value, str) and value in languages else 'ko' for value in declared}
        if len(locales) == 1:
            locale = next(iter(locales))

    def text(key):
        # Preserve the v1 Korean bytes for signed review replay.
        return escape(catalog['review.galleryV2.' + key][locale])

    layout = graphic('directionSheet')
    card_width = layout['cardWidth']
    sheet = Image.new('RGB', (card_width * len(candidates), layout['height']), layout['paper'])
    drawing = ImageDraw.Draw(sheet)
    cards = []
    for index, (card, graph) in enumerate(zip(candidates, graphs)):
        title = escape(card['id'] + ' · ' + card['title'])
        images = []
        for viewport in ('desktop', 'mobile'):
            preview = next(item for item in card['previews'] if item['viewport'] == viewport)
            url, thumb = _shrunk(card['id'], preview, layout[viewport], layout['thumbnailQuality'])
            images.append('<figure><figcaption>' + text(viewport) +
                          '</figcaption><img alt="' + title + '" src="' + url + '"></figure>')
            x = index * card_width + (card_width - thumb.width) // 2
            sheet.paste(thumb, (x, layout[viewport]['top']))
        drawing.text((index * card_width + layout['labelX'], layout['labelY']), card['id'], fill=layout['ink'], font_size=layout['labelSize'])
        notes = derive_notes(graph)
        foundations = derive_foundations(graph)
        note_rows = []
        for note in notes:
            meaning = [note[key] for key in ('purpose','journey','behavior','result','failure') if note.get(key)]
            note_rows.append('<li><b>' + escape(note['id']) + '</b> ' + escape(' '.join(meaning)) + '</li>')
        roles = ''.join('<tr><td>' + escape(str(role.get('token', ''))) + '</td><td>' +
                        escape(str(role.get('value', ''))) + '</td></tr>' for role in foundations['roles'])
        samples = ''.join('<li>' + escape(' · '.join(str(sample.get(key, '')) for key in ('label','action','state'))) +
                          '</li>' for sample in foundations['palette']['samples'])
        source = escape(os.path.relpath(card['source']['path'], out), quote=True)
        cards.append('<article><h2>' + title + '</h2><p>' + escape(card['composition']) + '</p>' +
                     '<div class="shots">' + ''.join(images) + '</div><p>' + escape(card['typography']) + '</p><p>' +
                     escape(card['interaction']) + '</p><details><summary>' + text('details') + '</summary><ul>' +
                     ''.join(note_rows) + '</ul><h3>' + text('components') + '</h3><ul>' + samples +
                     '</ul><h3>' + text('tokens') + '</h3><table><tbody>' + roles +
                     '</tbody></table><p>' + text('boundary') + '</p></details>' +
                     '<a href="' + source + '">' + text('source') + '</a></article>')
    mode = 'direct' if data.get('mode') == 'direct' else 'compare'
    heading = text(mode)
    instruction = text(mode + 'Instruction')
    html = '''<!doctype html><html lang="''' + locale + '''"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>''' + heading + '''</title>
<style>''' + report_css("directions") + '''</style>
<h1>''' + heading + '</h1><p>' + instruction + '''</p><p>''' + text('stage') + ''' <code>''' + escape(state.name) + '</code></p><main class="cards">' + ''.join(cards) + '</main></html>'
    comparison = BytesIO()
    sheet.save(comparison, 'JPEG', quality=layout['sheetQuality'], optimize=True)
    return html, comparison.getvalue()


def render_surface(data, out):
    """Recompute the HTML for a pinned draft revision without changing any files."""
    return _render(data, Path(out))[0]


def write_surface(data, out):
    out = Path(out)
    html, image = _render(data, out)
    _write(out/'direction-comparison.jpg', image)
    _write(out/'review.html', html.encode())
    return {'review_page': str(out/'review.html'), 'comparison_image': str(out/'direction-comparison.jpg')}
