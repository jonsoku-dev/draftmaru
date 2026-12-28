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
    response.writeHead(200, { 'content-type': 'text/html; charset=utf-8' }).end(fs.readFileSync(file, 'utf8').replace(/(?<=<title>).*(?=<\/title>)/, title => server.title ?? title));
  });
  return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve(server)));
}

async function chromium() {
  const { chromiumBinary, until, withChromiumPage } = await import('../tools/chromium_pipe.mjs');
  try { return { binary: chromiumBinary(), until, withChromiumPage }; }
  catch (_) { return null; }
}

async function capturePage(t, url, options, [width, height] = [1280, 720]) {
  const browser = await chromium();
  if (!browser) { t.skip('Chromium executable unavailable'); return null; }
  return browser.withChromiumPage(browser.binary, async ({ command, evaluate }) => {
    await command('Page.enable');
    await command('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
    await command('Page.navigate', { url });
    await browser.until(() => evaluate('document.readyState === "complete"'), Date.now() + 10000, 'page did not load');
    await evaluate('document.fonts.ready.then(() => true)');
    const capture = await evaluate('(() => {' + CAPTURE + ';return captureWebDesign(' + JSON.stringify(options) + ');})()');
    const witness = (await command('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true })).data;
    return { capture, witness, fonts: await evaluate('document.fonts.size') };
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
const textStyles = new Map();
class MockNode {
  constructor(type) {
    Object.assign(this, { id: String(nextId++), type, name: type, x: 0, y: 0, width: 0, height: 0, opacity: 1,
      fills: [], strokes: [], effects: [], children: [], data: {}, reactions: [], visible: true });
  }
  // As in Figma, no text is smaller than 1.
  set fontSize(value) { if (value < 1) throw Error('in set_fontSize: Expected number >= 1, got ' + value); this._fontSize = value; }
  get fontSize() { return this._fontSize; }
  resize(width, height) { this.width = width; this.height = height; }
  appendChild(node) {
    if (node.parent) node.parent.children = node.parent.children.filter(child => child !== node);
    node.parent = this; this.children.push(node);
  }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this); this.parent = null; }
  setPluginData(key, value) { this.data[key] = value; }
  // As in Figma, a shared style sets every text property, also the ones that it does not name.
  async setTextStyleIdAsync(id) {
    const { fontName, fontSize, lineHeight, letterSpacing, textDecoration } = textStyles.get(id);
    Object.assign(this, { textStyleId: id, fontName, fontSize, lineHeight, letterSpacing, textDecoration });
  }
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
  textStyles.clear();
  const page = new MockNode('PAGE');
  const images = new Map();
  const figma = {
    fileKey: 'file', currentPage: page, mixed: Symbol('mixed'),
    base64Encode: bytes => Buffer.from(bytes).toString('base64'), base64Decode: text => new Uint8Array(Buffer.from(text, 'base64')),
    createFrame: () => new MockNode('FRAME'), createComponent: () => new MockNode('COMPONENT'),
    createText: () => new MockNode('TEXT'), createRectangle: () => new MockNode('RECTANGLE'),
    createTextStyle() { const style = { id: `S:${textStyles.size}`, textDecoration: 'NONE', letterSpacing: { unit: 'PIXELS', value: 0 }, lineHeight: { unit: 'AUTO' } }; textStyles.set(style.id, style); return style; },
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
    const iconPlan = preparePlan(dir, capture), elements = iconPlan.web_design.screens[0].elements;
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

    // A word that its font draws as one picture is an icon, whatever the font is called.
    assert.equal(icon('word-font', 'image').sourceRole, 'icon-font');
    // The fill of a variable font is kept when the page's style sheet gives the font file, and listed when it does not.
    const pixels = name => capture.canvases.find(item => item.id === icon(name, 'image').id).canvas.dataUrl;
    assert.notEqual(pixels('filled-word-font'), pixels('word-font'));
    assert.equal(observed.fonts, 3, 'the page keeps only its own fonts');
    icon('split-font', 'image');
    assert.ok(capture.limitations.includes('icon font drawn without its variation settings, such as fill'));
    // An opened accordion turns its arrow.
    assert.deepEqual(icon('open-arrow').at, [130, 6, 20, 20]);
    has('open-arrow', 'matrix(-1 0 0 -1 20 20) scale(1.25)');
    assert.deepEqual(icon('turned-mask').at, [0, 0, 24, 24]);
    has('turned-mask', 'matrix(0 1 -1 0 24 0)', 'fill="#cc0000"');
    // White icons need the gradient behind them.
    assert.deepEqual(icon('fade-down', 'frame').paint, { linearGradient: { angle: 180, stops: [{ position: 0, color: '#712cf9' }, { position: 1, color: '#712cf980' }] } });
    assert.deepEqual(icon('fade-corner', 'frame').paint.linearGradient, { angle: 165.96,
      stops: [{ position: 0, color: '#ff000000' }, { position: .5, color: '#ff0000' }, { position: 1, color: '#0000ff' }] });
    assert.deepEqual(icon('fade-pixels', 'frame').paint, { background: '#00ff00', linearGradient: { angle: 90, stops: [{ position: .25, color: '#000000' }, { position: .75, color: '#ffff00' }] } });
    assert.ok(!row('stripes').some(element => element.paint?.linearGradient), 'a repeated pattern is no single gradient');
    // Figma would give the shadow of an empty frame to the icon in it.
    assert.deepEqual([icon('empty-shadow', 'frame').paint, capture.limitations.includes('shadow of a transparent box')], [{ borderRadius: 8 }, true]);
    // A shadow without blur is a line of its own.
    assert.deepEqual(row('line-shadow').map(element => [element.box.height, element.paint]),
      [[21, { borderColor: '#0000cc', borderSides: { top: 0, right: 0, bottom: 1, left: 0 } }], [20, { borderColor: '#cc0000', borderWidth: 1 }], [20, {}]]);
    assert.equal(icon('code-link', 'text').text.characters, 'mask-size');
    // The closed part of <details> has a measured place, but nobody sees it.
    assert.deepEqual(row('closed-details').filter(element => element.text).map(element => element.text.characters.trim()), ['More']);
    assert.deepEqual(icon('closed-details').at.slice(0, 1), [0]);
    has('closed-details', '<polygon');
    // Bullets and numbers where Chromium draws them.
    assert.deepEqual([icon('bullet', 'frame').at.slice(0, 1), icon('bullet', 'frame').box.width, icon('bullet', 'frame').paint], [[25], 4, { background: '#222222', borderRadius: 2 }]);
    assert.deepEqual(icon('ring', 'frame').paint, { borderColor: '#222222', borderWidth: 1, borderRadius: 2.5 });
    assert.deepEqual(row('number').filter(element => element.text).map(element => element.text.characters), ['9.', 'Nine', '26.', 'Next', 'AA.', 'Last']);
    assert.deepEqual(row('own-bullet').map(element => element.text.characters), ['–', 'Dash']);
    assert.ok(capture.limitations.includes('list bullets and numbers'), 'a counter without a rule here is listed');
    // One background per line, so that the words before it stay readable.
    const [first, second] = row('wrapped-code').filter(element => element.paint?.background === '#eeeeee').map(element => element.box);
    assert.ok(first.x > second.x && first.y < second.y, JSON.stringify([first, second]));
    // A logo loses its blur, not itself.
    has('soft-logo', '<stop offset="0.25"', 'stop-opacity="0.5"', 'fill="url(#a)"');
    assert.ok(JSON.parse(fs.readFileSync(path.join(dir, 'graph.json'), 'utf8')).nodes[1].limitations.includes('filter inside an SVG'));

    // The Figma side draws the whole page and finds each gradient again, above the color it lies on.
    const { page, result } = await applyPlan(iconPlan);
    assert.equal(result.receipt.screens[0].gradients.length, elements.filter(element => element.paint?.linearGradient).length);
    assert.deepEqual(plain(byElement(page, icon('fade-pixels', 'frame').id).fills.map(fill => fill.type)), ['SOLID', 'GRADIENT_LINEAR']);
    for (const part of [/-marker$/, /-shadow-\d+$/]) assert.ok(capture.screen.elements.some(element => part.test(element.id)), String(part));
    // What lies above in the page lies above in the import, also inside a layer without a frame.
    assert.deepEqual(row('stacked').map(element => element.kind), ['frame', 'vector']);
    // A link keeps the look of what is in it, and shows no hidden words.
    assert.equal(icon('badge', 'frame').paint.background, '#ff0000');
    assert.deepEqual([icon('badge', 'text').text.color, icon('hidden-label', 'text').text.characters], ['#ffffff', 'Overview']);
    assert.deepEqual([icon('framed-logo', 'frame').at, icon('framed-logo', 'frame').paint, icon('framed-logo').at], [[0, 0, 30, 30], { borderColor: '#cc0000', borderWidth: 2 }, [5, 5, 20, 20]]);
    assert.deepEqual([icon('tab-corners', 'frame').paint, icon('circle', 'frame').paint.borderRadius], [{ background: '#eeeeee', cornerRadii: [8, 4, 0, 0] }, 24]);
    const tab = byElement(page, icon('tab-corners', 'frame').id);
    assert.deepEqual([tab.topLeftRadius, tab.topRightRadius, tab.bottomRightRadius, tab.bottomLeftRadius], [8, 4, 0, 0]);
    assert.deepEqual(row('hidden-skip'), []);
    assert.deepEqual(icon('wide-stops', 'frame').paint.linearGradient.stops, [{ position: 0, color: '#808080' }, { position: 1, color: '#ffffff' }]);
    assert.equal(icon('oklab-fade', 'frame').paint.linearGradient.stops.length, 5);
    assert.ok(![...row('moved-fade'), ...row('fade-edge')].some(element => element.paint?.linearGradient), 'only a gradient that fills its box is one');
    assert.deepEqual(icon('turned-back').at.slice(2), [24, 24]);
    assert.ok(!icon('turned-back').svg.includes('matrix('), icon('turned-back').svg);
    assert.deepEqual([icon('padded-item', 'frame').at, icon('late-label', 'frame').at], [icon('bullet', 'frame').at, icon('bullet', 'frame').at]);
    assert.deepEqual(row('own-marker').map(element => element.text.characters), ['Item']);
    assert.equal(icon('pale-hint', 'text').text.color, '#00000080');
    assert.deepEqual(row('soft-hyphen').map(element => element.text.characters), ['extra-', 'ordinary']);

    // The paint order of CSS: an open menu over the next block, a glow behind its card, a line behind its words, a float over a background.
    const colors = name => row(name).map(element => element.text?.characters || element.paint?.background);
    const parents = name => row(name).map((element, index, all) => element.path.length - all[0].path.length);
    assert.deepEqual([colors('menu'), parents('menu')], [['#2222dd', '#eeeeee', 'Menu', '#ffdd00'], [0, 0, 1, 1]]);
    // The row has a line but makes no layer of its own, so the glow goes behind it too.
    assert.deepEqual([colors('glow'), parents('glow')], [['#ee1111', '#eeeeee'], [0, 1]]);
    assert.deepEqual(colors('underline'), ['#ffdd00', 'Heading']);
    assert.deepEqual(colors('float'), ['#eeeeee', '#ee1111']);
    // An empty box for the click effect does not change a button; two lines are no single label.
    assert.deepEqual(row('ripple').map(element => [element.kind, element.text?.characters]), [['component', 'Save']]);
    assert.equal(row('ripple')[0].props.labelBox.x, 20);
    // Chrome draws an unstyled control with a thin round line, not with the border that it reports.
    assert.deepEqual(row('plain-controls').filter(element => element.paint?.borderWidth || element.paint?.borderSides).map(element => [element.paint.borderWidth, element.paint.borderColor, element.paint.borderRadius]),
      [[1, '#767676', 2], [1, '#7676764d', 2], [1, '#767676', 2], [2, '#000000', undefined], [1, '#767676', 2]]);
    const [go] = row('plain-controls').filter(element => element.text?.characters === 'Go');
    assert.equal(go?.text.textAlignHorizontal, 'center', 'the label of a submit button comes from its markup');
    assert.deepEqual(row('font-list').filter(element => element.text).map(element => element.text.fontFamily), ['Arial', 'system-ui'], 'the font that draws, not the first name');
    const looks = row('text-look').filter(element => element.text).map(element => [element.text.characters === 'Next' ? 'Next' : element.text.characters.trim() + ' ', element.text.textDecoration, element.text.italic]);
    assert.deepEqual(looks.filter(look => look[1] || look[2]), [['link ', 'underline', undefined], ['slanted ', undefined, true], ['old ', 'line-through', undefined], ['part ', 'underline', undefined], ['Next', 'underline', undefined]]);
    const nativeText = words => page.findAll(node => node.type === 'TEXT' && node.characters.trim() === words)[0];
    assert.equal(nativeText('link').textDecoration, 'UNDERLINE');
    assert.equal(nativeText('old').textDecoration, 'STRIKETHROUGH');
    assert.deepEqual(row('two-lines').map(element => element.text?.characters), [undefined, 'Buy', 'now']);
    assert.deepEqual(row('wrapped-link').map(element => [element.kind, element.text.characters]), [['text', 'Read the'], ['text', 'whole story']]);
    assert.deepEqual(row('ghost-button').map(element => [element.kind, element.paint]), [['frame', { borderColor: '#222222', borderWidth: 1, borderRadius: 4 }], ['component', { borderRadius: 4 }]]);
    assert.deepEqual(row('ring-offset').map(element => element.paint.borderColor), ['#2222dd', '#ffffff', undefined]);
    assert.deepEqual(row('padded-photo').map(element => [element.kind, element.box.width, element.paint?.borderRadius, element.clipsContent]), [['frame', 40, 20, false], ['frame', 20, 10, true], ['vector', 20, undefined, undefined]]);
    assert.deepEqual(icon('small-file').at, [0, 0, 24, 24]);
    assert.ok(!row('flipped-fade').some(element => element.paint?.linearGradient), 'a turned gradient would run the wrong way');
    assert.deepEqual(icon('oklch-fade', 'frame').paint.linearGradient.stops.map(stop => stop.color), ['#ffffff', '#aeaeae', '#636363', '#222222', '#000000']);
    assert.equal(icon('hard-edge', 'frame').paint.linearGradient.stops[0].color, '#0000ff');

    // What the page cannot read stays visible as a named gap, and the page itself is unchanged.
    assert.deepEqual(capture.coverage.omissions.map(item => item.reason), ['external SVG sprite', 'text of a form control is not read', 'form control drawn by the browser', 'embedded page (iframe)']);
    // Each gap is a use of one shared component, in its place, with its ID and reason.
    const gaps = page.findAll(node => node.getPluginData('draftmaru-web-gap')), markers = gaps.filter(node => node.name.startsWith('Not imported: '));
    assert.deepEqual(plain(result.receipt.screens[0].unsupported.map(item => item.node_id).sort()), gaps.map(node => node.id).sort());
    assert.deepEqual(plain(markers.map(node => node.type)), ['COMPONENT', 'INSTANCE', 'INSTANCE']);
    const embedded = icon('embedded', 'annotation'), marker = byElement(page, embedded.id);
    assert.deepEqual([marker.name, marker.width, marker.height], [`Not imported: embedded page (iframe) · ${embedded.id}`, embedded.box.width, embedded.box.height]);
    assert.equal(JSON.parse(marker.getPluginData('draftmaru-web-gap')).label, 'embedded page (iframe)');
    assert.match(byElement(page, icon('styled-select', 'frame').id).name, /not imported: text of a form control is not read$/);
  } finally {
    server.close();
  }
});

test('neighbors in a table with border-collapse share one line', async t => {
  const cells = '<tr><td>A</td><td>B</td><td>C</td></tr>', heads = cells.replace(/td/g, 'th');
  // Lines on the way through the last row, and down through the last column: [width, color].
  const thin = '#cccccc', cases = [
    ['td,th{border:1px solid #ccc}', heads + cells, Array(4).fill([1, thin]), Array(3).fill([1, thin])],
    ['table{border:1px solid #000} td{border:1px solid #ccc}', cells + cells, Array(4).fill([1, thin]), Array(3).fill([1, thin])],
    ['table{border:2px solid #000} td{border:1px solid #ccc}', cells + cells, [[2, '#000000'], [1, thin], [1, thin], [2, '#000000']], [[2, '#000000'], [1, thin], [2, '#000000']]],
    ['tr{border-width:1px 0;border-style:solid;border-color:#ccc} td{border-width:0 1px;border-style:solid;border-color:#ccc}', cells + cells, Array(4).fill([1, thin]), Array(3).fill([1, thin])],
    ['tr{border-bottom:1px solid #ccc}', cells + cells, [], [[1, thin], [1, thin]]],
    ['th{border-bottom:2px solid #000} td{border-top:1px solid #ccc}', heads + cells, [], [[2, '#000000']]],
    ['td{border:1px solid #ccc}', '<tr><td>A</td><td>B</td><td rowspan="2">C</td></tr><tr><td>D</td><td>E</td></tr>', Array(4).fill([1, thin]), [[1, thin], [1, thin]]],
    ['table{border-collapse:separate;border-spacing:0} td{border:1px solid #ccc}', cells, Array(6).fill([1, thin]), [[1, thin], [1, thin]]],
    // The background of a cell hides the line of its row, so another line has to show.
    ['thead tr{border-bottom:2px solid #000} th{border:1px solid #ccc;background:#f5f5f5} td{border:1px solid #ccc}', `<thead>${heads}</thead>${cells}`, Array(4).fill([1, thin]), Array(3).fill([1, thin])],
    ['thead tr{border-bottom:2px solid #000} th{background:#f5f5f5} td{border:1px solid #ccc}', `<thead>${heads}</thead>${cells}`, Array(4).fill([1, thin]), [[1, thin], [1, thin]]],
    ['thead tr{border-bottom:2px solid #000} td{border:1px solid #ccc;background:#eeeeff}', `<thead>${heads}</thead>${cells}`, Array(4).fill([1, thin]), [[2, '#000000'], [1, thin]]],
    ['tr{border-bottom:2px solid #e00} td{border-bottom:1px solid #ccc;background:#eeeeff}', cells + cells, [], [[1, thin], [1, thin]]],
    // A heading for screen readers only, or a transparent one, lies on the table and hides no line of it.
    ['td,th{border:1px solid #ccc} thead{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap}', `<thead>${heads}</thead>${cells}`, Array(4).fill([1, thin]), [[1, thin], [1, thin]]],
    ['td,th{border:1px solid #ccc} thead{opacity:0}', `<thead>${heads}</thead>${cells}`, Array(4).fill([1, thin]), [[1, thin], [1, thin]]],
  ];
  for (const [css, rows, along, down] of cases) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Table</title><style>table{border-collapse:collapse;width:300px} td,th{height:30px;text-align:left} ${css}</style><table>${rows}</table>`), { screenId: 'WEB-table' });
    if (!observed) return;
    const { elements } = observed.capture.screen, words = elements.filter(element => element.text);
    const { box: { y } } = words.at(-1), { box: { x } } = words.find(element => element.text.characters === 'C');
    const lines = (axis, size, point, start, length, sides) => plain(elements.filter(element => element.paint && element.box[axis] <= point && element.box[axis] + element.box[size] > point)
      .flatMap(({ box, paint }, index, layers) => sides.map((side, end) => {
        const width = paint.borderWidth ?? paint.borderSides?.[side] ?? 0, middle = box[start] + (end ? box[length] - width / 2 : width / 2);
        const hidden = layers.slice(index + 1).some(above => above.paint.background && above.box[start] < middle && above.box[start] + above.box[length] > middle);
        return [hidden ? 0 : width, paint.borderColor, middle];
      })).filter(line => line[0]).sort((a, b) => a[2] - b[2]).map(line => line.slice(0, 2)));
    assert.deepEqual(lines('y', 'height', y + 3, 'x', 'width', ['left', 'right']), along, css);
    assert.deepEqual(lines('x', 'width', x + 3, 'y', 'height', ['top', 'bottom']), down, css);
  }
});

test('SVG patterns without one-to-one PNG geometry are omitted with reasons instead of approximated', async t => {
  const server = await serve();
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/patterns.html`, { screenId: 'WEB-patterns' });
    if (!observed) return;
    const { capture } = observed;
    // No stretched texture, no stroke-less ring, no image above a later shape, no dropped clip: each SVG is omitted whole.
    // Only the exact tiles survive: one in user space as an 80 × 80 circle, and one in a rectangle whose corners grow with its SVG.
    assert.deepEqual(plain(capture.canvases.filter(item => item.canvas.status === 'captured').map(item => [item.canvas.captureMode, item.box.width, item.box.height, item.paint.borderRadius])),
      [['svg-pattern-image', 80, 80, 40], ['svg-pattern-image', 80, 80, 12]]);
    assert.deepEqual(capture.screen.elements.filter(element => element.kind === 'vector'), []);
    assert.deepEqual(capture.coverage.omissions.map(row => row.reason), [
      'SVG pattern does not fill its shape once (tiled or offset)', 'SVG pattern shape has a stroke',
      'SVG content paints after the pattern image', 'SVG pattern shape has partial opacity',
      'SVG pattern image aspect differs from its shape', 'SVG pattern shape is transformed',
      'SVG pattern shape is clipped, masked or filtered', 'SVG beside the pattern image is too complex', 'SVG pattern image does not fill its tile once']);
    assert.deepEqual(plain([capture.coverage.complete, capture.coverage.reasons]), [false, ['unsupported content omitted']]);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-patterns-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const { result } = await applyPlan(preparePlan(dir, capture));
    const screen = result.receipt.screens[0];
    assert.deepEqual(plain(screen.unsupported.map(({ element_id, label }) => ({ element_id, label }))), capture.coverage.omissions.map(row => ({ element_id: row.elementId, label: 'SVG has no vector form: ' + row.reason })));
    assert.deepEqual(plain([screen.coverage.complete, screen.coverage.reasons]), [false, ['unsupported content omitted']]);
  } finally {
    server.close();
  }
});

test('a text font with icon in its name stays text', async t => {
  const html = ['Roboto SemiCondensed', 'Lexicon'].map(name => `<style>@font-face{font-family:"${name}";src:local("Arial"),local("Liberation Sans")}</style><div style="font:20px '${name}'"><p>Welcome</p><p>Price: 20 EUR</p><p>OK</p></div>`).join('');
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>Names</title>' + html + '<p style="font:20px \'Shop Icons\'">a</p>'), { screenId: 'WEB-font-names' });
  if (!observed) return;
  const { screen, canvases } = observed.capture;
  assert.deepEqual(screen.elements.map(element => element.text.characters), ['Welcome', 'Price: 20 EUR', 'OK', 'Welcome', 'Price: 20 EUR', 'OK']);
  assert.equal(canvases.length, 1);
});

test('an icon beside a word stays a picture when the icon font takes its letters from another font', async t => {
  const html = `<!doctype html><meta charset="utf-8"><title>Icons</title><style>p,a{font:20px 'my-icons',Arial} a::before{content:"\\e900  Save"}</style><p>&#xe900; Home</p><p>&#xf0415; Search</p><a></a><p>Welcome</p>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-icon-words' });
  if (!observed) return;
  const { screen, canvases, limitations } = observed.capture;
  assert.deepEqual(screen.elements.filter(element => element.text).map(element => element.text.characters), ['Welcome']);
  assert.deepEqual(canvases.map(item => item.sourceRole), ['icon-font', 'icon-font', 'icon-font']);
  assert.ok(limitations.includes('icon font glyphs captured as images'));
});

test('spaces and tabs stay where the page keeps them', async t => {
  const html = `<!doctype html><title>Code</title><style>body{font:16px Arial} pre,p{font-family:Courier New}</style>
    <pre>if (a) {\n    b;\n\tc;\nab\td;   \n}</pre><pre>  one\t2</pre><pre style="tab-size:2">\tx</pre>
    <p style="white-space:pre-wrap">    wrap</p><p style="white-space:pre-line">  a   line\n  next</p><p>  plain   words </p>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-code' });
  if (!observed) return;
  const lines = observed.capture.screen.elements.map(element => element.text.characters);
  assert.deepEqual(lines, ['if (a) {', '    b;', '        c;', 'ab      d;   ', '}', '  one   2', '  x', '    wrap', 'a line', 'next', 'plain words']);
});

test('vertical text stays one layer and is named', async t => {
  const html = `<!doctype html><title>Vertical</title><style>body{font:16px Arial} p{writing-mode:vertical-rl;height:60px}</style><p>Vertical text wraps <b>here</b></p>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-vertical' });
  if (!observed) return;
  const { screen, limitations } = observed.capture;
  assert.deepEqual(screen.elements.map(element => element.text.characters), ['Vertical text wraps ', 'here']);
  assert.deepEqual(plain(limitations), ['vertical text drawn horizontally']);
  const [{ box }] = screen.elements;
  assert.ok(box.width > 40 && box.height > 50 && box.height <= 60, JSON.stringify(box));
});

test('upright letters of vertical text stay in their columns', async t => {
  for (const [text, look] of [['吾輩は猫である。名前はまだ無い。どこで生れたか', ''], ['MENUANDWORDS', 'text-orientation:upright;word-break:break-all']]) {
    const html = `<!doctype html><title>Columns</title><style>body{margin:0;font:16px Arial} p{writing-mode:vertical-rl;margin:0;height:130px;${look}}</style><p>${text}</p>`;
    const observed = await capturePage(t, 'data:text/html;charset=utf-8,' + encodeURIComponent(html), { screenId: 'WEB-columns' });
    if (!observed) return;
    const { elements } = observed.capture.screen;
    assert.deepEqual(elements.map(element => element.text.characters), [...text]);
    assert.ok(elements.every(element => element.box.width < 30 && element.box.height < 30), JSON.stringify(elements.map(element => element.box)));
    assert.ok(elements.at(-1).box.x < elements[0].box.x && elements[1].box.y > elements[0].box.y, 'columns run down and to the left');
    assert.deepEqual(plain(observed.capture.limitations), ['vertical text drawn horizontally']);
  }
});

test('capitalized text starts each word as the browser does', async t => {
  const html = '<!doctype html><title>Words</title><p style="text-transform:capitalize">sign-in (beta) for “new” users/admins, it\'s o’neil \'quoted\' 3rd and_under _so node.js 日本foo</p><p style="text-transform:capitalize"><b>hel</b>lo<i> new</i> <span>wor</span><u>ld</u><br>end</p>';
  const observed = await capturePage(t, 'data:text/html;charset=utf-8,' + encodeURIComponent(html), { screenId: 'WEB-capitals' });
  if (!observed) return;
  assert.deepEqual(observed.capture.screen.elements.map(element => element.text.characters), ["Sign-In (Beta) For “New” Users/Admins, It's O’neil 'Quoted' 3rd And_under _So Node.Js 日本Foo", 'Hel', 'lo', ' New', 'Wor', 'ld', 'End']);
});

test('text that the browser cuts off ends with the same dots', async t => {
  const cut = 'width:100px;overflow:hidden;', line = cut + 'white-space:nowrap;text-overflow:ellipsis', lines = cut + 'display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2';
  for (const [style, words, drawn] of [[line, 'A long title that does not fit', ['A long title t…']], [line, 'Fits', ['Fits']], [line, 'A long <b>title that does</b> not fit', ['A long ', 'title…']],
    [lines, 'A long title that needs more than two lines', ['A long title', 'that needs…']], [lines, 'Two short lines', ['Two short', 'lines']]]) {
    const observed = await capturePage(t, 'data:text/html;charset=utf-8,' + encodeURIComponent(`<!doctype html><title>Cut</title><style>body{font:16px Arial,"Liberation Sans"}</style><p style="${style}">${words}</p>`), { screenId: 'WEB-cut' });
    if (!observed) return;
    const { screen, limitations } = observed.capture, texts = screen.elements.filter(element => element.text);
    assert.deepEqual(plain([limitations, texts.flatMap(element => element.text.characters.split('\n'))]), [[], drawn], words);
    assert.ok(texts.every(element => element.box.x + element.box.width <= 108.5), words);
  }
});

test('a visible part of a hidden box arrives without the box', async t => {
  const html = `<!doctype html><title>Hidden</title><style>body{font:16px Arial} div{visibility:hidden;background:#ff0000} b,i{visibility:visible} div::before{content:"Before"}</style>
    <div>Hidden <b>Shown</b><img alt="" src="x.png"><input><ul><li>Item</li></ul></div><div style="height:0;overflow:hidden"><b>Cut away</b></div>
    <div style="overflow:auto;height:30px"><p style="height:90px">Scroll</p></div><div style="opacity:0"><b>Clear</b></div><div style="display:none"><b>None</b></div><p style="visibility:collapse">Collapsed <i>Seen</i></p>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-hidden' });
  if (!observed) return;
  const { screen, images, coverage } = observed.capture;
  assert.deepEqual(screen.elements.map(element => [element.kind, element.text?.characters]), [['text', 'Shown'], ['text', 'Seen']]);
  assert.deepEqual(plain([images.length, coverage.reasons]), [0, []]);
});

test('a positioned box leaves the clipping frames that do not hold it', async t => {
  // How many frames lie around an absolute and a fixed box.
  const cases = [['<div>BOX</div>', 0, 0], ['<div style="position:relative">BOX</div>', 1, 0], ['<div style="transform:scale(1)">BOX</div>', 1, 1], ['<div style="will-change:transform">BOX</div>', 1, 1],
    ['<div style="contain:paint">BOX</div>', 1, 1], ['<div style="isolation:isolate">BOX</div>', 0, 0], ['<div><section>BOX</section></div>', 0, 0], ['<div><section style="position:relative">BOX</section></div>', 2, 0],
    ['<div><section style="filter:blur(0px)">BOX</section></div>', 2, 2], ['<main><div>BOX</div></main>', 1, 0], ['<div style="opacity:.5">BOX</div>', 1, 1], ['<div><section style="opacity:.5">BOX</section></div>', 2, 2]];
  const page = list => `<!doctype html><title>Menu</title><style>div{overflow:hidden;width:120px;height:40px;background:#ccddee} section{height:20px;background:#ffffff} main{position:relative;overflow:hidden;height:300px}
    p,i::before{content:"";margin:0;width:150px;height:90px;background:#ffcc66}</style>` + ['absolute', 'fixed'].map(position => `<style>.${position},.${position}::before{position:${position}}</style>`
      + list.flatMap(([html]) => [html.replace('BOX', `<p class="${position}">Open</p>`), html.replace('BOX', `<i class="${position}"></i>`)]).join('')).join('');
  for (const [list, limitations] of [[cases.slice(0, 10), []], [cases.slice(10), ['positioned content cut off at a translucent box']]]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(page(list)), { screenId: 'WEB-escape' });
    if (!observed) return;
    const depths = observed.capture.screen.elements.filter(element => element.paint?.background === '#ffcc66').sort((a, b) => a.id.localeCompare(b.id, 'en', { numeric: true })).map(element => element.path.length);
    assert.deepEqual(depths, [1, 2].flatMap(index => list.flatMap(depth => [depth[index], depth[index]])));
    assert.deepEqual(plain(observed.capture.limitations), limitations);
  }
});

test('a positioned box that leaves a clipping frame keeps its place in the paint order', async t => {
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Order</title><style>body{margin:0} div,p{margin:0;height:50px;background:#ccddee} div{overflow:hidden} p{position:absolute;top:0;width:150px}</style>
    <div aria-label="card"><p>Menu</p></div><div aria-label="next"></div><div aria-label="apart" style="isolation:isolate"><p style="z-index:9">Inner</p></div><p style="z-index:1" aria-label="top">Top</p>`), { screenId: 'WEB-escape-order' });
  if (!observed) return;
  const tops = observed.capture.screen.elements.filter(element => !element.path.length);
  assert.deepEqual(tops.map(element => element.name), ['card', 'next', 'p', 'apart', 'p', 'top']);
});

test('text, borders and corners of a scaled box have the size that the browser draws', async t => {
  const card = 'position:absolute;left:0;top:0;margin:0;width:400px;height:100px;box-sizing:border-box;border:8px solid #ff0000;border-radius:40px;padding:16px;font:32px/40px Arial;letter-spacing:2px;box-shadow:0 4px 8px 2px #000000';
  const look = async (style, inside = 'Half') => {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Scaled</title><style>body{margin:0} i{display:block} i::before{content:"";position:absolute;width:20px;height:20px;border:4px solid #0000ff;transform:translate(10px,10px)}</style><main style="${card};${style}">${inside}</main>`), { screenId: 'WEB-scaled' });
    return observed && plain(observed.capture);
  };
  const half = { borderWidth: 4, borderColor: '#ff0000', borderRadius: 20, effects: [{ type: 'DROP_SHADOW', x: 0, y: 2, blur: 4, spread: 1, color: '#000000' }] };
  for (const style of ['transform-origin:0 0;transform:scale(.5)', 'transform-origin:0 0;scale:.5', 'zoom:.5', 'transform-origin:0 0;transform:scale(-.5,.5) translateX(-400px)', 'transform-origin:0 0;transform:scale3d(.5,.5,1) translateZ(1px)']) {
    const capture = await look(style + ';background:#ffffff');
    if (!capture) return;
    const [box, text] = capture.screen.elements;
    assert.deepEqual([box.box.width, box.paint], [200, { background: '#ffffff', ...half }], style);
    assert.deepEqual([text.text.fontSize, text.text.lineHeight, text.text.letterSpacing], [16, 20, 1], style);
  }
  // Parts with a style of their own, and an inline element, which ignores its transform.
  const parts = await look('transform-origin:0 0;transform:scale(.5);background:#ffffff;display:flex', '<i></i><input placeholder="Hint" style="font:20px Arial;border:0"><button style="font:20px Arial"><b style="font-weight:400">Go</b></button><p><span style="transform:scale(3)">Words</span></p>');
  const { elements } = parts.screen, [main] = elements, pseudo = elements.find(element => element.name === 'before');
  assert.deepEqual([main.layoutHints.padding, pseudo.paint, pseudo.box.x, pseudo.box.width], [[12, 12, 12, 12], { borderWidth: 2, borderColor: '#0000ff' }, 17, 14]);
  assert.deepEqual(elements.filter(element => element.text).map(element => [element.kind, element.text.characters, element.text.fontSize]), [['text', 'Hint', 10], ['component', 'Go', 10], ['text', 'Words', 16]]);
  assert.deepEqual(parts.limitations, []);
  // The browser writes the radius of a pill as 3.35544e+07px.
  assert.equal((await look('transform-origin:0 0;transform:scale(.12);width:1200px;height:600px;border-radius:calc(infinity*1px);background:#ffffff')).screen.elements[0].paint.borderRadius, 36);
  const tiny = await look('transform-origin:0 0;transform:scale(.05);width:1280px;font-size:16px;background:#ffffff', 'Thumbnail words');
  assert.equal(tiny.screen.elements[1].text.fontSize, 1);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-tiny-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  assert.equal((await applyPlan(preparePlan(dir, tiny))).result.receipt.screens.length, 1);
  assert.deepEqual((await look('transform:scale(1,.5);background:#ffffff')).limitations, ['unevenly scaled text, borders and corners']);
  assert.deepEqual((await look('border:0;border-radius:0;box-shadow:none;transform:scale(1,.5);background:#ffffff', '')).limitations, []);
});

test('a dialog or popover stays when the side of the flip card that opened it turns away', async t => {
  const side = 'position:absolute;inset:0;margin:0;backface-visibility:hidden', flip = 'transform:rotateY(180deg)';
  for (const [layer, open, word] of [['<dialog id="opened">Dialog text</dialog>', 'opened.showModal()', 'Dialog text'], ['<div popover id="opened">Menu text</div>', 'opened.showPopover()', 'Menu text'],
    ['<dialog id="opened" style="backface-visibility:hidden">Dialog text</dialog>', 'opened.showModal()', 'Dialog text'],
    ['<div id="host"></div>', 'host.attachShadow({mode:"open"}).innerHTML="<dialog>Shadow text</dialog>";host.shadowRoot.firstChild.showModal()', 'Shadow text']]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Flip</title><div style="position:relative;height:40px;width:90px;transform-style:preserve-3d"><p style="${side}">Front</p><div style="${side};${flip}"><p>Back</p>${layer}</div></div><script>${open}</script>`), { screenId: 'WEB-flip' });
    if (!observed) return;
    assert.deepEqual(plain(observed.capture.screen.elements.filter(element => element.text).map(element => element.text.characters)).sort(), [word, 'Front'].sort(), layer);
  }
});

test('only the side of a flip card that the browser shows arrives', async t => {
  const card = (css, back = 'transform:rotateY(180deg)', front = '') => `<div class="card" style="${css}"><p style="${front}">Front</p><p style="${back}">Back</p></div>`, flip = 'transform:rotateY(180deg)', deep = 'transform-style:preserve-3d';
  const inner = (css, html) => `<div class="card" style="${deep};${css}">${html}</div>`, slotted = (css, rule = '') => `<div><template shadowrootmode="open"><style>div{position:relative;height:40px;width:90px} ${rule}</style>${inner(css, '<slot name="front"></slot><slot name="back"></slot>')}</template><p slot="front">Front</p><p slot="back" style="${flip}">Back</p></div>`;
  const wrapped = (css, own = '') => inner(css, `<div style="display:contents;${own}"><p>Front</p><p style="${flip}">Back</p></div>`), away = 'slot{backface-visibility:hidden}';
  const cases = [[slotted(''), 'Front'], [slotted(flip), 'Back'], [slotted(flip, away), 'Back'], [wrapped(''), 'Front'], [wrapped(flip), 'Back'], [wrapped(flip, 'backface-visibility:hidden'), 'Back'],
    [card(''), 'Front'], [card(deep), 'Front'], [card(`${deep};${flip}`), 'Back'], [card(`${deep};rotate:y 180deg`, 'rotate:0 1 0 180deg'), 'Back'], [card(`${deep};backface-visibility:hidden;${flip}`), 'Back'], [card(`${deep};${flip};overflow:hidden`), 'Front'],
    [card(flip), 'Front'], [card(`backface-visibility:hidden;${flip}`), ''], [card(deep, 'scale:-1 1'), 'Front Back'], [card(deep, 'transform:rotateX(180deg)', 'transform:rotate(180deg)'), 'Front'], [card(deep, `${flip};position:static;display:inline`), 'Front Back'],
    ['<style>.mark::before{content:"Shown"} .mark::after{content:"Away"} .mark::before,.mark::after{display:block;backface-visibility:hidden} .mark::after{transform:rotateY(180deg)}</style><div class="mark"></div>', 'Shown']];
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Flip</title><style>section{height:50px} .card{position:relative;height:40px;width:90px} p{position:absolute;inset:0;margin:0;backface-visibility:hidden}</style>`
    + cases.map(([html]) => `<section>${html}</section>`).join('')), { screenId: 'WEB-flip' });
  if (!observed) return;
  const { elements } = observed.capture.screen;
  for (const [index, section] of elements.filter(element => element.name === 'section').entries())
    assert.equal(elements.filter(element => element.text && element.path.includes(section.id)).map(element => element.text.characters).join(' '), cases[index][1], cases[index][0]);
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

test('quotation marks and counters that the browser adds arrive as text', async t => {
  const html = `<!doctype html><title>Quotes</title><style>blockquote::before{content:open-quote} cite::before{content:no-open-quote}</style><q>Said</q><div lang="fr"><q>Dehors<q>dedans</q></q></div><blockquote>Written</blockquote><cite>Named</cite><q style="quotes:none">Plain</q>
    <style>main{counter-reset:part} h2{counter-increment:part;counter-reset:row} h2::before{content:counter(part,upper-roman) ". "} h3::before{counter-increment:row;content:counter(part) "." counter(row) " "}
      ol{counter-reset:item;list-style:none} li{counter-increment:item} li::before{content:counters(item,"-") " "}</style>
    <main><h2>One</h2><h3>a</h3><h3>b</h3><h2>Two</h2><h3>c</h3><ol><li>x<ol><li>y</li></ol></li><li>z</li></ol></main>`;
  const observed = await capturePage(t, 'data:text/html;charset=utf-8,' + encodeURIComponent(html), { screenId: 'WEB-quotes' });
  if (!observed) return;
  const { screen, coverage } = observed.capture;
  assert.equal(screen.elements.filter(element => element.text).map(element => element.text.characters).join('|'),
    '“|Said|”|«|Dehors|«|dedans|»|»|“|Written|Named|Plain|I. |One|1.1 |a|1.2 |b|II. |Two|2.1 |c|1 |x|1-1 |y|2 |z');
  assert.equal(coverage.omissions, undefined);
});

test('the mark that a page draws in a checkbox or switch arrives in its place', async t => {
  const mark = 'content:"";display:block;width:10px;height:10px;', html = `<!doctype html><title>Marks</title><style>input,progress{appearance:none;width:44px;height:24px;background:#7c3aed}
    .fill::before,progress::after{${mark}background:#ffffff} .shade::before{${mark}box-shadow:inset 1em 1em #ffffff} .clear::before{${mark}box-shadow:0 0 #0000} .off::before{${mark}background:#ffffff;transform:scale(0)}</style>
    <input type="checkbox" class="fill"><input type="radio" class="shade"><input type="range" class="fill"><input type="date" class="fill"><progress></progress>
    <input type="checkbox" class="clear"><input type="checkbox" class="off"><input type="text" class="fill"><input type="submit" value="" class="fill">`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-marks' });
  if (!observed) return;
  const { elements } = observed.capture.screen, at = id => elements.find(element => element.id === id)?.box;
  assert.deepEqual(elements.filter(element => /-before$/.test(element.id)).map(element => element.id), ['el-2-before', 'el-3-before', 'el-4-before', 'el-5-before']);
  for (const id of ['el-2', 'el-3']) assert.deepEqual([at(id + '-before').x - at(id).x, at(id + '-before').width], [0, 10]);
  assert.deepEqual(plain(observed.capture.coverage.omissions.filter(({ reason }) => reason.startsWith('::'))), [{ elementId: 'el-6-after', reason: '::before or ::after position is unknown' }]);
});

test('usual checkboxes, switches and radio buttons keep their tick or knob', async t => {
  const html = `<!doctype html><title>Controls</title><style>input{appearance:none;box-sizing:border-box;margin:3px} .tick{width:20px;height:20px;background:#2563eb;position:relative}
    .tick::after{content:"";position:absolute;left:6px;top:2px;width:5px;height:10px;border:solid #ffffff;border-width:0 2px 2px 0;transform:rotate(45deg)}
    .cut{width:22px;height:22px;border:2px solid #333333;display:grid;place-content:center} .cut::before{content:"";width:12px;height:12px;box-shadow:inset 1em 1em #663399;clip-path:polygon(14% 44%,0 65%,50% 100%,100% 16%,80% 0%,43% 62%)}
    .switch{width:44px;height:24px;border-radius:12px;background:#22c55e;position:relative} .switch::before{content:"";position:absolute;width:20px;height:20px;border-radius:50%;background:#fafafa;top:2px;left:22px}</style>
    <p>Before</p><input type="checkbox" class="tick" checked><input type="checkbox" class="cut" checked><p><input type="checkbox" class="switch" checked> On</p>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-controls' });
  if (!observed) return;
  const { screen, limitations, coverage } = observed.capture, mark = color => screen.elements.find(element => JSON.stringify([element.svg, element.paint]).includes(color));
  const place = color => { const { x, y } = screen.elements.find(element => element.id === mark(color).path.at(-1)).box, { box } = mark(color); return [Math.round(box.x - x), Math.round(box.y - y), Math.round(box.width)]; };
  assert.deepEqual(plain(limitations), []);
  assert.equal(coverage.omissions, undefined);
  assert.equal(mark('#ffffff').kind, 'vector');
  assert.match(mark('#663399').svg, /<polygon points="1.68,5.28 0,7.8 6,12 12,1.92 9.6,0 5.16,7.44" fill="#663399"\/>/);
  assert.deepEqual([place('#663399'), place('#fafafa')], [[5, 5, 12], [22, 2, 20]]);
});

test('an open dialog lies above everything, with its backdrop', async t => {
  const html = `<!doctype html><title>Dialog</title><style>body{margin:0;background:#fff} header{position:fixed;inset:0 0 auto;height:40px;background:#00ff00;z-index:100}
      main{overflow:hidden;width:200px;height:100px;background:#eee} dialog{margin:0;top:0;left:150px;width:300px;height:200px;border:0;padding:0;background:#ffffff} #modal::backdrop{background:rgba(0,0,0,.5)}
      [popover]{margin:0;inset:auto;left:10px;top:10px;width:50px;height:50px;border:0;padding:0;background:#0000ff}</style>
    <main><dialog id="modal" aria-label="modal">Modal</dialog><div popover aria-label="menu"></div></main><dialog open aria-label="in-page" style="top:300px"></dialog><header></header>
    <script>document.querySelector('#modal').showModal();document.querySelector('[popover]').showPopover()</script>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-dialog' });
  if (!observed) return;
  const frames = observed.capture.screen.elements.filter(element => element.kind === 'frame');
  assert.deepEqual(frames.map(element => [element.name, element.path.length]), [['body', 0], ['main', 1], ['in-page', 1], ['header', 1], ['backdrop', 0], ['modal', 0], ['menu', 0]]);
  const backdrop = frames.find(element => element.name === 'backdrop');
  assert.deepEqual(plain([backdrop.box, backdrop.paint]), [{ x: 0, y: 0, width: 1280, height: 720 }, { background: '#00000080' }]);
});

test('of several open dialogs and popovers, the one opened last lies on top', async t => {
  const html = `<!doctype html><title>Order</title><style>dialog,[popover]{margin:0;inset:auto;border:0;padding:0;left:10px;top:10px;width:100px;height:100px;background:#fff}</style>
    <div popover aria-label="toast"></div><dialog aria-label="second"></dialog><dialog aria-label="first"></dialog>
    <script>const [second,first]=document.querySelectorAll('dialog');first.showModal();second.showModal();document.querySelector('[popover]').showPopover()</script>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-order' });
  if (!observed) return;
  const names = observed.capture.screen.elements.filter(element => element.kind === 'frame').map(element => element.name);
  assert.deepEqual(plain(names.filter(name => ['first', 'second', 'toast'].includes(name))), ['first', 'second', 'toast']);
});

test('an unstyled control has the round line of Chrome in both color schemes, one with a radius of 0 its own border', async t => {
  const controls = '<button>Go</button><button disabled>Go</button><input value="x"><input disabled value="x"><button class="square">Go</button><button class="later">Go</button>';
  const html = `<!doctype html><title>Controls</title><style>@media (min-width:1px){.square{border-radius:0}} @media (max-width:1px){.later{border-radius:0}}</style>
    <div>${controls}</div><div style="color-scheme:dark">${controls}</div>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-controls' });
  if (!observed) return;
  const drawn = observed.capture.screen.elements.map(element => element.paint).filter(look => look?.background && (look.borderRadius || look.borderWidth)).map(look => [look.background, look.borderWidth, look.borderColor, look.borderRadius]);
  assert.deepEqual(plain(drawn), plain([['#efefef', 1, '#767676', 2], ['#efefef4d', 1, '#7676764d', 2], ['#ffffff', 1, '#767676', 2], ['#efefef4d', 1, '#7676764d', 2], ['#efefef', 2, '#000000', undefined], ['#efefef', 1, '#767676', 2],
    ['#6b6b6b', undefined, undefined, 2], ['#1301014d', undefined, undefined, 2], ['#3b3b3b', 1, '#858585', 2], ['#3b3b3b4d', 1, '#7676764d', 2], ['#6b6b6b', 2, '#ffffff', undefined], ['#6b6b6b', undefined, undefined, 2]]));
});

test('::before that cuts off its text gets a frame that cuts it off', async t => {
  const html = `<!doctype html><title>Rating</title><style>span{position:relative;color:#cccccc} span::before{content:"★★★★★";position:absolute;width:60%;white-space:nowrap;color:#ffaa00} .cut::before{overflow:hidden} b::before{content:"Inline";overflow:hidden}</style>
    <p><span class="cut">★★★★★</span></p><p><span>★★★★★</span></p><b></b>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-rating' });
  if (!observed) return;
  const { elements } = observed.capture.screen, [frame, ...others] = elements.filter(element => element.kind === 'frame'), stars = elements.find(element => element.id === 'el-3-0-t1');
  assert.deepEqual(plain([others.length, frame.id, frame.clipsContent, frame.box.x]), [0, 'el-3-before', true, stars.box.x]);
  assert.ok(Math.abs(frame.box.width - stars.box.width * .6) < .1, 'the browser rounds the width, by an amount that depends on the font');
  assert.deepEqual(elements.filter(element => element.text?.color === '#ffaa00').map(element => element.path.length), [1, 0]);
});

test('words above a picture that lies over the rest of their row leave the row', async t => {
  const html = `<!doctype html><title>Layers</title><body style="margin:0"><div style="position:relative;height:100px">
    <div id="row"><p style="margin:0;height:50px">Under</p><div style="position:relative;z-index:2;width:90px">Over</div></div>
    <div style="position:absolute;z-index:1;inset:0;background:#ffdd00"></div></div>
    <div style="position:relative"><div><span style="position:relative;z-index:2">Beside</span></div></div>
    <div style="position:relative"><div style="background:#eeeeee"><p>Card</p><b style="position:relative;z-index:2">Above</b></div><div style="position:absolute;z-index:1;inset:0;background:#00ddff"></div></div>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-layers' });
  if (!observed) return;
  const elements = observed.capture.screen.elements, at = words => elements.findIndex(element => element.text?.characters === words);
  const cover = elements.findIndex(element => element.paint?.background === '#ffdd00');
  assert.ok(at('Under') < cover && cover < at('Over'), 'the browser draws the picture between them');
  assert.equal(elements[at('Beside')].path.length, elements[at('Under')].path.length, 'nothing covers these words, so they stay where they are');
  const card = elements.find(element => element.paint?.background === '#eeeeee'), over = elements.findIndex(element => element.paint?.background === '#00ddff');
  assert.deepEqual([elements[at('Card')].path, elements[at('Above')].path], [[card.id], []], 'only the covered word leaves its card');
  assert.ok(at('Card') < over && over < at('Above'));
});

test('a picture that its box shows from the side keeps that side', async t => {
  const html = `<!doctype html><title>Pictures</title><style>img{display:block;width:80px;height:20px}</style><body style="margin:0"><script>
    const canvas = document.createElement('canvas');canvas.width = 40;canvas.height = 40;canvas.getContext('2d').fillRect(0, 0, 40, 40);
    for (const style of ['object-fit:contain;object-position:100% 50%', 'object-fit:cover;object-position:50% 0', 'object-fit:none', 'object-fit:cover']) {
      const image = new Image();image.src = canvas.toDataURL();image.style.cssText = style;document.body.append(image);
    }</script>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-pictures' });
  if (!observed) return;
  const { images, limitations, screen } = observed.capture;
  assert.deepEqual(plain(images.map(image => image.box)), [{ x: 60, y: 0, width: 20, height: 20 }, { x: 0, y: 20, width: 80, height: 80 },
    { x: 20, y: 30, width: 40, height: 40 }, { x: 0, y: 60, width: 80, height: 20 }]);
  assert.deepEqual(screen.elements.filter(element => element.clipsContent).map(element => element.box.y), [0, 20, 40]);
  assert.deepEqual(plain(limitations), []);
});

test('a radial gradient keeps its size and place, and a pattern of them is no single fill', async t => {
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Dots</title><style>main{height:60px;background-image:radial-gradient(#444cf7 10%,#ffffff 10%)}</style>
    <main></main><main style="background-size:20px 20px"></main><main style="background-size:50% 100%;background-repeat:no-repeat"></main><main style="background-position:9px 0"></main>
    <main style="background-size:cover"></main><main style="background-attachment:fixed"></main>`), { screenId: 'WEB-dots' });
  if (!observed) return;
  const row = observed.capture.screen.elements.filter(element => element.paint.radialGradient);
  assert.deepEqual(plain(row.map(element => [element.id, element.box.width / row[0].box.width])), [['el-2', 1], ['el-4-background-1', 0.5], ['el-6', 1], ['el-7', 1]]);
  assert.deepEqual(plain(observed.capture.limitations), ['background image or unsupported gradient', 'fixed background drawn inside its box']);
});

test('a dialog whose backdrop the page hides gets no backdrop', async t => {
  for (const look of ['display:none', 'visibility:hidden', 'opacity:0']) {
    const html = `<!doctype html><title>Dialog</title><style>dialog::backdrop{${look}}</style><dialog aria-label="modal">Modal</dialog><script>document.querySelector('dialog').showModal()</script>`;
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-no-backdrop' });
    if (!observed) return;
    assert.deepEqual(observed.capture.screen.elements.filter(element => element.kind === 'frame').map(element => element.name), ['modal'], look);
  }
});

test('a body that scrolls inside a clipped root is captured to its end', async t => {
  const server = await serve();
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/bodyscroll.html`, { screenId: 'WEB-body-scroll' });
    if (!observed) return;
    const { capture } = observed;
    assert.ok(capture.screen.layout.height > 2000);
    const bottom = capture.screen.elements.find(element => element.text?.characters === 'Bottom marker').box;
    assert.ok(bottom.y > 2000 && bottom.y + bottom.height <= capture.screen.layout.height);
    assert.deepEqual(plain([capture.coverage.complete, capture.coverage.reasons]), [true, []]);
  } finally {
    server.close();
  }
});

test('a body whose overflow belongs to the window cuts nothing off', async t => {
  const main = '<main style="position:absolute;top:0;height:900px">Tall</main>';
  for (const [css, names] of [['html,body{height:100%} body{overflow-x:hidden;background:#eeeeee}', ['body', 'main']], ['body{overflow:hidden}', ['main']],
    ['html{overflow-x:hidden} html,body{height:100%} body{overflow-x:hidden}', ['body clips', 'main']], ['html,body{height:100%} body{overflow-x:hidden;contain:paint}', ['body clips', 'main']]]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Body</title><style>body{margin:0} ${css}</style>${main}`), { screenId: 'WEB-body-clip' });
    if (!observed) return;
    assert.deepEqual(observed.capture.screen.elements.filter(element => element.kind === 'frame').map(element => element.name + (element.clipsContent ? ' clips' : '')), names, css);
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

test('values that Figma cannot hold change one layer and never stop the import of the page', async t => {
  const server = await serve();
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/odd-values.html`, { screenId: 'WEB-odd-values' });
    if (!observed) return;
    const { capture } = observed;
    const paint = name => plain(capture.screen.elements.find(element => element.name === name).paint);
    assert.deepEqual(paint('spotlight').effects, [{ type: 'DROP_SHADOW', x: 0, y: 1, blur: 2, spread: 0, color: '#0000ff' }]);
    assert.equal(paint('far-shadow').effects, undefined);
    assert.deepEqual(paint('thick'), { borderWidth: 128, borderColor: '#ff0000' });
    assert.deepEqual(paint('thick-side'), { borderColor: '#ff0000', borderSides: { top: 0, right: 0, bottom: 0, left: 128 } });
    assert.deepEqual(plain(capture.limitations), ['CSS variable with the color of the text', 'border wider than 128 px', 'unsupported CSS filter chain', 'unsupported CSS shadow']);
    assert.deepEqual(['mixed-gray', 'no-hue', 'no-green'].map(name => paint(name).background), ['#ffffff80', '#ffffff', '#ff0000']);
    // The color of the body fills the window only when the root has none.
    const [body] = capture.screen.elements;
    assert.deepEqual(plain([capture.screen.layout.background, body.name, body.box.width, body.paint.background]), ['#222222', 'body', 800, '#fafafa']);
    // A name with a dot has no place in the graph.
    assert.deepEqual(plain(capture.web_tokens), { '--space-1': { type: 'dimension', value: 4 },
      ...Object.fromEntries(Object.entries({ '--red': '#ff0000', '--blue': '#2563eb1a', '--white': '#ffffff', '--short': '#ffffff88', '--rgb': '#010203' })
        .map(([name, value]) => [name, { type: 'color', value }])) });
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-odd-values-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const { result } = await applyPlan(preparePlan(dir, capture));
    assert.equal(result.receipt.screens.length, 1);
  } finally {
    server.close();
  }
});

test('a long label is cut between characters', async t => {
  const observed = await capturePage(t, 'data:text/html;charset=utf-8,' + encodeURIComponent(`<!doctype html><title>Label</title><section aria-label="${'a'.repeat(99)}😀 more">Text</section>`), { screenId: 'WEB-label' });
  if (!observed) return;
  assert.equal(observed.capture.screen.elements[0].name, 'a'.repeat(99) + '😀');
});

test('width limits in percent, limits that cross and a very fine grid do not stop the import', async t => {
  const columns = count => `background:#eeeeee;display:grid;grid-template-columns:repeat(${count},1fr)`;
  const html = `<!doctype html><title>Limits</title><style>body{margin:0}</style><nav aria-label="percent" style="display:flex;min-width:10rem;max-width:90%">a</nav>
    <nav aria-label="crossed" style="display:flex;min-width:320px;max-width:300px">a</nav><nav aria-label="pixels" style="display:flex;min-width:100px;max-width:400px">a</nav>
    <nav aria-label="wrapped" style="display:flex;flex-wrap:wrap;gap:8px 12px">a</nav><nav aria-label="fine" style="${columns(96)}">a</nav><nav aria-label="coarse" style="${columns(64)}">a</nav>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-limits' });
  if (!observed) return;
  const hints = name => observed.capture.screen.elements.find(element => element.name === name).layoutHints;
  assert.deepEqual(['percent', 'crossed', 'pixels'].map(name => [hints(name).minWidth, hints(name).maxWidth]), [[160, undefined], [320, 320], [100, 400]]);
  assert.deepEqual([hints('fine'), hints('coarse').gridColumns], [undefined, 64]);
  assert.deepEqual([hints('wrapped').gap, hints('wrapped').counterGap], [12, 8]);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-limits-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const { result } = await applyPlan(preparePlan(dir, observed.capture));
  assert.equal(result.receipt.screens.length, 1);
});

test('variables count in every kind of rule, and a shadow is no color', async t => {
  const html = `<!doctype html><title>Variables</title><style>@layer base,theme;@layer theme{:root,:host{--red:#ff0000;--gap:4px;@media (min-width:1px){--nested:#0000ff}}}
    @media (min-width:100px){@supports (color:red){:root{--wide:#00ff00}}} @media (max-width:1px){:root{--narrow:#111111;--gap:2px}}
    :root{--shadow:rgba(0,0,0,.2) 0 1px 3px;--border:rgb(1,2,3) solid 1px;--mix:color-mix(in srgb,rgb(255,0,0) 100%,blue)}</style>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-variables' });
  if (!observed) return;
  assert.deepEqual(plain(observed.capture.web_tokens), { '--red': { type: 'color', value: '#ff0000' }, '--gap': { type: 'dimension', value: 4 },
    '--nested': { type: 'color', value: '#0000ff' }, '--wide': { type: 'color', value: '#00ff00' }, '--mix': { type: 'color', value: '#ff0000' } });
});

test('a large theme layer leaves room for the variables of the page, and a color may hold calculations', async t => {
  const theme = Array.from({ length: 139 }, (_, i) => `--theme-${i}:#0000ff`).join(';');
  const html = `<!doctype html><title>Theme</title><style>@layer theme{:root,:host{${theme}}} :root{--brand:#ff0000;--radius:8px;--h:200;
    --soft:color-mix(in srgb, hsl(calc(var(--h)) 50% 50%) 20%, white);--deep:color-mix(in srgb, hsl(calc((var(--h) - 20) + 20) 50% 50%) 20%, white);--shadow:hsl(calc((1 + 2) * 1) 0% 0%) 0 1px 3px}</style>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-theme' });
  if (!observed) return;
  const tokens = plain(observed.capture.web_tokens), soft = { type: 'color', value: '#d9eaf2' };
  assert.equal(Object.keys(tokens).length, 128);
  assert.deepEqual([tokens['--brand'], tokens['--radius'], tokens['--soft'], tokens['--deep'], tokens['--shadow']], [{ type: 'color', value: '#ff0000' }, { type: 'dimension', value: 8 }, soft, soft, undefined]);
});

test('a color variable may be written with percent, angle units and calculations', async t => {
  const colors = { '--red': ['oklch(63.7% 0.237 25.331)', '#fb2c36'], '--line': ['oklch(1 0 0 / 10%)', '#ffffff1a'], '--full': ['rgb(100% 0% 0%)', '#ff0000'], '--half': ['rgb(0 0 0 / 50%)', '#00000080'],
    '--turn': ['oklch(.5 .1 .5turn)', '#007565'], '--degrees': ['oklch(.5 .1 180deg)', '#007565'], '--sum': ['rgb(calc(200 + 55) 0 0)', '#ff0000'], '--from': ['rgb(from #00ff00 r g b / .5)', '#00ff0080'], '--plain': ['oklch(.5 .1 180)', '#007565'] };
  const html = `<!doctype html><title>Units</title><style>:root{${Object.entries(colors).map(([name, [css]]) => name + ':' + css).join(';')};--size:calc(50% - 8px);--turned:rotate(.5turn);--theme:light-dark(#fff,#000);--readable:contrast-color(red);--text:rgb(from currentcolor r g b / .5)}</style>`
    + Object.keys(colors).map(name => `<main style="height:9px;background:var(${name})"></main>`).join('');
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-units' });
  if (!observed) return;
  const { web_tokens: tokens, screen, limitations } = observed.capture;
  const { '--theme': theme, '--readable': readable, ...rest } = tokens;
  assert.deepEqual(plain(rest), Object.fromEntries(Object.entries(colors).map(([name, [, value]]) => [name, { type: 'color', value }])));
  assert.deepEqual(screen.elements.map(element => element.paint.background), Object.values(rest).map(token => token.value), 'a fill finds its variable by the value');
  // Chrome's canvas does not know light-dark() and contrast-color(), but an element shows them. currentcolor is no fixed color.
  assert.equal(theme.value, '#ffffff');
  assert.match(readable?.value ?? '#000000', /^#(?:000000|ffffff)$/);
  assert.deepEqual(plain(limitations), ['CSS variable with the color of the text']);
});

test('embedded files, audio players and image buttons keep their place', async t => {
  const picture = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='40' height='20'/%3E";
  const html = `<!doctype html><title>Embeds</title><embed src="data:application/pdf,x" type="application/pdf" width="300" height="100">
    <object data="${picture}" width="100" height="50"><p>Not drawn</p></object><object data="data:x/y,z" type="x/y" width="100" height="50"><p>Shown instead</p></object>
    <audio controls></audio><audio></audio><input type="image" alt="Go" width="40" height="20" src="${picture}">`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-embeds' });
  if (!observed) return;
  const { capture } = observed;
  assert.deepEqual(plain(capture.coverage.omissions.map(item => item.reason)), ['embedded file, such as a PDF', 'embedded file, such as a PDF', 'audio player']);
  assert.deepEqual(plain(capture.canvases.map(item => [item.box.width, item.box.height])), [[300, 100], [100, 50], [300, 54]]);
  assert.deepEqual(capture.screen.elements.filter(element => element.text).map(element => element.text.characters), ['Shown instead']);
  assert.deepEqual(plain(capture.images.map(item => [item.requestTarget, item.status, item.alt, item.box.width])), [[picture, 'loaded', 'Go', 40]]);
});

test('a filled text field is named as missing and its value stays private', async t => {
  const html = `<!doctype html><title>Fields</title><style>*{border:1px solid #000}</style><input aria-label="empty"><input aria-label="hint" placeholder="Email"><input type="checkbox" checked><textarea aria-label="empty area"></textarea>
    <input aria-label="filled" value="Private one"><input aria-label="filled hint" type="password" placeholder="Password" value="Private two"><textarea aria-label="filled area">Private three</textarea>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-fields' });
  if (!observed) return;
  const { capture } = observed, name = id => capture.screen.elements.find(element => element.id === id)?.name;
  const missing = (capture.coverage.omissions || []).filter(item => item.reason === 'text of a form control is not read');
  assert.deepEqual(missing.map(item => name(item.elementId)), ['filled', 'filled hint', 'filled area']);
  assert.doesNotMatch(JSON.stringify({ ...capture, pathname: null }), /Private/);
});

test('the placeholder of a textarea starts on its first line', async t => {
  const look = 'position:absolute;left:0;margin:0;width:300px;height:120px;box-sizing:border-box;padding:10px;border:2px solid #000;font:16px/20px Arial';
  const html = `<!doctype html><title>Hints</title><textarea placeholder="Message" style="${look};top:0"></textarea><textarea placeholder="One\nTwo" style="${look};top:200px"></textarea><input placeholder="Name" style="${look};top:400px">`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-hints' });
  if (!observed) return;
  assert.deepEqual(plain(observed.capture.screen.elements.filter(element => element.text).map(({ text, box }) => [text.characters, box])),
    [['Message', { x: 12, y: 12, width: 276, height: 20 }], ['One\nTwo', { x: 12, y: 212, width: 276, height: 40 }], ['Name', { x: 12, y: 450.4, width: 276, height: 19.2 }]]);
});

test('text of a right-to-left page keeps its side', async t => {
  const html = `<!doctype html><html dir="rtl"><title>Sides</title><style>body{font:16px Arial}</style><input placeholder="hint">
    <p>start</p><p style="text-align:end">end</p><p style="text-align:left">left</p><p style="text-align:center">center</p><p dir="ltr">ltr</p>
    <p align="left">old left</p><center>old center</center><p><span dir="ltr">inline ltr</span></p><p style="unicode-bidi:plaintext">plaintext</p>
    <div dir="ltr"><p><span dir="rtl">inline rtl</span></p><p><bdi>\u05d8\u05d5\u05d1</bdi></p><p><span dir="rtl" style="display:contents">contents</span></p><p><ruby dir="rtl">ruby</ruby></p>
    <p><span id="host"></span></p><p style="unicode-bidi:plaintext">1 \u05d8\u05d5\u05d1</p><x-button><span>slot</span></x-button><x-button>slot words</x-button></div><script>host.attachShadow({mode:'open'}).innerHTML='<bdi dir="rtl">shadow</bdi>';
    for(const button of document.querySelectorAll('x-button'))button.attachShadow({mode:'open'}).innerHTML='<div style="width:300px;text-align:center"><slot></slot></div>'</script>`;
  const observed = await capturePage(t, 'data:text/html;charset=utf-8,' + encodeURIComponent(html), { screenId: 'WEB-sides' });
  if (!observed) return;
  assert.deepEqual(plain(observed.capture.screen.elements.filter(element => element.kind === 'text').map(({ text }) => [text.characters, text.textAlignHorizontal])),
    [['hint', 'right'], ['start', 'right'], ['end', 'left'], ['left', 'left'], ['center', 'center'], ['ltr', 'left'],
      ['old left', 'left'], ['old center', 'center'], ['inline ltr', 'right'], ['plaintext', 'left'],
      ['inline rtl', 'left'], ['\u05d8\u05d5\u05d1', 'left'], ['contents', 'left'], ['ruby', 'left'], ['shadow', 'left'], ['1 \u05d8\u05d5\u05d1', 'right'], ['slot', 'center'], ['slot words', 'center']]);
});

test('text with a gradient in any direction keeps its colors', async t => {
  const stops = [{ position: 0, color: '#ff0000' }, { position: 1, color: '#0000ff' }], at = angle => ({ angle, stops });
  const cases = [['linear-gradient(#ff0000,#0000ff)', at(180)], ['linear-gradient(to right,#ff0000,#0000ff)', at(90)], ['linear-gradient(to top,#ff0000,#0000ff)', at(0)],
    ['linear-gradient(to left,#ff0000,#0000ff)', at(270)], ['linear-gradient(45deg,#ff0000,#0000ff)', at(45)], ['linear-gradient(#ff0000 0px,#0000ff)', at(180)],
    ['radial-gradient(#ff0000 0%,#0000ff 100%)', '#ff0000'], ['radial-gradient(circle at 20% 20%,#ff0000,#0000ff)', '#ff0000'], ['conic-gradient(#ff0000,#0000ff)', '#ff0000'], ['radial-gradient(transparent,#ff0000)', '#ff0000'], ['linear-gradient(#ff0000,#0000ff);color:#111111', ['#111111', null]]];
  const html = `<!doctype html><title>Gradient text</title><style>span{-webkit-background-clip:text;color:transparent}</style>` + cases.map(([css]) => `<p><span style="background-image:${css}">Words</span></p>`).join('');
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-gradient-text' });
  if (!observed) return;
  assert.deepEqual(plain(observed.capture.screen.elements.filter(element => element.text).map(({ text }) => text.linearGradient || [text.color, text.paintApproximation])),
    cases.map(([, look]) => typeof look === 'string' ? [look, 'first-gradient-stop'] : look));
  assert.ok(!observed.capture.limitations.includes('unsupported CSS color space'));
});

test('words show only the part of a gradient that lies behind them', async t => {
  const html = `<!doctype html><title>Headline</title><style>body{margin:0;font:40px/50px Arial} .g{background:linear-gradient(90deg,#ff0000,#0000ff);-webkit-background-clip:text;color:transparent}</style>
    <h1 class="g" style="width:1000px">Wide <b>words</b></h1><h2 class="g" style="width:max-content;background-size:200% 100%">Moves</h2><div style="width:300px"><span class="g">A headline that wraps here</span></div>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-headline' });
  if (!observed) return;
  const red = Object.fromEntries(observed.capture.screen.elements.filter(element => element.text).map(({ text, box }) => [text.characters.trim(), { box, ends: [0, -1].map(at => Number.parseInt(text.linearGradient.stops.at(at).color.slice(1, 3), 16)) }]));
  const near = (words, ...expected) => red[words].ends.forEach((value, index) => assert.ok(Math.abs(value - expected[index]) <= 2, words + ' ' + red[words].ends));
  const share = x => 255 * (1 - x / 1000), { box } = red.words;
  near('Wide', 255, share(red.Wide.box.width));
  near('words', share(box.x), share(box.x + box.width));
  near('Moves', 255, 127.5);
  const [first, second] = ['A headline that', 'wraps here'].map(words => red[words].box.width), middle = red['A headline that'].ends[1];
  near('A headline that', 255, middle);
  near('wraps here', middle, 0);
  assert.ok(Math.abs(middle - 255 * second / (first + second)) < 12, 'the lines share one gradient');
});

test('a page that an open box locks arrives to its end', async t => {
  const stories = Array.from({ length: 20 }, (_, index) => `<section style="height:150px"><h2>Story ${index}</h2></section>`).join('');
  const box = '<div style="position:fixed;inset:0;background:#00000080"><div role="dialog" style="width:300px;background:#ffffff">Subscribe</div></div>';
  const sheet = '<h1>Sign in</h1><div style="position:absolute;bottom:0;height:500px;transform:translateY(100%)">Closed sheet</div>';
  for (const [css, body, height] of [['body{overflow:hidden}', stories], ['html,body{overflow:hidden;height:100%}', stories], ['body{position:fixed;width:100%;top:0}', stories], ['body{position:fixed;inset:0;overflow:hidden}', stories],
    ['html{position:fixed;width:100%;height:100%;overflow:hidden}', stories], ['html{overflow:hidden} body{height:100vh;overflow:clip}', stories], ['main{height:100vh;overflow:hidden}', `<main>${stories}</main>`], ['main{position:fixed;top:0;width:100%}', `<main>${stories}</main>`],
    ['html,body{overflow:hidden;height:100%} body{position:relative}', sheet, 720], ['main{height:100vh;overflow:hidden;position:relative}', `<main>${sheet}</main>`, 720]]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Locked</title><style>body{margin:0} ${css}</style>${body}${box}`), { screenId: 'WEB-locked' });
    if (!observed) return;
    const { screen, coverage } = observed.capture, words = screen.elements.map(element => element.text?.characters);
    if (height) { assert.deepEqual([screen.layout.height, words.includes('Closed sheet')], [height, false], css); continue; }
    assert.ok(screen.layout.height >= 3000, css + ' ' + screen.layout.height);
    assert.ok(words.includes('Story 19') && words.includes('Subscribe'), css);
    assert.deepEqual(plain([coverage.complete, coverage.documentHeight]), [true, screen.layout.height], css);
  }
});

test('what the page holds and does not show is listed with its size', async t => {
  const rows = (count, words) => Array.from({ length: count }, (_, index) => `<p style="height:40px;margin:0">${words} ${index}</p>`).join('');
  const page = async body => (await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>App</title><style>html,body{height:100%;margin:0}*{scrollbar-width:none}</style>${body}`), { screenId: 'WEB-unshown' }))?.capture;
  const columns = await page(`<div style="display:flex;height:100%"><main style="flex:1;overflow:auto">${rows(60, 'Row')}</main><aside style="width:300px;overflow:auto">${rows(40, 'Event')}</aside></div>`);
  if (!columns) return;
  assert.deepEqual(plain([columns.unshown || [], columns.coverage.reasons]), [[], []], 'the second column grows with the first');
  const mail = await page(`<div style="display:flex;height:100%"><div style="width:360px;overflow:auto">${rows(40, 'Mail')}</div><main style="flex:1">Read</main></div>`);
  assert.deepEqual(plain(mail.unshown), [{ kind: 'down', missing: 880, box: { x: 0, y: 0, width: 360, height: 720 } }]);
  assert.deepEqual(plain(mail.coverage.reasons), ['internal scroll container content is clipped']);
  const rail = await page('<div style="display:flex;overflow-x:auto"><div style="flex:0 0 2000px;height:100px">Card</div></div>');
  assert.deepEqual(plain(rail.unshown), [{ kind: 'across', missing: 720, box: { x: 0, y: 0, width: 1280, height: 100 } }]);
  const faded = await page('<div style="height:900px">Top</div><section style="height:300px;opacity:0">Later</section><div style="position:relative;height:200px"><p style="position:absolute;opacity:0">Menu</p></div>'
    + '<div style="display:grid"><p style="grid-area:1/1">Slide</p><p style="grid-area:1/1;opacity:0">Next slide</p></div>');
  assert.deepEqual(plain(faded.unshown), [{ kind: 'invisible', box: { x: 0, y: 900, width: 1280, height: 300 } }]);
});

test('text has the color that the browser fills it with, and invisible text gives no layer', async t => {
  const html = `<!doctype html><title>Ink</title><style>body{font:16px Arial} .float::placeholder{color:transparent}</style>
    <p style="color:transparent">Clear</p><p style="color:rgb(0 0 0 / 0)">No alpha</p><button style="color:transparent;background:#0066cc;border:0">Loading</button>
    <input class="float" placeholder="Email"><input type="submit" value="Send" style="color:transparent">
    <p style="color:#000;-webkit-text-fill-color:#ff0000">Filled</p><button style="-webkit-text-fill-color:#00ff00">Go</button>
    <p style="color:transparent;-webkit-text-stroke:1px #0000ff">Outlined</p><p style="color:transparent;text-shadow:0 0 0 #123456">Shadowed</p>
    <p style="background:linear-gradient(90deg,#ff0000,#0000ff);-webkit-background-clip:text;-webkit-text-fill-color:transparent">Gradient <b>inside</b></p>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-ink' });
  if (!observed) return;
  const elements = observed.capture.screen.elements;
  assert.deepEqual(elements.filter(element => element.text).map(element => [element.text.characters, element.text.color]),
    [['Filled', '#ff0000'], ['Go', '#00ff00'], ['Outlined', '#0000ff'], ['Shadowed', '#123456'], ['Gradient ', undefined], ['inside', undefined]]);
  assert.equal(elements.find(element => element.name === 'button').paint.background, '#0066cc');
});

test('a dark page without a background of its own arrives dark', async t => {
  for (const [html, background] of [['<html style="color-scheme:dark">', '#121212'], ['<meta name="color-scheme" content="dark">', '#121212'], ['<body style="color-scheme:dark">', '#ffffff'], ['<html style="color-scheme:dark;background:#224466">', '#224466']]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html>${html}<title>Dark</title><p>Text</p>`), { screenId: 'WEB-dark' });
    if (!observed) return;
    assert.equal(observed.capture.screen.layout.background, background, html);
  }
});

test('each effect that the import drops is named', async t => {
  const server = await serve();
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/effects.html`, { screenId: 'WEB-effects' });
    if (!observed) return;
    assert.deepEqual(plain(observed.capture.limitations), ['CSS backdrop filter', 'CSS border image', 'CSS clip-path', 'CSS column rule', 'CSS first letter or line style',
      'CSS outline', 'CSS text shadow', 'CSS text stroke', 'image position other than the center', 'turned box drawn upright']);
  } finally {
    server.close();
  }
});

test('effects on ::before and text styles without a form in Figma are named', async t => {
  const box = 'content:"";display:block;width:40px;height:40px;background:#3366cc;', pseudo = css => `<style>p::before{${css}}</style><p></p>`;
  for (const [html, limitations] of [[pseudo(box + 'clip-path:circle(40%)'), ['CSS clip-path']], [pseudo(box + 'mix-blend-mode:multiply;outline:2px solid red'), ['CSS outline']],
    [pseudo(box + 'clip-path:circle(40%);transform:rotate(45deg)'), ['CSS clip-path']], [pseudo('content:"Glow";text-shadow:0 0 6px red;-webkit-text-stroke:1px red;font-variant:small-caps'), ['CSS small caps', 'CSS text shadow', 'CSS text stroke']],
    ['<p style="font-variant:small-caps">Small <b>1</b></p>', ['CSS small caps']], ['<p style="text-decoration:overline"><b>over</b></p>', ['CSS overline']], ['<p style="text-decoration:underline wavy red">wavy</p>', ['CSS underline style']],
    ...['text-decoration-color:rgba(0,0,0,.15)', 'text-decoration-thickness:3px', 'text-underline-offset:4px'].map(css => [`<p style="text-decoration:underline;${css}">line</p>`, ['CSS underline style']]),
    ['<p style="text-emphasis:dot">marked</p>', ['CSS text emphasis']],
    ['<p style="border:4px dashed #ff0000;border-top-color:#0000ff">edges</p>', ['mixed-color non-solid borders use the widest side color', 'non-solid CSS border style drawn as solid']],
    [`<p style="box-shadow:${Array(9).fill('0 1px 2px #000').join()}">deep</p>`, ['unsupported CSS shadow']], [`<img alt="" src="data:image/png;base64,${PATTERN_PNG}" style="filter:sepia(1)">`, ['unsupported CSS filter chain']],
    [`<p style="height:40px;background:url(data:image/png;base64,${PATTERN_PNG}) 0 0/10px 20px"></p>`, ['repeated CSS background drawn once']],
    [pseudo('content:"Read aloud";position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)'), []], [pseudo(box) + '<u>under</u> <s>through</s><p style="text-decoration:overline wavy"></p><p style="text-decoration:wavy underline transparent">Clear</p>', []]]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>Looks</title>' + html), { screenId: 'WEB-looks' });
    if (!observed) return;
    assert.deepEqual(plain(observed.capture.limitations), limitations, html);
  }
});

test('::before turned out of the page is named as missing', async t => {
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>Turned</title><style>p::before{content:"Tilted";display:block;rotate:x 45deg}</style><p>Words</p>'), { screenId: 'WEB-turned-before' });
  if (!observed) return;
  const { screen, coverage } = observed.capture;
  assert.deepEqual(plain(coverage.omissions), [{ elementId: 'el-2-before', reason: '::before or ::after position is unknown' }]);
  assert.deepEqual(screen.elements.filter(element => element.text).map(element => element.text.characters), ['Words']);
});

test('a list item with a layout of its own keeps its number and counts for the next one', async t => {
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>List</title><ol><li style="display:flow-root list-item">One</li><li>Two</li><li style="display:inline list-item">Three</li></ol>'), { screenId: 'WEB-list' });
  if (!observed) return;
  assert.deepEqual(observed.capture.screen.elements.map(element => element.text.characters), ['1.', 'One', '2.', 'Two', 'Three']);
  // The browser draws the number of an inline item inside the line, which has no measured place.
  assert.deepEqual(plain(observed.capture.limitations), ['list bullets and numbers']);
});

test('colors and filtered colors are those that the browser computes', async t => {
  const looks = [...['lab(45 10 -50)', 'lab(60 40 -30)', 'lab(5 0 0)', 'lch(50 60 200)', 'lch(80 30 90 / .5)', 'oklab(.7 -.1 .1)', 'oklch(.6 .15 300)', 'color(display-p3 .2 .6 .4)'].map(color => [color, 'none']),
    ...['sepia(1)', 'sepia(.4)', 'hue-rotate(90deg)', 'hue-rotate(200deg)', 'grayscale(.7)', 'saturate(2)', 'contrast(1.5)', 'invert(.8)', 'opacity(.5)', 'brightness(1.3) sepia(50%) hue-rotate(30deg)'].map(filter => ['#6482c8', filter])];
  // A canvas paints each color with its filter, and the page writes the pixel that comes out into the label of the box.
  const html = `<!doctype html><title>Colors</title><body><script>for (const [color, filter] of ${JSON.stringify(looks)}) {
    const pen = document.createElement('canvas').getContext('2d'), box = document.createElement('main');
    pen.filter = filter;pen.fillStyle = color;pen.fillRect(0, 0, 99, 99);
    box.style.cssText = 'height:9px;background:' + color + ';filter:' + filter;box.setAttribute('aria-label', pen.getImageData(9, 9, 1, 1).data.join());document.body.append(box);
  }</script>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-colors' });
  if (!observed) return;
  const { screen: { elements }, limitations } = observed.capture;
  assert.deepEqual([elements.length, plain(limitations)], [looks.length, []]);
  for (const [index, { name, paint: { background } }] of elements.entries()) {
    const drawn = name.split(',').map(Number), own = background.slice(1).padEnd(8, 'f').match(/../g).map(part => Number.parseInt(part, 16));
    // The browser rounds after each step, also when it stores a translucent pixel.
    assert.ok(drawn.every((part, i) => Math.abs(part - own[i]) <= 2), `${looks[index].join(' ')}: ${own} is not ${drawn}`);
  }
});

test('a box that the page cuts to a smaller one arrives cut', async t => {
  const box = 'position:absolute;left:0;top:0;width:200px;height:100px;background:#112233;';
  for (const [css, place, paint] of [['clip-path:inset(10px 20px 0 round 12px 12px 0 0)', { x: 20, y: 10, width: 160, height: 90 }, { cornerRadii: [12, 12, 0, 0] }], ['clip:rect(0px,80px,auto,0px)', { x: 0, y: 0, width: 80, height: 100 }, {}]]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Cut</title><div style="${box}${css}">Words</div>`), { screenId: 'WEB-cut' });
    if (!observed) return;
    const [frame, fill, words] = observed.capture.screen.elements;
    assert.deepEqual(plain([frame.box, frame.clipsContent, frame.paint, fill.paint.background, fill.box.width, words.text.characters, observed.capture.limitations]), [place, true, paint, '#112233', 200, 'Words', []], css);
    assert.ok([fill, words].every(element => element.path.includes(frame.id)), css);
  }
});

test('a small picture that repeats keeps its size and repeats', async t => {
  const png = 'data:image/png;base64,' + PATTERN_PNG;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Tiles</title><div style="width:200px;height:100px;background:url(${png}) 0 0/10px 10px"></div>`), { screenId: 'WEB-tiles' });
  if (!observed) return;
  assert.deepEqual(plain(observed.capture.images.map(image => [image.objectFit, image.tileScale, image.box.width, image.box.height])), [['tile', 2.5, 200, 100]]);
  assert.deepEqual(plain(observed.capture.limitations), []);
});

test('a small SVG that repeats, such as the stars of a rating, repeats', async t => {
  const star = `url("data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><path fill="#ff9900" d="M10 1L19 19H1z"/></svg>')}")`;
  for (const [css, copies, limitations] of [[`width:100px;height:20px;background:${star}`, 5, []], [`width:70px;height:20px;background:${star} 0 0/20px 20px repeat-x`, 4, []],
    [`width:100px;height:20px;background:#00aa00;-webkit-mask:${star} 0 0/contain`, 5, []], [`width:20px;height:20px;background:${star}`, 1, []], [`width:100px;height:20px;background:${star} no-repeat`, 1, []],
    [`width:1000px;height:300px;background:${star}`, 1, ['repeated CSS background drawn once']]]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Stars</title><div style='${css}'></div>`), { screenId: 'WEB-stars' });
    if (!observed) return;
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-stars-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    preparePlan(dir, observed.capture);
    const { nodes } = JSON.parse(fs.readFileSync(path.join(dir, 'graph.json'), 'utf8')), vector = nodes.find(node => node.type === 'screen').elements.find(element => element.kind === 'vector');
    assert.deepEqual([vector.svg.match(/<path/g).length, nodes.find(node => node.type === 'reference').limitations], [copies, limitations], css);
    if (copies > 1) assert.equal(vector.box.width, Number(/width:(\d+)/.exec(css)[1]));
  }
});

test('a gradient around a box gives its lines the middle color', async t => {
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>Lines</title><div style="width:80px;height:40px;border:4px solid transparent;border-image:linear-gradient(#ff0000,#0000ff) 1"></div><div style="width:80px;height:40px;border-right:1px solid white;border-image:linear-gradient(#00ff0080,#00ff0000) 1"></div>'), { screenId: 'WEB-lines' });
  if (!observed) return;
  const lines = observed.capture.screen.elements.filter(element => element.paint?.borderColor).map(element => plain([element.paint.borderColor, element.paint.borderWidth ?? element.paint.borderSides]));
  assert.deepEqual(lines, [['#800080', 4], ['#00ff0040', { top: 0, right: 1, bottom: 0, left: 0 }]]);
});

test('the dashes of a line with a pathLength follow its real length', async t => {
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>Dash</title><svg width="200" height="20"><path d="M0 10H200" pathLength="1" stroke="#ff0000" stroke-dasharray="1 2" stroke-dashoffset="1"/></svg>'), { screenId: 'WEB-dash' });
  if (!observed) return;
  assert.match(observed.capture.screen.elements.find(element => element.kind === 'vector').svg, /stroke-dasharray="200 400" stroke-dashoffset="200"/);
});

test('a part of an SVG that only CSS moves and a gradient with a direction stay as they are', async t => {
  const html = `<!doctype html><title>Moved</title><svg width="100" height="50" viewBox="0 0 50 25"><defs><linearGradient id="down" x1="1.2e-08" x2="0" y2="100%" gradientTransform="rotate(5)"><stop stop-color="#ff0000"/><stop offset="1" stop-color="#0000ff"/></linearGradient></defs>
    <rect width="9" height="9" fill="url(#down)" style="transform:translate(10px,5px) scale(2)"/></svg>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-moved' });
  if (!observed) return;
  const [{ svg }] = observed.capture.screen.elements;
  assert.match(svg, /<linearGradient id="g0" x1="0" x2="0" y2="100%" gradientTransform="rotate\(5\)">/);
  assert.match(svg, /transform="matrix\(2 0 0 2 10 5\)"/);
});

test('the plate behind an SVG and an oval photo with a line keep their colors around the picture', async t => {
  const html = `<!doctype html><title>Plates</title><style>body{margin:0} svg,img{display:block;box-sizing:border-box;border:4px solid #cc0000}</style><svg width="60" height="40" style="background:#eeeeee;opacity:.5"><path d="M0 0h9v9z"/></svg>
    <img alt="" src="data:image/png;base64,${PATTERN_PNG}" style="width:120px;height:80px;border-radius:50%">`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-plates' });
  if (!observed) return;
  const { screen: { elements: [oval, plate, icon] }, images: [photo] } = observed.capture;
  assert.deepEqual(plain([plate.kind, plate.paint, icon.kind, icon.path, icon.paint ?? null]), ['frame', { background: '#eeeeee', borderColor: '#cc0000', borderWidth: 4, opacity: .5 }, 'vector', [plate.id], null]);
  assert.deepEqual(plain([oval.box, photo.box, photo.paint.alphaMasks.length]), [{ x: 0, y: 40, width: 120, height: 80 }, { x: 4, y: 44, width: 112, height: 72 }, 1]);
  assert.match(oval.svg, /A56 36 [^"]*" fill="#cc0000"/);
});

test('an SVG file keeps its thin border when its address has no .svg', async t => {
  const other = http.createServer((request, response) => response.writeHead(200, { 'content-type': 'image/svg+xml' }).end('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><path d="M0 0h40v40z"/></svg>'));
  const page = http.createServer((request, response) => request.url === '/icon'
    ? response.writeHead(200, { 'content-type': 'image/svg+xml' }).end('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><path d="M0 0h40v40z"/></svg>')
    : request.url === '/photo' ? response.writeHead(200, { 'content-type': 'image/png' }).end(Buffer.from(PATTERN_PNG, 'base64'))
      : response.writeHead(200, { 'content-type': 'text/html' }).end(`<!doctype html><title>Icons</title><style>img{display:block;width:40px;height:40px;border:1px solid #cc0000}</style><img alt="" src="/icon"><img alt="" src="/photo"><img alt="" src="http://127.0.0.1:${other.address().port}/icon">`));
  for (const server of [other, page]) {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    t.after(() => server.close());
  }
  const observed = await capturePage(t, `http://127.0.0.1:${page.address().port}/`, { screenId: 'WEB-icons' });
  if (!observed) return;
  assert.deepEqual(plain(observed.capture.screen.elements.map(({ kind, paint }) => [kind, paint?.borderWidth])), [['frame', 1], ['frame', 1]]);
});

test('arrowheads of SVG lines are named when the page draws them', async t => {
  const marker = '<defs><marker id="tip" markerWidth="10" markerHeight="10" refX="5" refY="5"><path d="M0 0L10 5L0 10z"/></marker></defs>';
  for (const [shape, named] of [['<path d="M0 10L80 10" marker-end="url(#tip)"/>', true], ['<g style="marker-start:url(#tip)"><line x1="0" y1="10" x2="80" y2="10"/></g>', true],
    ['<path d="M0 10L80 10"/>', false], ['<path d="M0 10L80 10" marker-end="url(#gone)"/>', false], ['<rect width="9" height="9" marker-end="url(#tip)"/>', false]]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Arrow</title><svg width="100" height="20" stroke="#000">${marker}${shape}</svg>`), { screenId: 'WEB-arrow' });
    if (!observed) return;
    assert.deepEqual(plain([observed.capture.limitations, observed.capture.screen.elements.length]), [named ? ['arrowheads of SVG lines'] : [], 1], shape);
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

test('a background that only fills the letters draws no box', async t => {
  const picture = "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='40' height='20'/%3E\")", clip = '-webkit-background-clip:text;color:transparent';
  const looks = [`background:linear-gradient(45deg,#f3ec78,#af4261) #f3ec78;${clip}`, `background:radial-gradient(#f3ec78 0%,#af4261 100%);${clip}`, `background:${picture.replace(/"/g, '&quot;')};${clip}`, `background:#f3ec78;${clip}`,
    'background:#f3ec78', 'background:radial-gradient(#f3ec78 0%,#af4261 100%)'];
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>Letters</title>' + looks.map(look => `<p style="${look}">Words</p>`).join('')), { screenId: 'WEB-letters' });
  if (!observed) return;
  const { screen, images } = observed.capture;
  assert.deepEqual(plain(screen.elements.map(element => element.kind === 'text' ? 'words' : Object.keys(element.paint))),
    ['words', 'words', 'words', 'words', ['background'], 'words', ['radialGradient'], 'words']);
  assert.equal(images.length, 0);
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

test('the line of a fieldset runs through the middle of its legend', async t => {
  const field = (name, legend, style = '') => `<fieldset aria-label="${name}" style="position:absolute;left:0;margin:0;width:200px;height:100px;box-sizing:border-box;border:2px solid #1976d2;${style}">${legend}</fieldset>`;
  const html = `<!doctype html><title>Legends</title><style>body{margin:0} legend{height:12px;padding:0;width:50px}</style>${field('outlined', '<legend></legend>', 'top:0;overflow:hidden')}
    ${field('tall', '<legend style="height:42px">Name</legend>', 'top:200px;background:#eeeeee')}${field('unlabeled', '<legend style="width:0"></legend>', 'top:400px')}
    ${field('floated', '<legend style="float:left">Name</legend>', 'top:600px')}${field('none', '', 'top:800px')}`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-legends' });
  if (!observed) return;
  const { screen, limitations } = observed.capture;
  assert.deepEqual(plain(screen.elements.filter(element => element.paint).map(({ name, box, clipsContent }) => [name, box.y, box.height, clipsContent])),
    [['outlined', 5, 95, false], ['tall', 220, 80, false], ['unlabeled', 405, 95, false], ['floated', 600, 100, false], ['none', 800, 100, false]]);
  assert.deepEqual(plain(limitations), ['line behind a legend']);
  // Content that scrolls or is cut off stays inside the box.
  const rows = '<legend>Countries</legend>' + '<div style="height:20px">Row</div>'.repeat(8), wide = '<legend>Wide</legend><div style="width:600px;height:20px"></div>';
  const cut = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>Cut</title><style>body{margin:0}</style>'
    + field('scrolling', rows, 'top:0;overflow:auto') + field('hidden', rows, 'top:200px;overflow:hidden') + field('wide', wide, 'top:400px;min-width:0;overflow-x:auto')), { screenId: 'WEB-legends' });
  assert.deepEqual(plain(cut.capture.screen.elements.filter(element => element.paint).map(({ name, box, clipsContent }) => [name, box.y, box.height, clipsContent])),
    [['scrolling', 0, 100, true], ['hidden', 200, 100, true], ['wide', 400, 100, true]]);
  // The browser reports no overflow for content that hangs out on the left or behind a round corner.
  const slide = '<legend>Payment</legend><div style="display:flex;transform:translateX(-300px)"><p style="flex:0 0 300px">Card number</p><p style="flex:0 0 300px">Bank account</p></div>';
  const slid = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>Slide</title><style>body{margin:0}</style>'
    + field('sliding', slide, 'left:320px;width:300px;padding:0;overflow:hidden') + field('round', '<legend>Delivery</legend><div>Today</div>', 'top:200px;padding:0;border-radius:16px;overflow:hidden')), { screenId: 'WEB-legends' });
  assert.deepEqual(plain(slid.capture.screen.elements.filter(element => element.paint?.borderWidth).map(({ name, clipsContent }) => [name, clipsContent])),
    [['sliding', true], ['round', true]]);
  const quiet = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>Quiet</title>' + field('unlabeled', '<legend style="width:0;padding:0"></legend>') + field('no line', '<legend>Name</legend>', 'border:0')), { screenId: 'WEB-legends' });
  assert.deepEqual(plain(quiet.capture.limitations), []);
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
    server.title = '-' + '\u{1f4e6}'.repeat(200);
    await run('document');
    const graph = JSON.parse(fs.readFileSync(path.join(dir, 'document/tabs-graph.json'), 'utf8'));
    assert.deepEqual([graph.title, graph.tabs.source.title], Array(2).fill([...server.title].slice(0, 160).join('')));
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
    server.title = '';
    await run('viewport', ['--extent', 'viewport']);
    const top = JSON.parse(fs.readFileSync(path.join(dir, 'viewport/tabs-graph.json'), 'utf8'));
    assert.equal(top.title, '/tabs.html');
    for (const screen of top.nodes.filter(node => node.type === 'screen')) {
      assert.equal(screen.layout.height, 720);
      assert.ok(!screen.elements.some(element => /tab bottom marker/.test(element.text?.characters || '')));
      assert.deepEqual(plain(screen.coverage.reasons), ['viewport extent requested']);
    }
  } finally {
    server.close();
  }
});

test('tabs and an accordion whose rows have a line are captured', async t => {
  const browser = await chromium();
  if (!browser) { t.skip('Chromium executable unavailable'); return; }
  const server = await serve();
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-feedback-rows-'));
  t.after(() => { server.close(); fs.rmSync(dir, { recursive: true, force: true }); });
  for (const [kind, ...args] of [['tabs', '--tabs', '#tabs', '--panel', '#panel', '--click', 'Beta', '--click', 'Alpha'],
    ['disclosure', '--accordion', '#faq', '--click', 'First', '--click', 'Second', '--click', 'Second']]) {
    await promisify(execFile)('node', [path.join(ROOT, `tools/web_${kind}_capture.mjs`), '--url', `http://127.0.0.1:${server.address().port}/lined-rows.html`,
      ...args, '--settle-ms', '0', '--chrome', browser.binary, '--out', path.join(dir, kind)], { cwd: ROOT, encoding: 'utf8' });
    const graph = JSON.parse(fs.readFileSync(path.join(dir, kind, `${kind}-graph.json`), 'utf8'));
    const { states, transitions } = graph[kind], screen = id => graph.nodes.find(node => node.id === states.find(state => state.id === id).screenId);
    const heights = transitions.map(edge => screen(edge.from).elements.find(element => element.id === edge.controlElementId).box.height);
    assert.deepEqual(heights, kind === 'tabs' ? [53, 53] : [52, 52, 52]);
  }
});

test('an app whose content scrolls in an inner area arrives whole', async t => {
  const html = (outer, css = '') => `<!doctype html><title>App</title><style>html,body{height:100%;margin:0} ${css}</style>${outer}`;
  const rows = '<div style="height:1500px">Top</div><p style="margin:0;height:20px">Last row</p>';
  for (const page of [html(`<div style="display:flex;height:100%"><nav style="width:200px;background:#111111;color:#ffffff">Menu</nav><main style="flex:1;overflow:auto">${rows}</main></div>`),
    html(rows, 'html,body{overflow-x:hidden}'), html(`<header style="height:60px">Bar</header><main style="height:calc(100% - 100px);overflow-y:auto">${rows}</main><footer style="height:40px;background:#eeeeee">Foot</footer>`)]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(page), { screenId: 'WEB-app' });
    if (!observed) return;
    const { screen, coverage } = observed.capture, text = words => screen.elements.find(element => element.text?.characters === words)?.box;
    assert.ok(text('Last row').y >= 1500, page);
    assert.ok(text('Last row').y + 20 <= screen.layout.height);
    assert.deepEqual(plain([coverage.complete, coverage.reasons]), [true, []]);
    // What lies below the area moves down with its end, and what stands beside it stays.
    if (text('Foot')) assert.ok(text('Foot').y >= text('Last row').y + 20);
    if (text('Menu')) assert.ok(text('Menu').y < 30 && screen.elements.find(element => element.paint?.background === '#111111').box.height >= 1520);
  }
});

test('the area that holds the hidden content opens, and nothing beside it is torn apart', async t => {
  const page = (outer, css = '') => `<!doctype html><title>App</title><style>*{box-sizing:border-box} body{margin:0} ${css}</style>${outer}`;
  const rows = '<div style="height:1500px">Top</div><div style="height:20px">Last row</div>', links = '<p style="height:60px;margin:0">Link</p>'.repeat(20);
  const app = `<div style="display:flex;flex-direction:column;height:100vh"><header style="height:60px">Bar</header><main style="flex:1;overflow-y:auto">${rows}</main></div>`;
  const menu = css => `<div style="position:fixed;inset:0;overflow-y:auto;background:#ffffff;${css}">${links}</div>`, phone = [390, 844];
  const contact = '<header style="height:56px">Head</header><section style="height:900px">Words</section><footer style="height:120px">Foot</footer>';
  // The page, the window, the height of the frame, the last text and where it lies.
  for (const [html, size, height, words, y] of [
    [page(`<div style="padding-top:8px">${app}</div>`, 'html,body{height:100%;overflow-x:hidden}'), undefined, 1588, 'Last row', 1568],
    [page(app + menu('transform:translateX(-100%);visibility:hidden')), phone, 1580, 'Last row', 1560], [page(app + menu('transform:translateX(-100%)')), undefined, 1580, 'Last row', 1560],
    [page(contact + menu('opacity:0;visibility:hidden')), phone, 1076, 'Foot', 956], [page(contact + `<div style="height:0;overflow:hidden"><div style="height:800px;overflow:auto">${links}</div></div>`), phone, 1076, 'Foot', 956],
    [page(`<textarea style="display:block;width:900px;height:500px">${'line\n'.repeat(200)}</textarea><div>Save</div>`), undefined, 720, 'Save', 500],
    // A layer over the page leaves the page below it alone, and boxes laid out by hand move like any other.
    [page(contact.replace('900px', '600px') + menu('')), undefined, 1200, 'Foot', 656],
    [page(`<div style="position:relative;height:100vh;overflow:hidden"><div style="position:absolute;inset:0 0 40px;overflow:auto">${rows}</div><div style="position:absolute;bottom:0;height:40px">Foot</div></div>`), undefined, 1560, 'Foot', 1520]]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-area' }, size);
    if (!observed) return;
    const { screen, coverage } = observed.capture, last = screen.elements.findLast(element => element.text?.characters === words);
    assert.deepEqual([screen.layout.height, Math.round(last.box.y)], [height, y], html);
    if (words !== 'Save') assert.deepEqual(plain(coverage.reasons), [], html);
  }
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(page(`<div style="display:flex;height:100vh"><aside style="display:flex;flex-direction:column;background:#112233"><div>Logo</div><div style="margin-top:auto;height:60px;background:#556677">User</div></aside>
    <div style="flex:1;display:flex;flex-direction:column"><header style="height:50px">Bar</header><main style="flex:1;overflow:auto">${rows}</main><footer style="height:40px;background:#ccffcc">Status <b>good</b></footer></div></div>`)), { screenId: 'WEB-sides' });
  if (!observed) return;
  const { elements } = observed.capture.screen, text = words => elements.find(element => element.text?.characters.trim() === words).box, fill = color => elements.find(element => element.paint?.background === color).box;
  for (const [words, color, y, height] of [['Logo', '#112233', 0, 1610], ['User', '#556677', 660, 60], ['Status', '#ccffcc', 1570, 40], ['good', '#ccffcc', 1570, 40]]) {
    assert.deepEqual([fill(color).y, fill(color).height], [y, height], words);
    assert.ok(text(words).y >= y && text(words).y + text(words).height <= y + height, words);
  }
});

test('an inner shadow over the whole box is its color', async t => {
  const html = `<!doctype html><title>Table</title><style>body{margin:0} .on>td{background:#ffffff;box-shadow:inset 0 0 0 9999px #0d6efd;color:#ffffff} .striped>td{background:#ffffff;box-shadow:inset 0 0 0 9999px rgba(0,0,0,.05)}</style>
    <table><tr class="striped"><td>Striped</td></tr><tr class="on"><td>Selected</td></tr><tr><td style="box-shadow:inset 0 0 0 9999px transparent">Plain</td></tr></table><section style="height:80px;background:url(data:image/png;base64,${PATTERN_PNG}) center/cover;box-shadow:inset 0 0 0 2000px rgba(0,0,0,.6)">Photo</section>
    <div aria-label="ring" style="width:80px;height:80px;background:#ffffff;box-shadow:inset 0 0 0 8px #ff0000"></div><article style="width:600px;height:40px;margin:auto;background:#006633;box-shadow:0 0 0 100vmax #006633;clip-path:inset(0 -100vmax)">Band</article>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-shades' });
  if (!observed) return;
  const { screen: { elements }, images, limitations } = observed.capture, holder = words => elements.find(element => element.id === elements.find(item => item.text?.characters === words).path.at(-1));
  assert.deepEqual(plain(limitations), []);
  assert.deepEqual(['Striped', 'Selected'].map(words => [holder(words).paint.background, holder(words).paint.effects]), [['#f2f2f2', undefined], ['#0d6efd', undefined]]);
  const shade = elements.find(element => element.paint?.linearGradient);
  assert.deepEqual([shade.paint.linearGradient.stops[0].color, shade.box.height, images[0].position <= elements.indexOf(shade)], ['#00000099', 80, true]);
  assert.equal(elements.find(element => element.name === 'ring').paint.effects[0].spread, 8);
  assert.equal(holder('Band').paint.effects[0].spread, 1000);
});

test('a background picture and cut content keep an oval, or lose no more than the page cuts off', async t => {
  const photo = `url(data:image/png;base64,${PATTERN_PNG})`;
  const html = `<!doctype html><title>Oval photos</title><div style="width:120px;height:80px;border-radius:50%;background:${photo} center/cover"></div>
    <section style="width:600px;height:150px;border-radius:0 0 50% 50%/0 0 40px 40px;overflow:hidden"><p>Words</p></section>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-oval-photos' });
  if (!observed) return;
  const { capture } = observed, [photoLook] = capture.images.map(image => image.paint), hero = capture.screen.elements.find(element => element.name === 'section');
  assert.deepEqual(plain([photoLook.alphaMasks.length, photoLook.borderRadius ?? null, hero.paint.cornerRadii, capture.limitations]), [1, null, [0, 0, 40, 40], ['elliptical corner drawn round']]);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-oval-photos-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const { page } = await applyPlan(preparePlan(dir, capture));
  assert.equal(page.findAll(node => node.isMask).length, 1);
});

test('a page with too many layers arrives as far as they reach', async t => {
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent('<!doctype html><title>Long</title>' + '<p>Row</p>'.repeat(30) + '<footer>End</footer>'), { screenId: 'WEB-long', maxLayers: 20 });
  if (!observed) return;
  const { screen, coverage } = observed.capture;
  assert.equal(screen.elements.length, 20);
  assert.ok(screen.elements.every(element => element.box.y + element.box.height <= screen.layout.height + 1));
  assert.deepEqual([coverage.complete, coverage.reasons.length], [false, 1]);
  assert.match(coverage.reasons[0], /^more than 20 layers: the page below \d+ px is left out$/);
});

test('an oval stays an oval', async t => {
  const html = `<!doctype html><title>Ovals</title><style>div{width:200px;height:80px;margin:4px}</style><div style="border-radius:50%;background:#f59e0b;border:4px solid #7c2d12"></div>
    <div style="border-radius:50% 50% 0 0/100% 100% 0 0;background:linear-gradient(90deg,#ff0000,#0000ff)"></div><div style="border-radius:50%;overflow:hidden;background:#00ff00">Words</div>
    <div style="border-radius:50%;background:#123456;width:80px"></div><div style="border-radius:999px;background:#654321"></div>
    <div style="border-radius:50%;background:radial-gradient(40px 20px at 25% 50%,#ff0000,#0000ff)"></div>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-ovals' });
  if (!observed) return;
  const { elements } = observed.capture.screen, vectors = elements.filter(element => element.kind === 'vector');
  assert.deepEqual(plain(observed.capture.limitations), []);
  assert.match(vectors[0].svg, /<path d="M104 0H104A104 44 0 0 1 208 44V44A104 44 0 0 1 104 88H104A104 44 0 0 1 0 44V44A104 44 0 0 1 104 0Z" fill="#f59e0b"\/><path fill-rule="evenodd" d="[^"]*A100 40 [^"]*" fill="#7c2d12"\/>/);
  assert.match(vectors[1].svg, /<linearGradient id="g" gradientUnits="userSpaceOnUse" x1="0" y1="40" x2="200" y2="40">.*A100 80 /);
  const [, wide, high, x, y] = /<radialGradient [^>]*gradientTransform="matrix\((\S+) 0 0 (\S+) (\S+) (\S+)\)"/.exec(vectors[3].svg).map(Number), edge = Number(/offset="([^"]+)" stop-color="#0000ff"/.exec(vectors[3].svg)[1]);
  assert.deepEqual([wide * edge, high * edge, x, y].map(Math.round), [40, 20, 50, 40]);
  const cut = elements.find(element => element.clipsContent);
  assert.deepEqual(plain([vectors.length, cut.clipsContent, cut.paint.alphaMasks[0].kind, cut.paint.background]), [4, true, 'radial', undefined].map(value => value ?? null));
  assert.deepEqual(['#123456', '#654321'].map(color => elements.find(element => element.paint?.background === color).paint.borderRadius >= 40), [true, true]);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-ovals-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const { result } = await applyPlan(preparePlan(dir, observed.capture));
  assert.equal(result.receipt.screens.length, 1);
});

test('each gradient of a background is drawn, in its order and place', async t => {
  const photo = `url(data:image/png;base64,${PATTERN_PNG})`, looks = {
    over: `background:linear-gradient(#0000,#000000cc),${photo} center/cover`, two: 'background:linear-gradient(90deg,#ff000080,#0000),linear-gradient(#00ff00,#0000ff)',
    frame: 'border:2px solid transparent;background:linear-gradient(#fff,#fff) padding-box,linear-gradient(90deg,#ff0000,#0000ff) border-box', line: 'background:linear-gradient(#ff0000,#ff0000) 0 100%/50% 4px no-repeat #eeeeee',
    glow: 'background:radial-gradient(circle at 0 0,#ff0000 0,#ffffff 50px)', spot: 'background:radial-gradient(40px 20px at 50% 50%,#ff0000,#ffffff)', px: 'background:linear-gradient(90deg,#ff0000 20px,#0000ff calc(100% - 20px))',
    wide: 'background:linear-gradient(90deg,#ff0000,#0000ff) 0 0/200% 100% no-repeat' };
  const html = `<!doctype html><title>Gradients</title><style>section{width:200px;height:100px}</style>` + Object.entries(looks).map(([name, css]) => `<section aria-label="${name}" style="${css}"></section>`).join('');
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-gradients' });
  if (!observed) return;
  const { capture } = observed, { elements } = capture.screen, own = name => elements.find(element => element.name === name), inside = name => plain(elements.filter(element => element.path.at(-1) === own(name)?.id));
  assert.deepEqual(plain(capture.limitations), []);
  assert.deepEqual([inside('over').length, capture.images.length, inside('over')[0].paint.linearGradient.stops.at(-1).color], [1, 1, '#000000cc']);
  assert.ok(capture.images[0].position <= elements.findIndex(element => element.id === inside('over')[0].id));
  assert.deepEqual([own('two').paint.linearGradient.stops[0].color, inside('two')[0].paint.linearGradient.angle], ['#00ff00', 90]);
  const [back, front] = [own('frame'), ...inside('frame')].filter(element => element.paint.linearGradient);
  assert.deepEqual([back.paint.linearGradient.angle, front.box.width - back.box.width, front.paint.linearGradient.stops[0].color], [90, -4, '#ffffff']);
  const { x, y } = own('line').box;
  assert.deepEqual([own('line').paint.background, inside('line')[0].box], ['#eeeeee', { x, y: y + 96, width: 100, height: 4 }]);
  assert.deepEqual(plain([own('glow'), own('spot')].map(({ paint: { radialGradient: { centerX, centerY, radiusX, radiusY, stops } } }) => [centerX, centerY, Math.round(radiusX * 200 * stops.at(-1).position), Math.round(radiusY * 100 * stops.at(-1).position), stops.at(-1).color])),
    [[0, 0, 50, 50, '#ffffff'], [0.5, 0.5, 40, 20, '#ffffff']]);
  assert.deepEqual(plain(own('px').paint.linearGradient.stops.map(stop => Math.round(stop.position * 10))), [1, 9]);
  const [window] = inside('wide'), [{ box: whole }] = elements.filter(element => element.path.at(-1) === window.id);
  assert.deepEqual([window.clipsContent, window.box.width, whole.x, whole.width], [true, 200, window.box.x, 400], 'the box shows only the first half of its gradient');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-gradients-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const { page } = await applyPlan(preparePlan(dir, capture)), spot = byElement(page, own('spot').id);
  assert.deepEqual(plain(spot.fills.find(fill => fill.type === 'GRADIENT_RADIAL').gradientTransform), [[2.5, 0, -0.75], [0, 2.5, -0.75]]);
});

test('a blend mode, a glass panel and a turned picture look as in the browser', async t => {
  const html = `<!doctype html><title>Looks</title><style>body{margin:0}</style><img alt="" src="data:image/png;base64,${PATTERN_PNG}" style="display:block;width:80px;height:40px;object-fit:cover;transform:rotate(90deg);margin:40px">
    <div aria-label="blend" style="width:80px;height:40px;background:#ff0000;mix-blend-mode:multiply"></div><div aria-label="glass" style="width:80px;height:40px;background:#ffffff80;backdrop-filter:blur(12px)"></div>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-looks' });
  if (!observed) return;
  assert.deepEqual(plain(observed.capture.limitations), []);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'draftmaru-looks-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const { page } = await applyPlan(preparePlan(dir, observed.capture)), id = name => observed.capture.screen.elements.find(element => element.name === name).id;
  const node = key => byElement(page, key), picture = node(observed.capture.images[0].id);
  assert.equal(node(id('blend')).blendMode, 'MULTIPLY');
  assert.equal(node(id('glass')).effects[0].type, 'BACKGROUND_BLUR');
  // The picture turns around its center, 80 px from the left and 60 px from the top.
  assert.deepEqual([picture.width, picture.height], [80, 40]);
  assert.deepEqual(plain(picture.relativeTransform), [[0, -1, 100], [1, 0, 20]]);
});

test('the words of an SVG chart arrive as text over its shapes', async t => {
  const html = `<!doctype html><title>Chart</title><style>body{margin:0;font:12px Arial,"Liberation Sans"}</style><svg width="200" height="100" viewBox="0 0 100 50"><rect x="10" y="10" width="20" height="30" fill="#2563eb"/>
    <text x="20" y="48" text-anchor="middle" font-size="6" fill="#ff0000">Jan</text><foreignObject x="50" y="10" width="50" height="20"><p style="margin:0;color:#00ff00">Legend</p></foreignObject>
    <image href="data:image/png;base64,${PATTERN_PNG}" x="60" y="35" width="10" height="10"/></svg>`;
  const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(html), { screenId: 'WEB-chart' });
  if (!observed) return;
  const { screen, coverage, images } = observed.capture, [chart, month, legend] = screen.elements;
  assert.deepEqual(plain(images.map(image => [image.requestTarget, image.status, image.box])), [['data:image/png;base64,' + PATTERN_PNG, 'loaded', { x: 120, y: 70, width: 20, height: 20 }]]);
  assert.deepEqual([screen.elements.length, chart.kind, coverage.omissions], [3, 'vector', undefined]);
  assert.deepEqual(plain([month.text.characters, month.text.color, month.text.fontSize, month.text.textAlignHorizontal, legend.text.characters, legend.text.color]), ['Jan', '#ff0000', 12, 'center', 'Legend', '#00ff00']);
  assert.ok(Math.abs(month.box.x + month.box.width / 2 - 40) < 1);
});

test('a web font for a few signs does not name the font of the text', async t => {
  const html = '<!doctype html><title>Font</title><style>@font-face{font-family:"Dots";src:local("Arial"),local("Liberation Sans");unicode-range:U+2026} p{font:16px Dots,Georgia,serif}</style><p>Words…</p>';
  const observed = await capturePage(t, 'data:text/html;charset=utf-8,' + encodeURIComponent(html), { screenId: 'WEB-dots-font' });
  if (!observed) return;
  assert.notEqual(observed.capture.screen.elements[0].text.fontFamily, 'Dots');
});

test('a filled icon keeps its fill when the font is a file of the page', async t => {
  const font = Buffer.from(/font\/ttf;base64,([^)]+)/.exec(fs.readFileSync(path.join(FIXTURE, 'icons.html'), 'utf8'))[1], 'base64');
  const html = `<!doctype html><title>Font file</title><style>@font-face{font-family:Signs;src:url(/signs.ttf)} i{display:block;font:normal 24px Signs}</style><i>home</i><i style="font-variation-settings:'FILL' 1">home</i>`;
  const server = http.createServer((request, response) => response.end(request.url === '/signs.ttf' ? font : html));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const observed = await capturePage(t, `http://127.0.0.1:${server.address().port}/`, { screenId: 'WEB-font-file' });
    if (!observed) return;
    const { canvases, limitations } = observed.capture;
    assert.deepEqual(plain(limitations), ['icon font glyphs captured as images']);
    assert.equal(new Set(canvases.map(item => item.canvas.dataUrl)).size, 2);
    assert.equal(observed.fonts, 1, 'the page keeps only its own font');
  } finally {
    server.close();
  }
});

test('the background of the page fills the whole page', async t => {
  for (const [css, names] of [['body{margin:0;height:100px;background:linear-gradient(#ff0000,#0000ff)}', ['background']], ['html{background:linear-gradient(#ff0000,#0000ff)} body{background:#ffffff80}', ['background', 'body']]]) {
    const observed = await capturePage(t, 'data:text/html,' + encodeURIComponent(`<!doctype html><title>Page</title><style>${css}</style>Words`), { screenId: 'WEB-page-background' });
    if (!observed) return;
    const { screen, limitations } = observed.capture, frames = screen.elements.filter(element => element.kind === 'frame');
    assert.deepEqual([frames.map(element => element.name), screen.elements[0].box.height, limitations.length], [names, screen.layout.height, 0]);
    assert.equal(screen.elements[0].paint.linearGradient.angle, 180);
  }
});
