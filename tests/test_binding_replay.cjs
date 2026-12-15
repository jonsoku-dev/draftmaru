const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const {join}=require('node:path');

test('number aliases, size, radii and spacing inherit per frame and preserve an explicit override',async()=>{
  const context=vm.createContext({NATIVE_EDIT_SHA256:'fixture'});
  for (const file of ['graph_token_sync','native_edit','design_adoption']) {
    vm.runInContext(fs.readFileSync(join(__dirname,'../figma-bridge',file+'.js'),'utf8'),context);
  }
  const page={id:'1:1',type:'PAGE'}, main={id:'2:1',type:'COMPONENT',parent:page,layoutSizingVertical:'FIXED',layoutMode:'HORIZONTAL'};
  const one={id:'3:1',type:'FRAME',parent:page,explicitVariableModes:{},resolvedVariableModes:{c:'light'}};
  const two={...one,id:'4:1',explicitVariableModes:{},resolvedVariableModes:{c:'light'}};
  one.setExplicitVariableModeForCollection=(c,id)=>{one.explicitVariableModes[c.id]=id;one.resolvedVariableModes[c.id]=id;};
  const users=[one,two,two].map((parent,index)=>({id:(index+5)+':1',type:'INSTANCE',parent,
    getMainComponentAsync:async()=>main,resolvedVariableModes:parent.resolvedVariableModes,overrides:[]}));
  users[2].overrides=[{id:users[2].id,overriddenFields:['height']}];
  main.getInstancesAsync=async()=>users;
  const fields={}, values=new Map(), collections=[];
  main.setBoundVariable=(k,v)=>{if(v)fields[k]={type:'VARIABLE_ALIAS',id:v.id};else delete fields[k];};
  for(const node of [main,...users]){
    const value=(key,fallback)=>fields[key]?values.get(fields[key].id).resolveForConsumer(node).value:fallback;
    Object.defineProperties(node,{
      boundVariables:{get:()=>node===users[2]?{...fields,height:undefined}:fields},
      height:{get:()=>node===users[2]?41:value('height',30)},
      itemSpacing:{get:()=>value('itemSpacing',12)},
      cornerRadius:{get:()=>value('topLeftRadius',4)}
    });
  }
  const local={id:'c',modes:[{name:'Light',modeId:'light'}],defaultModeId:'light',variableIds:[],
    renameMode(){},addMode(name){this.modes.push({name,modeId:'dark'});},getPluginData(){return this.owner;},
    setPluginData(k,v){this.owner=v;},remove(){collections.pop();}};
  const figma={fileKey:'demo',currentPage:page,getNodeByIdAsync:async id=>[main,one,two].find(n=>n.id===id),
    variables:{getLocalVariableCollectionsAsync:async()=>collections,createVariableCollection(name){
      local.name=name;collections.push(local);return local;
    },getVariableByIdAsync:async id=>values.get(id),getVariableCollectionByIdAsync:async()=>local,
    createVariable(name,c,resolvedType){
      const v={id:'v'+values.size,name,variableCollectionId:c.id,resolvedType,valuesByMode:{},
        setValueForMode(id,value){this.valuesByMode[id]=value;},
        resolveForConsumer(n){const raw=this.valuesByMode[n.resolvedVariableModes?.c || 'light'];
          return raw?.id?values.get(raw.id).resolveForConsumer(n):{value:raw};}};
      values.set(v.id,v);local.variableIds.push(v.id);return v;
    }}};
  const tokens=[['size',32,36],['height',{alias:'size'},{alias:'size'}],['radius',8,12],['space',24,28]]
    .map(([name,Light,Dark])=>({name,type:'FLOAT',values:{Light,Dark}}));
  const bindings=[['height','height',30],['borderRadius','radius',4],['gap','space',12]]
    .map(([field,token,before])=>({field,token,before,main:main.id,node:main.id,instances:users.map(n=>n.id)}));
  const plan={file_key:'demo',page_id:page.id,adoption:{collection:'scope',modes:['Light','Dark'],tokens,bindings}};
  const call=operation=>context.designBindings(figma,plan,operation);
  assert.equal((await call('read')).live_bindings,'pending');
  const first=await call('apply');
  assert.equal(first.live_bindings,'verified');
  assert.equal(first.consumers_bound,11);
  assert.equal((await call('apply')).variables_created,0);
  const read=async()=>Array.from((await call('read')).consumers,r=>r.actual);
  const light=[32,32,32,41,8,8,8,8,24,24,24,24];
  assert.deepEqual(await read(),light);
  values.get('v0').setValueForMode('light',34);
  assert.deepEqual(await read(),[34,34,34,41,8,8,8,8,24,24,24,24]);
  values.get('v0').setValueForMode('light',32);
  assert.deepEqual(await read(),light);
  await context.designTheme(figma,{file_key:'demo',page_id:page.id,
    theme:{frame:one.id,collection_id:'c',before:null,after:'dark'}},'apply');
  assert.deepEqual(await read(),[32,36,32,41,8,12,8,8,24,28,24,24]);
  assert.equal(two.resolvedVariableModes.c,'light');
  users[0].getMainComponentAsync=async()=>({id:'foreign'});
  await assert.rejects(call('apply'),/master changed/);
});
