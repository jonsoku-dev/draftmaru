"""Exercise combined design and app requests with local artifacts and synthetic getters."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import design_directions
import figma_draft
from test_explicit_mode_packets import demo
from test_specification_rendering import readable_fixture


class NativeFlowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        demo.build_files(self.root)
        self.spec = json.loads((self.root / 'candidate-spec.json').read_text())
        self.spec['candidates'] = self.spec['candidates'][:1]
        self.graph_path = self.root / self.spec['candidates'][0]['graph']
        self.graph = json.loads(self.graph_path.read_text())
        self.prototype = self.graph['draft_prototype']
        self.graph['nodes'] += [
            {'id': 'req', 'type': 'requirement', 'title': 'Browse sessions', 'status': 'planned'},
            {'id': 'ac', 'type': 'acceptance', 'title': 'Open details and return', 'status': 'unverified'},
            {'id': 'test', 'type': 'test', 'title': 'Check navigation', 'status': 'unverified'},
        ]
        self.graph['edges'] += [
            {'from': 'req', 'to': state['screen'], 'type': 'appears on'} for state in self.prototype['states']
        ] + [{'from': 'req', 'to': 'ac', 'type': 'accepted by'}, {'from': 'ac', 'to': 'test', 'type': 'checked by'}]

    def create(self, request='Design a mobile bingo game and build the app based on this design.'):
        (self.root / 'brief.md').write_text(request)
        self.spec['direct_instruction'] = {'request_text': request, 'anchors': [{'artifact': 'brief', 'excerpt': request}]}
        demo.dump(self.graph_path, self.graph)
        layout_path = self.root / 'native-layout.json'
        layout = json.loads(layout_path.read_text())
        layout['candidates'] = layout['candidates'][:1]
        layout['candidates'][0]['graph']['sha256'] = demo.pin(self.graph_path)
        demo.dump(layout_path, layout)
        return design_directions.create_draft(self.root, 'brief.md', 'research.md', self.spec, self.root / 'review',
                                              mode='direct', review_destination='figma')

    def test_distinct_screens_with_bidirectional_bindings_are_reviewable(self):
        self.assertTrue(Path(self.create()['manifest']).is_file())

    def test_same_screen_in_every_state_cannot_stand_in_for_the_flow(self):
        first, second = self.prototype['states']
        second['screen'] = first['screen']
        with self.assertRaises(ValueError):
            self.create()
        self.assertFalse((self.root / 'review').exists())

    def test_mobile_back_must_return_even_if_every_state_is_an_entry(self):
        self.prototype['entry_states'] = [state['id'] for state in self.prototype['states']]
        back = self.prototype['bindings'][-1]
        back['target_state'] = back['source_state']
        with self.assertRaises(ValueError):
            self.create()

    def test_action_cannot_start_on_the_wrong_screen(self):
        first, second = self.prototype['states']
        first['screen'], second['screen'] = second['screen'], first['screen']
        with self.assertRaises(ValueError):
            self.create()

    def test_one_frame_with_no_bindings_is_rejected(self):
        self.prototype.update(states=self.prototype['states'][:1], bindings=[])
        with self.assertRaises(ValueError):
            self.create()

    def test_incomplete_requirement_trace_cannot_author_an_app_flow(self):
        self.graph['edges'].pop()
        with self.assertRaises(ValueError):
            self.create()

    def test_palette_must_cover_the_component_roles_in_use(self):
        self.graph['design_foundations']['palette']['samples'].pop()
        with self.assertRaises(ValueError):
            self.create()

    def test_mobile_component_must_use_shared_spacing(self):
        spacing = next(role['native'] for role in self.graph['design_foundations']['roles'] if role['kind'] == 'spacing')
        spacing['bindings'] = [item for item in spacing['bindings'] if '.mobile.' not in item['key']]
        with self.assertRaises(ValueError):
            self.create()

    def test_standalone_draft_retains_existing_scope(self):
        self.prototype['states'][1]['screen'] = self.prototype['states'][0]['screen']
        self.assertTrue(Path(self.create('Design a Figma direction for this workshop.')['manifest']).is_file())


class NativeGetterTests(unittest.TestCase):
    def test_shared_component_tokens_are_bound_before_creating_screen_instances(self):
        probe = r"""
const assert = require('node:assert/strict');
const {host, packet} = require('./tests/helpers/finalize_native_build_reads.cjs');
async function run() {
  const draft = packet(2);
  draft.candidates[0].foundationBindings.push({token: 'space/control', type: 'FLOAT', value: 8,
    bindings: ['mobile', 'desktop'].map(viewport => ({key: 'app.' + viewport + '.component.Primary', field: 'paddingLeft'}))});
  const h = host(draft);
  const create = h.figma.createComponent;
  h.figma.createComponent = () => {
    const main = create();
    const instantiate = main.createInstance.bind(main);
    main.createInstance = () => {
      assert.equal(main.parent.type, 'COMPONENT_SET');
      assert.ok(main.boundVariables.paddingLeft, 'shared spacing must precede instance creation');
      assert.ok(main.fills[0].boundVariables.color);
      assert.ok(main.children[0].boundVariables.fontSize);
      return instantiate();
    };
    return main;
  };
  const page = await h.context.makeDraft();
  const raw = await h.context.readDraft(page);
  const controls = raw.nodes.filter(node => /^app\.(desktop|mobile)\.s\d+\.open$/.test(node.semanticKey));
  assert.equal(controls.length, 4);
  for (const control of controls) {
    const master = raw.nodes.find(node => node.id === control.mainComponentId);
    assert.equal(master.type, 'COMPONENT');
    assert.equal(master.boundVariables.paddingLeft.id, control.boundVariables.paddingLeft.id);
    assert.equal(raw.variables.find(v => v.id === control.boundVariables.paddingLeft.id).name, 'app/space/control');
  }
  const broken = host(draft, (node, page) => page.appendChild(node));
  await assert.rejects(broken.context.makeDraft(), /parent|outside the screen/);
  assert.equal((await broken.figma.variables.getLocalVariableCollectionsAsync()).length, 0);
  assert.equal((await broken.figma.variables.getLocalVariablesAsync()).length, 0);
}
run().catch(error => { console.error(error); process.exitCode = 1; });
"""
        result = subprocess.run(['node', '-e', probe], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_screen_and_control_require_actual_annotation_and_linked_canvas_text(self):
        for index in (0, 1):
            for field in ('annotations', 'hyperlink', 'characters'):
                with self.subTest(index=index, field=field):
                    raw, expected = readable_fixture()
                    node = raw['nodes'][index]
                    spec = expected['annotation_contract']['specifications'][node['specification']['specification']['id']]
                    text = next(n for n in raw['nodes'] if n.get('hyperlink') == {'type': 'NODE', 'value': node['id']})
                    figma_draft.check_note(node, {}, spec, 'b' * 64, raw)
                    (node if field == 'annotations' else text).pop(field)
                    with self.assertRaises(ValueError):
                        figma_draft.check_note(node, {}, spec, 'b' * 64, raw)
