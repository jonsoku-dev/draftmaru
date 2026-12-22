"""Zero-reopen signed dynamic plan issuer and verifier for Figma Flow v2."""
from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
import secrets
import time
from types import MappingProxyType

import color_values
import figma_control
import figma_workspace
import graph_document
import local_endpoint
import private_io
import runtime_limits
import schema_ids

# The single owner of dynamic-plan kinds and of who may write. figma-bridge/workspace_control.js mirrors it as
# CONTROL_PLAN_ACCESS and tests/test_design_ops_control.py pins the two together.
KIND_ACCESS = MappingProxyType({
    'fast-read': 'read',
    'delta-read': 'read',
    'selection-inspect': 'read',
    'device-overlay': 'mutating',
    'token-preview': 'read',
    'design-ops': 'mutating',
    'design-look': 'read',
})
ALLOWED_KINDS = frozenset(KIND_ACCESS)
OVERLAY_READ_ACTIONS = frozenset({'jump', 'selection-inspect', 'read-modes'})
DESIGN_KINDS = frozenset({'design-ops', 'design-look'})
# Batch outcomes: transport reports every handled batch as ok, so only these two mean the design is as asked.
DESIGN_OPS_SUCCESS = frozenset({'applied', 'checked'})
# Outcomes the plugin can prove for an earlier plan. 'absent' has its own rule in control_plan_store.
DESIGN_OPS_RECEIPTS = DESIGN_OPS_SUCCESS | {'rolled-back', 'rollback-conflict', 'rejected'}

_REMOVED_ASSET_EXPORT_MSG = (
    "Dynamic plan kind 'asset-export' is disabled; use a signed native-edit "
    "asset_exchange export read followed by 'tools/asset_exchange.py save'."
)


def is_mutating(kind, payload) -> bool:
    """Whether a plan may write. Anything not listed as a read counts as a write."""
    if kind == 'device-overlay':
        return not isinstance(payload, dict) or payload.get('action') not in OVERLAY_READ_ACTIONS
    if kind == 'design-ops' and isinstance(payload, dict) and payload.get('dryRun') is True:
        return False  # the plugin stops before the first write
    return KIND_ACCESS.get(kind) != 'read'


def default_timeout_seconds(kind) -> float:
    if kind in DESIGN_KINDS:
        return runtime_limits.LIMITS['designOps']['defaultTimeoutSeconds']
    return local_endpoint.timeout_seconds('serverRead')


def _validate_design_views(kind, payload, limits) -> None:
    render = payload.get('render', [])
    if (not isinstance(render, list) or len(render) > limits['maxRenders']
            or any(not isinstance(row, dict) or not isinstance(row.get('target'), str) for row in render)):
        raise ValueError(f"{kind} payload render must list at most {limits['maxRenders']} objects with a target")
    inspect = payload.get('inspect', False)
    if not isinstance(inspect, bool) and not (isinstance(inspect, dict) and isinstance(inspect.get('targets'), list)):
        raise ValueError(f'{kind} payload inspect must be true or an object with targets')


def _validate_design_ops(payload) -> None:
    """Envelope shape and limits only; tools/design_ops_compile.py owns the vocabulary."""
    limits = runtime_limits.LIMITS['designOps']
    if not {'ops'} <= set(payload) <= {'ops', 'assets', 'render', 'inspect', 'dryRun'}:
        raise ValueError('design-ops payload accepts ops, assets, render, inspect and dryRun; ops is required')
    ops = payload['ops']
    if not isinstance(ops, list) or not 1 <= len(ops) <= limits['maxOps']:
        raise ValueError(f"design-ops payload requires 1 to {limits['maxOps']} ops")
    for index, op in enumerate(ops):
        if not isinstance(op, dict) or not isinstance(op.get('op'), str) or not op['op']:
            raise ValueError(f'design-ops payload op {index} must be an object with an op name')
        targets = op.get('targets', [])
        if not isinstance(targets, list) or len(targets) > limits['maxTargetsPerOp']:
            raise ValueError(f"design-ops payload op {index} allows at most {limits['maxTargetsPerOp']} targets")
    assets = payload.get('assets', {})
    if not isinstance(assets, dict):
        raise ValueError('design-ops payload assets must be an object')
    for asset in assets.values():
        if (not isinstance(asset, dict) or asset.get('kind') not in ('image', 'video')
                or not isinstance(asset.get('base64'), str) or not asset['base64']):
            raise ValueError('design-ops payload assets require kind image or video and base64 data')
        if len(asset['base64']) * 3 // 4 - asset['base64'][-2:].count('=') > limits['maxAssetBytes']:
            raise ValueError(f"design-ops payload assets allow at most {limits['maxAssetBytes']} bytes each")
    if not isinstance(payload.get('dryRun', False), bool):
        raise ValueError('design-ops payload dryRun must be a boolean')
    _validate_design_views('design-ops', payload, limits)


def _validate_design_look(payload) -> None:
    if not payload or not set(payload) <= {'render', 'inspect', 'reconcile', 'list'}:
        raise ValueError('design-look payload requires at least one of render, inspect, reconcile and list')
    if 'reconcile' in payload and not (isinstance(payload['reconcile'], str)
                                       and _PLAN_ID_RE.fullmatch(payload['reconcile'])):
        raise ValueError('design-look payload reconcile must be a dynamic plan ID')
    names = payload.get('list', [])
    if not isinstance(names, list) or any(not isinstance(name, str) or not name for name in names):
        raise ValueError('design-look payload list must contain names')
    _validate_design_views('design-look', payload, runtime_limits.LIMITS['designOps'])


def validate_kind_payload(kind: str, payload: dict) -> None:
    """Validate required payload fields for a dynamic plan kind."""
    if kind == 'asset-export':
        raise ValueError(_REMOVED_ASSET_EXPORT_MSG)
    if not isinstance(kind, str) or kind not in ALLOWED_KINDS:
        raise ValueError(f'Unsupported dynamic plan kind: {kind!r}')
    if not isinstance(payload, dict):
        raise ValueError('Dynamic plan payload must be a JSON object')
    if kind == 'delta-read':
        node_ids = payload.get('nodeIds')
        if (not isinstance(node_ids, list) or not node_ids
                or any(not isinstance(nid, str) or not nid.strip() for nid in node_ids)):
            raise ValueError("delta-read payload requires non-empty nodeIds: list[str]")
        if len(set(node_ids)) != len(node_ids):
            raise ValueError('delta-read payload nodeIds must be unique')
    elif kind == 'token-preview':
        if payload.get('allowActiveSelection') is True:
            return
        has_node = isinstance(payload.get('nodeId'), str) and bool(payload['nodeId'].strip())
        has_frame = isinstance(payload.get('targetFrameId'), str) and bool(payload['targetFrameId'].strip())
        if not (has_node or has_frame):
            raise ValueError(
                'token-preview payload requires nodeId or targetFrameId '
                '(or allowActiveSelection: true)'
            )
    elif kind == 'device-overlay':
        action = payload.get('action')
        if not isinstance(action, str) or not action.strip():
            raise ValueError('device-overlay payload requires non-empty action')
    elif kind == 'design-ops':
        _validate_design_ops(payload)
    elif kind == 'design-look':
        _validate_design_look(payload)


_PLAN_ID_RE = local_endpoint.OP_ID_RE
_HEX64_RE = local_endpoint.SHA256_RE
_ENVELOPE_OVERHEAD_BYTES = 8192
_REQUIRED_KEYS = frozenset({
    'schema',
    'plan_id',
    'kind',
    'file_key',
    'page_id',
    'payload',
    'payload_sha256',
    'target_kernel_sha256',
    'issued_at',
    'expires_at',
    'signature',
})


def _limits():
    return runtime_limits.LIMITS['dynamicPlan']


def _canonical_json(value: dict) -> bytes:
    return graph_document.canonical_json_bytes(value, ensure_ascii=True)


def _sign(token: str, unsigned: dict) -> str:
    return hmac.new(token.encode('utf-8'), _canonical_json(unsigned), hashlib.sha256).hexdigest()


_is_finite_number = color_values.is_finite_number


def plans_dir(root) -> Path:
    """Return and ensure ``<workspace>/.control/dynamic-plans`` with 0700 permissions."""
    workspace = figma_workspace.private_dir(root)
    control_dir = figma_workspace.private_dir(workspace / '.control', create=True)
    return figma_workspace.private_dir(control_dir / 'dynamic-plans', create=True)


def _existing_plans_dir(root) -> Path | None:
    workspace = figma_workspace.private_dir(root)
    control_dir = workspace / '.control'
    if control_dir.is_symlink():
        raise ValueError('Refusing symlink in dynamic plan store')
    if not control_dir.exists():
        return None
    figma_workspace.private_dir(control_dir)
    target = control_dir / 'dynamic-plans'
    if target.is_symlink():
        raise ValueError('Refusing symlink in dynamic plan store')
    if not target.exists():
        return None
    return figma_workspace.private_dir(target)


def issue_plan(
    root,
    *,
    kind: str,
    file_key: str,
    page_id: str,
    payload: dict,
    ttl_seconds: float | None = None,
    target_kernel_sha256: str | None = None,
    token: str | None = None,
    persist: bool = True,
) -> dict:
    """Sign and persist a dynamic plan for immediate dispatch without plugin reopen."""
    limits = _limits()
    validate_kind_payload(kind, payload)
    local_endpoint.scope(file_key, page_id, '0' * 64)
    payload_bytes = _canonical_json(payload)
    if len(payload_bytes) > limits['maxPayloadBytes']:
        raise ValueError('Dynamic plan payload exceeds byte limit')

    ttl = limits['defaultTtlSeconds'] if ttl_seconds is None else ttl_seconds
    if not _is_finite_number(ttl) or ttl <= 0 or ttl > limits['maxTtlSeconds']:
        raise ValueError('Dynamic plan TTL is outside permitted bounds')

    if target_kernel_sha256 is None:
        kernel_sha = figma_workspace.trusted_sources()
    elif isinstance(target_kernel_sha256, str) and _HEX64_RE.fullmatch(target_kernel_sha256):
        kernel_sha = target_kernel_sha256
    else:
        raise ValueError('Invalid target kernel SHA-256')

    if token is None:
        workspace = figma_workspace.private_dir(root)
        token = figma_control.config(workspace)['token']
    issued_at = time.time()
    unsigned = {
        'schema': schema_ids.ID['dynamicPlan'],
        'plan_id': secrets.token_hex(16),
        'kind': kind,
        'file_key': file_key,
        'page_id': page_id,
        'payload': json.loads(payload_bytes.decode('utf-8')),
        'payload_sha256': hashlib.sha256(payload_bytes).hexdigest(),
        'target_kernel_sha256': kernel_sha,
        'issued_at': issued_at,
        'expires_at': issued_at + float(ttl),
    }
    envelope = {**unsigned, 'signature': _sign(token, unsigned)}

    if persist:
        directory = plans_dir(root)
        if any(entry.is_symlink() for entry in directory.iterdir()):
            raise ValueError('Refusing symlink in dynamic plan store')
        private_io.atomic_write_json(directory / f"{envelope['plan_id']}.json", envelope, create_parent=False)
        open_ids = figma_control._open_plan_ids(figma_control.state_dir(figma_workspace.private_dir(root)))
        figma_control._prune_plan_files(directory, '', open_ids, max_files=limits['maxPlansRetained'],
                                        max_bytes=limits['maxRetainedPlanBytes'])
    return envelope


def verify_plan(
    root,
    envelope: dict,
    *,
    expected_file_key: str | None = None,
    expected_page_id: str | None = None,
    expected_kernel_sha256: str | None = None,
    now: float | None = None,
    check_expiry: bool = True,
    token: str | None = None,
) -> dict:
    """Verify structure, scope, kernel pin, TTL, and HMAC signature of ``envelope``."""
    limits = _limits()
    if not isinstance(envelope, dict) or set(envelope) != _REQUIRED_KEYS:
        raise ValueError('Dynamic plan envelope fields are invalid')
    if envelope['schema'] != schema_ids.ID['dynamicPlan']:
        raise ValueError('Dynamic plan schema mismatch')
    if not isinstance(envelope['plan_id'], str) or not _PLAN_ID_RE.fullmatch(envelope['plan_id']):
        raise ValueError('Invalid dynamic plan ID')
    validate_kind_payload(envelope['kind'], envelope['payload'])

    local_endpoint.scope(envelope['file_key'], envelope['page_id'], '0' * 64)
    payload_bytes = _canonical_json(envelope['payload'])
    if len(payload_bytes) > limits['maxPayloadBytes']:
        raise ValueError('Dynamic plan payload exceeds byte limit')
    if (not isinstance(envelope['payload_sha256'], str)
            or hashlib.sha256(payload_bytes).hexdigest() != envelope['payload_sha256']):
        raise ValueError('Dynamic plan payload digest mismatch')

    kernel_sha = envelope['target_kernel_sha256']
    if not isinstance(kernel_sha, str) or not _HEX64_RE.fullmatch(kernel_sha):
        raise ValueError('Invalid target kernel SHA-256')

    issued_at = envelope['issued_at']
    expires_at = envelope['expires_at']
    if not _is_finite_number(issued_at) or not _is_finite_number(expires_at) or expires_at < issued_at:
        raise ValueError('Invalid dynamic plan timestamps')
    if expires_at - issued_at > limits['maxTtlSeconds']:
        raise ValueError('Dynamic plan TTL exceeds maximum allowed window')

    current_time = time.time() if now is None else now
    if not _is_finite_number(current_time):
        raise ValueError('Invalid verification timestamp')
    if check_expiry and current_time > expires_at:
        raise ValueError('Dynamic plan expired')

    if expected_file_key is not None and envelope['file_key'] != expected_file_key:
        raise ValueError('Dynamic plan file_key mismatch')
    if expected_page_id is not None and envelope['page_id'] != expected_page_id:
        raise ValueError('Dynamic plan page_id mismatch')
    if expected_kernel_sha256 is not None and kernel_sha != expected_kernel_sha256:
        raise ValueError('Dynamic plan kernel digest mismatch')

    signature = envelope['signature']
    if not isinstance(signature, str) or not _HEX64_RE.fullmatch(signature):
        raise ValueError('Invalid dynamic plan signature format')

    if token is None:
        workspace = figma_workspace.private_dir(root)
        token = figma_control.config(workspace)['token']
    unsigned = {key: value for key, value in envelope.items() if key != 'signature'}
    expected_sig = _sign(token, unsigned)
    if not hmac.compare_digest(expected_sig, signature):
        raise ValueError('Dynamic plan signature verification failed')

    return json.loads(_canonical_json(envelope).decode('utf-8'))


def load_plan(root, plan_id: str) -> dict:
    """Load and verify signature/structure of persisted plan ``plan_id``."""
    if not isinstance(plan_id, str) or not _PLAN_ID_RE.fullmatch(plan_id):
        raise ValueError('Invalid dynamic plan ID')
    directory = _existing_plans_dir(root)
    if directory is None:
        raise FileNotFoundError(f'Dynamic plan not found: {plan_id}')
    path = directory / f'{plan_id}.json'
    if not path.exists() and not path.is_symlink():
        raise FileNotFoundError(f'Dynamic plan not found: {plan_id}')
    limit = _limits()['maxPayloadBytes'] + _ENVELOPE_OVERHEAD_BYTES
    data = private_io.read_private_json(path, limit=limit, label='Dynamic plan')
    verified = verify_plan(root, data, check_expiry=False)
    if verified['plan_id'] != plan_id:
        raise ValueError('Dynamic plan ID does not match filename')
    return verified


def list_plans(root) -> list[dict]:
    """List persisted verified dynamic plans sorted newest first."""
    directory = _existing_plans_dir(root)
    if directory is None:
        return []
    limit = _limits()['maxPayloadBytes'] + _ENVELOPE_OVERHEAD_BYTES
    rows = []
    for entry in directory.iterdir():
        if entry.is_symlink():
            raise ValueError('Refusing symlink in dynamic plan store')
        if not entry.is_file() or not entry.name.endswith('.json') or not _PLAN_ID_RE.fullmatch(entry.stem):
            continue
        data = private_io.read_private_json(entry, limit=limit, label='Dynamic plan')
        verified = verify_plan(root, data, check_expiry=False)
        rows.append(verified)
    rows.sort(key=lambda item: (item['issued_at'], item['plan_id']), reverse=True)
    return rows
