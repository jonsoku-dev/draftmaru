"""Private journal design context: bounded projection, secret scrubbing, and strict re-reads."""
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))

from metrics import journal, local_context
from metrics.registry import load_schema
from metrics.secrets import scrub_secrets
from metrics.types import MetricSample

CONTROL_TOKEN = 'c0ffee' * 10 + 'beef'
DESTINATION_SECRET = 'dest-resolved-Credential-77'
ENV_SECRET = 'env-only-Credential-4242'
SENSITIVE = {
    # Each value must never reach the journal bytes.
    'control token': CONTROL_TOKEN,
    'resolved destination secret': DESTINATION_SECRET,
    'credential-named env value': ENV_SECRET,
    'bearer header': 'bearerVALUE123456',
    'basic header': 'dXNlcjpwYXNzMTIz',
    'standalone bearer': 'standalone987654321',
    'password assignment': 'hunter2hunter2',
    'json api key': 'apikeyVALUE5566',
    'camel token': 'camelTokenValue9876',
    'slack webhook path': 'T00000000/B00000000/XXXXXXXXXXXXXXXXXXXXXXXX',
    'slack bot token': 'xoxb-123456789012-abcdefghijkl',
    'github token': 'ghp_' + 'A1b2C3d4' * 5,
    'figma token': 'figd_' + 'Q9w8E7r6' * 4,
    'anthropic key': 'sk-ant-api03-' + 'k' * 30,
    'aws key': 'AKIAIOSFODNN7EXAMPLE',
    'jwt': 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.c2lnbmF0dXJlLXZhbHVl',
    'signed url signature': 'AmzSignatureValue',
    'signed url credential': 'AKIDCREDENTIALVALUE',
    'private key body': 'MIIEvQIBADANBgkqhkiG9w0BAQEFAASC',
    'selection link': 'https://www.figma.com/design/',
    'image payload': 'iVBORw0KGgoAAAANSUhEUg',
    'plugin payload': 'scene-fingerprint-private',
}
DESIGN_TEXT = [
    'Welcome back, Mina',
    'Design token: color.primary.500',
    'Basic membership',
    'Author: Jane Doe',
    'Password',
    '로그인하고 계속하기',
    'Bearer tokens explained',
]


def readback():
    return {
        'nodes': [
            {'id': '10:1', 'name': 'Sign in', 'type': 'FRAME', 'x': 0, 'y': 0, 'width': 390, 'height': 844,
             'iconImageBytes': SENSITIVE['image payload'], 'hyperlink': {'url': 'https://example.com/?token=abc'}},
            {'id': 'I10:2;20:3', 'name': 'Hero copy', 'type': 'TEXT', 'x': 24.5, 'y': -12, 'width': 342, 'height': 64,
             'characters': '\n'.join(DESIGN_TEXT)},
            {'id': '10:4', 'name': f'Note {CONTROL_TOKEN}', 'type': 'TEXT', 'characters': (
                f'Authorization: Bearer {SENSITIVE["bearer header"]}\n'
                f'authorization: Basic {SENSITIVE["basic header"]}\n'
                f'use Bearer {SENSITIVE["standalone bearer"]} then\n'
                f'password={SENSITIVE["password assignment"]}\n'
                f'"api_key": "{SENSITIVE["json api key"]}"\n'
                f'apiToken: {SENSITIVE["camel token"]}\n'
                f'https://hooks.slack.com/services/{SENSITIVE["slack webhook path"]}\n'
                f'{SENSITIVE["slack bot token"]} {SENSITIVE["github token"]} {SENSITIVE["figma token"]}\n'
                f'{SENSITIVE["anthropic key"]} {SENSITIVE["aws key"]} {SENSITIVE["jwt"]}\n'
                f'https://bucket.s3.amazonaws.com/a.png?X-Amz-Signature={SENSITIVE["signed url signature"]}'
                f'&X-Amz-Credential={SENSITIVE["signed url credential"]}\n'
                f'-----BEGIN PRIVATE KEY-----\n{SENSITIVE["private key body"]}\n-----END PRIVATE KEY-----\n'
                f'relay {DESTINATION_SECRET} env {ENV_SECRET}'
            )},
            {'id': 'not-a-node-id', 'name': 'dropped'},
        ],
        'selection': {
            'fileKey': 'AbCdEf123', 'page': {'id': '0:1', 'name': 'Checkout'},
            'nodes': [{'id': 'I10:2;20:3', 'name': 'Hero copy', 'type': 'TEXT', 'x': 24.5, 'y': -12,
                       'width': 342, 'height': 64, 'textExcerpt': 'Welcome back, Mina'}],
            'link': SENSITIVE['selection link'] + 'AbCdEf123?node-id=10-2',
        },
        'web_design': {'screens': [
            {'screen_id': 'WEB-CHECKOUT', 'frame_id': '30:1', 'status': 'current',
             'viewport': {'width': 1440, 'height': 900}, 'scene_fingerprint': SENSITIVE['plugin payload']},
            {'viewport': {'width': 375, 'height': 812}},
        ]},
        'arbitrary': {'payload': SENSITIVE['plugin payload']},
    }


def operation(name='figma_flow_operations_total'):
    labels = {'task_kind': 'discover', 'operation': 'selection-info', 'state': 'ok'}
    if name != 'figma_flow_operations_total':
        labels = {'passed': 'true', 'strict': 'false'}
    return MetricSample(name=name, kind='counter', value=1, labels=labels,
                        source='operations' if name == 'figma_flow_operations_total' else 'quality')


def context(data=None, **overrides):
    return {'file_key': 'AbCdEf123', 'page_id': '0:1', 'readback': readback() if data is None else data,
            'secrets': (CONTROL_TOKEN, DESTINATION_SECRET), **overrides}


@unittest.skipUnless(os.name == 'posix', 'Private workspaces require POSIX')
class LocalContextJournalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name) / 'workspace'
        self.workspace.mkdir(mode=0o700)
        self.active = self.workspace / 'metrics-local' / 'events.jsonl'
        environment = patch.dict(os.environ, {'FIGMA_FLOW_RELAY_TOKEN': ENV_SECRET})
        environment.start()
        self.addCleanup(environment.stop)
        self.sink = journal.LocalJournalSink(self.workspace, load_schema(), '1.3.0')

    def event(self, sample, *, context=None):
        return self.sink.event(sample, context=local_context.project(context))

    def write(self, *rows):
        self.assertTrue(self.sink.send(list(rows)).ok)

    def rows(self):
        return list(journal.iter_local_events(self.workspace))

    def test_accepted_readback_keeps_design_content_and_never_stores_secrets(self):
        self.write(self.event(operation(), context=context()))
        raw = self.active.read_text()
        for label, value in SENSITIVE.items():
            self.assertNotIn(value, raw, label)
        stored = self.rows()[0]['context']
        self.assertEqual((stored['file_key'], stored['page_id'], stored['page_name']), ('AbCdEf123', '0:1', 'Checkout'))
        self.assertEqual([node['id'] for node in stored['nodes']], ['10:1', 'I10:2;20:3', '10:4'])
        self.assertEqual(stored['nodes'][0], {'id': '10:1', 'name': 'Sign in', 'type': 'FRAME',
                                              'x': 0, 'y': 0, 'width': 390, 'height': 844})
        self.assertEqual(stored['nodes'][1]['characters'].split('\n'), DESIGN_TEXT)
        self.assertEqual(stored['nodes'][1]['x'], 24.5)
        self.assertEqual(stored['selection'], [{'id': 'I10:2;20:3', 'name': 'Hero copy', 'type': 'TEXT', 'x': 24.5,
                                                'y': -12, 'width': 342, 'height': 64,
                                                'textExcerpt': 'Welcome back, Mina'}])
        self.assertEqual(stored['screens'], [
            {'screen_id': 'WEB-CHECKOUT', 'frame_id': '30:1', 'status': 'current',
             'viewport': {'width': 1440, 'height': 900}},
            {'viewport': {'width': 375, 'height': 812}},
        ])
        scrubbed = stored['nodes'][2]['characters']
        for kept in ('Authorization: Bearer [redacted]', 'authorization: Basic [redacted]', 'password=[redacted]',
                     'hooks.slack.com/services/[redacted]', 'a.png?[redacted]', '[redacted private key]'):
            self.assertIn(kept, scrubbed)
        self.assertNotIn('truncated', stored)

    def test_scope_without_accepted_readback_or_on_other_metrics(self):
        self.write(self.event(operation(), context=context(readback=None)))
        self.assertEqual(self.rows()[0]['context'], {'file_key': 'AbCdEf123', 'page_id': '0:1'})
        self.assertNotIn('context', self.event(operation('figma_flow_quality_checks_total'), context=context()))
        self.assertNotIn('context', self.event(operation(), context=context(file_key='https://x/?token=1')))
        self.assertNotIn('context', self.event(operation(), context=context(page_id='page')))
        self.assertNotIn('context', self.event(operation()))
        mismatched = readback()
        mismatched['selection']['page']['id'] = '0:2'
        self.assertNotIn('selection', self.event(operation(), context=context(mismatched))['context'])
        mismatched['fileKey'] = 'DifferentFigFile'
        self.assertEqual(self.event(operation(), context=context(mismatched))['context'],
                         {'file_key': 'AbCdEf123', 'page_id': '0:1'})

    def test_readback_width_text_and_byte_limits(self):
        wide = {'nodes': [{'id': f'1:{index}', 'name': 'n', 'characters': 'x'} for index in range(local_context.MAX_NODES + 5)]}
        stored = local_context.project(context(wide))
        self.assertEqual(len(stored['nodes']), local_context.MAX_NODES)
        self.assertTrue(stored['truncated'])
        long_text = {'nodes': [{'id': '1:1', 'name': 'N' * 500, 'characters': 'T' * 5000}]}
        node = local_context.project(context(long_text))['nodes'][0]
        self.assertEqual((len(node['name']), len(node['characters'])),
                         (local_context.MAX_NAME_CHARS, local_context.MAX_TEXT_CHARS))
        heavy = {'nodes': [{'id': f'1:{index}', 'characters': '한' * 2000} for index in range(200)]}
        capped = local_context.project(context(heavy))
        size = len(json.dumps(capped, ensure_ascii=True))
        self.assertLessEqual(size, local_context.MAX_CONTEXT_BYTES)
        self.assertGreater(size, local_context.MAX_CONTEXT_BYTES - 12100)  # One escaped node is ~12 KB.
        self.assertTrue(capped['truncated'])
        self.write(self.event(operation(), context=context(heavy)))
        self.assertEqual(self.rows()[0]['context'], capped)
        huge = {'nodes': [{'id': '1:1', 'characters': 'x' * (local_context.MAX_SOURCE_TEXT_CHARS + 1)}]}
        self.assertEqual(local_context.project(context(huge))['nodes'], [{'id': '1:1'}])

    def test_legacy_and_tampered_rows_keep_metrics_but_not_invalid_context(self):
        legacy = self.event(operation())
        good = self.event(operation(), context=context())
        tampered = [
            {**good['context'], 'link': 'https://www.figma.com/design/x'},
            {**good['context'], 'nodes': [{'id': '1:1', 'characters': 'password=hunter2hunter2'}]},
            {**good['context'], 'nodes': [{'id': '1:1', 'characters': 'x' * (local_context.MAX_TEXT_CHARS + 1)}]},
            {**good['context'], 'nodes': [{'id': '1:1', 'blob': 'iVBORw0KGgo'}]},
            {**good['context'], 'nodes': []},
            {**good['context'], 'truncated': False},
            {**good['context'], 'file_key': '../etc'},
            'not-a-context',
        ]
        self.write(legacy, good, *({**good, 'context': value} for value in tampered))
        rows = self.rows()
        self.assertEqual(len(rows), 2 + len(tampered))
        self.assertNotIn('context', rows[0])
        self.assertEqual(rows[1]['context'], good['context'])
        self.assertTrue(all('context' not in row for row in rows[2:]))
        quality = self.event(operation('figma_flow_quality_checks_total'))
        self.write({**quality, 'context': good['context']})
        self.assertNotIn('context', self.rows()[-1])

    def test_byte_cap_holds_at_every_boundary_and_a_full_flush_fits(self):
        for length in range(1, 400, 7):
            data = {'nodes': [{'id': f'1:{index}', 'name': 'é' * (length % 50), 'characters': 'T' * length}
                              for index in range(80)],
                    'web_design': {'screens': [{'screen_id': f'WEB-{index}', 'viewport': {'width': 1, 'height': 2}}
                                               for index in range(length % 30)]}}
            projected = local_context.project(context(data))
            self.assertIn('nodes', projected)
            self.assertLessEqual(len(json.dumps(projected, ensure_ascii=True)), local_context.MAX_CONTEXT_BYTES)
            self.assertEqual(local_context.validate(projected), projected)
        heavy = {'nodes': [{'id': f'1:{index}', 'characters': 'T' * 2000} for index in range(200)]}
        row = self.event(operation(), context=context(heavy))
        self.assertLess(50 * (len(json.dumps(row, ensure_ascii=True)) + 1), journal.MAX_BYTES)

    def test_scrubber_failure_drops_text_instead_of_storing_it(self):
        with patch.object(local_context, 'scrub_secrets', side_effect=RuntimeError('boom')):
            self.assertIsNone(local_context.project(context()))

        def flaky(text, known=()):
            if text.startswith('Authorization'):
                raise RuntimeError('boom')
            return scrub_secrets(text, known)

        with patch.object(local_context, 'scrub_secrets', side_effect=flaky):
            stored = local_context.project(context())
        self.assertNotIn('characters', stored['nodes'][2])
        self.assertTrue(stored['truncated'])

    def test_private_owner_file_rules_still_apply(self):
        self.write(self.event(operation(), context=context()))
        self.active.chmod(0o640)
        with self.assertRaises(ValueError):
            self.rows()

    def test_scrubbing_is_idempotent_and_preserves_design_prose(self):
        structured = '{"password":"fixture-credential","caption":"Continue booking"}'
        clean = scrub_secrets(structured)
        self.assertEqual(json.loads(clean), {'password': '[redacted]', 'caption': 'Continue booking'})
        self.assertEqual(scrub_secrets(clean), clean)
        for text, value in (('비밀번호: 4321', '4321'), ('pwd=abc12', 'abc12'),
                            ('example.test/?key=from-url', 'from-url'),
                            ('https://example.test/?next=x%26token%3Dnested-key', 'nested-key')):
            self.assertNotIn(value, scrub_secrets(text))
        self.assertEqual(scrub_secrets('Local test code abc12', ('abc12',)), 'Local test code [redacted]')
        for text in DESIGN_TEXT + ['Secret: Santa', 'token: 12', 'https://example.com/docs?page=2#intro']:
            self.assertEqual(scrub_secrets(text), text)
        sample = readback()['nodes'][2]['characters']
        once = scrub_secrets(sample, (CONTROL_TOKEN,))
        self.assertEqual(scrub_secrets(once), once)


if __name__ == '__main__':
    unittest.main()
