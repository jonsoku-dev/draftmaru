"""Durable state of mutating dynamic plans: claims, uncertain outcomes, restart recovery and reconciliation."""
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import time

import runtime_limits

_MAX_UNREPORTED = 8  # each can keep renders on disk

def _fc():
    import figma_control  # registers itself under this name even when it runs as the command
    return figma_control


def _plan_claims(directory, name='dynamic-claims.json'):
    """Mutating plans handed to a plugin and not answered yet. The file outlives the server process."""
    path = directory / name
    if not path.exists():
        return {}
    value = _fc().workspace.read(path, private=True, limit=1_000_000)
    if value.get('schema') != _fc().SCHEMA or not isinstance(value.get('operations'), dict):
        raise ValueError('Invalid private dynamic plan claims')
    return value['operations']


def _unreported_plans(directory):
    """Batches that changed the design while nobody waited for the answer, until a caller reads their outcome."""
    return _plan_claims(directory, 'unreported-plans.json')


def _note_unreported_unlocked(directory, entry):
    rows = {**_unreported_plans(directory), entry['id']: entry}
    _save_plan_entries(directory, 'unreported-plans.json', dict(list(rows.items())[-_MAX_UNREPORTED:]))


def _forget_unreported_unlocked(directory, plan_id):
    rows = _unreported_plans(directory)
    if rows.pop(plan_id, None):
        _save_plan_entries(directory, 'unreported-plans.json', rows)


def _running_write(directory, file_key, *, session_id=None):
    """A write that another window still runs in this file. Two at once would undo or cover each other's changes."""
    now = time.time()
    return next((entry for entry in _plan_claims(directory).values() if entry.get('file_key') == file_key
                 and entry.get('session_id') != session_id and now < (entry.get('expires_at') or 0)), None)


def _save_plan_entries(directory, name, operations):
    _fc().workspace.atomic(directory / name, _fc().workspace.encode({'schema': _fc().SCHEMA, 'operations': operations}))


def _plan_entry(rec, state):
    return {
        'id': rec['plan_id'],
        'operation': 'dynamic-plan:' + str(rec['envelope'].get('kind', 'mutation')),
        'file_key': rec['file_key'],
        'page_id': rec['page_id'],
        'state': state,
        'claim_id': rec.get('claim_id'),
        'session_id': rec.get('session_id'),
        'claimed_at': rec.get('claimed_at'),
        'expires_at': rec['envelope'].get('expires_at'),
        'payload_sha256': rec['envelope'].get('payload_sha256'),
        'completed_at': rec.get('completed_at'),
    }


def _settle_plans_unlocked(directory, plan_ids):
    """Drop finished or reconciled plans from both stores. The caller holds the workspace lock."""
    pending = _fc().uncertainties(directory)['operations']
    claims = _plan_claims(directory)
    for name, operations in (('uncertainty.json', pending), ('dynamic-claims.json', claims)):
        kept = {plan_id: entry for plan_id, entry in operations.items() if plan_id not in plan_ids}
        if len(kept) != len(operations):
            _save_plan_entries(directory, name, kept)


def _mark_plans_uncertain_unlocked(directory, entries):
    pending = _fc().uncertainties(directory)['operations']
    fresh = {entry['id']: {**entry, 'state': 'uncertain', 'completed_at': entry.get('completed_at') or time.time()}
             for entry in entries if entry['id'] not in pending}
    if fresh:
        _save_plan_entries(directory, 'uncertainty.json', {**pending, **fresh})
    # Uncertainty first: a crash between the two writes leaves a claim that the next start adopts again.
    claims = _plan_claims(directory)
    kept = {plan_id: entry for plan_id, entry in claims.items() if plan_id not in {entry['id'] for entry in entries}}
    if len(kept) != len(claims):
        _save_plan_entries(directory, 'dynamic-claims.json', kept)


def _open_plan_ids(directory):
    """Plans whose outcome is not proven or not read yet. Their files are evidence, so retention never deletes them."""
    return set(_fc().uncertainties(directory)['operations']) | set(_plan_claims(directory)) | set(_unreported_plans(directory))


def _prune_plan_files(directory, prefix, keep, *, max_files, max_bytes):
    """Delete the oldest plan files over either limit. The newest file and the plans in keep always stay."""
    pattern = re.compile(re.escape(prefix) + r'([a-f0-9]{32})\.json')
    rows = []
    with os.scandir(directory) as entries:
        for entry in entries:
            match = pattern.fullmatch(entry.name)
            if match and entry.is_file(follow_symlinks=False):
                info = entry.stat(follow_symlinks=False)
                rows.append((info.st_mtime_ns, entry.name, info.st_size, match[1]))
    total = 0
    for index, (_, name, size, plan_id) in enumerate(sorted(rows, reverse=True)):
        total += size
        if index and (index >= max_files or total > max_bytes) and plan_id not in keep:
            (Path(directory) / name).unlink(missing_ok=True)


def _save_plan_readback(directory, plan_id, file_key, page_id, decoded, *, delivered, kind=None):
    """Persist one result under the workspace lock and return its path.

    A delivered render already reached the caller, so the file keeps only its metadata. Without a waiting caller the
    file is the only copy and keeps the image."""
    document = {**decoded, 'fileKey': decoded.get('fileKey', file_key), 'pageId': decoded.get('pageId', page_id)}
    if delivered and isinstance(document.get('renders'), list):
        document['renders'] = [{**row, 'base64': None} if isinstance(row, dict) and 'base64' in row else row
                               for row in document['renders']]
    # Counted apart: a design session makes many files and must not push out the reads that an acceptance report cites.
    prefix = 'dplan-design-' if kind in _fc()._lazy_module('dynamic_plan').DESIGN_KINDS else 'dplan-'
    path = directory / 'readbacks' / f'{prefix}{plan_id}.json'
    _fc().workspace.atomic(path, json.dumps(document, ensure_ascii=True, allow_nan=False).encode())
    limits = runtime_limits.LIMITS['dynamicPlan']
    _prune_plan_files(path.parent, prefix, _open_plan_ids(directory),
                      max_files=limits['maxReadbacksRetained'], max_bytes=limits['maxRetainedReadbackBytes'])
    return str(path)


def _spend_plan_id(root_key, envelope):
    """Accept a signed plan once. DYNAMIC_PLANS forgets finished plans before their signature expires; this does not."""
    now = time.time()
    with _fc().DYNAMIC_PLANS_LOCK:
        spent = {plan_id: expires for plan_id, expires in _fc().DYNAMIC_PLANS_SPENT.get(root_key, {}).items() if expires >= now}
        if envelope['plan_id'] in spent:
            raise ValueError('Dynamic plan ID already submitted')
        if _fc()._is_mutating_dynamic_plan(envelope) and envelope['issued_at'] < _fc().PROCESS_STARTED_AT:
            raise _fc().ControlDiagnostic('This write was signed before the server started, so it may already have run. Issue a new plan.')
        _fc().DYNAMIC_PLANS_SPENT[root_key] = {**spent, envelope['plan_id']: envelope['expires_at']}


def _running_plans(root_key):
    """Claimed plans within their deadline, by session. A plugin that runs a long batch does not poll meanwhile."""
    now = time.time()
    with _fc().DYNAMIC_PLANS_LOCK:
        return {rec['session_id']: rec for rec in _fc().DYNAMIC_PLANS.get(root_key, {}).values()
                if rec['state'] == 'claimed' and now < rec['deadline']}


def _direct_claim_id(plan_id, session_id):
    return hashlib.sha256(f'{plan_id}:{session_id}'.encode('utf-8')).hexdigest()[:32]


def _claim_direct_plan(root, envelope, session_id):
    """Record a write that the daemon pushes over its own socket, under the rules of a polled claim."""
    with _fc().workspace.locked(root) as root:
        directory = _fc().state_dir(root)
        blocking = _fc().uncertainties_for_file(directory, envelope['file_key'])
        if blocking:
            raise _fc().ControlDiagnostic(_uncertain_plan_message(blocking))
        if _running_write(directory, envelope['file_key']):
            raise _fc().ControlDiagnostic('Another write is running in this file. Try again when it has finished.')
        _spend_plan_id(str(root.resolve()), envelope)
        entry = _plan_entry({**{key: envelope[key] for key in ('plan_id', 'file_key', 'page_id')}, 'envelope': envelope,
                             'claim_id': _direct_claim_id(envelope['plan_id'], session_id), 'session_id': session_id,
                             'claimed_at': time.time()}, 'claimed')
        _save_plan_entries(directory, 'dynamic-claims.json', {**_plan_claims(directory), entry['id']: entry})


def _abandon_direct_plan(root, plan_id):
    """No answer came. A late answer that settled the plan first removed its claim, and then nothing is uncertain."""
    with _fc().workspace.locked(root) as root:
        directory = _fc().state_dir(root)
        claim = _plan_claims(directory).get(plan_id)
        if claim:
            _mark_plans_uncertain_unlocked(directory, [claim])


def _settle_direct_plan(root, plan_id, session_id, readback=None):
    """An answer from the session that got the write settles it, also after a timeout or a daemon restart."""
    with _fc().workspace.locked(root) as root:
        directory = _fc().state_dir(root)
        entry = {**_plan_claims(directory), **_fc().uncertainties(directory)['operations']}.get(plan_id)
        if not entry or entry.get('claim_id') != _direct_claim_id(plan_id, session_id):
            return
        if isinstance(readback, dict):
            _save_plan_readback(directory, plan_id, entry['file_key'], entry['page_id'], readback, delivered=False)
        _settle_plans_unlocked(directory, {plan_id})


def _record_dynamic_plan_uncertainties(root, expired_mutating, *, lock_held=False):
    if not expired_mutating:
        return
    try:
        # The workspace lock is a file lock and not reentrant, so a caller inside a poll says that it already holds it.
        with nullcontext(_fc().workspace.private_dir(root)) if lock_held else _fc().workspace.locked(root) as root:
            with _fc().DYNAMIC_PLANS_LOCK:
                plans = _fc().DYNAMIC_PLANS.get(str(root.resolve()), {})
                # A result can settle the plan between its expiry and this lock.
                entries = [_plan_entry(rec, 'uncertain') for rec in expired_mutating
                           if plans.get(rec['plan_id'], rec)['state'] not in {'ok', 'error'}]
            if entries:
                _mark_plans_uncertain_unlocked(_fc().state_dir(root), entries)
    except (OSError, ValueError):
        with _fc().DYNAMIC_PLANS_LOCK:
            plans = _fc().DYNAMIC_PLANS.get(str(Path(root).resolve()), {})
            for item in expired_mutating:
                rec = plans.get(item['plan_id'])
                if rec and rec['state'] == 'uncertain':
                    # The deadline has passed, so the next poll, status or submit expires the plan and saves it again.
                    rec.update(state='claimed', completed_at=None, error=None)
        raise


def _adopt_dynamic_plans_unlocked(root):
    """Once per server: a leftover claim becomes uncertain, and its late result can still settle it."""
    root_key = str(Path(root).resolve())
    if root_key in _fc().DYNAMIC_PLANS_ADOPTED:
        return
    directory = _fc().state_dir(root)
    with _fc().DYNAMIC_PLANS_LOCK:
        plans = _fc().DYNAMIC_PLANS.setdefault(root_key, {})
        leftovers = [entry for plan_id, entry in _plan_claims(directory).items() if plan_id not in plans]
    if leftovers:
        _mark_plans_uncertain_unlocked(directory, leftovers)
    with _fc().DYNAMIC_PLANS_LOCK:
        for plan_id, entry in _fc().uncertainties(directory)['operations'].items():
            operation = str(entry.get('operation'))
            if plan_id in plans or not operation.startswith('dynamic-plan:') or not entry.get('claim_id'):
                continue
            plans[plan_id] = {
                'plan_id': plan_id,
                'envelope': {'kind': operation.partition(':')[2], 'payload': {},
                             **{key: entry.get(key) for key in ('expires_at', 'payload_sha256')}},
                **{key: entry.get(key) for key in ('file_key', 'page_id', 'claim_id', 'session_id', 'claimed_at')},
                'state': 'uncertain',
                'created_at': entry.get('claimed_at') or 0,
                'completed_at': entry.get('completed_at'),
                'deadline': 0,
                'error': 'Control server restarted after claim',
            }
    _fc().DYNAMIC_PLANS_ADOPTED.add(root_key)


def _uncertain_plan_message(entries):
    plan_id = next((plan_id for plan_id, entry in entries.items()
                    if entry.get('operation') == 'dynamic-plan:design-ops'), None)
    hint = (f'Open page {entries[plan_id].get("page_id")} in Figma and read the outcome there with plan-run --kind design-look '
            f'--payload-json \'{{"reconcile":"{plan_id}"}}\', then retry. If that page was deleted, --payload-json '
            '\'{"list":["pages"]}\' from any other page of the file clears the batch.' if plan_id else
            'Run figma_control.py status and a prepared --operation read for the affected file and page, then retry.')
    seconds_left = (entries[plan_id].get('expires_at') or 0) - time.time() if plan_id else 0
    if seconds_left > 0:
        hint += f' From a reopened plugin, the outcome "absent" or "running" counts only after the plan expires in {seconds_left:.0f} s.'
    return 'Previous mutation remains uncertain for this file. ' + hint


def _check_design_plan_unlocked(directory, envelope):
    """Refuse a request that cannot help: a receipt read on the wrong page, or a batch that already ran unnoticed."""
    payload, unreported = envelope['payload'], _unreported_plans(directory)
    if envelope['kind'] == 'design-look' and payload.get('reconcile'):
        entry = {**unreported, **_plan_claims(directory), **_fc().uncertainties(directory)['operations']}.get(payload['reconcile'])
        if entry and (entry.get('file_key'), entry.get('page_id')) != (envelope['file_key'], envelope['page_id']):
            where = (f'on page {entry.get("page_id")} of this file' if entry.get('file_key') == envelope['file_key'] else
                     'in another file; figma_control.py status shows which one')
            raise _fc().ControlDiagnostic(f'That batch ran {where}, and its receipt is stored there. Open that page in Figma and pass its --page-id.')
    if envelope['kind'] == 'design-ops':
        again = next((entry for entry in unreported.values() if all(
            entry.get(key) == envelope[key] for key in ('file_key', 'page_id', 'payload_sha256'))), None)
        if again:
            raise _fc().ControlDiagnostic(
                f'This exact batch already ran with status {again.get("status")}, but nobody read the answer. Read it with plan-run '
                f'--kind design-look --payload-json \'{{"reconcile":"{again["id"]}"}}\' and look at the page before you run it again.')


def _plans_on_deleted_pages(directory, envelope, decoded):
    """Expired plans of pages that a full page list no longer has. Their layers and receipts are gone, so nothing can prove them."""
    pages = (decoded.get('lists') or {}).get('pages') if envelope.get('kind') == 'design-look' and isinstance(decoded, dict) else None
    if not isinstance(pages, list) or not pages:
        return []
    present = {row.get('id') for row in pages if isinstance(row, dict)}
    return [plan_id for plan_id, entry in _fc().uncertainties(directory)['operations'].items()
            if str(entry.get('operation')).startswith('dynamic-plan:') and entry.get('file_key') == envelope['file_key']
            and entry.get('page_id') not in present and time.time() >= (entry.get('expires_at') or 0)]


def _reconciled_plan(directory, envelope, payload, decoded):
    """The uncertain design-ops plan whose outcome this design-look result proves, or None."""
    receipt = decoded.get('receipt') if payload['status'] == 'ok' and envelope.get('kind') == 'design-look' else None
    target = (envelope.get('payload') or {}).get('reconcile')
    if not isinstance(receipt, dict) or not target or receipt.get('plan_id') != target:
        return None
    original = _fc().uncertainties(directory)['operations'].get(target)
    if (not original or original.get('operation') != 'dynamic-plan:design-ops' or
            (original.get('file_key'), original.get('page_id')) != (payload['file_key'], payload['page_id'])):
        return None
    if receipt.get('status') in ('absent', 'running'):
        # Not started, or cut off part way. Another session can still be running the plan until its signed expiry.
        proven = original.get('session_id') == payload['session_id'] or time.time() >= (original.get('expires_at') or 0)
    else:
        proven = receipt.get('status') in _fc()._lazy_module('dynamic_plan').DESIGN_OPS_RECEIPTS
    return target if proven else None
