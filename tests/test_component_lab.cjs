const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

test('local families produce nested screen instances, state controls and a real overlay action, without claiming binding', async () => {
  const context = vm.createContext({});
  const source = ['graph_token_sync','native_edit','design_adoption','platform_design','component_lab']
    .map(name=>fs.readFileSync(path.join(__dirname, '../figma-bridge', name+'.js'),'utf8')).join('\n');
  vm.runInContext(source,context);
  let index=0;
  function make(type,parent) {
    const data = new Map();
    const node={id:++index+':1',type,children:[],width:50,x:0,reactions:[],bindings:{},
      setPluginData(k,v){data.set(k,v);},getPluginData(k){return data.get(k)||'';},
      appendChild(child){if(child.parent)child.remove();child.parent=this;this.children.push(child);},
      remove(){this.parent.children=this.parent.children.filter(n=>n!==this);},
      resize(w,h){this.width=w;this.height=h;},
      findAll(predicate){return this.children.flatMap(n=>[...(predicate(n)?[n]:[]),...n.findAll(predicate)]);},
      async setReactionsAsync(rows){
        this.reactions=rows;
        if (this.parent?.name==='Kyoto · 기본' || this.parent?.name==='Astryx · 검토 대기') {
          page.flowStartingPoints.push({nodeId:this.parent.id,name:'Desktop start'});
        }
      },
      addComponentProperty(k){return k+'#'+this.id;},setProperties(values){this.props=values;},
      createInstance(){
        const child=make('INSTANCE',page);child.main=this;
        for (const nested of this.children.filter(n=>n.type==='INSTANCE'))child.appendChild(nested.main.createInstance());
        return child;
      },
      async getMainComponentAsync(){return this.main;}};
    if(parent)parent.appendChild(node);
    return node;
  }
  const page=make('PAGE');page.flowStartingPoints=[];
  const figma={fileKey:'demo',currentPage:page,loadFontAsync:async()=>{},createFrame:()=>make('FRAME',page),
    createComponent:()=>make('COMPONENT',page),createText:()=>make('TEXT',page),
    combineAsVariants(nodes,parent){const set=make('COMPONENT_SET',parent);for(const node of nodes)set.appendChild(node);return set;}};
  const mapping=JSON.parse(fs.readFileSync(path.join(__dirname,'../examples/platform-design/astryx.json')));
  const Light={spacing:{6:{$value:24}},color:{},size:{},radius:{element:{$value:8}}};
  for (const key of ['accent','on-accent','text-primary','error','on-error','background-body','background-surface']) Light.color[key]={$value:'#001122'};
  for (const size of mapping.props.size) Light.size['element-'+size]={$value:32};
  const plan={file_key:'demo',page_id:page.id,component_lab:{mapping,modes:{Light}}};
  const apply=()=>context.componentLab(figma,plan,'apply');
  const actual=await apply();
  assert.equal(actual.live_bindings,'pending-adoption-readback');
  const fields=actual.variants.flatMap(row=>row.binding_candidates.map(c=>c.field));
  assert.deepEqual([...new Set(fields)].sort(),['backgroundColor','borderRadius','color','gap','height']);
  assert.equal(actual.variables_created,0);
  assert.equal(actual.consumers_bound,0);
  assert.equal(actual.screens.length,9);
  assert.equal(actual.variants.filter(n=>n.name.startsWith('Variant=')).length,36);
  assert.ok(actual.instances.some(n=>n.ancestors.length>0));
  assert.equal(page.findAll(n=>n.reactions[0]?.actions[0]?.navigation==='OVERLAY').length,1);
  assert.equal(page.findAll(n=>n.reactions[0]?.actions[0]?.navigation==='CHANGE_TO').length,4);
  assert.equal((await apply()).instances.length,actual.instances.length);
  assert.equal(page.children.length,10);
  assert.equal(page.flowStartingPoints.length,2);
  page.children[1].children.find(n=>n.type==='INSTANCE').main=page.children[0].findAll(n=>n.type==='COMPONENT')[0];
  await assert.rejects(apply(),/nesting changed/);
});
