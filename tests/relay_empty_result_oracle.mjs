// Viewer oracle for the always-mounted result line, run on the shipped panel bundle in headless Chromium:
// once a later success clears it, the region reserves no box even while it still matches the [data-result] notice style.
// Hosted macOS Chrome measured that state at the 7+7 px notice inset. Exits 77 without Chromium.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createServer } from 'node:http';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const { chromiumBinary, until, withChromiumPage } = await import(pathToFileURL(path.join(root, 'tools/chromium_pipe.mjs')));
let binary;
try { binary = chromiumBinary(); }
catch { console.log('SKIP: Chromium executable unavailable'); process.exit(77); }

const rendered = spawnSync(process.env.PYTHON || 'python3', ['-B', '-c',
  'import sys;sys.path.insert(0,"tools");from plugin_panel import render_app;sys.stdout.write(render_app("relay"))'],
{ cwd: root, encoding: 'utf8', timeout: 30000, maxBuffer: 64 << 20 });
assert.equal(rendered.status, 0, 'panel render failed: ' + rendered.stderr);
const server = createServer((request, response) => {
  response.writeHead(200, { 'Content-Type': 'text/html;charset=utf-8' });
  response.end(request.url === '/relay' ? rendered.stdout : '<!doctype html><iframe src="/relay" width="400" height="300"></iframe>');
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
try {
  await withChromiumPage(binary, async ({ command, evaluate: host }) => {
    await command('Page.enable');
    await command('Page.addScriptToEvaluateOnNewDocument', { source: `window.addEventListener('message', event => {
      if (event.data?.pluginMessage?.type === 'workspace-home-ready') window.readyId = event.data.pluginMessage.requestId;
    });` });
    await command('Page.navigate', { url: 'http://127.0.0.1:' + server.address().port });
    const evaluate = expression => host(`frames[0].eval(${JSON.stringify(expression)})`);
    const requestId = await until(() => host('window.readyId'), Date.now() + 10000, 'relay iframe did not request host state');
    const post = extra => evaluate("window.dispatchEvent(new MessageEvent('message', {data:{pluginMessage:" + JSON.stringify({
      type: 'workspace-relay-viewer-state', requestId, workspaceSession: 'oracle-session', status: 'live', locale: 'en',
      file: { key: 'oracle-file', name: 'Design source' }, page: { id: '2:3', name: 'Booking' }, selection: [], selectionTotal: 0, ...extra,
    }) + '}}))');
    const region = "document.querySelector('.relay-result')";
    const settled = (expression, message) => until(() => evaluate(expression), Date.now() + 8000, message);
    const box = () => evaluate(`(() => { const r = ${region}.getBoundingClientRect(); return {height: r.height, rowTop: document.querySelector('.relay-context-row').getBoundingClientRect().top}; })()`);

    await post({ lastResult: 'partial', resultDetail: { failed: 1, total: 3 }, error: null });
    await settled(`${region}.innerText.includes('1 of 3')`, 'relay did not render the partial result');
    assert.ok((await box()).height > 0, 'a partial result must be visible');
    await post({ lastResult: 'ok', resultDetail: null, error: null });
    await settled(`${region}.innerText === ''`, 'a later success must clear the result line');
    const cleared = await box();
    assert.equal(cleared.height, 0, 'a cleared result region must not leave a gap');
    assert.equal(await evaluate(`${region}.getAttribute('role')`), 'status', 'the cleared region must stay a mounted live region');
    await evaluate(`${region}.setAttribute('data-result', 'partial')`);
    assert.deepEqual(await box(), cleared, 'a [data-result] notice style without a message must not reserve the notice inset');
  });
} finally {
  await new Promise(resolve => server.close(resolve));
}
console.log('relay empty result oracle passed');
