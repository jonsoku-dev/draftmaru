const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {createInterface} = require('node:readline');
const test = require('node:test');

/** Open PATH of an example in Chrome and run the steps of a visitor. */
function visit(name, path, steps, serve) {
  test(name, {timeout: 60_000}, async (t) => {
    const {chromiumBinary, until, withChromiumPage} = await import('../tools/chromium_pipe.mjs');
    let binary;
    try { binary = chromiumBinary(); } catch { return t.skip('Chromium executable unavailable'); }
    const server = spawn(process.env.PYTHON || 'python3', ['-B', ...serve]);
    const lines = createInterface({input: server.stdout});
    try {
      const [line] = await once(lines, 'line');
      await withChromiumPage(binary, async ({command, evaluate}) => {
        const element = (selector) => `document.querySelector(${JSON.stringify(selector)})`;
        const wait = (expression) => until(() => evaluate(expression), Date.now() + 5000, `Never true: ${expression}`);
        const click = async (selector) => { await wait(`Boolean(${element(selector)})`); await evaluate(`${element(selector)}.click()`); };
        const type = async (selector, text) => {
          await wait(`Boolean(${element(selector)})`);
          await evaluate(`${element(selector)}.focus(); ${element(selector)}.select()`);
          await command('Input.insertText', {text});
        };
        const text = (selector) => evaluate(`${element(selector)}?.textContent`);
        const value = (selector) => evaluate(`${element(selector)}?.value`);
        await command('Page.navigate', {url: `http://127.0.0.1:${line.match(/(\d+)\D*$/)[1]}${path}`});
        await steps({server, command, evaluate, wait, click, type, text, value});
      });
    } finally {
      lines.close();
      server.kill();
    }
  });
}

const WORKSPACE = ['tools/owned_production_workspace.py', 'serve', '--port', '0'];
for (const [state, choice, note] of [['', 'changes', 'Focus ring is missing'], ['/invalid', 'changes', 'Too short']]) {
  visit(`Opening a gate keeps the typed review on #/review${state}`, `/#/review${state}?package=pkg-field-input`, async ({evaluate, wait, click, type, text, value}) => {
    await click(`#decision-${choice}`);
    await type('#decision-note', note);
    const errors = await text('#error-summary');
    await click('#gate-trigger-1');
    await wait("document.querySelector('#gate-trigger-1').getAttribute('aria-expanded') === 'true'");
    assert.deepEqual([await value('[name=decision]:checked'), await value('#decision-note')], [choice, note]);
    assert.equal(await text('#error-summary'), errors);
    await click('.decision-form [type=submit]');
    await wait(`location.hash.startsWith('#/review/${state ? 'invalid' : 'recorded'}')`);
    assert.equal(await value('#decision-note'), note);
  }, WORKSPACE);
}

visit("The browser's Back and Forward keep a recorded decision", '/#/review?package=pkg-field-input', async ({evaluate, wait, click, type, text, value}) => {
  await click('#decision-changes');
  await type('#decision-note', 'Focus ring is missing');
  await click('.decision-form [type=submit]');
  await wait("location.hash.startsWith('#/review/recorded')");
  const recorded = await text('#decision-status');
  assert.match(recorded, /^Request changes recorded/);
  await evaluate('history.back()');
  await wait("!document.querySelector('#decision-status')");
  await evaluate('history.forward()');
  await wait("Boolean(document.querySelector('#decision-status'))");
  assert.deepEqual([await text('#decision-status'), await value('[name=decision]:checked'), await value('#decision-note')], [recorded, 'changes', 'Focus ring is missing']);
}, WORKSPACE);

for (const [query, page] of [['zzz', '#/queue/empty'], ['field', '#/queue']]) {
  visit(`The browser's Back keeps the typed search ${query}`, '/#/queue', async ({evaluate, wait, click, type, text, value}) => {
    await type('#filter-search', query);
    await click('#filter-apply');
    await wait(`location.hash === ${JSON.stringify(page)}`);
    const shown = await text('.result-count');
    await click('a[href^="#/review"]');
    await wait("Boolean(document.querySelector('#decision-note'))");
    await evaluate('history.back()');
    await wait("Boolean(document.querySelector('#filter-search'))");
    assert.deepEqual([await value('#filter-search'), await text('.result-count')], [query, shown]);
  }, WORKSPACE);
}

visit('Idea Notes saves again after the browser storage was cleared', '/index.html', async ({command, evaluate, wait, click, type, text}) => {
  const save = async (title) => {
    await click('#add');
    await type('#title', title);
    await click('#save');
    await wait(`!document.querySelector('#list-screen').hidden && document.querySelector('#ideas').textContent.includes(${JSON.stringify(title)})`);
  };
  // app.js is deferred: a click before it has run does nothing. It fills the list last.
  await wait("Boolean(document.querySelector('#ideas')?.children.length)");
  await save('처음');
  await command('Storage.clearDataForOrigin', {origin: await evaluate('location.origin'), storageTypes: 'indexeddb'});
  await save('둘째');
  assert.equal(await text('#count'), '1');
}, ['-u', '-m', 'http.server', '0', '--bind', '127.0.0.1', '--directory', 'examples/idea-notes/app']);

visit('The disclosure icon of the design baseline has the colors of the graph', '/index.html', async ({evaluate, wait, click}) => {
  const colors = "[...document.querySelectorAll('.disclosure-trigger')].map((trigger) => trigger.querySelector('path').getAttribute('stroke'))";
  const [accent, secondary] = await evaluate("fetch('graph.json').then((response) => response.json()).then(({design_tokens: tokens}) => [tokens['ink-accent'], tokens['ink-secondary']])");
  await click('.disclosure-trigger');
  await wait("Boolean(document.querySelector('.disclosure-trigger[data-state=open]'))");
  assert.deepEqual(await evaluate(colors), [accent, secondary]);
}, ['-u', '-m', 'http.server', '0', '--bind', '127.0.0.1', '--directory', 'examples/owned-design-baseline']);
