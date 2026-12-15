const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const vm = require('node:vm');

async function exercise(){
  const host=vm.createContext({});
  for(const file of ['native_edit','design_adoption']){
    vm.runInContext(fs.readFileSync(path.join(__dirname,'../figma-bridge/'+file+'.js'),'utf8'),host);
  }
  const page={id:'1:2',type:'PAGE',flowStartingPoints:[]};
  const start={id:'1:3',type:'FRAME',parent:page},end={id:'1:4',type:'FRAME',parent:page};
  const source={id:'1:5',parent:start,reactions:[],owner:'',
    getPluginData(){return this.owner;},setPluginData(k,v){this.owner=v;},
    async setReactionsAsync(rows) {
      this.reactions=rows.map(row=>{
        const action={...row.actions[0],resetVideoPosition:false};
        return {action,actions:[action],trigger:row.trigger};
      });
      page.flowStartingPoints=[{nodeId:start.id,name:'Auto start'}];
    }};
  const figma={fileKey:'demo',currentPage:page,getNodeByIdAsync:async id=>[start,end,source].find(node=>node.id===id)};
  const action={source:source.id,frame:start.id,target:end.id,action:'NAVIGATE',before:[]};
  const plan={file_key:'demo',page_id:page.id,prototype_flow:{key:'test',label:'확인',start:start.id,frames:[start.id,end.id],actions:[action]}};
  const apply=()=>host.designPrototype(figma,plan,'apply');
  let observed;
  try { observed=await apply(); } catch(error) {
    if (error.message !== 'Reaction getter differs') throw error;
    assert.fail('native alias and default rejected an equivalent reaction');
  }
  assert.equal(observed.saved,true);
  assert.equal((await apply()).changed,false);
  assert.equal(page.flowStartingPoints.length,1);
  source.reactions[0].actions[0].resetVideoPosition=true;
  await assert.rejects(apply(),/modified reaction/);
}
module.exports = exercise;
if (require.main===module) exercise();
