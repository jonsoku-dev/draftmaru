// Open one page in the private headless browser, measure it and save the pictures that the browser already loaded.
// tools/import_page.py runs this file and prints the result for the user.
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { createInterface } from 'node:readline';
import { setTimeout as pause } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { chromiumBinary, withChromiumPage } from './chromium_pipe.mjs';

const HEIGHT = 900;
const DENSITY = 2;
const COMMAND_MS = 120000;
const SHOT_MS = 12000; // All pictures of areas together.
const STILL = 20; // So many looks without a change, 400 ms apart, end the wait for a file that never comes.
const DOWNLOAD_MS = 10000; // One picture that the browser does not have.
const PAINT_MS = 20000; // One picture of the page. The browser draws nothing while a style sheet does not come.
const EXTENSIONS = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/svg+xml': 'svg', 'image/webp': 'webp', 'image/avif': 'avif', 'image/gif': 'gif' };

/* The functions up to `isolate` run inside the page. */

function readState() {
  return JSON.stringify([document.readyState, performance.getEntriesByType('resource').length, document.getElementsByTagName('*').length,
    document.documentElement.scrollHeight, [...document.images].filter(image => image.loading !== 'lazy' && !image.complete).length,
    document.getAnimations().filter(item => item.playState === 'running' && item.effect?.getComputedTiming().iterations !== Infinity).length]);
}

/** A question box of the page would wait for an answer that nobody gives. */
function closeDialogs() {
  window.alert = () => {};
  window.confirm = () => false;
  window.prompt = () => null;
}

function readPage() {
  const shown = el => el.getClientRects().length > 0 && getComputedStyle(el).visibility === 'visible';
  const count = selector => [...document.querySelectorAll(selector)].filter(shown).length;
  const text = document.body?.innerText?.trim() || '';
  const floating = el => ['fixed', 'sticky'].includes(getComputedStyle(el).position) || el.matches('dialog,[role=dialog],[aria-modal=true]');
  const cookies = /cookie|consent|gdpr|쿠키|クッキー/i;
  const asksForCookies = el => cookies.test(el.innerText || '') && [...el.querySelectorAll('button,a,[role=button]')].some(shown);
  // Many sites take the question from another one, as an embedded page.
  const embedsQuestion = frame => shown(frame) && frame.offsetWidth > 200 && frame.offsetHeight > 60 && cookies.test([frame.title, frame.name, frame.id, frame.src].join(' '));
  return {
    href: location.href, title: document.title, contentType: document.contentType, textLength: text.length, start: text.slice(0, 3000),
    status: performance.getEntriesByType('navigation')[0]?.responseStatus || 0,
    password: count('input[type=password]') > 0, account: count('input[type=email],input[autocomplete*=username],input[name*=user i],input[name*=email i],input[name*=login i],input[name=identifier]') > 0,
    fields: count('input:not([type=hidden],[type=submit],[type=button],[type=image]),select,textarea'), content: count('h1,h2,h3,img,video,canvas'),
    check: Boolean(document.querySelector('#challenge-form,#px-captcha')),
    // The small badge at the edge of a page is no question.
    captcha: [...document.querySelectorAll('iframe[src*="challenges.cloudflare.com"],iframe[src*="captcha"]')].some(frame => !frame.closest('.grecaptcha-badge')),
    cookies: [...document.querySelectorAll('iframe')].some(embedsQuestion) || [...document.querySelectorAll('body *')].some(el => floating(el) && shown(el) && asksForCookies(el)),
  };
}

/** Scroll through the page once, so that it loads and shows everything, and keep what it shows only while it is on the screen. */
async function scrollThrough() {
  const wait = ms => new Promise(done => setTimeout(done, ms));
  let area = null, tall = document.documentElement.scrollHeight;
  // In an app, or behind an open box, another element than the window holds the content.
  if (tall <= innerHeight * 1.5) for (const el of document.querySelectorAll('body,body *')) {
    if (el.scrollHeight > tall && el.clientWidth >= innerWidth / 2 && el.clientHeight >= innerHeight / 2 && getComputedStyle(el).overflowY !== 'visible') { area = el; tall = el.scrollHeight; }
  }
  const go = top => (area || window).scrollTo({ top, behavior: 'instant' }), start = area?.scrollTop || 0;
  const faded = el => { const style = getComputedStyle(el); return Number(style.opacity) < .1 || style.visibility === 'hidden'; };
  const hidden = new Set(), seen = new Map(), all = () => document.querySelectorAll('body *');
  const settle = () => { for (const item of document.getAnimations()) if (item.timeline === document.timeline) try { item.finish(); } catch {} }; // One without an end stays.
  for (const el of all()) if (faded(el)) hidden.add(el);
  for (let y = 0; y < Math.min(tall, 32768); y += innerHeight * .8) {
    go(y);
    await wait(120);
    settle();
    for (const el of all()) {
      if (faded(el)) { hidden.add(el); continue; }
      const { top, bottom } = hidden.has(el) ? el.getBoundingClientRect() : {};
      if (bottom > 0 && top < innerHeight) {
        const { opacity, transform, translate, scale, filter, clipPath } = getComputedStyle(el);
        if (Number(opacity) >= Number(seen.get(el)?.opacity || 0)) seen.set(el, { opacity, transform, translate, scale, filter, 'clip-path': clipPath });
      }
    }
  }
  go(start);
  await wait(200);
  settle();
  // A section can follow the scroll position from its first to its last pixel on the screen. The whole way in is what a reader sees.
  const moved = [];
  for (const item of document.getAnimations()) {
    const { timeline, effect } = item, target = effect?.target;
    if (typeof ViewTimeline !== 'function' || !(timeline instanceof ViewTimeline) || !target || !['block', 'y'].includes(timeline.axis)) continue;
    const { top } = target.getBoundingClientRect(), opacity = () => Number(getComputedStyle(target, effect.pseudoElement).opacity), before = opacity();
    if (top < innerHeight / 2 && before >= .5) continue; // The first screen stays as it is.
    item.pause();
    const looks = [100, 75, 50, 25, 0].map(share => { item.currentTime = CSS.percent(share); return [opacity(), share]; }), best = Math.max(...looks.map(([value]) => value));
    // Without a change of the opacity it is a movement around the place that the element has in the middle of the window.
    item.currentTime = CSS.percent(looks.every(([value]) => value === before) && item.rangeStart === 'normal' ? 50 : looks.find(([value]) => value === best)[1]);
    moved.push(item);
  }
  // As plain styles, because the browser can start such an animation again when it takes a picture of the page.
  const fixed = moved.filter(item => { try { item.commitStyles(); return true; } catch { return false; } }); // Not ::before and ::after.
  for (const item of fixed) item.effect.target.style.setProperty('animation', 'none', 'important');
  // A button that floats over the page comes and goes with the scroll position, and the slides of a carousel take turns.
  const floats = el => { for (let up = el; up; up = up.parentElement) if (['fixed', 'sticky'].includes(getComputedStyle(up).position)) return true; return false; };
  const covered = el => {
    const own = el.getBoundingClientRect();
    return [...el.parentElement.children].some(other => {
      const box = other.getBoundingClientRect();
      return other !== el && !faded(other) && Math.min(own.right, box.right) - Math.max(own.left, box.left) > 1 && Math.min(own.bottom, box.bottom) - Math.max(own.top, box.top) > 1;
    });
  };
  for (const [el, look] of seen) {
    if (!el.isConnected || !faded(el) || el.getBoundingClientRect().top < innerHeight / 2 || floats(el) || covered(el)) continue;
    for (const [name, value] of Object.entries({ ...look, visibility: 'visible', transition: 'none' })) el.style.setProperty(name, value, 'important');
  }
  // The fonts never count as ready while the page waits for a file that does not come.
  await Promise.race([document.fonts.ready, wait(3000)]);
}

/** Let the window scroll a page that an open box has locked. True when the whole page can be seen then. */
function unlock(height) {
  const boxes = [document.documentElement, document.body], old = boxes.map(box => box.style.cssText);
  for (const { style } of boxes) { style.setProperty('position', 'static', 'important'); style.setProperty('overflow', 'visible', 'important'); }
  if (document.documentElement.scrollHeight >= height - 1) return true;
  boxes.forEach((box, index) => { box.style.cssText = old[index]; });
  return false;
}

function picturesReady() {
  const loading = [...document.images].filter(image => !image.complete && image.loading !== 'lazy');
  return Promise.race([Promise.all(loading.map(image => image.decode().catch(() => {}))), new Promise(done => setTimeout(done, 1500))]).then(() => {});
}

/** Show only the element behind this layer, so that nothing over it or under it gets into its picture. Returns where the layer lies now, or null. */
async function isolate(id, box) {
  // A picture behind an element has layers of its own for the text and the children in front of it. Parts of ::before have no element.
  const [, owner, part] = /^(el-\d+)(-control|-(?:background|mask)-\d+)?$/.exec(id) || [], { el, own } = window.draftmaruLayers.get(owner) || {};
  if (!el || el.tagName === 'IMG' && !el.naturalWidth || el.tagName === 'VIDEO' && el.readyState < 2 && !el.poster) return null;
  if (!window.draftmaruShown) {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(`*:not([data-draftmaru-shown],[data-draftmaru-shown] *),[data-draftmaru-shown=behind] *,[data-draftmaru-shown=behind]::before,[data-draftmaru-shown=behind]::after{visibility:hidden!important}
      [data-draftmaru-shown=behind]{-webkit-text-fill-color:transparent!important;text-shadow:none!important}html,body{background:none!important}
      :has([data-draftmaru-shown]),[data-draftmaru-shown=behind]{opacity:1!important;filter:none!important;transition:none!important}`); // The frames around the picture have these.
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
  }
  window.draftmaruShown?.removeAttribute('data-draftmaru-shown');
  window.draftmaruShown?.style.removeProperty('visibility');
  window.draftmaruShown = el;
  el.setAttribute('data-draftmaru-shown', part && part !== '-control' ? 'behind' : '');
  el.style.setProperty('visibility', 'visible', 'important');
  el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  await new Promise(done => setTimeout(done, 200));
  const now = el.getBoundingClientRect();
  if (Math.abs(now.width - own.width) > 1 || Math.abs(now.height - own.height) > 1) return null;
  return { x: now.x + scrollX + box.x - own.x, y: now.y + scrollY + box.y - own.y, embedded: /^(?:IFRAME|OBJECT|EMBED)$/.test(el.tagName) };
}

/* From here on the code runs in Node. */

const call = (fn, ...args) => `(${fn})(${args.map(arg => JSON.stringify(arg)).join(',')})`;

function pictureType(bytes, type) {
  if (bytes.subarray(0, 4).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47]))) return 'image/png';
  if (bytes.subarray(0, 3).equals(Buffer.from([0xff, 0xd8, 0xff]))) return 'image/jpeg';
  if (bytes.subarray(0, 4).toString() === 'RIFF' && bytes.subarray(8, 12).toString() === 'WEBP') return 'image/webp';
  if (/svg/.test(type) || /^\s*(?:<\?xml[^>]*>\s*)?(?:<!--[^]*?-->\s*)*(?:<!DOCTYPE[^>]*>\s*)?<svg[\s>]/i.test(bytes.subarray(0, 2000).toString())) return 'image/svg+xml';
  if (/^avi[fs]/.test(bytes.subarray(8, 12).toString())) return 'image/avif';
  return 'image/gif'; // Or any other type. The graph step reads the picture itself and draws it anew.
}

const signIn = at => `The page asks for a sign-in (${at.origin}${at.pathname}). Draftmaru does not sign in.`;

/** Why the page is not the content that was asked for, or null. Nothing here clicks, signs in or gets around a check. */
function wrongPage(page, asked) {
  const at = new URL(page.href), moved = at.host !== asked.host || at.pathname !== asked.pathname, short = page.textLength < 1500;
  if (!/html/.test(page.contentType)) return `This address is a file of the type ${page.contentType}, not a web page.`;
  // A contact or sign-up form also carries a captcha, so only a page without content of its own is a check.
  if (short && (page.check || !page.fields && /^(?:just a moment|attention required|access denied|pardon our interruption|security check)[\s.…!]*(?:$|\|)/i.test(page.title.trim())
      || page.fields < 2 && /(?:verify|confirm|prove) (?:that )?you(?:['’]| a)re (?:a )?(?:human|real person)|prove your humanity|are you a (?:robot|human)|unusual traffic from your|checking your browser before|not a robot/i.test(page.start)
      || page.captcha && !page.fields && page.content < 2))
    return `${at.host} shows a bot check instead of the page. Draftmaru does not get around it.`;
  if (page.status === 401) return signIn(at);
  if (page.status >= 400) return `${at.host} answered with the error ${page.status} instead of the page.${[403, 429].includes(page.status) ? ' Many sites refuse a browser that a program controls.' : ''}`;
  if (moved && /(?:^|[./])consent[./]/i.test(at.host + at.pathname) && /cookie|쿠키|クッキー/i.test(page.start)) return `${at.host} shows a cookie question instead of the page. Draftmaru does not answer it.`;
  const named = /(?:^|[./_-])(?:log-?in|sign-?in|sso|auth)(?:[./_-]|$)/i.test(at.host + at.pathname);
  if (moved && (page.password && (named || short) || named && (page.account || /\b(?:log|sign)[ -]?in\b|로그인|ログイン/i.test(page.title))))
    return signIn(at) + ' If you want this page itself, import that address.';
  return null;
}

async function measure({ evaluate }, options) {
  const source = await readFile(path.join(path.dirname(fileURLToPath(import.meta.url)), 'web_design_capture.js'), 'utf8');
  try {
    return await evaluate(`(() => {${source};window.draftmaruLayers = new Map();
      return captureWebDesign({...${JSON.stringify({ screenId: options.id, extent: options.extent })}, onElement: (id, el, box) => draftmaruLayers.set(id, {el, own: {...box}})});})()`);
  } catch (error) { throw /layer budget/.test(error.message) ? Error('The top of this page has more layers than one import can hold.') : error; }
}

const within = (ms, work) => Promise.race([work, pause(ms, null, { ref: false }).then(() => { throw Error('it took too long'); })]);

/** The bytes of a picture from the memory of the browser. Only what is no longer there goes through its cache or the network. */
async function pictureBytes(command, frameId, url, silent) {
  try {
    const { content, base64Encoded } = await within(DOWNLOAD_MS, command('Page.getResourceContent', { frameId, url }));
    const bytes = Buffer.from(content, base64Encoded ? 'base64' : 'utf8');
    // Some sites send JPEG XL to Chrome, which Pillow cannot read. For this request they send another type.
    if (bytes.length && !/^(?:ff0a|0000000c4a584c20)/.test(bytes.toString('hex', 0, 8))) return bytes;
  } catch {}
  // After one picture without an answer, the others of that host get only a moment.
  const { host } = new URL(url), work = command('Network.loadNetworkResource', { frameId, url, options: { disableCache: false, includeCredentials: false } });
  const { resource } = await within(silent.has(host) ? DOWNLOAD_MS / 10 : DOWNLOAD_MS, work).catch(error => { silent.add(host); throw error; });
  if (!resource.success || resource.httpStatusCode >= 400) throw Error('the picture could not be loaded');
  const parts = [];
  for (let size = 0; ;) {
    const part = await command('IO.read', { handle: resource.stream });
    parts.push(Buffer.from(part.data, part.base64Encoded ? 'base64' : 'utf8'));
    if ((size += parts.at(-1).length) > 50_000_000) throw Error('the picture is larger than 50 MB');
    if (part.eof) return Buffer.concat(parts);
  }
}

async function collectPictures(command, capture) {
  const pictures = new Map(), silent = new Set(), { frameTree } = await command('Page.getFrameTree');
  for (const item of capture.images) {
    // The import needs a converter for films. The still picture of the film is enough here.
    if (item.mediaKind === 'video') { item.requestTarget = item.fallbackRequestTarget || 'video:'; delete item.fallbackRequestTarget; item.mediaKind = 'image'; }
    const target = item.requestTarget;
    if (!target || pictures.has(target)) continue;
    const picture = { target };
    pictures.set(target, picture);
    if (target === 'video:') { picture.reason = 'a video without a still picture'; continue; }
    try {
      const comma = target.indexOf(','), inline = target.startsWith('data:');
      picture.bytes = !inline ? await pictureBytes(command, frameTree.frame.id, new URL(target, capture.origin).href, silent)
        : /;base64$/i.test(target.slice(0, comma)) ? Buffer.from(decodeURIComponent(target.slice(comma + 1)), 'base64') : Buffer.from(decodeURIComponent(target.slice(comma + 1)));
      picture.type = pictureType(picture.bytes, inline ? target.slice(5).split(/[;,]/)[0] : '');
    } catch (error) { picture.reason = 'the browser did not load it'; }
  }
  return [...pictures.values()];
}

/** What the browser shows for the layers that have no other form in Figma, each alone on a transparent ground. */
async function takeShots({ command, evaluate }, wanted, width, out) {
  const taken = [], end = Date.now() + SHOT_MS;
  let density = DENSITY;
  await command('Emulation.setDefaultBackgroundColorOverride', { color: { r: 0, g: 0, b: 0, a: 0 } });
  for (const { id, box } of wanted) {
    if (Date.now() > end) break;
    let clip = await evaluate(call(isolate, id, box));
    // With a density of 2 Chrome draws only a quarter of a page from another site.
    if (clip && density !== (clip.embedded ? 1 : DENSITY)) {
      await command('Emulation.setDeviceMetricsOverride', { width, height: HEIGHT, deviceScaleFactor: density = clip.embedded ? 1 : DENSITY, mobile: false });
      // The pictures of the page can load again in another size.
      await evaluate(call(picturesReady));
      clip = await evaluate(call(isolate, id, box));
    }
    if (!clip) continue;
    const scale = Math.min(DENSITY, 2000 / Math.sqrt(box.width * box.height), 8000 / Math.max(box.width, box.height)) / density;
    const shot = await within(Math.max(1000, end - Date.now()), command('Page.captureScreenshot', { format: 'png', captureBeyondViewport: box.height > HEIGHT, clip: { x: clip.x, y: clip.y, width: box.width, height: box.height, scale } })).catch(() => null);
    if (!shot) continue;
    await writeFile(path.join(out, `${id}.png`), Buffer.from(shot.data, 'base64'), { mode: 0o600 });
    taken.push(id);
  }
  return taken;
}

/** One line from the program that started this one, or nothing when that program is gone. */
async function answer() {
  const lines = createInterface({ input: process.stdin });
  const [line] = await Promise.race([once(lines, 'line'), once(lines, 'close')]);
  lines.close();
  return line;
}

async function run(options) {
  const asked = new URL(options.url), width = Number(options.width), out = options.out;
  let binary, started = false;
  try { binary = chromiumBinary(); } catch { throw Error('Google Chrome was not found. Install it, or put the path of Chrome or Chromium into the environment variable CHROME_BIN.'); }
  const read = async page => {
    const { command, evaluate } = page;
    started = true;
    const settle = async seconds => {
      const end = Date.now() + seconds * 1000;
      for (let same = 0, last = null; Date.now() < end;) {
        // A page that goes on to another address loses its scripts for a moment.
        const now = await evaluate(call(readState)).catch(error => { if (error.chromiumTimeoutMethod) throw error; return null; });
        same = now && now === last ? same + 1 : 0;
        if (same === STILL || same >= 3 && now.includes('"complete"')) break;
        last = now;
        await pause(400);
      }
    };
    await command('Emulation.setDeviceMetricsOverride', { width, height: HEIGHT, deviceScaleFactor: DENSITY, mobile: false });
    await command('Emulation.setScrollbarsHidden', { hidden: true });
    await command('Page.enable');
    await command('Page.addScriptToEvaluateOnNewDocument', { source: call(closeDialogs) });
    const { errorText } = await command('Page.navigate', { url: options.url });
    if (/INVALID_AUTH_CREDENTIALS/.test(errorText)) return { blocked: signIn(asked) };
    if (/HTTP_RESPONSE_CODE_FAILURE/.test(errorText)) return { blocked: `${asked.host} answered with an error instead of the page. Many sites refuse a browser that a program controls.` };
    if (errorText) throw Error(`${asked.host} could not be opened (${errorText.replace('net::', '')}).`);
    await settle(30);
    const facts = await evaluate(call(readPage));
    const wrong = wrongPage(facts, asked);
    if (wrong) return { blocked: wrong };
    const whole = options.extent === 'document', scrollAndMeasure = async () => {
      if (whole) await evaluate(call(scrollThrough));
      await settle(15);
      return measure(page, options);
    };
    let capture = await scrollAndMeasure();
    // Once the window can scroll a locked page, its pictures load and its sections show like those of any other page.
    if (whole && capture.screen.layout.height > await evaluate('document.documentElement.scrollHeight') && await evaluate(call(unlock, capture.screen.layout.height))) capture = await scrollAndMeasure();
    if (!capture.screen.elements.length && !capture.images.length && !capture.canvases.length)
      return { blocked: `${asked.host} shows an empty page in the isolated browser.` };
    await mkdir(path.join(out, 'assets'), { recursive: true, mode: 0o700 });
    const { layout } = capture.screen;
    // A scroll area that the capture opened is only that tall in a window that is as tall.
    const window = height => command('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: DENSITY, mobile: false });
    const tall = Math.min(layout.height, 16384), opened = whole && tall > await evaluate('document.documentElement.scrollHeight');
    if (opened) await window(tall);
    const shot = await within(PAINT_MS, command('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true,
      clip: { x: 0, y: 0, width: layout.width, height: tall, scale: 1 / DENSITY } })).catch(() => null);
    if (shot) await writeFile(path.join(out, 'page.png'), Buffer.from(shot.data, 'base64'), { mode: 0o600 });
    if (opened) await window(HEIGHT);
    const pictures = await collectPictures(command, capture);
    const assets = [];
    for (const { target, bytes, type, reason } of pictures) {
      const row = { origin: capture.origin, requestTarget: target };
      if (!bytes) { assets.push({ ...row, status: 'unavailable', reason }); continue; }
      if (!/^(?:https?:|\/)/.test(target) || target.includes('#')) {
        // Only a picture with an address of its own can be a file in the list. The others travel inside the capture.
        for (const item of capture.images) if (item.requestTarget === target) item.requestTarget = `data:${type};base64,${bytes.toString('base64')}`;
        continue;
      }
      const sha256 = createHash('sha256').update(bytes).digest('hex'), file = `assets/${sha256}.${EXTENSIONS[type]}`;
      await writeFile(path.join(out, file), bytes, { mode: 0o600 });
      assets.push({ ...row, path: file, sha256, mimeType: type, status: 'available', ...(/^http/.test(target) ? { fetchUrl: target, fetchStatus: 200 } : {}) });
    }
    await writeFile(path.join(out, 'images.json'), JSON.stringify({ assets }, null, 2), { mode: 0o600 });
    await writeFile(path.join(out, 'capture.json'), JSON.stringify(capture), { mode: 0o600 });
    // A local file has no host.
    const found = { title: facts.title.trim() || asked.host || path.basename(fileURLToPath(asked)), address: facts.href, cookies: facts.cookies,
      unfinished: await evaluate('document.readyState !== "complete"') };
    // The page stays open until import_page.py knows which layers of it have no form in Figma.
    console.log(JSON.stringify(found));
    return takeShots(page, JSON.parse(await answer() || '[]'), width, out);
  };
  try { return await withChromiumPage(binary, read, { commandTimeoutMs: COMMAND_MS }); }
  catch (error) {
    if (!started) return { error: `The browser could not start (${error.message}).`, no_browser: true };
    if (error.chromiumTimeoutMethod) throw Error(`The page did not answer the browser for ${COMMAND_MS / 60000} minutes.`);
    throw error;
  }
}

const { values } = parseArgs({ options: Object.fromEntries(['url', 'width', 'extent', 'id', 'out'].map(key => [key, { type: 'string' }])) });
try { console.log(JSON.stringify(await run(values))); }
catch (error) { console.log(JSON.stringify({ error: error.message.split('\n')[0] })); process.exitCode = 1; }
