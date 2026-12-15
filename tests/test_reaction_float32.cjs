const assert = require('node:assert/strict');
const fs = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

const host = vm.createContext({NATIVE_EDIT_SHA256:'pin'});
for (const name of ['native_edit', 'design_adoption']) {
  vm.runInContext(fs.readFileSync(join(__dirname,'../figma-bridge/'+name+'.js'),'utf8'),host);
}

async function exercise(kind, value, fail = false) {
  const page = {id:'1:1',type:'PAGE',flowStartingPoints:[{nodeId:'1:2'}]};
  const frame = {id:'1:2',type:'FRAME',parent:page}, end = {id:'1:3',type:'FRAME',parent:page};
  const operand = action => kind === 'SET_VARIABLE' ? action.variableValue :
    action.conditionalBlocks[0].condition.value.expressionArguments[1];
  const button = {id:'1:4',parent:frame,reactions:[],owner:'',
    getPluginData(){return this.owner;}, setPluginData(key,v){this.owner=v;},
    async setReactionsAsync(rows) {
      this.reactions=structuredClone(rows);
      if (!rows.length) return;
      const row=this.reactions[0];
      row.action=row.actions[0];
      const arg=operand(row.action);
      arg.value=new Float32Array([arg.value])[0];
      if (fail) throw Error('Rejected after storage');
    }};
  const figma={fileKey:'demo',currentPage:page,getNodeByIdAsync:async id=>[frame,end,button].find(n=>n.id===id),
    variables:{
      getVariableByIdAsync:async()=>({id:'v',name:'n',variableCollectionId:'c',resolvedType:'FLOAT'}),
      getVariableCollectionByIdAsync:async()=>({id:'c',getPluginData:()=>JSON.stringify({
        adoption:'owned',pageId:page.id,collectionId:'c',variables:{n:'v'}})})}};
  const action={frame:frame.id,source:button.id,before:[],action:kind,variable:'v',value,target:null};
  if (kind==='CONDITIONAL') Object.assign(action,{target:end.id,otherwise:frame.id});
  const plan={file_key:'demo',page_id:page.id,prototype_flow:{
    key:'demo',start:frame.id,frames:[frame.id,end.id],actions:[action]}};
  const apply=()=>host.designPrototype(figma,plan,'apply');
  if (fail) {
    await assert.rejects(apply(),error=>error.readback?.status==='rolled-back');
    assert.deepEqual(button.reactions,[]);
    assert.equal(button.owner,'');
    return;
  }
  const result=await apply().catch(error=>{
    if (error.message!=='Reaction getter differs') throw error;
    assert.fail('Desktop FLOAT readback rejected the stored decimal');
  });
  assert.equal(result.saved,true);
  assert.equal((await apply()).changed,false);
  assert.equal(operand(button.reactions[0].action).value,Math.fround(value));
  const changed=structuredClone(button.reactions);
  operand(changed[0].action).value=Math.fround(value)+2**-23;
  if (value===1) assert.equal(host.designReactionsEqual(changed,button.reactions),false);
  const modified=structuredClone(button.reactions);
  modified[0].action={type:'CLOSE'};
  assert.equal(host.designReactionsEqual(modified,button.reactions),false);
}

async function check() {
  for (const kind of ['CONDITIONAL','SET_VARIABLE']) {
    for (const value of [12.1,123.1,1,1+2**-24,1+2**-24+Number.EPSILON,-12.1]) await exercise(kind,value);
    await exercise(kind,12.1,true);
  }
}
check();
