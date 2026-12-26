#!/usr/bin/env python3
"""Admit visible exploratory directions and exact human selection before production.

No hooks, GUI automation, shell evaluation, default choice or automatic approval.
Known managed transcript records are recognized locally, not cryptographic identity proof.
"""
import hashlib
if __package__:
    from .graph_document import canonical_sha256, decode_json
else:
    from graph_document import canonical_sha256, decode_json

import json
import os
from pathlib import Path
import re
import shutil
import uuid

import workflow
from design_intent import authoring_requested, direction_mode, implementation_excluded, requires_figma_first
from workflow import State, Event, Guard, VerifiedFact
import private_io
import runtime_limits


DIRECT_ADMISSION_SCHEMA = 'draftmaru-direct-design-admission-v1'
REVOCATION_SCHEMA = 'draftmaru-design-selection-revocation-v1'

from directions_native_review import (
    Source, _app_review, _candidate,
    _figma_scope, _layout_signature, _native_review, _no_assets,
    _product_graph_errors, admit_native_draft, default_layout_grids, normalize_layer_containers,
    normalize_layout_grids, solve_container_geometry, verify_asset_pack, verify_native,
    verify_native_review,
)
from directions_transcript import (
    _direct_human,
    _direct_transition, _human, _messages,
    _persist_admission, _require_fresh_decision,
    precheck_direct_authority, record_direct_admission, NOT_A_DIRECT_REQUEST,
)

class SelectionRequired(ValueError):
    def __init__(self, message, state=None):
        super().__init__(message)
        self.state = state


def assert_workflow_sync():
    import sync_workflow
    if sync_workflow.check() or digest(workflow.load_graph()) != workflow.graph_hash():
        raise ValueError('Canonical workflow/generated consumers drift; run sync_workflow.py and restart the command')


def digest(value):
    return canonical_sha256(value, ensure_ascii=False)


def _write_record(path, record):
    """Replace a review record in one step, so that a failed write leaves the earlier one."""
    private_io.atomic_write(path, (json.dumps(record, ensure_ascii=False, indent=2) + '\n').encode(), mode=0o644)


def _archive(path):
    """Keep the current selection in history/ under its own hash."""
    history = path.parent / 'history'
    history.mkdir(exist_ok=True)
    snapshot = history / (pin(path)['sha256'] + '.json')
    private_io.atomic_write(snapshot, path.read_bytes(), mode=0o644)
    return snapshot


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
    if not isinstance(data, dict) or data.get('schema') != 'draftmaru-design-directions-v1':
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


def review_packet_sha256(data):
    keys = ('review_id', 'workflow_graph_sha256', 'project_root', 'brief', 'research', 'content', 'candidates', 'agent_review', 'review_destination', 'native_target', 'native_layout')
    if 'mode' in data:
        keys += ('mode', 'direct_instruction')
    return digest({key: data.get(key) for key in keys})


def validate_draft(path, *, require_agent_review=True, _data=None, require_native_review=True, _recorded=True):
    path = Path(path).absolute()
    data = _data if _data is not None else json.loads(path.read_text())
    if data.get('schema') != 'draftmaru-design-directions-v1' or data.get('workflow_graph_sha256') != workflow.graph_hash():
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
        design_critique.validate(data, review, current, digest, _recorded)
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


def user_record_root(source):
    """The folder in which the host that wrote this conversation keeps its records."""
    claude = Path.home() / '.claude/projects'
    return claude if Path(source).resolve().is_relative_to(claude.resolve()) else Path.home() / '.codex/sessions'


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
    from review_destination import resolve, unclear
    graph_requires = any(read(c['product_graph']).get('requires_figma') or any(n.get('type') == 'figma' for n in read(c['product_graph']).get('nodes', [])) for c in candidates)
    stated = review_destination or source.get('review_destination')
    destination = resolve(current(brief_pin).read_text(), explicit=stated, graph_requires=bool(graph_requires))
    doubt = None if stated else unclear(current(brief_pin).read_text())
    open_points = [{'topic': 'destination', 'option': '--review-destination', 'reason': f'{doubt}. This draft uses {destination}.'}] if doubt else []
    data = {'schema': 'draftmaru-design-directions-v1', 'revision': 1, 'review_id': str(uuid.uuid4()),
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
            request = (data['direct_instruction'] or {}).get('request_text')
            if isinstance(request, str) and not (authoring_requested(request) and direction_mode(request)['mode'] == 'direct'):
                open_points.append({'topic': 'mode', 'option': '--mode', 'reason': NOT_A_DIRECT_REQUEST})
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
    try:
        _write_record(manifest, data)
        surface = _write_surface(data, out)
    except BaseException:
        # This call made the folder, and the same --out must work again.
        shutil.rmtree(out, ignore_errors=True)
        raise
    if judgement:
        return review_draft(manifest, judgement)
    return {'manifest': str(manifest), 'workflow_state': stage.value, 'workflow_symbol': stage.name,
            **({'unclear': open_points} if open_points else {}),
            'draft_content_sha256': digest(candidates), 'comparison_image': surface['comparison_image'],
            'executed': ['validate-existing-visible-candidates', 'write-exploratory-gallery'],
            'next_action': 'Agent must inspect actual images/notes/palette, record concrete judgement, then run review. No production.'}


# The final message of an app review, in the language that the graph declares. Each text names an answer that admit-direct accepts.
APPROVAL_TEXT = {
    'ko': {'check': '디자인 시스템과 화면별 기획, 주석, 이동·복귀 동선을 검토해 주세요.', 'review': '검토본', 'page': '검토 페이지', 'image': '시안 비교',
           'approve': '앱 구현을 시작하려면 “시안 확정”이라고 답해 주세요. 수정할 점이 있으면 알려 주세요.', 'choose': '앱으로 구현할 안을 하나 골라 주세요.'},
    'en': {'check': 'Please check the design system, the plan and notes of each screen, and the way there and back.', 'review': 'Review', 'page': 'Review page', 'image': 'Comparison',
           'approve': 'To start the app, answer “Approve design”. If something needs a change, say what.', 'choose': 'Choose one design to build as the app.'},
    'ja': {'check': 'デザインシステム、画面ごとの仕様と注釈、画面の移動と戻り方を確認してください。', 'review': 'レビュー', 'page': 'レビューページ', 'image': '案の比較',
           'approve': 'アプリの実装を始めるには「デザイン確定」と答えてください。直したい点があれば教えてください。', 'choose': 'アプリにする案を一つ選んでください。'},
}


def review_draft(manifest, judgement):
    manifest = Path(manifest).absolute()
    data = validate_draft(manifest, require_agent_review=False)['data']
    if State(data['workflow_state']) not in (State.SELECTION_READY, State.NATIVE_REVIEW_PENDING, State.WAIT_SELECTION):
        raise ValueError('Review cannot bypass the canonical candidate phase')
    record = pin(judgement)
    recorded = data.get('agent_review') == record
    if 'mode' in data and not recorded:
        import design_critique
        design_critique.refuse_new_legacy(read(record))
    data['agent_review'] = record
    # A gallery is an exploratory artifact, never production or approval.
    surface = manifest.parent / 'review.html'
    gallery = _gallery(data, manifest.parent)
    data['review_surface'] = {'path': str(surface), 'sha256': hashlib.sha256(gallery.encode()).hexdigest()}
    # Validate jury and current files before changing the owned manifest.
    written = _write_surface(data, manifest.parent)
    data['review_surface'] = pin(written['review_page'])
    data['comparison_image'] = pin(written['comparison_image'])
    validate_draft(manifest, _data=data, _recorded=recorded)
    if State(data['workflow_state']) == State.SELECTION_READY and (_figma_scope(data) or data.get('mode') != 'direct'):
        event = Event.PREPARE_NATIVE_DRAFT if _figma_scope(data) else Event.REQUEST_SELECTION
        stage = workflow.transition(State.SELECTION_READY, event,
            evidence={'draft': str(manifest), 'draft_data': data}, resolver=_resolver)
        data.update(workflow_state=stage.value, workflow_symbol=stage.name)
    written = _write_surface(data, manifest.parent)
    data['review_surface'] = pin(written['review_page'])
    data['comparison_image'] = pin(written['comparison_image'])
    _write_record(manifest, data)
    actual = pin(manifest)
    presentation, shown = None, ''
    app_review = _app_review(data)
    if data.get('native_review') and (app_review or data.get('mode') == 'compare'):
        report = _native_review(manifest, data)
        links = []
        for candidate in data['candidates']:
            screen = next((row for row in report['screens'] if row['key'].startswith(candidate['id'] + '.')), None)
            if not screen:
                raise ValueError('No verified Figma entry screen for ' + candidate['id'])
            link = f"https://www.figma.com/design/{report['file_key']}/?node-id={screen['id'].replace(':','-')}"
            links.append(f"[{candidate['title']} Figma]({link})")
        shown = ' · '.join(links) + '\n\n'
    if shown and app_review:
        from direction_review_surface import review_locale
        words = APPROVAL_TEXT[review_locale(data)]
        presentation = shown + words['check'] + ' '
        evidence = f"\n\n{words['review']} `{data['review_id']}` · `{actual['sha256']}`"
    if data.get('mode') == 'direct' and presentation:
        return {'manifest': str(manifest), 'draft_sha256': actual['sha256'],
                'workflow_state': data['workflow_state'], 'workflow_symbol': data['workflow_symbol'],
                'production_admitted': False, 'pending': 'Present the verified design and wait for explicit app approval.',
                'presentation': presentation + words['approve'] + evidence}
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
    question = shown + f"Review {data['review_id']}\nManifest SHA256 {actual['sha256']}\n"
    question += f"Review surface {data['review_surface']['path']}\nComparison image {data['comparison_image']['path']}\n"
    question += '\n'.join(f"{c['id']}: {c['title']} · {c['sha256']}" for c in data['candidates'])
    question += '\nShow these actual candidate images and their review links together. Ask the human which exact candidate to carry forward, then wait. Reply with one candidate id; campaign type numbers or delegation are not style approval.\n'
    if presentation:
        choices = ' / '.join(c['id'] for c in data['candidates'])
        question = presentation + f"{words['choose']} ({choices})"
        question += f"\n\n[{words['page']}]({data['review_surface']['path']}) · [{words['image']}]({data['comparison_image']['path']})" + evidence
        question += ''.join(f"\n\n{c['id']} · {c['title']} · `{c['sha256']}`" for c in data['candidates'])
    (manifest.parent / 'selection-prompt.txt').write_text(question)
    return {'manifest': str(manifest), 'draft_sha256': actual['sha256'], 'workflow_state': data['workflow_state'],
            'workflow_symbol': data['workflow_symbol'], 'review_page': str(surface), 'comparison_image': written['comparison_image'],
            'question': str(manifest.parent / 'selection-prompt.txt'), 'executed': ['validate-agent-review', 'write-human-review-surface'],
            **({'presentation': question, 'production_admitted': False} if presentation else {}),
            'pending': 'Actual user choice; production remains barred.',
            'critique_evidence': 'current-artifact-linked-agent-critique' if 'mode' in data else 'legacy-prose-unverified',
            'visual_quality': 'unverified'}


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
    if previous and previous.get('schema') == 'draftmaru-design-selection-revocation-v1':
        _require_fresh_decision(previous, human)
    if previous and previous.get('schema') not in ('draftmaru-design-selection-v1', 'draftmaru-design-selection-revocation-v1'):
        raise ValueError('Refuse to overwrite foreign selection data')
    if previous and previous.get('schema') == 'draftmaru-design-selection-v1':
        old = previous.get('human', {})
        if previous.get('self_path') != str(out) or not Path(old.get('path', '')).resolve().is_relative_to(user_record_root(old.get('path', '')).resolve()) or Path(old['path']).is_symlink():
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
    result = {'schema': 'draftmaru-design-selection-v1', 'self_path': str(out), 'draft': draft['draft'], 'candidate_id': candidate['id'],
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
        _archive(out)
        if previous.get('schema') == 'draftmaru-design-selection-v1':
            invalidation = workflow.transition_result(State.SELECTED, Event.RESELECT, evidence={'draft': str(manifest)}, resolver=_resolver)
            result['invalidated_active_records'] = invalidation['invalidates']
    out.parent.mkdir(parents=True, exist_ok=True)
    if not previous and os.path.lexists(out):
        raise FileExistsError(f'Another selection appeared at {out}')
    _write_record(out, result)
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
        if selection.get('schema') not in ('draftmaru-design-selection-v1', 'draftmaru-direct-design-admission-v1') or selection.get('workflow_graph_sha256') != workflow.graph_hash() or State(selection['workflow_state']) != State.SELECTED:
            raise ValueError('Unknown/stale selection state or graph')
        draft = validate_draft(current(selection['draft']))
        if Path(selection['self_path']) != Path(draft['draft']['path']).parent / 'selection.json':
            raise ValueError('Only the active review-owned selection.json endpoint is valid')
        direct = selection.get('schema') == 'draftmaru-direct-design-admission-v1'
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
            raise SelectionRequired('Current reviewed prototype flow and a later design decision are required')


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
    snapshot = _archive(path)
    # Drop active downstream references, preserve immutable historic evidence; never delete artwork.
    record = {'schema': 'draftmaru-design-selection-revocation-v1', 'self_path': str(path),
              'workflow_graph_sha256': workflow.graph_hash(), 'workflow_state': result['state'].value,
              'workflow_symbol': result['state'].name, 'draft': previous['draft'],
              'after_user_prefix_length': Path(selected['human']['path']).stat().st_size,
              'revoked_user_source_path': selected['human']['path'],
              'invalidated_active_records': result['invalidates'], 'archived_selection': pin(snapshot)}
    _write_record(path, record)
    return record
