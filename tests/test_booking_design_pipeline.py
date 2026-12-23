"""Exercise the booking design adapter and its actual input and output boundaries."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'apps/little-hands'
DESIGN = APP / 'design'


def read(path):
    return json.loads(path.read_bytes())


class BookingDesignPipelineTests(unittest.TestCase):
    def test_rebuilds_handoffs_from_captures_and_retains_authored_graph_identity(self):
        outputs = ['app/index.html','app/inspect.html','visual-review.html','control-reuse.json',
                   'dom-map.json','native-layout.json','source-status.json','specifications.json',
                   'screen-spec.md','input-pins.json']
        with tempfile.TemporaryDirectory(prefix='little-hands-') as temp:
            root = Path(temp)
            app = root/'apps/little-hands'
            design = app/'design'
            shutil.copytree(DESIGN,design,ignore=shutil.ignore_patterns('.figma-flow','reviews','*.lock','*.ttf','__pycache__'))
            for name in ('templates','static','booking','ARCHITECTURE.md'):
                (app/name).symlink_to(APP/name)
            for name in ('tools','skills','library','figma-bridge','vendor','tests'):
                (root/name).symlink_to(ROOT/name)
            def execute(*args):
                result = subprocess.run([sys.executable,'-B',*args],cwd=root,capture_output=True,text=True,timeout=110)
                self.assertEqual(result.returncode,0,result.stderr[-3000:])
            execute(design/'prepare_fonts.py')
            for name in outputs:
                (design/name).unlink()
            execute(design/'source.py','--static-root',design/'source_assets')
            for name in outputs + ['graph.json']:
                self.assertEqual((design/name).read_bytes(),(DESIGN/name).read_bytes(),name)
            execute(ROOT/'tools/design_quality.py','--layout',design/'native-layout.json','--out',root/'quality.json')
            self.assertEqual(read(root/'quality.json'),read(DESIGN/'quality.json'))
            execute('-m','unittest','discover','-s',design,'-p','test_*.py')

    def test_capture_plan_requirement_names_resolve_to_actual_app_tests_and_templates(self):
        import ast
        plan = read(DESIGN/'capture-plan.json')
        graph = read(DESIGN/'graph.json')
        nodes={n['id']:n for n in graph['nodes']}
        test_body=ast.parse((APP/'booking/tests/test_booking.py').read_text())
        checks={n.name for n in ast.walk(test_body) if isinstance(n,ast.FunctionDef)}
        for req in plan['requirements']:
            self.assertEqual(nodes[req['id']]['type'],'requirement')
            if req['test'] is None:
                test_id = req['id'].replace('REQ-', 'TEST-')
                self.assertEqual(nodes[test_id]['source'], 'README.md#실제-검증')
                guide = (DESIGN/'README.md').read_text()
                self.assertRegex(guide, r'<a id="실제-검증"></a>\s+## Live verification')
                self.assertTrue(read(DESIGN/'native-qa-summary.json')['prototype_ui_observed'])
            else:
                self.assertIn(req['test'],checks)
        for screen in plan['screens']:
            self.assertEqual(nodes['screen-'+screen['id']]['type'],'screen')
            self.assertTrue((APP/'templates'/screen['template']).is_file(),screen['id'])
            self.assertTrue(all(nodes[req]['type']=='requirement' for req in screen['requirements']))
        status=read(DESIGN/'source-status.json')
        self.assertEqual(status['approval'],'not-recorded')
        self.assertEqual(status['actual_captures'],2*len(plan['screens']))
        self.assertEqual(status['pending_measurements'],[])


if __name__=='__main__':
    unittest.main()
