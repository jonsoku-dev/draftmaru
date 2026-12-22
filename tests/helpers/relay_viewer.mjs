// Exercise the built iframe with a forwarded Figma event whose source is null.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { chromiumBinary, until, withChromiumPage } from '../../tools/chromium_pipe.mjs';

let binary;
try { binary = chromiumBinary(); }
catch { process.exit(77); }
const html = await readFile(process.argv[2]);
const server = createServer((request, response) => {
  response.writeHead(200, { 'Content-Type': 'text/html;charset=utf-8' });
  response.end(request.url === '/relay' ? html : '<!doctype html><iframe title="Figma Flow" src="/relay" width="320" height="300"></iframe>');
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
try {
  await withChromiumPage(binary, async ({ command, evaluate: evaluateHost }) => {
    await command('Page.enable');
    await command('Page.addScriptToEvaluateOnNewDocument', {
      source: `window.addEventListener('message', event => {
        const message = event.data?.pluginMessage;
        if (message?.type === 'workspace-home-ready') window.readyId = message.requestId;
        if (message?.type === 'workspace-control-tick') window.tick = message;
      });`
    });
    await command('Page.navigate', { url: 'http://127.0.0.1:' + server.address().port });
    const evaluate = expression => evaluateHost(`frames[0].eval(${JSON.stringify(expression)})`);
    const waitFor = expression => until(() => evaluate(expression), Date.now() + 8000, expression);
    const requestId = await until(() => evaluateHost('window.readyId'), Date.now() + 8000, 'iframe did not request host state');
    const post = (id, session, status, extra = {}) => {
      const message = {type: 'workspace-relay-viewer-state', requestId: id, workspaceSession: session, status,
        file: {key:'testfile',name:'Design source'}, page:{id:'2:3',name:'Booking'},
        selection:[{id:'4:5',name:'Reserve',type:'INSTANCE'}], resultDetail:null, ...extra};
      return evaluate("window.dispatchEvent(new MessageEvent('message', {data:{pluginMessage:" + JSON.stringify(message) + '}}))');
    };
    const status = "document.querySelector('[role=status]').dataset.state";
    await post('wrong', 'test-session', 'busy');
    assert.equal(await evaluate(status), 'offline');
    await post(requestId, 'test-session', 'live', {locale:'ko'});
    await waitFor(status + "==='live'");
    assert.equal(await evaluate('document.title'), 'Figma Flow');
    const {frameTree} = await command('Page.getFrameTree');
    const {nodes} = await command('Accessibility.getFullAXTree', {frameId: frameTree.childFrames[0].frame.id});
    assert.ok(nodes.some(node => node.role?.value === 'region' && node.name?.value === 'Figma Flow'),
      'the relay region must keep its accessible product name');
    assert.ok(nodes.some(node => node.role?.value === 'status' && !node.ignored),
      'connection changes must remain available as a live status');
    assert.doesNotMatch(await evaluate('document.body.innerText'), /Figma Flow/,
      'the iframe must leave the visible product title to native chrome');
    assert.equal(await evaluate("document.querySelector('h1').innerText"), 'Codex 요청 대기');
    assert.equal(await evaluate("document.querySelector('[role=status]').innerText"), '연결됨');
    assert.ok(await evaluate(`document.querySelector('h1').getBoundingClientRect().top
      - document.querySelector('main').getBoundingClientRect().top < 40`),
      'the heading must start near the top of the compact relay');
    assert.match(await evaluate('document.body.innerText'), /Design source[\s\S]*Booking[\s\S]*Reserve/);
    assert.equal(await evaluate("document.querySelectorAll('button,input,textarea,select').length"), 1);
    assert.equal(await evaluate("document.querySelector('#relay-locale').tagName"), 'SELECT');
    const tick = await until(() => evaluateHost('window.tick'), Date.now() + 8000, 'iframe did not poll the host');
    assert.deepEqual(tick,{type:'workspace-control-tick',workspaceSession:'test-session',fileKey:'testfile'});
    await evaluate("document.querySelector('details').open = true");
    await waitFor("document.querySelector('tbody')?.innerText.includes('4:5')");
    const rows = Array.from({length:20}, (_, i) => ({id:'5:' + i, name:'Layer ' + i, type:'FRAME'}));
    await post(requestId, 'test-session', 'live', {locale:'ja', selection:rows, selectionTotal:23, selectionTruncated:true});
    await waitFor("document.documentElement.lang==='ja' && document.querySelectorAll('tbody tr').length===20");
    assert.equal(await evaluate("document.querySelector('[role=status]').innerText"), '接続済み');
    assert.match(await evaluate("document.querySelector('tbody').innerText"), /Layer 19/);
    assert.equal(await evaluate("document.querySelector('tbody').innerText.includes('Reserve')"), false);
    assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
    await post(requestId, 'test-session', 'live', {selection:[]});
    await waitFor("!document.querySelector('table')");
    await post(requestId, 'other-session', 'busy');
    assert.equal(await evaluate(status), 'live');
    await post(requestId, 'test-session', 'offline', {
      locale: 'ko',
      diagnostics: {reason: 'server-unreachable', port: '43180', pluginId: '554433', generation: 'abcdef12', runtimeStatus: null},
    });
    await waitFor("document.querySelector('.relay-caption')?.innerText.includes('43180')");
    assert.equal(await evaluate("document.querySelector('[role=status]').innerText"), '연결 끊김');
    assert.match(await evaluate("document.querySelector('details').innerText"), /554433[\s\S]*43180[\s\S]*abcdef12/);
    await post(requestId, 'test-session', 'offline', {
      locale: 'ko',
      diagnostics: {reason: 'server-unreachable', port: '43180', pluginId: '554433', generation: 'abcdef12', alias: 'qa-r2', runtimeStatus: null},
    });
    await waitFor("document.querySelector('details')?.innerText.includes('qa-r2')");
    assert.doesNotMatch(await evaluate("document.body.innerText.replace(document.querySelector('.codex-prompt-text').innerText, '')"), /Figma Flow/,
      'alias diagnostics must not introduce the product title into iframe body text');
    await post(requestId, 'test-session', 'offline', {
      locale: 'en', lastResult: 'error', resultDetail: undefined, error: 'Fixture connection diagnostic',
    });
    await waitFor("document.querySelector('.relay-result').innerText.startsWith('Last operation failed')");
    assert.equal(await evaluate("document.querySelector('.relay-result').innerText"), 'Last operation failed',
      'a missing resultDetail must not put connection text in the result notice');
    assert.match(await evaluate("document.querySelector('.relay-details').innerText"), /Fixture connection diagnostic/,
      'connection error belongs in the connection details');

    const raw = 'Fixture runtime diagnostic';
    await post(requestId, 'test-session', 'live', {
      locale: 'ja', lastResult: 'error', resultDetail: {code:'native-task-failed', message:raw},
    });
    await waitFor("document.querySelector('.relay-result').innerText.includes('接続情報でエラーを確認してください。')");
    assert.doesNotMatch(await evaluate("document.querySelector('.relay-content').innerText"), /Fixture runtime diagnostic/);
    await evaluate("document.querySelector('.relay-details details').open = true");
    assert.match(await evaluate("document.querySelector('.relay-details details').innerText"), /Fixture runtime diagnostic/);
    await post(requestId, 'test-session', 'offline', {
      locale: 'ja', error: 'Local relay message exceeded its size limit',
      diagnostics: {reason:'control-request-rejected', code:'payload-limit-exceeded'},
      profile: {declared:{plan:'unknown', seat:'unknown'}, storage:'local'},
    });
    await waitFor("document.querySelector('.relay-details')?.innerText.includes('メッセージがサイズ上限')");
    assert.match(await evaluate("document.querySelector('.relay-details').innerText"), /プラン 未設定 · シート 未設定/);
    assert.doesNotMatch(await evaluate("document.querySelector('.relay-details').innerText"), /Local relay message exceeded/);
  });
} finally {
  await new Promise(resolve => server.close(resolve));
}
