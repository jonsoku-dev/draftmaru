const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '..');
const {execFileSync} = require('node:child_process');
const source = fs.readFileSync(path.join(root, 'figma-bridge/workspace_chat.js'), 'utf8');
const html = execFileSync(process.env.PYTHON || 'python3', ['-B', '-c', 'import sys;from pathlib import Path;sys.path.insert(0,str(Path(sys.argv[1])/"tools"));from panel_components import render_components;print(render_components((Path(sys.argv[1])/"figma-bridge/workspace_chat.html").read_text(),"chat"))', root], {encoding:'utf8'});
const components = fs.readFileSync(path.join(root, 'figma-bridge/panel_components.js'), 'utf8');
const renderedIds = new Set(Array.from(html.matchAll(/\bid="([^"]+)"/g), match => match[1]));
const translations={...JSON.parse(fs.readFileSync(path.join(root,'figma-bridge/locales/workspace.json'))),...JSON.parse(fs.readFileSync(path.join(root,'figma-bridge/locales/chat.json')))};
const panelContracts=JSON.parse(fs.readFileSync(path.join(root,'library/panel-design/contracts.json')));
const chatErrors=panelContracts.nodes.find(node=>node.id==='chat-error-codes').codes;
const chatErrorKeys=JSON.stringify(Object.fromEntries(chatErrors.map(({code,messageKey})=>[code,messageKey])));
const makeFlowUI=(locale='ko')=>({locale,t:(key,params={})=>(translations[key]?.[locale]||key).replace(/\{(\w+)\}/g,(_,name)=>params[name]??'{'+name+'}'),apply(){}});
const ctx = vm.createContext({setTimeout, clearTimeout, URL, WORKSPACE_PANEL_CONTRACTS:panelContracts});
ctx.WORKSPACE_READ_LIMITS = require('../library/figma-profile/read-limits.json');
ctx.FLOW_CHAT_COPY = {defaultPrompt:translations['chat.defaultPrompt'], redactedEmail:translations['chat.redactedEmail']};
vm.runInContext(source + '\nthis.Chat = WorkspaceChat;', ctx);
const Chat = ctx.Chat;
const id = '12345678-1234-4234-8234-123456789abc';
const secondId = '22345678-1234-4234-8234-123456789abc';
const task = {key:'review-a', title:'<img src=x onerror=alert(1)>', revision:'a'.repeat(64), threadId:id, fileKey:'fileKey', pageId:'1:2'};
const node = () => Object.defineProperty({id:'3:4',type:'TEXT',name:'<script>evil()</script> a@example.com',x:1.125,y:-2,width:100,height:40,
  characters:'Private text a@example.com'},'children',{get() {throw Error('No child traversal');}});
const figma = () => ({fileKey:'fileKey',currentPage:{id:'1:2',name:'Page',selection:[]},openExternal:url=>opened.push(url)});
let opened = [];
async function main() {
  const f = figma();
  assert.equal(Chat.collect(f,task).nodes.length,0);
  f.currentPage.selection = [node()];
  Object.defineProperty(f.currentPage.selection[0], 'characters', {get() {throw Error('Text was not opted in');}});
  const selection = Chat.collect(f,task);
  assert.equal(selection.nodes[0].textExcerpt,undefined);
  assert.equal(selection.nodes[0].x,1.13);
  assert.equal(selection.nodes[0].name.includes('@'),false);
  assert.equal(selection.link,'https://www.figma.com/design/fileKey?node-id=3-4');
  f.currentPage.selection = [node()];
  assert.equal(Chat.collect(f,task,true).nodes[0].textExcerpt.includes('@'),false);
  assert.equal(Chat.collect(f,task,true,false).nodes.length,0);
  f.currentPage.selection = Array.from({length:21},node);
  assert.throws(()=>Chat.collect(f,task),/20/);
  f.currentPage.selection = [node(),{...node(),type:'PAGE'}];
  assert.throws(()=>Chat.collect(f,task),/지원하지/);
  f.currentPage.selection = [{...node(),width:Infinity}];
  assert.throws(()=>Chat.collect(f,task),/크기/);
  f.currentPage.selection = Array.from({length:20},()=>({...node(),characters:'a'.repeat(400)}));
  const texts = Chat.collect(f,task,true).nodes.map(n=>n.textExcerpt || '');
  assert.equal(texts.reduce((n,s)=>n+s.length,0),1000);
  assert.ok(texts.every(s=>s.length<=200));
  assert.throws(()=>Chat.threadUrl('https://evil.test/?text=secret'));
  assert.equal(Chat.threadUrl(id),'codex://threads/'+id);
  assert.throws(()=>Chat.preview(task,'',{nodes:[]}));
  assert.ok(Chat.preview(task,'',selection).includes('선택한 Figma'));
  const japanese = Chat.collect(f,{...task},true,true,'ja');
  assert.ok(Chat.preview(task,'',japanese,'ja').startsWith(translations['chat.defaultPrompt'].ja));
  assert.throws(()=>Chat.preview(task,'x'.repeat(4001),selection));

  f.currentPage.selection = [node()];
  let active = true, shown = '', posts = [], requests = [];
  const relay = {url:'http://localhost:4337',token:'b'.repeat(64)};
  const options = {isCurrent:()=>active,session:'session',uiHtml:html,showUI:value=>shown=value,
    postMessage:value=>posts.push(value),onBack:()=>{},relay,fetch:async(url,request)=>{
      requests.push({url,request});return {ok:true,json:async()=>({status:url.endsWith('/queue')?'queued':'opened'})};}};
  const controller = Chat.open(f,task,options);
  assert.equal(shown.includes(relay.token),false,'Capability must remain in trusted host');
  assert.equal(shown.includes('<img src=x'),false,'Task metadata must not break out of script');
  await controller.handle({type:'chat:queue',requestId:id});
  assert.equal(requests.length,0,'Queue requires reviewed preview');
  await controller.handle({type:'chat:prepare',requestId:id,message:'이 선택을 바꿔 주세요',includeSelection:true,includeText:false});
  const prepared = posts.find(p=>p.type==='chat:preview');
  assert.ok(prepared.text.includes('<script>evil()</script>'),'Untrusted names remain data');
  assert.equal(prepared.text.includes('Private text'),false);
  await controller.handle({type:'chat:queue',requestId:id,text:'tampered',key:'evil',threadId:secondId});
  assert.equal(requests.length,1);
  const body = JSON.parse(requests[0].request.body);
  assert.equal(body.text,prepared.text,'Queued text is exactly host-owned preview');
  assert.equal(body.key,task.key);assert.equal(body.threadId,id);assert.equal(body.revision,task.revision);
  assert.equal(requests[0].url,'http://localhost:4337/chat/queue');
  assert.equal(requests[0].request.headers.Authorization,'Bearer '+relay.token);
  assert.equal(requests[0].url.includes('선택'),false);
  assert.ok(posts.some(p=>p.status==='queued'));
  await controller.handle({type:'chat:queue',requestId:id});
  assert.equal(requests.length,1,'Repeated click must not resend');
  assert.equal(posts.at(-1).code, 'duplicate');
  assert.equal(posts.at(-1).message, undefined);
  active = false;
  await controller.handle({type:'chat:open',requestId:secondId});
  assert.equal(requests.length,1,'Old task session must not send');
  active = true;f.fileKey='wrong';
  await controller.handle({type:'chat:open',requestId:secondId});
  assert.equal(requests.length,1,'Wrong file must not send');
  f.fileKey='fileKey';f.currentPage.id='9:9';
  await controller.handle({type:'chat:open',requestId:secondId});
  assert.equal(requests.length,1,'Wrong page must not send');
  f.currentPage.id='1:2';
  await controller.handle({type:'chat:open-fallback',threadId:secondId});
  assert.deepEqual(opened,['codex://threads/'+id]);
  controller.close();
  await controller.handle({type:'chat:open',requestId:secondId});assert.equal(requests.length,1);

  let complete;
  const concurrent = Chat.open(f,task,{...options,fetch:()=>new Promise(resolve=>{complete=resolve;})});
  const pending = concurrent.handle({type:'chat:open',requestId:secondId});
  await concurrent.handle({type:'chat:open',requestId:secondId});
  complete({ok:true,json:async()=>({status:'opened'})});await pending;
  const unpaired = Chat.open(f,{...task,threadId:null},{...options,relay:null});
  await unpaired.handle({type:'chat:open',requestId:secondId});
  assert.equal(requests.length,1);
  assert.ok(posts.some(p=>p.type==='chat:error' && p.code==='not-paired' && p.message === undefined));
  assert.ok(html.includes('document.execCommand(\'copy\')'));
  assert.ok(html.includes("el('preview').select()"));
  assert.ok(html.includes('textContent'));
  assert.equal(html.includes('innerHTML'),false);
  assert.equal(html.includes('fetch('),false,'Untrusted iframe must not hold relay access');
  assert.ok(translations['chat.queuedHelp'].ko.includes('아직 에이전트'));
  const elements = new Map(), uiMessages = [], listeners = new Map();
  const element = key => {
    assert.ok(renderedIds.has(key), 'Missing prerendered chat element: ' + key);
    if (!elements.has(key)) elements.set(key,{value:'',checked:key==='include-selection',disabled:false,textContent:'',dataset:{},setAttribute(name,value){this[name]=value;},removeAttribute(name){delete this[name];},
      addEventListener(type,handler){this[type]=handler;},focus(){},select(){this.selected=true;}});
    return elements.get(key);
  };
  const ui = vm.createContext({FlowUI:makeFlowUI(),document:{documentElement:{dataset:{}},getElementById:element,execCommand:()=>false},
    parent:{postMessage:m=>uiMessages.push(m.pluginMessage)},crypto:{randomUUID:()=>id},
    window:{addEventListener:(type,handler)=>listeners.set(type,handler)}});
  vm.runInContext(components+'\n'+html.match(/<script>([\s\S]*?)<\/script>/)[1]
    .replace('/* WORKSPACE_CHAT_CONTEXT */',JSON.stringify({title:task.title,threadId:id,paired:true}))
    .replace('/* WORKSPACE_CHAT_ERROR_KEYS */',chatErrorKeys),ui);
  assert.equal(uiMessages.length,0,'Opening chat never collects or sends automatically');
  assert.equal(element('task-title').textContent,task.title);
  assert.equal(element('thread-destination').textContent,id);
  element('request').value='Please review';element('prepare').onclick();
  assert.equal(uiMessages.at(-1).type,'chat:prepare');
  listeners.get('message')({data:{pluginMessage:{type:'chat:preview',requestId:id,text:'exact preview',count:0}}});
  assert.equal(element('preview').value,'exact preview');
  element('copy').onclick();assert.equal(element('preview').selected,true);
  assert.ok(element('status-title').textContent.includes('복사해'));
  element('send').onclick();element('send').onclick();
  assert.equal(uiMessages.filter(m=>m.type==='chat:queue').length,1);
  assert.equal(uiMessages.at(-1).requestId,id);
  element('request').input();
  listeners.get('message')({data:{pluginMessage:{type:'chat:preview',requestId:id,text:'stale preview',count:0}}});
  assert.equal(element('preview').value,'','Edited input invalidates late preview');
  assert.equal(element('send').disabled,true);
  function checkRng(cryptoValue) {
    const nodes = new Map(), sent = [];
    const get = key => {
      assert.ok(renderedIds.has(key), 'Missing prerendered chat element: ' + key);
      if (!nodes.has(key)) nodes.set(key,{focus(){},value:'',checked:true,disabled:false,textContent:'',dataset:{},setAttribute(name,value){this[name]=value;},removeAttribute(name){delete this[name];},addEventListener(){}});
      return nodes.get(key);
    };
    const sandbox = vm.createContext({FlowUI:makeFlowUI(),crypto:cryptoValue,document:{documentElement:{dataset:{}},getElementById:get},parent:{postMessage:m=>sent.push(m.pluginMessage)},window:{addEventListener(){}}});
    vm.runInContext(components+'\n'+html.match(/<script>([\s\S]*?)<\/script>/)[1]
      .replace('/* WORKSPACE_CHAT_CONTEXT */',JSON.stringify({title:'Task',threadId:id,paired:true}))
      .replace('/* WORKSPACE_CHAT_ERROR_KEYS */',chatErrorKeys),sandbox);
    get('request').value='Figma Flow 통합 패널 연결 점검';get('prepare').onclick();
    return {sent,get};
  }
  const opaque = checkRng({getRandomValues:bytes=>{bytes.fill(23);return bytes;}});
  assert.equal(opaque.sent[0].type,'chat:prepare');
  assert.match(opaque.sent[0].requestId,/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  const denied = checkRng(undefined);
  assert.equal(denied.sent.length,0);
  assert.ok(denied.get('diagnostic').textContent.includes('보안 난수'));
  for(const [key,values]of Object.entries(translations))for(const locale of ['ko','en','ja'])assert.ok(values[locale],key+' '+locale);
  for(const match of html.matchAll(/data-i18n(?:-[a-z]+)?="([^"]+)"/g))assert.ok(translations[match[1]],match[1]);
  const handoff='User text unchanged\n\n'+JSON.stringify({selection:{nodes:[{type:'TEXT'},{type:'TEXT'},{type:'INSTANCE'}]}});
  for(const locale of ['ko','en','ja']) {
    ui.FlowUI=makeFlowUI(locale);
    element('request').input();element('prepare').onclick();
    listeners.get('message')({data:{pluginMessage:{type:'chat:preview',requestId:id,text:handoff,count:3}}});
    assert.equal(element('preview').value,handoff);
    assert.equal(element('selection-count').textContent,makeFlowUI(locale).t('chat.selectionCount',{count:3}));
    assert.ok(element('selection-types').textContent.includes(makeFlowUI(locale).t('chat.TEXT')+' · 2'));
    assert.equal(element('selection-summary').hidden,false);
    listeners.get('flow:locale')();assert.equal(element('preview').value,handoff);
    assert.equal(uiMessages.filter(m=>m.type==='chat:queue').length,1,'Locale changes never queue');
    listeners.get('message')({data:{pluginMessage:{type:'chat:error',message:'지정된 파일과 페이지에서 다시 열어 주세요.'}}});
    assert.equal(element('status-body').textContent,makeFlowUI(locale).t('chat.errorHelp'));
    assert.equal(element('diagnostic').textContent,'지정된 파일과 페이지에서 다시 열어 주세요.');
    listeners.get('message')({data:{pluginMessage:{type:'chat:error',code:'scope',message:'Native diagnostic without locale text.'}}});
    assert.equal(element('status-body').textContent,makeFlowUI(locale).t('chat.scopeError'));
    assert.equal(element('diagnostic').textContent,'Native diagnostic without locale text.');
  }
  console.log('workspace chat: selection privacy, bounds, exact preview, scope/session pins, replay and clipboard checks passed');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
