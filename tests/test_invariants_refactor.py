"""Seeded checks of the whole refactor on the fake Figma: read, diagnose, plan, apply, verify, undo and verify-restore.

tests/helpers/refactor_pages.cjs builds a page with cards that differ at random. A failing case prints its seed.
"""
import concurrent.futures
import copy
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import figma_refactor as refactor

SEEDS = range(40)
# Properties that nobody sees, or that another property in the reading says as well.
NOT_IN_THE_LOOK = {
    'name', 'x', 'y', 'width', 'height', 'relativeTransform', 'rotation', 'layoutGrow', 'layoutAlign', 'gridCell', 'gridRowCount', 'gridColumnCount', 'vectorPaths', 'backgrounds', 'bind', 'modes',
    'autoRename', 'expanded', 'sectionContentsHidden', 'description', 'descriptionMarkdown', 'documentationLinks', 'componentPropertyReferences', 'isExposedInstance',
    # The run sets these again on the instance, and the reading has the notes and the links in fields of their own.
    'annotations', 'reactions', 'devStatus', 'exportSettings', 'locked',
    # Only a page has these.
    'flowStartingPoints', 'prototypeBackgrounds',
}


def on_the_fake(request):
    done = subprocess.run(['node', str(ROOT / 'tests/helpers/refactor_pages.cjs')], input=json.dumps(request), capture_output=True, text=True, timeout=120)
    if done.returncode:
        raise AssertionError(done.stderr[-2000:])
    return json.loads(done.stdout)


def layers_of(nodes, top):
    found = [top]
    for identity in found:
        found += [node['id'] for node in nodes if node.get('parentId') == identity]
    return found


class RandomCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.cases, runs = {}, []
        for seed, reading in zip(SEEDS, on_the_fake({'seeds': list(SEEDS)})):
            path = Path(folder.name).resolve() / f'{seed}.json'
            path.write_text(json.dumps(reading))
            plan = refactor.plan(reading, 'randomcards', reading['pageId'], readback_path=path)
            cls.cases[seed] = {'reading': reading, 'plan': plan}
            runs.append({'seed': seed, 'plan': plan})
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            for done in pool.map(on_the_fake, ({'runs': runs[at::3]} for at in range(3))):
                for run in done:
                    cls.cases[run['seed']].update(run)

    def test_every_property_stays_and_a_failure_or_an_undo_leaves_no_trace(self):
        """After the run each layer shows what it showed before. After a failed write or an undo the file is the same as before."""
        replaced = kept = 0
        for seed, case in self.cases.items():
            with self.subTest(seed=seed):
                self.assertEqual(case['problems'], [])
            replaced += len(case['result']['refactor']['instances'])
            kept += len(case['result']['refactor']['kept_cards'])
        # A run that changes nothing would pass as well.
        self.assertGreater(replaced, 3 * len(SEEDS))
        self.assertLess(kept, replaced / 20)

    def test_verify_accepts_each_good_run_and_restore(self):
        """The two checks have nothing to say about a run that kept every property, with and without the reading of the plan."""
        replaced = not_compared = 0
        for seed, case in self.cases.items():
            replaced += len(case['result']['refactor']['instances'])
            gone = copy.deepcopy(case['plan'])
            gone['refactor'].pop('readback_path')
            with self.subTest(seed=seed):
                for plan in (case['plan'], gone):
                    verified = refactor.verify(plan, case['result'], case['result'])
                    self.assertEqual(verified['errors'], [])
                    not_compared += len(verified['pictures_not_compared'])
                self.assertEqual(refactor.verify(case['plan'], case['after'], case['result'])['status'], 'matched')
                if not case['result']['refactor']['kept_cards']:
                    self.assertEqual(refactor.verify(case['plan'], case['after'])['status'], 'matched')
                self.assertEqual(refactor.verify_restore(case['reading'], case['restored'])['errors'], [])
        # A check without pictures would accept each run as well.
        self.assertLess(not_compared, replaced / 5)

    def test_verify_names_a_card_that_shows_anything_else(self):
        """One other value in any layer of an instance is an error."""
        # Auto Layout gives a card its place in a new way.
        placed = {'place', 'constraints', 'layoutPositioning', 'layoutSizingHorizontal', 'layoutSizingVertical'}
        for seed, case in self.cases.items():
            generator = random.Random(seed)
            receipt = case['result']['refactor']
            for instance in receipt['instances'][:4]:
                post = copy.deepcopy(case['result'])
                identity = generator.choice(layers_of(post['nodes'], instance['instance_id']))
                changed = next(node for node in post['nodes'] if node['id'] == identity)
                field = generator.choice(sorted(set(changed['look']) - {'boundVariables'} - (placed if receipt['auto_layout_frames'] else set())))
                changed['look'][field] = 'something else'
                errors = refactor.verify(case['plan'], post, post)['errors']
                with self.subTest(seed=seed, field=field):
                    self.assertTrue(any(error.startswith(f"card-changed: {instance['source_target']}: ") for error in errors), errors)

    def test_the_look_has_every_property_of_a_layer(self):
        """A property that Figma adds to the contract must go into the look, or into the list of what nobody sees."""
        script = 'const {NATIVE_LOOK_USUAL: a, NATIVE_LOOK_USUAL_TEXT: b} = require(process.argv[1]); console.log(JSON.stringify([Object.keys(a), Object.keys(b)]))'
        layer, text = map(set, json.loads(subprocess.run(['node', '-e', script, str(ROOT / 'figma-bridge/native_layer_look.js')], capture_output=True, text=True, check=True).stdout))
        contract = json.loads((ROOT / 'library/design-ops/contract.json').read_text())
        self.assertEqual({row.get('reads', name) for name, row in contract['props'].items()} - layer - text, NOT_IN_THE_LOOK)
        self.assertEqual({{'textStyle': 'textStyleId', 'fillStyle': 'fillStyleId', 'bind': 'boundVariables'}.get(name, name) for name in contract['textRangeProps']} - text, set())


if __name__ == '__main__':
    unittest.main()
