const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

function fixture() {
  const env = vm.createContext({NATIVE_EDIT_PLAN_SCHEMA:'plan', NATIVE_EDIT_SHA256:'pin'});
  for (const module of ['native_edit','design_adoption']) {
    vm.runInContext(fs.readFileSync(join(__dirname,'../figma-bridge/'+module+'.js'),'utf8'),env);
  }
  const page = {id:'1:1',type:'PAGE',flowStartingPoints:[{nodeId:'1:2',name:'Original'}]};
  const start = {id:'1:2',type:'FRAME',parent:page}, end = {id:'1:3',type:'FRAME',parent:page};
  const source = {id:'1:4',parent:start,reactions:[],owner:'',writes:0,
    getPluginData(){return this.owner;}, setPluginData(key,value){this.owner=value;},
    async setReactionsAsync(rows) {
      this.writes++;
      this.reactions=structuredClone(rows);
      if (rows.length) {
        const action=this.reactions[0].actions[0];
        action.resetVideoPosition=false;
        this.reactions[0].action=action;
      }
    }};
  const figma = {fileKey:'demo',currentPage:page,async getNodeByIdAsync(id) {
    if (id===page.id) throw Error('Final discovery failed');
    return [start,end,source].find(n=>n.id===id);
  }};
  const flow = {key:'demo',label:'Demo',start:start.id,frames:[start.id,end.id],
    actions:[{frame:start.id,source:source.id,action:'NAVIGATE',target:end.id,before:[]}]};
  const plan = {schema:'plan',file_key:'demo',page_id:page.id,prototype_flow:flow};
  return {env,figma,plan,source,flow};
}

test('final read failure restores the observed reactions and original owner',async()=>{
  const {env,figma,plan,source}=fixture();
  await assert.rejects(env.runNativeEdit(figma,plan,'apply'),error=>{
    assert.match(error.message,/Final discovery failed/);
    assert.equal(error.readback?.status,'rolled-back','post-write discovery left the click installed');
    assert.equal(error.readback.native_edit.applied,false);
    return true;
  });
  assert.equal(source.writes,2);
  assert.deepEqual(source.reactions,[]);
  assert.equal(source.owner,'');
});

test('restore a proven orphan once, preserving a changed action or owner',async()=>{
  for (const drift of ['none','target','owner']) {
    const {env,figma,plan,source,flow}=fixture();
    await source.setReactionsAsync([{trigger:{type:'ON_CLICK'},actions:[
      {type:'NODE',navigation:'NAVIGATE',destinationId:'1:3',transition:null}
    ]}]);
    flow.recovery={observed:structuredClone(source.reactions)};
    if (drift==='target') source.reactions[0].actions[0].destinationId='1:9';
    if (drift==='owner') source.owner='other';
    const run=()=>env.designPrototype(figma,plan,'apply');
    if (drift==='none') {
      assert.equal((await run()).restored,true);
      assert.deepEqual(source.reactions,[]);
      assert.equal((await run()).changed,false);
      assert.equal(source.writes,2);
    } else {
      const before=structuredClone(source.reactions);
      await assert.rejects(run(),error=>error.readback?.status==='rollback-conflict');
      assert.deepEqual(source.reactions,before);
      assert.equal(source.writes,1);
    }
  }
});
