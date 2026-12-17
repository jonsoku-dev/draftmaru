// Seeded property checks for the native edit executor (`figma-bridge/native_edit.js`).
//
// Each test states one invariant and checks it on many generated documents and plans, driven only
// through `runNativeEdit` with a small fake `figma` object. Every mutating call the executor makes
// goes through `world.tick`, so a test can count writes and fail the k-th one.
// A failing case prints its seed; replay it with `world(seed)` and `planFor(world, seed)`.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../figma-bridge/native_edit.js'), 'utf8');
const { requireFullNativeRead } = require('../figma-bridge/native_semantic_read.js');
const PLAN_SCHEMA = JSON.parse(fs.readFileSync(path.join(__dirname, '../library/schema-ids.json'), 'utf8')).ids.nativeEditPlan.id;
const EDIT_CONTRACT = JSON.parse(fs.readFileSync(path.join(__dirname, '../figma-bridge/edit-contract.json'), 'utf8')).nodeEdits;
const CASES = 200;
const CORNERS = ['topLeftRadius', 'topRightRadius', 'bottomLeftRadius', 'bottomRightRadius'];
const clone = value => JSON.parse(JSON.stringify(value));
// Key order inside an object carries no meaning (unbinding and rebinding reorders keys), so states are compared sorted.
const canonical = value => JSON.stringify(value, (_key, item) => item && typeof item === 'object' && !Array.isArray(item)
  ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]])) : item);

function random(seed) {
  let state = seed >>> 0;
  const next = () => {
    state = (state + 0x6D2B79F5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  next.int = (low, high) => low + Math.floor(next() * (high - low + 1));
  next.pick = list => list[next.int(0, list.length - 1)];
  next.shuffle = list => {
    const copy = [...list];
    for (let i = copy.length - 1; i > 0; i--) { const j = next.int(0, i); [copy[i], copy[j]] = [copy[j], copy[i]]; }
    return copy;
  };
  return next;
}

const byteColor = rng => ({ r: rng.int(0, 255) / 255, g: rng.int(0, 255) / 255, b: rng.int(0, 255) / 255 });

/** A random page of local main components with text layers, some fields bound to variables. */
function world(seed, { failAt = 0, failFrom = 0, lossy = false } = {}) {
  const rng = random(seed);
  const state = { writes: 0, failAt, failFrom, lossy, onRead: null, onLoad: null };
  // failAt: only that mutating call throws. failFrom: that call and every later one throw (rollback cannot write either).
  const tick = () => {
    state.writes++;
    if (state.writes === state.failAt || (state.failFrom && state.writes >= state.failFrom)) throw Error('injected setter failure');
  };
  const variables = new Map();
  const variable = (id, value) => {
    const row = { id, variableCollectionId: 'collection', resolvedType: 'FLOAT', valuesByMode: { mode: value },
      setValueForMode(mode, next) { tick(); this.valuesByMode[mode] = next; } };
    variables.set(id, row);
    return row;
  };
  const tracked = raw => new Proxy(raw, { set(target, key, value) {
    tick();
    // lossy: the host silently stores a different padding than it was given (a clamping or rounding setter).
    target[key] = state.lossy && key === 'paddingLeft' && typeof value === 'number' ? value + 1 : value;
    if (key === 'cornerRadius') for (const corner of CORNERS) target[corner] = value;
    return true;
  } });
  const page = { id: '1:1', type: 'PAGE', getPluginData: () => '' };
  const raws = [], proxies = new Map();
  const add = raw => { raws.push(raw); proxies.set(raw.id, tracked(raw)); return raw; };
  for (let i = 0, count = rng.int(1, 4); i < count; i++) {
    const radius = rng.int(0, 24), left = rng.int(0, 48), right = rng.int(0, 48);
    const main = add({ id: `${10 + i}:1`, type: 'COMPONENT', parent: page, paddingLeft: left, paddingRight: right,
      cornerRadius: radius, topLeftRadius: radius, topRightRadius: radius, bottomLeftRadius: radius, bottomRightRadius: radius,
      boundVariables: {}, fills: [{ type: 'SOLID', color: byteColor(rng), opacity: 1, blendMode: 'NORMAL' }],
      setBoundVariable(key, bound) {
        tick();
        if (bound) { this.boundVariables[key] = { type: 'VARIABLE_ALIAS', id: bound.id }; this[key] = bound.valuesByMode.mode; }
        else delete this.boundVariables[key];
      } });
    for (const field of ['paddingLeft', 'paddingRight']) if (rng() < 0.3) {
      main.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: variable(`v-${main.id}-${field}`, main[field]).id };
    }
    if (rng() < 0.3) {
      const keys = rng() < 0.5 ? ['cornerRadius'] : CORNERS;
      for (const key of keys) main.boundVariables[key] = { type: 'VARIABLE_ALIAS', id: variable(`v-${main.id}-${key}`, radius).id };
    }
    for (let j = 0, texts = rng.int(0, 2); j < texts; j++) {
      const size = rng.int(8, 40);
      const text = add({ id: `${10 + i}:${2 + j}`, type: 'TEXT', parent: main, characters: 'Label', textStyleId: '',
        fontName: { family: 'Inter', style: 'Regular' }, fontSize: size, bindings: {},
        fills: [{ type: 'SOLID', color: byteColor(rng), opacity: 1 }],
        getRangeAllFontNames() { return [this.fontName]; },
        getRangeBoundVariable(_a, _b, key) { return this.bindings[key] || null; },
        setRangeBoundVariable(_a, _b, key, bound) {
          tick();
          if (bound) this.bindings[key] = { type: 'VARIABLE_ALIAS', id: bound.id };
          else delete this.bindings[key];
        } });
      if (rng() < 0.3) text.bindings.fontSize = { type: 'VARIABLE_ALIAS', id: variable(`v-${text.id}-size`, size).id };
    }
  }
  // An instance and its text: never an admitted target.
  const instance = { id: '90:1', type: 'INSTANCE', parent: page };
  const instanceText = { ...raws.find(raw => raw.type === 'TEXT') || { id: 'x', type: 'TEXT', fontSize: 12 }, id: '90:2', parent: instance };
  proxies.set(instance.id, tracked(instance));
  proxies.set(instanceText.id, tracked(instanceText));
  page.findAll = () => raws.map(raw => proxies.get(raw.id));
  const collection = { id: 'collection', modes: [{ modeId: 'mode' }], getPluginData: () => '' };
  const figma = { fileKey: 'file', currentPage: page,
    async getNodeByIdAsync(id) { return id === page.id ? page : proxies.get(id) || null; },
    variables: { async getVariableByIdAsync(id) { return variables.get(id) || null; },
      async getVariableCollectionByIdAsync() { return collection; } },
    async listAvailableFontsAsync() { return [{ fontName: { family: 'Inter', style: 'Regular' } }, { fontName: { family: 'Other', style: 'Regular' } }]; },
    async loadFontAsync() { await state.onLoad?.(); } };
  const readNativeSemantics = async () => {
    await state.onRead?.();
    return { nodes: [{ id: page.id, type: 'PAGE' }, ...raws.map(raw => ({ id: raw.id, type: raw.type }))], variables: [], collections: [{ id: 'collection' }] };
  };
  const context = vm.createContext({ figma, readNativeSemantics, requireFullNativeRead,
    NATIVE_EDIT_SHA256: 'pinned-plan', NATIVE_EDIT_PLAN_SCHEMA: PLAN_SCHEMA });
  vm.runInContext(source, context);
  const snapshot = () => canonical([raws.map(raw => [raw.id, raw.paddingLeft, raw.paddingRight, raw.cornerRadius,
    CORNERS.map(corner => raw[corner]), raw.fills, raw.fillStyleId, raw.boundVariables, raw.fontSize, raw.fontName,
    raw.textStyleId, raw.bindings]), [...variables.values()].map(row => [row.id, row.valuesByMode]),
    [instanceText.fontSize, instanceText.fills]]);
  const nodeStates = () => new Map(raws.map(raw => [raw.id, canonical([raw.paddingLeft, raw.paddingRight, raw.cornerRadius,
    CORNERS.map(corner => raw[corner]), raw.fills, raw.boundVariables, raw.fontSize, raw.fontName, raw.bindings])]));
  return { rng, state, page, raws, figma, variables, snapshot, nodeStates,
    run: (plan, operation) => context.runNativeEdit(figma, plan, operation) };
}

/** A valid plan for that page: unique targets, at most one font edit per text, `before` read from the document. */
function planFor(h, seed) {
  const rng = random(seed ^ 0x5EED);
  const targets = [];
  for (const raw of h.raws) {
    if (raw.type === 'COMPONENT') for (const field of ['paddingLeft', 'paddingRight', 'backgroundColor', 'borderRadius']) targets.push([raw, field]);
    else { targets.push([raw, rng.pick(['fontSize', 'fontFamily'])]); targets.push([raw, 'color']); }
  }
  const edits = rng.shuffle(targets).slice(0, rng.int(1, Math.min(8, targets.length))).map(([raw, field]) => {
    const edit = { node_id: raw.id, field };
    if (raw.type === 'TEXT') edit.main_id = raw.parent.id;
    if (field === 'backgroundColor' || field === 'color') {
      edit.before = clone(raw.fills[0].color);
      do edit.after = byteColor(rng); while (JSON.stringify(edit.after) === JSON.stringify(edit.before));
    } else if (field === 'fontFamily') { edit.before = 'Inter'; edit.after = 'Other'; }
    else {
      edit.before = raw[field === 'borderRadius' ? 'cornerRadius' : field];
      do edit.after = rng.int(1, 512) / 8; while (edit.after === edit.before);
    }
    return edit;
  });
  return { schema: PLAN_SCHEMA, file_key: 'file', page_id: '1:1', edits };
}

/** Reference model: what the document must hold after the plan is applied, computed without the executor. */
function expectedAfter(h, plan) {
  const expected = new Map(h.raws.map(raw => [raw.id, { paddingLeft: raw.paddingLeft, paddingRight: raw.paddingRight,
    radius: raw.cornerRadius, fill: clone(raw.fills[0].color), fontSize: raw.fontSize, family: raw.fontName?.family }]));
  for (const edit of plan.edits) {
    const row = expected.get(edit.node_id);
    if (edit.field === 'backgroundColor' || edit.field === 'color') row.fill = edit.after;
    else if (edit.field === 'borderRadius') row.radius = edit.after;
    else if (edit.field === 'fontFamily') row.family = edit.after;
    else row[edit.field] = edit.after;
  }
  return expected;
}

function observed(h) {
  return new Map(h.raws.map(raw => [raw.id, { paddingLeft: raw.paddingLeft, paddingRight: raw.paddingRight,
    radius: raw.cornerRadius, fill: clone(raw.fills[0].color), fontSize: raw.fontSize, family: raw.fontName?.family }]));
}

async function rejection(promise) {
  try { await promise; } catch (error) { return error; }
  return null;
}

test('E1: an applied plan changes exactly the declared fields to the declared values', async () => {
  // Invariant E1: after a successful apply every declared (node, field) holds `after`, every other
  // field of every node keeps its value, and the receipt lists the declared edits in plan order.
  let checkedFields = 0;
  for (let seed = 0; seed < CASES; seed++) {
    const h = world(seed), plan = planFor(h, seed), expected = expectedAfter(h, plan);
    const result = await h.run(plan);
    assert.deepEqual(observed(h), expected, `seed ${seed}`);
    assert.equal(result.native_edit.applied, true, `seed ${seed}`);
    // The receipt comes from the executor's own realm, so compare its JSON form.
    assert.deepEqual(clone(result.native_edit.operations).map(row => [row.node_id, row.field, row.after]),
      plan.edits.map(row => [row.node_id, row.field, row.after]), `seed ${seed}`);
    for (const raw of h.raws) if (raw.type === 'COMPONENT') {
      for (const corner of CORNERS) assert.equal(raw[corner], raw.cornerRadius, `seed ${seed}`);
    }
    checkedFields += plan.edits.length;
    // Negative control: the same plan no longer matches the document, so a second apply must not write.
    const writes = h.state.writes, before = h.snapshot();
    assert.ok(await rejection(h.run(plan)), `seed ${seed}: stale plan was applied twice`);
    assert.equal(h.state.writes, writes, `seed ${seed}`);
    assert.equal(h.snapshot(), before, `seed ${seed}`);
  }
  assert.ok(checkedFields > CASES);
});

test('E2: a rejected plan makes zero mutating calls, wherever the bad edit sits', async () => {
  // Invariant E2: preflight is all-or-nothing. If the file, the page, one `before` value, one target
  // or the plan shape is wrong, `runNativeEdit` rejects before its first setter call.
  const faults = {
    'wrong file': h => { h.figma.fileKey = 'another-file'; },
    'wrong page': h => { h.figma.currentPage = { id: '9:9', type: 'PAGE' }; },
    'stale before value': (h, plan, rng) => {
      const edit = rng.pick(plan.edits);
      if (edit.field === 'fontFamily') edit.before = 'Elsewhere';
      else if (typeof edit.before === 'number') edit.before += 1;
      else edit.before = { ...edit.before, r: edit.before.r > 0.5 ? 0 : 1 };
    },
    'instance target': (h, plan, rng) => {
      plan.edits.splice(rng.int(0, plan.edits.length), 0, { node_id: '90:2', main_id: h.raws[0].id, field: 'color',
        before: { r: 0, g: 0, b: 0 }, after: { r: 1, g: 1, b: 1 } });
    },
    'missing node': (h, plan, rng) => {
      plan.edits.splice(rng.int(0, plan.edits.length), 0, { node_id: '77:7', field: 'paddingLeft', before: 1, after: 2 });
    },
    'unknown field': (h, plan, rng) => { rng.pick(plan.edits).field = 'characters'; },
    'duplicate target': (h, plan, rng) => { plan.edits.push(clone(rng.pick(plan.edits))); },
    'negative value': (h, plan, rng) => {
      plan.edits.push({ node_id: '77:8', field: 'paddingRight', before: 1, after: -1 });
    },
    'wrong plan schema': (h, plan) => { plan.schema = PLAN_SCHEMA + '-next'; },
    'page switched while fonts load': h => { h.state.onLoad = () => { h.figma.currentPage = { id: '9:9', type: 'PAGE' }; }; },
  };
  const rejected = Object.fromEntries(Object.keys(faults).map(name => [name, 0]));
  for (let seed = 0; seed < CASES; seed++) {
    for (const [name, fault] of Object.entries(faults)) {
      const h = world(seed), plan = planFor(h, seed), before = h.snapshot();
      if (name === 'page switched while fonts load' && !plan.edits.some(edit => edit.field.startsWith('font'))) continue;
      fault(h, plan, random(seed + 17));
      const error = await rejection(h.run(plan));
      assert.ok(error, `seed ${seed}: ${name} was applied`);
      assert.equal(h.state.writes, 0, `seed ${seed}: ${name} wrote before rejecting`);
      assert.equal(h.snapshot(), before, `seed ${seed}: ${name}`);
      rejected[name]++;
    }
  }
  for (const [name, count] of Object.entries(rejected)) assert.ok(count > 20, `${name} was exercised only ${count} times`);
  // Negative control: the write counter does see an accepted plan.
  const h = world(1);
  await h.run(planFor(h, 1));
  assert.ok(h.state.writes > 0);
});

test('E3: one failed setter at any position is rolled back to the exact original document', async () => {
  // Invariant E3: fail exactly the k-th mutating call, for every k of every plan. The run must reject with a
  // receipt whose status is "rolled-back" with no conflicts, and the document must equal the original, including
  // variable values and bindings written by the jobs that had already succeeded before the failure.
  let injected = 0, afterWrites = 0;
  for (let seed = 0; seed < CASES; seed++) {
    const clean = world(seed), plan = planFor(clean, seed);
    await clean.run(plan);
    const total = clean.state.writes;
    for (let k = 1; k <= total; k++) {
      const h = world(seed, { failAt: k }), before = h.snapshot();
      const error = await rejection(h.run(planFor(h, seed)));
      assert.ok(error, `seed ${seed}, write ${k}: failure was swallowed`);
      const receipt = error.readback;
      assert.ok(receipt && receipt.native_edit.applied === false, `seed ${seed}, write ${k}: no failure receipt`);
      assert.equal(receipt.status, 'rolled-back', `seed ${seed}, write ${k}`);
      assert.equal((error.rollback_conflicts || []).length, 0, `seed ${seed}, write ${k}`);
      assert.equal(h.snapshot(), before, `seed ${seed}, write ${k}: "rolled-back" but the document differs`);
      // More mutating calls than k means the rollback really wrote something back.
      if (h.state.writes > k) afterWrites++;
      injected++;
    }
  }
  assert.ok(injected > CASES * 3 && afterWrites > CASES, `${injected} failures, ${afterWrites} with real restores`);
});

test('E3b: when rollback cannot write either, every node left changed is named in rollback_conflicts', async () => {
  // Invariant E3b: make the k-th mutating call and every later one fail, so nothing can be restored. The run
  // must reject, must not claim "rolled-back" while any node differs from the original, and every node that
  // differs must be named in `rollback_conflicts`. An unreported changed node is a silent partial edit.
  let injected = 0, partial = 0;
  for (let seed = 0; seed < CASES; seed++) {
    const clean = world(seed), plan = planFor(clean, seed);
    await clean.run(plan);
    const total = clean.state.writes;
    for (let k = 1; k <= total; k++) {
      const h = world(seed, { failFrom: k }), original = h.nodeStates(), before = h.snapshot();
      const error = await rejection(h.run(planFor(h, seed)));
      assert.ok(error, `seed ${seed}, write ${k}: failure was swallowed`);
      const receipt = error.readback;
      assert.ok(receipt && receipt.native_edit.applied === false, `seed ${seed}, write ${k}: no failure receipt`);
      const reported = new Set((error.rollback_conflicts || []).map(row => row.node_id));
      const changed = [...h.nodeStates()].filter(([id, value]) => original.get(id) !== value).map(([id]) => id);
      assert.deepEqual(changed.filter(id => !reported.has(id)), [], `seed ${seed}, write ${k}: unreported partial edit`);
      if (h.snapshot() !== before) {
        assert.equal(receipt.status, 'rollback-conflict', `seed ${seed}, write ${k}: changed document reported as rolled back`);
        partial++;
      }
      injected++;
    }
  }
  assert.ok(injected > CASES * 3 && partial > CASES, `${injected} failures, ${partial} left a partial document`);
  // Negative control: the comparison notices a node that changed without being reported.
  const h = world(3), original = h.nodeStates();
  h.raws[0].paddingLeft += 1;
  assert.equal([...h.nodeStates()].filter(([id, value]) => original.get(id) !== value).length, 1);
});

test('E3c: a setter that silently stores another value never yields an applied receipt', async () => {
  // Invariant E3c: if the host stores something other than the requested value (here paddingLeft + 1), the run
  // rejects, the receipt says applied false, and the node that could not be put back is named as a conflict.
  let exercised = 0;
  for (let seed = 0; seed < CASES; seed++) {
    const h = world(seed, { lossy: true }), plan = planFor(h, seed), original = h.nodeStates();
    const direct = plan.edits.filter(edit => edit.field === 'paddingLeft'
      && !h.raws.find(raw => raw.id === edit.node_id).boundVariables.paddingLeft);
    if (!direct.length) continue;
    const error = await rejection(h.run(plan));
    assert.ok(error, `seed ${seed}: a lossy write was reported as applied`);
    assert.equal(error.readback.native_edit.applied, false, `seed ${seed}`);
    const reported = new Set((error.rollback_conflicts || []).map(row => row.node_id));
    const changed = [...h.nodeStates()].filter(([id, value]) => original.get(id) !== value).map(([id]) => id);
    assert.ok(changed.length > 0, `seed ${seed}: the lossy setter left no trace, so the case proves nothing`);
    assert.deepEqual(changed.filter(id => !reported.has(id)), [], `seed ${seed}: unreported partial edit`);
    assert.equal(error.readback.status, 'rollback-conflict', `seed ${seed}`);
    exercised++;
  }
  assert.ok(exercised > 40, `only ${exercised} plans had a direct paddingLeft edit`);
});

test('E4: writes that cannot be undone after a scope change are each reported', async () => {
  // Invariant E4: if the file changes while the receipt is read (after all writes), the executor may
  // refuse to restore, but then it reports every written target as a conflict and never claims success.
  for (let seed = 0; seed < CASES; seed++) {
    const h = world(seed), plan = planFor(h, seed), original = h.nodeStates();
    h.state.onRead = () => { h.figma.fileKey = 'another-file'; };
    const error = await rejection(h.run(plan));
    assert.ok(error, `seed ${seed}`);
    assert.equal(error.readback.status, 'rollback-conflict', `seed ${seed}`);
    assert.equal(error.readback.native_edit.applied, false, `seed ${seed}`);
    const reported = new Set(error.rollback_conflicts.map(row => row.node_id));
    for (const [id, value] of h.nodeStates()) if (original.get(id) !== value) assert.ok(reported.has(id), `seed ${seed}: ${id}`);
    assert.deepEqual([...reported].sort(), [...new Set(plan.edits.map(edit => edit.node_id))].sort(), `seed ${seed}`);
    assert.equal(error.rollback_conflicts.length, plan.edits.length, `seed ${seed}`);
  }
});

test('E5: the edit-count limit is the number in edit-contract.json, enforced without truncation', async () => {
  // Invariant E5: a plan with exactly `maxEdits` edits is applied in full; one more is rejected with
  // zero writes. The limit is read from the contract file, so a different literal in the executor fails.
  const build = count => {
    const page = { id: '1:1', type: 'PAGE', getPluginData: () => '' };
    let writes = 0;
    const nodes = new Map(), raws = [];
    for (let i = 0; i < count; i++) {
      const raw = { id: `${20 + i}:1`, type: 'COMPONENT', parent: page, paddingLeft: 4, boundVariables: {}, setBoundVariable() { writes++; } };
      raws.push(raw);
      nodes.set(raw.id, new Proxy(raw, { set(target, key, value) { writes++; target[key] = value; return true; } }));
    }
    page.findAll = () => [...nodes.values()];
    const figma = { fileKey: 'file', currentPage: page, async getNodeByIdAsync(id) { return id === page.id ? page : nodes.get(id) || null; },
      variables: { async getVariableByIdAsync() { return null; }, async getVariableCollectionByIdAsync() { return null; } } };
    const context = vm.createContext({ figma, requireFullNativeRead, NATIVE_EDIT_SHA256: 'pinned-plan', NATIVE_EDIT_PLAN_SCHEMA: PLAN_SCHEMA,
      readNativeSemantics: async () => ({ nodes: raws.map(raw => ({ id: raw.id, type: raw.type })), variables: [], collections: [] }) });
    vm.runInContext(source, context);
    const plan = { schema: PLAN_SCHEMA, file_key: 'file', page_id: '1:1',
      edits: raws.map(raw => ({ node_id: raw.id, field: 'paddingLeft', before: 4, after: 8 })) };
    return { raws, run: () => context.runNativeEdit(figma, plan), writes: () => writes };
  };
  const limit = EDIT_CONTRACT.maxEdits;
  assert.ok(Number.isInteger(limit) && limit > 0);
  const atLimit = build(limit);
  const result = await atLimit.run();
  assert.equal(result.native_edit.operations.length, limit);
  assert.ok(atLimit.raws.every(raw => raw.paddingLeft === 8));
  const over = build(limit + 1);
  assert.ok(await rejection(over.run()));
  assert.equal(over.writes(), 0);
  assert.ok(over.raws.every(raw => raw.paddingLeft === 4));
  const underOne = build(limit - 1);
  assert.equal((await underOne.run()).native_edit.operations.length, limit - 1);
});
