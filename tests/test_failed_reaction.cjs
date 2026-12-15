const assert = require('node:assert/strict');
const fs = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

async function check() {
  const env = vm.createContext({NATIVE_EDIT_PLAN_SCHEMA:'plan', NATIVE_EDIT_SHA256:'pin'});
  for (const name of ['native_edit','design_adoption']) {
    vm.runInContext(fs.readFileSync(join(__dirname,'../figma-bridge/'+name+'.js'),'utf8'),env);
  }
  const page = {id:'1:1',type:'PAGE',flowStartingPoints:[{nodeId:'1:2',name:'Original'}]};
  const frame = {id:'1:2',type:'FRAME',parent:page};
  const drag = {trigger:{type:'ON_DRAG'},actions:[{type:'BACK'}]};
  const button = {id:'1:3',parent:frame,owner:'',reactions:[drag],
    getPluginData(){return this.owner;}, setPluginData(key,value){this.owner=value;},
    async setReactionsAsync(rows){this.reactions=structuredClone(rows);}};
  const plan = {schema:'plan',file_key:'demo',page_id:page.id,prototype_flow:{
    key:'review',label:'Demo',start:frame.id,frames:[frame.id],
    actions:[{frame:frame.id,source:button.id,before:[drag],action:'CLOSE',target:null}]}};
  const figma = {fileKey:'demo',currentPage:page,async getNodeByIdAsync(id) {
    if (id === page.id) {
      assert.equal(button.reactions.length,2);
      throw Error('Read failed after write');
    }
    return id === frame.id ? frame : button;
  }};
  await assert.rejects(env.runNativeEdit(figma,plan,'apply'),/Read failed after write/);
  assert.deepEqual(button.reactions,[drag],'final read failure must remove only the new click');
  assert.equal(button.owner,'');
}

check();
