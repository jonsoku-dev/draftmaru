import contextlib
import hashlib
import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from direction_fixture import selected_direction
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import local_endpoint
import serve_ideas
from serve_ideas import IdeaServer


def finished(code, before_exit=lambda: None):
    return SimpleNamespace(wait=lambda: before_exit() or code, terminate=lambda: None)


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.root = root
        graph = root / 'graph.json'
        graph.write_text('{}')
        brief = root / 'brief.md'
        brief.write_text('brief')
        catalog = root / 'catalog.json'
        catalog.write_text(json.dumps({'version': 1, 'projects': [{'label': 'idea', 'status': 'draft',
            'graph_sha256': hashlib.sha256(graph.read_bytes()).hexdigest(), 'nodes': [], 'edges': [], 'trace': None}]}))
        self.server = IdeaServer(catalog, 'idea', graph, brief, root / 'new')
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, method, path, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port)
        conn.request(method, path, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response.status, data

    def test_build_without_user_choice_never_starts_process_or_output(self):
        headers = {'Origin': self.server.origin, 'X-Build-Token': self.server.token}
        with patch('serve_ideas.subprocess.Popen') as execute:
            status, body = self.request('POST', self.server.prefix + 'api/build', headers)
            self.assertEqual(status, 409)
            self.assertIn(b'WAIT_SELECTION', body)
            self.assertEqual(self.server.state, 'ready')
            self.server.run_build()
            execute.assert_not_called()
        self.assertFalse(self.server.out.exists())

    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_the_page_shows_why_the_build_did_not_start(self):
        # The page script runs with a small DOM; its requests go to the real server.
        js = r"""
const vm = require('vm'), [url, origin] = process.argv.slice(1);
class E { constructor(tag) { Object.assign(this, {tag, textContent: '', children: [], listeners: {}, value: ''}); }
 append(...items) { this.children.push(...items); } replaceChildren() { this.children = []; } setAttribute() {}
 addEventListener(name, fn) { this.listeners[name] = fn; } }
const all = e => [e, ...e.children.filter(x => x instanceof E).flatMap(all)];
(async () => {
  const html = await (await fetch(url)).text(), elems = {};
  const doc = {getElementById: id => elems[id] ??= new E('div'), createElement: tag => new E(tag)};
  for (const id of ['catalog-data', 'build-data']) doc.getElementById(id).textContent = html.match(new RegExp('<script id="' + id + '" type="application/json">([\\s\\S]*?)</script>'))[1];
  doc.getElementById('kind').value = 'all';
  vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], {document: doc, Map, Set, setTimeout,
    fetch: (path, options) => fetch(url + path, {...options, headers: {...options.headers, Origin: origin}})});
  const shown = () => all(elems.results).map(e => e.textContent).join('|');
  while (!shown().includes('준비됨')) await new Promise(done => setTimeout(done, 5));
  await all(elems.results).find(e => e.tag === 'button').listeners.click();
  console.log(shown());
})();
"""
        result = subprocess.run(['node', '-e', js, self.server.origin + self.server.prefix, self.server.origin], capture_output=True, text=True, timeout=20)
        self.assertIn('생성을 시작할 수 없습니다: WAIT_SELECTION', result.stdout, result.stderr)

    def test_current_user_selection_executes_and_changed_graph_blocks_again(self):
        with selected_direction(self.root) as chosen:
            self.server.selection_path = chosen.selection_path
            self.server.graph_path = chosen.product_graph
            manifest = json.loads(chosen.manifest.read_text())
            self.server.brief_path.write_bytes(Path(manifest['brief']['path']).read_bytes())
            with patch('serve_ideas.subprocess.Popen', return_value=finished(1)) as execute:
                self.server.run_build()
                execute.assert_called_once()
            chosen.product_graph.write_text(chosen.product_graph.read_text() + ' ')
            with patch('serve_ideas.subprocess.Popen') as execute:
                self.server.run_build()
                execute.assert_not_called()
            self.assertEqual(self.server.state, 'failed')
            self.assertFalse(self.server.out.exists())

    def test_changed_figma_brief_blocks_local_selection_before_process(self):
        with selected_direction(self.root) as chosen:
            self.server.selection_path = chosen.selection_path
            self.server.graph_path = chosen.product_graph
            self.server.brief_path.write_text('Create this app in Figma without Dev Mode.')
            with patch('serve_ideas.subprocess.Popen') as execute:
                self.server.run_build()
                execute.assert_not_called()
            self.assertIn('current brief differs', self.server.message)
            self.assertFalse(self.server.out.exists())

    def test_host_origin_token_and_file_access(self):
        token = self.server.token
        self.assertEqual(self.request('GET', self.server.prefix + '', {'Host': 'attacker.test'})[0], 403)
        self.assertEqual(self.request('GET', self.server.prefix + 'catalog.json')[0], 404)
        for path in ('/', '/index.html', '/api/status'):  # The page holds the token.
            self.assertEqual(self.request('GET', path)[0], 404)
        self.assertEqual(self.request('GET', self.server.prefix + 'api/status')[0], 404)
        self.assertEqual(self.request('POST', self.server.prefix + 'api/build', {'Origin': 'http://evil.test', 'X-Build-Token': token})[0], 403)
        self.assertEqual(self.request('POST', self.server.prefix + 'api/build', {'Origin': self.server.origin, 'X-Build-Token': 'wrong'})[0], 403)
        self.assertEqual(self.server.state, 'ready')

    def test_symlink_trace_and_nonregular_input_rejected(self):
        root = self.root
        trace_dir = root / 'projects' / '001'
        trace_dir.mkdir(parents=True)
        (trace_dir / 'trace.html').symlink_to(root / 'brief.md')
        catalog = root / 'catalog.json'
        data = json.loads(catalog.read_text())
        data['projects'][0]['trace'] = 'projects/001/trace.html'
        catalog.write_text(json.dumps(data))
        other = IdeaServer(catalog, 'idea', root / 'graph.json', root / 'brief.md', root / 'new')
        try:
            self.assertNotIn('projects/001/trace.html', other.artifacts)
        finally:
            other.server_close()
        (trace_dir / 'trace.html').unlink()
        os.link(root / 'brief.md', trace_dir / 'trace.html')
        other = IdeaServer(catalog, 'idea', root / 'graph.json', root / 'brief.md', root / 'new')
        try:
            self.assertNotIn('projects/001/trace.html', other.artifacts)
        finally:
            other.server_close()
        (trace_dir / 'trace.html').unlink()
        trace_dir.rmdir()
        trace_dir.symlink_to(root, target_is_directory=True)
        other = IdeaServer(catalog, 'idea', root / 'graph.json', root / 'brief.md', root / 'new')
        try:
            self.assertNotIn('projects/001/trace.html', other.artifacts)
        finally:
            other.server_close()
        fifo = root / 'fifo'
        os.mkfifo(fifo)
        with self.assertRaises(ValueError):
            IdeaServer(catalog, 'idea', root / 'graph.json', fifo, root / 'new')

    def test_phase_and_preflight_error_are_reported(self):
        self.server.out.mkdir()
        (self.server.out / 'promotion-status.json').write_text('{"phase":"testing"}')
        self.server.state = 'running'
        self.assertIn('테스트 실행 중', self.server.current_status()['message'])
        def fail(command, **kwargs):
            kwargs['stderr'].write(b'Promotion failed: Brief is empty\n')
            return finished(1)
        with patch('serve_ideas.require_selection'), patch('serve_ideas.subprocess.Popen', fail):
            self.server.run_build()
        self.assertEqual(self.server.state, 'failed')
        self.assertIn('Brief is empty', self.server.message)

    def test_preview_is_separate_pinned_and_confined(self):
        app = self.server.out / 'app'
        app.mkdir(parents=True)
        (app / 'index.html').write_text('<h1>App</h1>')
        (app / 'app.js').write_text('ok')
        (app / 'outside').symlink_to(self.root / 'brief.md')
        os.link(self.root / 'brief.md', app / 'hardlink')
        (app / 'folder').mkdir()
        def success(command, **kwargs):
            return finished(0)
        with patch('serve_ideas.require_selection'), patch('serve_ideas.subprocess.Popen', success):
            self.assertIsNone(self.server.current_status()['preview_url'])
            self.server.run_build()
        status = self.server.current_status()
        self.assertEqual(status['state'], 'succeeded')
        self.assertNotEqual(self.server.preview.server_port, self.server.server_port)
        self.assertEqual(status['preview_url'], 'http://' + self.server.preview.host + '/')
        def preview(path, headers=None):
            conn = http.client.HTTPConnection('127.0.0.1', self.server.preview.server_port)
            conn.request('GET', path, headers=headers or {})
            response = conn.getresponse()
            data = response.read()
            result = response.status, response.getheader('Content-Type'), data
            conn.close()
            return result
        self.assertEqual(preview('/')[2], b'<h1>App</h1>')
        self.assertIn('javascript', preview('/app.js')[1])
        (app / 'app.js').write_text('changed')
        self.assertEqual(preview('/app.js')[2], b'ok')
        for path in ['/outside', '/hardlink', '/folder/', '/%2e%2e/brief.md', '/api/status']:
            self.assertEqual(preview(path)[0], 404)
        self.assertEqual(preview('/', {'Host': 'evil.test'})[0], 403)
        page = self.server.page.decode()
        self.assertIn("job.state === 'succeeded'", page)
        self.assertIn('완성된 앱 열기', page)

    def test_single_job_and_poll(self):
        started, release = threading.Event(), threading.Event()
        def run():
            started.set()
            release.wait(3)
            with self.server.lock:
                self.server.state, self.server.message = 'succeeded', 'done'
        headers = {'Origin': self.server.origin, 'X-Build-Token': self.server.token}
        with patch('serve_ideas.require_selection'), patch.object(self.server, 'run_build', run):
            self.assertEqual(self.request('POST', self.server.prefix + 'api/build', headers)[0], 202)
            self.assertTrue(started.wait(2))
            self.assertEqual(self.request('POST', self.server.prefix + 'api/build', headers)[0], 409)
            self.assertEqual(json.loads(self.request('GET', self.server.prefix + 'api/status', headers)[1])['state'], 'running')
            release.set()
            for _ in range(100):
                if json.loads(self.request('GET', self.server.prefix + 'api/status', headers)[1])['state'] == 'succeeded':
                    break
            else:
                self.fail('job did not complete')

    def test_page_traces_and_malformed_requests(self):
        self.assertEqual(self.request('GET', self.server.prefix + '')[1], self.server.page)
        self.assertEqual(self.request('POST', self.server.prefix + 'api/build', {'Origin': self.server.origin, 'X-Build-Token': b'\xff'})[0], 403)
        trace = self.root / 'projects/001/trace.html'
        trace.parent.mkdir(parents=True)
        trace.write_text('<p>trace</p>')
        catalog = self.root / 'catalog.json'
        data = json.loads(catalog.read_text())
        data['projects'][0]['trace'] = 'projects/001/trace.html'
        catalog.write_text(json.dumps(data))
        with IdeaServer(self.root, 'idea', self.root / 'graph.json', self.root / 'brief.md', self.root / 'new', selection_path=self.root / 'choice.json') as other:
            self.assertEqual(other.command[1], '-B')  # The build must add no cache file to the installed plugin.
            self.assertEqual(other.command[-2:], ['--selection', str(self.root / 'choice.json')])
            self.server.artifacts = other.artifacts
        self.assertEqual(self.request('GET', self.server.prefix + 'projects/001/trace.html'), (200, b'<p>trace</p>'))

    def test_a_stale_draft_or_an_existing_output_is_refused(self):
        args = (self.root / 'catalog.json', 'idea', self.root / 'graph.json', self.root / 'brief.md', self.root / 'new')
        with self.assertRaisesRegex(ValueError, 'missing or graph does not match'):
            IdeaServer(args[0], 'unknown', *args[2:])
        args[-1].mkdir()
        with self.assertRaisesRegex(ValueError, 'must be a new directory'):
            IdeaServer(*args)

    def build(self, before_exit=lambda: None):
        def success(command, **_kwargs):
            return finished(0, before_exit)
        with patch('serve_ideas.require_selection'), patch('serve_ideas.subprocess.Popen', success):
            self.server.run_build()

    def test_a_build_without_a_servable_page_names_the_manual_command(self):
        app = self.server.out / 'app'
        app.mkdir(parents=True)
        self.build()
        self.assertEqual(self.server.state, 'succeeded')
        self.assertIn('Preview needs a regular app/index.html', self.server.message)
        self.assertIn(f'--directory {app}', self.server.message)
        self.assertIsNone(self.server.current_status()['preview_url'])
        (app / 'index.html').write_text('<h1>App</h1>')
        with patch.object(serve_ideas, 'MAX_SNAPSHOT_BYTES', 3):
            self.build()
        self.assertIn('exceeds local snapshot limit', self.server.message)

    def test_a_server_closed_during_the_build_leaves_no_preview_running(self):
        (self.server.out / 'app').mkdir(parents=True)
        (self.server.out / 'app/index.html').write_text('<h1>App</h1>')
        previews = []
        start = serve_ideas.start_preview
        with patch.object(serve_ideas, 'start_preview', lambda out: previews.append(start(out)) or previews[0]):
            self.build(lambda: setattr(self.server, 'closed', True))
        self.assertIsNone(self.server.preview)
        self.assertEqual(previews[0].socket.fileno(), -1)
        with patch('serve_ideas.require_selection'), patch('serve_ideas.subprocess.Popen') as execute:
            self.server.run_build()
            execute.assert_not_called()

    def test_a_preview_rejects_malformed_paths(self):
        (self.server.out / 'app').mkdir(parents=True)
        (self.server.out / 'app/index.html').write_text('<h1>App</h1>')
        self.build()
        conn = http.client.HTTPConnection('127.0.0.1', self.server.preview.server_port)
        conn.request('GET', '/%ff')
        self.assertEqual(conn.getresponse().status, 400)
        conn.close()

    def test_command_reports_errors_and_stops_on_interrupt(self):
        argv = ['serve_ideas.py', '--catalog', str(self.root / 'catalog.json'), '--idea', 'idea', '--graph', str(self.root / 'graph.json'), '--brief', str(self.root / 'brief.md'), '--out', str(self.root / 'new')]
        for outcome, code in ((None, 0), (KeyboardInterrupt, 0)):
            stdout = io.StringIO()
            with patch.object(sys, 'argv', argv), patch.object(IdeaServer, 'serve_forever', side_effect=outcome), contextlib.redirect_stdout(stdout):
                self.assertEqual(serve_ideas.main(), code)
            self.assertRegex(stdout.getvalue(), r'^Open: http://127\.0\.0\.1:\d+/[\w-]{22}/\n$')
        argv[4] = 'unknown'
        stderr = io.StringIO()
        with patch.object(sys, 'argv', argv), contextlib.redirect_stderr(stderr):
            self.assertEqual(serve_ideas.main(), 1)
        self.assertIn('Error: Selected draft is missing', stderr.getvalue())

if __name__ == '__main__':
    unittest.main()
