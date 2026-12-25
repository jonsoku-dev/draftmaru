import base64
import contextlib
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import alignment_compare
import alignment_pixels
from alignment_compare import review

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+nmO4AAAAASUVORK5CYII=')


class AlignmentCompareTest(unittest.TestCase):
    def test_portable_comparison_requires_matching_rules_page_and_dimensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = []
            for port, delta in ((1001, -4), (1002, 0)):
                folder = root / str(port)
                folder.mkdir()
                url = f'http://localhost:{port}/booking#details'
                target = {'selector': '.amount', 'occurrenceIndex': 0, 'count': 1,
                          'delta': delta, 'status': 'drift' if delta else 'pass'}
                group = {'id': '<amount>', 'anchor': 'th', 'targets': [target]}
                view = {'width': 320, 'height': 300, 'finalUrl': url, 'groups': [group]}
                data = {'schemaVersion': 1, 'url': url, 'pageKey': '/booking#details', 'rulesSha256': '0'*64,
                        'browser': 'Chrome/test', 'viewports': [view]}
                file = folder / 'report.json'
                file.write_text(json.dumps(data))
                files.append(file)
                for kind in ('clean', 'guide-overlay'):
                    (folder / f'width-320-{kind}.png').write_bytes(PNG)
            output = root / 'review.html'
            with self.assertRaisesRegex(ValueError, 'Different pages'):
                review(*files, output)
            review(*files, output, True)
            body = output.read_text()
            self.assertIn('-4 px', body)
            self.assertIn('&lt;amount&gt;', body)
            self.assertIn('data:image/png;base64,', body)
            with self.assertRaises(FileExistsError):
                review(*files, output, True)
            for field in ('browser', 'rulesSha256', 'pageKey'):
                changed = {**data, field: 'different'}
                files[1].write_text(json.dumps(changed))
                with self.assertRaisesRegex(ValueError, field):
                    review(*files, root / 'other.html', True)
            view['height'] += 1
            files[1].write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'viewport'):
                review(*files, root / 'other.html', True)

    def reports(self, root):
        url = 'http://127.0.0.1:1001/booking'
        files, data = [], []
        for name in ('before', 'after'):
            (root / name).mkdir()
            for kind in ('clean', 'guide-overlay'):
                (root / name / f'width-320-{kind}.png').write_bytes(PNG)
            files.append(root / name / 'report.json')
            targets = [{'selector': '.price', 'delta': -4, 'status': 'drift'}]
            data.append({'schemaVersion': 1, 'url': url, 'pageKey': '/booking', 'rulesSha256': '0' * 64, 'browser': 'Chrome/test',
                         'viewports': [{'width': 320, 'height': 300, 'finalUrl': url,
                                        'groups': [{'id': 'price', 'anchor': 'th', 'targets': targets}]}]})
        return files, data

    def command(self, files, data, output):
        for file, content in zip(files, data):
            file.write_text(json.dumps(content))
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ['alignment_compare.py', '--before', str(files[0]), '--after', str(files[1]), '--out', str(output)]
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                alignment_compare.main()
            except SystemExit as exc:
                return exc.code, stderr.getvalue()
        return 0, stdout.getvalue()

    def test_command_reports_unverified_changed_and_clipped_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files, data = self.reports(root)
            view = data[1]['viewports'][0]
            view.update(overflow=True, captureClipped=True, measurement='paint')
            view['groups'][0]['targets'] = [{'selector': '.price', 'status': 'unverified', 'reason': '<hidden>'},
                                            {'selector': '.tax', 'delta': 0, 'deviation': 0.5, 'status': 'pass'}]
            output = root / 'review.html'
            self.assertEqual(self.command(files, data, output), (0, f'{output}\n'))
            body = output.read_text()
            for text in ('미확인 · &lt;hidden&gt;', '+0.5 px', '미확인 · 0.5 px · 대상 수 변경', '수정 후 · 수평 넘침',
                         '수정 후 · 캡처 범위 제한', '렌더된 픽셀의 경계', '편차 있음 · 4 px'):
                self.assertIn(text, body)
            self.assertNotIn('수정 전 · 수평 넘침', body)

    def test_command_refuses_reports_it_cannot_compare_and_leaves_no_file(self):
        def set_view(**values):
            return lambda data, root: [report['viewports'][0].update(values) for report in data]
        cases = {
            'Unsupported report schema': lambda data, root: data[1].update(schemaVersion=2),
            'Expected a local screen URL': lambda data, root: [report.update(url='https://example.com/') for report in data],
            'different groups': lambda data, root: data[1]['viewports'][0]['groups'][0].update(id='tax'),
            'finite deviation': lambda data, root: data[1]['viewports'][0]['groups'][0]['targets'][0].update(delta='4'),
            'Invalid viewport width': set_view(width='320'),
            'Invalid PNG screenshot': lambda data, root: (root / 'after/width-320-clean.png').write_bytes(b'GIF89a'),
            'Invalid screenshot file': lambda data, root: ((root / 'after/width-320-clean.png').unlink(),
                                                           (root / 'after/width-320-clean.png').symlink_to(root / 'before/width-320-clean.png')),
        }
        for message, change in cases.items():
            with self.subTest(message), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                files, data = self.reports(root)
                change(data, root)
                code, stderr = self.command(files, data, root / 'review.html')
                self.assertEqual(code, 2)
                self.assertIn(message, stderr)
                self.assertFalse((root / 'review.html').exists())


class AlignmentPixelsTest(unittest.TestCase):
    def measure(self, crop, *, ink=(4, 5, 8, 9), restored=(4, 5, 8, 9), size=(20, 16)):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, box in (('before', ink), ('hidden', None), ('restored', restored)):
                image = Image.new('RGB', (20, 16), 'white')
                if box:
                    ImageDraw.Draw(image).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill='black')
                paths.append(str(Path(tmp) / f'{name}.png'))
                image.save(paths[-1])
            stdout = io.StringIO()
            with (mock.patch.object(sys, 'argv', ['alignment_pixels.py', *paths, *map(str, size), *map(str, crop)]),
                  contextlib.redirect_stdout(stdout)):
                alignment_pixels.main()
            return json.loads(stdout.getvalue())

    def test_the_painted_box_is_reported_in_page_coordinates(self):
        self.assertEqual(self.measure((2, 3, 10, 10)), {'paintedRect': {'x': 4, 'y': 5, 'width': 4, 'height': 4}})
        self.assertEqual(self.measure((-5, -5, 100, 100)), {'paintedRect': {'x': 4, 'y': 5, 'width': 4, 'height': 4}})

    def test_each_unusable_capture_names_its_reason(self):
        for reason, options in {
            'unexpected-screenshot-size': dict(crop=(2, 3, 10, 10), size=(40, 32)),
            'empty-crop': dict(crop=(30, 3, 10, 10)),
            'unstable-render': dict(crop=(2, 3, 10, 10), restored=(5, 5, 9, 9)),
            'empty-ink': dict(crop=(10, 10, 5, 5)),
            'ink-touches-crop-edge': dict(crop=(4, 3, 10, 10)),
        }.items():
            with self.subTest(reason):
                self.assertEqual(self.measure(**options), {'reason': reason})

    def test_the_command_measures_when_this_python_has_no_pillow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            picture = root / 'white.png'
            Image.new('RGB', (20, 16), 'white').save(picture)
            python = root / 'draftmaru/venv/bin/python'
            python.parent.mkdir(parents=True)
            python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
            python.chmod(0o700)
            (python.parents[1] / 'pyvenv.cfg').write_text('version = 3.13.3\n')
            # Without the site module this Python finds none of its packages.
            result = subprocess.run([sys.executable, '-S', '-B', str(ROOT / 'tools/alignment_pixels.py'), *[str(picture)] * 3, '20', '16', '2', '3', '10', '10'],
                                    capture_output=True, text=True, env={**os.environ, 'XDG_DATA_HOME': tmp})
        self.assertEqual((result.stdout, result.stderr), ('{"reason": "empty-ink"}\n', ''))

    def test_wrong_arguments_print_the_usage(self):
        with mock.patch.object(sys, 'argv', ['alignment_pixels.py', 'only.png']), self.assertRaisesRegex(SystemExit, 'usage: alignment_pixels.py'):
            alignment_pixels.main()
