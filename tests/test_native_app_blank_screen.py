"""A passed iOS run must say when the app had not drawn anything yet."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import native_app_verify
import platform_setup
from test_native_app_verify import reply


def screen(middle, width=20, height=40):
    """A black screen with a status bar, and one row in the middle."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    rows = [b'\xff' * 3 * width if y == 0 else middle * width if y == height // 2 else bytes(3 * width) for y in range(height)]
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b''.join(b'\0' + row for row in rows))) + chunk(b'IEND', b''))


BLANK, DRAWN = screen(b'\0\0\0'), screen(b'\x20\x90\xf0')


class BlankScreenTests(unittest.TestCase):
    def run_shots(self, *shots):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        spec = root / 'spec.json'
        spec.write_text(json.dumps({'schema': native_app_verify.SPEC_SCHEMA, 'id': 'demo', 'title': 'Demo', 'platform': 'ios',
                                    'app': {'bundle_id': 'com.example.demo'}, 'steps': [{'name': 'start', 'action': 'launch'}]}))
        left = list(shots)

        def command(*argv, **_):
            if 'screenshot' in argv:
                return reply(left.pop(0) if len(left) > 1 else left[0])
            return reply('')

        ready = {'state': 'ready', 'device': 'SIM-1', 'runtime': 'iOS-19-2', 'display': 'responsive', 'xcode': 'Xcode 18.0'}
        with patch.object(platform_setup, 'inspect', return_value=ready), patch.object(platform_setup, 'command', side_effect=command), \
                patch('platform_target.remember'), patch.object(native_app_verify, 'BLANK_WAIT_SEC', .2), patch.object(native_app_verify.time, 'sleep'), \
                patch.object(native_app_verify, 'inspect_app_identity', return_value={'build': 'a' * 64, 'app': 'com.example.demo'}):
            _, plan = native_app_verify.run_spec(spec)
            code, result = native_app_verify.run_spec(spec, approve=plan['approve'], out=root / 'out')
        record = native_app_verify.verify_report(root / 'out' / 'result.json')
        return code, result, record['steps'][0]['screen_status'], (root / 'out' / 'report.html').read_text()

    def test_the_run_waits_for_the_first_drawn_screen(self):
        code, result, status, report = self.run_shots(BLANK, BLANK, DRAWN)
        self.assertEqual((code, result['judged'], result['blank_screens'], status), (0, 'screenshots-only', [], 'content'))
        self.assertIn('화면 내용은 판정 안 함', report)

    def test_a_screen_that_stays_blank_is_named_and_not_failed(self):
        code, result, status, report = self.run_shots(BLANK)
        self.assertEqual((code, result['status'], result['blank_screens'], status), (0, 'passed', ['start'], 'blank'))
        self.assertIn('빈 화면일 수 있음', report)


if __name__ == '__main__':
    unittest.main()
