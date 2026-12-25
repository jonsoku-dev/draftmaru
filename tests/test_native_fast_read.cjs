const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.resolve(__dirname, '..');
const fastSource = ['native_layer_look.js', 'native_fast_read.js'].map(name => fs.readFileSync(path.join(root, 'figma-bridge', name), 'utf8')).join('\n');
// The plugin has all files in one scope.
global.nativeLayerLook = require(path.join(root, 'figma-bridge/native_layer_look.js')).nativeLayerLook;
const legacyModule = require(path.join(root, 'figma-bridge/native_semantic_read.js'));
const fastModule = require(path.join(root, 'figma-bridge/native_fast_read.js'));

const HOST_ONLY = ['TextEncoder', 'TextDecoder', 'Buffer', 'performance', 'process', 'require'];

function createRichFixture() {
  const getterCounts = {total: 0, byProp: {}};
  let findAllCalls = 0;
  let lookupCalls = [];

  function trackGetters(obj, props) {
    for (const prop of props) {
      let backing = obj[prop];
      Object.defineProperty(obj, prop, {
        configurable: true,
        enumerable: true,
        get() {
          getterCounts.total++;
          getterCounts.byProp[prop] = (getterCounts.byProp[prop] || 0) + 1;
          return backing;
        },
        set(val) { backing = val; },
      });
    }
  }

  function makeNode(id, type, name, extra = {}, pluginData = {}) {
    const node = {
      id,
      type,
      name,
      children: [],
      parent: null,
      visible: true,
      opacity: 1,
      x: 0,
      y: 0,
      width: 120,
      height: 44,
      absoluteBoundingBox: {x: 0, y: 0, width: 120, height: 44},
      fills: [{type: 'SOLID', color: {r: 0.1, g: 0.4, b: 0.9}}],
      strokes: [],
      effects: [],
      boundVariables: {},
      annotations: [],
      reactions: [],
      explicitVariableModes: {},
      resolvedVariableModes: {},
      fillStyleId: '',
      strokeStyleId: '',
      annotationCategoryId: '',
      getPluginData(key) { return pluginData[key] || ''; },
      async loadAsync() {},
      findAll(pred) {
        findAllCalls++;
        const out = [];
        const visit = n => {
          for (const c of n.children || []) {
            if (pred(c)) out.push(c);
            visit(c);
          }
        };
        visit(this);
        return out;
      },
      ...extra,
    };
    const tracked = [
      'x', 'y', 'width', 'height', 'visible', 'absoluteBoundingBox', 'opacity',
      'fills', 'strokes', 'effects', 'boundVariables', 'annotations', 'reactions',
      'fills', 'characters', 'fontName', 'fontSize', 'textStyleId', 'fillStyleId',
      'layoutMode', 'paddingTop', 'paddingLeft', 'cornerRadius',
    ];
    trackGetters(node, tracked.filter(k => k in node));
    return node;
  }

  function attach(parent, child) {
    child.parent = parent;
    parent.children.push(child);
  }

  const page = {
    id: '1:1',
    type: 'PAGE',
    name: 'Main Page',
    children: [],
    parent: null,
    visible: true,
    fills: [],
    boundVariables: {},
    annotations: [],
    reactions: [],
    explicitVariableModes: {},
    resolvedVariableModes: {},
    getPluginData: () => '',
    async loadAsync() {},
    findAll(pred) {
      findAllCalls++;
      const out = [];
      const visit = n => {
        for (const c of n.children || []) {
          if (pred(c)) out.push(c);
          visit(c);
        }
      };
      visit(this);
      return out;
    },
  };

  const mainComponent = makeNode('10:1', 'COMPONENT', 'Button/Primary', {
    layoutMode: 'HORIZONTAL',
    paddingTop: 12,
    paddingRight: 16,
    paddingBottom: 12,
    paddingLeft: 16,
    itemSpacing: 8,
    cornerRadius: 8,
    componentPropertyDefinitions: {Label: {type: 'TEXT', defaultValue: 'Save'}},
  });
  mainComponent.parent = {id: '10:0', type: 'COMPONENT_SET', children: [mainComponent]};

  const cardFrame = makeNode('2:1', 'FRAME', 'Booking Card', {
    layoutMode: 'VERTICAL',
    paddingTop: 16,
    paddingRight: 16,
    paddingBottom: 16,
    paddingLeft: 16,
    itemSpacing: 12,
    cornerRadius: 12,
    clipsContent: true,
    boundVariables: {paddingLeft: {type: 'VARIABLE_ALIAS', id: 'var-pad'}},
  }, {semanticKey: 'card.booking', frameKey: 'frame.booking'});

  const btnInstance = makeNode('3:1', 'INSTANCE', 'Submit CTA', {
    layoutMode: 'HORIZONTAL',
    paddingTop: 10,
    paddingRight: 16,
    paddingBottom: 10,
    paddingLeft: 16,
    cornerRadius: 8,
    overrides: [{id: '3:2', overriddenFields: ['characters']}],
    componentProperties: {Label: {type: 'TEXT', value: 'Confirm'}},
    async getMainComponentAsync() { return mainComponent; },
  }, {
    semanticComponent: JSON.stringify({
      key: 'cta.submit',
      childKeys: [
        {path: [0], key: 'cta.submit.label'},
        {path: [1, 0], key: 'cta.submit.badge.text'},
      ],
    }),
  });

  const btnLabel = makeNode('3:2', 'TEXT', 'Label', {
    characters: 'Confirm',
    fontName: {family: 'Pretendard', style: 'SemiBold'},
    fontSize: 16,
    textStyleId: 'style-text-1',
    fillStyleId: 'style-paint-1',
    lineHeight: {unit: 'PIXELS', value: 24},
    letterSpacing: {unit: 'PIXELS', value: 0},
    paragraphSpacing: 0,
    textCase: 'ORIGINAL',
    textDecoration: 'NONE',
    textAutoResize: 'WIDTH_AND_HEIGHT',
    textAlignHorizontal: 'CENTER',
    textAlignVertical: 'CENTER',
    getRangeHyperlink: () => ({type: 'URL', value: 'https://example.invalid'}),
    getStyledTextSegments: () => [{
      start: 0,
      end: 7,
      fontSize: 16,
      fontName: {family: 'Pretendard', style: 'SemiBold'},
      textStyleId: 'style-text-1',
      fillStyleId: 'style-paint-1',
      boundVariables: {},
    }],
  });

  const badgeGroup = makeNode('3:3', 'GROUP', 'Badge');
  const badgeText = makeNode('3:4', 'TEXT', 'Badge Text', {
    characters: 'NEW',
    fontName: {family: 'Inter', style: 'Bold'},
    fontSize: 11,
    getRangeHyperlink: () => null,
    getStyledTextSegments: () => [],
  });
  attach(badgeGroup, badgeText);
  attach(btnInstance, btnLabel);
  attach(btnInstance, badgeGroup);

  const photoRect = makeNode('4:1', 'RECTANGLE', 'Hero Image', {
    cornerRadius: 8,
    fills: [{type: 'IMAGE', imageHash: 'img-hash-1', scaleMode: 'FILL'}],
  }, {rasterAsset: 'hero.png'});

  const slot = makeNode('5:1', 'SLOT', 'Content', {
    layoutMode: 'VERTICAL', primaryAxisSizingMode: 'AUTO', itemSpacing: 12, paddingTop: 8, paddingLeft: 8, clipsContent: true,
  });

  const foreignPage = {id: '99:1', type: 'PAGE', name: 'Other', children: []};
  const foreignRect = makeNode('99:2', 'RECTANGLE', 'Foreign');
  attach(foreignPage, foreignRect);

  attach(page, cardFrame);
  attach(cardFrame, btnInstance);
  attach(cardFrame, photoRect);
  attach(cardFrame, slot);

  const nodeMap = new Map([
    [page.id, page],
    [cardFrame.id, cardFrame],
    [btnInstance.id, btnInstance],
    [btnLabel.id, btnLabel],
    [badgeGroup.id, badgeGroup],
    [badgeText.id, badgeText],
    [photoRect.id, photoRect],
    [slot.id, slot],
    [foreignRect.id, foreignRect],
  ]);

  const styles = new Map([
    ['style-text-1', {
      id: 'style-text-1', type: 'TEXT', name: 'Body/Medium',
      fontName: {family: 'Pretendard', style: 'SemiBold'}, fontSize: 16,
      lineHeight: {unit: 'PIXELS', value: 24}, boundVariables: {},
    }],
    ['style-paint-1', {
      id: 'style-paint-1', type: 'PAINT', name: 'Brand/Primary',
      paints: [{type: 'SOLID', color: {r: 1, g: 1, b: 1}}],
      boundVariables: {paints: [{type: 'VARIABLE_ALIAS', id: 'var-color'}]},
    }],
  ]);

  const variables = new Map([
    ['var-pad', {id: 'var-pad', name: 'space/md', resolvedType: 'FLOAT', variableCollectionId: 'col-1', valuesByMode: {m1: {type: 'VARIABLE_ALIAS', id: 'var-base'}}}],
    ['var-base', {id: 'var-base', name: 'space/unit', resolvedType: 'FLOAT', variableCollectionId: 'col-2', valuesByMode: {m2: 16}}],
    ['var-color', {id: 'var-color', name: 'color/text', resolvedType: 'COLOR', variableCollectionId: 'col-1', valuesByMode: {m1: {r: 1, g: 1, b: 1, a: 1}}}],
  ]);

  const collections = new Map([
    ['col-1', {id: 'col-1', name: 'Semantic', modes: [{modeId: 'm1', name: 'Light'}], defaultModeId: 'm1', variableIds: ['var-pad', 'var-color'], getPluginData: key => key === 'bloomSemanticTokens' ? JSON.stringify({pageId: page.id}) : ''}],
    ['col-2', {id: 'col-2', name: 'Primitives', modes: [{modeId: 'm2', name: 'Default'}], defaultModeId: 'm2', variableIds: ['var-base'], getPluginData: () => ''}],
  ]);

  const figma = {
    fileKey: 'testfile',
    currentPage: page,
    async getNodeByIdAsync(id) {
      lookupCalls.push(id);
      return nodeMap.get(id) || null;
    },
    async getStyleByIdAsync(id) { return styles.get(id) || null; },
    getImageByHash(hash) {
      if (hash !== 'img-hash-1') return null;
      return {async getBytesAsync() { return Uint8Array.from([137, 80, 78, 71]); }};
    },
    base64Encode: bytes => Buffer.from(bytes).toString('base64'),
    variables: {
      async getLocalVariableCollectionsAsync() { return [...collections.values()]; },
      async getVariableByIdAsync(id) { return variables.get(id) || null; },
      async getVariableCollectionByIdAsync(id) { return collections.get(id) || null; },
    },
  };

  return {
    figma, page, cardFrame, btnInstance, btnLabel, badgeText, photoRect, foreignRect,
    getterCounts,
    resetStats() {
      getterCounts.total = 0;
      getterCounts.byProp = {};
      findAllCalls = 0;
      lookupCalls = [];
    },
    getStats() {
      return {totalGetters: getterCounts.total, findAllCalls, lookupCalls: [...lookupCalls]};
    },
  };
}

(async () => {
  // 1. Bare sandbox test (no Node/browser host globals).
  const guest = vm.createContext({});
  const missing = JSON.parse(vm.runInContext(`JSON.stringify([${HOST_ONLY.map(name => `typeof ${name}`).join(',')}])`, guest));
  assert.deepEqual(missing, HOST_ONLY.map(() => 'undefined'));
  vm.runInContext(fastSource, guest);

  // 2. projectNativeSummary default vs directLookup.
  const fx = createRichFixture();
  fx.resetStats();
  const defaultSummary = await legacyModule.readNativeSemantics(fx.figma, fx.page, {
    profile: 'summary',
    nodeIds: [fx.cardFrame.id, fx.btnLabel.id],
    fields: ['width', 'height'],
  });
  const defaultStats = fx.getStats();
  assert.equal(defaultStats.lookupCalls.length, 0, 'default summary must not call getNodeByIdAsync');
  assert.equal(defaultStats.findAllCalls, 1);
  assert.equal(defaultSummary.nodes[0].width, 120);

  fx.resetStats();
  const directSummary = await legacyModule.readNativeSemantics(fx.figma, fx.page, {
    profile: 'summary',
    directLookup: true,
    nodeIds: [fx.cardFrame.id, fx.btnLabel.id],
    fields: ['width', 'height'],
  });
  const directStats = fx.getStats();
  assert.equal(directStats.findAllCalls, 0, 'directLookup summary must skip page.findAll');
  assert.deepEqual(directStats.lookupCalls, [fx.cardFrame.id, fx.btnLabel.id]);
  assert.deepEqual(directSummary, defaultSummary);

  // Foreign node rejected in directLookup summary.
  await assert.rejects(() => legacyModule.readNativeSemantics(fx.figma, fx.page, {
    profile: 'summary',
    directLookup: true,
    nodeIds: [fx.foreignRect.id],
    fields: ['width'],
  }), /summary node missing/);

  // 3. Semantic parity between legacy readNativeSemantics and v2 readFastPage.
  fx.resetStats();
  const legacyFull = await legacyModule.readNativeSemantics(fx.figma, fx.page);
  const legacyStats = fx.getStats();

  fx.resetStats();
  const fastFull = await fastModule.readFastPage(fx.figma, fx.page);
  const fastStats = fx.getStats();

  assert.equal(fastFull.schema, 'draftmaru-native-fast-read-v2');
  assert.equal(fastFull.stats.mode, 'full-fast');
  assert.equal(fastStats.findAllCalls, 0, 'readFastPage walks tree directly without findAll');
  assert.ok(fastStats.totalGetters < legacyStats.totalGetters,
    `expected fast getter count (${fastStats.totalGetters}) < legacy (${legacyStats.totalGetters})`);

  assert.equal(fastFull.nodes.length, legacyFull.nodes.length);
  for (let i = 0; i < legacyFull.nodes.length; i++) {
    const leg = legacyFull.nodes[i];
    const fst = fastFull.nodes[i];
    assert.equal(fst.id, leg.id);
    assert.equal(fst.parentId, leg.parentId);
    assert.equal(fst.semanticKey, leg.semanticKey, `semanticKey mismatch on ${leg.id}`);
    assert.equal(fst.frameKey, leg.frameKey);
    assert.equal(fst.mainComponentId, leg.mainComponentId);
    assert.equal(fst.componentSetId, leg.componentSetId);
    assert.deepEqual(fst.textSegments, leg.textSegments);
    assert.deepEqual(fst.hyperlink, leg.hyperlink);
    assert.equal(fst.rasterImageRef, leg.rasterImageRef);
    for (const key of Object.keys(leg)) {
      if (key === 'unavailable_fields') continue;
      assert.deepEqual(fst[key], leg[key], `field ${key} mismatch on ${leg.id}`);
    }
  }
  assert.deepEqual(fastFull.rasterImages, legacyFull.rasterImages);
  assert.equal(fastFull.styles.length, legacyFull.styles.length);
  assert.equal(fastFull.variables.length, legacyFull.variables.length);
  assert.equal(fastFull.collections.length, legacyFull.collections.length);

  // 4. Sandbox VM execution of readFastPage + readFastDelta.
  const sandboxResult = await vm.runInContext('readFastPage', guest)(fx.figma, fx.page);
  assert.equal(sandboxResult.schema, 'draftmaru-native-fast-read-v2');
  assert.equal(sandboxResult.nodes.length, legacyFull.nodes.length);

  // 5. Incremental readFastDelta checks.
  fx.resetStats();
  const delta = await fastModule.readFastDelta(fx.figma, fx.page, {
    nodeIds: [fx.btnLabel.id, 'missing:1', fx.foreignRect.id],
  });
  const deltaStats = fx.getStats();
  assert.equal(delta.schema, 'draftmaru-native-fast-delta-v2');
  assert.equal(delta.stats.mode, 'delta');
  assert.deepEqual(delta.missingNodeIds, ['missing:1', fx.foreignRect.id]);
  assert.equal(delta.nodes.length, 1);
  assert.equal(delta.nodes[0].id, fx.btnLabel.id);
  assert.equal(delta.nodes[0].semanticKey, 'cta.submit.label');
  assert.equal(delta.nodes[0].characters, 'Confirm');
  assert.equal(delta.styles.length, 2);
  assert.ok(delta.variables.some(v => v.id === 'var-color'));
  assert.ok(deltaStats.totalGetters < fastStats.totalGetters);

  // 6. D6 flowStartingPoints & D5 document_inventory collection on readFastPage.
  fx.page.flowStartingPoints = [{nodeId: fx.cardFrame.id, name: 'Main Flow'}];
  fx.figma.getLocalPaintStylesAsync = async () => [{id: 'S:p1', type: 'PAINT', name: 'Brand/Primary'}];
  fx.figma.getLocalTextStylesAsync = async () => [{id: 'S:t1', type: 'TEXT', name: 'Heading/L'}];
  fx.figma.getLocalEffectStylesAsync = async () => [{id: 'S:e1', type: 'EFFECT', name: 'Elevation/1'}];
  fx.figma.getLocalGridStylesAsync = async () => [{id: 'S:g1', type: 'GRID', name: 'Grid/12col'}];
  fx.figma.variables.getLocalVariableCollectionsAsync = async () => [
    {id: 'col-local', name: 'LocalTokens', modes: [{modeId: 'm1', name: 'Light'}, {modeId: 'm2', name: 'Dark'}], variableIds: ['v-1']},
  ];
  fx.figma.variables.getLocalVariablesAsync = async () => [
    {id: 'v-1', name: 'color/bg', resolvedType: 'COLOR', variableCollectionId: 'col-local'},
  ];
  const withInv = await fastModule.readFastPage(fx.figma, fx.page);
  assert.deepEqual(withInv.flowStartingPoints, [{nodeId: fx.cardFrame.id, name: 'Main Flow'}]);
  assert.deepEqual(withInv.nodes[0].flowStartingPoints, [{nodeId: fx.cardFrame.id, name: 'Main Flow'}]);
  assert.deepEqual(withInv.document_inventory, {
    styles: [
      {id: 'S:p1', type: 'PAINT', name: 'Brand/Primary'},
      {id: 'S:t1', type: 'TEXT', name: 'Heading/L'},
      {id: 'S:e1', type: 'EFFECT', name: 'Elevation/1'},
      {id: 'S:g1', type: 'GRID', name: 'Grid/12col'},
    ],
    collections: [{id: 'col-local', name: 'LocalTokens', modeCount: 2, variableIds: ['v-1']}],
    variables: [{id: 'v-1', name: 'color/bg', resolvedType: 'COLOR', variableCollectionId: 'col-local'}],
  });
  const withoutInv = await fastModule.readFastPage(fx.figma, fx.page, {includeLocalInventory: false});
  assert.equal(withoutInv.document_inventory, undefined);

  console.log(`PASS: native_fast_read verified (legacy getters=${legacyStats.totalGetters}, fastPage=${fastStats.totalGetters}, delta1Node=${deltaStats.totalGetters})`);
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
