const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const host = fs.readFileSync(path.join(__dirname, '../figma-bridge/workspace_host.js'), 'utf8');
const control = fs.readFileSync(path.join(__dirname, '../figma-bridge/workspace_control.js'), 'utf8');
const profilePolicy = JSON.parse(fs.readFileSync(path.join(__dirname, '../library/figma-profile/policy.json'), 'utf8'));
const panelContracts = JSON.parse(fs.readFileSync(path.join(__dirname, '../library/panel-design/contracts.json'), 'utf8'));
const activityContract = JSON.parse(fs.readFileSync(path.join(__dirname, '../specs/workspace-activity/graph.json'), 'utf8'))
  .nodes.find(node => node.id === 'CONTRACT-ACTIVITY-01');
const profilePolicySource = fs.readFileSync(path.join(__dirname, '../figma-bridge/profile_policy.js'), 'utf8');
const profileAdapterSource = fs.readFileSync(path.join(__dirname, '../figma-bridge/workspace_profile.js'), 'utf8');
const localeCatalog = JSON.parse(fs.readFileSync(path.join(__dirname, '../figma-bridge/locales/common.json'), 'utf8'));
const standaloneViews = JSON.parse(fs.readFileSync(path.join(__dirname, '../figma-bridge/standalone-views.json'), 'utf8'));
const flowLocales = JSON.stringify(Object.keys(Object.values(localeCatalog)[0]));
const home = fs.readFileSync(path.join(__dirname, '../figma-bridge/workspace_home.html'), 'utf8');
function harness(frozen = false, options = {}) {
  const messages = [], shown = [], writes = [], commands = [], proxies = [];
  const probe = {messages, shown, writes, commands, proxies, pending: null, closeCount: 0, chatCalls: [], external: [], profileStore: {}, events:{}};
  probe.profile = options.profile === true;
  probe.readCreatesPage = options.readCreatesPage !== false;
  const figma = {
    fileKey: options.fileKey || 'file-a', ui: {postMessage(message) {assert.equal(this, figma.ui); messages.push(message);}},
    currentPage: options.page || {id:'1:1',type:'PAGE'},
    on(name, handler) {(probe.events[name] ||= []).push(handler);},
    editorType: options.editorType || 'figma', mode: options.mode || 'default', apiVersion: '1.0.0',
    currentUser: options.currentUser || null, root: {name: options.fileName || 'Fixture'},
    viewport: {scrollAndZoomIntoView(nodes) {probe.scrolled = nodes.map(node => node.id);}},
    async getNodeByIdAsync(id) {return id === options.page?.id ? options.page : (options.nodes || []).find(node => node.id === id) || null;},
    async setCurrentPageAsync(page) {this.currentPage = page;},
    openExternal(url) {probe.external.push(url);},
    showUI(html, options) {assert.equal(this, figma); shown.push({html, options});},
    createPage() {assert.equal(this, figma); writes.push('page');}
  };
  if (options.storage) figma.clientStorage = options.storage;
  else if (options.profile) figma.clientStorage = {
    async getAsync(key) {return probe.profileStore[key];},
    async setAsync(key, value) {probe.profileStore[key] = value;}
  };
  if (frozen) {
    let handler;
    Object.defineProperty(figma.ui, 'onmessage', {get() {return handler;}, set(value) {handler=value;}, configurable:false});
    Object.freeze(figma.ui); Object.freeze(figma);
  }
  const context = vm.createContext({figma, __html__: 'HOME', probe, WORKSPACE_RELAY_VIEWER: options.relayViewer === true,
    WORKSPACE_PROFILE_POLICY: profilePolicy, WORKSPACE_READ_LIMITS: require('../library/figma-profile/read-limits.json'),
    WORKSPACE_PANEL_CONTRACTS: panelContracts, WORKSPACE_ACTIVITY_CONTRACT: activityContract});
  vm.runInContext(`
${options.profile ? `${profilePolicySource}\n${profileAdapterSource}\n${control}\n` : ''}
const FLOW_LOCALES = ${flowLocales};
const WORKSPACE_CHAT_UI = '<html><head></head><body>CHAT</body></html>';
const WORKSPACE_CHAT_CONFIG = {url:'http://127.0.0.1:1234',token:'host-only-secret'};
const WorkspaceChat = {open(figma,task,options) {
  probe.chatCalls.push({task,options}); options.showUI(options.uiHtml,{width:480,height:640});
  return {async handle(message){probe.commands.push(message.type);if(probe.pending)await probe.pending;},close(){probe.closeCount++;}};
}};
function runTask() {
  if(probe.failInit)throw Error('synthetic init failure');
  const figma = workspaceTaskFigma(); probe.proxies.push(figma); probe.taskUser = figma.currentUser;
  const html = probe.profile
    ? '<html><head><script type="application/json" id="flow-model">{"session":"native-session"}</script><script id="graph-panel-config" type="application/json">{"session":"native-session"}</script></head><body></body></html>'
    : '<html><head></head><body><script>parent.postMessage({pluginMessage:{type:"ready"}},"*");</script></body></html>';
  figma.showUI(workspaceTaskHtml(html),{width:480,height:640});
  figma.ui.onmessage = async message => {
    probe.commands.push(message.type);
    if(probe.errorThenThrow){figma.ui.postMessage({error:'synthetic failure'});throw Error('synthetic failure');}
    if(probe.emitBusyStart)figma.ui.postMessage({type:'busy',value:true});
    if(message.type==='draft-review')figma.ui.postMessage({type:'readback',data:{secret:'PRIVATE CONTENT'}});
    if(message.type==='apply') {
      const readback=probe.profile && message.session
        ? {schema:'figma-flow-graph-native-discovery-v1',fileKey:figma.fileKey,pageId:figma.currentPage.id,native_edit:{operation:'apply',applied:true}}
        : {secret:'PRIVATE CONTENT'};
      figma.ui.postMessage({session:message.session,operation:'apply',readback});
    }
    if(message.type==='read') {
      if(probe.pending)await probe.pending;
      if(probe.readCreatesPage)figma.createPage();
      if(probe.profile && message.session)figma.ui.postMessage({session:message.session,operation:'read',readback:{schema:'figma-flow-graph-native-discovery-v1',fileKey:figma.fileKey,pageId:figma.currentPage.id,native_edit:{operation:'read',applied:false}}});
    }
    figma.ui.postMessage({type:'result',value:message.type});
    if(probe.emitBusyStart)figma.ui.postMessage({type:'busy',value:false});
  };
}
const FLOW_TASKS = [
 {key:'a',title:'Import A',project:'Project A',kind:${JSON.stringify(options.kind || 'import')},revision:'r1',fileKey:'file-a',pageId:'1:2',threadId:'thread-a',run:runTask},
 {key:'b',title:'Review B',project:'Project B',kind:'review',revision:'r1',fileKey:null,threadId:'thread-b',run:runTask},
 {key:'foreign',title:'Other file',project:'Project A',kind:'sync',fileKey:'file-b',run:runTask}
];
` + host, context);
  const send = message => figma.ui.onmessage(message);
  async function listing(locale = 'ko') {
    await send({type: 'workspace-home-ready', locale});
    return messages.filter(message => message.type === 'workspace-tasks').at(-1);
  }
  async function open(key, type = 'workspace-open') {
    const list = await listing();
    await send({type, key, workspaceSession: list.workspaceSession});
    const match = shown.at(-1).html.match(/const workspaceSession = ("[^"]+")/);
    return match ? JSON.parse(match[1]) : null;
  }
  return {figma, context, probe, send, listing, open};
}

test('home lists registered metadata, exact-key and file guards prevent execution', async () => {
  const h = harness();
  assert.equal(h.probe.shown.length, 1);
  assert.equal(h.probe.shown[0].options.themeColors, true);
  const list = await h.listing();
  assert.equal(list.tasks.length, 3);
  assert.equal(list.tasks[0].pageId, '1:2');
  assert.equal('run' in list.tasks[0], false);
  assert.equal(JSON.stringify(list).includes('host-only-secret'), false);
  await h.send({type:'workspace-open',key:'a'});
  await h.send({type:'workspace-open',key:'unknown',workspaceSession:list.workspaceSession});
  await h.send({type:'workspace-open',key:'foreign',workspaceSession:list.workspaceSession});
  assert.equal(h.probe.shown.length, 1);
  assert.equal(h.probe.proxies.length, 0);
  assert.equal(h.probe.messages.at(-1).code, 'wrong-file');
  assert.equal(h.probe.messages.at(-1).message, undefined);
  await h.open('a');
  assert.equal(h.probe.proxies.length, 1);
  assert.deepEqual(h.probe.writes, []);
  assert.deepEqual(h.probe.commands, []);
});

test('relay changes and restores display language only for the current iframe and file', async () => {
  const storageKey = 'figma-flow-workspace-v1:file-a';
  const saved = new Map([[storageKey, {locale:'ko', history:[]}]]);
  const storage = {async getAsync(key) {return saved.get(key);}, async setAsync(key, value) {saved.set(key, value);}};
  const requestId = 'locale-request';
  async function openHome() {
    const h = harness(false, {relayViewer:true, storage});
    await h.send({type:'workspace-home-ready', requestId});
    return h;
  }
  const h = await openHome();
  const last = () => h.probe.messages.at(-1);
  const change = {type:'workspace-locale', workspaceSession:last().workspaceSession, requestId, fileKey:'file-a', locale:'ja'};
  const posted = h.probe.messages.length;
  for (const invalid of [{workspaceSession:'expired'}, {requestId:'foreign'}, {fileKey:'another-file'}, {locale:'fr'}]) {
    await h.send({...change, ...invalid});
  }
  assert.equal(h.probe.messages.length, posted);
  assert.equal(saved.get(storageKey).locale, 'ko');
  await h.send(change);
  assert.equal(last().locale, 'ja');
  assert.equal(saved.get(storageKey).locale, 'ja');
  const reopened = await openHome();
  const current = reopened.probe.messages.at(-1);
  assert.equal(current.locale, 'ja');
  await reopened.send({...change, workspaceSession:current.workspaceSession, locale:'auto'});
  assert.equal(reopened.probe.messages.at(-1).locale, null);
  assert.equal(saved.get(storageKey).locale, null);
  assert.deepEqual(h.probe.commands, []);
  assert.deepEqual(h.probe.writes, []);
});

test('relay viewer exposes only bounded native selection context and rejects manual task/chat entry', async () => {
  const selected = Array.from({length:105}, (_, index) => ({id:`node-${index}`,name:'Visible label',type:'RECTANGLE',characters:'PRIVATE TEXT'}));
  Object.defineProperty(selected[0],'name',{get(){throw Error('removed while reading selection');}});
  const h = harness(false, {relayViewer:true, page:{id:'1:1',name:'Canvas',type:'PAGE',selection:selected}, fileName:'Relay file'});
  assert.deepEqual(JSON.parse(JSON.stringify(h.probe.shown[0].options)),{width:400,height:300,themeColors:true});
  await h.send({type:'workspace-home-ready',locale:'ko',requestId:'ui-request-1'});
  const state = h.probe.messages.filter(message=>message.type==='workspace-relay-viewer-state').at(-1);
  assert.equal(state.requestId,'ui-request-1');
  assert.equal(state.status, 'offline');
  assert.deepEqual(JSON.parse(JSON.stringify(state.file)), {key:'file-a',name:'Relay file'});
  assert.deepEqual(JSON.parse(JSON.stringify(state.page)), {id:'1:1',name:'Canvas'});
  assert.equal(state.selection.length,19);
  assert.equal(state.selectionTotal,105);
  assert.equal(state.selectionTruncated,true);
  assert.deepEqual(JSON.parse(JSON.stringify(state.selection[0])),{id:'node-1',name:'Visible label',type:'RECTANGLE'});
  assert.equal(JSON.stringify(state).includes('PRIVATE TEXT'),false);
  assert.equal(h.probe.events.selectionchange.length,1);
  assert.equal(h.probe.events.currentpagechange.length,2);
  const before = h.probe.shown.length;
  await h.send({type:'workspace-open',key:'a',workspaceSession:h.probe.messages.filter(m=>m.type==='workspace-tasks').at(-1)?.workspaceSession});
  await h.send({type:'workspace-chat-open',key:'b'});
  await h.send({type:'workspace-carousel-select'});
  await h.send({type:'workspace-profile-save'});
  assert.equal(h.probe.shown.length,before);
  assert.equal(h.probe.messages.some(message=>message.type==='workspace-tasks'),false);
});

test('relay viewer rejects legacy task and menu messages even while a remote task host is active', async()=>{
  const h=harness(false,{relayViewer:true});
  vm.runInContext("workspaceActive={view:'remote',session:'remote-session',task:{kind:'sync',fileKey:'file-a'},handler:async message=>probe.commands.push(message.type),inFlight:0,busy:false}",h.context);
  await h.send({type:'workspace-task-message',workspaceSession:'remote-session',payload:{type:'apply'}});
  await h.send({type:'workspace-chat',workspaceSession:'remote-session'});
  await h.send({type:'workspace-download',workspaceSession:'remote-session'});
  await h.send({type:'workspace-navigation-ready',workspaceSession:'remote-session'});
  assert.deepEqual(h.probe.commands,[]);
  assert.equal(h.probe.chatCalls.length,0);
});

test('frozen Figma API and UI properties permit task open and bound native calls', async () => {
  const h = harness(true);
  assert.equal(Object.isFrozen(h.figma),true);
  assert.equal(Object.isFrozen(h.figma.ui),true);
  assert.equal(Object.getOwnPropertyDescriptor(h.figma,'ui').configurable,false);
  assert.equal(Object.getOwnPropertyDescriptor(h.figma.ui,'postMessage').writable,false);
  const session = await h.open('a');
  assert.ok(session);
  assert.deepEqual(h.probe.writes,[]);
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'read'}});
  assert.deepEqual(h.probe.writes,['page']);
  assert.equal(h.probe.messages.some(message=>message.payload?.type==='result'),true);
  await h.send({type:'workspace-back',workspaceSession:session});
  assert.equal(h.probe.shown.at(-1).html,'HOME');
});

test('initialization errors remain visible after the new home requests its list', async () => {
  const h = harness(); h.probe.failInit = true;
  await h.open('a');
  assert.equal(h.probe.shown.at(-1).html,'HOME');
  const listing = await h.listing();
  assert.equal(listing.error,'synthetic init failure');
  assert.deepEqual(h.probe.writes,[]);
});

test('in-flight work blocks navigation; old UI envelopes and expired proxies cannot reach next task', async () => {
  const h = harness();
  const first = await h.open('a');
  let release;
  h.probe.pending = new Promise(resolve => {release = resolve;});
  const running = h.send({type:'workspace-task-message',workspaceSession:first,payload:{type:'read'}});
  await h.send({type:'workspace-back',workspaceSession:first});
  await h.send({type:'workspace-history',workspaceSession:first});
  await h.send({type:'workspace-chat',workspaceSession:first});
  assert.equal(h.probe.shown.length, 2);
  assert.equal(h.probe.messages.at(-1).busy, true);
  release(); await running; h.probe.pending = null;
  assert.deepEqual(h.probe.writes, ['page']);
  await h.send({type:'workspace-back',workspaceSession:first});
  assert.equal(h.probe.shown.at(-1).html, 'HOME');
  const second = await h.open('b');
  assert.notEqual(first, second);
  await h.send({type:'workspace-task-message',workspaceSession:first,payload:{type:'read'}});
  await h.send({type:'workspace-task-message',workspaceSession:first,payload:{type:'receipt',passed:true}});
  await h.send({type:'read'});
  assert.deepEqual(h.probe.commands, ['read']);
  assert.throws(() => h.probe.proxies[0].createPage(), /expired/);
  const count = h.probe.messages.length;
  h.probe.proxies[0].ui.postMessage({type:'late'});
  assert.equal(h.probe.messages.length, count);
  await h.send({type:'workspace-task-message',workspaceSession:second,payload:{type:'inspect'}});
  assert.deepEqual(h.probe.commands, ['read','inspect']);
});

test('task messages stay scoped when the current file changes', async () => {
  const h = harness(); const session = await h.open('a');
  h.figma.fileKey = 'file-b';
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'read'}});
  assert.equal(h.probe.commands.length, 0);
  assert.throws(() => h.probe.proxies[0].createPage(), /file scope changed/);
});

test('chat opens without executing task and remains isolated across return and async relay', async () => {
  const h = harness();
  const session = await h.open('a', 'workspace-chat-open');
  assert.equal(h.probe.proxies.length, 0);
  assert.equal(h.probe.chatCalls.length, 1);
  assert.equal(h.probe.chatCalls[0].options.relay.token, 'host-only-secret');
  assert.equal(h.probe.shown.at(-1).html.includes('host-only-secret'), false);
  let release; h.probe.pending = new Promise(resolve => {release = resolve;});
  const running = h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'chat:queue'}});
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'chat:back'}});
  assert.notEqual(h.probe.shown.at(-1).html, 'HOME');
  release(); await running; h.probe.pending = null;
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'chat:back'}});
  assert.equal(h.probe.shown.at(-1).html, 'HOME');
  assert.equal(h.probe.closeCount, 1);
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'chat:queue'}});
  assert.deepEqual(h.probe.commands, ['chat:queue']);
});

test('React workspace bridge exposes authenticated navigation, busy events, locale persistence and legacy fallback', async () => {
  const h=harness(); const session=await h.open('a');
  const noHead=vm.runInContext("workspaceTaskHtml('<!doctype html><html lang=ko><meta charset=utf-8><body>panel</body></html>')",h.context);
  assert.match(noHead,/^<!doctype html><html lang=ko data-flow-locale="ko" data-flow-workspace="true"><script>/);
  const relay=h.probe.shown.at(-1).html.match(/<script>([\s\S]*?)<\/script>/)[1];
  const posted=[],listeners={},events=[],states=[];let legacy;
  const form={value:'unsaved form input'};
  const window={parent:{postMessage:message=>posted.push(message)},addEventListener:(type,fn)=>{listeners[type]=fn;},
    dispatchEvent:event=>events.push(event),FlowUI:{setLocale(code){this.locale=code;}},
    FlowPanel:{mount(options){legacy=options;},setState(state){states.push(state);}}};
  const document={addEventListener(){}};
  const context=vm.createContext({window,document,CustomEvent:class {constructor(type,options){this.type=type;this.detail=options.detail;}}});
  vm.runInContext(relay,context);
  vm.runInContext('parent.postMessage({pluginMessage:{type:"receipt",passed:true}},"*");',context);
  assert.equal(posted[0].pluginMessage.workspaceSession,session);assert.equal(posted[0].pluginMessage.payload.type,'receipt');
  listeners.DOMContentLoaded();assert.equal(legacy.mode,'workspace');assert.equal(legacy.active,'tasks');
  assert.equal(posted.at(-1).pluginMessage.type,'workspace-navigation-ready');
  window.FlowWorkspace.go('history');assert.equal(posted.at(-1).pluginMessage.type,'workspace-history');
  const count=posted.length;window.FlowWorkspace.go('invalid');assert.equal(posted.length,count);
  const busy={data:{pluginMessage:{workspaceSession:session,workspaceControl:true,busy:true}},stopImmediatePropagation(){}};
  listeners.message(busy);assert.equal(window.FlowWorkspace.busy,true);assert.equal(states.at(-1).busy,true);
  assert.equal(events.at(-1).type,'flow:host-busy');assert.equal(events.at(-1).detail.busy,true);
  window.FlowWorkspace.go('tasks');assert.equal(posted.length,count);
  window.FlowWorkspace.setLocale('ja');assert.equal(posted.at(-1).pluginMessage.type,'workspace-locale');
  assert.equal(posted.at(-1).pluginMessage.locale,'ja');assert.equal(form.value,'unsaved form input');
  const old={data:{pluginMessage:{workspaceSession:'old',payload:{type:'result'}}},stopImmediatePropagation(){this.stopped=true;}};
  listeners.message(old);assert.equal(old.stopped,true);
  const incoming={data:{pluginMessage:{workspaceSession:session,payload:{type:'result'}}},stopImmediatePropagation(){}};
  listeners.message(incoming);assert.equal(incoming.data.pluginMessage.type,'result');
  await h.send({type:'workspace-locale',workspaceSession:session,locale:'en'});
  assert.equal(vm.runInContext('workspaceState.locale',h.context),'en');
  await h.send({type:'workspace-locale',workspaceSession:'old',locale:'ja'});
  assert.equal(vm.runInContext('workspaceState.locale',h.context),'en');
});

class Element {
  constructor(tag, document) {this.tagName=tag;this.document=document;this.children=[];this.dataset={};this.hidden=false;this.attributes={};}
  appendChild(child) {this.children.push(child);return child;}
  replaceChildren() {this.children=[];}
  setAttribute(key,value) {this.attributes[key]=value;}
  addEventListener(type, fn) {this[type]=fn;}
  querySelectorAll() {return this.children.flatMap(child=>[...(child.tagName==='button'&&!child.disabled?[child]:[]),...child.querySelectorAll()]);}
  focus() {this.document.activeElement=this;}
}
function homeHarness() {
  const posts=[], document={activeElement:null};
  const ids=['task-list','history-list','home-status','home-status-title','home-status-body','workspace-title',
    'workspace-locale','workspace-tablist','project-filter','stage-filter','next-action','project-scope','project-subtitle','type-filter','recent-receipt','project-preview','automatic-notice','workspace-diagnostic','workspace-diagnostic-text','history-boundary','tab-tasks','tab-history','tab-codex'];
  const elements=Object.fromEntries(ids.map(id=>[id,new Element('div',document)]));
  document.getElementById=id=>elements[id]; document.createElement=tag=>new Element(tag,document);
  const dictionary=JSON.parse(fs.readFileSync(path.join(__dirname,'../figma-bridge/locales/workspace.json'),'utf8'));
  const window={addEventListener(){},FlowUI:{locale:'ko',apply(){},setLocale(code){this.locale=code;},t(key,params={}){
    let text=dictionary[key]?.[this.locale]||key;for(const [name,value]of Object.entries(params))text=text.replace('{'+name+'}',value);return text;
  }}};
  window.FlowPanel={mount(options){this.settings=options;for(const name of ['tasks','history','codex'])elements['tab-'+name].onclick=()=>options.onNavigate(name);elements['workspace-locale'].onchange=event=>options.onLocale(event.target.value);},
    setState({active,busy}){for(const name of ['tasks','history','codex']){elements['tab-'+name].disabled=!!busy;elements['tab-'+name].attributes['aria-current']=name===active?'page':undefined;}},
    status({region,title,body,state,titleText,bodyText}){elements[region].hidden=false;elements[region].dataset.state=state;elements[title].textContent=titleText;elements[body].textContent=bodyText;}};
  const context=vm.createContext({window,document,parent:{postMessage:m=>posts.push(m)}});
  vm.runInContext(home.match(/<script>([\s\S]*?)<\/script>/)[1],context);
  const receive=message=>window.onmessage({data:{pluginMessage:message}});
  const text=element=>(element.textContent||'')+element.children.map(text).join(' ');
  return {posts,document,elements,receive,text,window};
}
test('home exposes workflow, private scope, accessible project filtering, keyboard and empty states',()=>{
  const h=homeHarness(), {elements,posts,document}=h;
  h.receive({type:'workspace-tasks',workspaceSession:'home',fileKey:'file-a',locale:'ko',history:[],tasks:[
    {key:'a',title:'<script>hostile</script>',project:'Actual project',kind:'review',threadId:'t',fileKey:'file-a',pageId:'1:2',revision:'r1'},
    {key:'b',title:'Other',project:'Actual project',kind:'sync',fileKey:'file-b',revision:'r1'},
    {key:'c',title:'Read',project:'Second project',kind:'discover',threadId:'t',revision:'r1'}]});
  assert.equal(elements['next-action'].hidden,false);
  assert.equal(elements['workspace-title'].textContent,'Actual project');
  assert.equal(h.text(elements['task-list']).includes('hostile'),false,'recommended task must not repeat in list');
  assert.match(h.text(elements['task-list']),/다른 파일에서 실행/);
  assert.equal(h.text(elements['task-list']).includes('file-a'),false);
  assert.equal(h.text(elements['task-list']).includes('1:2'),false);
  const primary=elements['next-action'].querySelectorAll()[0];assert.equal(primary.className,'primary');
  primary.onclick();assert.equal(posts.at(-1).pluginMessage.key,'a');
  elements['project-filter'].onchange({target:{value:''}});
  const buttons=elements['task-list'].querySelectorAll();assert.equal(buttons.length,1);
  assert.equal(buttons[0].className,'task-hit');
  buttons[0].focus();elements['task-list'].keydown({key:'End',preventDefault(){}});assert.equal(document.activeElement,buttons.at(-1));
  elements['project-filter'].onchange({target:{value:'Second project'}});
  assert.equal(h.text(elements['task-list']).includes('hostile'),false);
  h.receive({type:'workspace-tasks',workspaceSession:'home',locale:'ko',history:[],tasks:[]});
  assert.equal(elements['home-status'].hidden,false);assert.equal(elements['home-status-title'].textContent,'준비된 작업이 없습니다');
});
test('home history marks stale revisions, never treats downloads as save acknowledgements, and changes locale instantly',()=>{
  const h=homeHarness();
  h.receive({type:'workspace-tasks',workspaceSession:'home',fileKey:'file-a',locale:'en',view:'history',focusKey:'a',tasks:[
    {key:'a',title:'Actual task',project:'Project',kind:'review',revision:'new',threadId:'t'}],history:[
    {taskKey:'a',revision:'old',time:'2026-11-10T00:00:00Z',operation:'download',status:'requested'}]});
  assert.equal(h.document.activeElement,h.elements['history-list'].querySelectorAll()[0]);
  assert.match(h.text(h.elements['history-list']),/Previous version/);
  assert.match(h.text(h.elements['history-list']),/JSON download requested/);
  h.elements['history-list'].querySelectorAll()[0].onclick();assert.equal(h.posts.at(-1).pluginMessage.key,'a');
  h.elements['workspace-locale'].onchange({target:{value:'ja'}});
  assert.match(h.text(h.elements['history-list']),/旧バージョンの記録/);
  assert.equal(h.posts.at(-1).pluginMessage.locale,'ja');
  h.elements['tab-codex'].onclick();assert.equal(h.elements['tab-codex'].attributes['aria-current'],'page');
  const chat=h.elements['task-list'].querySelectorAll()[0];
  assert.equal(chat.attributes['aria-label'],'Actual task をCodexに接続');
  chat.onclick();assert.equal(h.posts.at(-1).pluginMessage.type,'workspace-chat-open');
});

test('file-scoped history persists bounded sanitized events serially and restores valid locale',async()=>{
  const saved=new Map();let writing=0,maxWriting=0;
  const storage={async getAsync(key){return saved.get(key);},async setAsync(key,value){writing++;maxWriting=Math.max(maxWriting,writing);await Promise.resolve();saved.set(key,JSON.parse(JSON.stringify(value)));writing--;}};
  const h=harness(false,{storage});const session=await h.open('a');
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'draft-review',executionId:'forged-user-id',private:'NEVER STORE'}});
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'receipt',passed:true}});
  await h.send({type:'workspace-download',workspaceSession:session});
  let history=vm.runInContext('workspaceState.history',h.context);
  assert.deepEqual(Array.from(history,event=>event.status),['requested','readback','verified','requested']);
  assert.ok(history[0].executionId);assert.equal(history[0].executionId,history[1].executionId);assert.equal(history[1].executionId,history[2].executionId);
  assert.notEqual(history[0].executionId,'forged-user-id');assert.equal(history[3].executionId,undefined);
  assert.equal(history.at(-1).operation,'download');
  assert.equal(JSON.stringify(history).includes('PRIVATE'),false);
  for(let index=0;index<45;index++)await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'apply'}});
  assert.equal(vm.runInContext('workspaceState.history.length',h.context),80);
  await h.send({type:'workspace-history',workspaceSession:session});
  const list=await h.listing();assert.equal(list.view,'history');assert.equal(list.project,'Project A');assert.equal(list.focusKey,'a');
  await h.send({type:'workspace-locale',workspaceSession:list.workspaceSession,locale:'ja'});
  await h.send({type:'workspace-locale',workspaceSession:list.workspaceSession,locale:'xx'});
  await vm.runInContext('workspaceWrites',h.context);assert.equal(maxWriting,1);
  const stored=saved.get('figma-flow-workspace-v1:file-a');assert.equal(stored.locale,'ja');assert.equal(stored.history.length,80);
  assert.deepEqual(Object.keys(stored.history[0]).sort(),['executionId','operation','revision','status','taskKey','time']);
  const next=harness(false,{storage});const restored=await next.listing();assert.equal(restored.locale,'ja');assert.equal(restored.history.length,80);
  await next.open('b');assert.match(next.probe.shown.at(-1).html,/data-flow-locale="ja"/);
  const other=harness(false,{storage,fileKey:'file-b'});assert.equal((await other.listing()).history.length,0);
});
test('history loading keeps safe event summaries but strips malformed execution IDs',async()=>{
  const storage={async getAsync(){return {locale:'en',history:[
    {taskKey:'a',revision:'r1',time:'2026-11-10T00:00:00Z',operation:'read',status:'requested',executionId:'../forged'},
    {taskKey:'a',revision:'r1',time:'2026-11-10T00:01:00Z',operation:'read',status:'finished',executionId:'mabc-1234567890'}]};},async setAsync(){}};
  const listed=await harness(false,{storage}).listing();
  assert.equal(listed.history.length,2);assert.equal(listed.history[0].executionId,undefined);assert.equal(listed.history[1].executionId,'mabc-1234567890');
});
test('carousel receipt summaries remain bounded and discard malformed edges',()=>{
  const h=harness();
  const accepted=h.context.workspaceStoredCarousel({schema:'figma-flow-carousel-summary-v1',graph_sha256:'a'.repeat(64),
    graph_id:'graph',file_key:'file-a',page_id:'1:2',frame_key:'slides',status:'current',initial_state:'one',flow_start_node_id:'node-1',
    states:[{state_id:'one',screen_id:'WEB-one',frame_id:'node-1',title:'Team Status Overview',status:'current'},
      {state_id:'two',screen_id:'WEB-two',frame_id:'node-2',status:'current'}],
    edges:[{from:'one',to:'two',trigger:'ON_DRAG',destination_id:'node-2',direction:'LEFT',edge_id:'swipe-next'},
      {from:'two',to:'two',trigger:'NO_NAVIGATION',destination_id:null,boundary:'stay',input:'swipe_left',edge_id:'edge-stay'},
      {from:'one',to:'two',trigger:'UNSAFE',destination_id:'node-2',url:'https://outside.invalid'}]});
  assert.equal(accepted.states.length,2);
  assert.equal(accepted.states[0].title,'Team Status Overview');
  assert.deepEqual(JSON.parse(JSON.stringify(accepted.edges)),[
    {from:'one',to:'two',trigger:'ON_DRAG',destination_id:'node-2',direction:'LEFT',edge_id:'swipe-next'},
    {from:'two',to:'two',trigger:'NO_NAVIGATION',destination_id:null,boundary:'stay',input:'swipe_left',edge_id:'edge-stay'}]);
  assert.equal(h.context.workspaceStoredCarousel({...accepted,states:Array(33).fill(accepted.states[0])}),null);
  const actual=h.context.workspaceCarouselSummary({schema:'figma-flow-web-screen-discovery-v1',readback_scope:'screens',
    fileKey:'file-a',pageId:'1:2',graph_sha256:'a'.repeat(64),nodes:[{}],web_design:{graph_id:'graph',graph_sha256:'a'.repeat(64),
      carousel:{frame_key:'slides',status:'current',initial_state:'one',flow_start_node_id:'node-1',
        states:[{state_id:'one',screen_id:'WEB-one',frame_id:'node-1',title:'Team Status Overview',status:'current',reactions:[],
          hotspots:[{edge_id:'edge-stay',input:'swipe_right',trigger:null,boundary:true,destination_id:null}]},
          {state_id:'two',screen_id:'WEB-two',frame_id:'node-2',title:'Release Schedule Milestones',status:'current',reactions:[],hotspots:[]}],edges:[]}}},
    {fileKey:'file-a',pageId:'1:2'},'1:2');
  assert.equal(actual.status,'current');assert.equal(actual.graph_sha256,'a'.repeat(64));
  assert.equal(actual.states[0].title,'Team Status Overview');
  assert.equal(actual.edges[0].trigger,'NO_NAVIGATION');assert.equal(actual.edges[0].boundary,'stay');
});
test('tab hotspots and carousel click controls both become navigation edges in the summary',()=>{
  const h=harness();
  const summarize=(kind,states)=>h.context.workspaceCarouselSummary({schema:'figma-flow-web-screen-discovery-v1',readback_scope:'screens',
    fileKey:'file-a',pageId:'1:2',graph_sha256:'b'.repeat(64),nodes:[{}],web_design:{graph_id:'graph',graph_sha256:'b'.repeat(64),
      [kind]:{frame_key:'key',status:'current',initial_state:'s1',flow_start_node_id:'node-1',states}}},{fileKey:'file-a',pageId:'1:2'},'1:2');
  const tabs=summarize('tabs',[
    {state_id:'s1',screen_id:'WEB-1',frame_id:'node-1',title:'Single Queue Pipeline',status:'current',reactions:[],controls:[],
      hotspots:[{edge_id:'edge-1',input:'click',trigger:'ON_CLICK',destination_id:'node-2',boundary:false,status:'current'}]},
    {state_id:'s2',screen_id:'WEB-2',frame_id:'node-2',title:'Parallel Worker Handshake',status:'current',reactions:[],controls:[],
      hotspots:[{edge_id:'edge-2',input:'click',trigger:'ON_CLICK',destination_id:'node-1',boundary:false,status:'current'}]}]);
  assert.deepEqual(JSON.parse(JSON.stringify(tabs.edges)),[
    {from:'s1',to:'s2',trigger:'ON_CLICK',destination_id:'node-2',edge_id:'edge-1'},
    {from:'s2',to:'s1',trigger:'ON_CLICK',destination_id:'node-1',edge_id:'edge-2'}]);
  const carousel=summarize('carousel',[
    {state_id:'s1',screen_id:'WEB-1',frame_id:'node-1',status:'current',reactions:[],hotspots:[],
      controls:[{edge_id:'next-1',input:'next',trigger:'ON_CLICK',destination_id:'node-2',element_id:'el-next',status:'current'}]},
    {state_id:'s2',screen_id:'WEB-2',frame_id:'node-2',status:'current',reactions:[],hotspots:[],controls:[]}]);
  assert.deepEqual(JSON.parse(JSON.stringify(carousel.edges)),[{from:'s1',to:'s2',trigger:'ON_CLICK',destination_id:'node-2',edge_id:'next-1'}]);
});

test('a tabs readback observed during a run is stored on that run for the plugin home',()=>{
  const h=harness(false,{page:{id:'1:2',type:'PAGE'}});
  const current={task:{key:'tabs-task',revision:'r1',fileKey:'file-a',pageId:'1:2'},executionId:'exec-tabs',operation:'read'};
  h.context.workspaceObserve(current,{readback:{schema:'figma-flow-web-screen-discovery-v1',readback_scope:'screens',
    fileKey:'file-a',pageId:'1:2',graph_sha256:'c'.repeat(64),nodes:[{}],web_design:{graph_id:'devtool-tabs',graph_sha256:'c'.repeat(64),
      tabs:{frame_key:'devtool-examples',status:'current',initial_state:'tab-1',flow_start_node_id:'node-1',states:[
        {state_id:'tab-1',screen_id:'WEB-1',frame_id:'node-1',title:'Single Queue Pipeline',status:'current',reactions:[],controls:[],
          hotspots:[{edge_id:'edge-1',input:'click',trigger:'ON_CLICK',destination_id:'node-2',boundary:false,status:'current'}]},
        {state_id:'tab-2',screen_id:'WEB-2',frame_id:'node-2',title:'Parallel Worker Handshake',status:'current',reactions:[],controls:[],
          hotspots:[{edge_id:'edge-2',input:'click',trigger:'ON_CLICK',destination_id:'node-1',boundary:false,status:'current'}]}]}}}});
  const stored=JSON.parse(vm.runInContext('JSON.stringify(workspaceState.history)',h.context));
  const event=stored.find(row=>row.taskKey==='tabs-task'&&row.executionId==='exec-tabs');
  assert.equal(event?.carousel?.frame_key,'devtool-examples');
  assert.deepEqual(event.carousel.states.map(state=>state.title),['Single Queue Pipeline','Parallel Worker Handshake']);
  assert.equal(event.carousel.edges.length,2);
});

test('a disclosure readback attaches the prototype summary on both workspace observe and remote controlExecute paths',async()=>{
  const disclosureReadback={schema:'figma-flow-web-screen-discovery-v1',readback_scope:'screens',
    fileKey:'file-a',pageId:'1:2',graph_sha256:'d'.repeat(64),native_edit:{operation:'apply',applied:true},nodes:[{}],
    web_design:{graph_id:'saas-faq',graph_sha256:'d'.repeat(64),
      screens:[{screen_id:'WEB-1'},{screen_id:'WEB-2'},{screen_id:'WEB-3'}],
      disclosure:{frame_key:'faq',status:'current',initial_state:'disclosure-1',flow_start_node_id:'1:10',states:[
        {state_id:'disclosure-1',screen_id:'WEB-1',frame_id:'1:10',title:'All closed',status:'current',reactions:[],controls:[],
          hotspots:[{edge_id:'edge-1',input:'click',trigger:'ON_CLICK',destination_id:'1:11',boundary:false,status:'current'},
            {edge_id:'edge-5',input:'click',trigger:'ON_CLICK',destination_id:'1:12',boundary:false,status:'current'}]},
        {state_id:'disclosure-2',screen_id:'WEB-2',frame_id:'1:11',title:'What is PlanHub?',status:'current',reactions:[],controls:[],
          hotspots:[{edge_id:'edge-2',input:'click',trigger:'ON_CLICK',destination_id:'1:10',boundary:false,status:'current'},
            {edge_id:'edge-3',input:'click',trigger:'ON_CLICK',destination_id:'1:12',boundary:false,status:'current'}]},
        {state_id:'disclosure-3',screen_id:'WEB-3',frame_id:'1:12',title:'How do I create my first workspace?',status:'current',reactions:[],controls:[],
          hotspots:[{edge_id:'edge-4',input:'click',trigger:'ON_CLICK',destination_id:'1:10',boundary:false,status:'current'},
            {edge_id:'edge-6',input:'click',trigger:'ON_CLICK',destination_id:'1:11',boundary:false,status:'current'}]}]}}};

  // 1. Direct workspaceObserve path.
  const h=harness(false,{page:{id:'1:2',type:'PAGE'}});
  const current={task:{key:'faq-task',revision:'r1',fileKey:'file-a',pageId:'1:2'},executionId:'exec-faq',operation:'apply'};
  h.context.workspaceObserve(current,{readback:disclosureReadback});
  const observedHistory=JSON.parse(vm.runInContext('JSON.stringify(workspaceState.history)',h.context));
  const observedEvent=observedHistory.find(row=>row.taskKey==='faq-task'&&row.executionId==='exec-faq'&&row.carousel);
  assert.equal(observedEvent?.carousel?.schema,'figma-flow-carousel-summary-v1');
  assert.equal(observedEvent?.carousel?.frame_key,'faq');
  assert.equal(observedEvent?.carousel?.initial_state,'disclosure-1');
  assert.equal(observedEvent?.carousel?.flow_start_node_id,'1:10');
  assert.deepEqual(observedEvent.carousel.states.map(state=>state.title),
    ['All closed','What is PlanHub?','How do I create my first workspace?']);
  assert.equal(observedEvent.carousel.edges.length,6);
  assert.deepEqual(observedEvent.carousel.edges[0],
    {from:'disclosure-1',to:'disclosure-2',trigger:'ON_CLICK',destination_id:'1:11',edge_id:'edge-1'});

  // 2. Remote controlExecute path (verifies workspace_control.js attaches summary to the terminal readback history entry).
  const controlSource=fs.readFileSync(path.join(__dirname,'../figma-bridge/workspace_control.js'),'utf8');
  const remote=harness(false,{kind:'native-edit',page:{id:'1:2',type:'PAGE'}});
  vm.runInContext(controlSource,remote.context);
  const modelJson=JSON.stringify({session:'sess-faq',web_screen_receipt:{graph_sha256:'d'.repeat(64),screen_ids:['WEB-1','WEB-2','WEB-3']}});
  const faqTask={
    key:'faq-remote',title:'FAQ Disclosure',project:'Project A',kind:'native-edit',revision:'r1',fileKey:'file-a',pageId:'1:2',
    run(){
      const scoped=remote.context.workspaceTaskFigma();
      scoped.showUI(`<html><head><script type="application/json" id="flow-model">${modelJson}</script></head><body></body></html>`,{width:480,height:640});
      scoped.ui.onmessage=async message=>{
        scoped.ui.postMessage({session:message.session,operation:message.type,readback:disclosureReadback});
      };
    }
  };
  const data=await remote.context.controlExecute(faqTask,{
    key:'faq-remote',revision:'r1',file_key:'file-a',page_id:'1:2',operation:'apply',
    claim_id:'1'.repeat(32),session_id:'s1',id:'op1',deadline:Math.floor(Date.now()/1000)+60
  });
  assert.equal(data.web_design.disclosure.frame_key,'faq');
  const remoteHistory=JSON.parse(vm.runInContext('JSON.stringify(workspaceState.history)',remote.context));
  const readbackRow=remoteHistory.find(row=>row.taskKey==='faq-remote'&&row.status==='readback');
  assert.equal(readbackRow?.carousel?.schema,'figma-flow-carousel-summary-v1');
  assert.equal(readbackRow?.carousel?.frame_key,'faq');
  assert.equal(readbackRow?.carousel?.edges.length,6);
});

test('carousel start selection requires the current task readback and exact native frame',async()=>{
  const page={id:'1:2',type:'PAGE',flowStartingPoints:[{nodeId:'1:3',name:'Carousel'}],async loadAsync(){}};
  const values={'figma-flow-web-design-id':'graph/WEB-one','figma-flow-web-design-sha256':'a'.repeat(64)};
  const frame={id:'1:3',type:'FRAME',parent:page,getPluginData:key=>values[key]||''};
  page.children=[frame];
  const h=harness(false,{kind:'native-edit',page,nodes:[frame]});const session=await h.open('a');
  const summary=h.context.workspaceStoredCarousel({schema:'figma-flow-carousel-summary-v1',graph_sha256:'a'.repeat(64),
    graph_id:'graph',file_key:'file-a',page_id:'1:2',frame_key:'slides',status:'current',initial_state:'one',flow_start_node_id:'1:3',
    states:[{state_id:'one',screen_id:'WEB-one',frame_id:'1:3',status:'current'},
      {state_id:'two',screen_id:'WEB-two',frame_id:'1:4',status:'current'}],edges:[]});
  vm.runInContext(`workspaceState.history.push({taskKey:'a',revision:'r1',operation:'apply',status:'readback',executionId:'exec-a',carousel:${JSON.stringify(summary)}})`,h.context);
  const active=vm.runInContext('workspaceActive',h.context);
  await h.context.workspaceSelectCarousel(active,{taskKey:'a',revision:'r1',executionId:'exec-a',stateId:'one',nodeId:'1:3'});
  assert.equal(page.selection.length,1);assert.equal(page.selection[0].id,'1:3');assert.deepEqual(Array.from(h.probe.scrolled),['1:3']);
  assert.equal(h.probe.messages.at(-1).payload.type,'workspace-carousel-selected');
  const receipt=await h.context.workspaceSelectCarousel(active,{taskKey:'a',revision:'r1',executionId:'exec-a',stateId:'one',nodeId:'1:3',action:'present'});
  assert.equal(h.probe.external.at(-1),'https://www.figma.com/proto/file-a/SaaS?node-id=1-3&starting-point-node-id=1-3&page-id=1-2&scaling=scale-down');
  assert.equal(h.probe.external.length,1);
  assert.deepEqual(JSON.parse(JSON.stringify(receipt)),{schema:'figma-flow-carousel-action-v1',operation:'carousel-present',taskKey:'a',revision:'r1',
    fileKey:'file-a',pageId:'1:2',nodeId:'1:3',executionId:'exec-a',stateId:'one',url:'https://www.figma.com/proto/file-a/SaaS?node-id=1-3&starting-point-node-id=1-3&page-id=1-2&scaling=scale-down',presentation:'openExternal-requested'});
  assert.equal(Object.hasOwn(receipt,'workspaceSession'),false);
  assert.equal(h.probe.messages.at(-1).payload.type,'workspace-carousel-presented');
  await assert.rejects(h.context.workspaceSelectCarousel(active,{taskKey:'a',revision:'r1',executionId:'exec-a',stateId:'two',nodeId:'node-2'}),/stale or outside/);
  assert.equal(h.probe.external.length,1);
  assert.equal(h.probe.messages.at(-1).payload.type,'workspace-carousel-presented');
  page.flowStartingPoints=[];
  await assert.rejects(h.context.workspaceSelectCarousel(active,{taskKey:'a',revision:'r1',executionId:'exec-a',stateId:'one',nodeId:'1:3'}),/no longer a Figma flow start/);
  assert.equal(h.probe.external.length,1);
});
test('workspace home Present routes the top-level message through current file and task pins',async()=>{
  const page={id:'1:2',type:'PAGE',flowStartingPoints:[{nodeId:'1:3',name:'Carousel'}],async loadAsync(){}};
  const values={'figma-flow-web-design-id':'graph/WEB-one','figma-flow-web-design-sha256':'a'.repeat(64)};
  const frame={id:'1:3',type:'FRAME',parent:page,getPluginData:key=>values[key]||''};
  page.children=[frame];
  const h=harness(false,{kind:'native-edit',page,nodes:[frame]});
  const home=await h.listing();
  const summary=h.context.workspaceStoredCarousel({schema:'figma-flow-carousel-summary-v1',graph_sha256:'a'.repeat(64),
    graph_id:'graph',file_key:'file-a',page_id:'1:2',frame_key:'slides',status:'current',initial_state:'one',flow_start_node_id:'1:3',
    states:[{state_id:'one',screen_id:'WEB-one',frame_id:'1:3',title:'Team Status Overview',status:'current'},
      {state_id:'two',screen_id:'WEB-two',frame_id:'1:4',title:'Release Schedule Milestones',status:'current'}],edges:[]});
  vm.runInContext(`workspaceState.history.push({taskKey:'a',revision:'r1',operation:'apply',status:'readback',executionId:'exec-home',carousel:${JSON.stringify(summary)}})`,h.context);
  await h.send({type:'workspace-carousel-present',workspaceSession:home.workspaceSession,taskKey:'a',revision:'r1',
    executionId:'exec-home',stateId:'one',nodeId:'1:3'});
  assert.equal(h.probe.external.at(-1),'https://www.figma.com/proto/file-a/SaaS?node-id=1-3&starting-point-node-id=1-3&page-id=1-2&scaling=scale-down');
  assert.equal(h.probe.messages.at(-1).type,'workspace-carousel-presented');
  assert.equal(h.probe.messages.at(-1).workspaceSession,home.workspaceSession);
  const count=h.probe.external.length;
  await h.send({type:'workspace-carousel-present',workspaceSession:home.workspaceSession,taskKey:'a',revision:'stale',
    executionId:'exec-home',stateId:'one',nodeId:'1:3'});
  assert.equal(h.probe.external.length,count);
  assert.equal(h.probe.messages.at(-1).type,'workspace-carousel-error');
});
test('workspace home Select switches to the pinned page, selects and scrolls the start frame without opening external URL',async()=>{
  const startPage={id:'1:1',type:'PAGE',selection:[]};
  const targetPage={id:'1:2',type:'PAGE',loaded:0,selection:[],flowStartingPoints:[{nodeId:'1:3',name:'Carousel'}],async loadAsync(){this.loaded++;}};
  const values={'figma-flow-web-design-id':'graph/WEB-one','figma-flow-web-design-sha256':'a'.repeat(64)};
  const frame={id:'1:3',type:'FRAME',parent:targetPage,getPluginData:key=>values[key]||''};
  targetPage.children=[frame];
  const h=harness(false,{kind:'native-edit',page:startPage,nodes:[targetPage,frame]});
  const home=await h.listing();
  const summary=h.context.workspaceStoredCarousel({schema:'figma-flow-carousel-summary-v1',graph_sha256:'a'.repeat(64),
    graph_id:'graph',file_key:'file-a',page_id:'1:2',frame_key:'slides',status:'current',initial_state:'one',flow_start_node_id:'1:3',
    states:[{state_id:'one',screen_id:'WEB-one',frame_id:'1:3',title:'Team Status Overview',status:'current'},
      {state_id:'two',screen_id:'WEB-two',frame_id:'1:4',title:'Release Schedule Milestones',status:'current'}],edges:[]});
  vm.runInContext(`workspaceState.history.push({taskKey:'a',revision:'r1',operation:'apply',status:'readback',executionId:'exec-home',carousel:${JSON.stringify(summary)}})`,h.context);
  await h.send({type:'workspace-carousel-select',workspaceSession:home.workspaceSession,taskKey:'a',revision:'r1',
    executionId:'exec-home',stateId:'one',nodeId:'1:3'});
  assert.equal(targetPage.loaded,1);
  assert.equal(h.figma.currentPage.id,'1:2');
  assert.equal(startPage.selection.length,0);
  assert.equal(targetPage.selection.length,1);
  assert.equal(targetPage.selection[0].id,'1:3');
  assert.deepEqual(Array.from(h.probe.scrolled),['1:3']);
  assert.equal(h.probe.external.length,0);
  assert.deepEqual(JSON.parse(JSON.stringify(h.probe.messages.at(-1))),{type:'workspace-carousel-selected',
    workspaceSession:home.workspaceSession,executionId:'exec-home',stateId:'one',nodeId:'1:3'});
});
test('signed carousel navigation aborts if the active page changes while loading its pinned page',async()=>{
  let h;
  const otherPage={id:'1:1',type:'PAGE',selection:[]};
  const targetPage={id:'1:2',type:'PAGE',selection:[],flowStartingPoints:[{nodeId:'1:3',name:'Carousel'}],async loadAsync(){h.figma.currentPage=otherPage;}};
  const values={'figma-flow-web-design-id':'graph/WEB-one','figma-flow-web-design-sha256':'a'.repeat(64)};
  const frame={id:'1:3',type:'FRAME',parent:targetPage,getPluginData:key=>values[key]||''};targetPage.children=[frame];
  h=harness(false,{kind:'native-edit',page:targetPage,nodes:[targetPage,otherPage,frame]});
  const home=await h.listing();
  const summary=h.context.workspaceStoredCarousel({schema:'figma-flow-carousel-summary-v1',graph_sha256:'a'.repeat(64),
    graph_id:'graph',file_key:'file-a',page_id:'1:2',frame_key:'slides',status:'current',initial_state:'one',flow_start_node_id:'1:3',
    states:[{state_id:'one',screen_id:'WEB-one',frame_id:'1:3',status:'current'},{state_id:'two',screen_id:'WEB-two',frame_id:'1:4',status:'current'}],edges:[]});
  vm.runInContext(`workspaceState.history.push({taskKey:'a',revision:'r1',operation:'read',status:'readback',executionId:'exec-signed',carousel:${JSON.stringify(summary)}})`,h.context);
  await assert.rejects(h.context.workspaceSelectCarousel(null,{taskKey:'a',revision:'r1',executionId:'exec-signed',stateId:'one',nodeId:'1:3',
    workspaceSession:home.workspaceSession,deadline:Date.now()/1000+20},true),/active Figma file\/page changed/);
  assert.equal(h.figma.currentPage.id,'1:1');assert.equal(targetPage.selection.length,0);assert.equal(h.probe.external.length,0);
});
test('workspace home carousel actions reject forged, missing, mismatched-execution, non-remote-active, and expired sessions',async()=>{
  const startPage={id:'1:1',type:'PAGE',selection:[]};
  const targetPage={id:'1:2',type:'PAGE',selection:[],flowStartingPoints:[{nodeId:'1:3',name:'Carousel'}],async loadAsync(){}};
  const values={'figma-flow-web-design-id':'graph/WEB-one','figma-flow-web-design-sha256':'a'.repeat(64)};
  const frame={id:'1:3',type:'FRAME',parent:targetPage,getPluginData:key=>values[key]||''};
  targetPage.children=[frame];
  const h=harness(false,{kind:'native-edit',page:startPage,nodes:[targetPage,frame]});
  const home=await h.listing();
  const summary=h.context.workspaceStoredCarousel({schema:'figma-flow-carousel-summary-v1',graph_sha256:'a'.repeat(64),
    graph_id:'graph',file_key:'file-a',page_id:'1:2',frame_key:'slides',status:'current',initial_state:'one',flow_start_node_id:'1:3',
    states:[{state_id:'one',screen_id:'WEB-one',frame_id:'1:3',title:'Team Status Overview',status:'current'},
      {state_id:'two',screen_id:'WEB-two',frame_id:'1:4',title:'Release Schedule Milestones',status:'current'}],edges:[]});
  vm.runInContext(`workspaceState.history.push({taskKey:'a',revision:'r1',operation:'apply',status:'readback',executionId:'exec-home',carousel:${JSON.stringify(summary)}})`,h.context);
  const messageCountBefore=h.probe.messages.length;
  for(const badSession of ['forged-session',undefined,null,'']){
    for(const type of ['workspace-carousel-select','workspace-carousel-present']){
      await h.send({type,workspaceSession:badSession,taskKey:'a',revision:'r1',executionId:'exec-home',stateId:'one',nodeId:'1:3'});
    }
  }
  assert.equal(h.probe.messages.length,messageCountBefore);
  assert.equal(h.figma.currentPage.id,'1:1');
  assert.equal(targetPage.selection.length,0);
  assert.equal(h.probe.scrolled,undefined);
  assert.equal(h.probe.external.length,0);

  await h.send({type:'workspace-carousel-select',workspaceSession:home.workspaceSession,taskKey:'a',revision:'r1',
    executionId:'wrong-exec',stateId:'one',nodeId:'1:3'});
  assert.equal(h.probe.messages.at(-1).type,'workspace-carousel-error');
  assert.equal(h.probe.messages.at(-1).workspaceSession,home.workspaceSession);
  assert.equal(h.figma.currentPage.id,'1:1');
  assert.equal(targetPage.selection.length,0);
  assert.equal(h.probe.external.length,0);

  const taskSession=await h.open('a');
  for(const type of ['workspace-carousel-select','workspace-carousel-present']){
    await h.send({type,workspaceSession:home.workspaceSession,taskKey:'a',revision:'r1',executionId:'exec-home',stateId:'one',nodeId:'1:3'});
    assert.equal(h.probe.messages.at(-1).type,'workspace-carousel-error');
    assert.match(h.probe.messages.at(-1).message,/session changed/);
  }
  assert.equal(h.figma.currentPage.id,'1:1');
  assert.equal(targetPage.selection.length,0);
  assert.equal(h.probe.external.length,0);

  await h.send({type:'workspace-back',workspaceSession:taskSession});
  const nextHome=await h.listing();
  assert.notEqual(nextHome.workspaceSession,home.workspaceSession);
  const countAfterReturn=h.probe.messages.length;
  for(const type of ['workspace-carousel-select','workspace-carousel-present']){
    await h.send({type,workspaceSession:home.workspaceSession,taskKey:'a',revision:'r1',executionId:'exec-home',stateId:'one',nodeId:'1:3'});
  }
  assert.equal(h.probe.messages.length,countAfterReturn);
  assert.equal(h.figma.currentPage.id,'1:1');
  assert.equal(targetPage.selection.length,0);
  assert.equal(h.probe.external.length,0);
});
test('late storage loading cannot populate an expired home session or admit a forged verification',async()=>{
  let release;const storage={getAsync:()=>new Promise(resolve=>{release=resolve;}),async setAsync(){}};
  const h=harness(false,{storage});const pending=h.listing();
  vm.runInContext('workspaceHome()',h.context);release({locale:'en',history:[{taskKey:'a',revision:'r1',time:'2026-11-10',operation:'evil',status:'finished'}]});
  await pending;assert.equal(h.probe.messages.some(message=>message.type==='workspace-tasks'),false);
  const list=await h.listing();assert.equal(list.locale,'en');assert.equal(list.history.length,0);
  const session=await h.open('a');await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'receipt',passed:true}});
  assert.equal(vm.runInContext('workspaceState.history.length',h.context),0);
});

test('ignored import remains requested; actual native start is needed for finish; remote UI stays home',async()=>{
  const h=harness();const session=await h.open('a');
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'import'}});
  assert.deepEqual(Array.from(vm.runInContext('workspaceState.history',h.context),event=>event.status),['requested']);
  h.probe.emitBusyStart=true;
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'import'}});
  assert.equal(vm.runInContext('workspaceState.history.at(-1).status',h.context),'finished');
  await h.send({type:'workspace-back',workspaceSession:session});
  const homeSession=(await h.listing()).workspaceSession;let ticks=0;
  h.context.workspaceControlTick=async()=>{ticks++;};
  await h.send({type:'workspace-control-tick',workspaceSession:'foreign',fileKey:'file-a'});
  assert.equal(ticks,0);
  await h.send({type:'workspace-control-tick',workspaceSession:homeSession,fileKey:'file-a'});assert.equal(ticks,1);
  const count=h.probe.shown.length;
  const remote=await vm.runInContext("workspaceOpen(FLOW_TASKS[0],'remote')",h.context);
  assert.equal(h.probe.shown.length,count);assert.ok(remote.html.includes('data-flow-locale'));
  const outputs=[];remote.onOutput=message=>outputs.push(message);
  const before=h.probe.messages.length;await remote.handler({type:'apply'});
  assert.equal(h.probe.messages.length,before);assert.ok(outputs.some(message=>message.readback));
  await h.send({type:'workspace-control-tick',workspaceSession:homeSession,fileKey:'file-a'});assert.equal(ticks,2);
});

test('workbench uses vetted project artwork, one primary next step, and admitted production phase before review',()=>{
  const h=homeHarness();
  const src='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jnd0AAAAASUVORK5CYII=';
  const tasks=[
    {key:'review',title:'Compare actual candidates',project:'Studio',kind:'review',revision:'r1',preview:[{title:'Actual north',src},{title:'Actual south',src}]},
    {key:'production',title:'Import selected direction',project:'Studio',kind:'import',revision:'p1',productionAdmitted:true},
    {key:'paired',title:'Sync prepared app',project:'Studio',kind:'sync',revision:'s1',paired:true}];
  h.receive({type:'workspace-tasks',workspaceSession:'home',fileKey:'f',locale:'en',history:[],tasks});
  assert.equal(h.elements['project-scope'].hidden,true);
  assert.equal(h.elements['project-preview'].children.length,2);
  assert.equal(h.elements['project-preview'].children[0].children[0].src,src);
  assert.equal(h.elements['project-preview'].children[0].children[0].alt,'Actual north');
  assert.equal(h.text(h.elements['task-list']).includes('Import selected direction'),false);
  const primary=h.elements['next-action'].querySelectorAll()[0];primary.onclick();assert.equal(h.posts.at(-1).pluginMessage.key,'production');
  assert.equal(h.elements['task-list'].querySelectorAll().some(button=>button.className==='primary'),false);
  assert.equal(h.elements['task-list'].querySelectorAll().length,2);
  h.receive({type:'workspace-tasks',workspaceSession:'home',fileKey:'f',locale:'en',tasks,history:[
    {taskKey:'production',revision:'p1',operation:'import',status:'finished',time:'2026-11-10T00:00:00Z'}]});
  h.elements['next-action'].querySelectorAll()[0].onclick();assert.equal(h.posts.at(-1).pluginMessage.key,'paired');
  assert.equal(h.elements['recent-receipt'].hidden,false);
  assert.match(h.text(h.elements['recent-receipt']),/Operation finished/);
  tasks[0].preview=[{title:'unsafe',src:'https://foreign.example/image.png'}];
  tasks[1].productionAdmitted=false;
  h.receive({type:'workspace-tasks',workspaceSession:'home',fileKey:'f',locale:'en',tasks,history:[]});
  assert.equal(h.elements['project-preview'].hidden,true);
  h.elements['next-action'].querySelectorAll()[0].onclick();assert.equal(h.posts.at(-1).pluginMessage.key,'review','pairing alone must not imply an approved later phase');
});

test('public workspace metadata forwards only bounded PNG previews and admitted booleans',async()=>{
  const h=harness();
  vm.runInContext(`FLOW_TASKS[0].preview=[{title:'Actual',src:'data:image/png;base64,iVBORw0KGgoAAA='},
    {title:'Foreign',src:'https://foreign.example/a.png'},{title:'SVG',src:'data:image/svg+xml,<svg/>'}];
    FLOW_TASKS[0].paired=true;FLOW_TASKS[0].productionAdmitted=true;FLOW_TASKS[0].handoff={secret:'NEVER SHOW'};`,h.context);
  const data=(await h.listing()).tasks[0];
  assert.equal(data.preview.length,1);assert.equal(data.preview[0].title,'Actual');
  assert.equal(data.paired,true);assert.equal(data.productionAdmitted,true);
  assert.equal(JSON.stringify(data).includes('NEVER SHOW'),false);
});

test('completed later phase recommends its actual receipt without reopening completed import',()=>{
  const h=homeHarness();
  const tasks=[
    {key:'review',title:'Compare directions',project:'Studio',kind:'review',revision:'r1'},
    {key:'production',title:'Selected production import',project:'Studio',kind:'import',revision:'p1',productionAdmitted:true},
    {key:'app',title:'Paired app result',project:'Studio',kind:'sync',revision:'s1',paired:true}];
  const history=[
    {taskKey:'production',revision:'p1',operation:'import',status:'finished',time:'2026-11-10T00:00:00Z'},
    {taskKey:'app',revision:'s1',operation:'sync',status:'finished',time:'2026-11-10T00:01:00Z'}];
  h.receive({type:'workspace-tasks',workspaceSession:'home',fileKey:'f',locale:'en',tasks,history});
  assert.match(h.text(h.elements['next-action']),/Latest receipt/);
  assert.match(h.text(h.elements['next-action']),/Paired app result/);
  assert.equal(h.text(h.elements['next-action']).includes('Selected production import'),false);
  const primary=h.elements['next-action'].querySelectorAll()[0];assert.equal(primary.textContent,'View receipt');
  const before=h.posts.length;primary.onclick();assert.equal(h.posts.length,before,'receipt navigation must not dispatch a task');
  assert.equal(h.elements['tab-history'].attributes['aria-current'],'page');
  assert.match(h.text(h.elements['history-list']),/Operation finished/);
  assert.equal(h.document.activeElement,h.elements['history-list'].querySelectorAll()[0]);
  h.elements['history-list'].querySelectorAll()[0].onclick();assert.equal(h.posts.at(-1).pluginMessage.key,'app');
  const upstream=h.elements['history-list'].children.find(row=>h.text(row).includes('Selected production import'));
  upstream.querySelectorAll()[0].onclick();assert.equal(h.posts.at(-1).pluginMessage.key,'production','manual upstream route remains available');
  h.receive({type:'workspace-tasks',workspaceSession:'home',fileKey:'f',locale:'ja',tasks,history});
  assert.match(h.text(h.elements['next-action']),/直近の実行結果/);
  assert.equal(h.elements['next-action'].querySelectorAll()[0].textContent,'結果を見る');
  assert.match(home,/workspace.switchProject/);
  assert.match(home,/\/\* FLOW_STANDALONE_VIEW \*\//,'legacy per-view styles are projected from their shared graph');
  assert.equal(standaloneViews.views.workspace.values.previewImageHeight,'144px');
});

test('real React workspace compiles with shared components and Lucide and preserves result-first policy',()=>{
  const {createRequire}=require('node:module');
  const {spawnSync}=require('node:child_process');
  const panelRoot=path.join(__dirname,'../panel-ui');
  const panelRequire=createRequire(path.join(panelRoot,'package.json'));
  const {buildSync}=panelRequire('esbuild');
  const entry=`
import assert from 'node:assert/strict';
import fs from 'node:fs';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import Workspace,{selectRecommendation,workspacePreviews} from './src/Workspace.jsx';
import {Shell,PanelContext} from './src/components.jsx';
globalThis.window={};
const dictionary=JSON.parse(fs.readFileSync('../figma-bridge/locales/workspace.json','utf8'));
const translate=(locale)=>(key,params={})=>{let text=dictionary[key]?.[locale]||key;for(const [name,value]of Object.entries(params))text=text.replace('{'+name+'}',value);return text;};
const tasks=[
 {key:'review',title:'Actual review',project:'Studio',kind:'review',revision:'r1'},
 {key:'import',title:'Actual selected import',project:'Studio',kind:'import',revision:'i1',productionAdmitted:true},
 {key:'sync',title:'Actual paired app',project:'Studio',kind:'sync',revision:'s1',paired:true,threadId:'thread'}];
const model={tasks,fileKey:'f',history:[
 {taskKey:'import',revision:'i1',operation:'import',status:'finished',time:'2026-11-10T00:00:00Z'},
 {taskKey:'sync',revision:'s1',operation:'sync',status:'finished',time:'2026-11-10T00:01:00Z'}]};
assert.equal(selectRecommendation(model,tasks).task.key,'sync');
assert.equal(selectRecommendation(model,tasks).inspect,true);
assert.equal(workspacePreviews({preview:[{title:'foreign',src:'https://foreign.example/image.png'}]}).length,0);
function render(locale,source=model){const t=translate(locale);return renderToStaticMarkup(<PanelContext.Provider value={{locale,t,setLocale(){},hostBusy:false}}><Workspace model={source} locale={locale} t={t} send={()=>{throw Error('render must not dispatch');}} Shell={Shell}/></PanelContext.Provider>);}
const en=render('en');assert(en.includes('View receipt'));assert(en.includes('Actual paired app'));assert(en.includes('<svg'));assert(!en.includes('<style'));
assert.equal((en.match(/panel-action primary/g)||[]).length,1);
assert(render('ja').includes('結果を見る'));assert(render('ko').includes('결과 보기'));
const historyModel={...model,view:'history',history:[
 {taskKey:'import',revision:'i1',operation:'import',status:'requested',executionId:'exec-1',time:'2026-11-10T00:00:00Z'},
 {taskKey:'import',revision:'i1',operation:'import',status:'finished',executionId:'exec-1',time:'2026-11-10T00:01:00Z'},
 {taskKey:'sync',revision:'s1',operation:'download',status:'requested',time:'2026-11-10T00:02:00Z'}]};
const historyHtml=render('en',historyModel);assert(historyHtml.includes('Current task states'));assert(historyHtml.includes('Pending'));assert(historyHtml.includes('Operation finished'));assert(historyHtml.includes('JSON download requested'));assert(historyHtml.includes('Unlinked legacy history'));assert(historyHtml.includes('2 steps'));
const laterProject={key:'other',title:'Other admitted project',project:'Other',kind:'import',revision:'o1',productionAdmitted:true};
assert.equal(selectRecommendation({...model,tasks:[...tasks,laterProject]},[...tasks,laterProject]).task.key,'other','later phase in another project must not hide this project pending work');
console.log('Compiled React workspace/shared components/Lucide,3 locales and phase/result policy verified.');
`;
  const plugin=JSON.parse(fs.readFileSync(path.join(__dirname,'../plugin.json'),'utf8'));
  const common=JSON.parse(fs.readFileSync(path.join(__dirname,'../figma-bridge/locales/common.json'),'utf8'));
  const nodePaths=process.env.NODE_PATH?process.env.NODE_PATH.split(path.delimiter).filter(Boolean):[];
  const built=buildSync({stdin:{contents:entry,resolveDir:panelRoot,loader:'jsx'},absWorkingDir:panelRoot,
    ...(nodePaths.length?{nodePaths}:{}),
    bundle:true,write:false,platform:'node',format:'cjs',jsx:'automatic',define:{'process.env.NODE_ENV':'"production"',__FLOW_DISPLAY_NAME__:JSON.stringify(plugin.extensions['com.openai'].interface.displayName),__FLOW_LOCALES__:JSON.stringify(Object.keys(Object.values(common)[0]))},logLevel:'silent'});
  const run=spawnSync(process.execPath,['-e',built.outputFiles[0].text],{cwd:panelRoot,encoding:'utf8'});
  assert.equal(run.status,0,run.stdout+run.stderr);
  assert.match(run.stdout,/Compiled React workspace/);
});

test('every prepared scoped native edit registers in the actual host', async()=>{
  const h=harness(false,{kind:'native-edit'});
  const listed=await h.listing();
  assert(listed.tasks.some(task=>task.key==='a'&&task.kind==='native-edit'));
});

test('an observed failure followed by a thrown error produces one failed execution step', async()=>{
  const h=harness(); const session=await h.open('a');
  h.probe.errorThenThrow=true;
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'read'}});
  const history=vm.runInContext('workspaceState.history',h.context);
  const failed=history.filter(event=>event.status==='failed');
  assert.equal(failed.length,1,'one native failure must be one execution step');
  assert.equal(failed[0].executionId,history.find(event=>event.status==='requested').executionId);
});

test('automatic profile observes the current scope and rejects manual panel overrides', async()=>{
  const h=harness(false,{profile:true,currentUser:{id:'user-1',name:'Ada Example'},page:{id:'1:2',type:'PAGE'},kind:'native-edit'});
  const listed=await h.listing();
  assert.equal(listed.profile.context.userId,'user-1');
  assert.equal(listed.profile.context.userName,'Ada Example');
  assert.equal(listed.profile.context.fileKey,'file-a');
  assert.equal(listed.profile.context.pageId,'1:2');
  assert.equal(listed.profile.context.editorType,'figma');
  assert.equal(listed.profile.context.mode,'default');
  assert.equal(listed.profile.needsSetup,false);
  assert.equal(listed.profile.capabilities.designRead,true);
  assert.equal(listed.profile.capabilities.designEdit,true);
  assert.equal(listed.tasks.find(task=>task.kind==='native-edit').profileCanOpen,true,
    'mixed read/write native edit remains openable through its read operation');
  assert.equal(listed.tasks.find(task=>task.kind==='review').profileCanOpen,true,
    'review task can be requested on first launch without setup');
  const tasksBefore=JSON.stringify(listed.tasks), historyBefore=JSON.stringify(listed.history);
  assert.equal(tasksBefore.includes('user-1'),false);
  assert.equal(tasksBefore.includes('Ada Example'),false);
  assert.equal(historyBefore.includes('user-1'),false);
  assert.equal(historyBefore.includes('Ada Example'),false);
  await h.send({type:'workspace-profile-save',workspaceSession:listed.workspaceSession,fileKey:'file-a',pageId:'1:2',plan:'professional',seat:'full'});
  assert.equal(h.probe.messages.some(message=>message.type==='workspace-profile-saved'),false);
  assert.deepEqual(Object.keys(h.probe.profileStore).filter(key=>key.endsWith(':settings')),[]);
  h.probe.profileStore['figma-flow-profile-v1:user-1:file-a:settings']={version:1,plan:'professional',seat:'full'};
  const saved=await h.listing();
  assert.equal(saved.profile.needsSetup,false);
  assert.equal(JSON.stringify(saved.profile.declared),JSON.stringify({plan:'professional',seat:'full'}));
  assert.equal(saved.profile.source.plan,'user');
  assert.equal(saved.profile.storage,'local');
  assert.equal(saved.profile.capabilities.designEdit,true);
  assert.ok(saved.tasks.every(task=>task.profileCanOpen===true));
  h.context.controlState('finished',false);
  assert.equal(JSON.stringify(h.probe.messages.at(-1)).includes('user-1'),false,'control summaries must not carry profile identity');
  assert.equal(JSON.stringify(h.probe.messages.at(-1)).includes('Ada Example'),false);
  const storageBefore=JSON.stringify(h.probe.profileStore);
  await h.send({type:'workspace-profile-save',workspaceSession:'stale-home',fileKey:'file-a',pageId:'1:2',plan:'enterprise',seat:'full'});
  await h.send({type:'workspace-profile-save',workspaceSession:listed.workspaceSession,fileKey:'other-file',pageId:'1:2',plan:'enterprise',seat:'full'});
  h.figma.currentPage={id:'other-page',type:'PAGE'};
  await h.send({type:'workspace-profile-save',workspaceSession:listed.workspaceSession,fileKey:'file-a',pageId:'1:2',plan:'enterprise',seat:'full'});
  assert.equal(JSON.stringify(h.probe.profileStore),storageBefore,'stale session/file/page claims must not write profile storage');

  const devStore={async getAsync(key){return key.endsWith(':settings')?{version:1,plan:'professional',seat:'full'}:null;},async setAsync(){}};
  const dev=harness(false,{profile:true,currentUser:{id:'user-2',name:'Dev User'},editorType:'dev',mode:'inspect',storage:devStore});
  const devList=await dev.listing();
  assert.equal(devList.profile.capabilities.designEdit,false,'a self-declared full seat cannot turn Dev Inspect into Design authoring');
  assert.equal(devList.profile.capabilities.devInspect,true);

  const late=harness(false,{profile:true,page:{id:'1:2',type:'PAGE'}});
  const lateList=await late.listing();
  assert.equal(lateList.profile.context.userId,null);
  const saving=late.send({type:'workspace-profile-save',workspaceSession:lateList.workspaceSession,
    fileKey:'file-a',pageId:'1:2',plan:'professional',seat:'full'});
  late.figma.currentUser={id:'late-user',name:'Late User'};
  await saving;
  const identityChanged=await late.listing();
  assert.equal(identityChanged.profile.context.userId,'late-user');
  assert.equal(identityChanged.profile.needsSetup,false);
  assert.equal(identityChanged.profile.declared.seat,'unknown','a late account cannot inherit a session claim');
  assert.deepEqual(Object.keys(late.probe.profileStore).filter(key=>key.endsWith(':settings')),[]);
});

test('profile gates write dispatches, keeps read on mixed tasks, and masks task user identity',async()=>{
  const h=harness(false,{profile:true,currentUser:{id:'user-1',name:'Ada Example'},page:{id:'1:2',type:'PAGE'},kind:'native-edit',readCreatesPage:false});
  const settingKey='figma-flow-profile-v1:user-1:file-a:settings';
  h.probe.profileStore[settingKey]={version:1,plan:'professional',seat:'view'};
  const session=await h.open('a');
  assert.equal(h.probe.taskUser,null,'prepared task facade must not expose currentUser');
  const taskHtml=h.probe.shown.at(-1).html;
  assert.match(taskHtml,/"read":true/);
  assert.match(taskHtml,/"apply":false/);
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'apply',session:'native-session'}});
  assert.equal(h.probe.commands.includes('apply'),false,'denied UI writes must not reach task handlers');
  assert.equal(h.probe.messages.at(-1).payload.type,'workspace-profile-denied');
  const deniedStatus=h.probe.messages.findLast(message=>message.payload?.type==='status');
  assert.equal(deniedStatus.payload.busy,false,'denied writes must clear panel busy state');
  assert.equal(deniedStatus.payload.event,'error');
  const deniedBusy=h.probe.messages.findLast(message=>message.payload?.type==='busy');
  assert.equal(deniedBusy.payload.value,false,'import-style panels must clear their local busy state too');
  await h.send({type:'workspace-task-message',workspaceSession:session,payload:{type:'read',session:'native-session'}});
  assert.equal(h.probe.commands.includes('read'),true,'read remains available for a mixed native-edit task');
  assert.deepEqual(h.probe.writes,[],'allowed read must not mutate the synthetic document');

  await h.send({type:'workspace-back',workspaceSession:session});
  h.probe.profileStore[settingKey]={version:1,plan:'professional',seat:'full'};
  assert.equal((await h.listing()).profile.capabilities.designEdit,true);
  h.probe.profileStore[settingKey]={version:1,plan:'professional',seat:'view'};
  const task=vm.runInContext('FLOW_TASKS[0]',h.context);
  let nativeStarted=0;
  await assert.rejects(h.context.controlExecute(task,{id:'01',revision:'r1',operation:'apply',deadline:Date.now()/1000+60,
    file_key:'file-a',page_id:'1:2',focus_page:false},async()=>{nativeStarted++;}),/local profile or current Figma context/);
  assert.equal(nativeStarted,0,'CLI must reload per-file declarations before native-started');
  assert.equal(h.probe.commands.includes('apply'),false,'a concurrent profile change must be checked before native dispatch');
  assert.deepEqual(h.probe.writes,[]);

  h.probe.profileStore[settingKey]={version:1,plan:'professional',seat:'full'};
  const applied=await h.context.controlExecute(task,{id:'03',revision:'r1',operation:'apply',deadline:Date.now()/1000+60,
    file_key:'file-a',page_id:'1:2',focus_page:false},async()=>{nativeStarted++;});
  assert.equal(applied.native_edit.applied,true,'a second window enabling authoring must be admitted on the next write');
  assert.equal(nativeStarted,1);

  const readback=await h.context.controlExecute(task,{id:'02',revision:'r1',operation:'read',deadline:Date.now()/1000+60,
    file_key:'file-a',page_id:'1:2',focus_page:false},async()=>{nativeStarted++;});
  assert.equal(readback.schema,'figma-flow-graph-native-discovery-v1');
  assert.equal(nativeStarted,2,'read on a mixed task stays available after the self-declared seat is downgraded');
  assert.deepEqual(h.probe.writes,[]);
  assert.equal(JSON.stringify(vm.runInContext('workspaceState.history',h.context)).includes('user-1'),false,
    'task history must not persist current-user identity');
  const operationMessages=h.probe.messages.filter(message=>message.payload && message.payload.type !== 'workspace-profile-denied');
  assert.equal(JSON.stringify(operationMessages).includes('user-1'),false,'operation readbacks must not acquire profile identity');
  assert.equal(JSON.stringify(operationMessages).includes('Ada Example'),false);
});

test('an account change during native-started cannot dispatch the prepared edit', async () => {
  const h=harness(false,{profile:true,currentUser:{id:'first'},page:{id:'1:2',type:'PAGE'},kind:'native-edit'});
  h.probe.profileStore['figma-flow-profile-v1:first:file-a:settings']={version:1,plan:'professional',seat:'full'};
  await h.listing();
  const task=vm.runInContext('FLOW_TASKS[0]',h.context);
  let acknowledged=false;
  await assert.rejects(h.context.controlExecute(task,{id:'04',revision:'r1',operation:'apply',deadline:Date.now()/1000+60,
    file_key:'file-a',page_id:'1:2',focus_page:false},async()=>{
      acknowledged=true;
      h.figma.currentUser={id:'second'};
    }), /scope|profile/i);
  assert.equal(acknowledged,true);
  assert.equal(h.probe.commands.includes('apply'),false);
});

test('relay viewer exposes bounded canvas metadata and log entries without leaking node text', async () => {
  const broken = {id:'0:9', type:'FRAME'};
  Object.defineProperty(broken, 'name', {get(){throw Error('stale node');}});
  const focusNode = {
    id:'2:4', name:'Primary CTA', type:'INSTANCE', width:184, height:44, x:16, y:96,
    fills:[{type:'SOLID', visible:true, color:{r:0.5569, g:0.2431, b:0.1569}}],
    strokes:[], opacity:0.9, layoutMode:'HORIZONTAL', children:[{id:'2:5'}],
    fontName:{family:'Inter', style:'SemiBold'}, fontSize:14, cornerRadius:8,
    characters:'SECRET LAYER TEXT',
  };
  const h = harness(false, {
    relayViewer:true,
    fileName:'Design file',
    page:{id:'1:1', name:'Booking', type:'PAGE', children:[broken, focusNode], selection:[broken, focusNode]},
  });
  h.figma.root.children = [{id:'1:1'}, {id:'1:2'}];
  h.figma.viewport.zoom = 1.5;
  await h.send({type:'workspace-home-ready', locale:'ko', requestId:'req-canvas'});
  vm.runInContext(`workspaceRelayPushLog({phase:'start', category:'inspect', operation:'selection-info', target:'Primary CTA', count:2});
    workspaceRelayPushLog({phase:'done', category:'inspect', operation:'selection-info', target:'Primary CTA', count:2});
    workspaceRelayPushLog({phase:'retry', category:'relay', operation:'server-unreachable', code:'server-unreachable'});
    workspaceRelayPushLog({phase:'retry', category:'relay', operation:'server-unreachable', code:'server-unreachable'});
    workspaceRelayViewerState();`, h.context);
  const state = h.probe.messages.filter(m => m.type === 'workspace-relay-viewer-state').at(-1);
  assert.equal(JSON.stringify(state).includes('SECRET LAYER TEXT'), false);
  assert.deepEqual(JSON.parse(JSON.stringify(state.canvas)), {
    pageCount:2, layerCount:2, zoom:150,
    focus:{
      id:'2:4', name:'Primary CTA', type:'INSTANCE', width:184, height:44, x:16, y:96,
      fill:'#8E3E28', stroke:null, opacity:90, layoutMode:'HORIZONTAL', childCount:1,
      fontFamily:'Inter', fontStyle:'SemiBold', fontSize:14, cornerRadius:8,
      layoutWrap:null, itemSpacing:null, counterAxisSpacing:null,
      layoutSizingHorizontal:null, layoutSizingVertical:null,
      layoutGridCount:0, hasGridStyle:false, effectCount:0, hasEffectStyle:false,
      hasTextStyle:false, hasFillStyle:false, hasStrokeStyle:false,
      boundVariableCount:0, explicitModeCount:0, componentPropertyCount:0, variantProperties:null,
    },
  });
  assert.equal(state.relayLog.length, 3);
  assert.deepEqual(JSON.parse(JSON.stringify(state.relayStats)), {completed:1, reads:1, edits:0, errors:0});
});

test('relay stats classify readOnly overlay and navigate/profile logs under reads without changing keys', async () => {
  const h = harness(false, {
    relayViewer:true,
    fileName:'Design file',
    page:{id:'1:1', name:'Booking', type:'PAGE', children:[], selection:[]},
  });
  await h.send({type:'workspace-home-ready', locale:'ko', requestId:'req-readonly-stats'});
  vm.runInContext(`workspaceRelayPushLog({phase:'done', category:'overlay', operation:'device-overlay', target:'Screen A', readOnly:true});
    workspaceRelayPushLog({phase:'done', category:'navigate', operation:'device-overlay', target:'Screen B'});
    workspaceRelayPushLog({phase:'done', category:'overlay', operation:'device-overlay', target:'Screen C'});
    workspaceRelayViewerState();`, h.context);
  const state = h.probe.messages.filter(m => m.type === 'workspace-relay-viewer-state').at(-1);
  assert.deepEqual(Object.keys(state.relayStats).sort(), ['completed', 'edits', 'errors', 'reads']);
  assert.deepEqual(JSON.parse(JSON.stringify(state.relayStats)), {completed:3, reads:2, edits:1, errors:0});
});

test('relay canvas exposes passive senior metadata without leaking TEXT property values and counts refactor/tokens/review telemetry', async () => {
  const focusNode = {
    id:'8:1', name:'Feature Card', type:'INSTANCE', width:320, height:200, x:40, y:80,
    fills:[{type:'SOLID', visible:true, color:{r:0.1, g:0.2, b:0.3}, boundVariables:{color:{type:'VARIABLE_ALIAS', id:'v:1'}}}],
    strokes:[], opacity:1, layoutMode:'HORIZONTAL', layoutWrap:'WRAP', itemSpacing:12, counterAxisSpacing:16,
    layoutSizingHorizontal:'FILL', layoutSizingVertical:'HUG',
    layoutGrids:[{pattern:'COLUMNS', count:4}], gridStyleId:'S:grid',
    effects:[{type:'DROP_SHADOW', radius:8}], effectStyleId:'S:fx',
    textStyleId:'S:text', fillStyleId:'S:fill', strokeStyleId:'',
    boundVariables:{paddingLeft:{type:'VARIABLE_ALIAS', id:'v:2'}},
    explicitVariableModes:{'vc:1':'m:dark'},
    componentProperties:{
      variant:{type:'VARIANT', value:'Primary'},
      label:{type:'TEXT', value:'DO_NOT_LEAK_TEXT_PROP'},
    },
    children:[{id:'8:2'}],
    characters:'DO_NOT_LEAK_CHARACTERS',
  };
  const h = harness(false, {
    relayViewer:true,
    fileName:'Design file',
    page:{id:'1:1', name:'Home', type:'PAGE', children:[focusNode], selection:[focusNode]},
  });
  await h.send({type:'workspace-home-ready', locale:'ko', requestId:'req-senior-canvas'});
  vm.runInContext(`workspaceRelayPushLog({phase:'done', category:'review', operation:'review', target:'Home'});
    workspaceRelayPushLog({phase:'done', category:'refactor', operation:'apply', target:'Home'});
    workspaceRelayPushLog({phase:'done', category:'tokens', operation:'adoption', target:'Home'});
    workspaceRelayViewerState();`, h.context);
  const state = h.probe.messages.filter(m => m.type === 'workspace-relay-viewer-state').at(-1);
  const rawJson = JSON.stringify(state);
  assert.equal(rawJson.includes('DO_NOT_LEAK_TEXT_PROP'), false);
  assert.equal(rawJson.includes('DO_NOT_LEAK_CHARACTERS'), false);
  assert.equal(state.canvas.focus.layoutWrap, 'WRAP');
  assert.equal(state.canvas.focus.layoutGridCount, 1);
  assert.equal(state.canvas.focus.hasGridStyle, true);
  assert.equal(state.canvas.focus.hasEffectStyle, true);
  assert.equal(state.canvas.focus.hasTextStyle, true);
  assert.equal(state.canvas.focus.boundVariableCount, 2);
  assert.equal(state.canvas.focus.explicitModeCount, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(state.canvas.focus.variantProperties)), {variant:'Primary'});
  assert.deepEqual(JSON.parse(JSON.stringify(state.relayStats)), {completed:3, reads:1, edits:2, errors:0});
});
