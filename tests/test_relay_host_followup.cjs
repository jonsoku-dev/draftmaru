#!/usr/bin/env node
// Host relay follow-up oracle: backoff keeps the last viewer state, HTTP rejections and
// context mismatches get their own reason codes, and asset item failures surface in lastResult.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const relayHost = require('./helpers/relay_host_env.cjs');
const panelFetch = require('./helpers/panel_fetch.cjs');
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

const schema = 'draftmaru-asset-readback-v1', digest = 'a'.repeat(64);
const assetItems = [{node_id:'1:1', filename:'ridge.svg', format:'SVG'}, {node_id:'1:2', filename:'inlet.svg', format:'SVG'}];

// server(route, body, env) returns {status, body} or throws to simulate a network failure.
function relay(server, sessionId) {
  let clock = 1_800_000_000_000;
  const RealDate = Date;
  class ClockDate extends RealDate {
    constructor(...args) { super(...(args.length ? args : [clock])); }
    static now() { return clock; }
  }
  const events = [], calls = [];
  const env = {
    Date:ClockDate, setTimeout:(run, ms) => setTimeout(run, ms === 5000 ? 0 : ms), clearTimeout, Promise, JSON,
    figma:{fileKey:'file-1', pluginId:'554433', currentPage:{id:'0:1', name:'Page', selection:[]}, root:{name:'Doc'},
      currentUser:{id:'user-1', sessionId}, ui:{postMessage(message) { events.push(JSON.parse(JSON.stringify(message))); }}},
    workspaceActive:null, workspaceHomeSession:'home', workspaceRelayRequestId:'req-1',
    workspaceRelayStatus:'offline', workspaceRelayError:null, workspaceRelayLastResult:null, workspaceRelayLastOkAt:null,
    workspaceProfile:{declared:{plan:'unknown', seat:'unknown'}, needsSetup:false, storage:'local', capabilities:{}},
    WORKSPACE_PROFILE_POLICY:policy, WORKSPACE_CONTROL_CONFIG:{url:'http://localhost:43180', token:'tok'},
    workspaceState:{locale:'ko', history:[]},
    workspaceRelaySelection:() => [], workspaceRelaySelectionTotal:() => 0, workspaceRelayIdentity:() => 'user-1',
    workspaceRelayProfile:() => null,
    workspaceRelayContext:() => ({session_id:env.controlRunSession, file_key:env.figma.fileKey, page_id:env.figma.currentPage.id,
      user_id:'user-1', selection:[], selection_total:0, selection_truncated:false, profile:null}),
    workspaceRecord() {},
    workspaceTasks:new Map(),
    async fetch(url, init) {
      const route = url.slice('http://localhost:43180/control/'.length);
      const body = JSON.parse(init.body);
      calls.push({route, body});
      const reply = await server(route, body, env);
      return {ok:reply.status >= 200 && reply.status < 300, status:reply.status,
        headers:{get:() => null}, json:async () => reply.body};
    },
  };
  vm.runInNewContext(control + '\n' + transport + '\n' + hostViewer, panelFetch(relayHost(env)));
  env.controlRunSession = vm.runInContext('controlRunSession', env);
  const tick = async (advance = 1000) => { clock += advance; const before = events.length; await env.workspaceControlTick(); return events.slice(before); };
  return {env, events, calls, tick};
}

const live = body => ({status:200, body:{relay:{context:{session_id:body.session_id, file_key:'file-1', page_id:'0:1', user_id:'user-1'}}, operation:null}});
const command = (body, extra) => ({session_id:body.session_id, id:'op-1', claim_id:'1'.repeat(32), key:'asset', revision:'r',
  file_key:'file-1', page_id:'0:1', deadline:Math.floor(Date.now() / 1000) + 3600 * 24 * 365 * 10, operation:'read', ...extra});
const networkDown = () => { throw new TypeError('Failed to fetch'); };

async function backoffKeepsUncertainResult() {
  let resultPosts = 0, pollsAfterLoss = 0, lost = false;
  const r = relay((route, body) => {
    if (route === 'result') { resultPosts++; lost = true; networkDown(); }
    if (lost) { pollsAfterLoss++; return live(body); }
    return {status:200, body:{...live(body).body, operation:command(body, {key:'missing'})}};
  });
  const failed = await r.tick();
  assert.equal(failed.at(-1)?.status, 'uncertain', 'a lost result receipt must leave the viewer uncertain');
  assert.equal(failed.at(-1).lastResult, 'uncertain', 'a lost result receipt must mark the last result uncertain');
  for (const step of [1000, 1000, 1000, 1000, 1000, 1000, 1000]) {
    const posted = await r.tick(step);
    assert.ok(posted.length > 0, 'backoff tick must repost the last relay state so the viewer keeps its context');
    const state = posted.at(-1);
    assert.equal(state.status, 'uncertain', 'backoff tick must keep the uncertain status');
    assert.equal(state.lastResult, 'uncertain', 'backoff tick must keep the uncertain result');
    assert.equal(state.file.key, 'file-1', 'backoff tick must keep the file context');
    assert.equal(state.diagnostics.reason, 'server-unreachable', 'backoff tick must keep the diagnostic reason');
    assert.equal(state.diagnostics.port, '43180', 'backoff tick must keep the control port');
  }
  assert.equal(pollsAfterLoss, 0, 'backoff tick must not contact the relay before the retry time');
  const recovered = (await r.tick(2000)).at(-1);
  assert.equal(recovered.status, 'live', 'the first poll after backoff must report the live connection');
  assert.equal(recovered.diagnostics.reason, null, 'a live poll must clear the transport reason');
  assert.equal(recovered.lastResult, 'uncertain', 'reconnecting must not claim the lost result was confirmed');
  assert.equal(resultPosts, 3, 'the same result is sent again twice, and never after the plugin gave up');
}

async function aLostResultIsSentAgain() {
  const posts = [];
  let done = false;
  const r = relay((route, body) => {
    if (route === 'result') { posts.push(JSON.stringify(body)); if (posts.length === 1) networkDown(); done = true; return {status:200, body:{accepted:true}}; }
    return done ? live(body) : {status:200, body:{...live(body).body, operation:command(body, {key:'missing'})}};
  });
  assert.equal((await r.tick()).at(-1).lastResult, 'error', 'the answer of the task arrived, so the result is known');
  assert.equal(posts.length, 2);
  assert.equal(posts[0], posts[1], 'the server accepts only the same bytes again');
}

async function theSessionNamesItsFigmaTab() {
  assert.doesNotMatch(relay(live).env.controlRunSession, /-tab/);
  assert.match(relay(live, 7).env.controlRunSession, /^[\w-]+-tab7$/);
}

async function httpRejectionsAreNotUnreachable() {
  for (const [status, reason, error] of [[403, 'control-auth-rejected', 'Local relay rejected authentication'],
    [409, 'control-request-rejected', 'Local relay rejected the request']]) {
    const r = relay(() => ({status, body:{error:'rejected'}}));
    const state = (await r.tick()).at(-1);
    assert.equal(state.status, 'offline', `HTTP ${status} without a command must be offline`);
    assert.equal(state.diagnostics.reason, reason, `HTTP ${status} must map to ${reason}, not server-unreachable`);
    assert.equal(state.error, error, `HTTP ${status} must use its safe English fallback`);
  }
  const down = relay(networkDown);
  assert.equal((await down.tick()).at(-1).diagnostics.reason, 'server-unreachable', 'a network failure stays server-unreachable');
}

async function pluginFaultsDoNotBlameTheServer() {
  const r = relay(() => ({status:200, body:null}));
  const state = (await r.tick()).at(-1);
  assert.equal(state.status, 'offline');
  assert.equal(state.diagnostics.reason, 'plugin-error', 'a fault after the reply arrived is not a stopped server');
  assert.match(state.error, /^Draftmaru plugin error: \S/, 'the connection details keep the cause');
}

async function mismatchedContextClearsStaleReason() {
  let rejected = true;
  const r = relay(body => rejected ? {status:403, body:{}} :
    {status:200, body:{relay:{context:{session_id:'other-session', file_key:'file-1', page_id:'0:1', user_id:'user-1'}}, operation:null}});
  await r.tick();
  rejected = false;
  const state = (await r.tick(9000)).at(-1);
  assert.equal(state.status, 'uncertain', 'a mismatched relay context must be uncertain');
  assert.equal(state.diagnostics.reason, 'context-mismatch', 'a mismatched relay context must replace the stale transport reason');
}

async function assetItemFailuresSurfaceInLastResult() {
  for (const [statuses, lastResult, error] of [[['ok', 'ok'], 'ok', null], [['ok', 'error'], 'partial', 'Asset items failed: 1 of 2'],
    [['error', 'error'], 'error', 'Asset items failed: 2 of 2']]) {
    let receipt = null;
    const r = relay((route, body) => {
      if (route === 'result') { receipt = body; return {status:200, body:{}}; }
      return {status:200, body:{...live(body).body, operation:receipt ? null : command(body)}};
    });
    const task = {key:'asset', revision:'r', kind:'native-edit', fileKey:'file-1', pageId:'0:1',
      model:{session:'s', asset_receipt:{schema, mode:'export', plan_sha256:digest, items:assetItems}}};
    r.env.workspaceTasks.set('asset', task);
    r.env.workspaceOpen = async () => {
      const active = {};
      active.handler = message => active.onOutput({session:message.session, operation:message.type, readback:{
        schema, fileKey:'file-1', pageId:'0:1', mode:'export', plan_sha256:digest,
        items:assetItems.map((item, i) => ({...item, status:statuses[i], ...(statuses[i] === 'error' ? {stage:'target', reason:'Node unavailable'} : {})})),
        native_edit:{operation:message.type, applied:false, plan_sha256:digest}}});
      r.env.workspaceActive = active;
      return active;
    };
    const state = (await r.tick()).at(-1);
    assert.equal(receipt?.status, 'ok', 'asset item failures must keep the transport receipt ok');
    assert.equal(JSON.parse(receipt.readback_json).items.length, 2, 'the receipt must carry every asset item');
    assert.equal(state.lastResult, lastResult, `asset items ${statuses.join('/')} must report lastResult ${lastResult}`);
    assert.equal(state.error, error, `asset items ${statuses.join('/')} must report a safe item count`);
    assert.equal(typeof state.lastOkAt, 'string', 'a delivered receipt must keep its delivery timestamp');
  }
}

(async () => {
  await backoffKeepsUncertainResult();
  await aLostResultIsSentAgain();
  await theSessionNamesItsFigmaTab();
  await httpRejectionsAreNotUnreachable();
  await pluginFaultsDoNotBlameTheServer();
  await mismatchedContextClearsStaleReason();
  await assetItemFailuresSurfaceInLastResult();
  console.log('relay host follow-up oracle passed');
})().catch(error => { console.error(error); process.exit(1); });
