"""The installable inspection limits its receiver surface and binds the actual audit keys."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import design_api_inspect as inspect


class ServiceInspectionTest(unittest.TestCase):
    def test_project_is_private_design_only_and_graph_pinned(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory).resolve() / 'specimen'
            receipt = inspect.prepare(target, 'SampleDesignFile', '2:1', '123456')
            graph = json.loads((target / 'graph.json').read_bytes())
            self.assertEqual(receipt['graph_sha256'], hashlib.sha256((target/'graph.json').read_bytes()).hexdigest())
            self.assertEqual(receipt['selected_members'], len(graph['edges']))
            nodes = [n for n in graph['nodes'] if n['type'] == 'figma']
            self.assertEqual(len(nodes), len({n['id'] for n in nodes}))
            self.assertTrue(all(n['status'] == 'planned' for n in nodes))
            manifest = json.loads((target/'manifest.json').read_bytes())
            self.assertEqual(manifest['editorType'], ['figma'])
            self.assertEqual(manifest['networkAccess']['allowedDomains'], ['none'])
            if os.name == 'posix':
                self.assertEqual((target/'code.js').stat().st_mode & 0o777, 0o600)
            script = (target/'code.js').read_text()
            self.assertIn(receipt['graph_sha256'], script)
            self.assertNotIn('SampleDesignFile', json.dumps(graph))
            subprocess.run(['node','--check',str(target/'code.js')],check=True)
            with self.assertRaisesRegex(ValueError, 'new'):
                inspect.prepare(target, 'SampleDesignFile', '2:1', '123456')

    def test_wrong_page_is_rejected_before_touching_the_document(self):
        fixture = ROOT/'library/figma-recipes/inspection/services.js'
        js = """const fs=require('node:fs'),vm=require('node:vm');
const c=vm.createContext({});vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const api={currentPage:{id:'2:1'},editorType:'figma',fileKey:'fixture'};
c.inspectDesignServices(api,{file:'fixture',page:'4:2'}).then(()=>process.exit(1)).catch(e=>{
 if(!String(e).includes('admitted by the inspection graph'))process.exit(1);});"""
        subprocess.run(['node', '-e', js, str(fixture)], check=True)

    def test_a_wrong_target_or_a_changed_audit_writes_nothing(self):
        inventory = inspect.api_priority.build(include_public_overlays=True)
        policy = json.loads((inspect.RECIPE / 'members.json').read_bytes())
        owner = next(iter(policy))
        name = next(iter(policy[owner].values()))[0]
        without = {'rows': [row for row in inventory['rows'] if (row['owner'], row['name']) != (owner, name)]}
        one_id = {'rows': [dict(row, api_member_id='member:same') for row in inventory['rows']]}
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory).resolve() / 'specimen'
            for file_key, page, plugin, rows, message in [
                    ('no spaces', '2:1', '1', inventory, 'file key'), ('SampleDesignFile', '2', '1', inventory, 'page ID'),
                    ('SampleDesignFile', '2:1', 'mine', inventory, 'plugin ID'),
                    ('SampleDesignFile', '2:1', '1', without, f'for {owner}.{name}, found 0'),
                    ('SampleDesignFile', '2:1', '1', one_id, 'Duplicate inspection member')]:
                with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                    inspect.prepare(target, file_key, page, plugin, inventory=rows)
                self.assertFalse(target.exists())

    def test_the_command_reports_the_new_project_or_the_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory).resolve() / 'specimen'
            command = [sys.executable, '-B', str(ROOT / 'tools/design_api_inspect.py'), '--file-key', 'SampleDesignFile',
                       '--page-id', '2:1', '--out', str(target), '--plugin-id']
            wrong = subprocess.run([*command, 'mine'], text=True, capture_output=True)
            self.assertEqual((wrong.returncode, wrong.stdout), (1, ''))
            self.assertEqual(wrong.stderr, 'Supply the development plugin ID issued by Figma.\n')
            done = subprocess.run([*command, '123456'], text=True, capture_output=True, check=True)
            report = json.loads(done.stdout)
            self.assertEqual(report['output'], str(target))
            self.assertEqual(json.loads((target / 'manifest.json').read_bytes())['id'], '123456')


if __name__ == '__main__':
    unittest.main()
