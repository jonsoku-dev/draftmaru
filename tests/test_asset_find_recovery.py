"""Control recovery with real signed preparation and synthetic Figma results."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import figma_control as control
import figma_workspace as workspace
from metrics_hub_cleanup import register_metrics_hub_cleanup
import schema_ids


class AssetFindRecoveryTests(unittest.TestCase):
    file_key = 'fixturefile'
    page_id = '12:1'
    key = 'find-assets'
    items = [
        {'id': 'lib-button', 'kind': 'component', 'key': 'publishedbutton'},
        {'id': 'lib-controls', 'kind': 'component_set', 'key': 'publishedcontrols', 'library': 'UI Kit'},
    ]
    claim_fields = ('id', 'claim_id', 'session_id', 'file_key', 'page_id', 'revision')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.root = self.directory / 'workspace'
        register_metrics_hub_cleanup(self, self.root)
        self.plan_count = 0
        assigned = self.directory / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(self.root, assigned)
        control.enable(self.root, 49198)

    def prepare(self, *, mode='find', items=None, key=None, page=None, replace=None):
        plan = {'schema': schema_ids.ID['nativeEditPlan'], 'file_key': self.file_key,
                'page_id': page or self.page_id,
                'asset_exchange': {'mode': mode, 'items': self.items if items is None else items}}
        self.plan_count += 1
        path = self.directory / f'plan-{self.plan_count}.json'
        path.write_bytes(workspace.encode(plan))
        prepared = workspace.prepare(self.root, key or self.key, 'Inspect assets', 'native-edit',
                                     ['--plan', str(path)], replace_expected=replace, infer_thread=False)
        return next(row for row in workspace.current(self.root)['tasks'] if row['key'] == prepared['key'])

    def enqueue(self, task, operation):
        return control.enqueue(self.root, task['key'], operation, task['fileKey'], task['pageId'],
                               task['revision'], 60)

    def claim(self, task, *, start=True):
        scope = {'session_id': 'test-session', 'file_key': task['fileKey'], 'page_id': task['pageId'],
                 'runtime': workspace.current(self.root)['runtime']}
        command = control.poll(self.root, scope)['operation']
        claim = {field: command[field] for field in self.claim_fields}
        if start:
            control.note_native_started(self.root, dict(claim, runtime=scope['runtime']))
        return claim

    def timeout_apply(self, task, *, start=True):
        request = self.enqueue(task, 'apply')
        self.claim(task, start=start)
        with patch.object(control.time, 'time', return_value=control.status(self.root, request['id'])['deadline'] + 1):
            self.assertEqual(control.status(self.root, request['id'])['state'], 'uncertain')
        return request['id']

    def readback(self, task):
        digest = task['input_pins']['--plan']
        rows = []
        for index, item in enumerate(self.items, 1):
            node_id = f'20:{index}'
            source = {'kind': item['kind'], 'key': item['key'], 'node_id': node_id,
                      'imported': False, 'library_scope': 'published'}
            rows.append({'id': item['id'], 'status': 'ok', 'stage': 'find',
                         'node_id': node_id, 'sources': [source]})
        return {'schema': schema_ids.ID['assetReadback'], 'mode': 'find',
                'fileKey': task['fileKey'], 'pageId': task['pageId'], 'items': rows, 'plan_sha256': digest,
                'native_edit': {'operation': 'read', 'applied': False, 'plan_sha256': digest}}

    def finish_read(self, task, data, **changes):
        self.enqueue(task, 'read')
        claim = self.claim(task)
        payload = dict(claim, status='ok', readback_json=json.dumps(data))
        control.result(self.root, dict(payload, **changes))
        return control.status(self.root, claim['id'])

    def assert_still_uncertain(self, operation_id, read):
        self.assertIsNone(read.get('reconciles'))
        self.assertIn(operation_id, {row['id'] for row in read['uncertain_operations']})

    def test_complete_observation_reconciles_without_retry_or_rewriting_original(self):
        task = self.prepare()
        original = self.timeout_apply(task)
        receipt = self.root / '.control' / 'receipts' / (original + '.json')
        before = receipt.read_bytes()
        with self.assertRaisesRegex(ValueError, 'uncertain'):
            self.enqueue(task, 'apply')
        read = self.finish_read(task, self.readback(task))
        self.assertEqual(read['reconciles'], [original])
        self.assertEqual(read['recovery_of'], [original])
        self.assertEqual(read['journal']['phase'], 'reconciled')
        self.assertEqual(read['uncertain_operations'], [])
        self.assertEqual(read['active_operations'], [])
        self.assertEqual(receipt.read_bytes(), before)
        self.assertEqual(len(list(receipt.parent.glob('*.json'))), 2)

    def test_partial_error_or_wrong_observation_keeps_uncertainty(self):
        task = self.prepare()
        original = self.timeout_apply(task)
        cases = {
            'missing item': lambda data: data['items'].pop(),
            'wrong id': lambda data: data['items'][1].update(id='other'),
            'wrong kind': lambda data: data['items'][1]['sources'][0].update(kind='component'),
            'wrong key': lambda data: data['items'][1]['sources'][0].update(key='other'),
            'missing source': lambda data: data['items'][1]['sources'].clear(),
            'item error': lambda data: data['items'][1].update(status='error', error='unobservable'),
            'truncated': lambda data: data['items'][1]['sources'][0].update(variants_truncated=True),
            'wrong file': lambda data: data.update(fileKey='otherfile'),
            'wrong page': lambda data: data.update(pageId='12:2'),
            'wrong operation': lambda data: data['native_edit'].update(operation='apply', applied=True),
            'wrong digest': lambda data: data['native_edit'].update(plan_sha256='a' * 64),
        }
        for label, change in cases.items():
            with self.subTest(label=label):
                data = self.readback(task)
                change(data)
                self.assert_still_uncertain(original, self.finish_read(task, data))
        self.assert_still_uncertain(original, self.finish_read(task, self.readback(task), status='error'))
        self.assert_still_uncertain(original, self.finish_read(task, self.readback(task), error='read failed'))
        with self.assertRaisesRegex(ValueError, 'uncertain'):
            self.enqueue(task, 'apply')

    def test_bytes_must_match_the_signed_plan_even_when_readback_hashes_agree(self):
        task = self.prepare()
        original = self.timeout_apply(task)
        bundle = workspace.task_artifacts(self.root, task)
        artifact = bundle / 'native-edit-plan.json'
        workspace.atomic(artifact, artifact.read_bytes() + b'\n')
        self.assert_still_uncertain(original, self.finish_read(task, self.readback(task)))

    def test_other_task_page_and_revision_cannot_reconcile(self):
        task = self.prepare()
        other = self.prepare(key='other')
        page = self.prepare(key='elsewhere', page='12:2')
        original = self.timeout_apply(task)
        for unrelated in (other, page):
            self.assert_still_uncertain(original, self.finish_read(unrelated, self.readback(unrelated)))
        current = self.prepare(replace=task['revision'])
        self.assertNotEqual(current['revision'], task['revision'])
        self.assert_still_uncertain(original, self.finish_read(current, self.readback(current)))

    def test_mixed_find_cannot_reconcile(self):
        task = self.prepare(items=[self.items[0], {'id': 'local', 'name': 'Button'}])
        original = self.timeout_apply(task)
        self.assert_still_uncertain(original, self.finish_read(task, self.readback(task)))

    def test_place_cannot_reconcile_with_asset_read(self):
        task = self.prepare(mode='place', items=[{'id': 'place', 'parent_id': '12:9'}])
        original = self.timeout_apply(task)
        self.assert_still_uncertain(original, self.finish_read(task, self.readback(task)))

    def test_claim_without_native_start_cannot_reconcile(self):
        task = self.prepare()
        original = self.timeout_apply(task, start=False)
        self.assert_still_uncertain(original, self.finish_read(task, self.readback(task)))


if __name__ == '__main__':
    unittest.main()
