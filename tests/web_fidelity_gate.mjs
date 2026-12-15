import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { chromiumBinary, until, withChromiumPage } from '../tools/chromium_pipe.mjs';

const capture = readFileSync(new URL('../tools/web_design_capture.js', import.meta.url), 'utf8');
const marker = 'Verified content below the fold';
const html = '<main style="height:1900px;position:relative"><p style="position:absolute;top:1750px">'
  + marker + '</p></main>';
const url = 'data:text/html;charset=utf-8,' + encodeURIComponent(html);

await withChromiumPage(chromiumBinary(), async ({ command, evaluate }) => {
  await command('Emulation.setDeviceMetricsOverride', { width: 1280, height: 720, deviceScaleFactor: 1, mobile: false });
  await command('Page.navigate', { url });
  await until(() => evaluate('document.readyState === "complete"'), Date.now() + 10000, 'fixture never loaded');
  const whole = await evaluate('(() => {' + capture + '; return captureWebDesign({screenId:"WEB-gate"});})()');
  assert.equal(whole.extent, 'document', 'Default web import must include the document below the viewport');
  assert.ok(whole.coverage.complete && whole.screen.layout.height >= 1900);
  assert.ok(whole.screen.elements.some(item => item.text?.characters === marker));
  const first = await evaluate('(() => {' + capture + '; return captureWebDesign({screenId:"WEB-gate",extent:"viewport"});})()');
  assert.equal(first.screen.layout.height, 720);
  assert.ok(!first.screen.elements.some(item => item.text?.characters === marker));
});
