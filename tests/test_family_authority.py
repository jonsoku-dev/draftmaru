"""Mutate family definitions once and exercise the Python compiler and native workbench on the new values."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import component_family_contract as contract_tool


class FamilyAuthorityTests(unittest.TestCase):
    def test_graph_edits_reach_family_compilation_and_native_layout(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for folder in ('tools','library','figma-bridge','panel-ui/src','examples/owned-component-families'):
                shutil.copytree(ROOT/folder,root/folder,ignore=shutil.ignore_patterns('__pycache__','node_modules','.DS_Store'))
            (root/'tests').mkdir()
            for name in ('nf01_semantic_family_runtime.cjs','semantic_component_reuse_oracle.cjs'):
                shutil.copyfile(ROOT/'tests'/name,root/'tests'/name)
            path=root/'library/component-families.json'
            contract=json.loads(path.read_bytes())
            contract['native']['component'].update(width=283,indicatorSize=23)
            contract['native']['workbench'].update(width=1317,originX=1531)
            contract['tokens']['color']['accent']['$value']='#1e8a61'
            path.write_text(json.dumps(contract))
            project=[sys.executable,'-B',root/'tools/component_family_contract.py']
            self.assertNotEqual(subprocess.run(project,cwd=root).returncode,0)
            subprocess.run([*project,'--write'],cwd=root,check=True)
            subprocess.run(project,cwd=root,check=True)
            node=subprocess.run(['node','--test','--test-name-pattern','^the native family workbench consumes the projected sizing contract$',
                                 'tests/nf01_semantic_family_runtime.cjs'],cwd=root,capture_output=True,text=True)
            self.assertEqual(node.returncode,0,node.stdout+node.stderr)
            probe="""
import json,sys
sys.path.insert(0,'tools')
import design_system
doc=json.load(open('examples/owned-component-families/design.json'))
source={'nodes':[],'edges':[],'componentFamilies':doc['componentFamilies']}
design=design_system._graph_to_family_design(source, source['componentFamilies'])
assert design['tokens']['color']['accent']['$value']=='#1e8a61'
assert design['components']['checkbox']['variants']['checked']['color']=='color.accent'
"""
            result=subprocess.run([sys.executable,'-B','-c',probe],cwd=root,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)


class FamilyProjectionTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        for path in (contract_tool.DATA,contract_tool.RUNTIME):
            (self.root/path).parent.mkdir()
            shutil.copyfile(ROOT/path,self.root/path)
        patcher=mock.patch.object(contract_tool,'ROOT',self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def command(self,*args):
        with mock.patch.object(sys,'argv',['component_family_contract.py',*args]):
            return contract_tool.main()

    def test_drift_fails_until_the_projection_is_written_again(self):
        self.assertEqual(self.command(),0)
        original=(self.root/contract_tool.RUNTIME).read_text()
        data=json.loads((self.root/contract_tool.DATA).read_text())
        data['native']['component']['width']=283
        (self.root/contract_tool.DATA).write_text(json.dumps(data))
        self.assertEqual(self.command(),1)
        self.assertEqual([row['code'] for row in contract_tool.check(self.root)],['family-authority-drift'])
        self.assertEqual((self.root/contract_tool.RUNTIME).read_text(),original)
        self.assertEqual(self.command('--write'),0)
        self.assertIn('"width": 283',(self.root/contract_tool.RUNTIME).read_text())

    def test_an_unknown_schema_or_lost_markers_are_refused(self):
        runtime=self.root/contract_tool.RUNTIME
        text=runtime.read_text()
        for broken in (text.replace(contract_tool.BEGIN,''),text+contract_tool.END):
            runtime.write_text(broken)
            with self.assertRaisesRegex(ValueError,'Expected one native component family projection'):
                self.command('--write')
            self.assertEqual(runtime.read_text(),broken)
        (self.root/contract_tool.DATA).write_text('{"schema":"other"}')
        with self.assertRaisesRegex(ValueError,'Unknown component family authority'):
            self.command()


if __name__=='__main__':
    unittest.main()
