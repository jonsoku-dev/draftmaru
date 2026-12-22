/* What the bridge did to the fake Figma: the members it called or set on each kind of object, and the operations that it reported as applied.
   Only batches that finished count. `python3 -B tools/design_ops_coverage.py observe` compares the record with the contract. */
const fs = require('node:fs');
const path = require('node:path');

const FOLDER = process.env.DESIGN_OPS_OBSERVED, all = new Set();
let current = null;

// The first argument says which field a binding is for.
const BINDS = ['setBoundVariable', 'setRangeBoundVariable'];
const note = (kind, name, args = []) => {
  if (!current) return;
  current.add(`${kind}.${name}`);
  if (BINDS.includes(name)) current.add(`${kind}.${name}:${args[name === 'setBoundVariable' ? 0 : 2]}`);
};

/* A method that is recorded when it returns, under the kind that the object had before the call. */
const recorded = (kind, name, method) => typeof method !== 'function' || !FOLDER ? method : (...args) => { const result = method(...args); note(kind, name, args); return result; };

const APIS = {variables: 'VariablesAPI', annotations: 'AnnotationsAPI', viewport: 'ViewportAPI', teamLibrary: 'TeamLibraryAPI', motion: 'MotionAPI'};
function watched(api, kind = 'PluginAPI') {
  if (!FOLDER) return api;
  return new Proxy(api, {get(target, name) {
    const value = target[name];
    if (kind === 'PluginAPI' && APIS[name] && value) return watched(value, APIS[name]);
    if (typeof value === 'function') return recorded(kind, name, value.bind(target));
    if (value !== undefined && typeof name === 'string') note(kind, name);
    return value;
  }});
}

async function observe(run, ops = []) {
  if (!FOLDER) return run();
  const mine = current = new Set();
  try {
    const result = await run();
    if (['applied', 'looked'].includes(result.status)) {
      for (const {op, ...fields} of ops) {
        mine.add(`op ${op}`);
        for (const [name, value] of Object.entries(fields)) { mine.add(`op ${op}.${name}`); if (typeof value === 'string') mine.add(`op ${op}.${name}=${value}`); }
      }
      for (const row of mine) all.add(row);
    }
    return result;
  } finally { current = null; }
}

if (FOLDER) process.on('exit', () => fs.writeFileSync(path.join(FOLDER, `${process.pid}.json`), JSON.stringify([...all].sort())));

module.exports = {note, recorded, watched, observe};
