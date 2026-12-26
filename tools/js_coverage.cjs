'use strict';
/* Line coverage of JavaScript, also for source that a test runs with node:vm, joins into one script or evaluates in Chrome.
 * node --require js_coverage.cjs ...   records one process, with DRAFTMARU_JS_COVERAGE={"root", "out", "files"}
 * node js_coverage.cjs                 reads the records of all processes and prints {file: {lines, missing}} */
const fs = require('node:fs');
const path = require('node:path');
const {root, out, files} = JSON.parse(process.env.DRAFTMARU_JS_COVERAGE);
const read = file => fs.readFileSync(path.join(root, file), 'utf8');

// V8 reports nested ranges. The innermost range that holds a character has its count.
function unused(functions, length) {
  const ranges = functions.flatMap(item => item.ranges).sort((a, b) => a.startOffset - b.startOffset || b.endOffset - a.endOffset);
  const used = new Uint8Array(length).fill(1);
  for (const {startOffset, endOffset, count} of ranges) used.fill(count ? 1 : 0, startOffset, endOffset);
  return used;
}

// Code that Chrome runs through its debugging pipe is counted in the page: ask Chrome for the numbers after each evaluation of a file.
function recordChrome(sources, add) {
  const childProcess = require('node:child_process'), {spawn} = childProcess;
  childProcess.spawn = (...params) => {
    const proc = spawn(...params);
    if (!Array.isArray(params[1]) || !params[1].includes('--remote-debugging-pipe')) return proc;
    const [, , , input, output] = proc.stdio, write = input.write.bind(input), running = new Map(), counting = new Map();
    let last = 1e9, buffer = '', close = null;
    const ask = (sessionId, name, settings) => { write(JSON.stringify({id: last += 1, method: name, params: settings, sessionId}) + '\0'); return last; };
    input.write = (message, ...rest) => {
      const {id, method, params: {expression} = {}, sessionId} = JSON.parse(message.slice(0, -1));
      if (method === 'Browser.close' && counting.size) { close = message; return true; }  // The numbers come first.
      if (method === 'Runtime.evaluate' && sources.some(([, source]) => source && expression.includes(source))) {
        ask(sessionId, 'Profiler.enable');
        ask(sessionId, 'Profiler.startPreciseCoverage', {callCount: true, detailed: true});
        running.set(id, {expression, sessionId});
      }
      return write(message, ...rest);
    };
    output.on('data', chunk => {
      const messages = (buffer += chunk).split('\0');
      buffer = messages.pop();
      for (const {id, result} of messages.map(text => JSON.parse(text))) {
        const done = running.get(id), expression = counting.get(id);
        // Not before the answer: an async function goes on after the evaluation has started.
        if (done) counting.set(ask(done.sessionId, 'Profiler.takePreciseCoverage'), done.expression);
        running.delete(id);
        counting.delete(id);
        // The page has other scripts. Only this one is as long as the expression.
        for (const {functions} of expression && result?.result || []) if (functions[0].ranges[0].endOffset === expression.length) add(functions, expression);
        if (close && !counting.size) { write(close); close = null; }
      }
    });
    return proc;
  };
  require('node:module').syncBuiltinESMExports();
}

function record() {
  const {Session} = require('node:inspector');
  const session = new Session(), scripts = [];
  const post = (method, params) => { let reply; session.post(method, params, (error, value) => { if (error) throw error; reply = value; }); return reply; };
  try { session.connect(); } catch { return; }  // The parent of node --test has no inspector, and runs no test code.
  session.on('Debugger.scriptParsed', ({params}) => { if (!params.url.startsWith('node:')) scripts.push(params.scriptId); });
  post('Debugger.enable');
  post('Profiler.enable');
  post('Profiler.startPreciseCoverage', {callCount: true, detailed: true});
  const sources = files.map(file => [file, read(file).trim()]), found = {};
  const add = (functions, text) => {
    let used;
    for (const [file, source] of sources) {
      const at = source ? text.indexOf(source) : -1;
      if (at < 0) continue;
      used ||= unused(functions, text.length);
      const total = found[file] ||= new Uint8Array(source.length);
      for (let i = 0; i < source.length; i += 1) if (used[at + i]) total[i] = 1;
    }
  };
  recordChrome(sources, add);
  process.on('exit', () => {
    const known = new Set(scripts);
    for (const {scriptId, functions} of post('Profiler.takePreciseCoverage').result)
      if (known.has(scriptId)) add(functions, post('Debugger.getScriptSource', {scriptId}).scriptSource);
    if (!Object.keys(found).length) return;
    const rows = Object.fromEntries(Object.entries(found).map(([file, used]) => [file, Buffer.from(used).toString('latin1').replace(/(\0+)|(\x01+)/g, (run, no) => (no ? '-' : '+') + run.length)]));
    fs.writeFileSync(path.join(out, `js-${process.pid}-${require('node:worker_threads').threadId}-${Date.now()}.json`), JSON.stringify(rows));
  });
}

function report() {
  const result = {};
  const total = Object.fromEntries(files.map(file => [file, null]));
  for (const name of fs.readdirSync(out).filter(name => /^js-.*\.json$/.test(name))) {
    for (const [file, runs] of Object.entries(JSON.parse(fs.readFileSync(path.join(out, name), 'utf8')))) {
      const used = total[file] ||= new Uint8Array(read(file).trim().length);
      let at = 0;
      for (const [, sign, size] of runs.matchAll(/([+-])(\d+)/g)) { if (sign === '+') used.fill(1, at, at + Number(size)); at += Number(size); }
    }
  }
  for (const file of files) {
    const text = read(file), start = text.length - text.trimStart().length, used = total[file], missing = [];
    let lines = 0, at = 0, comment = false;
    text.split('\n').forEach((line, index) => {
      const code = line.trim(), from = at + line.indexOf(code) - start;
      at += line.length + 1;
      const inside = comment;
      if (comment ? code.includes('*/') : /^\/\*(?!.*\*\/)/.test(code)) comment = !comment;
      if (!code || inside || comment || /^(\/\/|\/\*)/.test(code) || /^[\])};,]+$/.test(code)) return;
      lines += 1;
      if (!used || !used.subarray(from, from + code.length).includes(1)) missing.push(index + 1);
    });
    result[file] = {lines, missing, ran: Boolean(used)};
  }
  process.stdout.write(JSON.stringify(result));
}

if (require.main === module) report(); else record();
