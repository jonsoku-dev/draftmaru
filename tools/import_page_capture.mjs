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

const besideThis = name => readFile(path.join(path.dirname(fileURLToPath(import.meta.url)), name), 'utf8');
const PAGE_FUNCTIONS = await besideThis('import_page_functions.js');
/** The script that calls one of these functions in the page and leaves no name there. */
const call = (name, ...args) => `(() => {${PAGE_FUNCTIONS};return ${name}(${args.map(arg => JSON.stringify(arg)).join(',')});})()`;
// A question box of the page would wait for an answer that nobody gives.
const NO_DIALOGS = 'window.alert = () => {}; window.confirm = () => false; window.prompt = () => null;';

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
  const source = await besideThis('web_design_capture.js');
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
    let clip = await evaluate(call('isolate', id, box));
    // With a density of 2 Chrome draws only a quarter of a page from another site.
    if (clip && density !== (clip.embedded ? 1 : DENSITY)) {
      await command('Emulation.setDeviceMetricsOverride', { width, height: HEIGHT, deviceScaleFactor: density = clip.embedded ? 1 : DENSITY, mobile: false });
      // The pictures of the page can load again in another size.
      await evaluate(call('picturesReady'));
      clip = await evaluate(call('isolate', id, box));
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
        const now = await evaluate(call('readState')).catch(error => { if (error.chromiumTimeoutMethod) throw error; return null; });
        same = now && now === last ? same + 1 : 0;
        if (same === STILL || same >= 3 && now.includes('"complete"')) break;
        last = now;
        await pause(400);
      }
    };
    await command('Emulation.setDeviceMetricsOverride', { width, height: HEIGHT, deviceScaleFactor: DENSITY, mobile: false });
    await command('Emulation.setScrollbarsHidden', { hidden: true });
    await command('Page.enable');
    await command('Page.addScriptToEvaluateOnNewDocument', { source: NO_DIALOGS });
    const { errorText } = await command('Page.navigate', { url: options.url });
    if (/INVALID_AUTH_CREDENTIALS/.test(errorText)) return { blocked: signIn(asked) };
    if (/HTTP_RESPONSE_CODE_FAILURE/.test(errorText)) return { blocked: `${asked.host} answered with an error instead of the page. Many sites refuse a browser that a program controls.` };
    if (errorText) throw Error(`${asked.host} could not be opened (${errorText.replace('net::', '')}).`);
    await settle(30);
    const facts = await evaluate(call('readPage'));
    const wrong = wrongPage(facts, asked);
    if (wrong) return { blocked: wrong };
    const whole = options.extent === 'document', scrollAndMeasure = async () => {
      if (whole) await evaluate(call('scrollThrough'));
      await settle(15);
      return measure(page, options);
    };
    let capture = await scrollAndMeasure();
    // Once the window can scroll a locked page, its pictures load and its sections show like those of any other page.
    if (whole && capture.screen.layout.height > await evaluate('document.documentElement.scrollHeight') && await evaluate(call('unlock', capture.screen.layout.height))) capture = await scrollAndMeasure();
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
