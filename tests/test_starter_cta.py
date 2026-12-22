"""Every reason the booking CTA planner refuses a graph, a page readback or an edited plan."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import starter_cta

DESIGN = ROOT / 'apps/little-hands/design'
STARTER = starter_cta.STARTER
SEED = {'id': 'C:1', 'name': STARTER['seedCollection'], 'owner': {'pageId': '1:1', 'collectionId': 'C:1'}}


def frame(identity='1:2', parent='1:1', key=None, x=20, **extra):
    box = {'x': x, 'y': 10, 'width': 70, 'height': 35}
    return {'id': identity, 'parentId': parent, 'type': 'FRAME', 'name': 'Existing', 'semanticKey': key, **box, 'absoluteBoundingBox': box, **extra}


def readback(*rows, collections=(), **changes):
    return {'schema': 'figma-flow-graph-native-discovery-v1', 'fileKey': 'fixture', 'pageId': '1:1', 'allowed_page_ids': ['1:1'],
            'collections': list(collections), 'variables': [], 'nodes': [{'id': '1:1', 'type': 'PAGE', 'name': 'QA'}, *rows], **changes}


class StarterCtaTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        for name in ('graph.json', 'tokens.json'):
            shutil.copyfile(DESIGN / name, self.base / name)
        self.count = 0

    def prepare(self, data, file_key='fixture', page_id='1:1'):
        self.count += 1
        source, out = self.base / f'read-{self.count}.json', self.base / f'plan-{self.count}.json'
        source.write_text(json.dumps(data))
        try:
            starter_cta.prepare(self.base / 'graph.json', source, file_key, page_id, out)
        except (ValueError, KeyError):
            self.assertFalse(out.exists(), 'a refused plan leaves no file')
            raise
        return json.loads(out.read_bytes())

    def test_an_owned_workbench_keeps_its_place(self):
        bench = frame('1:3', key=STARTER['frameKey'], x=900)
        main = frame('1:4', '1:3', key=STARTER['mainKey'])
        plan = self.prepare(readback(frame(), bench, main, collections=[SEED]))
        self.assertEqual(plan['provision']['position'], {'x': 900, 'y': 10})
        self.assertEqual([row['id'] for row in plan['provision']['page_roots']], ['1:2'])
        self.assertEqual(starter_cta.validate_provision(plan), plan)

    def test_page_readback_refusals(self):
        bench = frame('1:3', key=STARTER['frameKey'])
        unowned = {**SEED, 'owner': {'pageId': '9:9', 'collectionId': 'C:1'}}
        for name, data, message in (
                ('other page', readback(frame(), allowed_page_ids=['1:1', '1:9']), 'exact file and existing page'),
                ('other schema', readback(frame(), schema='x'), 'exact file and existing page'),
                ('page missing', {**readback(frame()), 'nodes': [frame()]}, 'absent from full discovery'),
                ('two workbenches', readback(bench, frame('1:4', key=STARTER['frameKey'])), 'Duplicate owned CTA'),
                ('nested workbench', readback(frame(), frame('1:3', '1:2', key=STARTER['frameKey'])), 'belongs to another parent'),
                ('main key outside', readback(frame(key=STARTER['mainKey'])), 'already used outside the owned workbench: ' + STARTER['mainKey']),
                ('workbench without seed', readback(bench), 'uniquely owned seed token collection'),
                ('workbench with unowned seed', readback(bench, collections=[unowned]), 'uniquely owned seed token collection'),
                ('seed without workbench', readback(frame(), collections=[SEED]), 'inspect the partial run'),
                ('workbench without bounds', readback(frame(), {**bench, 'absoluteBoundingBox': None}, collections=[SEED]), 'workbench bounds are required'),
                ('empty page', readback(), 'required to place the workbench'),
                ('unnamed root', readback(frame(name=None)), 'top-level node identity required: 1:2'),
                ('root without bounds', readback(frame(absoluteBoundingBox={'x': 0, 'y': 0, 'width': None, 'height': 1})), 'top-level bounds required: 1:2')):
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                self.prepare(data)
        for file_key, page_id, message in (('a/b', '1:1', 'file_key'), (None, '1:1', 'file_key'), ('fixture', 'page', 'page_id')):
            with self.subTest(file_key=file_key, page_id=page_id), self.assertRaisesRegex(ValueError, message):
                self.prepare(readback(frame()), file_key, page_id)

    def test_graph_and_token_refusals(self):
        original = json.loads((self.base / 'graph.json').read_text())

        def component(graph):
            return graph['design_system']['components'][STARTER['componentId']]

        def drop_label(graph):
            next(node for node in graph['nodes'] if node.get('web_action') == STARTER['instanceKeys'][0])['source'] = '../README.md'

        def number_token(graph):
            graph['design_system']['tokens']['color.bookingCta'] = {'type': 'FLOAT', 'value': 1}
            graph['design_system']['tokens']['color.action.primary'] = {'type': 'FLOAT', 'alias': 'color.bookingCta'}
        for name, edit, message in (
                ('main key', lambda graph: component(graph)['native'].update(mainKeys=['other']), 'semantic key contract is missing or changed'),
                ('native missing', lambda graph: component(graph).pop('native'), 'semantic key contract is missing or changed'),
                ('direct color', lambda graph: component(graph)['properties'].update(backgroundColor='color.bookingCta'), 'semantic primary action color'),
                ('number token', number_token, None),
                ('namespace', lambda graph: graph['design_system'].update(id='renamed'), 'semantic token name'),
                ('template', drop_label, 'branch labels must exist')):
            graph = copy.deepcopy(original)
            edit(graph)
            (self.base / 'graph.json').write_text(json.dumps(graph))
            with self.subTest(name), self.assertRaisesRegex(ValueError, message or '.'):
                self.prepare(readback(frame()))
        (self.base / 'graph.json').write_text(json.dumps(original))
        tokens = json.loads((self.base / 'tokens.json').read_text())
        tokens['colors']['cream'] = 'rgb(1,2,3)'
        (self.base / 'tokens.json').write_text(json.dumps(tokens))
        with self.assertRaisesRegex(ValueError, 'six-digit CSS color: cream'):
            self.prepare(readback(frame()))

    def test_plan_size_is_bounded(self):
        with patch.object(starter_cta, 'MAX_PROVISION_PLAN_BYTES', 100), self.assertRaisesRegex(ValueError, 'Bounded plan JSON'):
            self.prepare(readback(frame()))

    def test_edited_plan_refusals(self):
        plan = self.prepare(readback(frame()))
        link = self.base / 'linked.json'
        link.symlink_to(self.base / 'graph.json')
        folder = self.base / 'folder'
        folder.symlink_to(self.base)
        for change, message in (
                ({'schema': 'other'}, 'provision contract required'), ({'extra': 1}, 'provision contract required'),
                ({'frame_key': 'other'}, 'Stable .* semantic keys'), ({'instance_keys': []}, 'Stable .* semantic keys'),
                ({'seed_variable_name': 'other'}, 'seed token mapping'), ({'canonical_variable_name': 'other'}, 'semantic token name'),
                ({'graph_sha256': 'A' * 64}, 'Valid pinned graph_sha256'), ({'readback_sha256': None}, 'Valid pinned readback_sha256'),
                ({'source_graph_path': 'graph.json'}, 'Absolute pinned path required: source_graph_path'),
                ({'source_graph_path': str(link)}, 'changed or is unavailable: source_graph_path'),
                ({'source_graph_path': str(folder / 'graph.json')}, 'changed or is unavailable: source_graph_path'),
                ({'readback_path': str(self.base / 'absent.json')}, 'changed or is unavailable: readback_path'),
                ({'token_source_sha256': '0' * 64}, 'changed or is unavailable: token_source_path'),
                ({'text_color': {'r': 0, 'g': 0, 'b': 0}}, 'differs from its pinned canonical sources')):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                starter_cta.validate_provision({**plan, 'provision': {**plan['provision'], **change}})
        with self.assertRaisesRegex(ValueError, 'provision contract required'):
            starter_cta.validate_provision({'provision': None})

    def test_command_writes_one_plan_and_explains_a_refusal(self):
        source, out = self.base / 'read.json', self.base / 'nested/plan.json'
        source.write_text(json.dumps(readback(frame())))
        command = [sys.executable, '-B', str(ROOT / 'tools/starter_cta.py'), 'prepare', '--graph', self.base / 'graph.json',
                   '--readback', source, '--file-key', 'fixture', '--page-id', '1:1', '--out', out]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((json.loads(result.stdout)['plan'], json.loads(result.stdout)['status']), (str(out), 'prepared-not-executed'))
        written = out.read_bytes()
        again = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual((again.returncode, again.stdout), (2, ''))
        self.assertIn('starter_cta: Refusing to overwrite existing provision plan', again.stderr)
        self.assertEqual(out.read_bytes(), written)


if __name__ == '__main__':
    unittest.main()
