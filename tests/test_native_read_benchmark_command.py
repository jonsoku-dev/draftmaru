"""The benchmark command against a local readiness server and a stand-in control script. Never native evidence."""
import contextlib
import http.server
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_control
import figma_workspace
import native_read_benchmark as bench

FILE_KEY, PAGE_ID = 'RequestedFile123', '7:1'
LIVE = {'native_status': 'current-self-reported', 'implementation': 'fixture', 'expected_native': {'generation': 'a'},
        'observed_native': {'generation': 'a'}}
# One read: writes a private readback with a rising clock and prints the control status as its last line.
CONTROL = '''
import json, pathlib, sys
option = lambda name: sys.argv[sys.argv.index(name) + 1]
workspace, key = pathlib.Path(option('--workspace')), option('--key')
if key == 'broken':
    sys.exit('control stopped: ' + option('--expected-revision')[:4])
log = workspace / 'calls'
calls = log.read_text().split() if log.exists() else []
log.write_text(' '.join([*calls, key]))
count = len(calls) + 1
readback = {'schema': 'figma-flow-graph-native-discovery-v1', 'fileKey': option('--file-key'), 'pageId': option('--page-id'),
            'allowed_page_ids': [option('--page-id')], 'nodes': [{'id': option('--page-id')}],
            'observed_at': '2026-11-15T00:00:%02dZ' % count}
if key == 'timed':
    readback['read_measurement'] = {'mode': 'timing', 'pages': [{'pageId': option('--page-id'), 'reader_elapsed_ms': 5}]}
path = workspace / ('readback-%d.json' % count)
path.write_text(json.dumps(readback))
print('progress line')
print(json.dumps({'id': '%032x' % count, 'state': 'ok', 'created_at': count, 'claimed_at': count + .1, 'completed_at': count + .2, 'readback': str(path)}))
'''


class BenchmarkCommandTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.source, self.workspace = self.base / 'source', self.base / 'workspace'
        (self.source / 'tools').mkdir(parents=True)
        self.workspace.mkdir(mode=0o700)
        (self.source / 'tools/figma_control.py').write_text(CONTROL)
        (self.source / 'plugin.json').write_text('{"version": "9.9.9"}')
        for command in (['init', '-q'], ['add', '.'], ['-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'fixture', '--no-verify']):
            subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', *command], cwd=self.source, check=True, capture_output=True)
        root = patch.object(bench, 'ROOT', self.source)
        root.start()
        self.addCleanup(root.stop)
        self.reply, self.requests = (200, LIVE), []
        case = self

        class Readiness(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                case.requests.append((self.path, self.headers['Authorization']))
                body = json.dumps(case.reply[1]).encode()
                self.send_response(case.reply[0])
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Readiness)
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for name, value in (('config', {'port': server.server_port, 'token': 'secret'}),):
            patched = patch.object(figma_control, name, return_value=value)
            patched.start()
            self.addCleanup(patched.stop)
        tasks = [{'key': 'default', 'kind': 'discover', 'revision': 'd' * 64, 'generator_args': ['--page-id', PAGE_ID], 'artifact_hashes': {'code.js': 'c0de'}}]
        catalogue = patch.object(figma_workspace, 'current', return_value={'tasks': tasks})
        catalogue.start()
        self.addCleanup(catalogue.stop)

    def main(self, *options):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors), patch.object(sys, 'path', list(sys.path)):
            code = bench.main(['--workspace', str(self.workspace), '--file-key', FILE_KEY, '--page-id', PAGE_ID,
                               '--out', str(self.base / 'out'), *options])
        return code, output.getvalue(), errors.getvalue()

    def test_a_clean_run_records_pins_and_a_baseline(self):
        code, output, _ = self.main('--default', 'default:' + 'd' * 64, '--timed', 'timed:' + 't' * 64)
        summary, report = json.loads(output), json.loads((self.base / 'out/report.json').read_text())
        self.assertEqual((self.workspace / 'calls').read_text().split(), ['default', 'timed'] * 5)
        self.assertEqual(report['reasons'], ['getter-count diagnostic was not run'])
        self.assertEqual((code, summary['verdict'], summary['native_proof']), (2, 'inconclusive', False))
        self.assertEqual(summary['report'], str(self.base / 'out/report.json'))
        self.assertEqual(report['workloads']['discovery-full-timed']['stats']['reader_elapsed_ms']['median'], 5)
        pins = report['pins']
        self.assertEqual((pins['dirty'], pins['plugin_version'], pins['control_implementation']), (False, '9.9.9', 'fixture'))
        self.assertEqual(list(pins['blobs']), ['tools/figma_control.py'])
        self.assertEqual(pins['tasks'], {'discovery-full-timed': None, 'discovery-full-default': {
            'kind': 'discover', 'revision': 'd' * 64, 'generator_args': ['--page-id', PAGE_ID], 'code_sha256': 'c0de'}})
        self.assertEqual(json.loads((self.base / 'out/public-summary.json').read_text())['task_artifacts'],
                         {'discovery-full-default': 'c0de', 'discovery-full-timed': None}, 'a task missing from the catalogue has no pin')
        self.assertIn(('/control/readiness', 'Bearer secret'), self.requests)

    def test_an_old_runtime_stops_before_the_first_read(self):
        self.reply = (200, {**LIVE, 'native_status': 'reload-required'})
        code, output, errors = self.main('--default', 'default:' + 'd' * 64)
        self.assertEqual((code, output), (2, ''))
        self.assertIn('reopen the SAME registered Figma Flow plugin', errors)
        self.assertFalse((self.base / 'out').exists() or (self.workspace / 'calls').exists())
        self.reply = (403, {})
        with self.assertRaisesRegex(ValueError, 'Control readiness rejected'):
            self.main('--default', 'default:' + 'd' * 64)

    def test_failed_and_stuck_control_runs_become_samples(self):
        status, raw, elapsed = bench.control_read(self.workspace, 'broken', 'abcd' * 16, FILE_KEY, PAGE_ID, 1)
        self.assertEqual((status, raw), ({'state': 'cli-error', 'error': 'control stopped: abcd'}, None))
        self.assertGreater(elapsed, 0)
        with patch.object(subprocess, 'run', side_effect=subprocess.TimeoutExpired('figma_control', 61)):
            status, raw, _ = bench.control_read(self.workspace, 'default', 'd' * 64, FILE_KEY, PAGE_ID, 1)
        self.assertEqual((status['state'], raw), ('runner-timeout', None))
        with patch.object(bench, 'MAX_READBACK_FILE', 1):
            status, raw, _ = bench.control_read(self.workspace, 'default', 'd' * 64, FILE_KEY, PAGE_ID, 1)
        self.assertEqual((status['state'], raw), ('ok', None))
        sample = bench.sample_from('discovery-full-default', 'sample', 0, status, raw, 1, 'unit-mock')
        self.assertEqual(sample['state'], 'missing-readback')

    def test_arguments_name_a_task_and_its_revision(self):
        for value in ('default', ':' + 'd' * 64, 'default:short'):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                self.main('--default', value)
        for plan, message in (({'tasks': {}, 'scope': {'file_key': FILE_KEY, 'page_id': PAGE_ID}}, 'default or timed workload'),
                              ({'tasks': {}, 'scope': {'file_key': FILE_KEY}}, 'file/page scope')):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                bench.run({**plan, 'repeats': 5}, self.base / 'out', control=None, execution='unit-mock', pins={}, before=LIVE, readiness_after=lambda: LIVE)
        self.assertFalse((self.base / 'out').exists())


class BenchmarkVerdictTests(unittest.TestCase):
    def sample(self, index, **readback):
        data = {'schema': 'figma-flow-graph-native-discovery-v1', 'fileKey': FILE_KEY, 'pageId': PAGE_ID,
                'observed_at': f'2026-11-15T00:00:0{index}Z', **readback}
        return bench.sample_from('discovery-full-default', 'sample', index, {'state': 'ok'}, json.dumps(data).encode(), 10, 'unit-mock')

    def test_a_failed_or_partial_discovery_is_not_a_sample(self):
        for change in ({'schema': 'figma-flow-native-summary-v1'}, {'status': 'failed'}):
            self.assertEqual(self.sample(0, **change)['state'], 'not-full-discovery')
        self.assertIsNone(self.sample(0)['queue_ms'], 'no queue clock without created and claimed times')

    def test_repeated_reads_and_a_reloaded_runtime_are_inconclusive(self):
        def reasons(samples, after=LIVE):
            return bench.summarize(samples, None, {'dirty': False}, LIVE, after)['reasons']
        fresh = [self.sample(index) for index in range(5)]
        self.assertEqual(reasons(fresh), ['getter-count diagnostic was not run'])
        self.assertIn('observed_at is not strictly increasing across fresh reads', reasons([*fresh[:4], self.sample(4, observed_at='2026-11-15T00:00:00Z')]))
        other = {'generation': 'b'}
        self.assertIn('native runtime changed during the run', reasons(fresh, {**LIVE, 'expected_native': other, 'observed_native': other}))


if __name__ == '__main__':
    unittest.main()
