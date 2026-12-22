"""Every kind of prepared Figma change: what reaches the plugin and which plans are refused. Local files only."""
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import component_lab
import design_evidence
import native_edit
import test_specification_update
import test_web_design
import web_design

SCOPE = {'schema': native_edit.PLAN_SCHEMA, 'file_key': 'file', 'page_id': '1:1'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class NativeEditScopeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def prepare(self, plan, name='bundle'):
        source = self.root / (name + '.json')
        source.write_text(json.dumps(plan))
        native_edit.prepare(source, self.root / name)
        code = (self.root / name / 'code.js').read_text()
        subprocess.run(['node', '--check', self.root / name / 'code.js'], check=True)
        ui = json.loads(next(line for line in code.splitlines() if line.startswith('const NATIVE_EDIT_PLAN = '))[len('const NATIVE_EDIT_PLAN = '):-1])
        return ui, code

    def refuse(self, plan, *cases):
        for message, change in cases:
            changed = copy.deepcopy(plan)
            change(changed)
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                native_edit.validate_plan(changed)

    def pins(self, name='bundle'):
        return json.loads((self.root / name / 'source-inputs.json').read_text())['pins']

    def test_a_theme_plan_changes_one_frame_between_named_modes(self):
        plan = {**SCOPE, 'theme': {'frame': '2:1', 'collection_id': 'VariableCollectionId:1:2', 'before': None, 'after': '1:3'}}
        runtime, code = self.prepare(plan)
        self.assertEqual(runtime['theme'], plan['theme'])
        self.assertIn((ROOT / 'figma-bridge/design_adoption.js').read_text(), code)
        self.refuse(plan, ('Exact theme frame', lambda p: p['theme'].update(frame='home')), ('Exact theme frame', lambda p: p['theme'].update(after='')))

    def test_a_platform_review_pins_its_planning_graph(self):
        graph = self.root / 'platform.json'
        graph.write_bytes((ROOT / 'examples/platform-design/booking.json').read_bytes())
        plan = {**SCOPE, 'platform_review': {'graph': {'path': str(graph), 'sha256': sha(graph)}, 'approved': None, 'large': False, 'runs': []}}
        runtime, _code = self.prepare(plan)
        self.assertEqual((runtime['platform_review']['sha256'], runtime['platform_review']['approved']), (sha(graph), None))
        self.assertIn({'path': str(graph), 'sha256': sha(graph)}, self.pins())
        graph.write_text(graph.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'Recheck the approved revision'):
            native_edit.validate_plan(plan)

    def test_a_component_lab_and_its_bindings_pin_the_same_component_source(self):
        colors = ''.join(f"  '--color-{name}': 'light-dark(#0064E0, #0171E3)',\n" for name in ('accent', 'on-accent', 'background-body', 'background-surface', 'text-primary', 'error', 'on-error'))
        sizes = ''.join(f"  '--{name}': '{size}',\n" for name, size in (('size-element-sm', '28px'), ('size-element-md', '32px'), ('size-element-lg', '2.5rem'), ('radius-element', '8px'), ('spacing-6', '24px')))
        mapping = json.loads(component_lab.MAPPING.read_text())
        source = self.root / 'src'
        texts = {'theme/tokens.stylex.ts': colors + sizes, 'Button/Button.tsx': ''.join(f'  {variant}: {{}},\n' for variant in mapping['props']['variant'])}
        for name in mapping['files']:
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_text(texts.get(name, name))
            mapping['files'][name] = sha(source / name)
        (self.root / 'mapping.json').write_text(json.dumps(mapping))
        lab = {'source': str(source), 'revision': mapping['revision']}
        with mock.patch.object(component_lab, 'MAPPING', self.root / 'mapping.json'):
            runtime, code = self.prepare({**SCOPE, 'component_lab': lab}, 'lab')
            self.assertEqual(runtime['component_lab']['modes']['Light']['size']['element-lg']['$value'], 40)
            self.assertIn((ROOT / 'figma-bridge/component_lab.js').read_text(), code)
            source_pins = [{'path': str(source / name), 'sha256': digest} for name, digest in mapping['files'].items()]
            self.assertEqual([row for row in self.pins('lab') if row in source_pins], source_pins)

            fields = ('color', 'backgroundColor', 'height', 'borderRadius', 'gap')
            tokens = {'color': 'color/on-accent', 'backgroundColor': 'color/accent', 'height': 'size/element-md', 'borderRadius': 'radius/element', 'gap': 'spacing/6'}
            before = {field: {'r': 0, 'g': 0, 'b': 0} if token.startswith('color/') else 8 for field, token in tokens.items()}
            observation = {'fileKey': 'file', 'pageId': '1:1', 'component_lab': {'revision': mapping['revision'], 'instances': [{'id': '3:1', 'main': '2:1'}],
                           'variants': [{'id': '2:1', 'binding_candidates': [{'node': '2:1', 'field': field, 'token': tokens[field], 'before': before[field]} for field in fields]}, {'id': '2:9'}]}}
            observed = self.root / 'observed.json'
            observed.write_text(json.dumps(observation))
            plan = {**SCOPE, 'code_inputs': {'lab': lab, 'files': [*source_pins, {'path': str(observed), 'sha256': sha(observed)}]},
                    'adoption': component_lab.binding_plan(component_lab.extract(lab), observation)}
            runtime, _code = self.prepare(plan, 'adoption')
            self.assertNotIn('code_inputs', runtime)
            self.assertEqual(len(runtime['adoption']['bindings']), len(fields))
            self.assertIn(plan['code_inputs']['files'][-1], self.pins('adoption'))
            self.refuse(plan, ('Consumer plan differs', lambda p: p['adoption']['bindings'].pop()), ('Observed scope differs', lambda p: p.update(page_id='1:2')))

    def test_a_recovery_plan_carries_the_reactions_read_from_the_signed_history(self):
        action = {'action': 'BACK', 'source': '1:3', 'frame': '1:2', 'target': None, 'before': []}
        flow = {'key': 'demo', 'label': 'Demo', 'frames': ['1:2'], 'start': '1:2', 'actions': [action], 'recovery': dict(zip(('before', 'failed', 'after'), (digit * 32 for digit in '012')))}
        observed = [{'trigger': {'type': 'ON_CLICK'}, 'actions': [{'type': 'BACK'}]}]
        with mock.patch.object(design_evidence, 'recovery_reactions', return_value=observed) as read:
            runtime, _code = self.prepare({**SCOPE, 'prototype_flow': flow})
        self.assertEqual((runtime['prototype_flow']['recovery'], read.call_args.args[0]), ({'observed': observed}, self.root.parent))

    def test_an_unclear_web_screen_plan_is_refused(self):
        graph = self.root / 'graph.json'
        graph.write_text(json.dumps(test_web_design.graph()))
        web_design.build_plan(graph, 'file', '1:1', self.root / 'plan.json')
        plan = json.loads((self.root / 'plan.json').read_text())
        self.refuse(plan, ('Pinned web design graph required', lambda p: p['web_design'].pop('screens')), ('page or screens scope', lambda p: p['web_design'].update(readback_scope='file')),
                    ('Bounded web preview width', lambda p: p['web_design'].update(preview_width=100)), ('source graph changed', lambda p: p['web_design'].update(source_graph_path='graph.json')),
                    ('source graph changed', lambda p: p['web_design'].update(graph_sha256='0' * 64)), ('graph ID differs', lambda p: p['web_design'].update(graph_id='other')), ('Unique selected WEB screen', lambda p: p['web_design'].update(screens=p['web_design']['screens'] * 2)))

    def test_an_altered_graph_review_plan_is_refused(self):
        graph = self.root / 'graph.json'
        graph.write_text(json.dumps({**json.loads((ROOT / 'examples/native-direction-review/bulletin/graph.json').read_text()), 'id': 'test.bulletin'}))
        output = io.StringIO()
        argv = ['native_edit.py', 'graph-review', '--graph', str(graph), '--node', 'screen-bulletin-overview', '--file-key', 'file', '--page-id', '1:1', '--out', str(self.root / 'review.json')]
        with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stdout(output):
            self.assertEqual(native_edit.main(), 0)
        plan = json.loads((self.root / 'review.json').read_text())
        self.assertEqual(json.loads(output.getvalue())['graph_sha256'], sha(graph))
        self.refuse(plan, ('pinned source graph and bounded projection', lambda p: p['graph_review'].pop('projection')), ('missing or changed', lambda p: p['graph_review'].update(source_graph_sha256='x')), ('unsupported shape', lambda p: p['graph_review'].update(projection={})),
                    ('must select canonical node IDs', lambda p: p['graph_review']['projection'].update(nodes=['x'])), ('differs from its exact pinned', lambda p: p['graph_review']['projection'].update(title='Other')))
        os.symlink(graph, self.root / 'link.json')
        os.symlink(self.root, self.root / 'folder')
        for message, source, out in (('regular local file', 'link.json', 'a.json'), ('regular local file', 'none.json', 'a.json'), ('existing local directory', 'graph.json', 'none/a.json'), ('existing local directory', 'graph.json', 'folder/a.json')):
            with self.subTest(out), self.assertRaisesRegex(ValueError, message):
                native_edit.build_graph_review_plan(self.root / source, ['screen-bulletin-overview'], 'file', '1:1', self.root / out)

    def test_single_value_plans_name_what_is_missing(self):
        variable = {**SCOPE, 'variableedit': {'variable_id': 'VariableID:1:1', 'mode_id': '1:0', 'before': 14, 'after': 18}}
        self.refuse(variable, ('variable_id/mode_id/before/after', lambda p: p['variableedit'].pop('before')), ('Existing variable and mode IDs', lambda p: p['variableedit'].update(mode_id=' ')),
                    ('must be non-negative', lambda p: p['variableedit'].update(after=-1)), ('fontFamily', lambda p: p['variableedit'].update(before='Inter', after='\ufeffInter')))
        edit = {**SCOPE, 'edits': [{'node_id': '2:1', 'field': 'paddingLeft', 'before': 16, 'after': 24}]}
        self.refuse(edit, ('Exact node_id/field/before/after', lambda p: p['edits'][0].pop('before')), ('Provide 1', lambda p: p.update(edits=[])), ('one supported edit variant', lambda p: p.update(theme={})), ('plan schema', lambda p: p.update(schema='x')))
        self.refuse({**SCOPE, 'asset_exchange': 'x'}, ('scoped object', lambda p: None))
        source = self.root / 'plan.json'
        source.write_text(json.dumps(edit))
        with self.assertRaisesRegex(ValueError, 'numeric plugin ID'):
            native_edit.prepare(source, self.root / 'bundle', 'my-plugin')
        with self.assertRaisesRegex(ValueError, 'Bounded native edit plan'):
            native_edit.prepare(self.root / 'none.json', self.root / 'bundle')
        os.symlink(self.root, self.root / 'folder')
        with self.assertRaisesRegex(ValueError, 'cannot traverse symlink'):
            native_edit.prepare(source, self.root / 'folder/bundle')
        self.assertFalse((self.root / 'bundle').exists())

    def test_a_specification_target_without_its_board_entry_is_refused(self):
        case = test_specification_update.SpecificationUpdate()
        case.setUp()
        self.addCleanup(case.doCleanups)
        plan = case.plan()
        plan['specifications']['board']['entries'] = []
        source = self.root / 'plan.json'
        source.write_text(json.dumps(plan))
        with self.assertRaisesRegex(ValueError, 'board'):
            native_edit.prepare(source, self.root / 'bundle')


if __name__ == '__main__':
    unittest.main()
