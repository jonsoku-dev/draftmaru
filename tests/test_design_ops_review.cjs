/* What an adversarial review of the bridge found: results that a batch lost, waited for, overwrote or did not mention. */
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {createFakeFigma, differences, runOps, look, clock, LIMITS} = require('./helpers/fake_design_figma.cjs');

const ROOT = path.resolve(__dirname, '..'), INTER = {family: 'Inter', style: 'Regular'}, BOLD = {family: 'Inter', style: 'Bold'}, RED = {type: 'SOLID', color: {r: 1, g: 0, b: 0}};
const BROKEN = target => ({op: 'text-edit', target, edits: [{replace: 'never in the text', with: ''}]});
const applied = result => { assert.equal(result.status, 'applied', JSON.stringify([result.failed, result.rollback])); return result; };
const codes = result => result.warnings.map(row => row.code);
const during = (fake, where, edit) => { fake.beforeWrite = name => { if (name !== where) return false; edit(); return true; }; };
const letters = node => node.children.map(child => child.name).join('');

async function file() {
  const fake = createFakeFigma(), {figma, page} = fake;
  await figma.loadFontAsync(INTER);
  const box = figma.createRectangle(), title = figma.createText(), wall = figma.createFrame();
  title.characters = 'Buy now';
  title.x = 200;
  fake.clearUndo();
  return {fake, figma, page, box, title, wall};
}
/* A frame with children named a, b, c, ... */
function row(f, names, parent = f.figma.createFrame()) { return [parent, [...names].map(name => { const node = f.figma.createRectangle(); node.name = name; parent.appendChild(node); return node; })]; }
async function rejects(f, ops, code) {
  const before = f.fake.serialize(), result = await runOps(f.fake, ops);
  assert.deepEqual([result.status, result.failed && result.failed.code], ['rejected', code], JSON.stringify(result.failed));
  assert.deepEqual(differences(f.fake.serialize(), before), []);
  return result;
}

test('a delete that would remove a result of the same batch is refused', async () => {
  const theme = [{op: 'collection-create', name: 'T', modes: ['a', 'Dark'], ifExists: 'update'}, {op: 'variable-create', collection: 'T', name: 'x', type: 'FLOAT', values: {a: 1, Dark: 2}, ifExists: 'update'}];
  const brand = {op: 'style-create', kind: 'PAINT', name: 'Brand', props: {paints: [RED]}, ifExists: 'update'}, hero = {op: 'create', key: 'hero', as: 'hero', type: 'FRAME'}, part = {op: 'create', key: 'part', as: 'part', type: 'FRAME', parent: 'hero'};
  const f = await file(), {refs} = applied(await runOps(f.fake, [...theme, brand, hero, part]));
  for (const ops of [[{op: 'delete', target: refs.hero.id}, hero], [{op: 'delete', target: refs.hero.id}, hero, part], [{op: 'style-delete', style: 'Brand'}, brand], [{op: 'collection-delete', collection: 'T'}, ...theme],
    [{op: 'collection-delete', collection: 'T'}, theme[1]], [{op: 'variable-delete', variable: 'T/x'}, theme[1]], [{op: 'mode-remove', collection: 'T', mode: 'Dark'}, {op: 'mode-add', collection: 'T', name: 'Dark', ifExists: 'reuse'}]]) {
    await rejects(f, ops, 'deletes-own-result');
  }
  // What leaves the layer first is not lost with it.
  const moved = applied(await runOps(f.fake, [{...part, parent: 'page'}, {op: 'delete', target: refs.hero.id}]));
  assert.deepEqual([moved.deleted, (await f.figma.getNodeByIdAsync(refs.part.id)).parent.type], [[refs.hero.id], 'PAGE']);
});

test('a layer that someone deletes during a batch does not cost them the rest of their work', async () => {
  const f = await file();
  let mine;
  during(f.fake, 'set_visible', () => { f.box.remove(); mine = f.figma.createRectangle(); });
  const result = await runOps(f.fake, [{op: 'set', target: f.box.id, props: {opacity: 0.2}}, {op: 'set', target: f.wall.id, props: {visible: false}}, BROKEN(f.title.id)]);
  assert.deepEqual([result.rollback.strategy, mine.removed, f.wall.visible, result.rollback.conflicts.map(item => item.target)], ['journal', false, true, [f.box.id]], JSON.stringify(result));
});

test('"expect" still holds after the fonts have loaded and at the write itself', async () => {
  const f = await file(), load = f.figma.loadFontAsync, edit = {op: 'set', target: f.box.id, props: {opacity: 0.2}, expect: {opacity: 1}};
  f.fake.unloadFonts();
  f.figma.loadFontAsync = async font => { f.box.opacity = 0.9; return load(font); };
  const late = await runOps(f.fake, [edit, {op: 'set', target: f.title.id, props: {fontSize: 20}}]);
  assert.deepEqual([late.status, late.failed.code, f.box.opacity], ['rejected', 'expect-mismatch', 0.9]);
  const g = await file();
  during(g.fake, 'set_visible', () => { g.box.opacity = 0.9; });
  const during2 = await runOps(g.fake, [{op: 'set', target: g.wall.id, props: {visible: false}}, {...edit, target: g.box.id}]);
  assert.deepEqual([during2.status, during2.failed.code, g.box.opacity], ['rolled-back', 'expect-mismatch', 0.9]);
  // Two operations of one batch on one layer do not trip over each other.
  applied(await runOps(g.fake, [{...edit, target: g.box.id, expect: {opacity: 0.9}}, {...edit, target: g.box.id, expect: {opacity: 0.9}}]));
});

test('sizes and pictures wait for the font that Figma fetches for other scripts', {timeout: 20000}, async t => {
  clock.real = true;
  t.after(() => { clock.real = false; });
  const run = async (characters, lateFont, plan) => {
    const f = await file(), start = Date.now();
    f.fake.lateFont = () => lateFont(Date.now() - start);
    const result = applied(await runOps(f.fake, [{op: 'create', key: 'late', as: 'late', type: 'TEXT', props: {characters}}], {inspect: true, plan}));
    return [Date.now() - start, codes(result)];
  };
  const [late, warnings] = await run('A \u7de8\u96c6 B', ms => ms > 250);
  assert.ok(late >= 250 && late < 2000, `${late} ms`);
  assert.deepEqual(warnings, []);
  assert.ok((await run('A \u7de8\u96c6 B', () => true))[0] < 1000, 'a font that has the letters costs one short wait');
  assert.ok((await run('Save \u2014 \u20ac5', () => false))[0] < 200, 'Latin text does not wait');
  assert.ok((await run('\u2605\u2605\u2606 \u20a95', ms => ms > 250))[0] >= 250, 'many fonts lack stars and the won sign');
  // A font that never comes is named, and the change stays applied.
  assert.deepEqual((await run('\u7de8\u96c6', () => false, {expires_at: Date.now() / 1000 + 6}))[1], ['font-late']);
});

test('the wait for late fonts takes no edit for a wrong result, and covers long, indirect and flattened text', {timeout: 30000}, async t => {
  clock.real = true;
  t.after(() => { clock.real = false; });
  const timed = async (f, ops, options) => { const start = Date.now(), result = applied(await runOps(f.fake, ops, options)); return [Date.now() - start, codes(result), result]; };
  // A person edits one text and deletes another one during the wait.
  let f = await file(), start = Date.now();
  f.fake.lateFont = () => Date.now() - start > 300;
  const second = f.figma.createText(); f.box.parent.appendChild(second);
  setTimeout(() => { f.box.opacity = 0.9; second.remove(); }, 120);
  let [ms, warnings, result] = await timed(f, [{op: 'set', target: f.box.id, props: {opacity: 0.2}}, ...[f.title, second].map(node => ({op: 'set', target: node.id, props: {characters: '\u7de8\u96c6'}}))], {inspect: false});
  assert.ok(ms >= 300, `${ms} ms`);
  assert.deepEqual([warnings, result.mismatches, typeof result.scope], [[], [], 'string']);
  // Opacity redraws no letter.
  f = await file(); f.title.characters = '\u7de8\u96c6'; f.fake.lateFont = () => false;
  assert.ok((await timed(f, [{op: 'set', target: f.title.id, props: {opacity: 0.5}}]))[0] < 200);
  // A text that is too long to look at still gets the usual time.
  f = await file(); f.fake.lateFont = () => true;
  assert.ok((await timed(f, [{op: 'set', target: f.title.id, props: {characters: '\u7de8'.repeat(2002)}}]))[0] >= 250);
  // Figma flattens what it has drawn.
  f = await file(); start = Date.now(); f.fake.lateFont = () => Date.now() - start > 300;
  const flatten = f.figma.flatten; let drawn = '';
  f.figma.flatten = (nodes, ...rest) => { drawn = nodes[0].fillGeometry[0].data; return flatten(nodes, ...rest); };
  await timed(f, [{op: 'create', as: 'mark', type: 'TEXT', props: {characters: '\u7de8\u96c6'}}, {op: 'flatten', targets: ['mark'], as: 'shape'}]);
  assert.notEqual(drawn, '');
  // Texts that were drawn long ago cost no wait, and new ones share a single wait.
  f = await file(); f.fake.lateFont = () => true; f.title.characters = '\u2192';
  assert.ok((await timed(f, [{op: 'flatten', targets: [f.title.id], as: 'icon'}]))[0] < 200);
  const names = ['a', 'b', 'c', 'd', 'e'];
  assert.ok((await timed(f, [...names.map(as => ({op: 'create', as, type: 'TEXT', props: {characters: '\u2192'}})), ...names.map(as => ({op: 'flatten', targets: [as], as: as + '2'}))]))[0] < 1000);
  // A style that is created again with other values redraws the texts that use it.
  const style = {op: 'style-create', kind: 'TEXT', name: 'Body', props: {fontSize: 16}, ifExists: 'update'};
  await timed(f, [style]);
  assert.ok((await timed(f, [{...style, props: {fontSize: 18}}]))[0] >= 250);
});

test('an answer that Figma never gives does not hold the plugin', {timeout: 20000}, async t => {
  clock.real = true;
  t.after(() => { clock.real = false; });
  const soon = () => ({plan: {expires_at: Date.now() / 1000 + 5}}), never = () => new Promise(() => {});
  const f = await file();
  f.figma.importComponentByKeyAsync = never;
  const g = await file(), get = g.figma.getNodeByIdAsync;
  g.figma.getNodeByIdAsync = async id => { const node = await get(id); return new Proxy(node, {get: (target, name) => name === 'exportAsync' ? never : target[name], set: (target, name, value) => { target[name] = value; return true; }, has: (target, name) => name in target}); };
  const h = await file();
  h.fake.unloadFonts();
  h.figma.loadFontAsync = never;
  const [imported, exported, font] = await Promise.all([runOps(f.fake, [{op: 'create', as: 'x', type: 'INSTANCE', component: 'key:' + 'a'.repeat(40)}], soon()),
    runOps(g.fake, [{op: 'set', target: g.box.id, props: {opacity: 0.4}}], {render: [{target: g.box.id}], ...soon()}), runOps(h.fake, [{op: 'set', target: h.title.id, props: {fontSize: 20}}], soon())]);
  assert.deepEqual([imported.status, imported.failed.code], ['rejected', 'import-failed']);
  assert.deepEqual([exported.status, codes(exported), g.box.opacity], ['applied', ['render-failed'], 0.4]);
  assert.equal(font.status, 'rejected');
});

test('a document that runs again keeps its order, and names what it no longer has', async () => {
  const f = await file(), doc = names => [{op: 'create', key: 'list', as: 'list', type: 'FRAME', props: {layoutMode: 'VERTICAL'}}, ...[...names].map(name => ({op: 'create', key: 'list/' + name, parent: 'list', type: 'RECTANGLE', props: {name}}))];
  const list = await f.figma.getNodeByIdAsync(applied(await runOps(f.fake, doc('AC'))).refs.list.id);
  for (const [next, order, left] of [['ABC', 'ABC', []], ['ZABC', 'ZABC', []], ['CZAB', 'CZAB', []], ['CB', 'CZAB', ['not-in-document']]]) {
    const result = applied(await runOps(f.fake, doc(next)));
    assert.deepEqual([letters(list), codes(result)], [order, left], next);
  }
  // A layer that the document leaves empty inside another one is named too, but not when the document has only that layer.
  const outer = {op: 'create', key: 'outer', as: 'outer', type: 'FRAME'}, inside = {op: 'create', key: 'chips', as: 'chips', parent: 'outer', type: 'FRAME'}, chip = {op: 'create', key: 'chip', parent: 'chips', type: 'RECTANGLE', props: {name: 'Chip'}};
  const {id} = applied(await runOps(f.fake, [outer, inside, chip])).refs.outer;
  assert.match(applied(await runOps(f.fake, [outer, inside])).warnings[0].message, /^1 layers .*"Chip"/);
  assert.deepEqual(codes(applied(await runOps(f.fake, [{op: 'create', key: 'chips', parent: id, type: 'FRAME', props: {opacity: 0.5}}]))), []);
  // Layers of someone else keep their place.
  const [, [mine]] = row(f, 'm', list);
  list.insertChild(1, mine);
  applied(await runOps(f.fake, doc('CZAB')));
  assert.equal(letters(list), 'CmZAB');
});

test('a second screen does not call the components of the first one unwanted', async () => {
  const f = await file(), part = name => [{op: 'create', key: name, as: name, parent: 'parts', type: 'COMPONENT', props: {name}}];
  const screen = (name, parts) => [{op: 'create', key: 'parts', as: 'parts', type: 'FRAME', props: {name: 'Components'}}, ...parts.flatMap(part), {op: 'create', key: name, as: name, type: 'FRAME', props: {name}},
    ...parts.map(item => ({op: 'create', key: `${name}/${item}`, parent: name, type: 'INSTANCE', component: item}))];
  applied(await runOps(f.fake, screen('first', ['Button', 'Switch'])));
  assert.deepEqual(codes(applied(await runOps(f.fake, screen('second', ['Button', 'Cell'])))), []);
  // Without its last instance, a component is left over like any other layer.
  const uses = f.page.findAll(node => node.type === 'INSTANCE' && node.name === 'Switch');
  assert.equal(uses.length, 1);
  uses[0].remove();
  const result = applied(await runOps(f.fake, screen('second', ['Button', 'Cell'])));
  assert.deepEqual(codes(result), ['not-in-document']);
  assert.match(result.warnings[0].message, /^1 layers .*"Switch"/);
});

test('a new variable has a value in every mode, and another collection of the same name is not taken over', async () => {
  const f = await file(), color = (name, r) => ({op: 'variable-create', collection: 'Color', name, type: 'COLOR', values: {Light: {r, g: 0, b: 0, a: 1}}});
  const result = applied(await runOps(f.fake, [{op: 'collection-create', name: 'Color', modes: ['Light', 'Dark']}, color('a', 0.5), color('b', 0.25), {op: 'variable-set', variable: 'Color/b', values: {Dark: {r: 1, g: 1, b: 1, a: 1}}}]));
  const [a, b] = await f.figma.variables.getLocalVariablesAsync();
  assert.deepEqual([a, b].map(item => Object.values(item.valuesByMode).map(value => value.r)), [[0.5, 0.5], [0.25, 1]]);
  assert.deepEqual(codes(result), ['mode-value-copied']);
  assert.match(result.warnings[0].message, /a \(Dark\)/);
  assert.doesNotMatch(result.warnings[0].message, /b \(/);
  await rejects(f, [{op: 'collection-create', name: 'Color', modes: ['Day', 'Night'], ifExists: 'update'}], 'collection-mismatch');
  applied(await runOps(f.fake, [{op: 'collection-create', name: 'Color', modes: ['Light', 'High contrast'], ifExists: 'update'}]));
});

test('several layers move side by side, in the given order', async () => {
  for (const [where, order] of [[{index: 2}, 'cdab'], [{index: 0}, 'abcd'], [{index: 1}, 'cabd'], [{after: 'd'}, 'cdab'], [{before: 'd'}, 'cabd'], [{after: 'c'}, 'cabd']]) {
    const f = await file(), [frame, nodes] = row(f, 'abcd'), id = name => nodes['abcd'.indexOf(name)].id;
    const place = Object.fromEntries(Object.entries(where).map(([field, value]) => [field, typeof value === 'string' ? id(value) : value]));
    applied(await runOps(f.fake, [{op: 'move', targets: [id('a'), id('b')], parent: frame.id, ...place}]));
    assert.equal(letters(frame), order, JSON.stringify(where));
  }
});

test('a copy made by hand does not take the key of the original', async () => {
  const f = await file(), ops = [{op: 'create', key: 'screen', as: 's', type: 'FRAME', props: {name: 'Screen'}}, {op: 'create', key: 'screen/part', as: 'part', parent: 's', type: 'RECTANGLE'}];
  const first = applied(await runOps(f.fake, ops)), screen = await f.figma.getNodeByIdAsync(first.refs.s.id), copy = screen.clone();
  const second = applied(await runOps(f.fake, ops));
  assert.deepEqual([second.refs, codes(second)], [first.refs, ['copied-key']]);
  assert.ok(second.warnings[0].message.includes(copy.id));
  // With the original gone, the one copy that is left takes over; two of them have to be told apart.
  const other = copy.clone();
  screen.remove();
  assert.match((await rejects(f, ops, 'ambiguous-key')).failed.message, new RegExp(`${copy.id}.*${other.id}`));
  other.remove();
  assert.equal(applied(await runOps(f.fake, ops)).refs.s.id, copy.id);
  copy.clone();
  assert.equal(applied(await runOps(f.fake, ops)).refs.s.id, copy.id);
});

test('a component that moved to another page is updated there', async () => {
  const f = await file(), ops = [{op: 'create', key: 'btn', as: 'b', type: 'COMPONENT', props: {name: 'Button'}}, {op: 'create', key: 'btn/bg', parent: 'b', type: 'RECTANGLE'}];
  const first = applied(await runOps(f.fake, ops)), page = f.figma.createPage();
  await page.loadAsync();
  page.appendChild(await f.figma.getNodeByIdAsync(first.refs.b.id));
  f.fake.unloadPage(page.id);
  const second = applied(await runOps(f.fake, ops.map(op => op.as ? op : {...op, props: {opacity: 0.5}})));
  assert.deepEqual([second.refs.b.id, codes(second).includes('moved-to-other-page'), page.children.length, page.children[0].children.length, page.children[0].children[0].opacity], [first.refs.b.id, true, 1, 1, 0.5]);
});

test('a full list of keys gives way instead of rolling finished work back', async () => {
  const f = await file(), many = part => Array.from({length: 1200}, (_, at) => ({op: 'create', key: `${part}/${'long-name-'.repeat(4)}${at}`, type: 'FRAME', props: {width: 10, height: 10, x: at, y: 0}}));
  for (const part of ['a', 'b', 'c']) applied(await runOps(f.fake, many(part)));
  const index = JSON.parse(f.fake.page.getPluginData('draftmaru-key-index')), keys = Object.keys(index);
  assert.ok(keys.length >= 900 && keys.at(-1).startsWith('c/'), `${keys.length} keys`);
  const set = [{op: 'create', key: 'v1', as: 'v1', type: 'COMPONENT', props: {name: 'S=1'}}, {op: 'create', key: 'v2', as: 'v2', type: 'COMPONENT', props: {name: 'S=2'}}, {op: 'variants', key: 'set', as: 'set', targets: ['v1', 'v2']}];
  applied(await runOps(f.fake, set));
  const after = JSON.parse(f.fake.page.getPluginData('draftmaru-key-index'));
  assert.deepEqual([!!after.set, after.v1, after.v2], [true, undefined, undefined]);
});

test('an inspection gives the colour that a bound paint shows, also through an alias', async () => {
  const f = await file(), done = applied(await runOps(f.fake, [
    {op: 'collection-create', as: 'c', name: 'Tone', modes: ['Light', 'Dark']},
    {op: 'variable-create', as: 'base', collection: 'c', name: 'base', type: 'COLOR', values: {Light: {r: 1, g: 0, b: 0, a: 1}, Dark: {r: 0, g: 0, b: 1, a: 1}}},
    {op: 'variable-create', as: 'used', collection: 'c', name: 'used', type: 'COLOR', values: {Light: {$var: 'base'}, Dark: {$var: 'base'}}},
    {op: 'create', as: 'a', type: 'RECTANGLE', props: {fills: [{type: 'SOLID', color: {$var: 'used'}}]}}], {inspect: true}));
  assert.deepEqual(done.inspect.nodes[0].fills[0].color, {r: 1, g: 0, b: 0});
});

test('an instance keeps the variant that someone chose', async () => {
  const f = await file(), ops = [{op: 'create', key: 'a', as: 'a', type: 'COMPONENT', props: {name: 'S=Off'}}, {op: 'create', key: 'b', as: 'b', type: 'COMPONENT', props: {name: 'S=On'}},
    {op: 'variants', targets: ['a', 'b'], as: 'set', key: 'set'}, {op: 'create', key: 'i', as: 'i', type: 'INSTANCE', component: 'set'}];
  const instance = await f.figma.getNodeByIdAsync(applied(await runOps(f.fake, ops)).refs.i.id);
  instance.setProperties({S: 'On'});
  applied(await runOps(f.fake, ops));
  assert.equal((await instance.getMainComponentAsync()).name, 'S=On');
  applied(await runOps(f.fake, [...ops.slice(0, 3), {...ops[3], component: 'a'}]));
  assert.equal((await instance.getMainComponentAsync()).name, 'S=Off');
});

test('a plan with one mode takes back the collection that needs two', async () => {
  const f = await file(); f.fake.modeLimit = 1;
  const make = modes => [{op: 'collection-create', as: 'c', name: 'Shop', modes}, {op: 'variable-create', as: 'v', collection: 'c', name: 'ink', type: 'COLOR', values: {Light: {r: 1, g: 0, b: 0}}}];
  const failed = await runOps(f.fake, make(['Light', 'Dark']));
  assert.deepEqual([failed.status, failed.rollback.conflicts], ['rolled-back', []]);
  const later = await runOps(f.fake, [...make(['Light']), {op: 'variable-delete', variable: 'v'}, {op: 'mode-add', collection: 'c', name: 'Dark'}]);
  assert.deepEqual([later.status, (await f.figma.variables.getLocalVariableCollectionsAsync()).some(row => row.name === 'Shop')], ['rolled-back', false], JSON.stringify(later.rollback));
  const {v} = applied(await runOps(f.fake, make(['Light']))).refs;
  applied(await runOps(f.fake, [{op: 'variable-delete', variable: v.id}]));
  const gone = await runOps(f.fake, [{op: 'variable-set', variable: v.id, values: {Light: {r: 0, g: 1, b: 0}}}]);
  assert.deepEqual([gone.status, gone.failed.code], ['rejected', 'unknown-ref']);
});

test('a new picture for an SVG brings its size and leaves the layers of others', async () => {
  const f = await file(), svg = (size, count) => `<svg width="${size}" height="${size}">${'<path d=""/>'.repeat(count)}</svg>`, icon = (size, count, props) => [{op: 'create', key: 'ic', as: 'ic', type: 'SVG', svg: svg(size, count), ...(props ? {props} : {})}];
  const node = await f.figma.getNodeByIdAsync(applied(await runOps(f.fake, icon(24, 2))).refs.ic.id), old = node.children.map(child => child.id);
  node.appendChild(f.title);
  const result = applied(await runOps(f.fake, icon(48, 1)));
  assert.deepEqual([node.width, node.height, node.children.map(child => child.type), result.deleted, codes(result)], [48, 48, ['VECTOR', 'TEXT'], old, ['layers-kept']]);
  applied(await runOps(f.fake, icon(24, 3, {width: 32, height: 32})));
  assert.deepEqual([node.width, f.title.removed], [32, false]);
});

test('a new picture for an SVG is scaled like the first one', async () => {
  const svg = (size, paths) => `<svg width="${size}" height="${size}">${'<path d=""/>'.repeat(paths)}</svg>`;
  for (const props of [{width: 24, height: 24}, {width: 24}, {height: 12}, {}]) {
    const f = await file(), icon = (size, paths) => [{op: 'create', key: 'ic', as: 'ic', type: 'SVG', svg: svg(size, paths), props}];
    const node = await f.figma.getNodeByIdAsync(applied(await runOps(f.fake, icon(48, 1))).refs.ic.id), sizes = item => [item.width, item.height, ...item.children.map(child => [child.x, child.y, child.width, child.height])];
    applied(await runOps(f.fake, icon(96, 2)));
    const g = await file(), fresh = await g.figma.getNodeByIdAsync(applied(await runOps(g.fake, icon(96, 2))).refs.ic.id);
    assert.deepEqual(sizes(node), sizes(fresh), JSON.stringify(props));
  }
});

test('a text that reads as a colour is stored as the variable wants it', async () => {
  const f = await file(), red = {r: 1, g: 0, b: 0, a: 1}, values = {'*': {$text: '#FF0000', $color: red}};
  applied(await runOps(f.fake, [{op: 'collection-create', name: 'Brand', modes: ['a', 'b']}, {op: 'variable-create', collection: 'Brand', name: 'hex', type: 'STRING'}, {op: 'variable-create', collection: 'Brand', name: 'ink', type: 'COLOR'}]));
  applied(await runOps(f.fake, [{op: 'variable-set', variable: 'Brand/hex', values}, {op: 'variable-set', variable: 'Brand/ink', values}]));
  const [hex, ink] = await f.figma.variables.getLocalVariablesAsync();
  assert.deepEqual([Object.values(hex.valuesByMode), Object.values(ink.valuesByMode)], [['#FF0000', '#FF0000'], [red, red]]);
});

test('the list of deleted items is complete', async () => {
  const f = await file(), [frame, [a, b]] = row(f, 'ab');
  assert.deepEqual(applied(await runOps(f.fake, [{op: 'delete', target: frame.id}])).deleted, [frame.id, a.id, b.id]);
  const group = f.figma.group([f.box], f.page);
  assert.deepEqual(applied(await runOps(f.fake, [{op: 'move', target: f.box.id, parent: f.wall.id}])).deleted, [group.id]);
  applied(await runOps(f.fake, [{op: 'collection-create', name: 'T', modes: ['a']}, {op: 'variable-create', collection: 'T', name: 'x', type: 'FLOAT', values: {a: 1}}]));
  assert.equal(applied(await runOps(f.fake, [{op: 'collection-delete', collection: 'T'}])).deleted.length, 2);
  // A layer that went with its parent can be listed again.
  const [outer, [inner]] = row(f, 'x');
  assert.deepEqual(applied(await runOps(f.fake, [{op: 'delete', target: outer.id}, {op: 'delete', target: inner.id}])).deleted, [outer.id, inner.id]);
  // What the batch made itself was never there for the user.
  assert.deepEqual(applied(await runOps(f.fake, [{op: 'create', as: 't', type: 'FRAME'}, {op: 'delete', target: 't'}])).deleted, []);
});

test('what "ifExists": "update" changed is listed with the old values', async () => {
  const f = await file(), theme = gap => [{op: 'collection-create', name: 'T', modes: ['a'], ifExists: 'update'}, {op: 'variable-create', collection: 'T', name: 'gap', type: 'FLOAT', values: {a: gap}, ifExists: 'update'},
    {op: 'style-create', kind: 'TEXT', name: 'Body', props: {fontSize: gap}, ifExists: 'update'}];
  assert.deepEqual(codes(applied(await runOps(f.fake, theme(8)))), []);
  assert.deepEqual(codes(applied(await runOps(f.fake, theme(8)))), []);
  const {warnings: [warning]} = applied(await runOps(f.fake, theme(16)));
  assert.equal(warning.code, 'updated-existing');
  assert.match(warning.message, /^2 values .*variable "T\/gap" value \S+ was 8.*style "Body" fontSize was 8/);
});

test('new screens without a position stand beside the work that is there', async () => {
  const f = await file(), size = {width: 390, height: 800};
  f.box.x = -50;
  f.box.y = -20;
  const {refs} = applied(await runOps(f.fake, [{op: 'create', as: 'a', type: 'FRAME', props: size}, {op: 'create', as: 'b', type: 'COMPONENT', props: size}, {op: 'create', as: 'c', type: 'FRAME', props: {...size, x: 0, y: 2000}},
    {op: 'create', as: 'd', type: 'FRAME', parent: 'a'}, {op: 'create', as: 'e', type: 'FRAME', props: size}, {op: 'component-from', target: 'e', as: 'f'}]));
  const at = async name => { const node = await f.figma.getNodeByIdAsync(refs[name].id); return [node.x, node.y]; }, right = Math.max(f.title.x + f.title.width, 390) + 100;
  assert.deepEqual([await at('a'), await at('b'), await at('c'), await at('d'), await at('f')], [[right, -20], [right + 490, -20], [0, 2000], [0, 0], [right + 980, -20]]);
  // They stay there when the document runs again, also after a person has moved them.
  const keyed = [{op: 'create', key: 'k', as: 'k', type: 'FRAME'}], node = await f.figma.getNodeByIdAsync(applied(await runOps(f.fake, keyed)).refs.k.id);
  node.x = 5000;
  applied(await runOps(f.fake, keyed));
  assert.equal(node.x, 5000);
});

test('a new screen stands beside a turned layer, not on top of it', async () => {
  const f = await file(), turned = f.figma.createRectangle();
  turned.resize(100, 1400);
  turned.rotation = 90;
  const box = turned.absoluteBoundingBox, {refs} = applied(await runOps(f.fake, [{op: 'create', as: 'a', type: 'FRAME'}])), node = await f.figma.getNodeByIdAsync(refs.a.id);
  assert.equal(Math.round(box.width), 1400);
  assert.equal(Math.round(node.x), Math.round(box.x + box.width) + 100);
});

test('OpenType features, which cannot be written back, are restored by the undo of Figma', async () => {
  const f = await file();
  // Only one letter has them: a text that has them throughout keeps them while its words change.
  f.fake.record(f.title.id).cs[0].openTypeFeatures = {SS01: true};
  f.fake.clearUndo();
  const before = f.fake.serialize(), result = await runOps(f.fake, [{op: 'set', target: f.title.id, props: {characters: 'Other'}}, BROKEN(f.title.id)]);
  assert.deepEqual([result.status, result.rollback.strategy], ['rolled-back', 'undo']);
  assert.deepEqual(differences(f.fake.serialize(), before), []);
});

test('fonts of texts inside a layer load before it is placed, moved, copied or given other values', async () => {
  for (const [name, ops] of Object.entries({
    instance: f => [{op: 'create', type: 'INSTANCE', component: f.main.id, parent: f.wall.id}], move: f => [{op: 'move', target: f.card.id, parent: f.wall.id}], clone: f => [{op: 'clone', target: f.card.id, as: 'c', parent: f.wall.id}],
    group: f => [{op: 'group', targets: [f.card.id, f.box.id], as: 'g'}], bind: f => [{op: 'set', target: f.card.id, props: {bind: {itemSpacing: {$var: 'T/x'}}}}], mode: f => [{op: 'set', target: f.card.id, props: {modes: {T: 'b'}}}],
    value: () => [{op: 'variable-set', variable: 'T/x', values: {a: 20}}],
  })) {
    const f = await file();
    await f.figma.loadFontAsync(BOLD);
    f.card = f.figma.createFrame();
    f.main = f.figma.createComponent();
    for (const node of [f.card, f.main]) { const text = f.figma.createText(); text.characters = 'Bold'; text.fontName = BOLD; node.appendChild(text); }
    f.card.layoutMode = 'HORIZONTAL';
    applied(await runOps(f.fake, [{op: 'collection-create', name: 'T', modes: ['a', 'b']}, {op: 'variable-create', collection: 'T', name: 'x', type: 'FLOAT', values: {a: 8, b: 9}}, {op: 'set', target: f.card.children[0].id, props: {bind: {fontSize: {$var: 'T/x'}}}}]));
    f.fake.unloadFonts();
    applied(await runOps(f.fake, ops(f)));
    assert.ok(name);
  }
});

test('a text outside auto layout hugs through its resize mode', async () => {
  const f = await file();
  f.title.textAutoResize = 'NONE';
  assert.throws(() => { f.title.layoutSizingHorizontal = 'HUG'; }, /HUG can only be set/);
  const {mismatches} = applied(await runOps(f.fake, [{op: 'set', target: f.title.id, props: {layoutSizingHorizontal: 'HUG', layoutSizingVertical: 'HUG'}}]));
  assert.deepEqual([f.title.textAutoResize, mismatches], ['WIDTH_AND_HEIGHT', []]);
});

test('a layer in a grid takes a new cell and new spans in one step', async () => {
  const f = await file(), {refs} = applied(await runOps(f.fake, [{op: 'create', as: 'grid', type: 'FRAME', props: {layoutMode: 'GRID', gridRowCount: 2, gridColumnCount: 3, width: 300, height: 200}},
    {op: 'create', as: 'wide', type: 'RECTANGLE', parent: 'grid', props: {gridCell: [0, 0], gridColumnSpan: 2}}, {op: 'create', as: 'small', type: 'RECTANGLE', parent: 'grid', props: {gridCell: [0, 2]}}]));
  applied(await runOps(f.fake, [{op: 'set', target: refs.wide.id, props: {gridCell: [1, 2], gridColumnSpan: 1}}]));
  applied(await runOps(f.fake, [{op: 'set', target: refs.wide.id, props: {gridCell: [1, 0], gridColumnSpan: 3}}]));
  const wide = await f.figma.getNodeByIdAsync(refs.wide.id);
  assert.deepEqual([wide.gridRowAnchorIndex, wide.gridColumnAnchorIndex, wide.gridColumnSpan], [1, 0, 3]);
  assert.throws(() => wide.setGridChildPosition(1, 1), /out of bounds/);
  const broken = await runOps(f.fake, [{op: 'set', target: refs.wide.id, props: {gridCell: [0, 0], gridColumnSpan: 2}}, BROKEN(f.title.id)]);
  assert.deepEqual([broken.status, wide.gridRowAnchorIndex, wide.gridColumnSpan], ['rolled-back', 1, 3]);
});

test('a grid that places its children itself refuses cells and a row count before the first write', async () => {
  const f = await file(), grid = f.figma.createFrame(), child = f.figma.createRectangle();
  grid.layoutMode = 'GRID';
  grid.appendChild(child);
  Object.assign(grid, {gridAutoTracks: 'ROWS', gridItemsPositioning: 'ROW_AUTO_FLOW'});
  await rejects(f, [{op: 'set', target: grid.id, props: {gridRowCount: 4}}], 'automatic-grid');
  await rejects(f, [{op: 'set', target: child.id, props: {gridCell: [1, 1]}}], 'automatic-grid');
  applied(await runOps(f.fake, [{op: 'set', target: grid.id, props: {gridAutoTracks: 'NONE', gridItemsPositioning: 'MANUAL', gridRowCount: 4}}, {op: 'set', target: child.id, props: {gridCell: [1, 1]}}]));
});

test('a layer that Figma makes again inside a slot is still the layer of the batch', async () => {
  const f = await file();
  f.fake.renewInSlots = true;
  const made = applied(await runOps(f.fake, [{op: 'create', as: 'card', type: 'COMPONENT'}, {op: 'slot-create', target: 'card', as: 'slot'}, {op: 'create', as: 'use', type: 'INSTANCE', component: 'card'}]));
  const instance = await f.figma.getNodeByIdAsync(made.refs.use.id), [slot] = instance.children;
  const result = applied(await runOps(f.fake, [{op: 'create', as: 'row', key: 'row', type: 'FRAME', parent: slot.id, props: {opacity: 0.5}}, {op: 'create', as: 'inner', type: 'RECTANGLE', parent: 'row'}, {op: 'set', target: 'row', props: {name: 'Row'}}]));
  assert.deepEqual([slot.children.map(child => [child.id, child.name, child.opacity, child.children.length])], [[[result.refs.row.id, 'Row', 0.5, 1]]]);
  const broken = await runOps(f.fake, [{op: 'create', type: 'FRAME', parent: slot.id}, BROKEN(f.title.id)]);
  assert.deepEqual([broken.status, slot.children.length], ['rolled-back', 1], JSON.stringify(broken));
});

test('a raw value that takes the place of a style or a variable is reported', async () => {
  const f = await file();
  applied(await runOps(f.fake, [{op: 'collection-create', name: 'T', modes: ['a']}, {op: 'variable-create', collection: 'T', name: 'c', type: 'COLOR', values: {a: {r: 0, g: 0, b: 1, a: 1}}}, {op: 'variable-create', collection: 'T', name: 'o', type: 'FLOAT', values: {a: 50}},
    {op: 'style-create', kind: 'TEXT', name: 'Body', props: {fontSize: 16}}]));
  const tie = [{op: 'set', target: f.title.id, props: {textStyle: {$style: 'Body'}}}, {op: 'set', target: f.box.id, props: {fills: [{type: 'SOLID', color: {$var: 'T/c'}}], bind: {opacity: {$var: 'T/o'}}}}];
  assert.deepEqual(codes(applied(await runOps(f.fake, tie))), []);
  assert.deepEqual(codes(applied(await runOps(f.fake, tie))), []);
  const loose = applied(await runOps(f.fake, [{op: 'set', target: f.title.id, props: {textDecoration: 'UNDERLINE'}}, {op: 'set', target: f.box.id, props: {fills: [RED], opacity: 1}}]));
  assert.deepEqual(loose.warnings.map(item => [item.code, item.target, /"([^"]+)"/.exec(item.message)[1]]).sort(), [['binding-removed', f.box.id, 'T/c'], ['binding-removed', f.box.id, 'T/o'], ['style-detached', f.title.id, 'Body']].map(item => [item[0], item[1], item[2].replace('T/', '')]).sort());
  applied(await runOps(f.fake, tie));
  assert.deepEqual(codes(applied(await runOps(f.fake, [{op: 'set', target: f.title.id, props: {textStyle: null}}, {op: 'set', target: f.box.id, props: {bind: {opacity: null}}}]))), []);
});

test('a bound height on a component that hugs an empty width', async () => {
  const f = await file(), result = applied(await runOps(f.fake, [{op: 'collection-create', name: 'S', modes: ['a']}, {op: 'variable-create', collection: 'S', name: 'h', type: 'FLOAT', values: {a: 40}},
    {op: 'create', as: 'a', type: 'COMPONENT', props: {layoutMode: 'HORIZONTAL', layoutSizingHorizontal: 'HUG', layoutSizingVertical: 'FIXED', bind: {height: {$var: 'S/h'}}}}, {op: 'create', type: 'TEXT', parent: 'a', props: {characters: 'Hi'}}]));
  const node = await f.figma.getNodeByIdAsync(result.refs.a.id);
  assert.deepEqual([node.height, node.layoutSizingHorizontal, node.width > 5, result.mismatches], [40, 'HUG', true, []]);
});

test('names, bindings and nesting that Figma refuses are refused before the first write', async () => {
  const f = await file(), set = [{op: 'create', as: 'a', type: 'COMPONENT', props: {name: 'State=On'}}, {op: 'create', as: 'b', type: 'COMPONENT', props: {name: 'State=Off'}}, {op: 'variants', targets: ['a', 'b'], as: 's'}];
  await rejects(f, [...set, {op: 'prop-add', target: 's', name: 'State', type: 'BOOLEAN'}], 'already-exists');
  const {refs} = applied(await runOps(f.fake, set));
  await rejects(f, [{op: 'prop-add', target: refs.s.id, name: 'State', type: 'BOOLEAN'}], 'already-exists');
  applied(await runOps(f.fake, [{op: 'collection-create', name: 'S', modes: ['a']}, {op: 'variable-create', collection: 'S', name: 'n', type: 'FLOAT', values: {a: 4}}]));
  const circle = f.figma.createEllipse();
  await rejects(f, [{op: 'set', target: circle.id, props: {bind: {topLeftRadius: {$var: 'S/n'}}}}], 'invalid-value');
  // Without the check the model of parents becomes a ring, and every walk up it never ends.
  const ring = [{op: 'create', as: 'x', type: 'FRAME'}, {op: 'create', as: 'y', type: 'FRAME', parent: 'x'}, {op: 'create', as: 'r', type: 'RECTANGLE'}, {op: 'group', targets: ['y', 'x'], as: 'g'}, {op: 'move', target: 'r', parent: 'y'}];
  await rejects(f, ring, 'cannot-nest');
});

test('a column can wrap', async () => {
  const f = await file(), {refs} = applied(await runOps(f.fake, [{op: 'create', as: 'c', type: 'FRAME', props: {layoutMode: 'VERTICAL', layoutWrap: 'WRAP', layoutSizingVertical: 'FIXED', height: 100, counterAxisSpacing: 4}}]));
  assert.equal((await f.figma.getNodeByIdAsync(refs.c.id)).layoutWrap, 'WRAP');
});

test('an outline cuts a long text between characters', async () => {
  const f = await file();
  f.title.characters = 'x'.repeat(56) + '\u{1F600}'.repeat(8);
  const {inspect: {outline}} = await look(f.fake, {inspect: {targets: [f.title.id], outline: true}});
  assert.equal(outline[0].text, 'x'.repeat(56) + '\u{1F600}...');
  assert.ok(outline[0].text.isWellFormed());
});

test('without a request of its own a batch shows the screens that it touched, each once', async () => {
  const f = await file(), [screen, [a, b]] = row(f, 'ab'), section = f.figma.createSection(), [other, [c]] = row(f, 'c');
  section.appendChild(other);
  const targets = [a.id, b.id, c.id], result = applied(await runOps(f.fake, [{op: 'set', targets, props: {opacity: 0.5}}], {render: [{target: a.id, screens: targets}]}));
  assert.deepEqual(result.renders.map(item => item.id), [screen.id, other.id]);
  const asked = applied(await runOps(f.fake, [{op: 'set', target: a.id, props: {opacity: 0.6}}], {render: [{target: a.id}]}));
  assert.deepEqual(asked.renders.map(item => item.id), [a.id]);
  f.page.selection = [a, c];
  assert.deepEqual(applied(await runOps(f.fake, [{op: 'set', target: 'selection', props: {opacity: 0.7}}], {render: [{target: 'selection', screens: ['selection']}]})).renders.map(item => item.id), [screen.id, other.id]);
});

test('a layer inside an instance is addressed by its name, in the batch and by id', async () => {
  const f = await file(), result = applied(await runOps(f.fake, [{op: 'create', as: 'icon', type: 'COMPONENT', props: {name: 'Icon'}}, {op: 'create', type: 'RECTANGLE', parent: 'icon', props: {name: 'Shape'}},
    {op: 'create', as: 'chip', type: 'COMPONENT', props: {name: 'Chip'}}, {op: 'create', type: 'INSTANCE', component: 'icon', parent: 'chip', props: {name: 'Lead'}}, {op: 'create', type: 'INSTANCE', component: 'icon', parent: 'chip', props: {name: 'Tail'}},
    {op: 'create', as: 'use', type: 'INSTANCE', component: 'chip'}, {op: 'set', target: 'use/Lead/Shape', props: {fills: [RED]}}]));
  const use = await f.figma.getNodeByIdAsync(result.refs.use.id), color = at => use.children[at].children[0].fills[0].color.r;
  assert.deepEqual([color(0), color(1) < 1], [1, true]);
  applied(await runOps(f.fake, [{op: 'set', target: `${use.id}/Tail/Shape`, props: {fills: [RED]}}]));
  assert.equal(color(1), 1);
  assert.match((await rejects(f, [{op: 'set', target: `${use.id}/Shape`, props: {opacity: 0.5}}], 'ambiguous-ref')).failed.message, /Lead\/Shape.*Tail\/Shape/);
  assert.match((await rejects(f, [{op: 'set', target: `${use.id}/Nothing`, props: {opacity: 0.5}}], 'unknown-ref')).failed.message, /Lead/);
});

test('a component set with conflicting variants hides only its own properties, and is named', async () => {
  const f = await file(), {figma, page} = f, button = figma.createComponent(), twins = [0, 1].map(() => figma.createComponent()), screen = figma.createFrame();
  for (const twin of twins) twin.name = 'State=On';
  const set = figma.combineAsVariants(twins, page), use = twins[0].createInstance();
  button.name = 'Button'; button.addComponentProperty('Label', 'TEXT', 'Go');
  set.name = 'Toggle'; use.name = 'Wifi'; screen.appendChild(use);
  f.fake.conflicts = set.id;
  const warned = (result, ...nodes) => {
    const rows = result.warnings.filter(({code}) => code === 'component-set-error');
    assert.equal(rows.length, 1);
    for (const node of nodes) assert.ok(rows[0].message.includes(`${node.id} "${node.name}"`), rows[0].message);
  };
  const list = await look(f.fake, {list: ['components', 'all-components']}), whole = await look(f.fake, {inspect: {targets: ['page']}});
  assert.deepEqual([list.status, whole.status], ['looked', 'looked']);
  for (const rows of Object.values(list.lists)) assert.deepEqual(rows.map(row => [row.name, 'props' in row]).sort(), [['Button', true], ['Toggle', false]]);
  warned(list, set); warned(whole, set, use);
  assert.equal(whole.inspect.nodes.length, page.findAll(() => true).length + 1);
  const done = applied(await runOps(f.fake, [{op: 'set', target: screen.id, props: {opacity: 0.5}}], {inspect: {targets: [screen.id]}}));
  assert.deepEqual(done.inspect.nodes.map(row => row.component), [undefined, {main: twins[0].id, mainName: 'State=On', setName: 'Toggle'}]);
  warned(done, use);
});

test('what a web import could not bring over can be listed with its ID and reason', async () => {
  const f = await file(), screen = f.figma.createFrame(), gap = f.figma.createFrame();
  screen.appendChild(gap);
  gap.resize(40, 20);
  gap.setPluginData('draftmaru-web-gap', JSON.stringify({element_id: 'el-7', label: 'embedded page (iframe)'}));
  const {lists} = await look(f.fake, {list: ['not-imported']});
  assert.deepEqual(lists['not-imported'].map(({id, element_id, reason, w, h}) => ({id, element_id, reason, w, h})), [{id: gap.id, element_id: 'el-7', reason: 'embedded page (iframe)', w: 40, h: 20}]);
  assert.equal(lists['not-imported'][0].screen.id, screen.id);
});

test('components of every page can be listed, and a keyed clone is made once', async () => {
  const f = await file(), page = f.figma.createPage(), component = f.figma.createComponent();
  await page.loadAsync();
  page.name = 'Library';
  page.appendChild(component);
  f.fake.unloadPage(page.id);
  const {lists} = await look(f.fake, {list: ['components', 'all-components']});
  assert.deepEqual([lists.components, lists['all-components'].map(item => [item.id, item.page])], [[], [[component.id, 'Library']]]);
  const ops = [{op: 'clone', target: f.box.id, as: 'copy', key: 'copy', props: {opacity: 0.5}}], first = applied(await runOps(f.fake, ops)), count = f.page.children.length;
  const second = applied(await runOps(f.fake, ops));
  assert.deepEqual([second.refs, second.reused, f.page.children.length], [first.refs, ['copy'], count]);
});

test('a list that is cut at its limit says so, and a full one does not', async () => {
  const f = await file(), other = f.figma.createPage(), names = ['components', 'all-components', 'not-imported'];
  await other.loadAsync();
  const add = page => { const node = f.figma.createComponent(); page.appendChild(node); node.setPluginData('draftmaru-web-gap', JSON.stringify({element_id: 'el', label: 'iframe'})); };
  const cut = async () => {
    const {lists, warnings} = await look(f.fake, {list: names});
    for (const name of names) assert.equal(lists[name].length, LIMITS.maxInspectNodes);
    return warnings.map(({code, message}) => [code, ...message.match(/\d+/g).map(Number), names.find(name => message.includes(`"${name}"`))]);
  };
  for (let at = 0; at < LIMITS.maxInspectNodes; at += 1) add(f.page);
  assert.deepEqual(await cut(), []);
  add(other);
  assert.deepEqual(await cut(), [['list-truncated', LIMITS.maxInspectNodes, LIMITS.maxInspectNodes + 1, 'all-components']]);
  add(f.page);
  assert.deepEqual(await cut(), names.map((name, at) => ['list-truncated', LIMITS.maxInspectNodes, LIMITS.maxInspectNodes + [1, 2, 1][at], name]));
});

test('the examples can run twice without a second copy of anything', async () => {
  for (const name of ['prototype-flow', 'settings-screen']) {
    const {ops, ...rest} = JSON.parse(execFileSync('python3', ['-B', 'tools/design_ops.py', 'compile', `examples/design-ops/${name}.json`], {cwd: ROOT, encoding: 'utf8'}));
    const f = await file();
    applied(await runOps(f.fake, ops, rest));
    const count = f.page.findAll(() => true).length;
    applied(await runOps(f.fake, ops, rest));
    assert.equal(f.page.findAll(() => true).length, count, name);
  }
});
