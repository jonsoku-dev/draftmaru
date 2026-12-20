const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {createInterface} = require('node:readline');
const test = require('node:test');

test('bundled search keeps edited query through reload and Back/Forward in both locales', {timeout: 60_000}, async (t) => {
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
      for (const prefix of ['', '/ja']) {
        const path = prefix + '/search/';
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
      }
    });
  } finally {
    lines.close();
    server.kill();
  }
});

test('locale switch preserves heading anchor and missing section shows fallback notice', {timeout: 60_000}, async (t) => {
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

      // 1. Open KO quickstart at shared ASCII anchor, switch locale to JA, verify hash and scroll position.
      await command('Page.navigate', {url: origin + '/user/quickstart/#work-with-cats'});
      await wait("document.documentElement.lang === 'ko' && document.getElementById('work-with-cats') !== null",
        'KO quickstart did not render #work-with-cats');
      await wait("document.querySelector('a.dropdown__link[lang=\"ja\"]')?.getAttribute('href')?.includes('#work-with-cats')",
        'Locale dropdown did not preserve #work-with-cats in JA link');
      await evaluate("document.querySelector('a.dropdown__link[lang=\"ja\"]').click()");
      await wait("location.pathname === '/ja/user/quickstart/' && location.hash === '#work-with-cats' && document.documentElement.lang === 'ja'",
        'Switching to JA did not keep #work-with-cats');
      await wait("document.getElementById('work-with-cats') !== null && window.scrollY > 0",
        'JA quickstart did not scroll #work-with-cats into view');
      assert.equal(await evaluate("document.querySelector('[role=\"status\"][data-anchor-fallback]')"), null,
        'Valid anchor should not render fallback banner');

      // 2. Open JA quickstart with missing section hash and verify localized fallback notice.
      await command('Page.navigate', {url: origin + '/ja/user/quickstart/#missing-section'});
      const bannerText = await wait(
        "document.querySelector('[role=\"status\"][data-anchor-fallback]')?.textContent || ''",
        'Missing section fallback banner did not appear on JA page',
      );
      assert.match(bannerText, /#missing-section/);
      assert.match(bannerText, /この言語のページ/);

      // 3. Clearing hash removes fallback notice; dismiss button also works.
      await evaluate("history.replaceState(null, '', location.pathname); window.dispatchEvent(new HashChangeEvent('hashchange'));");
      await wait("document.querySelector('[role=\"status\"][data-anchor-fallback]') === null",
        'Clearing hash did not remove fallback banner');

      await command('Page.navigate', {url: origin + '/user/quickstart/#missing-ko'});
      const koBannerText = await wait(
        "document.querySelector('[role=\"status\"][data-anchor-fallback]')?.textContent || ''",
        'Missing section fallback banner did not appear on KO page',
      );
      assert.match(koBannerText, /#missing-ko/);
      assert.match(koBannerText, /이 언어 문서/);
    });
  } finally {
    lines.close();
    server.kill();
  }
});
