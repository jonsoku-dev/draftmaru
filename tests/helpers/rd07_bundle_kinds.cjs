const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const panelFetch = require('./panel_fetch.cjs');

const bundle = fs.readFileSync(process.argv[2], 'utf8');

function task(kind, model, onmessage, key = kind) {
  return {
    key, kind, revision: 'r', fileKey: 'file', pageId: '0:1', sourceSha256: 'abc', model,
    run() {
      const scoped = env.workspaceTaskFigma();
      scoped.ui.onmessage = onmessage;
    },
  };
}

function command(kind, operation) {
  return {
    key: kind, revision: 'r', file_key: 'file', page_id: '0:1', claim_id: '1'.repeat(32),
    deadline: Date.now() / 1000 + 30, operation, session_id: 'sess', id: 'op',
  };
}

const graph = {session: 's'};
const tasks = [
  task('discover', graph, message => {
    env.workspaceTaskFigma().ui.postMessage({session: 's', operation: message.type, readback: {schema: 'figma-flow-graph-native-discovery-v1', file_key: 'file', page_id: '0:1'}});
  }),
  task('sync', graph, message => {
    env.workspaceTaskFigma().ui.postMessage({session: 's', operation: message.type, readback: {schema: 'figma-flow-graph-token-readback-v1', file_key: 'file', page_id: '0:1', status: 'success'}});
  }),
  task('review', {pair: null}, () => {
    env.workspaceTaskFigma().ui.postMessage({type: 'readback', data: {packet_sha256: 'ab', fileKey: 'file', nodes: [{id: '1'}]}});
  }),
  task('native-edit', graph, message => {
    env.workspaceTaskFigma().ui.postMessage({session: 's', operation: message.type, readback: {schema: 'figma-flow-graph-native-discovery-v1', fileKey: 'file', pageId: '0:1', native_edit: {operation: message.type, applied: false}}});
  }),
  task('import', null, message => {
    const ui = env.workspaceTaskFigma().ui;
    if (message.type === 'ready') ui.postMessage({ready: true, session_nonce: message.session_nonce});
    if (message.type === 'export') ui.postMessage({type: 'readback', data: {format: 'figma-flow-readback-v1', pages: [{id: '0:1'}]}});
  }),
  task('discover', graph, message => {
    env.workspaceTaskFigma().ui.postMessage({session: 's', operation: message.type, readback: {schema: 'figma-flow-graph-native-discovery-v1', file_key: 'file', page_id: '0:1', error: 'bad'}});
  }, 'discover-error'),
];

const messages = [];
const env = {
  setTimeout, clearTimeout,
  WORKSPACE_PROFILE_POLICY: JSON.parse(fs.readFileSync(
    require('node:path').join(__dirname, '../../library/figma-profile/policy.json'), 'utf8')),
  FLOW_TASKS: tasks,
  FLOW_LOCALES: ['ko'],
  __html__: '<html></html>',
  figma: {
    fileKey: 'file',
    currentPage: {id: '0:1'},
    showUI() {},
    ui: {postMessage(message) { messages.push(message); }},
  },
};
vm.runInNewContext(bundle + '\nglobalThis.bundleHistory = () => workspaceState.history.slice();', env);

(async () => {
  const operations = {discover: 'read', sync: 'read', review: 'create', 'native-edit': 'read', import: 'read'};
  for (const item of tasks.slice(0, 5)) {
    const value = await env.controlExecute(item, command(item.kind, operations[item.kind]));
    assert.ok(value);
  }
  await assert.rejects(env.controlExecute(tasks[5], command('discover-error', 'read')), /expected native evidence/);
  assert.ok(env.bundleHistory().some(event => event.status === 'failed' && event.taskKey === 'discover-error'));
  env.WORKSPACE_CONTROL_CONFIG = {url: 'http://localhost:9', token: 'private'};
  let step = 0;
  env.fetch = async () => {
    step += 1;
    if (step === 1) return {ok: true, json: async () => ({operation: command('discover', 'read')})};
    return {ok: false, status: 500, json: async () => ({})};
  };
  panelFetch(env);
  env.WORKSPACE_READ_LIMITS = {maxNodes: 20};
  await env.figma.ui.onmessage({type: 'workspace-home-ready', requestId: 'home'});
  await env.workspaceControlTick();
  const viewer = messages.filter(item => item.type === 'workspace-relay-viewer-state');
  assert.equal(viewer.at(-1).lastResult, 'uncertain', 'an undelivered result must stay unconfirmed');
  assert.equal(viewer.some(item => item.lastResult === 'ok'), false);
  console.log('bundle-kinds-ok');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
