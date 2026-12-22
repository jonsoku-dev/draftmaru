"""Starter call-to-action plan pins its labels and component to the source files."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import native_edit
import starter_cta


class StarterPlanTests(unittest.TestCase):
    def test_starter_plan_takes_labels_and_component_identity_from_pinned_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            readback=tmp/'read.json';out=tmp/'plan.json'
            example={'schema':'figma-flow-graph-native-discovery-v1','fileKey':'fixture','pageId':'1:1',
                     'allowed_page_ids':['1:1'],'collections':[],'variables':[], 'nodes':[
                         {'id':'1:1','type':'PAGE','name':'QA'},
                         {'id':'1:2','parentId':'1:1','type':'FRAME','name':'Existing','x':20,'y':10,'width':70,'height':35,
                          'absoluteBoundingBox':{'x':20,'y':10,'width':70,'height':35}}]}
            readback.write_text(json.dumps(example))
            graph=ROOT/'apps/little-hands/design/graph.json'
            starter_cta.prepare(graph,readback,'fixture','1:1',out)
            plan=json.loads(out.read_bytes());provision=plan['provision']
            native_edit.validate_plan(plan)
            component=json.loads(graph.read_bytes())['design_system']['components'][starter_cta.STARTER['componentId']]
            self.assertEqual(provision['instance_keys'],component['native']['instanceKeys'])
            self.assertEqual(provision['position']['x'],90+starter_cta.STARTER['canvasGap'])
            self.assertEqual(provision['label_source_sha256'],hashlib.sha256(Path(provision['label_source_path']).read_bytes()).hexdigest())
            self.assertTrue(all(provision['labels'].get(k) for k in provision['instance_keys']))
            provision['canonical_variable_name']='unregistered-color'
            with self.assertRaisesRegex(ValueError,'semantic token'):
                native_edit.validate_plan(plan)


if __name__=='__main__':
    unittest.main()
