"""Source-only checks; no browser, Figma, selection, hooks or asset production."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'examples/native-direction-review'))
import demo


class NativeRoleDemoTest(unittest.TestCase):
    def test_generated_source_is_identical_to_shipped_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            demo.build_files(root)
            pairs=[(path,demo.EXAMPLE/path.relative_to(root)) for path in root.rglob('*') if path.is_file()]
            # Pillow draws letters a little differently on each system, so a picture is compared by its size and its pin by its owner.
            pins={demo.pin(made):demo.pin(shipped) for made,shipped in pairs if made.suffix=='.png'}
            for made,shipped in pairs:
                if made.suffix=='.png':
                    with Image.open(made) as new,Image.open(shipped) as old:self.assertEqual(new.size,old.size,shipped.name)
                    continue
                text=made.read_text(encoding='utf-8')
                for new,old in pins.items():text=text.replace(new,old)
                self.assertEqual(text,shipped.read_text(encoding='utf-8'),shipped.name)

    def test_exact_roles_bind_actual_source_and_reject_missing_or_wrong_targets(self):
        layout=json.loads((demo.EXAMPLE/'native-layout.json').read_text())
        for candidate in layout['candidates']:
            graph=json.loads((demo.EXAMPLE/candidate['graph']['path']).read_text())
            targets=demo.attach_native_roles(candidate['id'],graph,candidate['state_layouts'],candidate['fonts'],candidate['control_styles'])
            roles={role['token']:role['native']for role in graph['design_foundations']['roles']if role['kind']!='color'}
            self.assertEqual(roles['type/body']['type'],'FLOAT')
            self.assertEqual(roles['type/body']['value'],16)
            self.assertEqual(roles['type/family/body']['type'],'STRING')
            self.assertEqual(roles['type/family/body']['value'],'Inter')
            self.assertEqual(roles['space/content']['value'],24)
            self.assertEqual(roles['radius/control']['value'],6)
            target=roles['type/body']['bindings'][0]
            missing=copy.deepcopy(targets);del missing[target['key']]
            with self.assertRaisesRegex(ValueError,'target missing'):
                demo.check_native_roles(graph,missing)
            changed=copy.deepcopy(targets);changed[target['key']][target['field']]=18
            with self.assertRaisesRegex(ValueError,'value/type mismatch'):
                demo.check_native_roles(graph,changed)
            with self.assertRaisesRegex(ValueError,'target missing'):
                bad_layout=copy.deepcopy(candidate['state_layouts'])
                edge=graph['draft_prototype']['bindings'][0]
                del bad_layout[edge['viewport']][edge['source_state']]['control_boxes'][edge['control_id']]
                demo.attach_native_roles(candidate['id'],graph,bad_layout,candidate['fonts'],candidate['control_styles'])
            with self.assertRaisesRegex(ValueError,'value/type mismatch'):
                bad=copy.deepcopy(candidate['control_styles'])
                bad['mobile']['Primary']['paddingX']=20
                demo.attach_native_roles(candidate['id'],graph,candidate['state_layouts'],candidate['fonts'],bad)


if __name__=='__main__':
    unittest.main()
