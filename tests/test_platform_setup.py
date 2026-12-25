import contextlib
import io
import json
import os
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import figma_control
import figma_feature
import platform_fakes as fakes
import platform_setup as setup
import platform_target
import plugin_startup
from tests.test_web_design import PNG_SAMPLE


def reply(stdout='', stderr='', code=0):
    return subprocess.CompletedProcess([],code,stdout,stderr)


class Environment(unittest.TestCase):
    def test_route_probes_requested_targets_only(self):
        with patch.object(setup,'inspect',return_value=setup.status('ready')) as inspect:
            for text in ('문서 열기', 'iOS 사용법 알려줘', '아이폰 시안 만들기', '컴포넌트 속성 만들기'):
                self.assertEqual(setup.targets(text), [])
            self.assertEqual(setup.targets('iOS 제외 웹 검수'), ['web'])
            self.assertEqual(list(figma_feature.route('웹 예약 검수')['environment']), ['web'])
            inspect.assert_called_once_with('web')

    def probe(self, overrides, prepare=False):
        runtime = 'com.apple.CoreSimulator.SimRuntime.iOS-demo'
        device = dict(name='Draftmaru-run',isAvailable=True,udid='owned',state='Booted')
        data = dict(runtimes=[dict(identifier=runtime,isAvailable=True)],devices={runtime:[device]})
        responses = {'xcrun --find xcodebuild':reply('/chosen/Xcode/usr/bin/xcodebuild'),
                     'xcodebuild -version':reply('Xcode 15'), 'xcrun simctl list --json':reply(json.dumps(data)),
                     'xcrun simctl bootstatus owned':reply('Device already booted'),
                     'xcrun simctl io owned screenshot --type=png -':reply(PNG_SAMPLE)}
        responses.update(overrides)
        calls = []
        def fake(*args, **kwargs):
            key = ' '.join(args)
            calls.append(key)
            return responses.get(key,reply())
        with patch.dict(os.environ, {'DRAFTMARU_SIMULATOR_ID':'owned','DEVELOPER_DIR':str(ROOT)}), \
                patch.object(setup.shutil,'which',return_value='/usr/bin/command'), patch.object(setup,'command',fake):
            result = setup.ios(prepare)
        self.assertFalse(any('create ' in cmd or 'bootstatus owned -b' in cmd for cmd in calls))
        return result, calls

    def test_older_selected_tools_do_not_require_upgrade(self):
        observed, commands = self.probe({},True)
        self.assertEqual(observed['state'],'ready')
        self.assertEqual(observed['xcode'],'Xcode 15')
        self.assertTrue(observed['tool'].startswith('/chosen/'))
        self.assertEqual(commands, self.probe({},True)[1])

    def test_booted_can_still_be_waiting_on_system_app(self):
        state,_ = self.probe({'xcrun simctl bootstatus owned':reply('isTerminal=NO Waiting on System App')})
        self.assertEqual(state['state'],'booting')

    def test_missing_and_unsupported_are_distinct(self):
        for cmd, error, expected in [
            ('xcodebuild -checkFirstLaunchStatus','license','license'),
            ('xcrun --sdk iphonesimulator --show-sdk-version','SDK missing','missing-sdk'),
            ('xcrun simctl list --json','CoreSimulator not installed','core-simulator-unavailable'),
            ('xcrun xcresulttool help export attachments','Unknown subcommand','unsupported-feature')]:
            with self.subTest(expected):
                result,_ = self.probe({cmd:reply('',error,1),'xcodebuild -version':reply('Xcode 99')})
                self.assertEqual(result['state'],expected)
                self.assertEqual('기능이 있는' in result['next_action'], expected=='unsupported-feature')

    def test_download_may_be_running_without_cli_or_runtime(self):
        no_runtime = {'xcrun simctl list --json':reply('{"runtimes":[],"devices":{}}')}
        for download,state in [('downloading','downloading'),('unknown','download-unconfirmed')]:
            with patch.object(setup,'runtime_download',return_value=download):
                observed,commands = self.probe(no_runtime,True)
                self.assertEqual(observed['state'],state)
                self.assertNotIn('xcodebuild -downloadPlatform iOS',commands)
        with patch.object(setup.shutil,'which',return_value='pgrep'), patch.object(Path,'is_file',return_value=True), \
                patch.object(setup,'command',side_effect=[reply(code=1),reply('mobileassetd iOSSimulator download started')]):
            self.assertEqual(setup.runtime_download(),'downloading')

    def test_missing_selected_path_cannot_fall_back(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{'DEVELOPER_DIR':root+'/missing',
                'ANDROID_HOME':root+'/sdk', 'DRAFTMARU_ANDROID_STUDIO':root+'/studio'}):
            self.assertEqual(setup.ios(False)['state'],'invalid-selection')
            self.assertEqual(setup.android(False)['state'],'invalid-selection')
            self.assertEqual(setup.android_environment()['ANDROID_HOME'],root+'/sdk')

    def test_custom_sdk_and_adb_need_no_ide(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,
                {'ANDROID_HOME':root,'ANDROID_AVD_HOME':root,'ANDROID_ADB_SERVER_PORT':'5123'},clear=True), \
                patch.object(setup.socket,'socket') as sock, patch.object(setup,'command') as run:
            os.environ['PATH'] = '/usr/bin'
            sock.return_value.__enter__.return_value.connect_ex.return_value = 0
            for rel in ('platform-tools/adb','emulator/emulator',setup.AVD+'.ini'):
                path = Path(root)/rel
                path.parent.mkdir(exist_ok=True)
                path.touch()
            avd = Path(root)/(setup.AVD+'.avd')
            avd.mkdir()
            (Path(root)/(setup.AVD+'.ini')).write_text('path='+str(avd)+'\n')
            run.side_effect = [reply(setup.SERIAL+' device'),reply('1'),reply(setup.AVD),reply(str(avd)+'\nOK'),
                               reply('Android Debug Bridge 1'),reply('34'),reply(PNG_SAMPLE)]
            observed = setup.android(False)
            self.assertEqual((observed['state'], observed['port']),('ready',5123))
            self.assertTrue(all(c.args[0] == str(Path(root)/'platform-tools/adb') for c in run.call_args_list))

    def test_prepare_is_local_and_repeat_does_not_write(self):
        with tempfile.TemporaryDirectory() as root, patch.object(setup,'BROWSER_CONFIG',Path(root)/'browser.json'), \
                patch.object(setup.shutil,'which',return_value='configured'):
            self.assertEqual(setup.web(False)['state'],'missing-config')
            self.assertFalse(setup.BROWSER_CONFIG.exists())
            self.assertEqual(setup.web(True)['state'],'ready')
            first = setup.BROWSER_CONFIG.stat()
            self.assertEqual(setup.web(True)['state'],'ready')
            self.assertEqual(first.st_mtime_ns,setup.BROWSER_CONFIG.stat().st_mtime_ns)

    def test_lost_workspace_and_bytecode_do_not_downgrade_integrity(self):
        with tempfile.TemporaryDirectory() as root, patch.object(figma_control.workspace_registry, 'load_registry',
                return_value={'workspaces':[dict(path=root+'/lost',plugin_id='12345')]}):
            result = figma_control.setup_status()
            self.assertEqual(result['next_action'],'recover-registration')
            self.assertIsNone(result['next_command'])
            self.assertFalse(Path(root,'lost').exists())
        source = {'app.py':'original'}
        actual = {**source,'__pycache__/app.pyc':'bytes'}
        self.assertEqual(plugin_startup.install_difference(actual,source)['kind'],'generated-bytecode')
        actual['app.py']='changed'
        self.assertEqual(plugin_startup.install_difference(actual,source)['kind'],'package-difference')

    def test_ios_probes_support_parallel_execution_with_preserved_precedence(self):
        runtime = 'com.apple.CoreSimulator.SimRuntime.iOS-demo'
        device = dict(name='Draftmaru-run', isAvailable=True, udid='owned', state='Booted')
        data = dict(runtimes=[dict(identifier=runtime, isAvailable=True)], devices={runtime: [device]})
        orig_run_probes = setup._run_probes

        def parallel_probe(overrides):
            responses = {
                'xcrun --find xcodebuild': reply('/chosen/Xcode/usr/bin/xcodebuild'),
                'xcodebuild -version': reply('Xcode 18'),
                'xcodebuild -checkFirstLaunchStatus': reply(''),
                'xcrun --sdk iphonesimulator --show-sdk-version': reply('19.0'),
                'xcrun xcresulttool help export attachments': reply('help'),
                'xcrun simctl list --json': reply(json.dumps(data)),
                'xcrun simctl bootstatus owned': reply('Device already booted'),
                'xcrun simctl io owned screenshot --type=png -': reply(PNG_SAMPLE),
            }
            responses.update(overrides)
            barrier = threading.Barrier(6, timeout=2.0)
            probe_keys = {
                'xcrun --find xcodebuild',
                'xcodebuild -version',
                'xcodebuild -checkFirstLaunchStatus',
                'xcrun --sdk iphonesimulator --show-sdk-version',
                'xcrun xcresulttool help export attachments',
                'xcrun simctl list --json',
            }

            def fake_concurrent(*args, **kwargs):
                key = ' '.join(args)
                if key in probe_keys:
                    barrier.wait()
                return responses.get(key, reply())

            with patch.dict(os.environ, {'DRAFTMARU_SIMULATOR_ID': 'owned', 'DEVELOPER_DIR': str(ROOT)}), \
                    patch.object(setup.shutil, 'which', return_value='/usr/bin/command'), \
                    patch.object(setup, 'command', fake_concurrent), \
                    patch.object(setup, '_run_probes', side_effect=lambda specs: orig_run_probes(specs, parallel=True)):
                return setup.ios(False)

        ready = parallel_probe({})
        self.assertEqual(ready['state'], 'ready')
        self.assertEqual(ready['xcode'], 'Xcode 18')

        # Error precedence stays intact even when all 6 probes run concurrently.
        precedence = parallel_probe({
            'xcrun --find xcodebuild': reply('', 'license required', 1),
            'xcodebuild -checkFirstLaunchStatus': reply('', 'first launch', 1),
            'xcrun --sdk iphonesimulator --show-sdk-version': reply('', 'missing', 1),
        })
        self.assertEqual(precedence['state'], 'license')

        precedence_sdk = parallel_probe({
            'xcodebuild -checkFirstLaunchStatus': reply('', 'first launch', 1),
            'xcrun --sdk iphonesimulator --show-sdk-version': reply('', 'missing', 1),
            'xcrun xcresulttool help export attachments': reply('', 'unknown subcommand', 1),
        })
        self.assertEqual(precedence_sdk['state'], 'first-launch')

        precedence_att = parallel_probe({
            'xcrun --sdk iphonesimulator --show-sdk-version': reply('', 'missing', 1),
            'xcrun xcresulttool help export attachments': reply('', 'unknown subcommand', 1),
        })
        self.assertEqual(precedence_att['state'], 'missing-sdk')


class IosStates(fakes.Target):
    """Every refusal names its own state, so the person knows what to do in Xcode."""

    def setUp(self):
        super().setUp()
        self.prepare('ios')
        self.simulators = json.loads((self.home / 'simulators.json').read_text())

    def answer(self, pattern, text='', error='', code=0):
        """Make the fake xcrun or xcodebuild give another answer to one command."""
        tool, _, words = pattern.partition(' ')
        file = self.bin / tool
        case = f'case "$*" in\n  {words}) printf %s "{text}"; printf %s "{error}" >&2; exit {code};;\nesac\n'
        fakes.executable(file, file.read_text().replace('#!/bin/sh\n', '#!/bin/sh\n' + case, 1))

    def devices(self, **change):
        data = json.loads(json.dumps(self.simulators))
        data['devices'][fakes.RUNTIME][0].update(change)
        (self.home / 'simulators.json').write_text(json.dumps(data))

    def test_tool_refusals(self):
        for pattern, answer, expected in (
                ('xcrun "--find xcodebuild"', dict(error='You have not agreed to the Xcode license', code=69), 'license'),
                ('xcrun "--find xcodebuild"', dict(code=1), 'invalid-selection'),
                ('xcodebuild -checkFirstLaunchStatus', dict(code=69), 'first-launch'),
                ('xcrun "xcresulttool help export attachments"', dict(error='not found', code=1), 'missing-component'),
                ('xcrun "simctl bootstatus "*', dict(code=1), 'boot-failed'),
                ('xcrun "simctl getenv "*', dict(code=1), 'boot-failed'),
                ('xcrun "simctl io "*', dict(), 'ui-unavailable')):
            with self.subTest(expected, pattern=pattern):
                self.prepare('ios')
                self.answer(pattern, **answer)
                self.assertEqual(setup.ios(False)['state'], expected)
        with patch.object(setup.shutil, 'which', return_value=None):
            self.assertEqual(setup.ios(False)['state'], 'missing-tool')
        self.prepare('ios')
        for version, expected in (('26.0', 'ready'), ('16.4', 'invalid-selection')):
            with patch.dict(os.environ, DRAFTMARU_XCODE_VERSION=version):
                self.assertEqual(setup.ios(False)['state'], expected)

    def test_device_selection(self):
        del os.environ['DRAFTMARU_SIMULATOR_ID']
        self.assertEqual(setup.ios(False)['state'], 'device-unconfirmed')
        Path('.draftmaru').mkdir()
        Path('.draftmaru/review-simulator.json').write_text(json.dumps(dict(device=fakes.UDID)))
        self.assertEqual(setup.ios(False)['device'], fakes.UDID)
        self.devices(name='Draftmaru Booking Review')
        self.assertEqual(setup.ios(False)['state'], 'ready')
        for runtime, expected in (('26.0', 'ready'), (fakes.RUNTIME, 'ready'), ('18.0', 'missing-runtime')):
            with patch.dict(os.environ, DRAFTMARU_IOS_RUNTIME=runtime):
                self.assertEqual(setup.ios(False)['state'], expected)
        for change, expected in ((dict(name='My iPhone'), 'missing-device'), (dict(state='Booting'), 'booting'),
                                 (dict(state='Shutdown'), 'stopped')):
            with self.subTest(expected):
                self.devices(**change)
                self.assertEqual(setup.ios(False)['state'], expected)
        rows = self.simulators['devices'][fakes.RUNTIME]
        rows.append(dict(rows[0]))
        (self.home / 'simulators.json').write_text(json.dumps(self.simulators))
        self.assertEqual(setup.ios(False)['state'], 'device-conflict')

    def test_slow_boot_and_timeouts(self):
        real = setup.command

        def slow(*argv, **options):
            if argv[:3] == ('xcrun', 'simctl', 'bootstatus'):
                raise subprocess.TimeoutExpired(argv, 12)
            return real(*argv, **options)
        with patch.object(setup, 'command', slow):
            self.assertEqual(setup.ios(False)['state'], 'booting')
        with patch.object(setup, '_run_probes', side_effect=subprocess.TimeoutExpired('xcrun', 20)):
            self.assertEqual(setup.inspect('ios')['state'], 'timeout')
        self.answer('xcrun "simctl list --json"', text='not json')
        self.assertEqual(setup.inspect('ios')['state'], 'unavailable')

    def test_prepare_creates_then_boots_one_device(self):
        del os.environ['DRAFTMARU_SIMULATOR_ID']
        ready = (self.home / 'simulators.json').read_text()
        (self.home / 'ready.json').write_text(ready)
        (self.home / 'stopped.json').write_text(ready.replace('Booted', 'Shutdown'))
        types = [dict(productFamily='iPad', identifier='iPad-Air'), dict(productFamily='iPhone', identifier='iPhone-17')]
        empty = dict(devices={}, runtimes=[
            dict(identifier=fakes.RUNTIME.replace('26-0', '18-0'), version='18.0', isAvailable=True, supportedDeviceTypes=types),
            dict(identifier=fakes.RUNTIME, version='26.0', isAvailable=True, supportedDeviceTypes=types)])
        file = self.bin / 'xcrun'
        fakes.executable(file, file.read_text().replace('#!/bin/sh\n', f"""#!/bin/sh
case "$*" in
  "simctl create "*) echo "$*" >> "{self.home}/created"; cp "{self.home}/stopped.json" "{self.home}/simulators.json"; echo {fakes.UDID}; exit;;
  "simctl bootstatus {fakes.UDID} -b") cp "{self.home}/ready.json" "{self.home}/simulators.json"; exit;;
esac
""", 1))
        (self.home / 'simulators.json').write_text(json.dumps(empty))
        self.assertEqual(setup.inspect('ios', 'local')['state'], 'missing-device')
        self.assertFalse((self.home / 'created').exists())
        self.assertEqual(setup.inspect('ios', True)['state'], 'ready')
        self.assertEqual((self.home / 'created').read_text(),
                         f'simctl create Draftmaru Booking Review iPhone-17 {fakes.RUNTIME}\n')
        self.assertEqual(json.loads(Path('.draftmaru/review-simulator.json').read_text()), {'device': fakes.UDID})

        Path('.draftmaru/review-simulator.json').unlink()
        (self.home / 'simulators.json').write_text(json.dumps(empty))
        self.answer('xcrun "simctl create "*', code=1)
        self.assertEqual(setup.inspect('ios', True)['state'], 'create-failed')
        empty['runtimes'] = [dict(row, supportedDeviceTypes=types[:1]) for row in empty['runtimes']]
        (self.home / 'simulators.json').write_text(json.dumps(empty))
        self.assertEqual(setup.ios(True)['state'], 'missing-device-type')

    def test_boot_failure_is_reported(self):
        self.devices(state='Shutdown')
        self.answer('xcrun "simctl bootstatus "*" -b"', code=1)
        self.assertEqual(setup.inspect('ios', True)['state'], 'boot-failed')

    def test_runtime_download_states(self):
        (self.home / 'simulators.json').write_text('{"runtimes":[],"devices":{}}')
        for download, expected in (('completed', 'download-completed'), ('failed', 'download-failed')):
            with patch.object(setup, 'runtime_download', return_value=download):
                self.assertEqual(setup.ios(True)['state'], expected)

    def test_download_log(self):
        for log, code, expected in (
                ('header', 0, 'unknown'), ('', 1, 'unknown'),
                ('mobileassetd iOSSimulator download requested\nXcode iOS Simulator download cancelled', 0, 'failed'),
                ('Xcode iOS Simulator download failed\nmobileassetd iOSSimulator download installed\nsimulator idle', 0, 'completed'),
                ('mobileassetd iOSSimulator download progress\nfiltering with predicate download failed', 0, 'downloading'),
                ('mobileassetd iOSSimulator download seen', 0, 'unknown')):
            with self.subTest(log), patch.object(setup.shutil, 'which', return_value=None), \
                    patch.object(Path, 'is_file', return_value=True), patch.object(setup, 'command', return_value=reply(log, code=code)):
                self.assertEqual(setup.runtime_download(), expected)
        with patch.object(setup.shutil, 'which', return_value='pgrep'), patch.object(setup, 'command', return_value=reply()):
            self.assertEqual(setup.runtime_download(), 'downloading')
        with patch.object(setup.shutil, 'which', return_value=None), patch.object(Path, 'is_file', return_value=False):
            self.assertEqual(setup.runtime_download(), 'unknown')


class AndroidStates(fakes.Target):
    def setUp(self):
        super().setUp()
        self.prepare('android')
        self.sdk = self.home / 'sdk'
        self.adb = self.sdk / 'platform-tools/adb'

    def answer(self, words, line, code=0):
        self.prepare('android')
        fakes.executable(self.adb, self.adb.read_text().replace('case "$*" in\n', f'case "$*" in\n  {words}) echo "{line}"; exit {code};;\n', 1))

    def test_running_device_refusals(self):
        ready = setup.android(False)
        self.assertEqual((ready['state'], ready['api'], ready['port'], ready['version']),
                         ('ready', '36', self.port, 'Android Debug Bridge version 1.0.41'))
        for words, line, code, expected in (
                ('*" devices"', '', 1, 'port-conflict'), ('*" devices"', 'List of devices attached', 0, 'stopped'),
                ('*sys.boot_completed', '', 0, 'booting'), ('*avd_name', 'Pixel_9', 0, 'device-conflict'),
                ('*" emu avd path"', '/elsewhere', 0, 'device-conflict'), ('version', '', 1, 'invalid-sdk'),
                ('*build.version.sdk', '', 0, 'ui-unavailable'), ('*screencap*', 'text', 0, 'ui-unavailable')):
            with self.subTest(expected, words=words):
                self.answer(words, line, code)
                self.assertEqual(setup.android(False)['state'], expected)

    def test_selection_refusals(self):
        studio = self.home / 'Studio.app'
        (studio / 'Contents').mkdir(parents=True)
        (studio / 'Contents/Info.plist').write_text(
            '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>2026.1</string></dict></plist>')
        selected = dict(DRAFTMARU_ANDROID_STUDIO=str(studio), DRAFTMARU_ANDROID_STUDIO_VERSION='2026.1')
        with patch.dict(os.environ, selected):
            self.assertEqual(setup.android(False)['studio'], '2026.1')
        for change, expected in (
                (dict(DRAFTMARU_AVD='../other'), 'invalid-selection'), (dict(DRAFTMARU_ANDROID_SERIAL='R5CT'), 'invalid-selection'),
                (dict(DRAFTMARU_ANDROID_STUDIO=str(self.home)), 'invalid-selection'),
                (dict(selected, DRAFTMARU_ANDROID_STUDIO_VERSION='2025.1'), 'invalid-selection'),
                (dict(ANDROID_ADB_SERVER_PORT='5037'), 'port-conflict'), (dict(ANDROID_ADB_SERVER_PORT='80'), 'port-conflict'),
                (dict(ANDROID_HOME=str(self.home / 'no-sdk')), 'invalid-selection'), (dict(DRAFTMARU_AVD='Absent'), 'missing-device')):
            with self.subTest(change), patch.dict(os.environ, change):
                self.assertEqual(setup.android(False)['state'], expected)
        self.assertEqual(setup.inspect('android')['state'], 'ready')
        with patch.dict(os.environ, ANDROID_ADB_SERVER_PORT='text'):
            self.assertEqual(setup.inspect('android')['state'], 'unavailable')
        (self.home / 'avd/Draftmaru-BookingReview.ini').write_text('path=relative\n')
        self.assertEqual(setup.android(False)['state'], 'device-conflict')
        del os.environ['ANDROID_HOME']
        with patch.object(platform_target, 'sdk_location', return_value=self.home / 'no-sdk'):
            self.assertEqual(setup.android(False)['state'], 'missing-sdk')

    def test_prepare_installs_creates_and_boots(self):
        """From an SDK with only its manager to a running device, without a second write when it is ready."""
        self.server.close()
        parts, log, name = self.home / 'parts', self.home / 'prepare.log', 'Draftmaru-BookingReview'
        parts.mkdir()
        adb = self.adb.read_text().replace('*" devices")', f'*" devices") [ -e "{self.home}/running" ] || exit 0;', 1)
        fakes.executable(parts / 'adb', adb.replace('case "$*" in\n', 'case "$*" in\n  *" start-server") ;;\n', 1))
        fakes.executable(parts / 'emulator', f'#!/bin/sh\necho "$@" >> "{log}"\ntouch "{self.home}/running"\nwhile [ -e "{self.home}/running" ]; do sleep 0.2; done\n')
        for tool in ('platform-tools/adb', 'emulator/emulator'):
            (self.sdk / tool).unlink()
        ini = self.home / 'avd' / (name + '.ini')
        ini.rename(parts / 'avd.ini')
        self.assertEqual(setup.inspect('android', True)['missing'], ['platform-tools', 'emulator'])
        tools = self.sdk / 'cmdline-tools/latest/bin'
        fakes.executable(tools / 'sdkmanager', f"""#!/bin/sh
echo "$@" >> "{log}"; cp "{parts}/adb" "{self.adb}"; cp "{parts}/emulator" "{self.sdk}/emulator/emulator"
""")
        self.assertEqual(setup.inspect('android', True)['state'], 'missing-device')
        fakes.executable(tools / 'avdmanager', f'#!/bin/sh\necho "$@" >> "{log}"; cp "{parts}/avd.ini" "{ini}"\n')
        for release in ('android-9', 'android-36'):
            for arch in ('arm64-v8a', 'x86_64'):
                (self.sdk / 'system-images' / release / 'google_apis' / arch).mkdir(parents=True)
        servers, pause = [], setup.time.sleep

        def wait(_):
            # The adb server starts to listen while the product waits; the fake emulator needs a moment as well.
            if servers:
                return pause(0.2)
            servers.append(self.enterContext(contextlib.closing(socket.create_server(('127.0.0.1', self.port), backlog=128))))
        with patch.object(setup.time, 'sleep', wait):
            self.assertEqual(setup.inspect('android', 'local')['state'], 'missing-device')
            self.assertEqual(setup.inspect('android', True)['state'], 'ready')
        self.assertEqual(len(servers), 1)
        arch = 'arm64-v8a' if setup.platform.machine() == 'arm64' else 'x86_64'
        lines = log.read_text().splitlines()
        self.assertEqual(lines[0], f'--sdk_root={self.sdk} platform-tools emulator')
        self.assertEqual(lines[1], f'create avd -n {name} -k system-images;android-36;google_apis;{arch}')
        self.assertTrue(lines[2].startswith(f'-avd {name} -port 5580 -no-window'))
        self.assertEqual(setup.inspect('android', True)['state'], 'ready')
        self.assertEqual(len(log.read_text().splitlines()), 3)

    def test_prepare_creates_a_deleted_device_again(self):
        ini, saved = self.home / 'avd/Draftmaru-BookingReview.ini', self.home / 'saved.ini'
        ini.rename(saved)
        fakes.executable(self.sdk / 'cmdline-tools/latest/bin/avdmanager', f'#!/bin/sh\ncp "{saved}" "{ini}"\n')
        for arch in ('arm64-v8a', 'x86_64'):
            (self.sdk / 'system-images/android-36/google_apis' / arch).mkdir(parents=True)
        # An approved run remembers its device. One that the user chose is not replaced by a default one with its name.
        approved = {**setup.android_environment(), 'DRAFTMARU_ANDROID_SERIAL': setup.SERIAL}
        platform_target.remember('android', {**approved, 'DRAFTMARU_AVD': 'MyTablet'})
        missing = setup.inspect('android', True)
        self.assertEqual(missing['state'], 'missing-device')
        self.assertIn('MyTablet', missing['next_action'])
        self.assertFalse(ini.exists(), 'avdmanager was called')
        platform_target.remember('android', {**approved, 'DRAFTMARU_AVD': setup.AVD})
        with patch.dict(os.environ, DRAFTMARU_AVD=setup.AVD):
            self.assertEqual(setup.inspect('android', True)['state'], 'missing-device')
        self.assertEqual(setup.inspect('android', True)['state'], 'ready')

    def test_prepare_failures(self):
        manager = self.sdk / 'cmdline-tools/latest/bin'
        self.adb.unlink()
        for text, expected in (('License android-sdk-license not accepted', 'license'), ('No route to host', 'download-failed')):
            fakes.executable(manager / 'sdkmanager', f'#!/bin/sh\necho "{text}" >&2; exit 1\n')
            self.assertEqual(setup.android(True)['state'], expected)
        self.prepare('android')
        (self.home / 'avd/Draftmaru-BookingReview.ini').unlink()
        arch = 'arm64-v8a' if setup.platform.machine() == 'arm64' else 'x86_64'
        (self.sdk / 'system-images/android-36/google_apis' / arch).mkdir(parents=True)
        fakes.executable(manager / 'avdmanager', '#!/bin/sh\nexit 1\n')
        self.assertEqual(setup.android(True)['state'], 'create-failed')
        self.answer('*" devices"', 'List of devices attached')
        pause = setup.time.sleep
        with patch.object(setup.time, 'sleep', lambda _: pause(0.02)):  # this fake emulator exits at once
            self.assertEqual(setup.android(True)['state'], 'boot-failed')
        self.server.close()
        self.assertEqual(setup.android(False)['state'], 'stopped')
        self.answer('*start-server', '', 1)
        self.assertEqual(setup.android(True)['state'], 'boot-failed')


class WebAndCommand(fakes.Target):
    def test_existing_shared_browser_settings_are_kept(self):
        self.prepare('web')
        self.assertEqual(setup.inspect('web', True)['state'], 'ready')
        config = json.loads(setup.BROWSER_CONFIG.read_text())
        config['network']['allowedOrigins'] = ['https://example.test']
        setup.BROWSER_CONFIG.write_text(json.dumps(config))
        before = setup.BROWSER_CONFIG.read_bytes()
        self.assertEqual(setup.inspect('web', True)['state'], 'config-conflict')
        self.assertEqual(setup.BROWSER_CONFIG.read_bytes(), before)

    def test_command_reports_each_target_once(self):
        self.prepare('web')
        run = [sys.executable, '-B', str(ROOT / 'tools/platform_setup.py')]
        result = subprocess.run([*run, 'web', 'web'], capture_output=True, text=True)
        self.assertEqual((result.returncode, json.loads(result.stdout)['web']['state']), (2, 'missing-config'))
        result = subprocess.run([*run, 'web', '--prepare'], capture_output=True, text=True)
        self.assertEqual((result.returncode, json.loads(result.stdout)), (0, {'web': {'state': 'ready', 'next_action': None, 'browser': 'chrome'}}))
        for ready, code in ((True, 0), (False, 2)):
            out = io.StringIO()
            with patch.object(sys, 'argv', ['setup', 'figma']), contextlib.redirect_stdout(out), patch.object(
                    figma_control, 'setup_status', return_value=dict(ready_for_work=ready, next_action='open-figma', guidance='Open it')):
                self.assertEqual(setup.main(), code)
            self.assertEqual(json.loads(out.getvalue())['figma'],
                             dict(state='ready' if ready else 'blocked', next_action='open-figma', guidance='Open it'))


class RememberedTarget(fakes.Target):
    def test_record_is_private_and_belongs_to_one_project(self):
        platform_target.remember('web', {'any': 'thing'})
        self.assertFalse(Path('.draftmaru').exists())
        Path('.draftmaru').mkdir()
        platform_target.remember('ios', {'DRAFTMARU_SIMULATOR_ID': fakes.UDID, 'TOKEN': 'hidden', 'DEVELOPER_DIR': ''})
        file = platform_target.selection('ios')
        self.assertNotIn('hidden', file.read_text())
        self.assertEqual(platform_target.ios_environment()['DRAFTMARU_SIMULATOR_ID'], fakes.UDID)
        record = json.loads(file.read_text())
        file.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'Check the private'):
            platform_target.previous('ios')
        file.chmod(0o600)
        for change, reason in ((dict(target='android'), 'different platform'),
                               (dict(values={'PATH': '/tmp'}), 'Unexpected target'),
                               (dict(values={'DEVELOPER_DIR': 1}), 'Unexpected target')):
            with self.subTest(change):
                file.write_text(json.dumps(dict(record, **change)))
                with self.assertRaisesRegex(ValueError, reason):
                    platform_target.previous('ios')

    def test_a_copied_project_asks_for_its_device_again(self):
        self.prepare('ios')
        self.prepare('android')
        del os.environ['DRAFTMARU_SIMULATOR_ID']
        platform_target.remember('ios', {'DRAFTMARU_SIMULATOR_ID': fakes.UDID})
        platform_target.remember('android', {'DRAFTMARU_AVD': 'Saved'})
        self.assertEqual(setup.inspect('ios')['state'], 'ready')
        shutil.copytree('.draftmaru', self.home / 'copy/.draftmaru')
        with contextlib.chdir(self.home / 'copy'):
            self.assertEqual((setup.inspect('ios')['state'], setup.inspect('android')['state']), ('device-unconfirmed', 'ready'))
            platform_target.remember('ios', {'DRAFTMARU_SIMULATOR_ID': fakes.UDID})
            self.assertEqual(setup.inspect('ios')['state'], 'ready')

    def test_sdk_location_order(self):
        with patch.object(platform_target.shutil, 'which', return_value=None):
            self.assertEqual(platform_target.sdk_location({}), Path.home() / 'Library/Android/sdk')
        tool = fakes.executable(self.home / 'found/platform-tools/adb', '')
        with patch.object(platform_target.shutil, 'which', return_value=str(tool)):
            self.assertEqual(platform_target.sdk_location({}), self.home / 'found')
        Path('.draftmaru').mkdir()
        platform_target.remember('android', {'ANDROID_HOME': '/approved', 'DRAFTMARU_AVD': 'Saved'})
        self.assertEqual(platform_target.sdk_location({}), Path('/approved'))
        self.assertEqual(setup.android_environment()['DRAFTMARU_AVD'], 'Saved')
        with patch.dict(os.environ, DRAFTMARU_ANDROID_SERIAL='emulator-5600'):
            self.assertNotIn('DRAFTMARU_AVD', setup.android_environment())
        Path('local.properties').write_text('# project\nsdk.dir=/project/sdk\n')
        self.assertEqual(platform_target.sdk_location({}), Path('/project/sdk'))
        self.assertEqual(platform_target.sdk_location({'ANDROID_SDK_ROOT': '/root'}), Path('/root'))
