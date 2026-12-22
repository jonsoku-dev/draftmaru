// Oracle for the 1.2.0 follow-up presentation findings, run on the shipped panel bundle in headless Chromium.
// Usage: node tests/relay_presentation_oracle.mjs [stale|busy|result|chrome|labels ...]  (no argument runs all)
// Exits 77 without Chromium. Every other failure is a node AssertionError.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import path from 'node:path';
import { setTimeout as pause } from 'node:timers/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const { chromiumBinary, until, withChromiumPage } = await import(pathToFileURL(path.join(root, 'tools/chromium_pipe.mjs')));
const CRITERIA = ['stale', 'busy', 'result', 'chrome', 'labels'];
const RELAY_CRITERIA = new Set(['stale', 'busy', 'result', 'labels']);
const CHROME_VIEWS = ['review'];
const CHROME_TEMPLATES = ['figma-bridge/ui.html', 'figma-bridge/graph-panel.html'];
const MODELS = { review: { candidate: { title: 'Booking', previews: [] }, filePinned: true, pageName: 'Booking' } };
const selected = process.argv.slice(2);
for (const name of selected) assert.ok(CRITERIA.includes(name), 'unknown oracle criterion: ' + name);
const activeCriteria = selected.length ? selected : CRITERIA;

let binary;
try { binary = chromiumBinary(); }
catch { console.log('SKIP: Chromium executable unavailable'); process.exit(77); }

const product = JSON.parse(readFileSync(path.join(root, 'plugin.json'), 'utf8')).extensions['com.openai'].interface.displayName;
const python = (code, input = '') => {
  const result = spawnSync(process.env.PYTHON || 'python3', ['-B', '-c', 'import sys;sys.path.insert(0,"tools");' + code],
    { cwd: root, input, encoding: 'utf8', timeout: 30000, maxBuffer: 64 << 20 });
  if (result.status !== 0) throw Error('panel render failed: ' + result.stderr);
  return result.stdout;
};
const viewsNeeded = [...(activeCriteria.some(name => RELAY_CRITERIA.has(name)) ? ['relay'] : []), ...(activeCriteria.includes('chrome') ? CHROME_VIEWS : [])];
const templatesNeeded = activeCriteria.includes('chrome') ? CHROME_TEMPLATES : [];
const rendered = JSON.parse(python(
  'import json;from pathlib import Path;from plugin_panel import render_app, render_panel;'
  + 'req=json.loads(sys.stdin.read());'
  + 'sys.stdout.write(json.dumps({'
  + '"apps":{v:render_app(v,req["models"].get(v)) for v in req["views"]},'
  + '"templates":{f:render_panel(Path(f).read_text()) for f in req["templates"]}'
  + '}))',
  JSON.stringify({ views: viewsNeeded, models: MODELS, templates: templatesNeeded }),
));
const app = (view) => rendered.apps[view];

// A fake Figma host page: the relay runs in an iframe and only receives what the oracle posts.
async function withRelay(body) {
  const html = app('relay');
  const server = createServer((request, response) => {
    response.writeHead(200, { 'Content-Type': 'text/html;charset=utf-8' });
    response.end(request.url === '/relay' ? html : `<!doctype html><title>${product}</title><iframe title="${product}" src="/relay" width="400" height="300"></iframe>`);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    await withChromiumPage(binary, async ({ command, evaluate: host }) => {
      await command('Page.enable');
      await command('Page.addScriptToEvaluateOnNewDocument', { source: `window.addEventListener('message', event => {
        const message = event.data?.pluginMessage;
        if (message?.type === 'workspace-home-ready') window.readyId = message.requestId;
      });` });
      await command('Page.navigate', { url: 'http://127.0.0.1:' + server.address().port });
      const evaluate = expression => host(`frames[0].eval(${JSON.stringify(expression)})`);
      const requestId = await until(() => host('window.readyId'), Date.now() + 10000, 'relay iframe did not request host state');
      const post = (status, extra = {}) => evaluate("window.dispatchEvent(new MessageEvent('message', {data:{pluginMessage:" + JSON.stringify({
        type: 'workspace-relay-viewer-state', requestId, workspaceSession: 'oracle-session', status, locale: 'en',
        file: { key: 'oracle-file', name: 'Design source' }, page: { id: '2:3', name: 'Booking' },
        selection: [{ id: '4:5', name: 'Reserve', type: 'INSTANCE' }], selectionTotal: 1, selectionTruncated: false, resultDetail: null, ...extra,
      }) + '}}))');
      const waitFor = (expression, message) => until(() => evaluate(expression), Date.now() + 8000, message);
      const visible = () => evaluate("document.querySelector('.relay-view').innerText");
      const pill = () => evaluate("document.querySelector('.relay-heading [role=status]').innerText");
      const heading = () => evaluate("document.querySelector('h1').innerText");
      await body({ post, evaluate, waitFor, visible, pill, heading, command });
    });
  } finally {
    await new Promise(resolve => server.close(resolve));
  }
}

const silence = () => pause(7200); // longer than the 5 s viewer timeout, inside the 8 s host retry backoff

const checks = {
  // A host that stops answering (retry backoff, lost connection) must not erase the last confirmed context.
  async stale() {
    await withRelay(async ({ post, waitFor, visible, pill, heading, evaluate }) => {
      await post('uncertain', { lastResult: 'uncertain', error: 'Local relay is unavailable',
        diagnostics: { reason: 'server-unreachable', port: '43180', pluginId: '554433', generation: 'abcdef12', runtimeStatus: null } });
      await waitFor("document.querySelector('.relay-caption')?.innerText.includes('43180')", 'relay did not render the uncertain host state');
      await silence();
      const text = await visible();
      assert.match(text, /Design source/, 'relay viewer must keep the last known file after 7.2 s without a host update');
      assert.match(text, /Booking/, 'relay viewer must keep the last known page while the host is silent');
      assert.match(text, /Reserve/, 'relay viewer must keep the last known selection while the host is silent');
      assert.match(await evaluate("document.querySelector('.relay-caption').innerText"), /43180/,
        'relay viewer must keep the last diagnostic port hint while the host is silent');
      assert.match(text, /Last operation needs confirmation/, 'relay viewer must keep the unconfirmed result visible while the host is silent');
      assert.equal(await evaluate("document.querySelector('.relay-heading [role=status]').dataset.state"), 'stale',
        'connection pill must mark silent host state as stale');
      assert.equal(await pill(), 'No response', 'stale connection pill must say the host is not responding');
      assert.equal(await heading(), 'Operation result not confirmed', 'stale uncertain heading must say the result is unconfirmed');
      assert.match(await evaluate("document.querySelector('.relay-stale')?.innerText || ''"), /^Last known state from \S/,
        'stale context must be labelled as last known with its time');
      await post('live', { lastResult: 'uncertain' });
      await waitFor("document.querySelector('.relay-heading [role=status]').dataset.state === 'live'", 'relay did not return to live');
      assert.equal(await evaluate("document.querySelector('.relay-stale')"), null, 'a confirmed host update must clear the stale marker');
      assert.equal(await pill(), 'Connected', 'a confirmed host update must restore the live connection pill');
    });
  },
  // A lost host during an operation must not leave a "running" spinner forever, nor suggest a retry.
  async busy() {
    await withRelay(async ({ post, waitFor, pill, heading, evaluate }) => {
      await post('busy');
      await waitFor("document.querySelector('.relay-heading [role=status]').dataset.state === 'busy'", 'relay did not render busy');
      assert.equal(await pill(), 'Running');
      await silence();
      assert.notEqual(await pill(), 'Running', 'relay viewer must stop reporting a running operation after the host goes silent');
      assert.equal(await heading(), 'Operation result not confirmed', 'silent busy heading must say the result is unconfirmed');
      assert.equal(await evaluate("document.querySelector('.relay-caption').innerText"),
        'It may still be running. Check the result in Codex before running it again.',
        'silent busy caption must direct confirmation in Codex before any rerun');
      assert.match(await evaluate("document.querySelector('.relay-view').innerText"), /Design source[\s\S]*Booking/,
        'silent busy state must keep the last known context');
    });
  },
  // Failed, partial and uncertain results are visible without opening details, separate from the connection.
  async result() {
    await withRelay(async ({ post, waitFor, visible, pill, evaluate }) => {
      await post('live', { lastResult: 'error', resultDetail: { failed: 2, total: 2 }, error: 'Asset items failed: 2 of 2' });
      await waitFor("document.querySelector('.relay-heading [role=status]').dataset.state === 'live'", 'relay did not render live');
      assert.equal(await evaluate("document.querySelector('details').open"), false);
      assert.match(await visible(), /Last operation failed · 2 of 2 items failed/,
        'relay viewer must show the last failed operation without opening details');
      assert.equal(await pill(), 'Connected', 'a failed operation must not change the live connection pill');
      const region = "document.querySelector('.relay-result')";
      assert.equal(await evaluate(`${region}.closest('details')`), null, 'operation result must live outside the details disclosure');
      assert.match(await evaluate(`${region}.getAttribute('role')`), /^(status|alert)$/, 'operation result must be a live region');
      await evaluate(`window.__resultNode = ${region}; window.__mutations = 0;
        new MutationObserver(list => { window.__mutations += list.length; }).observe(${region}, {subtree:true, childList:true, characterData:true, attributes:true});`);
      for (let n = 0; n < 3; n += 1) await post('live', { lastResult: 'error', resultDetail: { failed: 2, total: 2 }, error: null });
      await pause(300);
      assert.equal(await evaluate(`window.__mutations === 0 && window.__resultNode === ${region}`), true,
        'repeated polls with the same result must not re-announce the live region');
      await post('live', { lastResult: 'partial', resultDetail: { failed: 1, total: 3 }, error: 'Asset items failed: 1 of 3' });
      await waitFor("document.querySelector('.relay-result').innerText.includes('1 of 3')", 'relay did not render a partial result');
      assert.match(await visible(), /Last operation partly failed · 1 of 3 items failed/, 'partial result must be visible');
      await post('live', { lastResult: 'ok', error: null });
      await waitFor("document.querySelector('.relay-result').innerText === ''", 'a later success must clear the failure notice');
      assert.equal(await evaluate(`${region}.getBoundingClientRect().height`), 0, 'an empty result region must not leave a gap');
      await post('offline', { lastResult: 'error', resultDetail: { failed: 2, total: 2 }, error: 'Local relay rejected authentication', locale: 'ko',
        diagnostics: { reason: 'control-auth-rejected', port: '43180', pluginId: '554433', generation: 'abcdef12', runtimeStatus: null } });
      await waitFor("document.documentElement.lang === 'ko'", 'relay did not switch to Korean');
      assert.match(await visible(), /마지막 작업 실패 · 2개 중 2개 항목 실패/, 'Korean result notice must be visible');
      assert.doesNotMatch(await evaluate("document.querySelector('.relay-caption').innerText"), /연결할 수 없습니다/,
        'an authentication rejection must not be described as an unreachable server');
    });
  },
  // Standalone windows keep the product name in the window/document/landmark, not as a repeated visible header.
  async chrome() {
    await withChromiumPage(binary, async ({ command, evaluate }) => {
      await command('Page.enable');
      const { frameTree } = await command('Page.getFrameTree');
      const show = async (label, html, ready) => {
        await command('Page.setDocumentContent', { frameId: frameTree.frame.id, html });
        await until(() => evaluate(ready), Date.now() + 10000, label + ' did not render');
        const header = await evaluate(`(() => { const h = document.querySelector('header.masthead'); const s = h.querySelector('select');
          const hr = h.getBoundingClientRect(), sr = s.getBoundingClientRect(), pad = parseFloat(getComputedStyle(h).paddingRight);
          return {text: h.innerText, label: h.getAttribute('aria-label'), title: document.title, gap: Math.round(hr.right - pad - sr.right)}; })()`);
        assert.doesNotMatch(header.text, new RegExp(product), `standalone ${label} window must not repeat the product name in its visible header`);
        assert.equal(header.label, product, `standalone ${label} header must keep the product name as its accessible name`);
        assert.equal(header.gap, 0, `standalone ${label} language toolbar must sit at the trailing edge without a phantom gap`);
        return header;
      };
      for (const view of CHROME_VIEWS) {
        const header = await show(view, app(view), `document.querySelector('header.masthead select') && document.querySelector('main h1') ? true : null`);
        assert.ok(header.title.startsWith(product), `standalone ${view} document title must keep the product name`);
      }
      for (const file of CHROME_TEMPLATES) {
        await show(file, rendered.templates[file], "document.querySelector('header.masthead select') ? true : null");
      }
    });
  },
  // Disclosure and uncertain labels must add information rather than repeat it.
  async labels() {
    await withRelay(async ({ post, waitFor, pill, heading, evaluate }) => {
      await post('live');
      await waitFor("document.querySelector('.relay-heading [role=status]').dataset.state === 'live'", 'relay did not render live');
      await evaluate("document.querySelector('details').open = true");
      await waitFor("document.querySelector('.relay-layers caption') ? true : null", 'layer table did not render');
      assert.equal(await evaluate("document.querySelector('.relay-layers caption').innerText"), 'Layer details',
        'selection table caption must name the extra layer details instead of repeating the selection label');
      await post('uncertain', { error: 'Figma context changed during relay', diagnostics: { reason: 'context-mismatch' } });
      await waitFor("document.querySelector('.relay-heading [role=status]').dataset.state === 'uncertain'", 'relay did not render uncertain');
      assert.equal(await pill(), 'Unconfirmed', 'uncertain pill must name the state');
      assert.equal(await heading(), 'Check the latest state in Codex', 'uncertain heading must say what to do instead of repeating the pill');
      assert.match(await evaluate("document.querySelector('.relay-caption').innerText"), /file, page, or user changed/,
        'context mismatch must have its own diagnostic caption');
    });
  },
};

const outcomes = await Promise.allSettled(activeCriteria.map(async (name) => {
  await checks[name]();
  return name;
}));
const failed = outcomes.find(outcome => outcome.status === 'rejected');
if (failed) throw failed.reason;
for (const { value: name } of outcomes) console.log('ok ' + name);
