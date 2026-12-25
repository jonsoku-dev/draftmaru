"""Run the booking review on fake Web, iOS and Android targets, then check and compare the real result files."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import platform_browser
import platform_design
import platform_fakes as fakes
import platform_install
import platform_report
import platform_setup
import platform_target
import platform_verify


class Project(fakes.Target):
    def main(self, *args, module=platform_verify):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, 'argv', ['tool', *map(str, args)]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main()
        return code, json.loads(out.getvalue() or err.getvalue())

    def verify(self, platform, *args, out='run'):
        """Ask for the request, approve exactly it, and return the exit code, the printed line and the result file."""
        code, asked = self.main(platform, '--prepare', *args)
        self.assertEqual(code, 0, asked)
        self.assertFalse(Path(out).exists())
        code, printed = self.main(platform, *args, '--approve', asked['approve'], '--out', out)
        file = Path(out).absolute() / 'result.json'
        return code, printed, file


class Runs(Project):
    def test_each_platform_passes_with_seven_screens(self):
        for platform in platform_setup.PLATFORMS:
            with self.subTest(platform):
                self.prepare(platform)
                code, printed, file = self.verify(platform, '--large', out=platform)
                self.assertEqual((code, printed), (0, {'status': 'passed', 'steps': 7, 'failures': []}))
                record = json.loads(file.read_text())
                self.assertEqual([row['actual']['amount'] for row in record['steps']],
                                 [row['amount'] for row in fakes.expected()])
                self.assertEqual((file.parent / '06.png').read_bytes(), fakes.png())
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        # The approved device is remembered for this project only, without secrets or other variables.
        self.assertEqual(platform_target.previous('ios'), {'DRAFTMARU_SIMULATOR_ID': fakes.UDID})
        self.assertEqual(platform_target.previous('android')['DRAFTMARU_ANDROID_SERIAL'], 'emulator-5580')
        taps = [line.split(' input tap ')[1] for line in (self.home / 'adb.log').read_text().splitlines() if ' input tap ' in line]
        self.assertEqual(taps, ['200 230'] * 6)

        out = Path('compare.html').absolute()
        files = [Path(name).absolute() / 'result.json' for name in platform_setup.PLATFORMS]
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/platform_report.py'), *map(str, files), '--out', str(out)],
                                capture_output=True, text=True)
        self.assertEqual((result.returncode, json.loads(result.stdout)), (0, dict.fromkeys(platform_setup.PLATFORMS, 'passed')), result.stderr)
        page = out.read_text()
        self.assertIn('<h1>정상 동작</h1>', page)
        self.assertEqual(page.count('<img '), 21)
        self.assertIn('4단계 · 확정', page)
        with self.assertRaises(FileExistsError):
            platform_report.render(files, out)
        self.assertEqual(out.read_text(), page)

        plan = Path('plan.json')
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/platform_design.py'), '--graph', str(platform_verify.GRAPH),
                                 '--file-key', 'demo', '--page-id', '1:1', '--large', '--out', str(plan),
                                 *(item for file in files for item in ('--run', str(file)))], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        review = json.loads(result.stdout)
        self.assertEqual({name: row['result'] for name, row in review['evidence'].items()},
                         dict.fromkeys(platform_setup.PLATFORMS, 'passed'))
        spec, pins = json.loads(plan.read_text())['platform_review'], []
        platform_design.compile_review(spec, pins)
        self.assertEqual(len(pins), 3 * 8)
        for change, reason in ((lambda s: s.update(large=False), 'large-text'),
                               (lambda s: s['runs'].append(s['runs'][0]), 'at most one'),
                               (lambda s: s['runs'].__setitem__(1, s['runs'][0]), 'Missing or stale'),
                               (lambda s: s['runs'][0].update(path=str(plan.absolute())), 'original verification result'),
                               (lambda s: s['runs'][0].update(sha256='0' * 64), 'Missing or stale')):
            broken = json.loads(json.dumps(spec))
            change(broken)
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                platform_design.compile_review(broken)

    def test_injected_faults_fail_on_every_platform(self):
        for fault, failure, title, label in (('price', 'amount', '1박 금액 오류', '금액 오류'), ('clip', 'clipped', '총액 잘림', '총액 잘림')):
            files = []
            for platform in platform_setup.PLATFORMS:
                with self.subTest(fault=fault, platform=platform):
                    self.prepare(platform, fault)
                    code, printed, file = self.verify(platform, '--large', '--fault', fault, out=platform + fault)
                    self.assertEqual(code, 1)
                    self.assertEqual(printed, {'status': 'failed', 'steps': 7, 'failures': [[failure]] * 7})
                    files.append(file)
            out = Path(fault + '.html')
            self.assertEqual(set(platform_report.render(files, out).values()), {'failed'})
            page = out.read_text()
            self.assertIn(f'<h1>{title}</h1>', page)
            self.assertEqual(page.count(f'<small>{label}</small>'), 21)

    def test_recovery_report_names_platforms_that_did_not_run(self):
        self.prepare('web')
        _, _, file = self.verify('web', '--large', '--recovery')
        out = Path('recovery.html')
        self.assertEqual(platform_report.render([file], out), {'web': 'passed', 'ios': 'not-run', 'android': 'not-run'})
        page = out.read_text()
        self.assertIn('<h1>복구 후 재검사</h1>', page)
        self.assertEqual(page.count('<section data-result="not-run">'), 14)
        code, printed = self.main('web', '--recovery', '--fault', 'clip')
        self.assertEqual((code, printed['status'], printed['reason']), (2, 'not-run', 'Remove the injected fault before recovery'))
        approval = self.main('web', '--large', '--recovery')[1]['approve']
        code, printed = self.main('web', '--large', '--recovery', '--approve', approval, '--out', 'run')
        self.assertEqual((code, printed['next_action']), (2, 'choose-new-output'))
        self.assertRegex(printed['reason'], "File exists: 'run'")

    def test_mixed_scenarios_and_repeated_platforms_are_not_compared(self):
        self.prepare('web')
        _, _, web = self.verify('web', '--large')
        self.prepare('ios', 'price')
        _, _, ios = self.verify('ios', '--large', '--fault', 'price', out='ios')
        with self.assertRaisesRegex(ValueError, 'same scenario'):
            platform_report.render([web, ios], Path('no.html'))
        with self.assertRaisesRegex(ValueError, 'One large-text run'):
            platform_report.render([web, web], Path('no.html'))
        _, _, small = self.verify('web', out='small')
        with self.assertRaisesRegex(ValueError, 'One large-text run'):
            platform_report.compare([small])
        self.assertFalse(Path('no.html').exists())


class Refusals(Project):
    def test_missing_tools_do_not_run(self):
        with patch.object(platform_setup.shutil, 'which', return_value=None):
            code, printed = self.main('web')
        self.assertEqual((code, printed['status'], printed['readiness']['state']), (2, 'not-run', 'missing-tool'))

    def test_approval_must_match_the_current_request(self):
        self.prepare('web')
        _, asked = self.main('web', '--prepare')
        for args in (['--approve', '0' * 64, '--out', 'run'], ['--approve', asked['approve']],
                     ['--large', '--approve', asked['approve'], '--out', 'run']):
            with self.subTest(args):
                code, printed = self.main('web', *args)
                self.assertEqual(code, 2)
                self.assertIn('Review the current target', printed['reason'])
        self.assertFalse(Path('run').exists())

    def test_installed_verifier_refuses_changed_inputs(self):
        with patch.object(platform_install, 'ROOT', self.home):
            (self.home / 'verification.json').write_text('{"version":"1","sha256":"old"}')
            with patch.object(platform_install, 'fingerprint', return_value='new'):
                code, printed = self.main('web')
        self.assertEqual((code, printed['reason']), (2, 'Installed verification inputs changed'))

    def test_browser_problems_leave_an_incomplete_result(self):
        for options, reason in (({'channel': 'msedge'}, 'Browser access settings differ'),
                                ({'label': 'Other'}, 'Expected action absent: 날짜 변경'),
                                ({'url': 'https://example.test/'}, 'Browser target changed'),
                                ({'exit': True}, 'Verification browser stopped'),
                                ({'fail': 'browser_resize'}, 'Browser command failed: browser_resize')):
            with self.subTest(reason):
                self.prepare('web', **options)
                out = 'run-' + next(iter(options))
                code, printed, file = self.verify('web', out=out)
                self.assertEqual((code, printed['reason']), (2, reason))
                record = json.loads(file.read_text())
                self.assertEqual((record['status'], record['failure']), ('incomplete', 'ValueError'))
                with self.assertRaisesRegex(ValueError, 'Stale or incomplete'):
                    platform_report.compare([file])

    def test_silent_browser_times_out(self):
        self.prepare('web', silent=True)
        platform_setup.inspect('web', True)
        configure = platform_browser.browser_access.configure_auto_allow

        def quick(path):
            result = configure(path)
            result['mcp_server']['tool_timeout_sec'] = 0.01
            return result
        with patch.object(platform_browser.browser_access, 'configure_auto_allow', quick), \
                self.assertRaisesRegex(TimeoutError, 'did not respond'), platform_browser.browser(str(self.home)):
            self.fail('No browser session')

    def test_stuck_browser_process_is_stopped(self):
        self.prepare('web')
        platform_setup.inspect('web', True)
        real = subprocess.Popen.wait
        waits = []

        def wait(process, timeout=None):
            waits.append(timeout)
            if len(waits) == 1:
                raise subprocess.TimeoutExpired('npx', timeout)
            return real(process, timeout)
        with patch.object(subprocess.Popen, 'wait', wait):
            with platform_browser.browser(str(self.home)):
                pass
        self.assertEqual(waits, [10, 10])

    def test_browser_requires_the_isolated_project_configuration(self):
        self.prepare('web')
        platform_setup.inspect('web', True)
        config = json.loads(platform_browser.CONFIG.read_text())
        platform_browser.CONFIG.write_text(json.dumps(dict(config, extra={})))
        with self.assertRaisesRegex(ValueError, 'auto-allow'), platform_browser.browser(str(self.home)):
            self.fail('No browser session')

    def test_design_changed_during_the_run_is_stale(self):
        self.prepare('web')
        _, asked = self.main('web', '--prepare')
        ready = platform_setup.inspect('web', 'local')
        with patch.object(platform_setup, 'inspect', side_effect=[ready, dict(ready, browser='other')]):
            code, printed = self.main('web', '--approve', asked['approve'], '--out', 'run')
        self.assertEqual((code, printed['reason']), (2, 'Stale design, device or build'))

    def test_missing_steps_and_broken_screens_are_not_evidence(self):
        for image, count, reason in ((b'GIF', 1, 'Screenshot required'), (fakes.png(), 1, 'Step evidence missing')):
            with self.subTest(reason):
                self.prepare('web')

                def drive(steps, fault, large, capture):
                    for row in steps[:count]:
                        capture(fakes.seen(row), image)
                with patch.object(platform_browser, 'run', drive):
                    code, printed, file = self.verify('web', out=reason.split()[0])
                self.assertEqual((code, printed['reason']), (2, reason))
                self.assertEqual(json.loads(file.read_text())['status'], 'incomplete')

    def test_ios_refusals(self):
        import platform_ios
        self.prepare('ios')
        with self.assertRaisesRegex(ValueError, 'require large text'):
            platform_ios.run([], 'price', False, None)
        (self.home / 'test-fails').touch()
        code, printed, _ = self.verify('ios')
        self.assertEqual((code, printed['reason']), (2, 'XCTest failed for testDefault: Booking.swift:4:2: error: no such type'))
        (self.home / 'test-fails').unlink()
        self.assertIn('-only-testing:BookingTests/BookingTests/testDefault', (self.home / 'xcodebuild.log').read_text())

        manifest = self.home / 'attachments/manifest.json'
        rows = json.loads(manifest.read_text())
        rows[0]['attachments'].append(rows[0]['attachments'][-1])
        manifest.write_text(json.dumps(rows))
        with self.assertRaisesRegex(ValueError, 'Ambiguous test attachment'):
            platform_ios.run(fakes.expected(), 'none', False, None)

        simulators = self.home / 'simulators.json'
        simulators.write_text(simulators.read_text().replace('Booted', 'Shutdown'))
        with self.assertRaisesRegex(ValueError, 'not ready'):
            platform_ios.identity()
        project = self.home / 'copy'
        project.mkdir()
        (project / 'Booking.swift').symlink_to(platform_ios.PROJECT / 'Booking.swift')
        with patch.object(platform_ios, 'PROJECT', project), self.assertRaisesRegex(ValueError, 'Unexpected project path'):
            platform_ios.source_digest()

    def test_android_refusals(self):
        import platform_android
        self.prepare('android')
        self.assertEqual(platform_android.identity()['build'], hashlib.sha256(b'debug build').hexdigest())
        for name, content, reason in (('avd-name', 'Personal\n', 'Dedicated AVD required'),
                                      ('package', '', 'Install the single booking review APK'),
                                      ('installed.apk', 'other', 'matching reviewed local debug build')):
            with self.subTest(reason):
                file = self.home / name
                before = file.read_bytes()
                file.write_text(content)
                with self.assertRaisesRegex(ValueError, reason):
                    platform_android.identity()
                file.write_bytes(before)
        for content, reason in (('ERROR: could not get idle state', 'hierarchy unavailable'),
                                ('<hierarchy><node package="com.android.launcher" text="안뜰 한옥" bounds="[0,0][1,1]"/></hierarchy>',
                                 'activity not visible')):
            (self.home / 'tree-0.xml').write_text(content)
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                platform_android.run(fakes.expected(), 'none', False, None)
        (self.home / 'start-fails').touch()
        code, printed, _ = self.verify('android')
        self.assertEqual((code, printed['reason']), (2, 'Error type 3'))
        (self.home / 'package').write_text('')
        code, printed = self.main('android')
        self.assertEqual((code, printed['reason']), (2, 'Install the single booking review APK'))


class Evidence(Project):
    """A result file is accepted only when everything in it still agrees."""

    def change(self, file, edit):
        """Write a changed copy of the run. The approval is made again unless the edit sets it."""
        record = json.loads(file.read_text())
        edit(record)
        if 'keep' not in record:
            record['approval'] = platform_verify.sha(json.dumps(record['request'], sort_keys=True).encode())
        changed = file.with_name('changed.json')
        changed.write_text(json.dumps(record))
        return changed

    def refuse(self, file, cases):
        for name, edit, reason in cases:
            with self.subTest(name), self.assertRaisesRegex(ValueError, reason):
                platform_report.compare([self.change(file, edit)])

    def test_web_record_table(self):
        self.prepare('web')
        _, _, file = self.verify('web', '--large')
        self.assertEqual(platform_report.compare([self.change(file, lambda r: None)])[0]['web'], 'passed')

        def tool(record):
            record['tools']['state'] = 'stopped'
            record['request']['tools_sha256'] = platform_verify.sha(json.dumps(record['tools'], sort_keys=True).encode())
        self.refuse(file, (
            ('unapproved', lambda r: r.update(approval='0', keep=1), 'Stale or incomplete'),
            ('tools', tool, 'Incomplete tool'),
            ('version', lambda r: r['request'].update(engine_version='0.0.1'), 'Unexpected verifier version'),
            ('crashed', lambda r: r.update(failure='ValueError'), 'Unexpected verifier version'),
            ('page', lambda r: r['request']['environment'].update(build='0' * 64), 'Stale web build'),
            ('visible', lambda r: r['steps'][0]['actual'].pop('visible'), 'Missing displayed values'),
            ('browser', lambda r: r['steps'][0]['actual'].pop('browser'), 'Missing displayed values'),
            ('bounds', lambda r: r['steps'][0]['actual'].update(bounds=[0, 0, 'x', 1]), 'Missing total bounds'),
            ('outside', lambda r: r['steps'][0]['actual'].update(bounds=[0, 0, 641, 1]), 'outside screen'),
            ('digest', lambda r: r['steps'][0].update(sha256='0' * 64), 'evidence differs'),
            ('hidden failure', lambda r: r['steps'][0]['actual'].update(amount='1원'), 'evidence differs'),
            ('verdict', lambda r: r.update(status='failed'), 'Verdict differs'),
            ('fault did nothing', lambda r: r['request'].update(fault='price'), 'Verdict differs')))
        with self.assertRaisesRegex(ValueError, 'Missing run'):
            platform_report.compare([file.with_name('absent.json')])
        summary, runs = platform_report.compare([file])
        (file.parent / '03.png').write_bytes(fakes.png(700))
        with patch.object(platform_report, 'compare', return_value=(summary, runs)), \
                self.assertRaisesRegex(ValueError, 'changed during comparison'):
            platform_report.render([file], Path('page.html'))
        (file.parent / '00.png').unlink()
        with self.assertRaisesRegex(ValueError, 'Missing original screenshot'):
            platform_report.compare([file])

    def test_device_records(self):
        self.prepare('ios')
        _, _, ios = self.verify('ios', '--large', out='ios')
        self.refuse(ios, (
            ('device', lambda r: r['request']['environment'].pop('device'), 'Missing device observation'),
            ('source', lambda r: r['request']['environment'].update(build='0' * 64), 'Stale iOS build'),
            ('app', lambda r: r['steps'][0]['actual'].pop('executable'), 'target application identity')))
        self.prepare('android')
        _, _, android = self.verify('android', '--large', out='android')
        (self.home / 'local.apk').write_bytes(b'newer build')
        with self.assertRaisesRegex(ValueError, 'stale Android build'):
            platform_report.compare([android])

    def test_damaged_png_table(self):
        image, bounds = fakes.png(), [0, 0, 1, 1]
        platform_report.validate_screen(image, bounds)
        for raw, reason in ((b'GIF89a' + image, 'Invalid PNG'), (image[:-20], 'Truncated'), (image[:-2], 'Incomplete PNG'),
                            (image[:45] + b'\xff' + image[46:], 'Damaged'), (image + b'\0' * 4, 'Malformed PNG end'),
                            (image[:33] + image[-12:], 'Malformed PNG end')):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                platform_report.validate_screen(raw, bounds)


class Installation(Project):
    def test_command_installs_a_verifier_that_runs_alone(self):
        target = self.home / 'verifier'
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/platform_install.py'), '--out', str(target)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['root'], str(target))
        fakes.web(self.bin)
        result = subprocess.run([sys.executable, '-B', str(target / 'tools/platform_verify.py'), 'web', '--prepare'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['request']['engine_version'],
                         json.loads((ROOT / 'plugin.json').read_text())['version'])

    def test_changed_or_missing_input_is_not_installed(self):
        target = self.home / 'verifier'
        with patch.object(platform_install, 'fingerprint', side_effect=['a', 'b']), self.assertRaisesRegex(ValueError, 'changed during'):
            platform_install.install(target)
        self.assertFalse(target.exists())
        with self.assertRaisesRegex(ValueError, 'Missing or indirect verifier input'):
            platform_install.fingerprint(self.home)


if __name__ == '__main__':
    unittest.main()
