"""Browser-level alignment oracle for the built Codex relay viewer."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from plugin_panel import render_app
import relay_alignment

# Stands in for the browser audit: it opens the fixture page and records what the audit was asked to do.
FAKE_NODE = '''#!{python}
import json, os, sys, urllib.error, urllib.request
from pathlib import Path
args = dict(zip(sys.argv[2::2], sys.argv[3::2]))
with urllib.request.urlopen(args['--url']) as page:
    html, policy = page.read().decode(), page.headers['Content-Security-Policy']
if os.environ.get('FAKE_STRAY_REQUEST'):
    try:
        urllib.request.urlopen(args['--url'] + 'font.woff2')
    except urllib.error.HTTPError as error:
        assert error.code == 404
if not os.environ.get('FAKE_NO_REPORT'):
    Path(args['--out']).mkdir()
    (Path(args['--out']) / 'report.json').write_text(json.dumps(dict(args=args, html=html, policy=policy)))
sys.exit(int(os.environ.get('FAKE_EXIT', 0)))
'''


class RelayAlignmentTests(unittest.TestCase):
    def test_relay_sections_share_their_leading_edge_at_narrow_and_card_widths(self):
        with tempfile.TemporaryDirectory() as temp:
            html = Path(temp) / 'relay.html'
            html.write_text(render_app('relay'), encoding='utf-8')
            result = subprocess.run(
                ['node', str(ROOT / 'tests/helpers/relay_alignment.mjs'), str(html)],
                capture_output=True, text=True, timeout=30,
            )
        if result.returncode == 77:
            if os.environ.get('CI'):
                self.fail('Chromium executable unavailable in CI')
            self.skipTest('Chromium executable unavailable')
        self.assertEqual(result.returncode, 0, result.stderr)
        samples = json.loads(result.stdout)
        self.assertEqual([sample['width'] for sample in samples], [320, 400])
        for sample in samples:
            self.assertEqual(sample['locale'], 'ko')
            self.assertEqual(sample['rowCount'], 2)
            self.assertLessEqual(sample['documentWidth'], sample['width'],
                                 'Relay document must not overflow horizontally')
            anchor = sample['edges']['heading']
            for target, edge in sample['edges'].items():
                if target == 'heading':
                    continue
                self.assertLessEqual(
                    abs(edge - anchor), 0.5,
                    f"Relay sections must share their leading edge: {target}={edge:.2f}px, "
                    f"heading={anchor:.2f}px at {sample['width']}px viewport",
                )


class RelayAlignmentCommandTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        node = self.root / 'node'
        node.write_text(FAKE_NODE.replace('{python}', sys.executable))
        node.chmod(0o755)
        self.out = self.root / 'audit'

    def run_audit(self, *args, **env):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (mock.patch.dict(os.environ, {'PATH': f'{self.root}{os.pathsep}{os.environ["PATH"]}', **env}),
              mock.patch.object(relay_alignment.FixtureHandler, 'external_requests', []),
              mock.patch.object(sys, 'argv', ['relay_alignment.py', '--out', str(self.out), *args]),
              contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr)):
            try:
                code = relay_alignment.main()
            except SystemExit as exc:
                code = exc.code
        return code, stdout.getvalue(), stderr.getvalue()

    def test_the_audit_opens_the_built_relay_with_host_data_and_no_network(self):
        code, stdout, _ = self.run_audit('--widths', '360', '--height', '500')
        report = json.loads((self.out / 'report.json').read_text())
        self.assertEqual(code, 0)
        self.assertIn(str(self.out / 'report.json'), stdout)
        self.assertEqual((report['args']['--widths'], report['args']['--height']), ('360', '500'))
        self.assertTrue(report['args']['--rules'].endswith('tools/relay_alignment_rules.json'))
        self.assertNotIn('--chrome', report['args'])
        self.assertIn('예약 흐름 설계', report['html'])
        self.assertIn("default-src 'self'", report['policy'])

    def test_paint_rules_chrome_and_a_failed_audit_are_passed_through(self):
        code, stdout, _ = self.run_audit('--paint', '--chrome', '/opt/chrome', FAKE_EXIT='1')
        report = json.loads((self.out / 'report.json').read_text())
        self.assertEqual(code, 1)
        self.assertTrue(report['args']['--rules'].endswith('tools/relay_paint_rules.json'))
        self.assertEqual(report['args']['--chrome'], '/opt/chrome')

    def test_a_request_outside_the_page_fails_the_audit(self):
        code, stdout, stderr = self.run_audit(FAKE_STRAY_REQUEST='1')
        self.assertEqual(code, 2)
        self.assertIn('/font.woff2', stderr)
        self.assertNotIn('Report:', stdout)

    def test_an_existing_directory_is_refused_and_a_missing_report_is_not_announced(self):
        self.assertEqual(self.run_audit(FAKE_NO_REPORT='1', FAKE_EXIT='3'), (3, '', ''))
        self.out.mkdir()
        code, _, stderr = self.run_audit()
        self.assertEqual(code, 2)
        self.assertIn('must not already exist', stderr)
        self.assertEqual(list(self.out.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
