/* Whole batches: rollback from every operation, re-runs, limits, refusals, reading back, speed and the shared plugin scope. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');
const {loadBridgeContext, readBridgeSource} = require('./helpers/load_bridge.cjs');
const {createFakeFigma, differences, runOps, look, CONTRACT, LIMITS} = require('./helpers/fake_design_figma.cjs');

const RED = {type: 'SOLID', color: {r: 1, g: 0, b: 0}}, INTER = {family: 'Inter', style: 'Regular'};
const PNG = Buffer.from([0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10]).toString('base64');

async function file() {
  const fake = createFakeFigma(), {figma, page} = fake;
  await figma.loadFontAsync(INTER);
  const list = figma.createFrame(), title = figma.createText(), box = figma.createRectangle(), button = figma.createComponent(), label = figma.createText();
  list.layoutMode = 'VERTICAL'; list.itemSpacing = 8; list.appendChild(title); list.appendChild(box);
  title.characters = 'Settings and more'; title.setRangeFills(0, 8, [RED]);
  box.layoutSizingHorizontal = 'FILL';
  button.appendChild(label); label.characters = 'Go';
  label.componentPropertyReferences = {characters: button.addComponentProperty('Label', 'TEXT', 'Go')};
  const use = button.createInstance();
  use.x = 300;
  const theme = figma.variables.createVariableCollection('Theme');
  figma.variables.createVariable('gap', theme, 'FLOAT').setValueForMode(theme.modes[0].modeId, 12);
  const brand = figma.createPaintStyle();
  brand.name = 'Brand';
  fake.unloadFonts();
  fake.clearUndo();
  return {fake, figma, page, list, title, box, button, use, theme, brand};
}

/* Operations that build on each other; every one of them has an inverse of its own. */
const JOURNAL = f => [
  {op: 'collection-create', name: 'Size', as: 'size', modes: ['Small', 'Large']},
  {op: 'variable-create', collection: 'size', name: 'pad', type: 'FLOAT', as: 'pad', values: {Small: 8, Large: 20}},
  {op: 'set', target: f.list.id, props: {layoutMode: 'HORIZONTAL', itemSpacing: 20, bind: {paddingLeft: {$var: 'pad'}}}},
  {op: 'set', target: f.box.id, props: {width: 40, opacity: 0.5}},
  {op: 'create', as: 'card', type: 'FRAME', props: {name: 'Card', layoutMode: 'VERTICAL', width: 240}},
  {op: 'move', targets: [f.box.id, f.title.id], parent: 'card'},
  {op: 'set', target: f.title.id, props: {layoutSizingHorizontal: 'FILL', fontSize: 24}},
  {op: 'text-edit', target: f.title.id, edits: [{replace: 'and', with: 'plus'}]},
  {op: 'text-range', target: f.title.id, ranges: [{match: 'plus', props: {fontName: {family: 'Inter', style: 'Bold'}}}]},
  {op: 'style-create', kind: 'TEXT', name: 'Title', as: 'titleStyle', props: {fontSize: 30}},
  {op: 'set', target: f.title.id, props: {textStyle: {$style: 'titleStyle'}}},
  {op: 'style-set', style: 'Brand', props: {paints: [RED], name: 'Brand/Main'}},
  {op: 'set', targets: [f.box.id, 'card'], props: {fillStyle: {$style: 'Brand/Main'}}},
  {op: 'clone', target: 'card', as: 'copy'},
  {op: 'set', target: f.box.id, props: {width: 90, x: 0, rotation: 0}},
  {op: 'data-set', target: f.box.id, namespace: 'acme', key: 'role', value: 'hero'},
  {op: 'set', target: f.list.id, props: {layoutMode: 'NONE', width: 300, height: 200}},
  {op: 'mode-add', collection: 'Theme', name: 'Dense'},
  {op: 'variable-set', variable: 'Theme/gap', values: {Dense: 4}},
];
const MIXED = f => [
  ...JOURNAL(f).slice(0, 14),
  {op: 'instance-props', target: f.use.id, values: {Label: 'Save'}},
  {op: 'group', targets: [f.box.id, f.title.id], as: 'pack'},
  {op: 'set', target: 'pack', props: {name: 'Pack'}},
  {op: 'component-from', target: 'card', as: 'comp'},
  {op: 'create', type: 'INSTANCE', component: 'comp', as: 'inst'},
  {op: 'prop-add', target: 'comp', name: 'Shown', type: 'BOOLEAN', default: true, apply: [{target: f.box.id, field: 'visible'}]},
  {op: 'instance-detach', target: f.use.id, as: 'loose'},
  {op: 'delete', targets: ['copy', f.list.id]},
];
const stop = f => ({op: 'text-edit', target: f.title.id, edits: [{replace: 'never in the text', with: ''}]});

test('a failure at any operation of a journal batch restores the document without Figma undo', async () => {
  const before = (await file()).fake.serialize(), all = JOURNAL(await file());
  for (let at = 0; at <= all.length; at += 1) {
    const f = await file(), ops = JOURNAL(f);
    f.fake.breakUndo = true;
    ops.splice(at, 0, stop(f));
    const result = await runOps(f.fake, ops);
    assert.deepEqual([result.status, result.failed.index, result.rollback], ['rolled-back', at, {strategy: 'journal', conflicts: []}]);
    assert.deepEqual([result.applied, result.safe_to_retry, f.fake.calls.triggerUndo], [0, true, 0]);
    assert.deepEqual(differences(f.fake.serialize(), before), [], `failure at ${at}`);
    assert.deepEqual(f.fake.serialize(), before);
  }
});

test('a failure at any operation of a mixed batch restores the document', async () => {
  const before = (await file()).fake.serialize(), done = await file(), all = MIXED(done);
  assert.equal((await runOps(done.fake, all)).status, 'applied');
  const used = new Set();
  for (let at = 0; at < all.length; at += 1) {
    const f = await file(), ops = MIXED(f);
    // The last operation deletes, and deletions run at the end; the failing one must stay before them.
    ops.splice(at, 0, stop(f));
    const result = await runOps(f.fake, ops);
    assert.deepEqual([result.status, result.failed.index], ['rolled-back', at], JSON.stringify(result.rollback));
    used.add(result.rollback.strategy);
    assert.deepEqual(f.fake.serialize(), before, `failure at ${at}`);
  }
  assert.deepEqual([...used].sort(), ['journal', 'undo']);
});

test('a failure at any single write of a mixed batch restores the document', async () => {
  const f = await file(), before = f.fake.serialize(), start = f.fake.calls.writes;
  await runOps(f.fake, MIXED(f));
  const writes = f.fake.calls.writes - start;
  for (let at = 2; at < writes; at += 1) {
    const next = await file();
    next.fake.failAtWrite = start + at;
    const result = await runOps(next.fake, MIXED(next));
    assert.equal(result.status, 'rolled-back', `write ${at}: ${JSON.stringify([result.failed, result.rollback])}`);
    assert.deepEqual(differences(next.fake.serialize(), before), [], `write ${at}`);
  }
  assert.ok(writes > 40, `${writes} writes`);
});

test('what cannot be restored is reported, never hidden', async () => {
  const f = await file(), ops = MIXED(f);
  f.fake.breakUndo = true;
  ops.splice(ops.length - 1, 0, stop(f));
  const result = await runOps(f.fake, ops);
  assert.equal(result.status, 'rollback-conflict');
  assert.equal(result.safe_to_retry, false);
  assert.equal(result.rollback.strategy, 'undo');
  assert.equal(result.rollback.conflicts[0].what, 'undo');
  assert.ok(result.rollback.conflicts.length > 1);
});

test('random batches: whatever the order of the changes, a failure restores the document', async () => {
  let seed = 7, journal = 0;
  const next = count => { seed = (seed * 48271) % 2147483647; return seed % count; }, pick = list => list[next(list.length)];
  for (let round = 0; round < Number(process.env.DESIGN_OPS_FUZZ || 250); round += 1) {
    const f = await file(), before = f.fake.serialize(), ids = [f.list.id, f.title.id, f.box.id, f.use.id], homes = [f.list.id, 'page'], ops = [];
    const props = () => pick([{layoutMode: pick(['NONE', 'HORIZONTAL', 'VERTICAL'])}, {width: 20 + next(200)}, {height: 20 + next(200)}, {width: 60, height: 40}, {opacity: next(10) / 10}, {itemSpacing: next(30)}, {paddingTop: next(20)},
      {layoutSizingHorizontal: pick(['FILL', 'FIXED', 'HUG'])}, {layoutSizingVertical: pick(['FILL', 'FIXED', 'HUG'])}, {layoutPositioning: pick(['AUTO', 'ABSOLUTE'])}, {x: next(90), y: next(90)}, {rotation: 45}, {fontSize: 8 + next(30)}, {characters: `Text ${next(99)}`},
      {textAutoResize: pick(['NONE', 'HEIGHT', 'WIDTH_AND_HEIGHT'])}, {minWidth: 30}, {maxWidth: 80}, {fills: [RED]}, {fillStyle: {$style: 'Brand'}}, {bind: {width: {$var: 'Theme/gap'}}}, {visible: false}, {constraints: {horizontal: 'STRETCH', vertical: 'SCALE'}}]);
    for (let at = 0; at < 12; at += 1) {
      const kind = next(14), name = `n${at}`;
      const op = kind > 9 ? pick([{op: 'style-set', style: 'Brand', props: {paints: [{...RED, opacity: next(10) / 10}]}}, {op: 'variable-set', variable: 'Theme/gap', values: {'*': next(60)}}, {op: 'instance-props', target: f.use.id, values: {Label: `Use ${next(9)}`}},
        {op: 'text-range', target: f.title.id, ranges: [{start: 0, end: 3, props: pick([{fontSize: 8 + next(20)}, {fillStyle: {$style: 'Brand'}}, {bind: {fontSize: {$var: 'Theme/gap'}}}])}]}, {op: 'style-create', kind: 'PAINT', name: 'Brand', ifExists: 'update', props: {paints: [RED]}},
        {op: 'set', target: f.use.children[0].id, props: {characters: `Own ${next(9)}`}}, {op: 'move', target: pick(ids), parent: pick(homes), index: 0}]) : kind < 5 ? {op: 'set', target: pick(ids), props: props()} : kind < 7 ? {op: 'move', target: pick(ids), parent: pick(homes), ...(next(2) ? {keepPosition: true} : {})}
        : kind === 7 ? {op: 'create', type: 'FRAME', as: name, parent: pick(homes), props: {layoutMode: pick(['NONE', 'VERTICAL'])}} : kind === 8 ? {op: 'clone', target: pick(ids), as: name} : {op: 'rescale', target: pick(ids), scale: 2};
      // Only operations that pass the checks take part; the others would end the batch before it starts.
      if ((await runOps(f.fake, [...ops, op], {dryRun: true})).status !== 'checked') continue;
      ops.push(op);
      if (kind === 7) homes.push(name);
      if (kind === 7 || kind === 8) ids.push(name);
    }
    const result = await runOps(f.fake, [...ops, stop(f)]), story = `round ${round}: ${JSON.stringify([ops, result.failed, result.rollback])}`;
    assert.equal(result.status, 'rolled-back', story);
    assert.deepEqual(differences(f.fake.serialize(), before), [], story);
    journal += result.rollback.strategy === 'journal' ? 1 : 0;
  }
  assert.ok(journal > 0);
  console.log(`${journal} random batches restored by the journal alone`);
});

test('undo takes over when the journal cannot restore a value, and work of the user before the batch survives', async () => {
  const f = await file();
  // The user changed this after the last undo step; it must survive the rollback.
  f.box.name = 'Edited by hand';
  const before = f.fake.serialize(), ops = [{op: 'set', target: f.box.id, props: {opacity: 0.1}}, stop(f)], {commitUndo, triggerUndo} = f.figma;
  f.figma.commitUndo = () => { commitUndo(); f.fake.failFrom = f.fake.calls.writes + 3; };
  f.figma.triggerUndo = () => { f.fake.failFrom = Infinity; triggerUndo(); };
  const result = await runOps(f.fake, ops);
  assert.deepEqual([result.status, result.rollback.strategy], ['rolled-back', 'undo']);
  assert.deepEqual(differences(f.fake.serialize(), before), []);
});

test('the same batch with keys updates its layers instead of drawing them again', async () => {
  const f = await file(), ops = () => [
    {op: 'create', key: 'home', as: 'home', type: 'FRAME', props: {name: 'Home', layoutMode: 'VERTICAL', width: 320}},
    {op: 'create', key: 'home/title', as: 'head', type: 'TEXT', parent: 'home', props: {characters: 'Home', layoutSizingHorizontal: 'FILL'}},
    {op: 'create', key: 'home/icon', as: 'icon', type: 'SVG', svg: '<svg width="8" height="8"><rect/></svg>', parent: 'home'},
    {op: 'create', key: 'home/use', as: 'use', type: 'INSTANCE', component: f.button.id, parent: 'home'},
  ];
  const first = await runOps(f.fake, ops()), drawn = f.fake.serialize();
  assert.equal(first.status, 'applied', JSON.stringify(first.failed));
  const second = await runOps(f.fake, ops());
  assert.equal(second.status, 'applied', JSON.stringify(second.failed));
  assert.deepEqual(second.reused, ['home', 'head', 'icon', 'use']);
  assert.deepEqual(second.refs, first.refs);
  const now = f.fake.serialize();
  // An SVG is drawn again inside the same frame, so only the ids of its shapes may differ.
  const shapes = doc => doc.nodes.filter(node => node.type !== 'VECTOR').map(node => ({...node, children: node.name === 'svg' ? node.children.length : node.children}));
  assert.deepEqual(shapes(now), shapes(drawn));
  const changed = ops();
  changed[1].props.characters = 'Start';
  const before = f.fake.serialize();
  assert.equal((await runOps(f.fake, [...changed.slice(0, 2), stop(f)])).status, 'rolled-back');
  assert.deepEqual(f.fake.serialize(), before);
  await runOps(f.fake, changed);
  assert.equal((await f.figma.getNodeByIdAsync(first.refs.head.id)).characters, 'Start');
});

test('a plan runs once, is remembered, and can be looked up', async () => {
  const f = await file(), plan = {plan_id: 'a'.repeat(32)}, ops = [{op: 'create', type: 'FRAME', as: 'x'}];
  const first = await runOps(f.fake, ops, {plan}), after = f.fake.serialize();
  assert.equal(first.status, 'applied');
  const again = await runOps(f.fake, ops, {plan});
  assert.deepEqual([again.status, again.failed.code, again.safe_to_retry], ['rejected', 'already-applied', false]);
  assert.deepEqual(f.fake.serialize(), after);
  assert.equal((await look(f.fake, {reconcile: plan.plan_id})).receipt.status, 'applied');
  assert.equal((await look(f.fake, {reconcile: 'b'.repeat(32)})).receipt.status, 'absent');
  const failed = {plan_id: 'c'.repeat(32)};
  await runOps(f.fake, [...ops, stop(f)], {plan: failed});
  assert.equal((await look(f.fake, {reconcile: failed.plan_id})).receipt.status, 'rolled-back');
  assert.equal((await runOps(f.fake, ops, {plan: failed})).status, 'applied');
  for (let at = 0; at < LIMITS.maxReceipts + 3; at += 1) await runOps(f.fake, ops);
  assert.equal(JSON.parse(f.page.getPluginData('draftmaru-design-ops-receipts')).length, LIMITS.maxReceipts);
});

test('a dry run, an expired plan and a stale expectation change nothing', async () => {
  const f = await file(), before = f.fake.serialize(), ops = JOURNAL(f);
  assert.equal((await runOps(f.fake, ops, {dryRun: true})).status, 'checked');
  const late = await runOps(f.fake, ops, {plan: {expires_at: 1}});
  assert.deepEqual([late.status, late.failed.code, late.safe_to_retry], ['rejected', 'deadline-exceeded', true]);
  const stale = await runOps(f.fake, [{op: 'set', target: f.box.id, props: {opacity: 0}, expect: {name: 'Other'}}]);
  assert.deepEqual([stale.status, stale.failed.code], ['rejected', 'expect-mismatch']);
  assert.deepEqual(f.fake.serialize(), before);
  assert.equal(f.fake.calls.commitUndo, 0);
});

test('a plan that expires while it runs is rolled back', async () => {
  const f = await file(), before = f.fake.serialize(), {commitUndo} = f.figma, now = Date.now;
  const ops = [{op: 'set', target: f.box.id, props: {opacity: 0.2}}, {op: 'set', target: f.list.id, props: {name: 'Late'}}];
  const clock = {expires_at: now() / 1000 + 0.15};
  f.figma.commitUndo = () => { commitUndo(); const until = now() + 200; while (now() < until); };
  const result = await runOps(f.fake, ops, {plan: clock});
  assert.deepEqual([result.status, result.failed.code], ['rolled-back', 'deadline-exceeded']);
  assert.deepEqual(f.fake.serialize(), before);
});

test('mistakes are found before the first write, all at once, and named', async () => {
  const f = await file(), before = f.fake.serialize();
  const inner = f.use.children[0].id;
  const cases = {
    'unknown-op': [{op: 'paint'}], 'invalid-shape': [{op: 'create'}], 'unknown-prop': [{op: 'set', target: f.box.id, props: {colour: 1}}], 'wrong-receiver': [{op: 'set', target: f.box.id, props: {characters: 'x'}}],
    'unknown-ref': [{op: 'set', target: '9:999', props: {name: 'x'}}], 'fill-needs-auto-layout': [{op: 'set', target: f.list.id, props: {layoutSizingHorizontal: 'FILL'}}],
    'hug-needs-auto-layout': [{op: 'set', target: f.box.id, props: {layoutSizingHorizontal: 'HUG'}}], 'absolute-needs-auto-layout': [{op: 'set', target: f.list.id, props: {layoutPositioning: 'ABSOLUTE'}}],
    'instance-sublayer': [{op: 'delete', target: inner}], 'not-a-container': [{op: 'create', type: 'FRAME', parent: f.box.id}], 'font-unavailable': [{op: 'set', target: f.title.id, props: {fontName: {family: 'Nope', style: 'Regular'}}}],
    'duplicate-name': [{op: 'create', type: 'FRAME', as: 'q'}, {op: 'create', type: 'FRAME', as: 'q'}], 'duplicate-key': [{op: 'create', type: 'FRAME', key: 'q'}, {op: 'create', type: 'FRAME', key: 'q'}],
    'import-failed': [{op: 'create', type: 'INSTANCE', component: 'key:' + '0'.repeat(40)}], 'invalid-value': [{op: 'set', target: f.box.id, props: {opacity: 'half'}}],
  };
  for (const [code, ops] of Object.entries(cases)) {
    const result = await runOps(f.fake, ops);
    assert.deepEqual([result.status, result.failed.code, result.rollback], ['rejected', code, null], JSON.stringify(result.failed));
  }
  const many = await runOps(f.fake, [{op: 'set', target: '9:1', props: {}}, {op: 'set', target: '9:2', props: {}}, {op: 'set', target: '9:3', props: {}}]);
  assert.deepEqual([many.failed.index, many.warnings.length], [0, 2]);
  assert.equal((await runOps(f.fake, [])).failed.code, 'invalid-shape');
  assert.equal((await runOps(f.fake, Array.from({length: LIMITS.maxOps + 1}, () => ({op: 'create', type: 'FRAME'})))).failed.code, 'invalid-shape');
  assert.deepEqual(f.fake.serialize(), before);
});

test('every mistake in a batch has its own code and says what is wrong', async () => {
  const f = await file(), {figma} = f;
  const set = figma.combineAsVariants([figma.createComponent(), figma.createComponent()], f.page), [variant] = set.children;
  figma.createPaintStyle().name = 'Twice';
  figma.createPaintStyle().name = 'Twice';
  const holder = figma.createComponent();
  holder.appendChild(figma.createFrame());
  const frameInside = holder.createInstance().children[0].id;
  const before = f.fake.serialize(), box = f.box.id, edit = props => [{op: 'set', target: box, props}];
  const cases = [
    [[{op: 'set', target: box, targets: [box], props: {}}], 'invalid-shape', /needs only one of target or targets/],
    [[{op: 'delete', target: box, reason: 'old'}], 'invalid-shape', /has no field "reason"/],
    [[{op: 'create', type: 'FRAME', children: [{type: 'TEXT'}]}], 'invalid-shape', /Nested children must be compiled/],
    [[{op: 'create', type: 'FRAME', ifExists: 'x'}], 'invalid-shape', /has no field "ifExists"/],
    [[{op: 'boolean', targets: [box, f.title.id], operation: 'ADD', as: 'both'}], 'invalid-value', /operation must be one of/],
    [[{op: 'delete', targets: []}], 'invalid-shape', /targets needs 1 to/],
    [[{op: 'create', type: 'WIDGET'}], 'invalid-value', /"WIDGET" cannot be created/],
    [[{op: 'create', type: 'SVG'}], 'invalid-shape', /A SVG needs svg/],
    [[{op: 'move', target: 7, parent: 'page'}], 'invalid-value', /node reference must be a string/],
    [[{op: 'set', target: 'later', props: {}}, {op: 'create', type: 'FRAME', as: 'later'}], 'forward-ref', /used before the operation that makes it/],
    [[{op: 'set', target: 'nobody', props: {}}], 'unknown-ref', /neither a node id nor a name/],
    [[{op: 'data-set', target: 'nobody', namespace: 'acme', key: 'k', value: 'v'}], 'unknown-ref', /Nothing earlier is named "nobody"/],
    [[{op: 'data-set', target: 'S:9', namespace: 'acme', key: 'k', value: 'v'}], 'unknown-ref', /S:9/],
    [[{op: 'data-set', target: 'VariableID:9', namespace: 'acme', key: 'k', value: 'v'}], 'unknown-ref', /VariableID:9/],
    [edit({fills: [{type: 'IMAGE', imageHash: {$image: 'photo'}, scaleMode: 'FILL'}]}), 'unknown-ref', /no image asset "photo"/],
    [edit('red'), 'invalid-shape', /props must be an object/],
    [edit({opacity: null}), 'invalid-value', /opacity cannot be null/],
    [edit({name: 4}), 'invalid-value', /name must be text/],
    [edit({locked: 'yes'}), 'invalid-value', /locked must be true or false/],
    [edit({blendMode: 'LOUD'}), 'invalid-value', /blendMode must be one of/],
    [edit({modes: 'Dark'}), 'invalid-value', /modes must be an object/],
    [edit({exportSettings: {}}), 'invalid-value', /exportSettings must be a list/],
    [edit({fillStyle: {$style: 'Twice'}}), 'ambiguous-ref', /2 (PAINT )?styles are named "Twice"/],
    [edit({bind: 'gap'}), 'invalid-value', /bind must be an object/],
    [edit({bind: {name: {$var: 'Theme/gap'}}}), 'invalid-value', /"name" cannot be bound/],
    [edit({bind: {opacity: 'Theme/gap'}}), 'invalid-value', /bind.opacity needs/],
    [edit({bind: {opacity: {$var: 'Other/gap'}}}), 'unknown-ref', /did you mean "Theme\/gap"/],
    [[{op: 'text-edit', target: box, edits: [{replace: 'a', with: 'b'}]}], 'wrong-receiver', /"text-edit" does not work on a RECTANGLE/],
    [[{op: 'prop-add', target: variant.id, name: 'Shown', type: 'BOOLEAN', default: true}], 'variant-component', /component set, not to one variant/],
    [[{op: 'create', type: 'FRAME', parent: frameInside}], 'instance-sublayer', /outside its slots/],
    [[{op: 'set', target: f.use.children[0].id, props: {x: 5}}], 'instance-sublayer', /x cannot be changed inside an instance/],
    [[{op: 'create', type: 'INSTANCE', component: 'Nobody'}], 'unknown-ref', /not a component id, a library key or a name declared earlier/],
    [[{op: 'collection-create', name: 'Size', as: 'size'}, {op: 'set', target: 'size', props: {}}], 'wrong-ref-kind', /"size" is not a layer/],
    [[{op: 'collection-create', name: 'Size', as: 'size'}, {op: 'create', type: 'FRAME', parent: 'size'}], 'wrong-ref-kind', /"size" is not a layer/],
    [edit({fillStyle: 4}), 'invalid-value', /A style reference must be a string/],
    [[{op: 'slot-create', target: holder.id, as: 'slot', props: {layoutMode: 'GRID'}}], 'invalid-value', /A slot cannot use grid layout/],
    [edit({reactions: [{trigger: {type: 'ON_CLICK'}, actions: [{type: 'NODE', destinationId: {$ref: 'S:9'}, navigation: 'NAVIGATE', transition: null}]}]}), 'unknown-ref', /No style "S:9"/],
    [[{op: 'style-set', style: 'Brand', props: {fontSize: 4}}], 'wrong-receiver', /A PAINT style has no fontSize/],
    [[{op: 'style-set', style: 'Brand', props: {colour: 4}}], 'unknown-prop', /A PAINT style has no colour/],
    [[{op: 'text-range', target: f.title.id, ranges: [{match: 'and', props: {width: 4}}]}], 'unknown-prop', /A text range has no width/],
    [[{op: 'set', target: box, props: {}, expect: {colour: 1}}], 'unknown-prop', /There is no property "colour"/],
  ];
  const wrong = [];
  for (const [ops, code, message] of cases) {
    const {status, failed} = await runOps(f.fake, ops);
    if (status !== 'rejected' || failed.code !== code || !message.test(failed.message)) wrong.push({ops: JSON.stringify(ops), code, status, failed});
  }
  assert.deepEqual(wrong, []);
  const seen = await runOps(f.fake, edit({}), {inspect: {targets: ['nobody']}});
  assert.deepEqual([seen.status, seen.failed.code, seen.failed.index], ['rejected', 'unknown-ref', null]);
  assert.deepEqual(differences(f.fake.serialize(), before), []);
});

test('a mistake that only the write can show has its own code and changes nothing', async () => {
  const f = await file(), {figma} = f, box = f.box.id, frame = figma.createFrame(), page = figma.createPage();
  figma.createPaintStyle().name = 'Twice';
  figma.createPaintStyle().name = 'Twice';
  f.theme.addMode('Dark');
  f.theme.addMode('Dark');
  await page.loadAsync();
  const away = figma.createFrame();
  page.appendChild(away);
  const twice = figma.createText();
  await figma.loadFontAsync(INTER);
  twice.characters = 'one two one';
  await f.box.addDevResourceAsync('https://example.com/a', 'A');
  const slotted = figma.createComponent();
  slotted.createSlot();
  const slotUse = slotted.createInstance(), slot = Object.keys(slotUse.componentProperties)[0];
  figma.transformGroup = undefined;
  const before = f.fake.serialize(), edit = props => [{op: 'set', target: box, props}];
  const cases = [
    [edit({fills: ['red']}), 'invalid-value', /A paint must be an object with a type/],
    [edit({modes: {Theme: 'Night'}}), 'unknown-ref', /has no mode "Night"/],
    [edit({modes: {Theme: 'Dark'}}), 'ambiguous-ref', /has 2 mode "Dark"/],
    [edit({fills: [{type: 'SOLID', color: {$var: 'Theme/gap'}}]}), 'variable-type', /is FLOAT; this field needs COLOR/],
    [[{op: 'style-create', kind: 'PAINT', name: 'Twice', ifExists: 'update'}], 'ambiguous-ref', /2 (PAINT )?styles are named "Twice"/],
    [[{op: 'variable-set', variable: 'Theme/gap', clearOverrides: ['Night']}], 'unknown-ref', /No extended mode is named "Night"/],
    [[{op: 'annotation-category-delete', category: 'Nothing'}], 'unknown-ref', /No annotation category "Nothing"/],
    [[{op: 'prop-add', target: f.button.id, name: 'Label', type: 'BOOLEAN', ifExists: 'update'}], 'already-exists', /is a TEXT, not a BOOLEAN/],
    [[{op: 'prop-add', target: f.button.id, name: 'Icon', type: 'INSTANCE_SWAP'}], 'missing-default', /INSTANCE_SWAP property needs a default/],
    [[{op: 'prop-edit', target: f.button.id, name: 'Nothing', value: {name: 'x'}}], 'unknown-property', /available: Label/],
    [[{op: 'instance-props', target: slotUse.id, values: {[slot]: 'x'}}], 'slot-property', /put layers into the slot instead/],
    [[{op: 'instance-swap', target: f.use.id, component: box}], 'not-a-component', /is a RECTANGLE/],
    [[{op: 'motion-duration', target: frame.id, timeline: 3, duration: 1}], 'unknown-ref', /has no timeline "3"; it has none/],
    [[{op: 'dev-resource-add', target: box, url: 'https://example.com/a'}], 'duplicate-resource', /already links/],
    [[{op: 'dev-resource-edit', target: box, url: 'https://example.com/b', name: 'B'}], 'unknown-ref', /has no dev resource/],
    [[{op: 'dev-resource-delete', target: box, url: 'https://example.com/b'}], 'unknown-ref', /has no dev resource/],
    [[{op: 'select', targets: [box, away.id]}], 'several-pages', /holds layers of one page/],
    [[{op: 'move', target: box, parent: 'page', before: f.title.id}], 'not-a-sibling', /is not another child of the target parent/],
    [[{op: 'text-edit', target: twice.id, edits: [{replace: 'one', with: '1'}]}], 'ambiguous-match', /occurs 2 times; give occurrence 1-2 or "all"/],
    [[{op: 'text-edit', target: twice.id, edits: [{replace: 'one', with: '1', occurrence: 3}]}], 'text-not-found', /occurs 2 times, not 3/],
    [[{op: 'text-range', target: twice.id, ranges: [{start: 4, end: 40, props: {fontSize: 20}}]}], 'range-out-of-bounds', /outside a text of 11 characters/],
    [[{op: 'delete', target: f.page.id}], 'current-page', /open page cannot be deleted/],
    [[{op: 'annotation-category-delete', category: 'Development'}], 'preset-category', /is a built-in category/],
    [[{op: 'motion-apply', target: frame.id, style: 'Nothing'}], 'unknown-ref', /Figma animations: /],
    [[{op: 'style-create', kind: 'ANIMATION', name: 'Pulse'}, {op: 'motion-entry-add', style: 'Pulse', animation: 'Fade in', config: {speed: 2}}], 'unsupported-in-this-figma', /takes props only, not speed/],
    [[{op: 'page-move', target: page.id, before: box}], 'not-a-sibling', /is not a child of the target parent/],
    [[{op: 'collection-create', name: 'Size', as: 'size'}, {op: 'set', target: box, props: {fillStyle: {$style: 'size'}}}], 'wrong-ref-kind', /"size" is a collection, not a style/],
    [[{op: 'collection-create', name: 'Size', as: 'size'}, {op: 'move', target: box, parent: 'page', before: 'size'}], 'wrong-ref-kind', /"size" is a collection, not a node/],
    [[{op: 'flatten', targets: [box, frame.id], as: 'flat'}, {op: 'set', target: box, props: {opacity: 1}}], 'removed-node', /was removed by an earlier operation/],
    [[{op: 'transform-group', targets: [box], as: 'turned', modifiers: []}], 'unsupported-in-this-figma', /has no transformGroup/],
    [[{op: 'variable-create', collection: 'Theme', name: 'face', type: 'STRING', as: 'face', values: {'*': 'Nope'}}, {op: 'set', target: twice.id, props: {bind: {fontFamily: {$var: 'face'}}}}], 'font-unavailable', /Nope/],
    [[{op: 'outline-stroke', target: box, as: 'line'}], 'no-stroke', /no stroke to outline/],
  ];
  const wrong = [];
  for (const [ops, code, message] of cases) {
    const {status, failed} = await runOps(f.fake, [{op: 'set', target: frame.id, props: {name: 'Changed'}}, ...ops]);
    if (status !== 'rolled-back' || failed.code !== code || failed.index !== ops.length || !message.test(failed.message)) wrong.push({ops: JSON.stringify(ops), code, status, failed});
  }
  assert.deepEqual(wrong, []);
  assert.deepEqual(differences(f.fake.serialize(), before), []);
});

test('a property can be tied to the selected layer, and to nothing else than one', async () => {
  const f = await file(), [label] = f.button.children, ops = [{op: 'prop-add', target: f.button.id, name: 'Shown', type: 'BOOLEAN', default: true, apply: [{target: 'selection', field: 'visible'}]}];
  f.page.selection = [label, f.box];
  const several = await runOps(f.fake, ops);
  assert.deepEqual([several.status, several.failed.code], ['rejected', 'several-selected']);
  f.page.selection = [label];
  assert.equal((await runOps(f.fake, ops)).status, 'applied');
  assert.match(label.componentPropertyReferences.visible, /^Shown#/);
});

test('the gap of a row or column on a grid of the file is a warning that names only the grid', async () => {
  const gap = {$var: 'Theme/gap'}, warned = async (...ops) => {
    const f = await file(), row = f.figma.createFrame();
    f.list.layoutMode = 'GRID'; f.list.name = 'Cards'; row.layoutMode = 'VERTICAL';
    const {status, warnings} = await runOps(f.fake, ops.map(({all, ...props}) => ({op: 'set', targets: all ? [row.id, f.list.id] : [f.list.id], props})));
    assert.equal(status, 'applied');
    return warnings.filter(({code}) => code === 'gap-on-grid').map(({target, message}) => [target === f.list.id, message.includes('"Cards"'), message.includes(row.id + ' ')]);
  };
  for (const props of [{itemSpacing: 16}, {all: true, itemSpacing: 16}, {counterAxisSpacing: 24}, {bind: {itemSpacing: gap}}]) assert.deepEqual(await warned(props), [[true, true, false]]);
  for (const ops of [[{gridRowGap: 16, gridColumnGap: 24}], [{bind: {itemSpacing: null}}], [{itemSpacing: 16}, {layoutMode: 'VERTICAL'}]]) assert.deepEqual(await warned(...ops), []);
});

test('a property whose name has a "#" is found and listed by its whole name', async () => {
  const f = await file(), [label] = f.button.children, tie = name => [{op: 'set', target: label.id, props: {componentPropertyReferences: {characters: name}}}];
  const done = await runOps(f.fake, [{op: 'prop-add', target: f.button.id, name: 'Item #1', type: 'TEXT', default: 'a'}, ...tie('Item #1')]);
  assert.equal(done.status, 'applied', JSON.stringify(done.failed));
  assert.match(label.componentPropertyReferences.characters, /^Item #1#/);
  assert.match((await runOps(f.fake, tie('Item #2'))).failed.message, /available: Label, Item #1$/);
});

test('all overrides of a variable are cleared, and come back when the batch fails', async () => {
  const f = await file(), child = f.theme.extend('Brand B'), [gap] = await f.figma.variables.getLocalVariablesAsync();
  gap.setValueForMode(child.modes[0].modeId, 20);
  const values = async () => (await f.figma.variables.getVariableCollectionByIdAsync(child.id)).variableOverrides, before = await values(), ops = [{op: 'variable-set', variable: 'Theme/gap', clearOverrides: true}];
  assert.equal(Object.keys(before).length, 1);
  assert.equal((await runOps(f.fake, [...ops, stop(f)])).status, 'rolled-back');
  assert.deepEqual(await values(), before);
  assert.equal((await runOps(f.fake, ops)).status, 'applied');
  assert.deepEqual(await values(), {});
});

test('an empty asset is refused, and a dry run adds no picture to the file', async () => {
  const f = await file(), ops = [{op: 'set', target: f.box.id, props: {fills: [{type: 'IMAGE', imageHash: {$image: 'p'}}]}}], {createImage} = f.figma;
  let made = 0;
  f.figma.createImage = bytes => { made += 1; return createImage(bytes); };
  const empty = await runOps(f.fake, ops, {assets: {p: {kind: 'image', base64: ''}}});
  assert.deepEqual([empty.status, empty.failed.code], ['rejected', 'bad-asset']);
  assert.match(empty.failed.message, /Asset "p" is empty/);
  const checked = await runOps(f.fake, ops, {dryRun: true, assets: {p: {kind: 'image', base64: PNG}}});
  assert.deepEqual([checked.status, made], ['checked', 0], JSON.stringify(checked.failed));
  assert.equal((await runOps(f.fake, ops, {assets: {p: {kind: 'image', base64: PNG}}})).status, 'applied');
  assert.deepEqual([made, f.box.fills[0].scaleMode], [1, 'FILL']);
});

test('damaged notes of earlier runs do not stop a batch', async () => {
  const f = await file(), ops = [{op: 'create', type: 'FRAME', as: 'x', key: 'hero'}], plan = {plan_id: 'd'.repeat(32)};
  for (const text of ['{broken', '"text"']) {
    f.page.setPluginData('draftmaru-design-ops-receipts', text);
    f.page.setPluginData('draftmaru-key-index', text);
    const result = await runOps(f.fake, ops, {plan: {plan_id: `${plan.plan_id}${text.length}`}});
    assert.equal(result.status, 'applied', JSON.stringify(result.failed));
    assert.equal(JSON.parse(f.page.getPluginData('draftmaru-design-ops-receipts')).length, 1);
    assert.deepEqual(JSON.parse(f.page.getPluginData('draftmaru-key-index')), {hero: result.refs.x.id});
  }
});

test('a reply says what it left out', async () => {
  const f = await file(), {figma, page} = f, many = figma.createFrame();
  for (let at = 0; at < LIMITS.maxTargetsPerOp; at += 1) many.appendChild(figma.createRectangle());
  const wide = figma.createFrame();
  wide.resize(9000, 5000);
  const codes = reply => reply.warnings.map(row => row.code);
  const shown = await look(f.fake, {render: [{target: wide.id}, ...Array.from({length: LIMITS.maxRenders}, () => ({target: f.box.id}))]});
  assert.deepEqual([shown.renders.length, codes(shown)], [LIMITS.maxRenders, ['render-scaled', 'render-limit']]);
  assert.ok(shown.renders[0].width * shown.renders[0].height <= LIMITS.maxRenderPixels * 1.01);
  const gone = await runOps(f.fake, [{op: 'delete', target: many.id}]);
  assert.deepEqual([gone.status, gone.deleted.length, codes(gone).includes('deleted-more')], ['applied', LIMITS.maxTargetsPerOp, true]);
  const saved = await runOps(f.fake, [{op: 'version-save', title: 'Before'}, stop(f)]);
  assert.deepEqual([saved.status, codes(saved).includes('version-kept')], ['rolled-back', true]);
  const cut = figma.createFrame();
  for (let at = 0; at < LIMITS.maxInspectNodes; at += 1) cut.appendChild(figma.createRectangle());
  for (const outline of [true, false]) {
    const {inspect} = await look(f.fake, {inspect: {targets: [cut.id, page.id], outline}});
    assert.deepEqual([inspect.truncated, (outline ? inspect.outline : inspect.nodes).length], [true, LIMITS.maxInspectNodes]);
  }
  const unknown = await look(f.fake, {list: ['plugins']});
  assert.deepEqual([unknown.status, unknown.failed.code], ['rejected', 'unknown-list']);
});

test('a grid, a wrapping row and a turned layer are read with their own fields', async () => {
  const f = await file();
  const made = await runOps(f.fake, [
    {op: 'create', type: 'FRAME', as: 'grid', props: {layoutMode: 'GRID', gridRowCount: 2, gridColumnCount: 2, gridRowGap: 4, gridColumnGap: 6}},
    {op: 'create', type: 'RECTANGLE', as: 'cell', parent: 'grid', props: {gridCell: [1, 0], gridColumnSpan: 2}},
    {op: 'create', type: 'FRAME', as: 'row', props: {layoutMode: 'HORIZONTAL', layoutWrap: 'WRAP', counterAxisSpacing: 5}},
    {op: 'create', type: 'RECTANGLE', as: 'turned', props: {rotation: 30}},
  ]);
  assert.equal(made.status, 'applied', JSON.stringify(made.failed));
  const {inspect} = await look(f.fake, {inspect: {targets: ['grid', 'row', 'turned'].map(name => made.refs[name].id)}}), [grid, cell, row, turned] = inspect.nodes;
  assert.deepEqual([grid.layout.mode, grid.layout.rows, grid.layout.columns, grid.layout.rowGap, grid.layout.columnGap], ['GRID', 2, 2, 4, 6]);
  assert.deepEqual([cell.cell, cell.span, row.layout.wrap, row.layout.crossGap, turned.rotation], [[1, 0], [1, 2], true, 5, 30]);
});

test('an expectation can name styles, paints, effects and bindings', async () => {
  const f = await file(), shadow = {type: 'DROP_SHADOW', color: {r: 0, g: 0, b: 0, a: 0.5}, offset: {x: 0, y: 1}, radius: 2, visible: true, blendMode: 'NORMAL'};
  const wanted = {fillStyle: {$style: 'Brand'}, effects: [shadow], bind: {topLeftRadius: {$var: 'Theme/gap'}}};
  assert.equal((await runOps(f.fake, [{op: 'set', target: f.box.id, props: {...wanted, strokes: [RED]}}])).status, 'applied');
  const expect = {...wanted, strokes: [RED], strokeStyle: null};
  assert.equal((await runOps(f.fake, [{op: 'set', target: f.box.id, props: {opacity: 0.5}, expect}])).status, 'applied');
  const stale = await runOps(f.fake, [{op: 'set', target: f.box.id, props: {opacity: 1}, expect: {fillStyle: null}}]);
  assert.deepEqual([stale.failed.code, f.box.opacity], ['expect-mismatch', 0.5]);
});

test('a font that never answers is given up after the limit', async () => {
  const f = await file(), quick = loadBridgeContext(['design_ops_values', 'design_ops_nodes', 'design_ops_library', 'design_ops_look', 'design_ops_rollback', 'design_ops'], {
    DESIGN_OPS_CONTRACT: CONTRACT, DESIGN_OPS_LIMITS: LIMITS, setTimeout: work => setImmediate(work), clearTimeout: clearImmediate}, {includeHelpers: false});
  f.figma.loadFontAsync = () => new Promise(() => {});
  const result = await quick.runDesignOps(f.figma, f.page, {plan_id: 'font', payload: {ops: [{op: 'set', target: f.title.id, props: {characters: 'x'}}]}});
  assert.deepEqual([result.status, result.failed.code], ['rejected', 'font-unavailable']);
  assert.match(result.failed.message, /no answer/);
});

test('library items are imported by key once and used by reference', async () => {
  const f = await file(), key = 'a'.repeat(40), styleKey = 'b'.repeat(40), {fake} = f;
  fake.library[key] = f.button.id;
  fake.newLibraryStyle('PAINT', {name: 'Remote', key: styleKey});
  const before = fake.serialize(), ops = [{op: 'create', type: 'INSTANCE', component: 'key:' + key, as: 'i'}, {op: 'create', type: 'INSTANCE', component: 'key:' + key}, {op: 'set', target: f.box.id, props: {fillStyle: {$style: 'key:' + styleKey}}}];
  assert.equal((await runOps(fake, [...ops, stop(f)])).status, 'rolled-back');
  assert.deepEqual(fake.serialize(), before);
  fake.calls.imports.length = 0;
  const result = await runOps(fake, ops);
  assert.equal(result.status, 'applied', JSON.stringify(result.failed));
  assert.deepEqual(fake.calls.imports.sort(), [key, styleKey]);
  const refused = await runOps(fake, [{op: 'style-set', style: 'key:' + styleKey, props: {name: 'Mine'}}]);
  assert.equal(refused.failed.code, 'remote-item');
});

test('every text range property is applied to its range only and rolled back', async () => {
  const values = {fontSize: 20, fontName: {family: 'Inter', style: 'Bold'}, textCase: 'UPPER', letterSpacing: {unit: 'PERCENT', value: 5}, lineHeight: {unit: 'PIXELS', value: 30}, hyperlink: {type: 'URL', value: 'https://example.com'}, fills: [{type: 'SOLID', color: {r: 0, g: 1, b: 0}}],
    textStyle: {$style: 'Body'}, fillStyle: {$style: 'Brand'}, textDecoration: 'STRIKETHROUGH', textDecorationStyle: 'WAVY', textDecorationOffset: {unit: 'PIXELS', value: 3}, textDecorationThickness: {unit: 'PIXELS', value: 2}, textDecorationColor: {value: RED}, textDecorationSkipInk: false,
    listOptions: {type: 'ORDERED'}, listSpacing: 4, indentation: 1, paragraphIndent: 6, paragraphSpacing: 7, textWrapStyle: 'PRETTY', bind: {fontSize: {$var: 'Theme/gap'}}};
  assert.deepEqual(Object.keys(values).sort(), Object.keys(CONTRACT.textRangeProps).sort());
  const lacks = name => ['listOptions', 'indentation'].includes(name) || (CONTRACT.props[name] && !CONTRACT.props[name].on.includes('TEXT_PATH'));
  for (const type of ['TEXT', 'TEXT_PATH']) for (const [name, value] of Object.entries(values).filter(([name]) => type === 'TEXT' || !lacks(name))) {
    const f = await file();
    f.figma.createTextStyle().name = 'Body';
    if (type === 'TEXT_PATH') {
      const path = f.figma.createVector();
      await f.figma.loadFontAsync({family: 'Inter', style: 'Regular'});
      path.vectorPaths = [{windingRule: 'NONZERO', data: 'M 0 0 L 80 40'}];
      f.title = f.figma.createTextPath(path, 0, 0);
      f.title.characters = 'Along the curve';
    }
    f.fake.clearUndo();
    const before = f.fake.serialize(), props = /^textDecoration./.test(name) ? {textDecoration: 'UNDERLINE', [name]: value} : {[name]: value}, op = {op: 'text-range', target: f.title.id, ranges: [{start: 4, end: 10, props}]};
    const read = {textStyle: 'textStyleId', fillStyle: 'fillStyleId', bind: 'boundVariables'}[name] || name, prior = f.title.getStyledTextSegments([read], 0, 4);
    f.fake.breakUndo = true;
    const failed = await runOps(f.fake, [op, stop(f)]);
    assert.deepEqual([failed.status, failed.rollback], ['rolled-back', {strategy: 'journal', conflicts: []}], name);
    assert.deepEqual(differences(f.fake.serialize(), before), [], name);
    const done = await runOps(f.fake, [op]);
    assert.equal(done.status, 'applied', `${name}: ${JSON.stringify(done.failed)}`);
    assert.deepEqual(f.title.getStyledTextSegments([read], 0, 4), prior, name);
    const [now] = f.title.getStyledTextSegments([read], 4, 10);
    if (typeof value !== 'object') assert.equal(now[read], value, name);
    else assert.ok(JSON.stringify(now[read]).length > 2, name);
  }
});

test('every style property is applied and rolled back on each kind that has it', async () => {
  const special = {paints: [RED], effects: [{type: 'LAYER_BLUR', radius: 2}], layoutGrids: [{pattern: 'GRID', sectionSize: 8}], fontName: {family: 'Inter', style: 'Bold'}, letterSpacing: {unit: 'PIXELS', value: 1}, lineHeight: {unit: 'PIXELS', value: 22}, documentationLinks: [{uri: 'https://example.com'}]};
  const words = {PAINT: 'Paint', TEXT: 'Text', EFFECT: 'Effect', GRID: 'Grid', ANIMATION: 'CustomAnimation'};
  const run = async (kind, props, where) => {
    const f = await file(), style = f.figma[`create${words[kind]}Style`]();
    style.name = 'Under test';
    f.fake.clearUndo();
    const before = f.fake.serialize(), op = {op: 'style-set', style: 'Under test', props};
    f.fake.breakUndo = true;
    const failed = await runOps(f.fake, [op, stop(f)]);
    assert.deepEqual([failed.status, failed.rollback], ['rolled-back', {strategy: 'journal', conflicts: []}], `${where} ${JSON.stringify(failed.failed)}`);
    assert.deepEqual(differences(f.fake.serialize(), before), [], where);
    const done = await runOps(f.fake, [op]);
    assert.equal(done.status, 'applied', `${where} ${JSON.stringify(done.failed)}`);
    return style;
  };
  for (const [name, spec] of Object.entries(CONTRACT.styleProps)) for (const kind of spec.on) for (const value of spec.enum || [Object.hasOwn(special, name) ? special[name] : spec.value === 'number' ? 9 : spec.value === 'boolean' ? true : 'Words']) {
    const style = await run(kind, {[name]: value}, `${kind}.${name}`);
    if (typeof value !== 'object') assert.equal(style[name], value);
  }
  for (const field of CONTRACT.bindable.text) {
    if (field === 'fontFamily' || field === 'fontStyle') continue;
    const style = await run('TEXT', {bind: {[field]: {$var: 'Theme/gap'}}}, `bind ${field}`);
    assert.ok(style.boundVariables[field], field);
  }
});

test('the reply shows the changed layers, pictures of them, and what the file offers', async () => {
  const f = await file(), result = await runOps(f.fake, [{op: 'create', as: 'card', type: 'FRAME', props: {name: 'Card', width: 200, height: 100, layoutMode: 'VERTICAL', paddingLeft: 4, fills: [RED]}}, {op: 'create', type: 'TEXT', parent: 'card', props: {characters: 'Hi'}}], {inspect: true, render: [{target: 'card', scale: 2, name: 'card'}, {target: f.box.id, width: 50, format: 'JPG'}]});
  assert.equal(result.status, 'applied', JSON.stringify(result.failed));
  const [card, text] = result.inspect.nodes;
  assert.deepEqual([card.name, card.w, card.layout.mode, card.layout.pad, text.parent, text.text.characters], ['Card', 200, 'VERTICAL', [0, 0, 0, 4], card.id, 'Hi']);
  assert.deepEqual(result.renders.map(row => [row.name, row.format, row.width, row.height]), [['card', 'PNG', 400, 200], ['Rectangle', 'JPG', 50, 50]]);
  assert.equal(Buffer.from(result.renders[0].base64, 'base64').length, result.renders[0].bytes);
  const seen = await look(f.fake, {inspect: {targets: ['page'], depth: 1}, render: [{target: f.list.id}], list: ['styles', 'variables', 'components', 'pages', 'animations', 'shaders', 'annotation-categories', 'fonts', 'fonts:Inter']});
  assert.equal(seen.status, 'looked', JSON.stringify(seen.failed));
  assert.equal(seen.inspect.nodes.length, 1 + f.page.children.length);
  assert.deepEqual([seen.lists.styles[0].name, seen.lists.variables[0].variables[0].name, seen.lists.components[0].name, seen.lists.fonts], ['Brand', 'gap', 'Component', ['Inter', 'Roboto Mono']]);
  assert.ok(seen.lists['fonts:Inter'].includes('Bold'));
  assert.equal((await look(f.fake, {inspect: {targets: ['9:9']}})).status, 'rejected');
  // No mixed symbol, function or undefined value may reach the reply.
  assert.deepEqual(JSON.parse(JSON.stringify(result)), result);
});

test('variables of enabled team libraries are listed and used by their key', async () => {
  const f = await file(), named = async list => (await look(f.fake, {list: [list]}));
  const none = await named('library-variables');
  assert.deepEqual([none.status, none.lists['library-variables'], none.warnings.map(row => row.code)], ['looked', [], ['no-library-variables']]);
  const brand = f.figma.variables.createVariable('space/16', (await f.figma.variables.getLocalVariableCollectionsAsync())[0], 'FLOAT');
  brand.setValueForMode((await f.figma.variables.getLocalVariableCollectionsAsync())[0].modes[0].modeId, 16);
  f.fake.libraryCollections = [{key: 'c1', name: 'Tokens', libraryName: 'Brand', variables: [{name: 'space/16', key: brand.key, resolvedType: 'FLOAT'}]}, {key: 'c2', name: 'Secret', libraryName: 'Other team'}];
  const seen = await named('library-variables');
  assert.deepEqual(seen.lists['library-variables'], [{library: 'Brand', name: 'Tokens', key: 'c1', variables: [{name: 'space/16', type: 'FLOAT', key: brand.key}]}]);
  assert.deepEqual(seen.warnings.map(row => [row.code, row.target]), [['library-unreadable', 'c2']]);
  const {key} = seen.lists['library-variables'][0].variables[0];
  assert.equal((await runOps(f.fake, [{op: 'set', target: f.box.id, props: {bind: {width: {$var: `key:${key}`}}}}])).status, 'applied');
  assert.ok(f.fake.calls.imports.includes(key));
  // A side that hugs or fills takes the size of its variable, and the other side keeps its sizing.
  const row = await runOps(f.fake, [{op: 'create', type: 'FRAME', as: 'row', props: {layoutMode: 'HORIZONTAL', width: 300, height: 100}}, {op: 'create', type: 'FRAME', as: 'cell', parent: 'row',
    props: {layoutMode: 'HORIZONTAL', layoutSizingHorizontal: 'FILL', layoutSizingVertical: 'FILL'}}, {op: 'set', target: 'cell', props: {bind: {width: {$var: brand.id}}}}]);
  const cell = await f.figma.getNodeByIdAsync(row.refs.cell.id);
  assert.deepEqual([row.status, cell.width, cell.layoutSizingHorizontal, cell.layoutSizingVertical, cell.boundVariables.width.id], ['applied', 16, 'FIXED', 'FILL', brand.id]);
  // A plugin that was published before the permission was added.
  Object.defineProperty(f.figma, 'teamLibrary', {value: undefined});
  const old = await named('library-variables');
  assert.deepEqual([old.status, old.failed.code], ['rejected', 'unsupported-in-this-figma']);
  assert.match(old.failed.message, /permission "teamlibrary"/);
});

test('a failed picture is a warning and the drawing stays', async () => {
  const f = await file();
  f.fake.breakExport = true;
  const result = await runOps(f.fake, [{op: 'create', type: 'FRAME', as: 'x'}], {render: [{target: 'x'}]});
  assert.deepEqual([result.status, result.renders, result.warnings[0].code], ['applied', [], 'render-failed']);
});

test('a label or a color is a small edit; new, shared, linked or many layers are the work of a screen', async () => {
  const f = await file(), {figma} = f.fake, title = {op: 'text-edit', target: f.title.id, edits: [{replace: f.title.characters, with: 'Open'}]};
  const scope = async rows => { const result = await runOps(f.fake, rows); assert.equal(result.status, 'applied', JSON.stringify(result.failed)); return result.scope; };
  const inner = f.button.children[0], six = Array.from({length: 6}, () => figma.createRectangle().id);
  assert.equal(await scope([title]), 'edit');
  assert.equal(await scope([{op: 'set', targets: six.slice(1), props: {opacity: 0.5}}]), 'edit');
  assert.equal(await scope([{op: 'set', targets: six, props: {opacity: 0.4}}]), 'screen');
  assert.equal(await scope([{op: 'set', target: inner.id, props: {opacity: 0.5}}]), 'screen');
  assert.equal(await scope([{op: 'set', target: six[0], props: {reactions: []}}]), 'screen');
  assert.equal(await scope([{op: 'create', type: 'RECTANGLE', as: 'new'}]), 'screen');
});

test('an animated frame is exported as a film, and anything else is refused with the reason of Figma', async () => {
  const f = await file(), frame = {op: 'create', type: 'FRAME', as: 'scene', props: {width: 200, height: 100}}, dot = {op: 'create', type: 'RECTANGLE', as: 'dot', parent: 'scene'};
  const track = {op: 'motion-track', target: 'dot', field: 'OPACITY', track: {baseValue: {type: 'FLOAT', value: 0}, keyframes: [{timelinePosition: 0, value: {type: 'FLOAT', value: 0}}, {timelinePosition: 1, value: {type: 'FLOAT', value: 1}}]}};
  const films = [{target: 'scene', format: 'MP4', fps: 24, quality: 'LOW', scale: 2}, {target: 'scene', format: 'GIF', loopCount: 3, width: 100}, {target: 'scene', format: 'WEBM'}];
  const result = await runOps(f.fake, [frame, dot, track], {render: films});
  assert.equal(result.status, 'applied', JSON.stringify(result.failed));
  assert.deepEqual(result.renders.map(row => [row.format, row.width, row.height]), [['MP4', 400, 200], ['GIF', 100, 50], ['WEBM', 200, 100]]);
  assert.deepEqual(f.fake.calls.films, [{format: 'MP4', constraint: {type: 'SCALE', value: 2}, fps: 24, quality: 'LOW'}, {format: 'GIF', constraint: {type: 'WIDTH', value: 100}, loopCount: 3}, {format: 'WEBM'}]);
  const still = await look(f.fake, {render: [{target: result.refs.dot.id, format: 'MP4'}]});
  assert.deepEqual([still.status, still.renders, still.warnings[0].code], ['looked', [], 'render-failed']);
  assert.match(still.warnings[0].message, /top-level frame with animated content/);
  f.fake.filmBytes = LIMITS.maxRenderBytes + 1;
  const large = await look(f.fake, {render: [{target: result.refs.scene.id, format: 'MP4'}]});
  assert.deepEqual([large.renders, large.warnings[0].code], [[], 'render-too-large']);
  assert.match(large.warnings[0].message, /fewer frames per second or a lower quality, or export it in Figma/);
});

test('images are checked and added to the file before the first write', async () => {
  const f = await file(), bad = await runOps(f.fake, [{op: 'set', target: f.box.id, props: {fills: [{type: 'IMAGE', imageHash: {$image: 'p'}, scaleMode: 'FILL'}]}}], {assets: {p: {kind: 'image', base64: 'AAAA'}}});
  assert.deepEqual([bad.status, bad.failed.code], ['rejected', 'bad-asset']);
  const good = await runOps(f.fake, [{op: 'set', target: f.box.id, props: {fills: [{type: 'IMAGE', imageHash: {$image: 'p'}, scaleMode: 'FILL'}]}}], {assets: {p: {kind: 'image', base64: PNG}}});
  assert.equal(good.status, 'applied');
});

test('a thousand operations: indexes are read once, pages are not walked', async t => {
  const f = await file(), ops = [];
  for (let at = 0; at < 200; at += 1) {
    ops.push({op: 'create', as: `r${at}`, type: 'FRAME', props: {name: `Row ${at}`, layoutMode: 'HORIZONTAL', itemSpacing: 8, width: 320, layoutSizingVertical: 'HUG', y: at * 60}},
      {op: 'create', as: `t${at}`, type: 'TEXT', parent: `r${at}`, props: {characters: `Label ${at}`, fontSize: 16, layoutSizingHorizontal: 'FILL'}},
      {op: 'create', as: `b${at}`, type: 'RECTANGLE', parent: `r${at}`, props: {width: 24, height: 24, fillStyle: {$style: 'Brand'}}},
      {op: 'set', target: `r${at}`, props: {bind: {paddingLeft: {$var: 'Theme/gap'}}}}, {op: 'set', target: f.box.id, props: {opacity: (at % 10) / 10}});
  }
  const loads = f.fake.calls.loads, started = performance.now(), result = await runOps(f.fake, ops), took = performance.now() - started;
  assert.equal(result.status, 'applied', JSON.stringify(result.failed));
  assert.deepEqual([result.applied, result.mismatches.length, f.fake.calls.finds], [1000, 0, 0]);
  // Five kinds of style, the variables and one font: nothing is loaded per operation.
  assert.ok(f.fake.calls.loads - loads <= 8, `${f.fake.calls.loads - loads} loads`);
  t.diagnostic(`1000 operations in ${Math.round(took)} ms on the fake: ${JSON.stringify(result.timing)}`);
  const undo = await file(), begin = performance.now(), back = await runOps(undo.fake, [...ops.map(op => op.target === f.box.id ? {...op, target: undo.box.id} : op), stop(undo)]);
  assert.deepEqual([back.status, back.rollback.strategy], ['rolled-back', 'journal']);
  t.diagnostic(`the same batch with a rollback: ${Math.round(performance.now() - begin)} ms`);
});

test('an undo takes back every step of the batch and nothing before it', async () => {
  const f = await file(), {figma, fake} = f, before = figma.createFrame();
  before.name = 'Drawn just before';
  figma.commitUndo();
  const card = figma.createComponent(), key = card.addComponentProperty('Old', 'BOOLEAN', true);
  figma.commitUndo();
  const state = fake.serialize();
  const result = await runOps(fake, [
    {op: 'create', type: 'COMPONENT', as: 'part', props: {layoutMode: 'VERTICAL'}}, {op: 'slot-create', target: 'part', as: 'slot'},
    {op: 'prop-delete', target: card.id, name: 'Old'}, {op: 'create', type: 'FRAME', as: 'last'}, stop(f)]);
  assert.deepEqual([result.status, result.rollback.strategy, result.rollback.conflicts], ['rolled-back', 'undo', []]);
  assert.deepEqual(differences(state, fake.serialize()), []);
  assert.deepEqual([before.removed, Object.keys(card.componentPropertyDefinitions)], [false, [key]]);
});

test('the files share one scope with the rest of the plugin', () => {
  const root = path.resolve(__dirname, '..'), python = 'import sys; sys.path.insert(0, "tools"); import figma_workspace as w; print(w.assemble_shared_runtime(w.ROOT / "figma-bridge"))';
  const shared = execFileSync('python3', ['-B', '-c', python], {cwd: root, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024});
  const publisher = fs.readFileSync(path.join(root, 'tools/figma_workspace.py'), 'utf8');
  const names = [...publisher.match(/for source in \(('profile_policy\.js'[\s\S]*?)\):/)[1].matchAll(/'([\w.]+)'/g)].map(match => match[1]);
  assert.deepEqual(names.slice(names.indexOf('native_fast_read.js') + 1), ['design_ops_values.js', 'design_ops_nodes.js', 'design_ops_library.js', 'design_ops_look.js', 'design_ops_rollback.js', 'design_ops.js', 'device_overlay.js']);
  const declared = [...publisher.matchAll(/'const ([A-Za-z_]+) = /g)].map(match => match[1]);
  const parts = names.map(name => [name, readBridgeSource(name)]).concat([['shared runtime', shared]]);
  // A second "const" is a syntax error; a second "function" silently replaces the first, so names are compared too.
  new vm.Script([...new Set(declared)].map(name => `const ${name} = {};`).join('\n') + '\n' + parts.map(part => part[1]).join('\n'));
  const owner = new Map(declared.map(name => [name, 'publisher']));
  for (const [file_, source] of parts) for (const [, name] of source.matchAll(/^(?:async )?(?:function\*?|const|let|var|class) ([A-Za-z_$][\w$]*)/gm)) {
    if (/^design_ops/.test(file_)) assert.match(name, /^(designOps|DESIGN_OPS|runDesign)/);
    if (/^(designOps|DESIGN_OPS|runDesign)/.test(name)) assert.ok(!owner.has(name), `${name} is declared in ${owner.get(name)} and ${file_}`);
    owner.set(name, file_);
  }
});
