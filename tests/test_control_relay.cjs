/* The panel sends the control requests of the plugin. Figma's own plugin fetch breaks after about 8,800 replies. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const panelFetch = require('./helpers/panel_fetch.cjs');
const root = path.join(__dirname, '..');
const read = name => fs.readFileSync(path.join(root, name), 'utf8');
const request = {id:7, url:'http://localhost:43180/control/poll', options:{method:'POST', body:'{}'}, timeoutMs:1000, maxBytes:64};
const answer = async (change, fetch) => {
  const {relayControlRequests} = await panelFetch.ready, panel = new EventTarget();
  let close;
  const reply = await new Promise(resolve => {
    close = relayControlRequests(resolve, panel, fetch);
    panel.dispatchEvent(Object.assign(new Event('message'), {data:{pluginMessage:{type:'workspace-control-request', ...request, ...change}}}));
  });
  close();
  return reply;
};

test('the panel returns the status and text of a reply', async () => {
  const seen = [];
  const reply = await answer({}, async (url, init) => {seen.push(url, init.method, init.body); return new Response('{"a":1}', {status:409});});
  assert.deepEqual(reply, {type:'workspace-control-response', id:7, status:409, text:'{"a":1}'});
  assert.deepEqual(seen, ['http://localhost:43180/control/poll', 'POST', '{}']);
});

test('the panel sends nothing to an address that is not the local control server', async () => {
  for (const url of ['https://example.com/control/poll', 'http://localhost.example.com:43180/control/poll', 'http://localhost:43180/other',
    'http://localhost:43180/control/poll?x=1', 'http://user@localhost:43180/control/poll', undefined]) {
    const reply = await answer({url}, () => assert.fail('sent to ' + url));
    assert.equal(reply.status, undefined); assert.match(reply.error, /local control address/);
  }
});

test('no reply, a cut reply, a stalled reply and a reply over the limit are told apart', async () => {
  assert.match((await answer({}, async () => {throw new TypeError('Failed to fetch');})).error, /Failed to fetch/);
  const cut = await answer({}, async () => ({status:200, headers:new Headers(), text:async () => {throw new TypeError('network error');}}));
  assert.equal(cut.status, undefined); assert.match(cut.error, /network error/);
  const stalled = await answer({timeoutMs:20}, (_url, {signal}) => new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason))));
  assert.match(stalled.error, /TimeoutError/);
  const large = await answer({}, async () => ({status:200, headers:new Headers({'Content-Length':'65'}), text:() => assert.fail('read')}));
  assert.deepEqual(large, {type:'workspace-control-response', id:7, status:200, oversize:true});
});

test('the panel repeats a start notice until the plugin asks for something else or the panel closes', async t => {
  const {relayControlRequests} = await panelFetch.ready, panel = new EventTarget(), sent = [];
  t.mock.timers.enable({apis:['setInterval']});
  const close = relayControlRequests(() => {}, panel, async (url, init) => {sent.push([url.split('/').pop(), init.body]); return new Response('{}');});
  const ask = route => panel.dispatchEvent(Object.assign(new Event('message'), {data:{pluginMessage:{type:'workspace-control-request', ...request,
    url:'http://localhost:43180/control/' + route, repeatWhileBusy:route === 'native-started'}}}));
  ask('poll'); t.mock.timers.tick(30_000);
  ask('native-started'); t.mock.timers.tick(30_000);
  assert.deepEqual(sent, [['poll', '{}'], ...Array(4).fill(['native-started', '{}'])]);
  ask('result'); t.mock.timers.tick(30_000);
  assert.equal(sent.length, 6);
  ask('native-started'); close(); t.mock.timers.tick(30_000);
  assert.equal(sent.length, 7);
});

test('the plugin answers each request with its own reply and ignores a late one', async () => {
  const env = {WORKSPACE_PROFILE_POLICY:JSON.parse(read('library/figma-profile/policy.json')),
    WORKSPACE_CONTROL_CONFIG:{url:'http://localhost:43180', token:'t'}, setTimeout, clearTimeout, figma:{ui:{}}};
  const sent = [];
  env.figma.ui.postMessage = message => sent.push(message);
  vm.runInNewContext(read('figma-bridge/workspace_transport.js'), env);
  const first = env.controlRequest('poll', {n:1}), second = env.controlRequest('poll', {n:2});
  env.controlPanelReply({id:sent[1].id, status:200, text:'{"n":2}'});
  env.controlPanelReply({id:sent[0].id, status:200, text:'{"n":1}'});
  assert.deepEqual([(await first).n, (await second).n], [1, 2]);
  env.controlPanelReply({id:sent[0].id, status:200, text:'{}'});
  const lost = env.controlRequest('poll', {});
  env.controlPanelReply({id:sent[2].id, error:'TypeError: Failed to fetch'});
  await assert.rejects(lost, {code:'server-unreachable'});
});
