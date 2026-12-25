"""What the native app check refuses, driven through fake adb, xcrun and xcodebuild executables."""
import contextlib
import io
import json
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from .platform_fakes import Target, executable, png
else:
    from platform_fakes import Target, executable, png

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import native_app_verify
import platform_setup

LAUNCH = {'name': 'Open', 'action': 'launch'}
TREE = '''<hierarchy><node package="com.example.shop" text="Pay" resource-id="com.example.shop:id/pay" bounds="[0,0][100,60]"
 clickable="true" enabled="true" visible-to-user="true"/><node package="com.example.shop" text="TAPS taps" bounds="[0,70][100,90]"/></hierarchy>'''

# A line of $HOME/fail that is part of the command makes that command fail.
FAIL = '''#!/bin/sh
echo "$@" >> "$HOME/calls"
while read -r part; do case "$*" in *"$part"*) echo refused >&2; exit 1;; esac; done < "$HOME/fail"
'''
ADB = FAIL + '''case "$*" in
  *"ro.boot.qemu.avd_name") cat "$HOME/avd";;
  *"ro.build.version.sdk") echo 36;;
  *" pm path "*) cat "$HOME/package"; [ -s "$HOME/package" ];;
  *" sha256sum "*) [ -e "$HOME/digest" ] && cat "$HOME/digest" || echo "sha256sum: not found";;
  *" exec-out cat "*) cat "$HOME/installed";;
  *" uiautomator "*) sed "s/TAPS/$(grep -c ' input ' "$HOME/calls")/" "$HOME/tree";;
  *" screencap "*) cat "$HOME/screen.png";;
esac
'''
XCRUN = FAIL + '''case "$*" in
  *" get_app_container "*) cat "$HOME/container";;
  *" io "*) [ -e "$HOME/edit" ] && echo ' ' >> "$(cat "$HOME/edit")"; cp "$HOME/screen.png" "$6";;
  *" content_size") cat "$HOME/size";;
  *" launchctl list") cat "$HOME/services";;
  *"export attachments"*) cp -R "$HOME/attachments" "$7";;
esac
'''


class NativeTarget(Target):
    def setUp(self):
        super().setUp()
        for name, text in (('xcrun', XCRUN), ('xcodebuild', FAIL + 'echo "Xcode 26.0"\n'), ('adb', ADB)):
            executable(self.bin / name, text)
        self.put(calls='', fail='', avd='Review\n', package='package:/data/app/shop-1/base.apk\n', installed='apk', tree=TREE,
                 size='small\n', services='PID\tStatus\tLabel\n77\t0\tUIKitApplication:com.example.shop[fecf][rb-legacy]\n', container=str(self.app()))
        (self.home / 'screen.png').write_bytes(png(390, 844))

    def put(self, **files):
        for name, text in files.items():
            (self.home / name).write_text(text)

    def app(self, name='Shop.app', **info):
        folder = self.home / name
        folder.mkdir(exist_ok=True)
        (folder / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': 'com.example.shop', 'CFBundleExecutable': 'Shop', **info}))
        (folder / 'Shop').write_bytes(b'binary')
        return folder

    def calls(self, *parts):
        return [line for line in (self.home / 'calls').read_text().splitlines() if all(part in line for part in parts)]

    def spec(self, platform='ios', app=None, **changes):
        base = {'bundle_id': 'com.example.shop'} if platform == 'ios' else {'package': 'com.example.shop', 'activity': '.Main'}
        return {'schema': native_app_verify.SPEC_SCHEMA, 'id': 'shop', 'title': 'Shop', 'platform': platform,
                'app': {**base, **(app or {})}, 'steps': [LAUNCH], **changes}

    def run_spec(self, spec, **options):
        """Asks for approval, then runs, like a person does."""
        path = self.home / 'spec.json'
        path.write_text(json.dumps(spec))
        ready = {'ios': {'state': 'ready', 'device': 'SIM-1', 'runtime': 'iOS-26'},
                 'android': {'state': 'ready', 'device': 'Review', 'serial': 'emulator-5580', 'port': self.port, 'adb': str(self.bin / 'adb')}}
        with patch.object(platform_setup, 'inspect', return_value=ready[spec['platform']]):
            _, asked = native_app_verify.run_spec(path, **options)
            self.assertEqual(asked['status'], 'approval-required')
            self.put(calls='')
            self.out = Path(tempfile.mkdtemp(dir=self.home)) / 'out'
            return native_app_verify.run_spec(path, approve=asked['approve'], out=self.out, **options)

    def refuses(self, message, action, *args, **options):
        with self.subTest(message), self.assertRaisesRegex(ValueError, message):
            action(*args, **options)


class SpecRefusals(NativeTarget):
    def test_each_part_of_a_spec_is_checked(self):
        for path in ('Bare.app', 'Empty.xcodeproj', 'Shop.xcodeproj', 'folder.apk'):
            (self.home / path).mkdir()
        self.put(**{'Shop.xcodeproj/project.pbxproj': '//', 'build': 'file'})
        project = {'project': 'Shop.xcodeproj', 'scheme': 'ShopUITests'}

        def android(**app):
            return self.spec('android', app)

        def ios(**app):
            return self.spec(app=app)

        def step(**change):
            return self.spec('android', steps=[LAUNCH, {'name': 'Next', **change}])

        for spec, message in (
                ([], 'must be a JSON object'), (self.spec(extra=1), 'Unknown top-level'), (self.spec(title=''), 'Invalid spec.title'),
                (self.spec(title=' '), 'title must not be blank'), (self.spec(description=3), 'Invalid spec.description'),
                (self.spec(platform='web'), 'must be ios or android'), (self.spec(large=1), 'large must be boolean'),
                ({**self.spec(), 'app': []}, 'app configuration object'),
                (android(color=1), 'Unknown Android app property'), (android(install=1), 'install must be boolean'),
                (android(install=True), 'requires app.apk'), (android(apk=''), 'Invalid local file'), (android(apk='Shop.app'), 'must end with .apk'),
                (android(apk='folder.apk'), 'Regular file not found'),
                (ios(color=1), 'Unknown iOS app property'), (ios(install=1), 'install must be boolean'), (ios(install=True), 'requires app.app_path'),
                (ios(app_path='None.app'), 'Directory not found'), (ios(app_path='Bare.app'), 'must contain Info.plist'),
                (ios(launch_args='x'), 'Invalid app.launch_args'), (ios(launch_env={'lower': 'x'}), 'Invalid app.launch_env'),
                (ios(xctest=[]), 'Invalid app.xctest'), (ios(xctest={**project, 'project': 'Empty.xcodeproj'}), 'must contain project.pbxproj'),
                (ios(xctest={**project, 'derived_data': ''}), 'Invalid xctest.derived_data'),
                (ios(xctest={**project, 'derived_data': 'build'}), 'derived_data must be a directory'),
                (ios(xctest={**project, 'test_without_building': 1}), 'test_without_building must be boolean'),
                (self.spec(steps=[]), '1 to 24 entries'), (self.spec(steps=['x']), 'must be an object'), (step(action='wait', color=1), 'Unknown step property'),
                (step(name=' ', action='wait'), 'name must not be blank'), (step(action='swipe'), 'Unsupported step action'),
                (step(action='wait', wait_sec=16), 'between 0 and 15'), (step(action='tap'), 'requires target selector or coords'),
                (step(action='tap', target={'id': 'a'}, coords=[1, 1]), 'not both'), (step(action='tap', coords=[1, -1]), 'non-negative integers'),
                (step(action='tap', target='pay'), 'selector must be an object'), (step(action='tap', target={'xpath': '/'}), 'Unknown selector key'),
                (step(action='tap', target={'occurrence': 1}), 'requires id, text'), (step(action='tap', target={'id': 'a', 'occurrence': -1}), 'occurrence must be'),
                (step(action='input_text', text='한글'), 'Invalid step.text'), (step(action='wait', checks=[]), 'checks must be an object'),
                (step(action='wait', checks={'colour': 1}), 'Unknown check key: colour'), (step(action='wait', checks={'expect_text': ['']}), 'Invalid expect_text'),
                (step(action='wait', checks={'check_overlap': 1}), 'Invalid check_overlap'), (step(action='wait', checks={'edge_tolerance_px': -1}), 'Invalid edge_tolerance_px')):
            self.refuses(message, native_app_verify.validate_spec, spec, self.home)

    def test_accepted_values_are_kept(self):
        (self.home / 'Shop.xcodeproj').mkdir()
        self.put(**{'Shop.xcodeproj/project.pbxproj': '//'})
        steps = [LAUNCH, {'name': 'Tap', 'action': 'tap', 'target': {'text': 'Pay', 'occurrence': 1}, 'checks': {'edge_tolerance_px': 2}},
                 {'name': 'Type', 'action': 'input_text', 'text': '한글', 'target': {'id': 'name'}}]
        spec = native_app_verify.validate_spec(self.spec(app={'xctest': {'project': 'Shop.xcodeproj', 'scheme': 'UI'}}, steps=steps,
                                                         description=' Checkout '), self.home)
        self.assertEqual(spec['description'], 'Checkout')
        self.assertEqual(spec['steps'][1]['target'], {'text': 'Pay', 'occurrence': 1})
        self.assertEqual(spec['steps'][1]['checks'], {'edge_tolerance_px': 2})
        self.assertEqual((spec['steps'][2]['text'], spec['steps'][2]['target']), ('한글', {'id': 'name'}))

    def test_linked_folder_and_large_file(self):
        (self.home / 'link').symlink_to(self.home / 'bin')
        self.refuses('Symlink path', native_app_verify._resolve_local_path, 'link/adb', self.home)
        self.put(big=' ' * (native_app_verify.MAX_SPEC_BYTES + 1))
        self.refuses('exceeds byte limit', native_app_verify.run_spec, self.home / 'big')


class AndroidRuns(NativeTarget):
    def test_taps_and_text_reach_the_element(self):
        steps = [LAUNCH, {'name': 'Tap', 'action': 'tap', 'coords': [7, 8]},
                 {'name': 'Type', 'action': 'input_text', 'text': "it's 5", 'target': {'id': 'pay'}, 'wait_sec': 0.001}]
        code, result = self.run_spec(self.spec('android', steps=steps))
        self.assertEqual((code, result['status'], result['steps']), (0, 'passed', 3))
        self.assertEqual([call.split(' shell ')[1] for call in self.calls(' input ')],
                         ['input tap 7 8', 'input tap 50 30', "input text 'it'\"'\"'s%s5'"])
        self.assertTrue(all(call.startswith(f'-P {self.port} -s emulator-5580 ') for call in self.calls()))
        record = json.loads((self.out / 'result.json').read_text())
        self.assertEqual(record['request']['environment']['build'], native_app_verify.sha(b'apk'))

    def test_a_touch_needs_a_place_on_the_screen_and_an_effect(self):
        tap = {'name': 'Tap', 'action': 'tap', 'coords': [389, 843]}
        self.refuses('outside the screen of 390 x 844: Tap', self.run_spec, self.spec('android', steps=[LAUNCH, {**tap, 'coords': [390, 1]}]))
        self.put(tree=TREE.replace('TAPS', 'No'))
        with patch.object(native_app_verify, 'TOUCH_ANSWER_SEC', 0):
            code, result = self.run_spec(self.spec('android', steps=[LAUNCH, tap]))
        self.assertEqual((code, result['status'], [(item['code'], item['steps']) for item in result['unobserved']]), (3, 'unverified', [('touch-effect', ['Tap'])]))
        self.assertIn('data-result="unverified"', (self.out / 'report.html').read_text())
        self.assertEqual(native_app_verify.verify_report(self.out / 'result.json')['status'], 'unverified')

    def test_a_nested_activity_is_the_one_that_starts(self):
        self.run_spec(self.spec('android', {'activity': '.Settings$Wifi'}))
        start, = self.calls('am start')
        # The shell of the device reads the words after "shell" as one line.
        device = subprocess.run(['sh', '-c', start.split(' shell ')[1].replace('am start', 'echo')], capture_output=True, text=True)
        self.assertEqual(device.stdout, '-W -n com.example.shop/.Settings$Wifi\n')

    def test_app_on_the_emulator_must_be_the_approved_one(self):
        self.put(**{'local.apk': 'apk'})
        local = self.spec('android', {'apk': 'local.apk'})
        self.put(package='package:/data/app/shop-1/split.apk\n')
        self.assertEqual(self.run_spec(local)[0], 0)
        self.put(installed='other')
        self.refuses('does not match local spec apk', self.run_spec, local)
        self.refuses('digest mismatch after adb install', self.run_spec, self.spec('android', {'apk': 'local.apk', 'install': True}))
        for package in ('package:/etc/passwd\n', ''):
            self.put(package=package)
            self.refuses('not installed on emulator: com.example.shop', self.run_spec, local)
        self.put(fail='pm path\n')
        with self.assertRaises(subprocess.CalledProcessError):  # A device that is gone says nothing about the app.
            self.run_spec(local)
        self.put(fail='')
        self.put(avd='Personal\n')
        self.refuses('Dedicated AVD required', self.run_spec, local)


    def test_an_app_that_is_not_on_the_screen_does_not_pass(self):
        home = '<node package="com.google.android.apps.nexuslauncher" text="Pay" bounds="[0,0][100,60]"/>'
        stopped = '<node package="android" text="Close app" resource-id="android:id/aerr_close" bounds="[0,0][100,60]"/>'
        asked = '<node package="com.android.permissioncontroller" text="Allow" bounds="[0,0][100,60]"/>'
        back, tap = {'name': 'Back', 'action': 'back'}, {'name': 'Tap', 'action': 'tap', 'coords': [7, 8]}
        link = {'name': 'Link', 'action': 'open_url', 'url': 'shop://pay'}
        for window, steps, expected in ((home, [LAUNCH], ['Open']), (home, [LAUNCH, link], ['Open', 'Link']), (stopped, [LAUNCH, tap], ['Open', 'Tap']),
                                        # The app asks for a permission, or the user left it.
                                        (asked, [LAUNCH, tap], []), (home, [LAUNCH, back], ['Open']), (home, [LAUNCH, back, tap], ['Open', 'Tap'])):
            with self.subTest(window=window, steps=len(steps)):
                self.put(tree=f'<hierarchy>{window}</hierarchy>')
                with patch.object(native_app_verify, 'TOUCH_ANSWER_SEC', 0):
                    code, result = self.run_spec(self.spec('android', steps=steps))
                self.assertEqual(result['failures'], [{'step': name, 'failures': ['app-not-visible']} for name in expected])
                self.assertEqual((code, result['judged']), (1 if expected else 3, 'screenshots-only'))
                record = native_app_verify.verify_report(self.out / 'result.json', self.home / 'spec.json')
                self.assertEqual([row['warnings'] for row in record['steps']], [['empty-tree']] * len(steps))
        # A step that needs no view tree can end on the home screen, but not one that opens the app. Every release said so.
        self.put(tree=f'<hierarchy>{home}</hierarchy>')
        look = {'checks': {'require_tree': False}}
        code, result = self.run_spec(self.spec('android', steps=[{**LAUNCH, **look}, {**link, **look}, {**back, **look}]))
        self.assertEqual((code, [item['step'] for item in result['failures']]), (1, ['Open', 'Link']))
        old = json.loads((self.out / 'result.json').read_text())
        for row in old['steps']:
            del row['unobserved']
        self.put(**{f'{self.out.relative_to(self.home)}/result.json': json.dumps(old)})
        self.assertEqual(native_app_verify.verify_report(self.out / 'result.json')['status'], 'failed')
        # An earlier release passed these steps, with only a warning for the app that was gone. Its results stay readable, but nothing in them was judged.
        for row in record['steps']:
            row.update(failures=[], warnings=[], meta={'mode': 'uiautomator', 'action': row['action'], 'app_gone': 'home' if row['action'] == 'tap' else None})
            del row['unobserved']
        self.put(**{f'{self.out.relative_to(self.home)}/result.json': json.dumps({**record, 'status': 'passed'})})
        self.assertEqual(native_app_verify.verify_report(self.out / 'result.json')['status'], 'unverified')

    def test_a_failed_device_command_says_why(self):
        self.put(**{'local.apk': 'apk'})
        spec = self.spec('android', {'apk': 'local.apk', 'install': True})
        for fail in (' install ', 'am start'):
            self.put(fail=fail + '\n')
            with self.subTest(fail), self.assertRaises(subprocess.CalledProcessError) as failed:
                self.run_spec(spec)
            with contextlib.redirect_stderr(io.StringIO()) as said, patch.object(native_app_verify, 'run_spec', side_effect=failed.exception):
                self.assertEqual(native_app_verify.main(['run', '--spec', 'spec.json']), 2)
            self.assertEqual(json.loads(said.getvalue())['reason'], 'refused')


class IosRuns(NativeTarget):
    def test_installed_app_is_checked_and_text_size_returns(self):
        steps = [LAUNCH, {'name': 'Link', 'action': 'open_url', 'url': 'shop://cart', 'wait_sec': 0.001}]
        code, result = self.run_spec(self.spec(steps=steps), large_override=True)
        self.assertEqual((code, result['status'], [(item['code'], item['steps']) for item in result['unobserved']]), (3, 'unverified', [('view-tree', ['Open', 'Link'])]))
        self.assertEqual([call.rsplit(' ', 1)[1] for call in self.calls('content_size ')], ['accessibility-extra-large', 'small'])

    def test_an_app_that_crashed_does_not_pass(self):
        look = [{**LAUNCH, 'checks': {'require_tree': False}}]
        self.enterContext(patch.object(native_app_verify, 'BLANK_WAIT_SEC', 0))
        code, result = self.run_spec(self.spec(steps=look))
        self.assertEqual((code, result['status'], result['unobserved']), (0, 'passed', []))
        self.put(services='Could not list the services\n')
        code, result = self.run_spec(self.spec(steps=look))
        self.assertEqual((code, [item['code'] for item in result['unobserved']]), (3, ['app']))
        self.put(services='PID\tStatus\tLabel\n9\t0\tUIKitApplication:com.example.shop.beta[1][rb-legacy]\n')
        code, result = self.run_spec(self.spec(steps=look))
        self.assertEqual((code, result['failures']), (1, [{'step': 'Open', 'failures': ['app-not-visible']}]))
        self.assertEqual(native_app_verify.verify_report(self.out / 'result.json')['status'], 'failed')

    def test_app_in_the_simulator_must_be_the_approved_one(self):
        spec = self.spec(app={'app_path': 'Shop.app'})
        self.assertEqual(self.run_spec(spec)[0], 3)
        old = self.home / 'old'
        old.mkdir()
        self.put(container=str(self.app('old/Shop.app')))
        (old / 'Shop.app/Shop').write_bytes(b'old binary')
        self.refuses('Installed app does not match local spec app_path', self.run_spec, spec)
        self.assertEqual(self.run_spec(self.spec(app={'app_path': 'Shop.app', 'install': True}))[0], 3)

    def test_unknown_text_size_returns_to_the_default(self):
        self.put(size='unknown\n')
        self.run_spec(self.spec(), large_override=True)
        self.assertEqual(self.calls('content_size ')[-1], 'simctl ui SIM-1 content_size large')

    def test_failed_simulator_command_stops_the_run(self):
        link = [LAUNCH, {'name': 'Link', 'action': 'open_url', 'url': 'shop://cart'}]
        for fail, message, spec, large in (
                ('simctl install', 'Failed to install iOS .*: refused', self.spec(app={'app_path': 'Shop.app', 'install': True}), False),
                ('content_size accessibility', 'Failed to set iOS Dynamic Type', self.spec(), True),
                ('simctl launch', 'Failed to launch iOS app in simulator: com.example.shop: refused', self.spec(), False),
                ('simctl openurl', 'Failed to open deep link .*: refused', self.spec(steps=link), False),
                (' screenshot ', 'Failed to capture', self.spec(), False),
                (' launchctl list', 'Failed to ask the iOS Simulator which apps run: refused', self.spec(), False)):
            self.put(fail=fail + '\n')
            self.refuses(message, self.run_spec, spec, large_override=large)
            record = json.loads((self.out / 'result.json').read_text())
            self.assertEqual((record['status'], record['failure']), ('incomplete', 'ValueError'))

    def test_app_bundle_must_be_complete(self):
        self.put(container='')
        self.refuses('App not installed in iOS Simulator', self.run_spec, self.spec())
        (self.home / 'Bare.app').mkdir()
        self.put(container=str(self.home / 'Bare.app'))
        self.refuses('Missing Info.plist', self.run_spec, self.spec())
        for name, message in (('../Shop', 'Missing CFBundleExecutable in'), ('Gone', 'Missing or invalid CFBundleExecutable')):
            self.put(container=str(self.app(CFBundleExecutable=name)))
            self.refuses(message, self.run_spec, self.spec())
        self.put(fail='-version\n', container=str(self.app()))
        self.refuses('Xcode unavailable', self.run_spec, self.spec())

    def test_source_that_changes_during_the_run_is_not_a_result(self):
        self.put(edit=str(self.home / 'spec.json'))
        self.refuses('Stale app spec, build, or device state', self.run_spec, self.spec())
        self.assertFalse((self.out / 'report.html').exists())

    def test_ui_test_evidence(self):
        project = self.home / 'Shop.xcodeproj'
        project.mkdir()
        self.put(**{'Shop.xcodeproj/project.pbxproj': '//'})
        spec = self.spec(app={'xctest': {'project': 'Shop.xcodeproj', 'scheme': 'UI'}})
        folder = self.home / 'attachments'
        folder.mkdir()
        (folder / 'screen').write_bytes(png(390, 844))
        (folder / 'tree').write_text(json.dumps([{'identifier': 'pay', 'value': 'Pay', 'bounds': [0, 0, 90, 60]}]))
        screen = {'suggestedHumanReadableName': 'app-0-screen', 'exportedFileName': 'screen', 'deviceId': 'SIM-1'}
        tree = {**screen, 'suggestedHumanReadableName': 'app-0-tree', 'exportedFileName': 'tree'}
        for fail, items, message in (
                ('test -project', [], 'XCUITest verification run failed: refused'), ('export attachments', [], 'Failed to export XCTest attachments: refused'),
                ('', [screen, screen], 'Ambiguous or invalid'), ('', [{**screen, 'deviceId': 'SIM-2'}], 'Ambiguous or invalid'),
                ('', [{**screen, 'exportedFileName': '../calls'}], 'Ambiguous or invalid'), ('', [screen], 'Missing XCTest screen/tree attachments for step 0'),
                ('', [screen, tree], None)):
            (folder / 'manifest.json').write_text(json.dumps([{'attachments': items}]))
            self.put(fail=fail + '\n' if fail else '')
            if message:
                self.refuses(message, self.run_spec, spec)
            else:
                self.assertEqual(self.run_spec(spec)[0], 0)


class XcodeMessages(unittest.TestCase):
    def test_the_first_error_is_named(self):
        for err, out, expected in (
                ('xcodebuild: error: no scheme named "UI".\n', 'Command line invocation:\n', 'xcodebuild: error: no scheme named "UI".'),
                ('** TEST FAILED **\n', 'Compile\n  | `- error: hint\n/a/Shop.swift:4:2: error: no such type\n', '/a/Shop.swift:4:2: error: no such type'),
                ('', 'note: x\nerror: no input file\n', 'error: no input file'), ('** TEST FAILED **\n', 'Compile\n', '** TEST FAILED **')):
            with self.subTest(expected):
                self.assertEqual(platform_setup.xcode_said(subprocess.CompletedProcess([], 65, out, err)), expected)


class RecordTampering(NativeTarget):
    def test_changed_record_is_refused(self):
        self.run_spec(self.spec('android', steps=[{**LAUNCH, 'checks': {'expect_text': ['Pay']}}]))
        out, path = self.out, self.home / 'spec.json'
        clean = json.loads((out / 'result.json').read_text())
        verify = native_app_verify.verify_report
        self.assertEqual(verify(out / 'result.json', path)['status'], 'passed')

        def request(**change):
            changed = {**clean['request'], **change}
            return {'request': changed, 'approval': native_app_verify.sha(json.dumps(changed, sort_keys=True).encode())}

        def step(**change):
            return {'steps': [{**clean['steps'][0], **change}]}

        for change, message, spec in (
                ({'schema': 'x'}, 'Unsupported verification report', None), ({'request': []}, 'Malformed report request', None),
                ({'approval': 'x'}, 'Approval digest mismatch', None), ({'status': 'incomplete'}, 'report lifecycle', None),
                (request(environment={}), 'Missing app binary digest', None), ({'status': 'failed'}, 'contradicts step failures', None),
                (request(spec_sha256='x'), 'Spec file digest mismatch', path), (request(spec_id='x'), 'Spec identity mismatch', path),
                ({'steps': clean['steps'] * 2}, 'Step count mismatch', path), (step(name='x'), 'Step specification mismatch at index 0', path),
                (step(index=1), 'Corrupt step metadata at index 0', None), (step(sha256='x'), 'Screenshot checksum mismatch', None),
                (step(screen=[1, 1]), 'Screen dimension mismatch', None), (step(nodes=None), 'requires node list', None),
                (step(tree_status='unobserved'), 'must not carry node list', None), (step(tree_status='x'), 'Unknown tree_status', None),
                (step(failures=['small']), 'evaluation mismatch at index 0', None),
                (step(unobserved=[{'code': 'view-tree', 'how': ''}]), 'evaluation mismatch at index 0', None)):
            (out / 'result.json').write_text(json.dumps({**clean, **change}))
            self.refuses(message, verify, out / 'result.json', spec)
        (out / 'result.json').write_text(json.dumps(clean))
        (out / '00.png').unlink()
        self.refuses('Missing step screenshot: 00.png', verify, out / 'result.json')


class CommandLine(NativeTarget):
    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = native_app_verify.main([str(arg) for arg in args])
        return code, json.loads(out.getvalue() or err.getvalue())

    def test_init_writes_a_spec_that_is_valid(self):
        self.put(**{'shop.apk': 'apk'})
        for platform, option, value, key in (('android', '--apk', 'shop.apk', 'apk'), ('ios', '--app-path', 'Shop.app', 'app_path')):
            out = self.home / (platform + '.json')
            self.assertEqual(self.main('init', '--platform', platform, option, value, '--out', out), (0, {'status': 'created', 'path': str(out)}))
            spec = native_app_verify.validate_spec(json.loads(out.read_text()), self.home)
            self.assertEqual((spec['app']['install'], spec['app'][key]), (True, str(self.home / value)))

    def test_init_keeps_naming_the_file_that_the_user_typed(self):
        (self.home / 'build').mkdir()
        self.put(**{'build/shop.apk': 'apk'})
        self.app('build/Shop.app')
        (self.home / 'specs').mkdir()
        self.enterContext(contextlib.chdir(self.home))
        for platform, option, value, key in (('android', '--apk', 'build/shop.apk', 'apk'), ('ios', '--app-path', 'build/Shop.app', 'app_path')):
            with self.subTest(platform):
                out = Path('specs') / (platform + '.json')
                self.assertEqual(self.main('init', '--platform', platform, option, value, '--out', out)[0], 0)
                spec = native_app_verify.validate_spec(json.loads(out.read_text()), out.parent)
                self.assertEqual(spec['app'][key], str((self.home / value).resolve()))

    def test_run_reports_a_device_that_is_not_ready(self):
        self.put(**{'spec.json': json.dumps(self.spec())})
        waiting = {'state': 'not-found'}
        with patch.object(platform_setup, 'inspect', return_value=waiting) as inspect:
            self.assertEqual(self.main('run', '--spec', self.home / 'spec.json', '--prepare', '--large'),
                             (2, {'platform': 'ios', 'readiness': waiting, 'status': 'not-run'}))
        inspect.assert_called_once_with('ios', True)
        code, answer = self.main('run', '--spec', self.home / 'none.json')
        self.assertEqual((code, answer['status']), (2, 'not-run'))
        self.assertIn('Regular file not found', answer['reason'])


if __name__ == '__main__':
    import unittest
    unittest.main()
