"""Prove device selection against the actual ADB argument list and AVD directory."""
import contextlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import platform_setup as setup
import platform_target
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_web_design import PNG_SAMPLE


def exercise():
    with tempfile.TemporaryDirectory() as directory, contextlib.chdir(directory):
        root=Path.cwd()
        previous,current=root/'sdk-a',root/'sdk-b'
        old_user=root/'old-user'
        custom=root/'custom'
        default=root/'.android/avd'
        name=setup.AVD
        for sdk in (previous,current):
            for sub in ('platform-tools/adb','emulator/emulator'):
                executable=sdk/sub
                executable.parent.mkdir(parents=True)
                executable.touch()
        for home in (custom,default,old_user/'avd'):
            device=home/(name+'.avd')
            device.mkdir(parents=True)
            (home/(name+'.ini')).write_text('path='+str(device)+'\n')
        env=dict(HOME=str(root),PATH='/usr/bin')
        with patch.dict(os.environ,env,clear=True):
            saved=dict(ANDROID_HOME=str(previous),ANDROID_USER_HOME=str(old_user),
                ANDROID_AVD_HOME=str(old_user/'avd'),ANDROID_ADB_SERVER_PORT='5247',
                FIGMA_FLOW_AVD=name,FIGMA_FLOW_ANDROID_SERIAL='emulator-5594')
            platform_target.remember('android',saved)
            path=platform_target.selection('android')
            contents=path.read_bytes()
            def probe(changes,actual):
                calls=[]
                def command(*args,**kwargs):
                    calls.append((args,kwargs['env']))
                    values={'devices':kwargs['env'].get('FIGMA_FLOW_ANDROID_SERIAL',setup.SERIAL)+' device',
                            'sys.boot_completed':'1','ro.boot.qemu.avd_name':name,'ro.build.version.sdk':'36',
                            'version':'Android Debug Bridge 1.0.41','path':str(actual)+'\nOK\n','-p':PNG_SAMPLE}
                    return subprocess.CompletedProcess(args,0,values[args[-1]],'')
                with patch.dict(os.environ,changes),patch.object(setup.socket,'socket') as sock, \
                        patch.object(setup,'command',command),patch.object(setup.subprocess,'Popen') as boot:
                    sock.return_value.__enter__.return_value.connect_ex.return_value=0
                    result=setup.android(True)
                    boot.assert_not_called()
                assert path.read_bytes()==contents
                expected_sdk = Path(changes.get('ANDROID_HOME',previous))
                expected_home = changes.get('ANDROID_AVD_HOME',str(default if changes else old_user/'avd'))
                expected_serial = setup.SERIAL if changes else 'emulator-5594'
                for args,actual_env in calls:
                    assert args[0]==str(expected_sdk/'platform-tools/adb') and args[1] in ('-P','version')
                    assert actual_env['ANDROID_AVD_HOME']==expected_home
                    if args[1]=='version':
                        continue
                    assert args[2]==(str(setup.TARGETS['android']['server']) if changes else '5247')
                    if '-s' in args:
                        assert args[args.index('-s')+1]==expected_serial
                return result,calls
            assert probe({},old_user/'avd'/(name+'.avd'))[0]['state']=='ready'
            assert probe({'ANDROID_HOME':str(current)},default/(name+'.avd'))[0]['state']=='ready'
            choice={'ANDROID_HOME':str(current),'ANDROID_AVD_HOME':str(custom)}
            result,calls=probe(choice,default/(name+'.avd'))
            assert result['state']=='device-conflict','same-name emulator outside selected AVD home was admitted'
            assert not any('screencap' in args for args,_ in calls)
            assert probe(choice,custom/(name+'.avd'))[0]['state']=='ready'


if __name__ == '__main__':
    exercise()
