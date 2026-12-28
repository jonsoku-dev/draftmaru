"""The matrix of a device run: targets, axes and steps, checked and expanded into single runs."""
from __future__ import annotations

import hashlib
import json
import re
import urllib.parse

import framework_adapters
import local_endpoint
import native_app_tree
import runtime_limits
import schema_ids

ALLOWED_PLATFORMS = ('ios', 'android', 'web')
ALLOWED_ACTIONS = (
    'launch',
    'tap',
    'input_text',
    'scroll',
    'swipe',
    'long_press',
    'back',
    'open_url',
    'wait_idle',
    'toggle_theme',
    'set_locale',
    'set_font_scale',
    'trigger_keyboard',
    'capture',
)
_SNAPSHOT_RE = re.compile(r'[A-Za-z0-9._-]{1,64}')
_ID_RE = re.compile(r'[A-Za-z0-9._:-]{1,128}')
_LOCALE_RE = re.compile(r'[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*')


def _farm_limits():
    return runtime_limits.LIMITS['deviceFarm']


def _sha256_json(payload) -> str:
    canonical = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(canonical).hexdigest()


def _require_str(value, label: str, *, pattern: re.Pattern | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label} must be a non-empty string')
    cleaned = value.strip()
    if pattern is not None and not pattern.fullmatch(cleaned):
        raise ValueError(f'{label} contains unsupported characters')
    return cleaned


def _validate_target(target: dict, index: int) -> dict:
    if not isinstance(target, dict):
        raise ValueError(f'Target {index} must be an object')
    platform = _require_str(target.get('platform'), f'targets[{index}].platform').casefold()
    if platform not in ALLOWED_PLATFORMS:
        raise ValueError(f'Unsupported device target platform: {platform}')
    target_id = _require_str(target.get('id', f'{platform}-{index}'), f'targets[{index}].id', pattern=_ID_RE)
    device = target.get('device') or target.get('udid') or target.get('serial') or target.get('avd') or target_id
    device = _require_str(str(device), f'targets[{index}].device')

    agent_port = target.get('agent_port')
    if agent_port is not None and not local_endpoint.valid_port(agent_port):
        raise ValueError(f'targets[{index}].agent_port must be an unprivileged TCP port')

    cdp_port = target.get('cdp_port')
    if cdp_port is not None and not local_endpoint.valid_port(cdp_port):
        raise ValueError(f'targets[{index}].cdp_port must be an unprivileged TCP port')

    snapshot = target.get('snapshot')
    if snapshot is not None:
        snapshot = _require_str(snapshot, f'targets[{index}].snapshot', pattern=_SNAPSHOT_RE)

    # None: the page or the Android device says it itself, or the check of touch targets cannot run.
    density = target.get('density', 1.0 if platform == 'ios' else None)
    if density is not None and (type(density) not in (int, float) or density <= 0):
        raise ValueError(f'targets[{index}].density must be positive')

    viewport = target.get('viewport')
    if viewport is not None:
        if (not isinstance(viewport, (list, tuple)) or len(viewport) != 2
                or any(type(v) is not int or v <= 0 for v in viewport)):
            raise ValueError(f'targets[{index}].viewport must be [width, height] integers')
        viewport = [int(viewport[0]), int(viewport[1])]

    chrome_masks = target.get('chrome_masks', [])
    if not isinstance(chrome_masks, list):
        raise ValueError(f'targets[{index}].chrome_masks must be a list')

    safe_area = target.get('safe_area_insets')
    if safe_area is not None and not isinstance(safe_area, dict):
        raise ValueError(f'targets[{index}].safe_area_insets must be an object')

    framework = target.get('framework')
    if framework is not None and framework not in framework_adapters.FRAMEWORKS:
        raise ValueError(f'Unsupported framework adapter hint: {framework}')

    app = target.get('app', {})
    if not isinstance(app, dict):
        raise ValueError(f'targets[{index}].app must be an object')

    return {
        'id': target_id,
        'platform': platform,
        'device': device,
        'avd': target.get('avd'),
        'serial': target.get('serial'),
        'udid': target.get('udid'),
        'snapshot': snapshot,
        'agent_port': agent_port,
        'cdp_port': cdp_port,
        'ws_path': target.get('ws_path', '/devtools/page/1'),
        'framework': framework,
        'density': density and float(density),
        'viewport': viewport,
        'chrome_masks': chrome_masks,
        'safe_area_insets': safe_area or {},
        'app': app,
    }


def _validate_axes(axes: dict | None) -> list[dict]:
    if axes is None:
        return [{}]
    if not isinstance(axes, dict):
        raise ValueError('matrix axes must be an object')
    unknown = axes.keys() - {'themes', 'font_scales', 'locales'}
    if unknown:
        raise ValueError('Unsupported matrix axes: ' + ', '.join(sorted(unknown)))
    for key, values in axes.items():
        if values is not None and not isinstance(values, list):
            raise ValueError(f'axes.{key} must be a list')
    themes = axes.get('themes') or [None]
    font_scales = axes.get('font_scales') or [None]
    locales = axes.get('locales') or [None]
    expanded: list[dict] = []
    for theme in themes:
        if theme is not None and theme not in ('light', 'dark'):
            raise ValueError('Theme axis supports only light or dark')
        for font_scale in font_scales:
            if font_scale is not None and (type(font_scale) not in (int, float, str) or isinstance(font_scale, bool)):
                raise ValueError('Invalid font_scale axis value')
            for locale in locales:
                if locale is not None:
                    _require_str(locale, 'axes.locales', pattern=_LOCALE_RE)
                entry = {}
                if theme is not None:
                    entry['theme'] = theme
                if font_scale is not None:
                    entry['font_scale'] = font_scale
                if locale is not None:
                    entry['locale'] = locale
                expanded.append(entry)
    return expanded


def _validate_steps(steps: list) -> list[dict]:
    max_steps = int(_farm_limits()['maxStepsPerJourney'])
    if not isinstance(steps, list) or not steps:
        raise ValueError('Matrix manifest requires at least one step')
    if len(steps) > max_steps:
        raise ValueError(f'Matrix steps exceed maximum ({max_steps})')
    validated: list[dict] = []
    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError(f'steps[{idx}] must be an object')
        action = _require_str(step.get('action', 'capture'), f'steps[{idx}].action')
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f'Unsupported device action: {action}')
        if action == 'open_url':
            url = _require_str(step.get('url'), f'steps[{idx}].url')
            parsed = urllib.parse.urlparse(url)
            if not parsed.scheme:
                raise ValueError(f'steps[{idx}].url requires a valid URL scheme')
        if action == 'input_text' and not isinstance(step.get('text'), str):
            raise ValueError(f'steps[{idx}].text required for input_text')
        checks = step.get('checks', {})
        if not isinstance(checks, dict):
            raise ValueError(f'steps[{idx}].checks must be an object')
        unknown = checks.keys() - native_app_tree.CHECK_KEYS
        if unknown:
            raise ValueError(f'steps[{idx}].checks has unknown keys: ' + ', '.join(sorted(unknown)))
        for key in checks.keys() & set(native_app_tree.CHECK_LISTS):
            # An empty text is in every element, so expecting it checks nothing.
            if not isinstance(checks[key], list) or not all(isinstance(v, str) and (v or key.startswith('allow_')) for v in checks[key]):
                raise ValueError(f'steps[{idx}].checks.{key} must be a list of non-empty strings')
        if type(checks.get('page_status', 200)) is not int:
            raise ValueError(f'steps[{idx}].checks.page_status must be an HTTP status number')
        wait_sec = step.get('wait_sec', 0.0)
        if type(wait_sec) not in (int, float) or wait_sec < 0:
            raise ValueError(f'steps[{idx}].wait_sec must be non-negative')
        validated.append({**step, 'action': action, 'checks': checks, 'wait_sec': float(wait_sec)})
    return validated


def validate_matrix_manifest(manifest: dict) -> dict:
    """Validate and normalize a multi-device matrix manifest."""
    if not isinstance(manifest, dict):
        raise ValueError('Device matrix manifest must be an object')
    if manifest.get('schema') != schema_ids.ID['deviceMatrix']:
        raise ValueError(f'Invalid device matrix schema: expected {schema_ids.ID["deviceMatrix"]}')
    raw_targets = manifest.get('targets')
    if not isinstance(raw_targets, list) or not raw_targets:
        raise ValueError('Device matrix requires at least one target')
    targets = [_validate_target(item, idx) for idx, item in enumerate(raw_targets)]
    axis_combos = _validate_axes(manifest.get('axes'))
    max_runs = int(_farm_limits()['maxMatrixTargets'])
    if len(targets) * len(axis_combos) > max_runs:
        raise ValueError(f'Expanded device matrix runs exceed limit ({max_runs})')
    steps = _validate_steps(manifest.get('steps'))
    for target in targets:
        # An agent and a step with its own url know what to open.
        key = {'ios': 'bundle_id', 'android': 'package', 'web': 'url'}[target['platform']]
        if not target['app'].get(key) and (target['platform'] == 'web' or target['agent_port'] is None) and any(
                step['action'] == 'launch' and not (target['platform'] == 'web' and step.get('url')) for step in steps):
            raise ValueError(f"The step launch would open nothing on {target['id']}. Name its app.{key}, or use the step capture for what is already open")
    return {
        'schema': schema_ids.ID['deviceMatrix'],
        'name': str(manifest.get('name') or 'device-matrix'),
        'figma_frame': manifest.get('figma_frame'),
        'targets': targets,
        'axis_combos': axis_combos,
        'steps': steps,
    }


def plan_matrix(manifest: dict) -> dict:
    """Expand a matrix manifest into concrete device runs and compute approval SHA-256."""
    normalized = validate_matrix_manifest(manifest)
    runs: list[dict] = []
    for target in normalized['targets']:
        for axis in normalized['axis_combos']:
            suffix_parts = [f'{k}={axis[k]}' for k in sorted(axis)]
            run_id = target['id'] + ('/' + ','.join(suffix_parts) if suffix_parts else '')
            runs.append({
                'run_id': run_id,
                'target': target,
                'axis': axis,
            })
    approval_payload = {
        'schema': normalized['schema'],
        'runs': [
            {
                'run_id': row['run_id'],
                'platform': row['target']['platform'],
                **{key: row['target'][key] for key in ('device', 'serial', 'udid', 'agent_port', 'cdp_port', 'ws_path')},
                'app': row['target']['app'],
                'axis': row['axis'],
            }
            for row in runs
        ],
        'steps': normalized['steps'],
    }
    approval_sha256 = _sha256_json(approval_payload)
    return {
        'schema': normalized['schema'],
        'name': normalized['name'],
        'run_count': len(runs),
        'runs': runs,
        'steps': normalized['steps'],
        'figma_frame': normalized['figma_frame'],
        'approval_sha256': approval_sha256,
    }
