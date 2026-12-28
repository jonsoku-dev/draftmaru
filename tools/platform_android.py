"""Drive only the dedicated emulator and the installed booking test package."""
import hashlib
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET

from platform_setup import AVD, SERIAL, TARGETS, android_environment

PACKAGE = TARGETS['android']['package']


def adb(*args):
    env = android_environment()
    return subprocess.run(['adb', '-P', env['ANDROID_ADB_SERVER_PORT'], '-s', env.get('DRAFTMARU_ANDROID_SERIAL', SERIAL), *args], env=env,
                          capture_output=True, check=True, timeout=45).stdout


def identity():
    env = android_environment()
    name = env.get('DRAFTMARU_AVD', AVD)
    if adb('shell', 'getprop', 'ro.boot.qemu.avd_name').decode().strip() != name:
        raise ValueError('Dedicated AVD required')
    try:
        path = adb('shell', 'pm', 'path', PACKAGE).decode().strip().removeprefix('package:')
    except subprocess.CalledProcessError as exc:
        # Android ends with 1 and says nothing when it does not know the package.
        if exc.stdout or exc.stderr:
            raise
        path = ''
    if not re.fullmatch(r'/data/app/[A-Za-z0-9_~=./+-]+/' + re.escape(PACKAGE) + r'-[A-Za-z0-9_=+-]+/base.apk', path):
        raise ValueError('Install the single booking review APK')
    build = hashlib.sha256(adb('exec-out', 'cat', path)).hexdigest()
    local = Path(env.get('DRAFTMARU_BOOKING_APK', ''))
    if not local.is_file() or local.is_symlink() or hashlib.sha256(local.read_bytes()).hexdigest() != build:
        raise ValueError('Set DRAFTMARU_BOOKING_APK to the matching reviewed local debug build')
    return {'device': name, 'api': adb('shell', 'getprop', 'ro.build.version.sdk').decode().strip(),
            'build': build}


def tree():
    data = adb('exec-out', 'uiautomator', 'dump', '/dev/tty')
    if b'</hierarchy>' not in data:
        raise ValueError('Android hierarchy unavailable')
    root = ET.fromstring(data.split(b'</hierarchy>')[0] + b'</hierarchy>')
    text = {}
    for node in root.iter('node'):
        row = node.attrib
        if row.get('package') == PACKAGE and row.get('text'):
            text[row['text']] = list(map(int, re.findall(r'\d+', row['bounds'])))
    if '안뜰 한옥' not in text:
        raise ValueError('Review activity not visible')
    return text


def run(steps, fault, large, capture):
    adb('shell', 'am', 'force-stop', PACKAGE)
    adb('shell', 'am', 'start', '-W', '-n', PACKAGE + '/.Booking',
        '--ez', 'large', str(large).lower(), '--es', 'fault', fault)
    rows = tree()
    for index, step in enumerate(steps):
        if index:
            x, y, right, bottom = rows[step['action']]
            adb('shell', 'input', 'tap', str((x + right) // 2), str((y + bottom) // 2))
            rows = tree()
        amount = next(text for text in rows if re.fullmatch(r'[0-9,]+원', text))
        x, y, right, bottom = rows[amount]
        # Digits and the sign of the currency are wider than three eighths of the line; a cut amount is narrower.
        visible = (right - x) >= .375 * len(amount) * (bottom - y) > 0
        capture(dict(state=next(t for t in rows if t in ('예약 확정', '날짜 선택 중')),
                     dates=next(t for t in rows if t.startswith('3월 ')), amount=amount,
                     visible=visible, bounds=rows[amount]), adb('exec-out', 'screencap', '-p'))
