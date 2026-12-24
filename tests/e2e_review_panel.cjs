/* The published window of one selected direction, rendered from the same HTML that figma_draft.py writes. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { pathToFileURL } = require('node:url');

const root = path.resolve(__dirname, '..');
const copy = JSON.parse(fs.readFileSync(path.join(root, 'figma-bridge/locales/review.json'), 'utf8'));
const model = {
  candidate: { title: '<b>Selected</b> briefing', previews: [
    { viewport: 'desktop', src: 'data:image/png;base64,AA==' }, { viewport: 'mobile', src: 'data:image/png;base64,AQ==' },
  ] },
  filePinned: true, pageName: 'PRODUCTION fixture',
};

function reviewHtml() {
  const script = `import json,sys;sys.path.insert(0,'tools');from plugin_panel import render_app;print(render_app('review',json.loads(sys.stdin.read())))`;
  const result = spawnSync(process.env.PYTHON || 'python3', ['-B', '-c', script],
    { cwd: root, input: JSON.stringify(model), encoding: 'utf8', timeout: 20000 });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.replace('<script type="application/json" id="flow-model">', `<script>
    window.sent=[];window.errors=[];window.saved=[];
    addEventListener('error',event=>errors.push(event.message));
    addEventListener('message',event=>{const message=event.data?.pluginMessage;if(message&&!message.fromHost)sent.push(message);});
    URL.createObjectURL=blob=>{blob.text().then(text=>saved.push(text));return 'blob:review';};
    HTMLAnchorElement.prototype.click=function(){window.savedName=this.download;};
    </script><script type="application/json" id="flow-model">`);
}

test('the production review starts one creation in the chosen language and saves the result Figma returned', async () => {
  const { withChromiumPage, chromiumBinary, until } = await import(pathToFileURL(path.join(root, 'tools/chromium_pipe.mjs')));
  const html = reviewHtml();
  await withChromiumPage(chromiumBinary(), async ({ command, evaluate }) => {
    await command('Page.enable');
    const { frameTree } = await command('Page.getFrameTree');
    const run = (expression) => evaluate(expression);
    const wait = (expression, label) => until(() => run(`!!(${expression}) || null`), Date.now() + 10000, label);
    const host = (message) => run(`postMessage({pluginMessage:${JSON.stringify({ ...message, fromHost: true }).replace(/</g, '\\u003c')}},'*')`);
    const notice = () => run(`({state:document.querySelector('#status-panel').dataset.state,title:document.querySelector('#status-panel .status-title').textContent,
      details:document.querySelector('#status')?.textContent||''})`);
    const open = async () => {
      await command('Page.setDocumentContent', { frameId: frameTree.frame.id, html });
      await wait(`document.querySelector('#make')`, 'the review did not render');
    };

    for (const locale of ['ko', 'en', 'ja']) {
      const text = (key) => copy[`review.${key}`][locale];
      await open();
      await run(`FlowUI.setLocale('${locale}')`);
      await wait(`document.querySelector('h1').textContent===${JSON.stringify(text('production.heading'))}`, `no ${locale} heading`);
      const page = await run(`({text:document.body.innerText,html:document.querySelectorAll('#flow-root b').length,save:document.querySelector('#save').disabled,
        images:document.querySelectorAll('#flow-root img').length,sent:sent.filter(message=>message.type==='draft-review').length})`);
      assert.ok(page.text.includes('<b>Selected</b> briefing') && page.text.includes('PRODUCTION fixture'));
      assert.ok(page.text.includes(text('exactFile')) && page.text.includes(text('production.boundary')));
      assert.deepEqual([page.html, page.images, page.save, page.sent], [0, 2, true, 0], 'opening the window creates nothing');
      assert.equal((await notice()).title, text('production.readyTitle'), 'a ready window claims no finished work');

      await run(`document.querySelector('#make').click();document.querySelector('#make').click()`);
      await wait(`sent.some(message=>message.type==='draft-review')`, 'the creation request was not sent');
      assert.deepEqual(await run(`sent.filter(message=>message.type==='draft-review').map(({type,locale})=>({type,locale}))`), [{ type: 'draft-review', locale }]);
      await wait(`document.querySelector('#make').disabled`, 'creation did not show as running');

      const readback = { schema: 'figma-flow-native-readback-v1', scope: 'selected-production', nodes: [] };
      await host({ type: 'readback', data: readback });
      await host({ type: 'readback', data: { schema: 'late' } });
      await host({ type: 'status', busy: false });
      await wait(`!document.querySelector('#save').disabled&&!document.querySelector('#make').disabled`, 'the result could not be saved');
      assert.deepEqual(await notice(), { state: 'success', title: text('production.readTitle'), details: '' });
      await run(`document.querySelector('#save').click()`);
      await wait('saved.length', 'the result was not saved');
      assert.equal(await run('savedName'), 'figma-direction-review-readback.json');
      assert.deepEqual(JSON.parse(await run('saved[0]')), readback);
      assert.deepEqual(await run('errors'), []);
    }

    const en = (key) => copy[`review.${key}`].en;
    await open();
    await run(`FlowUI.setLocale('en')`);
    await run(`document.querySelector('#make').click()`);
    await host({ type: 'status', state: 'error', busy: false, message: 'raw reason', messageKey: 'review.native.productionRejected' });
    await wait(`document.querySelector('#status')`, 'the error reason was not shown');
    assert.deepEqual(await notice(), { state: 'error', title: en('production.generationFailed'), details: en('native.productionRejected') });
    assert.equal(await run(`document.querySelector('#save').disabled`), true);

    const failure = { schema: 'figma-flow-native-geometry-failure-v1', passed: false, nodes: [{ id: '1:2' }] };
    await run(`document.querySelector('#make').click()`);
    await host({ type: 'geometry-failure', data: failure });
    await host({ type: 'status', state: 'error', busy: false, message: 'later status' });
    await wait(`!document.querySelector('#save').disabled`, 'the failure evidence could not be saved');
    assert.equal((await notice()).title, en('geometryTitle'), 'a later status keeps the measured failure');
    await run(`document.querySelector('#save').click()`);
    await wait('saved.length', 'the failure was not saved');
    assert.equal(await run('savedName'), 'figma-direction-review-failure.json');
    assert.deepEqual(JSON.parse(await run('saved[0]')), failure);
  });
});
