import base64
import contextlib
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import design_evidence
import figma_control
import figma_workspace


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

    def test_component_lab_and_platform_claims_count_only_what_was_read(self):
        lab={'variants':[{'id':'m1','name':'Variant=Primary'},{'id':'m2','name':'Label'}],'live_bindings':True,
             'instances':[{'main':'m1','ancestors':['card']},{'main':'m2','ancestors':[]}]}
        review={'status':'needs-review','conflicts':['tap area'],'revalidate':True,'evidence':{'ios':{'result':'observed'}}}
        result=design_evidence.claims({'component_lab':lab,'platform_review':review})
        self.assertEqual(result,{'masters':2,'variants':1,'nested':1,'main_links':True,'live_bindings':True,
                                 'status':'needs-review','conflicts':1,'revalidate':True,'attached':{'ios':'observed'}})
        lab['instances'][1]['main']='detached'
        self.assertFalse(design_evidence.claims({'component_lab':lab})['main_links'])
        self.assertEqual(design_evidence.drift_kind({'native_width':120,'observed_width':100}),'review-width')
        self.assertRaises(AttributeError,getattr,design_evidence,'unknown')


class ReceiptEvidence(unittest.TestCase):
    SETUP=dict(plugin_id='12345',server_online=True,expected_generation='A',loaded_generation='A',state='prepared',current_revision='c'*64)

    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        self.directory=figma_control.state_dir(self.root)
        self.row=dict(kind='native-edit',key='design',revision='c'*64,fileKey='demo',pageId='1:2',input_pins={'--plan':'a'*64})
        for name in ('task','prepared_status'):
            mocked=patch.object(figma_control,name,return_value=self.row if name=='task' else self.SETUP)
            setattr(self,name,mocked.start())
            self.addCleanup(mocked.stop)

    def receipt(self,oid,mode='read',state='ok',at=100,extra=None,**changes):
        data=dict(native_edit=dict(plan_sha256='a'*64,applied=mode=='apply',operation=mode),fileKey='demo',pageId='1:2',**(extra or {}))
        raw=json.dumps(data)
        path=self.directory/'readbacks'/(oid+'.json')
        figma_workspace.atomic(path,raw.encode())
        payload=dict(id=oid,claim_id='9'*32,session_id='signed-session',file_key='demo',page_id='1:2',revision='c'*64)
        payload.update({k:v for k,v in changes.items() if k in payload})
        signed=dict(payload,status=state,readback_json=raw,**({'change_fence':changes['change_fence']} if 'change_fence' in changes else {}))
        digest=figma_workspace.digest(json.dumps(signed,sort_keys=True,separators=(',',':')).encode())
        figma_control.save(self.directory,dict(payload,key='design',operation=mode,readback=str(path),state=state,
            phase_events=[dict(phase='native-started')],result_payload_sha256=digest,completed_at=at,
            **({'change_fence':changes['change_fence']} if 'change_fence' in changes else {})))
        return oid

    def summarize(self,*ids,out='out'):
        return design_evidence.summarize(self.root,ids[0],self.root/out,*ids[1:])

    def test_screens_are_attached_and_the_one_with_most_open_drifts_comes_first(self):
        png=b'\x89PNG\r\n\x1a\n'+b'pixels'
        fits=dict(offset_x=0,offset_y=0,native_width=50,observed_width=100)
        screens=[dict(screen_id='calm',layout_drifts=[fits]),
                 dict(screen_id='busy',layout_drifts=[fits,dict(fits,offset_x=9)],
                      preview=dict(mimeType='image/png',data=base64.b64encode(png).decode()))]
        read=self.receipt('1'*32,extra=dict(web_design=dict(screens=screens)),change_fence='fence-1')
        self.prepared_status.return_value=dict(self.SETUP,state='offline',next_action='start-server')
        result=self.summarize(read)
        self.assertEqual([(r['screen'],r['text_fitting'],r['review']) for r in result['rendered']],[('busy',1,['position']),('calm',1,[])])
        self.assertEqual((self.root/'out'/result['rendered'][0]['attachment']).read_bytes(),png)
        self.assertEqual(result['next_action'],'start-server')
        self.assertEqual(json.loads((self.root/'out/manifest.json').read_text()),result)
        for preview in (dict(mimeType='image/jpeg',data=base64.b64encode(png).decode()),dict(mimeType='image/png',data=base64.b64encode(b'GIF').decode())):
            broken=self.receipt('2'*32,extra=dict(web_design=dict(screens=[dict(preview=preview)])))
            with self.subTest(preview=preview),self.assertRaisesRegex(ValueError,'Malformed preview'):
                self.summarize(broken,out='bad-'+preview['mimeType'].replace('/','-'))

    def test_only_a_finished_operation_of_the_same_task_and_plan_counts(self):
        read=self.receipt('1'*32)
        with self.assertRaisesRegex(ValueError,'Exact operation required'):
            self.summarize('../'+read)
        self.task.return_value=dict(self.row,kind='discover')
        with self.assertRaisesRegex(ValueError,'admitted native-edit task'):
            self.summarize(read)
        for change in (dict(pageId='9:9'),dict(input_pins={'--plan':'b'*64})):
            self.task.return_value=dict(self.row,**change)
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'Wrong task, scope or plan'):
                self.summarize(read)
        self.task.return_value=self.row
        with self.assertRaisesRegex(ValueError,'Expected a terminal ok readback'):
            self.summarize(self.receipt('3'*32,state='error'))
        receipt=self.directory/'receipts'/(read+'.json')
        figma_workspace.atomic(receipt,json.dumps(dict(json.loads(receipt.read_text()),completed_at=1)).encode())
        with self.assertRaisesRegex(ValueError,'receipt differs'):
            self.summarize(read)
        self.assertFalse((self.root/'out').exists())

    def test_the_named_write_must_be_an_earlier_apply_of_the_same_revision(self):
        read=self.receipt('1'*32,at=100)
        for name,write in (('later',self.receipt('2'*32,'apply',at=200)),('read',self.receipt('3'*32,at=50)),
                           ('revision',self.receipt('4'*32,'apply',at=50,revision='d'*64))):
            with self.subTest(name),self.assertRaisesRegex(ValueError,'share task, scope and revision'):
                self.summarize(read,write)
        self.assertFalse((self.root/'out').exists())

    def test_command_checks_the_workspace_and_prints_the_manifest(self):
        read=self.receipt('1'*32)
        argv=['design_evidence.py','--workspace',str(self.root),'--id',read,'--out',str(self.root/'out')]
        output=io.StringIO()
        with patch.object(sys,'argv',argv),patch.object(figma_control,'require_work_current') as current,contextlib.redirect_stdout(output):
            runpy.run_path(design_evidence.__file__,run_name='__main__')
        current.assert_called_once_with(self.root)
        self.assertEqual(json.loads(output.getvalue()),json.loads((self.root/'out/manifest.json').read_text()))
