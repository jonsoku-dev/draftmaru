"""Project accepted native evidence to anonymous, local rework observations."""
import schema_ids

from .registry import load_schema


_DIAGNOSTICS = load_schema()['diagnostics']


def _web_evidence(readback):
    native = readback.get('native_edit')
    design = readback.get('web_design')
    if (readback.get('schema') != schema_ids.ID['webScreenDiscovery'] or
            not isinstance(native, dict) or native.get('applied') is not True or
            native.get('operation') != 'apply' or not isinstance(design, dict)):
        return 'unknown', set()
    screens = design.get('screens')
    if not isinstance(screens, list) or not screens:
        return 'unknown', set()
    reasons = set()
    checked = True
    for screen in screens:
        if not isinstance(screen, dict):
            checked = False
            continue
        # A reused frame omits the original renderer diagnostics.
        if screen.get('reused') is True:
            checked = False
            continue
        coverage = screen.get('coverage')
        if isinstance(coverage, dict):
            last = coverage.get('last_text')
            last_status = last.get('status') if isinstance(last, dict) else None
            if last_status in ('missing', 'outside-viewport'):
                reasons.add('web-bottom-missing')
            if coverage.get('complete') is False:
                reasons.add('web-partial-coverage')
            checked &= coverage.get('complete') is True and last_status == 'verified'
        else:
            checked = False
        if screen.get('fallbacks') or screen.get('layout_drifts'):
            reasons.add('web-visual-fallback')
        unsupported = screen.get('unsupported')
        if isinstance(unsupported, list) and unsupported:
            reasons.add('web-partial-coverage')
            if any(isinstance(row, dict) and isinstance(row.get('label'), str)
                   and row['label'][:120].casefold().startswith(('svg ', 'complex svg', 'unsupported svg'))
                   for row in unsupported):
                reasons.add('web-svg-omission')
    return ('needs-retouch' if reasons else 'verified' if checked else 'unknown'), reasons


def record_receipt(hub, request, readback):
    operation = request.get('operation')
    if operation not in _DIAGNOSTICS['operations'] or not hub.source_enabled('quality'):
        return
    observed = readback if isinstance(readback, dict) else {}
    native = observed.get('native_edit')
    conflicts = observed.get('rollback_conflicts')
    unconfirmed = isinstance(native, dict) and (
        ('applied' in native and native['applied'] is None) or
        native.get('mutation_state') in ('partial', 'unknown')
    )
    graph_conflict = (observed.get('schema') == schema_ids.ID['graphTokenReadback'] and
                      observed.get('status') == 'rollback-conflict' and
                      isinstance(conflicts, list) and bool(conflicts))
    if unconfirmed:
        outcome, reasons = 'unknown', {'native-unconfirmed'}
    elif graph_conflict:
        outcome, reasons = 'needs-retouch', {'graph-conflict'}
    elif request.get('state') != 'ok':
        outcome, reasons = 'unknown', {'native-unconfirmed'}
    else:
        outcome, reasons = _web_evidence(observed)
    hub.emit_local_event('draftmaru_retouch_checks_total', {'operation': operation, 'outcome': outcome})
    for reason in sorted(reasons):
        hub.emit_local_event('draftmaru_retouch_issues_total', {
            'operation': operation, 'reason': reason, 'stage': _DIAGNOSTICS['issueStages'][reason],
        })
