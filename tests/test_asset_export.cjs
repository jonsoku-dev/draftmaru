const assert = require('node:assert/strict');
const test = require('node:test');
const {assetExport} = require('../figma-bridge/asset_export.js');

const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j2ioAAAAASUVORK5CYII=', 'base64');
const output = (node_id, filename, format = 'PNG', extra = {}) => ({node_id, filename, format, ...extra});

function fixture() {
  const page = {type: 'PAGE', id: '1:1', selection: []};
  const foreignPage = {type: 'PAGE', id: '3:1'};
  const calls = [];
  const nodes = {};
  const addNode = (id, extra = {}) => {
    const node = {
      type: 'FRAME', id, parent: page, width: 81.5, height: 42,
      async exportAsync(settings) {
        calls.push({id, settings});
        return png;
      },
      ...extra,
    };
    nodes[id] = node;
    return node;
  };
  const figma = {
    fileKey: 'FILE', currentPage: page,
    async getNodeByIdAsync(id) { return nodes[id] ?? null; },
    base64Encode(bytes) { return Buffer.from(bytes).toString('base64'); },
  };
  const plan = (items, selection = 'ids') => ({
    file_key: 'FILE', page_id: page.id, asset_exchange: {mode: 'export', selection, items},
  });
  return {figma, page, foreignPage, calls, addNode, plan};
}

test('exports only pinned nodes in plan order using their requested settings', async () => {
  const {figma, page, addNode, calls, plan} = fixture();
  const first = addNode('1:2');
  const second = addNode('1:3');
  page.selection = [second, first];
  const items = [
    output(first.id, 'icon.png', 'PNG', {width: 50}),
    output(second.id, 'frame.svg', 'SVG'),
    output(first.id, 'icon.jpeg', 'JPG', {height: 20}),
    output(first.id, 'icon-large.png', 'PNG', {scale: 2}),
    output(second.id, 'print.pdf', 'PDF'),
  ];
  const rows = await assetExport(figma, plan(items, 'current'));
  assert.deepEqual(calls, [
    {id: first.id, settings: {format: 'PNG', contentsOnly: true, constraint: {type: 'WIDTH', value: 50}}},
    {id: second.id, settings: {format: 'SVG', contentsOnly: true, svgOutlineText: true}},
    {id: first.id, settings: {format: 'JPG', contentsOnly: true, constraint: {type: 'HEIGHT', value: 20}}},
    {id: first.id, settings: {format: 'PNG', contentsOnly: true, constraint: {type: 'SCALE', value: 2}}},
    {id: second.id, settings: {format: 'PDF', contentsOnly: true}},
  ]);
  assert.deepEqual(rows.map(({node_id, filename, format, status}) => [node_id, filename, format, status]),
    items.map(({node_id, filename, format}) => [node_id, filename, format, 'ok']));
  assert.deepEqual(rows[0].layer_size, {width: 81.5, height: 42});
  assert.deepEqual(Buffer.from(rows[0].bytes_base64, 'base64'), png);
  assert.deepEqual(page.selection, [second, first]);
});

test('reads actual linked main, native modes, overrides, and descendant paint references', async () => {
  const {figma, addNode, calls, plan} = fixture();
  const set = {
    id: '92:13', key: 'local-set-key', name: 'Button', type: 'COMPONENT_SET',
    componentPropertyDefinitions: {
      State: {type: 'VARIANT', variantOptions: ['Ready', 'Disabled']},
      Label: {type: 'TEXT', defaultValue: 'private default text'},
    },
  };
  const main = {
    id: '92:14', key: 'local-component-key', name: 'State=Ready', remote: false,
    type: 'COMPONENT', variantProperties: {State: 'Ready'}, parent: set,
  };
  const instance = addNode('1:2', {
    type: 'INSTANCE', async getMainComponentAsync() { return main; },
    overrides: [{id: 'I1:2;92:15', overriddenFields: ['fills']}],
    componentProperties: {Active: {type: 'BOOLEAN', value: true}},
    explicitVariableModes: {Theme: 'Dark'}, resolvedVariableModes: {Theme: 'Dark', Density: 'Dense'},
  });
  const child = addNode('I1:2;92:15', {
    parent: instance, fills: [{type: 'SOLID'}, {type: 'IMAGE', imageHash: 'native-image-hash'}],
  });
  instance.children = [child];
  const [result] = await assetExport(figma, plan([output(instance.id, 'icon.png')]));
  assert.deepEqual(calls, [{id: instance.id, settings: {format: 'PNG', contentsOnly: true}}]);
  assert.deepEqual(result.metadata, {
    node_type: 'INSTANCE',
    main_component: {
      id: main.id, key: main.key, name: main.name, remote: false, source: 'native_getter',
      variant_set: {id: set.id, key: set.key, name: set.name, variant_options: {State: ['Ready', 'Disabled']}},
    },
    variant_properties: {State: 'Ready'},
    overrides: instance.overrides,
    component_properties: instance.componentProperties,
    explicit_variable_modes: instance.explicitVariableModes,
    resolved_variable_modes: instance.resolvedVariableModes,
    image_refs: [{node_id: child.id, field: 'fills', index: 1, image_hash: 'native-image-hash'}],
    image_refs_complete: true,
    unavailable_fields: [],
  });
  instance.getMainComponentAsync = async () => { throw Error('private diagnostics'); };
  child.fills = Symbol('mixed');
  const [partial] = await assetExport(figma, plan([output(instance.id, 'icon.png')]));
  assert.equal(partial.status, 'ok');
  assert.equal(partial.metadata.main_component, null);
  assert.equal(partial.metadata.main_component_status, 'getter_error');
  assert.ok(partial.metadata.unavailable_fields.includes('main_component'));
  assert.equal(partial.metadata.image_refs_complete, false);
  assert.doesNotMatch(JSON.stringify(partial), /private diagnostics/);
});

test('keeps native main identity when optional component set properties are unavailable', async () => {
  const {figma, addNode, plan} = fixture();
  const set = {
    id: '92:13', type: 'COMPONENT_SET', name: 'Button',
    get key() { throw Error('private key error'); },
    get componentPropertyDefinitions() { throw Error('private variants error'); },
  };
  const main = {id: '92:14', key: 'native-component-key', type: 'COMPONENT', remote: true, parent: set};
  const node = addNode('1:2', {type: 'INSTANCE', async getMainComponentAsync() { return main; }});
  const [row] = await assetExport(figma, plan([output(node.id, 'icon.png')]));
  assert.deepEqual(row.metadata.main_component, {
    id: main.id, key: main.key, remote: true, source: 'native_getter',
    variant_set: {id: set.id, key: null, name: set.name},
  });
  assert.doesNotMatch(JSON.stringify(row), /private/);
});

test('recovers only the exact instance component and its keyed variant set from JSON_REST_V1', async () => {
  const {figma, addNode, calls, plan} = fixture();
  const instance = addNode('1:159', {
    type: 'INSTANCE',
    async getMainComponentAsync() { return null; },
    variantProperties: {Type: 'Selected', State: 'Enabled'},
    async exportAsync(settings) {
      calls.push({id: this.id, settings});
      if (settings.format !== 'JSON_REST_V1') return png;
      return {
        document: {
          id: this.id, type: 'INSTANCE', componentId: '92:14',
          children: [{id: 'I1:159;92:16', componentId: '92:16', name: 'private child'}],
        },
        components: {
          '92:16': {key: 'unrelated-key', name: 'private unrelated component'},
          '92:14': {
            key: 'remote-component-key', name: 'Type=Selected, State=Enabled', remote: true,
            componentSetId: '92:13', description: 'private description',
          },
        },
        componentSets: {'92:13': {key: 'remote-set-key', name: 'private REST set name'}},
      };
    },
  });
  const item = output(instance.id, 'icon.png');
  const [result] = await assetExport(figma, plan([item]));
  assert.equal(result.status, 'ok');
  assert.deepEqual(result.metadata.main_component, {
    id: '92:14', key: 'remote-component-key', name: 'Type=Selected, State=Enabled',
    remote: true, source: 'json_rest_v1', variant_set: {id: '92:13', key: 'remote-set-key'},
  });
  assert.deepEqual(result.metadata.variant_properties, {Type: 'Selected', State: 'Enabled'});
  assert.equal(result.metadata.main_component_status, 'rest_recovered_after_null');
  assert.ok(!result.metadata.unavailable_fields.includes('main_component'));
  assert.deepEqual(calls, [
    {id: instance.id, settings: {format: 'JSON_REST_V1'}},
    {id: instance.id, settings: {format: 'PNG', contentsOnly: true}},
  ]);
  assert.doesNotMatch(JSON.stringify(result), /private|unrelated-key/);

  instance.getMainComponentAsync = async () => { throw Error('private getter error'); };
  const [recovered] = await assetExport(figma, plan([item]));
  assert.deepEqual(recovered.metadata.main_component, result.metadata.main_component);
  assert.equal(recovered.metadata.main_component_status, 'rest_recovered_after_error');
  assert.doesNotMatch(JSON.stringify(recovered), /private/);

  instance.exportAsync = async ({format}) => {
    if (format === 'JSON_REST_V1') throw Error('private REST error');
    return png;
  };
  const [unrecovered] = await assetExport(figma, plan([item]));
  assert.equal(unrecovered.status, 'ok');
  assert.equal(unrecovered.metadata.main_component, null);
  assert.equal(unrecovered.metadata.main_component_status, 'getter_error');
  assert.doesNotMatch(JSON.stringify(unrecovered), /private/);
});

test('leaves main unavailable when REST evidence is invalid and never exports an ancestor for metadata', async () => {
  const {figma, addNode, calls, plan} = fixture();
  const instance = addNode('1:2', {type: 'INSTANCE', async getMainComponentAsync() { return null; }});
  const child = addNode('I1:2;92:16', {parent: instance});
  const doc = {id: instance.id, type: 'INSTANCE', componentId: '92:14'};
  const components = {'92:14': {key: 'remote-component-key'}};
  const item = output(instance.id, 'icon.png');
  for (const rest of [
    {document: {...doc, id: '1:3'}, components},
    {document: {...doc, type: 'FRAME'}, components},
    {document: {...doc, componentId: ['92:14']}, components},
    {document: doc, components: {'92:15': {key: 'wrong-component'}}},
    {document: doc, components: Object.create(components)},
    {document: doc, components: {'92:14': {key: 'x'.repeat(129)}}},
    null,
  ]) {
    instance.exportAsync = async ({format}) => format === 'JSON_REST_V1' ? rest : png;
    const [result] = await assetExport(figma, plan([item]));
    assert.equal(result.status, 'ok');
    assert.equal(result.metadata.main_component, null);
    assert.equal(result.metadata.main_component_status, 'getter_null');
    assert.ok(result.metadata.unavailable_fields.includes('main_component'));
  }
  instance.exportAsync = async () => { assert.fail('ancestor export'); };
  const [result] = await assetExport(figma, plan([output(child.id, 'child.png')]));
  assert.equal(result.status, 'ok');
  assert.equal(result.metadata.main_component_status, 'getter_null');
  assert.deepEqual(calls, [{id: child.id, settings: {format: 'PNG', contentsOnly: true}}]);
});

test('checks selection and target scope after JSON_REST_V1 settles, including on rejection', async () => {
  const {figma, page, foreignPage, addNode, plan} = fixture();
  const instance = addNode('1:2', {type: 'INSTANCE', async getMainComponentAsync() { return null; }});
  const current = plan([output(instance.id, 'icon.png')], 'current');
  page.selection = [instance];
  let formats = [];
  instance.exportAsync = async ({format}) => {
    formats.push(format);
    page.selection = [];
    throw Error('private REST failure');
  };
  await assert.rejects(assetExport(figma, current), /selection/);
  assert.deepEqual(formats, ['JSON_REST_V1']);

  formats = [];
  page.selection = [instance];
  instance.exportAsync = async ({format}) => {
    formats.push(format);
    instance.parent = foreignPage;
    return {};
  };
  const [result] = await assetExport(figma, current);
  assert.deepEqual(formats, ['JSON_REST_V1']);
  assert.equal(result.stage, 'target');
  assert.equal('metadata' in result, false);
});

test('returns safe per-item failures and retains other items in order within both byte budgets', async () => {
  const {figma, page, foreignPage, addNode, calls, plan} = fixture();
  const foreign = addNode('3:2', {parent: foreignPage});
  const tooLarge = addNode('1:2', {async exportAsync() { return new Uint8Array(2_000_001); }});
  const large = addNode('1:3', {async exportAsync() { return new Uint8Array(2_000_000); }});
  const rejects = addNode('1:4', {async exportAsync() { throw Error('private diagnostics'); }});
  const small = addNode('1:5');
  const moves = addNode('1:6', {async exportAsync() { this.parent = foreignPage; return png; }});
  page.selection = [rejects];
  const rows = await assetExport(figma, plan([
    output(foreign.id, 'foreign.png'), output('1:99', 'missing.png'), output(tooLarge.id, 'too-large.png'),
    output(large.id, 'large.png'), output(large.id, 'over-budget.png'), output(rejects.id, 'rejects.png'),
    output(moves.id, 'moved.png'), output(small.id, 'small.png'),
  ]));
  assert.deepEqual(rows.map(row => row.stage ?? row.status), ['target', 'target', 'limit', 'ok', 'limit', 'export', 'target', 'ok']);
  assert.equal(Buffer.from(rows[3].bytes_base64, 'base64').length, 2_000_000);
  assert.deepEqual(Buffer.from(rows[7].bytes_base64, 'base64'), png);
  for (const row of rows.filter(row => row.status === 'error')) {
    assert.equal(typeof row.reason, 'string');
    assert.equal('bytes_base64' in row, false);
  }
  assert.doesNotMatch(JSON.stringify(rows[5]), /private diagnostics/);
  assert.deepEqual(calls.map(({id}) => id), [small.id]);
});

test('rejects existing scope mismatches and scope changes during every awaited native call', async () => {
  const {figma, page, foreignPage, addNode, calls, plan} = fixture();
  const node = addNode('1:2', {type: 'INSTANCE'});
  const item = output(node.id, 'icon.png');
  const current = plan([item], 'current');
  page.selection = [node, addNode('1:3')];
  await assert.rejects(assetExport(figma, current), /selection/);
  await assert.rejects(assetExport(figma, {...current, file_key: 'OTHER'}), /file or page/);
  await assert.rejects(assetExport(figma, plan([output(node.id, '../icon.png')])), /filenames/);
  assert.deepEqual(calls, []);

  page.selection = [node];
  const originalLookup = figma.getNodeByIdAsync;
  figma.getNodeByIdAsync = async () => { figma.currentPage = foreignPage; return node; };
  await assert.rejects(assetExport(figma, current), /file or page/);
  figma.getNodeByIdAsync = originalLookup;
  figma.currentPage = page;

  node.getMainComponentAsync = async () => { figma.fileKey = 'OTHER'; throw Error('Getter failed'); };
  await assert.rejects(assetExport(figma, current), /file or page/);
  assert.deepEqual(calls, []);
  figma.fileKey = 'FILE';

  node.getMainComponentAsync = async () => null;
  node.exportAsync = async ({format}) => {
    if (format === 'JSON_REST_V1') return null;
    page.selection = [];
    return png;
  };
  await assert.rejects(assetExport(figma, current), /selection/);
});

test('rejects ambiguous output names and unsupported sizing before Figma reads', async () => {
  const {figma, addNode, plan} = fixture();
  const node = addNode('1:2');
  let reads = 0;
  figma.getNodeByIdAsync = async () => { reads++; return node; };
  for (const items of [
    [output(node.id, 'icon.png'), output(node.id, 'Icon.PNG')],
    [output(node.id, 'icon.svg', 'SVG', {scale: 2})],
    [output(node.id, 'icon.png', 'PNG', {width: 20, height: 40})],
    [output(node.id, 'icon.png', 'PNG', {width: 20.5})],
    [output(node.id, 'CON.png')],
  ]) {
    await assert.rejects(assetExport(figma, plan(items)));
  }
  assert.equal(reads, 0);
});

test('an offline main lookup still yields the live SVG and the next batch item', async () => {
  const {figma, addNode, plan} = fixture();
  const id = '2:1';
  addNode(id, {type:'INSTANCE', getMainComponentAsync:()=>new Promise(()=>{}),
    exportAsync:async settings=>settings.format === 'JSON_REST_V1'
      ? {document:{id,type:'INSTANCE',componentId:'2:4'},components:{'2:4':{key:'published-key',remote:true}}}
      : Buffer.from('<svg/>')});
  addNode('2:2');
  const rows = await assetExport(figma, plan([output(id,'first.svg','SVG'),output('2:2','second.png')]));
  assert.deepEqual(rows.map(row=>row.status), ['ok','ok']);
  assert.equal(rows[0].metadata.main_component.key, 'published-key');
});

test('an expired exchange does not start another native read', async () => {
  const {figma, addNode, plan,calls} = fixture();
  addNode('2:1');
  const rows = await assetExport(figma, {...plan([output('2:1','first.png')]),executionDeadline:Date.now()});
  assert.equal(rows[0].status,'error');
  assert.equal(calls.length,0);
});
