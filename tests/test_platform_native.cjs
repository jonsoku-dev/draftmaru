const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const {execFileSync} = require('node:child_process');
const {join} = require('node:path');

const root = join(__dirname, '..');
const read = name => fs.readFileSync(join(root, 'figma-bridge', name + '.js'), 'utf8');
const scope = {schema:'plan',file_key:'demo',page_id:'1:1'};
const run = (figma, plan, operation='apply') => {
  const context = vm.createContext({NATIVE_EDIT_PLAN_SCHEMA:'plan',NATIVE_EDIT_SHA256:'frozen',
    requireFullNativeRead:x=>x,readNativeSemantics:async()=>({nodes:[], collections:[], variables:[]})});
  vm.runInContext(['graph_token_sync','design_adoption','platform_design','native_edit'].map(read).join('\n'), context);
  return context.runNativeEdit(figma,{...scope,...plan},operation);
};
function data() {
  const values = new Map();
  return {getPluginData:k=>values.get(k)||'', setPluginData:(k,v)=>values.set(k,v)};
}
function host() {
  const byId = new Map(), variables = new Map(), collections = [];
  let index = 0;
  function make(type, parent) {
    const node = {...data(),type,id:++index+':1',children:[],reactions:[],x:0,width:0,
      async setReactionsAsync(rows){this.reactions = rows;},
      async getMainComponentAsync(){return this.main;},
      createInstance(){const instance=make('INSTANCE',page);instance.main=this;return instance;},
      resize(w,h){this.width=w;this.height=h;},
      appendChild(other){
        if(other.parent)other.parent.children=other.parent.children.filter(c=>c!==other);
        this.children.push(other);other.parent=this;
      },
      remove(){this.parent.children=this.parent.children.filter(c=>c!==this);},
      findAll(){return this.children.flatMap(child=>[child,...child.findAll()]);}};
    byId.set(node.id,node);
    if(parent)parent.appendChild(node);
    return node;
  }
  const page = make('PAGE');
  page.flowStartingPoints=[];
  const figma = {fileKey:'demo',currentPage:page,getNodeByIdAsync:async id=>byId.get(id),
    createText:()=>make('TEXT',page),createFrame:()=>make('FRAME',page),createComponent:()=>make('COMPONENT',page),
    loadFontAsync:async()=>{},
    variables:{
      getLocalVariableCollectionsAsync:async()=>collections,
      getVariableByIdAsync:async id=>variables.get(id),
      getVariableCollectionByIdAsync:async id=>collections.find(item=>item.id===id),
      createVariableCollection(name){
        const c={...data(),name,id:'local',variableIds:[],modes:[{modeId:'m1', name:'default'}],defaultModeId:'m1',
          renameMode(id,name){this.modes[0].name=name;},addMode(name){this.modes.push({name,modeId:'m2'});},
          remove(){collections.pop();variables.clear();}};
        collections.push(c);
        return c;
      },
      createVariable(name,collection,resolvedType){
        const v={name,id:'id-'+name,resolvedType,variableCollectionId:collection.id,valuesByMode:{},
          setValueForMode(id,value){this.valuesByMode[id]=value;},
          resolveForConsumer(node){
            const raw=this.valuesByMode[node.mode||'m1'];
            return raw.type==='VARIABLE_ALIAS'?variables.get(raw.id).resolveForConsumer(node):{value:raw};
          }};
        variables.set(v.id,v);collection.variableIds.push(v.id);
        return v;
      },
      setBoundVariableForPaint(p,k,v){return {...p,boundVariables:v?{color:{type:'VARIABLE_ALIAS',id:v.id}}:{}};}
    }};
  return {figma, page, byId, variables, collections};
}

test('first binding, actual main links, two modes, stable IDs, propagation, restore and scope conflict', async()=>{
  const adoption=JSON.parse(execFileSync('python3',['-B','-c',
    "import sys,json;sys.path.insert(0,'tests');from platform_contract import adoption,native_edit;print(json.dumps(native_edit.design_adoption.compile_adoption(adoption()['adoption'],native_edit.ID)))"],{cwd:root}));
  const {figma,variables,collections}=host();
  const main=figma.createComponent(), a=main.createInstance(), b=main.createInstance();
  const uses=[a,b];
  main.getInstancesAsync=async()=>uses;
  let paint={type:'SOLID',color:{r:0,g:0,b:0}};
  const bindings={};
  main.setBoundVariable=(key,v)=>{if(v)bindings[key]={id:v.id};else delete bindings[key];};
  for(const node of [main,a,b]){
    Object.defineProperties(node,{
      fills:{get(){const id=paint.boundVariables?.color.id;return [{...paint,color:id?variables.get(id).resolveForConsumer(node).value:paint.color}];},
        set(v){paint=v[0];}},boundVariables:{get:()=>bindings},cornerRadius:{get:()=>bindings.topLeftRadius?8:4}});
  }
  const read=async()=> (await run(figma,{adoption},'read')).adoption;
  assert.equal((await read()).consumers_bound,0);
  uses.push(main.createInstance());
  await assert.rejects(run(figma,{adoption}),/Undeclared instance/);
  assert.equal(collections.length,0);
  uses.pop();
  const first=(await run(figma,{adoption})).adoption;
  assert.equal(first.variables_created,3);
  assert.equal(first.consumers_bound,6);
  const next=(await run(figma,{adoption})).adoption;
  assert.equal(next.variables_created,0);
  assert.deepEqual(Array.from(first.inventory,r=>r.id),Array.from(next.inventory,r=>r.id));
  const accent=variables.get('id-accent'), before=accent.valuesByMode.m1, alternate=accent.valuesByMode.m2;
  const values=async()=>Array.from((await read()).consumers.filter(r=>r.field==='backgroundColor'),r=>r.actual.g);
  assert.deepEqual(await values(),[100/255,100/255,100/255]);
  await run(figma,{variableedit:{variable_id:accent.id,mode_id:'m1',before,after:alternate}});
  assert.deepEqual(await values(),[113/255,113/255,113/255]);
  await assert.rejects(run(figma,{adoption}),/value conflict/);
  await run(figma,{variableedit:{variable_id:accent.id,mode_id:'m1',before:alternate,after:before}});
  assert.deepEqual(await values(),[100/255,100/255,100/255]);
  a.mode='m2';
  assert.deepEqual(await values(),[100/255,113/255,100/255]);
});

test('signed click adjustment preserves drag, frame IDs and unrelated controls, and refuses drift',async()=>{
  const {figma,page}=host();
  const frames=Array.from({length:3},()=>figma.createFrame());
  const button=figma.createFrame();
  frames[0].appendChild(button);
  const drag={trigger:{type:'ON_DRAG'},actions:[{type:'BACK'}]};
  button.reactions=[drag];
  const edge={frame:frames[0].id,source:button.id,before:[drag],action:'OVERLAY',target:frames[2].id};
  const plan={prototype_flow:{key:'demo',label:'승인 단계',start:frames[0].id,frames:frames.map(f=>f.id),actions:[edge]}};
  const first=(await run(figma,plan)).prototype_flow;
  assert.equal(first.saved,true);
  assert.equal(first.launched,false);
  assert.equal(button.reactions[1].actions[0].navigation,'OVERLAY');
  assert.equal((await run(figma,plan)).prototype_flow.changed,false);
  assert.equal(page.flowStartingPoints.length,1);
  assert.equal(page.children.length,3);
  edge.before=button.reactions;
  edge.action='NAVIGATE';
  edge.target=frames[1].id;
  await run(figma,plan);
  assert.equal(button.reactions[0],drag);
  assert.equal(button.reactions[1].actions[0].destinationId,frames[1].id);
  button.reactions=[{trigger:{type:'ON_CLICK'},actions:[{type:'BACK'}]}];
  await assert.rejects(run(figma,plan),/modified reaction/);
  assert.equal(button.reactions[0].actions[0].type,'BACK');
});

test('three platform projections keep IDs, propagate color, isolate large type and hold manual edits',async()=>{
  const {figma,byId,page}=host();
  const graph=JSON.parse(fs.readFileSync(join(root,'examples/platform-design/booking.json')));
  const projection={...graph,roles:graph.shared.roles, note:graph.requirement,large:true,sha256:'v1',structure:'fixed'};
  for(const platform of Object.values(projection.platforms))platform.tokens={...graph.shared.tokens};
  const apply=async()=> (await run(figma,{platform_review:projection})).platform_review;
  const first=await apply();
  assert.equal(first.frames.length,21);
  assert.equal(first.instances.filter(i=>i.linked).length,21);
  assert.equal(page.flowStartingPoints.length,3);
  assert.equal((await apply()).revalidate.length,0);
  projection.approved='v1';projection.sha256='v2';
  for(const platform of Object.values(projection.platforms))platform.tokens.accent='#225588';
  assert.deepEqual(Array.from((await apply()).revalidate),['web','ios','android']);
  projection.approved='v2';projection.sha256='v3';projection.platforms.ios.large=1.7;
  const changed=await apply();
  assert.deepEqual(Array.from(changed.revalidate),['ios']);
  assert.deepEqual(Array.from(changed.frames,f=>f.id),Array.from(first.frames,f=>f.id));
  const amount=byId.get(first.fields.find(r=>r.role==='amount').id);
  amount.fontSize=77;
  projection.approved='v3';projection.sha256='v4';projection.platforms.web.large=1.6;
  await assert.rejects(apply(),error=>error.readback.platform_review.conflicts[0].current===77);
  assert.equal(amount.fontSize,77);
});

test('frame mode is isolated and prototype values can only reference a page-owned number', async()=>{
  const {figma,collections,variables}=host();
  const parent = figma.createFrame(), sibling = figma.createFrame(), button = figma.createFrame();
  parent.appendChild(button);
  const collection = figma.variables.createVariableCollection('demo');
  collection.addMode('Dark');
  const variable = figma.variables.createVariable('nights',collection,'FLOAT');
  const ownership = {adoption:'owned',pageId:'1:1',collectionId:collection.id,variables:{nights:variable.id}};
  collection.setPluginData('bloomSemanticTokens',JSON.stringify(ownership));
  for (const node of [parent,sibling]) {
    node.explicitVariableModes={};
    node.resolvedVariableModes={local:'m1'};
    node.setExplicitVariableModeForCollection=(c,id)=>{node.explicitVariableModes[c.id]=id;node.resolvedVariableModes[c.id]=id;};
    node.clearExplicitVariableModeForCollection=c=>{delete node.explicitVariableModes[c.id];node.resolvedVariableModes[c.id]='m1';};
  }
  const theme={frame:parent.id,collection_id:'local',before:null,after:'m2'};
  assert.equal((await run(figma,{theme})).theme.resolved,'m2');
  assert.equal(sibling.resolvedVariableModes.local,'m1');
  await assert.rejects(run(figma,{theme:{...theme,after:'m1'}}),/conflict/);
  assert.equal((await run(figma,{theme:{...theme,before:'m2',after:null}})).theme.resolved,'m1');
  const edge={frame:parent.id,source:button.id,action:'SET_VARIABLE',variable:variable.id,value:2,target:null,before:[]};
  const prototype_flow={key:'booking',label:'예약',start:parent.id,frames:[parent.id,sibling.id],actions:[edge]};
  await run(figma,{prototype_flow});
  assert.equal(button.reactions[0].actions[0].variableValue.value,2);
  edge.before=button.reactions;edge.action='CONDITIONAL';edge.target=sibling.id;edge.otherwise=parent.id;
  await run(figma,{prototype_flow});
  assert.equal(button.reactions[0].actions[0].conditionalBlocks[1].actions[0].destinationId,parent.id);
  collection.setPluginData('bloomSemanticTokens',JSON.stringify({...ownership,pageId:'9:9'}));
  await assert.rejects(run(figma,{prototype_flow}),/ownership/);
  assert.equal(collections.length,1);
  assert.equal(variables.size,1);
});

test('a partial platform write is preserved and blocks duplicate creation',async()=>{
  const {figma,page}=host();
  const data=JSON.parse(fs.readFileSync(join(root,'examples/platform-design/booking.json')));
  for(const platform of Object.values(data.platforms))platform.tokens=data.shared.tokens;
  const graph={...data,roles:data.shared.roles,note:data.requirement,large:true,sha256:'v1',structure:'fixed'};
  const original=figma.createComponent;
  figma.createComponent=()=>{
    const node=original();
    const make=node.createInstance.bind(node);
    node.createInstance=()=>{
      const instance=make();
      instance.setReactionsAsync=async()=>{instance.name='manual';throw Error('Interrupted');};
      return instance;
    };
    return node;
  };
  await assert.rejects(run(figma,{platform_review:graph}),/Interrupted/);
  const count=page.children.length;
  assert.ok(page.findAll().some(n=>n.name==='manual'));
  await assert.rejects(run(figma,{platform_review:graph}),/ownership missing/);
  assert.equal(page.children.length,count);
});
