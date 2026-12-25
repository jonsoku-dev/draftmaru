import contextlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import platform_setup as setup
import platform_target
from tests.test_platform_setup import reply, PNG_SAMPLE
from tests.reproduce_readiness import replay


def ios_list():
    runtimes = [dict(identifier='com.apple.CoreSimulator.SimRuntime.iOS-'+version.replace('.','-'),version=version,
        isAvailable=True,supportedDeviceTypes=[dict(productFamily='iPhone',identifier='phone-'+version)])
        for version in ('19.2','19.10','18.6')]
    return dict(runtimes=runtimes,devices={row['identifier']:[] for row in runtimes})


class Recovery(unittest.TestCase):
    def setUp(self):
        group = contextlib.ExitStack()
        self.addCleanup(group.close)
        root = group.enter_context(tempfile.TemporaryDirectory())
        group.enter_context(contextlib.chdir(root))
        group.enter_context(patch.dict(os.environ,{'PATH':'/usr/bin'},clear=True))
        group.enter_context(patch.object(setup.shutil,'which',return_value='/usr/bin/selected'))
        self.data = ios_list()
        self.calls = []
        group.enter_context(patch.object(setup,'command',self.answer))

    def answer(self,*args,**kwargs):
        self.calls.append(args)
        if args[1:3] == ('simctl','list'):
            return reply(json.dumps(self.data))
        if args[1:3] == ('simctl','create'):
            self.data['devices'][args[-1]].append(dict(name=setup.IOS_DEVICE,isAvailable=True,state='Shutdown',udid='device'))
            return reply('device')
        if args[1:3] == ('simctl','bootstatus') and '-b' in args:
            self.data['devices'][self.data['runtimes'][1]['identifier']][0]['state']='Booted'
        if 'screenshot' in args:
            return reply(PNG_SAMPLE)
        return reply('Xcode 18')

    def test_missing_display_and_numeric_selection(self):
        replay()
        actual = setup.inspect('ios',True)
        self.assertEqual(actual['state'],'ready')
        self.assertEqual(actual['runtime'],self.data['runtimes'][1]['identifier'])
        self.assertEqual(setup.inspect('ios','local'),actual)
        self.assertEqual(sum('create' in c for c in self.calls),1)
        self.assertEqual(sum('-b' in c for c in self.calls),1)

    def test_a_deleted_device_is_created_again(self):
        for run_was_approved in (False,True):
            with self.subTest(run_was_approved=run_was_approved):
                self.calls.clear()
                self.assertEqual(setup.inspect('ios',True)['state'],'ready')
                if run_was_approved:
                    platform_target.remember('ios',{'DRAFTMARU_SIMULATOR_ID':'device'})
                for rows in self.data['devices'].values():
                    rows.clear()
                self.assertEqual(setup.ios(False)['state'],'missing-device')
                self.assertEqual(setup.inspect('ios',True)['state'],'ready')
                self.assertTrue(any('create' in c for c in self.calls))

    def test_unknown_same_name_never_redirects_to_another_device(self):
        key = next(iter(self.data['devices']))
        self.data['devices'][key].append(dict(name=setup.IOS_DEVICE,isAvailable=True,state='Shutdown',udid='other'))
        self.assertEqual(setup.ios(True)['state'],'device-unconfirmed')
        os.environ['DRAFTMARU_SIMULATOR_ID']='missing'
        self.assertEqual(setup.ios(True)['state'],'missing-device')
        self.assertFalse(any('create' in c or '-b' in c for c in self.calls))

    def test_project_record_survives_missing_old_selection_and_respects_explicit_choice(self):
        key = next(iter(self.data['devices']))
        self.data['devices'][key].append(dict(name='Draftmaru-demo',isAvailable=True,state='Booted',udid='known'))
        platform_target.remember('ios',{'DRAFTMARU_SIMULATOR_ID':'known'})
        self.assertEqual(setup.ios(False)['device'],'known')
        os.environ['DRAFTMARU_IOS_RUNTIME']='18.6'
        self.assertEqual(setup.ios(True)['state'],'missing-device')
        self.assertFalse(any('create' in c for c in self.calls))

    def test_download_states_do_not_trigger_a_second_download(self):
        self.data['runtimes']=[]
        self.assertEqual(setup.terminate_state('ios download failed'),'failed')
        self.assertEqual(setup.terminate_state('ios download completed'),'completed')
        self.assertEqual(setup.terminate_state('ios download started'),'downloading')
        for value in ('unknown','downloading','completed','failed'):
            with patch.object(setup,'runtime_download',return_value=value):
                self.assertNotEqual(setup.inspect('ios',True)['state'],'ready')
        self.assertFalse(any('-downloadPlatform' in c for c in self.calls))

    def test_project_sdk_and_selected_path_replay(self):
        platform_target.remember('android',dict(ANDROID_HOME='/selected/sdk',ANDROID_USER_HOME='/selected/devices',
            ANDROID_ADB_SERVER_PORT='5123',DRAFTMARU_AVD='Draftmaru-2'))
        original=platform_target.selection('android').stat().st_mtime_ns
        for _ in range(2):
            found=setup.android_environment()
            self.assertEqual((found['ANDROID_HOME'],found['ANDROID_ADB_SERVER_PORT']),('/selected/sdk','5123'))
            platform_target.remember('android',platform_target.previous('android'))
        self.assertEqual(original,platform_target.selection('android').stat().st_mtime_ns)
        os.environ['ANDROID_SDK_ROOT']='/different/sdk'
        changed = setup.android_environment()
        self.assertEqual(changed['ANDROID_HOME'],'/different/sdk')
        self.assertNotIn('DRAFTMARU_AVD',changed)
        self.assertNotEqual(changed['ANDROID_ADB_SERVER_PORT'],'5123')
        Path('local.properties').write_text('sdk.dir=/custom/project-sdk\n')
        self.assertEqual(platform_target.sdk_location({}),Path('/custom/project-sdk'))

    def test_only_local_preparation_for_normal_request(self):
        with patch.object(setup,'ios',side_effect=AssertionError('unexpected platform')):
            self.assertEqual(setup.inspect('web')['state'],'missing-config')
            self.assertFalse(setup.BROWSER_CONFIG.exists())
            self.assertEqual(setup.inspect('web','local')['state'],'ready')
            unchanged=setup.BROWSER_CONFIG.stat().st_mtime_ns
            self.assertEqual(setup.inspect('web','local')['state'],'ready')
            self.assertEqual(unchanged,setup.BROWSER_CONFIG.stat().st_mtime_ns)
