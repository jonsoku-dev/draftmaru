#!/usr/bin/env python3
"""High-speed multi-device verification farm for Draftmaru v2.

Supports persistent loopback drivers for Android, iOS Simulator XCUITest runners,
and Web/WebView Chrome DevTools Protocol targets, with approval-gated matrix expansion,
concurrent execution, and content-addressable PNG storage in ``tools/blob_store.py``.
"""
from __future__ import annotations

if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import asyncio
import base64
import collections
import hashlib
import json
from pathlib import Path
import re
import secrets
import shlex
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

import blob_store
import framework_adapters
import local_endpoint
import native_app_tree
import platform_target
import private_io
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
_WS_EXT_16 = 126
_WS_EXT_64 = 127
_WS_SMALL_MAX = 0xFFFF
_IO_CHUNK_BYTES = 4096
_TOUCH_ANSWER_SEC = 2.0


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


def _extract_node_coords(node: dict, fallback=None) -> tuple[int, int]:
    bounds = node.get('bounds')
    if bounds and len(bounds) == 4:
        return int((bounds[0] + bounds[2]) // 2), int((bounds[1] + bounds[3]) // 2)
    if fallback is not None:
        return int(fallback[0]), int(fallback[1])
    raise ValueError('Target element has no coordinates')


def _read_bounded_line(sock: socket.socket, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = sock.recv(_IO_CHUNK_BYTES)
        if not chunk:
            break
        nl = chunk.find(b'\n')
        if nl >= 0:
            total += nl
            if total > max_bytes:
                raise ValueError('Device agent response exceeds byte limit')
            chunks.append(chunk[:nl])
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError('Device agent response exceeds byte limit')
        chunks.append(chunk)
    return b''.join(chunks)


_STOPPED = threading.Event()


def _check_stopped() -> None:
    """End a run between two steps, so that it still gives the device its own settings back."""
    if _STOPPED.is_set():
        raise RuntimeError('The run was stopped')


class BaseDeviceDriver:
    """Common interface for persistent and fallback mobile/web verification drivers."""

    driver_mode = 'base'

    def __init__(self, target: dict) -> None:
        self.target = target
        self._restorers: list = []
        self.unrestored: list[str] = []

    def perform(self, action: str, step: dict, current_nodes: list[dict] | None) -> dict:
        raise NotImplementedError

    def apply_axis(self, axis: dict) -> None:
        if axis.get('theme') in ('light', 'dark'):
            self.perform('toggle_theme', {'theme': axis['theme']}, None)
        if axis.get('font_scale') is not None:
            self.perform('set_font_scale', {'font_scale': axis['font_scale']}, None)
        if axis.get('locale') is not None:
            self.perform('set_locale', {'locale': axis['locale']}, None)

    def _restore_later(self, setting: str, read, write) -> None:
        """Read a setting before it changes. An earlier value that nobody can read is named at the end and not guessed."""
        try:
            earlier = read()
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            if self.agent_port is None:
                raise
            self.unrestored.append(f'device setting not restored: the {setting} from before the run is not known: {exc}')
            return
        self._restorers.append(lambda: write(earlier))

    def _wait_idle_loop(self) -> dict:
        prev_digest = None
        for attempt in range(3):
            obs = self.observe()
            digest = hashlib.sha256(obs['png']).hexdigest()
            if prev_digest == digest:
                return {'action': 'wait_idle', 'status': 'stable', 'attempts': attempt + 1}
            prev_digest = digest
            time.sleep(0.02)
        return {'action': 'wait_idle', 'status': 'settled', 'attempts': 3}

    def observe(self) -> dict:
        raise NotImplementedError

    def close(self) -> None:
        for fn in reversed(self._restorers):
            try:
                fn()
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                self.unrestored.append(f'device setting not restored: {type(exc).__name__}: {exc}')
        self._restorers.clear()


class AndroidPersistentDriver(BaseDeviceDriver):
    """Persistent loopback JSON-RPC Android driver with ``adb`` fallback."""

    def __init__(self, target: dict, *, runner=subprocess.run) -> None:
        super().__init__(target)
        self.runner = runner
        self._density: float | None = None
        self.agent_port = target.get('agent_port')
        self.driver_mode = 'persistent-agent' if self.agent_port is not None else 'adb-fallback'
        self._serial = str(target.get('serial') or target.get('device'))
        self._package = str((target.get('app') or {}).get('package') or '')
        self._activity = str((target.get('app') or {}).get('activity') or '')

    def _rpc(self, method: str, params: dict) -> dict:
        max_bytes = int(_farm_limits()['maxAgentPayloadBytes'])
        timeout = local_endpoint.timeout_seconds('serverRead')
        request = {
            'schema': schema_ids.ID['deviceAgentRpc'],
            'method': method,
            'params': params,
        }
        raw_req = (json.dumps(request, ensure_ascii=True) + '\n').encode('utf-8')
        with socket.create_connection((local_endpoint.BIND_HOST, int(self.agent_port)), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(raw_req)
            raw_line = _read_bounded_line(sock, max_bytes)
        if not raw_line:
            raise RuntimeError('Empty response from Android persistent agent')
        reply = json.loads(raw_line.decode('utf-8'))
        if reply.get('error'):
            raise RuntimeError(f'Android persistent agent error: {reply["error"]}')
        return reply.get('result') if isinstance(reply.get('result'), dict) else reply

    def _adb(self, *args: str) -> bytes:
        timeout = local_endpoint.timeout_seconds('serverRead')
        if args[0] == 'shell':
            # adb hands these words to the device shell as one line.
            args = ('shell', shlex.join(args[1:]))
        result = self.runner(
            ['adb', '-s', self._serial, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
        )
        if result.returncode != 0:
            detail = (result.stderr or b'').decode('utf-8', errors='replace').strip()
            raise RuntimeError(f'adb {" ".join(args)} failed: {detail or result.returncode}')
        return result.stdout if isinstance(result.stdout, (bytes, bytearray)) else str(result.stdout).encode('utf-8')

    def _keep_setting(self, action: str) -> None:
        def ask(*words: str) -> str:
            return self._adb('shell', *words).decode('utf-8', errors='replace').strip()

        def theme() -> str:
            now = ask('cmd', 'uimode', 'night').rpartition(':')[2].strip()
            return now if now in ('yes', 'no', 'auto') else 'no'

        def set_size(size: str) -> None:
            # A device that never changed its text size answers "null".
            restore = ('put', 'system', 'font_scale', size) if re.fullmatch(r'\d+(?:\.\d+)?', size) else ('delete', 'system', 'font_scale')
            self._adb('shell', 'settings', *restore)

        def locale() -> str:
            chosen = ask('settings', 'get', 'system', 'system_locales')
            # shortcut: only the first of several languages returns, until an agent takes a list.
            found = (ask('getprop', 'ro.product.locale') if chosen in ('', 'null') else chosen).split(',')[0]
            if not _LOCALE_RE.fullmatch(found):
                raise RuntimeError(f'the device answered {found!r}')
            return found

        if action == 'toggle_theme':
            self._restore_later('theme', theme, lambda value: self._adb('shell', 'cmd', 'uimode', 'night', value))
        elif action == 'set_font_scale':
            self._restore_later('text size', lambda: ask('settings', 'get', 'system', 'font_scale'), set_size)
        elif action == 'set_locale':
            self._restore_later('language', locale, lambda value: self._rpc('action', {'action': 'set_locale', 'locale': value}))

    def _read_density(self) -> float | None:
        if self._density is None:
            try:
                said = re.findall(rb'density: (\d+)', self._adb('shell', 'wm', 'density'))
            except (OSError, RuntimeError, subprocess.SubprocessError):
                said = ()  # An agent can also stand for a device that adb does not reach.
            self._density = int(said[-1]) / 160 if said else 0.0
        return self._density or None

    def perform(self, action: str, step: dict, current_nodes: list[dict] | None) -> dict:
        payload = {k: v for k, v in step.items() if k != 'checks'}
        # Without a tree an agent looks for the target itself.
        if action in native_app_tree.TOUCH_ACTIONS and 'target' in step and (current_nodes is not None or not (self.agent_port or step.get('coords'))):
            node = native_app_tree.find_target_node(current_nodes, step['target'])
            x, y = _extract_node_coords(node, step.get('coords'))
            payload = {**payload, 'coords': [x, y], 'resolved_node_id': node.get('id', '')}

        if self.agent_port is not None:
            if action == 'wait_idle':
                return self._wait_idle_loop()
            self._keep_setting(action)
            return self._rpc('action', {'action': action, **payload})

        if action == 'launch' and self._package and self._activity:
            self._adb('shell', 'am', 'force-stop', self._package)
            self._adb('shell', 'am', 'start', '-W', '-n', f'{self._package}/{self._activity}')
        elif action == 'launch' and self._package:
            self._adb('shell', 'am', 'force-stop', self._package)
            self._adb('shell', 'monkey', '-p', self._package, '-c', 'android.intent.category.LAUNCHER', '1')
        elif action == 'open_url':
            url = step['url']
            if self._package:
                self._adb('shell', 'am', 'start', '-W', '-a', 'android.intent.action.VIEW', '-d', url, self._package)
            else:
                self._adb('shell', 'am', 'start', '-W', '-a', 'android.intent.action.VIEW', '-d', url)
        elif action == 'tap':
            x, y = payload.get('coords') or (0, 0)
            self._adb('shell', 'input', 'tap', str(int(x)), str(int(y)))
        elif action == 'long_press':
            x, y = payload.get('coords') or (0, 0)
            duration_ms = int(step.get('duration_ms', 800))
            self._adb('shell', 'input', 'swipe', str(int(x)), str(int(y)), str(int(x)), str(int(y)), str(duration_ms))
        elif action in ('scroll', 'swipe'):
            start = step.get('from_coords') or [200, 700]
            end = step.get('to_coords') or [200, 200]
            duration_ms = int(step.get('duration_ms', 250))
            self._adb('shell', 'input', 'swipe', str(int(start[0])), str(int(start[1])),
                      str(int(end[0])), str(int(end[1])), str(duration_ms))
        elif action == 'input_text':
            if 'coords' in payload:
                self._adb('shell', 'input', 'tap', str(int(payload['coords'][0])), str(int(payload['coords'][1])))
            self._adb('shell', 'input', 'text', step['text'].replace(' ', '%s'))
        elif action == 'back':
            self._adb('shell', 'input', 'keyevent', 'KEYCODE_BACK')
        elif action == 'toggle_theme':
            self._keep_setting(action)
            self._adb('shell', 'cmd', 'uimode', 'night', 'yes' if step.get('theme') == 'dark' else 'no')
        elif action == 'set_font_scale':
            self._keep_setting(action)
            self._adb('shell', 'settings', 'put', 'system', 'font_scale', str(step.get('font_scale', '1.0')))
        elif action == 'wait_idle':
            return self._wait_idle_loop()
        elif action in ('set_locale', 'trigger_keyboard'):
            raise ValueError(f'Android action {action} requires a persistent agent_port')
        return {'action': action, 'status': 'ok', 'mode': self.driver_mode}

    def _process_gone(self) -> str | None:
        try:
            return native_app_tree.android_process_gone(self._adb('shell', 'ps', '-A', '-o', 'NAME'), self._package) if self._package else 'unknown'
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return 'unknown'

    def observe(self) -> dict:
        if self.agent_port is not None:
            result = self._rpc('snapshot', {'package': self._package})
            png = base64.b64decode(result['png_base64'].encode('ascii'))
            screen = tuple(result.get('screen') or native_app_tree.validate_png(png))
            return {
                'nodes': result.get('nodes'),
                'app_gone': None if result.get('nodes') else self._process_gone(),
                'png': png,
                'screen': screen,
                'keyboard_bounds': result.get('keyboard_bounds', 'unknown'),
                'density': self.target.get('density') or self._read_density(),
                'safe_area_insets': result.get('safe_area_insets') or self.target.get('safe_area_insets') or {},
                'meta': {'mode': self.driver_mode, 'agent_port': self.agent_port},
            }
        xml_raw = self._adb('exec-out', 'uiautomator', 'dump', '/dev/tty')
        png = self._adb('exec-out', 'screencap', '-p')
        screen = native_app_tree.validate_png(png)
        nodes = native_app_tree.parse_android_hierarchy(xml_raw, self._package) if self._package else None
        # adb says whether a keyboard is open, but not where it is.
        closed = b'mInputShown=false' in self._adb('shell', 'dumpsys', 'input_method')
        return {
            'nodes': nodes,
            'app_gone': native_app_tree.android_app_gone(xml_raw, nodes) if self._package else None,
            'png': png,
            'screen': screen,
            'density': self.target.get('density') or self._read_density(),
            'keyboard_bounds': None if closed else 'unknown',
            'safe_area_insets': self.target.get('safe_area_insets') or {},
            'meta': {'mode': self.driver_mode},
        }


class IosPersistentDriver(BaseDeviceDriver):
    """Persistent loopback XCUITest HTTP runner driver with ``simctl`` fallback."""

    def __init__(self, target: dict, *, command=subprocess.run) -> None:
        super().__init__(target)
        self.command = command
        self.agent_port = target.get('agent_port')
        self.driver_mode = 'persistent-xcuitest' if self.agent_port is not None else 'simctl-fallback'
        self._udid = str(target.get('udid') or target.get('device'))
        self._bundle_id = str((target.get('app') or {}).get('bundle_id') or '')

    def _http_json(self, method: str, path: str, body: dict | None = None) -> dict:
        max_bytes = int(_farm_limits()['maxAgentPayloadBytes'])
        conn = local_endpoint.connect(int(self.agent_port), timeout_kind='serverRead')
        headers = {'Host': local_endpoint.host_header(int(self.agent_port))}
        encoded = None
        if body is not None:
            encoded = json.dumps(body, ensure_ascii=True).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        try:
            conn.request(method, path, encoded, headers)
            resp = conn.getresponse()
            raw = resp.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise ValueError('iOS runner response exceeds byte limit')
            if resp.status >= 400:
                raise RuntimeError(f'iOS persistent runner HTTP {resp.status}')
            return json.loads(raw.decode('utf-8'))
        finally:
            conn.close()

    def _simctl(self, *args: str):
        timeout = local_endpoint.timeout_seconds('serverRead')
        env = platform_target.ios_environment()
        res = self.command(
            ['xcrun', 'simctl', *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            env=env,
        )
        if res.returncode != 0:
            detail = (res.stderr or b'').decode('utf-8', errors='replace').strip()
            raise RuntimeError(f'simctl {" ".join(args)} failed: {detail or res.returncode}')
        return res.stdout

    def _keep_setting(self, action: str) -> None:
        def ask(*words: str) -> str:
            return self._simctl(*words).decode('utf-8', errors='replace').strip()

        if action == 'toggle_theme':
            self._restore_later('theme', lambda: ask('ui', self._udid, 'appearance'),
                                lambda value: self._simctl('ui', self._udid, 'appearance', value if value == 'dark' else 'light'))
        elif action == 'set_font_scale':
            self._restore_later('text size', lambda: ask('ui', self._udid, 'content_size'),
                                lambda value: self._simctl('ui', self._udid, 'content_size', value if value not in ('', 'unknown', 'unsupported') else 'large'))
        elif action == 'set_locale':
            self._restore_later('language', lambda: ask('spawn', self._udid, 'defaults', 'read', '-g', 'AppleLocale'),
                                lambda value: self._http_json('POST', '/action', {'action': 'set_locale', 'locale': value}))

    def perform(self, action: str, step: dict, current_nodes: list[dict] | None) -> dict:
        payload = {k: v for k, v in step.items() if k != 'checks'}
        if action in native_app_tree.TOUCH_ACTIONS and 'target' in step and current_nodes is not None:
            node = native_app_tree.find_target_node(current_nodes, step['target'])
            x, y = _extract_node_coords(node, step.get('coords'))
            payload = {**payload, 'coords': [x, y], 'resolved_node_id': node.get('id', '')}

        if self.agent_port is not None:
            if action == 'wait_idle':
                return self._http_json('POST', '/action', {'action': 'wait_idle'})
            self._keep_setting(action)
            return self._http_json('POST', '/action', {'action': action, **payload})

        if action == 'launch' and self._bundle_id:
            self._simctl('launch', '--terminate-running-process', self._udid, self._bundle_id)
        elif action == 'open_url':
            self._simctl('openurl', self._udid, step['url'])
        elif action == 'toggle_theme':
            appearance = 'dark' if step.get('theme') == 'dark' else 'light'
            self._keep_setting(action)
            self._simctl('ui', self._udid, 'appearance', appearance)
        elif action == 'set_font_scale':
            size_name = str(step.get('font_scale') or 'large')
            self._keep_setting(action)
            self._simctl('ui', self._udid, 'content_size', size_name)
        elif action == 'wait_idle':
            return self._wait_idle_loop()
        elif action in ('tap', 'scroll', 'swipe', 'long_press', 'input_text', 'back', 'set_locale', 'trigger_keyboard'):
            raise ValueError(f'iOS action {action} requires a persistent XCUITest runner agent_port')
        return {'action': action, 'status': 'ok', 'mode': self.driver_mode}

    def _app_gone(self) -> str | None:
        try:
            return native_app_tree.ios_app_gone(self._simctl('spawn', self._udid, 'launchctl', 'list'), self._bundle_id) if self._bundle_id else 'unknown'
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return 'unknown'

    def observe(self) -> dict:
        if self.agent_port is not None:
            state = self._http_json('GET', '/state')
            png = base64.b64decode(state['png_base64'].encode('ascii'))
            screen = tuple(state.get('screen') or native_app_tree.validate_png(png))
            return {
                'nodes': state.get('nodes'),
                'app_gone': self._app_gone(),
                'png': png,
                'screen': screen,
                'keyboard_bounds': state.get('keyboard_bounds', 'unknown'),
                'safe_area_insets': state.get('safe_area_insets') or self.target.get('safe_area_insets') or {},
                'meta': {'mode': self.driver_mode, 'agent_port': self.agent_port},
            }
        with tempfile.TemporaryDirectory() as folder:
            # simctl writes a file named "-" where its help promises stdout.
            image = Path(folder) / 'display.png'
            self._simctl('io', self._udid, 'screenshot', '--type=png', str(image))
            png = image.read_bytes()
        screen = native_app_tree.validate_png(png)
        return {
            'nodes': None,
            'app_gone': self._app_gone() if self._bundle_id else None,  # Without a name, the plan asks only for the picture.
            'png': png,
            'screen': screen,
            'keyboard_bounds': None,
            'safe_area_insets': self.target.get('safe_area_insets') or {},
            'meta': {'mode': self.driver_mode},
        }


def _ws_encode_client_frame(opcode: int, payload: bytes) -> bytes:
    mask = secrets.token_bytes(4)
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    if length < _WS_EXT_16:
        header.append(0x80 | length)
    elif length <= _WS_SMALL_MAX:
        header.append(0x80 | _WS_EXT_16)
        header.extend(struct.pack('!H', length))
    else:
        header.append(0x80 | _WS_EXT_64)
        header.extend(struct.pack('!Q', length))
    header.extend(mask)
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    return bytes(header) + masked


def _recv_exact(sock: socket.socket, count: int, prebuffer: bytearray) -> bytes:
    while len(prebuffer) < count:
        chunk = sock.recv(max(_IO_CHUNK_BYTES, count - len(prebuffer)))
        if not chunk:
            raise ConnectionError('Unexpected WebSocket EOF from CDP target')
        prebuffer.extend(chunk)
    out = bytes(prebuffer[:count])
    del prebuffer[:count]
    return out


def _ws_read_server_frame(sock: socket.socket, prebuffer: bytearray, max_bytes: int) -> tuple[int, bytes]:
    first = _recv_exact(sock, 2, prebuffer)
    opcode = first[0] & 0x0F
    length = first[1] & 0x7F
    if length == _WS_EXT_16:
        length = struct.unpack('!H', _recv_exact(sock, 2, prebuffer))[0]
    elif length == _WS_EXT_64:
        length = struct.unpack('!Q', _recv_exact(sock, 8, prebuffer))[0]
    if length > max_bytes:
        raise ValueError('CDP WebSocket frame exceeds size limit')
    if first[1] & 0x80:
        mask = _recv_exact(sock, 4, prebuffer)
        raw = _recv_exact(sock, length, prebuffer)
        payload = bytes(b ^ mask[i & 3] for i, b in enumerate(raw))
    else:
        payload = _recv_exact(sock, length, prebuffer)
    return opcode, payload


# Chrome calls a page's network idle after the same pause.
_PAGE_QUIET_SEC = 0.5
_PAGE_POLL_SEC = 0.1


class WebViewCdpDriver(BaseDeviceDriver):
    """Pure-stdlib loopback Chrome DevTools Protocol driver for Web & Hybrid WebViews."""

    driver_mode = 'cdp-websocket'

    def __init__(self, target: dict) -> None:
        super().__init__(target)
        port = target.get('cdp_port') or target.get('agent_port')
        if not local_endpoint.valid_port(port):
            raise ValueError('WebViewCdpDriver requires a valid loopback cdp_port or agent_port')
        self.port = int(port)
        self.ws_path = str(target.get('ws_path') or '/devtools/page/1')
        self._sock: socket.socket | None = None
        self._prebuffer = bytearray()
        self._msg_id = 0
        self._lifecycle: list[dict] = []
        self._density = target.get('density') or 1.0
        self._dialog = ''

    def _ensure_ws(self) -> socket.socket:
        if self._sock is not None:
            return self._sock
        timeout = local_endpoint.timeout_seconds('serverRead')
        sock = socket.create_connection((local_endpoint.BIND_HOST, self.port), timeout=timeout)
        sock.settimeout(timeout)
        key = base64.b64encode(secrets.token_bytes(16)).decode('ascii')
        req = (
            f'GET {self.ws_path} HTTP/1.1\r\n'
            f'Host: {local_endpoint.host_header(self.port)}\r\n'
            'Upgrade: websocket\r\n'
            'Connection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\n'
            'Sec-WebSocket-Version: 13\r\n\r\n'
        ).encode('ascii')
        sock.sendall(req)
        buf = bytearray()
        while b'\r\n\r\n' not in buf:
            chunk = sock.recv(_IO_CHUNK_BYTES)
            if not chunk:
                sock.close()
                raise ConnectionError('CDP WebSocket handshake closed prematurely')
            buf.extend(chunk)
        end_idx = buf.find(b'\r\n\r\n') + 4
        header_bytes = bytes(buf[:end_idx])
        self._prebuffer.extend(buf[end_idx:])
        status_line = header_bytes.split(b'\r\n', 1)[0].decode('ascii', errors='replace')
        if ' 101 ' not in status_line:
            sock.close()
            raise ConnectionError(f'CDP WebSocket rejected handshake: {status_line}. The browser on port {self.port} has no page {self.ws_path}. '
                                  f'Open http://{local_endpoint.host_header(self.port)}/json and give the target the path of webSocketDebuggerUrl as ws_path')
        self._sock = sock
        sock.sendall(_ws_encode_client_frame(0x1, b'{"id": 0, "method": "Page.enable"}'))  # Chrome then tells about loading and dialogs.
        return sock

    def _cdp_call(self, method: str, params: dict | None = None) -> dict:
        max_bytes = int(_farm_limits()['maxAgentPayloadBytes'])
        sock = self._ensure_ws()
        self._msg_id += 1
        call_id = self._msg_id
        payload = json.dumps({'id': call_id, 'method': method, 'params': params or {}}, ensure_ascii=True).encode('utf-8')
        sock.sendall(_ws_encode_client_frame(0x1, payload))
        while True:
            try:
                opcode, data = _ws_read_server_frame(sock, self._prebuffer, max_bytes)
            except TimeoutError:
                raise TimeoutError(self._dialog or 'The page did not answer in time') from None
            if opcode == 0x8:
                raise ConnectionError('CDP WebSocket closed by target')
            if opcode == 0x9:
                sock.sendall(_ws_encode_client_frame(0xA, data))
                continue
            if opcode != 0x1:
                continue
            msg = json.loads(data.decode('utf-8'))
            if msg.get('method') == 'Page.lifecycleEvent':
                self._lifecycle.append(msg['params'])
            elif str(msg.get('method')).startswith('Page.javascriptDialog'):  # Opening has a message, Closed has none.
                self._dialog = 'The page shows a {type} dialog: {message}'.format(**msg['params']) if 'message' in msg['params'] else ''
            if msg.get('id') == call_id:
                if msg.get('error'):
                    raise RuntimeError(f'CDP error in {method}: {msg["error"]}')
                return msg.get('result') or {}

    def _network_idle(self) -> bool:
        """Whether the page has loaded and asked for nothing more for half a second. Chrome repeats what already happened when asked."""
        page = self._cdp_call('Page.getFrameTree')['frameTree']['frame']
        self._lifecycle.clear()
        self._cdp_call('Page.setLifecycleEventsEnabled', {'enabled': True})
        return any(event.get('name') == 'networkIdle' and event.get('frameId') == page['id'] and event.get('loaderId') == page['loaderId']
                   for event in self._lifecycle)

    def _wait_page(self) -> str:
        """Wait until the page has its data, then shortly for a picture that stands still."""
        deadline = time.monotonic() + local_endpoint.timeout_seconds('serverRead')
        while not self._network_idle():
            if time.monotonic() > deadline:
                return 'timeout'
            time.sleep(_PAGE_POLL_SEC)
        # A clock or a spinner never stands still, so this ends after three looks.
        previous = None
        for _ in range(3):
            try:
                seen = (self._cdp_call('Runtime.evaluate', {'expression': self._DOM_SNAPSHOT_EXPR, 'returnByValue': True}).get('result') or {}).get('value')
            except RuntimeError:
                seen = None  # A redirect replaces the script context between two calls.
            if seen is not None and seen == previous:
                return 'stable'
            previous = seen
            time.sleep(_PAGE_QUIET_SEC)
        return 'settled'

    def perform(self, action: str, step: dict, current_nodes: list[dict] | None) -> dict:
        if action == 'launch' or action == 'open_url':
            url = step.get('url') or (action == 'launch' and (self.target.get('app') or {}).get('url'))
            if url:
                opened = self._cdp_call('Page.navigate', {'url': url})
                # Chrome aborts a download or a link to another app and keeps the page. For other errors it shows its own error page.
                if opened.get('errorText') not in (None, 'net::ERR_ABORTED'):
                    raise ValueError(f'Page did not open: {url} ({opened["errorText"]})')
                return {**opened, 'load': self._wait_page()}
            return self._cdp_call('Runtime.evaluate', {'expression': 'location.href', 'returnByValue': True})
        if action == 'toggle_theme':
            scheme = 'dark' if step.get('theme') == 'dark' else 'light'
            self._restorers.append(lambda: self._cdp_call('Emulation.setEmulatedMedia', {'features': [{'name': 'prefers-color-scheme', 'value': 'light'}]}))
            return self._cdp_call('Emulation.setEmulatedMedia', {'features': [{'name': 'prefers-color-scheme', 'value': scheme}]})
        if action in ('tap', 'long_press') or (action == 'input_text' and (step.get('coords') or 'target' in step)):
            x, y = step.get('coords') or (0, 0)
            if 'target' in step and (current_nodes is not None or not step.get('coords')):
                # A sentence repeats the words of the link in it, so it is the target only when no single text is.
                single = [node if node.get('is_leaf_text', True) else {**node, 'text': ''} for node in current_nodes or ()]
                # The place among equal texts also counts a button with an icon beside its text.
                found = not {'text', 'occurrence'} <= step['target'].keys() and any(native_app_tree._matches_selector(node, step['target']) for node in single)
                node = native_app_tree.find_target_node(single if found else current_nodes, step['target'])
                density = self._density
                x, y = (value / density for value in _extract_node_coords(node))
                missed = f'{framework_adapters.TOUCH_MISSED_EXPR}({x},{y},{[value / density for value in node["bounds"]]})'
                if (self._cdp_call('Runtime.evaluate', {'expression': missed, 'returnByValue': True}).get('result') or {}).get('value') is True:
                    raise ValueError(f'A touch in the middle of the target does not reach it. If it is outside the window, scroll to it first: {step["target"]}')
            self._cdp_call('Input.dispatchMouseEvent', {'type': 'mousePressed', 'x': x, 'y': y, 'button': 'left', 'clickCount': 1})
            if action == 'long_press':
                _STOPPED.wait(int(step.get('duration_ms', 800)) / 1000)
            released = self._cdp_call('Input.dispatchMouseEvent', {'type': 'mouseReleased', 'x': x, 'y': y, 'button': 'left', 'clickCount': 1})
            if action != 'input_text':
                return released
        if action == 'input_text':
            return self._cdp_call('Input.insertText', {'text': step['text']})
        if action in ('scroll', 'swipe'):
            size = '[visualViewport.width*visualViewport.scale,visualViewport.height*visualViewport.scale]'
            width, height = self._cdp_call('Runtime.evaluate', {'expression': size, 'returnByValue': True})['result']['value']
            start = step.get('from_coords') or [width // 2, height // 2]
            end = step.get('to_coords') or [start[0], start[1] - int(step.get('delta_y', 400))]
            across, down = end[0] - start[0], end[1] - start[1]
            self._cdp_call('Emulation.setFocusEmulationEnabled', {'enabled': True})  # A tab behind another one does not scroll.
            # Chrome refuses a start outside its window, which steps for a larger device can have.
            return self._cdp_call('Input.synthesizeScrollGesture', {
                'x': min(start[0], width - 1), 'y': min(start[1], height - 1), 'xDistance': across, 'yDistance': down,
                'gestureSourceType': 'mouse', 'speed': 4 * int(max(abs(across), abs(down), 200))})
        if action == 'wait_idle':
            return {'action': action, 'status': self._wait_page()}
        if action == 'back':
            return self._cdp_call('Runtime.evaluate', {'expression': 'history.back(); true', 'returnByValue': True})
        if action in ('set_locale', 'set_font_scale', 'trigger_keyboard'):
            raise ValueError(f'Web action {action} is not supported over the DevTools connection')
        return {'action': action, 'status': 'ok', 'mode': self.driver_mode}

    _DOM_SNAPSHOT_EXPR = (
        "(function(){"
        "if(typeof window.__draftmaruDomSnapshot==='function'){return window.__draftmaruDomSnapshot();}"
        "var known='a,button,input,select,textarea,[role],[data-testid],h1,h2,h3,p,span,label,div';"
        "var els=document.querySelectorAll('*');"
        "var out=[];"
        # The top, bottom, left and right of what the user can reach by scrolling. Nothing scrolls a fixed layer or a locked page.
        "var root=document.scrollingElement||document.documentElement;var page=root;"
        "var flow=window.getComputedStyle(document.documentElement).overflowY;"
        "if(flow==='visible'&&document.body){page=document.body;flow=window.getComputedStyle(page).overflowY;}"
        # at holds the first and last place where an element can start. An area shows it only inside its own box, which can itself be offscreen.
        "function slide(at,size,start,end,back,ahead){"
        "at[0]=Math.max(at[0]-ahead,Math.min(at[0],start,end-size));at[1]=Math.min(at[1]+back,Math.max(at[1],start,end-size));}"
        # An area with overflow-y also scrolls sideways when its content is too wide by mistake. Only a table or code in it is meant to do that.
        "function sideways(el,p,ps){"
        "return /auto|scroll/.test(ps.overflowX)&&(!/auto|scroll/.test(ps.overflowY)||p.scrollHeight<=p.clientHeight"
        "||p.contains(el.closest('table,pre')));}"
        "function reach(el,r){"
        "var y=[r.top,r.top];var x=[r.left,r.left];var flowing=!/hidden|clip/.test(flow);"
        "for(var p=el;p&&p!==page&&p!==root;p=p.parentElement){"
        "var ps=window.getComputedStyle(p);var box=p.getBoundingClientRect();"
        "if(p!==el&&/auto|scroll/.test(ps.overflowY))slide(y,r.height,box.top,box.bottom,p.scrollTop,p.scrollHeight-p.clientHeight-p.scrollTop);"
        "if(p!==el&&sideways(el,p,ps)){var wide=p.scrollWidth-p.clientWidth;var back=p.scrollLeft+(ps.direction==='rtl'?wide:0);"
        "slide(x,r.width,box.left,box.right,back,wide-back);}"
        "if(ps.position==='fixed'){flowing=false;break;}}"
        "if(flowing){y[0]-=root.scrollHeight-root.clientHeight-root.scrollTop;y[1]+=root.scrollTop;}"
        "return [r.top-y[1],root.clientHeight+r.top-y[0],r.left-x[1],root.clientWidth+r.left-x[0]];}"
        "function shown(el){var cs=window.getComputedStyle(el);return cs.display!=='none'&&cs.visibility!=='hidden'&&Number(cs.opacity)!==0;}"
        # The words that a sentence shows, also those of the elements in it. Text that is not drawn has no boxes, such as the text for a browser without canvas.
        "var range=document.createRange();"
        "function words(n){"
        "if(n.nodeType===3){range.selectNodeContents(n);return !n.data.trim()||range.getClientRects().length?n.data:'';}"
        "if(n.nodeName==='BR')return ' ';"
        "return n.nodeType===1&&n.open!==false&&shown(n)?Array.from(n.childNodes,words).join(''):'';}"
        f"for(var i=0;i<els.length&&out.length<{native_app_tree.MAX_TREE_NODES};i++){{"
        "var el=els[i];var r=el.getBoundingClientRect();"
        "if(!r||r.width<=0||r.height<=0)continue;"
        "if(!shown(el))continue;"
        "var cs=window.getComputedStyle(el);"
        "var named=el.matches(known);var leaf=named&&el.children.length===0;var txt=leaf?el.textContent.trim():'';"
        "if(!leaf&&Array.from(el.childNodes).some(function(n){return n.nodeType===3&&n.data.trim();}))txt=words(el).replace(/\\s+/g,' ').trim();"
        "if(!named&&!txt)continue;"
        "var area=reach(el,r);"
        # In a form, el.id can be the input with the name id.
        "out.push({tag:el.tagName.toLowerCase(),id:el.getAttribute('id')||'',testId:el.getAttribute('data-testid')||'',"
        "ariaLabel:el.getAttribute('aria-label')||'',text:txt.slice(0,160),isLeafText:leaf&&txt!=='',visible:true,"
        "scrollRange:[Math.floor(area[0]),Math.ceil(area[1])+1,Math.floor(area[2]),Math.ceil(area[3])+1],"
        "rect:[Math.round(r.left),Math.round(r.top),Math.round(r.right),Math.round(r.bottom)],"
        "computedStyle:{color:cs.color,backgroundColor:cs.backgroundColor,fontSize:cs.fontSize}});"
        "}return out;})()"
    )

    # On a Retina screen the picture has two pixels for one CSS pixel, so without the ratio half of it looks empty.
    # The status also of a page that a tap opened. Chrome shows its own page when no server answers. Null: not a page of a web server.
    _PAGE_EXPR = ("[devicePixelRatio,location.protocol==='chrome-error:'?'no-page':/^http/.test(location.protocol)?"
                  "(performance.getEntriesByType('navigation')[0]||{}).responseStatus||0:null]")

    def observe(self) -> dict:
        dom_res = self._cdp_call('Runtime.evaluate', {'expression': self._DOM_SNAPSHOT_EXPR, 'returnByValue': True})
        raw_val = ((dom_res.get('result') or {}).get('value')) if isinstance(dom_res, dict) else None
        shot_res = self._cdp_call('Page.captureScreenshot', {'format': 'png'})
        png = base64.b64decode(shot_res['data'].encode('ascii'))
        screen = native_app_tree.validate_png(png)
        ratio, status = (self._cdp_call('Runtime.evaluate', {'expression': self._PAGE_EXPR, 'returnByValue': True}).get('result') or {}).get('value') or (None, None)
        self._density = float(self.target.get('density') or ratio or 1.0)
        nodes = framework_adapters.normalize_cdp_dom(raw_val, viewport=screen, dpr=self._density) if isinstance(raw_val, list) else None
        return {
            'nodes': nodes,
            'page_status': status,
            'density': self._density,
            'png': png,
            'screen': screen,
            'keyboard_bounds': None,
            'safe_area_insets': self.target.get('safe_area_insets') or {},
            'meta': {'mode': self.driver_mode, 'cdp_port': self.port},
        }

    def close(self) -> None:
        try:
            super().close()
            self.unrestored.clear()  # Chrome forgets the emulated theme when the connection ends.
        finally:
            if self._sock is not None:
                try:
                    self._sock.sendall(_ws_encode_client_frame(0x8, b''))
                except OSError:
                    pass
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None


def default_driver_factory(target: dict) -> BaseDeviceDriver:
    platform = target['platform']
    if platform == 'android':
        return AndroidPersistentDriver(target)
    if platform == 'ios':
        return IosPersistentDriver(target)
    return WebViewCdpDriver(target)


def _physical_device(target: dict) -> tuple:
    """The device or browser page that the driver of a target talks to."""
    if target['platform'] == 'web':
        return 'web', target['cdp_port'] or target['agent_port'], target['ws_path']
    return target['platform'], target['agent_port'] or target['serial'] or target['udid'] or target['device']


def _read_tree(observation: dict, target: dict) -> tuple[str, list[dict] | None]:
    return framework_adapters.normalize_tree(
        observation.get('nodes'),
        platform=target['platform'],
        framework=target.get('framework'),
        density=target.get('density') or observation.get('density') or 1.0,
    )


def _refuse_touch_outside(coords, screen, density: float) -> None:
    x, y = coords
    width, height = (side / density for side in screen)
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError(f'A touch at {x}, {y} is outside the screen of {width:g} x {height:g}. Scroll first, or name the element with target')


def _execute_single_run(
    workspace: Path | None,
    run_entry: dict,
    steps: list[dict],
    *,
    driver_factory,
    store_blobs: bool,
) -> dict:
    started = time.monotonic()
    target = run_entry['target']
    axis = run_entry['axis']
    driver = driver_factory(target)
    step_results: list[dict] = []
    obs: dict | None = None
    current_nodes: list[dict] | None = None
    density = target.get('density')
    detected_framework = target.get('framework') or 'unknown'
    try:
        _check_stopped()
        driver.apply_axis(axis)
        for index, step in enumerate(steps):
            _check_stopped()
            touch = step['action'] in native_app_tree.TOUCH_ACTIONS
            needs_effect = step['action'] in native_app_tree.EFFECT_ACTIONS
            if needs_effect and obs is None:
                obs = driver.observe()
                density = target.get('density') or obs.get('density')
                _, current_nodes = _read_tree(obs, target)
            if touch and step.get('coords') and ('target' not in step or current_nodes is None):
                _refuse_touch_outside(step['coords'], obs['screen'], density if target['platform'] == 'web' else 1.0)
            if step['action'] in ('scroll', 'swipe') and step.get('from_coords') and target['platform'] != 'web':  # On a web page the driver moves the start inside.
                _refuse_touch_outside(step['from_coords'], obs['screen'], 1.0)
            before = (current_nodes, obs['png']) if needs_effect else None
            action_meta = driver.perform(step['action'], step, current_nodes)
            if step['wait_sec'] > 0:
                _STOPPED.wait(step['wait_sec'])
                _check_stopped()
            answer_until = time.monotonic() + _TOUCH_ANSWER_SEC
            while True:
                obs = driver.observe()
                detected_framework, normalized_nodes = _read_tree(obs, target)
                # shortcut: a clock or an animation that moves in between also counts as an answer, until a touch can be traced in the app.
                unchanged = before == (normalized_nodes, obs['png'])
                if not unchanged or time.monotonic() > answer_until:
                    break
                _STOPPED.wait(_PAGE_POLL_SEC)
                _check_stopped()
            current_nodes = normalized_nodes
            density = target.get('density') or obs.get('density')
            eval_step = {
                **step,
                'platform': target['platform'],
                'density': density,
                'app_gone': obs.get('app_gone'),
                'page_status': status if type(status := obs.get('page_status')) in (int, str) else None,
                'not_opened': isinstance(action_meta, dict) and bool(action_meta.get('errorText')),
                'unchanged': unchanged,
                'keyboard_bounds': obs.get('keyboard_bounds'),
                'safe_area_insets': obs.get('safe_area_insets') or target.get('safe_area_insets') or {},
            }
            evaluated = native_app_tree.evaluate_step(normalized_nodes, tuple(obs['screen']), eval_step)
            png_bytes = bytes(obs['png'])
            blob_meta = None
            if store_blobs and workspace is not None:
                blob_meta = blob_store.put_blob(workspace, png_bytes, media_type='image/png')
            step_results.append({
                # One step is the observation that a design is compared with, so it says itself what it was taken from.
                'run_id': run_entry['run_id'],
                'platform': target['platform'],
                'axis': axis,
                'density': density or 1.0,
                'chrome_masks': target.get('chrome_masks', []),
                'step_index': index,
                'action': step['action'],
                'driver_mode': getattr(driver, 'driver_mode', 'unknown'),
                'action_meta': action_meta,
                'tree_status': evaluated['tree_status'],
                'capture_status': 'observed' if png_bytes else 'missing',
                'structure_status': 'observed' if evaluated['tree_status'] == 'observed' else 'unobserved',
                'node_count': evaluated['node_count'],
                'screen': evaluated['screen'],
                'failures': evaluated['failures'],
                'warnings': evaluated['warnings'],
                'unobserved': evaluated['unobserved'],
                'issues': evaluated['issues'],
                'nodes': normalized_nodes,
                'keyboard_bounds': obs.get('keyboard_bounds'),
                'safe_area_insets': eval_step['safe_area_insets'],
                'screenshot_sha256': blob_meta['sha256'] if blob_meta else hashlib.sha256(png_bytes).hexdigest(),
                'screenshot_bytes': len(png_bytes),
            })
    except Exception as exc:
        driver.close()
        for problem in driver.unrestored:
            exc.add_note(problem)
        raise
    finally:
        driver.close()

    elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
    all_failures = [f for step_row in step_results for f in step_row['failures']]
    return {
        'run_id': run_entry['run_id'],
        'target_id': target['id'],
        'platform': target['platform'],
        'framework': detected_framework,
        'driver_mode': getattr(driver, 'driver_mode', 'unknown'),
        'density': density or 1.0,
        'chrome_masks': target.get('chrome_masks', []),
        'safe_area_insets': target.get('safe_area_insets', {}),
        'axis': axis,
        'elapsed_ms': elapsed_ms,
        'failure_count': len(all_failures),
        'status': native_app_tree.verdict(step_results),
        'warnings': driver.unrestored,
        'steps': step_results,
    }


async def run_matrix(
    workspace: str | Path | None,
    manifest: dict,
    *,
    approval_sha256: str | None = None,
    driver_factory=None,
    max_parallel: int | None = None,
    store_blobs: bool = True,
) -> dict:
    """Run an approval-gated multi-device verification matrix concurrently."""
    plan = plan_matrix(manifest)
    expected = plan['approval_sha256']
    if approval_sha256 != expected:
        return {
            'schema': schema_ids.ID['deviceFarmReport'],
            'status': 'approval-required',
            'execution': 'blocked',
            'execution_state': 'blocked-approval-required',
            'exit_code': 0,
            'approval_sha256': expected,
            'run_count': plan['run_count'],
            'planned_runs': [row['run_id'] for row in plan['runs']],
        }

    factory = driver_factory or default_driver_factory
    ws_path = Path(workspace).resolve() if workspace is not None else None
    max_cap = int(_farm_limits()['maxParallelDevices'])
    concurrency = max(1, min(max_cap, int(max_parallel or min(max_cap, max(1, plan['run_count'])))))
    semaphore = asyncio.Semaphore(concurrency)
    # Theme and text size belong to the whole device, so its runs go one after the other.
    devices = collections.defaultdict(asyncio.Lock)
    started = time.monotonic()

    async def _run_guarded(entry: dict) -> dict:
        async with devices[_physical_device(entry['target'])], semaphore:
            try:
                return await asyncio.to_thread(
                    _execute_single_run,
                    ws_path,
                    entry,
                    plan['steps'],
                    driver_factory=factory,
                    store_blobs=store_blobs,
                )
            except Exception as exc:
                error = '; '.join((f'{type(exc).__name__}: {exc}', *getattr(exc, '__notes__', ())))
                if plan['run_count'] == 1:
                    raise RuntimeError(f"{entry['run_id']}: {error}") from exc
                # The other devices keep their results.
                target = entry['target']
                return {
                    'run_id': entry['run_id'],
                    'target_id': target['id'],
                    'platform': target['platform'],
                    'axis': entry['axis'],
                    'failure_count': 1,
                    'status': 'failed',
                    'error': error,
                    'steps': [],
                }

    results = await asyncio.gather(*(_run_guarded(entry) for entry in plan['runs']))
    total_ms = round((time.monotonic() - started) * 1000.0, 2)
    counts = collections.Counter(row['status'] for row in results)
    status = next(name for name in ('failed', 'unverified', 'passed') if counts[name])
    return {
        'schema': schema_ids.ID['deviceFarmReport'],
        'name': plan['name'],
        'status': status,
        'execution': 'completed',
        'execution_state': f'executed-{status}',
        'exit_code': native_app_tree.EXIT_CODES[status],
        'approval_sha256': expected,
        'figma_frame': plan.get('figma_frame'),
        'concurrency': concurrency,
        'run_count': len(results),
        'failed_runs': counts['failed'],
        'unverified_runs': counts['unverified'],
        'elapsed_ms': total_ms,
        'runs': results,
    }


def run_matrix_sync(
    workspace: str | Path | None,
    manifest: dict,
    *,
    approval_sha256: str | None = None,
    driver_factory=None,
    max_parallel: int | None = None,
    store_blobs: bool = True,
) -> dict:
    """Synchronous convenience wrapper around :func:`run_matrix`."""
    return asyncio.run(
        run_matrix(
            workspace,
            manifest,
            approval_sha256=approval_sha256,
            driver_factory=driver_factory,
            max_parallel=max_parallel,
            store_blobs=store_blobs,
        )
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    plan_cmd = sub.add_parser('plan', help='Expand a device matrix manifest and print approval_sha256')
    plan_cmd.add_argument('--manifest', type=Path, required=True)

    run_cmd = sub.add_parser('run', help='Execute an approved multi-device verification matrix')
    run_cmd.add_argument('--workspace', type=Path, required=True)
    run_cmd.add_argument('--manifest', type=Path, required=True)
    run_cmd.add_argument('--approve', dest='approval_sha256')
    run_cmd.add_argument('--max-parallel', type=int)
    run_cmd.add_argument('--require-executed', action='store_true')
    run_cmd.add_argument('--out', type=Path)

    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_bytes())
        if args.command == 'plan':
            print(json.dumps(plan_matrix(manifest), ensure_ascii=False, indent=2))
            return 0
        report = run_matrix_sync(
            args.workspace,
            manifest,
            approval_sha256=args.approval_sha256,
            max_parallel=args.max_parallel,
        )
        if args.require_executed and report.get('status') == 'approval-required':
            report['exit_code'] = 2
        # The finished results reach the user also when only the file or only stdout works.
        try:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        finally:
            if args.out is not None:
                private_io.atomic_write_json(args.out, report)
        print(
            f"device-farm: execution_state={report.get('execution_state')} "
            f"exit_code={report.get('exit_code')} runs={report.get('run_count')}",
            file=sys.stderr,
        )
        for run in report.get('runs', ()):
            for warning in run.get('warnings', ()):
                print(f"device-farm: {run['run_id']}: {warning}", file=sys.stderr)
            lacks = {}
            for step in run['steps']:
                for item in step['unobserved']:
                    lacks.setdefault((item['code'], item['how']), []).append(str(step['step_index']))
            for (code, how), steps in lacks.items():
                print(f"device-farm: {run['run_id']}: not observed: {code} (step {', '.join(steps)}). {how}", file=sys.stderr)
        return report['exit_code']
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f'device-farm: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    for stop in (signal.SIGINT, signal.SIGTERM):
        signal.signal(stop, lambda _signum, _frame: _STOPPED.set())
    raise SystemExit(main())
