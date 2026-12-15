const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const host=vm.createContext({});
for(const file of ['native_edit','design_adoption']) {
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../figma-bridge',file+'.js'),'utf8'),host);
}
const go=id=>({type:'NODE',navigation:'NAVIGATE',destinationId:id,transition:null});
const conditional={type:'CONDITIONAL',conditionalBlocks:[
  {condition:{type:'EXPRESSION',resolvedType:'BOOLEAN',value:{expressionFunction:'EQUALS',expressionArguments:[
    {type:'VARIABLE_ALIAS',resolvedType:'FLOAT',value:{type:'VARIABLE_ALIAS',id:'sample'}},
    {type:'FLOAT',resolvedType:'FLOAT',value:12}]}},actions:[go('1:2')]},
  {actions:[go('1:3')]}]};
const target=[{trigger:{type:'ON_CLICK'},actions:[conditional]}];
const observed=structuredClone(target);
observed[0].action=observed[0].actions[0];
for(const block of observed[0].action.conditionalBlocks) block.actions[0].resetVideoPosition=false;
assert.equal(host.designReactionsEqual(observed,target),true,'equivalent nested default rejected');
for(const mutate of [
 row=>row.action.conditionalBlocks[1].actions[0].resetVideoPosition=true,
 row=>row.action.conditionalBlocks[0].actions[0].destinationId='1:4',
 row=>row.action.conditionalBlocks[0].condition.value.expressionArguments[1].value=14,
 row=>row.action={type:'CLOSE'}]){
  const changed=structuredClone(observed);
  mutate(changed[0]);
  assert.equal(host.designReactionsEqual(changed,target),false);
}
