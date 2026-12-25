#!/usr/bin/env python3
"""Approve, run, verify, and report generic iOS Simulator and Android Emulator app checks."""
from __future__ import annotations

import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
import base64
import hashlib
from html import escape
import json
import math
import os
from pathlib import Path
import plistlib
import re
import shlex
import signal
import subprocess
import tempfile
import time
import zlib

from graph_document import read_json
import local_endpoint
import native_app_tree
import platform_setup
import platform_target
import private_io
import schema_ids

ROOT = Path(__file__).resolve().parents[1]
SPEC_SCHEMA = schema_ids.ID['nativeAppSpec']
REPORT_SCHEMA = schema_ids.ID['nativeAppReport']

MAX_SPEC_BYTES = 256 * 1024
MAX_STEPS = 24
MAX_WAIT_SEC = 15.0
BLANK_WAIT_SEC = 8.0  # iOS reports a launch before the app has drawn its first screen.
MAX_URL_CHARS = 512
MAX_TEXT_INPUT_CHARS = 256
MAX_LAUNCH_ITEMS = 32
MAX_LAUNCH_STR_CHARS = 256
ANDROID_CAPTURE_WORKERS = 2
TOUCH_ANSWER_SEC = 2.0
ALLOWED_ACTIONS = ('launch', 'open_url', 'tap', 'input_text', 'back', 'wait')

SPEC_ID_RE = re.compile(r'[a-z][a-z0-9-]{0,49}')
BUNDLE_ID_RE = re.compile(r'[A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)+')
ANDROID_PKG_RE = re.compile(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+')
ANDROID_ACT_RE = re.compile(r'(?:\.[A-Za-z_$][A-Za-z0-9_$]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*)*|[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*)+)')
DEEPLINK_RE = re.compile(r'[a-z][a-z0-9+.-]{1,31}://[^\s"\'<>\\]{1,500}', re.IGNORECASE)
STEP_NAME_RE = re.compile(r'[^\x00-\x1f\x7f]{1,80}')
ENV_KEY_RE = re.compile(r'[A-Z][A-Z0-9_]{0,63}')
SCHEME_RE = re.compile(r'[A-Za-z0-9_.-]{1,80}')
ONLY_TESTING_RE = re.compile(r'[A-Za-z0-9_./-]{1,160}')
SAFE_ASCII_RE = re.compile(r'[\x20-\x7e]{1,256}')
REMOTE_APK_RE = re.compile(r'/(?:data|system|product|vendor)/[A-Za-z0-9_~./+=-]+\.apk')
SHA256_HEX_RE = local_endpoint.SHA256_RE
IOS_XCRESULT_RE = re.compile(r'(?<![A-Za-z0-9_-])app-(\d+)-(screen|tree)(?![A-Za-z-])')

_ENGINE_FILES = (
    'tools/native_app_tree.py',
    'tools/native_app_verify.py',
    'tools/platform_setup.py',
    'tools/platform_target.py',
    'library/schema-ids.json',
)
_SYSTEM_LINK_ALIASES = {'/', '/var', '/tmp', '/etc'}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def engine_digest() -> tuple[str, str]:
    plugin = read_json(ROOT / 'plugin.json')
    hasher = hashlib.sha256()
    for rel in _ENGINE_FILES:
        path = ROOT / rel
        if path.is_symlink() or not path.is_file():
            raise ValueError('Missing or indirect verifier source: ' + rel)
        hasher.update(rel.encode() + b'\0' + hashlib.sha256(path.read_bytes()).digest())
    return hasher.hexdigest(), plugin['version']


def _reject_symlinks(path: Path, message: str = 'Symlink path is not allowed') -> None:
    if path.is_symlink():
        raise ValueError(message)
    for parent in path.parents:
        if parent.as_posix() in _SYSTEM_LINK_ALIASES:
            break
        if parent.is_symlink():
            raise ValueError(message)


def _resolve_local_path(raw_path: str, base_dir: Path, *, want_dir: bool = False, suffix: str = '') -> Path:
    if not isinstance(raw_path, str) or not raw_path or '\x00' in raw_path:
        raise ValueError('Invalid local file or bundle path')
    raw = Path(raw_path)
    joined = raw if raw.is_absolute() else (base_dir / raw)
    _reject_symlinks(joined)
    resolved = joined.resolve()
    if suffix and resolved.suffix.lower() != suffix:
        raise ValueError(f'Path must end with {suffix}: {raw_path}')
    if want_dir:
        if not resolved.is_dir():
            raise ValueError('Directory not found: ' + raw_path)
    else:
        if not resolved.is_file():
            raise ValueError('Regular file not found: ' + raw_path)
    return resolved


def _require_str(value, pattern: re.Pattern | None, label: str, *, max_len: int = 120) -> str:
    if not isinstance(value, str) or not value or len(value) > max_len:
        raise ValueError(f'Invalid {label}')
    if pattern is not None and not pattern.fullmatch(value):
        raise ValueError(f'Invalid {label}: {value}')
    return value


def _validate_checks(checks) -> dict:
    if checks is None:
        return {}
    if not isinstance(checks, dict):
        raise ValueError('Step checks must be an object')
    allowed = {
        'expect_text', 'expect_id', 'forbid_text', 'allow_ellipsis',
        'require_tree', 'check_offscreen', 'check_clipping', 'check_overlap',
        'edge_tolerance_px', 'clip_tolerance_px', 'overlap_tolerance_px',
    }
    if not checks.keys() <= allowed:
        raise ValueError('Unknown check key: ' + ', '.join(sorted(checks.keys() - allowed)))
    out: dict = {}
    for list_key in ('expect_text', 'expect_id', 'forbid_text', 'allow_ellipsis'):
        if list_key in checks:
            items = checks[list_key]
            if not isinstance(items, list) or len(items) > MAX_STEPS or not all(
                    isinstance(item, str) and 0 < len(item) <= MAX_TEXT_INPUT_CHARS for item in items):
                raise ValueError(f'Invalid {list_key} assertion list')
            out[list_key] = list(items)
    for bool_key in ('require_tree', 'check_offscreen', 'check_clipping', 'check_overlap'):
        if bool_key in checks:
            if type(checks[bool_key]) is not bool:
                raise ValueError(f'Invalid {bool_key} flag')
            out[bool_key] = checks[bool_key]
    for tol_key in ('edge_tolerance_px', 'clip_tolerance_px', 'overlap_tolerance_px'):
        if tol_key in checks:
            val = checks[tol_key]
            if type(val) not in (int, float) or not math.isfinite(val) or val < 0:
                raise ValueError(f'Invalid {tol_key}')
            out[tol_key] = val
    return out


def _validate_selector(selector) -> dict:
    if not isinstance(selector, dict):
        raise ValueError('Target selector must be an object')
    allowed = {'id', 'text', 'label', 'text_contains', 'occurrence'}
    if not selector.keys() <= allowed:
        raise ValueError('Unknown selector key')
    if not any(k in selector for k in ('id', 'text', 'label', 'text_contains')):
        raise ValueError('Target selector requires id, text, label, or text_contains')
    cleaned: dict = {}
    for key in ('id', 'text', 'label', 'text_contains'):
        if key in selector:
            cleaned[key] = _require_str(selector[key], None, f'selector.{key}', max_len=MAX_TEXT_INPUT_CHARS)
    if 'occurrence' in selector:
        occ = selector['occurrence']
        if type(occ) is not int or occ < 0:
            raise ValueError('selector.occurrence must be a non-negative integer')
        cleaned['occurrence'] = occ
    return cleaned


def _validate_android_app(app: dict, base_dir: Path) -> dict:
    if not app.keys() <= {'package', 'activity', 'apk', 'install'}:
        raise ValueError('Unknown Android app property')
    package = _require_str(app.get('package'), ANDROID_PKG_RE, 'app.package', max_len=160)
    activity = _require_str(app.get('activity'), ANDROID_ACT_RE, 'app.activity', max_len=160)
    install = app.get('install', False)
    if type(install) is not bool:
        raise ValueError('app.install must be boolean')
    apk_path = None
    if 'apk' in app and app['apk'] is not None:
        apk_path = _resolve_local_path(app['apk'], base_dir, want_dir=False, suffix='.apk')
    if install and apk_path is None:
        raise ValueError('app.install=true requires app.apk')
    return {
        'package': package,
        'activity': activity,
        'apk': str(apk_path) if apk_path is not None else None,
        'install': install,
    }


def _validate_ios_app(app: dict, base_dir: Path) -> dict:
    if not app.keys() <= {'bundle_id', 'app_path', 'install', 'launch_args', 'launch_env', 'xctest'}:
        raise ValueError('Unknown iOS app property')
    bundle_id = _require_str(app.get('bundle_id'), BUNDLE_ID_RE, 'app.bundle_id', max_len=160)
    install = app.get('install', False)
    if type(install) is not bool:
        raise ValueError('app.install must be boolean')
    app_path = None
    if 'app_path' in app and app['app_path'] is not None:
        app_path = _resolve_local_path(app['app_path'], base_dir, want_dir=True, suffix='.app')
        plist_file = app_path / 'Info.plist'
        if plist_file.is_symlink() or not plist_file.is_file():
            raise ValueError('iOS .app bundle must contain Info.plist')
    if install and app_path is None:
        raise ValueError('app.install=true requires app.app_path')
    launch_args = app.get('launch_args', [])
    if not isinstance(launch_args, list) or len(launch_args) > MAX_LAUNCH_ITEMS or not all(
            isinstance(item, str) and '\x00' not in item and len(item) <= MAX_LAUNCH_STR_CHARS
            for item in launch_args):
        raise ValueError('Invalid app.launch_args')
    launch_env = app.get('launch_env', {})
    if not isinstance(launch_env, dict) or len(launch_env) > MAX_LAUNCH_ITEMS or not all(
            isinstance(k, str) and ENV_KEY_RE.fullmatch(k)
            and isinstance(v, str) and '\x00' not in v and len(v) <= MAX_LAUNCH_STR_CHARS
            for k, v in launch_env.items()):
        raise ValueError('Invalid app.launch_env')
    xctest = None
    if 'xctest' in app and app['xctest'] is not None:
        xc = app['xctest']
        allowed_xc = {'project', 'scheme', 'only_testing', 'derived_data', 'test_without_building'}
        if not isinstance(xc, dict) or not xc.keys() <= allowed_xc:
            raise ValueError('Invalid app.xctest configuration')
        project = _resolve_local_path(xc.get('project'), base_dir, want_dir=True, suffix='.xcodeproj')
        pbx = project / 'project.pbxproj'
        if pbx.is_symlink() or not pbx.is_file():
            raise ValueError('Xcode project must contain project.pbxproj')
        scheme = _require_str(xc.get('scheme'), SCHEME_RE, 'xctest.scheme', max_len=80)
        only_testing = None
        if 'only_testing' in xc and xc['only_testing'] is not None:
            only_testing = _require_str(xc['only_testing'], ONLY_TESTING_RE, 'xctest.only_testing', max_len=160)
        derived_data = None
        if 'derived_data' in xc and xc['derived_data'] is not None:
            raw_dd = xc['derived_data']
            if not isinstance(raw_dd, str) or not raw_dd or '\x00' in raw_dd:
                raise ValueError('Invalid xctest.derived_data path')
            dd_path = Path(raw_dd)
            joined_dd = dd_path if dd_path.is_absolute() else (base_dir / dd_path)
            _reject_symlinks(joined_dd, 'Symlink derived_data path is not allowed')
            if joined_dd.exists() and not joined_dd.is_dir():
                raise ValueError('xctest.derived_data must be a directory')
            derived_data = str(joined_dd.parent.resolve() / joined_dd.name)
        test_without_building = xc.get('test_without_building', False)
        if type(test_without_building) is not bool:
            raise ValueError('xctest.test_without_building must be boolean')
        if test_without_building:
            if derived_data is None:
                raise ValueError('xctest.test_without_building requires xctest.derived_data')
            if not Path(derived_data).is_dir():
                raise ValueError('xctest.test_without_building requires an existing xctest.derived_data directory')
        xctest = {
            'project': str(project),
            'scheme': scheme,
            'only_testing': only_testing,
            'derived_data': derived_data,
            'test_without_building': test_without_building,
        }
    return {
        'bundle_id': bundle_id,
        'app_path': str(app_path) if app_path is not None else None,
        'install': install,
        'launch_args': list(launch_args),
        'launch_env': dict(launch_env),
        'xctest': xctest,
    }


def _validate_steps(raw_steps, platform: str, direct_ios: bool) -> list[dict]:
    if not isinstance(raw_steps, list) or not 1 <= len(raw_steps) <= MAX_STEPS:
        raise ValueError('steps must contain 1 to 24 entries')
    cleaned: list[dict] = []
    for index, raw_step in enumerate(raw_steps):
        if not isinstance(raw_step, dict):
            raise ValueError('Each step must be an object')
        if not raw_step.keys() <= {'name', 'action', 'wait_sec', 'url', 'target', 'coords', 'text', 'checks'}:
            raise ValueError('Unknown step property')
        name = _require_str(raw_step.get('name'), STEP_NAME_RE, 'step.name', max_len=80).strip()
        if not name:
            raise ValueError('step.name must not be blank')
        action = raw_step.get('action')
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f'Unsupported step action: {action}')
        if index == 0 and action != 'launch':
            raise ValueError('First step action must be launch')
        if direct_ios and action in ('tap', 'input_text', 'back'):
            raise ValueError(f'Action {action} requires app.xctest on iOS Simulator; use open_url or app.xctest')
        wait_sec = raw_step.get('wait_sec', 0.0)
        if type(wait_sec) not in (int, float) or not math.isfinite(wait_sec) or not 0 <= wait_sec <= MAX_WAIT_SEC:
            raise ValueError('step.wait_sec must be between 0 and 15 seconds')
        step: dict = {'name': name, 'action': action, 'wait_sec': float(wait_sec), 'checks': _validate_checks(raw_step.get('checks'))}
        if action == 'open_url':
            url = _require_str(raw_step.get('url'), DEEPLINK_RE, 'step.url', max_len=MAX_URL_CHARS)
            step['url'] = url
        elif action == 'tap':
            if 'target' in raw_step and 'coords' in raw_step:
                raise ValueError('tap step accepts target or coords, not both')
            if 'target' in raw_step:
                step['target'] = _validate_selector(raw_step['target'])
            elif 'coords' in raw_step:
                coords = raw_step['coords']
                if not isinstance(coords, list) or len(coords) != 2 or not all(
                        type(v) is int and v >= 0 for v in coords):
                    raise ValueError('tap.coords must be [x, y] non-negative integers')
                step['coords'] = list(coords)
            else:
                raise ValueError('tap step requires target selector or coords')
        elif action == 'input_text':
            if platform == 'android':
                text = _require_str(raw_step.get('text'), SAFE_ASCII_RE, 'step.text', max_len=MAX_TEXT_INPUT_CHARS)
            else:
                text = _require_str(raw_step.get('text'), None, 'step.text', max_len=MAX_TEXT_INPUT_CHARS)
            step['text'] = text
            if 'target' in raw_step and raw_step['target'] is not None:
                step['target'] = _validate_selector(raw_step['target'])
        cleaned.append(step)
    return cleaned


def validate_spec(raw: dict, base_dir: Path) -> dict:
    """Validate and normalize a ``draftmaru-native-app-spec-v1`` dictionary."""
    if not isinstance(raw, dict):
        raise ValueError('App verification spec must be a JSON object')
    if not raw.keys() <= {'schema', 'id', 'title', 'description', 'platform', 'app', 'large', 'steps'}:
        raise ValueError('Unknown top-level property in app spec')
    if raw.get('schema') != SPEC_SCHEMA:
        raise ValueError('Unsupported app verification spec schema')
    spec_id = _require_str(raw.get('id'), SPEC_ID_RE, 'spec.id', max_len=50)
    title = _require_str(raw.get('title'), None, 'spec.title', max_len=120).strip()
    if not title:
        raise ValueError('spec.title must not be blank')
    description = ''
    if 'description' in raw and raw['description'] is not None:
        description = _require_str(raw['description'], None, 'spec.description', max_len=400).strip()
    platform = raw.get('platform')
    if platform not in ('ios', 'android'):
        raise ValueError('platform must be ios or android')
    large = raw.get('large', False)
    if type(large) is not bool:
        raise ValueError('large must be boolean')
    app_raw = raw.get('app')
    if not isinstance(app_raw, dict):
        raise ValueError('app configuration object is required')
    resolved_base = Path(base_dir).resolve()
    app = _validate_android_app(app_raw, resolved_base) if platform == 'android' else _validate_ios_app(app_raw, resolved_base)
    direct_ios = platform == 'ios' and app.get('xctest') is None
    steps = _validate_steps(raw.get('steps'), platform, direct_ios)
    return {
        'schema': SPEC_SCHEMA,
        'id': spec_id,
        'title': title,
        'description': description,
        'platform': platform,
        'app': app,
        'large': large,
        'steps': steps,
    }


def _adb(*args: str, readiness: dict, timeout: int = 45) -> bytes:
    return subprocess.run(
        [readiness['adb'], '-P', str(readiness['port']), '-s', readiness['serial'], *args],
        env=platform_setup.android_environment(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=timeout,
    ).stdout


def _android_remote_apk(package: str, readiness: dict) -> str:
    try:
        raw = _adb('shell', 'pm', 'path', package, readiness=readiness).decode('utf-8', 'replace')
    except subprocess.CalledProcessError as exc:
        # Android ends with 1 and says nothing when it does not know the package.
        if exc.stdout or exc.stderr:
            raise
        raw = ''
    for line in raw.splitlines():
        path = line.strip().removeprefix('package:')
        if path.endswith('/base.apk') and REMOTE_APK_RE.fullmatch(path):
            return path
    for line in raw.splitlines():
        path = line.strip().removeprefix('package:')
        if REMOTE_APK_RE.fullmatch(path):
            return path
    raise ValueError('Android package not installed on emulator: ' + package)


def _android_remote_sha256(remote_path: str, readiness: dict) -> str:
    try:
        out = _adb('shell', 'sha256sum', remote_path, readiness=readiness, timeout=60).decode('utf-8', 'replace').strip()
    except subprocess.SubprocessError:
        out = ''
    digest = out.split(None, 1)[0].lower() if out else ''
    if SHA256_HEX_RE.fullmatch(digest):
        return digest
    return sha(_adb('exec-out', 'cat', remote_path, readiness=readiness, timeout=120))


def _hash_ios_bundle(bundle_dir: Path, bundle_id: str) -> str:
    _reject_symlinks(bundle_dir)
    plist_path = bundle_dir / 'Info.plist'
    if plist_path.is_symlink() or not plist_path.is_file():
        raise ValueError('Missing Info.plist in iOS bundle')
    plist_bytes = plist_path.read_bytes()
    info = plistlib.loads(plist_bytes)
    if info.get('CFBundleIdentifier') != bundle_id:
        raise ValueError(f"iOS bundle identifier mismatch: expected {bundle_id}, found {info.get('CFBundleIdentifier')}")
    exe_name = info.get('CFBundleExecutable')
    if not isinstance(exe_name, str) or not exe_name or '/' in exe_name or '\\' in exe_name:
        raise ValueError('Missing CFBundleExecutable in Info.plist')
    exe_path = bundle_dir / exe_name
    if exe_path.is_symlink() or exe_path.resolve().parent != bundle_dir.resolve() or not exe_path.is_file():
        raise ValueError('Missing or invalid CFBundleExecutable binary')
    return sha(sha(plist_bytes).encode() + b':' + sha(exe_path.read_bytes()).encode())


def inspect_app_identity(spec: dict, readiness: dict) -> dict:
    """Resolve and fingerprint the target simulator/emulator device and app binary."""
    app = spec['app']
    if spec['platform'] == 'android':
        avd_name = _adb('shell', 'getprop', 'ro.boot.qemu.avd_name', readiness=readiness).decode().strip()
        if avd_name != readiness['device']:
            raise ValueError('Dedicated AVD required')
        api = _adb('shell', 'getprop', 'ro.build.version.sdk', readiness=readiness).decode().strip()
        if app['apk']:
            local_apk = Path(app['apk'])
            build = sha(local_apk.read_bytes())
            if not app['install']:
                remote_path = _android_remote_apk(app['package'], readiness)
                remote_sha = _android_remote_sha256(remote_path, readiness)
                if remote_sha != build:
                    raise ValueError('Installed APK does not match local spec apk')
        else:
            remote_path = _android_remote_apk(app['package'], readiness)
            build = _android_remote_sha256(remote_path, readiness)
        return {
            'device': readiness['device'],
            'api': api,
            'package': app['package'],
            'activity': app['activity'],
            'build': build,
            'install': app['install'],
        }

    udid = readiness['device']
    cached_xcode = readiness.get('xcode')
    if isinstance(cached_xcode, str) and cached_xcode.strip():
        xcode = cached_xcode.strip()
    else:
        xcode_res = platform_setup.command('xcodebuild', '-version')
        if xcode_res.returncode:
            raise ValueError('Xcode unavailable for iOS identity check')
        xcode = xcode_res.stdout.strip()
    mode = 'xctest' if app['xctest'] else 'direct'
    parts: list[str] = []
    if mode == 'direct' and not app['install']:
        container = platform_setup.command('xcrun', 'simctl', 'get_app_container', udid, app['bundle_id'], 'app')
        if container.returncode or not container.stdout.strip():
            raise ValueError('App not installed in iOS Simulator: ' + app['bundle_id'])
        parts.append(_hash_ios_bundle(Path(container.stdout.strip()), app['bundle_id']))
    if app['app_path']:
        local = _hash_ios_bundle(Path(app['app_path']), app['bundle_id'])
        if parts and parts != [local]:
            raise ValueError('Installed app does not match local spec app_path')
        parts = [local]
    if app['xctest']:
        pbx = Path(app['xctest']['project']) / 'project.pbxproj'
        parts.append(sha(pbx.read_bytes()))
    return {
        'device': udid,
        'runtime': readiness['runtime'],
        'bundle_id': app['bundle_id'],
        'xcode': xcode,
        'build': sha(':'.join(parts).encode()),
        'install': app['install'],
        'mode': mode,
    }


def _run_android(spec: dict, readiness: dict, large: bool, expected_build: str, capture) -> None:
    app = spec['app']
    package = app['package']
    activity = app['activity']
    if app['install']:
        _adb('install', '-r', app['apk'], readiness=readiness, timeout=180)
        remote_path = _android_remote_apk(package, readiness)
        installed_sha = _android_remote_sha256(remote_path, readiness)
        if installed_sha != expected_build:
            raise ValueError('Installed APK digest mismatch after adb install')

    prev_font_scale = None
    if large:
        raw_scale = _adb('shell', 'settings', 'get', 'system', 'font_scale', readiness=readiness).decode().strip()
        prev_font_scale = raw_scale if re.fullmatch(r'\d+(?:\.\d+)?', raw_scale) else '1.0'

    from concurrent.futures import ThreadPoolExecutor

    current_nodes: list[dict] = []
    png = b''
    try:
        if large:
            _adb('shell', 'settings', 'put', 'system', 'font_scale', '1.3', readiness=readiness)
        with ThreadPoolExecutor(max_workers=ANDROID_CAPTURE_WORKERS) as pool:
            for index, step in enumerate(spec['steps']):
                action = step['action']
                if action == 'launch':
                    _adb('shell', 'am', 'force-stop', package, readiness=readiness)
                    _adb('shell', 'am', 'start', '-W', '-n', shlex.quote(f'{package}/{activity}'), readiness=readiness)
                elif action == 'open_url':
                    _adb('shell', 'am', 'start', '-W', '-a', 'android.intent.action.VIEW',
                         '-d', shlex.quote(step['url']), package, readiness=readiness)
                elif action == 'tap':
                    if 'target' in step:
                        node = native_app_tree.find_target_node(current_nodes, step['target'])
                        l, t, r, b = node['bounds']
                        x, y = int((l + r) // 2), int((t + b) // 2)
                    else:
                        x, y = step['coords']
                        width, height = native_app_tree.validate_png(png)
                        if x >= width or y >= height:
                            raise ValueError(f'A touch at {x}, {y} is outside the screen of {width} x {height}: {step["name"]}')
                    _adb('shell', 'input', 'tap', str(x), str(y), readiness=readiness)
                elif action == 'input_text':
                    if 'target' in step:
                        node = native_app_tree.find_target_node(current_nodes, step['target'])
                        l, t, r, b = node['bounds']
                        _adb('shell', 'input', 'tap', str(int((l + r) // 2)), str(int((t + b) // 2)), readiness=readiness)
                    encoded = shlex.quote(step['text'].replace(' ', '%s'))
                    _adb('shell', 'input', 'text', encoded, readiness=readiness)
                elif action == 'back':
                    _adb('shell', 'input', 'keyevent', 'KEYCODE_BACK', readiness=readiness)
                if step['wait_sec'] > 0:
                    time.sleep(step['wait_sec'])
                before = (current_nodes, png)
                answer_until = time.monotonic() + TOUCH_ANSWER_SEC
                while True:
                    xml_future = pool.submit(_adb, 'exec-out', 'uiautomator', 'dump', '/dev/tty', readiness=readiness)
                    png_future = pool.submit(_adb, 'exec-out', 'screencap', '-p', readiness=readiness)
                    xml_raw = xml_future.result()
                    png = png_future.result()
                    current_nodes = native_app_tree.parse_android_hierarchy(xml_raw, package)
                    if action not in native_app_tree.EFFECT_ACTIONS or before != (current_nodes, png) or time.monotonic() > answer_until:
                        break
                capture(index, current_nodes, png, {'mode': 'uiautomator', 'action': action,
                                                    'app_gone': native_app_tree.android_app_gone(xml_raw, current_nodes)})
    finally:
        if large and prev_font_scale is not None:
            _adb('shell', 'settings', 'put', 'system', 'font_scale', prev_font_scale, readiness=readiness)


def _screen_status(png: bytes) -> str:
    """``blank`` when the middle of the screen has one color. A real design can look like this, so it is never a failure."""
    import device_diff_imaging
    try:
        width, height, pixels = device_diff_imaging.decode_png_rgba(png)
    except (ValueError, OSError, SyntaxError, zlib.error):
        return 'unknown'
    left, right = width // 10 * 4, (width - width // 10) * 4
    rows = [y * width * 4 for y in range(height // 10, height - height // 10)]
    line = pixels[rows[0] + left:rows[0] + left + 4] * ((right - left) // 4)
    return 'blank' if all(pixels[row + left:row + right] == line for row in rows) else 'content'


def _run_ios(spec: dict, readiness: dict, large: bool, capture) -> None:
    app = spec['app']
    udid = readiness['device']
    bundle_id = app['bundle_id']
    if app['install']:
        res = platform_setup.command('xcrun', 'simctl', 'install', udid, app['app_path'], timeout=120)
        if res.returncode:
            raise ValueError('Failed to install iOS .app bundle into simulator: ' + platform_setup.said(res))

    previous_size = None
    if large:
        previous_size = platform_setup.command('xcrun', 'simctl', 'ui', udid, 'content_size').stdout.strip()

    try:
        if large:
            res = platform_setup.command('xcrun', 'simctl', 'ui', udid, 'content_size', 'accessibility-extra-large')
            if res.returncode:
                raise ValueError('Failed to set iOS Dynamic Type size')
        if app['xctest']:
            xc = app['xctest']
            action_arg = 'test-without-building' if xc.get('test_without_building') else 'test'
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                bundle = root / 'run.xcresult'
                attachments = root / 'attachments'
                if xc.get('derived_data'):
                    dd_dir = Path(xc['derived_data'])
                    _reject_symlinks(dd_dir, 'Symlink derived_data path is not allowed')
                    if not xc.get('test_without_building'):
                        dd_dir.mkdir(mode=private_io.PRIVATE_DIR_MODE, parents=True, exist_ok=True)
                    derived_path = str(dd_dir)
                else:
                    derived_path = str(root / 'Build')
                cmd = [
                    'xcodebuild', action_arg,
                    '-project', xc['project'],
                    '-scheme', xc['scheme'],
                    '-jobs', '2',
                    '-destination', 'platform=iOS Simulator,id=' + udid,
                    '-parallel-testing-enabled', 'NO',
                    '-derivedDataPath', derived_path,
                    '-resultBundlePath', str(bundle),
                ]
                if xc.get('only_testing'):
                    cmd.extend(['-only-testing:' + xc['only_testing']])
                result = platform_setup.command(*cmd, timeout=360)
                if result.returncode:
                    raise ValueError('iOS XCUITest verification run failed: ' + platform_setup.xcode_said(result))
                export = platform_setup.command(
                    'xcrun', 'xcresulttool', 'export', 'attachments',
                    '--path', str(bundle), '--output-path', str(attachments), timeout=60,
                )
                if export.returncode:
                    raise ValueError('Failed to export XCTest attachments: ' + platform_setup.said(export))
                manifest = read_json(attachments / 'manifest.json')
                files: dict[tuple[int, str], Path] = {}
                for group in manifest:
                    for item in group.get('attachments', ()):
                        match = IOS_XCRESULT_RE.search(item.get('suggestedHumanReadableName', ''))
                        if not match:
                            continue
                        key = (int(match[1]), match[2])
                        exported = attachments / item['exportedFileName']
                        if (key in files or exported.is_symlink()
                                or exported.resolve().parent != attachments.resolve()
                                or item.get('deviceId') != udid):
                            raise ValueError('Ambiguous or invalid XCTest attachment')
                        files[key] = exported
                for index, step in enumerate(spec['steps']):
                    if (index, 'screen') not in files or (index, 'tree') not in files:
                        raise ValueError(f'Missing XCTest screen/tree attachments for step {index}')
                    nodes = native_app_tree.normalize_ios_tree(read_json(files[index, 'tree']))
                    png = files[index, 'screen'].read_bytes()
                    capture(index, nodes, png, {'mode': 'xctest', 'action': step['action']})
            return

        for index, step in enumerate(spec['steps']):
            action = step['action']
            if action == 'launch':
                platform_setup.command('xcrun', 'simctl', 'terminate', udid, bundle_id)
                env = {**platform_target.ios_environment()}
                for key, value in app['launch_env'].items():
                    env['SIMCTL_CHILD_' + key] = value
                res = platform_setup.command('xcrun', 'simctl', 'launch', udid, bundle_id,
                                             *app['launch_args'], env=env, timeout=30)
                if res.returncode:
                    raise ValueError(f'Failed to launch iOS app in simulator: {bundle_id}: {platform_setup.said(res)}')
            elif action == 'open_url':
                res = platform_setup.command('xcrun', 'simctl', 'openurl', udid, step['url'], timeout=30)
                if res.returncode:
                    raise ValueError('Failed to open deep link URL in iOS Simulator: ' + platform_setup.said(res))
            if step['wait_sec'] > 0:
                time.sleep(step['wait_sec'])
            deadline = time.monotonic() + BLANK_WAIT_SEC
            while True:
                shot = platform_setup.command('xcrun', 'simctl', 'io', udid, 'screenshot', '--type=png', '-', binary=True)
                if shot.returncode:
                    raise ValueError('Failed to capture iOS Simulator screenshot')
                if action not in ('launch', 'open_url') or time.monotonic() >= deadline or _screen_status(shot.stdout) != 'blank':
                    break
                time.sleep(.5)
            services = platform_setup.command('xcrun', 'simctl', 'spawn', udid, 'launchctl', 'list')
            if services.returncode:
                raise ValueError('Failed to ask the iOS Simulator which apps run: ' + platform_setup.said(services))
            capture(index, None, shot.stdout, {'mode': 'direct', 'action': action, 'app_gone': native_app_tree.ios_app_gone(services.stdout, bundle_id)})
    finally:
        if large:
            restored = previous_size if previous_size not in ('', 'unknown', 'unsupported') else 'large'
            platform_setup.command('xcrun', 'simctl', 'ui', udid, 'content_size', restored)


def _unchanged(earlier: list[dict], action: str, nodes: list[dict] | None, digest: str) -> bool:
    """Whether a step that should change the screen left it as the step before did."""
    # shortcut: a clock or an animation that moves in between also counts as an answer, until a touch can be traced in the app.
    return action in native_app_tree.EFFECT_ACTIONS and bool(earlier) and (earlier[-1]['nodes'], earlier[-1]['sha256']) == (nodes, digest)


def _build_request(spec: dict, spec_bytes: bytes, readiness: dict, identity: dict, large: bool) -> dict:
    engine, engine_version = engine_digest()
    return {
        'engine': engine,
        'engine_version': engine_version,
        'tools_sha256': sha(json.dumps(readiness, sort_keys=True).encode()),
        'platform': spec['platform'],
        'spec_id': spec['id'],
        'spec_title': spec['title'],
        'spec_sha256': sha(spec_bytes),
        'environment': identity,
        'large': large,
    }


def _remember_target(platform: str, readiness: dict) -> None:
    if platform == 'android':
        chosen = platform_setup.android_environment()
        chosen.update(DRAFTMARU_AVD=readiness['device'], DRAFTMARU_ANDROID_SERIAL=readiness['serial'])
        platform_target.remember('android', chosen)
    elif platform == 'ios':
        chosen = platform_target.ios_environment()
        chosen['DRAFTMARU_SIMULATOR_ID'] = readiness['device']
        platform_target.remember('ios', chosen)


def _format_app_label(request: dict) -> str:
    env = request['environment']
    if request['platform'] == 'android':
        return f"{env.get('package', '')} ({env.get('activity', '')})"
    return f"{env.get('bundle_id', '')} [{env.get('mode', 'direct')}]"


def render_report(
    record: dict,
    out_html: Path,
    pngs: dict[str, bytes],
) -> None:
    """Render an offline CSP-protected HTML verification report with inline step screenshots."""
    raw_out = Path(out_html).expanduser().absolute()
    _reject_symlinks(raw_out, 'Refusing symlink report destination')
    out = raw_out.parent.resolve() / raw_out.name
    request = record['request']
    platform_label = 'iOS Simulator' if request['platform'] == 'ios' else 'Android Emulator'
    overall = record['status']
    title = escape(request['spec_title'], quote=True)
    spec_id = escape(request['spec_id'], quote=True)
    app_label = escape(_format_app_label(request), quote=True)
    device_label = escape(str(request['environment'].get('device', '')), quote=True)
    build_short = escape(str(request['environment'].get('build', ''))[:12], quote=True)
    large_label = '큰 글씨(Large Text)' if request.get('large') else '기본 글씨(Default)'
    verdict_ko = {'passed': '통과', 'failed': '실패', 'unverified': '미검증'}

    sections: list[str] = []
    for row in record['steps']:
        step_status = native_app_tree.verdict([row])
        step_label = verdict_ko[step_status]
        tree_badge = (
            '<span class="badge warn">트리 미관찰(direct mode)</span>'
            if row['tree_status'] == 'unobserved'
            else f'<span class="badge ok">트리 관찰({row["node_count"]}개 노드)</span>'
        )
        if row.get('screen_status') == 'blank':
            tree_badge += ' <span class="badge warn">빈 화면일 수 있음</span>'
        failures_html = ', '.join(escape(item, quote=True) for item in row['failures']) or '없음'
        issues_html = ''.join(
            f'<li><code>{escape(str(issue.get("code", "")), quote=True)}</code>'
            + (f' — {escape(str(issue.get("text") or issue.get("expected") or issue.get("detail") or ""), quote=True)}'
               if any(issue.get(k) for k in ('text', 'expected', 'detail')) else '')
            + '</li>'
            for issue in row.get('issues', ())
        ) + ''.join(f'<li><code>{escape(item["code"], quote=True)}</code> 관찰 못 함 — {escape(item["how"], quote=True)}</li>' for item in row['unobserved'])
        sections.append(
            f'<section data-result="{step_status}">'
            f'<h2>{row["index"] + 1}. {escape(row["name"], quote=True)} '
            f'<span class="meta">({escape(row["action"], quote=True)})</span> '
            f'<b>{step_label}</b></h2>'
            f'<p>{tree_badge} · 화면 {row["screen"][0]}×{row["screen"][1]}px · 실패: {failures_html}</p>'
            + (f'<ul>{issues_html}</ul>' if issues_html else '')
            + f'<img alt="{escape(row["name"], quote=True)}" src="data:image/png;base64,{base64.b64encode(pngs[row["screenshot"]]).decode()}">'
            f'</section>'
        )

    document = f'''<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>{title} · 네이티브 앱 검수</title>
<style>
*{{box-sizing:border-box}}
body{{margin:auto;max-width:1040px;padding:32px 24px 72px;background:#fff;color:#18201f;font:15px/1.55 system-ui,sans-serif;overflow-wrap:anywhere}}
header{{border-bottom:1px solid #d4dcd9;padding-bottom:16px;margin-bottom:24px}}
h1{{margin:6px 0 8px;font-size:1.75rem}}
h2{{margin:0 0 8px;font-size:1.15rem;display:flex;flex-wrap:wrap;gap:8px;align-items:center}}
.meta{{color:#52615d;font-weight:500}}
b,.badge{{display:inline-block;padding:2px 9px;border-radius:6px;font-size:.86rem}}
[data-result=passed] b,.ok{{background:#e1f4ec;color:#126049}}
[data-result=failed] b{{background:#ffebe9;color:#a1251d}}
[data-result=unverified] b{{background:#fff4dc;color:#7a5200}}
.warn{{background:#fff4dc;color:#7a5200}}
section{{border-top:3px solid #cfd8d5;padding:16px 0 28px}}
section[data-result=failed]{{border-top-color:#a1251d}}
section[data-result=unverified]{{border-top-color:#7a5200}}
section[data-result=passed]{{border-top-color:#126049}}
img{{display:block;max-width:380px;width:100%;height:auto;border:1px solid #dce2e0;border-radius:10px;margin-top:12px}}
ul{{margin:8px 0 0;padding-left:20px}}
</style></head><body><header data-result="{escape(overall, quote=True)}">
<strong>{escape(platform_label, quote=True)} · {spec_id} · {large_label}</strong>
<h1>{title} <b>{verdict_ko[overall]}</b></h1>
<p>앱: <code>{app_label}</code> · 기기: <code>{device_label}</code> · 빌드 SHA-256: <code>{build_short}</code></p>
</header><main>{''.join(sections)}</main></body></html>'''
    private_io.write_private_new(out, document.encode('utf-8'))


def run_spec(
    spec_path: Path,
    *,
    approve: str | None = None,
    out: Path | None = None,
    prepare: bool = False,
    large_override: bool | None = None,
) -> tuple[int, dict]:
    """Run two-phase approved verification for ``spec_path`` and return ``(exit_code, payload)``."""
    spec_file = _resolve_local_path(str(spec_path), Path.cwd())
    spec_bytes = spec_file.read_bytes()
    if len(spec_bytes) > MAX_SPEC_BYTES:
        raise ValueError('App verification spec exceeds byte limit')
    raw_spec = read_json(spec_file)
    spec = validate_spec(raw_spec, spec_file.parent)
    large = spec['large'] if large_override is None else bool(large_override)

    readiness = platform_setup.inspect(spec['platform'], True if prepare else 'local')
    if readiness['state'] != 'ready':
        return 2, {'platform': spec['platform'], 'readiness': readiness, 'status': 'not-run'}

    identity = inspect_app_identity(spec, readiness)
    request = _build_request(spec, spec_bytes, readiness, identity, large)
    digest = sha(json.dumps(request, sort_keys=True).encode())
    if approve is None:
        return 0, {'status': 'approval-required', 'request': request, 'approve': digest}
    if approve != digest or out is None:
        raise ValueError('Review the current app spec, binary digest, and target device before running')

    raw_out = Path(out).expanduser().absolute()
    _reject_symlinks(raw_out, 'Output path must not contain symlinks')
    out_dir = raw_out.parent.resolve() / raw_out.name
    out_dir.mkdir(mode=private_io.PRIVATE_DIR_MODE, parents=True, exist_ok=False)
    _remember_target(spec['platform'], readiness)

    report: dict = {
        'schema': REPORT_SCHEMA,
        'request': request,
        'approval': digest,
        'tools': readiness,
        'started': time.time(),
        'ended': 0.0,
        'steps': [],
        'status': 'incomplete',
        'failure': None,
    }

    captured_pngs: dict[str, bytes] = {}

    def capture(step_index: int, nodes: list[dict] | None, png: bytes, meta: dict) -> None:
        width, height = native_app_tree.validate_png(png)
        step = spec['steps'][step_index]
        evaluation = native_app_tree.evaluate_step(nodes, (width, height), {
            **step, 'app_gone': meta.get('app_gone'), 'unchanged': _unchanged(report['steps'], step['action'], nodes, sha(png))})
        filename = f'{step_index:02}.png'
        private_io.atomic_write(out_dir / filename, png, create_parent=False)
        captured_pngs[filename] = bytes(png)
        report['steps'].append({
            'index': step_index,
            'name': step['name'],
            'action': step['action'],
            'checks': step['checks'],
            'screenshot': filename,
            'sha256': sha(png),
            'screen': [width, height],
            'tree_status': evaluation['tree_status'],
            'screen_status': _screen_status(png),
            'node_count': evaluation['node_count'],
            'nodes': nodes,
            'issues': evaluation['issues'],
            'failures': evaluation['failures'],
            'warnings': evaluation['warnings'],
            'unobserved': evaluation['unobserved'],
            'meta': meta,
        })

    try:
        if spec['platform'] == 'android':
            _run_android(spec, readiness, large, identity['build'], capture)
        else:
            _run_ios(spec, readiness, large, capture)
        if (sha(spec_file.read_bytes()) != request['spec_sha256']
                or inspect_app_identity(spec, readiness) != identity
                or platform_setup.inspect(spec['platform']) != readiness):
            raise ValueError('Stale app spec, build, or device state')
        report['status'] = native_app_tree.verdict(report['steps'])
        report['ended'] = time.time()
        render_report(report, out_dir / 'report.html', captured_pngs)
    except Exception as exc:
        report['failure'] = type(exc).__name__
        raise
    finally:
        if not report['ended']:
            report['ended'] = max(time.time(), report['started'])
        private_io.atomic_write_json(out_dir / 'result.json', report, create_parent=False)

    return native_app_tree.EXIT_CODES[report['status']], {
        'status': report['status'],
        'steps': len(report['steps']),
        'judged': 'screenshots-only' if any(not row['node_count'] for row in report['steps']) else 'view-tree',
        'blank_screens': [row['name'] for row in report['steps'] if row['screen_status'] == 'blank'],
        'failures': [
            {'step': row['name'], 'failures': row['failures']}
            for row in report['steps'] if row['failures']
        ],
        'unobserved': _lacks(report['steps']),
        'out': str(out_dir),
    }


def _lacks(steps: list[dict]) -> list[dict]:
    lacks: dict = {}
    for row in steps:
        for item in row['unobserved']:
            lacks.setdefault(item['code'], {**item, 'steps': []})['steps'].append(row['name'])
    return list(lacks.values())


def verify_report(
    result_path: Path,
    spec_path: Path | None = None,
    *,
    png_out: dict[str, bytes] | None = None,
) -> dict:
    """Independently re-verify a recorded ``result.json``, PNG screenshots, and tree evaluations.

    A report of an earlier version that passed without the evidence that a pass needs now comes back as ``unverified``.
    """
    path = _resolve_local_path(str(result_path), Path.cwd())
    record = read_json(path)
    if not isinstance(record, dict) or record.get('schema') != REPORT_SCHEMA:
        raise ValueError('Unsupported verification report schema')
    request = record.get('request')
    if not isinstance(request, dict) or request.get('platform') not in ('ios', 'android'):
        raise ValueError('Malformed report request')
    expected_approval = sha(json.dumps(request, sort_keys=True).encode())
    if record.get('approval') != expected_approval:
        raise ValueError('Approval digest mismatch')
    if (record.get('status') not in native_app_tree.EXIT_CODES or record.get('failure') is not None
            or type(record.get('started')) not in (int, float)
            or type(record.get('ended')) not in (int, float)
            or not 0 < record['started'] <= record['ended']
            or not isinstance(record.get('steps'), list) or not record['steps']):
        raise ValueError('Incomplete or failed report lifecycle')
    env = request.get('environment')
    if not isinstance(env, dict) or not SHA256_HEX_RE.fullmatch(str(env.get('build', ''))):
        raise ValueError('Missing app binary digest in report')

    spec = None
    if spec_path is not None:
        spec_file = _resolve_local_path(str(spec_path), Path.cwd())
        spec_bytes = spec_file.read_bytes()
        if sha(spec_bytes) != request.get('spec_sha256'):
            raise ValueError('Spec file digest mismatch')
        spec = validate_spec(read_json(spec_file), spec_file.parent)
        if spec['platform'] != request['platform'] or spec['id'] != request['spec_id']:
            raise ValueError('Spec identity mismatch')
        if len(record['steps']) != len(spec['steps']):
            raise ValueError('Step count mismatch against spec')

    for index, row in enumerate(record['steps']):
        if not isinstance(row, dict) or row.get('index') != index or row.get('screenshot') != f'{index:02}.png':
            raise ValueError(f'Corrupt step metadata at index {index}')
        if spec is not None:
            spec_step = spec['steps'][index]
            if (row.get('name') != spec_step['name'] or row.get('action') != spec_step['action']
                    or row.get('checks') != spec_step['checks']):
                raise ValueError(f'Step specification mismatch at index {index}')
        shot = path.parent / row['screenshot']
        _reject_symlinks(shot)
        if not shot.is_file():
            raise ValueError('Missing step screenshot: ' + row['screenshot'])
        png = shot.read_bytes()
        if sha(png) != row.get('sha256'):
            raise ValueError('Screenshot checksum mismatch: ' + row['screenshot'])
        width, height = native_app_tree.validate_png(png)
        if row.get('screen') != [width, height]:
            raise ValueError('Screen dimension mismatch: ' + row['screenshot'])
        if row.get('screen_status') != _screen_status(png):
            raise ValueError('Screen status mismatch: ' + row['screenshot'])
        if png_out is not None:
            png_out[row['screenshot']] = png
        nodes = row.get('nodes')
        if row.get('tree_status') == 'observed':
            if not isinstance(nodes, list):
                raise ValueError('Observed tree step requires node list')
        elif row.get('tree_status') == 'unobserved':
            if nodes is not None:
                raise ValueError('Unobserved tree step must not carry node list')
        else:
            raise ValueError('Unknown tree_status value')
        earlier_version = 'unobserved' not in row
        app_gone = (row.get('meta') or {}).get('app_gone')
        if earlier_version and app_gone == 'home' and row.get('action') not in ('launch', 'open_url'):
            app_gone = None  # It was a warning up to version 4.3.0.
        re_eval = native_app_tree.evaluate_step(nodes, (width, height), {
            'checks': row.get('checks', {}), 'action': row.get('action'), 'app_gone': app_gone,
            'unchanged': _unchanged(record['steps'][:index], row.get('action'), nodes, row['sha256'])})
        if (row.get('failures') != re_eval['failures']
                or row.get('tree_status') != re_eval['tree_status']
                or row.get('node_count') != re_eval['node_count']):
            raise ValueError('Observed tree evaluation mismatch at index ' + str(index))
        if not earlier_version and [item['code'] for item in row['unobserved']] != [item['code'] for item in re_eval['unobserved']]:
            raise ValueError('Observed tree evaluation mismatch at index ' + str(index))
        row['unobserved'] = re_eval['unobserved']
    status = native_app_tree.verdict(record['steps'])
    if record['status'] == 'passed' and status == 'unverified' and earlier_version:
        record['status'] = status
    if record['status'] != status:
        raise ValueError('Overall status contradicts step failures')
    return record


def init_spec(
    platform: str,
    out_path: Path,
    *,
    spec_id: str | None = None,
    title: str | None = None,
    bundle_id: str | None = None,
    package: str | None = None,
    activity: str | None = None,
    apk: str | None = None,
    app_path: str | None = None,
) -> Path:
    """Create a starter native app verification spec JSON cleanly with exclusive write."""
    if platform == 'android':
        app: dict = {
            'package': package or 'com.example.app',
            'activity': activity or '.MainActivity',
            'install': bool(apk),
        }
        if apk:
            app['apk'] = apk
        default_id = 'sample-android-app'
        default_title = 'Android 앱 검수'
        checks = {'check_offscreen': True, 'check_clipping': True, 'check_overlap': True}
    else:
        app = {
            'bundle_id': bundle_id or 'com.example.app',
            'install': bool(app_path),
        }
        if app_path:
            app['app_path'] = app_path
        default_id = 'sample-ios-app'
        default_title = 'iOS 앱 검수'
        checks = {'check_offscreen': False, 'check_clipping': False, 'check_overlap': False}
    payload = {
        'schema': SPEC_SCHEMA,
        'id': _require_str(spec_id or default_id, SPEC_ID_RE, 'spec.id', max_len=50),
        'title': title or default_title,
        'platform': platform,
        'app': app,
        'large': False,
        'steps': [
            {'name': '첫 화면 실행', 'action': 'launch', 'wait_sec': 1.0, 'checks': checks},
        ],
    }
    raw_target = Path(out_path).expanduser().absolute()
    _reject_symlinks(raw_target, 'Spec path must not contain symlinks')
    target = raw_target.parent.resolve() / raw_target.name
    for key in ('apk', 'app_path'):
        # The user names the file from the current folder, but a spec names it from its own folder.
        if key in app and not Path(app[key]).is_absolute() and Path(app[key]).exists():
            app[key] = os.path.relpath(app[key], target.parent)
    private_io.write_private_new(target, json.dumps(payload, ensure_ascii=False, indent=2) + '\n')
    return target


def stop(signum, _frame):
    signal.signal(signum, signal.SIG_IGN)  # The run now gives the device its own text size back.
    raise SystemExit(128 + signum)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest='command', required=True)

    p_init = subparsers.add_parser('init', help='Write a starter native app verification spec JSON')
    p_init.add_argument('--platform', choices=('ios', 'android'), required=True)
    p_init.add_argument('--out', type=Path, required=True)
    p_init.add_argument('--id')
    p_init.add_argument('--title')
    p_init.add_argument('--bundle-id')
    p_init.add_argument('--package')
    p_init.add_argument('--activity')
    p_init.add_argument('--apk')
    p_init.add_argument('--app-path')

    p_run = subparsers.add_parser('run', help='Inspect or execute an approved native app verification spec')
    p_run.add_argument('--spec', type=Path, required=True)
    p_run.add_argument('--approve')
    p_run.add_argument('--out', type=Path)
    p_run.add_argument('--prepare', action='store_true')
    p_run.add_argument('--large', action='store_true')

    p_verify = subparsers.add_parser('verify', help='Independently re-verify a saved result.json')
    p_verify.add_argument('--result', type=Path, required=True)
    p_verify.add_argument('--spec', type=Path)

    p_report = subparsers.add_parser('report', help='Verify result.json and render standalone HTML report')
    p_report.add_argument('--result', type=Path, required=True)
    p_report.add_argument('--spec', type=Path)
    p_report.add_argument('--out', type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == 'init':
            created = init_spec(
                args.platform, args.out,
                spec_id=args.id, title=args.title, bundle_id=args.bundle_id,
                package=args.package, activity=args.activity, apk=args.apk, app_path=args.app_path,
            )
            print(json.dumps({'status': 'created', 'path': str(created)}, ensure_ascii=False))
            return 0
        if args.command == 'run':
            code, payload = run_spec(
                args.spec,
                approve=args.approve,
                out=args.out,
                prepare=args.prepare,
                large_override=True if args.large else None,
            )
            print(json.dumps(payload, ensure_ascii=False))
            return code
        if args.command == 'verify':
            record = verify_report(args.result, args.spec)
            print(json.dumps({
                'status': 'verified',
                'result_status': record['status'],
                'steps': len(record['steps']),
                'unobserved': _lacks(record['steps']),
            }, ensure_ascii=False))
            return 0
        verified_pngs: dict[str, bytes] = {}
        record = verify_report(args.result, args.spec, png_out=verified_pngs)
        render_report(record, args.out, verified_pngs)
        print(json.dumps({'status': 'rendered', 'out': str(args.out)}, ensure_ascii=False))
        return 0
    except (ImportError, OSError, ValueError, KeyError, plistlib.InvalidFileException, subprocess.SubprocessError) as exc:
        reason = str(exc) if isinstance(exc, (OSError, ValueError)) else type(exc).__name__
        if isinstance(exc, subprocess.CalledProcessError):
            reason = platform_setup.said(exc) or reason
        next_action = 'choose-new-output' if getattr(exc, 'errno', None) in private_io.OUTPUT_ERRORS else 'inspect-app-spec'
        print(json.dumps({'status': 'not-run', 'reason': reason, 'next_action': next_action},
                         ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, stop)
    sys.exit(main())
