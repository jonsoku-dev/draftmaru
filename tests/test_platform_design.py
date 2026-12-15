import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'tests'))
import figma_control
import figma_workspace
from metrics_hub_cleanup import register_metrics_hub_cleanup
import native_edit
from platform_contract import adoption, clicks, variables
import platform_design
from platform_verify import GRAPH


class PlatformDesign(unittest.TestCase):
    def test_frozen_admissions(self):
        clicks()
        variables()

    def test_boundaries(self):
        for change, reason in [
            (lambda d: d['bindings'][0].update(field='cornerRadius'), 'borderRadius'),
            (lambda d: d['modes']['Dark'].pop('accent'), 'set differs'),
            (lambda d: d['modes']['Light']['action'].update({'$value':'{action}'}), 'cyclic'),
            (lambda d: d['modes']['Light']['action'].update({'$type':'string'}), 'Expected color'),
            (lambda d: d['bindings'][0].update(token='radius'), 'COLOR'),
            (lambda d: d['bindings'][0].update(node='unsafe'), 'instance IDs')]:
            plan = adoption()
            change(plan['adoption'])
            with self.assertRaisesRegex(ValueError, reason):
                native_edit.validate_plan(plan)

    def test_private_signed_workspace_reuses_inputs_and_refuses_wrong_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root/'workspace'
            register_metrics_hub_cleanup(self,target)
            manifest = root/'fixture.json'
            manifest.write_text('{"id":"123456789"}')
            figma_workspace.init(target, manifest)
            path = root/'plan.json'
            plan = adoption()
            path.write_text(json.dumps(plan))
            def prepare(**kwargs):
                return figma_workspace.prepare(target,'adopt','Verify bindings','native-edit',
                    ['--plan', str(path)], thread_id='12345678-abcd-4abc-9abc-123456789abc', **kwargs)
            first = prepare()
            row = figma_workspace.current(target,repair=False)['tasks'][0]
            self.assertEqual((row['fileKey'],row['pageId'],row['revision']),('demo','1:1',first['revision']))
            source = figma_workspace.task_artifacts(target,row)/'code.js'
            subprocess.run(['node','--check',str(source)],check=True)
            state = figma_control.prepared_status(target,'adopt','0'*64)
            self.assertEqual((state['state'],state['current_revision'],state['write']),('revision-mismatch',row['revision'],'not-attempted'))
            self.assertEqual(figma_control.prepared_status(target,'absent','0'*64)['state'],'missing-key')
            self.assertEqual(figma_control.prepared_status(target,'adopt',row['revision'])['state'],'offline')
            old = figma_workspace.current(target,repair=False)
            figma_workspace.refresh(target)
            current = figma_workspace.current(target,repair=False)
            self.assertEqual(old['plugin_id'],current['plugin_id'])
            self.assertNotEqual(old['generation'],current['generation'])
            ready = dict(plugin_id=current['plugin_id'],server_running=True,workspace_initialized=True,
                         plugin_connected=True,ready_for_work=True)
            with patch.object(figma_control,'setup_status',return_value=ready), \
                    patch.object(figma_control.local_endpoint,'probe_workspace',side_effect=[
                        {'observed_native':old['runtime']},{'observed_native':current['runtime']}]):
                waiting = figma_control.prepared_status(target,'adopt',row['revision'])
                self.assertEqual(waiting['state'],'awaiting-runtime')
                self.assertNotEqual(waiting['expected_generation'],waiting['loaded_generation'])
                restored = figma_control.prepared_status(target,'adopt',row['revision'])
                self.assertEqual(restored['state'],'prepared')
                self.assertEqual(restored['write'],'not-attempted')
            command = dict(key='adopt',revision=row['revision'],operation='apply',file_key='demo',page_id='1:1')
            self.assertEqual(figma_control.task(target,command)['revision'],row['revision'])
            for override,reason in [({'key':'missing'},'Missing prepared'),({'revision':'0'*64},'revision mismatch'),
                                    ({'page_id':'1:2'},'scope differs')]:
                with self.assertRaisesRegex(ValueError,reason):
                    figma_control.task(target,{**command,**override})
            with self.assertRaises(ValueError):
                prepare(replace_expected='0'*64)
            self.assertEqual(figma_workspace.current(target,repair=False)['tasks'][0]['revision'],row['revision'])
            plan['adoption']['bindings'][1]['before'] = 10
            path.write_text(json.dumps(plan))
            with self.assertRaises(ValueError):
                figma_control.task(target,command)
            replacement = prepare(replace_expected=row['revision'])
            self.assertNotEqual(replacement['revision'],row['revision'])
            with self.assertRaisesRegex(ValueError,'revision mismatch'):
                figma_control.task(target,command)

    def test_projection_and_revision(self):
        graph = json.loads(GRAPH.read_text())
        for spec in graph['platforms'].values():
            spec.pop('tokens',None)
        graph['platforms']['ios']['tokens']={'accent':'#123456'}
        computed = platform_design.projection(graph)
        self.assertEqual(computed['platforms']['ios']['tokens']['accent'],'#123456')
        self.assertEqual(computed['platforms']['web']['tokens']['accent'],graph['shared']['tokens']['accent'])
        source = dict(path=str(GRAPH),sha256=hashlib.sha256(GRAPH.read_bytes()).hexdigest())
        payload = dict(graph=source, approved=None, large=True, runs=[])
        self.assertEqual(platform_design.compile_review(payload)['plan'],'BOOK-1')
        source['sha256']='a'*64
        with self.assertRaisesRegex(ValueError,'Recheck'):
            platform_design.compile_review(payload)
