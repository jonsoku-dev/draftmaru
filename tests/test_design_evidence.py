from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import design_evidence


class ClaimEvidence(unittest.TestCase):
    def test_inventory_is_not_a_binding_or_playback(self):
        data = {'adoption':dict(tokens_resolved=1,variables_created=1,consumers=[],collection_id='owned',
                                inventory=[dict(id='a',current=True)])}
        self.assertFalse(design_evidence.claims(data)['live'])
        data['adoption']['consumers'].append(dict(binding='a',linked=True,override=False))
        self.assertTrue(design_evidence.claims(data)['live'])
        data['prototype_flow']=dict(start='1:2',actions=[dict(current=False)])
        self.assertFalse(design_evidence.claims(data)['saved_reactions'])

    def test_actionable_layout_changes(self):
        row = dict(offset_x=0,offset_y=0,native_width=50,observed_width=100)
        for delta, expected in [({},'text-fitting'),({'offset_x':8},'position'),({'reason':'overlapping'},'overlap'),
                                 ({'reflowed':True},'wrapping'),({'reason':'taller'},'possible-clipping')]:
            self.assertEqual(design_evidence.drift_kind(dict(row,**delta)),expected)

    def test_unified_receipt_links_apply_and_read_and_rejects_tampering(self):
        import json
        import tempfile
        from unittest.mock import patch
        import figma_control
        import figma_workspace
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            directory=figma_control.state_dir(root)
            row=dict(kind='native-edit',key='design',revision='c'*64,fileKey='demo',pageId='1:2',
                     input_pins={'--plan':'a'*64})
            for index,mode in enumerate(('apply','read')):
                oid=str(index)*32
                data=dict(native_edit=dict(plan_sha256='a'*64,applied=mode=='apply',operation=mode),
                          fileKey='demo',pageId='1:2',prototype_flow=dict(start='2:2',actions=[dict(current=True)]))
                raw=json.dumps(data)
                path=directory/'readbacks'/(oid+'.json')
                figma_workspace.atomic(path,raw.encode())
                payload=dict(id=oid,claim_id='9'*32,session_id='signed-session',file_key='demo',page_id='1:2',revision='c'*64)
                digest=figma_workspace.digest(json.dumps(dict(payload,status='ok',readback_json=raw),
                    sort_keys=True,separators=(',',':')).encode())
                figma_control.save(directory,dict(payload,key='design',operation=mode,readback=str(path),state='ok',
                    phase_events=[dict(phase='native-started')],result_payload_sha256=digest,completed_at=100+index))
            setup=dict(plugin_id='12345',server_online=True,expected_generation='A',loaded_generation='A',
                       state='prepared',current_revision='c'*64)
            with patch.object(figma_control,'task',return_value=row), patch.object(figma_control,'prepared_status',return_value=setup):
                result=design_evidence.summarize(root,'1'*32,root/'output','0'*32)
                self.assertTrue(result['write'])
                self.assertTrue(result['readback']['checks']['saved_reactions'])
                self.assertEqual(result['present']['scenario'],'unverified')
                self.assertEqual(result['next_action'],'compare-evidence')
                figma_workspace.atomic(path,b'{}')
                with self.assertRaisesRegex(ValueError,'modified readback'):
                    design_evidence.summarize(root,'1'*32,root/'duplicate','0'*32)
