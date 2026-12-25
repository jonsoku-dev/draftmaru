"""Candidate inspection, native Figma review admission, and container/grid geometry."""
import copy
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys

import color_values
from design_intent import requires_figma_first
if __package__:
    from .graph_document import clone_json
else:
    from graph_document import clone_json
import native_schema
import runtime_limits
import workflow
from workflow import Event, Guard, State


def _facade():
    mod = sys.modules.get('design_directions')
    if mod is not None:
        return mod
    main = sys.modules.get('__main__')
    if main is not None and getattr(main, '__file__', None):
        if Path(main.__file__).resolve().name == 'design_directions.py':
            return main
    import design_directions as mod
    return mod


class Source(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.tags, self.text, self.script, self.inside = [], [], [], None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.inside = tag
        else:
            self.tags.append(tag)

    def handle_endtag(self, tag):
        if tag == self.inside:
            self.inside = None

    def handle_data(self, text):
        if self.inside == 'script':
            self.script.append(text)
        elif self.inside is None:
            self.text.append(text)


_EDGES = {}


def _image(record):
    from PIL import Image, ImageFilter
    path = _facade().current(record)
    # One command validates the same pinned image many times; its bytes were just checked against the pin.
    if record['sha256'] not in _EDGES:
        with Image.open(path) as source:
            source.verify()
        with Image.open(path) as source:
            size = source.size
            image = source.convert('L').resize((64, 96)).filter(ImageFilter.FIND_EDGES)
        # Shape evidence, deliberately insensitive to a simple palette swap.
        pixels = list(image.tobytes())
        threshold = max(24, sorted(pixels)[int(len(pixels) * .85)])
        if len(_EDGES) >= 32:
            _EDGES.clear()
        _EDGES[record['sha256']] = size, tuple(value > threshold for value in pixels)
    size, edges = _EDGES[record['sha256']]
    return size, list(edges)


def _product_graph_errors(graph):
    """Schema errors the production bundle would raise for this exact graph, checked before a human selects it."""
    import sys
    scripts = str(Path(__file__).resolve().parents[1] / 'skills/draftmaru/scripts')
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import graph as product_graph
    errors, _ = product_graph.validate_graph(graph)
    return errors


def _layout_signature(html):
    properties = re.compile(r'\b(position|display|width|height|min-width|max-width|min-height|max-height|inset(?:-\w+)?|top|right|bottom|left|margin(?:-\w+)?|padding(?:-\w+)?|gap|row-gap|column-gap|grid(?:-\w+)?|flex(?:-\w+)?|align-items|align-content|align-self|justify-content|justify-items|justify-self|order|overflow(?:-\w+)?|transform|aspect-ratio)\s*:\s*([^;{}]+)', re.I)
    styles = '\n'.join(re.findall(r'<style\b[^>]*>(.*?)</style\s*>', html, re.I | re.S))
    return sorted((name.lower(), re.sub(r'\s+', ' ', value.strip().lower()))
                  for name, value in properties.findall(styles))


def _candidate(candidate, content):
    import annotation_contract
    import design_foundations
    html = _facade().current(candidate['source']).read_text()
    overlay = _facade().current(candidate['review']).read_text()
    graph = _facade().read(candidate['product_graph'])
    schema_errors = _product_graph_errors(graph)
    if schema_errors:
        raise ValueError('Candidate product graph would be rejected by production (design_bundle/design_graph); fix it before review: ' + '; '.join(schema_errors[:8]))
    notes = annotation_contract.derive_notes(graph)
    source_path, review_path = _facade().current(candidate['source']), _facade().current(candidate['review'])
    relative_source = os.path.relpath(source_path, review_path.parent) if source_path != review_path else ''
    for note in notes:
        note['target'] = relative_source + '#' + note['target_id']
    note_report = annotation_contract.validate_notes(notes, graph, stage='draft', source_html={relative_source: html}, review_html=overlay)
    if not note_report['passed']:
        raise ValueError('Draft semantic notes invalid: ' + json.dumps(note_report['errors'], ensure_ascii=False))
    foundation = design_foundations.derive_foundations(graph)
    foundation_report = design_foundations.validate_foundations(None, foundation, stage='plan')
    if not foundation_report['ok']:
        raise ValueError('Draft token/component palette proposal invalid: ' + json.dumps(foundation_report['failures'], ensure_ascii=False))
    foundation_review = design_foundations.validate_foundations_review(foundation, overlay)
    if not foundation_review['ok']:
        raise ValueError('Draft palette/token roles not visibly reviewed: ' + json.dumps(foundation_review['failures'], ensure_ascii=False))
    source = Source(html)
    visible = re.sub(r'\s+', ' ', ' '.join(source.text))
    for text in content.get('required_text', []):
        if re.sub(r'\s+', ' ', text) not in visible:
            raise ValueError('Candidate omits shared representative content: ' + text)
    if len(content.get('required_text', [])) < 2:
        raise ValueError('Shared representative content needs at least two actual text anchors')
    previews = candidate.get('previews', [])
    if {p.get('viewport') for p in previews} != {'mobile', 'desktop'}:
        raise ValueError('Actual mobile and desktop visible direction artifacts required')
    images = {}
    for preview in previews:
        size, edges = _image(preview['file'])
        if list(size) != [preview['width'], preview['height']]:
            raise ValueError('Direction raster viewport differs from actual artifact')
        if not (runtime_limits.EVIDENCE['mobileMinWidth'] <= size[0] <= runtime_limits.EVIDENCE['mobileMaxWidth'] if preview['viewport'] == 'mobile' else size[0] >= runtime_limits.EVIDENCE['desktopMinWidth']):
            raise ValueError('Invalid comparable direction viewport')
        images[preview['viewport']] = {'size': size, 'edges': edges, 'sha256': preview['file']['sha256']}
    script = re.sub(r'/\*.*?\*/|//[^\n]*', '', '\n'.join(source.script), flags=re.S)
    script = re.sub(r'([\"\']).*?\1', 'STRING', script, flags=re.S)
    signatures = {'structure': _facade().digest({'tags': source.tags, 'layout': _layout_signature(html)}), 'interaction': _facade().digest(re.findall(r'[A-Za-z_$][\w$]*|[{}()[\].;=+!?:<>]+', script))}
    expected = _facade().digest({key: candidate[key] for key in ('id', 'title', 'composition', 'typography', 'interaction', 'source', 'review', 'product_graph', 'previews')})
    if candidate.get('sha256') != expected:
        raise ValueError('Candidate definition/hash changed')
    return {'candidate': candidate, 'images': images, 'signatures': signatures, 'notes': notes,
            'note_report': note_report, 'foundations': foundation, 'foundation_report': foundation_report}


def _figma_scope(data):
    declared = data.get('review_destination')
    if declared not in ('local', 'figma'):
        raise ValueError('Explicit local/figma review destination required')
    graph_requires = any(_facade().read(c['product_graph']).get('requires_figma') or
        any(n.get('type') == 'figma' for n in _facade().read(c['product_graph']).get('nodes', [])) for c in data['candidates'])
    from review_destination import resolve
    return resolve(_facade().current(data['brief']).read_text(), explicit=declared, graph_requires=graph_requires) == 'figma'


def _app_review(data):
    if data.get('review_destination') != 'figma':
        return False
    brief = _facade().current(data['brief']).read_text()
    request = (data.get('direct_instruction') or {}).get('request_text', '')
    return requires_figma_first(brief) or requires_figma_first(request, context=brief)


def _native_review(manifest, data, readback_path=None):
    import figma_draft
    record = data.get('native_review', {})
    path = Path(readback_path) if readback_path else _facade().current(record.get('readback'))
    if record and record.get('packet_sha256') != _facade().review_packet_sha256(data):
        raise ValueError('Native draft review belongs to outdated direction/candidate bytes')
    options = {'require_complete_flow': True} if _app_review(data) else {}
    report = figma_draft.verify_native_review(Path(manifest), path, **options)
    if not report.get('passed'):
        raise ValueError('Actual native draft review evidence incomplete: ' + json.dumps(report.get('errors'), ensure_ascii=False))
    if not report.get('file_key') or not report.get('page_id'):
        raise ValueError('Actual native review file/page identity required')
    return report


def _no_assets(selected):
    data = _facade().validate_draft(selected['draft_path'])['data']
    graph = _facade().read(selected['product_graph'])
    brief = _facade().current(data['brief']).read_text()
    source = _facade().current(selected['candidate']['source']).read_text()
    declared = graph.get('asset_roles') or graph.get('production_assets') or graph.get('game_id')
    if declared or re.search(r'game|게임|ゲーム|\blogos?\b|\bicons?\b|로고|아이콘|캐릭터|키아트|key.art', brief, re.I) or re.search(r'<img\b|\.png|\.jpe?g', source, re.I):
        raise ValueError('Selected scope requires actual asset production; no-asset branch denied')
    return data, graph


def verify_asset_pack(selection_path, batch_path, receipts_path):
    from PIL import Image
    import design_review
    selected = _facade().require_selected(selection_path)
    batch_path, receipts_path = Path(batch_path).absolute(), Path(receipts_path).absolute()
    batch = json.loads(batch_path.read_text())
    _facade()._resolver(Guard.BATCH_CURRENT, {'selection': selection_path, 'batch_path': batch_path, 'batch': batch})
    receipts = json.loads(receipts_path.read_text())
    base = (receipts_path.parent / receipts.get('path_base', '.')).resolve()
    roles = {r['id'] for r in batch['roles']}
    assets = receipts.get('assets', [])
    if not assets or {a.get('role_id') for a in assets} != roles:
        raise ValueError('Actual returned files for every frozen role required before native/implementation')
    expected_pins = {key: selected[key] for key in ('selection_sha256', 'candidate_sha256', 'workflow_graph_sha256')}
    expected_pins['product_graph_sha256'] = selected['product_graph']['sha256']
    batch_sha = _facade().pin(batch_path)['sha256']
    sources = []
    for asset in assets:
        source = _facade().current(asset['source'], base)
        with Image.open(source) as image:
            image.verify()
        generation = asset.get('generation', {})
        event_path = _facade().current(generation['evidence'], base)
        event = json.loads(event_path.read_text())
        call, output = event.get('input', {}), event.get('output', {})
        if (asset.get('batch_id') != batch['batch_id'] or generation.get('tool') != 'image_gen.imagegen' or
            event.get('tool') != generation['tool'] or event.get('tool_call_id') != generation.get('tool_call_id') or
            call.get('batch_sha256') != batch_sha or asset['role_id'] not in call.get('role_ids', []) or
            any(call.get(key) != value for key, value in expected_pins.items())):
            raise ValueError('Returned generation is unbound to actual selected batch/role/tool identity')
        managed = Path(event.get('result', {}).get('generated_image_path', output.get('image_path', '')))
        if not managed.is_absolute() or not managed.resolve().is_relative_to(design_review.generated_artifact_root().resolve()) or managed.stem != generation['tool_call_id']:
            raise ValueError('Known original imagegen artifact identity required, not a self-asserted asset receipt')
        original = source.read_bytes()
        if not managed.is_file() or managed.read_bytes() != original or output.get('sha256') != asset['source']['sha256']:
            raise ValueError('Actual returned original bytes/hash differ')
        derivative = _facade().current(asset['derivative'], base).read_bytes()
        design_review.verify_derivative(original, derivative, asset['derivative'].get('operations', []))
        sources.append({'role_id': asset['role_id'], 'source': _facade().pin(source), 'generation': _facade().pin(event_path)})
    return {'selection': selected, 'batch': _facade().pin(batch_path), 'receipt': _facade().pin(receipts_path), 'sources': sources,
            'boundary': 'Actual local managed artifact/byte chain checked; platform execution authenticity remains separately observed.'}


def verify_native(selection_path, readback_path, contract_path):
    import annotation_contract
    import design_foundations
    import native_handoff
    selected = _facade().require_selected(selection_path)
    graph = _facade().read(selected['product_graph'])
    data = json.loads(Path(readback_path).read_text())
    expected = json.loads(Path(contract_path).read_text())
    declaration = expected.get('annotation_contract', {})
    if declaration.get('product_graph', graph) != graph:
        raise ValueError('Native semantic contract differs from selected immutable design graph')
    expected['mode'] = 'strict-creation'
    expected['annotation_contract'] = {'mode': 'strict-creation', 'product_graph': graph,
        'notes': declaration.get('notes', annotation_contract.derive_notes(graph))}
    planned = design_foundations.derive_foundations(graph)
    actual_contract = expected.get('design_foundations', planned)
    for field in ('roles',):
        project = lambda rows: [{k: row.get(k) for k in ('name', 'kind', 'token', 'alias', 'value')} for row in rows]
        if project(actual_contract.get(field, [])) != project(planned.get(field, [])):
            raise ValueError('Native foundation meaning differs from selected planned role contract')
    semantic = native_handoff.evaluate(data, expected, expected.get('page_id'))
    foundations = design_foundations.validate_foundations(data, actual_contract, stage='native')
    if not semantic['passed'] or not foundations['ok']:
        raise ValueError('Native semantic/usable palette/type-spacing-radius foundation evidence missing: ' +
                         json.dumps({'semantic': semantic.get('errors'), 'foundations': foundations.get('failures')}, ensure_ascii=False))
    return {'readback': _facade().pin(readback_path), 'contract': _facade().pin(contract_path), 'semantic': semantic, 'foundations': foundations}


def admit_native_draft(manifest_path):
    _facade().assert_workflow_sync()
    result = _facade().validate_draft(manifest_path, require_native_review=False)
    data = result['data']
    if not _facade()._figma_scope(data):
        raise ValueError('Native draft action requires explicitly requested native review destination')
    state = State(data['workflow_state'])
    if state == State.SELECTION_READY:
        stage = workflow.transition(state, Event.PREPARE_NATIVE_DRAFT,
            evidence={'draft': str(manifest_path)}, resolver=_facade()._resolver)
    elif state == State.NATIVE_REVIEW_PENDING:
        stage = state
    else:
        raise ValueError('Native draft preparation is not admitted from current graph phase')
    return {'state': stage.value, 'workflow_symbol': stage.name, 'workflow_graph_sha256': workflow.graph_hash(),
            'packet_sha256': _facade().review_packet_sha256(data), 'manifest': result['draft'], 'candidates': data['candidates'],
            'scope': 'exploratory-only', 'production_admitted': False, 'effect_status': 'admitted-not-executed'}


def verify_native_review(manifest_path, readback_path):
    _facade().assert_workflow_sync()
    manifest_path = Path(manifest_path).absolute()
    result = _facade().validate_draft(manifest_path, require_native_review=False)
    previous_draft_sha256 = result['draft']['sha256']
    data = result['data']
    if State(data['workflow_state']) != State.NATIVE_REVIEW_PENDING or not _facade()._figma_scope(data):
        raise ValueError('Only requested pending native review can admit actual readback')
    report = _facade()._native_review(manifest_path, data, readback_path)
    data['native_review'] = {'readback': _facade().pin(readback_path), 'packet_sha256': _facade().review_packet_sha256(data),
                             'report': report, 'evidence_boundary': 'Supplied actual native getter evidence; not automatic prototype playback or platform-origin authentication.'}
    stage = State.NATIVE_REVIEW_PENDING if data.get('mode') == 'direct' else workflow.transition(State.NATIVE_REVIEW_PENDING, Event.REQUEST_SELECTION,
        evidence={'draft': str(manifest_path), 'draft_data': data, 'native_readback': str(readback_path)}, resolver=_facade()._resolver)
    data.update(workflow_state=stage.value, workflow_symbol=stage.name)
    written = _facade()._write_surface(data, manifest_path.parent)
    data['review_surface'], data['comparison_image'] = _facade().pin(written['review_page']), _facade().pin(written['comparison_image'])
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    reviewed = _facade().review_draft(manifest_path, data['agent_review']['path'])
    reviewed.update(
        manifest_pin_updated=True,
        previous_draft_sha256=previous_draft_sha256,
        draft_sha256=reviewed.get('draft_sha256') or _facade().pin(manifest_path)['sha256'],
        workspace_note='Manifest pin updated by verify_native_review; pass --replace-expected when updating an existing workspace build task key.',
    )
    return reviewed


def normalize_layer_containers(fixture):
    """Validate a declared container tree without inventing groups or combinations."""
    if not isinstance(fixture, dict):
        raise ValueError('layer fixture required')
    layers = fixture.get('layers')
    containers = fixture.get('containers')
    if not isinstance(layers, list) or not isinstance(containers, list):
        raise ValueError('layers and containers are required')
    finite = color_values.is_finite_number
    layer_ids = []
    for layer in layers:
        if not isinstance(layer, dict) or not isinstance(layer.get('id'), str) or not layer['id'] or layer['id'] in layer_ids:
            raise ValueError('duplicate or invalid layer')
        layer_ids.append(layer['id'])
    layer_set = set(layer_ids)
    by_key = {}
    for item in containers:
        key = item.get('key') if isinstance(item, dict) else None
        if not isinstance(key, str) or not key or key in by_key or key in layer_set:
            raise ValueError('duplicate or invalid container key')
        kind = item.get('kind')
        if kind not in {'group', 'frame', 'auto-layout'}:
            raise ValueError(f'unsupported container: {key}')
        if 'scroll' in item and (not isinstance(item['scroll'], str) or item['scroll'] not in {'none', 'horizontal', 'vertical', 'both'} or
                                 kind != 'frame' or item.get('clip') is not True):
            raise ValueError(f'scroll requires a clipped frame and none/horizontal/vertical/both: {key}')
        if kind == 'group' and any(field in item for field in ('layout', 'fill', 'clip')):
            raise ValueError(f'group cannot own layout, fill, or clip: {key}')
        if kind == 'frame':
            box = item.get('box')
            if not isinstance(box, list) or len(box) != 4 or not all(finite(number) for number in box) or box[2] <= 0 or box[3] <= 0:
                raise ValueError(f'frame box required: {key}')
            if 'clip' in item and not isinstance(item['clip'], bool):
                raise ValueError(f'frame clip must be boolean: {key}')
        if kind == 'auto-layout':
            layout = item.get('layout')
            padding = layout.get('padding') if isinstance(layout, dict) else None
            direction = layout.get('direction') if isinstance(layout, dict) else None
            if (not isinstance(layout, dict) or direction not in {'VERTICAL', 'HORIZONTAL', 'GRID'} or
                    not isinstance(padding, list) or len(padding) != 4 or
                    not all(finite(value) and value >= 0 for value in padding) or
                    layout.get('width') not in {'fixed', 'hug', 'fill'} or layout.get('height') not in {'fixed', 'hug', 'fill'}):
                raise ValueError(f'auto-layout declaration required: {key}')
            gap = layout.get('gap', 0 if direction == 'GRID' else None)
            if not finite(gap) or gap < 0:
                raise ValueError(f'auto-layout declaration required: {key}')
            if direction == 'GRID':
                cols = layout.get('columns')
                if type(cols) is not int or cols < 1:
                    raise ValueError(f'auto-layout grid columns required: {key}')
                if 'rows' in layout and (type(layout['rows']) is not int or layout['rows'] < 1):
                    raise ValueError(f'auto-layout grid rows must be positive int: {key}')
                for gap_key in ('column_gap', 'row_gap'):
                    if gap_key in layout and (not finite(layout[gap_key]) or layout[gap_key] < 0):
                        raise ValueError(f'auto-layout declaration required: {key}')
            if 'wrap' in layout:
                if not isinstance(layout['wrap'], bool):
                    raise ValueError(f'auto-layout wrap must be boolean: {key}')
                if layout['wrap'] and direction != 'HORIZONTAL':
                    raise ValueError(f'auto-layout wrap requires HORIZONTAL direction: {key}')
            if 'counter_gap' in layout and (not finite(layout['counter_gap']) or layout['counter_gap'] < 0):
                raise ValueError(f'auto-layout counter_gap must be finite >= 0: {key}')
            for bound_key in ('min_width', 'max_width', 'min_height', 'max_height'):
                if bound_key in layout and (not finite(layout[bound_key]) or layout[bound_key] < 0):
                    raise ValueError(f'auto-layout {bound_key} must be finite >= 0: {key}')
            if 'min_width' in layout and 'max_width' in layout and layout['min_width'] > layout['max_width']:
                raise ValueError(f'auto-layout min_width exceeds max_width: {key}')
            if 'min_height' in layout and 'max_height' in layout and layout['min_height'] > layout['max_height']:
                raise ValueError(f'auto-layout min_height exceeds max_height: {key}')
        children = item.get('children')
        if not isinstance(children, list) or not children or not all(isinstance(child, str) and child for child in children) or len(children) != len(set(children)):
            raise ValueError(f'container children required: {key}')
        by_key[key] = item
    for item in containers:
        for child in item['children']:
            if child not in layer_set and child not in by_key:
                raise ValueError(f'missing target: {child}')
    owners = {}
    for item in containers:
        for child in item['children']:
            if child in owners:
                raise ValueError(f'duplicate parent: {child}')
            owners[child] = item['key']
            if child in by_key and by_key[child].get('parent') != item['key']:
                raise ValueError(f'parent mismatch: {child}')
    for item in containers:
        parent = item.get('parent', None)
        if parent is not None and (not isinstance(parent, str) or not parent):
            raise ValueError(f'invalid parent: {item["key"]}')
        if parent is not None and parent not in by_key:
            raise ValueError(f'missing parent: {item["key"]}')
        if item['kind'] == 'auto-layout' and any(item['layout'][axis] == 'fill' for axis in ('width', 'height')):
            if parent is None or by_key[parent]['kind'] != 'auto-layout':
                raise ValueError(f'fill requires a declared Auto Layout parent: {item["key"]}')
        seen = set()
        cursor = item['key']
        while cursor is not None:
            if cursor in seen:
                raise ValueError(f'cycle: {item["key"]}')
            seen.add(cursor)
            cursor = by_key[cursor].get('parent')
    ordered = []

    def walk(key):
        ordered.append(by_key[key])
        for child in by_key[key]['children']:
            if child in by_key:
                walk(child)

    for item in containers:
        if item.get('parent') is None:
            walk(item['key'])
    if len(ordered) != len(containers):
        raise ValueError('cycle or disconnected container')
    # Vocabulary-only fixtures have no geometry; actual packet targets always do.
    if all(all(finite(layer.get(field)) for field in ('x', 'y', 'w', 'h')) for layer in layers):
        boxes = {layer['id']: [layer[field] for field in ('x', 'y', 'w', 'h')] for layer in layers}

        def bounds(key):
            if key in boxes:
                return boxes[key]
            item = by_key[key]
            children = [bounds(child) for child in item['children']]
            x, y = min(box[0] for box in children), min(box[1] for box in children)
            right, bottom = max(box[0] + box[2] for box in children), max(box[1] + box[3] for box in children)
            if item['kind'] == 'frame':
                x, y, width, height = item['box']
                parent = item.get('parent')
                while parent is not None:
                    ancestor = by_key[parent]
                    if ancestor['kind'] == 'frame':
                        x += ancestor['box'][0]
                        y += ancestor['box'][1]
                    parent = ancestor.get('parent')
                right, bottom = x + width, y + height
            elif item['kind'] == 'auto-layout':
                layout = item['layout']
                direction = layout['direction']
                if direction == 'GRID':
                    cols = layout['columns']
                    col_gap = layout.get('column_gap', layout.get('gap', 0))
                    row_gap = layout.get('row_gap', layout.get('gap', 0))
                    num_rows = (len(children) + cols - 1) // cols
                    col_widths = [max((children[r * cols + c][2] for r in range(num_rows) if r * cols + c < len(children)), default=0) for c in range(cols)]
                    row_heights = [max(children[r * cols + c][3] for c in range(cols) if r * cols + c < len(children)) for r in range(num_rows)]
                    col_x = [x]
                    for c in range(1, cols):
                        col_x.append(col_x[c - 1] + col_widths[c - 1] + col_gap)
                    row_y = [y]
                    for r in range(1, num_rows):
                        row_y.append(row_y[r - 1] + row_heights[r - 1] + row_gap)
                    for idx, box in enumerate(children):
                        r, c = divmod(idx, cols)
                        if abs(box[0] - col_x[c]) > .5 or abs(box[1] - row_y[r]) > .5:
                            raise ValueError(f'declared flow contradicts pinned geometry: {key}')
                elif layout.get('wrap'):
                    row_y, row_x, row_max_h = y, x, 0
                    counter_gap = layout.get('counter_gap', layout['gap'])
                    for box in children:
                        if abs(box[1] - row_y) <= .5 and abs(box[0] - row_x) <= .5:
                            row_x += box[2] + layout['gap']
                            row_max_h = max(row_max_h, box[3])
                        elif row_max_h > 0 and abs(box[0] - x) <= .5 and abs(box[1] - (row_y + row_max_h + counter_gap)) <= .5:
                            row_y = box[1]
                            row_x = x + box[2] + layout['gap']
                            row_max_h = box[3]
                        else:
                            raise ValueError(f'declared flow contradicts pinned geometry: {key}')
                else:
                    vertical = direction == 'VERTICAL'
                    cursor = y if vertical else x
                    for box in children:
                        if abs(box[1 if vertical else 0] - cursor) > .5 or abs(box[0 if vertical else 1] - (x if vertical else y)) > .5:
                            raise ValueError(f'declared flow contradicts pinned geometry: {key}')
                        cursor += box[3 if vertical else 2] + layout['gap']
                top, right_pad, bottom_pad, left = layout['padding']
                x -= left
                y -= top
                right += right_pad
                bottom += bottom_pad
            boxes[key] = [x, y, right - x, bottom - y]
            return boxes[key]

        for item in ordered:
            bounds(item['key'])
    result = clone_json(fixture)
    result['containers'] = [clone_json(by_key[item['key']]) for item in ordered]
    return result


_finite_number = color_values.is_finite_number


def default_layout_grids(width):
    """Return canonical responsive column + 8px spatial grids for a screen width."""
    return native_schema.default_layout_grids(width)


def normalize_layout_grids(raw_grids, width=None):
    """Normalize and validate screen layout_grids definitions."""
    return native_schema.normalize_layout_grids(raw_grids, width=width)


def solve_container_geometry(fixture):
    """Auto-solve child (x, y) coordinates for containers declaring origin or auto_solve."""
    containers = fixture.get('containers') if isinstance(fixture, dict) else None
    if not isinstance(containers, list) or not containers:
        return fixture
    if not any(isinstance(c, dict) and ('origin' in c or (isinstance(c.get('layout'), dict) and c['layout'].get('auto_solve'))) for c in containers):
        return fixture
    result = copy.deepcopy(fixture)
    containers = result['containers']

    layers = result.get('layers') or []
    by_layer = {row['id']: row for row in layers if isinstance(row, dict) and isinstance(row.get('id'), str)}
    by_container = {c['key']: c for c in containers if isinstance(c, dict) and isinstance(c.get('key'), str)}

    order, visited, visiting = [], set(), set()

    def visit(key):
        if key in visited or key in visiting or key not in by_container:
            return
        visiting.add(key)
        for child_id in by_container[key].get('children') or ():
            if child_id in by_container:
                visit(child_id)
        visiting.remove(key)
        visited.add(key)
        order.append(by_container[key])

    for container in containers:
        if isinstance(container, dict) and isinstance(container.get('key'), str):
            visit(container['key'])

    box_cache = {}
    pending_shift = {}

    def valid_frame(container):
        box = container.get('box')
        return container.get('kind') == 'frame' and isinstance(box, list) and len(box) == 4 and all(_finite_number(v) for v in box)

    def frame_box(container):
        # The box of a frame is relative to the frames around it; all other geometry is absolute.
        x, y, width, height = container['box']
        seen, parent = {container['key']}, by_container.get(container.get('parent'))
        while parent and parent['key'] not in seen:
            seen.add(parent['key'])
            if valid_frame(parent):
                x, y = x + parent['box'][0], y + parent['box'][1]
            parent = by_container.get(parent.get('parent'))
        return [x, y, width, height]

    def item_box(item_id, _seen=None):
        cached = box_cache.get(item_id)
        if cached is not None:
            return cached
        if item_id in by_layer:
            row = by_layer[item_id]
            if all(_finite_number(row.get(k)) for k in ('x', 'y', 'w', 'h')):
                computed = [row['x'], row['y'], row['w'], row['h']]
                box_cache[item_id] = computed
                return computed
            return None
        container = by_container.get(item_id)
        if not container:
            return None
        box = container.get('box')
        has_valid_box = isinstance(box, list) and len(box) == 4 and all(_finite_number(v) for v in box)
        if valid_frame(container):
            computed = frame_box(container)
            box_cache[item_id] = computed
            return computed
        if _seen is None:
            _seen = {item_id}
        elif item_id in _seen:
            return None
        else:
            _seen.add(item_id)
        try:
            child_boxes = [b for cid in container.get('children') or () if (b := item_box(cid, _seen)) is not None]
        finally:
            _seen.remove(item_id)
        if not child_boxes:
            if has_valid_box:
                computed = list(box)
                box_cache[item_id] = computed
                return computed
            return None
        x0 = min(b[0] for b in child_boxes)
        y0 = min(b[1] for b in child_boxes)
        x1 = max(b[0] + b[2] for b in child_boxes)
        y1 = max(b[1] + b[3] for b in child_boxes)
        if container.get('kind') == 'auto-layout' and isinstance(container.get('layout'), dict):
            pad = container['layout'].get('padding')
            if isinstance(pad, list) and len(pad) == 4 and all(_finite_number(v) for v in pad):
                x0 -= pad[3]
                y0 -= pad[0]
                x1 += pad[1]
                y1 += pad[2]
        computed = [x0, y0, x1 - x0, y1 - y0]
        box_cache[item_id] = computed
        return computed

    def queue_shift(item_id, dx, dy):
        if dx == 0 and dy == 0:
            return
        prev = pending_shift.get(item_id)
        if prev is None:
            pending_shift[item_id] = [dx, dy]
        else:
            prev[0] += dx
            prev[1] += dy
        cached = box_cache.get(item_id)
        if cached is not None:
            cached[0] += dx
            cached[1] += dy

    def place_child(child_id, new_x, new_y):
        if child_id in by_layer:
            row = by_layer[child_id]
            row['x'] = new_x
            row['y'] = new_y
            cached = box_cache.get(child_id)
            if cached is not None:
                cached[0] = new_x
                cached[1] = new_y
            return
        box = item_box(child_id)
        if box is not None:
            queue_shift(child_id, new_x - box[0], new_y - box[1])

    for container in order:
        key = container.get('key', '')
        layout = container.get('layout') if isinstance(container.get('layout'), dict) else None
        has_origin = 'origin' in container
        has_auto = bool(layout and layout.get('auto_solve'))
        if not has_origin and not has_auto:
            continue
        if has_origin:
            origin = container['origin']
            if not isinstance(origin, list) or len(origin) != 2 or not all(_finite_number(v) for v in origin):
                raise ValueError(f'valid origin [x, y] required: {key}')
            ox, oy = origin[0], origin[1]
        elif isinstance(container.get('box'), list) and len(container['box']) == 4 and all(_finite_number(v) for v in container['box']):
            ox, oy = container['box'][0], container['box'][1]
        else:
            existing = item_box(key)
            ox, oy = (existing[0], existing[1]) if existing else (0, 0)

        children_ids = list(container.get('children') or ())
        sized = []
        missing_child = False
        for cid in children_ids:
            box = item_box(cid)
            if box is None:
                missing_child = True
                break
            sized.append((cid, box[2], box[3]))
        if missing_child or not sized:
            continue

        if container.get('kind') == 'auto-layout' and layout is not None:
            pad = layout.get('padding') if isinstance(layout.get('padding'), list) and len(layout.get('padding')) == 4 else [0, 0, 0, 0]
            if not all(_finite_number(v) and v >= 0 for v in pad):
                continue
            top, right_pad, _bottom_pad, left = pad
            direction = layout.get('direction')
            gap = layout.get('gap', 0)
            if not _finite_number(gap) or gap < 0:
                continue
            inner_x, inner_y = ox + left, oy + top
            if direction == 'VERTICAL':
                cy = inner_y
                for cid, _cw, ch in sized:
                    place_child(cid, inner_x, cy)
                    cy += ch + gap
                box_cache.pop(key, None)
            elif direction == 'HORIZONTAL' and layout.get('wrap'):
                max_inner_w = None
                if _finite_number(layout.get('max_width')):
                    max_inner_w = layout['max_width'] - left - right_pad
                elif isinstance(container.get('box'), list) and len(container['box']) == 4 and _finite_number(container['box'][2]):
                    max_inner_w = container['box'][2] - left - right_pad
                counter_gap = layout.get('counter_gap', gap)
                if not _finite_number(counter_gap) or counter_gap < 0:
                    continue
                cx, cy, row_h, col_in_row = inner_x, inner_y, 0, 0
                for cid, cw, ch in sized:
                    if col_in_row > 0 and max_inner_w is not None and (cx - inner_x) + cw > max_inner_w + 0.5:
                        cy += row_h + counter_gap
                        cx = inner_x
                        row_h = 0
                        col_in_row = 0
                    place_child(cid, cx, cy)
                    cx += cw + gap
                    row_h = max(row_h, ch)
                    col_in_row += 1
                box_cache.pop(key, None)
            elif direction == 'HORIZONTAL':
                cx = inner_x
                for cid, cw, _ch in sized:
                    place_child(cid, cx, inner_y)
                    cx += cw + gap
                box_cache.pop(key, None)
            elif direction == 'GRID':
                cols = layout.get('columns')
                if type(cols) is not int or cols < 1:
                    continue
                col_gap = layout.get('column_gap', gap)
                row_gap = layout.get('row_gap', gap)
                if not _finite_number(col_gap) or col_gap < 0 or not _finite_number(row_gap) or row_gap < 0:
                    continue
                num_rows = (len(sized) + cols - 1) // cols
                col_widths = [max((sized[r * cols + c][1] for r in range(num_rows) if r * cols + c < len(sized)), default=0) for c in range(cols)]
                row_heights = [max(sized[r * cols + c][2] for c in range(cols) if r * cols + c < len(sized)) for r in range(num_rows)]
                col_x = [inner_x]
                for c in range(1, cols):
                    col_x.append(col_x[c - 1] + col_widths[c - 1] + col_gap)
                row_y = [inner_y]
                for r in range(1, num_rows):
                    row_y.append(row_y[r - 1] + row_heights[r - 1] + row_gap)
                for idx, (cid, _cw, _ch) in enumerate(sized):
                    r, c = divmod(idx, cols)
                    place_child(cid, col_x[c], row_y[r])
                box_cache.pop(key, None)
        elif container.get('kind') in ('frame', 'group') and has_origin:
            # Measure first, so that the containers around this one move with it and add no second shift.
            measured = item_box(key)
            existing = container['box'] if valid_frame(container) else measured
            if existing is not None:
                # The loop below adds this shift again.
                container['origin'] = [existing[0], existing[1]]
                queue_shift(key, ox - existing[0], oy - existing[1])

    frame_shift = {}
    for container in reversed(order):
        key = container.get('key', '')
        dx, dy = pending_shift.get(key, (0, 0))
        outer_dx, outer_dy = frame_shift.get(key, (0, 0))
        is_frame = container.get('kind') == 'frame'
        own_dx, own_dy = (dx - outer_dx, dy - outer_dy) if is_frame else (dx, dy)
        for field, length in (('origin', 2), ('box', 4)):
            value = container.get(field)
            if isinstance(value, list) and len(value) == length and all(_finite_number(v) for v in value):
                container[field] = [value[0] + own_dx, value[1] + own_dy, *value[2:]]
        for child_id in container.get('children') or ():
            if child_id in by_container:
                frame_shift[child_id] = (dx, dy) if is_frame else (outer_dx, outer_dy)
            if child_id in by_layer:
                row = by_layer[child_id]
                if _finite_number(row.get('x')) and _finite_number(row.get('y')):
                    row['x'] += dx
                    row['y'] += dy
            elif child_id in by_container:
                prev = pending_shift.get(child_id)
                if prev is None:
                    pending_shift[child_id] = [dx, dy]
                else:
                    prev[0] += dx
                    prev[1] += dy

    return result
