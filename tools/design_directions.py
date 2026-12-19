#!/usr/bin/env python3
"""Admit visible exploratory directions and exact human selection before production.

No hooks, GUI automation, shell evaluation, default choice or automatic approval.
Known managed transcript records are recognized locally, not cryptographic identity proof.
"""
import copy
import hashlib
from datetime import datetime
from html.parser import HTMLParser
if __package__:
    from .graph_document import decode_json
else:
    from graph_document import decode_json

import json
import math
import os
from pathlib import Path
import re
import tempfile
import uuid
from urllib.parse import parse_qs, urlsplit

import workflow
from design_intent import implementation_excluded, requires_figma_first
from workflow import State, Event, Guard, VerifiedFact
import runtime_limits


class SelectionRequired(ValueError):
    def __init__(self, message, state=None):
        super().__init__(message)
        self.state = state
        self.required_boundary = State.WAIT_SELECTION


def assert_workflow_sync():
    import sync_workflow
    if sync_workflow.check() or digest(workflow.load_graph()) != workflow.graph_hash():
        raise ValueError('Canonical workflow/generated consumers drift; run sync_workflow.py and restart the command')


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def pin(path):
    path = Path(path).absolute()
    if path.is_symlink() or not path.is_file() or path.stat().st_size > runtime_limits.EVIDENCE['maxFileBytes']:
        raise ValueError('Regular bounded input required: ' + str(path))
    return {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def current(record, base=None):
    if not isinstance(record, dict) or not isinstance(record.get('path'), str):
        raise ValueError('Current path/hash record required')
    path = Path(record['path'])
    if not path.is_absolute():
        if base is None:
            raise ValueError('Relative record needs its declared source base')
        path = Path(base) / path
    if pin(path)['sha256'] != record.get('sha256'):
        raise ValueError('Stale/missing input hash: ' + str(path))
    return path.absolute()


_STATUS_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RuntimeError, OverflowError, StopIteration)


def _status_inputs(manifest, data, inputs, readback_path):
    """Check project ownership before following pins, including those used by nested validators."""
    project = Path(data['project_root']).resolve()
    if not manifest.resolve().is_relative_to(project):
        raise ValueError('Manifest outside project')

    def owned(path):
        if path.is_symlink() or not path.resolve().is_relative_to(project):
            raise ValueError('Input outside project')
        return path

    def check(role, record, candidate=None, base=project):
        path, state = None, 'missing' if record is None else 'invalid'
        try:
            candidate_path = base / record['path']
            if role == 'native_readback' and readback_path is not None:
                explicit = Path(readback_path).absolute()
                if explicit.is_symlink() or candidate_path.absolute() != explicit:
                    raise ValueError('Readback differs from the requested local file')
                path = explicit
            else:
                path = owned(candidate_path)
            if not re.fullmatch('[0-9a-f]{64}', record['sha256']):
                raise ValueError('Invalid digest')
            state = 'current' if pin(path)['sha256'] == record.get('sha256') else 'stale'
        except _STATUS_ERRORS:
            if path and not path.exists():
                state = 'missing'
        inputs.append({'role': role, 'candidate_id': candidate, 'path': str(path) if path else None, 'status': state})
        return path if state == 'current' else None

    for role in ('brief', 'research', 'content'):
        check(role, data.get(role))
    reviewed = data['workflow_state'] != State.SELECTION_READY.value or 'agent_review' in data
    for role in ('agent_review', 'review_surface', 'comparison_image'):
        if role in data or reviewed:
            check(role, data.get(role))
    for candidate in data.get('candidates', []):
        for role in ('source', 'review', 'product_graph'):
            check(role, candidate.get(role), candidate.get('id'))
        for preview in candidate.get('previews', []):
            check('preview-' + str(preview.get('viewport')), preview.get('file'), candidate.get('id'))
    for anchor in (data.get('direct_instruction') or {}).get('anchors', []):
        if anchor.get('artifact') == 'reference':
            check('reference', anchor.get('record'))
    if readback_path is not None and 'native_review' not in data:
        raise ValueError('No verified readback in this review')
    if 'native_review' in data:
        check('native_readback', data['native_review'].get('readback'))
        snapshot = owned(manifest.parent / 'renderer-snapshot.json')
        if snapshot.exists():
            records = read(pin(snapshot))
            for role in ('packet', 'code'):
                check('renderer-' + role, records.get(role))
            for record in records['sources'].values():
                check('renderer-source', record)
    target = data.get('native_target') or {}
    if 'native_layout' in data or 'layout' in target:
        layout_path = check('native_layout', data.get('native_layout', target.get('layout')))
        if 'layout' in target and 'native_layout' in data and target['layout'] != data['native_layout']:
            raise ValueError('Conflicting layout pins')
        if layout_path:
            layout = json.loads(layout_path.read_text())
            folder = layout_path.parent
            if 'content' in layout:
                check('layout-content', layout['content'], base=folder)
            for asset in layout.get('assets', {}).values():
                check('layout-asset', asset, base=folder)
            for item in layout['candidates']:
                graph = check('layout-graph', item.get('graph'), item.get('id'), folder)
                if graph:
                    owned(graph.with_name('annotations.json'))
            sources = owned(folder / 'fonts/sources.json')
            if sources.is_file():
                for family in read(pin(sources)).values():
                    for style in family.get('styles', {'default': family}).values():
                        if style.get('file'):
                            owned(folder / style['file'])


def _review_step(review):
    if review['blockers']:
        reason = review['blockers'][0]
        if reason == 'graph-drift':
            message = '현재 워크플로와 검토본의 버전을 맞춘 뒤 다시 확인해 주세요.'
        elif reason == 'selection-mismatch':
            message = '이 검토본에 속한 선택 기록을 지정해 주세요. 다른 검토본의 선택은 사용할 수 없습니다.'
        elif reason == 'invalid-selection':
            message = '현재 결정을 확인할 수 없습니다. 최신 시안을 제시하고 사용자에게 다시 확인해 주세요.'
        elif reason in ('missing-native-review', 'invalid-native-review'):
            message = '현재 시안과 일치하는 Figma 검증 자료가 필요합니다. 검토 파일을 다시 읽고 검증해 주세요.'
        else:
            message = '누락되거나 바뀐 입력과 검토 자료를 확인하고 현재 시안을 다시 검토해 주세요.'
        return 'review-again', '다시 검토해야 합니다', message
    if review['decision'] == 'verified':
        if review['app_review']:
            return 'admit-implementation', '시안 확정을 확인했습니다', '앱 구현 직전에 현재 요청과 그래프를 확정한 시안과 다시 대조해 주세요.'
        return 'design-complete', '디자인 선택을 확인했습니다', '현재 검토 범위에서 선택한 디자인을 사용하세요. 앱 구현 승인은 별도입니다.'
    if not review['reviewed']:
        return 'review', '시안 검토가 필요합니다', '화면과 주석, 공용 컴포넌트를 확인하고 검토 결과를 기록해 주세요.'
    if review['destination'] == 'figma' and not review['native']:
        return 'verify-native-review', 'Figma 확인이 필요합니다', 'Figma에서 시안을 열고 화면, 주석, 기획 보드와 이동·복귀 동선을 읽어 검증해 주세요.'
    if review['app_review']:
        if review['mode'] == 'direct':
            return 'present', '시안 확정 여부를 확인해 주세요', '검증한 Figma 시안을 제시하고 사용자가 확정한 뒤 admit-direct로 기록해 주세요.'
        return 'present', '시안 선택을 확인해 주세요', '검증한 Figma 시안을 함께 제시하고 사용자가 선택한 안을 select로 기록해 주세요.'
    if review['mode'] == 'direct':
        return 'admit-direct', '단일안 요청을 확인해 주세요', '현재 시안과 사용자가 직접 요청한 내용을 대조해 주세요.'
    return 'select', '시안 선택을 확인해 주세요', '비교 화면과 검토 링크를 함께 제시하고 사용자가 선택한 안을 확인해 주세요.'


def _status_selection(selection_path, manifest_pin, data, review):
    endpoint = Path(manifest_pin['path']).parent / 'selection.json'
    supplied = Path(selection_path)
    # Check the owning manifest before require_selected can follow a receipt to another project.
    if supplied.is_symlink() or supplied.resolve() != endpoint.resolve() or read(pin(endpoint)).get('draft') != manifest_pin:
        review['blockers'].append('selection-mismatch')
        return None
    verified = require_selected(endpoint, data['project_root'])
    if verified['draft_path'] != manifest_pin['path'] or verified['draft_sha256'] != manifest_pin['sha256']:
        review['blockers'].append('selection-mismatch')
        return None
    if review['app_review']:
        _require_app_decision(verified)
    return {'status': 'verified', 'candidate_id': verified['candidate_id'], 'candidate_sha256': verified['candidate_sha256']}


def status(manifest_path, selection_path=None, *, readback_path=None):
    """Read-only explanation of a direction review: state, input freshness, next events. Never writes or selects."""
    import sync_workflow
    manifest = Path(os.path.abspath(manifest_path))
    manifest_pin = pin(manifest)
    data = json.loads(manifest.read_text())
    if not isinstance(data, dict) or data.get('schema') != 'figma-flow-design-directions-v1':
        raise ValueError('Not a direction review manifest')
    state = State(data['workflow_state'])
    guards = {row['id']: row for row in workflow._GRAPH['guards']}
    next_events = [{'event': edge['event'], 'to': edge['to'],
                    'guards': [{'id': g, 'authority': guards[g]['authority'], 'requires_actual_user_turn': guards[g]['authority'] == 'human'}
                               for g in edge.get('guards', [])]}
                   for edge in workflow._GRAPH['edges'] if edge['from'] == state.value]
    graph = 'current' if data.get('workflow_graph_sha256') == workflow.graph_hash() else 'outdated'
    drift = sync_workflow.check()
    inputs, blockers = [], []
    if graph != 'current' or drift:
        blockers.append('graph-drift')
    mode, destination = data.get('mode', 'compare'), data.get('review_destination')
    review = {'mode': mode if mode in ('direct', 'compare') else None,
              'destination': destination if destination in ('local', 'figma') else None,
              'app_review': False, 'reviewed': False, 'native': None, 'blockers': blockers}
    try:
        _status_inputs(manifest, data, inputs, readback_path)
    except _STATUS_ERRORS:
        blockers.append('invalid-input')
    counts = {name: sum(item['status'] == name for item in inputs) for name in ('current', 'stale', 'missing', 'invalid')}
    for name in ('stale', 'missing', 'invalid'):
        if counts[name] and name + '-input' not in blockers:
            blockers.append(name + '-input')
    if not blockers:
        error = 'invalid-review'
        try:
            reviewed = 'agent_review' in data
            validate_draft(manifest, _data=data, require_agent_review=reviewed, require_native_review=False)
            if state not in (State.SELECTION_READY, State.NATIVE_REVIEW_PENDING, State.WAIT_SELECTION):
                raise ValueError('Not a review phase')
            review['app_review'] = _app_review(data)
            review['reviewed'] = reviewed
            if 'native_review' in data:
                error = 'invalid-native-review'
                if destination != 'figma' or not reviewed:
                    raise ValueError('Unexpected native evidence')
                report = _native_review(manifest, data)
                review['native'] = {key: len(report.get(field, [])) for key, field in (
                    ('screens', 'screens'), ('links', 'prototype_checks'), ('returns', 'return_checks'),
                    ('annotations', 'annotation_checks'), ('boards', 'design_note_board_checks'), ('foundations', 'foundation_checks'))}
            elif state == State.WAIT_SELECTION and destination == 'figma':
                blockers.append('missing-native-review')
            if reviewed and not blockers:
                if destination == 'figma' and (mode == 'direct' or not review['native']):
                    expected = State.NATIVE_REVIEW_PENDING
                else:
                    expected = State.SELECTION_READY if mode == 'direct' else State.WAIT_SELECTION
                if state != expected:
                    blockers.append('invalid-review')
        except _STATUS_ERRORS:
            blockers.append(error)
    selection = None
    if selection_path and not blockers:
        try:
            selection = _status_selection(selection_path, manifest_pin, data, review)
        except _STATUS_ERRORS:
            blockers.append('invalid-selection')
    if selection_path and blockers:
        selection = {'status': 'not-admitted', 'reason': blockers[0]}
    review['decision'] = selection['status'] if selection else 'unverified'
    review['next_action'], review['title'], review['message'] = _review_step(review)
    return {'workflow_state': state.value, 'workflow_symbol': state.name, 'review_id': data.get('review_id'), 'graph': graph,
            'sync_drift': drift, 'inputs': inputs, 'next_events': next_events, 'selection': selection, 'review': review, 'writes': [],
            'notice': 'status는 상태 설명일 뿐 선택·승인·전이가 아닙니다. 사람 guard는 실제 사용자 턴이 필요합니다.',
            'summary': f"{state.value}: current {counts['current']}, stale {counts['stale']}, missing {counts['missing']}, invalid {counts['invalid']}; workflow graph {graph}"}


def read(record):
    return json.loads(current(record).read_text())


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
    path = current(record)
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
    scripts = str(Path(__file__).resolve().parents[1] / 'skills/figma-flow/scripts')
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
    html = current(candidate['source']).read_text()
    overlay = current(candidate['review']).read_text()
    graph = read(candidate['product_graph'])
    schema_errors = _product_graph_errors(graph)
    if schema_errors:
        raise ValueError('Candidate product graph would be rejected by production (design_bundle/design_graph); fix it before review: ' + '; '.join(schema_errors[:8]))
    notes = annotation_contract.derive_notes(graph)
    source_path, review_path = current(candidate['source']), current(candidate['review'])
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
    signatures = {'structure': digest({'tags': source.tags, 'layout': _layout_signature(html)}), 'interaction': digest(re.findall(r'[A-Za-z_$][\w$]*|[{}()[\].;=+!?:<>]+', script))}
    expected = digest({key: candidate[key] for key in ('id', 'title', 'composition', 'typography', 'interaction', 'source', 'review', 'product_graph', 'previews')})
    if candidate.get('sha256') != expected:
        raise ValueError('Candidate definition/hash changed')
    return {'candidate': candidate, 'images': images, 'signatures': signatures, 'notes': notes,
            'note_report': note_report, 'foundations': foundation, 'foundation_report': foundation_report}


def review_packet_sha256(data):
    keys = ('review_id', 'workflow_graph_sha256', 'project_root', 'brief', 'research', 'content', 'candidates', 'agent_review', 'review_destination', 'native_target', 'native_layout')
    if 'mode' in data:
        keys += ('mode', 'direct_instruction')
    return digest({key: data.get(key) for key in keys})


def _figma_scope(data):
    declared = data.get('review_destination')
    if declared not in ('local', 'figma'):
        raise ValueError('Explicit local/figma review destination required')
    graph_requires = any(read(c['product_graph']).get('requires_figma') or
        any(n.get('type') == 'figma' for n in read(c['product_graph']).get('nodes', [])) for c in data['candidates'])
    from review_destination import resolve
    return resolve(current(data['brief']).read_text(), explicit=declared, graph_requires=graph_requires) == 'figma'


def _app_review(data):
    if data.get('review_destination') != 'figma':
        return False
    brief = current(data['brief']).read_text()
    request = (data.get('direct_instruction') or {}).get('request_text', '')
    return requires_figma_first(brief) or requires_figma_first(request, context=brief)


def _native_review(manifest, data, readback_path=None):
    import figma_draft
    record = data.get('native_review', {})
    path = Path(readback_path) if readback_path else current(record.get('readback'))
    if record and record.get('packet_sha256') != review_packet_sha256(data):
        raise ValueError('Native draft review belongs to outdated direction/candidate bytes')
    options = {'require_complete_flow': True} if _app_review(data) else {}
    report = figma_draft.verify_native_review(Path(manifest), path, **options)
    if not report.get('passed'):
        raise ValueError('Actual native draft review evidence incomplete: ' + json.dumps(report.get('errors'), ensure_ascii=False))
    if not report.get('file_key') or not report.get('page_id'):
        raise ValueError('Actual native review file/page identity required')
    return report


def validate_draft(path, *, require_agent_review=True, _data=None, require_native_review=True):
    path = Path(path).absolute()
    data = _data if _data is not None else json.loads(path.read_text())
    if data.get('schema') != 'figma-flow-design-directions-v1' or data.get('workflow_graph_sha256') != workflow.graph_hash():
        raise ValueError('Unknown/outdated direction workflow graph')
    phase = State(data['workflow_state'])
    project = Path(data['project_root']).resolve()
    records = [data['brief'], data['research'], data['content']]
    if data.get('agent_review'):
        records.append(data['agent_review'])
    if data.get('review_surface'):
        records.append(data['review_surface'])
    if data.get('comparison_image'):
        records.append(data['comparison_image'])
    if data.get('native_layout'):
        records.append(data['native_layout'])
    for candidate in data.get('candidates', []):
        records.extend(candidate[k] for k in ('source', 'review', 'product_graph'))
        records.extend(p['file'] for p in candidate.get('previews', []))
    if any(not Path(record['path']).resolve().is_relative_to(project) for record in records):
        raise ValueError('Candidate input escapes the declared project root')
    native_scope = _figma_scope(data)
    current(data['brief']); current(data['research'])
    content = read(data['content'])
    candidates = data.get('candidates', [])
    mode = data.get('mode', 'compare')
    if mode not in ('direct', 'compare') or len(candidates) not in ((1,) if mode == 'direct' else (2, 3)) or len({c.get('id') for c in candidates}) != len(candidates):
        raise ValueError('Direct mode requires exactly one candidate; compare requires two or three independent visible candidates')
    if mode == 'direct' and not isinstance(data.get('direct_instruction'), dict):
        raise ValueError('Direct mode requires a literal request basis and brief/source anchors')
    checked = [_candidate(candidate, content) for candidate in candidates]
    proposed = {}
    if native_scope and data.get('native_layout'):
        from draft_token_plan import foundation_bindings
        layout = read(data['native_layout'])
        proposed = {row['id']: row for row in layout['candidates']}
        if len(proposed) != len(layout['candidates']) or set(proposed) != {c['id'] for c in candidates}:
            raise ValueError('Expected one authored native layout per reviewed direction')
    if _app_review(data):
        import figma_draft
        if 'mode' not in data:
            raise ValueError('Combined app review requires an explicit direct or compare workflow')
        for candidate in candidates:
            figma_draft.require_complete_flow(read(candidate['product_graph']), proposed.get(candidate['id']))
    elif proposed:
        for candidate in candidates:
            foundation_bindings(proposed[candidate['id']], read(candidate['product_graph']))
    for index, first in enumerate(checked):
        for second in checked[index + 1:]:
            for field in ('composition', 'typography', 'interaction'):
                if first['candidate'][field].strip().casefold() == second['candidate'][field].strip().casefold():
                    raise ValueError('Direction alternatives must materially distinguish composition, type and interaction framing')
            if first['signatures'] == second['signatures']:
                raise ValueError('Cosmetic duplicate source/interaction structure is not an independent direction')
            for viewport in ('mobile', 'desktop'):
                a, b = first['images'][viewport], second['images'][viewport]
                if a['size'] != b['size']:
                    raise ValueError('Compare all concepts at the same representative viewport')
                distance = sum(x != y for x, y in zip(a['edges'], b['edges'])) / len(a['edges'])
                if a['sha256'] == b['sha256'] or distance < .025:
                    raise ValueError('Same-byte/cosmetic direction images do not establish distinct composition')
    if require_agent_review:
        review = read(data.get('agent_review'))
        if review.get('role') != 'agent' or review.get('draft_content_sha256') != digest(candidates):
            raise ValueError('Current concrete agent review of executed artifacts required')
        observations = review.get('candidates', [])
        if {r.get('id') for r in observations} != {c['id'] for c in candidates}:
            raise ValueError('Agent must inspect every actual direction artifact')
        for candidate in candidates:
            item = next(r for r in observations if r['id'] == candidate['id'])
            if item.get('candidate_sha256') != candidate['sha256'] or any(not isinstance(item.get(k), str) or not item[k].strip() for k in ('composition', 'typography', 'interaction', 'truth_and_notes')):
                raise ValueError('Generic/stale agent judgement is not concrete direction review')
    if require_agent_review and 'mode' in data:
        import design_critique
        design_critique.validate(data, review, current, digest)
    if require_agent_review:
        surface = current(data['review_surface'])
        if surface.read_text() != _gallery(data, surface.parent):
            raise ValueError('Displayed review surface differs from exact candidate links/images')
    if require_agent_review and require_native_review and native_scope and phase == State.WAIT_SELECTION:
        _native_review(path, data)
    record = pin(path) if path.is_file() else {'path': str(path), 'sha256': digest(data)}
    return {'data': data, 'draft': record, 'checked': checked,
            'critique_evidence': 'current-artifact-linked-agent-critique' if 'mode' in data and require_agent_review else 'legacy-prose-unverified' if 'mode' not in data else 'not-reviewed',
            'visual_quality': 'unverified'}


def user_record_root():
    return Path.home() / '.codex/sessions'


def _messages(path, *, app_review=False):
    hasher, offset = hashlib.sha256(), 0
    with Path(path).open('rb') as stream:
        for line in stream:
            offset += len(line)
            hasher.update(line)
            try:
                record = json.loads(line)
            except ValueError:
                if app_review:
                    raise ValueError('Incomplete app review history')
                continue
            payload = record.get('payload', {})
            if app_review and record.get('type') == 'session_meta' and os.environ.get('CODEX_THREAD_ID'):
                if payload.get('id') != os.environ['CODEX_THREAD_ID']:
                    raise ValueError('App approval must belong to this conversation')
            role, text = None, ''
            if record.get('type') == 'response_item' and payload.get('type') == 'message':
                role = payload.get('role')
                text = '\n'.join(c.get('text', '') for c in payload.get('content', []) if isinstance(c, dict))
            elif record.get('type') == 'response_item' and payload.get('type') == 'function_call' and payload.get('name', '').split('.')[-1] in ('request_user_input', 'request_user_input_async'):
                role, text = 'assistant', payload.get('arguments', '')
            elif record.get('type') == 'event_msg' and payload.get('type') in ('user_message', 'agent_message'):
                role = 'user' if payload['type'] == 'user_message' else 'assistant'
                text = payload.get('message', '')
            if role in ('user', 'assistant'):
                yield {'role': role, 'text': text, 'prefix_length': offset, 'prefix_sha256': hasher.hexdigest(),
                       'timestamp': record.get('timestamp'),
                       'tool_call': record.get('type') == 'response_item' and payload.get('type') == 'function_call',
                       'visible_final': record.get('type') == 'response_item' and payload.get('type') == 'message'
                       and role == 'assistant' and payload.get('phase') == 'final_answer'}


def _title_choice(candidates, text, *, exact=False):
    """Recognize a leading exact title and a bounded affirmative Korean decision."""
    mentioned = []
    for candidate in candidates:
        names = (candidate['id'], candidate['title'])
        if any(re.search(r'(?<![\w-])' + re.escape(name) + r'(?![A-Za-z0-9_-])', text, re.I) for name in names):
            mentioned.append(candidate)
    if len(mentioned) != 1:
        return None
    candidate = mentioned[0]
    title = re.escape(candidate['title'])
    subject = '(?:' + '|'.join((title, '"' + title + '"', "'" + title + "'", '“' + title + '”', '‘' + title + '’', '「' + title + '」')) + ')'
    decision = (r'(?:선택(?:해\s*줘|해\s*주세요|할게(?:요)?|하겠습니다)|'
                r'(?:본제작(?:까지|으로)?\s*)?진행(?:해\s*줘|해\s*주세요|하자|할게(?:요)?))')
    ending = r'[.!。]?' if exact else r'(?:[.!。]\s*[\s\S]*)?'
    if not re.fullmatch(subject + r'(?:(?:으로|로|을|를)\s*|\s+)' + decision + ending, text):
        return None
    if re.search(r'(?:선택|결정|진행|본제작|제작)[^.!。\n]{0,16}(?:하지\s*(?:마|말)|하지\s*않|보류|취소|나중)', text):
        return None
    if re.search(r'잠깐|보류|취소|아니[,，]|(?:아직|나중)[^.!。\n]{0,12}(?:시작|진행|제작)|둘\s*다|전부\s*(?:같이\s*)?(?:제작|진행)', text):
        return None
    return candidate


def _review_time(value):
    if not isinstance(value, str):
        raise ValueError('A dated app review and decision are required')
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('Review timestamp needs a timezone')
    return stamp


def _native_presentation(text, candidates, report, observed_at, presented_at):
    """Require labeled links for every candidate in the actual verified native review."""
    if report.get('passed') is not True or not report.get('file_key'):
        return False
    try:
        if _review_time(observed_at) > _review_time(presented_at):
            return False
    except (AttributeError, TypeError, ValueError):
        return False
    visible = re.sub(r'```[\s\S]*?```', '', text).replace('`', '')
    links = re.findall(r'(?<!!)\[([^]\n]+)\]\((https://[^\s<>]+)\)', visible)
    shown = set()
    for label, target in links:
        parsed = urlsplit(target)
        parts = parsed.path.strip('/').split('/')
        if (parsed.hostname not in ('figma.com', 'www.figma.com') or len(parts) < 2 or
                parts[0] not in ('design', 'file') or parts[1] != report['file_key']):
            continue
        nodes = parse_qs(parsed.query).get('node-id', [])
        if len(nodes) != 1:
            continue
        node_id = nodes[0].replace('-', ':')
        for candidate in candidates:
            labels = (candidate['title'], candidate['id'])
            if not any(re.fullmatch(re.escape(name) + r'(?:\s+Figma)?', label.strip(), re.I) for name in labels):
                continue
            if any(row.get('id') == node_id and row.get('key', '').startswith(candidate['id'] + '.')
                   for row in report.get('screens', [])):
                shown.add(candidate['id'])
    return shown == {candidate['id'] for candidate in candidates}


def _compare_prompt(text, data, draft_sha256):
    """Current compare presentation must expose the pinned review and every candidate."""
    visible = re.sub(r'```[\s\S]*?```', '', text).replace('`', '')
    required = [data['review_id'], draft_sha256]
    required.extend(value for candidate in data['candidates'] for value in (candidate['id'], candidate['sha256']))
    required.extend((data['review_surface']['path'], data['comparison_image']['path']))
    return all(value in visible for value in required)


def _persist_admission(path, result, *, replace_identity=None, replace_bytes=None):
    """Create exclusively or replace the exact revoked regular file without following links."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Admission endpoint must not be a symlink')
    identity = None
    if replace_identity is not None:
        info = path.lstat()
        identity = (info.st_dev, info.st_ino)
        if not path.is_file() or path.read_bytes() != replace_bytes or identity != replace_identity:
            raise ValueError('Revocation record changed before fresh admission')
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        if replace_identity is None:
            os.link(temporary, path)
        else:
            info = path.lstat()
            if path.is_symlink() or not path.is_file() or (info.st_dev, info.st_ino) != identity or path.read_bytes() != replace_bytes:
                raise ValueError('Revocation record changed before fresh admission')
            os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _app_human(draft, path, expected, *, request=None):
    """Only the current, visible native presentation can authorize app work."""
    from design_intent import authoring_excluded, authoring_held, native_excluded
    data, manifest = draft['data'], draft['draft']
    report = _native_review(manifest['path'], data)
    observed = read(data['native_review']['readback']).get('observed_at')
    candidates = data['candidates']
    instruction = presented = decision = choice = None
    for message in _messages(path, app_review=True):
        text = message['text'].strip()
        if message['role'] == 'assistant':
            if message['tool_call']:
                presented = None
            if not message['visible_final']:
                continue
            # A different final question displaces a pending presentation. A new
            # review also supersedes the decision for the previous presentation.
            presented = None
            if 'figma.com/' not in text and data['review_id'] not in text:
                continue
            decision = None
            if request and not instruction:
                continue
            visible = re.sub(r'```[\s\S]*?```|<!--[\s\S]*?-->|`[^`\n]*figma\.com/[^`\n]*`', '', text)
            if (data['review_id'] in visible and manifest['sha256'] in visible
                    and (request or _compare_prompt(visible, data, manifest['sha256']))
                    and _native_presentation(visible, candidates, report, observed, message['timestamp'])):
                presented = _review_time(message['timestamp'])
                if request and presented < _review_time(instruction['timestamp']):
                    presented = None
            continue
        if request and text == request.strip():
            instruction, presented, decision = message, None, None
            continue
        if decision and message['text'] == decision['text']:
            # Codex can log one user turn as both an event and a response item.
            continue
        if re.fullmatch(r'(?:(?:진행\s*(?:상황|상태)|현재\s*상태)(?:을|를)?\s*(?:알려\s*(?:줘|주세요))?|'
                        r'(?:계속|알아서)\s*(?:진행)?(?:해\s*(?:줘|주세요)?)?|(?:please\s+)?continue|'
                        r'(?:progress|status)(?:\s+update)?)[.!?。]?', text, re.I):
            continue
        if request and instruction and (authoring_held(text) or authoring_excluded(text) or native_excluded(text)):
            instruction = presented = None
        decision = None
        if presented is None:
            continue
        if request:
            choice = candidates[0] if re.fullmatch(
                r'(?:(?:이\s*)?(?:시안|디자인)(?:으로)?\s*확정(?:해\s*(?:줘|주세요))?|'
                r'approve (?:the )?design|デザイン確定)[.!。]?', text, re.I) else None
        else:
            choice = next((c for c in candidates if re.fullmatch(
                re.escape(c['id']) + r'(?:\s+' + re.escape(c['sha256']) + r')?', text, re.I)), None)
            choice = choice or _title_choice(candidates, text, exact=True)
        if choice and _review_time(message['timestamp']) >= presented:
            decision = message
        presented = None
    if not decision:
        raise SelectionRequired('Present the current verified Figma review again, then wait for ' +
                                ('시안 확정' if request else 'one exact candidate selection'))
    answer = instruction or decision
    result = {'path': str(path), 'prefix_length': answer['prefix_length'], 'prefix_sha256': answer['prefix_sha256'],
              'text_sha256': hashlib.sha256(answer['text'].encode()).hexdigest(), 'candidate_id': choice['id']}
    if request:
        result['approval'] = {field: decision[field] for field in ('prefix_length', 'prefix_sha256')}
    if expected is not None and result != expected:
        raise ValueError('App design decision or managed history changed')
    return result, choice


def _human(draft, source, *, expected=None):
    path = Path(source).absolute()
    if not path.resolve().is_relative_to(user_record_root().resolve()) or path.is_symlink() or not path.is_file():
        raise ValueError('Actual managed user-turn evidence required; self-written approval declarations are not admitted')
    data, draft_pin = draft['data'], draft['draft']
    if data.get('mode') == 'direct':
        raise ValueError('A direct review requires admit-direct, not a candidate selection')
    if 'brief' in data and _app_review(data):
        return _app_human(draft, path, expected)
    messages = _messages(path)
    presented, answer, recorded, revoked_at = False, None, None, 0
    native_report, native_anchor, observed_at = None, False, None
    actual_questions = set()
    by_id = {c['id'].casefold(): c for c in data['candidates']}
    for message in messages:
        if message['role'] == 'assistant' and message.get('tool_call'):
            try:
                arguments = json.loads(message['text'])
            except (TypeError, ValueError):
                arguments = {}
            if isinstance(arguments, dict):
                if isinstance(arguments.get('question'), str):
                    actual_questions.add(arguments['question'])
                questions = arguments.get('questions', [])
                for item in questions if isinstance(questions, list) else []:
                    if isinstance(item, dict):
                        for key in ('question', 'title'):
                            if isinstance(item.get(key), str):
                                actual_questions.add(item[key])
        compare = data.get('mode') == 'compare'
        if (message['role'] == 'assistant' and data['review_id'] in message['text'] and draft_pin['sha256'] in message['text'] and
                not (compare and data.get('review_destination') == 'figma') and
                (not compare or (message['visible_final'] and _compare_prompt(message['text'], data, draft_pin['sha256'])))):
            presented, native_anchor = True, False
        elif message['role'] == 'assistant' and message['visible_final'] and 'figma.com/' in message['text'] and data.get('review_destination') == 'figma' and data.get('native_review'):
            if native_report is None:
                native_report = _native_review(draft_pin['path'], data)
                observed_at = read(data['native_review']['readback']).get('observed_at')
            matches = _native_presentation(message['text'], data['candidates'], native_report, observed_at, message['timestamp'])
            matches = matches and (not compare or (message['visible_final'] and _compare_prompt(message['text'], data, draft_pin['sha256'])))
            presented, native_anchor = matches, matches
        if message['role'] != 'user':
            continue
        text = message['text'].strip()
        wrapped = re.fullmatch(r'<send_user_message_question_reply>\s*(.*?)\s*</send_user_message_question_reply>', text, re.S)
        if wrapped:
            try:
                replies = json.loads(wrapped.group(1))
            except ValueError:
                replies = []
            if len(replies) == 1 and isinstance(replies[0], dict):
                question = replies[0].get('question', '')
                if (data['review_id'] in question and draft_pin['sha256'] in question and replies[0].get('questionItemId') and
                        (not compare or (_compare_prompt(question, data, draft_pin['sha256']) and question in actual_questions and
                         (data.get('review_destination') != 'figma' or native_anchor)))):
                    presented = True
                    text = replies[0].get('answer', '')
                else:
                    continue
            else:
                continue
        if not presented or not isinstance(text, str):
            continue
        if re.search(r'\breselect\b|\brevoke\b|^rework$|\brework\s+(?:the\s+)?(?:directions?|selection)\b|cancel.*selection|선택\s*취소|'
                     r'다시\s*(?:선택|고를)(?!\s*(?:할\s*)?필요\s*없|.{0,4}안\s*해도)(?:할게|하겠|해\s*줘|하자|할래|래|게)|(?:시안|방향)(?:을|를)?\s*다시\s*(?:선택|고르)(?!.{0,6}(?:필요\s*없|안\s*해도))|'
                     r'^(?:reject|none|둘다아니|전부거절)$', text, re.I):
            revoked_at = message['prefix_length']
            answer = None
            continue
        # Legacy exact IDs remain valid; title prose must be an unambiguous affirmative decision.
        matched = next((c for identity, c in by_id.items() if re.fullmatch(re.escape(identity) + r'(?:\s+' + re.escape(c['sha256']) + r')?', text.strip(), re.I)), None)
        if matched is None:
            matched = _title_choice(data['candidates'], text)
        if matched:
            answer = dict(message, candidate=matched)
            if expected and message['prefix_length'] == expected.get('prefix_length'):
                recorded = answer
    if answer is None:
        raise ValueError('No actual exact user selection after current presentation, or choice was revoked')
    if expected is not None:
        if recorded is None or recorded['prefix_length'] <= revoked_at or answer['candidate']['id'] != recorded['candidate']['id']:
            raise ValueError('Selection was revoked or superseded by a newer actual choice')
        answer = recorded
    result = {'path': str(path), 'prefix_length': answer['prefix_length'], 'prefix_sha256': answer['prefix_sha256'],
              'text_sha256': hashlib.sha256(answer['text'].encode()).hexdigest(), 'candidate_id': answer['candidate']['id']}
    if expected is not None and result != expected:
        raise ValueError('User selection source prefix changed')
    return result, answer['candidate']


def _no_assets(selected):
    data = validate_draft(selected['draft_path'])['data']
    graph = read(selected['product_graph'])
    brief = current(data['brief']).read_text()
    source = current(selected['candidate']['source']).read_text()
    declared = graph.get('asset_roles') or graph.get('production_assets') or graph.get('game_id')
    if declared or re.search(r'game|게임|ゲーム|\blogos?\b|\bicons?\b|로고|아이콘|캐릭터|키아트|key.art', brief, re.I) or re.search(r'<img\b|\.png|\.jpe?g', source, re.I):
        raise ValueError('Selected scope requires actual asset production; no-asset branch denied')
    return data, graph


def verify_asset_pack(selection_path, batch_path, receipts_path):
    from PIL import Image
    import design_review
    selected = require_selected(selection_path)
    batch_path, receipts_path = Path(batch_path).absolute(), Path(receipts_path).absolute()
    batch = json.loads(batch_path.read_text())
    _resolver(Guard.BATCH_CURRENT, {'selection': selection_path, 'batch_path': batch_path, 'batch': batch})
    receipts = json.loads(receipts_path.read_text())
    base = (receipts_path.parent / receipts.get('path_base', '.')).resolve()
    roles = {r['id'] for r in batch['roles']}
    assets = receipts.get('assets', [])
    if not assets or {a.get('role_id') for a in assets} != roles:
        raise ValueError('Actual returned files for every frozen role required before native/implementation')
    expected_pins = {key: selected[key] for key in ('selection_sha256', 'candidate_sha256', 'workflow_graph_sha256')}
    expected_pins['product_graph_sha256'] = selected['product_graph']['sha256']
    batch_sha = pin(batch_path)['sha256']
    sources = []
    for asset in assets:
        source = current(asset['source'], base)
        with Image.open(source) as image:
            image.verify()
        generation = asset.get('generation', {})
        event_path = current(generation['evidence'], base)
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
        derivative = current(asset['derivative'], base).read_bytes()
        design_review.verify_derivative(original, derivative, asset['derivative'].get('operations', []))
        sources.append({'role_id': asset['role_id'], 'source': pin(source), 'generation': pin(event_path)})
    return {'selection': selected, 'batch': pin(batch_path), 'receipt': pin(receipts_path), 'sources': sources,
            'boundary': 'Actual local managed artifact/byte chain checked; platform execution authenticity remains separately observed.'}


def verify_native(selection_path, readback_path, contract_path):
    import annotation_contract
    import design_foundations
    import native_handoff
    selected = require_selected(selection_path)
    graph = read(selected['product_graph'])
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
    return {'readback': pin(readback_path), 'contract': pin(contract_path), 'semantic': semantic, 'foundations': foundations}


def _resolver(guard, evidence):
    if guard == Guard.BRIEF_CURRENT:
        current(evidence['brief'])
        return VerifiedFact(guard, evidence['brief']['sha256'], evidence['brief']['sha256'], 'controller')
    if guard == Guard.RESEARCH_CURRENT:
        current(evidence['research'])
        return VerifiedFact(guard, evidence['research']['sha256'], evidence['research']['sha256'], 'controller')
    if guard == Guard.CANDIDATES_CURRENT:
        result = validate_draft(evidence['draft'], require_agent_review=evidence.get('require_agent_review', True), _data=evidence.get('draft_data'))
        return VerifiedFact(guard, digest(result['data']['candidates']), result['draft']['sha256'], 'controller')
    if guard == Guard.HUMAN_SELECTION_CURRENT:
        result = require_selected(evidence['selection'])
        decision = result['human'].get('approval', result['human'])
        return VerifiedFact(guard, result['candidate_sha256'], decision['prefix_sha256'], 'human')
    if guard in (Guard.FIGMA_REVIEW_SCOPE, Guard.NON_FIGMA_REVIEW_SCOPE):
        data = evidence.get('draft_data') or validate_draft(evidence['draft'], require_agent_review=False, require_native_review=False)['data']
        native = _figma_scope(data)
        if native != (guard == Guard.FIGMA_REVIEW_SCOPE):
            raise ValueError('Requested native/local review branch contradicts declared destination')
        return VerifiedFact(guard, review_packet_sha256(data), data['brief']['sha256'], 'controller')
    if guard == Guard.NATIVE_REVIEW_CURRENT:
        data = evidence.get('draft_data') or validate_draft(evidence['draft'], require_native_review=False)['data']
        _native_review(evidence['draft'], data, evidence.get('native_readback'))
        raw = pin(evidence.get('native_readback') or data['native_review']['readback']['path'])
        return VerifiedFact(guard, review_packet_sha256(data), raw['sha256'], 'controller')
    if guard == Guard.NO_ASSET_SCOPE:
        result = require_selected(evidence['selection'])
        data, graph = _no_assets(result)
        return VerifiedFact(guard, result['product_graph']['sha256'], data['brief']['sha256'], 'controller')
    if guard == Guard.NON_FIGMA_SCOPE:
        result = require_selected(evidence['selection'])
        graph = read(result['product_graph'])
        if (result.get('review_destination') == 'figma'
                or any(n.get('type') == 'figma' for n in graph.get('nodes', [])) or graph.get('requires_figma')):
            raise ValueError('Selected graph requires actual native handoff')
        return VerifiedFact(guard, result['product_graph']['sha256'], result['draft_sha256'], 'controller')
    if guard == Guard.NATIVE_CURRENT:
        result = verify_native(evidence['selection'], evidence['native_readback'], evidence['native_contract'])
        return VerifiedFact(guard, result['readback']['sha256'], result['contract']['sha256'], 'controller')
    if guard == Guard.GENERATED_ASSETS_CURRENT:
        result = verify_asset_pack(evidence['selection'], evidence['batch_path'], evidence['asset_receipts'])
        return VerifiedFact(guard, result['batch']['sha256'], result['receipt']['sha256'], 'controller')
    if guard == Guard.BATCH_CURRENT:
        result = require_selected(evidence['selection'])
        batch = evidence.get('batch') or json.loads(Path(evidence['batch_path']).read_text())
        selected = batch.get('design_selection', {})
        expected = {key: result[key] for key in ('selection_sha256', 'candidate_sha256', 'workflow_graph_sha256')}
        expected['product_graph_sha256'] = result['product_graph']['sha256']
        if any(selected.get(key) != value for key, value in expected.items()):
            raise ValueError('Batch lacks exact admitted user selection/candidate hashes')
        source_base = Path(evidence['batch_path']).absolute().parent if evidence.get('batch_path') else None
        current(batch['concept'], source_base)
        for reference in batch.get('references', []):
            current(reference, source_base)
        if not batch.get('roles'):
            raise ValueError('Complete planned batch roles required')
        return VerifiedFact(guard, digest(batch), result['selection_sha256'], 'controller')
    raise ValueError('No trusted executable verifier for requested workflow guard: ' + guard.name)


def _gallery(data, out):
    from direction_review_surface import render_surface
    return render_surface(data, out)


def _write_surface(data, out):
    from direction_review_surface import write_surface
    return write_surface(data, out)


def create_draft(project, brief, research, spec, out, *, judgement=None, review_destination=None, mode=None):
    assert_workflow_sync()
    project, out = Path(project).resolve(), Path(out).absolute()
    if not out.resolve().is_relative_to(project):
        raise ValueError('Draft output must stay inside selected project')
    def located(value):
        path = Path(value)
        path = path if path.is_absolute() else project / path
        if path.is_symlink() or not path.resolve().is_relative_to(project):
            raise ValueError('Candidate input escapes declared project root or is a symlink')
        return path.resolve()
    brief_pin, research_pin = pin(located(brief)), pin(located(research))
    if not current(research_pin).read_text().strip():
        raise ValueError('Actual brief/research precedes direction candidates')
    stage = workflow.transition(State.BRIEF, Event.RESEARCH, evidence={'brief': brief_pin}, resolver=_resolver)
    source = json.loads(located(spec).read_text()) if not isinstance(spec, dict) else spec
    content = pin(located(source['content']['path']))
    candidates = []
    for item in source.get('candidates', []):
        candidate = {key: item[key] for key in ('id', 'title', 'composition', 'typography', 'interaction')}
        candidate.update(source=pin(located(item['source'])), review=pin(located(item['review'])), product_graph=pin(located(item['graph'])),
                         previews=[dict(viewport=p['viewport'], width=p['width'], height=p['height'], file=pin(located(p['path']))) for p in item['previews']])
        candidate['sha256'] = digest(candidate)
        candidates.append(candidate)
    from direction_review_surface import REVIEW_SURFACE_VERSION
    from review_destination import resolve
    graph_requires = any(read(c['product_graph']).get('requires_figma') or any(n.get('type') == 'figma' for n in read(c['product_graph']).get('nodes', [])) for c in candidates)
    destination = resolve(current(brief_pin).read_text(), explicit=review_destination or source.get('review_destination'), graph_requires=bool(graph_requires))
    data = {'schema': 'figma-flow-design-directions-v1', 'revision': 1, 'review_id': str(uuid.uuid4()),
            'workflow_graph_sha256': workflow.graph_hash(), 'workflow_state': stage.value, 'workflow_symbol': stage.name,
            'project_root': str(project), 'brief': brief_pin, 'research': research_pin, 'content': content, 'candidates': candidates,
            'review_destination': destination, 'review_surface_version': REVIEW_SURFACE_VERSION,
            'native_target': source.get('native_target', {'mode': 'current-design-file'} if destination == 'figma' else None),
            'scope': 'exploratory-only', 'native_annotations': 'planned-not-applied',
            'boundary': 'Static supplied artifacts and local managed-event recognition are not cryptographic proof of human identity or GUI execution. Host must show these real artifacts and wait for the actual user turn.'}
    if mode is not None:
        if mode not in ('direct', 'compare'):
            raise ValueError('Mode must be direct or compare')
        data['mode'] = mode
        if mode == 'direct':
            data['direct_instruction'] = source.get('direct_instruction')
    layout_record = source.get('native_layout') or (source.get('native_target') or {}).get('layout')
    if layout_record:
        layout_record = {'path': layout_record} if isinstance(layout_record, str) else layout_record
        actual_layout = pin(located(layout_record['path']))
        if layout_record.get('sha256') and layout_record['sha256'] != actual_layout['sha256']:
            raise ValueError('Authored native layout differs from exact supplied pin')
        target_layout = (data.get('native_target') or {}).get('layout')
        if target_layout and (pin(located(target_layout['path'])) != actual_layout or target_layout.get('sha256', actual_layout['sha256']) != actual_layout['sha256']):
            raise ValueError('Native target/layout references disagree')
        data['native_layout'] = actual_layout
        if target_layout:
            data['native_target']['layout'] = actual_layout
    if judgement:
        data['agent_review'] = pin(located(judgement))
    # All candidate checks and graph transition guards run before any output mutation.
    manifest = out / 'directions.json'
    validate_draft(manifest, require_agent_review=False, _data=data)
    stage = workflow.transition(stage, Event.PREPARE_CANDIDATES,
        evidence={'draft': str(manifest), 'draft_data': data, 'research': research_pin, 'require_agent_review': False}, resolver=_resolver)
    data.update(workflow_state=stage.value, workflow_symbol=stage.name)
    out.mkdir(parents=True, exist_ok=False)
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    surface = _write_surface(data, out)
    if judgement:
        return review_draft(manifest, judgement)
    return {'manifest': str(manifest), 'workflow_state': stage.value, 'workflow_symbol': stage.name,
            'draft_content_sha256': digest(candidates), 'comparison_image': surface['comparison_image'],
            'executed': ['validate-existing-visible-candidates', 'write-exploratory-gallery'],
            'next_action': 'Agent must inspect actual images/notes/palette, record concrete judgement, then run review. No production.'}


def review_draft(manifest, judgement):
    manifest = Path(manifest).absolute()
    data = validate_draft(manifest, require_agent_review=False)['data']
    if State(data['workflow_state']) not in (State.SELECTION_READY, State.NATIVE_REVIEW_PENDING, State.WAIT_SELECTION):
        raise ValueError('Review cannot bypass the canonical candidate phase')
    data['agent_review'] = pin(judgement)
    # A gallery is an exploratory artifact, never production or approval.
    surface = manifest.parent / 'review.html'
    gallery = _gallery(data, manifest.parent)
    data['review_surface'] = {'path': str(surface), 'sha256': hashlib.sha256(gallery.encode()).hexdigest()}
    # Validate jury and current files before changing the owned manifest.
    written = _write_surface(data, manifest.parent)
    data['review_surface'] = pin(written['review_page'])
    data['comparison_image'] = pin(written['comparison_image'])
    validate_draft(manifest, _data=data)
    if State(data['workflow_state']) == State.SELECTION_READY and (_figma_scope(data) or data.get('mode') != 'direct'):
        event = Event.PREPARE_NATIVE_DRAFT if _figma_scope(data) else Event.REQUEST_SELECTION
        stage = workflow.transition(State.SELECTION_READY, event,
            evidence={'draft': str(manifest), 'draft_data': data}, resolver=_resolver)
        data.update(workflow_state=stage.value, workflow_symbol=stage.name)
    written = _write_surface(data, manifest.parent)
    data['review_surface'] = pin(written['review_page'])
    data['comparison_image'] = pin(written['comparison_image'])
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    actual = pin(manifest)
    presentation = None
    if data.get('native_review') and _app_review(data):
        report = _native_review(manifest, data)
        links = []
        for candidate in data['candidates']:
            screen = next((row for row in report['screens'] if row['key'].startswith(candidate['id'] + '.')), None)
            if not screen:
                raise ValueError('No verified Figma entry screen for ' + candidate['id'])
            link = f"https://www.figma.com/design/{report['file_key']}/?node-id={screen['id'].replace(':','-')}"
            links.append(f"[{candidate['title']} Figma]({link})")
        presentation = ' · '.join(links) + '\n\n디자인 시스템과 화면별 기획, 주석, 이동·복귀 동선을 검토해 주세요. '
        evidence = f"\n\n검토본 `{data['review_id']}` · `{actual['sha256']}`"
    if data.get('mode') == 'direct' and presentation:
        return {'manifest': str(manifest), 'draft_sha256': actual['sha256'],
                'workflow_state': data['workflow_state'], 'workflow_symbol': data['workflow_symbol'],
                'production_admitted': False, 'pending': 'Present the verified design and wait for explicit app approval.',
                'presentation': presentation + '앱 구현을 시작하려면 “시안 확정”이라고 답해 주세요. 수정할 점이 있으면 알려 주세요.' + evidence}
    if data.get('mode') == 'direct':
        return {'manifest': str(manifest), 'draft_sha256': actual['sha256'], 'packet_sha256': review_packet_sha256(data), 'workflow_state': data['workflow_state'],
                'workflow_symbol': data['workflow_symbol'], 'review_page': str(surface), 'production_admitted': False,
                'pending': 'Current native review and actual specific managed user instruction required.' if _figma_scope(data) else 'Actual specific managed user instruction required; run admit-direct.',
                'critique_evidence': 'current-artifact-linked-agent-critique', 'visual_quality': 'unverified'}
    if State(data['workflow_state']) != State.WAIT_SELECTION:
        return {'manifest': str(manifest), 'draft_sha256': actual['sha256'], 'packet_sha256': review_packet_sha256(data),
                'workflow_state': data['workflow_state'], 'workflow_symbol': data['workflow_symbol'],
                'review_page': str(surface), 'comparison_image': written['comparison_image'],
                'executed': ['validate-agent-review', 'write-exploratory-review-surface'],
                'pending': 'Actual native draft import/readback with annotations, foundations and prototype+return is required before human selection.'}
    question = f"Review {data['review_id']}\nManifest SHA256 {actual['sha256']}\n"
    question += f"Review surface {data['review_surface']['path']}\nComparison image {data['comparison_image']['path']}\n"
    question += '\n'.join(f"{c['id']}: {c['title']} · {c['sha256']}" for c in data['candidates'])
    question += '\nShow these actual candidate images and their review links together. Ask the human which exact candidate to carry forward, then wait. Reply with one candidate id; campaign type numbers or delegation are not style approval.\n'
    if presentation:
        choices = ' / '.join(c['id'] for c in data['candidates'])
        question = presentation + f'앱으로 구현할 안을 하나 골라 주세요. ({choices})'
        question += f"\n\n[검토 페이지]({data['review_surface']['path']}) · [시안 비교]({data['comparison_image']['path']})" + evidence
        question += ''.join(f"\n\n{c['id']} · {c['title']} · `{c['sha256']}`" for c in data['candidates'])
    (manifest.parent / 'selection-prompt.txt').write_text(question)
    return {'manifest': str(manifest), 'draft_sha256': actual['sha256'], 'workflow_state': data['workflow_state'],
            'workflow_symbol': data['workflow_symbol'], 'review_page': str(surface), 'comparison_image': written['comparison_image'],
            'question': str(manifest.parent / 'selection-prompt.txt'), 'executed': ['validate-agent-review', 'write-human-review-surface'],
            **({'presentation': question, 'production_admitted': False} if presentation else {}),
            'pending': 'Actual user choice; production remains barred.',
            'critique_evidence': 'current-artifact-linked-agent-critique' if 'mode' in data else 'legacy-prose-unverified',
            'visual_quality': 'unverified'}


def _require_fresh_decision(previous, human):
    if (human['path'] != previous.get('revoked_user_source_path')
            or human['prefix_length'] <= previous['after_user_prefix_length']):
        raise ValueError('A fresh actual user decision in the same conversation is required after revocation')


def record_selection(manifest, user_event, out):
    assert_workflow_sync()
    draft = validate_draft(manifest)
    if State(draft['data']['workflow_state']) != State.WAIT_SELECTION:
        raise ValueError('Current graph does not admit user selection from this phase')
    human, candidate = _human(draft, user_event)
    out = Path(out).absolute()
    if out != Path(manifest).absolute().parent / 'selection.json':
        raise ValueError('Selection must use the current review-owned selection.json endpoint')
    previous = json.loads(out.read_text()) if out.is_file() else None
    if previous and previous.get('schema') == 'figma-flow-design-selection-revocation-v1':
        _require_fresh_decision(previous, human)
    if previous and previous.get('schema') not in ('figma-flow-design-selection-v1', 'figma-flow-design-selection-revocation-v1'):
        raise ValueError('Refuse to overwrite foreign selection data')
    if previous and previous.get('schema') == 'figma-flow-design-selection-v1':
        old = previous.get('human', {})
        if previous.get('self_path') != str(out) or not Path(old.get('path', '')).resolve().is_relative_to(user_record_root().resolve()) or Path(old['path']).is_symlink():
            raise ValueError('Foreign/forged prior selection record')
        old_message = next((m for m in _messages(old['path']) if m['prefix_length'] == old.get('prefix_length')), None)
        if old_message is None or old_message['role'] != 'user' or old_message['prefix_sha256'] != old.get('prefix_sha256'):
            raise ValueError('Managed user history was rewritten; cannot replace approval from altered evidence')
        try:
            still_current = require_selected(out)
            if still_current['candidate_sha256'] == candidate['sha256']:
                return still_current
        except SelectionRequired:
            pass
    result = {'schema': 'figma-flow-design-selection-v1', 'self_path': str(out), 'draft': draft['draft'], 'candidate_id': candidate['id'],
              'candidate_sha256': candidate['sha256'], 'human': human, 'workflow_graph_sha256': workflow.graph_hash(),
              'workflow_state': State.SELECTED.value, 'workflow_symbol': State.SELECTED.name,
              'native_review': draft['data'].get('native_review'),
              'review_destination': draft['data']['review_destination'],
              'authority_boundary': 'Known managed user-turn record matched after exact presentation. Local CLI cannot cryptographically authenticate a person; host must have observed the actual user decision.'}
    # The human fact comes from parsed source records, never a caller-provided approval bool.
    def resolver(guard, evidence):
        if guard == Guard.HUMAN_SELECTION_CURRENT:
            _human(draft, user_event, expected=human)
            return VerifiedFact(guard, candidate['sha256'], human['prefix_sha256'], 'human')
        return _resolver(guard, evidence)
    stage = workflow.transition(State.WAIT_SELECTION, Event.SELECT, evidence={'draft': str(manifest)}, resolver=resolver)
    result['workflow_state'] = stage.value
    if previous:
        history = out.parent / 'history'
        history.mkdir(exist_ok=True)
        snapshot = history / (pin(out)['sha256'] + '.json')
        if not snapshot.exists():
            snapshot.write_bytes(out.read_bytes())
        if previous.get('schema') == 'figma-flow-design-selection-v1':
            invalidation = workflow.transition_result(State.SELECTED, Event.RESELECT, evidence={'draft': str(manifest)}, resolver=_resolver)
            result['invalidated_active_records'] = invalidation['invalidates']
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open('w' if previous else 'x') as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write('\n')
    return require_selected(out)


def require_selected(selection_path, project_root=None):
    try:
        assert_workflow_sync()
        if not selection_path:
            raise ValueError('Actual user-selected direction required before production')
        selection_pin = pin(selection_path)
        selection = json.loads(Path(selection_path).read_text())
        # Compare normalized lexical paths: a project manifest reaches the record as 'checks/001/../../review/selection.json'.
        if selection.get('self_path') != os.path.normpath(str(Path(selection_path).absolute())):
            raise ValueError('Archived/copied selection records are not the active review endpoint')
        if selection.get('schema') not in ('figma-flow-design-selection-v1', 'figma-flow-direct-design-admission-v1') or selection.get('workflow_graph_sha256') != workflow.graph_hash() or State(selection['workflow_state']) != State.SELECTED:
            raise ValueError('Unknown/stale selection state or graph')
        draft = validate_draft(current(selection['draft']))
        if Path(selection['self_path']) != Path(draft['draft']['path']).parent / 'selection.json':
            raise ValueError('Only the active review-owned selection.json endpoint is valid')
        direct = selection.get('schema') == 'figma-flow-direct-design-admission-v1'
        if direct:
            if selection.get('authority') != 'direct-user-instruction' or selection.get('packet_sha256') != review_packet_sha256(draft['data']):
                raise ValueError('Direct admission authority/mode/packet changed')
            human, candidate = _direct_human(draft, selection['human']['path'], expected=selection['human'])
            _direct_transition(draft, human, candidate)
        elif State(draft['data']['workflow_state']) != State.WAIT_SELECTION:
            raise ValueError('Direction selection no longer admitted by current review state')
        if not direct:
            human, candidate = _human(draft, selection['human']['path'], expected=selection['human'])
        if candidate['id'] != selection.get('candidate_id') or candidate['sha256'] != selection.get('candidate_sha256'):
            raise ValueError('Selected exact candidate/hash mismatch')
        if project_root and Path(project_root).resolve() != Path(draft['data']['project_root']).resolve():
            raise ValueError('Selection belongs to a different project')
        return {'authority': selection.get('authority', 'post-presentation-user-choice'), 'state': State.SELECTED.value, 'workflow_graph_sha256': workflow.graph_hash(), 'draft_path': str(current(selection['draft'])),
                'draft_sha256': selection['draft']['sha256'], 'selection_path': str(Path(selection_path).absolute()),
                'selection_sha256': selection_pin['sha256'], 'candidate_id': candidate['id'], 'candidate_sha256': candidate['sha256'],
                'product_graph': candidate['product_graph'], 'candidate': candidate, 'human': human,
                'review_destination': draft['data']['review_destination'], 'native_review': draft['data'].get('native_review')}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SelectionRequired(f'{State.WAIT_SELECTION.name}: {exc}') from exc


def guard_production(selection_path, *, event=Event.FREEZE_BATCH, batch=None, batch_path=None, asset_receipts=None, product_graph=None, native_readback=None, native_contract=None):
    try:
        selected = require_selected(selection_path)
        if product_graph and pin(product_graph)['sha256'] != selected['product_graph']['sha256']:
            raise ValueError('Production graph differs from exact user-selected candidate')
        evidence = {'selection': str(selection_path), 'batch': batch, 'batch_path': batch_path, 'asset_receipts': asset_receipts, 'native_readback': native_readback, 'native_contract': native_contract}
        if event == Event.FREEZE_BATCH:
            result = workflow.transition_result(State.SELECTED, event, evidence=evidence, resolver=_resolver)
        elif event == Event.GENERATE:
            result = workflow.transition_result(State.BATCH_FROZEN, event, evidence=evidence, resolver=_resolver)
        elif event == Event.HANDOFF_NATIVE:
            if selected['review_destination'] != 'figma' or not selected.get('native_review'):
                raise ValueError('Production native destination requires actual reviewed Figma draft before human choice')
            if batch_path or asset_receipts:
                if not batch_path or not asset_receipts:
                    raise ValueError('Both actual frozen batch and returned generated asset receipts required')
                workflow.transition_result(State.BATCH_FROZEN, Event.GENERATE, evidence=evidence, resolver=_resolver)
                result = workflow.transition_result(State.GENERATION, event, evidence=evidence, resolver=_resolver)
            else:
                result = workflow.transition_result(State.SELECTED, event, evidence=evidence, resolver=_resolver)
        elif event == Event.IMPLEMENT:
            _require_app_decision(selected)
            if native_readback or native_contract:
                if not native_readback or not native_contract:
                    raise ValueError('Both actual native readback and resolved strict contract required')
                guard_production(selection_path, event=Event.HANDOFF_NATIVE, batch_path=batch_path,
                                 asset_receipts=asset_receipts, product_graph=product_graph)
                result = workflow.transition_result(State.NATIVE, event, evidence=evidence, resolver=_resolver)
            elif batch_path or asset_receipts:
                if not batch_path or not asset_receipts:
                    raise ValueError('Both actual batch and returned asset files required')
                result = workflow.transition_result(State.GENERATION, event, evidence=evidence, resolver=_resolver)
            else:
                result = workflow.transition_result(State.SELECTED, event, evidence=evidence, resolver=_resolver)
        else:
            raise ValueError('Requested event lacks an executable normal verifier')
        return dict(selected, state=result['state'].value, invalidates=result['invalidates'], event=event.value,
                    effect_status='admitted-not-executed', executed=['verify-current-inputs-and-canonical-transition'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ImportError) as exc:
        if isinstance(exc, SelectionRequired):
            raise
        raise SelectionRequired(f'{State.WAIT_SELECTION.name}: {exc}') from exc


IMPLEMENTATION_NODE_TYPES = {'requirement', 'acceptance', 'code', 'test', 'reference'}
IMPLEMENTATION_MUTABLE_FIELDS = {'status', 'source'}


def implementation_fidelity_errors(selected_graph, implementation_graph):
    """Ways an implementation graph departs from the exact user-selected direction.

    The implementation may only add coverage (requirement/acceptance/code/test/reference nodes and edges
    touching them) and update `status`/`source` of selected nodes. Everything the human reviewed —
    every selected node's other fields, every selected edge, design foundations and the draft prototype —
    must be identical.
    """
    errors = []
    selected_nodes = {n.get('id'): n for n in selected_graph.get('nodes', [])}
    implemented_nodes = {n.get('id'): n for n in implementation_graph.get('nodes', []) if isinstance(n, dict)}
    for identity, node in selected_nodes.items():
        other = implemented_nodes.get(identity)
        if other is None:
            errors.append(f'selected node removed: {identity}')
            continue
        for field in sorted((set(node) | set(other)) - IMPLEMENTATION_MUTABLE_FIELDS):
            if node.get(field) != other.get(field):
                errors.append(f'selected node {identity} changed field {field}')
    for identity, node in implemented_nodes.items():
        if identity not in selected_nodes and node.get('type') not in IMPLEMENTATION_NODE_TYPES:
            errors.append(f'implementation may only add {"/".join(sorted(IMPLEMENTATION_NODE_TYPES))} nodes, not {node.get("type")}: {identity}')
    key = lambda e: (e.get('from'), e.get('to'), e.get('type'))
    selected_edges = {key(e) for e in selected_graph.get('edges', [])}
    implemented_edges = {key(e) for e in implementation_graph.get('edges', []) if isinstance(e, dict)}
    for edge in sorted(selected_edges - implemented_edges, key=str):
        errors.append(f'selected edge removed: {edge[0]} -[{edge[2]}]-> {edge[1]}')
    for edge in sorted(implemented_edges - selected_edges, key=str):
        if edge[0] in selected_nodes and edge[1] in selected_nodes:
            errors.append(f'new edge between selected nodes: {edge[0]} -[{edge[2]}]-> {edge[1]}')
    for field in sorted(set(selected_graph) | set(implementation_graph)):
        if field in ('nodes', 'edges', 'stage', 'scope'):
            continue
        if selected_graph.get(field) != implementation_graph.get(field):
            errors.append(f'selected graph field changed: {field}')
    return errors


def require_implementation_selection(selection_path, product_graph):
    selected = require_selected(selection_path)
    if pin(product_graph)['sha256'] == selected['product_graph']['sha256']:
        return selected
    errors = implementation_fidelity_errors(read(selected['product_graph']), decode_json(Path(product_graph).read_text()))
    if errors:
        raise SelectionRequired('Implementation graph differs from exact user-selected candidate: ' + '; '.join(errors[:6]))
    return selected


def _require_app_decision(selected):
    draft = read({'path': selected['draft_path'], 'sha256': selected['draft_sha256']})
    require_app_allowed(current(draft['brief']).read_text())
    if selected['review_destination'] == 'figma':
        if not _app_review(draft):
            raise SelectionRequired(f'{State.WAIT_SELECTION.name}: design-only scope cannot authorize an app. Review the updated implementation brief.')
        if not selected.get('native_review') or (draft.get('mode') == 'direct' and not selected['human'].get('approval')):
            raise SelectionRequired('Current reviewed Figma flow and a later design decision are required')


def validate_project_selection(selection_path, product_graph, brief_path):
    selected = require_implementation_selection(selection_path, product_graph)
    draft = read({'path': selected['draft_path'], 'sha256': selected['draft_sha256']})
    if pin(brief_path)['sha256'] != draft['brief']['sha256']:
        raise SelectionRequired(f'{State.WAIT_SELECTION.name}: current brief differs from the exact user-reviewed request')
    from review_destination import resolve
    graph = decode_json(Path(product_graph).read_text())
    graph_requires = bool(graph.get('requires_figma')) or any(n.get('type') == 'figma' for n in graph.get('nodes', []))
    resolve(current(draft['brief']).read_text(), explicit=selected['review_destination'], graph_requires=graph_requires)
    return selected


def admit_implementation(selection_path, product_graph, brief_path):
    selected = validate_project_selection(selection_path, product_graph, brief_path)
    _require_app_decision(selected)
    return selected


def require_app_allowed(brief):
    if implementation_excluded(brief):
        raise SelectionRequired(f'{State.WAIT_SELECTION.name}: app generation is paused or excluded by the current brief')


def require_non_app_scope(brief):
    require_app_allowed(brief)
    if requires_figma_first(brief):
        raise SelectionRequired(f'{State.WAIT_SELECTION.name}: a design-to-app request cannot use technical scope')


def reselect(selection_path):
    selected = require_selected(selection_path)
    path = Path(selection_path).absolute()
    previous = json.loads(path.read_text())
    result = workflow.transition_result(State.SELECTED, Event.RESELECT,
        evidence={'draft': selected['draft_path']}, resolver=_resolver)
    history = path.parent / 'history'
    history.mkdir(exist_ok=True)
    snapshot = history / (selected['selection_sha256'] + '.json')
    if not snapshot.exists():
        snapshot.write_bytes(path.read_bytes())
    # Drop active downstream references, preserve immutable historic evidence; never delete artwork.
    record = {'schema': 'figma-flow-design-selection-revocation-v1', 'self_path': str(path),
              'workflow_graph_sha256': workflow.graph_hash(), 'workflow_state': result['state'].value,
              'workflow_symbol': result['state'].name, 'draft': previous['draft'],
              'after_user_prefix_length': Path(selected['human']['path']).stat().st_size,
              'revoked_user_source_path': selected['human']['path'],
              'invalidated_active_records': result['invalidates'], 'archived_selection': pin(snapshot)}
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n')
    return record


def admit_native_draft(manifest_path):
    assert_workflow_sync()
    result = validate_draft(manifest_path, require_native_review=False)
    data = result['data']
    if not _figma_scope(data):
        raise ValueError('Native draft action requires explicitly requested native review destination')
    state = State(data['workflow_state'])
    if state == State.SELECTION_READY:
        stage = workflow.transition(state, Event.PREPARE_NATIVE_DRAFT,
            evidence={'draft': str(manifest_path)}, resolver=_resolver)
    elif state == State.NATIVE_REVIEW_PENDING:
        stage = state
    else:
        raise ValueError('Native draft preparation is not admitted from current graph phase')
    return {'state': stage.value, 'workflow_symbol': stage.name, 'workflow_graph_sha256': workflow.graph_hash(),
            'packet_sha256': review_packet_sha256(data), 'manifest': result['draft'], 'candidates': data['candidates'],
            'scope': 'exploratory-only', 'production_admitted': False, 'effect_status': 'admitted-not-executed'}


def verify_native_review(manifest_path, readback_path):
    assert_workflow_sync()
    manifest_path = Path(manifest_path).absolute()
    result = validate_draft(manifest_path, require_native_review=False)
    data = result['data']
    if State(data['workflow_state']) != State.NATIVE_REVIEW_PENDING or not _figma_scope(data):
        raise ValueError('Only requested pending native review can admit actual readback')
    report = _native_review(manifest_path, data, readback_path)
    data['native_review'] = {'readback': pin(readback_path), 'packet_sha256': review_packet_sha256(data),
                             'report': report, 'evidence_boundary': 'Supplied actual native getter evidence; not automatic prototype playback or platform-origin authentication.'}
    stage = State.NATIVE_REVIEW_PENDING if data.get('mode') == 'direct' else workflow.transition(State.NATIVE_REVIEW_PENDING, Event.REQUEST_SELECTION,
        evidence={'draft': str(manifest_path), 'draft_data': data, 'native_readback': str(readback_path)}, resolver=_resolver)
    data.update(workflow_state=stage.value, workflow_symbol=stage.name)
    written = _write_surface(data, manifest_path.parent)
    data['review_surface'], data['comparison_image'] = pin(written['review_page']), pin(written['comparison_image'])
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    return review_draft(manifest_path, data['agent_review']['path'])


def _direct_human(draft, source, *, expected=None):
    """Recognize a literal specific instruction, never manufacture a candidate choice."""
    from design_intent import direction_mode, authoring_excluded, authoring_held, authoring_requested, native_excluded
    data = draft['data']
    if data.get('mode') != 'direct' or len(data['candidates']) != 1:
        raise ValueError('Direct instruction requires the exact one-direction protocol')
    instruction = data.get('direct_instruction') or {}
    request = instruction.get('request_text')
    if not isinstance(request, str) or not request.strip() or not authoring_requested(request) or direction_mode(request)['mode'] != 'direct':
        raise ValueError('Actual specific design request required; generic continuation is not authority')
    if re.search(r'\b(?:if|whenever)\s+(?:the\s+)?(?:user|request|brief|direction)\b|(?:workflow|comparison|direction)\s+policy|구체적.{0,8}(?:이면|경우)', request, re.I):
        raise ValueError('A conditional workflow policy is not a product design instruction')
    if _figma_scope(data) and native_excluded(request):
        raise ValueError('Current user instruction excludes native Figma work')
    if request not in current(data['brief']).read_text():
        raise ValueError('Literal direct request must occur in the current brief')
    candidate = data['candidates'][0]
    anchors = instruction.get('anchors', [])
    roles = {a.get('artifact') for a in anchors}
    if 'brief' not in roles or not roles <= {'brief', 'source', 'reference'}:
        raise ValueError('Direct request needs current brief lineage; source/reference anchors are optional')
    for anchor in anchors:
        role, excerpt = anchor['artifact'], anchor.get('excerpt')
        record = data['brief'] if role == 'brief' else candidate['source'] if role == 'source' else anchor.get('record')
        artifact = current(record)
        if not artifact.resolve().is_relative_to(Path(data['project_root']).resolve()):
            raise ValueError('Direct instruction reference escapes declared project root')
        if role == 'reference' and excerpt is None:
            continue
        if not isinstance(excerpt, str) or not excerpt.strip() or excerpt not in artifact.read_text():
            raise ValueError('Direct instruction anchor missing from current artifact')
        if role == 'brief' and request not in excerpt:
            raise ValueError('Brief anchor must include the literal actual design request')
    path = Path(source).absolute()
    if not path.resolve().is_relative_to(user_record_root().resolve()) or path.is_symlink() or not path.is_file():
        raise ValueError('Actual managed user-turn evidence required; self-written approval declarations are not admitted')
    if _app_review(data):
        return _app_human(draft, path, expected, request=request)
    answer, recorded = None, None
    for message in _messages(path):
        if message['role'] != 'user':
            continue
        text = message['text']
        if authoring_held(text) or (_figma_scope(data) and native_excluded(text)):
            answer, recorded = None, None
        elif text.strip() == request.strip():
            answer = message
            if expected and message['prefix_length'] == expected.get('prefix_length'):
                recorded = message
        elif (authoring_excluded(text) or direction_mode(text)['mode'] in ('direct', 'compare')
              or re.search(r'\b(?:instead|actually|change)\b|대신|바꿔|수정해', text, re.I)):
            answer, recorded = None, None
    if answer is None or (expected is not None and recorded is None):
        raise ValueError('No actual current managed user instruction matches the literal product request')
    answer = recorded if expected is not None else answer
    result = {'path': str(path), 'prefix_length': answer['prefix_length'], 'prefix_sha256': answer['prefix_sha256'],
              'text_sha256': hashlib.sha256(answer['text'].encode()).hexdigest(), 'candidate_id': candidate['id']}
    if expected is not None and result != expected:
        raise ValueError('Direct user instruction or design approval changed')
    return result, candidate


def _direct_transition(draft, human, candidate):
    data = draft['data']
    def resolver(guard, evidence):
        if guard == Guard.DIRECT_INSTRUCTION_CURRENT:
            return VerifiedFact(guard, candidate['sha256'], human.get('approval', human)['prefix_sha256'], 'human')
        return _resolver(guard, evidence)
    return workflow.transition(State(data['workflow_state']), Event.ADMIT_DIRECT,
                               evidence={'draft': draft['draft']['path']}, resolver=resolver)


def record_direct_admission(manifest, user_event, out):
    assert_workflow_sync()
    draft = validate_draft(manifest)
    human, candidate = _direct_human(draft, user_event)
    stage = _direct_transition(draft, human, candidate)
    out = Path(out).absolute()
    if out != Path(manifest).absolute().parent / 'selection.json':
        raise ValueError('Admission must use current review-owned selection.json endpoint')
    if out.is_symlink():
        raise ValueError('Admission endpoint must not be a symlink')
    previous_bytes = out.read_bytes() if out.exists() else None
    previous_identity = None
    if previous_bytes is not None:
        info = out.lstat()
        if not out.is_file():
            raise ValueError('Admission endpoint must be a regular file')
        previous_identity = (info.st_dev, info.st_ino)
    previous = json.loads(previous_bytes) if previous_bytes is not None else None
    revoked = previous and previous.get('schema') == 'figma-flow-design-selection-revocation-v1'
    if revoked:
        if previous.get('self_path') != str(out) or previous.get('draft') != draft['draft'] or previous.get('workflow_graph_sha256') != workflow.graph_hash():
            raise ValueError('Foreign or stale direct admission revocation')
        _require_fresh_decision(previous, human)
    elif previous:
        admitted = require_selected(out)
        if admitted['candidate_sha256'] != candidate['sha256'] or admitted['authority'] != 'direct-user-instruction':
            raise ValueError('Existing admission must be explicitly revoked before replacement')
        return admitted
    result = {'schema': 'figma-flow-direct-design-admission-v1', 'authority': 'direct-user-instruction',
              'self_path': str(out), 'draft': draft['draft'], 'packet_sha256': review_packet_sha256(draft['data']),
              'candidate_id': candidate['id'], 'candidate_sha256': candidate['sha256'], 'human': human,
              'workflow_graph_sha256': workflow.graph_hash(), 'workflow_state': stage.value, 'workflow_symbol': stage.name,
              'review_destination': draft['data']['review_destination'], 'native_review': draft['data'].get('native_review'),
              'authority_boundary': 'Actual managed product instruction; no assertion of a comparative choice. Local source provenance is not cryptographic human authentication.'}
    _persist_admission(out, result, replace_identity=previous_identity if revoked else None,
                       replace_bytes=previous_bytes if revoked else None)
    return require_selected(out)


def normalize_layer_containers(fixture):
    """Validate a declared container tree without inventing groups or combinations."""
    if not isinstance(fixture, dict):
        raise ValueError('layer fixture required')
    layers = fixture.get('layers')
    containers = fixture.get('containers')
    if not isinstance(layers, list) or not isinstance(containers, list):
        raise ValueError('layers and containers are required')
    finite = lambda value: isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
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
    result = json.loads(json.dumps(fixture))
    result['containers'] = [json.loads(json.dumps(by_key[item['key']])) for item in ordered]
    return result


def _finite_number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


DESKTOP_GRID_MIN_WIDTH = 1024
TABLET_GRID_MIN_WIDTH = 640


def default_layout_grids(width):
    """Return canonical responsive column + 8px spatial grids for a screen width."""
    if not _finite_number(width) or width <= 0:
        return []
    if width >= DESKTOP_GRID_MIN_WIDTH:
        return [
            {'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 12, 'gutterSize': 24, 'offset': 64, 'visible': True},
            {'pattern': 'GRID', 'sectionSize': 8, 'visible': False},
        ]
    if width >= TABLET_GRID_MIN_WIDTH:
        return [
            {'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 8, 'gutterSize': 20, 'offset': 32, 'visible': True},
            {'pattern': 'GRID', 'sectionSize': 8, 'visible': False},
        ]
    return [
        {'pattern': 'COLUMNS', 'alignment': 'STRETCH', 'count': 4, 'gutterSize': 16, 'offset': 16, 'visible': True},
        {'pattern': 'GRID', 'sectionSize': 8, 'visible': False},
    ]


def normalize_layout_grids(raw_grids, width=None):
    """Normalize and validate screen layout_grids definitions."""
    if raw_grids is None:
        return default_layout_grids(width)
    if not isinstance(raw_grids, list):
        raise ValueError('layout_grids must be a list')
    normalized = []
    for entry in raw_grids:
        if not isinstance(entry, dict):
            raise ValueError('layout_grids entry must be an object')
        pattern = entry.get('pattern')
        if pattern is None:
            pattern = 'GRID' if ('sectionSize' in entry or 'size' in entry) and 'count' not in entry and 'columns' not in entry else 'COLUMNS'
        if not isinstance(pattern, str):
            raise ValueError('layout_grids pattern must be string')
        pattern = pattern.upper()
        if pattern not in {'COLUMNS', 'ROWS', 'GRID'}:
            raise ValueError(f'Unsupported layout_grids pattern: {pattern}')
        visible = entry.get('visible', pattern != 'GRID')
        if not isinstance(visible, bool):
            raise ValueError('layout_grids visible must be boolean')
        row = {'pattern': pattern, 'visible': visible}
        if 'color' in entry:
            color = entry['color']
            if not isinstance(color, dict) or any(not _finite_number(color.get(ch)) or color[ch] < 0 or color[ch] > 1 for ch in ('r', 'g', 'b', 'a')):
                raise ValueError('layout_grids color must contain normalized r/g/b/a floats in [0, 1]')
            row['color'] = {ch: float(color[ch]) for ch in ('r', 'g', 'b', 'a')}
        if pattern == 'GRID':
            section_size = entry.get('sectionSize', entry.get('size', 8))
            if not _finite_number(section_size) or section_size <= 0:
                raise ValueError('layout_grids GRID sectionSize must be finite > 0')
            row['sectionSize'] = section_size
        else:
            count = entry.get('count', entry.get('columns'))
            if type(count) is not int or count < 1:
                raise ValueError(f'layout_grids {pattern} requires positive integer count')
            alignment = entry.get('alignment', 'STRETCH')
            if not isinstance(alignment, str) or alignment.upper() not in {'MIN', 'MAX', 'CENTER', 'STRETCH'}:
                raise ValueError(f'Unsupported layout_grids alignment: {alignment}')
            alignment = alignment.upper()
            gutter = entry.get('gutterSize', entry.get('gutter', 16))
            offset = entry.get('offset', entry.get('margin', 0))
            if not _finite_number(gutter) or gutter < 0 or not _finite_number(offset) or offset < 0:
                raise ValueError(f'layout_grids {pattern} gutterSize and offset must be finite >= 0')
            row.update({'alignment': alignment, 'count': count, 'gutterSize': gutter, 'offset': offset})
            if alignment != 'STRETCH':
                section_size = entry.get('sectionSize', entry.get('size'))
                if not _finite_number(section_size) or section_size <= 0:
                    raise ValueError(f'layout_grids {pattern} alignment {alignment} requires positive sectionSize')
                row['sectionSize'] = section_size
        normalized.append(row)
    return normalized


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
        if container.get('kind') == 'frame' and has_valid_box:
            computed = list(box)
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
        if item_id in by_layer:
            row = by_layer[item_id]
            if _finite_number(row.get('x')) and _finite_number(row.get('y')):
                row['x'] += dx
                row['y'] += dy
                cached = box_cache.get(item_id)
                if cached is not None:
                    cached[0] = row['x']
                    cached[1] = row['y']
            return
        if item_id not in by_container:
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
            existing = item_box(key)
            if existing is not None:
                queue_shift(key, ox - existing[0], oy - existing[1])

    for container in reversed(order):
        key = container.get('key', '')
        shift = pending_shift.get(key)
        if not shift:
            continue
        dx, dy = shift
        if dx == 0 and dy == 0:
            continue
        if isinstance(container.get('origin'), list) and len(container['origin']) == 2 and all(_finite_number(v) for v in container['origin']):
            container['origin'] = [container['origin'][0] + dx, container['origin'][1] + dy]
        if isinstance(container.get('box'), list) and len(container['box']) == 4 and all(_finite_number(v) for v in container['box']):
            container['box'] = [container['box'][0] + dx, container['box'][1] + dy, container['box'][2], container['box'][3]]
        for child_id in container.get('children') or ():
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
