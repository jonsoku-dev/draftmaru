"""Build and run the bundled SwiftUI sample on a dedicated review simulator."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from graph_document import read_json
import platform_setup
from platform_target import ios_environment
from platform_verify import SAMPLE, sha

PROJECT = SAMPLE / 'ios'
INPUTS = ('Booking.swift', 'BookingTests.swift', 'BookingReview.xcodeproj/project.pbxproj',
          'BookingReview.xcodeproj/xcshareddata/xcschemes/BookingReview.xcscheme')


def source_digest():
    data = []
    for name in INPUTS:
        source = PROJECT / name
        if source.resolve() != source:
            raise ValueError('Unexpected project path')
        data.append(sha(source.read_bytes()))
    return sha(''.join(data).encode())


def identity():
    device = platform_setup.inspect('ios')
    if device['state'] != 'ready':
        raise ValueError('Dedicated iOS simulator not ready')
    return dict(device=device['device'], runtime=device['runtime'], build=source_digest(),
                xcode=subprocess.check_output(['xcodebuild','-version'], text=True, timeout=20, env=ios_environment()).strip())


def run(steps, fault, large, capture):
    if fault != 'none' and not large:
        raise ValueError('Fault probes require large text')
    method = {'price':'Price', 'clip':'Clip', 'none':'Large' if large else 'Default'}[fault]
    device = identity()['device']
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        for name in INPUTS:
            destination = root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PROJECT / name, destination)
        bundle = root / 'run.xcresult'
        result = subprocess.run(['xcodebuild', 'test', '-project', str(root / 'BookingReview.xcodeproj'),
            '-scheme', 'BookingReview', '-jobs', '2', '-destination', 'platform=iOS Simulator,id=' + device,
            '-parallel-testing-enabled', 'NO', '-only-testing:BookingTests/BookingTests/test' + method,
            '-derivedDataPath', str(root / 'Build'), '-resultBundlePath', str(bundle)],
            capture_output=True, text=True, errors='replace', timeout=360, env=ios_environment())
        if result.returncode:
            raise ValueError(f'XCTest failed for test{method}: {platform_setup.xcode_said(result)}')
        build = sha((root / 'Build/Build/Products/Debug-iphonesimulator/BookingReview.app/BookingReview').read_bytes())
        attachments = root / 'attachments'
        subprocess.run(['xcrun', 'xcresulttool', 'export', 'attachments', '--path', str(bundle),
                        '--output-path', str(attachments)], capture_output=True, check=True, timeout=60, env=ios_environment())
        files = {}
        for group in read_json(attachments / 'manifest.json'):
            for item in group['attachments']:
                match = re.search(r'booking-(\d+)-(reading|screen)', item['suggestedHumanReadableName'])
                if not match:
                    continue
                key = int(match[1]), match[2]
                file = attachments / item['exportedFileName']
                if key in files or file.resolve().parent != attachments.resolve() or item['deviceId'] != device:
                    raise ValueError('Ambiguous test attachment or simulator')
                files[key] = file
        for index in range(len(steps)):
            observation = read_json(files[index, 'reading'])
            capture(dict(observation, executable=build), files[index, 'screen'].read_bytes())
