const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync, spawn, spawnSync } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const ROOT = path.resolve(__dirname, '..');
const CHROMIUM_PIPE_URL = pathToFileURL(path.join(ROOT, 'tools/chromium_pipe.mjs')).href;

const FAKE_CHROME_SCRIPT = `
import fs from 'node:fs';
import net from 'node:net';

if (process.env.FAKE_CHROME_NOOP === '1') {
  process.exit(0);
}

const configPath = process.env.FAKE_CHROME_CONFIG;
if (!configPath) {
  throw Error('FAKE_CHROME_CONFIG is required');
}
const config = JSON.parse(fs.readFileSync(configPath, 'utf8'));
const counterPath = config.counterPath;
const logPath = config.logPath;

let attempt = 1;
try {
  attempt = Number(fs.readFileSync(counterPath, 'utf8').trim()) + 1;
} catch {}
fs.writeFileSync(counterPath, String(attempt));

const userDataArg = process.argv.find(arg => arg.startsWith('--user-data-dir=')) || '';
const userDataDir = userDataArg.slice('--user-data-dir='.length);

const entry = { attempt, pid: process.pid, userDataDir };
fs.appendFileSync(logPath, JSON.stringify(entry) + '\\n');

if (config.lockProfileAttempts && config.lockProfileAttempts.includes(attempt) && userDataDir) {
  const locked = userDataDir + '/locked';
  fs.mkdirSync(locked, { recursive: true });
  fs.writeFileSync(locked + '/data', 'busy');
  fs.chmodSync(locked, 0o500);
}
if (config.ignoreSigterm) {
  process.on('SIGTERM', () => {});
}
if (config.stderrLines && config.stderrLines[attempt - 1]) {
  process.stderr.write(config.stderrLines[attempt - 1] + '\\n');
}

const mode = (config.modes && config.modes[attempt - 1]) || config.defaultMode || 'ok';
// Use non-blocking pipe sockets rather than fs.createReadStream(fd: 3), whose blocking
// libuv threadpool read keeps process.exit(0) wedged until parent SIGTERM on macOS.
const input = new net.Socket({ fd: 3, readable: true, writable: false });
const output = new net.Socket({ fd: 4, readable: false, writable: true });
input.setEncoding('utf8');
input.on('error', () => {});
output.on('error', () => {});

// Keep process alive when hanging so parent timeout / kill paths are exercised.
const keepAlive = setInterval(() => {}, 60000);

let buf = '';
let seenSessionCommand = false;

function respond(id, result) {
  output.write(JSON.stringify({ id, result }) + '\\0');
}

input.on('data', chunk => {
  buf += chunk;
  let i;
  while ((i = buf.indexOf('\\0')) >= 0) {
    const msg = JSON.parse(buf.slice(0, i));
    buf = buf.slice(i + 1);
    const { id, method, sessionId } = msg;

    if (mode === 'hang-all') {
      continue;
    }
    if (mode === 'hang-first-session' && sessionId && !seenSessionCommand) {
      seenSessionCommand = true;
      continue;
    }
    if (mode === 'hang-body-method' && method === config.hangMethod) {
      continue;
    }

    if (method === 'Target.createTarget') {
      respond(id, { targetId: 'target-' + attempt });
    } else if (method === 'Target.attachToTarget') {
      respond(id, { sessionId: 'session-' + attempt });
    } else if (method === 'Browser.getVersion') {
      respond(id, { product: 'FakeChrome/' + attempt });
    } else if (method === 'Page.getFrameTree') {
      respond(id, { frameTree: { frame: { id: 'frame-' + attempt, url: 'about:blank' } } });
    } else if (method === 'Browser.setDownloadBehavior') {
      fs.writeFileSync(counterPath + '.downloads', msg.params.behavior);
      respond(id, {});
    } else if (method === 'Page.enable') {
      respond(id, {});
    } else if (method === 'Runtime.evaluate') {
      respond(id, { result: { type: 'string', value: 'ok-' + attempt } });
    } else if (method === 'Browser.close') {
      output.end(JSON.stringify({ id, result: {} }) + '\\0', () => {
        clearInterval(keepAlive);
        process.exit(0);
      });
    } else {
      respond(id, {});
    }
  }
});

input.on('end', () => {
  if (mode === 'ok') {
    clearInterval(keepAlive);
    process.exit(0);
  }
});
`;

// Reuse one warmed wrapper executable across tests so macOS syspolicyd only scans the
// freshly written script once instead of stalling the first attempt of each test.
let sharedHarness = null;

before(async () => {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'fake-chrome-harness-'));
  const scriptPath = path.join(dir, 'fake-chrome.mjs');
  const wrapperPath = path.join(dir, 'fake-chrome');
  await fsp.writeFile(scriptPath, FAKE_CHROME_SCRIPT, 'utf8');
  const wrapper = `#!/bin/sh\nexec ${JSON.stringify(process.execPath)} ${JSON.stringify(scriptPath)} "$@"\n`;
  await fsp.writeFile(wrapperPath, wrapper, { mode: 0o755 });
  execFileSync(wrapperPath, ['--noop'], {
    stdio: 'ignore',
    env: { ...process.env, FAKE_CHROME_NOOP: '1' },
  });
  sharedHarness = { dir, binary: wrapperPath };
});

after(async () => {
  if (sharedHarness) {
    await fsp.rm(sharedHarness.dir, { recursive: true, force: true });
    sharedHarness = null;
  }
});

async function makeFakeBrowser(options) {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'fake-chrome-test-'));
  const configPath = path.join(dir, 'config.json');
  const counterPath = path.join(dir, 'counter.txt');
  const logPath = path.join(dir, 'invocations.jsonl');

  await fsp.writeFile(configPath, JSON.stringify({ ...options, counterPath, logPath }), 'utf8');
  const prevConfig = process.env.FAKE_CHROME_CONFIG;
  process.env.FAKE_CHROME_CONFIG = configPath;

  return {
    dir,
    binary: sharedHarness.binary,
    readInvocations() {
      if (!fs.existsSync(logPath)) return [];
      return fs.readFileSync(logPath, 'utf8').trim().split('\n').filter(Boolean).map(line => JSON.parse(line));
    },
    async cleanup() {
      if (prevConfig === undefined) delete process.env.FAKE_CHROME_CONFIG;
      else process.env.FAKE_CHROME_CONFIG = prevConfig;
      await fsp.rm(dir, { recursive: true, force: true });
    },
  };
}

function isPidAlive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return err.code !== 'ESRCH';
  }
}

async function waitForAllDead(invocations, timeoutMs = 1500) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (invocations.every(row => !isPidAlive(row.pid))) return;
    await new Promise(resolve => setTimeout(resolve, 25));
  }
}

async function assertCleanTeardown(invocations) {
  await waitForAllDead(invocations);
  for (const row of invocations) {
    assert.equal(isPidAlive(row.pid), false, `process ${row.pid} (attempt ${row.attempt}) must not remain alive`);
    assert.equal(fs.existsSync(row.userDataDir), false, `profile ${row.userDataDir} must be removed`);
  }
}

async function captureStderr(fn) {
  const chunks = [];
  const origWrite = process.stderr.write.bind(process.stderr);
  process.stderr.write = (chunk, encoding, cb) => {
    chunks.push(typeof chunk === 'string' ? chunk : chunk.toString('utf8'));
    if (typeof encoding === 'function') encoding();
    else if (typeof cb === 'function') cb();
    return true;
  };
  try {
    const value = await fn();
    return { value, stderr: chunks.join('') };
  } catch (error) {
    error.capturedStderr = chunks.join('');
    throw error;
  } finally {
    process.stderr.write = origWrite;
  }
}

test('a page cannot put files into the Downloads folder of the user', async () => {
  const { withChromiumPage } = await import(CHROMIUM_PIPE_URL);
  const fake = await makeFakeBrowser({ modes: ['ok'] });
  try {
    const behavior = await withChromiumPage(fake.binary, () => fsp.readFile(path.join(fake.dir, 'counter.txt.downloads'), 'utf8'));
    assert.equal(behavior, 'deny');
  } finally {
    await fake.cleanup();
  }
});

test('a stopped capture ends with its signal and removes the browser and the profile', { skip: process.platform === 'win32' }, async () => {
  for (const [signal, defaultMode] of [['SIGINT', 'ok'], ['SIGTERM', 'ok'], ['SIGINT', 'hang-all']]) {
    const fake = await makeFakeBrowser({ defaultMode });
    try {
      const child = spawn(process.execPath, ['--input-type=module', '-e', `import { withChromiumPage } from ${JSON.stringify(CHROMIUM_PIPE_URL)};
        await withChromiumPage(${JSON.stringify(fake.binary)}, () => new Promise(() => setInterval(() => {}, 1000)));`], { stdio: 'ignore' });
      const exit = once(child, 'exit');
      while (!fake.readInvocations().length) await new Promise(resolve => setTimeout(resolve, 25));
      await new Promise(resolve => setTimeout(resolve, 200));
      child.kill(signal);
      assert.deepEqual(await exit, [null, signal]);
      const invocations = fake.readInvocations();
      try { await assertCleanTeardown(invocations); }
      finally { for (const row of invocations) await fsp.rm(row.userDataDir, { recursive: true, force: true }); }
    } finally {
      await fake.cleanup();
    }
  }
});

test('a stop signal removes every browser that is open, and the last one that closes gives the signal back', { skip: process.platform === 'win32' }, async () => {
  const fake = await makeFakeBrowser({ defaultMode: 'ok' });
  try {
    const child = spawn(process.execPath, ['--input-type=module', '-e', `import { withChromiumPage } from ${JSON.stringify(CHROMIUM_PIPE_URL)};
      const open = ready => withChromiumPage(${JSON.stringify(fake.binary)}, () => new Promise(done => { ready(done); setInterval(() => {}, 1000); }));
      const closing = await new Promise(ready => open(ready)); closing();
      // The coverage is saved at the exit event, which a process that a signal ends does not have.
      const kill = process.kill.bind(process);
      process.kill = (pid, signal) => { process.emit('exit', 0); return kill(pid, signal); };
      for (let left = 3; left; left -= 1) await new Promise(ready => open(ready));
      console.log('open', process.listenerCount('SIGTERM'));`], { stdio: ['ignore', 'pipe', 'ignore'] });
    const exit = once(child, 'exit'), [line] = await once(child.stdout, 'data');
    assert.equal(String(line), 'open 1\n');
    child.kill('SIGTERM');
    assert.deepEqual(await exit, [null, 'SIGTERM']);
    const invocations = fake.readInvocations();
    assert.equal(invocations.length, 4);
    try { await assertCleanTeardown(invocations); }
    finally { for (const row of invocations) await fsp.rm(row.userDataDir, { recursive: true, force: true }); }
  } finally {
    await fake.cleanup();
  }
});

test('on Linux a long temporary folder makes room for the socket of the browser', async () => {
  const { profileFolder } = await import(CHROMIUM_PIPE_URL), long = '/' + 'x'.repeat(60);
  assert.deepEqual([profileFolder('/tmp/a', 'linux'), profileFolder(long, 'linux'), profileFolder(long, 'darwin')], ['/tmp/a', '/tmp', long]);
});

test('(a) retries once when first startup hangs, runs body once, logs one stderr line, and cleans up', async () => {
  const { withChromiumPage } = await import(CHROMIUM_PIPE_URL);
  const fake = await makeFakeBrowser({
    modes: ['hang-all', 'ok'],
    stderrLines: ['fake-chrome: stuck before target', 'fake-chrome: benign noise on ok run'],
  });
  let bodyCalls = 0;
  try {
    const { value, stderr } = await captureStderr(() =>
      withChromiumPage(fake.binary, async ({ command, evaluate, product }) => {
        bodyCalls += 1;
        await command('Page.enable');
        const evalResult = await evaluate('1 + 1');
        return { product, evalResult };
      }, { startupTimeoutMs: 1200, commandTimeoutMs: 3000 })
    );
    assert.deepEqual(value, { product: 'FakeChrome/2', evalResult: 'ok-2' });
    assert.equal(bodyCalls, 1);
    const invocations = fake.readInvocations();
    assert.equal(invocations.length, 2);
    const lines = stderr.trim().split('\n').filter(Boolean);
    assert.equal(lines.length, 1, `expected 1 restart log line, got: ${JSON.stringify(lines)}`);
    assert.match(lines[0], /attempt 1\/3/);
    assert.match(lines[0], /Target\.createTarget/);
    assert.match(lines[0], /stuck before target/);
    assert.doesNotMatch(stderr, /benign noise on ok run/);
    await assertCleanTeardown(invocations);
  } finally {
    await fake.cleanup();
  }
});

test('(b) retries when startup hangs on first session command and runs body once', async () => {
  const { withChromiumPage } = await import(CHROMIUM_PIPE_URL);
  const fake = await makeFakeBrowser({
    modes: ['hang-first-session', 'ok'],
    stderrLines: ['fake-chrome: renderer session frozen', ''],
  });
  let bodyCalls = 0;
  try {
    const { value, stderr } = await captureStderr(() =>
      withChromiumPage(fake.binary, async ({ command, product }) => {
        bodyCalls += 1;
        await command('Page.enable');
        return product;
      }, { startupTimeoutMs: 1200, commandTimeoutMs: 3000 })
    );
    assert.equal(value, 'FakeChrome/2');
    assert.equal(bodyCalls, 1);
    const invocations = fake.readInvocations();
    assert.equal(invocations.length, 2);
    const lines = stderr.trim().split('\n').filter(Boolean);
    assert.equal(lines.length, 1);
    assert.match(lines[0], /attempt 1\/3/);
    assert.match(lines[0], /Page\./);
    await assertCleanTeardown(invocations);
  } finally {
    await fake.cleanup();
  }
});

test('(c) fails after 3 startup timeouts near 3x startupTimeoutMs without waiting for Browser.close and kills SIGTERM-ignoring browser', async () => {
  const { withChromiumPage } = await import(CHROMIUM_PIPE_URL);
  const fake = await makeFakeBrowser({
    defaultMode: 'hang-all',
    ignoreSigterm: true,
    stderrLines: ['hang-1', 'hang-2', 'hang-3'],
  });
  let bodyCalls = 0;
  const started = Date.now();
  try {
    let caught;
    try {
      await captureStderr(() =>
        withChromiumPage(fake.binary, async () => {
          bodyCalls += 1;
        }, { startupTimeoutMs: 1200, commandTimeoutMs: 5000 })
      );
    } catch (err) {
      caught = err;
    }
    const elapsedMs = Date.now() - started;
    assert.ok(caught, 'expected withChromiumPage to reject');
    assert.equal(caught.message, 'Chromium timed out at Target.createTarget');
    assert.equal(bodyCalls, 0);
    const invocations = fake.readInvocations();
    assert.equal(invocations.length, 3);
    // Must stay near 3 * startupTimeoutMs (3600ms + quick SIGKILL teardown), nowhere near 3 * commandTimeoutMs (15000ms).
    assert.ok(elapsedMs >= 3300, `elapsed ${elapsedMs}ms was unexpectedly shorter than 3 startup timeouts`);
    assert.ok(elapsedMs < 7500, `elapsed ${elapsedMs}ms waited too long (likely waited for Browser.close)`);
    const lines = (caught.capturedStderr || '').trim().split('\n').filter(Boolean);
    assert.equal(lines.length, 2, `expected 2 restart lines before final failure, got: ${JSON.stringify(lines)}`);
    assert.match(lines[0], /attempt 1\/3.*Target\.createTarget/);
    assert.match(lines[1], /attempt 2\/3.*Target\.createTarget/);
    await assertCleanTeardown(invocations);
  } finally {
    await fake.cleanup();
  }
});

test('(d) does not retry body exceptions or body command timeouts and cleans up', async () => {
  const { withChromiumPage } = await import(CHROMIUM_PIPE_URL);

  // d1: synchronous/async error thrown by body
  const fakeErr = await makeFakeBrowser({ modes: ['ok'] });
  let errBodyCalls = 0;
  try {
    let caught;
    try {
      await captureStderr(() =>
        withChromiumPage(fakeErr.binary, async ({ command }) => {
          errBodyCalls += 1;
          await command('Page.enable');
          throw Error('capture mismatch in body');
        }, { startupTimeoutMs: 1200, commandTimeoutMs: 2000 })
      );
    } catch (err) {
      caught = err;
    }
    assert.ok(caught);
    assert.equal(caught.message, 'capture mismatch in body');
    assert.equal(errBodyCalls, 1);
    assert.equal(caught.capturedStderr, '');
    const invocations = fakeErr.readInvocations();
    assert.equal(invocations.length, 1);
    await assertCleanTeardown(invocations);
  } finally {
    await fakeErr.cleanup();
  }

  // d2: CDP command timeout inside body
  const fakeTimeout = await makeFakeBrowser({ modes: ['hang-body-method'], hangMethod: 'Page.navigate' });
  let timeoutBodyCalls = 0;
  try {
    let caught;
    try {
      await captureStderr(() =>
        withChromiumPage(fakeTimeout.binary, async ({ command }) => {
          timeoutBodyCalls += 1;
          await command('Page.enable');
          await command('Page.navigate', { url: 'about:blank' });
        }, { startupTimeoutMs: 1200, commandTimeoutMs: 400 })
      );
    } catch (err) {
      caught = err;
    }
    assert.ok(caught);
    assert.equal(caught.message, 'Chromium timed out at Page.navigate');
    assert.equal(timeoutBodyCalls, 1);
    assert.equal(caught.capturedStderr, '');
    const invocations = fakeTimeout.readInvocations();
    assert.equal(invocations.length, 1);
    await assertCleanTeardown(invocations);
  } finally {
    await fakeTimeout.cleanup();
  }
});

test('(e) profile cleanup failure after startup timeout does not mask timeout or block retry and is logged', async () => {
  if (process.platform === 'win32' || (typeof process.getuid === 'function' && process.getuid() === 0)) {
    return;
  }
  const { withChromiumPage } = await import(CHROMIUM_PIPE_URL);
  const fake = await makeFakeBrowser({
    modes: ['hang-all', 'ok'],
    lockProfileAttempts: [1],
    stderrLines: ['fake-chrome: hung with locked profile', ''],
  });
  let bodyCalls = 0;
  let invocations = [];
  try {
    const { value, stderr } = await captureStderr(() =>
      withChromiumPage(fake.binary, async ({ command, product }) => {
        bodyCalls += 1;
        await command('Page.enable');
        return product;
      }, { startupTimeoutMs: 1200, commandTimeoutMs: 3000 })
    );
    assert.equal(value, 'FakeChrome/2');
    assert.equal(bodyCalls, 1);
    invocations = fake.readInvocations();
    assert.equal(invocations.length, 2);
    const lines = stderr.trim().split('\n').filter(Boolean);
    assert.equal(lines.length, 1, `expected 1 restart line, got: ${JSON.stringify(lines)}`);
    assert.match(lines[0], /attempt 1\/3/);
    assert.match(lines[0], /Target\.createTarget/);
    assert.match(lines[0], /cleanup failed:/);
    await waitForAllDead(invocations);
    for (const row of invocations) {
      assert.equal(isPidAlive(row.pid), false, `process ${row.pid} must not remain alive`);
    }
    assert.equal(fs.existsSync(invocations[1].userDataDir), false, 'second attempt profile must be removed');
  } finally {
    for (const row of invocations) {
      const locked = path.join(row.userDataDir, 'locked');
      try { fs.chmodSync(locked, 0o700); } catch {}
      try { await fsp.rm(row.userDataDir, { recursive: true, force: true }); } catch {}
    }
    await fake.cleanup();
  }
});

test('a capture that could not start leaves no folder, so the same command runs again', async () => {
  const work = await fsp.mkdtemp(path.join(os.tmpdir(), 'draftmaru-retry-')), rules = path.join(work, 'rules.json');
  try {
    await fsp.writeFile(rules, JSON.stringify({ groups: [{ id: 'a', axis: 'x', edge: 'start', anchor: '#a', targets: ['#b'] }] }));
    for (const [tool, ...args] of [
      ['alignment_audit', '--rules', rules],
      ['web_tabs_capture', '--tabs', '#a', '--panel', '#b', '--click', 'One'],
      ['web_disclosure_capture', '--accordion', '#a', '--click', 'One'],
      ['web_carousel_capture', '--rail', '#a', '--interval-ms', '4000'],
    ]) {
      const out = path.join(work, tool);
      const run = () => spawnSync('node', [path.join(ROOT, 'tools', tool + '.mjs'), '--url', 'http://127.0.0.1:9/', '--out', out, '--chrome', path.join(work, 'no-chrome'), ...args], { encoding: 'utf8' });
      for (const attempt of [run(), run()]) {
        assert.notEqual(attempt.status, 0);
        assert.match(attempt.stderr, /no-chrome ENOENT/, tool);
      }
    }
    const { withNewFolder } = await import(CHROMIUM_PIPE_URL), kept = path.join(work, 'kept');
    await assert.rejects(withNewFolder(kept, async () => { await fsp.writeFile(path.join(kept, 'evidence.png'), 'x'); throw Error('later'); }), /later/);
    assert.deepEqual(await fsp.readdir(kept), ['evidence.png']);
  } finally {
    await fsp.rm(work, { recursive: true, force: true });
  }
});
