// Reported web-to-Figma fidelity regressions, measured in real Chromium and applied through a mocked plugin.
const test = require('node:test');
const assert = require('node:assert/strict');
const { execFile, execFileSync } = require('node:child_process');
const { promisify } = require('node:util');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const FIXTURE = path.join(__dirname, 'fixtures/web_fidelity_feedback');
const { combinedBridgeSource } = require('./helpers/load_bridge.cjs');
const CAPTURE = fs.readFileSync(path.join(ROOT, 'tools/web_design_capture.js'), 'utf8');
const BRIDGE = combinedBridgeSource(['web_design.js']);
const PATTERN_PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAGElEQVR4nGN4amkql38TQjLAWUCSAacMADZKFcmx16q/AAAAAElFTkSuQmCC';
const EVIDENCE = process.env.DRAFTMARU_WEB_EVIDENCE_DIR;
const PYTHON = process.env.PYTHON || 'python3';

function serve() {
  const server = http.createServer((request, response) => {
    const file = path.join(FIXTURE, path.basename(new URL(request.url, 'http://x').pathname));
    if (!fs.existsSync(file)) { response.writeHead(404).end(); return; }
    response.writeHead(200, { 'content-type': 'text/html; charset=utf-8' }).end(fs.readFileSync(file));
  });
  return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve(server)));
}

async function chromium() {
  const { chromiumBinary, until, withChromiumPage } = await import('../tools/chromium_pipe.mjs');
  try { return { binary: chromiumBinary(), until, withChromiumPage }; }
  catch (_) { return null; }
}

async function capturePage(t, url, options) {
  const browser = await chromium();
  if (!browser) { t.skip('Chromium executable unavailable'); return null; }
  return browser.withChromiumPage(browser.binary, async ({ command, evaluate }) => {
    await command('Page.enable');
    await command('Emulation.setDeviceMetricsOverride', { width: 1280, height: 720, deviceScaleFactor: 1, mobile: false });
    await command('Page.navigate', { url });
    await browser.until(() => evaluate('document.readyState === "complete"'), Date.now() + 10000, 'page did not load');
    await evaluate('document.fonts.ready.then(() => true)');
    const capture = await evaluate('(() => {' + CAPTURE + ';return captureWebDesign(' + JSON.stringify(options) + ');})()');
    const witness = (await command('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true })).data;
    return { capture, witness };
  });
}

function python(args, options = {}) {
  return execFileSync(PYTHON, ['-B', ...args], { cwd: ROOT, encoding: 'utf8', ...options });
}

function preparePlan(dir, capture) {
  fs.writeFileSync(path.join(dir, 'capture.json'), JSON.stringify(capture));
  python([path.join(ROOT, 'tools/web_design_source.py'), '--capture', path.join(dir, 'capture.json'),
    '--id', 'feedback-fidelity', '--title', 'Feedback fidelity', '--out', path.join(dir, 'graph.json')]);
  python([path.join(ROOT, 'tools/native_edit.py'), 'web-design', '--graph', path.join(dir, 'graph.json'),
    '--file-key', 'file', '--page-id', '1:1', '--out', path.join(dir, 'plan.json')]);
  const embedded = python(['-c', 'import json,sys; sys.path.insert(0, "tools"); import web_design; '
    + 'plan = json.load(open(sys.argv[1])); web_design.embed_local_assets(plan["web_design"]); print(json.dumps(plan))',
  path.join(dir, 'plan.json')]);
  return JSON.parse(embedded);
}

let nextId = 1;
class MockNode {
  constructor(type) {
    Object.assign(this, { id: String(nextId++), type, name: type, x: 0, y: 0, width: 0, height: 0, opacity: 1,
      fills: [], strokes: [], effects: [], children: [], data: {}, reactions: [], visible: true });
  }
  resize(width, height) { this.width = width; this.height = height; }
  appendChild(node) {
    if (node.parent) node.parent.children = node.parent.children.filter(child => child !== node);
    node.parent = this; this.children.push(node);
  }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this); this.parent = null; }
  setPluginData(key, value) { this.data[key] = value; }
  getPluginData(key) { return this.data[key] || ''; }
  findAll(predicate) { return this.children.flatMap(child => [...(predicate(child) ? [child] : []), ...child.findAll(predicate)]); }
  createInstance() { const node = new MockNode('INSTANCE'); node._main = this; node.resize(this.width, this.height);
    for (const child of this.children) { const copy = new MockNode(child.type); Object.assign(copy, structuredClone({ ...child, parent: undefined, children: [] })); node.appendChild(copy); }
    return node; }
  async getMainComponentAsync() { return this._main || null; }
  async exportAsync() { return new Uint8Array([0]); }
  getRangeFontName() { return this.fontName; }
  getRangeFontSize() { return this.fontSize; }
  getRangeLineHeight() { return this.lineHeight; }
  getRangeLetterSpacing() { return this.letterSpacing; }
  getRangeFills() { return this.fills; }
  get absoluteBoundingBox() { return { x: this.x, y: this.y, width: this.width, height: this.height }; }
  set characters(value) { this._characters = value; this.width = String(value).length * (this.fontSize || 14) * 0.5; this.height = this.fontSize || 14; }
  get characters() { return this._characters; }
}

async function applyPlan(plan) {
  nextId = 1;
  const page = new MockNode('PAGE');
  const images = new Map();
  const figma = {
    fileKey: 'file', currentPage: page, mixed: Symbol('mixed'),
    base64Encode: bytes => Buffer.from(bytes).toString('base64'),
    createFrame: () => new MockNode('FRAME'), createComponent: () => new MockNode('COMPONENT'),
    createText: () => new MockNode('TEXT'), createRectangle: () => new MockNode('RECTANGLE'),
    createNodeFromSvg: svg => Object.assign(new MockNode('FRAME'), { svg }),
    createImage(bytes) { const hash = 'image-' + images.size; images.set(hash, Buffer.from(bytes).toString('base64')); return { hash }; },
    getImageByHash() { return { async getSizeAsync() { return { width: 4, height: 4 }; } }; },
    async listAvailableFontsAsync() { return ['Regular', 'Bold'].flatMap(style => ['Arial', 'Inter'].map(family => ({ fontName: { family, style } }))); },
    async loadFontAsync() {},
  };
  const context = vm.createContext({ figma, nativeEditScope() {}, nativeEditDiscovery: async () => ({}), setTimeout, clearTimeout });
  vm.runInContext(BRIDGE, context);
  const result = await context.webApply(figma, plan);
  return { result, page, images };
}

const byElement = (root, id) => root.findAll(node => node.getPluginData('draftmaru-web-element-id') === id)[0];
const hex = paint => '#' + ['r', 'g', 'b'].map(key => Math.round(paint.color[key] * 255).toString(16).padStart(2, '0')).join('');
const plain = value => JSON.parse(JSON.stringify(value));

function writeEvidence(name, value) {
  if (!EVIDENCE) return;
  fs.mkdirSync(EVIDENCE, { recursive: true });
  fs.writeFileSync(path.join(EVIDENCE, name), typeof value === 'string' ? value : JSON.stringify(value, null, 2));
}

test('default capture keeps the whole document and the five reported visual details through native apply', async t => {
  const server = await serve();
  const url = `http://127.0.0.1:${server.address().port}/page.html`;
  try {
    const observed = await capturePage(t, url, { screenId: 'WEB-feedback' });
    if (!observed) return;
    const { capture } = observed;
    const elements = capture.screen.elements;
    const texts = elements.filter(element => element.kind === 'text');
    writeEvidence('page-capture.json', capture);
    writeEvidence('page-witness.png.b64', observed.witness);

    // 1. Whole document by default, with the bottom text captured and verified.
    assert.equal(capture.extent, 'document');
    assert.ok(capture.screen.layout.height > 2000, 'document height ' + capture.screen.layout.height);
    const bottom = texts.find(element => element.text.characters.startsWith('Bottom marker'));
    assert.ok(bottom, 'bottom marker text missing from the default capture');
    assert.deepEqual(plain({ ...capture.coverage, lastText: capture.coverage.lastText.elementId }),
      { requestedExtent: 'document', extent: 'document', width: capture.screen.layout.width, height: capture.screen.layout.height,
        documentHeight: capture.screen.layout.height, complete: true, reasons: [], lastText: bottom.id });

    // 2. Directional borders keep only the painted side.
    const side = name => elements.find(element => element.name === name).paint;
    assert.deepEqual(plain(side('border-left')), { background: '#fafafa', borderColor: '#00b900', borderSides: { top: 0, right: 0, bottom: 0, left: 6 } });
    assert.deepEqual(plain(side('border-bottom')), { background: '#fafafa', borderColor: '#0055ff', borderSides: { top: 0, right: 0, bottom: 3, left: 0 } });
    assert.deepEqual(plain(side('border-right')), { background: '#fafafa', borderColor: '#ff8800', borderSides: { top: 0, right: 4, bottom: 0, left: 0 } });
    assert.deepEqual(plain(side('border-top')), { background: '#fafafa', borderColor: '#222222', borderSides: { top: 2, right: 0, bottom: 0, left: 0 } });
    assert.deepEqual(plain(side('border-mixed')), { background: '#fafafa', borderColor: '#000000', borderSides: { top: 2, right: 4, bottom: 6, left: 8 },
      borderSideColors: { top: '#ff0000', right: '#00aa00', bottom: '#0000ff', left: '#000000' } });
    assert.deepEqual(plain(side('border-dashed')), { background: '#fafafa', borderColor: '#999999', borderSides: { top: 0, right: 0, bottom: 2, left: 0 } });
    assert.ok(capture.limitations.includes('non-solid CSS border style drawn as solid'), JSON.stringify(capture.limitations));

    // 3. The positioned z-index icon paints above the positioned input background.
    const input = elements.findIndex(element => element.kind === 'frame' && element.paint?.background === '#f2f2f2');
    const icon = elements.findIndex(element => element.kind === 'vector' && element.box.width === 16);
    assert.ok(input >= 0 && icon >= 0, 'search input and icon captured');
    assert.deepEqual(elements[icon].path, elements[input].path);
    assert.ok(icon > input, `icon index ${icon} must follow input index ${input}`);

    // 4. The PNG inside the SVG pattern is kept as its original pixels.
    const pattern = capture.canvases.find(item => item.canvas.captureMode === 'svg-pattern-image');
    assert.ok(pattern, 'SVG pattern image candidate missing: ' + JSON.stringify(capture.limitations));
    assert.equal(pattern.canvas.dataUrl, 'data:image/png;base64,' + PATTERN_PNG);
    assert.deepEqual(plain([pattern.box.width, pattern.box.height, pattern.paint.borderRadius, pattern.objectFit]), [64, 64, 32, 'cover']);

    // 5. Placeholder text uses its pseudo-element color and size.
    const placeholder = texts.find(element => element.text.characters === 'Search products');
    assert.deepEqual(plain([placeholder.text.color, placeholder.text.fontSize]), ['#c8c8c8', 12]);

    // 6. CSS text-transform reaches the visible characters.
    assert.deepEqual(['GUIDE', 'PRODUCTS', 'BROWSE', 'JAPANESE'].map(label => texts.some(element => element.text.characters === label)), [true, true, true, true]);

    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-feedback-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const plan = preparePlan(dir, capture);
    writeEvidence('page-plan.json', plan);
    const { result, page, images } = await applyPlan(plan);
    writeEvidence('page-receipt.json', result.receipt);
    const root = page.children[0];
    const screen = result.receipt.screens[0];
    assert.deepEqual(plain(screen.coverage), { requested_extent: 'document', extent: 'document', height: capture.screen.layout.height,
      complete: true, reasons: [], last_text: { element_id: bottom.id, status: 'verified' } });

    const stroke = name => {
      const node = byElement(root, elements.find(element => element.name === name).id);
      return [hex(node.strokes[0]), node.strokeTopWeight, node.strokeRightWeight, node.strokeBottomWeight, node.strokeLeftWeight, node.strokeAlign];
    };
    assert.deepEqual(stroke('border-left'), ['#00b900', 0, 0, 0, 6, 'INSIDE']);
    assert.deepEqual(stroke('border-top'), ['#222222', 2, 0, 0, 0, 'INSIDE']);
    // Unequal solid colors: one edge fill per side inside the 212 × 36 border box, beneath any content, and no stroke.
    const mixed = elements.find(element => element.name === 'border-mixed');
    const mixedNode = byElement(root, mixed.id);
    assert.deepEqual(plain([mixed.box.width, mixed.box.height, mixedNode.strokes]), [212, 36, []]);
    assert.deepEqual(mixedNode.children.map(edge => [edge.name.split(' · ')[0], hex(edge.fills[0]), edge.x, edge.y, edge.width, edge.height]), [
      ['Border top', '#ff0000', 0, 0, 212, 2], ['Border right', '#00aa00', 208, 2, 4, 28],
      ['Border bottom', '#0000ff', 0, 30, 212, 6], ['Border left', '#000000', 0, 2, 8, 28]]);

    const inputNode = byElement(root, elements[input].id), iconNode = byElement(root, elements[icon].id);
    assert.equal(inputNode.parent, iconNode.parent);
    assert.ok(inputNode.parent.children.indexOf(iconNode) > inputNode.parent.children.indexOf(inputNode), 'icon layer must sit above the input');

    const imageNode = byElement(root, pattern.id);
    assert.equal(imageNode.fills[0].type, 'IMAGE');
    assert.equal(images.get(imageNode.fills[0].imageHash), PATTERN_PNG);
    assert.equal(imageNode.cornerRadius, 32);

    const placeholderNode = byElement(root, placeholder.id);
    assert.deepEqual([hex(placeholderNode.fills[0]), placeholderNode.fontSize], ['#c8c8c8', 12]);
    assert.ok(root.findAll(node => node.type === 'TEXT' && node.characters === 'GUIDE').length === 1);
  } finally {
    server.close();
  }
});

test('icons keep their shape, color, size and place however the page draws them', async t => {
  const server = await serve();
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/icons.html`, { screenId: 'WEB-icons' });
    if (!observed) return;
    const { capture } = observed;
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-icons-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const elements = preparePlan(dir, capture).web_design.screens[0].elements;
    // Rows are 61 px apart: 60 px and a line.
    const names = fs.readFileSync(path.join(FIXTURE, 'icons.html'), 'utf8').match(/(?<=data-c=")[^"]+/g);
    const row = name => elements.filter(element => Math.floor((element.box.y + element.box.height / 2) / 61) === names.indexOf(name) && element.box.width < 600);
    const icon = (name, kind = 'vector') => {
      const found = row(name).filter(element => element.kind === kind);
      assert.equal(found.length, 1, name + ': ' + JSON.stringify(row(name)));
      return { ...found[0], at: [found[0].box.x, Math.round((found[0].box.y - names.indexOf(name) * 61) * 100) / 100, found[0].box.width, found[0].box.height] };
    };
    const has = (name, ...parts) => { const { svg } = icon(name); for (const part of parts) assert.ok(svg.includes(part), name + ' needs ' + part + ': ' + svg); };

    // The SVG carries its measured size, so the import never has to resize it.
    for (const element of elements.filter(item => item.kind === 'vector'))
      assert.ok(element.svg.includes(`width="${element.box.width}"`) && element.svg.includes(`height="${element.box.height}"`), element.svg);
    has('css-sized', 'viewBox="0 0 24 24"');
    has('viewbox-only', 'viewBox="0 0 512 512"');
    has('wide-box', 'viewBox="-36 0 96 24"');
    has('padded', 'viewBox="-12 -12 48 48"');
    has('flex-center', 'stroke-linecap="round"', 'stroke-linejoin="round"', 'stroke="#222222"');
    has('sprite-use', 'stroke="#222222"', 'M3 12h18M12 3v18');
    has('rotated', 'matrix(0.7071 0.7071 -0.7071 0.7071 16.97');
    has('gradient', '<linearGradient id="g0">', 'fill="url(#g0)"');
    has('clip', '<clipPath id="c0">', 'clip-path="url(#c0)"');
    has('white-mask', '<path d="M0 0h12v24H0z"/></clipPath>');
    has('shadow-dom', 'M0 0h24v24H0z');
    assert.equal(icon('css-hidden-part').svg.match(/<path/g).length, 1);
    has('css-hidden-part', 'opacity="0.5"');

    // Pictures from files, backgrounds, masks and generated content.
    assert.deepEqual(['img-svg', 'data-img', 'bg-icon', 'mask-icon', 'pseudo-abs', 'auto-size', 'sprite-sheet'].map(name => icon(name).at),
      [[0, 0, 20, 20], [0, 0, 20, 20], [8, 8, 16, 16], [0, 0, 24, 24], [176, 8, 16, 16], [176, 8, 16, 16], [-24, 0, 48, 24]]);
    has('img-svg', 'stroke-linecap="round"');
    has('mask-icon', 'stroke="#cc0000"');
    assert.ok(!row('mask-icon').some(element => element.kind === 'frame'), 'a mask icon is no solid square');
    assert.equal(row('sprite-sheet').find(element => element.kind === 'frame').clipsContent, true);
    // A background belongs inside its own frame, below the text.
    const [frame, back, text] = ['frame', 'vector', 'text'].map(kind => row('bg-icon').find(element => element.kind === kind));
    assert.deepEqual([back.path.at(-1), text.path.at(-1)], [frame.id, frame.id]);
    assert.ok(elements.indexOf(back) < elements.indexOf(text));
    assert.deepEqual(icon('pseudo-dot', 'frame').at.filter((_, index) => index !== 1), [0, 16, 16]);
    has('chevron', 'fill="#cc0000"', 'matrix(0.7071 0.7071 -0.7071 0.7071');
    assert.equal(icon('chevron').at[0], 135.93);
    assert.equal(icon('icon-font', 'image').sourceRole, 'icon-font');
    assert.deepEqual(row('button-icon-label').filter(element => element.kind === 'text').map(element => element.text.characters.trim()), ['★', 'Save']);

    // Generated boxes in any layout, measured by the browser itself.
    has('caret', '<polygon points="0,0 12,0 6,6 6,6" fill="#cc0000"/>');
    has('turned-caret', 'matrix(-1 0 0 -1 12 6)');
    assert.deepEqual(icon('no-size', 'frame').paint, { background: '#0000cc' });
    assert.deepEqual(icon('floated', 'frame').at.slice(0, 1), [190]);
    const [mark, label] = ['frame', 'text'].map(kind => row('reversed').filter(element => element.kind === kind).at(-1));
    assert.equal(mark.box.x, Math.round((label.box.x + label.box.width + 8) * 100) / 100);
    assert.equal(icon('flat-hover', 'component').text.characters, 'Buy');
    assert.ok(row('inline-symbol').every(element => element.kind === 'text'), 'a symbol inside a sentence stays text');
    assert.equal(icon('wide-color', 'frame').paint.background, '#ff0000');
    has('divider', 'scale(20 2)');
    assert.equal(icon('many-shapes').svg.match(/<path/g).length, 1050);
    assert.ok(!observed.capture.limitations.includes('unsupported CSS color space'));

    // What the page cannot read stays visible as a named gap, and the page itself is unchanged.
    assert.deepEqual(capture.coverage.omissions.map(item => item.reason), ['external SVG sprite']);
  } finally {
    server.close();
  }
});

test('SVG patterns without one-to-one PNG geometry are omitted with reasons instead of approximated', async t => {
  const server = await serve();
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/patterns.html`, { screenId: 'WEB-patterns' });
    if (!observed) return;
    const { capture } = observed;
    // No stretched texture, no stroke-less ring, no image above a later shape, no dropped clip: each SVG is omitted whole.
    // Only the exact user-space tile survives, as one 80 × 80 circular image.
    assert.deepEqual(plain(capture.canvases.filter(item => item.canvas.status === 'captured').map(item => [item.canvas.captureMode, item.box.width, item.box.height, item.paint.borderRadius])),
      [['svg-pattern-image', 80, 80, 40]]);
    assert.deepEqual(capture.screen.elements.filter(element => element.kind === 'vector'), []);
    assert.deepEqual(capture.coverage.omissions.map(row => row.reason), [
      'SVG pattern does not fill its shape once (tiled or offset)', 'SVG pattern shape has a stroke',
      'SVG content paints after the pattern image', 'SVG pattern shape has partial opacity',
      'SVG pattern image aspect differs from its shape', 'SVG pattern shape is transformed',
      'SVG pattern shape is clipped, masked or filtered', 'SVG beside the pattern image is too complex']);
    assert.deepEqual(plain([capture.coverage.complete, capture.coverage.reasons]), [false, ['unsupported content omitted']]);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-patterns-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const { result } = await applyPlan(preparePlan(dir, capture));
    const screen = result.receipt.screens[0];
    assert.deepEqual(plain(screen.unsupported), capture.coverage.omissions.map(row => ({ element_id: row.elementId, label: row.reason })));
    assert.deepEqual(plain([screen.coverage.complete, screen.coverage.reasons]), [false, ['unsupported content omitted']]);
  } finally {
    server.close();
  }
});

test('media sharing one insertion point keep their paint order through graph binding and native apply', async t => {
  const server = await serve();
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/media.html`, { screenId: 'WEB-media' });
    if (!observed) return;
    const { capture } = observed;
    const lefts = items => items.map(item => item.box.x);
    assert.deepEqual(lefts(capture.canvases), [0, 50, 100]);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-media-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const plan = preparePlan(dir, capture);
    assert.deepEqual(lefts(plan.web_design.screens[0].elements.filter(element => element.sourceRole === 'canvas')), [0, 50, 100]);
    const { page } = await applyPlan(plan);
    const ids = new Map(capture.canvases.map(item => [item.id, item.box.x]));
    const native = page.children[0].findAll(node => ids.has(node.getPluginData('draftmaru-web-element-id')));
    assert.equal(new Set(native.map(node => node.parent)).size, 1);
    assert.deepEqual(native.sort((a, b) => a.parent.children.indexOf(a) - b.parent.children.indexOf(b))
      .map(node => ids.get(node.getPluginData('draftmaru-web-element-id'))), [0, 50, 100]);
  } finally {
    server.close();
  }
});

test('a body that scrolls inside a clipped root marks the document capture partial', async t => {
  const server = await serve();
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/bodyscroll.html`, { screenId: 'WEB-body-scroll' });
    if (!observed) return;
    const { capture } = observed;
    assert.equal(capture.screen.layout.height, 720);
    assert.ok(!capture.screen.elements.some(element => element.text?.characters === 'Bottom marker'));
    assert.deepEqual(plain([capture.coverage.complete, capture.coverage.reasons]), [false, ['internal scroll container content is clipped']]);
  } finally {
    server.close();
  }
});

test('placeholders follow :placeholder-shown and rounded mixed-color edges are reported as approximated', async t => {
  const server = await serve();
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/extras.html`, { screenId: 'WEB-extras' });
    if (!observed) return;
    const { capture } = observed;
    const characters = capture.screen.elements.filter(element => element.kind === 'text').map(element => element.text.characters);
    assert.deepEqual(characters, ['Shown placeholder']);
    assert.ok(!JSON.stringify(capture).includes('Typed value'));
    assert.ok(capture.limitations.includes('mixed-color border edges are drawn with square corners'), JSON.stringify(capture.limitations));
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-extras-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const { result } = await applyPlan(preparePlan(dir, capture));
    const rounded = capture.screen.elements.find(element => element.name === 'rounded-mixed');
    assert.deepEqual(plain(result.receipt.screens[0].fallbacks.filter(row => row.type === 'border-colors')),
      [{ element_id: rounded.id, type: 'border-colors', status: 'square-edge-approximation', reason: 'Separate edge fills do not follow the rounded corners.' }]);
  } finally {
    server.close();
  }
});

test('explicit viewport capture stays in the first screen and names the excluded document', async t => {
  const server = await serve();
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/page.html`, { screenId: 'WEB-feedback-top', extent: 'viewport' });
    if (!observed) return;
    const { capture } = observed;
    assert.equal(capture.screen.layout.height, 720);
    assert.ok(!capture.screen.elements.some(element => element.text?.characters?.startsWith('Bottom marker')));
    assert.deepEqual(plain({ ...capture.coverage, lastText: undefined }), { requestedExtent: 'viewport', extent: 'viewport', width: capture.screen.layout.width,
      height: 720, documentHeight: capture.coverage.documentHeight, complete: false, reasons: ['viewport extent requested'] });
    assert.ok(capture.coverage.documentHeight > 2000);
  } finally {
    server.close();
  }
});

test('an SVG paint server without an embedded PNG is reported as an omitted image with its reason', () => {
  const svg = {
    tagName: 'SVG', nodeType: 1, children: [], childNodes: [], textContent: '',
    getBoundingClientRect: () => ({ x: 10, y: 10, width: 40, height: 40 }), getClientRects() { return [this.getBoundingClientRect()]; },
    getAttribute: () => null, hasAttribute: () => false, querySelectorAll: () => [],
  };
  const circle = { tagName: 'circle', nodeType: 1, children: [], getAttribute: name => ({ fill: 'url(#g)' })[name] ?? null,
    hasAttribute: name => name === 'fill', getBoundingClientRect: () => ({ x: 10, y: 10, width: 40, height: 40 }) };
  svg.children = [circle]; svg.childNodes = [circle];
  const body = { tagName: 'BODY', nodeType: 1, children: [svg], childNodes: [svg], textContent: '',
    getBoundingClientRect: () => ({ x: 0, y: 0, width: 400, height: 300 }), getClientRects() { return [this.getBoundingClientRect()]; },
    getAttribute: () => null, querySelectorAll: () => [] };
  const style = { display: 'block', visibility: 'visible', opacity: '1', backgroundColor: 'rgba(0, 0, 0, 0)', backgroundImage: 'none',
    borderTopWidth: '0px', borderTopStyle: 'none', borderTopColor: 'rgb(0, 0, 0)', borderTopLeftRadius: '0px', boxShadow: 'none',
    filter: 'none', maskImage: 'none', overflowX: 'visible', overflowY: 'visible', fill: 'url("#g")', stroke: 'none', strokeWidth: '0px' };
  const context = vm.createContext({ document: { body, documentElement: { clientWidth: 400, scrollHeight: 300 }, title: 'svg' },
    location: { origin: 'https://example.test', pathname: '/' }, innerWidth: 400, innerHeight: 300, scrollX: 0, scrollY: 0,
    getComputedStyle: () => style });
  vm.runInContext(CAPTURE, context);
  const capture = plain(context.captureWebDesign({ screenId: 'WEB-paint-server' }));
  assert.deepEqual(capture.coverage.omissions, [{ elementId: 'el-2', reason: 'SVG paint server is not an embedded PNG pattern' }]);
  assert.equal(capture.coverage.complete, false);
});

test('tab capture records each tab at its own document height and verifies each bottom text', async t => {
  const browser = await chromium();
  if (!browser) { t.skip('Chromium executable unavailable'); return; }
  const server = await serve();
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-feedback-tabs-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  try {
    // The fixture server runs in this process, so the CLI must not block its event loop.
    const run = (out, extra = []) => promisify(execFile)('node', [path.join(ROOT, 'tools/web_tabs_capture.mjs'),
      '--url', `http://127.0.0.1:${server.address().port}/tabs.html`, '--tabs', '.tabs', '--panel', '#panel-host',
      '--click', 'Beta', '--click', 'Alpha', '--width', '1280', '--height', '720', '--settle-ms', '0', '--chrome', browser.binary,
      '--out', path.join(dir, out), ...extra], { cwd: ROOT, encoding: 'utf8' });
    await run('document');
    const graph = JSON.parse(fs.readFileSync(path.join(dir, 'document/tabs-graph.json'), 'utf8'));
    writeEvidence('tabs-graph.json', graph);
    const screens = graph.nodes.filter(node => node.type === 'screen');
    const heights = screens.map(screen => screen.layout.height);
    assert.equal(new Set(heights).size, 2, 'each tab keeps its own document height: ' + heights);
    for (const [screen, label] of screens.map((screen, index) => [screen, ['Alpha', 'Beta'][index]])) {
      const marker = screen.elements.find(element => element.text?.characters === label + ' tab bottom marker');
      assert.ok(marker, `${label} bottom text missing`);
      assert.ok(marker.box.y + marker.box.height <= screen.layout.height);
      assert.deepEqual(plain([screen.coverage.extent, screen.coverage.complete, screen.coverage.lastText.elementId]), ['document', true, marker.id]);
    }
    await run('viewport', ['--extent', 'viewport']);
    const top = JSON.parse(fs.readFileSync(path.join(dir, 'viewport/tabs-graph.json'), 'utf8'));
    for (const screen of top.nodes.filter(node => node.type === 'screen')) {
      assert.equal(screen.layout.height, 720);
      assert.ok(!screen.elements.some(element => /tab bottom marker/.test(element.text?.characters || '')));
      assert.deepEqual(plain(screen.coverage.reasons), ['viewport extent requested']);
    }
  } finally {
    server.close();
  }
});
