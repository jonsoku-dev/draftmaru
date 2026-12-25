// Open one page in the private headless browser, measure it and save the pictures that the browser already loaded.
// tools/import_page.py runs this file and prints the result for the user.
import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { setTimeout as pause } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { chromiumBinary, withChromiumPage } from './chromium_pipe.mjs';

const MAX_BYTES = 8_000_000; // One import accepts this many bytes of pictures.
const MAX_SIDE = 4096; // Figma refuses a picture with a longer side.
const MAX_FRAME = 32768; // Figma allows no taller frame, and the capture ends there.
const HEIGHT = 900;
const DENSITY = 2;
const COMMAND_MS = 120000;
const EXTENSIONS = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/svg+xml': 'svg' };

/* The functions up to `shrink` run inside the page. */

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
  const asksForCookies = el => /cookie|consent|gdpr|쿠키|クッキー/i.test(el.innerText || '') && [...el.querySelectorAll('button,a,[role=button]')].some(shown);
  return {
    href: location.href, title: document.title, contentType: document.contentType, textLength: text.length, start: text.slice(0, 3000),
    status: performance.getEntriesByType('navigation')[0]?.responseStatus || 0,
    password: count('input[type=password]') > 0, account: count('input[type=email],input[autocomplete*=username],input[name*=user i],input[name*=email i],input[name*=login i],input[name=identifier]') > 0,
    fields: count('input:not([type=hidden],[type=submit],[type=button],[type=image]),select,textarea'), content: count('h1,h2,h3,img,video,canvas'),
    check: Boolean(document.querySelector('#challenge-form,#px-captcha')),
    captcha: Boolean(document.querySelector('iframe[src*="challenges.cloudflare.com"],iframe[src*="captcha"]')),
    cookies: [...document.querySelectorAll('body *')].some(el => floating(el) && shown(el) && asksForCookies(el)),
  };
}

async function scrollThrough() {
  const end = Math.min(document.documentElement.scrollHeight, 32768);
  for (let y = 0; y < end; y += innerHeight * .8) {
    scrollTo({ top: y, behavior: 'instant' });
    await new Promise(done => setTimeout(done, 120));
  }
  scrollTo({ top: 0, behavior: 'instant' });
  await document.fonts.ready;
}

/** Measure the page down to `bottom`. The capture reads innerHeight for the height of a viewport capture; the layout does not change. */
function captureTop(options, bottom, whole) {
  const real = Object.getOwnPropertyDescriptor(window, 'innerHeight'), height = innerHeight;
  window.innerHeight = bottom;
  try {
    const result = captureWebDesign(options);
    result.viewport.height = height;
    if (whole) {
      const reasons = result.coverage.reasons.filter(reason => reason !== 'viewport extent requested');
      Object.assign(result.coverage, { requestedExtent: 'document', reasons: ['the page has more layers than one screen can hold', ...reasons].slice(0, 16) });
    }
    return result;
  } finally { Object.defineProperty(window, 'innerHeight', real); }
}

/** Decode a picture, and draw it again when Figma cannot take its type or size, or when it has more pixels than `density` needs. */
async function redraw(base64, type, boxes, density, maxSide) {
  const bytes = Uint8Array.from(atob(base64), letter => letter.charCodeAt(0));
  const bitmap = await createImageBitmap(new Blob([bytes], { type }));
  const needed = density ? Math.max(...boxes.map(box => Math.max(box.width / bitmap.width, box.height / bitmap.height))) * density : 1;
  const scale = Math.min(1, needed, maxSide / Math.max(bitmap.width, bitmap.height));
  const keeps = ['image/png', 'image/jpeg'].includes(type); // Figma takes no WebP and no AVIF.
  if (keeps && scale === 1 && !density) return null;
  const canvas = new OffscreenCanvas(Math.max(1, Math.round(bitmap.width * scale)), Math.max(1, Math.round(bitmap.height * scale)));
  const context = canvas.getContext('2d');
  context.imageSmoothingQuality = 'high';
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
  let clear = false;
  for (let i = 3; i < pixels.length && !clear; i += 4) clear = pixels[i] < 255;
  const blob = await canvas.convertToBlob(clear ? { type: 'image/png' } : { type: 'image/jpeg', quality: .9 });
  if (keeps && scale === 1 && blob.size >= bytes.length) return null;
  const url = await new Promise(done => { const reader = new FileReader(); reader.onload = () => done(reader.result); reader.readAsDataURL(blob); });
  return { type: blob.type, base64: url.slice(url.indexOf(',') + 1) };
}

/* From here on the code runs in Node. */

const call = (fn, ...args) => `(${fn})(${args.map(arg => JSON.stringify(arg)).join(',')})`;

function pictureType(bytes, type) {
  if (bytes.subarray(0, 4).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47]))) return 'image/png';
  if (bytes.subarray(0, 3).equals(Buffer.from([0xff, 0xd8, 0xff]))) return 'image/jpeg';
  if (bytes.subarray(0, 4).toString() === 'RIFF' && bytes.subarray(8, 12).toString() === 'WEBP') return 'image/webp';
  if (/svg/.test(type) || /^\s*(?:<\?xml[^>]*>\s*)?(?:<!--[^]*?-->\s*)*(?:<!DOCTYPE[^>]*>\s*)?<svg[\s>]/i.test(bytes.subarray(0, 2000).toString())) return 'image/svg+xml';
  return type || 'image/gif';
}

/** Why the page is not the content that was asked for, or null. Nothing here clicks, signs in or gets around a check. */
function wrongPage(page, asked) {
  const at = new URL(page.href), moved = at.host !== asked.host || at.pathname !== asked.pathname, short = page.textLength < 1500;
  if (!/html/.test(page.contentType)) return `This address is a file of the type ${page.contentType}, not a web page.`;
  // A contact or sign-up form also carries a captcha, so only a page without content of its own is a check.
  if (short && (page.check || !page.fields && /^(?:just a moment|attention required|access denied|pardon our interruption|security check)[\s.…!]*(?:$|\|)/i.test(page.title.trim())
      || page.fields < 2 && /verify (?:that )?you are (?:a )?human|are you a (?:robot|human)|unusual traffic from your|checking your browser before|not a robot/i.test(page.start)
      || page.captcha && !page.fields && !page.content))
    return `${at.host} shows a bot check instead of the page. Draftmaru does not get around it.`;
  if (page.status >= 400) return `${at.host} answered with the error ${page.status} instead of the page.${[403, 429].includes(page.status) ? ' Many sites refuse a browser that a program controls.' : ''}`;
  if (moved && /(?:^|[./])consent[./]/i.test(at.host + at.pathname) && /cookie|쿠키|クッキー/i.test(page.start)) return `${at.host} shows a cookie question instead of the page. Draftmaru does not answer it.`;
  const named = /(?:^|[./_-])(?:log-?in|sign-?in|sso|auth)(?:[./_-]|$)/i.test(at.host + at.pathname);
  if (moved && (page.password && (named || short) || named && (page.account || /\b(?:log|sign)[ -]?in\b|로그인|ログイン/i.test(page.title))))
    return `The page asks for a sign-in (${at.origin}${at.pathname}). Draftmaru does not sign in. If you want this page itself, import that address.`;
  return null;
}

async function measure({ evaluate }, options, extent) {
  const source = await readFile(path.join(path.dirname(fileURLToPath(import.meta.url)), 'web_design_capture.js'), 'utf8');
  const run = (body) => evaluate(`(() => {${source};${body}})()`);
  const full = extent === 'document' ? await evaluate('document.documentElement.scrollHeight') : HEIGHT;
  try {
    const capture = await run(`return ${call('captureWebDesign', { screenId: options.id, extent })}`);
    return { capture, cut: full > MAX_FRAME ? { height: MAX_FRAME, full } : null };
  }
  catch (error) { if (!/layer budget/.test(error.message)) throw error; }
  // Too many layers for one screen: keep the longest top part that fits.
  const top = bottom => run(`${captureTop};return captureTop(${JSON.stringify({ screenId: options.id, extent: 'viewport' })},${bottom},${extent === 'document'})`)
    .catch(error => { if (/layer budget/.test(error.message)) return null; throw error; });
  let good = 0, bad = Math.min(full, MAX_FRAME), capture = null;
  while (bad - good > 200) {
    const middle = Math.round((good + bad) / 2), found = await top(middle);
    if (found) { good = middle; capture = found; } else bad = middle;
  }
  if (!capture) throw Error('The first screen of this page has more layers than one import can hold.');
  return { capture, cut: { height: good, full } };
}

/** The bytes of a picture from the memory of the browser. Only what is no longer there goes through its cache or the network. */
async function pictureBytes(command, frameId, url) {
  try {
    const { content, base64Encoded } = await command('Page.getResourceContent', { frameId, url });
    const bytes = Buffer.from(content, base64Encoded ? 'base64' : 'utf8');
    if (bytes.length) return bytes;
  } catch {}
  const { resource } = await command('Network.loadNetworkResource', { frameId, url, options: { disableCache: false, includeCredentials: false } });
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
  const pictures = new Map(), { frameTree } = await command('Page.getFrameTree');
  for (const item of capture.images) {
    // The import needs a converter for films. The still picture of the film is enough here.
    if (item.mediaKind === 'video') { item.requestTarget = item.fallbackRequestTarget || 'video:'; delete item.fallbackRequestTarget; item.mediaKind = 'image'; }
    const target = item.requestTarget;
    if (!target) continue;
    if (pictures.has(target)) { pictures.get(target).boxes.push(item.box); continue; }
    const picture = { target, boxes: [item.box], items: [] };
    pictures.set(target, picture);
    if (target === 'video:') { picture.reason = 'a video without a still picture'; continue; }
    try {
      const comma = target.indexOf(','), inline = target.startsWith('data:');
      picture.bytes = !inline ? await pictureBytes(command, frameTree.frame.id, new URL(target, capture.origin).href)
        : /;base64$/i.test(target.slice(0, comma)) ? Buffer.from(decodeURIComponent(target.slice(comma + 1)), 'base64') : Buffer.from(decodeURIComponent(target.slice(comma + 1)));
      picture.type = pictureType(picture.bytes, inline ? target.slice(5).split(/[;,]/)[0] : '');
    } catch (error) { picture.reason = 'the browser did not load it'; }
  }
  return [...pictures.values()];
}

/** Bring the pictures into a type and a size that Figma takes, and all of them together below the limit of one import. */
async function shrink(evaluate, pictures, room) {
  const usable = () => pictures.filter(picture => picture.bytes && picture.type !== 'image/svg+xml');
  const total = () => usable().reduce((sum, picture) => sum + picture.bytes.length, 0);
  const pass = async density => {
    for (const picture of usable()) {
      const from = picture.original ||= { bytes: picture.bytes, type: picture.type };
      try {
        const next = await evaluate(call(redraw, from.bytes.toString('base64'), from.type, picture.boxes, density, MAX_SIDE));
        if (next) Object.assign(picture, { bytes: Buffer.from(next.base64, 'base64'), type: next.type });
      } catch { delete picture.bytes; picture.reason = 'the browser cannot read this picture'; }
    }
  };
  await pass(null);
  const before = total();
  let density = null;
  for (const next of [2, 1, .5]) {
    if (total() <= room) break;
    await pass(density = next);
  }
  let dropped = 0;
  for (const picture of usable().sort((a, b) => b.bytes.length - a.bytes.length)) {
    if (total() <= room) break;
    delete picture.bytes;
    picture.reason = 'all pictures together are too large for one import';
    dropped += 1;
  }
  return { before, after: total(), density, dropped };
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
      for (let same = 0, last = null; same < 3 && Date.now() < end;) {
        // A page that goes on to another address loses its scripts for a moment.
        const now = await evaluate(call(readState)).catch(error => { if (error.chromiumTimeoutMethod) throw error; return null; });
        same = now && now === last && now.includes('"complete"') ? same + 1 : 0;
        last = now;
        await pause(400);
      }
    };
    await command('Emulation.setDeviceMetricsOverride', { width, height: HEIGHT, deviceScaleFactor: DENSITY, mobile: false });
    await command('Emulation.setScrollbarsHidden', { hidden: true });
    await command('Page.enable');
    await command('Page.addScriptToEvaluateOnNewDocument', { source: call(closeDialogs) });
    const { errorText } = await command('Page.navigate', { url: options.url });
    if (errorText) throw Error(`${asked.host} could not be opened (${errorText.replace('net::', '')}).`);
    await settle(30);
    const facts = await evaluate(call(readPage));
    const wrong = wrongPage(facts, asked);
    if (wrong) return { blocked: wrong };
    if (options.extent === 'document') await evaluate(call(scrollThrough));
    await settle(15);
    const { capture, cut } = await measure(page, options, options.extent);
    if (!capture.screen.elements.length && !capture.images.length && !capture.canvases.length)
      return { blocked: `${asked.host} shows an empty page in the isolated browser.` };
    await mkdir(path.join(out, 'assets'), { recursive: true, mode: 0o700 });
    const { layout } = capture.screen;
    const shot = await command('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true,
      clip: { x: 0, y: 0, width: layout.width, height: Math.min(layout.height, 16384), scale: 1 / DENSITY } }).catch(() => null);
    if (shot) await writeFile(path.join(out, 'page.png'), Buffer.from(shot.data, 'base64'), { mode: 0o600 });
    const pictures = await collectPictures(command, capture);
    // An empty page has no rules of its own against reading the pictures.
    await command('Page.navigate', { url: 'about:blank' });
    let room = MAX_BYTES;
    for (const { canvas } of capture.canvases) {
      const size = canvas.dataUrl ? Math.ceil(canvas.dataUrl.length * .75) : 0;
      if (size <= room - MAX_BYTES / 2) room -= size;
      else Object.assign(canvas, { status: 'unavailable', reason: 'too large for one import', dataUrl: undefined });
    }
    const sizes = await shrink(evaluate, pictures, room);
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
    return { title: facts.title.trim() || asked.host || path.basename(fileURLToPath(asked)), address: facts.href, cookies: facts.cookies, cut, pictures: sizes };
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
