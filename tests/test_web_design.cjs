const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const { combinedBridgeSource } = require('./helpers/load_bridge.cjs');

const source = combinedBridgeSource(['web_design.js']);
const captureSource = fs.readFileSync(require.resolve('../tools/web_design_capture.js'), 'utf8');
let corruptInstanceLineHeight = false;
let previewExports = [];

let nextId = 1;
// Figma refuses to change words in a font that is not loaded. A new text has Inter Regular.
let loadedFonts = new Set();
const fontKey = font => `${font.family} ${font.style}`;
class MockNode {
  constructor(type) {
    this.id = String(nextId++);
    this.type = type;
    this.name = type;
    this.geometryWrites = 0;
    this._x = 0;
    this._y = 0;
    this.width = 0;
    this.height = 0;
    this.opacity = 1;
    this.isMask = false;
    this.maskType = 'ALPHA';
    this.fills = [];
    this.strokes = [];
    this.children = [];
    this.data = {};
    this.reactions = [];
    Object.defineProperties(this, {
      x: { get: () => this._x, set: value => { if (this.parent?.type === 'INSTANCE') throw Error('relative-transform cannot be overridden in an instance'); this.geometryWrites++; this._x = value; } },
      y: { get: () => this._y, set: value => { if (this.parent?.type === 'INSTANCE') throw Error('relative-transform cannot be overridden in an instance'); this.geometryWrites++; this._y = value; } },
      characters: { get: () => this._characters, set: value => { const font = fontKey(this.fontName || { family: 'Inter', style: 'Regular' }); if (this.type === 'TEXT' && !loadedFonts.has(font)) throw Error(`Cannot write to node with unloaded font "${font}"`); this._characters = value; if (this.type === 'TEXT' && this.textAutoResize === 'WIDTH_AND_HEIGHT') this.width = String(value).length * (this.fontSize || 14) * 0.5; } },
      fontSize: { get: () => this._fontSize, set: value => { this._fontSize = value; if (this.type === 'TEXT' && this.textAutoResize === 'WIDTH_AND_HEIGHT') this.width = String(this._characters || '').length * value * 0.5; } },
      textAutoResize: { get: () => this._textAutoResize, set: value => { this._textAutoResize = value; if (this.type === 'TEXT' && value === 'WIDTH_AND_HEIGHT') this.width = String(this._characters || '').length * (this.fontSize || 14) * 0.5; } },
      layoutSizingHorizontal: { get: () => this._layoutSizingHorizontal, set: value => { if (!this.parent || !this.parent.layoutMode || this.parent.layoutMode === 'NONE') throw Error('layout sizing requires an auto-layout parent'); this._layoutSizingHorizontal = value; } },
      layoutSizingVertical: { get: () => this._layoutSizingVertical, set: value => { if (!this.parent || !this.parent.layoutMode || this.parent.layoutMode === 'NONE') throw Error('layout sizing requires an auto-layout parent'); this._layoutSizingVertical = value; } },
    });
  }
  async exportAsync() {
    return previewExports.shift() || new Uint8Array([0]);
  }
  resize(width, height) { if (this.parent?.type === 'INSTANCE') throw Error('relative-transform cannot be overridden in an instance'); this.geometryWrites++; this.width = width; this.height = height; }
  appendChild(node) {
    if (node.parent) node.parent.children = node.parent.children.filter(child => child !== node);
    node.parent = this;
    if (this.type === 'INSTANCE') node.geometryWrites = 0;
    this.children.push(node);
  }
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this);
    this.parent = null;
  }
  setPluginData(key, value) { this.data[key] = value; }
  getPluginData(key) { return this.data[key] || ''; }
  async setReactionsAsync(value) { this.reactions = structuredClone(value); }
  findAll(predicate) {
    return this.children.flatMap(child => [ ...(predicate(child) ? [child] : []), ...child.findAll(predicate) ]);
  }
  createInstance() {
    const instance = new MockNode('INSTANCE');
    instance._mainComponent = this;
    instance.layoutMode = this.layoutMode;
    instance.primaryAxisAlignItems = this.primaryAxisAlignItems;
    instance.counterAxisAlignItems = this.counterAxisAlignItems;
    for (const key of ['opacity', 'fills', 'strokes', 'strokeWeight', 'cornerRadius', 'visible', 'rotation']) {
      if (this[key] !== undefined) instance[key] = structuredClone(this[key]);
    }
    instance.resize(this.width, this.height);
    for (const child of this.children) instance.appendChild(cloneNode(child));
    return instance;
  }
  get mainComponent() { throw Error('Cannot call with documentAccess: dynamic-page. Use getMainComponentAsync instead.'); }
  async getMainComponentAsync() { return this._mainComponent || null; }
  getRangeFontName() { return this.fontName; }
  getRangeFontSize() { return this.fontSize; }
  getRangeLineHeight() {
    if (corruptInstanceLineHeight && this.parent?.type === 'INSTANCE' && this.lineHeight?.unit === 'PIXELS') {
      return { ...this.lineHeight, value: this.lineHeight.value + 4 };
    }
    return this.lineHeight;
  }
  getRangeLetterSpacing() { return this.letterSpacing; }
  getRangeFills() { return this.fills; }
  get absoluteBoundingBox() { return { x: this.x, y: this.y, width: this.width, height: this.height }; }
}

function cloneNode(original) {
  const copy = new MockNode(original.type);
  for (const key of ['name', 'x', 'y', 'width', 'height', 'opacity', 'fills', 'strokes', 'strokeWeight', 'cornerRadius', 'characters', 'fontName', 'fontSize', 'lineHeight', 'letterSpacing', 'textAlignHorizontal', 'textAlignVertical', 'textAutoResize']) {
    if (original[key] !== undefined) copy[key === 'characters' ? '_characters' : key] = structuredClone(original[key]);
  }
  for (const child of original.children) copy.appendChild(cloneNode(child));
  return copy;
}

function harness(discovery = async () => ({ schema: 'draftmaru-graph-native-discovery-v1' })) {
  nextId = 1;
  loadedFonts = new Set();
  const page = new MockNode('PAGE');
  page.id = '1:1';
  page.flowStartingPoints = [];
  const fonts = [{ fontName: { family: 'Inter', style: 'Regular' } }, { fontName: { family: 'Inter', style: 'Medium' } }];
  const images = [];
  const videos = [];
  const imageSizeReads = [];
  const timeline = [];
  let fontListReads = 0;
  let fontLoads = 0;
  const figma = {
    fileKey: 'file', currentPage: page,
    base64Encode: bytes => Buffer.from(bytes).toString('base64'), base64Decode: text => new Uint8Array(Buffer.from(text, 'base64')),
    createFrame: () => { timeline.push('frame'); return new MockNode('FRAME'); },
    createComponent: () => new MockNode('COMPONENT'),
    createText: () => new MockNode('TEXT'),
    createRectangle: () => new MockNode('RECTANGLE'),
    createNodeFromSvg: () => new MockNode('VECTOR'),
    createImage(bytes) {
      const signature = Array.from(bytes).join(',');
      images.push(signature);
      return { hash: `image-${signature}` };
    },
    async createVideoAsync(bytes) { const video = { hash: `video-${videos.length + 1}` }; videos.push({ bytes: Array.from(bytes), video }); return video; },
    getVideoByHash(hash) { return videos.find(item => item.video.hash === hash)?.video || null; },
    getImageByHash(hash) {
      return { async getSizeAsync() { imageSizeReads.push(hash); timeline.push('image-ready'); return { width: 2, height: 2 }; } };
    },
    async listAvailableFontsAsync() { fontListReads++; return fonts; },
    async loadFontAsync(font) { fontLoads++; loadedFonts.add(fontKey(font)); },
  };
  const context = vm.createContext({ figma, nativeEditScope: () => result.scope?.(), nativeEditDiscovery: discovery, NATIVE_EDIT_SHA256: 'a'.repeat(64), setTimeout, clearTimeout });
  vm.runInContext(source, context);
  const result = { figma, page, fonts, images, videos, imageSizeReads, timeline,
    apply: plan => context.webApply(figma, plan),
    read: plan => context.webRead(figma, plan),
    sceneHash: (node, includeTextStyle = true) => context.webSceneHash(node, includeTextStyle),
    sceneHashLegacy: (node, includeTextStyle = true) => context.webSceneHash(node, includeTextStyle, false),
    counts: () => ({ fontListReads, fontLoads }),
    corruptInstances: value => { corruptInstanceLineHeight = value; } };
  return result;
}

function plan() {
  const imageHash = 'c'.repeat(64);
  const raster = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]).toString('base64');
  return {
    schema: 'draftmaru-native-edit-plan-v1', file_key: 'file', page_id: '1:1',
    web_design: {
      schema: 'draftmaru-web-design-v1', graph_id: 'saas-capture', graph_sha256: 'a'.repeat(64), assets: { [imageHash]: raster },
      screens: [{ id: 'WEB-signup', title: 'Signup', layout: { width: 390, height: 720, background: '#ffffff80' }, elements: [
        { id: 'cta-main', kind: 'component', componentKey: 'primary-button', box: { x: 20, y: 100, width: 240, height: 36 }, props: { labelBox: { x: 32, y: 8, width: 176, height: 20 } }, paint: { background: '#e7000b', borderRadius: 8 }, text: { characters: 'Create an account', fontFamily: 'Inter', fontSize: 14, fontWeight: 500, lineHeight: 20, textAlignHorizontal: 'center', color: '#ffffff' } },
        { id: 'cta-instance', kind: 'component', componentKey: 'primary-button', box: { x: 20, y: 152, width: 190, height: 36 }, props: { labelBox: { x: 12, y: 8, width: 166, height: 20 } }, paint: { background: '#e7000b', borderRadius: 8 }, text: { characters: 'Join now', fontFamily: 'Inter', fontSize: 14, fontWeight: 500, lineHeight: 20, textAlignHorizontal: 'center', color: '#ffffff' } },
        { id: 'logo-a', kind: 'image', box: { x: 20, y: 220, width: 32, height: 32 }, objectFit: 'contain', asset: { sha256: imageHash, mimeType: 'image/png' } },
        { id: 'logo-b', kind: 'image', box: { x: 60, y: 220, width: 32, height: 32 }, objectFit: 'cover', asset: { sha256: imageHash, mimeType: 'image/png' } },
      ] }],
    },
  };
}

function sharedCarouselImagePlan(graphId = 'shared-image-carousel') {
  const value = plan();
  const hash = 'c'.repeat(64);
  value.web_design.graph_id = graphId;
  value.web_design.screens = Array.from({ length: 4 }, (_, index) => ({
    id: `WEB-feature-${index + 1}`,
    title: `Feature ${index + 1}`,
    layout: { width: 390, height: 844, background: '#ffffff' },
    elements: [{
      id: 'feature-image', kind: 'image', componentKey: 'carousel-image-shared', path: [],
      box: { x: 64, y: 200, width: 262, height: 158 }, objectFit: 'cover',
      paint: { borderWidth: 1, borderColor: '#eeeeee', borderRadius: 10, opacity: 0.9,
        effects: [{ type: 'DROP_SHADOW', x: 0, y: 4, blur: 8, spread: 0, color: '#00000033' }] },
      asset: { sha256: hash, mimeType: 'image/png' },
    }],
  }));
  return value;
}

test('graph carousel imports directional editable swipe targets and timeout loop with actual readback', async () => {
  const packet = plan();
  const second = structuredClone(packet.web_design.screens[0]);
  second.id = 'WEB-carousel-2'; second.title = 'Carousel 2';
  packet.web_design.screens.push(second);
  const states = packet.web_design.screens.map((screen, index) => ({id: `slide-${index + 1}`, screenId: screen.id,
    index, railBounds: {x: 64, y: 250, width: 262, height: 120}}));
  const transitions = [];
  for (const [index, state] of states.entries()) {
    const next = states[index + 1]?.id || state.id, previous = states[index - 1]?.id || state.id;
    transitions.push({id: `left-${index}`, from: state.id, trigger: 'swipe_left', to: next});
    transitions.push({id: `right-${index}`, from: state.id, trigger: 'swipe_right', to: previous});
    transitions.push({id: `auto-${index}`, from: state.id, trigger: 'autoplay', to: states[(index + 1) % states.length].id});
  }
  packet.web_design.carousel = {frameKey: 'hero-carousel', states, initialState: states[0].id,
    autoplay: {enabled: true, intervalMs: 3200}, wrap: {manual: false, autoplay: true}, transitions};
  const state = harness();
  const result = await state.apply(packet);
  assert.equal(result.receipt.carousel.status, 'current', JSON.stringify(result.receipt.carousel));
  const first = state.page.children.find(node => node.getPluginData('draftmaru-web-design-id') === `saas-capture/${states[0].screenId}`);
  const left = first.children.find(node => node.getPluginData('draftmaru-carousel-side') === 'left');
  const right = first.children.find(node => node.getPluginData('draftmaru-carousel-side') === 'right');
  assert.deepEqual([left.x, left.y, left.width, left.height], [64, 250, 131, 120]);
  assert.deepEqual([right.x, right.y, right.width, right.height], [195, 250, 131, 120]);
  assert.equal(left.reactions.length, 0);
  assert.equal(right.reactions[0].trigger.type, 'ON_DRAG');
  assert.deepEqual(right.reactions[0].actions[0].transition, {type: 'PUSH', direction: 'LEFT',
    matchLayers: false, easing: {type: 'EASE_OUT'}, duration: 0.3});
  assert.equal(first.reactions[0].trigger.type, 'AFTER_TIMEOUT');
  assert.equal(first.reactions[0].trigger.timeout, 3.2);
  assert.equal(result.receipt.carousel.states[0].hotspots.length, 2);
  // Frames applied by 0.33 carry these literal keys; renaming them would read every existing carousel as changed.
  assert.deepEqual([first.getPluginData('draftmaruCarouselKey'), first.getPluginData('draftmaruCarouselState'),
    left.getPluginData('draftmaru-carousel-hotspot'), left.getPluginData('draftmaru-carousel-side')],
    ['hero-carousel', 'slide-1', 'hero-carousel/slide-1/swipe-left', 'left']);
  assert.ok(state.page.flowStartingPoints.some(start => start.nodeId === first.id));
  const before = first.children.length;
  const repeated = await state.apply(packet);
  assert.equal(first.children.length, before);
  assert.equal(repeated.receipt.carousel.status, 'current');
});

function tabsPlan() {
  const packet = plan();
  const base = packet.web_design.screens[0];
  const tab = (id, y, label) => [
    { id, kind: 'frame', path: [], box: { x: 20, y, width: 300, height: 98 }, paint: { borderWidth: 1, borderColor: '#333333' } },
    { id: id + '-label', kind: 'text', path: [id], box: { x: 36, y: y + 16, width: 200, height: 24 },
      text: { characters: label, fontFamily: 'Inter', fontSize: 16, fontWeight: 500, lineHeight: 24, color: '#ffffff' } },
  ];
  packet.web_design.screens = ['queue.execute()', 'stage.sync()'].map((code, index) => ({ ...structuredClone(base),
    id: `WEB-tabs-${index + 1}`, title: `Tab ${index + 1}`, elements: [...tab('tab-a', 40, 'Simple'), ...tab('tab-b', 146, 'Multi'),
      { id: 'code', kind: 'text', path: [], box: { x: 400, y: 40, width: 300, height: 24 },
        text: { characters: code, fontFamily: 'Inter', fontSize: 14, fontWeight: 400, lineHeight: 20, color: '#ffffff' } }] }));
  packet.web_design.tabs = { frameKey: 'devtool-examples', initialState: 'tab-1',
    states: packet.web_design.screens.map((screen, index) => ({ id: `tab-${index + 1}`, screenId: screen.id, index,
      label: index ? 'Multi' : 'Simple', contentSha256: String(index).repeat(64), capture: { path: 'state.png', sha256: 'c'.repeat(64) } })),
    transitions: [
      { id: 'edge-1', from: 'tab-1', to: 'tab-2', trigger: 'click', controlElementId: 'tab-b', observed: true, evidence: { path: 'a.png', sha256: 'd'.repeat(64) } },
      { id: 'edge-2', from: 'tab-2', to: 'tab-1', trigger: 'click', controlElementId: 'tab-a', observed: true, evidence: { path: 'b.png', sha256: 'e'.repeat(64) } },
    ] };
  return packet;
}

test('observed tab clicks become instant click hotspots over the captured tab boxes', async () => {
  const packet = tabsPlan();
  const h = harness();
  const result = await h.apply(packet);
  assert.equal(result.receipt.tabs.status, 'current', JSON.stringify(result.receipt.tabs));
  const plain = value => JSON.parse(JSON.stringify(value));
  const frame = id => h.page.children.find(node => node.getPluginData('draftmaru-web-design-id') === `saas-capture/${id}`);
  const [first, second] = [frame('WEB-tabs-1'), frame('WEB-tabs-2')];
  const layer = (root, id) => root.findAll(node => node.getPluginData('draftmaru-web-element-id') === id)[0];
  const hotspot = root => root.children.filter(node => node.getPluginData('draftmaru-carousel-hotspot'));
  assert.equal(hotspot(first).length, 1);
  const [toMulti] = hotspot(first), [toSimple] = hotspot(second);
  assert.deepEqual(plain([toMulti.name, toMulti.x, toMulti.y, toMulti.width, toMulti.height, toMulti.opacity, toMulti.fills]),
    ['Click · Multi', 20, 146, 300, 98, 0, []]);
  assert.equal(first.children.at(-1), toMulti);
  assert.deepEqual(plain(toMulti.reactions), [{ trigger: { type: 'ON_CLICK' }, actions: [{ type: 'NODE',
    destinationId: second.id, navigation: 'NAVIGATE', transition: null, resetScrollPosition: true }] }]);
  assert.equal(toSimple.reactions[0].actions[0].destinationId, first.id);
  assert.deepEqual(plain([layer(first, 'tab-a').reactions, layer(first, 'tab-b').reactions, first.reactions]), [[], [], []]);
  assert.equal(toMulti.getPluginData('draftmaru-carousel-side'), '');
  assert.deepEqual(plain(h.page.flowStartingPoints.filter(start => start.nodeId === first.id).map(start => start.name)), ['Tabs · devtool-examples']);
  assert.deepEqual(plain(result.receipt.tabs.states.map(state => [state.title, state.hotspots.map(spot => [spot.input, spot.side ?? null])])),
    [['Simple', [['click', null]]], ['Multi', [['click', null]]]]);
  assert.equal(result.receipt.carousel, undefined);
  assert.equal((await h.apply(packet)).receipt.tabs.status, 'current');
  assert.equal(hotspot(first).length, 1);

  await toMulti.setReactionsAsync([]);
  assert.equal((await h.read(packet)).tabs.states[0].status, 'changed');
  await assert.rejects(h.apply(packet), /Prototype interaction changed on WEB-tabs-1/);
  assert.deepEqual(plain(toMulti.reactions), []);
});

test('tab plans refuse clicks that start outside a captured frame', async () => {
  const packet = tabsPlan();
  packet.web_design.tabs.transitions[0].controlElementId = 'code';
  await assert.rejects(harness().apply(packet), /Invalid graph tabs contract/);
  const offscreen = tabsPlan();
  offscreen.web_design.screens[0].elements[2].box.y = 700;
  await assert.rejects(harness().apply(offscreen), /Invalid graph tabs contract/);
});

function disclosurePlan() {
  const packet = plan();
  const q1 = 'What is PlanHub?';
  const q2 = 'How do I create my first workspace?';
  const chevronSvg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M4 6l4 4 4-4" stroke="#111827" fill="none"/></svg>';
  const faqScreen = (screenId, prefix, openIndex) => {
    const q1CardHeight = openIndex === 0 ? 110 : 54;
    const q2CardHeight = openIndex === 1 ? 110 : 54;
    const y1 = 200;
    const y2 = y1 + q1CardHeight + 12;
    const item = (idx, y, cardHeight, question, answer) => {
      const cardId = `${prefix}-card-${idx}`;
      const triggerId = `${prefix}-trigger-${idx}`;
      const rows = [
        { id: cardId, kind: 'frame', path: [`${prefix}-accordion`], box: { x: 320, y, width: 800, height: cardHeight },
          paint: { borderWidth: 1, borderColor: '#e5e7eb', borderRadius: 8 } },
        { id: triggerId, kind: 'frame', path: [`${prefix}-accordion`, cardId], box: { x: 321, y: y + 1, width: 798, height: 52 } },
        { id: `${triggerId}-question`, kind: 'text', path: [`${prefix}-accordion`, cardId, triggerId],
          box: { x: 337, y: y + 15, width: 420, height: 24 },
          text: { characters: question, fontFamily: 'Inter', fontSize: 16, fontWeight: 500, lineHeight: 24, color: '#111827' } },
        { id: `${triggerId}-chevron`, kind: 'vector', path: [`${prefix}-accordion`, cardId, triggerId],
          box: { x: 1087, y: y + 19, width: 16, height: 16 }, svg: chevronSvg },
      ];
      if (answer) {
        rows.push({ id: `${cardId}-answer`, kind: 'text', path: [`${prefix}-accordion`, cardId],
          box: { x: 337, y: y + 61, width: 766, height: 36 },
          text: { characters: answer, fontFamily: 'Inter', fontSize: 14, fontWeight: 400, lineHeight: 20, color: '#4b5563' } });
      }
      return rows;
    };
    return {
      id: screenId,
      title: openIndex === null ? 'FAQ Closed' : `FAQ ${openIndex + 1}`,
      layout: { width: 1440, height: 900, background: '#ffffff' },
      elements: [
        { id: `${prefix}-accordion`, kind: 'frame', path: [], box: { x: 320, y: 200, width: 800, height: q1CardHeight + 12 + q2CardHeight } },
        ...item(1, y1, q1CardHeight, q1, openIndex === 0 ? 'PlanHub is a workspace for organizing team design handoffs.' : null),
        ...item(2, y2, q2CardHeight, q2, openIndex === 1 ? 'You can create your first workspace from the local dashboard page.' : null),
      ],
    };
  };
  packet.web_design.assets = {};
  packet.web_design.screens = [
    faqScreen('WEB-faq-1', 's1', null),
    faqScreen('WEB-faq-2', 's2', 0),
    faqScreen('WEB-faq-3', 's3', 1),
  ];
  packet.web_design.disclosure = {
    frameKey: 'faq',
    mode: 'single-collapsible',
    items: [q1, q2],
    initialState: 'disclosure-1',
    states: [
      { id: 'disclosure-1', screenId: 'WEB-faq-1', index: 0, label: 'All closed', expandedItem: null,
        answerSha256: null, contentSha256: '0'.repeat(64), capture: { path: 'state-1.png', sha256: 'a'.repeat(64) } },
      { id: 'disclosure-2', screenId: 'WEB-faq-2', index: 1, label: q1, expandedItem: q1,
        answerSha256: '1'.repeat(64), contentSha256: '2'.repeat(64), capture: { path: 'state-2.png', sha256: 'b'.repeat(64) } },
      { id: 'disclosure-3', screenId: 'WEB-faq-3', index: 2, label: q2, expandedItem: q2,
        answerSha256: '3'.repeat(64), contentSha256: '4'.repeat(64), capture: { path: 'state-3.png', sha256: 'c'.repeat(64) } },
    ],
    transitions: [
      { id: 'edge-1', from: 'disclosure-1', to: 'disclosure-2', trigger: 'click', action: 'open',
        itemLabel: q1, autoClosedItem: null, controlElementId: 's1-trigger-1', observed: true, evidence: { path: 'c1.png', sha256: 'd'.repeat(64) } },
      { id: 'edge-2', from: 'disclosure-2', to: 'disclosure-1', trigger: 'click', action: 'close',
        itemLabel: q1, autoClosedItem: null, controlElementId: 's2-trigger-1', observed: true, evidence: { path: 'c2.png', sha256: 'e'.repeat(64) } },
      { id: 'edge-3', from: 'disclosure-2', to: 'disclosure-3', trigger: 'click', action: 'switch',
        itemLabel: q2, autoClosedItem: q1, controlElementId: 's2-trigger-2', observed: true, evidence: { path: 'c3.png', sha256: 'f'.repeat(64) } },
      { id: 'edge-4', from: 'disclosure-3', to: 'disclosure-1', trigger: 'click', action: 'close',
        itemLabel: q2, autoClosedItem: null, controlElementId: 's3-trigger-2', observed: true, evidence: { path: 'c4.png', sha256: '9'.repeat(64) } },
      { id: 'edge-5', from: 'disclosure-1', to: 'disclosure-3', trigger: 'click', action: 'open',
        itemLabel: q2, autoClosedItem: null, controlElementId: 's1-trigger-2', observed: true, evidence: { path: 'c5.png', sha256: '8'.repeat(64) } },
      { id: 'edge-6', from: 'disclosure-3', to: 'disclosure-2', trigger: 'click', action: 'switch',
        itemLabel: q1, autoClosedItem: q2, controlElementId: 's3-trigger-1', observed: true, evidence: { path: 'c6.png', sha256: '7'.repeat(64) } },
    ],
  };
  return packet;
}

test('single-collapsible FAQ disclosure links open, close, and sibling switch hotspots over local trigger headers', async () => {
  const packet = disclosurePlan();
  const h = harness();
  const result = await h.apply(packet);
  assert.equal(result.receipt.disclosure.status, 'current', JSON.stringify(result.receipt.disclosure));
  assert.equal(result.receipt.carousel, undefined);
  assert.equal(result.receipt.tabs, undefined);

  const plain = value => JSON.parse(JSON.stringify(value));
  const frame = id => h.page.children.find(node => node.getPluginData('draftmaru-web-design-id') === `saas-capture/${id}`);
  const [closed, q1Open, q2Open] = [frame('WEB-faq-1'), frame('WEB-faq-2'), frame('WEB-faq-3')];
  const hotspots = root => root.children.filter(node => node.getPluginData('draftmaru-carousel-hotspot'));
  const layer = (root, id) => root.findAll(node => node.getPluginData('draftmaru-web-element-id') === id)[0];

  assert.deepEqual(
    [closed, q1Open, q2Open].map(node => [node.getPluginData('draftmaruDisclosureKey'), node.getPluginData('draftmaruDisclosureState')]),
    [['faq', 'disclosure-1'], ['faq', 'disclosure-2'], ['faq', 'disclosure-3']],
  );
  assert.deepEqual(plain(h.page.flowStartingPoints), [{ nodeId: closed.id, name: 'FAQ · faq' }]);

  // Verify hotspots use the 798x52 local trigger header box rather than the 800x110 expanded item card.
  assert.equal(layer(q1Open, 's2-card-1').width, 800);
  assert.equal(layer(q1Open, 's2-card-1').height, 110);
  assert.deepEqual(
    plain(hotspots(closed).map(spot => [spot.name, spot.x, spot.y, spot.width, spot.height, spot.opacity, spot.fills,
      spot.getPluginData('draftmaru-carousel-hotspot'), spot.getPluginData('draftmaru-carousel-side'),
      spot.reactions[0].trigger.type, spot.reactions[0].actions[0].destinationId, spot.reactions[0].actions[0].transition])),
    [
      ['Open · What is PlanHub?', 321, 201, 798, 52, 0, [], 'faq/disclosure-1/edge-1', '', 'ON_CLICK', q1Open.id, null],
      ['Open · How do I create my first workspace?', 321, 267, 798, 52, 0, [], 'faq/disclosure-1/edge-5', '', 'ON_CLICK', q2Open.id, null],
    ],
  );
  assert.deepEqual(
    plain(hotspots(q1Open).map(spot => [spot.name, spot.x, spot.y, spot.width, spot.height, spot.reactions[0].actions[0].destinationId])),
    [
      ['Close · What is PlanHub?', 321, 201, 798, 52, closed.id],
      ['Switch · How do I create my first workspace?', 321, 323, 798, 52, q2Open.id],
    ],
  );
  assert.deepEqual(
    plain(hotspots(q2Open).map(spot => [spot.name, spot.x, spot.y, spot.width, spot.height, spot.reactions[0].actions[0].destinationId])),
    [
      ['Close · How do I create my first workspace?', 321, 267, 798, 52, closed.id],
      ['Switch · What is PlanHub?', 321, 201, 798, 52, q1Open.id],
    ],
  );

  // Underlying question text, answer text, chevron vector, and nested frames stay editable with zero reactions.
  for (const root of [closed, q1Open, q2Open]) {
    assert.equal(root.reactions.length, 0);
    const contentNodes = root.findAll(node => !node.getPluginData('draftmaru-carousel-hotspot'));
    assert.ok(contentNodes.some(node => node.type === 'TEXT'));
    assert.ok(contentNodes.some(node => node.type === 'VECTOR'));
    assert.ok(contentNodes.some(node => node.type === 'FRAME'));
    assert.ok(contentNodes.every(node => node.reactions.length === 0));
  }
  assert.equal(layer(q1Open, 's2-card-1-answer').characters, 'PlanHub is a workspace for organizing team design handoffs.');
  assert.equal(layer(closed, 's1-card-1-answer'), undefined);

  // Idempotent read and re-apply.
  const readback = await h.read(packet);
  assert.equal(readback.disclosure.status, 'current');
  assert.deepEqual(readback.disclosure.states.map(state => state.title), ['All closed', 'What is PlanHub?', 'How do I create my first workspace?']);
  const reapplied = await h.apply(packet);
  assert.equal(reapplied.receipt.disclosure.status, 'current');
  assert.ok(reapplied.receipt.screens.every(screen => screen.reused));
  assert.equal(hotspots(q1Open).length, 2);

  // User-edited prototype reaction on an existing state frame is preserved on re-apply.
  const closeSpot = hotspots(q1Open)[0];
  await closeSpot.setReactionsAsync([]);
  assert.equal((await h.read(packet)).disclosure.states[1].status, 'changed');
  await assert.rejects(h.apply(packet), /Prototype interaction changed on WEB-faq-2/);
  assert.deepEqual(plain(closeSpot.reactions), []);

  // User-edited text on an existing state frame is also preserved on re-apply.
  const h2 = harness();
  await h2.apply(packet);
  const editedAnswer = h2.page.children
    .find(node => node.getPluginData('draftmaru-web-design-id') === 'saas-capture/WEB-faq-2')
    .findAll(node => node.getPluginData('draftmaru-web-element-id') === 's2-card-1-answer')[0];
  editedAnswer.characters = 'User customized FAQ answer';
  assert.equal((await h2.read(packet)).screens[1].status, 'changed');
  await assert.rejects(h2.apply(packet), /Owned frame WEB-faq-2 changed; preserving its current editable scene/);
  assert.equal(editedAnswer.characters, 'User customized FAQ answer');
});

test('disclosure validation rejects combined interactions, action mismatches, non-frame controls, and unreachable states', async () => {
  const combined = disclosurePlan();
  combined.web_design.tabs = tabsPlan().web_design.tabs;
  await assert.rejects(harness().apply(combined), /One observed interaction per web design plan/);

  const badSwitch = disclosurePlan();
  badSwitch.web_design.disclosure.transitions[2].autoClosedItem = null;
  await assert.rejects(harness().apply(badSwitch), /Invalid graph disclosure contract/);

  const badOpen = disclosurePlan();
  badOpen.web_design.disclosure.transitions[0].action = 'switch';
  badOpen.web_design.disclosure.transitions[0].autoClosedItem = 'What is PlanHub?';
  await assert.rejects(harness().apply(badOpen), /Invalid graph disclosure contract/);

  const badAnswerHash = disclosurePlan();
  badAnswerHash.web_design.disclosure.states[0].answerSha256 = 'a'.repeat(64);
  await assert.rejects(harness().apply(badAnswerHash), /Invalid graph disclosure contract/);

  const duplicateExpanded = disclosurePlan();
  duplicateExpanded.web_design.disclosure.states[2].expandedItem = 'What is PlanHub?';
  duplicateExpanded.web_design.disclosure.states[2].label = 'What is PlanHub?';
  await assert.rejects(harness().apply(duplicateExpanded), /Invalid graph disclosure contract/);

  const nonFrameControl = disclosurePlan();
  nonFrameControl.web_design.disclosure.transitions[0].controlElementId = 's1-trigger-1-question';
  await assert.rejects(harness().apply(nonFrameControl), /Invalid graph disclosure contract/);

  const duplicateItemClick = disclosurePlan();
  duplicateItemClick.web_design.disclosure.transitions.push({
    id: 'edge-dup', from: 'disclosure-1', to: 'disclosure-2', trigger: 'click', action: 'open',
    itemLabel: 'What is PlanHub?', autoClosedItem: null, controlElementId: 's1-accordion', observed: true,
  });
  await assert.rejects(harness().apply(duplicateItemClick), /Invalid graph disclosure contract/);

  const unreachable = disclosurePlan();
  unreachable.web_design.disclosure.transitions = unreachable.web_design.disclosure.transitions.slice(0, 2);
  await assert.rejects(harness().apply(unreachable), /Invalid graph disclosure contract/);
});

test('public webApply entrypoint rejects a 4-state disclosure plan with a disconnected sibling cycle', async () => {
  const q1 = 'What is PlanHub?';
  const q2 = 'How do I create my first workspace?';
  const q3 = 'How does PlanHub sync?';
  const disconnectedCycle = disclosurePlan();
  disconnectedCycle.web_design.screens[2].elements.push(
    { id: 's3-trigger-3', kind: 'frame', path: ['s3-accordion'], box: { x: 321, y: 400, width: 798, height: 52 } },
  );
  disconnectedCycle.web_design.screens.push({
    id: 'WEB-faq-4',
    title: 'FAQ 4',
    layout: { width: 1440, height: 900, background: '#ffffff' },
    elements: [
      { id: 's4-accordion', kind: 'frame', path: [], box: { x: 320, y: 200, width: 800, height: 260 } },
      { id: 's4-trigger-1', kind: 'frame', path: ['s4-accordion'], box: { x: 321, y: 201, width: 798, height: 52 } },
      { id: 's4-trigger-2', kind: 'frame', path: ['s4-accordion'], box: { x: 321, y: 267, width: 798, height: 52 } },
      { id: 's4-trigger-3', kind: 'frame', path: ['s4-accordion'], box: { x: 321, y: 333, width: 798, height: 52 } },
    ],
  });
  disconnectedCycle.web_design.disclosure = {
    frameKey: 'faq',
    mode: 'single-collapsible',
    items: [q1, q2, q3],
    initialState: 'disclosure-1',
    states: [
      { id: 'disclosure-1', screenId: 'WEB-faq-1', index: 0, label: 'All closed', expandedItem: null,
        answerSha256: null, contentSha256: '0'.repeat(64), capture: { path: 'state-1.png', sha256: 'a'.repeat(64) } },
      { id: 'disclosure-2', screenId: 'WEB-faq-2', index: 1, label: q1, expandedItem: q1,
        answerSha256: '1'.repeat(64), contentSha256: '2'.repeat(64), capture: { path: 'state-2.png', sha256: 'b'.repeat(64) } },
      { id: 'disclosure-3', screenId: 'WEB-faq-3', index: 2, label: q2, expandedItem: q2,
        answerSha256: '3'.repeat(64), contentSha256: '4'.repeat(64), capture: { path: 'state-3.png', sha256: 'c'.repeat(64) } },
      { id: 'disclosure-4', screenId: 'WEB-faq-4', index: 3, label: q3, expandedItem: q3,
        answerSha256: '5'.repeat(64), contentSha256: '6'.repeat(64), capture: { path: 'state-4.png', sha256: 'd'.repeat(64) } },
    ],
    transitions: [
      { id: 'edge-1', from: 'disclosure-1', to: 'disclosure-2', trigger: 'click', action: 'open',
        itemLabel: q1, autoClosedItem: null, controlElementId: 's1-trigger-1', observed: true, evidence: { path: 'c1.png', sha256: 'd'.repeat(64) } },
      { id: 'edge-2', from: 'disclosure-2', to: 'disclosure-1', trigger: 'click', action: 'close',
        itemLabel: q1, autoClosedItem: null, controlElementId: 's2-trigger-1', observed: true, evidence: { path: 'c2.png', sha256: 'e'.repeat(64) } },
      { id: 'edge-3', from: 'disclosure-3', to: 'disclosure-4', trigger: 'click', action: 'switch',
        itemLabel: q3, autoClosedItem: q2, controlElementId: 's3-trigger-3', observed: true, evidence: { path: 'c3.png', sha256: 'f'.repeat(64) } },
      { id: 'edge-4', from: 'disclosure-4', to: 'disclosure-3', trigger: 'click', action: 'switch',
        itemLabel: q2, autoClosedItem: q3, controlElementId: 's4-trigger-2', observed: true, evidence: { path: 'c4.png', sha256: '9'.repeat(64) } },
    ],
  };
  const h = harness();
  await assert.rejects(h.apply(disconnectedCycle), /Invalid graph disclosure contract/);
  assert.equal(h.page.children.length, 0);
});

test('disclosure triggers with aria-expanded capture as local frames while normal buttons remain components', () => {
  const triggerRect = { x: 321, y: 201, width: 798, height: 52 };
  const labelRect = { x: 337, y: 215, width: 160, height: 24 };
  const ctaRect = { x: 321, y: 300, width: 140, height: 40 };
  const baseStyle = { display: 'flex', visibility: 'visible', opacity: '1', backgroundColor: 'rgba(0, 0, 0, 0)',
    backgroundImage: 'none', borderTopWidth: '0px', borderTopStyle: 'none', borderTopLeftRadius: '0px',
    borderTopColor: 'rgb(0,0,0)', fontFamily: 'Inter', fontWeight: '500', fontSize: '16px', lineHeight: '24px',
    textAlign: 'left', color: 'rgb(17, 24, 39)', overflowX: 'visible', overflowY: 'visible',
    maskImage: 'none', filter: 'none', boxShadow: 'none' };
  const questionText = { nodeType: 3, textContent: 'What is PlanHub?' };
  const trigger = { nodeType: 1, tagName: 'BUTTON', textContent: 'What is PlanHub?', children: [], childNodes: [questionText],
    getClientRects: () => [triggerRect], getBoundingClientRect: () => triggerRect, querySelector: () => null,
    hasAttribute: name => name === 'aria-expanded', getAttribute: name => name === 'aria-expanded' ? 'false' : null };
  const cta = { nodeType: 1, tagName: 'BUTTON', textContent: 'Get started', children: [], childNodes: [{ nodeType: 3, textContent: 'Get started' }],
    getClientRects: () => [ctaRect], getBoundingClientRect: () => ctaRect, querySelector: () => null,
    hasAttribute: () => false, getAttribute: () => null };
  const body = { tagName: 'BODY', textContent: '', childNodes: [trigger, cta], children: [trigger, cta],
    getAttribute: () => null, hasAttribute: () => false,
    getBoundingClientRect: () => ({ x: 0, y: 0, width: 1440, height: 900 }), getClientRects: () => [] };
  const document = { body, documentElement: { clientWidth: 1440, scrollHeight: 900 }, title: 'FAQ capture',
    createRange() {
      let node;
      return {
        selectNodeContents(target) { node = target; },
        setStart(target) { node = target; },
        setEnd() {},
        getClientRects: () => [node === questionText ? labelRect : ctaRect],
        getBoundingClientRect: () => (node === questionText ? labelRect : { x: 333, y: 308, width: 116, height: 24 }),
      };
    } };
  const context = vm.createContext({ document, location: { origin: 'http://127.0.0.1:8874', pathname: '/' },
    innerHeight: 900, innerWidth: 1440, scrollX: 0, scrollY: 0,
    getComputedStyle: element => element === cta ? { ...baseStyle, backgroundColor: 'rgb(17, 24, 39)', color: 'rgb(255, 255, 255)' } : baseStyle });
  vm.runInContext(captureSource, context);
  const captured = JSON.parse(JSON.stringify(context.captureWebDesign({ screenId: 'WEB-faq-capture' })));
  const triggerFrame = captured.screen.elements.find(el => el.kind === 'frame' && el.box.width === 798 && el.box.height === 52);
  assert.ok(triggerFrame, 'unstyled aria-expanded button must emit a local trigger frame');
  const triggerText = captured.screen.elements.find(el => el.kind === 'text' && el.text.characters === 'What is PlanHub?');
  assert.deepEqual(triggerText.path, [triggerFrame.id]);
  const normalButton = captured.screen.elements.find(el => el.kind === 'component');
  assert.equal(normalButton.componentKey, 'control-button');
  assert.equal(normalButton.text.characters, 'Get started');
});

function legacyImportedFrame(harnessState, sourcePlan, nativeFont = { family: 'Inter', style: 'Medium' }) {
  const screen = sourcePlan.web_design.screens[0];
  const page = harnessState.page;
  loadedFonts.add('Inter Regular');
  const root = new MockNode('FRAME');
  root.name = screen.title;
  root.resize(screen.layout.width, screen.layout.height);
  root.layoutMode = 'NONE';
  root.clipsContent = true;
  root.fills = [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 }, opacity: 128 / 255 }];
  root.setPluginData('draftmaru-web-design-id', `${sourcePlan.web_design.graph_id}/${screen.id}`);
  root.setPluginData('draftmaru-web-design-sha256', sourcePlan.web_design.graph_sha256);
  const elements = screen.elements.filter(element => element.kind === 'component');
  const main = new MockNode('COMPONENT');
  main.name = 'Legacy component main';
  main.resize(elements[0].box.width, elements[0].box.height);
  main.layoutMode = 'HORIZONTAL';
  main.primaryAxisAlignItems = 'CENTER';
  main.counterAxisAlignItems = 'CENTER';
  main.setPluginData('draftmaru-web-element-id', elements[0].id);
  const mainLabel = new MockNode('TEXT');
  mainLabel.name = 'label';
  mainLabel.characters = elements[0].text.characters;
  mainLabel.fontName = nativeFont;
  mainLabel.fontSize = elements[0].text.fontSize;
  mainLabel.lineHeight = { unit: 'PIXELS', value: 20 };
  mainLabel.letterSpacing = { unit: 'PIXELS', value: 0 };
  mainLabel.textAlignHorizontal = 'CENTER';
  mainLabel.textAutoResize = 'WIDTH_AND_HEIGHT';
  mainLabel.fills = [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 }, opacity: 1 }];
  main.appendChild(mainLabel);
  root.appendChild(main);

  const instance = new MockNode('INSTANCE');
  instance.name = 'Legacy component instance';
  instance._mainComponent = main;
  instance.resize(elements[1].box.width, elements[1].box.height);
  instance.setPluginData('draftmaru-web-component-main-id', main.id);
  instance.setPluginData('draftmaru-web-element-id', elements[1].id);
  const instanceLabel = new MockNode('TEXT');
  instanceLabel.name = 'label';
  instanceLabel.characters = elements[1].text.characters;
  instanceLabel.fontName = nativeFont;
  instanceLabel.fontSize = elements[1].text.fontSize;
  instanceLabel.lineHeight = { unit: 'PIXELS', value: 20 };
  instanceLabel.letterSpacing = { unit: 'PIXELS', value: 0 };
  instanceLabel.textAlignHorizontal = 'CENTER';
  instanceLabel.textAutoResize = 'WIDTH_AND_HEIGHT';
  instanceLabel.fills = [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 }, opacity: 1 }];
  instance.appendChild(instanceLabel);
  root.appendChild(instance);
  page.appendChild(root);
  root.setPluginData('draftmaru-web-scene-fingerprint', harnessState.sceneHashLegacy(root, false));
  return root;
}

test('repeated native components retain the main label and override different instance text', async () => {
  corruptInstanceLineHeight = false;
  const h = harness();
  const result = await h.apply(plan());
  const root = h.page.children[0];
  const main = root.children.find(node => node.type === 'COMPONENT');
  const instance = root.children.find(node => node.type === 'INSTANCE');
  assert.equal(main.findAll(node => node.type === 'TEXT').length, 1);
  assert.equal(main.findAll(node => node.type === 'TEXT')[0].characters, 'Create an account');
  assert.equal(main.layoutMode, 'HORIZONTAL');
  assert.equal(main.primaryAxisAlignItems, 'CENTER');
  assert.equal(instance.findAll(node => node.type === 'TEXT').length, 1);
  assert.equal(instance.findAll(node => node.type === 'TEXT')[0].characters, 'Join now');
  assert.equal(instance.findAll(node => node.type === 'TEXT')[0].x, main.findAll(node => node.type === 'TEXT')[0].x);
  assert.equal(instance.findAll(node => node.type === 'TEXT')[0].width, 'Join now'.length * 7);
  assert.equal(instance.findAll(node => node.type === 'TEXT')[0].geometryWrites, 0);
  assert.equal(root.fills[0].opacity, 128 / 255);
  assert.equal(result.receipt.screens[0].editable_node_count, 6);
  assert.equal(h.images.length, 1);
  assert.equal(h.imageSizeReads.length, 1);
  assert.ok(h.timeline.indexOf('image-ready') < h.timeline.indexOf('frame'));
  const nativeImages = root.children.filter(node => node.fills?.[0]?.type === 'IMAGE');
  assert.equal(nativeImages.length, 2);
  assert.equal(nativeImages[0].fills[0].imageHash, nativeImages[1].fills[0].imageHash);
  assert.equal(nativeImages[0].fills[0].scaleMode, 'FIT');
  assert.equal(nativeImages[1].fills[0].scaleMode, 'FILL');
  const fontsReadBeforeReuse = h.counts().fontListReads;
  assert.equal((await h.apply(plan())).receipt.screens[0].reused, true);
  assert.equal(h.counts().fontListReads, fontsReadBeforeReuse);
  assert.equal(h.images.length, 1);
  instance.findAll(node => node.type === 'TEXT')[0].characters = 'User edit';
  await assert.rejects(() => h.apply(plan()), /changed/);
  assert.equal(h.page.children.length, 1);
});

test('gaps share one marked component across imports, stay recognizable when small, and keep a repeat unchanged', async () => {
  corruptInstanceLineHeight = false;
  const h = harness();
  const withGaps = (graph, ...boxes) => {
    const data = plan();
    Object.assign(data.web_design, { graph_id: graph, graph_sha256: String(boxes.length).repeat(64) });
    data.web_design.screens[0].elements.push(...boxes.map(([width, height], index) => ({ id: 'gap-' + index, kind: 'annotation', path: [], box: { x: 0, y: 0, width, height }, label: 'embedded page (iframe)' })));
    return data;
  };
  const marks = () => h.page.findAll(node => node.getPluginData('draftmaru-web-gap'));
  const label = node => node.findAll(child => child.type === 'TEXT')[0];
  const result = await h.apply(withGaps('gaps', [250, 40], [90, 40], [16, 16]));
  assert.deepEqual(marks().map(node => node.type), ['COMPONENT', 'INSTANCE', 'INSTANCE']);
  assert.deepEqual(marks().map(node => [label(node).visible, label(node).characters]), [[true, 'Not imported: embedded page (iframe)'], [true, 'Not imported'], [false, 'Not imported']]);
  assert.deepEqual(marks().map(node => [node.width, node.height, node.name]), [[250, 40], [90, 40], [16, 16]].map(([width, height], index) => [width, height, `Not imported: embedded page (iframe) · gap-${index}`]));
  assert.ok(marks()[0].fills[0].opacity < 1, 'the page stays visible under an unseen overlay');
  assert.deepEqual(JSON.parse(JSON.stringify(result.receipt.screens[0].unsupported)), marks().map((node, index) => ({ element_id: 'gap-' + index, label: 'embedded page (iframe)', node_id: node.id })));
  assert.equal((await h.apply(withGaps('gaps', [250, 40], [90, 40], [16, 16]))).receipt.screens[0].reused, true);
  await h.apply(withGaps('more-gaps', [90, 40]));
  assert.deepEqual(marks().map(node => node.type), ['COMPONENT', 'INSTANCE', 'INSTANCE', 'INSTANCE']);
  // The user filled the first place and deleted its mark. Later imports still work, and get a new main.
  marks()[0].remove();
  await h.apply(withGaps('last-gaps', [250, 40], [90, 40]));
  assert.deepEqual(marks().map(node => node.type), ['INSTANCE', 'INSTANCE', 'INSTANCE', 'COMPONENT', 'INSTANCE']);
});

test('component family separates materially different native line heights', async () => {
  corruptInstanceLineHeight = false;
  const h = harness();
  const data = plan();
  data.web_design.screens[0].elements[1].text.lineHeight = 24;
  const result = await h.apply(data);
  const root = h.page.children[0];
  const mains = root.children.filter(node => node.type === 'COMPONENT');
  assert.equal(mains.length, 2);
  assert.equal(root.children.some(node => node.type === 'INSTANCE'), false);
  assert.deepEqual(mains.map(node => node.findAll(child => child.type === 'TEXT')[0].lineHeight.value).sort(), [20, 24]);
  assert.equal(result.receipt.screens[0].editable_node_count > 0, true);
});

test('identical pinned images share one native main across screen frames and survive a fresh graph identity', async () => {
  const h = harness();
  const legacy = plan();
  const legacyResult = await h.apply(legacy);
  const legacyFrame = h.page.children.find(node => node.id === legacyResult.receipt.screens[0].frame_id);
  const oldImage = legacyFrame.findAll(node => node.getPluginData('draftmaru-web-element-id') === 'logo-a')[0];
  assert.equal(oldImage.type, 'RECTANGLE');

  const imagesBeforeComponentizedGraph = h.images.length;
  const componentized = sharedCarouselImagePlan('shared-image-carousel-v2');
  const result = await h.apply(componentized);
  const frames = result.receipt.screens.map(screen => h.page.children.find(node => node.id === screen.frame_id));
  const imageNodes = frames.map(frame => frame.findAll(node => node.getPluginData('draftmaru-web-element-id') === 'feature-image')[0]);
  assert.equal(imageNodes.map(node => node.type).join(','), 'COMPONENT,INSTANCE,INSTANCE,INSTANCE');
  const main = imageNodes[0];
  assert.equal(imageNodes.slice(1).map(node => node.getPluginData('draftmaru-web-component-main-id')).join(','),
    [main.id, main.id, main.id].join(','));
  for (const instance of imageNodes.slice(1)) {
    assert.equal((await instance.getMainComponentAsync()).id, main.id);
    assert.equal(instance.getPluginData('draftmaru-web-image-component-key'), 'carousel-image-shared');
    assert.equal(JSON.stringify(instance.fills), JSON.stringify(main.fills));
    assert.equal(instance.cornerRadius, main.cornerRadius);
    assert.equal(instance.opacity, main.opacity);
  }
  assert.equal(h.images.length - imagesBeforeComponentizedGraph, 1);
  assert.equal(result.receipt.screens[1].component_mains[0].main_id, main.id);
  assert.equal(h.page.children.includes(legacyFrame), true);
  assert.equal(legacyFrame.findAll(node => node.getPluginData('draftmaru-web-element-id') === 'logo-a')[0], oldImage);
  assert.equal((await h.apply(componentized)).receipt.screens.every(screen => screen.reused), true);
  assert.equal(h.page.children.filter(node => node.getPluginData('draftmaru-web-design-id')?.startsWith('shared-image-carousel-v2/')).length, 4);
});

test('shared image identity rejects a changed appearance before native writes', async () => {
  const h = harness();
  const data = sharedCarouselImagePlan();
  data.web_design.screens[3].elements[0].paint.opacity = 0.8;
  await assert.rejects(() => h.apply(data), /Incompatible shared image family/);
  assert.equal(h.page.children.length, 0);
});

test('failed shared image import removes its new main and screen instances', async () => {
  const h = harness(() => { throw Error('readback failed'); });
  await assert.rejects(() => h.apply(sharedCarouselImagePlan()), /readback failed/);
  assert.equal(h.page.children.length, 0);
});

test('reused component instance text style is checked before accepting the screen', async () => {
  const h = harness();
  h.corruptInstances(true);
  await assert.rejects(() => h.apply(plan()), /line height differs from the captured typography/);
  assert.equal(h.page.children.length, 0);
  corruptInstanceLineHeight = false;
});

test('v0.30 scene fingerprint compatibility rejects legacy or newly edited mask state', async () => {
  const h = harness();
  const sourcePlan = plan();
  const legacy = legacyImportedFrame(h, sourcePlan);
  assert.equal((await h.read(sourcePlan)).screens[0].status, 'current');
  const addedMask = new MockNode('RECTANGLE');
  addedMask.isMask = true;
  legacy.appendChild(addedMask);
  assert.equal((await h.read(sourcePlan)).screens[0].status, 'changed');

  const current = harness();
  const currentPlan = plan();
  await current.apply(currentPlan);
  const root = current.page.children[0];
  assert.equal(root.getPluginData('draftmaru-web-scene-version'), '3');
  root.maskType = 'VECTOR';
  assert.equal((await current.read(currentPlan)).screens[0].status, 'changed');
  root.setPluginData('draftmaru-web-scene-version', '');
  assert.equal((await current.read(currentPlan)).screens[0].status, 'changed');
});

test('legacy reused components with canonical line-height drift are changed and preserved', async () => {
  const h = harness();
  const data = plan();
  data.web_design.screens[0].elements[1].text.lineHeight = 24;
  const legacy = legacyImportedFrame(h, data);
  const read = await h.read(data);
  assert.equal(read.screens[0].status, 'changed');
  assert.match(read.screens[0].error, /line height differs.*new graph ID/i);
  await assert.rejects(() => h.apply(data), /new graph ID.*line height differs/i);
  assert.equal(h.page.children.length, 1);
  assert.equal(h.page.children[0], legacy);
  assert.equal(legacy.findAll(node => node.type === 'TEXT')[1].lineHeight.value, 20);
});

test('legacy font-family aliases verify without loading font files', async () => {
  const h = harness();
  h.fonts.push({ fontName: { family: 'Geist', style: 'Medium' } });
  const data = plan();
  for (const element of data.web_design.screens[0].elements.filter(row => row.kind === 'component')) {
    element.text.fontFamily = 'Geist Sans';
  }
  legacyImportedFrame(h, data, { family: 'Geist', style: 'Medium' });
  const result = await h.read(data);
  assert.equal(result.screens[0].status, 'current');
  assert.equal(h.counts().fontLoads, 0);
  assert.equal(h.counts().fontListReads, 1);
});

test('failed scoped readback rolls back only this transaction’s unchanged nodes', async () => {
  const h = harness(async () => { throw Error('readback failed'); });
  await assert.rejects(() => h.apply(plan()), /readback failed/);
  assert.equal(h.page.children.length, 0);
});

test('radial gradient capture becomes a native paint and survives readback', async () => {
  const h = harness();
  const data = plan();
  data.web_design.screens[0].elements.push({
    id: 'hero-glow', kind: 'frame', path: [], box: { x: 0, y: 270, width: 390, height: 180 },
    paint: { radialGradient: { centerX: 0.5, centerY: 0.2, stops: [
      { position: 0, color: '#65aaffcc' }, { position: 1, color: '#ffffff00' },
    ] } },
  });
  const receipt = await h.apply(data);
  const root = h.page.children[0];
  const glow = root.children.find(node => node.getPluginData('draftmaru-web-element-id') === 'hero-glow');
  assert.equal(glow.fills[0].type, 'GRADIENT_RADIAL');
  assert.equal(glow.fills[0].gradientStops.length, 2);
  assert.equal(glow.fills[0].gradientStops[0].color.a, 0xcc / 255);
  assert.equal(receipt.receipt.screens[0].gradients[0].element_id, 'hero-glow');
});

test('gradients lie above the background color, stay out of pictures and give each shape its own component', async () => {
  const h = harness(), data = plan(), stops = [{ position: 0, color: '#ff0000' }, { position: 1, color: '#0000ff' }];
  const radialGradient = { centerX: 0.5, centerY: 0.5, stops }, linearGradient = { angle: 135, stops };
  const button = (id, y, width) => ({ id, kind: 'component', path: [], box: { x: 0, y, width, height: 34 }, componentKey: 'control-link', paint: { linearGradient },
    text: { characters: id, fontFamily: 'Inter', fontWeight: 400, fontSize: 16, lineHeight: 20, textAlignHorizontal: 'center', color: '#ffffff' },
    props: { label: id, labelBox: { x: 4, y: 7, width: 20, height: 20 } } });
  data.web_design.screens[0].elements.push(
    { id: 'glow', kind: 'frame', path: [], box: { x: 0, y: 270, width: 390, height: 40 }, paint: { background: '#ffffff', radialGradient } },
    { id: 'shape', kind: 'vector', path: [], box: { x: 0, y: 320, width: 10, height: 10 }, paint: { linearGradient },
      svg: '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10"><path d="M0 0h9v9z"/></svg>' },
    button('narrow', 340, 45), button('wide', 380, 300));
  const receipt = await h.apply(data), nodes = h.page.children[0].findAll(() => true);
  const find = id => nodes.find(node => node.getPluginData('draftmaru-web-element-id') === id);
  assert.deepEqual([...find('glow').fills.map(fill => fill.type)], ['SOLID', 'GRADIENT_RADIAL']);
  assert.deepEqual([...receipt.receipt.screens[0].gradients.map(row => row.element_id)], ['glow', 'narrow', 'wide']);
  assert.notDeepEqual(find('narrow').fills[0].gradientTransform, find('wide').fills[0].gradientTransform);
});

test('a picture that repeats becomes a tiled fill, and values without a form in Figma are refused', async () => {
  const h = harness(), data = plan(), photo = data.web_design.screens[0].elements.find(element => element.kind === 'image');
  Object.assign(photo, { objectFit: 'tile', tileScale: 0.5 });
  await h.apply(data);
  const node = h.page.children[0].findAll(() => true).find(item => item.getPluginData('draftmaru-web-element-id') === photo.id);
  assert.deepEqual([node.fills[0].scaleMode, node.fills[0].scalingFactor], ['TILE', 0.5]);
  const stops = [{ position: 0, color: '#ff0000' }, { position: 1, color: '#0000ff' }];
  for (const [change, words] of [[{ tileScale: 0 }, /object fit/], [{ objectFit: 'cover' }, /object fit/], [{ turn: [1, 0, 0] }, /turned image/], [{ paint: { blendMode: 'DISSOLVE' } }, /blend mode/],
    [{ paint: { radialGradient: { centerX: 0, centerY: 0, radiusX: 0, radiusY: 1, stops } } }, /radii/]]) {
    const wrong = plan(), target = wrong.web_design.screens[0].elements.find(element => element.kind === 'image');
    Object.assign(target, { objectFit: 'tile', tileScale: 0.5 }, change);
    await assert.rejects(harness().apply(wrong), words);
  }
});

test('CSSOM radial gradients without an explicit center keep their rendered solid stops', () => {
  const rect = { x: 0, y: 0, width: 341, height: 150 };
  const style = { display: 'block', visibility: 'visible', opacity: '1', backgroundColor: 'rgba(0, 0, 0, 0)',
    backgroundImage: 'radial-gradient(rgb(250, 116, 107) 0%, rgb(168, 74, 240) 55%, rgb(52, 120, 246) 100%)',
    borderTopWidth: '0px', borderTopStyle: 'none', borderTopLeftRadius: '14px', borderTopColor: 'rgb(0, 0, 0)',
    fontFamily: 'Arial', fontWeight: '400', fontSize: '16px', lineHeight: '19px', textAlign: 'left', color: 'rgb(0,0,0)',
    overflowX: 'visible', overflowY: 'visible', maskImage: 'none', filter: 'none', boxShadow: 'none' };
  const body = { tagName: 'MAIN', textContent: '', children: [], childNodes: [], getBoundingClientRect: () => rect,
    getClientRects: () => [rect], getAttribute: () => null };
  const document = { body, documentElement: { clientWidth: 341, scrollHeight: 150 }, title: 'CSSOM radial' };
  const context = vm.createContext({ document, location: { origin: 'http://localhost:3000', pathname: '/' },
    innerHeight: 150, innerWidth: 341, scrollX: 0, scrollY: 0, getComputedStyle: el => el === body ? style : { ...style, backgroundImage: 'none' } });
  vm.runInContext(captureSource, context);
  const captured = JSON.parse(JSON.stringify(context.captureWebDesign({ screenId: 'WEB-cssom-radial' })));
  assert.deepEqual(captured.screen.elements[0].paint.radialGradient, { centerX: 0.5, centerY: 0.5, stops: [
    { position: 0, color: '#fa746b' }, { position: 0.55, color: '#a84af0' }, { position: 1, color: '#3478f6' },
  ] });
  assert.equal(captured.limitations.includes('background image or unsupported gradient'), false);
});

test('bounded native shadow and blur effects survive editable import', async () => {
  const h = harness();
  const data = plan();
  data.web_design.screens[0].elements.push({ id: 'fx', kind: 'frame', path: [],
    box: { x: 12, y: 260, width: 80, height: 40 }, paint: { background: '#ffffff', effects: [
      { type: 'DROP_SHADOW', x: 0, y: 2, blur: 6, spread: 0, color: '#00000033' },
      { type: 'LAYER_BLUR', radius: 3 },
    ] } });
  await h.apply(data);
  const node = h.page.children[0].children.find(item => item.name === 'frame · fx');
  assert.deepEqual(node.effects.map(effect => effect.type), ['DROP_SHADOW', 'LAYER_BLUR']);
  assert.equal(node.effects[0].color.a, 0x33 / 255);
  assert.equal('opacity' in node.effects[0], false);
  assert.equal(node.effects[0].offset.y, 2);
  assert.equal(node.effects[1].blurType, 'NORMAL');
});

test('image filter effects are retained beside the pinned image fill', async () => {
  const h = harness();
  const data = plan();
  data.web_design.screens[0].elements.push({ id: 'filtered-image', kind: 'image',
    box: { x: 8, y: 265, width: 40, height: 40 }, asset: { sha256: 'c'.repeat(64), mimeType: 'image/png' },
    paint: { effects: [{ type: 'DROP_SHADOW', x: 0, y: 1, blur: 3, spread: 0, color: '#00000044' }] } });
  await h.apply(data);
  const node = h.page.children[0].children.find(item => item.name === 'image · filtered-image');
  assert.equal(node.fills[0].type, 'IMAGE');
  assert.equal(node.effects[0].type, 'DROP_SHADOW');
});

test('linear alpha mask stays a native editable mask sibling inside an owned wrapper', async () => {
  const h = harness();
  const data = plan();
  data.web_design.screens[0].elements.push({ id: 'masked', kind: 'frame', path: [],
    box: { x: 12, y: 260, width: 80, height: 40 }, paint: { background: '#ffffff', alphaMask: {
      angle: 90, stops: [{ position: 0, color: '#00000000' }, { position: 1, color: '#000000ff' }],
    } } });
  await h.apply(data);
  const wrapper = h.page.children[0].children.find(item => item.name === 'Mask wrapper · masked');
  assert.equal(wrapper.children.length, 2);
  assert.equal(wrapper.children[0].isMask, true);
  assert.equal(wrapper.children[0].maskType, 'ALPHA');
  assert.equal(wrapper.children[1].type, 'FRAME');
});

test('intersecting linear and radial CSS masks capture and import as nested native alpha masks', async () => {
  const rect = { x: 20, y: 30, width: 100, height: 60 };
  const style = { display: 'block', visibility: 'visible', opacity: '1', backgroundColor: 'rgb(255, 255, 255)',
    backgroundImage: 'none', borderTopWidth: '0px', borderTopStyle: 'none', borderTopLeftRadius: '0px',
    borderTopColor: 'rgb(0,0,0)', fontFamily: 'Inter', fontWeight: '400', fontSize: '16px', lineHeight: '19px',
    textAlign: 'left', color: 'rgb(0,0,0)', overflowX: 'visible', overflowY: 'visible',
    maskImage: 'radial-gradient(ellipse at 50% 50%, rgba(0, 0, 0, 1) 0%, rgba(0, 0, 0, 0) 100%), linear-gradient(90deg, rgba(0, 0, 0, 1) 0%, rgba(0, 0, 0, 0) 100%)',
    maskComposite: 'intersect', filter: 'none', boxShadow: 'none' };
  const button = { nodeType: 1, tagName: 'BUTTON', textContent: 'Mask', children: [], childNodes: [],
    getClientRects: () => [rect], getBoundingClientRect: () => rect, querySelector: () => null, getAttribute: () => null };
  const body = { tagName: 'BODY', textContent: '', childNodes: [button], children: [button], getAttribute: () => null,
    getBoundingClientRect: () => rect, getClientRects: () => [] };
  const document = { body, documentElement: { clientWidth: 400, scrollHeight: 300 }, title: 'Mask fixture',
    createRange() { return { selectNodeContents() {}, getBoundingClientRect: () => ({ x: 24, y: 44, width: 40, height: 19 }) }; } };
  const context = vm.createContext({ document, location: { origin: 'http://localhost:3000', pathname: '/' },
    innerHeight: 300, innerWidth: 400, scrollX: 0, scrollY: 0,
    getComputedStyle: () => style });
  vm.runInContext(captureSource, context);
  const captured = JSON.parse(JSON.stringify(context.captureWebDesign({ screenId: 'WEB-mask-fixture' })));
  const element = captured.screen.elements.find(item => item.kind === 'component');
  assert.deepEqual(element.paint.alphaMasks.map(mask => mask.kind), ['radial', 'linear']);
  assert.equal(element.paint.alphaMaskComposite, 'intersect');
  const h = harness();
  const data = plan();
  data.web_design.screens[0].elements.push({ id: 'two-masks', kind: 'frame', path: [], box: rect, paint: element.paint });
  await h.apply(data);
  const outer = h.page.children[0].children.find(item => item.name === 'Mask wrapper 2 · two-masks');
  assert.equal(outer.children[0].isMask, true);
  const inner = outer.children[1];
  assert.equal(inner.children[0].isMask, true);
  assert.equal(inner.children[1].type, 'FRAME');
  assert.equal(outer.children[0].fills[0].type, 'GRADIENT_LINEAR');
  assert.equal(inner.children[0].fills[0].type, 'GRADIENT_RADIAL');
});

test('centered circular pixel-stop mask clamps descending stops and normalizes to square corners', async () => {
  const rect = { x: 0, y: 0, width: 800, height: 800 };
  const style = { display: 'block', visibility: 'visible', opacity: '1', backgroundColor: 'rgb(20, 80, 152)',
    backgroundImage: 'none', borderTopWidth: '0px', borderTopStyle: 'none', borderTopLeftRadius: '0px',
    borderTopColor: 'rgb(0,0,0)', fontFamily: 'Inter', fontWeight: '400', fontSize: '16px', lineHeight: '19px',
    textAlign: 'left', color: 'rgb(0,0,0)', overflowX: 'visible', overflowY: 'visible',
    maskImage: 'radial-gradient(circle, rgb(255, 255, 255) 400px, rgba(0, 0, 0, 0) 0px)',
    maskComposite: 'add', maskMode: 'match-source', maskRepeat: 'repeat', maskSize: 'auto', maskPosition: '0% 0%',
    filter: 'none', boxShadow: 'none' };
  const shape = { nodeType: 1, tagName: 'DIV', textContent: '', children: [], childNodes: [],
    getClientRects: () => [rect], getBoundingClientRect: () => rect, querySelector: () => null, getAttribute: () => null };
  const body = { tagName: 'MAIN', textContent: '', children: [shape], childNodes: [shape],
    getBoundingClientRect: () => rect, getClientRects: () => [], getAttribute: () => null };
  const document = { body, documentElement: { clientWidth: 800, scrollHeight: 800 }, title: 'Circle mask fixture' };
  const context = vm.createContext({ document, location: { origin: 'http://localhost:3000', pathname: '/' },
    innerHeight: 800, innerWidth: 800, scrollX: 0, scrollY: 0,
    getComputedStyle: element => element === body ? { ...style, maskImage: 'none', backgroundColor: 'transparent' } : style });
  vm.runInContext(captureSource, context);
  const captured = JSON.parse(JSON.stringify(context.captureWebDesign({ screenId: 'WEB-circle-mask' })));
  const element = captured.screen.elements.find(item => item.paint?.alphaMasks);
  const layer = element.paint.alphaMasks[0];
  const edge = 400 / Math.hypot(400, 400);
  assert.equal(layer.kind, 'radial');
  assert.equal(layer.centerX, 0.5);
  assert.equal(layer.centerY, 0.5);
  assert(Math.abs(layer.stops[0].position - edge) < 1e-12);
  assert.equal(layer.stops[1].position, layer.stops[0].position);
  assert.equal(layer.stops[0].color, '#ffffff');
  assert.equal(layer.stops[1].color, '#00000000');
  assert(!captured.limitations.includes('unsupported CSS mask composition or layer'));
  const h = harness();
  const data = plan();
  data.web_design.screens[0].elements.push({ id: 'circle-mask', kind: 'frame', path: [], box: rect, paint: element.paint });
  await h.apply(data);
  const wrapper = h.page.children[0].children.find(item => item.name === 'Mask wrapper · circle-mask');
  const gradient = wrapper.children[0].fills[0];
  assert.equal(gradient.type, 'GRADIENT_RADIAL');
  assert.equal(gradient.gradientStops[0].position, gradient.gradientStops[1].position);
  assert.deepEqual(gradient.gradientStops.map(stop => stop.color.a), [1, 0]);
});

test('unsupported mask union and partial filter chains are explicitly reported and omitted', () => {
  const rect = { x: 20, y: 30, width: 100, height: 60 };
  const style = { display: 'block', visibility: 'visible', opacity: '1', backgroundColor: 'rgb(255, 255, 255)',
    backgroundImage: 'none', borderTopWidth: '0px', borderTopStyle: 'none', borderTopLeftRadius: '0px',
    borderTopColor: 'rgb(0,0,0)', fontFamily: 'Inter', fontWeight: '400', fontSize: '16px', lineHeight: '19px',
    textAlign: 'left', color: 'rgb(0,0,0)', overflowX: 'visible', overflowY: 'visible',
    maskImage: 'linear-gradient(90deg, #000, transparent), radial-gradient(ellipse at 50% 50%, #000, transparent)',
    maskComposite: 'add', filter: 'blur(3px) brightness(1.2)', boxShadow: 'none' };
  const button = { nodeType: 1, tagName: 'BUTTON', textContent: 'Unsupported', children: [], childNodes: [],
    getClientRects: () => [rect], getBoundingClientRect: () => rect, querySelector: () => null, getAttribute: () => null };
  const body = { tagName: 'BODY', textContent: '', childNodes: [button], children: [button], getAttribute: () => null,
    getBoundingClientRect: () => rect, getClientRects: () => [] };
  const document = { body, documentElement: { clientWidth: 400, scrollHeight: 300 }, title: 'Unsupported fixture',
    createRange() { return { selectNodeContents() {}, getBoundingClientRect: () => ({ x: 24, y: 44, width: 80, height: 19 }) }; } };
  const context = vm.createContext({ document, location: { origin: 'http://localhost:3000', pathname: '/' },
    innerHeight: 300, innerWidth: 400, scrollX: 0, scrollY: 0,
    getComputedStyle: () => style });
  vm.runInContext(captureSource, context);
  const captured = JSON.parse(JSON.stringify(context.captureWebDesign({ screenId: 'WEB-unsupported' })));
  const element = captured.screen.elements.find(item => item.kind === 'component');
  assert.equal(element.paint.alphaMasks, undefined);
  assert.equal(element.paint.effects, undefined);
  assert(captured.limitations.includes('unsupported CSS mask composition or layer'));
  assert(captured.limitations.includes('unsupported CSS filter chain'));
});

test('a page read without a usable screen ID, extent or layer limit is refused', () => {
  const context = vm.createContext({});
  vm.runInContext(captureSource, context);
  for (const wrong of [{ screenId: 'page' }, { screenId: 'WEB-a', extent: 'window' }, { screenId: 'WEB-a', maxLayers: 0 }, { screenId: 'WEB-a', maxLayers: 5001 }, { screenId: 'WEB-a', maxLayers: 1.5 }])
    assert.throws(() => context.captureWebDesign(wrong), /Provide a WEB- screen ID, a supported extent and a 1–5000 layer bound/, JSON.stringify(wrong));
});

test('color filter chains transform opaque leaf solid paints with ordered CSS matrix math', () => {
  const rect = { x: 20, y: 30, width: 100, height: 60 };
  const style = { display: 'block', visibility: 'visible', opacity: '1', backgroundColor: 'rgb(100, 80, 60)',
    backgroundImage: 'none', borderTopWidth: '0px', borderTopStyle: 'none', borderTopLeftRadius: '0px',
    borderTopColor: 'rgb(0,0,0)', fontFamily: 'Inter', fontWeight: '400', fontSize: '16px', lineHeight: '19px',
    textAlign: 'left', color: 'rgb(0,0,0)', overflowX: 'visible', overflowY: 'visible', maskImage: 'none',
    filter: 'brightness(120%) saturate(150%)', boxShadow: 'none' };
  const shape = { nodeType: 1, tagName: 'DIV', textContent: '', children: [], childNodes: [],
    getClientRects: () => [rect], getBoundingClientRect: () => rect, querySelector: () => null, getAttribute: () => null };
  const body = { tagName: 'BODY', textContent: '', childNodes: [shape], children: [shape], getAttribute: () => null,
    getBoundingClientRect: () => rect, getClientRects: () => [] };
  const document = { body, documentElement: { clientWidth: 400, scrollHeight: 300 }, title: 'Filter fixture' };
  const context = vm.createContext({ document, location: { origin: 'http://localhost:3000', pathname: '/' },
    innerHeight: 300, innerWidth: 400, scrollX: 0, scrollY: 0,
    getComputedStyle: element => element === body ? { ...style, backgroundColor: 'transparent', filter: 'none' } : style });
  vm.runInContext(captureSource, context);
  const captured = JSON.parse(JSON.stringify(context.captureWebDesign({ screenId: 'WEB-color-filter' })));
  assert.equal(captured.screen.elements[0].paint.background, '#825e3a');
  assert.equal(captured.limitations.includes('unsupported CSS filter chain'), false);
});

test('pinned local video becomes a native VIDEO paint with hash readback', async () => {
  const h = harness();
  const data = plan();
  const videoHash = 'd'.repeat(64), pngHash = 'e'.repeat(64);
  data.web_design.assets[videoHash] = Buffer.from('0000ftypmp42').toString('base64');
  data.web_design.assets[pngHash] = Buffer.from([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a]).toString('base64');
  data.web_design.screens[0].elements.push({ id: 'video', kind: 'video', box: { x: 10, y: 260, width: 160, height: 90 },
    objectFit: 'cover', asset: { path: 'media/source.mp4', sha256: videoHash, mimeType: 'video/mp4' },
    fallbackAsset: { path: 'media/frame.png', sha256: pngHash, mimeType: 'image/png' } });
  await h.apply(data);
  assert.equal(h.videos.length, 1);
  const node = h.page.children[0].children.find(item => item.name === 'video · video');
  assert.equal(node.fills[0].type, 'VIDEO');
  assert.equal(node.fills[0].videoHash, 'video-1');
});

test('a picture and a video of 4 MB are imported', async () => {
  const h = harness();
  const data = plan();
  const videoHash = 'd'.repeat(64), pngHash = 'e'.repeat(64);
  data.web_design.assets[videoHash] = Buffer.alloc(4_000_000, 1).toString('base64');
  data.web_design.assets[pngHash] = Buffer.alloc(4_000_000, 2).toString('base64');
  data.web_design.screens[0].elements.push({ id: 'video', kind: 'video', box: { x: 10, y: 260, width: 160, height: 90 },
    objectFit: 'cover', asset: { path: 'media/source.mp4', sha256: videoHash, mimeType: 'video/mp4' },
    fallbackAsset: { path: 'media/frame.png', sha256: pngHash, mimeType: 'image/png' } });
  const { receipt } = await h.apply(data);
  assert.deepEqual(h.videos.map(video => video.bytes.length), [4_000_000]);
  assert.ok(h.images.some(image => image.length === 7_999_999));
  assert.ok(!receipt.screens[0].fallbacks.some(row => row.type === 'video'));
});

test('video permission failure uses only its pinned first-frame fallback and reports why', async () => {
  const h = harness();
  h.figma.createVideoAsync = async () => { throw Error('Uploads are unavailable in this plan'); };
  const data = plan();
  const videoHash = 'd'.repeat(64), pngHash = 'e'.repeat(64);
  data.web_design.assets[videoHash] = Buffer.from('0000ftypmp42').toString('base64');
  data.web_design.assets[pngHash] = Buffer.from([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a]).toString('base64');
  data.web_design.screens[0].elements.push({ id: 'video', kind: 'video', box: { x: 10, y: 260, width: 160, height: 90 },
    objectFit: 'cover', asset: { path: 'media/source.mp4', sha256: videoHash, mimeType: 'video/mp4' },
    fallbackAsset: { path: 'media/frame.png', sha256: pngHash, mimeType: 'image/png' } });
  const result = await h.apply(data);
  const node = h.page.children[0].children.find(item => item.name === 'video · video');
  assert.equal(node.fills[0].type, 'IMAGE');
  const diagnostic = result.receipt.screens[0].fallbacks.find(row => row.element_id === 'video');
  assert.equal(diagnostic.type, 'video');
  assert.equal(diagnostic.status, 'poster-fallback');
  assert.match(diagnostic.reason, /Uploads are unavailable/);
});

test('font style matching ignores native spacing while recording actual family fallback', async () => {
  corruptInstanceLineHeight = false;
  const h = harness();
  h.fonts.push({ fontName: { family: 'Geist', style: 'Semibold' } });
  const data = plan();
  data.web_design.screens[0].elements.push(
    { id: 'geist-title', kind: 'text', box: { x: 20, y: 280, width: 180, height: 24 }, text: { characters: 'Native title', fontFamily: 'Geist', fontSize: 18, fontWeight: 600 } },
    { id: 'missing-family', kind: 'text', box: { x: 20, y: 310, width: 180, height: 20 }, text: { characters: 'Fallback copy', fontFamily: 'Geist Sans', fontSize: 14, fontWeight: 400 } },
  );
  const receipt = await h.apply(data);
  const fallbacks = receipt.receipt.screens[0].fallbacks;
  assert.equal(fallbacks.some(row => row.element_id === 'geist-title'), false);
  assert.deepEqual(fallbacks.find(row => row.element_id === 'missing-family').used, { family: 'Inter', style: 'Regular' });
});

test('a font that Figma lists but does not draw is left out, and its substitute keeps the measured width', async () => {
  corruptInstanceLineHeight = false;
  const h = harness();
  h.fonts.push({ fontName: { family: 'SF Pro', style: 'Regular' } });
  const create = h.figma.createText;
  h.figma.createText = () => {
    const node = create();
    const spacing = () => node.letterSpacing?.value || 0;
    // Figma keeps the old width when only the font changes.
    let drawn, last = '';
    Object.defineProperty(node, 'width', { set() {}, get() {
      const words = node.characters || '';
      if (words !== last) { drawn = node.fontName?.family; last = words; }
      return drawn === 'SF Pro' ? 0 : words.length * ((node.fontSize || 12) * 0.5 + spacing());
    } });
    Object.defineProperty(node, 'height', { set() {}, get: () => 15 });
    return node;
  };
  const data = plan();
  data.web_design.screens[0].elements.push({ id: 'system', kind: 'text', box: { x: 20, y: 280, width: 140, height: 20 },
    text: { characters: 'Twenty letters here.', fontFamily: 'system-ui', fontSize: 16, fontWeight: 400 } });
  const { receipt } = await h.apply(data);
  const row = receipt.screens[0].fallbacks.find(item => item.element_id === 'system');
  assert.deepEqual(row.used, { family: 'Inter', style: 'Regular' });
  // 20 letters of 8 px are 160 px; the browser drew 140 px, so each letter gives up 1 px.
  assert.equal(JSON.stringify(row.letter_spacing), '{"16":-1}');
  const node = h.page.findAll(item => item.getPluginData('draftmaru-web-element-id') === 'system')[0];
  assert.ok(Math.abs(node.width - 140) < 1);
  assert.equal(h.page.findAll(item => item.name === 'Draftmaru · font measurement').length, 0);
});

// Text as wide as its letters and its spacing. The page font is missing, so Inter Regular or Medium takes its place.
function spacingHarness() {
  corruptInstanceLineHeight = false;
  const h = harness();
  Object.defineProperty(MockNode.prototype, 'letterWidth', { configurable: true, get() { return (this.fontSize || 12) * 0.5 + (this.letterSpacing?.value || 0); } });
  const create = h.figma.createText;
  h.figma.createText = () => {
    const node = create();
    Object.defineProperty(node, 'width', { set() {}, get() { return (node.characters || '').length * node.letterWidth; } });
    return node;
  };
  const line = (id, characters, width, more = {}) => ({ id, kind: 'text', path: [], box: { x: 20, y: 280, width, height: 20 }, text: { characters, fontFamily: 'system-ui', fontSize: 16, fontWeight: 500, ...more } });
  const button = id => ({ ...line(id, 'Sign up', 100), kind: 'component', componentKey: 'control-button', paint: { background: '#eeeeee' }, props: { label: 'Sign up', labelBox: { x: 20, y: 0, width: 56, height: 20 } } });
  const pages = (screens, graph = 'spacing') => {
    const data = plan(), [first] = data.web_design.screens;
    Object.assign(data.web_design, { graph_id: graph, screens: Object.entries(screens).map(([id, elements]) => ({ ...first, id: 'WEB-' + id, title: id, elements })) });
    return data;
  };
  const node = id => h.page.findAll(item => item.getPluginData('draftmaru-web-element-id') === id)[0];
  return { h, line, button, pages, node };
}

test('replaced fonts are measured when Inter Regular was never loaded, without form fields and without other scripts', async () => {
  const { h, line, button, pages, node } = spacingHarness();
  await h.apply(pages({ login: [line('a', 'Sign in to your account', 184), line('email-placeholder', 'Email address', 368), line('go-label', 'Sign in', 368),
    { ...button('wrapped'), text: line('', 'A headline that wraps to two lines in its card', 0).text, props: { label: 'A headline', labelBox: { x: 0, y: 0, width: 100, height: 48 } } }] }));
  assert.equal(h.counts().fontLoads > 0 && loadedFonts.has('Inter Regular'), false, 'the page uses only Inter Medium');
  assert.equal(node('a').width, 184, 'the wide box of a field does not spread the letters');
  await h.apply(pages({ mixed: [line('latin', 'Twenty letters here.', 140), line('hangul', '\uac00'.repeat(20), 160)] }, 'scripts'));
  assert.deepEqual([node('latin').width, node('hangul').width], [140, 160]);
});

test('a screen that is added or restored later keeps the letter spacing of the shared button', async () => {
  const { h, line, button, pages, node } = spacingHarness();
  const first = [button('b1'), line('t1', 'Twenty letters here.', 140)], second = [button('b2'), line('t2', 'Twenty letters here.', 170)];
  await h.apply(pages({ one: first }));
  const all = pages({ one: first, two: second });
  const { receipt } = await h.apply(all);
  assert.deepEqual(Array.from(receipt.screens, row => row.reused === true), [true, false]);
  const label = id => node(id).findAll(item => item.type === 'TEXT')[0];
  assert.equal(label('b2').letterSpacing.value, label('b1').letterSpacing.value);
  assert.notEqual(label('b1').letterSpacing.value, 0);
  assert.equal((await h.apply(all)).receipt.screens[1].reused, true);
  // A half hundredth of a pixel in the CSS does not make the two buttons differ.
  const tight = id => ({ ...button(id), text: { ...button(id).text, fontSize: 13, letterSpacing: -0.325 } });
  for (const width of [40, 43, 46, 49]) await h.apply(pages({ tight: [tight('b3'), tight('b4'), line('t3', 'Twenty letters here.', width * 3, { fontSize: 13, letterSpacing: -0.325 })] }, 'tight-' + width));
});

test('a restored screen gets a button of its own when the substitute font has changed', async () => {
  const { h, button, pages, node } = spacingHarness();
  const all = pages({ one: [button('b1')], two: [button('b2')] });
  await h.apply(all);
  h.page.children.find(frame => frame.name === 'two').remove();
  h.fonts.push({ fontName: { family: 'system-ui', style: 'Medium' } });
  const later = harness();
  later.page.children = h.page.children;
  later.fonts.push(...h.fonts.slice(2));
  assert.deepEqual(Array.from((await later.apply(all)).receipt.screens, row => row.reused === true), [true, false]);
  const restored = later.page.findAll(item => item.getPluginData('draftmaru-web-element-id') === 'b2')[0];
  assert.deepEqual([restored.type, restored.findAll(item => item.type === 'TEXT')[0].fontName.family, node('b1').type], ['COMPONENT', 'system-ui', 'COMPONENT']);
  assert.equal((await later.apply(all)).receipt.screens[1].reused, true);
});

test('a mark with a font chosen by the user can still be used by a later import', async () => {
  const { h, line, pages } = spacingHarness();
  const gap = id => ({ id, kind: 'annotation', path: [], box: { x: 0, y: 0, width: 250, height: 40 }, label: 'embedded page (iframe)' });
  await h.apply(pages({ one: [line('a', 'Words', 40), gap('g1')] }));
  const main = h.page.findAll(node => node.type === 'COMPONENT' && node.getPluginData('draftmaru-web-gap'))[0];
  main.children[0].fontName = { family: 'Roboto', style: 'Bold' };
  loadedFonts.clear();
  await h.apply(pages({ two: [line('a', 'Words', 40), gap('g2')] }, 'later'));
  assert.ok(loadedFonts.has('Roboto Bold'));
  assert.equal(h.page.findAll(node => node.type === 'INSTANCE' && node.getPluginData('draftmaru-web-gap')).length, 1);
});

test('browser control keys stay short and typography family is added natively', () => {
  const rect = {x: 20, y: 40, width: 120, height: 32};
  const styles = new Map();
  const styleFor = element => styles.get(element) || { display: 'block', visibility: 'visible', opacity: '1',
    backgroundColor: 'rgb(231, 0, 11)', backgroundImage: 'none', borderTopWidth: '0px', borderTopStyle: 'none',
    borderTopLeftRadius: '8px', borderTopColor: 'rgb(0,0,0)', fontFamily: 'Inter', fontWeight: '500',
    fontSize: '14px', lineHeight: element.lineHeight + 'px', textAlign: 'center', color: 'rgb(255,255,255)',
    overflowX: 'visible', overflowY: 'visible', maskImage: 'none', filter: 'none', boxShadow: 'none' };
  const buttons = [20, 24].map((lineHeight, index) => ({
    nodeType: 1, tagName: 'BUTTON', textContent: index ? 'Join now' : 'Continue', children: [],
    lineHeight, getClientRects: () => [rect], getBoundingClientRect: () => rect,
    querySelector: () => null, getAttribute: () => null,
  }));
  buttons.forEach(button => styles.set(button, styleFor(button)));
  styles.get(buttons[0]).boxShadow = 'rgba(0, 0, 0, 0.2) 0px 2px 6px 0px';
  styles.get(buttons[0]).filter = 'blur(3px) drop-shadow(rgb(0, 0, 0) 0px 2px 4px) blur(4px) drop-shadow(rgba(0, 0, 0, .2) 1px 1px 3px)';
  styles.get(buttons[1]).maskImage = 'linear-gradient(rgb(255, 255, 255), rgba(0, 0, 0, 0))';
  const body = {tagName: 'BODY', textContent: '', childNodes: buttons, children: buttons,
    getAttribute: () => null,
    getBoundingClientRect: () => ({x: 0, y: 0, width: 400, height: 800}),
    getClientRects: () => []};
  const document = {body, documentElement: {clientWidth: 400, scrollHeight: 800}, title: 'Buttons',
    createRange() { return {selectNodeContents() {},
      getBoundingClientRect() { return {x: rect.x + 12, y: rect.y + 6, width: 96, height: 20}; }}; }};
  const context = vm.createContext({document, location: {origin: 'http://localhost:3000', pathname: '/'},
    innerHeight: 600, innerWidth: 400, scrollX: 0, scrollY: 0, getComputedStyle: styleFor});
  vm.runInContext(captureSource, context);
  const captured = JSON.parse(JSON.stringify(context.captureWebDesign({screenId: 'WEB-buttons'})));
  // The filtered button forms a stacking context, so it paints (and is listed) after its sibling.
  const controls = ['Continue', 'Join now'].map(label => captured.screen.elements.find(element => element.kind === 'component' && element.props.label === label));
  assert.deepEqual(captured.screen.elements.filter(element => element.kind === 'component').map(element => element.props.label), ['Continue', 'Join now']);
  assert.equal(controls[0].componentKey, 'control-button');
  assert.equal(controls[1].componentKey, 'control-button');
  assert.ok(controls.every(element => element.componentKey.length < 160));
  assert.notEqual(controls[0].text.lineHeight, controls[1].text.lineHeight);
  assert.deepEqual(controls[0].paint.effects.map(effect => effect.type),
    ['DROP_SHADOW', 'LAYER_BLUR', 'DROP_SHADOW', 'LAYER_BLUR', 'DROP_SHADOW']);
  assert.equal(controls[0].paint.effects[0].y, 2);
  assert.equal(controls[0].paint.effects[1].radius, 3);
  assert.equal(controls[0].paint.effects[3].radius, 4);
  assert.deepEqual(controls[1].paint.alphaMask.stops.map(stop => stop.position), [0, 1]);
});

test('video capture keeps source and poster URLs on one distinct video candidate', () => {
  const rect = { x: 0, y: 0, width: 320, height: 180 };
  const video = { nodeType: 1, tagName: 'VIDEO', textContent: '', children: [], childNodes: [],
    currentSrc: '', poster: '/poster.png', querySelector: () => ({ src: '/clip.mp4' }),
    getBoundingClientRect: () => rect, getClientRects: () => [rect], getAttribute: () => null };
  const style = { display: 'block', visibility: 'visible', opacity: '1', backgroundColor: 'transparent',
    backgroundImage: 'none', borderTopWidth: '0px', borderTopStyle: 'none', borderTopLeftRadius: '0px',
    borderTopColor: 'rgb(0,0,0)', fontFamily: 'Inter', fontWeight: '400', fontSize: '16px', lineHeight: '19px',
    textAlign: 'left', color: 'rgb(0,0,0)', overflowX: 'visible', overflowY: 'visible', maskImage: 'none', filter: 'none', boxShadow: 'none' };
  const body = { tagName: 'BODY', textContent: '', childNodes: [video], children: [video], getAttribute: () => null,
    getBoundingClientRect: () => rect, getClientRects: () => [] };
  const document = { body, documentElement: { clientWidth: 320, scrollHeight: 180 }, title: 'Video' };
  const context = vm.createContext({ document, location: { origin: 'https://portfolio.example', pathname: '/', href: 'https://portfolio.example/' },
    innerHeight: 180, innerWidth: 320, scrollX: 0, scrollY: 0, getComputedStyle: () => style, URL });
  vm.runInContext(captureSource, context);
  const result = JSON.parse(JSON.stringify(context.captureWebDesign({ screenId: 'WEB-video' })));
  assert.equal(result.images.length, 1);
  assert.equal(result.images[0].mediaKind, 'video');
  assert.equal(result.images[0].requestTarget, 'https://portfolio.example/clip.mp4');
  assert.equal(result.images[0].fallbackRequestTarget, 'https://portfolio.example/poster.png');
});

test('native SVG preflight accepts only resolved local clip and gradient references', async () => {
  const h = harness();
  const data = plan();
  data.web_design.screens[0].elements.push({ id: 'svg-logo', kind: 'vector', box: { x: 10, y: 260, width: 20, height: 20 },
    svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><defs><clipPath id="clip0"><rect width="10" height="10"/></clipPath><linearGradient id="paint0"><stop offset="0" stop-color="#000000"/><stop offset="1" stop-color="#ffffff"/></linearGradient></defs><g clip-path="url(#clip0)"><path d="M0 0h10v10H0z" fill="url(#paint0)"/></g></svg>' });
  await h.apply(data);
  data.web_design.graph_id = 'svg-bad';
  data.web_design.screens[0].elements.at(-1).svg = data.web_design.screens[0].elements.at(-1).svg.replace('paint0)', 'missing)');
  await assert.rejects(() => h.apply(data), /Unresolved or duplicate SVG local reference/);
});

test('captured text gradients stay editable with normalized stops', () => {
  const rect = {x: 20, y: 40, width: 120, height: 32};
  const styles = new Map();
  const styleFor = element => styles.get(element) || { display: 'block', visibility: 'visible', opacity: '1',
    backgroundColor: 'rgb(231, 0, 11)', backgroundImage: 'none', borderTopWidth: '0px', borderTopStyle: 'none',
    borderTopLeftRadius: '8px', borderTopColor: 'rgb(0,0,0)', fontFamily: 'Inter', fontWeight: '500',
    fontSize: '14px', lineHeight: '20px', textAlign: 'left', color: 'rgb(255,255,255)',
    overflowX: 'visible', overflowY: 'visible', maskImage: 'none', filter: 'none', boxShadow: 'none' };
  const span = { nodeType: 1, tagName: 'SPAN', textContent: 'AI Agent SDK', children: [], childNodes: [{nodeType: 3, textContent: 'AI Agent SDK'}],
    getClientRects: () => [rect], getBoundingClientRect: () => rect, querySelector: () => null, getAttribute: () => null };
  const textStyle = styleFor(span);
  textStyle.color = 'rgba(0, 0, 0, 0)';
  textStyle.backgroundClip = 'text';
  textStyle.backgroundImage = 'linear-gradient(135deg, oklch(0.68 0.17 15), oklch(0.68 0.17 321), oklch(0.68 0.17 130))';
  styles.set(span, textStyle);
  const srOnly = { nodeType: 1, tagName: 'SPAN', textContent: 'AI Agent SDK', children: [],
    childNodes: [{nodeType: 3, textContent: 'AI Agent SDK'}], getClientRects: () => [{x: 0, y: 0, width: 1, height: 1}],
    getBoundingClientRect: () => ({x: 0, y: 0, width: 1, height: 1}), querySelector: () => null, getAttribute: () => null };
  styles.set(srOnly, {...styleFor(srOnly), clip: 'rect(0px, 0px, 0px, 0px)'});
  const body = { tagName: 'BODY', textContent: 'AI Agent SDK', childNodes: [span, srOnly], children: [span, srOnly], getAttribute: () => null,
    getBoundingClientRect: () => ({x: 0, y: 0, width: 400, height: 800}), getClientRects: () => [] };
  const document = {body, documentElement: {clientWidth: 400, scrollHeight: 800}, title: 'Gradient',
    createRange() { return {selectNodeContents() {}, getClientRects: () => [rect], setStart() {}, setEnd() {}, getBoundingClientRect: () => rect}; }};
  const context = vm.createContext({document, location: {origin: 'http://localhost', pathname: '/', href: 'http://localhost/'},
    innerHeight: 600, innerWidth: 400, scrollX: 0, scrollY: 0, getComputedStyle: styleFor, URL});
  vm.runInContext(captureSource, context);
  const result = JSON.parse(JSON.stringify(context.captureWebDesign({screenId: 'WEB-text-gradient'})));
  assert.equal(result.screen.elements.filter(element => element.kind === 'text').length, 1);
  const text = result.screen.elements.find(element => element.kind === 'text').text;
  assert.equal(text.color, undefined);
  assert.equal(text.linearGradient.angle, 135);
  assert.deepEqual(text.linearGradient.stops.map(stop => stop.position), [0, 0.5, 1]);
  textStyle.backgroundImage = 'radial-gradient(ellipse at center, oklch(0.68 0.17 15), oklch(0.68 0.17 130))';
  const fallback = JSON.parse(JSON.stringify(context.captureWebDesign({screenId: 'WEB-text-gradient-fallback'})));
  const fallbackText = fallback.screen.elements.find(element => element.kind === 'text').text;
  assert.equal(fallbackText.paintApproximation, 'first-gradient-stop');
  assert.notEqual(fallbackText.color, '#000000');
  assert.ok(fallback.limitations.includes('text gradient approximated as a solid color'));
});

test('editable text gradient is written and checked through native range fills', async () => {
  const h = harness();
  const data = plan();
  data.web_design.screens[0].elements.push({ id: 'gradient-title', kind: 'text', box: { x: 10, y: 260, width: 160, height: 30 },
    text: { characters: 'AI Agent SDK', fontFamily: 'Inter', fontSize: 24, fontWeight: 700, lineHeight: 30,
      linearGradient: { angle: 135, stops: [{position: 0, color: '#ee5577'}, {position: 1, color: '#33aa88'}] } } });
  await h.apply(data);
  const node = h.page.children[0].children.find(item => item.name === 'AI Agent SDK · gradient-title');
  assert.equal(node.fills[0].type, 'GRADIENT_LINEAR');
  assert.equal(node.fills[0].gradientStops.length, 2);
  assert.equal(node.fills[0].gradientTransform.length, 2);
});

test('first export of a new image-backed screen is warmed before returning its preview', async () => {
  previewExports = [new Uint8Array([1, 2, 3]), new Uint8Array([9, 8, 7])];
  const h = harness();
  const data = plan();
  data.web_design.preview_width = 420;
  const result = await h.apply(data);
  assert.equal(result.receipt.screens[0].preview.data, Buffer.from([9, 8, 7]).toString('base64'));
  assert.equal(previewExports.length, 0, 'both bounded exports should be consumed');
});

test('a measured semantic button can drive a native tab route without admitting decorative components', async () => {
  const packet=tabsPlan(), component=plan().web_design.screens[0].elements.find(e => e.kind==='component');
  for (const screen of packet.web_design.screens) {
    screen.elements=screen.elements.filter(e => !['tab-a-label','tab-b-label'].includes(e.id)).map(e =>
      ['tab-a','tab-b'].includes(e.id) ? {...structuredClone(component), id:e.id,path:[],box:e.box,componentKey:'control-button'} : e);
  }
  const world=harness();
  const result=await world.apply(packet);
  assert.equal(result.receipt.tabs.status,'current');
  const invalid=structuredClone(packet);
  for (const screen of invalid.web_design.screens) {
    for (const element of screen.elements) if (element.kind==='component') element.componentKey='decoration';
  }
  await assert.rejects(harness().apply(invalid));
});

function journeyPlan() {
  const packet = plan();
  const [screen] = packet.web_design.screens;
  screen.elements = screen.elements.slice(0, 2);
  const next = structuredClone(screen);
  next.id = 'WEB-reward';
  next.title = 'Get a ticket';
  next.elements[0].text.characters = 'Draw';
  next.elements[1].text.characters = 'Back';
  packet.web_design.screens.push(next);
  return packet;
}

test('shared control families are built before screen frames and retain independent labels', async () => {
  const h = harness(), packet = journeyPlan();
  const build = h.figma.createComponent;
  h.figma.createComponent = () => { h.timeline.push('control'); return build(); };
  const result = await h.apply(packet);
  const mains = h.page.findAll(node => node.type === 'COMPONENT');
  assert.equal(mains.length, 1, 'identical controls on separate screens must share one main');
  assert.equal(h.timeline[0], 'control');
  const instances = h.page.findAll(node => node.type === 'INSTANCE');
  assert.deepEqual(instances.map(i => i.children[0].characters), ['Join now', 'Draw', 'Back']);
  assert.equal(mains[0].children[0].characters, 'Create an account');
  assert.equal(instances[1].width, 240);
  assert.equal(instances[2].width, 190);
  assert.equal(result.receipt.screens[1].component_mains.length, 2);
  for (const instance of instances) assert.equal(await instance.getMainComponentAsync(), mains[0]);
  assert.ok((await h.read(packet)).screens.every(screen => screen.status === 'current'));
  assert.ok((await h.apply(packet)).receipt.screens.every(screen => screen.reused));
  assert.equal(h.page.findAll(node => node.type === 'COMPONENT').length, 1);
});

test('a button keeps the measured place of its label, whatever its text alignment says', async () => {
  const h = harness(), packet = plan();
  const [base] = packet.web_design.screens[0].elements, at = (id, x, y) => ({ ...structuredClone(base), id,
    box: { x: 20, y, width: 220, height: 36 }, props: { labelBox: { x, y: 8, width: 60, height: 20 } } });
  packet.web_design.screens[0].elements = [at('centered', 80.4, 0), at('start', 12, 40), at('end', 148, 80)];
  await h.apply(packet);
  const buttons = h.page.children[0].children;
  assert.deepEqual(buttons.map(node => [node.type, node.primaryAxisAlignItems, node.paddingLeft, node.paddingRight]),
    [['COMPONENT', 'CENTER', 0, 0], ['COMPONENT', 'MIN', 12, 0], ['COMPONENT', 'MAX', 0, 12]]);
});

test('extending the same import reuses the verified main without altering its first frame', async () => {
  const h = harness(), packet = journeyPlan(), first = structuredClone(packet);
  first.web_design.screens.pop();
  await h.apply(first);
  const root = h.page.children[0], stamp = h.sceneHash(root);
  const [main] = root.findAll(n => n.type === 'COMPONENT');
  await h.apply(packet);
  assert.equal(h.sceneHash(root), stamp);
  assert.equal(h.page.children.length, 2);
  assert.equal(h.page.findAll(n => n.type === 'COMPONENT').length, 1);
  const instances = h.page.children[1].findAll(n => n.type === 'INSTANCE');
  assert.equal(instances.length, 2);
  for (const instance of instances) assert.equal(await instance.getMainComponentAsync(), main);
});

test('visual effects and different control heights cannot collapse into one master', async () => {
  const h = harness(), packet = journeyPlan();
  const [shadow, tall] = packet.web_design.screens[1].elements;
  shadow.paint.effects = [{type:'LAYER_BLUR',radius:4}];
  tall.box.height = 48;
  tall.props.labelBox.y = 14;
  await h.apply(packet);
  assert.equal(h.page.findAll(n => n.type === 'COMPONENT').length, 3);
});

test('a detached main invalidates its consumers even when the cached ID still matches', async () => {
  const h = harness(), packet = journeyPlan();
  await h.apply(packet);
  h.page.children[0].remove();
  const result = await h.read(packet);
  assert.equal(result.screens[0].status, 'missing');
  assert.equal(result.screens[1].status, 'changed');
  await assert.rejects(h.apply(packet), /main|owner/i);
  assert.equal(h.page.children.length, 1);
});

test('a rollback preserves a user-edited consumer and its owned main', async () => {
  const h = harness(async () => {
    h.page.children[1].name = 'Preserve my revision';
    throw Error('lost readback');
  });
  await assert.rejects(h.apply(journeyPlan()), /lost readback/);
  assert.equal(h.page.children.length, 2);
  const [instance] = h.page.children[1].findAll(n => n.type === 'INSTANCE');
  assert.equal((await instance.getMainComponentAsync()).parent, h.page.children[0]);
});

function coldTextPlan() {
  const value = plan();
  value.web_design.preview_width = 420;
  value.web_design.assets = {};
  value.web_design.screens[0].elements = [{
    id: 'revenue', kind: 'text', box: { x: 12, y: 24, width: 235, height: 46 },
    text: { characters: '₩128,409,750', fontFamily: 'Inter', fontSize: 34, fontWeight: 400, lineHeight: 46 },
  }];
  return value;
}

test('a delayed currency glyph is rendered before committing frame geometry, once per new import', async () => {
  const h = harness();
  let cold = true, passes = 0;
  const create = h.figma.createText;
  h.figma.createText = () => {
    const node = create();
    h.page.appendChild(node);
    node.exportAsync = async () => {
      assert.match(node.characters, /₩/);
      assert.equal(node.fontName.family, 'Inter');
      passes++;
      setTimeout(() => { cold = false; }, 140); // Figma returns the picture before the font has arrived.
      return new Uint8Array([1]);
    };
    Object.defineProperty(node, 'fillGeometry', {get: () => [{windingRule: 'NONZERO', data: cold ? '' : 'M0 0Z'}]});
    Object.defineProperty(node, 'width', {
      configurable: true, get: () => node.textAutoResize === 'WIDTH_AND_HEIGHT' ? (cold ? 227 : 235) : node.fixedWidth,
      set: value => { node.fixedWidth = value; },
    });
    return node;
  };
  const frame = h.figma.createFrame;
  h.figma.createFrame = () => {
    const node = frame();
    node.exportAsync = async () => { assert.equal(cold, false); return new Uint8Array([1]); };
    return node;
  };
  const input = coldTextPlan();
  await h.apply(input);
  assert.equal(h.page.children.length, 1);
  assert.equal(h.page.children[0].children[0].width, 235);
  assert.equal((await h.read(input)).screens[0].status, 'current');
  await h.apply(input);
  assert.equal(passes, 1);
});

test('a failed glyph export removes only its own unchanged sample', async () => {
  for (const changed of [false, true]) {
    const h = harness();
    const create = h.figma.createText;
    h.figma.createText = () => {
      const node = create();
      h.page.appendChild(node);
      node.exportAsync = async () => {
        if (changed) node.characters = 'Keep this edit';
        throw Error('glyph sample interrupted');
      };
      return node;
    };
    await assert.rejects(h.apply(coldTextPlan()), /glyph sample interrupted|sample changed/i);
    assert.equal(h.page.children.length, changed ? 1 : 0);
    if (changed) assert.equal(h.page.children[0].characters, 'Keep this edit');
  }
});

test('preview time content edits are never accepted as delayed glyphs', async () => {
  const h = harness(), create = h.figma.createFrame;
  h.figma.createFrame = () => {
    const node = create();
    node.exportAsync = async () => {
      node.children[0].characters = 'Keep this edit';
      return new Uint8Array([1]);
    };
    return node;
  };
  await assert.rejects(h.apply(coldTextPlan()), /changed during preview/);
  assert.equal(h.page.children[0].children[0].characters, 'Keep this edit');
});

test('a tab link that a person changes during the last read is reported and kept, with the imported frames', async () => {
  const packet = tabsPlan();
  let edit = null;
  const h = harness(async () => { await edit?.(); return { schema: 'draftmaru-graph-native-discovery-v1' }; });
  const frames = () => h.page.children.filter(node => node.getPluginData('draftmaru-web-design-id'));
  const hotspot = () => frames()[0].children.find(node => node.getPluginData('draftmaru-carousel-hotspot'));
  edit = () => hotspot().setReactionsAsync([]);
  const changed = (await h.apply(packet)).changed();
  assert.deepEqual(JSON.parse(JSON.stringify(changed.map(row => [row.node_id, row.field]))), [[frames()[0].id, 'prototype']]);
  assert.equal(frames().length, 2);
  assert.equal(hotspot().reactions.length, 0);

  const clean = harness();
  const result = await clean.apply(tabsPlan());
  assert.equal(result.changed().length, 0);
  clean.page.flowStartingPoints = [];
  assert.deepEqual(JSON.parse(JSON.stringify(result.changed().map(row => row.field))), ['flowStartingPoints']);
});

function importWhile(during) {
  const h = harness(async () => { await during(h, h.page.children.filter(node => node.type === 'FRAME')); return { schema: 'draftmaru-graph-native-discovery-v1' }; });
  return h;
}
const conflictRows = rows => JSON.parse(JSON.stringify(rows.map(row => [row.node_id, row.field])));

test('an imported frame that a person changes during the last read keeps every frame', async () => {
  for (const edit of [
    (h, [first]) => { first.findAll(node => node.type === 'TEXT')[0].characters = 'Mine'; },
    (h, [first]) => { const section = new MockNode('SECTION'); h.page.appendChild(section); section.appendChild(first); },
  ]) {
    let frames;
    const h = importWhile((h, found) => { frames = found; edit(h, found); });
    await assert.rejects(h.apply(tabsPlan()), error => /nothing was undone/.test(error.message)
      && conflictRows(error.rollback_conflicts).some(([id, field]) => id === frames[0].id && field === 'screen'));
    assert.equal(frames.length, 2);
    assert.ok(frames.every(frame => frame.parent));
  }
});

test('a layer that a person added to a new frame survives an import that fails while it still draws', async () => {
  for (const added of [true, false]) {
    const h = harness(), create = h.figma.createFrame;
    h.figma.createFrame = () => {
      const [first] = h.page.children.filter(node => node.getPluginData('draftmaru-web-scene-fingerprint'));
      if (!first) return create();
      if (added) first.appendChild(new MockNode('TEXT'));
      throw Error('second screen failed');
    };
    await assert.rejects(h.apply(tabsPlan()), error => /second screen failed/.test(error.message) && error.rollback_conflicts.length === Number(added));
    assert.equal(h.page.children.filter(node => node.type === 'FRAME').length, Number(added));
  }
});

test('another page that a person opens during the last read is no edit of the import', async () => {
  const h = importWhile(h => { h.figma.currentPage = new MockNode('PAGE'); });
  h.scope = () => { if (h.figma.currentPage !== h.page) throw Error('page changed'); };
  await assert.rejects(h.apply(tabsPlan()), error => /page changed/.test(error.message) && !error.rollback_conflicts.length);
  assert.equal(h.page.children.filter(node => node.type === 'FRAME').length, 0);
});

test('a person may move an imported frame during the import and before a repeat', async () => {
  const h = importWhile((h, [first]) => { first.x += 900; first.y -= 40; });
  const result = await h.apply(journeyPlan());
  assert.deepEqual(conflictRows(result.changed()), []);
  const frames = h.page.children.filter(node => node.type === 'FRAME');
  assert.equal(frames.length, 2);
  frames[1].x += 77;
  const again = await h.apply(journeyPlan());
  assert.deepEqual([...again.receipt.screens].map(screen => screen.reused), [true, true]);
  assert.deepEqual([...(await h.read(journeyPlan())).screens].map(screen => screen.status), ['current', 'current']);

  // A frame of an older version counts its place, as before.
  frames[0].setPluginData('draftmaru-web-scene-version', '2');
  frames[0].setPluginData('draftmaru-web-scene-fingerprint', h.sceneHash(frames[0]));
  assert.equal((await h.read(journeyPlan())).screens[0].status, 'current');
  frames[0].x += 1;
  assert.equal((await h.read(journeyPlan())).screens[0].status, 'changed');
});

test('blend mode, spacing, size limits and variable modes that change during the last read are reported', async () => {
  for (const [field, value] of [['blendMode', 'MULTIPLY'], ['itemSpacing', 24], ['minWidth', 80], ['explicitVariableModes', { tokens: 'dark' }]]) {
    let layer;
    const h = importWhile((h, [first]) => { layer = first.children[0]; layer[field] = value; });
    assert.deepEqual(conflictRows((await h.apply(tabsPlan())).changed()), [[layer.id, 'layer']], field);
  }
  assert.deepEqual(conflictRows((await harness().apply(tabsPlan())).changed()), []);
});
