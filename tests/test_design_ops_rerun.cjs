/* Batches that meet an existing file: the same design system twice, components made earlier, edits by someone else, other pages and the selection. */
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {createFakeFigma, differences, runOps, runtime, look} = require('./helpers/fake_design_figma.cjs');

const ROOT = path.resolve(__dirname, '..'), RED = {type: 'SOLID', color: {r: 1, g: 0, b: 0}}, INTER = {family: 'Inter', style: 'Regular'};
const python = code => JSON.parse(execFileSync('python3', ['-B', '-c', `import sys, json; sys.path.insert(0, "tools"); import design_craft as d, design_ops_compile as c; print(json.dumps(${code}))`], {cwd: ROOT, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
const themeOps = (brand, prefix) => python(`c.compile_document(d.to_ops(d.theme(${JSON.stringify(brand)}, prefix=${JSON.stringify(prefix || '')}))).payload["ops"]`);
const BROKEN = target => ({op: 'text-edit', target, edits: [{replace: 'never in the text', with: ''}]});
const applied = result => { assert.equal(result.status, 'applied', JSON.stringify([result.failed, result.rollback])); return result; };
const names = async figma => [...await figma.variables.getLocalVariablesAsync(), ...await figma.variables.getLocalVariableCollectionsAsync(), ...await figma.getLocalTextStylesAsync(), ...await figma.getLocalEffectStylesAsync(), ...await figma.getLocalGridStylesAsync()].map(item => item.id);

async function file() {
  const fake = createFakeFigma(), {figma, page} = fake;
  await figma.loadFontAsync(INTER);
  const box = figma.createRectangle(), title = figma.createText(), wall = figma.createFrame();
  title.characters = 'Buy now, buy later';
  title.x = 200;
  fake.clearUndo();
  return {fake, figma, page, box, title, wall};
}
/* Makes the change just before the n-th write from now on that has this name. */
const during = (fake, where, edit, skip = 0) => { let left = skip; fake.beforeWrite = name => { if (name !== where || left-- > 0) return false; edit(); return true; }; };

test('a theme that runs twice changes nothing the second time, and a new brand colour updates it', async () => {
  const f = await file(), ops = themeOps('#2563eb', 'Acme');
  const first = applied(await runOps(f.fake, ops)), made = f.fake.serialize(), ids = await names(f.figma);
  assert.deepEqual([first.reused, first.mismatches], [[], []]);
  const count = f.fake.calls.writes, second = applied(await runOps(f.fake, ops));
  assert.deepEqual(differences(f.fake.serialize(), made), []);
  // The receipt that opens the batch and the one that closes it.
  assert.equal(f.fake.calls.writes - count, 2);
  assert.deepEqual([second.reused.length, second.refs], [ops.length, first.refs]);
  const other = themeOps('#b91c1c', 'Acme');
  assert.equal((await runOps(f.fake, [...other, BROKEN(f.title.id)])).status, 'rolled-back');
  assert.deepEqual(differences(f.fake.serialize(), made), []);
  applied(await runOps(f.fake, other));
  assert.deepEqual(await names(f.figma), ids);
  const fresh = await file();
  applied(await runOps(fresh.fake, other));
  // A bound colour shows whatever its variable resolves to; the fake keeps the value of the time it was bound.
  const bare = doc => JSON.parse(JSON.stringify(doc, (key, value) => value && value.boundVariables && value.boundVariables.color ? {...value, color: null} : value));
  assert.deepEqual(differences(bare(f.fake.serialize()), bare(fresh.fake.serialize())), []);
});

test('"ifExists" stops, keeps or updates an item of the same name and kind', async () => {
  const f = await file(), text = {op: 'style-create', kind: 'TEXT', name: 'Body', as: 'body', props: {fontSize: 16}}, base = [
    {op: 'collection-create', name: 'Theme', as: 'theme', modes: ['Light']}, {op: 'variable-create', collection: 'theme', name: 'gap', type: 'FLOAT', as: 'gap', values: {Light: 8}}, text,
    {op: 'collection-extend', collection: 'theme', name: 'Brand B', as: 'b'}];
  applied(await runOps(f.fake, base));
  const before = f.fake.serialize();
  for (const op of [base[0], {...base[1], collection: 'Theme'}, text, {...base[3], collection: 'Theme'}, {op: 'mode-add', collection: 'Theme', name: 'Light'}]) {
    const refused = await runOps(f.fake, [{op: 'set', target: f.box.id, props: {opacity: 0.5}}, op]);
    assert.deepEqual([refused.failed.code, refused.failed.op], ['already-exists', op.op], JSON.stringify(refused.failed));
    assert.deepEqual(f.fake.serialize(), before);
  }
  const kept = applied(await runOps(f.fake, [{...text, props: {fontSize: 40}, ifExists: 'reuse'}, {op: 'mode-add', collection: 'Theme', name: 'Light', ifExists: 'reuse'}, {op: 'set', target: f.title.id, props: {textStyle: {$style: 'body'}}}]));
  assert.deepEqual([kept.reused, f.title.fontSize], [['body', 'Light'], 16]);
  // The same name with another kind is another item, and another type cannot become the wanted one.
  applied(await runOps(f.fake, [{op: 'style-create', kind: 'PAINT', name: 'Body', props: {paints: [RED]}}]));
  assert.equal((await runOps(f.fake, [{...base[1], collection: 'Theme', type: 'COLOR', values: {Light: '#fff'}, ifExists: 'update'}])).failed.code, 'already-exists');
  const grown = applied(await runOps(f.fake, [{...base[0], modes: ['Light', 'Dark'], ifExists: 'update'}, {...base[1], values: {Light: 8, Dark: 4}, ifExists: 'update'}, {...text, props: {fontSize: 18, lineHeight: {unit: 'PIXELS', value: 28}}, ifExists: 'update'}]));
  assert.deepEqual(grown.reused, ['theme', 'gap', 'body']);
  const [theme] = await f.figma.variables.getLocalVariableCollectionsAsync(), [gap] = await f.figma.variables.getLocalVariablesAsync();
  assert.deepEqual([theme.modes.map(mode => mode.name), Object.values(gap.valuesByMode), f.title.fontSize], [['Light', 'Dark'], [8, 4], 18]);
  // A bound value stays bound, and a value that someone changed comes back.
  const bound = {...text, props: {fontSize: 18, bind: {fontSize: {$var: 'Theme/gap'}}}, ifExists: 'update'}, [style] = await f.figma.getLocalTextStylesAsync();
  applied(await runOps(f.fake, [bound]));
  const count = f.fake.calls.writes;
  applied(await runOps(f.fake, [bound]));
  assert.deepEqual([f.fake.calls.writes - count, style.boundVariables.fontSize.id], [2, gap.id]);
  applied(await runOps(f.fake, [text].map(op => ({...op, ifExists: 'update'}))));
  assert.deepEqual([style.fontSize, style.boundVariables.fontSize], [16, undefined]);
  const [paint] = await f.figma.getLocalPaintStylesAsync();
  paint.paints = [{...RED, opacity: 0.5}];
  applied(await runOps(f.fake, [{op: 'style-create', kind: 'PAINT', name: 'Body', props: {paints: [RED]}, ifExists: 'update'}]));
  assert.equal(paint.paints[0].opacity, 1);
  // A name that the batch frees first can be taken again.
  applied(await runOps(f.fake, [{op: 'style-set', style: {$style: paint.id}, props: {name: 'Old'}}, {op: 'style-create', kind: 'PAINT', name: 'Body'}]));
});

const KIT = () => [
  {op: 'create', key: 'btn/off', as: 'offFrame', type: 'FRAME', props: {name: 'State=Off', layoutMode: 'HORIZONTAL', paddingLeft: 12, x: 40, y: 900}},
  {op: 'create', key: 'btn/off/label', as: 'offLabel', type: 'TEXT', parent: 'offFrame', props: {characters: 'Go'}},
  {op: 'component-from', target: 'offFrame', as: 'off', key: 'btn/off/component'},
  {op: 'create', key: 'btn/on', as: 'on', type: 'COMPONENT', parent: 'page', props: {name: 'State=On', width: 80, height: 32}},
  {op: 'create', key: 'btn/on/label', as: 'onLabel', type: 'TEXT', parent: 'on', props: {characters: 'Go'}},
  {op: 'variants', targets: ['off', 'on'], as: 'set', key: 'btn', props: {name: 'Button'}, grid: {columns: 2, gap: 16, padding: 16}},
  {op: 'prop-add', target: 'set', name: 'Label', type: 'TEXT', default: 'Go', as: 'label', ifExists: 'update', apply: [{target: 'offLabel', field: 'characters'}, {target: 'onLabel', field: 'characters'}]},
  {op: 'create', key: 'card', as: 'card', type: 'COMPONENT', props: {name: 'Card', x: 600}},
  {op: 'slot-create', target: 'card', as: 'body', key: 'card/body', props: {name: 'Body'}},
  {op: 'create', key: 'card/use', as: 'use', type: 'INSTANCE', component: 'card', props: {x: 900}},
];

test('a component set, its properties, a slot and their keys are made once', async () => {
  const f = await file(), first = applied(await runOps(f.fake, KIT())), made = f.fake.serialize();
  assert.deepEqual([first.reused, first.refs.set.type, first.refs.off.type], [[], 'COMPONENT_SET', 'COMPONENT']);
  for (let round = 0; round < 2; round += 1) {
    const again = applied(await runOps(f.fake, KIT()));
    assert.deepEqual(differences(f.fake.serialize(), made), [], `round ${round}`);
    assert.deepEqual([again.reused.length, again.mismatches, again.refs.set, again.refs.body], [KIT().length, [], first.refs.set, first.refs.body]);
  }
  // A third variant joins the set, and a failure takes everything back.
  const more = KIT();
  more.splice(5, 1, {op: 'create', key: 'btn/busy', as: 'busy', type: 'COMPONENT', props: {name: 'State=Busy', width: 80, height: 32}}, {...KIT()[5], targets: ['off', 'on', 'busy']});
  more.find(op => op.op === 'prop-add').default = 'Save';
  assert.equal((await runOps(f.fake, [...more, BROKEN(f.title.id)])).status, 'rolled-back');
  assert.deepEqual(differences(f.fake.serialize(), made), []);
  const grown = applied(await runOps(f.fake, more)), set = await f.figma.getNodeByIdAsync(first.refs.set.id);
  assert.deepEqual([set.children.map(node => node.name), grown.refs.set], [['State=Off', 'State=On', 'State=Busy'], first.refs.set]);
  assert.deepEqual(Object.values(set.componentPropertyDefinitions).filter(row => row.type === 'TEXT').map(row => row.defaultValue), ['Save']);
  assert.equal(new Set(set.children.map(node => `${node.x},${node.y}`)).size, 3);
});

test('a slot property takes the new description and settings of the document', async () => {
  const f = await file(), slot = options => [{op: 'create', key: 'card', as: 'card', type: 'COMPONENT', props: {name: 'Card'}}, {op: 'prop-add', target: 'card', name: 'Body', type: 'SLOT', options, ifExists: 'update'}];
  const {refs} = applied(await runOps(f.fake, slot({description: 'Old', slotSettings: {maxChildren: 2}}))), card = await f.figma.getNodeByIdAsync(refs.card.id);
  const now = () => Object.values(card.componentPropertyDefinitions).map(row => [row.description, row.slotSettings.maxChildren]), next = slot({description: 'New', slotSettings: {maxChildren: 5}});
  assert.equal((await runOps(f.fake, [...next, BROKEN(f.title.id)])).status, 'rolled-back');
  assert.deepEqual(now(), [['Old', 2]]);
  applied(await runOps(f.fake, next));
  assert.deepEqual(now(), [['New', 5]]);
});

test('a frame of the file that became a component under a key is found again by its old id', async () => {
  const f = await file(), ops = [{op: 'component-from', target: f.wall.id, as: 'c', key: 'wall'}, {op: 'set', target: 'c', props: {name: 'Wall'}}];
  const first = applied(await runOps(f.fake, ops)), made = f.fake.serialize(), again = applied(await runOps(f.fake, ops));
  assert.deepEqual([again.refs.c, again.reused], [first.refs.c, ['c']]);
  assert.deepEqual(differences(f.fake.serialize(), made), []);
  const other = f.figma.createFrame();
  assert.equal((await runOps(f.fake, [{...ops[0], target: other.id}])).failed.code, 'key-in-use');
});

test('a value that someone else changes while the batch runs is kept and reported', async () => {
  const edits = {
    opacity: [{op: 'set', target: 'box', props: {opacity: 0.5, name: 'Batch'}}, f => { f.box.opacity = 0.8; }, f => f.box.opacity, 0.8],
    fills: [{op: 'set', target: 'box', props: {fills: [RED]}}, f => { f.box.fills = []; }, f => f.box.fills.length, 0],
    relativeTransform: [{op: 'set', target: 'box', props: {x: 50}}, f => { f.box.x = 70; }, f => f.box.x, 70],
    text: [{op: 'set', target: 'title', props: {characters: 'Batch'}}, f => { f.title.characters = 'By hand'; }, f => f.title.characters, 'By hand'],
    parent: [{op: 'move', target: 'box', parent: 'page', index: 2}, f => f.wall.appendChild(f.box), f => f.box.parent.id === f.wall.id, true],
  };
  for (const [what, [op, edit, read, wanted]] of Object.entries(edits)) {
    const f = await file();
    // The next operation writes to another layer, so the change comes after the batch wrote its own value.
    during(f.fake, 'set_visible', () => edit(f));
    const result = await runOps(f.fake, [{op: 'set', target: f.wall.id, props: {opacity: 0.3}}, {...op, target: f[op.target].id}, {op: 'set', target: f.wall.id, props: {visible: false}}, BROKEN(f.title.id)]);
    assert.deepEqual([result.status, result.safe_to_retry, result.rollback.strategy], ['rollback-conflict', false, 'journal'], `${what} ${JSON.stringify(result)}`);
    assert.deepEqual(result.rollback.conflicts.map(row => [row.target, row.what]), [[f[op.target].id, what]]);
    assert.match(result.rollback.conflicts[0].message, /someone else/);
    assert.deepEqual([read(f), f.wall.opacity, f.wall.visible, f.box.name], [wanted, 1, true, 'Rectangle'], what);
  }
});

test('two modes, two shared data keys or two motion tracks of one object that a batch changes all go back', async () => {
  const track = value => ({keyframes: [{timelinePosition: 0, value: {type: 'FLOAT', value}}]});
  const pairs = {
    'mode-rename': [['Light', 'Day'], ['Dark', 'Night']].map(([mode, name]) => () => ({op: 'mode-rename', collection: 'Theme', mode, name})),
    'data-set': ['role', 'kind'].map(key => (f, value) => ({op: 'data-set', target: f.box.id, namespace: 'acme', key, value: String(value)})),
    'motion-track': ['OPACITY', 'ROTATION'].map(name => (f, value) => ({op: 'motion-track', target: f.box.id, field: name, track: track(value)})),
    'motion-track of two paints': [0, 1].map(index => (f, value) => ({op: 'motion-track', target: f.box.id, field: {type: 'INDEXED_ITEM', collection: 'fills', index}, track: {keyframes: [{timelinePosition: 0, value: {type: 'COLOR', value: {r: value, g: 0, b: 0, a: 1}}}]}})),
  };
  for (const [name, pair] of Object.entries(pairs)) {
    const f = await file(), theme = f.figma.variables.createVariableCollection('Theme');
    theme.renameMode(theme.modes[0].modeId, 'Light');
    theme.addMode('Dark');
    f.box.fills = [RED, RED];
    if (name !== 'mode-rename') applied(await runOps(f.fake, pair.map(make => make(f, 1))));
    // A track that goes back gets new ids.
    const now = () => JSON.stringify([theme.modes, f.box.getSharedPluginData('acme', 'role'), f.box.getSharedPluginData('acme', 'kind'), f.box.manualKeyframeTracks], (key, value) => key === 'id' ? undefined : value), before = now();
    const result = await runOps(f.fake, [...pair.map(make => make(f, 0.5)), BROKEN(f.title.id)]);
    assert.deepEqual([result.status, result.rollback.conflicts], ['rolled-back', []], name);
    assert.equal(now(), before, name);
  }
});

test('an edit between two operations on the same layer is kept', async () => {
  const f = await file(), edit = {op: 'text-edit', target: f.title.id, edits: [{at: 0, insert: 'X'}]};
  let edited = false;
  // The bridge reads the time limit between operations, which is where an edit by the user can arrive.
  const plan = {plan_id: 'between', payload: {ops: [edit, edit, edit, BROKEN(f.title.id)]}, get expires_at() { if (!edited && f.title.characters.startsWith('XX')) { edited = true; f.title.characters = 'By hand'; } return 1e12; }};
  const result = await runtime.runDesignOps(f.figma, f.page, plan);
  assert.ok(edited);
  assert.deepEqual([result.status, f.title.characters, ...result.rollback.conflicts.map(row => row.target)], ['rollback-conflict', 'By hand', f.title.id], JSON.stringify(result.rollback));
});

test('a frame of the batch that someone else put a layer into is not removed', async () => {
  const f = await file();
  during(f.fake, 'set_visible', () => f.page.children.at(-1).appendChild(f.box));
  const result = await runOps(f.fake, [{op: 'create', type: 'FRAME', as: 'frame'}, {op: 'create', type: 'TEXT', as: 'note'}, {op: 'move', target: 'note', parent: 'frame', index: 0}, {op: 'move', target: 'frame', parent: 'page'}, {op: 'set', target: f.wall.id, props: {visible: false}}, BROKEN(f.title.id)]);
  assert.deepEqual([result.status, result.rollback.conflicts.map(row => row.what), f.box.removed, f.box.parent.children.length], ['rollback-conflict', ['create'], false, 1], JSON.stringify(result.rollback));
});

test('Figma undo restores the file whether or not it covers plugin data, when nobody else worked in it', async () => {
  for (const undoKeepsPluginData of [false, true]) {
    const f = await file();
    f.fake.undoKeepsPluginData = undoKeepsPluginData;
    f.fake.clearUndo();
    const before = f.fake.serialize(), ops = [{op: 'set', target: f.box.id, props: {opacity: 0.5}}, {op: 'flatten', targets: [f.box.id], as: 'flat'}];
    const result = await runOps(f.fake, [...ops, BROKEN(f.title.id)]);
    assert.deepEqual([result.status, result.rollback, result.warnings.map(row => row.code)], ['rolled-back', {strategy: 'undo', conflicts: []}, ['undo-used']], `${undoKeepsPluginData}`);
    assert.deepEqual(differences(f.fake.serialize(), before), []);
    const receipts = JSON.parse(f.page.getPluginData('draftmaru-design-ops-receipts'));
    assert.deepEqual(receipts.map(row => row.status), ['rolled-back']);
    // The undo that fails is still noticed.
    f.fake.breakUndo = true;
    assert.equal((await runOps(f.fake, [...ops, BROKEN(f.title.id)])).status, 'rollback-conflict');
    f.fake.breakUndo = false;
  }
});

test('a kit that runs on a second page uses the components, variables and styles of the first', async () => {
  const f = await file(), compiled = (tool, ...args) => {
    const document = execFileSync('python3', ['-B', `tools/${tool}.py`, 'build', ...args, '--brand', '#2F6B4F'], {cwd: ROOT, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'], maxBuffer: 16 * 1024 * 1024});
    const {ops, ...rest} = JSON.parse(execFileSync('python3', ['-B', 'tools/design_ops.py', 'compile', '-'], {cwd: ROOT, encoding: 'utf8', input: document, maxBuffer: 16 * 1024 * 1024}));
    return [ops, rest];
  };
  const [ops, rest] = compiled('design_kit', 'button'), first = applied(await runOps(f.fake, ops, rest)), ids = await names(f.figma), count = f.page.findAll(() => true).length;
  const second = f.figma.createPage();
  await f.figma.setCurrentPageAsync(second);
  f.fake.page = second;
  const again = applied(await runOps(f.fake, ops, rest)), parts = page => page.findAll(node => node.type === 'COMPONENT' || node.type === 'COMPONENT_SET').length, made = parts(f.page);
  // The sheet that shows the states is a picture of instances, so this page gets its own.
  assert.deepEqual([parts(second), second.children.map(node => node.id), f.page.findAll(() => true).length, await names(f.figma)], [0, [again.refs['kit.sheet/button'].id], count, ids]);
  assert.deepEqual([again.refs['kit/button'], again.warnings.map(row => [row.code, row.target])], [first.refs['kit/button'], [['used-from-other-page', first.refs['kit.library'].id]]]);
  // So does a screen, with instances of the first set in it. New components go to the library on the first page.
  const [screen, more] = compiled('design_patterns', 'settings');
  for (let round = 0; round < 2; round += 1) assert.deepEqual(applied(await runOps(f.fake, screen, more)).refs['kit/button'], first.refs['kit/button']);
  assert.deepEqual([parts(second), parts(f.page) > made, f.page.findAll(node => node.name === 'Button' && node.type === 'COMPONENT_SET').length], [0, true, 1]);
});

test('an edit before or after an operation that only the undo of Figma reverts is kept', async () => {
  for (const [name, edit, read] of [['text', f => { f.title.characters = 'By hand'; }, f => f.title.characters], ['relativeTransform', f => { f.box.x = 70; }, f => f.box.x]]) for (const when of ['before', 'after']) {
    const f = await file(), gone = f.figma.createRectangle();
    f.box.x = 10;
    f.fake.clearUndo();
    during(f.fake, when === 'before' ? 'set_opacity' : 'set_visible', () => edit(f));
    const result = await runOps(f.fake, [{op: 'set', target: f.title.id, props: {characters: 'Batch'}}, {op: 'set', target: f.box.id, props: {x: 50}}, {op: 'set', target: f.wall.id, props: {opacity: 0.3}},
      {op: 'flatten', targets: [gone.id], as: 'flat'}, {op: 'set', target: f.wall.id, props: {visible: false}}, BROKEN(f.title.id)]);
    assert.deepEqual([result.status, read(f), f.wall.opacity, f.wall.visible, f.fake.calls.triggerUndo], ['rollback-conflict', name === 'text' ? 'By hand' : 70, 1, true, 0], `${name} ${when} ${JSON.stringify(result.rollback)}`);
    assert.ok(result.rollback.conflicts.some(row => row.what === name && /someone else changed it/.test(row.message)), `${name} ${when}`);
    // What the batch wrote and nobody touched goes back.
    assert.deepEqual([f.title.characters, f.box.x].filter(value => value === 'Batch' || value === 50), [], `${name} ${when}`);
  }
});

/* The rows that say what stays after a rollback that could not use the undo of Figma. */
const stays = result => result.rollback.conflicts.map(row => row.what);

test('a failed batch takes back its own changes and leaves the work of others alone, also after a group', async () => {
  const f = await file(), before = f.fake.serialize();
  let mine;
  during(f.fake, 'set_visible', () => { f.box.opacity = 0.8; mine = f.figma.createRectangle(); });
  const result = await runOps(f.fake, [{op: 'group', targets: [f.title.id, f.wall.id], as: 'pair'}, {op: 'set', target: 'pair', props: {visible: false}}, BROKEN(f.title.id)]);
  assert.deepEqual([result.status, result.rollback, result.warnings], ['rolled-back', {strategy: 'journal', conflicts: []}, []], JSON.stringify(result));
  assert.deepEqual([f.box.opacity, mine.removed, f.fake.calls.triggerUndo], [0.8, false, 0]);
  mine.remove();
  f.box.opacity = 1;
  assert.deepEqual(differences(f.fake.serialize(), before), []);
});

test('what only the undo of Figma can take back stays, and is named, when someone else worked in the file', async () => {
  const edits = {
    'a value': f => { f.box.opacity = 0.8; }, 'a position': f => { f.box.x += 40; }, 'a size': f => { f.box.resize(33, 44); }, 'a new layer': f => { f.figma.createRectangle(); }, 'a deleted layer': f => { f.box.remove(); },
    'the order': f => { f.page.insertChild(0, f.box); f.page.insertChild(0, f.last); }, 'the parent': f => { f.wall.appendChild(f.box); }, 'a style': f => { f.figma.createPaintStyle().name = 'By hand'; },
    'a variable': f => { f.figma.variables.createVariableCollection('By hand'); }, 'another page': f => { const {currentPage} = f.figma; f.figma.setCurrentPageAsync(f.other); f.figma.setCurrentPageAsync(currentPage); },
  };
  for (const [name, edit] of Object.entries(edits)) {
    const f = await file(), gone = f.figma.createRectangle();
    f.last = f.figma.createRectangle();
    f.other = f.figma.createPage();
    gone.name = 'Old card';
    f.fake.clearUndo();
    during(f.fake, 'set_visible', () => { edit(f); });
    const result = await runOps(f.fake, [{op: 'flatten', targets: [gone.id], as: 'flat'}, {op: 'set', target: f.title.id, props: {visible: false}}, BROKEN(f.title.id)]);
    assert.deepEqual([result.status, result.safe_to_retry, result.rollback.strategy, f.fake.calls.triggerUndo, f.title.visible], ['rollback-conflict', false, 'journal', 0, true], `${name}: ${JSON.stringify(result)}`);
    assert.deepEqual(stays(result), ['undo', 'create', 'delete'], name);
    assert.match(result.rollback.conflicts[0].message, /ops\[0\] flatten of "Old card" \(\d+:\d+\)/, name);
    assert.match(result.rollback.conflicts[0].message, name === 'another page' ? /another page was open / : /it would also take back changes by someone else: /, name);
  }
});

test('without the state before the batch the undo of Figma is not used', async () => {
  const f = await file();
  f.fake.breakState = true;
  const result = await runOps(f.fake, [{op: 'flatten', targets: [f.box.id], as: 'flat'}, BROKEN(f.title.id)]);
  assert.deepEqual([result.status, f.fake.calls.triggerUndo, stays(result)], ['rollback-conflict', 0, ['undo', 'create', 'delete']], JSON.stringify(result));
  assert.match(result.rollback.conflicts[0].message, /cannot tell whether someone else worked in the file.*Failed to export node/);
  // Nothing is compared for a batch that only adds layers, which are taken back one by one.
  const g = await file();
  assert.equal((await runOps(g.fake, [{op: 'create', type: 'TEXT', as: 'new', props: {characters: 'New'}}, BROKEN('new')])).status, 'rolled-back');
  assert.equal(g.fake.calls.states, 0);
});

test('the reason is given when the undo of Figma is missing, fails or cannot be checked', async () => {
  const cases = [
    [/this Figma version has no triggerUndo/, f => { f.figma.triggerUndo = undefined; }],
    [/^no undo now$/, f => { f.figma.triggerUndo = () => { throw Error('no undo now'); }; }],
    [/could not be compared with its state before the batch \(.*Failed to export node/, f => during(f.fake, 'set_visible', () => { f.fake.breakState = true; })],
  ];
  for (const [message, prepare] of cases) {
    const f = await file();
    prepare(f);
    const result = await runOps(f.fake, [{op: 'flatten', targets: [f.box.id], as: 'flat'}, {op: 'set', target: f.title.id, props: {visible: false}}, BROKEN(f.title.id)]);
    assert.deepEqual([result.status, result.safe_to_retry, f.title.visible], ['rollback-conflict', false, true], JSON.stringify(result));
    assert.match(result.rollback.conflicts.find(row => row.what === 'undo').message, message);
  }
});

test('a style, a variable or a collection that someone else deletes meanwhile stays deleted', async () => {
  const f = await file(), {figma} = f, hide = {op: 'set', target: f.title.id, props: {visible: false}};
  const cases = {
    style: () => { const item = figma.createPaintStyle(); item.name = 'Soon gone'; return [item, {op: 'style-set', style: item.id, props: {description: 'New'}}]; },
    variable: () => { const item = figma.variables.createVariable('soon', figma.variables.createVariableCollection('Soon'), 'FLOAT'); return [item, {op: 'variable-set', variable: item.id, description: 'New'}]; },
    collection: () => { const item = figma.variables.createVariableCollection('Later'); return [item, {op: 'collection-set', collection: item.id, name: 'New'}]; },
  };
  for (const [name, make] of Object.entries(cases)) {
    const [item, op] = make(), {id} = item;
    during(f.fake, 'set_visible', () => item.remove());
    const result = await runOps(f.fake, [op, hide, BROKEN(f.title.id)]);
    assert.deepEqual([result.status, result.rollback.conflicts.map(row => row.target), f.title.visible], ['rollback-conflict', [id], true], `${name}: ${JSON.stringify(result)}`);
    assert.match(result.rollback.conflicts[0].message, /someone else deleted it while the batch ran, so it stays deleted/);
  }
});

test('an edited, a deleted and a new developer link go back to what they were', async () => {
  const f = await file(), links = async () => (await f.box.getDevResourcesAsync()).map(({url, name}) => [url, name]).sort();
  await f.box.addDevResourceAsync('https://example.com/a', 'A');
  await f.box.addDevResourceAsync('https://example.com/b', 'B');
  const before = await links(), ops = [
    {op: 'dev-resource-edit', target: f.box.id, url: 'https://example.com/a', name: 'New'}, {op: 'dev-resource-delete', target: f.box.id, url: 'https://example.com/b'}, {op: 'dev-resource-add', target: f.box.id, url: 'https://example.com/c'},
  ];
  const result = await runOps(f.fake, [...ops, BROKEN(f.title.id)]);
  assert.equal(result.status, 'rolled-back', JSON.stringify(result));
  assert.deepEqual(await links(), before);
  assert.equal((await runOps(f.fake, ops)).status, 'applied');
  assert.deepEqual((await links()).map(row => row[0]), ['https://example.com/a', 'https://example.com/c']);
});

test('an undo-only operation that fails before it changes anything leaves the last step of the user alone', async () => {
  const f = await file();
  f.fake.undoKeepsPluginData = true;
  f.fake.clearUndo();
  f.box.name = 'By hand';
  f.figma.commitUndo();
  const count = f.fake.calls.triggerUndo;
  f.figma.flatten = () => { throw Error('nothing to flatten'); };
  const result = await runOps(f.fake, [{op: 'flatten', targets: [f.box.id], as: 'flat'}]);
  assert.deepEqual([result.status, f.fake.calls.triggerUndo - count, f.box.name], ['rolled-back', 0, 'By hand']);
});

test('text ranges are read back', async () => {
  const f = await file(), range = props => ({op: 'text-range', target: f.title.id, ranges: [{match: 'buy', props}]});
  const right = applied(await runOps(f.fake, [range({fontSize: 30, fills: [RED], textDecoration: 'UNDERLINE'}), range({fontSize: 22}), {op: 'set', target: f.title.id, props: {textAlignHorizontal: 'CENTER'}}]));
  assert.deepEqual(right.mismatches, []);
  during(f.fake, 'setPluginData', () => f.title.setRangeFontSize(9, 11, 11), 1);
  const wrong = applied(await runOps(f.fake, [range({fontSize: 40, textCase: 'UPPER'})]));
  assert.deepEqual(wrong.mismatches, [{target: f.title.id, prop: 'fontSize', range: [9, 12], wanted: 40, actual: 11}]);
});

test('an annotation reads back as Markdown with escapes without a mismatch', async () => {
  const f = await file(), annotations = [{label: 'Use 8 px - not 10. (see spec)', properties: [{type: 'width'}]}, {labelMarkdown: '**Note**: keep'}];
  const result = applied(await runOps(f.fake, [{op: 'set', target: f.box.id, props: {annotations}}]));
  assert.deepEqual(result.mismatches, []);
  assert.notEqual(f.box.annotations[0].labelMarkdown, annotations[0].label);
  applied(await runOps(f.fake, [{op: 'set', target: f.box.id, props: {name: 'Seen'}, expect: {annotations}}]));
  const other = await runOps(f.fake, [{op: 'set', target: f.box.id, props: {name: 'Seen'}, expect: {annotations: [{label: 'Other'}, annotations[1]]}}]);
  assert.equal(other.failed.code, 'expect-mismatch');
});

test('text that occurs twice stays an error, and what Figma refuses is refused with the reason', async () => {
  const f = await file(), line = f.figma.createLine();
  assert.equal((await runOps(f.fake, [{op: 'text-edit', target: f.title.id, edits: [{replace: 'u', with: 'o'}]}])).failed.code, 'ambiguous-match');
  const refused = await runOps(f.fake, [{op: 'set', target: line.id, props: {height: 4}}]);
  assert.deepEqual([refused.status, refused.failed.code], ['rejected', 'wrong-receiver']);
  assert.match(refused.failed.message, /strokeWeight/);
});

test('a batch makes a page and fills it, and edits layers of another page', async () => {
  const f = await file(), ops = [{op: 'create', type: 'PAGE', as: 'cover', key: 'cover', props: {name: 'Cover'}}, {op: 'create', type: 'FRAME', as: 'hero', key: 'hero', parent: 'cover', props: {name: 'Hero', layoutMode: 'VERTICAL'}},
    {op: 'create', type: 'TEXT', key: 'hero/title', parent: 'hero', props: {characters: 'Hello'}}, {op: 'page-move', target: 'cover', index: 0}];
  const before = f.fake.serialize();
  assert.equal((await runOps(f.fake, [...ops, BROKEN(f.title.id)])).status, 'rolled-back');
  assert.deepEqual(differences(f.fake.serialize(), before), []);
  const {refs} = applied(await runOps(f.fake, ops, {inspect: true})), made = f.fake.serialize();
  assert.deepEqual((await f.figma.getNodeByIdAsync(refs.cover.id)).children.map(node => node.id), [refs.hero.id]);
  f.fake.unloadPage(refs.cover.id);
  assert.deepEqual(applied(await runOps(f.fake, ops)).reused.length, 3);
  assert.deepEqual(differences(f.fake.serialize(), made), []);
  f.fake.unloadPage(refs.cover.id);
  const there = applied(await runOps(f.fake, [{op: 'set', target: refs.hero.id, props: {opacity: 0.5}}, {op: 'select', targets: [refs.hero.id], zoom: true}]));
  assert.deepEqual(there.warnings.map(row => row.code), ['other-page', 'page-not-open']);
  f.fake.unloadPage(refs.cover.id);
  const seen = await look(f.fake, {inspect: {targets: [refs.cover.id]}});
  assert.deepEqual(seen.inspect.nodes.map(node => node.name), ['Cover', 'Hero', 'Hello']);
  f.fake.unloadPage(refs.cover.id);
  // Only the order of the pages: nothing on them is needed.
  f.fake.breakPages = true;
  assert.equal(applied(await runOps(f.fake, [{op: 'page-move', target: refs.cover.id, after: 'page'}])).status, 'applied');
  const now = f.fake.serialize(), failed = await runOps(f.fake, [{op: 'set', target: refs.hero.id, props: {opacity: 1}}]), blind = await look(f.fake, {inspect: {targets: [refs.hero.id]}});
  assert.deepEqual([failed.status, failed.failed.code, blind.status, blind.failed.code], ['rejected', 'page-not-loaded', 'rejected', 'page-not-loaded']);
  assert.deepEqual(f.fake.serialize(), now);
});

test('an outline finds layers at a small part of the size of a snapshot', async () => {
  const f = await file();
  f.wall.layoutMode = 'VERTICAL';
  f.wall.appendChild(f.title);
  f.title.characters = 'A long line of text\nthat goes on and on until nobody needs to read the rest of it';
  f.box.visible = false;
  const seen = await look(f.fake, {inspect: {targets: ['page'], outline: true}}), [page, box, wall, title] = seen.inspect.outline;
  assert.deepEqual([page.id, box, wall.depth, title.depth], [f.page.id, {id: f.box.id, type: 'RECTANGLE', name: 'Rectangle', depth: 1, w: 100, h: 100, visible: false}, 1, 2]);
  assert.ok(title.text.length <= 60 && title.text.startsWith('A long line of text that goes'));
  assert.deepEqual((await look(f.fake, {inspect: {targets: ['page'], outline: true, depth: 0}})).inspect.outline, [{id: f.page.id, type: 'PAGE', name: 'Page 1', depth: 0, children: 2}]);
  const full = await look(f.fake, {inspect: {targets: ['page']}});
  assert.ok(JSON.stringify(seen.inspect).length * 2 < JSON.stringify(full.inspect).length);
});

test('"selection" stands for the selected layers', async () => {
  const f = await file(), empty = await runOps(f.fake, [{op: 'set', target: 'selection', props: {opacity: 0.4}}]);
  assert.deepEqual([empty.failed.code, (await look(f.fake, {inspect: {targets: ['selection']}})).failed.code], ['empty-selection', 'empty-selection']);
  f.page.selection = [f.box, f.title];
  applied(await runOps(f.fake, [{op: 'set', target: 'selection', props: {opacity: 0.4}}, {op: 'move', targets: ['selection'], parent: f.wall.id}], {inspect: {targets: ['selection'], depth: 0}, render: [{target: 'selection'}]}));
  assert.deepEqual([f.box.opacity, f.title.opacity, f.wall.children.length], [0.4, 0.4, 2]);
  const seen = await look(f.fake, {inspect: {targets: ['selection'], outline: true}, render: [{target: 'selection'}]});
  assert.deepEqual([seen.inspect.outline.map(row => row.id), seen.renders.length], [[f.box.id, f.title.id], 2]);
  const several = await runOps(f.fake, [{op: 'create', type: 'FRAME', parent: 'selection'}]);
  assert.deepEqual([several.failed.code, several.failed.index], ['several-selected', 0]);
  f.page.selection = [f.wall];
  applied(await runOps(f.fake, [{op: 'create', type: 'FRAME', parent: 'selection'}]));
  assert.equal(f.wall.children.length, 3);
  assert.equal((await runOps(f.fake, [{op: 'create', type: 'FRAME', as: 'selection'}])).failed.code, 'invalid-name');
});
