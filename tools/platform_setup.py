"""Probe only requested verification targets. Preparation is explicit and scoped to this call."""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
import json
import os
from pathlib import Path
import re
import plistlib
import platform
import shutil
import socket
import subprocess
import time
import tempfile

import local_endpoint
import private_io
import platform_target
from graph_document import decode_json, read_json

PLATFORMS = ('web', 'ios', 'android')
SAMPLE = Path(__file__).resolve().parents[1] / 'examples/platform-design'
TARGETS = read_json(SAMPLE / 'targets.json')
AVD = os.environ.get('DRAFTMARU_AVD', 'Draftmaru-BookingReview')
IOS_DEVICE = 'Draftmaru Booking Review'
SERIAL = os.environ.get('DRAFTMARU_ANDROID_SERIAL', TARGETS['android']['serial'])
BROWSER_CONFIG = Path('.draftmaru/playwright-mcp.json')


def targets(query):
    query = query.lower()
    if re.search(r'문서|가이드|사용법|설명|documentation|manual', query):
        return []
    if not re.search(r'검수|실행 검증|실행해|시뮬레이터|에뮬레이터|run test|verify|emulator|simulator', query):
        return []
    return [key for key, pattern in (('web', r'웹|브라우저|\bweb\b|browser'), ('ios', r'아이폰|ios|아이패드'),
                                     ('android', r'안드로이드|android'))
            if re.search(pattern, query) and not re.search('(?:' + pattern + r')(?:은|는|을|를)?\s*(?:제외|빼고|말고)', query)]


def status(state, action=None, **detail):
    return {'state': state, 'next_action': action, **detail}


def command(*argv, timeout=20, env=None, binary=False):
    if env is None and argv[0] in ('xcrun','xcodebuild'):
        env = platform_target.ios_environment()
    if binary and argv[:3] == ('xcrun','simctl','io') and argv[-1] == '-':
        with tempfile.TemporaryDirectory() as temp:
            # Some simctl builds write a file named "-" despite advertising stdout.
            image = Path(temp)/'display.png'
            result = subprocess.run([*argv[:-1],str(image)],stdin=subprocess.DEVNULL,capture_output=True,timeout=timeout,env=env)
            result.stdout = image.read_bytes() if image.is_file() else b''
            return result
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=not binary, timeout=timeout, env=env)


_DEFAULT_COMMAND = command


def said(result) -> str:
    """What a command that failed printed, on one line."""
    text = result.stderr or result.stdout or b''
    return ' '.join((text if isinstance(text, str) else text.decode('utf-8', 'replace')).split())[:500]


def xcode_said(result) -> str:
    """The first error of xcodebuild, which can stand after thousands of lines about the build."""
    for text in (result.stderr, result.stdout):
        if error := re.search(r'(?ms)^(?:\S[^\n]*: )?error: .*', text):
            return ' '.join(error[0][:2000].split())[:500]
    return said(result)


def _run_probes(specs, *, parallel=None):
    use_parallel = (command is _DEFAULT_COMMAND) if parallel is None else bool(parallel)
    if not use_parallel or len(specs) <= 1:
        return [command(*argv) for argv in specs]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(specs)) as pool:
        futures = [pool.submit(command, *argv) for argv in specs]
        return [future.result() for future in futures]


def screen_ready(*args,env=None):
    image = command(*args,timeout=15,env=env,binary=True)
    return (not image.returncode and isinstance(image.stdout,bytes) and
            image.stdout.startswith(b'\x89PNG\r\n\x1a\n') and image.stdout.endswith(b'IEND\xaeB`\x82'))


def release_order(value):
    return tuple(int(n) for n in re.findall(r'\d+',value))


def terminate_state(line):
    if re.search('fail|cancel|error',line):
        return 'failed'
    if re.search('complet|finish|installed',line):
        return 'completed'
    if re.search('start|request|progress|resum',line):
        return 'downloading'
    return 'unknown'


def runtime_download():
    if shutil.which('pgrep') and command('pgrep', '-f', r'(^|/)xcodebuild .*-downloadPlatform iOS').returncode == 0:
        return 'downloading'
    if not Path('/usr/bin/log').is_file():
        return 'unknown'
    predicate = ('(process == "mobileassetd" OR process == "Xcode") AND '
                 '(eventMessage CONTAINS[c] "iOSSimulator" OR eventMessage CONTAINS[c] "iOS Simulator") '
                 'AND eventMessage CONTAINS[c] "download"')
    logs = command('/usr/bin/log', 'show', '--last', '1h', '--style', 'compact', '--predicate', predicate)
    if logs.returncode:
        return 'unknown'
    for line in reversed(logs.stdout.lower().splitlines()):
        if 'download' not in line or 'predicate' in line:
            continue
        state = terminate_state(line)
        if state != 'unknown':
            return state
    return 'unknown'


def ios(prepare):
    selection = platform_target.ios_environment()
    developer = selection.get('DEVELOPER_DIR')
    if developer and not Path(developer).is_dir():
        return status('invalid-selection', '선택한 DEVELOPER_DIR 경로를 확인하세요.')
    if not shutil.which('xcodebuild') or not shutil.which('xcrun'):
        return status('missing-tool', '기존 Xcode를 선택하거나 Mac App Store에서 호환 안정판을 설치하세요.')
    selected, version, launch, sdk, attachments, result = _run_probes((
        ('xcrun', '--find', 'xcodebuild'),
        ('xcodebuild', '-version'),
        ('xcodebuild', '-checkFirstLaunchStatus'),
        ('xcrun', '--sdk', 'iphonesimulator', '--show-sdk-version'),
        ('xcrun', 'xcresulttool', 'help', 'export', 'attachments'),
        ('xcrun', 'simctl', 'list', '--json'),
    ))
    if selected.returncode or version.returncode:
        if 'license' in (selected.stderr + version.stderr).lower():
            return status('license', '선택한 Xcode를 열어 사용자가 약관을 검토하세요.')
        return status('invalid-selection', '현재 개발자 도구 경로에서 Xcode를 실행할 수 없습니다.')
    info = {'xcode':version.stdout.strip(), 'tool':selected.stdout.strip()}
    choice = os.getenv('DRAFTMARU_XCODE_VERSION')
    if choice and version.stdout.splitlines()[0] != 'Xcode ' + choice:
        return status('invalid-selection', '선택한 버전의 DEVELOPER_DIR를 지정하세요.', **info)
    if launch.returncode:
        return status('first-launch' if 'license' not in launch.stderr.lower() else 'license',
                      '선택한 Xcode를 열고 약관과 추가 구성 요소 설치를 직접 확인하세요.', **info)
    if sdk.returncode:
        return status('missing-sdk', '선택한 Xcode에서 iPhone Simulator SDK를 확인하세요.', **info)
    info['sdk'] = sdk.stdout.strip()
    if attachments.returncode:
        if re.search('unknown subcommand|unrecognized subcommand|unknown argument', attachments.stderr, re.I):
            return status('unsupported-feature',
                          '이 Xcode는 검수 화면을 내보내는 xcresulttool export attachments를 지원하지 않습니다. '
                          '해당 기능이 있는 Xcode를 이 작업에만 선택하세요.', **info)
        return status('missing-component', 'Xcode의 xcresulttool 구성 요소를 확인하세요.', **info)
    if result.returncode:
        return status('core-simulator-unavailable', 'Xcode의 추가 구성 요소 설치를 완료하세요.', **info)
    data = decode_json(result.stdout)
    runtimes = [r for r in data['runtimes'] if r.get('isAvailable') and '.iOS-' in r['identifier']]
    if not runtimes:
        download_state = runtime_download()
        if download_state == 'downloading':
            return status('downloading', '기존 iOS 다운로드가 끝나면 다시 확인합니다.', **info)
        if download_state == 'unknown':
            return status('download-unconfirmed', 'Xcode 설정의 Components에서 iOS 다운로드 여부를 확인하세요.', **info)
        return status('download-' + download_state,
                      '이전 다운로드가 끝났지만 설치된 런타임이 없습니다. Components에서 결과를 확인하세요.', **info)
    requested = selection.get('DRAFTMARU_SIMULATOR_ID')
    owned = Path('.draftmaru/review-simulator.json')
    if not os.environ.get('DRAFTMARU_SIMULATOR_ID'):
        remembered = [requested]
        if owned.is_file() and not owned.is_symlink():
            remembered.append(read_json(owned)['device'])
        # A remembered device that was deleted is no choice any more, so --prepare can make a new one.
        usable = {device['udid'] for rows in data['devices'].values() for device in rows if device.get('isAvailable')}
        requested = next((udid for udid in remembered if udid in usable), None)
    runtime_choice = selection.get('DRAFTMARU_IOS_RUNTIME')
    if runtime_choice:
        runtimes = [r for r in runtimes if runtime_choice in (r.get('version'),r['identifier'])]
        if not runtimes:
            return status('missing-runtime', '지정한 iOS 런타임을 확인하세요.', **info)
    devices = [(runtime['identifier'], device) for runtime in runtimes
               for device in data['devices'].get(runtime['identifier'], []) if device.get('isAvailable')
               and (device['name'] == IOS_DEVICE or re.fullmatch('Draftmaru-[a-zA-Z0-9-]+', device['name']))
               and (not requested or requested == device['udid'])]
    if not devices:
        if prepare is True and not requested:
            compatible = [r for r in runtimes if any(d.get('productFamily') == 'iPhone' for d in r.get('supportedDeviceTypes', []))]
            if not compatible:
                return status('missing-device-type', '호환되는 iPhone 기기 유형을 확인하세요.', **info)
            runtime = max(compatible,key=lambda r:release_order(r.get('version',r['identifier'])))
            phones = [d['identifier'] for d in runtime['supportedDeviceTypes'] if d.get('productFamily') == 'iPhone']
            result = command('xcrun', 'simctl', 'create', IOS_DEVICE, phones[0], runtime['identifier'])
            if not result.returncode:
                private_io.atomic_write_json(owned, {'device': result.stdout.strip()})
                return ios(False)
            return status('create-failed', '선택한 런타임과 기기 유형의 호환성을 확인하세요.', **info)
        return status('missing-device', '전용 iPhone 시뮬레이터가 필요합니다.')
    if len(devices) != 1:
        return status('device-conflict', '전용 기기가 여러 개여서 선택을 보류했습니다.')
    if not requested:
        return status('device-unconfirmed', '승인한 전용 Simulator의 UDID를 지정하세요.', **info)
    runtime, device = devices[0]
    udid = device['udid']
    if device['state'] == 'Booted':
        try:
            boot = command('xcrun', 'simctl', 'bootstatus', udid, timeout=12)
        except subprocess.TimeoutExpired:
            return status('booting', 'Booted 표시 후 시스템 앱 준비가 끝나기를 기다립니다.', **info)
        if boot.returncode or ('isTerminal=NO' in boot.stdout and 'Finished' not in boot.stdout):
            return status('boot-failed' if boot.returncode else 'booting', 'Simulator 시스템 앱 상태를 확인하세요.', **info)
        if command('xcrun', 'simctl', 'getenv', udid, 'HOME').returncode == 0:
            if not screen_ready('xcrun','simctl','io',udid,'screenshot','--type=png','-'):
                return status('ui-unavailable', '부팅이 끝났지만 Simulator 화면 응답이 없습니다.', **info)
            return status('ready', runtime=runtime, device=udid, display='responsive', **info)
        return status('boot-failed', 'Simulator의 기기 상태를 확인하세요.', **info)
    if not prepare:
        return status('booting' if device['state'] == 'Booting' else 'stopped', '전용 시뮬레이터를 부팅하세요.')
    if command('xcrun', 'simctl', 'bootstatus', udid, '-b', timeout=180).returncode:
        return status('boot-failed', 'Xcode의 Devices and Simulators에서 전용 기기를 확인하세요.')
    return ios(False)


def android_environment():
    saved = platform_target.previous('android')
    sdk = platform_target.sdk_location(os.environ)
    if saved.get('ANDROID_HOME') != str(sdk) or any(
            key in os.environ and os.environ[key] != saved.get(key)
            for key in ('ANDROID_USER_HOME','ANDROID_AVD_HOME','DRAFTMARU_AVD','DRAFTMARU_ANDROID_SERIAL')):
        saved = {}
    env = {**saved, **os.environ}
    user = Path(env.get('ANDROID_USER_HOME') or Path.home() / '.android')
    env.update(ANDROID_HOME=str(sdk), ANDROID_USER_HOME=str(user), ANDROID_EMULATOR_HOME=str(user),
               ANDROID_AVD_HOME=env.get('ANDROID_AVD_HOME', str(user / 'avd')),
               ANDROID_ADB_SERVER_PORT=env.get('ANDROID_ADB_SERVER_PORT', str(TARGETS['android']['server'])), ADB_MDNS_AUTO_CONNECT='')
    dirs = [sdk / 'platform-tools', sdk / 'emulator', sdk / 'cmdline-tools/latest/bin']
    env['PATH'] = os.pathsep.join([*(str(p) for p in dirs), env['PATH']])
    return env


def android(prepare):
    env = android_environment()
    name, serial = env.get('DRAFTMARU_AVD',AVD), env.get('DRAFTMARU_ANDROID_SERIAL', SERIAL)
    if not re.fullmatch('[a-zA-Z0-9_-]+', name) or not re.fullmatch('emulator-[0-9]{4,5}', serial):
        return status('invalid-selection', '전용 AVD와 에뮬레이터 식별자를 확인하세요.')
    studio = env.get('DRAFTMARU_ANDROID_STUDIO')
    if studio and not (Path(studio) / 'Contents/Info.plist').is_file():
        return status('invalid-selection', '명시한 Android Studio 앱 경로를 확인하세요.')
    app = Path(studio or '/Applications/Android Studio.app') / 'Contents/Info.plist'
    version = plistlib.loads(app.read_bytes()).get('CFBundleShortVersionString') if app.is_file() else None
    if env.get('DRAFTMARU_ANDROID_STUDIO_VERSION') and env['DRAFTMARU_ANDROID_STUDIO_VERSION'] != version:
        return status('invalid-selection', '선택한 Android Studio 버전의 앱 경로를 지정하세요.', studio=version)
    port = int(env['ANDROID_ADB_SERVER_PORT'])
    if not local_endpoint.valid_port(port) or port == TARGETS['android']['reservedServer']:
        return status('port-conflict', '기본 ADB와 분리된 전용 포트를 지정하세요.')
    sdk = Path(env['ANDROID_HOME'])
    if not sdk.is_absolute() or not sdk.is_dir():
        return status('invalid-selection' if os.getenv('ANDROID_HOME') or os.getenv('ANDROID_SDK_ROOT') else 'missing-sdk',
                      '기존 Android SDK 경로를 확인하세요. Studio는 선택 사항입니다.')
    adb = sdk / 'platform-tools/adb'
    emulator = sdk / 'emulator/emulator'
    missing = [name for name, path in [('platform-tools', adb), ('emulator', emulator)] if not path.is_file()]
    if missing:
        manager = sdk / 'cmdline-tools/latest/bin/sdkmanager'
        if prepare is True and manager.is_file():
            result = command(str(manager), '--sdk_root=' + str(sdk), *missing, timeout=900, env=env)
            if result.returncode:
                return status('license' if 'license' in (result.stdout + result.stderr).lower() else 'download-failed',
                              'Android Studio의 SDK Manager에서 설치 조건을 확인하세요.')
            return android(False)
        return status('missing-tool', 'Android SDK Manager에서 필요한 도구를 확인하세요.', missing=missing)
    descriptor = Path(env['ANDROID_AVD_HOME']) / (name + '.ini')
    if not descriptor.is_file():
        if prepare is True:
            manager = sdk / 'cmdline-tools/latest/bin/avdmanager'
            arch = 'arm64-v8a' if platform.machine() == 'arm64' else 'x86_64'
            images = sorted(sdk.glob('system-images/android-*/google_apis/' + arch),key=lambda p:release_order(p.parent.parent.name))
            if manager.is_file() and images and name == AVD and 'DRAFTMARU_AVD' not in os.environ:
                image = ';'.join(images[-1].relative_to(sdk).parts)
                result = command(str(manager), 'create', 'avd', '-n', name, '-k', image, env=env)
                if not result.returncode:
                    return android(False)
                return status('create-failed', '기존 기기나 디렉터리를 덮어쓰지 않고 중단했습니다.')
        return status('missing-device', 'Android Studio의 Device Manager에서 전용 ' + name + ' 기기를 확인하세요.')
    paths = re.findall(r'^path=(.+)$', descriptor.read_text(), re.MULTILINE)
    if descriptor.is_symlink() or len(paths) != 1 or not Path(paths[0]).is_absolute() or not Path(paths[0]).is_dir():
        return status('device-conflict', '선택한 AVD 등록의 원본 경로를 확인하세요.')
    selected_path = Path(paths[0]).resolve()
    with socket.socket() as probe:
        probe.settimeout(local_endpoint.timeout_seconds('probe'))
        online = probe.connect_ex((local_endpoint.BIND_HOST, port)) == 0
    args = [str(adb), '-P', str(port)]
    if not online:
        if not prepare:
            return status('stopped', '전용 ADB와 에뮬레이터를 시작하세요.')
        if command(*args, '--one-device', serial, 'start-server', env={**env, 'HOME':env['ANDROID_USER_HOME']}).returncode:
            return status('boot-failed', '전용 ADB 시작을 확인하세요.')
    devices = command(*args, 'devices', env=env)
    if devices.returncode:
        return status('port-conflict', '전용 ADB 포트와 서버를 확인하세요.')
    if serial not in devices.stdout:
        if not prepare:
            return status('stopped', '전용 에뮬레이터를 부팅하세요.')
        proc = subprocess.Popen([str(emulator), '-avd', name, '-port', serial.split('-')[1],
            '-no-window', '-no-audio', '-no-snapshot', '-no-metrics', '-no-boot-anim'],
            env={**env, 'HOME':env['ANDROID_USER_HOME']}, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        for _ in range(90):
            if proc.poll() is not None:
                break
            time.sleep(2)
            check = android(False)
            if check['state'] == 'ready':
                return check
        return status('boot-failed', '전용 기기 부팅과 가속 지원을 확인하세요.')
    def prop(name):
        return command(*args, '-s', serial, 'shell', 'getprop', name, env=env).stdout.strip()
    if prop('sys.boot_completed') != '1':
        return status('booting', '기기가 부팅된 후 다시 확인하세요.')
    if prop('ro.boot.qemu.avd_name') != name:
        return status('device-conflict', '기존 연결을 유지하고 전용 기기를 확인하세요.')
    reported = command(*args, '-s', serial, 'emu', 'avd', 'path', env={**env, 'HOME':env['ANDROID_USER_HOME']})
    lines = reported.stdout.splitlines()
    if (reported.returncode or len(lines) != 2 or lines[1] != 'OK' or not Path(lines[0]).is_absolute()
            or Path(lines[0]).resolve() != selected_path):
        return status('device-conflict', '실행 중인 AVD 경로가 선택한 기기와 다르거나 확인되지 않습니다.')
    info = command(str(adb), 'version', env=env)
    if info.returncode:
        return status('invalid-sdk', '선택한 SDK의 ADB 실행을 확인하세요.')
    api = prop('ro.build.version.sdk')
    if not api.isdigit() or not screen_ready(*args,'-s',serial,'exec-out','screencap','-p',env=env):
        return status('ui-unavailable', '부팅 플래그는 확인했으나 전용 기기의 화면 응답이 없습니다.')
    return status('ready', device=name, avd_path=str(selected_path), serial=serial, port=port, api=api, display='responsive',
                  adb=str(adb), version=info.stdout.splitlines()[0], studio=version, studio_selected=studio)


def web(prepare):
    if not shutil.which('npx') or not (shutil.which('google-chrome') or
            Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome').is_file()):
        return status('missing-tool', '기존 Node와 Chrome을 확인하고 필요한 경우에만 호환되는 최신 안정판을 설치하세요.')
    if not BROWSER_CONFIG.is_file():
        if not prepare:
            return status('missing-config', '프로젝트 전용 브라우저 설정이 필요합니다.')
        import browser_access
        browser_access.configure_auto_allow(BROWSER_CONFIG)
    config = decode_json(BROWSER_CONFIG.read_bytes())
    if config.get('browser', {}).get('isolated') is not True or config.get('network', {}).get('allowedOrigins') != []:
        return status('config-conflict', '기존 프로젝트의 브라우저 접근 설정을 검토하세요.')
    return status('ready', browser='chrome')


def inspect(target, prepare=False):
    check = {'web':web, 'ios':ios, 'android':android}[target]
    try:
        if not prepare:
            return check(False)
        state = check(False)
        if state['state'] == 'ready':
            return state
        marker = Path('.draftmaru') / ('prepare-' + target)
        with private_io.locked_update(marker):
            state = check(False)
            for _ in range(3):
                if state['state'] not in ('missing-config','missing-device','stopped','missing-tool'):
                    break
                observed = check(prepare)
                if observed == state:
                    break
                state = observed
            return state
    except subprocess.TimeoutExpired:
        return status('timeout', '기존 준비 작업의 종료 여부를 먼저 확인하세요.')
    except (OSError, ValueError, KeyError, TypeError):
        return status('unavailable', '도구 경로와 실행 권한을 확인하세요.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('targets', nargs='+', choices=[*PLATFORMS, *(['figma'] if Path(__file__).with_name('figma_control.py').exists() else [])])
    parser.add_argument('--prepare', action='store_true')
    parser.add_argument('--workspace', type=Path)
    args = parser.parse_args()
    results = {}
    for target in dict.fromkeys(args.targets):
        if target == 'figma':
            import figma_control
            result = figma_control.setup_status(args.workspace)
            results[target] = status('ready' if result['ready_for_work'] else 'blocked',
                                     result['next_action'], guidance=result['guidance'])
        else:
            results[target] = inspect(target, args.prepare)
    print(json.dumps(results, ensure_ascii=False))
    return int(any(row['state'] != 'ready' for row in results.values())) * 2


if __name__ == '__main__':
    sys.exit(main())
