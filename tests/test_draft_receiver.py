"""The local receiver of the private review plugin: a real HTTP server, a paired plugin package and an honest readback."""
import contextlib
import http.client
import io
import json
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import draft_bundle_compiler as compiler
import figma_draft as draft
import local_endpoint
from review_demo import demo


class DraftReceiverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name).resolve()
        cls.enterClassContext(mock.patch.object(draft, 'PRIVATE', cls.root / 'private'))
        cls.enterClassContext(mock.patch.dict('os.environ', {'FIGMA_FLOW_NIGHT_FILE_KEY': 'synthetic-file', 'FIGMA_FLOW_NIGHT_PLUGIN_ID': '123'}))
        cls.manifest = demo.instantiate(cls.root / 'demo')['manifest']
        cls.out = cls.root / 'out'
        cls.prepared = draft.prepare(cls.manifest, cls.out, register=True, night_demo=True, port=49300)
        run = subprocess.run([shutil.which('node'), str(ROOT / 'tests/helpers/run_direction_review.cjs'), str(cls.out)], capture_output=True, text=True, timeout=30)
        if run.returncode:
            raise AssertionError(run.stderr)
        cls.readback = json.loads((cls.out / 'readback.json').read_text())

    def test_the_private_package_is_paired_with_one_capability(self):
        pair = self.root / 'private/draft-pair/capability'
        capability = pair.read_text()
        plugin = self.root / 'private/plugin'
        manifest = json.loads((plugin / 'manifest.json').read_text())
        self.assertRegex(capability, r'\A[0-9a-f]{64}\Z')
        self.assertEqual(stat.S_IMODE(pair.stat().st_mode), 0o600)
        self.assertEqual((self.prepared['manifest'], manifest['id'], manifest['networkAccess']['devAllowedDomains']), (str(plugin / 'manifest.json'), '123', [local_endpoint.origin(49300)]))
        self.assertIn(capability, (plugin / 'ui.html').read_text())
        for path in (self.out / 'plugin').iterdir():
            self.assertNotIn(capability, path.read_text(), 'the shareable package must not carry the private pairing')
        draft.prepare(self.manifest, self.root / 'again', register=True, night_demo=True, port=49300)
        self.assertEqual(pair.read_text(), capability)

    def test_the_server_keeps_only_the_paired_readback_of_this_packet(self):
        started, servers = threading.Event(), []

        class Server(local_endpoint.LoopbackHTTPServer):
            def serve_forever(self, *args):
                servers.append(self)
                started.set()
                super().serve_forever(.01)
        saved = self.root / 'received'
        argv = ['figma_draft.py', 'serve', '--packet', str(self.out / 'packet.json'), '--out', str(saved), '--port', '0', '--pair-dir', str(self.root / 'private/draft-pair')]
        capability = (self.root / 'private/draft-pair/capability').read_text()
        with mock.patch.object(local_endpoint, 'LoopbackHTTPServer', Server), mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            thread = threading.Thread(target=draft.main, daemon=True)
            thread.start()
            self.assertTrue(started.wait(30))
            port = servers[0].server_port

            def send(method='POST', path='/draft-readback', body=self.readback, **headers):
                connection = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                connection.request(method, path, raw, {'Authorization': 'Bearer ' + capability, 'Content-Type': 'application/json', 'Host': local_endpoint.host_header(port), **headers})
                response = connection.getresponse()
                answer = response.read()
                connection.close()
                return response, json.loads(answer) if answer else None
            try:
                response, _none = send('OPTIONS', body=b'')
                self.assertEqual((response.status, response.getheader('Access-Control-Allow-Methods')), (204, 'POST,OPTIONS'))
                for message, options in (
                        ('Exact paired local draft endpoint', {'path': '/other', 'body': {}}), ('Exact paired local draft endpoint', {'Authorization': 'Bearer x', 'body': {}}), ('Exact paired local draft endpoint', {'Host': 'example.com', 'body': {}}),
                        ('Bounded draft JSON', {'body': b''}), ('Exact prepared direction-review packet', {'body': {**self.readback, 'fileKey': 'other-file'}}), ('Exact prepared direction-review packet', {'body': {**self.readback, 'packet_sha256': 'x'}}), ('Expecting', {'body': b'{'})):
                    with self.subTest(message):
                        response, report = send(**options)
                        self.assertEqual((response.status, report['passed']), (409, False))
                        self.assertIn(message, report['errors'][0])
                self.assertEqual(list(saved.iterdir()), [], 'a refused message must leave no file')
                response, report = send()
                latest = json.loads((saved / 'latest.json').read_text())
                self.assertEqual((response.status, report['passed'], latest['passed']), (200, True, True), report['errors'])
                self.assertEqual(json.loads((Path(latest['folder']) / 'readback.json').read_text()), self.readback)
                self.assertEqual(json.loads((Path(latest['folder']) / 'receipt.json').read_text())['passed'], True)
                response, report = send(body={**self.readback, 'nodes': []})
                self.assertEqual((response.status, json.loads((saved / 'latest.json').read_text())['passed']), (409, False))
                verify, first = draft.verify_native_review, threading.Event()

                def slow_for_the_first(*args):
                    if not first.is_set():
                        first.set()
                        time.sleep(.5)
                    return verify(*args)
                with mock.patch.object(draft, 'verify_native_review', slow_for_the_first):
                    earlier = threading.Thread(target=send)
                    earlier.start()
                    self.assertTrue(first.wait(30))
                    send(body={**self.readback, 'nodes': []})
                    earlier.join(30)
                self.assertEqual(Path(json.loads((saved / 'latest.json').read_text())['folder']), max(path for path in saved.iterdir() if path.is_dir()))
            finally:
                servers[0].shutdown()
                thread.join(30)
        self.assertFalse(thread.is_alive())

    def test_the_server_does_not_start_with_an_old_packet_or_a_damaged_pairing(self):
        packet = json.loads((self.out / 'packet.json').read_text())
        old = self.root / 'old.json'
        old.write_text(json.dumps({**packet, 'instance_sha256': '0' * 64}))
        (self.root / 'pair').mkdir()
        (self.root / 'pair/capability').write_text('short')
        for message, path in (('no longer matches the reviewed layout', old), ('Valid local pairing is required', self.out / 'packet.json')):
            errors = io.StringIO()
            argv = ['figma_draft.py', 'serve', '--packet', str(path), '--out', str(self.root / 'none'), '--pair-dir', str(self.root / 'pair')]
            with self.subTest(message), mock.patch.object(sys, 'argv', argv), contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as stop:
                draft.main()
            self.assertEqual((stop.exception.code, message in errors.getvalue()), (2, True), errors.getvalue())
        self.assertFalse((self.root / 'none').exists())

    def test_a_package_for_an_unclear_owner_is_refused(self):
        for message, options in (('cannot use exploratory demo registration', {'register': True, 'night_demo': True, 'selection_path': 'selection.json'}), ('numeric local plugin ID', {'plugin_id': 'my-plugin'}), ('numeric local plugin ID', {})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                draft.prepare(self.manifest, self.root / 'refused', **options)
        with mock.patch.object(compiler, 'review_renderer_hash', return_value='0' * 64), self.assertRaisesRegex(ValueError, 'sources changed during preparation'):
            draft.prepare(self.manifest, self.root / 'refused', plugin_id='123')
        self.assertFalse((self.root / 'refused').exists())

    def test_a_reference_picture_that_is_too_large_or_not_a_png_shows_no_thumbnail(self):
        import base64
        from PIL import Image

        def picture(kind, size=(8, 8)):
            output = io.BytesIO()
            Image.new('RGB', size).save(output, format=kind)
            return base64.b64encode(output.getvalue()).decode()
        review = {'schema': draft.PRODUCTION_SCHEMA, 'assets': {'good.png': picture('PNG'), 'photo.jpg': picture('JPEG'), 'broken.png': 'AAAA'}}
        for desktop, mobile, shown in (('good.png', 'photo.jpg', ['desktop']), ('broken.png', 'good.png', ['mobile']), ('missing.png', 'photo.jpg', [])):
            thumbnails = compiler.review_thumbnails(review, {'references': {'desktop': desktop, 'mobile': mobile}})
            self.assertEqual([viewport for viewport, _data in thumbnails], shown)
        with mock.patch.object(draft, 'MAX_THUMBNAIL_BYTES', 1):
            self.assertEqual(compiler.review_thumbnails(review, {'references': {'desktop': 'good.png'}}), [])
        self.assertEqual(compiler.review_thumbnails({}, {}), [])


if __name__ == '__main__':
    unittest.main()
