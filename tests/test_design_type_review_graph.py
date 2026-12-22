"""The typography review graph is bound to one named file and page, or not written at all."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import design_type_review_graph as review

OBSERVED = ('observed', 'observed-in-observation-graph')


class BuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inventory = review.build_priority(include_public_overlays=True)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        patch = mock.patch.object(review, 'build_priority', side_effect=lambda **_: self.inventory)
        self.build = patch.start()
        self.addCleanup(patch.stop)

    def template(self, change=lambda data: None):
        data = json.loads(review.TEMPLATE.read_text(encoding='utf-8'))
        change(data)
        path = self.folder / 'template.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        return path

    def test_members_become_nodes_with_their_audit_row(self):
        plain = json.loads(review.TEMPLATE.read_text(encoding='utf-8'))
        graph = review.build_graph('SampleFile', '4:2')
        rows = {row['api_member_id']: row for row in self.inventory['rows']}
        members = [node for node in graph['nodes'] if node['id'].startswith('figma:member:')]
        self.assertEqual([node['title'] for node in members],
                         [f"{spec['owner']}.{spec['name']}" for spec in plain['priority_members']])
        for node in members:
            with self.subTest(member=node['title']):
                detail = json.loads(node['detail'])
                row = rows[detail['api_member_id']]
                seen = row['evidence_status'] in OBSERVED
                self.assertEqual(node['status'], 'observed' if seen else 'planned')
                self.assertEqual(detail['signature'], row['signature'])
                self.assertEqual(node['source'], row['official_declaration']['source_url'])
                self.assertEqual([edge['to'] for edge in graph['edges']].count(node['id']), 1)
        scope = json.loads(next(node['detail'] for node in graph['nodes'] if node['id'] == 'scope:lab'))
        self.assertEqual((scope['fileKey'], scope['pageId'], scope['baselineOnly']), ('SampleFile', '4:2', False))
        self.assertEqual(scope['priorityInventorySha256'], self.inventory['sha256'])

    def test_a_file_and_an_existing_page_are_required(self):
        for key, page, message in [
                ('', '1:1', 'file key'), ('has space', '1:1', 'file key'), ('a' * 129, '1:1', 'file key'),
                (None, '1:1', 'file key'), ('SampleFile', '', 'page ID'), ('SampleFile', '1-1', 'page ID'),
                ('SampleFile', '1:1 ', 'page ID'), ('SampleFile', 11, 'page ID')]:
            with self.subTest(key=key, page=page), self.assertRaisesRegex(ValueError, message):
                review.build_graph(key, page)
        self.build.assert_not_called()

    def test_a_template_outside_the_reviewed_recipe_is_refused(self):
        unavailable = next(row for row in self.inventory['rows']
                           if row['feasibility'] not in ('readable-property', 'read-only-method', 'owned-write-method')
                           and row['receiver_types'] and sum((other['owner'], other['name']) == (row['owner'], row['name'])
                                                             for other in self.inventory['rows']) == 1)

        def first(**fields):
            return lambda data: data['priority_members'][0].update(fields)

        cases = [
            ('another schema', lambda data: data.update(schema='v0'), 'Unsupported public typography'),
            ('no graph', lambda data: data.pop('graph'), 'graph budget'),
            ('members as a map', lambda data: data.update(priority_members={}), 'graph budget'),
            ('21 members', lambda data: data.update(priority_members=data['priority_members'][:1] * 21), 'graph budget'),
            ('25 nodes', lambda data: data['graph'].update(nodes=[{}] * 25), 'graph budget'),
            ('unknown member', first(name='setMagic'), r'resolve one exact row for \w+\.setMagic'),
            ('wrong receiver', first(receiver='SLIDE'), 'not applicable to receiver SLIDE'),
            ('no scenario', first(owner=unavailable['owner'], name=unavailable['name'],
                                  receiver=unavailable['receiver_types'][0]), 'no approved recipe scenario'),
            ('purpose', first(purpose=['read']), 'purpose must be a string'),
            ('no scope', lambda data: data['graph'].update(
                nodes=[node for node in data['graph']['nodes'] if node['id'] != 'scope:lab']), 'no lab scope node'),
        ]
        for name, change, message in cases:
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                review.build_graph('SampleFile', '1:1', template=self.template(change))

    def test_an_unobserved_member_must_be_in_the_queue_of_its_receiver(self):
        def template(scope):
            row = next(row for row in self.inventory['rows']
                       if row['evidence_status'] not in OBSERVED and row['receiver_types']
                       and row['feasibility'] == 'readable-property' and row['design_scope'] == scope)
            receiver = row['receiver_types'][0]
            return row, receiver, self.template(lambda data: data.update(priority_members=[
                {'owner': row['owner'], 'name': row['name'], 'receiver': receiver}]))

        row, receiver, path = template('design-node')
        graph = review.build_graph('SampleFile', '1:1', template=path)
        node = next(node for node in graph['nodes'] if node['id'] == 'figma:' + row['api_member_id'])
        self.assertEqual(node['status'], 'planned')
        position = json.loads(node['detail'])['queue_position']
        queued = review.priority_queue(self.inventory, limit=None, receiver=receiver, design_only=True)
        self.assertEqual(queued[position - 1]['api_member_id'], row['api_member_id'])
        row, receiver, path = template('figjam-only')
        with self.assertRaisesRegex(ValueError, f'missing from the {receiver} priority queue'):
            review.build_graph('SampleFile', '1:1', template=path)

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = review.main(['--file-key', 'SampleFile', '--page-id', '1:1', *map(str, argv)])
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def test_the_command_writes_one_private_graph_and_never_replaces_it(self):
        target = self.folder / 'review.graph.json'
        code, out, err = self.run_main('--out', target)
        self.assertEqual((code, err), (0, ''))
        report, graph = json.loads(out), json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual((report['nodes'], report['edges']), (len(graph['nodes']), len(graph['edges'])))
        self.assertEqual(report['priority_inventory_sha256'], self.inventory['sha256'])
        if os.name == 'posix':
            self.assertEqual((report['mode'], target.stat().st_mode & 0o777), ('0o600', 0o600))
        before = target.read_bytes()
        code, out, err = self.run_main('--out', target)
        self.assertEqual((code, out), (1, ''))
        self.assertTrue(err.startswith('design-type-review-graph: '), err)
        self.assertEqual(target.read_bytes(), before)

    def test_the_baseline_replay_names_its_own_commands(self):
        target = self.folder / 'baseline.json'
        self.assertEqual(self.run_main('--out', target, '--baseline-only')[0], 0)
        self.build.assert_called_once_with(include_public_overlays=False)
        scope = json.loads(next(node['detail'] for node in json.loads(target.read_text())['nodes']
                                if node['id'] == 'scope:lab'))
        self.assertTrue(scope['baselineOnly'])
        self.assertIn('build --baseline-only --out', scope['queueCommands'][0])

    def test_an_invalid_graph_is_not_written(self):
        target = self.folder / 'review.graph.json'
        broken = self.template(lambda data: data['graph']['edges'].append(
            {'from': 'scope:lab', 'to': 'nowhere', 'type': 'contains'}))
        code, out, err = self.run_main('--out', target, '--template', broken)
        self.assertEqual((code, out), (1, ''))
        self.assertIn('Generated graph is invalid', err)
        self.assertFalse(target.exists())


if __name__ == '__main__':
    unittest.main()
