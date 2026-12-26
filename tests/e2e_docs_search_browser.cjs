const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {createInterface} = require('node:readline');
const test = require('node:test');

test('bundled search keeps edited query through reload and Back/Forward', {timeout: 60_000}, async (t) => {
  const {chromiumBinary, until, withChromiumPage} = await import('../tools/chromium_pipe.mjs');
  let binary;
  try { binary = chromiumBinary(); } catch { return t.skip('Chromium executable unavailable'); }
  const server = spawn(process.env.PYTHON || 'python3', ['-B', 'tools/open_docs.py', '--no-open']);
  const lines = createInterface({input: server.stdout});
  try {
    const [url] = await once(lines, 'line');
    const origin = new URL(url).origin;
    await withChromiumPage(binary, async ({command, evaluate}) => {
      const wait = (expression, label) => until(() => evaluate(expression), Date.now() + 5000, label);
      const selector = 'main input[type=search]';
      const input = `document.querySelector(${JSON.stringify(selector)})`;
      const state = async (query) => {
        const expected = JSON.stringify(query);
        await wait(`${input}?.value === ${expected} && new URLSearchParams(location.search).get('q') === ${expected}`,
          `Search field and URL did not agree on ${query}`);
      };
      const path = '/search/';
      await command('Page.navigate', {url: origin + path + '?q=Figma&other=keep#anchor'});
      await state('Figma');
      const historyLength = await evaluate('history.length');
      await evaluate(`${input}.focus(); ${input}.select();`);
      await command('Input.insertText', {text: 'Flow'});
      await state('Flow');
      await command('Input.insertText', {text: ' workspace'});
      await state('Flow workspace');
      assert.equal(await evaluate('history.length'), historyLength, 'typing replaces the current search entry');
      assert.equal(await evaluate("new URLSearchParams(location.search).get('other')"), 'keep');
      assert.equal(await evaluate('location.hash'), '#anchor');

      await command('Page.reload');
      await state('Flow workspace');
      await wait("document.querySelector('main li a')?.getAttribute('href')", 'Search did not render article results');
      await evaluate("document.querySelector('main li a').click()");
      const article = await wait(`location.pathname !== ${JSON.stringify(path)} && location.pathname`, 'Article did not open');
      await evaluate('history.back()');
      await state('Flow workspace');
      await evaluate('history.forward()');
      await wait(`location.pathname === ${JSON.stringify(article)}`, 'Forward did not reopen the article');
      await evaluate('history.back()');
      await state('Flow workspace');

      await evaluate(`${input}.focus(); ${input}.select();`);
      await command('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8});
      await command('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8});
      await wait(`${input}?.value === '' && !new URLSearchParams(location.search).has('q')`, 'Clearing search left a query in the URL');

      await command('Input.insertText', {text: 'figma'});
      await state('figma');
      await evaluate(`${input}.setSelectionRange(2, 2)`);
      for (const typed of ['fiXgma', 'fiXYgma']) {
        await command('Input.insertText', {text: typed.at(-4)});
        await state(typed);
      }
      for (const text of ['ㅎ', '하', '한']) {
        await command('Input.imeSetComposition', {text, selectionStart: 1, selectionEnd: 1});
        await state(`fiXY${text}gma`);
      }
      await command('Input.insertText', {text: '한'});
      await state('fiXY한gma');
      assert.equal(await evaluate(`${input}.selectionStart`), 5, 'the caret stays behind the typed text');
    });
  } finally {
    lines.close();
    server.kill();
  }
});

test('section link scrolls to its heading and a missing section shows a notice', {timeout: 60_000}, async (t) => {
  const {chromiumBinary, until, withChromiumPage} = await import('../tools/chromium_pipe.mjs');
  let binary;
  try { binary = chromiumBinary(); } catch { return t.skip('Chromium executable unavailable'); }
  const server = spawn(process.env.PYTHON || 'python3', ['-B', 'tools/open_docs.py', '--no-open']);
  const lines = createInterface({input: server.stdout});
  try {
    const [url] = await once(lines, 'line');
    const origin = new URL(url).origin;
    await withChromiumPage(binary, async ({command, evaluate}) => {
      const wait = (expression, label) => until(() => evaluate(expression), Date.now() + 5000, label);
      await command('Emulation.setDeviceMetricsOverride', {width: 1280, height: 600, deviceScaleFactor: 1, mobile: false});

      const banner = `document.querySelector('[role="status"][data-anchor-fallback]')`;
      await command('Page.navigate', {url: origin + '/user/quickstart/#work-with-cats'});
      await wait("document.getElementById('work-with-cats') !== null && window.scrollY > 0",
        'Quickstart did not scroll #work-with-cats into view');
      assert.equal(await evaluate(banner), null, 'Valid anchor should not render the notice');

      await command('Page.navigate', {url: origin + '/user/troubleshooting/#missing-section'});
      const text = await wait(`${banner}?.textContent || ''`, 'The notice did not appear for a missing section');
      assert.match(text, /This page has no section #missing-section/);

      await evaluate("history.replaceState(null, '', location.pathname); window.dispatchEvent(new HashChangeEvent('hashchange'));");
      await wait(`${banner} === null`, 'Clearing the hash did not remove the notice');

      await evaluate("location.hash = '#missing-again'");
      await wait(`${banner} !== null`, 'The notice did not appear again');
      await evaluate(`${banner}.querySelector('button').click()`);
      await wait(`${banner} === null`, 'Dismiss did not remove the notice');
      const frames = "new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))";
      await evaluate(`window.dispatchEvent(new HashChangeEvent('hashchange')); ${frames}`);
      assert.equal(await evaluate(banner), null, 'A late check of the same address must not bring the notice back');
      await evaluate("location.hash = ''");
      await evaluate("location.hash = '#missing-again'");
      await wait(`${banner} !== null`, 'The notice did not appear on the next visit');
    });
  } finally {
    lines.close();
    server.kill();
  }
});
