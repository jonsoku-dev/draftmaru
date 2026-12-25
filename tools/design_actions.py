#!/usr/bin/env python3
"""Execute bounded normal design actions; no eval, shell handlers, hooks or GUI automation."""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import json
from pathlib import Path
import sys

import design_directions as directions
import local_endpoint
import workflow
from workflow import State


def _cause(exc):
    """A short machine-readable category for the blocked reason."""
    message = str(exc)
    if isinstance(exc, ImportError) and (getattr(exc, 'name', '') or '').split('.')[0] == 'PIL':
        return 'missing-dependency'
    if isinstance(exc, QualityBlocked):
        return 'design-quality'
    if isinstance(exc, directions.SelectionRequired):
        return 'selection-required'
    if 'Canonical workflow/generated consumers drift' in message:
        return 'workflow-drift'
    if message.startswith('Stale/missing input hash'):
        return 'stale-input'
    if 'COLOR consumer' in message:
        return 'unused-color-role'
    return 'invalid-input'


class QualityBlocked(ValueError):
    """Objective design quality errors; nothing is packaged."""

    def __init__(self, message, report_path):
        super().__init__(message)
        self.report_path = report_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    draft = actions.add_parser('draft')
    for name in ('project', 'brief', 'research', 'from-existing', 'out'):
        draft.add_argument('--' + name, type=Path, required=True)
    draft.add_argument('--mode', choices=('direct', 'compare'))
    draft.add_argument('--judgement', type=Path)
    draft.add_argument('--review-destination', choices=('local', 'figma'), help='Where the user wants the drafts. State it; the brief is only read when it is missing')
    draft.add_argument('--destination-words', help='Exact words of the brief that ask for this destination, when the check reads the brief differently')
    review = actions.add_parser('review')
    review.add_argument('--manifest', type=Path, required=True)
    review.add_argument('--judgement', type=Path, required=True)
    select = actions.add_parser('select')
    select.add_argument('--manifest', type=Path, required=True)
    select.add_argument('--user-event', type=Path, required=True)
    select.add_argument('--out', type=Path, required=True)
    direct = actions.add_parser('admit-direct')
    for name in ('manifest', 'user-event', 'out'):
        direct.add_argument('--' + name, type=Path, required=True)
    precheck = actions.add_parser('precheck-direct', help='Verify direct-design user authority before authoring')
    precheck.add_argument('--brief', type=Path, required=True)
    precheck.add_argument('--user-event', type=Path, required=True)
    precheck.add_argument('--request-text')
    precheck.add_argument('--review-destination', choices=('local', 'figma'), help='Default: figma')
    precheck.add_argument('--destination-words', help='Same as for draft')
    implement = actions.add_parser('admit-implementation', help='Revalidate the current decision before app creation')
    for name in ('selection', 'graph', 'brief'):
        implement.add_argument('--' + name, type=Path, required=True)
    validate = actions.add_parser('validate-selection')
    validate.add_argument('--selection', type=Path, required=True)
    generate = actions.add_parser('generate-requests')
    generate.add_argument('--selection', type=Path, required=True)
    generate.add_argument('--batch', type=Path, required=True)
    generate.add_argument('--requests', type=Path, required=True)
    reselect = actions.add_parser('reselect')
    reselect.add_argument('--selection', type=Path, required=True)
    prepare_native = actions.add_parser('prepare-native-review')
    prepare_native.add_argument('--manifest', type=Path, required=True)
    prepare_native.add_argument('--out', type=Path, required=True)
    prepare_native.add_argument('--register-night-demo', action='store_true')
    prepare_native.add_argument('--layout', type=Path)
    prepare_native.add_argument('--file-key')
    prepare_native.add_argument('--plugin-id')
    prepare_native.add_argument('--port', type=int, default=local_endpoint.DEFAULT_PORTS['draftReview'])
    prepare_native.add_argument('--strict', action='store_true')
    prepare_native.add_argument('--expert', action='store_true')
    prepare_native.add_argument('--aesthetic', action='store_true')
    status = actions.add_parser('status', help='Read-only: workflow state, input freshness and next events of a review')
    status.add_argument('--manifest', type=Path, required=True)
    status.add_argument('--selection', type=Path)
    status.add_argument('--readback', type=Path, help='Explicit path to the already verified readback outside the project')
    inspect = actions.add_parser('inspect-flow', help='Compare a captured screen graph with a saved native read. No writes.')
    inspect.add_argument('--graph', required=True, type=Path)
    inspect.add_argument('--readback', required=True, type=Path)
    inspect.add_argument('--baseline', type=Path, help='Earlier screen read for the same plan, file and page')
    inspect.add_argument('--change-notes', type=Path, help='Optional manual adjustments pinned to both reads')
    inspect.add_argument('--strict', action='store_true', help='Return 1 if any part of the captured flow needs attention')
    inspect.add_argument('--require-text-geometry', action='store_true',
                         help='Require measured text on every screen, including legacy reads. Implies --strict.')
    inspect.add_argument('--include-previews', action='store_true', help='Include the verified browser captures in the report')
    for command in (status, inspect):
        command.add_argument('--format', choices=('json', 'html'), default='json')
    quality = actions.add_parser('quality', help='Run the design quality gate on the native layout a review manifest pins')
    quality.add_argument('--manifest', type=Path, required=True)
    quality.add_argument('--out', type=Path)
    quality.add_argument('--strict', action='store_true')
    quality.add_argument('--expert', action='store_true')
    quality.add_argument('--aesthetic', action='store_true')
    native = actions.add_parser('verify-native-review')
    native.add_argument('--manifest', type=Path, required=True)
    native.add_argument('--readback', type=Path, required=True)
    graph = actions.add_parser('graph')
    graph.add_argument('--format', choices=('json', 'mermaid'), default='json')
    args = parser.parse_args(argv)
    try:
        if args.action not in ('graph', 'status', 'inspect-flow'):
            directions.assert_workflow_sync()
        if args.action == 'draft':
            result = directions.create_draft(args.project, args.brief, args.research, args.from_existing, args.out, judgement=args.judgement, review_destination=args.review_destination, destination_words=args.destination_words, mode=args.mode)
        elif args.action == 'review':
            result = directions.review_draft(args.manifest, args.judgement)
        elif args.action == 'admit-direct':
            result = directions.record_direct_admission(args.manifest, args.user_event, args.out)
        elif args.action == 'precheck-direct':
            result = directions.precheck_direct_authority(
                args.brief, args.user_event,
                request_text=args.request_text,
                review_destination=args.review_destination,
                destination_words=args.destination_words,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result['passed'] else 1
        elif args.action == 'select':
            result = directions.record_selection(args.manifest, args.user_event, args.out)
        elif args.action == 'admit-implementation':
            admitted = directions.admit_implementation(args.selection, args.graph, args.brief)
            result = {'candidate_id': admitted['candidate_id'], 'candidate_sha256': admitted['candidate_sha256'],
                      'selection_sha256': admitted['selection_sha256'], 'effect_status': 'admitted-not-executed'}
        elif args.action == 'validate-selection':
            result = directions.require_selected(args.selection)
        elif args.action == 'status':
            result = directions.status(args.manifest, args.selection, readback_path=args.readback)
            if args.format == 'html':
                from review_reports import render_status
                print(render_status(result))
                return 0
        elif args.action == 'inspect-flow':
            from flow_inspection import inspect_flow
            from review_reports import flow_has_issues, render_flow
            result = inspect_flow(args.graph, args.readback, include_previews=args.include_previews,
                                  baseline_path=args.baseline, notes_path=args.change_notes,
                                  require_text_geometry=args.require_text_geometry)
            print(render_flow(result) if args.format == 'html' else json.dumps(result, ensure_ascii=False, indent=2))
            return int((args.strict or args.require_text_geometry) and flow_has_issues(result))
        elif args.action == 'quality':
            import design_quality
            report = design_quality.run(
                design_quality.manifest_layout(args.manifest),
                strict=args.strict,
                expert=args.expert,
                aesthetic=args.aesthetic,
            )
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report['passed'] else 1
        elif args.action == 'prepare-native-review':
            import design_quality
            import figma_draft
            layout = args.layout or design_quality.manifest_layout(args.manifest)
            report = design_quality.run(layout, strict=args.strict, expert=args.expert, aesthetic=args.aesthetic)
            report_path = Path(args.manifest).resolve().parent / 'design-quality.json'
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
            if not report['passed']:
                msg = (
                    design_quality.blocking_summary(report, report_path)
                    if report['errors']
                    else '엄격(--strict) 디자인 품질 관문 경고 %d건 — 고치기 전에는 검토 패키지를 만들지 않습니다. 보고서: %s' % (
                        len(report['warnings']), report_path
                    )
                )
                raise QualityBlocked(msg, report_path)
            admission = directions.admit_native_draft(args.manifest)
            prepared = figma_draft.prepare(args.manifest, args.out, register=args.register_night_demo, night_demo=args.register_night_demo, port=args.port, layout_path=args.layout, file_key=args.file_key, plugin_id=args.plugin_id)
            result = {'workflow_state': admission['state'], 'workflow_symbol': admission['workflow_symbol'],
                      'prepared': prepared, 'warnings': prepared['warnings'], 'production_admitted': False, 'executed': ['prepare-exploratory-native-review-package'],
                      'pending': 'Actual native import and supplied getter readback verification; preparation is not observation.',
                      'quality': {'report': str(report_path), 'errors': 0, 'warnings': len(report['warnings']),
                                  'warning_codes': report['summary']['warning_codes'],
                                  'expert_summary': report.get('expert_summary'),
                                  'aesthetic_summary': report.get('aesthetic_summary'),
                                  **({'expert_architecture': report['expert_architecture']} if 'expert_architecture' in report else {}),
                                  **({'aesthetic_remediations': report['aesthetic_quality'].get('remediations', [])} if isinstance(report.get('aesthetic_quality'), dict) else {})}}
        elif args.action == 'verify-native-review':
            result = directions.verify_native_review(args.manifest, args.readback)
        elif args.action == 'reselect':
            result = directions.reselect(args.selection)
        elif args.action == 'generate-requests':
            import asset_batch
            packet = asset_batch.release_requests(args.selection, args.batch, args.requests)
            result = {'workflow_state': State.GENERATION.value, 'workflow_symbol': State.GENERATION.name,
                      'requests': packet.get('requests', []), 'executed': ['verify-current-selection-and-exact-host-packet'],
                      'pending': 'Actual image_gen host calls and returned originals. A subprocess cannot authenticate or execute that host tool.'}
        else:
            if args.format == 'mermaid':
                print(workflow.mermaid())
                return 0
            result = workflow.public_graph()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError) as exc:
        actual_state = getattr(exc, 'state', None)
        manifest = getattr(args, 'manifest', None)
        if actual_state is None and manifest:
            try:
                verified = directions.validate_draft(manifest, require_agent_review=False)
                actual_state = State(verified['data']['workflow_state'])
            except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError):
                actual_state = None
        blocked = {'workflow_state': actual_state.value if actual_state else None, 'workflow_symbol': actual_state.name if actual_state else None,
                   'required_boundary': State.WAIT_SELECTION.name if isinstance(exc, directions.SelectionRequired) else None,
                   'blocked_reason': str(exc), 'executed': [],
                   'next_action': 'Verify the current review, present it, and wait for the actual human decision. Never default or auto-approve.'}
        blocked['cause'] = _cause(exc)
        if args.action in ('status', 'inspect-flow'):
            blocked['next_action'] = '검토 입력과 읽기 결과의 범위 및 원본 해시를 확인하세요. 원본 파일은 바꾸지 마세요.'
        if args.action in ('admit-direct', 'admit-implementation') and isinstance(exc, directions.SelectionRequired):
            blocked['next_action'] = ('앱 작업을 중단하고 현재 검토본을 다시 제시하세요. 단일안은 “시안 확정”, 비교안은 후보 선택을 받은 뒤 '
                                      'admit-direct 또는 select로 기록하고 앱 구현 직전에 admit-implementation을 다시 실행하세요.')
        if blocked['cause'] == 'missing-dependency':
            blocked['next_action'] = 'python3 -B tools/quick_setup.py 를 한 번 실행하면 필요한 패키지가 설치됩니다. 그런 다음 같은 명령을 다시 실행하세요.'
        elif blocked['cause'] == 'workflow-drift':
            blocked['next_action'] = 'python3 -B tools/sync_workflow.py --check 로 차이를 확인한 뒤 다시 실행하세요.'
        elif blocked['cause'] == 'stale-input':
            blocked['next_action'] = '바뀐 입력 파일을 확인하고, 의도한 변경이면 검토를 다시 준비하세요. 해시를 손으로 고치지 마세요.'
        if isinstance(exc, QualityBlocked):
            blocked['quality_report'] = str(exc.report_path)
            blocked['next_action'] = 'Fix every design quality error in the authored layout, re-render and re-run the gate, then prepare the review package again.'
        print(json.dumps(blocked, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
