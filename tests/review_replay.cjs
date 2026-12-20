const fs=require('node:fs');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const plan=JSON.parse(fs.readFileSync(0,'utf8'));
const runtime=vm.createContext({});
const {combinedBridgeSource}=require('./helpers/load_bridge.cjs');
vm.runInContext(combinedBridgeSource(['web_design.js']),runtime);
const design=plan.web_design;
let serial=0;
function frame() {
  const data=new Map();
  return {id:String(++serial)+':1',type:'FRAME',children:[],reactions:[],
    resize(width,height){Object.assign(this,{width,height});},
    appendChild(node){this.children.push(node);node.parent=this;},
    async setReactionsAsync(reactions){this.reactions=reactions;},
    setPluginData(k,v){data.set(k,v);},getPluginData(k){return data.get(k)||'';},
    findAll(predicate){return this.children.filter(predicate);}};
}
const page=frame();
page.flowStartingPoints=[];
for (const screen of design.screens) {
  const root=frame();
  root.setPluginData('figma-flow-web-design-id',design.graph_id+'/'+screen.id);
  page.appendChild(root);
  for(const element of screen.elements) {
    const control=frame();
    control.setPluginData('figma-flow-web-element-id',element.id);
    root.appendChild(control);
  }
}
const figma={currentPage:page,createFrame:frame};
(async()=>{
  runtime.webCarouselValidate(design);
  const observe=await runtime.webInteractionApply(figma,plan,new Set(page.children.map(n=>n.id)));
  assert.equal(observe.status,'current');
  assert.equal(observe.flow_start_node_id,page.children[0].id);
  assert.equal(page.children[2].reactions.length,0);
  const first=page.children.map(n=>n.children.length);
  const repeated=await runtime.webInteractionApply(figma,plan,new Set());
  assert.deepEqual(page.children.map(n=>n.children.length),first);
  assert.equal(page.flowStartingPoints.length,1);
  const controls=repeated.states.flatMap(row=>row.controls);
  const drag=repeated.states.flatMap(row=>row.hotspots);
  assert.equal(controls.filter(c=>c.trigger==='ON_CLICK').length,2);
  assert.equal(drag.filter(c=>c.trigger==='ON_DRAG').length,design.carousel.transitions.length===4?0:2);
  assert.equal(drag.length,design.carousel.transitions.length===4?0:4);
  assert.equal(controls.filter(c=>c.boundary&&!c.trigger).length,2);
  console.log(repeated.status);
})().catch(error=>{console.error(error);process.exitCode=1;});
