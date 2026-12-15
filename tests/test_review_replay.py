import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'tests'))
from platform_contract import carousel
from test_web_design import carousel_graph, write_carousel_evidence
import component_lab
import native_edit
import web_design


class DesignReplay(unittest.TestCase):
    def test_pinned_clicks_and_drag_reach_native_apply_and_read(self):
        for drag in (False,True):
            with self.subTest(drag=drag), tempfile.TemporaryDirectory() as temp:
                root=Path(temp)
                graph=carousel_graph()
                declared=carousel(drag)['carousel']
                for i,state in enumerate(declared['states']):
                    state['capture']=graph['carousel']['states'][i]['capture']
                    graph['nodes'][i]['id']=state['screenId']
                    graph['nodes'][i]['elements']=[dict(id=name,kind='frame',path=[],
                        box=dict(x=20+index*80,y=350,width=60,height=44)) for index,name in enumerate(('forward','back'))]
                graph['nodes']=graph['nodes'][:3]
                graph['carousel']=dict(declared,label='승인 검토')
                write_carousel_evidence(root)
                source=root/'graph.json'
                source.write_text(json.dumps(graph))
                web_design.build_plan(source,'demo','1:1',root/'plan.json')
                result=native_edit.prepare(root/'plan.json',root/'bundle','12345')
                plan=Path(result['plan']).read_text()
                run=subprocess.run(['node',str(ROOT/'tests/review_replay.cjs')],input=plan,text=True,capture_output=True)
                self.assertEqual(run.returncode,0,run.stderr)
                self.assertEqual(run.stdout.strip(),'current')

    def test_changed_code_produces_one_variable_edit_and_rejects_extra_changes(self):
        modes={name:{'color':{'accent':{'$type':'color','$value':color}}}
               for name,color in [('Light','#0064E0'),('Dark','#0171E3')]}
        expected={'r':0,'g':100/255,'b':224/255,'a':1}
        readback={'adoption':dict(collection_id='collection',consumers=[dict(binding='v1',linked=True)],
                    inventory=[dict(id='v1',name='color/accent',type='COLOR',values={'Light-ID':expected},current=True)],
                    modes=[dict(name='Light',modeId='Light-ID')])}
        with tempfile.TemporaryDirectory() as temp:
            original,changed=Path(temp)/'original',Path(temp)/'changed'
            original.write_text("'--color-accent': 'light-dark(#0064E0, #0171E3)'")
            changed.write_text(original.read_text().replace('#0064E0','#0171E3'))
            edit=component_lab.change_plan(dict(modes=modes),readback,original,changed)
            self.assertEqual((edit['variable_id'],edit['mode_id'],edit['after']['g']),('v1','Light-ID',113/255))
            changed.write_text(changed.read_text()+' extra')
            with self.assertRaisesRegex(ValueError,'One supported'):
                component_lab.change_plan(dict(modes=modes),readback,original,changed)
