#!/usr/bin/env node
// Host relay quiet oracle: a poll or native run without a reply posts nothing, so the viewer's own
// 5 s wait marks its last snapshot stale; backoff still reposts its diagnostic; size refusals never blame the server;
// a result's detail outlives later polls and connection faults, which stay in their own field.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname, '..');
const read = rel => fs.readFileSync(path.join(root, rel), 'utf8');
const control = read('figma-bridge/workspace_control.js');
const transport = read('figma-bridge/workspace_transport.js');
const host = read('figma-bridge/workspace_host.js');
const policy = JSON.parse(read('library/figma-profile/policy.json'));
const hostFunction = name => {
  const match = host.match(new RegExp(`function ${name}\\([^)]*\\) \\{[\\s\\S]*?\\n\\}`));
  assert.ok(match, `workspace_host.js must define ${name}`);
  return match[0];
};
const hostViewer = hostFunction('workspaceRelayDiagnostics') + '\n' + hostFunction('workspaceRelayViewerState');
const SIZE_ERROR = 'Local relay message exceeded its size limit';

// server(route, body) returns {status, body, headers?} or a promise that never settles to simulate a hang.
function relay(server, policyOverride = policy) {
  let clock = 1_800_000_000_000;
  const RealDate = Date;
  class ClockDate extends RealDate {
    constructor(...args) { super(...(args.length ? args : [clock])); }
    static now() { return clock; }
  }
  const events = [], calls = [];
  const env = {
    Date:ClockDate, setTimeout:() => 0, clearTimeout() {}, Promise, JSON,
    figma:{fileKey:'file-1', pluginId:'554433', currentPage:{id:'0:1', name:'Page', selection:[]}, root:{name:'Doc'},
      currentUser:{id:'user-1'}, ui:{postMessage(message) { events.push(JSON.parse(JSON.stringify(message))); }}},
    workspaceActive:null, workspaceHomeSession:'home', workspaceRelayViewer:true, workspaceRelayRequestId:'req-1',
    workspaceRelayStatus:'offline', workspaceRelayError:null, workspaceRelayLastResult:null, workspaceRelayLastOkAt:null,
    workspaceProfile:{declared:{plan:'unknown', seat:'unknown'}, needsSetup:false, storage:'local', capabilities:{}},
    WORKSPACE_PROFILE_POLICY:policyOverride, WORKSPACE_CONTROL_CONFIG:{url:'http://localhost:43180', token:'tok'},
    workspaceState:{locale:'ko', history:[]}, workspaceServerHistory:[], workspaceJournalUnavailable:false, workspaceInputFreshness:[],
    workspaceRelaySelection:() => [], workspaceRelaySelectionTotal:() => 0, workspaceRelayIdentity:() => 'user-1',
    workspaceRelayProfile:() => null,
    workspaceRelayContext:() => ({session_id:env.controlRunSession, file_key:'file-1', page_id:'0:1',
      user_id:'user-1', selection:[], selection_total:0, selection_truncated:false, profile:null}),
    workspaceRecord() {},
    workspaceTasks:new Map(),
    async fetch(url, init) {
      const route = url.slice('http://localhost:43180/control/'.length);
      const body = JSON.parse(init.body);
      calls.push(route);
      const reply = await server(route, body);
      return {ok:reply.status >= 200 && reply.status < 300, status:reply.status,
        headers:{get:name => (reply.headers || {})[name] ?? null}, json:async () => reply.body};
    },
  };
  vm.runInNewContext(control + '\n' + transport + '\n' + hostViewer, env);
  env.controlRunSession = vm.runInContext('controlRunSession', env);
  // A tick that hangs is abandoned after the microtask queue drains; a settling tick is awaited.
  const tick = async (advance = 1000) => {
    clock += advance; const before = events.length;
    await Promise.race([env.workspaceControlTick(), (async () => { for (let i = 0; i < 500; i++) await null; })()]);
    return events.slice(before);
  };
  return {env, events, calls, tick};
}

const live = body => ({status:200, body:{relay:{context:{session_id:body.session_id, file_key:'file-1', page_id:'0:1', user_id:'user-1'}}, operation:null}});
const never = () => new Promise(() => {});

async function hungPollPostsNothing() {
  let hang = false;
  const r = relay((route, body) => route === 'poll' && hang ? never() : live(body));
  assert.equal((await r.tick()).at(-1)?.status, 'live', 'the first poll must be live');
  hang = true;
  await r.tick();
  const polls = r.calls.length;
  for (let second = 0; second < 12; second++) {
    const posted = await r.tick();
    assert.deepEqual(posted.map(event => event.status), [], 'a tick during an unanswered poll must not repost live');
  }
  assert.equal(r.calls.length, polls, 'an unanswered poll must not start another poll');
}

async function hungNativePostsNothing() {
  const command = body => ({session_id:body.session_id, id:'op-1', claim_id:'1'.repeat(32), key:'asset', revision:'r',
    file_key:'file-1', page_id:'0:1', deadline:Math.floor(Date.now() / 1000) + 3600 * 24 * 365 * 10, operation:'read'});
  let sent = false;
  const r = relay((route, body) => {
    if (route === 'poll' && !sent) { sent = true; return {status:200, body:{...live(body).body, operation:command(body)}}; }
    return live(body);
  });
  r.env.workspaceTasks.set('asset', {key:'asset', revision:'r', kind:'native-edit', fileKey:'file-1', pageId:'0:1'});
  r.env.workspaceOpen = async () => { const active = {inFlight:0,
    html:'<script type="application/json" id="flow-model">{"session":"s","asset_receipt":{"schema":"x","mode":"export","plan_sha256":"p","items":[]}}</script>',
    handler:never}; r.env.workspaceActive = active; return active; };
  assert.equal((await r.tick()).at(-1)?.status, 'busy', 'a claimed command must post busy once');
  for (let second = 0; second < 12; second++) {
    const posted = await r.tick();
    assert.deepEqual(posted.map(event => event.status), [], 'a tick during an unanswered native run must not repost busy');
  }
}

async function backoffKeepsDiagnostic() {
  let down = true;
  const r = relay((route, body) => { if (down) throw new TypeError('Failed to fetch'); return live(body); });
  const failed = (await r.tick()).at(-1);
  assert.equal(failed.status, 'offline');
  for (let second = 0; second < 7; second++) {
    const state = (await r.tick()).at(-1);
    assert.equal(state?.status, 'offline', 'backoff must repost the offline status, never live');
    assert.equal(state.diagnostics.reason, 'server-unreachable', 'backoff must keep the diagnostic reason');
  }
  assert.equal(r.calls.length, 1, 'backoff must not contact the relay');
  down = false;
  assert.equal((await r.tick(2000)).at(-1).status, 'live', 'the first poll after backoff reports live');
}

async function sizeRefusalNamesTheLimit() {
  const small = JSON.parse(JSON.stringify(policy));
  small.controlTransport.normal.bodyBytes = 16;
  const outbound = relay(live, small);
  const before = (await outbound.tick()).at(-1);
  assert.equal(outbound.calls.length, 0, 'an oversized poll must never be sent');
  const big = relay(body => ({...live(body), headers:{'Content-Length':String(policy.controlTransport.replyBytes + 1)}}));
  const after = (await big.tick()).at(-1);
  assert.equal(big.calls.length, 1, 'an oversized reply is refused after the fetch');
  for (const [label, state] of [['outbound', before], ['reply', after]]) {
    assert.equal(state.status, 'offline', `${label} size refusal without a command is offline`);
    assert.equal(state.diagnostics.reason, 'control-request-rejected', `${label} size refusal keeps the request reason`);
    assert.equal(state.error, SIZE_ERROR, `${label} size refusal must name the size limit, not a server rejection`);
  }
}

async function resultDetailOutlivesPollsAndFaults() {
  const schema = 'figma-flow-asset-readback-v1', digest = 'a'.repeat(64);
  const items = [{node_id:'1:1', filename:'a.svg', format:'SVG'}, {node_id:'1:2', filename:'b.svg', format:'SVG'}];
  let receipt = null, down = false;
  const r = relay((route, body) => {
    if (down) throw new TypeError('Failed to fetch');
    if (route === 'result') { receipt = body; return {status:200, body:{}}; }
    return {status:200, body:{...live(body).body, operation:receipt ? null : {session_id:body.session_id, id:'op', claim_id:'1'.repeat(32),
      key:'asset', revision:'r', file_key:'file-1', page_id:'0:1', deadline:Math.floor(Date.now() / 1000) + 3600 * 24 * 365 * 10, operation:'read'}}};
  });
  r.env.workspaceTasks.set('asset', {key:'asset', revision:'r', kind:'native-edit', fileKey:'file-1', pageId:'0:1'});
  r.env.workspaceOpen = async () => {
    const model = {session:'s', asset_receipt:{schema, mode:'export', plan_sha256:digest, items}};
    const active = {inFlight:0, html:`<script type="application/json" id="flow-model">${JSON.stringify(model)}</script>`};
    active.handler = m => active.onOutput({session:m.session, operation:m.type, readback:{schema, fileKey:'file-1', pageId:'0:1', mode:'export',
      plan_sha256:digest, items:items.map((item, i) => ({...item, status:i ? 'error' : 'ok', ...(i ? {stage:'export', reason:'x'} : {})})),
      native_edit:{operation:m.type, applied:false, plan_sha256:digest}}});
    r.env.workspaceActive = active; return active;
  };
  const detail = {failed:1, total:2};
  const result = (await r.tick()).at(-1);
  assert.equal(result.lastResult, 'partial');
  assert.deepEqual(result.resultDetail, detail, 'a partial asset result must carry its failed and total item counts');
  const polled = (await r.tick()).at(-1);
  assert.equal(polled.status, 'live');
  assert.equal(polled.lastResult, 'partial', 'a later poll must keep the partial result');
  assert.deepEqual(polled.resultDetail, detail, 'a later poll must keep the item counts');
  assert.equal(polled.error, null, 'a live poll has no connection fault');
  down = true;
  const fault = (await r.tick()).at(-1);
  assert.equal(fault.status, 'offline');
  assert.equal(fault.error, 'Local relay is unavailable', 'the connection fault stays in its own field');
  assert.equal(fault.lastResult, 'partial', 'a connection fault must not rewrite the last result');
  assert.deepEqual(fault.resultDetail, detail, 'a connection fault must not replace the item counts');
}

(async () => {
  let failed = 0;
  for (const check of [hungPollPostsNothing, hungNativePostsNothing, backoffKeepsDiagnostic, sizeRefusalNamesTheLimit,
    resultDetailOutlivesPollsAndFaults]) {
    try { await check(); console.log('ok', check.name); } catch (error) { failed++; console.error('FAIL', check.name, '-', error.message); }
  }
  if (failed) process.exit(1);
  console.log('relay host quiet oracle passed');
})();
