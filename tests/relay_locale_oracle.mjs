import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createServer } from 'node:http';
import { chromiumBinary, until, withChromiumPage } from '../tools/chromium_pipe.mjs';

let chromium;
try { chromium = chromiumBinary(); }
catch { process.exit(77); }
const render = spawnSync('python3', ['-B', '-c',
  'import sys; sys.path.insert(0, "tools"); from plugin_panel import render_app; print(render_app("relay"))'],
  {cwd: new URL('../', import.meta.url), encoding: 'utf8'});
assert.equal(render.status, 0, render.stderr);
const server = createServer((request, response) => {
  response.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'});
  response.end(request.url === '/relay' ? render.stdout : '<iframe src="/relay" width="320" height="300"></iframe>');
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
try {
  await withChromiumPage(chromium, async ({command, evaluate: parent}) => {
    await command('Page.enable');
    await command('Page.addScriptToEvaluateOnNewDocument', {source: `
      Object.defineProperty(navigator, 'languages', {get: () => ['fr-FR']});
      Object.defineProperty(navigator, 'language', {get: () => 'fr-FR'});
      window.addEventListener('message', event => {
        const data = event.data?.pluginMessage;
        if (data?.type === 'workspace-home-ready') window.ready = data.requestId;
        if (data?.type === 'workspace-locale') window.choice = data;
      });
    `});
    await command('Page.navigate', {url: 'http://127.0.0.1:' + server.address().port});
    const evalFrame = expression => parent(`frames[0].eval(${JSON.stringify(expression)})`);
    const wait = expression => until(() => evalFrame(expression), Date.now() + 8000, expression);
    const ready = await until(() => parent('window.ready'), Date.now() + 8000, 'relay iframe did not connect');
    async function reply(locale, requestId = ready) {
      const data = {type: 'workspace-relay-viewer-state', workspaceSession: 'test-session', requestId,
        status: 'offline', locale, file: {key: 'fixture', name: '원본ファイル'},
        page: {id: '0:1', name: 'Page'}, selection: []};
      await evalFrame(`window.dispatchEvent(new MessageEvent('message', {data: {pluginMessage: ${JSON.stringify(data)}}}))`);
    }
    await reply('ko');
    await wait("document.documentElement.lang === 'ko'");
    assert.equal(await evalFrame("document.querySelectorAll('select').length"), 1,
      'the registered relay needs a visible locale selector even while Codex is offline');
    assert.equal(await evalFrame("document.querySelector('select').disabled"), false);
    assert.deepEqual(await evalFrame("[...document.querySelector('select').options].map(o => o.value).sort()"),
      ['auto', 'en', 'ja', 'ko']);

    for (const [preference, locale, headline] of [
      ['ja', 'ja', 'Codex の接続を待っています'],
      ['en', 'en', 'Waiting for the Codex connection'],
      ['ko', 'ko', 'Codex 연결을 기다리는 중'],
      ['auto', 'en', 'Waiting for the Codex connection'],
    ]) {
      await parent('window.choice = null');
      await evalFrame(`const select = document.querySelector('select');`);
      await evalFrame(`document.querySelector('select').value = ${JSON.stringify(preference)};
        document.querySelector('select').dispatchEvent(new Event('change', {bubbles:true}));`);
      const selection = await until(() => parent('window.choice'), Date.now() + 8000, 'locale action was not sent');
      assert.deepEqual(selection, {type: 'workspace-locale', workspaceSession: 'test-session',
        requestId: ready, fileKey: 'fixture', locale: preference});
      await reply(preference === 'auto' ? null : preference);
      await wait(`document.documentElement.lang === ${JSON.stringify(locale)} &&
        document.querySelector('select').value === ${JSON.stringify(preference)}`);
      assert.equal(await evalFrame("document.querySelector('h1').innerText"), headline);
      assert.equal(await evalFrame("document.querySelector('.relay-context-row strong').innerText"), '원본ファイル');
      assert.equal(await evalFrame('document.documentElement.scrollWidth <= innerWidth'), true);
    }
    await reply('ko', 'expired-iframe-request');
    assert.equal(await evalFrame('document.documentElement.lang'), 'en');
  });
} finally {
  await new Promise(resolve => server.close(resolve));
}
