'use strict';
/* Controlled relay plugin for tests/relay_poll_latency.py. Runs a repo's real
 * workspace_transport/changes/control scripts against a real control server.
 * Only the native task body, Figma document and panel timer are synthetic. */
const fs = require('node:fs');
const path = require('node:path');
const readline = require('node:readline');
const vm = require('node:vm');
const panelFetch = require('./panel_fetch.cjs');

const [repo, configJson] = process.argv.slice(2);
const config = JSON.parse(configJson);
const policy = JSON.parse(fs.readFileSync(path.join(repo, 'library/figma-profile/policy.json'), 'utf8'));
const counts = {};
const durations = {};
let inFlightPolls = 0, maxInFlightPolls = 0, viewerPosts = 0, nodeHeight = config.height;
const listeners = [];
const page = {id: config.pageId, selection: [], on(event, fn) {if (event === 'nodechange') listeners.push(fn);}, off() {}};

async function countedFetch(url, init) {
  const route = String(url).split('/control/')[1] || String(url);
  counts[route] = (counts[route] || 0) + 1;
  const started = Date.now();
  if (route === 'poll') maxInFlightPolls = Math.max(maxInFlightPolls, ++inFlightPolls);
  try {return await fetch(url, init);}
  finally {
    if (route === 'poll') inFlightPolls--;
    (durations[route] ||= []).push(Date.now() - started);
  }
}

const env = {
  fetch: countedFetch, setTimeout, clearTimeout, setInterval, clearInterval, console,
  WORKSPACE_PROFILE_POLICY: policy, WORKSPACE_RUNTIME: config.runtime, WORKSPACE_READ_LIMITS: {maxNodes: 20},
  WORKSPACE_CONTROL_CONFIG: {url: config.url, token: config.token},
  figma: {fileKey: config.fileKey, currentPage: page, ui: {postMessage() {}}, on() {}},
  workspaceActive: null, workspaceHomeSession: 'home', workspaceRelayRequestId: 'panel',
  workspaceState: {history: [], locale: 'en'}, workspaceProfile: null, workspaceProfileManager: null,
  workspaceRelayIdentity: () => null, workspaceRelayViewerState: () => {viewerPosts++;},
  workspaceReadNodeField: () => ({unavailable: true}),
  workspaceTasks: new Map([[config.key, {key: config.key, kind: 'discover', revision: config.revision}]]),
};
vm.createContext(panelFetch(env));
for (const name of ['workspace_transport.js', 'workspace_changes.js', 'workspace_control.js']) {
  vm.runInContext(fs.readFileSync(path.join(repo, 'figma-bridge', name), 'utf8'), env, {filename: name});
}
vm.runInContext(`
  var workspaceRelayStatus = 'offline', workspaceRelayLastOkAt = null, workspaceRelayError = null, workspaceRelayLastResult = null;
  function workspaceRelayContext() {
    return {session_id: controlRunSession, file_key: figma.fileKey, page_id: figma.currentPage.id, user_id: null,
      selection: [], selection_total: 0, selection_truncated: false};
  }`, env);
// Same payload for baseline and candidate: the read returns the node's current synthetic height.
env.controlExecute = async (task, cmd, beforeDispatch) => {
  if (beforeDispatch) await beforeDispatch();
  return {schema: 'relay-poll-harness-v1', node: {id: '13:4', height: nodeHeight}};
};

// TanStack refetchInterval is a fixed setInterval; the host ignores a tick while its poll is unanswered.
const panelTimer = setInterval(() => env.workspaceControlTick(), config.panelIntervalMs);
env.workspaceControlTick();

function reply(value) {process.stdout.write(JSON.stringify(value) + '\n');}
readline.createInterface({input: process.stdin}).on('line', line => {
  const command = JSON.parse(line);
  if (command.cmd === 'emit') {
    const at = Date.now();
    nodeHeight = command.height ?? nodeHeight;
    const changes = Array.from({length: command.count || 1}, (_, index) =>
      ({id: '13:' + (4 + (command.offset || 0) + index), type: 'PROPERTY_CHANGE', properties: ['height']}));
    for (const listener of listeners) listener({nodeChanges: changes});
    reply({emitted_at: at, listeners: listeners.length});
  } else if (command.cmd === 'stats') {
    reply({counts, durations, max_in_flight_polls: maxInFlightPolls, viewer_posts: viewerPosts,
      relay_status: vm.runInContext('workspaceRelayStatus', env), session: vm.runInContext('controlRunSession', env)});
  } else if (command.cmd === 'reset') {
    for (const key of Object.keys(counts)) delete counts[key];
    for (const key of Object.keys(durations)) delete durations[key];
    maxInFlightPolls = inFlightPolls; viewerPosts = 0;
    reply({reset: true});
  } else if (command.cmd === 'stop') {
    clearInterval(panelTimer);
    reply({stopped: true});
    process.exit(0);
  }
});
