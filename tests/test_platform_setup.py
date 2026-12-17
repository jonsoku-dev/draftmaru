import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_control
import figma_feature
import platform_setup as setup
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
        device = dict(name='FigmaFlow-run',isAvailable=True,udid='owned',state='Booted')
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
        with patch.dict(os.environ, {'FIGMA_FLOW_SIMULATOR_ID':'owned','DEVELOPER_DIR':str(ROOT)}), \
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
        for download,state in [('downloading','downloading'),('unknown','download-unconfirmed'),('idle','missing-runtime')]:
            with patch.object(setup,'runtime_download',return_value=download):
                observed,commands = self.probe(no_runtime,download!='idle')
                self.assertEqual(observed['state'],state)
                self.assertNotIn('xcodebuild -downloadPlatform iOS',commands)
        with patch.object(setup.shutil,'which',return_value='pgrep'), patch.object(Path,'is_file',return_value=True), \
                patch.object(setup,'command',side_effect=[reply(code=1),reply('mobileassetd iOSSimulator download started')]):
            self.assertEqual(setup.runtime_download(),'downloading')

    def test_missing_selected_path_cannot_fall_back(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{'DEVELOPER_DIR':root+'/missing',
                'ANDROID_HOME':root+'/sdk', 'FIGMA_FLOW_ANDROID_STUDIO':root+'/studio'}):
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
        device = dict(name='FigmaFlow-run', isAvailable=True, udid='owned', state='Booted')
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

            with patch.dict(os.environ, {'FIGMA_FLOW_SIMULATOR_ID': 'owned', 'DEVELOPER_DIR': str(ROOT)}), \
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
