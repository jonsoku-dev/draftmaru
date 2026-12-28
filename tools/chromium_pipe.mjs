// Private headless Chromium driven over --remote-debugging-pipe. Shared by the web capture CLIs.
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, rm, rmdir } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { setTimeout as pause } from 'node:timers/promises';

const DEFAULT_COMMAND_TIMEOUT_MS = 20000;
const DEFAULT_STARTUP_TIMEOUT_MS = 10000;
const STARTUP_ATTEMPTS = 3;
const STDERR_TAIL_LIMIT = 4096;
const STDERR_LOG_LIMIT = 240;
const STOP_SIGNALS = ['SIGINT', 'SIGTERM', 'SIGHUP'];

function connect(proc, defaultTimeoutMs = DEFAULT_COMMAND_TIMEOUT_MS) {
  let seq = 0;
  let buf = '';
  const requests = new Map();
  proc.stdio[3].on('error', () => {});
  proc.stdio[4].on('error', () => {});
  proc.stdio[4].setEncoding('utf8').on('data', chunk => {
    buf += chunk;
    let i;
    while ((i = buf.indexOf('\0')) >= 0) {
      const msg = JSON.parse(buf.slice(0, i));
      buf = buf.slice(i + 1);
      const pending = requests.get(msg.id);
      if (pending) {
        requests.delete(msg.id);
        clearTimeout(pending.timer);
        if (msg.error) pending.reject(Error(msg.error.message));
        else pending.resolve(msg.result);
      }
    }
  });
  function abort(error) {
    // After a stop signal the process ends with that signal, not with an error about the browser.
    if (proc.stopping) return;
    for (const { reject, timer } of requests.values()) { clearTimeout(timer); reject(error); }
    requests.clear();
  }
  proc.on('error', abort);
  proc.once('exit', () => abort(Error('Chromium exited before capture completed')));
  return (method, params = {}, sessionId, timeoutMs = defaultTimeoutMs) => new Promise((resolve, reject) => {
    if (proc.stopping) return;
    const id = ++seq;
    const timer = setTimeout(() => {
      requests.delete(id);
      const error = Error('Chromium timed out at ' + method);
      error.chromiumTimeoutMethod = method;
      reject(error);
    }, timeoutMs);
    if (proc.exitCode !== null || proc.signalCode !== null || proc.stdio[3].destroyed) {
      clearTimeout(timer);
      reject(Error('Chromium is no longer running'));
      return;
    }
    requests.set(id, { resolve, reject, timer });
    proc.stdio[3].write(JSON.stringify({ id, method, params, sessionId }) + '\0');
  });
}

async function waitForExit(proc, ms) {
  if (proc.exitCode !== null || proc.signalCode !== null) return true;
  const ac = new AbortController();
  try {
    await Promise.race([
      new Promise(resolve => proc.once('exit', resolve)),
      pause(ms, undefined, { signal: ac.signal }).catch(() => {}),
    ]);
  } finally {
    ac.abort();
  }
  return proc.exitCode !== null || proc.signalCode !== null;
}

async function closeBrowser(proc, send, profile, { graceful = true } = {}) {
  try {
    if (graceful) await send('Browser.close').catch(() => {});
    if (graceful) {
      if (!(await waitForExit(proc, 2000))) {
        proc.kill();
        await waitForExit(proc, 500);
      }
    } else if (proc.exitCode === null && proc.signalCode === null) {
      proc.kill();
      await waitForExit(proc, 200);
    }
    if (proc.exitCode === null && proc.signalCode === null) {
      proc.kill('SIGKILL');
      await waitForExit(proc, 500);
    }
  } finally {
    for (const stream of [proc.stderr, proc.stdio[3], proc.stdio[4]]) {
      try { stream?.destroy(); } catch {}
    }
    try { await rm(profile, { recursive: true, force: true, maxRetries: 3, retryDelay: 150 }); }
    finally { openBrowsers.delete(proc); if (!openBrowsers.size) for (const signal of STOP_SIGNALS) process.off(signal, stopAll); }
  }
}

// A stop signal ends Node at once, so remove every open browser and its profile first. A second signal does not wait.
const openBrowsers = new Map();
function stopAll(signal) {
  for (const name of STOP_SIGNALS) process.off(name, stopAll);
  const closing = [...openBrowsers].map(([proc, { send, profile }]) => {
    proc.stopping = true;
    return closeBrowser(proc, send, profile, { graceful: false }).catch(() => {});
  });
  Promise.all(closing).then(() => process.kill(process.pid, signal));
}

/** The folder for the profile. A socket path has at most 107 bytes on Linux, and Chromium puts a socket into the profile. */
export function profileFolder(temporary = os.tmpdir(), platform = process.platform) {
  return platform === 'linux' && Buffer.byteLength(path.join(temporary, 'draftmaru-chromium-XXXXXX')) > 62 ? '/tmp' : temporary;
}

export function chromiumBinary(explicit) {
  const binary = explicit || process.env.CHROME_BIN ||
    ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/chromium', '/usr/bin/google-chrome',
     process.env.PROGRAMFILES && path.join(process.env.PROGRAMFILES, 'Google/Chrome/Application/chrome.exe')].filter(Boolean).find(existsSync);
  if (!binary) throw Error('Specify the installed Chromium executable with --chrome');
  return binary;
}

async function launchPage(binary, { darkMode, startupTimeoutMs, commandTimeoutMs }) {
  const profile = await mkdtemp(path.join(profileFolder(), 'draftmaru-chromium-'));
  // MacAppCodeSignClone hard-links the installed Chrome into a temp folder; its cleanup can kill another start.
  // The profile is thrown away, so the browser must not ask for the user's keychain.
  // On Linux, a swipe to the right goes back in the history and leaves the page under test.
  // A browser that is stopped there leaves its socket and downloads in the temp folder, so that folder is in the profile.
  const proc = spawn(binary, ['--headless=new', '--use-mock-keychain', '--password-store=basic', '--disable-features=MacAppCodeSignClone,OverscrollHistoryNavigation',
    '--remote-debugging-pipe', '--no-first-run', '--no-default-browser-check', ...(darkMode ? ['--force-dark-mode'] : []), '--user-data-dir=' + profile, 'about:blank'],
    { stdio: ['ignore', 'ignore', 'pipe', 'pipe', 'pipe'], env: process.platform === 'linux' ? { ...process.env, TMPDIR: profile } : process.env });
  let stderrTail = '';
  proc.stderr.setEncoding('utf8');
  proc.stderr.on('error', () => {});
  proc.stderr.on('data', chunk => {
    stderrTail = (stderrTail + chunk).slice(-STDERR_TAIL_LIMIT);
  });
  const send = connect(proc, commandTimeoutMs);
  if (!openBrowsers.size) for (const signal of STOP_SIGNALS) process.on(signal, stopAll);
  openBrowsers.set(proc, { send, profile });
  const startupSend = (method, params = {}, sessionId) => send(method, params, sessionId, startupTimeoutMs);
  try {
    const { targetId } = await startupSend('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await startupSend('Target.attachToTarget', { targetId, flatten: true });
    const { product } = await startupSend('Browser.getVersion');
    await startupSend('Page.getFrameTree', {}, sessionId);
    // A page under test can start a download; Chrome would put it in the user's own Downloads folder.
    await startupSend('Browser.setDownloadBehavior', { behavior: 'deny' });
    const command = (method, params) => send(method, params, sessionId);
    const evaluate = async expression => {
      const result = await command('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
      if (result.exceptionDetails) throw Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
      return result.result.value;
    };
    return { proc, send, profile, command, evaluate, product };
  } catch (error) {
    try {
      await closeBrowser(proc, send, profile, { graceful: false });
    } catch (cleanupError) {
      const code = cleanupError?.code ? `${cleanupError.code}: ` : '';
      error.chromiumCleanupError = `${code}${cleanupError?.message || cleanupError} (${profile})`;
    }
    error.chromiumStderrTail = stderrTail;
    throw error;
  }
}

/** Run `body` with one attached page in a throwaway profile; the browser and profile are always removed. */
export async function withChromiumPage(
  binary,
  body,
  { darkMode = false, startupTimeoutMs = DEFAULT_STARTUP_TIMEOUT_MS, commandTimeoutMs = DEFAULT_COMMAND_TIMEOUT_MS } = {}
) {
  let page;
  for (let attempt = 1; attempt <= STARTUP_ATTEMPTS; attempt += 1) {
    try {
      page = await launchPage(binary, { darkMode, startupTimeoutMs, commandTimeoutMs });
      break;
    } catch (error) {
      const cleanupNote = error?.chromiumCleanupError
        ? ` (cleanup failed: ${error.chromiumCleanupError.replace(/\s+/g, ' ').slice(0, 200)})`
        : '';
      if (!error?.chromiumTimeoutMethod || attempt === STARTUP_ATTEMPTS) {
        if (cleanupNote) {
          process.stderr.write(`[chromium_pipe] startup attempt ${attempt}/${STARTUP_ATTEMPTS} failed${cleanupNote}\n`);
        }
        throw error;
      }
      const tail = (error.chromiumStderrTail || '').trim().replace(/\s+/g, ' ').slice(-STDERR_LOG_LIMIT);
      process.stderr.write(
        `[chromium_pipe] startup attempt ${attempt}/${STARTUP_ATTEMPTS} timed out at ${error.chromiumTimeoutMethod}; restarting`
        + (tail ? ` (stderr: ${tail})` : '')
        + cleanupNote + '\n'
      );
    }
  }
  try {
    return await body({ command: page.command, evaluate: page.evaluate, product: page.product });
  } finally {
    await closeBrowser(page.proc, page.send, page.profile, { graceful: true });
  }
}

/** Run `body` with a new folder. After a failure an empty folder goes away, so the same command can run again; evidence stays. */
export async function withNewFolder(folder, body) {
  await mkdir(folder, { mode: 0o700 });
  try {
    return await body();
  } catch (error) {
    await rmdir(folder).catch(() => {});
    throw error;
  }
}

// The captured layer that has the box of a control. With a 1 px line, the wrapper of a control has almost the same box: the closest one counts.
export function controlLayer(elements, rect) {
  const off = ({ box }) => Math.max(...['x', 'y', 'width', 'height'].map(key => Math.abs(box[key] - rect[key])));
  const [layer, ...others] = elements.filter(element => off(element) <= 1).sort((a, b) => off(a) - off(b));
  return layer && others.every(other => other.path.includes(layer.id) || layer.path.includes(other.id)) ? layer : null;
}

export async function until(read, end, error) {
  while (Date.now() < end) {
    const value = await read();
    if (value) return value;
    await pause(90);
  }
  throw Error(error);
}
