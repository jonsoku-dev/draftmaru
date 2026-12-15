const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {join}=require('node:path');

async function exercise(){
  const env=vm.createContext({NATIVE_EDIT_PLAN_SCHEMA:'plan', NATIVE_EDIT_SHA256:'pin'});
  for(const name of ['native_edit','design_adoption']){
    vm.runInContext(fs.readFileSync(join(__dirname,'../figma-bridge/'+name+'.js'),'utf8'), env);
  }
  for (const reject of [false,true]) {
    const page={id:'1:1',type:'PAGE',flowStartingPoints:[]};
    const start={id:'1:2',type:'FRAME',parent:page},end={id:'1:3',type:'FRAME',parent:page};
    const source={id:'1:4',parent:start,reactions:[],getPluginData:()=>'',setPluginData(){},
      async setReactionsAsync(rows){
        this.reactions=structuredClone(rows);
        this.reactions[0].actions[0].destinationId='1:5';
        if(reject)throw Error('Late setter failure');
      }};
    const figma={fileKey:'demo',currentPage:page,getNodeByIdAsync:async id=>[start,end,source].find(n=>n.id===id)};
    const plan={schema:'plan',file_key:'demo',page_id:page.id,prototype_flow:{
      key:'demo',label:'검토',start:start.id,frames:[start.id,end.id],
      actions:[{action:'NAVIGATE',frame:start.id,source:source.id,target:end.id,before:[]}]}};
    await assert.rejects(env.runNativeEdit(figma,plan,'apply'),error=>{
      assert.match(error.message,reject?/Late setter failure/:/Reaction getter differs/);
      assert.equal(error.readback?.status,'rollback-conflict','missing persisted rollback conflict');
      const [row]=error.readback.rollback_conflicts;
      assert.equal(row.node_id,source.id);
      assert.equal(row.observed[0].actions[0].destinationId,'1:5');
      assert.equal(error.readback.native_edit.applied,false);
      assert.equal(error.readback.native_edit.plan_sha256,'pin');
      return true;
    });
    assert.equal(source.reactions[0].actions[0].destinationId,'1:5');
  }
}
module.exports=exercise;
if(require.main===module)exercise();
