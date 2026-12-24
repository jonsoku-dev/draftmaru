const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { pathToFileURL } = require('node:url');

const root = path.resolve(__dirname, '..');
const fromRoot = (...parts) => path.join(root, ...parts);
const json = (name) => JSON.parse(fs.readFileSync(fromRoot(name), 'utf8'));

test('registered routes resolve to concrete panel views with one registered home', async () => {
  const { panelViewRegistryModule } = await import(pathToFileURL(fromRoot('panel-ui/view-registry.mjs')));
  const graph = json('library/panel-design/views.json');
  const generated = await panelViewRegistryModule({ root });
  const screens = graph.nodes.filter((node) => node.type === 'screen');

  assert.equal(screens.filter((node) => node.role === 'registered-home' && node.lifecycle === 'active').length, 1);
  assert.deepEqual(screens.map(({ id }) => id).sort(), ['relay', 'review']);
  for (const screen of screens) {
    const edge = graph.edges.find((item) => item.from === screen.id && item.type === 'implemented by');
    const implementation = graph.nodes.find((item) => item.id === edge?.to && item.type === 'code');
    assert.ok(implementation, `${screen.id} has a code implementation`);
    assert.ok(fs.existsSync(fromRoot('panel-ui/src', implementation.source.split('/').at(-1))), `${screen.id} source exists`);
    assert.match(generated, new RegExp(`${JSON.stringify(screen.id)}: PanelView\\d+`));
  }
});

test('panel design tokens project to the shipped CSS and all authored styles use known palette variables', () => {
  const result = spawnSync(process.execPath, [fromRoot('panel-ui/build-tokens.mjs'), '--check'], {
    cwd: root, encoding: 'utf8', timeout: 20000,
  });
  assert.equal(result.status, 0, result.stdout + result.stderr);

  const graph = json('library/panel-design/tokens.json');
  const css = fs.readFileSync(fromRoot('panel-ui/src/styles/tokens.css'), 'utf8');
  const declared = new Set(graph.tokens.map(({ id }) => `--${id}`));
  for (const { id } of graph.tokens) declared.add(`--${id}-dark`);
  for (const runtimeToken of ['--token-color', '--token-font-size', '--token-space']) declared.add(runtimeToken);
  const styles = fs.readdirSync(fromRoot('panel-ui/src/styles')).filter((name) => name.endsWith('.css'));
  for (const name of styles) {
    const source = fs.readFileSync(fromRoot('panel-ui/src/styles', name), 'utf8');
    for (const [, variable] of source.matchAll(/var\(\s*(--[a-z0-9-]+)/gi)) {
      assert.ok(declared.has(variable), `${name} references declared token ${variable}`);
    }
    if (name !== 'tokens.css') assert.doesNotMatch(source, /#[0-9a-f]{3,8}\b/i, `${name} keeps palette values in the graph`);
  }
  for (const token of graph.tokens) {
    assert.ok(css.includes(`--${token.id}: ${token.light};`));
    assert.ok(css.includes(`--${token.id}-dark: ${token.dark};`));
  }
  const relay = fs.readFileSync(fromRoot('panel-ui/src/styles/relay.css'), 'utf8');
  assert.equal(relay.split('__PANEL_TOKEN_relay-mobile-breakpoint__').length - 1, 1);
});

test('relay snapshot accepts only request and session bound host state', async () => {
  const source = fs.readFileSync(fromRoot('panel-ui/src/useRelaySnapshot.js'), 'utf8')
    .replace(/^import .*;\s*$/gm, '')
    .replace('export function useRelaySnapshot', 'function useRelaySnapshot');
  let receive;
  let queryClient;
  let queryOptions;
  const states = [];
  const sent = [];
  const signal = { addEventListener() {}, removeEventListener() {} };
  const maxNodes = json('library/figma-profile/read-limits.json').maxNodes;
  const window = {
    FlowUI: { locale: 'en', automaticLocale: 'ja', locales: ['en', 'ja'], setLocale(code) { this.locale = code; } },
    addEventListener(name, handler) { if (name === 'message') receive = handler; },
    removeEventListener() {},
  };
  class QueryClient {
    constructor() { queryClient = this; this.data = new Map(); }
    setQueryData(key, value) { this.data.set(JSON.stringify(key), value); }
    getQueryData(key) { return this.data.get(JSON.stringify(key)); }
  }
  const useState = (initializer) => {
    const value = typeof initializer === 'function' ? initializer() : initializer;
    states.push(value);
    return [value, () => {}];
  };
  const useEffect = (effect) => effect();
  const useQuery = (options) => { queryOptions = options; return { data: undefined }; };
  const relays = [];
  const useRelaySnapshot = new Function('useEffect', 'useState', 'QueryClient', 'useQuery', 'navigator', 'window', 'setTimeout', 'clearTimeout', '__FLOW_MAX_NODES__', 'relayControlRequests',
    `${source}\nreturn useRelaySnapshot;`)(useEffect, useState, QueryClient, useQuery,
      { languages: ['ja-JP'] }, window, () => 1, () => {}, maxNodes, (sendReply) => { relays.push(sendReply); return () => {}; });
  const send = (message) => sent.push(message);
  useRelaySnapshot(send);
  assert.deepEqual(relays, [send], 'the panel answers the control requests of the plugin');
  const firstPoll = queryOptions.queryFn({ signal });
  const request = sent[0];
  assert.equal(request.type, 'workspace-home-ready');
  assert.equal(request.locale, 'ja');
  assert.equal(typeof request.requestId, 'string');

  const base = {
    type: 'workspace-relay-viewer-state', requestId: request.requestId, workspaceSession: 'session-a', status: 'live',
    file: { key: 'file-a' }, page: { id: '0:1' }, selection: Array.from({ length: 25 }, (_, i) => ({
      id: `node-${i}`, type: 'FRAME', name: `Frame ${i}`,
    })), selectionTotal: 25, selectionTruncated: true, locale: 'ja',
  };
  const event = (pluginMessage) => receive({ data: { pluginMessage } });
  event({ ...base, requestId: 'another-request' });
  event({ ...base, status: 'invented' });
  event({ ...base, workspaceSession: '../bad' });
  assert.equal(queryClient.data.size, 0);

  event(base);
  const snapshot = queryClient.getQueryData(states[1].key);
  assert.equal(snapshot.status, 'live');
  assert.equal(snapshot.selection.length, maxNodes);
  assert.equal(snapshot.selectionTotal, 25);
  assert.equal(snapshot.selectionTruncated, true);
  assert.equal(window.FlowUI.locale, 'ja');
  assert.equal(typeof queryOptions.queryFn, 'function');
  await firstPoll;

  const secondPoll = queryOptions.queryFn({ signal });
  assert.deepEqual(sent[1], { type: 'workspace-control-tick', workspaceSession: 'session-a', fileKey: 'file-a' });
  event({ ...base, workspaceSession: 'session-b', status: 'offline' });
  assert.equal(queryClient.getQueryData(states[1].key).status, 'live');
  event({ ...base, status: 'busy' });
  assert.equal(queryClient.getQueryData(states[1].key).status, 'busy');
  await secondPoll;
  assert.equal(sent.length, 2);
});

test('the workspace report derives dependency, asset, activity and next-task facts from stored rows', async () => {
  const load = async (name) => import(pathToFileURL(fromRoot(`panel-ui/src/${name}`)));
  const [{ dependencyFreshness, dependencyView }, { assetInventory }, { workspaceActivity }, { selectRecommendation }] = await Promise.all([
    load('dependencyView.mjs'), load('assetInventory.mjs'), load('WorkspaceActivity.mjs'), load('workspaceRecommendation.mjs'),
  ]);
  const tasks = [
    { key: 'foundation', title: 'Foundation', revision: 'r2' },
    { key: 'screen', title: 'Screen', revision: 'r3', depends_on: [{ relation: 'uses-output', artifact: 'code.js', task_key: 'foundation', revision: 'r1', artifact_sha256: 'a'.repeat(64) }] },
  ];
  const workspaceCopy = json('figma-bridge/locales/workspace.json');
  const localize = (locale) => (key, params = {}) =>
    workspaceCopy[`workspace.${key}`][locale].replace(/\{(\w+)\}/g, (_, name) => params[name] ?? `{${name}}`);
  assert.equal(dependencyView(tasks, 'screen', localize('ko')).predecessors[0].pinned_revision, 'r1');
  assert.deepEqual(dependencyFreshness(tasks).labels.map(({ state }) => state), ['stale']);
  assert.equal(dependencyFreshness([{ key: 'screen', revision: 'r3', depends_on: tasks[1].depends_on }], [{ key: 'foundation', revision: 'r1' }]).labels[0].state, 'retired');
  assert.match(dependencyView(tasks, 'screen', localize('en')).text[0], /^Predecessor Foundation \(foundation\) · Current r2 · Pinned r1/);
  assert.match(dependencyView(tasks, 'screen', localize('ja')).text[0], /^先行 Foundation \(foundation\) · 現在 r2 · 固定 r1/);
  assert.equal(dependencyView([{ key: 'alone' }], 'alone', localize('en')).text[0], 'No linked predecessors or successors');
  const inventory = assetInventory([
    { ref: 'hero.png', kind: 'image', status: 'ready', digest: 'd1' },
    { ref: 'font.woff', kind: 'font', status: '404' },
  ]);
  assert.equal(inventory.ready, false);
  assert.equal(inventory.problems, 1);
  assert.equal(inventory.rows[0].status, '404');

  const task = { key: 'screen', kind: 'native-edit', revision: 'r3', fileKey: 'file-a', pageId: '0:1' };
  const activity = workspaceActivity([{ key: 'screen', revision: 'r3' }], [
    { taskKey: 'screen', revision: 'r3', executionId: 'exec-a', status: 'running', operation: 'apply' },
  ]);
  assert.equal(activity.counts.running, 1);
  assert.equal(activity.flows[0].executionId, 'exec-a');
  assert.equal(selectRecommendation({ fileKey: 'file-a', tasks: [] }, [task]).task, task);
});
