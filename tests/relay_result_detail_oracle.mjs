// Viewer oracle for the host resultDetail field, run on the shipped panel bundle in headless Chromium:
// the item count stays visible and localized across polls, and a connection fault never replaces it.
// Exits 77 without Chromium.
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
    const post = (status, extra) => evaluate("window.dispatchEvent(new MessageEvent('message', {data:{pluginMessage:" + JSON.stringify({
      type: 'workspace-relay-viewer-state', requestId, workspaceSession: 'oracle-session', status, locale: 'en',
      file: { key: 'oracle-file', name: 'Design source' }, page: { id: '2:3', name: 'Booking' }, selection: [], selectionTotal: 0, ...extra,
    }) + '}}))');
    const result = () => evaluate("document.querySelector('.relay-result').innerText");
    const settled = (expression, message) => until(() => evaluate(expression), Date.now() + 8000, message);
    const partial = { lastResult: 'partial', resultDetail: { failed: 1, total: 2 } };

    // The host result post still repeats the count in error once; the viewer shows it only in the result line.
    await post('live', { ...partial, error: 'Asset items failed: 1 of 2' });
    await settled("document.querySelector('.relay-result').innerText.includes('1 of 2')", 'relay did not render the partial count');
    assert.equal(await result(), 'Last operation partly failed · 1 of 2 items failed', 'partial result must show its localized item count');
    assert.doesNotMatch(await evaluate("document.querySelector('.relay-details').innerText"), /Asset items failed/,
      'the repeated result text must not appear again in the details');
    await post('live', { ...partial, error: null });
    await settled("document.querySelector('.relay-heading [role=status]').dataset.state === 'live'", 'relay did not stay live');
    assert.equal(await result(), 'Last operation partly failed · 1 of 2 items failed', 'a later poll must keep the item count');
    await post('offline', { ...partial, error: 'Local relay is unavailable', diagnostics: { reason: 'server-unreachable', port: '43180' } });
    await settled("document.querySelector('.relay-heading [role=status]').dataset.state === 'offline'", 'relay did not render offline');
    assert.equal(await result(), 'Last operation partly failed · 1 of 2 items failed', 'a connection fault must not replace the item count');
    assert.match(await evaluate("document.querySelector('.relay-caption').innerText"), /43180/, 'the connection fault keeps its own caption');
    await post('offline', { ...partial, error: 'Local relay rejected the request', diagnostics: { reason: 'control-request-rejected', port: '43180' } });
    await settled("document.querySelector('.relay-caption').innerText.includes('The cause is under Connection details')", 'relay did not render the refusal');
    await evaluate("document.querySelector('.relay-footer details').open = true");
    assert.match(await evaluate("document.querySelector('.relay-details').innerText"), /Local relay rejected the request/,
      'the details must name the cause that the caption sends the user to');
    await post('offline', { ...partial, error: 'Local relay is unavailable', locale: 'ko', diagnostics: { reason: 'server-unreachable', port: '43180' } });
    await settled("document.documentElement.lang === 'ko'", 'relay did not switch to Korean');
    assert.equal(await result(), '마지막 작업 일부 실패 · 2개 중 1개 항목 실패', 'the item count must be localized');
    await post('live', { lastResult: 'error', resultDetail: { code: 'profile-save-failed' }, error: null, locale: 'en' });
    await settled("document.querySelector('.relay-result').innerText.includes('Profile')", 'relay did not render the profile failure');
    assert.equal(await result(), 'Last operation failed · Profile could not be saved.', 'the result translates the profile failure code');
    await post('live', { lastResult: 'ok', resultDetail: null, error: null });
    await settled("document.querySelector('.relay-result').innerText === ''", 'a later success must clear the result line');

    await post('busy', {});
    await settled("document.querySelector('.relay-status').dataset.state === 'busy'", 'relay did not render busy');
    const luminance = color => color.match(/[\d.]+/g).slice(0, 3).map(value => value / 255)
      .map(value => value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4)
      .reduce((sum, value, index) => sum + value * [.2126, .7152, .0722][index], 0);
    for (const [computer, figma] of [['light', 'light'], ['dark', 'light'], ['light', 'dark'], ['dark', 'dark']]) {
      await command('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: computer }] });
      const [low, high] = (await evaluate(`document.documentElement.classList.toggle('figma-dark', ${figma === 'dark'});
        [getComputedStyle(document.querySelector('.relay-status')).color, getComputedStyle(document.querySelector('.relay-card')).backgroundColor]`))
        .map(luminance).sort((a, b) => a - b);
      assert.ok((high + .05) / (low + .05) >= 4.5, `the running status cannot be read: computer ${computer}, Figma ${figma}`);
    }
  });
} finally {
  await new Promise(resolve => server.close(resolve));
}
console.log('relay result detail oracle passed');
