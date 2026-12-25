"""An accepted idea opens again on its page. The promotion before it needs the real Codex sandbox."""
import http.client
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'tools'), str(Path(__file__).resolve().parent)]
import e2e_promote_idea
import local_endpoint
import serve_ideas
from serve_ideas import IdeaServer


class AcceptedIdeaTest(unittest.TestCase):
    def test_reopen_accepted_same_draft_only_and_reject_stale(self):
        fixture = e2e_promote_idea.PromoteTests('test_complete_job_runs_fixed_cli_real_tests_and_admission')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        result = fixture.run_promote()
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = fixture.out / 'admission/manifest-001.json'
        before = sorted(str(p.relative_to(fixture.out)) for p in fixture.out.rglob('*'))
        reopened = IdeaServer(fixture.catalog, 'Counter', fixture.draft, fixture.brief, fixture.out, manifest)
        try:
            self.assertEqual(reopened.current_status()['state'], 'succeeded')
            self.assertIsNotNone(reopened.current_status()['preview_url'])
            self.assertFalse(reopened.start_build())
            self.assertEqual(before, sorted(str(p.relative_to(fixture.out)) for p in fixture.out.rglob('*')))
        finally:
            reopened.server_close()
        next_manifest = fixture.out / 'admission/manifest-002.json'
        snapshot = subprocess.run([
            sys.executable, str(Path(__file__).resolve().parents[1] / 'skills/draftmaru/scripts/ssot.py'),
            'snapshot', '--brief', str(fixture.out / 'brief.md'), '--graph', str(fixture.out / 'graph.json'),
            '--bindings', str(fixture.out / 'bindings.json'), '--out', str(next_manifest), '--previous', str(manifest)],
            capture_output=True, text=True)
        self.assertEqual(snapshot.returncode, 0, snapshot.stderr)
        reopened = IdeaServer(fixture.catalog, 'Counter', fixture.draft, fixture.brief, fixture.out, next_manifest)
        reopened.server_close()
        other = fixture.root / 'other.md'
        other.write_text('different brief')
        with self.assertRaises(ValueError):
            IdeaServer(fixture.catalog, 'Counter', fixture.draft, other, fixture.out, manifest)
        (fixture.out / 'app/index.html').write_text('changed')
        with self.assertRaises(ValueError):
            IdeaServer(fixture.catalog, 'Counter', fixture.draft, fixture.brief, fixture.out, manifest)

    def test_reviewed_project_evidence_must_match_its_acceptance(self):
        fixture = e2e_promote_idea.PromoteTests('test_complete_job_runs_fixed_cli_real_tests_and_admission')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        result = fixture.run_promote()
        self.assertEqual(result.returncode, 0, result.stderr)
        out, first = fixture.out, 'admission/manifest-001.json'
        ssot = serve_ideas.check_project.ssot
        hashes = [serve_ideas.digest(path.read_bytes()) for path in (fixture.catalog, fixture.draft, fixture.brief)]

        def verify(manifest=first):
            return serve_ideas.verify_reviewed(out, out / manifest, 'Counter', *hashes)

        def sealed(change):
            def apply(data):
                change(data)
                data['manifest_sha256'] = ssot.digest({key: value for key, value in data.items() if key != 'manifest_sha256'})
            return apply
        self.assertIn('/index.html', verify())
        base = json.loads((out / first).read_text())
        second = 'admission/manifest-002.json'

        def revision(**fields):
            data = {**json.loads(json.dumps(base)), 'revision': 2, 'parent_sha256': base['manifest_sha256'], **fields}
            sealed(lambda _data: None)(data)
            (out / second).write_text(json.dumps(data))
        for message, name, change in (
                ('no matching accepted', 'promotion-status.json', lambda d: d.update(phase='testing')), ('did not pass', 'logs/acceptance.json', lambda d: d['receipts'][0].update(exit_code=1)),
                ('test receipt changed', 'logs/acceptance.json', lambda d: d['receipts'][0].update(receipt_sha256='0' * 64)), ('receipt is incomplete', 'logs/acceptance.json', lambda d: d.update(receipts=[])),
                ('original admission baseline', first, sealed(lambda d: d.update(parent_sha256='0' * 64))), ('does not match acceptance receipt', 'logs/acceptance.json', lambda d: d['artifacts'].update({'graph.json': '0' * 64})),
                ('must be local-only', first, sealed(lambda d: d.update(scope='full'))), ('belongs to another project', first, sealed(lambda d: d['inputs']['brief'].update(path='../other.md'))),
                ('references another project', first, sealed(lambda d: d.update(extra=[{'path': '../../other.md', 'availability': 'missing'}]))),
                ('draft scope', 'graph.json', lambda d: d['nodes'].pop(0)), ('draft links', 'graph.json', lambda d: d.update(edges=[])),
                ('outside the project', 'bindings.json', lambda d: d['evidence'].update(extra=['https://example.com/a'])), ('strict local validation', 'graph.json', lambda d: d['nodes'][0].update(status='unknown')),
                ('stale or unavailable', first, sealed(lambda d: d.pop('dependencies')))):
            with self.subTest(message):
                path = out / name
                before = path.read_bytes()
                data = json.loads(before)
                change(data)
                path.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, message):
                    verify()
                path.write_bytes(before)
        for message, fields in (('lineage is incomplete', {'parent_sha256': '0' * 64}), ('incomplete or ambiguous', {'revision': 3})):
            with self.subTest(message):
                revision(**fields)
                with self.assertRaisesRegex(ValueError, message):
                    verify(second)
        (out / second).unlink()
        with self.assertRaisesRegex(ValueError, 'admission directory'):
            verify('graph.json')
        (out / 'link').symlink_to(out / 'graph.json')
        with self.assertRaisesRegex(ValueError, 'must not contain links'):
            verify()
        (out / 'link').unlink()
        with self.assertRaisesRegex(ValueError, 'not fully pinned'):
            serve_ideas.start_preview(out, {})
        with patch.object(serve_ideas, 'start_preview', side_effect=ValueError('unpinned')), patch.object(local_endpoint.LoopbackHTTPServer, 'server_close', autospec=True, side_effect=local_endpoint.LoopbackHTTPServer.server_close) as close:
            with self.assertRaisesRegex(ValueError, 'unpinned'):
                IdeaServer(fixture.catalog, 'Counter', fixture.draft, fixture.brief, out, out / first)
            close.assert_called_once()

    def test_a_stopped_server_stops_its_build_and_the_generator(self):
        # Only the user's choice of a direction has a stand-in: the server skips it and the build gets a technical intent.
        launch = ("import runpy, sys; sys.path.insert(0, sys.argv[1]); import promote_idea; promote_idea.require_selection = lambda *a, **k: None; "
                  "sys.executable = sys.argv[2]; del sys.argv[:3]; runpy.run_path(sys.argv[0], run_name='__main__')")
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(signal=number.name):
                fixture = e2e_promote_idea.PromoteTests('test_complete_job_runs_fixed_cli_real_tests_and_admission')
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                technical, started = fixture.root / 'python', fixture.root / 'started'
                technical.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@" --intent technical\n')
                technical.chmod(0o755)
                server = subprocess.Popen([sys.executable, '-B', '-c', launch, str(Path(serve_ideas.__file__).parent), str(technical), serve_ideas.__file__,
                                           '--catalog', str(fixture.catalog), '--idea', 'Counter', '--graph', str(fixture.draft), '--brief', str(fixture.brief), '--out', str(fixture.out)],
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(fixture.env, FAKE_WAIT=str(started)))
                self.addCleanup(server.kill)
                host, prefix = re.fullmatch(r'Open: http://([^/]+)(/.+/)\n', server.stdout.readline()).groups()
                connection = http.client.HTTPConnection(host, timeout=20)
                self.addCleanup(connection.close)
                connection.request('GET', prefix)
                token = re.search(r'"token": ?"([^"]+)"', connection.getresponse().read().decode()).group(1)
                connection.request('POST', prefix + 'api/build', headers={'Origin': 'http://' + host, 'X-Build-Token': token})
                self.assertEqual(connection.getresponse().status, 202)
                deadline = time.monotonic() + 20
                while not (started.is_file() and started.read_text()) and time.monotonic() < deadline:
                    time.sleep(.02)
                generator = int(started.read_text())
                self.addCleanup(lambda pid=generator: subprocess.run(['kill', '-9', str(pid)], capture_output=True))
                server.send_signal(number)
                self.assertEqual((server.communicate(timeout=20)[1], server.returncode), ('', 0))
                with self.assertRaises(ProcessLookupError):
                    os.kill(generator, 0)
                status = json.loads((fixture.out / 'promotion-status.json').read_text())
                self.assertEqual((status['phase'], status['error']), ('partial-failed', 'interrupted'))


if __name__ == "__main__":
    unittest.main()
