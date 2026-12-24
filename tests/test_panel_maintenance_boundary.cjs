const assert = require('node:assert/strict');
const test = require('node:test');
const { checkSource, checkPanel } = require('../panel-ui/architecture.cjs');

test('panel build flags transport and native bridge bypasses', () => {
  const violations = [
    ['View.jsx', 'export function View(){ fetch("/path"); return <main/> }', /no network access/],
    ['nested/View.js', 'const send = globalThis["fetch"]; send("/path");', /no network access/],
    ['View.jsx', 'window.parent.postMessage({unsafe: true},"*");', /send callback/],
    ['View.jsx', "import fs from 'node:fs'; console.log(fs);", /source boundary/],
    ['View.jsx', "const dns = require('dns/promises'); export { dns };", /source boundary/],
    ['View.jsx', "const client = require('axios'); export { client };", /source boundary/],
    ['nested/View.js', 'import native from "../../../figma-bridge/workspace_host.js"; console.log(native);', /source boundary/],
  ];
  for (const [file, source, expected] of violations) {
    assert.match(checkSource(file, source).join('\n'), expected);
  }
  assert.deepEqual(checkPanel(), []);
});

test('only the control relay may use fetch, and nothing else of the network', () => {
  const relay = 'export const send = url => fetch(url);';
  assert.deepEqual(checkSource('controlRelay.mjs', relay), []);
  for (const file of ['app.jsx', 'RelayViewer.jsx', 'nested/controlRelay.mjs']) assert.match(checkSource(file, relay).join(), /no network access/);
  assert.match(checkSource('controlRelay.mjs', 'export const socket = new WebSocket("ws://localhost:1");').join(), /no network access/);
});
