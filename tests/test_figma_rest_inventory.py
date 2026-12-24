"""Offline declaration coverage and inert request drafts, not API acceptance."""
import contextlib
import io
import json
from pathlib import Path
import re
import shutil
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_rest_inventory as inventory


class FigmaRESTInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = inventory.load()

    def test_offline_search_and_concrete_parameters(self):
        result = inventory.search(self.catalog, 'file_variables:read', method='GET', limit=0)
        self.assertEqual({row['operation_id'] for row in result['rows']},
                         {'getLocalVariables', 'getPublishedVariables'})
        row = inventory.search(self.catalog, 'getFileNodes')['rows'][0]
        self.assertTrue({'file_key', 'ids'} <= {p['name'] for p in row['parameters']})
        variables = result['rows'][0]
        self.assertTrue(any('Enterprise' in note for note in variables['access_notes']))
        self.assertIsNone(variables['rate_limit_tier'])
        self.assertTrue(variables['docs_urls'])
        self.assertIn(self.catalog['source']['ref'], variables['source_url'])

    def test_templates_cover_required_parameters_and_bodies_without_requests(self):
        with patch('socket.socket', side_effect=AssertionError('Network forbidden')):
            for endpoint in self.catalog['endpoints']:
                draft = inventory.template(self.catalog, endpoint['operation_id'])
                self.assertEqual(draft['method'], endpoint['method'])
                for parameter in endpoint['parameters']:
                    if not parameter.get('required'):
                        continue
                    self.assertIn({'in': parameter['in'], 'name': parameter['name']}, draft['required_parameters'])
                    target = draft['url'] if parameter['in'] in ('path', 'query') else json.dumps(draft['headers'])
                    self.assertIn('<' + parameter['name'] + '>', target)
                self.assertEqual(bool(endpoint['request_body']), 'body' in draft)
                self.assertFalse(re.search(r'\{[^}]+\}', draft['url']))
            nodes = inventory.template(self.catalog, 'getFileNodes')
            self.assertEqual(nodes['url'], 'https://api.figma.com/v1/files/<file_key>/nodes?ids=<ids>')
            comment = inventory.template(self.catalog, 'postComment')
            self.assertIn('message', comment['body'])
            self.assertEqual(comment['headers'], {'Content-Type': 'application/json'})
            self.assertIn('first alternative', comment['warning'])
            with self.assertRaisesRegex(ValueError, 'Unknown operation'):
                inventory.template(self.catalog, 'notAnEndpoint')

    def test_cli_search_and_template_need_only_standard_library(self):
        for args in [('search', 'getFileNodes'), ('template', 'postComment')]:
            result = subprocess.run([sys.executable, '-S', str(ROOT / 'tools/figma_rest_inventory.py'), *args],
                                    capture_output=True, text=True, check=True)
            self.assertIsInstance(json.loads(result.stdout), dict)

    def test_curl_export_encodes_parameters_and_keeps_auth_in_environment(self):
        with patch('socket.socket', side_effect=AssertionError('Network forbidden')):
            draft = inventory.request_export(self.catalog, 'getFileNodes',
                                             {'file_key': 'a/b?x#z'}, {'ids': '1:2,3:4&x=5'}, auth='oauth')
        self.assertEqual(draft['url'], 'https://api.figma.com/v1/files/a%2Fb%3Fx%23z/nodes?ids=1%3A2%2C3%3A4%26x%3D5')
        args = shlex.split(draft['shell_command'])
        self.assertEqual(args[:4], ['curl', '--disable', '--globoff', '--proto'])
        self.assertIn('Authorization: Bearer ${FIGMA_TOKEN:?Set FIGMA_TOKEN}', args)
        self.assertEqual(args[args.index('--request') + 1], 'GET')
        self.assertEqual(args[args.index('--max-redirs') + 1], '0')
        self.assertNotIn('--location', args)
        self.assertEqual(draft['execution'], 'not-executed')
        with self.assertRaisesRegex(ValueError, 'Missing required path'):
            inventory.request_export(self.catalog, 'getFileNodes')
        for segment in ('.', '..'):
            with self.assertRaisesRegex(ValueError, 'dot segment'):
                inventory.request_export(self.catalog, 'getFile', {'file_key': segment})
        with self.assertRaisesRegex(ValueError, 'Missing required query'):
            inventory.request_export(self.catalog, 'getFileNodes', {'file_key': 'abc'})
        with self.assertRaisesRegex(ValueError, 'Undeclared query'):
            inventory.request_export(self.catalog, 'getFile', {'file_key': 'abc'}, {'evil': 'x'})
        with self.assertRaisesRegex(ValueError, 'unique NAME=VALUE'):
            inventory.assignments(['ids=a', 'ids=b'])

    def test_every_endpoint_exports_a_method_and_reviewed_body(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "reviewed ' body.json"
            for row in self.catalog['endpoints']:
                values = {location: {p['name']: 'example' for p in row['parameters']
                                     if p['in'] == location and p.get('required')}
                          for location in ('path', 'query')}
                body_file = None
                if row['request_body']:
                    path.write_text(json.dumps(inventory.template(self.catalog, row['operation_id'])['body']))
                    body_file = path
                oauth = any(self.catalog['security_schemes'][name]['type'] == 'oauth2'
                            for alternative in row['security'] for name in alternative)
                draft = inventory.request_export(self.catalog, row['operation_id'], values['path'],
                                                 values['query'], body_file, auth='oauth' if oauth else 'token')
                args = shlex.split(draft['shell_command'])
                self.assertEqual(args[args.index('--request') + 1], row['method'])
                if body_file:
                    self.assertEqual(args[args.index('--data-binary') + 1], '@' + str(path.resolve()))
                else:
                    self.assertNotIn('--data-binary', args)
            path.write_text('{}')
            draft = inventory.request_export(self.catalog, 'postComment', {'file_key': 'abc'}, body_file=path)
            self.assertIn('X-Figma-Token: ${FIGMA_TOKEN:?Set FIGMA_TOKEN}', shlex.split(draft['shell_command']))
            with self.assertRaisesRegex(ValueError, 'Required request body'):
                inventory.request_export(self.catalog, 'postComment', {'file_key': 'abc'})
            with self.assertRaisesRegex(ValueError, 'does not declare a request body'):
                inventory.request_export(self.catalog, 'getFile', {'file_key': 'abc'}, body_file=path)

    def run_main(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = inventory.main(list(args))
        return code, stdout.getvalue(), stderr.getvalue()

    def test_commands_export_requests_and_refuse_incomplete_input(self):
        code, out, _ = self.run_main('curl', 'getFileNodes', '--path', 'file_key=demo', '--query', 'ids=1:2')
        self.assertEqual((code, json.loads(out)['url']), (0, 'https://api.figma.com/v1/files/demo/nodes?ids=1%3A2'))
        self.assertEqual(json.loads(self.run_main('search', 'getFileNodes', '--method', 'GET', '--limit', '1')[1])['rows'][0]['operation_id'], 'getFileNodes')
        self.assertEqual(json.loads(self.run_main('template', 'postComment')[1])['method'], 'POST')
        for args, message in ((('search', '--limit', '-1'), '--limit must be nonnegative'), (('template', 'nothing'), 'Unknown operation: nothing'), (('curl', 'getFile'), 'Missing required path parameters: file_key'),
                              (('curl', 'getFile', '--path', 'file_key'), 'unique NAME=VALUE')):
            with self.subTest(args=args):
                code, out, err = self.run_main(*args)
                self.assertEqual((code, out), (1, ''))
                self.assertIn(message, err)

    def test_schema_examples_cover_declared_values_and_merged_parts(self):
        self.assertEqual(inventory.example({'example': 'shown', 'const': 1}), 'shown')
        self.assertEqual(inventory.example({'const': 'fixed', 'enum': ['x']}), 'fixed')
        self.assertEqual(inventory.example({'allOf': [{'type': 'object', 'properties': {'a': {'type': 'boolean'}}}, {'properties': {'b': {'type': 'integer', 'minimum': 3}}}]}), {'a': True, 'b': 3})
        self.assertEqual(inventory.example({'allOf': [{'type': 'string'}, {'properties': {}}]}, 'id'), '<id>')
        with self.assertRaisesRegex(ValueError, 'Nonlocal schema reference'):
            inventory.resolve({'$ref': 'other.yaml#/x'}, {})

    def test_unsupported_auth_parameters_and_bodies_need_a_custom_request(self):
        row = {'operation_id': 'op', 'method': 'POST', 'path': '/v1/x', 'parameters': [], 'request_body': None, 'security': [{'token': []}], 'scopes': [], 'access_notes': [], 'docs_urls': [], 'source_url': ''}
        header = {'in': 'header', 'name': 'X-Trace', 'required': True}
        form = {'content': {'multipart/form-data': {}}, 'required': True}

        def export(auth='token', body_file=None, **fields):
            catalog = {**self.catalog, 'endpoints': [{**row, **fields}], 'security_schemes': {'token': {'type': 'apiKey'}, 'oauth': {'type': 'oauth2'}}}
            return inventory.request_export(catalog, 'op', auth=auth, body_file=body_file)
        self.assertIn('X-Figma-Token: ', export()['shell_command'])
        catalog = {**self.catalog, 'endpoints': [{**row, 'parameters': [header]}]}
        self.assertEqual(inventory.template(catalog, 'op')['headers'], {'X-Trace': '<X-Trace>'})
        for message, options in (('header/cookie parameters', {'parameters': [header]}), ('use --auth oauth', {'security': [{'oauth': []}]}), ('does not declare OAuth', {'auth': 'oauth'}),
                                 ('Unknown auth mode', {'auth': 'basic'}), ('Only JSON body', {'request_body': form, 'body_file': 'body.txt'})):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                export(**options)


if __name__ == '__main__':
    unittest.main()
