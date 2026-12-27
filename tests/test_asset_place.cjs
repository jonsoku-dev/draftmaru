const assert = require('node:assert/strict');
const test = require('node:test');
const vm = require('node:vm');
const {combinedBridgeSource} = require('./helpers/load_bridge.cjs');
vm.runInThisContext(`const nativeEditReceiptSchema = 'draftmaru-native-edit-receipt-v1', NATIVE_EDIT_SHA256 = '${'a'.repeat(64)}';${combinedBridgeSource([])}`);
const {assetPlace} = require('../figma-bridge/asset_place.js');

function fixture() {
  let next = 0;
  const nodes = new Map();
  function node(type, parent, options = {}) {
    const data = new Map();
    const item = {
      type, id: '1:' + ++next, name: type, x: 0, y: 0, width: 20, height: 20,
      layoutMode: 'NONE', fills: [], fillStyleId: '', children: [], locked: false,
      findAll(predicate) { return this.children.flatMap(child => [child, ...child.findAll(() => true)]).filter(predicate); },
      findOne(predicate) { return this.findAll(predicate)[0]; },
      appendChild(child) { this.insertChild(this.children.length, child); },
      insertChild(index, child) {
        if (child.parent) child.parent.children = child.parent.children.filter(peer => peer !== child);
        this.children.splice(index, 0, child);
        child.parent = this;
      },
      resize(width, height) { Object.assign(this, {width, height}); },
      resizeWithoutConstraints(width, height) { this.resize(width, height); },
      rescale(factor) { this.resize(this.width * factor, this.height * factor); },
      remove() {
        if (this.parent) this.parent.children = this.parent.children.filter(peer => peer !== this);
        this.parent = null; this.removed = true;
      },
      getPluginData(key) { return data.get(key) || ''; },
      setPluginData(key, value) { data.set(key, value); },
      async exportAsync(settings) {
        assert.deepEqual(settings, {format: 'SVG_STRING'});
        return this.svg;
      },
      ...options,
    };
    nodes.set(item.id, item);
    parent?.appendChild(item);
    return item;
  }
  const page = node('PAGE');
  const frame = node('FRAME', page, {layoutMode: 'HORIZONTAL', width: 180, height: 80});
  const sibling = node('RECTANGLE', frame, {name: 'Original', x: 1, y: 3});
  const calls = [];
  const published = new Map();
  const figma = {
    fileKey: 'asset-file', currentPage: page,
    async getNodeByIdAsync(id) { return nodes.get(id) ?? null; },
    base64Decode(base64) { return Buffer.from(base64, 'base64'); },
    createImage(bytes) { calls.push('create-image'); return {hash: Buffer.from(bytes).toString('hex')}; },
    createRectangle() { return node('RECTANGLE', page); },
    createFrame() { return node('FRAME', page); },
    createNodeFromSvg(svg) {
      const result = node('FRAME', page, {svg});
      node('VECTOR', result);
      return result;
    },
    async importComponentByKeyAsync(key) { calls.push('import:' + key); return published.get(key); },
    async importComponentSetByKeyAsync(key) { calls.push('import-set:' + key); return published.get(key); },
  };
  function makeInstance(main, parent, values, overrides, field) {
    const instance = node('INSTANCE', parent, {
      main, componentProperties: structuredClone(values), overrides: [],
      async getMainComponentAsync() {
        if (this.main.getter === 'throw') throw Error('Native main getter unavailable');
        return this.main.getter === 'null' ? null : this.main;
      },
      async exportAsync(settings) {
        assert.deepEqual(settings, {format: 'JSON_REST_V1'});
        const main = this.main;
        const set = main.parent?.type === 'COMPONENT_SET' ? main.parent : null;
        return {
          document: {id: this.id, type: this.type, componentId: main.id},
          components: {[main.id]: {key: main.restKey ?? main.key, name: main.name, remote: main.remote,
            ...(set ? {componentSetId: set.id} : {})}},
          componentSets: set ? {[set.id]: {key: set.key}} : {},
        };
      },
      setProperties(properties) {
        for (const [name, value] of Object.entries(properties)) this.componentProperties[name].value = value;
      },
      clone() {
        return makeInstance(this.main, page, this.componentProperties, this.overrides, this.children[0].characters);
      },
      swapComponent(nextMain) {
        this.main = nextMain;
        this.componentProperties = structuredClone(nextMain.defaults);
        this.resize(nextMain.width, nextMain.height);
        if (nextMain.dropsOverride) this.overrides = [];
      },
    });
    const text = node('TEXT', instance, {name: 'Label', characters: field ?? 'Default'});
    instance.overrides = overrides.map(override => ({...override, id: text.id}));
    return instance;
  }
  function main(name, key, parent, properties = {}, extra = {}) {
    const component = node('COMPONENT', parent, {
      name, key, defaults: properties, remote: !parent,
      async getPublishStatusAsync() { return 'CURRENT'; },
      componentPropertyDefinitions: Object.fromEntries(Object.entries(properties).map(([name, property]) => [name, {defaultValue: property.value}])),
      createInstance() { return makeInstance(this, page, properties, []); },
      ...extra,
    });
    if (!parent) published.set(key, component);
    return component;
  }
  const plan = (mode, items) => ({file_key: figma.fileKey, page_id: page.id, asset_exchange: {mode, items}});
  const run = (mode, items, operation = 'read') => assetPlace(figma, plan(mode, items), operation);
  async function before(parent = frame, target) {
    const [row] = await run('place', [{id: 'read', parent_id: parent.id, ...(target ? {target_id: target.id} : {})}]);
    assert.equal(row.status, 'ok', row.error);
    return row.before;
  }
  return {figma, frame, page, sibling, nodes, calls, node, published, main, makeInstance, before, run, plan};
}

const position = {x: 13, y: 7, width: 40, height: 40};
const raster = {kind: 'png', sha256: 'a'.repeat(64), bytes_base64: 'AQID'};
const svg = value => ({kind: 'svg', sha256: 'b'.repeat(64), bytes_base64: Buffer.from(value).toString('base64')});

test('signed batch inserts at explicit positions, preserves siblings and rejects external drift', async () => {
  const {frame, sibling, before, calls, run, nodes} = fixture();
  const initial = await before();
  const first = {id: 'first', parent_id: frame.id, before: initial, position, source: raster};
  const second = {...first, id: 'second', position: {...position, x: 90}, crop: [[0.7, 0, 0.2], [0, 1, 0]]};
  const rows = await run('place', [first, second], 'apply');
  assert.deepEqual(rows.map(row => [row.id, row.status]), [['first', 'ok'], ['second', 'ok']], JSON.stringify(rows));
  assert.deepEqual(frame.children.map(child => child.name), ['Original', 'first', 'second']);
  assert.equal(nodes.get(rows[1].node_id).layoutPositioning, 'ABSOLUTE');
  assert.deepEqual(rows[1].observed.fills[0].imageTransform, second.crop);
  assert.equal(rows[0].observed.x, position.x);
  const latest = await before();
  sibling.x++;
  const [failure] = await run('place', [{...first, before: latest}], 'apply');
  assert.equal(failure.stage, 'preflight');
  assert.equal(calls.length, 2);
  assert.equal(sibling.x, 2);
});

test('raster replacement preserves the layer, image paint settings and sibling order', async () => {
  const {frame, sibling, before, run} = fixture();
  const crop = [[0.5, 0, 0.3], [0, 0.5, 0.2]];
  sibling.fills = [{type: 'IMAGE', imageHash: 'original', scaleMode: 'CROP', imageTransform: crop, opacity: 0.6}];
  const original = await before(frame, sibling);
  const [row] = await run('place', [{
    id: 'replace', parent_id: frame.id, target_id: sibling.id, before: original, source: raster,
  }], 'apply');
  assert.equal(row.status, 'ok', row.error);
  assert.equal(row.node_id, sibling.id);
  assert.equal(frame.children[0], sibling);
  assert.deepEqual(sibling.fills, [{...original.target.fills[0], imageHash: '010203'}]);
});

test('an editable SVG can be replaced only inside its pinned owned frame', async () => {
  const {frame, before, run, nodes, sibling} = fixture();
  const first = {id: 'svg', parent_id: frame.id, before: await before(), position, source: svg('first')};
  const [placed] = await run('place', [first], 'apply');
  assert.equal(placed.status, 'ok', placed.error);
  const wrapper = nodes.get(placed.node_id);
  const old = wrapper.children[0];
  assert.equal(old.children[0].type, 'VECTOR');
  const replacement = {id: 'update', parent_id: frame.id, target_id: wrapper.id,
    before: await before(frame, wrapper), source: svg('second')};
  old.svg = 'edited';
  assert.equal((await run('place', [replacement], 'apply'))[0].stage, 'preflight');
  assert.equal(wrapper.children[0], old);
  old.svg = 'first';
  const [updated] = await run('place', [replacement], 'apply');
  assert.equal(updated.status, 'ok', updated.error);
  assert.equal(updated.node_id, placed.node_id);
  assert.equal(wrapper.children[0].svg, 'second');
  assert.equal(old.removed, true);
  assert.equal(frame.children[0], sibling);
});

test('find is read-only and uses a signed published set lookup when explicitly applied', async () => {
  const {frame, page, node, main, calls, published, run, figma, plan} = fixture();
  const button = main('Local Button', 'local', frame);
  const set = node('COMPONENT_SET', null, {key: 'controls', name: 'Controls', remote: true});
  main('Kind=Primary', 'primary', set, {}, {variantProperties: {Kind: 'Primary'}});
  published.set('controls', set);
  const requests = [{id: 'local', name: 'button'}, {id: 'link', file_key: figma.fileKey, node_id: button.id},
    {id: 'key', kind: 'component_set', key: set.key, library: 'Design Kit'}];
  const read = await run('find', requests);
  assert.equal(read[0].sources[0].key, 'local');
  assert.equal(read[1].sources[0].url, 'https://www.figma.com/design/asset-file?node-id=' + button.id.replace(':', '-'));
  assert.equal(read[2].status, 'error');
  assert.match(read[2].error, /Explicitly apply/);
  assert.deepEqual(calls, []);
  const [applied, missing] = await run('find', [requests[2], {id: 'missing', kind: 'component', key: 'missing'}], 'apply');
  assert.equal(applied.sources[0].variants[0].key, 'primary');
  assert.equal(applied.sources[0].requested_library, 'Design Kit');
  assert.equal(applied.sources[0].library_name_verified, false);
  assert.equal(applied.sources[0].imported, true);
  assert.match(missing.error, /access and activation/);
  await assert.rejects(assetPlace(figma, {...plan('find', requests), page_id: 'wrong'}, 'read'), /signed Figma file/);
  const other = node('PAGE');
  const elsewhere = main('Other', 'elsewhere', other);
  assert.equal((await run('find', [{id: 'wrong', file_key: figma.fileKey, node_id: elsewhere.id}]))[0].status, 'error');
  assert.equal(figma.currentPage, page);
});

test('linked instance and placement inspection recover actual main and set keys without importing', async () => {
  const {frame, main, node, makeInstance, run, before, calls, figma} = fixture();
  const set = node('COMPONENT_SET', null, {key: 'remote-set', remote: true});
  const remote = main('Variant', 'remote-main', set, {}, {remote: true, getter: 'throw'});
  const instance = makeInstance(remote, frame, {}, []);
  const other = makeInstance(remote, frame, {}, []);
  let unrelatedReads = 0;
  other.getMainComponentAsync = other.exportAsync = () => { unrelatedReads++; throw Error('Unrelated'); };
  const link = {id: 'link', file_key: figma.fileKey, node_id: instance.id};
  for (const getter of ['throw', 'null']) {
    remote.getter = getter;
    const [read] = await run('find', [link]);
    assert.equal(read.status, 'ok', read.error);
    assert.equal(read.node_id, instance.id);
    assert.deepEqual(read.sources.map(({kind, key}) => [kind, key]), [
      ['component', 'remote-main'], ['component_set', 'remote-set'],
    ]);
    const observed = await before(frame, instance);
    assert.equal(observed.target.instance.main.key, 'remote-main');
    assert.equal(observed.target.instance.main.variant_set.key, 'remote-set');
  }
  assert.equal(unrelatedReads, 0);
  assert.deepEqual(calls, []);

  const exportInstance = instance.exportAsync;
  instance.exportAsync = async function(settings) {
    const response = await exportInstance.call(this, settings);
    response.document.id = other.id;
    return response;
  };
  const [invalid] = await run('find', [link]);
  assert.match(invalid.error, /identity is unavailable/);
  const otherPage = node('PAGE');
  instance.exportAsync = async function(settings) {
    const response = await exportInstance.call(this, settings);
    otherPage.appendChild(this);
    return response;
  };
  const [moved] = await run('find', [link]);
  assert.match(moved.error, /Instance moved/);
  assert.deepEqual(calls, []);
});

test('component creation verifies its own JSON and removes a mismatched instance', async () => {
  const {frame, sibling, main, page, before, run} = fixture();
  const remote = main('Remote', 'signed-main', null, {}, {getter: 'throw'});
  const source = {kind: 'component', key: remote.key, name: remote.name,
    fingerprint: {width: remote.width, height: remote.height, variant_properties: {}}};
  const request = {id: 'insert', parent_id: frame.id, before: await before(), position, source};
  remote.restKey = 'wrong-main';
  const [failed] = await run('place', [request], 'apply');
  assert.equal(failed.stage, 'verify');
  assert.match(failed.error, /different main component/);
  assert.deepEqual(frame.children, [sibling]);
  assert.equal(page.children.some(child => child.type === 'INSTANCE'), false);
  delete remote.restKey;
  const [placed] = await run('place', [request], 'apply');
  assert.equal(placed.status, 'ok', placed.error);
  assert.equal(placed.source.main.key, 'signed-main');
});

test('published variant swap preserves the original node, layout and unaffected overrides', async () => {
  const {frame, node, sibling, main, makeInstance, published, calls, before, run} = fixture();
  const old = main('Old', 'old', frame, {'Label #1#old': {type: 'TEXT', value: 'Default'}});
  const instance = makeInstance(old, frame, {'Label #1#old': {type: 'TEXT', value: 'Custom'}}, [{overriddenFields: ['characters']}], 'Edited');
  Object.assign(instance, {x: 31, y: 14, width: 70, height: 26, name: 'Original instance'});
  const set = node('COMPONENT_SET', null, {key: 'set', name: 'Published controls', remote: true});
  main('Mode=Primary', 'new', set, {'Label #1#new': {type: 'TEXT', value: 'Default'}, 'Label #2#new': {type: 'TEXT', value: 'Other'}, 'Flag#1': {type: 'BOOLEAN', value: false}},
    {remote: true, width: 200, height: 65});
  published.set('set', set);
  const source = {kind: 'component_set', key: 'set', name: set.name, variant_key: 'new',
    fingerprint: {width: 200, height: 65, variant_properties: {}}};
  const [row] = await run('place', [{id: 'swap', parent_id: frame.id, target_id: instance.id,
    before: await before(frame, instance), source, properties: {'Flag#1': true}}], 'apply');
  assert.equal(row.status, 'ok', row.error);
  assert.equal(row.node_id, instance.id);
  assert.equal(row.source.main.key, 'new');
  assert.equal(instance.componentProperties['Label #1#new'].value, 'Custom');
  assert.equal(instance.componentProperties['Flag#1'].value, true);
  assert.equal(instance.children[0].characters, 'Edited');
  assert.deepEqual([instance.x, instance.y, instance.width, instance.height, instance.name], [31, 14, 70, 26, 'Original instance']);
  assert.deepEqual(frame.children.map(child => child.id), [sibling.id, old.id, instance.id]);
  assert.deepEqual(calls, ['import-set:set']);
});

test('swap resolves an original published main only on apply and rolls back a wrong set key', async () => {
  const {frame, node, sibling, page, nodes, main, makeInstance, published, calls, before, run} = fixture();
  const old = main('Old', 'old', null, {'Label#old': {type: 'TEXT', value: 'Default'}}, {getter: 'throw'});
  nodes.delete(old.id);
  const set = node('COMPONENT_SET', null, {key: 'published-set', name: 'Controls', remote: true});
  const next = main('New', 'new', set, {'Label#new': {type: 'TEXT', value: 'Default'}}, {remote: true, getter: 'null'});
  published.set(set.key, set);
  const retained = {'Label#old': {type: 'TEXT', value: 'Custom'}};
  const instance = makeInstance(old, frame, retained, [{overriddenFields: ['characters']}], 'Edited');
  Object.assign(instance, {x: 12, width: 38, height: 26});
  const snapshot = await before(frame, instance);
  assert.deepEqual(calls, []);
  const request = {id: 'swap', parent_id: frame.id, target_id: instance.id, before: snapshot,
    source: {kind: 'component_set', key: set.key, name: set.name, variant_key: next.key,
      fingerprint: {width: next.width, height: next.height, variant_properties: {}}}};

  published.delete(old.key);
  const [unavailable] = await run('place', [request], 'apply');
  assert.match(unavailable.error, /Published asset unavailable.*access and activation/);
  assert.deepEqual(await before(frame, instance), snapshot);
  published.set(old.key, old);

  const exportInstance = instance.exportAsync;
  instance.exportAsync = async function(settings) {
    const response = await exportInstance.call(this, settings);
    if (this.main === next) response.componentSets[set.id].key = 'wrong-set';
    return response;
  };
  const [reverted] = await run('place', [request], 'apply');
  assert.match(reverted.error, /different or unavailable component set/);
  assert.deepEqual(await before(frame, instance), snapshot);
  assert.deepEqual(frame.children, [sibling, instance]);
  assert.equal(page.children.some(child => child.type === 'INSTANCE'), false);

  instance.exportAsync = exportInstance;
  const [applied] = await run('place', [request], 'apply');
  assert.equal(applied.status, 'ok', applied.error);
  assert.equal(applied.node_id, instance.id);
  assert.equal(applied.source.key, 'published-set');
  assert.equal(applied.source.main.key, 'new');
  assert.equal(instance.componentProperties['Label#new'].value, 'Custom');
  assert.deepEqual(calls, ['import-set:published-set', 'import:old', 'import-set:published-set', 'import:old',
    'import-set:published-set', 'import:old']);
});

test('swap probe rejects a source which would drop a direct layer override', async () => {
  const {frame, page, main, makeInstance, before, run} = fixture();
  const old = main('Old', 'old', page);
  const next = main('Next', 'next', null, {}, {dropsOverride: true});
  const instance = makeInstance(old, frame, {}, [{overriddenFields: ['characters']}], 'Preserve');
  const [row] = await run('place', [{id: 'swapping', parent_id: frame.id, target_id: instance.id,
    before: await before(frame, instance), source: {kind: 'component', key: next.key, name: next.name,
      fingerprint: {width: next.width, height: next.height, variant_properties: {}}}}], 'apply');
  assert.equal(row.status, 'error');
  assert.match(row.error, /direct layer overrides/);
  assert.equal(instance.main, old);
  assert.equal(instance.children[0].characters, 'Preserve');
  assert.equal(page.children.filter(child => child.type === 'INSTANCE').length, 0);
});

test('component source fingerprint drift prevents placement before creating an instance', async () => {
  const {frame, main, before, run} = fixture();
  const local = main('Button', 'button', frame);
  const [found] = await run('find', [{id: 'source', name: 'Button'}]);
  const {kind, key, name, fingerprint, node_id} = found.sources[0];
  local.width++;
  const [row] = await run('place', [{id: 'insert', parent_id: frame.id, before: await before(), position,
    source: {kind, key, name, fingerprint, node_id}}], 'apply');
  assert.equal(row.stage, 'source');
  assert.match(row.error, /signed source getter/);
  assert.equal(frame.children.filter(child => child.type === 'INSTANCE').length, 0);
});

/* The export of the instance is the last wait of an item. `during` runs in that wait. */
function late() {
  const h = fixture(), next = h.main('Next', 'next', null, {'Label#1': {type: 'TEXT', value: 'Default'}});
  const wait = instance => {
    const read = instance.exportAsync;
    instance.exportAsync = async function(settings) { const answer = await read.call(this, settings); if (this.main === next) await h.during?.(this); return answer; };
    return instance;
  };
  const make = next.createInstance;
  next.createInstance = function() { return wait(make.call(this)); };
  const source = {kind: 'component', key: next.key, name: next.name, fingerprint: {width: next.width, height: next.height, variant_properties: {}}};
  return Object.assign(h, {next, wait, source, async insert(items) {
    const before = await h.before();
    return h.run('place', items.map(item => ({parent_id: h.frame.id, before, position, ...item})), 'apply');
  }});
}
const conflict = (rows, field) => error => {
  const {status, native_edit, items, rollback_conflicts} = error.readback;
  assert.deepEqual([status, native_edit.applied, items.map(row => row.status)], ['rollback-conflict', null, rows]);
  assert.equal(rollback_conflicts[0].field, field);
  return true;
};
const layer = (h, name) => h.frame.children.find(child => child.name === name);

test('an edit of a new instance during its last wait is reported and the instance stays', async () => {
  const other = {};
  for (const [field, edit] of [['componentProperties', node => node.setProperties({'Label#1': 'Theirs'})], ['position', node => { node.x = 99; }],
    ['position', (node, h) => (other.frame = h.node('FRAME', h.page)).appendChild(node)]]) {
    const h = late();
    let placed;
    h.during = node => { placed = node; edit(node, h); };
    await assert.rejects(h.insert([{id: 'one', source: h.source, properties: {'Label#1': 'Mine'}}]), conflict(['conflict'], field));
    assert.ok(!placed.removed && placed.parent);
  }
});

test('an edit of an earlier item while a later item waits is reported', async () => {
  for (const [source, field, edit] of [[raster, 'fills', node => { node.fills = []; }], [svg('one'), 'layer', node => { node.children[0].children[0].opacity = 0.5; }], [raster, 'position', node => node.remove()]]) {
    const h = late();
    h.during = () => edit(layer(h, 'one'));
    await assert.rejects(h.insert([{id: 'one', source}, {id: 'two', position: {...position, x: 90}, source: h.source}]), conflict(['conflict', 'ok'], field));
    assert.ok(h.frame.children.some(child => child.type === 'INSTANCE'));
  }
});

test('an edit of a swapped instance during its last wait is not overwritten', async () => {
  const h = late(), old = h.main('Old', 'old', h.page, {'Label#1': {type: 'TEXT', value: 'Default'}});
  const instance = h.wait(h.makeInstance(old, h.frame, {'Label#1': {type: 'TEXT', value: 'Custom'}}, [{overriddenFields: ['characters']}], 'Edited'));
  h.during = node => { if (node === instance) node.children[0].characters = 'Theirs'; };
  await assert.rejects(h.run('place', [{id: 'swap', parent_id: h.frame.id, target_id: instance.id, before: await h.before(h.frame, instance), source: h.source}], 'apply'),
    conflict(['conflict'], 'overrides'));
  assert.deepEqual([instance.main, instance.children[0].characters], [h.next, 'Theirs']);
});

test('an edit beside the placed layer does not count and does not remove it', async () => {
  let h = late();
  h.during = node => { h.sibling.x += 30; node.name = 'Renamed'; h.node('RECTANGLE', h.frame); };
  const [row] = await h.insert([{id: 'one', source: h.source}]);
  assert.equal(row.status, 'ok', row.error);
  h = late();
  const old = h.main('Old', 'old', h.page), instance = h.wait(h.makeInstance(old, h.frame, {}, []));
  h.during = node => { if (node === instance) h.sibling.x += 30; };
  const [swap] = await h.run('place', [{id: 'swap', parent_id: h.frame.id, target_id: instance.id, before: await h.before(h.frame, instance), source: h.source}], 'apply');
  assert.deepEqual([swap.status, instance.main], ['ok', h.next], swap.error);
});

test('a page change in the middle of a batch still names the layers that were placed', async () => {
  const h = late();
  h.during = () => { h.figma.currentPage = h.node('PAGE'); };
  await assert.rejects(h.insert([{id: 'one', source: raster}, {id: 'two', position: {...position, x: 90}, source: h.source}]), error => {
    assert.match(error.message, /signed Figma file and page/);
    assert.deepEqual(error.readback.items.map(row => [row.status, row.node_id]), [['ok', layer(h, 'one').id], ['error', h.frame.id]]);
    assert.equal(error.readback.native_edit.applied, null);
    return true;
  });
});
