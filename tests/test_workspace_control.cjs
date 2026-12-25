const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const relayHost = require('./helpers/relay_host_env.cjs');
const source = fs.readFileSync(path.join(__dirname, '../figma-bridge/workspace_control.js'), 'utf8');
const policy = JSON.parse(fs.readFileSync(path.join(__dirname, '../library/figma-profile/policy.json'), 'utf8'));

function driver(kind, callback) {
  const task = {key:'sample', revision:'r', kind, fileKey:'file', sourceSha256:'abc', model:{session:'s', pair:null}};
  const history = [];
  const env = {WORKSPACE_PROFILE_POLICY:policy, figma:{fileKey:'file',currentPage:{id:'0:1'}}, workspaceActive:null, workspaceHomeSession:'home', task, history,
    workspaceRecord:(active, op, state)=>history.push([op,state,active.executionId]),
    async workspaceOpen() {
      const active = {};
      active.handler = msg => callback(msg, event=>active.onOutput(event), env);
      env.workspaceActive = active;
      return active;
    }
  };
  vm.runInNewContext(source, relayHost(env));
  const run=(operation,extra={})=>env.controlExecute(task,{key:'sample',revision:'r',file_key:'file',page_id:'0:1',claim_id:'1'.repeat(32),deadline:Date.now()/1000+20,operation,...extra});
  return {run,env};
}

test('a stale revision or page is rejected before native execution', async()=>{
  let calls=0;
  const d=driver('sync',()=>calls++);
  await assert.rejects(d.run('apply',{revision:'old'}),/changed/);
  await assert.rejects(d.run('apply',{page_id:'2:0'}),/differs/);
  assert.equal(calls,0);
});

test('relay polling carries bounded native selection and profile context only in the authenticated poll envelope',async()=>{
  const calls=[]; const selection=Array.from({length:21},(_,index)=>({id:`n${index}`,name:'Node',type:'RECTANGLE'}));
  const env={figma:{fileKey:'file',currentPage:{id:'0:1'}},workspaceActive:null,workspaceHomeSession:'home',
    workspaceRelayContext:()=>({session_id:'s',file_key:'file',page_id:'0:1',user_id:null,
      selection:selection.slice(0,20),selection_total:21,selection_truncated:true,
      profile:{declared:{plan:'unknown',seat:'unknown'},needsSetup:true,storage:'session'}}),
    workspaceRelayIdentity:()=>null,workspaceRelayViewerState:()=>{},workspaceState:{history:[]},
    WORKSPACE_CONTROL_CONFIG:{url:'http://localhost:1234',token:'local'},
    async controlRequest(route,body){calls.push({route,body});return {relay:{context:null},operation:null};}};
  vm.runInNewContext(source, relayHost(env));
  await env.workspaceControlTick();
  assert.equal(calls.length,1);
  assert.equal(calls[0].route,'poll');
  const context=calls[0].body.relay.context;
  assert.equal(context.selection.length,20);
  assert.equal(context.selection_total,21);
  assert.equal(context.selection_truncated,true);
  assert.equal(context.user_id,null);
  assert.deepEqual(JSON.parse(JSON.stringify(context.profile)),{declared:{plan:'unknown',seat:'unknown'},needsSetup:true,storage:'session'});
  assert.equal(JSON.stringify(calls[0].body).includes('Node'),true);
  assert.equal(JSON.stringify(calls[0].body).includes('PRIVATE TEXT'),false);
});
test('silent import cannot become successful even when handler returns',async()=>{
  const {run,env}=driver('import',(m,post)=>{if(m.type==='ready')post({ready:true,session_nonce:m.session_nonce});});
  await assert.rejects(run('import'),/completion/);assert.equal(env.workspaceActive,null);
  const failed=env.history.filter(([,status])=>status==='failed');
  assert.equal(failed.length,1,'remote validation failure must remain in saved history');
  assert.equal(failed[0][2],env.history.find(([op,status])=>op==='import'&&status==='requested')[2]);
});
test('readback is required after a successful import',async()=>{
  const {run,env}=driver('import',(m,post)=>{
    if(m.type==='ready')post({ready:true,session_nonce:m.session_nonce});
    if(m.type==='import'){post({type:'busy',value:true,operation:'import'});post({type:'status',event:'reused',page_id:'0:1',source_sha256:'abc',message:'ok'});post({type:'busy',value:false});}
    if(m.type==='export')post({type:'readback',data:{format:'draftmaru-readback-v1',pages:[{id:'0:1',declared_metadata:{complete:true},source_sha256:'abc'}]}});
  });
  assert.equal((await run('import')).pages[0].id,'0:1');assert.equal(env.workspaceActive,null);
});
test('fresh import forwards the signed option and reads back the newly created page',async()=>{
  let fresh;
  const {run}=driver('import',(m,post,env)=>{
    if(m.type==='ready')post({ready:true,session_nonce:m.session_nonce});
    if(m.type==='import'){fresh=m.fresh;post({type:'busy',value:true,operation:'import'});post({type:'status',event:'imported',page_id:'8:4',source_sha256:'abc'});env.figma.currentPage={id:'8:4'};post({type:'busy',value:false});}
    if(m.type==='export')post({type:'readback',data:{format:'draftmaru-readback-v1',pages:[{id:'8:4',declared_metadata:{complete:true},source_sha256:'abc'}]}});
  });
  const value=await run('import',{fresh:true});
  assert.equal(fresh,true);assert.equal(value.pages[0].id,'8:4');
});
test('import native summary returns its summary field without exporting a full readback',async()=>{
  const {run}=driver('import',(m,post)=>{
    if(m.type==='ready')post({ready:true,session_nonce:m.session_nonce});
    if(m.type==='native-summary')post({type:'native-summary',summary:{schema:'draftmaru-native-read-summary-v1',coverage:{profile:'summary',complete:false,nodeIds:['0:1'],fields:['width','height']}}});
  });
  assert.equal((await run('native-summary')).coverage.complete,false);
});
test('sync preview survives only when the local app emits the same safe localhost URL',async()=>{
  const run=preview=>{
    const {run}=driver('import',(m,post)=>{
      if(m.type==='ready')post({ready:true,paired:true,session_nonce:m.session_nonce});
      if(m.type==='sync'){
        post({type:'sync-result',result:{status:'applied',preview_url:'http://localhost:4310/'}});
        if(preview)post({type:'preview',url:preview});
      }
    });
    return run('sync');
  };
  assert.equal((await run('http://localhost:4310/')).preview_url,'http://localhost:4310/');
  assert.equal(Object.hasOwn(await run('http://localhost:9999/'),'preview_url'),false);
  assert.equal(Object.hasOwn(await run(undefined),'preview_url'),false);
});
test('graph errors return diagnostic readback instead of an apparent success',async()=>{
  const {run}=driver('sync',(m,post)=>post({session:m.session,operation:m.type,error:'collision',readback:{status:'rolled-back'}}));
  await assert.rejects(run('apply'),e=>e.message==='collision' && e.nativeReadback.status==='rolled-back');
});
test('partial apply forwards only unique selections pinned by the graph plan',async()=>{
  let received;
  const {run,env}=driver('sync',(m,post)=>{
    received=m;
    post({session:m.session,operation:m.type,readback:{schema:'draftmaru-graph-token-readback-v1',file_key:'file',page_id:'0:1',status:'success'}});
  });
  env.task.model={session:'s',selection_manifest:{plan_sha256:'a'.repeat(64),changes:[{identity:'space / 1'},{identity:'color'}]}};
  await run('apply',{selection:{protocol:2,plan_sha256:'a'.repeat(64),selected_ids:['space / 1']}});
  assert.deepEqual(Array.from(received.selected_ids),['space / 1']);
  assert.equal(received.plan_sha256,'a'.repeat(64));
});
test('selected IDs cannot turn a native-edit apply into a full unfiltered apply',async()=>{
  let calls=0;
  const {run}=driver('native-edit',()=>calls++);
  await assert.rejects(run('apply',{selection:{protocol:2,plan_sha256:'a'.repeat(64),selected_ids:['one']}}),/only to a signed graph token task/);
  assert.equal(calls,0);
});
test('discovery returns the actual scoped getter and never calls apply',async()=>{
  const {run}=driver('discover',(m,post)=>{assert.equal(m.type,'read');post({session:m.session,operation:m.type,readback:{schema:'draftmaru-graph-native-discovery-v1',fileKey:'file',pageId:'0:1',nodes:[{id:'n'}]}});});
  assert.equal((await run('read')).nodes[0].id,'n');
});
test('discovery native summary preserves the panel readback contract',async()=>{
  const {run}=driver('discover',(m,post)=>post({session:m.session,operation:m.type,readback:{schema:'draftmaru-native-read-summary-v1',coverage:{profile:'summary',complete:false,nodeIds:['0:1'],fields:['width','height']}}}));
  assert.equal((await run('native-summary')).coverage.profile,'summary');
});
test('signed carousel commands reuse the current task readback and return the presentation request',async()=>{
  const {run,env}=driver('native-edit',()=>{});
  const carousel={schema:'draftmaru-carousel-summary-v1',status:'current',file_key:'file',page_id:'0:1',initial_state:'s0',flow_start_node_id:'0:9',states:[{state_id:'s0',status:'current'}],edges:[]};
  let request;
  env.workspaceState={history:[{taskKey:'sample',revision:'r',executionId:'run-1',carousel}]};
  env.workspaceStoredCarousel=value=>value;
  env.workspaceSelectCarousel=async value=>{request=value;return {presentation:'openExternal-requested',url:'https://www.figma.com/proto/file/SaaS?node-id=0-9'}};
  const result=await run('carousel-present',{viewer_options:{execution_id:'run-1',state_id:'s0'}});
  assert.equal(request.action,'present');assert.equal(request.taskKey,'sample');assert.equal(request.nodeId,'0:9');
  assert.equal(result.presentation,'openExternal-requested');
});
test('a signed native read stores its carousel receipt under read rather than apply',async()=>{
  const digest='a'.repeat(64);
  const {run,env}=driver('native-edit',(_message,post)=>post({session:'s',operation:'read',readback:{
    schema:'draftmaru-web-screen-discovery-v1',readback_scope:'screens',graph_sha256:digest,fileKey:'file',pageId:'0:1',nodes:[{}],
    native_edit:{operation:'read',applied:false},web_design:{graph_sha256:digest,screens:[{screen_id:'screen'}],carousel:{}}}}));
  env.task.model={session:'s',web_screen_receipt:{graph_sha256:digest,screen_ids:['screen']}};
  let attached;
  env.workspaceAttachCarousel=(_active,_data,_page,operation)=>{attached=operation;};
  await run('read');
  assert.equal(attached,'read');
});
test('native graph review uses the signed native-edit read and apply contract',async()=>{
  const {run}=driver('native-edit',activeHandler);
  const read=await run('read');assert.equal(read.schema,'draftmaru-graph-native-discovery-v1');assert.equal(read.native_edit.applied,false);
  const applied=await run('apply');assert.equal(applied.native_edit.applied,true);assert.equal(applied.graph_review.status,'created');
  function activeHandler(message,post){
    const applied=message.type==='apply';
    post({session:message.session,operation:message.type,readback:{schema:'draftmaru-graph-native-discovery-v1',fileKey:'file',pageId:'0:1',nodes:[],graph_review:{status:applied?'created':'absent'},native_edit:{operation:message.type,applied}}});
  }
});
test('remote review retains its native readback on receiver failure',async()=>{
  const d=driver('review',(m,post)=>post({type:'readback',data:{packet_sha256:'pin',fileKey:'file',nodes:[{id:'n'}]}}));
  d.env.task.model={pair:{url:'http://localhost:45000/draft-readback',capability:'a'.repeat(64)}};
  d.env.fetch=async()=>({ok:false,json:async()=>({passed:false})});
  await assert.rejects(d.run('create'),e=>e.nativeReadback.fileKey==='file');
  assert.ok(d.env.history.some(([op,state])=>op==='verification'&&state==='failed'));
  const request=d.env.history.find(([op,state])=>op==='draft-review'&&state==='requested');
  const verification=d.env.history.find(([op,state])=>op==='verification'&&state==='failed');
  assert.ok(request[2]);assert.equal(request[2],verification[2]);
  assert.equal(d.env.history.filter(([,status])=>status==='failed').length,1);
  await assert.rejects(d.run('create'),e=>e.nativeReadback.fileKey==='file');
  const retries=d.env.history.filter(([op,state])=>op==='draft-review'&&state==='requested');
  assert.notEqual(retries[0][2],retries[1][2]);
});

test('explicit focus loads only a page pinned by the prepared task', async()=>{
  const {run,env}=driver('discover',(m,post)=>post({session:'s',operation:'read',readback:{schema:'draftmaru-graph-native-discovery-v1',fileKey:'file',pageId:'2:0'}}));
  env.task.pageId='2:0';
  const page={id:'2:0',type:'PAGE',loadAsync:async()=>{}};
  env.figma.getNodeByIdAsync=async id=>id===page.id?page:null;
  env.figma.setCurrentPageAsync=async target=>{env.figma.currentPage=target;};
  await assert.rejects(run('read',{page_id:'2:0'}),/active page/);
  assert.equal((await run('read',{page_id:'2:0',focus_page:true})).pageId,'2:0');
});

test('read cannot attest a different page even when it becomes the current page', async()=>{
  const d=driver('import',(m,post)=>{
    if(m.type==='ready')post({ready:true,session_nonce:m.session_nonce});
    if(m.type==='export'){
      d.env.figma.currentPage={id:'1:4'};
      post({type:'readback',data:{format:'draftmaru-readback-v1',pages:[{id:'1:4'}]}});
    }
  });
  await assert.rejects(d.run('read'),/readback/);
});

test('relay tick reloads profile on fileKey change and loads before saving when workspaceProfile is null', async()=>{
  let loadCalls=0;
  let saveCalls=0;
  const env={
    figma:{fileKey:'file-1',currentPage:{id:'0:1'}},
    workspaceActive:null,
    workspaceHomeSession:'home',
    workspaceRelayStatus:'offline',
    workspaceRelayError:null,
    workspaceRelayLastResult:null,
    workspaceRelayLastOkAt:null,
    workspaceProfile:null,
    workspaceState:{locale:'ko',history:[]},
    WORKSPACE_CONTROL_CONFIG:{url:'http://localhost:1234',token:'local'},
    workspaceRelayIdentity:()=>'user-1',
    workspaceRelayProfile:()=>env.workspaceProfile,
    workspaceRelayContext:()=>({session_id:env.lastSessionId || 's',file_key:env.figma.fileKey,page_id:env.figma.currentPage.id,
      user_id:'user-1',selection:[],selection_total:0,selection_truncated:false,profile:env.workspaceProfile}),
    workspaceRelayViewerState:()=>{},
    workspaceProfileManager:{
      async load(){loadCalls++; return {declared:{plan:'unknown',seat:'unknown'},needsSetup:true,storage:'local'};},
      async save(declared){saveCalls++; return {declared,needsSetup:false,storage:'local'};},
    },
    async controlRequest(_route, body){
      env.lastSessionId=body.session_id;
      return {
        relay:{
          context:{session_id:body.session_id,file_key:env.figma.fileKey,page_id:'0:1',user_id:'user-1'},
          profile_request:env.nextRequest ? {...env.nextRequest, session_id:body.session_id} : null,
        },
        operation:null,
      };
    },
  };
  vm.runInNewContext(source, relayHost(env));
  await env.workspaceControlTick();
  assert.equal(loadCalls,1);
  assert.equal(env.workspaceProfile?.needsSetup,true);

  // Switch fileKey while user_id stays the same -> profile must reload for new fileKey
  env.figma.fileKey='file-2';
  await env.workspaceControlTick();
  assert.equal(loadCalls,2);

  // Even if workspaceProfile was reset/null before profile_request arrives, save loads first
  env.workspaceProfile=null;
  env.nextRequest={request_id:'a'.repeat(32),file_key:'file-2',page_id:'0:1',user_id:'user-1',profile:{plan:'unknown',seat:'unknown'}};
  await env.workspaceControlTick();
  assert.equal(loadCalls,3);
  assert.equal(saveCalls,1);
  assert.equal(env.workspaceProfile?.needsSetup,false);
});

test('relay diagnostics distinguish missing-config, file-key-unavailable, server-unreachable, and stale-runtime', async()=>{
  const hostSource = fs.readFileSync(path.join(__dirname, '../figma-bridge/workspace_host.js'), 'utf8');
  const diagMatch = hostSource.match(/function workspaceRelayDiagnostics\(\)[\s\S]*?\n\}/);
  assert.ok(diagMatch, 'workspaceRelayDiagnostics helper must exist');

  const events = [];
  const makeEnv = (extra = {}) => {
    const env = {
      figma: {fileKey:'file-1', pluginId:'554433', currentPage:{id:'0:1', name:'Page', selection:[]}, root:{name:'Doc'}, currentUser:{id:'user-1'}, ui:{postMessage(m){events.push(m);}}},
      workspaceActive: null,
      workspaceHomeSession: 'home',
      workspaceRelayRequestId: 'req-1',
      workspaceRelayStatus: 'offline',
      workspaceRelayError: null,
      workspaceRelayLastResult: null,
      workspaceRelayLastOkAt: null,
      workspaceProfile: {declared:{plan:'unknown',seat:'unknown'},needsSetup:false,storage:'local',capabilities:{}},
      WORKSPACE_READ_LIMITS: {maxNodes: 20},
      WORKSPACE_PROFILE_POLICY: policy,
      WORKSPACE_RUNTIME: {version:'1.1.0', implementation:'a'.repeat(64), generation:'1234567890abcdef1234567890abcdef'},
      workspaceState: {locale:'ko',history:[]},
      workspaceRelaySelection: () => [],
      workspaceRelaySelectionTotal: () => 0,
      workspaceRelayIdentity: () => 'user-1',
      workspaceRelayProfile: () => null,
      workspaceRelayContext: () => ({session_id: env.controlRunSession, file_key: env.figma.fileKey, page_id:'0:1', user_id:'user-1', selection:[], selection_total:0, selection_truncated:false, profile:null}),
      ...extra,
    };
    const viewerMatch = hostSource.match(/function workspaceRelayViewerState[\s\S]*?\n\}/);
    vm.runInNewContext(source + '\n' + diagMatch[0] + '\n' + viewerMatch[0], relayHost(env));
    return env;
  };

  // 1. Missing WORKSPACE_CONTROL_CONFIG
  events.length = 0;
  await makeEnv().workspaceControlTick();
  assert.equal(events.at(-1).status, 'offline');
  assert.equal(events.at(-1).diagnostics.reason, 'missing-control-config');
  assert.equal(events.at(-1).diagnostics.pluginId, '554433');

  // 2. Unavailable figma.fileKey
  events.length = 0;
  await makeEnv({
    WORKSPACE_CONTROL_CONFIG: {url:'http://localhost:43180', token:'tok'},
    figma: {fileKey:'', pluginId:'554433', currentPage:{id:'0:1', name:'Page', selection:[]}, root:{name:'Draft'}, ui:{postMessage(m){events.push(m);}}},
  }).workspaceControlTick();
  assert.equal(events.at(-1).status, 'offline');
  assert.equal(events.at(-1).diagnostics.reason, 'file-key-unavailable');
  assert.equal(events.at(-1).diagnostics.port, '43180');

  // 3. Server unreachable -> server-unreachable
  events.length = 0;
  await makeEnv({
    WORKSPACE_CONTROL_CONFIG: {url:'http://localhost:43180', token:'tok'},
    async controlRequest(){ throw Object.assign(new Error('No reply'), {code:'server-unreachable'}); },
  }).workspaceControlTick();
  assert.equal(events.at(-1).status, 'offline');
  assert.equal(events.at(-1).diagnostics.reason, 'server-unreachable');
  assert.equal(events.at(-1).diagnostics.port, '43180');

  // 4. Stale runtime -> stale-runtime, then recovery clears reason
  events.length = 0;
  let nativeStatus = 'unverified', expectedNative = {version:'1.2.0', implementation:'b'.repeat(64), generation:'f'.repeat(32)};
  const envStale = makeEnv({
    WORKSPACE_CONTROL_CONFIG: {url:'http://localhost:43180', token:'tok'},
    async controlRequest(_route, body){
      return {
        native_status: nativeStatus,
        expected_native: expectedNative,
        relay: {context: {session_id: body.session_id, file_key: 'file-1', page_id: '0:1', user_id: 'user-1'}},
        operation: null,
      };
    },
  });
  await envStale.workspaceControlTick();
  assert.equal(events.at(-1).status, 'uncertain');
  assert.equal(events.at(-1).diagnostics.reason, 'stale-runtime');
  assert.equal(events.at(-1).diagnostics.generation, '12345678');

  // The plugin is what the workspace expects, so only the server can be the old part.
  expectedNative = {generation:'1234567890abcdef1234567890abcdef', implementation:'a'.repeat(64), version:'1.1.0'};
  await envStale.workspaceControlTick();
  assert.equal(events.at(-1).diagnostics.reason, 'stale-server');

  nativeStatus = 'current-self-reported';
  await envStale.workspaceControlTick();
  assert.equal(events.at(-1).status, 'live');
  assert.equal(events.at(-1).diagnostics.reason, null);

  // 5. A server of 2.5.0 refuses the panel's language. The next poll leaves it out, so that server can say which part is old.
  const seen = [];
  const envLocale = makeEnv({
    WORKSPACE_CONTROL_CONFIG: {url:'http://localhost:43180', token:'tok'},
    workspaceRelayContext: () => ({session_id:'s', file_key:'file-1', page_id:'0:1', user_id:'user-1', selection:[], locale:'ko'}),
    async controlRequest(_route, body){
      seen.push('locale' in body.relay.context);
      if (seen.at(-1) && seen.length < 3) throw Object.assign(new Error('refused'), {status:409});
      return {native_status: seen.length < 3 ? 'unverified' : 'current-self-reported', expected_native: envLocale.WORKSPACE_RUNTIME, relay:{context:null}, operation:null};
    },
  });
  for (let i = 0; i < 4; i++) { vm.runInContext('controlRetryAt = 0', envLocale); await envLocale.workspaceControlTick(); }
  assert.deepEqual(seen, [true, false, false, true]);
});

test('asset readback accepts ordered partial results and rejects a different signed target', async () => {
  const schema='draftmaru-asset-readback-v1', digest='a'.repeat(64);
  const items=[{node_id:'1:1',filename:'ridge.svg',format:'SVG'},{node_id:'1:2',filename:'inlet.svg',format:'SVG'}];
  let returned=[{...items[0],status:'ok'},{...items[1],status:'error',stage:'target'}];
  const {run,env}=driver('native-edit',(msg,post)=>post({session:msg.session,operation:msg.type,readback:{
    schema,fileKey:'file',pageId:'0:1',mode:'export',plan_sha256:digest,items:returned,
    native_edit:{operation:msg.type,applied:false,plan_sha256:digest}
  }}));
  env.task.model={session:'s',asset_receipt:{schema,mode:'export',plan_sha256:digest,items}};
  assert.equal((await run('read')).items[1].stage,'target');
  returned=[returned[1],returned[0]];
  await assert.rejects(run('read'),/prepared scope or item sequence/);
});

test('relay poll holds only after the server advertises it, chains held polls, and an edit wakes the held poll once',async()=>{
  const calls=[]; const held=[]; let now=1000; let fail=false;
  const env={figma:{fileKey:'file',currentPage:{id:'0:1'}},workspaceActive:null,workspaceHomeSession:'home',
    workspaceRelayContext:()=>({session_id:'s',file_key:'file',page_id:'0:1',user_id:null,selection:[]}),
    workspaceRelayIdentity:()=>null,workspaceRelayViewerState:()=>{},workspaceState:{history:[]},
    WORKSPACE_CONTROL_CONFIG:{url:'http://localhost:1234',token:'local'},
    Date:class extends Date {static now(){return now;}},
    async controlRequest(route,body){
      calls.push({route,body});
      if(fail) throw Object.assign(Error('down'),{status:409});
      if(route==='poll'&&body.hold_id) return new Promise(resolve=>held.push(()=>resolve({poll_hold:true,relay:{context:null},operation:null})));
      return {poll_hold:true,relay:{context:null},operation:null};
    }};
  vm.runInNewContext(source, relayHost(env));
  const polls=()=>calls.filter(call=>call.route==='poll');
  const settle=()=>new Promise(setImmediate);
  assert.equal(env.workspaceControlWake(),false,'an idle host polls normally instead of waking');
  await env.workspaceControlTick();
  await settle();
  assert.equal(Object.hasOwn(polls()[0].body,'hold_id'),false,'the first poll learns the capability');
  assert.equal(polls().length,2,'an advertised hold chains the next poll');
  const holdId=polls()[1].body.hold_id;
  assert.match(holdId,/^[a-f0-9]{32}$/);
  await env.workspaceControlTick();
  assert.equal(polls().length,2,'a panel tick never opens a second poll');
  assert.equal(env.workspaceControlWake(),true);
  assert.equal(env.workspaceControlWake(),true);
  assert.deepEqual(calls.filter(call=>call.route==='poll-wake').map(call=>({...call.body})),[{hold_id:holdId}]);
  held.shift()();
  await settle();
  assert.equal(polls().length,3,'the released host opens exactly one next poll');
  assert.notEqual(polls()[2].body.hold_id,holdId);
  fail=true; held.shift()();
  await settle();
  assert.equal(polls().length,4);
  assert.match(polls()[3].body.hold_id,/^[a-f0-9]{32}$/);
  await settle();
  assert.equal(polls().length,4,'a failed poll does not chain');
  fail=false; now+=9000;
  await env.workspaceControlTick();
  assert.equal(Object.hasOwn(polls()[4].body,'hold_id'),false,'a rejected poll stops holding until the server advertises it again');
});

test('workspaceControlTick executes signed dynamic_plan (fast-read and device-overlay) and enforces kernel/profile checks', async () => {
  const overlaySource = fs.readFileSync(path.join(__dirname, '../figma-bridge/device_overlay.js'), 'utf8');
  const fastReadSource = ['native_layer_look', 'native_fast_read'].map(name => fs.readFileSync(path.join(__dirname, `../figma-bridge/${name}.js`), 'utf8')).join('\n');
  const kernelSha = 'b'.repeat(64);
  const frameNode = {
    id: '10:1',
    name: 'Hero Card',
    type: 'FRAME',
    x: 100,
    y: 200,
    width: 390,
    height: 844,
    visible: true,
    children: [],
    fills: [{visible: true, type: 'SOLID', color: {r: 1, g: 1, b: 1}, opacity: 1}],
    getPluginData() {return '';},
  };
  let nextOverlayId = 900;
  function makeMockNode(type) {
    const n = {
      id: '90:' + (nextOverlayId++),
      type,
      name: '',
      x: 0,
      y: 0,
      width: 100,
      height: 100,
      visible: true,
      fills: [],
      strokes: [],
      strokeWeight: 1,
      children: [],
      pluginData: {},
      setPluginData(k, v) {this.pluginData[k] = v;},
      getPluginData(k) {return this.pluginData[k] || '';},
      resize(w, h) {this.width = w; this.height = h;},
      appendChild(child) {child.parent = this; this.children.push(child);},
      remove() {
        if (this.parent && Array.isArray(this.parent.children)) {
          this.parent.children = this.parent.children.filter(c => c !== this);
        }
      },
    };
    return n;
  }
  const page = {
    id: '0:1',
    name: 'Design Page',
    type: 'PAGE',
    children: [frameNode],
    selection: [],
    async loadAsync() {},
    appendChild(child) {child.parent = this; this.children.push(child);},
    getPluginData() {return '';},
  };
  frameNode.parent = page;
  let planQueue = [];
  const receipts = [];
  const makeHarness = (allowEdit = true) => {
    receipts.length = 0;
    const env = {
      WORKSPACE_PROFILE_POLICY: policy,
      WORKSPACE_CONTROL_CONFIG: {url: 'http://localhost:1234', token: 'local'},
      WORKSPACE_RUNTIME: {version: '2.0.1', implementation: kernelSha, generation: 'c'.repeat(32)},
      figma: {
        fileKey: 'file-v2',
        currentPage: page,
        ui: {postMessage() {}},
        async getNodeByIdAsync(id) {
          if (id === page.id) return page;
          return page.children.find(c => c.id === id) || null;
        },
        createFrame: () => makeMockNode('FRAME'),
        createRectangle: () => makeMockNode('RECTANGLE'),
        createEllipse: () => makeMockNode('ELLIPSE'),
        variables: {async getLocalVariableCollectionsAsync() {return [];}},
        viewport: {scrollAndZoomIntoView() {}},
      },
      workspaceActive: null,
      workspaceHomeSession: 'home',
      workspaceState: {history: [], locale: 'en'},
      workspaceNeedsProfileAdmission: op => op === 'apply',
      workspaceProfileAdmit: async op => op === 'apply' ? allowEdit : true,
      workspaceProfileAllows: op => op === 'apply' ? allowEdit : true,
      workspaceHandleScopeChange: async () => {},
      async controlRequest(route, body, readResult) {
        if (route === 'poll') {
          const next = planQueue.shift();
          return {operation: null, native_status: 'current-self-reported', ...(next ? {dynamic_plan: {...next, session_id: body.session_id, claim_id: 'f'.repeat(32)}} : {})};
        }
        receipts.push({route, body, readResult});
        return {accepted: true};
      },
    };
    vm.runInNewContext(fastReadSource + '\n' + overlaySource + '\n' + source, relayHost(env));
    return env;
  };

  // 1. fast-read sets readResult=true; device-overlay place mutates non-destructively and sets readResult=false
  const env = makeHarness(true);
  planQueue = [
    {plan_id: '1'.repeat(32), kind: 'fast-read', file_key: 'file-v2', page_id: '0:1', target_kernel_sha256: kernelSha, expires_at: Date.now() / 1000 + 60, payload: {}},
    {plan_id: '2'.repeat(32), kind: 'device-overlay', file_key: 'file-v2', page_id: '0:1', target_kernel_sha256: kernelSha, expires_at: Date.now() / 1000 + 60, payload: {action: 'place', targetFrameId: '10:1', label: 'iPhone 16'}},
  ];
  await env.workspaceControlTick();
  await env.workspaceControlTick();
  assert.equal(receipts.length, 2);
  assert.equal(receipts[0].readResult, true);
  assert.equal(receipts[0].body.status, 'ok');
  assert.equal(JSON.parse(receipts[0].body.readback_json).schema, 'draftmaru-native-fast-read-v2');
  assert.equal(receipts[1].readResult, false);
  assert.equal(receipts[1].body.status, 'ok');
  const placeOut = JSON.parse(receipts[1].body.readback_json);
  assert.equal(placeOut.action, 'place');
  assert.ok(page.children.some(c => c.id === placeOut.overlayNodeId));

  // 2. Mutating overlay rejected when profile denies apply; kernel mismatch also rejected
  const deniedEnv = makeHarness(false);
  planQueue = [
    {plan_id: '3'.repeat(32), kind: 'device-overlay', file_key: 'file-v2', page_id: '0:1', target_kernel_sha256: kernelSha, expires_at: Date.now() / 1000 + 60, payload: {action: 'place', targetFrameId: '10:1'}},
    {plan_id: '4'.repeat(32), kind: 'fast-read', file_key: 'file-v2', page_id: '0:1', target_kernel_sha256: 'e'.repeat(64), expires_at: Date.now() / 1000 + 60, payload: {}},
  ];
  await deniedEnv.workspaceControlTick();
  await deniedEnv.workspaceControlTick();
  assert.equal(receipts[0].body.status, 'error');
  assert.match(receipts[0].body.error, /does not allow/);
  assert.equal(receipts[1].body.status, 'error');
  assert.match(receipts[1].body.error, /kernel implementation differs/);

  // 3. Read-only device-overlay actions (inspect and jump) log under reads/navigate rather than edits
  const relayLogs = [];
  const roEnv = makeHarness(false);
  roEnv.workspaceRelayPushLog = row => relayLogs.push(row);
  roEnv.workspaceRelayViewerState = () => {};
  roEnv.dispatchV2DynamicPlan = async (_figma, _page, dplan) => ({
    action: dplan.payload.action,
    overlays: [],
  });
  planQueue = [
    {plan_id: '5'.repeat(32), kind: 'device-overlay', file_key: 'file-v2', page_id: '0:1', target_kernel_sha256: kernelSha, expires_at: Date.now() / 1000 + 60, payload: {action: 'selection-inspect'}},
    {plan_id: '6'.repeat(32), kind: 'device-overlay', file_key: 'file-v2', page_id: '0:1', target_kernel_sha256: kernelSha, expires_at: Date.now() / 1000 + 60, payload: {action: 'jump', overlayNodeId: '10:1'}},
  ];
  await roEnv.workspaceControlTick();
  await roEnv.workspaceControlTick();
  assert.equal(receipts.length, 2);
  assert.equal(receipts[0].body.status, 'ok');
  assert.equal(receipts[1].body.status, 'ok');
  assert.equal(relayLogs.some(r => r.phase === 'done' && r.category === 'inspect'), true);
  assert.equal(relayLogs.some(r => r.phase === 'done' && r.category === 'navigate'), true);
  assert.equal(relayLogs.some(r => r.category === 'overlay'), false);
});

function planEnv({allowEdit = true, dispatch}) {
  const seen = {receipts: [], logs: [], admitted: [], sampled: 0, viewer: null};
  const queue = [];
  const env = {
    WORKSPACE_PROFILE_POLICY: policy, WORKSPACE_CONTROL_CONFIG: {url: 'http://localhost:1234', token: 'local'},
    WORKSPACE_RUNTIME: {version: '2.0.1', implementation: 'b'.repeat(64), generation: 'c'.repeat(32)},
    figma: {fileKey: 'file', currentPage: {id: '0:1', name: 'Page'}},
    workspaceActive: null, workspaceHomeSession: 'home',
    workspaceState: {history: [], locale: 'en'},
    workspaceRelayStatus: 'offline', workspaceRelayError: null, workspaceRelayLastResult: null, workspaceProfile: null,
    workspaceRelayLastOkAt: null, workspaceRelayIdentity: () => null, workspaceHandleScopeChange: async () => {},
    workspaceRelayViewerState: (status, error) => {seen.viewer = {status, error, result: env.workspaceRelayLastResult};},
    workspaceSampleSelectionChanges: force => {if (force) seen.sampled++;},
    workspaceNeedsProfileAdmission: op => {seen.admitted.push(op); return false;},
    workspaceProfileAllows: op => op === 'read' || allowEdit,
    async controlRequest(route, body, large) {
      if (route !== 'poll') {seen.receipts.push({route, body, large}); return {accepted: true};}
      const plan = queue.shift();
      return {operation: null, native_status: 'current-self-reported', relay: {context: {session_id: body.session_id,
        file_key: 'file', page_id: '0:1', user_id: null}}, ...(plan ? {dynamic_plan: {...plan, session_id: body.session_id}} : {})};
    },
  };
  vm.createContext(relayHost(env));
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../figma-bridge/device_overlay.js'), 'utf8'), env);
  vm.runInContext(source, env);
  env.runDesignOps = env.runDesignLook = dispatch;
  env.workspaceRelayPushLog = row => seen.logs.push(row);
  const run = async (kind, payload) => {
    const plan = {plan_id: '1'.repeat(32), claim_id: 'f'.repeat(32), kind, payload, file_key: 'file', page_id: '0:1',
      target_kernel_sha256: 'b'.repeat(64), expires_at: Date.now() / 1000 + 60};
    queue.push(plan);
    await env.workspaceControlTick();
    return plan;
  };
  return {run, seen, env};
}

test('design-ops needs edit rights and design-look needs read rights only', async () => {
  let calls = 0;
  const {run, seen} = planEnv({allowEdit: false, dispatch: async () => {calls++; return {status: 'looked', inspect: {nodes: [{}, {}]}};}});
  await run('design-ops', {ops: [{op: 'delete', target: '1:2'}]});
  assert.equal(calls, 0, 'a denied batch never reaches the executor');
  assert.match(seen.receipts[0].body.error, /does not allow/);
  await run('design-look', {inspect: {targets: ['1:2']}});
  assert.equal(calls, 1);
  assert.equal(seen.receipts[1].body.status, 'ok');
  assert.equal(seen.receipts[1].large, false);
  assert.deepEqual(seen.admitted, ['apply', 'read']);
  assert.deepEqual(seen.logs.filter(row => row.phase !== 'start' && row.category !== 'relay').map(row => [row.category, row.phase, row.count]),
    [['edit', 'error', 0], ['inspect', 'done', 2]]);
});

test('an applied batch gets the whole envelope, logs as an edit and resamples the selection', async () => {
  let received;
  const {run, seen, env} = planEnv({dispatch: async (figmaApi, page, plan) => {
    received = {figmaApi, page, plan};
    return {status: 'applied', touched: ['1:2', '1:3']};
  }});
  const plan = await run('design-ops', {ops: [{op: 'set'}]});
  assert.equal(received.figmaApi, env.figma);
  assert.equal(received.page, env.figma.currentPage);
  for (const key of ['plan_id', 'kind', 'payload', 'expires_at']) assert.deepEqual(received.plan[key], plan[key]);
  assert.equal(seen.sampled, 1);
  const done = seen.logs.at(-1);
  assert.deepEqual([done.phase, done.category, done.operation, done.count], ['done', 'edit', 'design-ops', 2]);
  assert.deepEqual({...seen.viewer}, {status: 'live', error: null, result: 'ok'});
});

test('a handled batch that did not apply shows as failed while its transport receipt stays ok', async () => {
  for (const status of ['rolled-back', 'rejected', 'rollback-conflict']) {
    const result = {status, failed: {index: 3, op: 'set', code: 'unknown-ref', message: 'No style matches', target: '1:2'}};
    const {run, seen, env} = planEnv({dispatch: async () => result});
    await run('design-ops', {ops: [{op: 'set'}]});
    assert.equal(seen.receipts[0].body.status, 'ok');
    assert.deepEqual(JSON.parse(seen.receipts[0].body.readback_json), result);
    assert.equal(seen.logs.at(-1).phase, 'error');
    assert.equal(seen.viewer.result, 'error');
    assert.equal(seen.viewer.error, 'Design batch ' + status + ': unknown-ref No style matches');
    assert.equal(env.workspaceRelayLastOkAt, null);
  }
});

test('a runtime without the batch executor reports that instead of an unknown kind', async () => {
  const {run, seen, env} = planEnv({});
  delete env.runDesignOps; delete env.runDesignLook;
  await run('design-ops', {ops: [{op: 'set'}]});
  await run('design-look', {list: ['pages']});
  assert.match(seen.receipts[0].body.error, /runDesignOps is not loaded/);
  assert.match(seen.receipts[1].body.error, /runDesignLook is not loaded/);
});

test('each run that writes becomes one undo step, also when it fails, and a read adds none', async () => {
  const {run, env} = planEnv({dispatch: async () => ({status: 'applied', touched: []})});
  const trail = [], queue = [];
  env.figma.commitUndo = () => trail.push('commit');
  const poll = env.controlRequest;
  env.controlRequest = async (route, body, large) => {
    if (route === 'result') trail.push('receipt');
    const reply = await poll(route, body, large), next = route === 'poll' && queue.shift();
    return next ? {...reply, operation: {...next, session_id: body.session_id}} : reply;
  };
  env.workspaceTasks = new Map([['card', {key: 'card', kind: 'native-edit'}]]);
  const command = async (operation, execute) => {
    trail.length = 0;
    env.controlExecute = async () => { trail.push('write'); return execute(); };
    queue.push({id: '1'.repeat(32), claim_id: 'f'.repeat(32), key: 'card', operation, revision: 'r', file_key: 'file', page_id: '0:1'});
    await env.workspaceControlTick();
    return [...trail];
  };
  for (const operation of ['apply', 'create', 'import']) {
    assert.deepEqual(await command(operation, () => ({})), ['write', 'commit', 'receipt'], operation);
  }
  assert.deepEqual(await command('apply', () => { throw Error('collision'); }), ['write', 'commit', 'receipt']);
  assert.deepEqual(await command('read', () => ({})), ['write', 'receipt']);
  // A receipt must arrive even when Figma refuses the step.
  env.figma.commitUndo = () => { throw Error('refused'); };
  assert.deepEqual(await command('apply', () => ({})), ['write', 'receipt']);

  env.figma.commitUndo = () => trail.push('commit');
  const plan = async (kind, payload) => { trail.length = 0; await run(kind, payload); return [...trail]; };
  env.dispatchV2DynamicPlan = async () => ({});
  assert.deepEqual(await plan('device-overlay', {action: 'place'}), ['commit', 'receipt']);
  assert.deepEqual(await plan('device-overlay', {action: 'read-modes'}), ['receipt']);
  assert.deepEqual(await plan('design-ops', {ops: [{op: 'set'}]}), ['receipt'], 'the batch commits its own steps');
});
