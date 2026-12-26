// tools/js_coverage.cjs counts the lines of a file that runs inside Chrome.
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const {pathToFileURL} = require('node:url');

const tool = name => path.join(__dirname, '../tools', name);

test('lines that run in a page count, and the others do not, also after a wait', async t => {
  const {chromiumBinary} = await import(pathToFileURL(tool('chromium_pipe.mjs')));
  let binary;
  try { binary = chromiumBinary(); } catch { return t.skip('Chromium executable unavailable'); }
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-js-coverage-')));
  t.after(() => fs.rmSync(root, {recursive: true, force: true}));
  fs.writeFileSync(path.join(root, 'part.js'), "function look(value) {\n  if (value) {\n    return '한글';\n  }\n  return document.title;\n}\nasync function later(value) {\n  await new Promise(done => setTimeout(done, 50));\n  if (value) {\n    return 'never';\n  }\n  return 'later';\n}\n");
  fs.writeFileSync(path.join(root, 'run.mjs'), `import {readFileSync} from 'node:fs';
import {withChromiumPage} from ${JSON.stringify(pathToFileURL(tool('chromium_pipe.mjs')).href)};
const part = readFileSync(${JSON.stringify(path.join(root, 'part.js'))}, 'utf8');
await withChromiumPage(${JSON.stringify(binary)}, async ({evaluate}) => {
  console.log(await evaluate('document.title = "page"'), await evaluate('(() => {' + part + ';return look(0)})()'), await evaluate('(() => {' + part + ';return later(0)})()'));
});
`);
  const env = {...process.env, NODE_OPTIONS: '', DRAFTMARU_JS_COVERAGE: JSON.stringify({root, out: root, files: ['part.js']})};
  assert.equal(execFileSync(process.execPath, ['--require', tool('js_coverage.cjs'), path.join(root, 'run.mjs')], {env, encoding: 'utf8'}), 'page page later\n');
  assert.deepEqual(JSON.parse(execFileSync(process.execPath, [tool('js_coverage.cjs')], {env, encoding: 'utf8'})), {'part.js': {lines: 9, missing: [3, 10], ran: true}});
});
