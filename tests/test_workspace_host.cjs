const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
const host = read('figma-bridge/workspace_host.js');
const control = read('figma-bridge/workspace_control.js');
const profilePolicy = JSON.parse(read('library/figma-profile/policy.json'));
const activityContract = JSON.parse(read('specs/workspace-activity/graph.json')).nodes.find(node => node.id === 'CONTRACT-ACTIVITY-01');
const plain = value => JSON.parse(JSON.stringify(value));
const deadline = () => Date.now() / 1000 + 60;

function harness(options = {}) {
  const messages = [], shown = [], writes = [], commands = [], proxies = [];
  const probe = {messages, shown, writes, commands, proxies, external: [], profileStore: {}, events: {}};
  const figma = {
    fileKey: options.fileKey || 'file-a', ui: {postMessage(message) {assert.equal(this, figma.ui); messages.push(message);}},
    currentPage: options.page || {id:'1:2',type:'PAGE'},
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
  if (options.frozen) {
    let handler;
    Object.defineProperty(figma.ui, 'onmessage', {get() {return handler;}, set(value) {handler=value;}, configurable:false});
    Object.freeze(figma.ui); Object.freeze(figma);
  }
  const context = vm.createContext({figma, __html__: 'HOME', probe, WORKSPACE_PROFILE_POLICY: profilePolicy,
    WORKSPACE_READ_LIMITS: require('../library/figma-profile/read-limits.json'), WORKSPACE_ACTIVITY_CONTRACT: activityContract,
    FLOW_LOCALES: ['ko', 'en', 'ja']});
  vm.runInContext(`
${options.profile ? read('figma-bridge/profile_policy.js') + '\n' + read('figma-bridge/workspace_profile.js') : ''}
${control}
function runTask() {
  if (probe.failInit) throw Error('synthetic init failure');
  const figma = workspaceTaskFigma(); probe.proxies.push(figma); probe.taskUser = figma.currentUser;
  figma.showUI('TASK', {width:480,height:640});
  figma.ui.onmessage = async message => {
    probe.commands.push(message.type);
    if (probe.onCommand) await probe.onCommand(message, figma);
    if (probe.errorThenThrow) {figma.ui.postMessage({error:'synthetic failure'}); throw Error('synthetic failure');}
    if (message.type === 'draft-review') return figma.ui.postMessage({type:'readback',
      data:{packet_sha256:'pin',fileKey:figma.fileKey,nodes:[{id:'n'}],text:'PRIVATE CONTENT'}});
    figma.ui.postMessage({session:message.session,operation:message.type,readback:{schema:'draftmaru-graph-native-discovery-v1',
      fileKey:figma.fileKey,pageId:figma.currentPage.id,text:'PRIVATE CONTENT',native_edit:{operation:message.type,applied:message.type==='apply'}}});
  };
}
const FLOW_TASKS = [
 {key:'a',kind:'native-edit',revision:'r1',fileKey:'file-a',pageId:'1:2',model:{session:'native-session'},run:runTask},
 {key:'b',kind:'review',revision:'r1',fileKey:null,pageId:null,model:{pair:null},run:runTask}
];
${host}
const publishedTasks = FLOW_TASKS;`, context);
  const send = message => figma.ui.onmessage(message);
  const history = () => plain(vm.runInContext('workspaceState.history', context));
  const task = key => vm.runInContext('publishedTasks', context).find(row => row.key === key);
  return {figma, context, probe, send, history, task,
    states: () => messages.filter(message => message.type === 'workspace-relay-viewer-state'),
    async home(requestId = 'home-request') {
      await send({type:'workspace-home-ready', requestId});
      return messages.filter(message => message.type === 'workspace-relay-viewer-state').at(-1);
    },
    execute(key, operation, extra = {}, beforeDispatch) {
      return context.controlExecute(task(key), {id:'01',revision:'r1',operation,deadline:deadline(),
        file_key:'file-a',page_id:'1:2',focus_page:false,...extra}, beforeDispatch);
    }};
}

function carouselFixture(options = {}) {
  const page = {id:'1:2',type:'PAGE',flowStartingPoints:[{nodeId:'1:3',name:'Carousel'}],async loadAsync(){}};
  const values = {'draftmaru-web-design-id':'graph/WEB-one','draftmaru-web-design-sha256':'a'.repeat(64)};
  const frame = {id:'1:3',type:'FRAME',parent:page,getPluginData:key=>values[key]||''};
  page.children = [frame];
  const h = harness({page, nodes:[frame, ...(options.nodes || [])]});
  const summary = h.context.workspaceStoredCarousel({schema:'draftmaru-carousel-summary-v1',graph_sha256:'a'.repeat(64),
    graph_id:'graph',file_key:'file-a',page_id:'1:2',frame_key:'slides',status:'current',initial_state:'one',flow_start_node_id:'1:3',
    states:[{state_id:'one',screen_id:'WEB-one',frame_id:'1:3',status:'current'},
      {state_id:'two',screen_id:'WEB-two',frame_id:'1:4',status:'current'}],edges:[]});
  vm.runInContext(`workspaceState.history.push({taskKey:'a',revision:'r1',operation:'apply',status:'readback',executionId:'exec-a',carousel:${JSON.stringify(summary)}})`, h.context);
  const run = (operation, viewer_options = {execution_id:'exec-a',state_id:'one'}) => h.execute('a', operation, {viewer_options});
  return {h, page, run};
}

test('the plugin opens the viewer once and refuses an unregistered task kind', () => {
  const h = harness();
  assert.deepEqual(plain(h.probe.shown), [{html:'HOME', options:{width:400,height:300,themeColors:true}}]);
  assert.deepEqual(h.probe.writes, []);
  assert.deepEqual(h.probe.commands, []);
  const tasks = '[{key:"a",kind:"figjam",run(){}}]';
  assert.throws(() => vm.runInNewContext(`const FLOW_TASKS = ${tasks};\n${host}`, {WORKSPACE_PROFILE_POLICY: profilePolicy}),
    /Invalid or duplicate registered Draftmaru task/);
});

test('relay changes and restores display language only for the current iframe and file', async () => {
  const storageKey = 'draftmaru-workspace-v1:file-a';
  const saved = new Map([[storageKey, {locale:'ko', history:[]}]]);
  const storage = {async getAsync(key) {return saved.get(key);}, async setAsync(key, value) {saved.set(key, value);}};
  const requestId = 'locale-request';
  async function openHome() {
    const h = harness({storage});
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

test('relay viewer exposes only bounded native selection context', async () => {
  const selected = Array.from({length:105}, (_, index) => ({id:`node-${index}`,name:'Visible label',type:'RECTANGLE',characters:'PRIVATE TEXT'}));
  Object.defineProperty(selected[0],'name',{get(){throw Error('removed while reading selection');}});
  const h = harness({page:{id:'1:1',name:'Canvas',type:'PAGE',selection:selected}, fileName:'Relay file'});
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
});

test('the local server learns the language of the panel, and only a known one', async () => {
  for (const [locale, expected] of [['ja', 'ja'], ['xx', null]]) {
    const h = harness({page:{id:'1:1',name:'Canvas',type:'PAGE',selection:[]}});
    await h.send({type:'workspace-home-ready',locale,requestId:'ui-request-1'});
    assert.equal(vm.runInContext('workspaceRelayContext().locale', h.context), expected);
  }
});

test('the local server learns the names of the open file and page, cut to 200 characters', () => {
  const h = harness({fileName:'F'.repeat(300), page:{id:'1:1',name:'Checkout',type:'PAGE',selection:[]}});
  const context = vm.runInContext('workspaceRelayContext()', h.context);
  assert.deepEqual([context.file_name, context.page_name], ['F'.repeat(200), 'Checkout']);
});

test('messages of the removed panels change nothing, with or without a running task', async () => {
  const h = harness();
  const {workspaceSession} = await h.home();
  const old = ['workspace-open','workspace-chat-open','workspace-chat','workspace-back','workspace-history','workspace-history-detail',
    'workspace-task-message','workspace-download','workspace-navigation-ready','workspace-carousel-select','workspace-carousel-present','workspace-profile-save'];
  const before = [h.probe.messages.length, JSON.stringify(h.history())];
  const sendAll = async () => {for (const type of old) await h.send({type, workspaceSession, key:'a', taskKey:'a', payload:{type:'apply'}});};
  await sendAll();
  h.probe.onCommand = sendAll;
  await h.execute('a', 'read');
  assert.deepEqual(h.probe.commands, ['read']);
  assert.deepEqual(h.history().map(row => row.operation), ['read','read']);
  assert.equal(h.probe.messages.length, before[0]);
  assert.equal(before[1], '[]');
  assert.equal(h.probe.shown.length, 1);
  assert.equal(h.probe.external.length, 0);
});

test('a control tick needs the current viewer session and file', async () => {
  const h = harness();
  const {workspaceSession} = await h.home();
  let ticks = 0;
  h.context.workspaceControlTick = async () => {ticks++;};
  await h.send({type:'workspace-control-tick', workspaceSession:'foreign', fileKey:'file-a'});
  await h.send({type:'workspace-control-tick', workspaceSession, fileKey:'file-b'});
  assert.equal(ticks, 0);
  await h.send({type:'workspace-control-tick', workspaceSession, fileKey:'file-a'});
  assert.equal(ticks, 1);
});

test('a file that Figma gives no key for is reported as such', async () => {
  const h = harness();
  h.figma.fileKey = undefined;
  h.context.WORKSPACE_CONTROL_CONFIG = {url:'http://localhost:43180', token:'t'};
  const {workspaceSession} = await h.home();
  await h.send({type:'workspace-control-tick', workspaceSession, fileKey:''});
  assert.equal(h.states().at(-1).diagnostics.reason, 'file-key-unavailable');
});

test('a frozen Figma API permits a prepared task with bound native calls', async () => {
  const h = harness({frozen:true});
  h.probe.onCommand = (_message, figma) => figma.createPage();
  assert.equal((await h.execute('a', 'read')).fileKey, 'file-a');
  assert.deepEqual(h.probe.writes, ['page']);
  assert.equal(h.probe.shown.length, 1, 'a running task keeps the viewer window');
});

test('a task that cannot start reports its error and leaves the host free', async () => {
  const h = harness();
  h.probe.failInit = true;
  await assert.rejects(h.execute('a', 'read'), /synthetic init failure/);
  assert.deepEqual(h.probe.writes, []);
  h.probe.failInit = false;
  assert.equal((await h.execute('a', 'read')).fileKey, 'file-a');
});

test('a second command waits for the running task and an expired task proxy cannot reach Figma', async () => {
  const h = harness();
  h.probe.onCommand = () => assert.rejects(h.execute('b', 'create'), /busy/);
  await h.execute('a', 'read');
  h.probe.onCommand = null;
  await h.execute('b', 'create');
  assert.deepEqual(h.probe.commands, ['read', 'draft-review']);
  assert.throws(() => h.probe.proxies[0].createPage(), /expired/);
  const before = JSON.stringify(h.history());
  h.probe.proxies[0].ui.postMessage({error:'late'});
  assert.equal(JSON.stringify(h.history()), before);
  assert.deepEqual(h.probe.writes, []);
});

test('a running task stops when the open file changes', async () => {
  const h = harness();
  h.probe.onCommand = (_message, figma) => {h.figma.fileKey = 'file-b'; figma.createPage();};
  await assert.rejects(h.execute('a', 'read'), /file scope changed/);
  assert.deepEqual(h.probe.writes, []);
});

test('file-scoped history persists bounded sanitized events serially and restores a valid locale', async () => {
  const saved = new Map(); let writing = 0, maxWriting = 0;
  const storage = {async getAsync(key) {return saved.get(key);}, async setAsync(key, value) {
    writing++; maxWriting = Math.max(maxWriting, writing); await Promise.resolve(); saved.set(key, plain(value)); writing--;
  }};
  const h = harness({storage});
  const {workspaceSession} = await h.home();
  await h.execute('b', 'create');
  const rows = h.history();
  assert.deepEqual(rows.map(row => [row.operation, row.status]), [['draft-review','requested'], ['draft-review','readback']]);
  assert.ok(rows[0].executionId);
  assert.equal(rows[0].executionId, rows[1].executionId);
  for (let index = 0; index < 45; index++) await h.execute('a', 'read');
  await h.send({type:'workspace-locale', workspaceSession, requestId:'home-request', fileKey:'file-a', locale:'ja'});
  await vm.runInContext('workspaceWrites', h.context);
  assert.equal(maxWriting, 1);
  const stored = saved.get('draftmaru-workspace-v1:file-a');
  assert.equal(stored.locale, 'ja');
  assert.equal(stored.history.length, 80);
  assert.equal(JSON.stringify(stored).includes('PRIVATE'), false);
  assert.deepEqual(Object.keys(stored.history[0]).sort(), ['executionId','operation','revision','status','taskKey','time']);
  const next = harness({storage});
  assert.equal((await next.home()).locale, 'ja');
  assert.equal(next.history().length, 80);
  const other = harness({storage, fileKey:'file-b'});
  await other.home();
  assert.deepEqual(other.history(), []);
});

test('stored 2.4.0 history loads after the first request, drops unknown rows and strips malformed execution IDs', async () => {
  const time = '2026-11-10T00:00:00Z', row = {taskKey:'a',revision:'r1',time};
  let release;
  const storage = {getAsync: () => new Promise(resolve => {release = resolve;}), async setAsync() {}};
  const h = harness({storage});
  const pending = h.home();
  assert.equal(h.states().length, 0, 'the viewer waits for the stored language');
  release({locale:'en', history:[
    {...row, operation:'evil', status:'finished'}, {...row, operation:'read', status:'evil'}, null,
    {...row, operation:'chat:queue', status:'requested'},
    {...row, operation:'read', status:'requested', executionId:'../forged'},
    {...row, operation:'read', status:'finished', executionId:'mabc-1234567890'}]});
  assert.equal((await pending).locale, 'en');
  assert.deepEqual(h.history().map(item => [item.operation, item.status, item.executionId]), [
    ['chat:queue','requested',undefined], ['read','requested',undefined], ['read','finished','mabc-1234567890']]);
});

test('carousel receipt summaries remain bounded and discard malformed edges',()=>{
  const h=harness();
  const accepted=h.context.workspaceStoredCarousel({schema:'draftmaru-carousel-summary-v1',graph_sha256:'a'.repeat(64),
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
  const actual=h.context.workspaceCarouselSummary({schema:'draftmaru-web-screen-discovery-v1',readback_scope:'screens',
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
  const summarize=(kind,states)=>h.context.workspaceCarouselSummary({schema:'draftmaru-web-screen-discovery-v1',readback_scope:'screens',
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

test('a tabs readback observed during a run is stored on that run',()=>{
  const h=harness({page:{id:'1:2',type:'PAGE'}});
  const current={task:{key:'tabs-task',revision:'r1',fileKey:'file-a',pageId:'1:2'},executionId:'exec-tabs',operation:'read'};
  h.context.workspaceObserve(current,{readback:{schema:'draftmaru-web-screen-discovery-v1',readback_scope:'screens',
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

test('a disclosure readback attaches the prototype summary on the observe and signed run paths',async()=>{
  const disclosureReadback={schema:'draftmaru-web-screen-discovery-v1',readback_scope:'screens',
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
  const h=harness({page:{id:'1:2',type:'PAGE'}});
  const current={task:{key:'faq-task',revision:'r1',fileKey:'file-a',pageId:'1:2'},executionId:'exec-faq',operation:'apply'};
  h.context.workspaceObserve(current,{readback:disclosureReadback});
  const observedHistory=JSON.parse(vm.runInContext('JSON.stringify(workspaceState.history)',h.context));
  const observedEvent=observedHistory.find(row=>row.taskKey==='faq-task'&&row.executionId==='exec-faq'&&row.carousel);
  assert.equal(observedEvent?.carousel?.schema,'draftmaru-carousel-summary-v1');
  assert.equal(observedEvent?.carousel?.frame_key,'faq');
  assert.equal(observedEvent?.carousel?.initial_state,'disclosure-1');
  assert.equal(observedEvent?.carousel?.flow_start_node_id,'1:10');
  assert.deepEqual(observedEvent.carousel.states.map(state=>state.title),
    ['All closed','What is PlanHub?','How do I create my first workspace?']);
  assert.equal(observedEvent.carousel.edges.length,6);
  assert.deepEqual(observedEvent.carousel.edges[0],
    {from:'disclosure-1',to:'disclosure-2',trigger:'ON_CLICK',destination_id:'1:11',edge_id:'edge-1'});

  // 2. The signed run path attaches the summary to its readback row.
  const remote=harness();
  const faqTask={
    key:'faq-remote',kind:'native-edit',revision:'r1',fileKey:'file-a',pageId:'1:2',
    model:{session:'sess-faq',web_screen_receipt:{graph_sha256:'d'.repeat(64),screen_ids:['WEB-1','WEB-2','WEB-3']}},
    run(){
      const scoped=remote.context.workspaceTaskFigma();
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
  assert.equal(readbackRow?.carousel?.schema,'draftmaru-carousel-summary-v1');
  assert.equal(readbackRow?.carousel?.frame_key,'faq');
  assert.equal(readbackRow?.carousel?.edges.length,6);
});

test('signed carousel selection and Present require the current readback and the exact flow start', async () => {
  const {h, page, run} = carouselFixture();
  const selected = plain(await run('carousel-select'));
  const receipt = {schema:'draftmaru-carousel-action-v1',taskKey:'a',revision:'r1',
    fileKey:'file-a',pageId:'1:2',nodeId:'1:3',executionId:'exec-a',stateId:'one'};
  assert.deepEqual(selected, {...receipt, operation:'carousel-select'});
  assert.deepEqual(plain(page.selection.map(node => node.id)), ['1:3']);
  assert.deepEqual(Array.from(h.probe.scrolled), ['1:3']);
  assert.deepEqual(h.probe.external, []);
  const url = 'https://www.figma.com/proto/file-a/SaaS?node-id=1-3&starting-point-node-id=1-3&page-id=1-2&scaling=scale-down';
  assert.deepEqual(plain(await run('carousel-present')),
    {...receipt, operation:'carousel-present', url, presentation:'openExternal-requested'});
  assert.deepEqual(h.probe.external, [url]);
  await assert.rejects(run('carousel-present', {execution_id:'exec-a',state_id:'two'}), /stale or outside/);
  await assert.rejects(run('carousel-present', {execution_id:'wrong-exec',state_id:'one'}), /stale or outside/);
  page.flowStartingPoints = [];
  await assert.rejects(run('carousel-present'), /no longer a prototype flow start/);
  assert.equal(h.probe.external.length, 1);
});

test('signed carousel navigation stops when the active page changes while its page loads', async () => {
  const {h, page, run} = carouselFixture();
  const otherPage = {id:'1:1',type:'PAGE',selection:[]};
  page.loadAsync = async () => {h.figma.currentPage = otherPage;};
  await assert.rejects(run('carousel-select'), /active Figma file\/page changed/);
  assert.equal(page.selection, undefined);
  assert.deepEqual(otherPage.selection, []);
  assert.deepEqual(h.probe.external, []);
});

test('an observed failure followed by a thrown error produces one failed execution step', async () => {
  const h = harness();
  h.probe.errorThenThrow = true;
  await assert.rejects(h.execute('a', 'read'), /synthetic failure/);
  assert.deepEqual(h.history().map(row => row.status), ['requested', 'failed']);
  assert.equal(h.history()[0].executionId, h.history()[1].executionId);
});

test('the viewer shows the observed profile without identity and keeps stored restrictions', async () => {
  const h = harness({profile:true, currentUser:{id:'user-1',name:'Ada Example'}});
  const settingKey = 'draftmaru-profile-v1:user-1:file-a:settings';
  const first = plain((await h.home()).profile);
  assert.equal(first.needsSetup, false);
  assert.deepEqual(first.declared, {plan:'unknown', seat:'unknown'});
  assert.equal(first.capabilities.designRead, true);
  assert.equal(first.capabilities.designEdit, true);
  assert.deepEqual(Object.keys(h.probe.profileStore).filter(key => key.endsWith(':settings')), []);
  h.probe.profileStore[settingKey] = {version:1,plan:'professional',seat:'full'};
  const saved = plain((await h.home()).profile);
  assert.deepEqual(saved.declared, {plan:'professional', seat:'full'});
  assert.equal(saved.storage, 'local');
  assert.equal(JSON.stringify(h.probe.messages).includes('Ada Example'), false);
  assert.equal(JSON.stringify(h.probe.messages).includes('user-1'), false);

  const devStore = {async getAsync(key) {return key.endsWith(':settings') ? {version:1,plan:'professional',seat:'full'} : null;}, async setAsync() {}};
  const dev = harness({profile:true, currentUser:{id:'user-2'}, editorType:'dev', mode:'inspect', storage:devStore});
  const devProfile = (await dev.home()).profile;
  assert.equal(devProfile.capabilities.designEdit, false, 'a self-declared full seat cannot turn Dev Inspect into Design authoring');
  assert.equal(devProfile.capabilities.devInspect, true);

  h.figma.currentUser = {id:'late-user',name:'Late User'};
  const changed = (await h.home()).profile;
  assert.equal(changed.declared.seat, 'unknown', 'another account cannot inherit the stored declaration');
});

test('profile gates write dispatches, keeps read on mixed tasks, and masks task user identity', async () => {
  const h = harness({profile:true, currentUser:{id:'user-1',name:'Ada Example'}});
  const settingKey = 'draftmaru-profile-v1:user-1:file-a:settings';
  await h.home();
  h.probe.profileStore[settingKey] = {version:1,plan:'professional',seat:'view'};
  let nativeStarted = 0;
  const started = async () => {nativeStarted++;};
  await assert.rejects(h.execute('a', 'apply', {}, started), /local profile or current Figma context/);
  assert.equal(nativeStarted, 0, 'the run reloads per-file declarations before native-started');
  assert.deepEqual(h.probe.commands, []);
  assert.equal((await h.execute('a', 'read', {}, started)).native_edit.applied, false);
  assert.equal(h.probe.taskUser, null, 'a prepared task must not see currentUser');
  h.probe.profileStore[settingKey] = {version:1,plan:'professional',seat:'full'};
  assert.equal((await h.execute('a', 'apply', {}, started)).native_edit.applied, true,
    'a second window enabling authoring is admitted on the next write');
  assert.equal(nativeStarted, 2);
  assert.equal(JSON.stringify(h.history()).includes('user-1'), false, 'task history must not persist current-user identity');
});

test('an account change during native-started cannot dispatch the prepared edit', async () => {
  const h = harness({profile:true, currentUser:{id:'first'}});
  h.probe.profileStore['draftmaru-profile-v1:first:file-a:settings'] = {version:1,plan:'professional',seat:'full'};
  await h.home();
  let acknowledged = false;
  await assert.rejects(h.execute('a', 'apply', {}, async () => {
    acknowledged = true;
    h.figma.currentUser = {id:'second'};
  }), /scope|profile/i);
  assert.equal(acknowledged, true);
  assert.deepEqual(h.probe.commands, []);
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
  const h = harness({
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
  const h = harness({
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
      'Size #1':{type:'VARIANT', value:'Small'},
      label:{type:'TEXT', value:'DO_NOT_LEAK_TEXT_PROP'},
    },
    children:[{id:'8:2'}],
    characters:'DO_NOT_LEAK_CHARACTERS',
  };
  const h = harness({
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
  assert.deepEqual(JSON.parse(JSON.stringify(state.canvas.focus.variantProperties)), {variant:'Primary', 'Size #1':'Small'});
  assert.deepEqual(JSON.parse(JSON.stringify(state.relayStats)), {completed:3, reads:1, edits:2, errors:0});
});

test('a requested selection stays bounded and leaves without addresses, control characters or unasked text', () => {
  const page = {id:'1:2', name:'Page\u0007 owner@example.test', selection:[]};
  const context = vm.createContext({figma:{fileKey:'file-a', currentPage:page}, WORKSPACE_READ_LIMITS:require('../library/figma-profile/read-limits.json')});
  vm.runInContext(read('figma-bridge/relay_view.js'), context);
  const collect = includeText => plain(context.workspaceSelectionInfo(includeText));
  const node = (extra = {}) => ({id:'3:4', type:'TEXT', name:'Title a@example.test', x:1.125, y:-2, width:100, height:40,
    characters:'Private text a@example.test', ...extra});
  assert.deepEqual(collect(false).nodes, []);
  assert.equal(collect(false).link, 'https://www.figma.com/design/file-a?node-id=1-2');
  page.selection = [Object.defineProperty(node(), 'characters', {get() {throw Error('Text was not requested');}})];
  assert.deepEqual(collect(false), {fileKey:'file-a', page:{id:'1:2', name:'Page  [email]'},
    nodes:[{id:'3:4', name:'Title [email]', type:'TEXT', x:1.13, y:-2, width:100, height:40}],
    link:'https://www.figma.com/design/file-a?node-id=3-4'});
  page.selection = [node()];
  assert.equal(collect(true).nodes[0].textExcerpt, 'Private text [email]');
  page.selection = Array.from({length:20}, () => node({characters:'a'.repeat(400)}));
  const lengths = collect(true).nodes.map(row => row.textExcerpt?.length || 0);
  assert.equal(Math.max(...lengths), 200);
  assert.equal(lengths.reduce((total, length) => total + length, 0), 1000);
  page.selection.push(node());
  assert.throws(() => collect(false), /at most 20 layers/);
  page.selection = [node({type:'PAGE'})];
  assert.throws(() => collect(false), /not a layer/);
  page.selection = [node({width:Infinity})];
  assert.throws(() => collect(false), /position or size/);
});

test('a profile that Figma did not store is a failed save, not an unconfirmed task', async () => {
  const {codexGuide} = await import('../panel-ui/src/codexGuide.mjs');
  const h = harness({profile:true, currentUser:{id:'user-1'}});
  h.figma.clientStorage.setAsync = async key => {if (key.endsWith(':settings')) throw Error('storage is full');};
  h.context.WORKSPACE_CONTROL_CONFIG = {url:'http://localhost:43180', token:'t'};
  const replies = [];
  h.context.controlRequest = async (_route, body) => {
    if (body.relay.profile_result) replies.push(plain(body.relay.profile_result));
    const {session_id, file_key, page_id, user_id} = body.relay.context, context = {session_id, file_key, page_id, user_id};
    return {operation:null, relay:{context, profile_request:replies.length ? null
      : {...context, request_id:'r1', profile:{plan:'professional', seat:'full'}}}};
  };
  const {workspaceSession} = await h.home();
  for (let tick = 0; tick < 2; tick++) await h.send({type:'workspace-control-tick', workspaceSession, fileKey:'file-a'});
  assert.deepEqual([replies[0].status, replies[0].error_code], ['uncertain', 'profile-storage-unavailable']);
  const state = plain(h.states().at(-1));
  assert.deepEqual(state.resultDetail, {code:'profile-storage-unavailable'});
  assert.equal(state.lastResult, 'error');
  assert.equal(codexGuide(state).key, 'profile-not-saved');
});
