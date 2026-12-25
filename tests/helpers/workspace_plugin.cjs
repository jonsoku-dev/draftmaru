'use strict';
/* The published plugin of a workspace in the fake Figma. It polls the real control server until its input ends.
 * Start: node workspace_plugin.cjs MANIFEST FILE_KEY. The line "reopen" closes the plugin and opens its newest generation on the
 * same document, "lose" drops every result on its way to the server until then, and "layers" prints the top layers of the page. */
const fs = require('node:fs');
const path = require('node:path');
const readline = require('node:readline');
const vm = require('node:vm');
const {createFakeFigma} = require('./fake_design_figma.cjs');
const panelFetch = require('./panel_fetch.cjs');

const [manifestPath, fileKey] = process.argv.slice(2);
const {figma, page} = createFakeFigma({webImport: true});
let timer = null, lost = false, closing = new AbortController();

async function send(signal, url, init) {
  if (lost && String(url).endsWith('/control/result')) throw Error('the connection broke');
  return fetch(url, {...init, signal});
}

function open() {
  clearInterval(timer);
  closing.abort(); // A closed window ends its connections.
  closing = new AbortController();
  lost = false;
  const {signal} = closing;
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8')), store = new Map();
  const ui = {postMessage() {}, onmessage: null, on() {}, off() {}, show() {}, hide() {}, resize() {}, close() {}};
  const host = {fileKey, editorType: 'figma', mode: 'default', apiVersion: '1.0.0', command: '', getImageByHash: hash => ({hash, getBytesAsync: async () => new Uint8Array(1), getSizeAsync: async () => ({width: 1, height: 1})}), ui, showUI() {}, notify() {}, closePlugin() {}, on() {}, off() {}, currentUser: {id: 'user-1', name: 'Test'},
    clientStorage: {getAsync: async key => store.get(key), setAsync: async (key, value) => { store.set(key, value); }, deleteAsync: async key => { store.delete(key); }, keysAsync: async () => [...store.keys()]}};
  const seen = new Proxy(figma, {get: (target, key) => key in host ? host[key] : target[key], has: (target, key) => key in host || key in target,
    set: (target, key, value) => { target[key] = value; return true; }});
  const env = {fetch: (url, init) => send(signal, url, init), figma: seen, setTimeout, clearTimeout, setInterval, clearInterval, console, __html__: ''};
  vm.createContext(panelFetch(env));
  vm.runInContext(fs.readFileSync(path.join(path.dirname(manifestPath), manifest.main), 'utf8'), env, {filename: 'code.js'});
  const session = vm.runInContext('workspaceHomeSession', env), tell = message => ui.onmessage({...message, workspaceSession: session});
  panelFetch.ready.then(() => {
    tell({type: 'workspace-home-ready', requestId: 'panel', locale: 'en'});
    timer = setInterval(() => tell({type: 'workspace-control-tick', fileKey}), 100);
    console.log(JSON.stringify({open: page.id}));
  });
}

readline.createInterface({input: process.stdin}).on('line', line => {
  if (line === 'reopen') open();
  if (line === 'lose') { lost = true; console.log('{}'); }
  if (line === 'layers') console.log(JSON.stringify(page.children.map(node => ({id: node.id, type: node.type, x: node.x, width: node.width, height: node.height,
    texts: node.type === 'FRAME' ? node.findAll(item => item.type === 'TEXT').map(item => item.characters) : [],
    images: node.type === 'FRAME' ? node.findAll(item => Array.isArray(item.fills) && item.fills.some(fill => fill.type === 'IMAGE')).length : 0}))));
}).on('close', () => process.exit(0));
open();
