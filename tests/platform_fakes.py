"""Fake phone, simulator and browser executables that answer like the real ones for the booking sample."""
import contextlib
import json
import os
from pathlib import Path
import socket
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from platform_verify import GRAPH, steps

UDID = 'A0000000-0000-4000-8000-000000000001'
RUNTIME = 'com.apple.CoreSimulator.SimRuntime.iOS-26-0'
APK = '/data/app/~~demo==/org.draftmaru.bookingreview-demo==/base.apk'


def png(width=640, height=960):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 1, 0, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress((b'\0' * (1 + (width + 7) // 8)) * height)) + chunk(b'IEND', b''))


def executable(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


def expected():
    return steps(json.loads(GRAPH.read_text()))


def seen(row, fault='none'):
    return dict({key: row[key] for key in ('state', 'dates', 'amount')}, visible=fault != 'clip', bounds=[10, 10, 210, 50],
                **({'amount': '1원'} if fault == 'price' else {}))


# An MCP server over stdio. It opens the page it is told to open, like the browser does.
NPX = r'''#!{python}
import base64, json, sys, urllib.request
from pathlib import Path
here = Path(__file__).resolve().parent
data = json.loads((here / 'browser.json').read_text())
config = json.loads(Path(sys.argv[sys.argv.index('--config') + 1]).read_text())
step, url = 0, None
def text(value): return [{{'type': 'text', 'text': '### Result\n' + json.dumps(value)}}]
for line in sys.stdin:
    message = json.loads(line)
    if 'id' not in message: continue
    if data.get('silent'): continue
    result = {{}}
    if message['method'] == 'tools/call':
        name, args = message['params']['name'], message['params']['arguments']
        content = []
        if name == 'browser_get_config':
            content = text(dict(config, browser=dict(config['browser'], launchOptions=dict(channel=data.get('channel', 'chrome')))))
        elif name == 'browser_navigate':
            url = args['url']
            page = urllib.request.urlopen(url).read().decode()
            assert 'id="total"' in page
            for path, host in (('/other', None), ('/', 'example.test')):
                try: urllib.request.urlopen(urllib.request.Request(url.split('/?')[0] + path, headers=dict(Host=host) if host else {{}}))
                except urllib.error.HTTPError as error: assert error.code == 404
                else: raise AssertionError('served ' + path)
        elif name == 'browser_snapshot':
            action = data['rows'][step + 1]['action']
            content = [dict(type='text', text='- button "%s" [ref=e%d]' % (data.get('label', action), step))]
        elif name == 'browser_click':
            assert args['target'] == 'e%d' % step
            step += 1
        elif name == 'browser_evaluate':
            content = text(dict(data['seen'][step], browser='Chrome', url=data.get('url', url)))
        elif name == 'browser_take_screenshot':
            content = [dict(type='image', data=data['png'])]
        result = dict(content=content, isError=name == data.get('fail'))
    if data.get('exit'): break
    # A notification and the reply arrive in one write.
    print(json.dumps(dict(jsonrpc='2.0', method='notifications/message')) + '\n'
          + json.dumps(dict(jsonrpc='2.0', id=message['id'], result=result)), flush=True)
'''


def web(directory, fault='none', **options):
    """``options``: channel, label, url, silent, exit, or fail (the name of a tool that answers with an error)."""
    import base64
    rows = expected()
    executable(directory / 'npx', NPX.format(python=sys.executable))
    executable(directory / 'google-chrome', '#!/bin/sh\n')
    (directory / 'browser.json').write_text(json.dumps(dict(
        rows=rows, seen=[seen(row, fault) for row in rows], png=base64.b64encode(png()).decode(), **options)))


XCODEBUILD = '''#!/bin/sh
echo "$@" >> "{home}/xcodebuild.log"
case "$1" in
  -version) echo "Xcode 26.0"; echo "Build version 17A1";;
  -checkFirstLaunchStatus) ;;
  test)
    [ -e "{home}/test-fails" ] && echo "Booking.swift:4:2: error: no such type" && exit 65
    while [ $# -gt 0 ]; do [ "$1" = -derivedDataPath ] && build=$2; shift; done
    app="$build/Build/Products/Debug-iphonesimulator/BookingReview.app"
    mkdir -p "$app"; printf binary > "$app/BookingReview";;
  *) exit 64;;
esac
'''
XCRUN = '''#!/bin/sh
case "$*" in
  "--find xcodebuild") echo /Applications/Xcode.app/Contents/Developer/usr/bin/xcodebuild;;
  "--sdk iphonesimulator --show-sdk-version") echo 26.0;;
  "xcresulttool help export attachments") ;;
  "xcresulttool export attachments"*) while [ $# -gt 0 ]; do [ "$1" = --output-path ] && out=$2; shift; done
    cp -R "{home}/attachments" "$out";;
  "simctl list --json") cat "{home}/simulators.json";;
  "simctl bootstatus {udid}") echo "Device already booted";;
  "simctl getenv {udid} HOME") echo /home;;
  "simctl io {udid} screenshot --type=png "*) cp "{home}/screen.png" "$6";;
  *) echo "unexpected $*" >&2; exit 64;;
esac
'''


def ios(directory, home, fault='none'):
    executable(directory / 'xcodebuild', XCODEBUILD.format(home=home))
    executable(directory / 'xcrun', XCRUN.format(home=home, udid=UDID))
    (home / 'screen.png').write_bytes(png())
    device = dict(name='Draftmaru Booking Review', isAvailable=True, udid=UDID, state='Booted')
    (home / 'simulators.json').write_text(json.dumps(dict(
        runtimes=[dict(identifier=RUNTIME, version='26.0', isAvailable=True)], devices={RUNTIME: [device]})))
    items = [dict(suggestedHumanReadableName='system log', exportedFileName='log.txt', deviceId=UDID)]
    attachments = home / 'attachments'
    attachments.mkdir(exist_ok=True)
    for index, row in enumerate(expected()):
        for kind, raw in (('reading', json.dumps(seen(row, fault)).encode()), ('screen', png())):
            (attachments / f'{index}-{kind}').write_bytes(raw)
            items.append(dict(suggestedHumanReadableName=f'booking-{index}-{kind}', exportedFileName=f'{index}-{kind}', deviceId=UDID))
    (attachments / 'manifest.json').write_text(json.dumps([dict(attachments=items)]))
    return dict(DRAFTMARU_SIMULATOR_ID=UDID)


ADB = '''#!/bin/sh
echo "$@" >> "{home}/adb.log"
step=$(cat "{home}/step" 2>/dev/null || echo 0)
case "$*" in
  version) echo "Android Debug Bridge version 1.0.41";;
  *" devices") printf 'List of devices attached\\n{serial}\\tdevice\\n';;
  *" getprop sys.boot_completed") echo 1;;
  *" getprop ro.boot.qemu.avd_name") cat "{home}/avd-name";;
  *" getprop ro.build.version.sdk") echo 36;;
  *" emu avd path") printf '%s\\nOK\\n' "{avd}";;
  *" pm path "*) cat "{home}/package"; [ -s "{home}/package" ];;
  *" exec-out cat {apk}") cat "{home}/installed.apk";;
  *" exec-out screencap -p") cat "{home}/screen.png";;
  *" exec-out uiautomator dump /dev/tty") cat "{home}/tree-$step.xml";;
  *" am force-stop "*) echo 0 > "{home}/step";;
  *" am start "*) [ ! -e "{home}/start-fails" ] || {{ echo "Error type 3" >&2; exit 1; }};;
  *" input tap "*) echo $((step + 1)) > "{home}/step";;
  *) echo "unexpected $*" >&2; exit 64;;
esac
'''


def android(home, port, fault='none', name='Draftmaru-BookingReview', serial='emulator-5580'):
    from xml.sax.saxutils import quoteattr
    sdk, avd = home / 'sdk', home / 'avd'
    (avd / (name + '.avd')).mkdir(parents=True, exist_ok=True)
    (avd / (name + '.ini')).write_text(f'path={avd / (name + ".avd")}\n')
    executable(sdk / 'emulator/emulator', '#!/bin/sh\nexit 1\n')
    executable(sdk / 'platform-tools/adb', ADB.format(home=home, serial=serial, avd=avd / (name + '.avd'), apk=APK))
    (home / 'avd-name').write_text(name + '\n')
    (home / 'package').write_text('package:' + APK + '\n')
    (home / 'screen.png').write_bytes(png())
    for apk in ('installed.apk', 'local.apk'):
        (home / apk).write_bytes(b'debug build')
    rows = expected()
    for index, row in enumerate(rows):
        shown = seen(row, fault)
        width = 30 if fault == 'clip' else 200
        texts = [('안뜰 한옥', [0, 0, 9, 9]), (shown['state'], [0, 0, 9, 9]), (shown['dates'], [0, 0, 9, 9]),
                 (shown['amount'], [10, 10, 10 + width, 50])]
        if index + 1 < len(rows):
            texts.append((rows[index + 1]['action'], [100, 200, 300, 260]))
        nodes = ''.join('<node package="org.draftmaru.bookingreview" text=%s bounds="[%d,%d][%d,%d]"/>'
                        % (quoteattr(text), *bounds) for text, bounds in texts)
        (home / f'tree-{index}.xml').write_text(
            '<?xml version="1.0"?><hierarchy><node package="com.android.systemui" text="12:00" bounds="[0,0][1,1]"/>'
            + nodes + '</hierarchy>UI hierarchy dumped to: /dev/tty')
    return dict(ANDROID_HOME=str(sdk), ANDROID_USER_HOME=str(home), ANDROID_AVD_HOME=str(avd),
                ANDROID_ADB_SERVER_PORT=str(port), DRAFTMARU_BOOKING_APK=str(home / 'local.apk'))


def path_with(directory):
    return os.pathsep.join((str(directory), os.environ['PATH']))


class Target(unittest.TestCase):
    """A project folder with fake tools on PATH."""

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.bin = self.home / 'bin'
        self.bin.mkdir()
        project = self.home / 'project'
        project.mkdir()
        self.enterContext(contextlib.chdir(project))
        clean = {key: value for key, value in os.environ.items()
                 if not key.startswith(('ANDROID_', 'DRAFTMARU_', 'DEVELOPER_DIR'))}
        self.enterContext(patch.dict(os.environ, {**clean, 'HOME': str(self.home), 'PATH': path_with(self.bin)}, clear=True))
        self.server = self.enterContext(contextlib.closing(socket.create_server(('127.0.0.1', 0), backlog=128)))
        self.port = self.server.getsockname()[1]

    def prepare(self, platform, fault='none', **options):
        if platform == 'web':
            web(self.bin, fault, **options)
        elif platform == 'ios':
            os.environ.update(ios(self.bin, self.home, fault))
        else:
            os.environ.update(android(self.home, self.port, fault, **options))
