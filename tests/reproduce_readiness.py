"""A boot flag is not a response from the selected simulator's UI."""
import json
import os
from pathlib import Path
from subprocess import CompletedProcess
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import platform_setup


def replay():
    runtime = 'com.apple.CoreSimulator.SimRuntime.iOS-17-2'
    device = dict(name='FigmaFlow-probe',state='Booted',udid='probe',isAvailable=True)
    data = dict(runtimes=[dict(identifier=runtime,isAvailable=True,version='17.2')],devices={runtime:[device]})
    def respond(*args, **kwargs):
        result = {'xcodebuild -version':'Xcode 15','xcrun simctl list --json':json.dumps(data),
                  'xcrun simctl bootstatus probe':'Device already booted','xcrun simctl getenv probe HOME':'/tmp'}
        if 'io' in args:
            return CompletedProcess(args,1,b'',b'display unavailable')
        return CompletedProcess(args,0,result.get(' '.join(args),'ok'),'')
    with patch.dict(os.environ,{'FIGMA_FLOW_SIMULATOR_ID':'probe'},clear=True), \
            patch.object(platform_setup.shutil,'which',return_value='selected'), \
            patch.object(platform_setup,'command',respond):
        observed = platform_setup.ios(False)
    assert observed['state'] != 'ready', 'booted device without UI response was marked ready'
    assert observed['state'] == 'ui-unavailable', observed


if __name__ == '__main__':
    replay()
