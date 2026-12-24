"""Mutate actual Design board colors, canvas sizing and the approved starter component identity."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import native_appearance


class NativeAppearanceTests(unittest.TestCase):
    def test_projection_refusals_and_the_committed_sources_are_current(self):
        result=subprocess.run([sys.executable,'-B',str(ROOT/'tools/native_appearance.py')],capture_output=True,text=True)
        self.assertEqual((result.returncode,result.stderr),(0,''))
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve()
            (root/'figma-bridge').mkdir()
            (root/'values.json').write_text(json.dumps({'a/b':[{'size':3}],'names':{'x':1,'y':2}}))
            helper=root/'figma-bridge/helper.js'
            block='/* native appearance: begin demo */\nold\n/* native appearance: end demo */'
            node={'source':'figma-bridge/helper.js','symbol':'DEMO','trackExisting':['size'],
                  'fields':{'size':{'source':'values.json','pointer':'/a~1b/0/size'},'names':{'source':'values.json','pointer':'/names','select':'keys'},'fixed':[1]}}
            def project(schema='figma-flow-native-appearance-v1',text='before\n'+block+'\nafter\n',**change):
                helper.write_text(text)
                (root/native_appearance.SOURCE).write_text(json.dumps({'schema':schema,'modules':{'demo':{**node,**change}}}))
                return list(native_appearance.projections(root))
            (path,_,expected),=project()
            self.assertEqual(path,Path('figma-bridge/helper.js'))
            self.assertIn('"size": 3',expected)
            self.assertIn('DEMO_SHA256',expected)
            self.assertTrue(expected.startswith('before\n') and expected.endswith('after\n') and 'old' not in expected)
            self.assertEqual(native_appearance.appearance('demo',root),{'size':3,'names':['x','y'],'fixed':[1]})
            for change,message in ((dict(schema='v0'),'Unknown native appearance schema'),
                    (dict(source='tools/helper.js'),'one standalone Figma helper'),(dict(symbol='demo'),'one standalone Figma helper'),
                    (dict(text='no block'),'Missing native appearance projection'),(dict(text=block+block),'Missing native appearance projection'),
                    (dict(fields={'n':{'source':'values.json','pointer':'/names','select':'values'}}),'Unknown native field selection'),
                    (dict(fields={'n':{'source':'values.json','pointer':'/a~1b','select':'keys'}}),'Unknown native field selection')):
                with self.subTest(change=change),self.assertRaisesRegex(ValueError,message):
                    project(**change)
            with self.assertRaises(ValueError):
                project(fields={'n':{'source':'../outside.json','pointer':'/x'}})


if __name__=='__main__':
    unittest.main()
