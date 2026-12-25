"""Cached fixture evidence only; no actual native acceptance claim."""
import contextlib
import copy
import io
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import specifications as api
import native_edit
from test_specification_contract import fixture


def readback():
    return {'fileKey':'file','pageId':'1:1','page_owner':'b'*64,'nodes':[
        {'id':'1:1','type':'PAGE'},
        {'id':'2:1','parentId':'1:1','type':'FRAME','name':'Deliver','semanticKey':'full.deliver','annotations':[{'label':'user note'},{'label':'[draftmaru:full.deliver] Legacy original','properties':[{'type':'width'}]}]},
        {'id':'3:1','parentId':'1:1','type':'FRAME','semanticKey':'design-note-board','layoutMode':'VERTICAL','itemSpacing':24,'designNoteBoard':{'pageId':'1:1','sourceHash':'b'*64}},
        {'id':'4:1','parentId':'3:1','type':'TEXT','fontSize':17,'semanticKey':'design-note-board:title','characters':'설명','hyperlink':None,'fontName':{'family':'Explicit','style':'Regular'}},
        {'id':'5:1','parentId':'3:1','type':'TEXT','fontSize':17,'semanticKey':'design-note-board:viewport|state|control','characters':'Legacy original','hyperlink':{'type':'NODE','value':'2:1'},'fontName':{'family':'Explicit','style':'Regular'}}]}


class SpecificationUpdate(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'graph.json';self.path.write_text(json.dumps(fixture()))
        self.raw=readback();self.note=api.compile_graph(self.path)[2][1]['id']
    def plan(self):return api.plan(self.path,self.raw,[self.note+'=full.deliver'])
    def after(self,plan):
        actual=copy.deepcopy(self.raw);row=plan['specifications']['targets'][0];target=actual['nodes'][1]
        target['specification']={'schema':'draftmaru-native-spec-v1','semantic_key':'full.deliver','target_id':'2:1','source_owner_hash':'b'*64,'specification':row['after'],'legacy_annotations':row['legacy_annotations'],'state':'applied'}
        target['annotations']=target['annotations'][:1]
        ref={'boardId':'3:1','textNodeId':'5:1','key':'viewport|state|control'}
        connected=api.connected_annotation_markdown(row['after'],'file',ref['textNodeId'])
        annotation={'labelMarkdown':connected['markdown']}
        target['annotations'].append(annotation)
        target['specification']['human_annotation']={'schema':'draftmaru-human-annotation-v1','index':1,
            'annotation':annotation,'board':ref,'url':connected['url']}
        actual['nodes'][4]['characters']=row['after']['title']+'\n'+row['after']['display_text']
        return actual
    def test_plan_recompiles_and_verifies_exact_actual_fields(self):
        plan=self.plan();self.assertEqual(plan['specifications']['targets'][0]['legacy_annotations'][0]['index'],1)
        self.assertTrue(api.verify(self.path,plan,self.after(plan))['passed'])
        rebound=self.after(plan);rebound['nodes'][4]['id']='99:1';rebound['nodes'][4]['semanticKey']='design-note-board:different-entry'
        self.assertFalse(api.verify(self.path,plan,rebound)['passed'])
        for mutate in [lambda r:r['nodes'][1]['specification']['specification'].update(meaning={}),lambda r:r['nodes'][1].update(semanticKey='wrong'),lambda r:r['nodes'][4].update(hyperlink={'type':'NODE','value':'7:1'}),lambda r:r['nodes'][4].update(characters='stale')]:
            actual=self.after(plan);mutate(actual)
            try:self.assertFalse(api.verify(self.path,plan,actual)['passed'])
            except ValueError:pass
    def test_no_suffix_guess_unknown_board_children_and_duplicate_fail(self):
        with self.assertRaises(ValueError):api.plan(self.path,self.raw)
        for mutate in [lambda r:r['nodes'].append(copy.deepcopy(r['nodes'][1])),lambda r:r['nodes'][2].update(designNoteBoard={'pageId':'1:1','sourceHash':'c'*64}),lambda r:r['nodes'][4].update(semanticKey='user'),lambda r:r['nodes'][1]['annotations'].append(copy.deepcopy(r['nodes'][1]['annotations'][1]))]:
            self.raw=readback();mutate(self.raw)
            with self.assertRaises(ValueError):self.plan()
    def test_variable_font_getter_is_preserved_and_validated_exactly(self):
        font={'family':'Noto Sans KR','style':'Regular','variationSettings':{'wght':400}}
        self.raw['nodes'][3]['fontName']=copy.deepcopy(font)
        self.raw['nodes'][4]['fontName']=copy.deepcopy(font)
        prepared=self.plan()
        self.assertEqual(prepared['specifications']['board']['font'],font)
        api.validate_update(prepared)
        self.raw['nodes'][4]['fontName']['variationSettings']['wght']=500
        with self.assertRaises(ValueError):self.plan()
        for bad in [
            {'family':'Noto Sans KR','style':'Regular','variationSettings':{'wght':float('nan')}},
            {'family':'Noto Sans KR','style':'Regular','variationSettings':{'bad-axis':400}},
            {'family':'Noto Sans KR','style':'Regular','variationSettings':{'wght':True}},
            {'family':'Noto Sans KR','style':'Regular','variationSettings':{'wght':10001}},
            {'family':'Noto Sans KR','style':'Regular','extra':'untrusted'},
        ]:
            self.raw=readback();self.raw['nodes'][3]['fontName']=copy.deepcopy(bad);self.raw['nodes'][4]['fontName']=copy.deepcopy(bad)
            with self.assertRaises(ValueError):self.plan()
        self.raw=readback();self.raw['nodes'][3]['fontName']=copy.deepcopy(font);self.raw['nodes'][4]['fontName']=copy.deepcopy(font)
        prepared=self.plan();prepared['specifications']['board']['font']['variationSettings']={'wght':float('nan')}
        with self.assertRaises(ValueError):api.validate_update(prepared)
    def test_new_graph_revision_invalidates_old_plan_and_caller_authored_after(self):
        prepared=self.plan();forged=copy.deepcopy(prepared);forged['specifications']['targets'][0]['after']['display_text']='plausible'
        with self.assertRaises(ValueError):native_edit.validate_plan(forged)
        graph=fixture();graph['nodes'][1]['annotation']['behavior']='새 목적지의 답장을 연다.';self.path.write_text(json.dumps(graph))
        with self.assertRaises(ValueError):native_edit.validate_plan(prepared)
        fresh=self.plan();self.assertNotEqual(prepared['specifications']['targets'][0]['after']['meaning_sha256'],fresh['specifications']['targets'][0]['after']['meaning_sha256'])
    def test_prepare_emits_private_nested_pins_and_same_protocol(self):
        prepared=self.plan();source=Path(self.temp.name)/'plan.json';source.write_text(json.dumps(prepared));out=Path(self.temp.name)/'prepared'
        native_edit.prepare(source,out)
        sidecar=json.loads((out/'source-inputs.json').read_text());self.assertEqual(sidecar['schema'],'draftmaru-source-pins-v1');self.assertEqual(sidecar['pins'][1],prepared['specifications']['source_graph'])
        self.assertEqual(stat.S_IMODE(out.stat().st_mode),0o700)
        self.assertEqual(stat.S_IMODE((out/'source-inputs.json').stat().st_mode),0o600)
        self.assertIn('nativeSpecificationApply',(out/'code.js').read_text())
        self.assertEqual(subprocess.run(['node','--check',str(out/'code.js')],capture_output=True).returncode,0)
        self.path.write_text(self.path.read_text()+' ')
        with self.assertRaises(ValueError):native_edit.prepare(source,Path(self.temp.name)/'stale')
    def test_v2_getter_replans_and_edited_human_text_fails(self):
        prepared=self.plan();self.raw=self.after(prepared)
        fresh=self.plan();self.assertEqual(fresh['specifications']['targets'][0]['legacy_annotations'],[])
        self.assertEqual(fresh['specifications']['targets'][0]['node_id'],'2:1')
        self.raw['nodes'][4]['characters']='user edited text'
        with self.assertRaises(ValueError):self.plan()
    def test_distinct_board_key_and_proven_unprefixed_legacy_annotation(self):
        plan=self.plan();self.raw['nodes'][4]['characters']='Deliver · viewport|state|control\nLegacy original\n화면·조작으로 이동'
        self.raw['nodes'][1]['annotations']=[{'label':'keep this note'},{'label':'Legacy original','labelMarkdown':'**Legacy original**'}]
        self.raw['nodes'][1]['declared_metadata']={'annotation_mode':'native','semantic_id':'full.deliver'}
        self.raw['nodes'][0]['declared_metadata']={'source_sha256':'b'*64}
        plan=self.plan();self.assertEqual(plan['specifications']['targets'][0]['legacy_annotations'][0]['index'],1)
        self.assertTrue(api.verify(self.path,plan,self.after(plan))['passed'])
        unsafe=copy.deepcopy(self.raw);unsafe['nodes'][1]['declared_metadata']={}
        with self.assertRaises(ValueError):api.plan(self.path,unsafe,[self.note+'=full.deliver'])
        partial=copy.deepcopy(self.raw);partial['nodes'][1]['annotations']=[{'label':'Legacy'}]
        self.assertEqual(api.plan(self.path,partial,[self.note+'=full.deliver'])['specifications']['targets'][0]['legacy_annotations'],[])
    def test_archived_unprefixed_annotation_reappearing_conflicts(self):
        plan=self.plan();actual=self.after(plan)
        archived=actual['nodes'][1]['specification']['legacy_annotations'][0]['annotation']
        actual['nodes'][1]['annotations'].append(archived)
        with self.assertRaises(ValueError):api.plan(self.path,actual,[self.note+'=full.deliver'])
    def test_export_and_flat_general_tree_normalization(self):
        out=Path(self.temp.name)/'export'
        with patch.object(api, 'render_screen_spec', side_effect=OSError('No space left on device')), self.assertRaisesRegex(OSError, 'No space left'):
            api.export(self.path, out)
        self.assertFalse(out.exists())
        api.export(self.path,out)
        self.assertTrue((out/'screen-spec.md').exists())
        raw=self.raw;page=copy.deepcopy(raw['nodes'][0]);page['children']=copy.deepcopy(raw['nodes'][1:3]);page['children'][1]['children']=copy.deepcopy(raw['nodes'][3:]);page['declared_metadata']={'source_sha256':'b'*64}
        for node in [*page['children'],*page['children'][1]['children']]:
            if 'semanticKey' in node: node['semantic_id']=node.pop('semanticKey')
        general={'fileKey':'file','pages':[page]}
        self.assertEqual(api.plan(self.path,general,[self.note+'=full.deliver'])['page_id'],'1:1')
    def test_unusable_readback_is_refused_with_the_failing_part(self):
        node=lambda i,**changes:lambda r:r['nodes'][i].update(changes)
        text={'id':'6:1','parentId':'3:1','type':'TEXT','fontSize':17,'characters':'x','hyperlink':None,'fontName':{'family':'Explicit','style':'Regular'}}
        def twin(**changes):
            return lambda r:r['nodes'].append({**r['nodes'][4],'id':'6:1',**changes})
        cases={
            'conflicting observed native semantic identities':[node(1,key='other')],
            'actual snapshot file/page identity':[lambda r:r.update(fileKey='a/b'),lambda r:r.update(pageId='page')],
            'one existing owned board':[node(2,semanticKey='elsewhere'),lambda r:r['nodes'].append({**r['nodes'][2],'id':'9:1'})],
            'actual visible vertical board':[node(2,visible=False),node(2,layoutMode='NONE'),node(2,itemSpacing=0)],
            'known immutable page/board ownership':[node(2,designNoteBoard=None),lambda r:r.pop('page_owner') and r['nodes'][2].pop('designNoteBoard')],
            'visible readable board text':[node(3,fontSize=12),node(4,visible=False)],
            'actual board target hyperlink required':[node(4,hyperlink=None),node(4,hyperlink={'type':'URL','value':'https://example.test'})],
            'hyperlink target outside page':[node(1,parentId='0:1'),node(4,hyperlink={'type':'NODE','value':'8:8'})],
            'unknown board child semantic/link binding':[lambda r:r['nodes'][1].pop('semanticKey')],
            'unique existing board entries':[twin(),lambda r:r['nodes'].__delitem__(slice(3,5))],
            'uniform observed board font':[node(4,fontName={'family':' ','style':'Regular'}),lambda r:[r['nodes'][i].update(fontName={'family':'','style':'Regular'}) for i in (3,4)]],
            'exact board entry/link required':[twin(semanticKey='design-note-board:second'),lambda r:r['nodes'].pop(4)],
            'annotations/private metadata unavailable':[node(1,specification_status='invalid'),node(1,annotations=None)],
        }
        for message,changes in cases.items():
            for index,change in enumerate(changes):
                with self.subTest(message=message,index=index):
                    self.raw=readback()
                    if message.startswith('known') and index==0:self.raw.pop('page_owner')
                    change(self.raw)
                    if message=='known immutable page/board ownership' and index==0:self.raw['nodes'][2]['designNoteBoard']='owner'
                    with self.assertRaisesRegex(ValueError,message):self.plan()
    def test_page_owner_covers_a_board_written_without_its_own_record(self):
        self.raw['nodes'][2].pop('designNoteBoard')
        self.assertEqual({'pageId':'1:1','sourceHash':'b'*64},self.plan()['specifications']['board']['owner'])
    def test_targets_must_name_one_known_note_each(self):
        for targets,message in (([self.note],'NOTE_ID=NATIVE_SEMANTIC_KEY'),([self.note+'=a',self.note+'=b'],'NOTE_ID=NATIVE_SEMANTIC_KEY'),
                                (['none=full.deliver'],'unknown graph note id')):
            with self.subTest(targets=targets),self.assertRaisesRegex(ValueError,message):api.plan(self.path,self.raw,targets)
    def test_edited_plan_is_refused_at_the_edited_field(self):
        plan=self.plan();applied=self.after(plan);self.raw=applied;replan=self.plan();self.raw=readback()
        row=lambda **changes:lambda v:v['targets'][0].update(changes)
        entry=lambda **changes:lambda v:v['board']['entries'][1].update(changes)
        proof={'annotation_mode':'native','semantic_id':'full.deliver','page_source_sha256':'b'*64,'target_name':'Deliver','legacy_body':'x'}
        cases=[(plan,lambda v:v.update(extra=1),'exact specifications contract'),
            (plan,lambda v:v['source_graph'].update(path='graph.json'),'absolute source graph pin'),
            (plan,lambda v:v['source_graph'].update(sha256='0'*64),'source graph changed'),
            (plan,lambda v:v['board']['owner'].update(pageId='2:2'),'exact owned board snapshot'),
            (plan,lambda v:v.update(targets=[]),'1–32 specification targets'),
            (plan,lambda v:v['board'].update(node_id='board'),'valid board identity'),
            (plan,entry(key='other:title'),'unique exact board child'),
            (plan,entry(textNodeId='4:1'),'unique exact board child'),
            (plan,entry(hyperlink=None),'exact board child native hyperlink'),
            (plan,lambda v:v['targets'].append(v['targets'][0]),'unique exact specification targets'),
            (plan,row(semantic_key=' '),'unique full native semantic keys'),
            (plan,lambda v:v['targets'][0]['before'].pop('annotations'),'metadata/annotation before snapshots'),
            (plan,lambda v:v['targets'][0]['before'].update(specification=[]),'valid previous private specification'),
            (replan,lambda v:v['targets'][0]['before']['specification'].update(semantic_key='other'),'invalid previous private specification'),
            (replan,entry(hyperlink={'type':'NODE','value':'7:7'}),'one exact connected specification entry'),
            (plan,entry(hyperlink={'type':'NODE','value':'7:7'}),'exact existing display binding'),
            (plan,row(legacy_proof={**proof,'annotation_mode':'legacy'}),'exact private legacy ownership proof'),
            (plan,row(legacy_proof=proof),'unique exact unprefixed legacy slot'),
            (replan,lambda v:v['targets'][0]['before']['annotations'].append({'label':'[draftmaru:full.deliver] back'}),'unexpected legacy annotation'),
            (plan,row(legacy_annotations=[]),'exact unique legacy slot archive')]
        for source,change,message in cases:
            with self.subTest(message=message):
                edited=copy.deepcopy(source);change(edited['specifications'])
                with self.assertRaisesRegex(ValueError,message):api.validate_update(edited)
    def test_verify_names_each_difference_on_the_canvas(self):
        plan=self.plan();good=self.after(plan)
        node=lambda **changes:lambda r:r['nodes'][1].update(changes)
        for change,message in (
                (lambda r:r.update(fileKey='other'),'actual file/page/board ownership differs'),
                (node(semanticKey='wrong'),'actual target semantic key differs from plan'),
                (lambda r:r['nodes'][1]['specification'].update(legacy_annotations=[]),'private legacy archive differs'),
                (lambda r:r['nodes'][1]['annotations'].append({'label':'[draftmaru:full.deliver] back'}),'owned legacy annotation remains on artwork'),
                (lambda r:r['nodes'][1]['annotations'].pop(0),'user annotations or legacy removal differ'),
                (lambda r:r['nodes'][4].update(characters='stale'),'actual display text/link differs'),
                (lambda r:r['nodes'][3].update(characters='other title'),'actual board child identity or display differs')):
            with self.subTest(message=message):
                actual=copy.deepcopy(good);change(actual)
                report=api.verify(self.path,plan,actual)
                self.assertFalse(report['passed']);self.assertIn(message,report['errors'])
        copied=Path(self.temp.name)/'copy.json';copied.write_bytes(self.path.read_bytes())
        with self.assertRaisesRegex(ValueError,'verification graph differs'):api.verify(copied,plan,good)
    def test_verify_finds_a_target_moved_off_the_page(self):
        plan=self.plan();actual=self.after(plan)
        actual['nodes'][1]['parentId']='9:9'
        actual['nodes'].append({'id':'7:1','parentId':'1:1','type':'FRAME','semanticKey':'other'})
        actual['nodes'][3]['hyperlink'],actual['nodes'][4]['hyperlink']={'type':'NODE','value':'2:1'},{'type':'NODE','value':'7:1'}
        self.assertIn('actual target is outside prepared page',api.verify(self.path,plan,actual)['errors'])
    def test_second_revision_replaces_the_note_in_its_place(self):
        self.raw=self.after(self.plan());self.raw['nodes'][1]['annotations'].reverse()
        self.raw['nodes'][1]['specification']['human_annotation']['index']=0
        plan=self.plan();actual=copy.deepcopy(self.raw)
        report=api.verify(self.path,plan,actual)
        self.assertEqual([],report['errors']);self.assertTrue(report['passed'])
    def test_legacy_owner_metadata_is_checked_again_after_the_update(self):
        self.raw['nodes'][4]['characters']='Deliver · viewport|state|control\nLegacy original\n화면·조작으로 이동'
        self.raw['nodes'][1].update(annotations=[{'label':'keep'},{'label':'Legacy original'}],declared_metadata={'annotation_mode':'native','semantic_id':'full.deliver'})
        self.raw['nodes'][0]['declared_metadata']={'source_sha256':'b'*64}
        plan=self.plan();actual=self.after(plan);actual['nodes'][1]['name']='Renamed'
        self.assertIn('actual private import legacy ownership proof differs',api.verify(self.path,plan,actual)['errors'])
        plan['specifications']['targets'][0]['before']['annotations'][1]['label']=plan['specifications']['targets'][0]['legacy_annotations'][0]['annotation']['label']='[draftmaru:full.deliver] x'
        with self.assertRaisesRegex(ValueError,'unique exact unprefixed legacy slot'):api.validate_update(plan)
    def test_a_legacy_label_that_names_another_owner_is_not_adopted(self):
        self.raw['nodes'][4]['characters']='Deliver · viewport|state|control\n[draftmaru:full.other] x\n화면·조작으로 이동'
        self.raw['nodes'][1].update(annotations=[{'label':'[draftmaru:full.other] x'}],declared_metadata={'annotation_mode':'native','semantic_id':'full.deliver'})
        self.raw['nodes'][0]['declared_metadata']={'source_sha256':'b'*64}
        with self.assertRaisesRegex(ValueError,'names another owner'):self.plan()
    def test_command_line_exports_plans_and_verifies(self):
        root=Path(self.temp.name);saved=root/'readback.json';saved.write_text(json.dumps(self.raw));out=root/'plan.json'
        def run(*argv):
            stream=io.StringIO()
            with patch.object(sys,'argv',['specifications.py',*map(str,argv)]),contextlib.redirect_stdout(stream):code=api.main()
            return code,json.loads(stream.getvalue())
        code,exported=run('export','--graph',self.path,'--out',root/'export')
        self.assertEqual((0,[s['id'] for s in exported['specifications']]),(code,json.loads((root/'export/contract.json').read_text())['specification_ids']))
        planning=('plan','--graph',self.path,'--readback',saved,'--target',self.note+'=full.deliver','--out',out)
        code,plan=run(*planning)
        self.assertEqual((0,plan),(code,json.loads(out.read_text())));self.assertEqual(0o600,stat.S_IMODE(out.stat().st_mode))
        code,blocked=run(*planning)
        self.assertEqual((1,'blocked'),(code,blocked['status']));self.assertIn('exists',blocked['error'])
        checking=('verify','--graph',self.path,'--readback',saved,'--plan',out)
        code,report=run(*checking);self.assertEqual((1,False),(code,report['passed']))
        saved.write_text(json.dumps(self.after(plan)))
        code,report=run(*checking);self.assertEqual((0,True),(code,report['passed']))

if __name__=='__main__':unittest.main()
