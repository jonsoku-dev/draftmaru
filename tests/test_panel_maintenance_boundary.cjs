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
