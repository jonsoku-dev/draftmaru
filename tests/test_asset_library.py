import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from email.message import Message
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from tools import asset_library


FILE = 'TestLibraryFile20261130'
PUBLISHED = 'a' * 40
SET = 'b' * 40
FALLBACK = 'c' * 40
NODE = '1:2'
TOKEN = 'fake-figma-credential'
SIGNED_URL = 'https://s3-alpha-sig.figma.com/img/render?signature=private-test-value'
COMPONENTS = f'https://api.figma.com/v1/files/{FILE}/components'
SETS = f'https://api.figma.com/v1/files/{FILE}/component_sets'
NODES = f'https://api.figma.com/v1/files/{FILE}/nodes?ids=1%3A2&depth=1'
RENDER = f'https://api.figma.com/v1/images/{FILE}?ids=1%3A2&format=svg'


def published(field, key, name, node=NODE, file_key=FILE):
    return {'status': 200, 'error': False, 'meta': {field: [{
        'key': key, 'name': name, 'node_id': node, 'file_key': file_key, 'thumbnail_url': SIGNED_URL,
    }]}}


def denied(url, status=403):
    return HTTPError(url, status, SIGNED_URL, Message(), io.BytesIO(TOKEN.encode()))


class Response(io.BytesIO):
    status = 200

    def info(self):
        return self.headers


class AssetLibraryTests(unittest.TestCase):
    def cli(self, args, routes, token=TOKEN):
        calls = []

        def open_request(request, *, timeout):
            self.assertEqual(request.get_method(), 'GET')
            self.assertEqual(timeout, asset_library.TIMEOUT_SECONDS)
            url = request.full_url
            calls.append((url, dict(request.header_items())))
            value = routes[url]
            if isinstance(value, Exception):
                raise value
            return Response(value if isinstance(value, bytes) else json.dumps(value).encode())

        output, errors = io.StringIO(), io.StringIO()
        with patch.object(asset_library, 'build_opener', return_value=Mock(open=open_request)) as build_opener, \
                patch.dict(os.environ, {'FIGMA_TOKEN': token}, clear=True), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = asset_library.main(args)
        if build_opener.called:
            for call in build_opener.call_args_list:
                handlers = call.args
                self.assertTrue(
                    any(isinstance(h, asset_library.NoRedirect) for h in handlers),
                    f'build_opener must include NoRedirect: {handlers}',
                )
                self.assertTrue(
                    any(isinstance(h, asset_library.ProxyHandler) and h.proxies == {} for h in handlers),
                    f'build_opener must include empty ProxyHandler({{}}): {handlers}',
                )
        for stream in (output, errors):
            self.assertNotIn(TOKEN, stream.getvalue())
            self.assertNotIn(SIGNED_URL, stream.getvalue())
        self.assertEqual(errors.getvalue(), '')
        return code, json.loads(output.getvalue()), calls

    def test_file_link_matches_published_component_and_distinguishes_ids(self):
        code, result, calls = self.cli(['resolve', f'https://www.figma.com/design/{FILE}/Library?node-id=1-2'], {
            COMPONENTS: published('components', PUBLISHED, 'Control'),
            SETS: published('component_sets', SET, 'Control', '1:3'),
        })
        self.assertEqual(code, 0)
        self.assertEqual(result['assets'], [{
            'kind': 'component', 'key': PUBLISHED, 'file_key': FILE, 'node_id': NODE, 'name': 'Control',
        }])
        self.assertEqual(calls, [(url, {'Accept': 'application/json', 'X-figma-token': TOKEN})
                                 for url in (COMPONENTS, SETS)])

    def test_filters_library_kind_name_and_key_before_returning_component_set(self):
        args = ['resolve', 'UnusedFile', FILE, '--library', FILE, '--kind', 'component-set',
                '--name', 'Control', '--key', SET, '--auth', 'oauth']
        routes = {SETS: published('component_sets', SET, 'Control')}
        code, result, calls = self.cli(args, routes)
        self.assertEqual(code, 0)
        self.assertEqual(result['assets'][0]['kind'], 'component_set')
        self.assertEqual(result['assets'][0]['key'], SET)
        self.assertEqual(result['stages'], [{'source_index': 1, 'kind': 'component_set', 'status': 200, 'reason': 'ok'}])
        self.assertEqual(calls, [(SETS, {'Accept': 'application/json', 'Authorization': f'Bearer {TOKEN}'})])
        for option, wrong in (('--name', 'control'), ('--key', PUBLISHED)):
            other = args.copy()
            other[other.index(option) + 1] = wrong
            code, result, _ = self.cli(other, routes)
            self.assertEqual(code, 1)
            self.assertEqual(result['state'], 'no_matches')

    def test_unauthorized_lookup_returns_only_explicit_unverified_fallback(self):
        for token, routes, expected in [
            (TOKEN, {COMPONENTS: denied(COMPONENTS, 401)}, {'status': 401, 'reason': 'unauthorized'}),
            ('', {}, {'status': None, 'reason': 'missing_credential'}),
        ]:
            with self.subTest(expected=expected):
                code, result, calls = self.cli(['resolve', FILE, '--kind', 'component',
                                                '--fallback-key', FALLBACK], routes, token)
                self.assertEqual(code, 1)
                self.assertEqual(result['assets'], [])
                self.assertEqual(result['stages'], [{'source_index': 0, 'kind': 'component', **expected}])
                self.assertEqual(result['fallback'], {'key': FALLBACK, 'kind': 'component', 'verified': False})
                self.assertEqual(len(calls), bool(token))

    def test_fallback_never_replaces_matches_or_overrides_verified_no_match(self):
        args = ['resolve', FILE, '--kind', 'component', '--fallback-key', FALLBACK]
        routes = {COMPONENTS: published('components', PUBLISHED, 'Control')}
        for filters, expected in [([], 'ok'), (['--name', 'Different'], 'no_matches')]:
            _, result, _ = self.cli(args + filters, routes)
            self.assertEqual(result['state'], expected)
            self.assertNotIn('fallback', result)

    def test_malformed_library_response_cannot_promote_fallback(self):
        for payload in (b'not JSON', {'meta': []}, published('components', FILE, 'Control'),
                        published('components', PUBLISHED, 'Control', file_key='OtherFile')):
            with self.subTest(payload=payload):
                code, result, _ = self.cli(['resolve', FILE, '--kind', 'component', '--fallback-key', FALLBACK],
                                           {COMPONENTS: payload})
                self.assertEqual(code, 1)
                self.assertEqual(result['stages'][0]['reason'], 'invalid_response')
                self.assertEqual(result['assets'], [])
                self.assertNotIn('fallback', result)

    def test_invalid_inputs_never_call_network(self):
        for args in [
            ['resolve', SIGNED_URL],
            ['resolve', f'https://www.figma.com@untrusted.example/design/{FILE}'],
            ['resolve', f'https://www.figma.com/design/{FILE}?node-id=1-2&node-id=1-3'],
            ['resolve', f'https://www.figma.com/design/{FILE}?node-id=1-2', '--node-id', '1:3'],
            ['resolve', FILE, '--fallback-key', FILE],
            ['resolve', FILE, '--fallback-key', '1-2'],
            ['resolve', FILE, '--key', PUBLISHED, '--fallback-key', FALLBACK],
            ['resolve', FILE, '--library', 'OtherFile'],
            ['diagnose', FILE],
            ['diagnose', FILE, '--auth', TOKEN],
        ]:
            with self.subTest(args=args):
                code, result, calls = self.cli(args, {})
                self.assertEqual(code, 2)
                self.assertEqual(result['error']['status'], None)
                self.assertEqual(calls, [])

    def test_each_malformed_source_or_selection_names_its_reason(self):
        link = f'https://www.figma.com/design/{FILE}'
        for args, reason in [
            (['resolve', link + '/' + 'x' * 5000], 'invalid_source'),
            (['resolve', link + '\x7f'], 'invalid_source'),
            (['resolve', 'https://[broken'], 'invalid_source'),
            (['resolve', link + '?node-id=not-a-node'], 'invalid_node_id'),
            (['diagnose', FILE, '--node-id', 'I1:2' + ';3:4' * 50], 'invalid_node_id'),
            (['resolve', *(f'Library{number}' for number in range(9))], 'too_many_libraries'),
            (['resolve', FILE, link], 'duplicate_library'),
            (['diagnose', link + '?node-id=1-2', '--node-id', '1:3'], 'conflicting_node_ids'),
        ]:
            with self.subTest(args=args):
                code, result, calls = self.cli(args, {})
                self.assertEqual((code, result), (2, {'error': {'status': None, 'reason': reason}}))
                self.assertEqual(calls, [])

    def test_a_layer_in_a_deeply_nested_instance_can_be_diagnosed(self):
        code, result, calls = self.cli(['diagnose', FILE, '--node-id', 'I1:2;3:4;5:6;7:8;9:10'], {}, token='')
        self.assertEqual((code, calls), (1, []))
        self.assertIn('missing_credential', {row['reason'] for row in result['stages'].values()})

    def test_a_credential_that_would_break_the_header_never_reaches_the_network(self):
        code, result, calls = self.cli(['resolve', FILE, '--kind', 'component'], {}, token='line\nbreak')
        self.assertEqual((code, calls), (1, []))
        self.assertEqual(result['stages'][0]['reason'], 'invalid_credential')

    def test_each_api_failure_is_reported_with_its_status(self):
        asset = published('components', PUBLISHED, 'Control')
        for response, status, reason in [
            (denied(COMPONENTS, 302), 302, 'redirect_blocked'),
            (denied(COMPONENTS, 400), 400, 'request_rejected'),
            (denied(COMPONENTS, 418), 418, 'http_error'),
            (denied(COMPONENTS, 700), None, 'invalid_response'),
            (URLError('offline'), None, 'transport_error'),
            (TimeoutError(), None, 'transport_error'),
            ([asset], 200, 'invalid_response'),
            ({'status': 429, 'err': 'slow down'}, 429, 'rate_limited'),
            ({'status': 'broken', 'error': True}, 200, 'invalid_response'),
            ({'meta': {'components': ['not a row']}}, 200, 'invalid_response'),
        ]:
            with self.subTest(status=status, reason=reason, response=response):
                code, result, _ = self.cli(['resolve', FILE, '--kind', 'component'], {COMPONENTS: response})
                self.assertEqual((code, result['state'], result['assets']), (1, 'incomplete', []))
                self.assertEqual(result['stages'], [{'source_index': 0, 'kind': 'component', 'status': status,
                                                     'reason': reason}])

    def test_a_success_status_other_than_200_is_not_a_result(self):
        with patch.object(Response, 'status', 204):
            _, result, _ = self.cli(['resolve', FILE, '--kind', 'component'], {COMPONENTS: b''})
        self.assertEqual(result['stages'][0]['reason'], 'invalid_response')

    def test_diagnosis_reports_a_response_that_does_not_describe_the_node(self):
        good_nodes = {'nodes': {NODE: {'document': {'id': NODE}}}}
        good_image = {'images': {NODE: SIGNED_URL}}
        for nodes, images, node_reason, render_reason, download_reason in [
            ({'nodes': {}}, good_image, 'invalid_response', 'ok', 'ok'),
            ({'nodes': {NODE: None}}, good_image, 'node_missing', 'ok', 'ok'),
            ({'nodes': {NODE: {'document': {'id': '9:9'}}}}, good_image, 'invalid_response', 'ok', 'ok'),
            ({'nodes': {NODE: []}}, good_image, 'invalid_response', 'ok', 'ok'),
            (good_nodes, {'images': []}, 'ok', 'invalid_response', 'skipped'),
            (good_nodes, {'images': {NODE: None}}, 'ok', 'render_unavailable', 'skipped'),
            (good_nodes, {'images': {NODE: ''}}, 'ok', 'invalid_response', 'skipped'),
            (good_nodes, {'images': {NODE: 'https://[broken'}}, 'ok', 'ok', 'download_url_blocked'),
            (good_nodes, {'images': {NODE: SIGNED_URL + ' '}}, 'ok', 'ok', 'download_url_blocked'),
        ]:
            with self.subTest(nodes=nodes, images=images):
                code, result, _ = self.cli(['diagnose', FILE, '--node-id', NODE],
                                           {NODES: nodes, RENDER: images, SIGNED_URL: b'<svg/>'})
                self.assertEqual(code, 1)
                self.assertEqual({stage: row['reason'] for stage, row in result['stages'].items()},
                                 {'nodes': node_reason, 'render_url': render_reason, 'download': download_reason})

    def test_command_runs_as_a_script_and_requires_a_node_for_diagnosis(self):
        script = Path(__file__).resolve().parents[1] / 'tools/asset_library.py'
        completed = subprocess.run([sys.executable, '-B', str(script), 'diagnose', FILE],
                                   capture_output=True, text=True, timeout=30)
        self.assertEqual((completed.returncode, json.loads(completed.stdout)),
                         (2, {'error': {'status': None, 'reason': 'invalid_node_id'}}))

    def test_diagnostic_http_403_is_reported_at_the_failing_stage(self):
        success = {'status': 200, 'reason': 'ok'}
        forbidden = {'status': 403, 'reason': 'forbidden'}
        skipped = {'status': None, 'reason': 'skipped'}
        for url, stages in [
            (NODES, {'nodes': forbidden, 'render_url': success, 'download': success}),
            (RENDER, {'nodes': success, 'render_url': forbidden, 'download': skipped}),
            (SIGNED_URL, {'nodes': success, 'render_url': success, 'download': forbidden}),
        ]:
            with self.subTest(failed_stage=url):
                routes = {NODES: {'nodes': {NODE: {'document': {'id': NODE}}}},
                          RENDER: {'images': {NODE: SIGNED_URL}}, SIGNED_URL: b'<svg/>'}
                routes[url] = denied(url)
                code, result, calls = self.cli(['diagnose', FILE, '--node-id', NODE], routes)
                self.assertEqual(code, 1)
                self.assertEqual(result, {'stages': stages})
                expected = [(request, {'Accept': 'application/json', 'X-figma-token': TOKEN})
                            for request in (NODES, RENDER)]
                if url != RENDER:
                    expected.append((SIGNED_URL, {'Accept': 'image/svg+xml'}))
                self.assertEqual(calls, expected)

    def test_rendered_url_is_allowlisted_and_download_size_is_bounded(self):
        for url in ('https://s3-alpha-sig.figma.com.bad.example/render',
                    'https://s3-alpha-sig.figma.com@bad.example/render',
                    'http://s3-alpha-sig.figma.com/render', 'https://s3-alpha-sig.figma.com:8443/render',
                    'https://api.figma.com/v1/me', 'https://127.0.0.1/render'):
            with self.subTest(url=url):
                _, result, calls = self.cli(['diagnose', FILE, '--node-id', NODE], {
                    NODES: {'nodes': {NODE: None}}, RENDER: {'images': {NODE: url}},
                })
                self.assertEqual(result['stages']['download'], {'status': None, 'reason': 'download_url_blocked'})
                self.assertEqual([request for request, _ in calls], [NODES, RENDER])
        with patch.object(asset_library, 'MAX_RESPONSE_BYTES', 200):
            _, result, _ = self.cli(['diagnose', FILE, '--node-id', NODE], {
                NODES: {'nodes': {NODE: None}}, RENDER: {'images': {NODE: SIGNED_URL}}, SIGNED_URL: b'x' * 201,
            })
        self.assertEqual(result['stages']['download'], {'status': 200, 'reason': 'response_too_large'})

    def test_diagnostic_requires_svg_bytes_after_a_successful_download(self):
        routes = {NODES: {'nodes': {NODE: {'document': {'id': NODE}}}}, RENDER: {'images': {NODE: SIGNED_URL}}}
        args = ['diagnose', f'https://figma.com/file/{FILE}/Library?node-id=1%3A2']
        for content, reason in ((b'<?xml version="1.0"?>\n<svg/>', 'ok'), (b'<html/>', 'unexpected_download'),
                                (b'', 'empty_download')):
            with self.subTest(reason=reason):
                code, result, _ = self.cli(args, {**routes, SIGNED_URL: content})
                self.assertEqual(result['stages']['download'], {'status': 200, 'reason': reason})
                self.assertEqual(code, int(reason != 'ok'))

    def test_real_redirect_handler_does_not_follow_api_or_download_redirects(self):
        def redirect(connection, request, **_kwargs):
            seen.append(request.full_url)
            response = Response()
            response.status = response.code = 302
            response.msg = 'untrusted redirect'
            response.headers = Message()
            response.headers['Location'] = 'https://untrusted.example/elsewhere'
            return response

        for url, headers in [(COMPONENTS, {'X-Figma-Token': TOKEN}), (SIGNED_URL, {'Accept': 'image/svg+xml'})]:
            with self.subTest(url=url):
                seen = []
                opener = asset_library.build_opener(asset_library.ProxyHandler({}), asset_library.NoRedirect())
                with patch('urllib.request.HTTPSHandler.do_open', side_effect=redirect), \
                        self.assertRaises(asset_library.Failure) as error:
                    asset_library.fetch(opener, url, headers)
                self.assertEqual(seen, [url])
                self.assertEqual(error.exception.report, {'status': 302, 'reason': 'redirect_blocked'})


if __name__ == '__main__':
    unittest.main()
