const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');

const bridge = vm.createContext({});
const { combinedBridgeSource } = require('./helpers/load_bridge.cjs');
vm.runInContext(combinedBridgeSource(['web_design.js']), bridge);

function run(id, characters, x, width, y = 12) {
  return { kind: 'text', id, path: ['card'], box: { x, y, width, height: 16 },
    text: { characters, fontFamily: 'Example', fontSize: 14, lineHeight: 21,
      textAlignHorizontal: 'left', letterSpacing: 0.2 } };
}

function layer(type) {
  const data = new Map();
  return { type, children: [],
    appendChild(child) { this.children.push(child); },
    findAll(predicate) { return this.children.flatMap(child => [child, ...child.findAll(predicate)]).filter(predicate); },
    setPluginData(key, value) { data.set(key, value); },
    getPluginData(key) { return data.get(key) || ''; },
    resize(width, height) { this.width = width; this.height = height; },
  };
}

function render(elements, widths) {
  const frame = { kind: 'frame', id: 'card', box: { x: 0, y: 0, width: 350, height: 89 } };
  const screen = { id: 'WEB-test', layout: frame.box, elements: [frame, ...elements] };
  const capture = structuredClone(screen);
  const font = { family: 'Example', style: 'Regular' };
  const fonts = bridge.webResolveFontMap([font], [screen]);
  const figma = { currentPage: layer('PAGE'), createFrame: () => layer('FRAME'),
    createText: () => ({ ...layer('TEXT'), height: 21,
      get width() { return widths[this.characters] ?? 500; } }) };
  const receipt = bridge.webCreateScreen(figma, screen, {}, new Set(), new Map(), fonts, 0);
  assert.deepEqual(screen, capture);
  const [root] = figma.currentPage.children;
  const labels = root.findAll(node => node.type === 'TEXT');
  for (const [i, source] of elements.filter(el => el.kind === 'text').entries()) {
    const label = labels[i];
    assert.equal(label.getPluginData('draftmaru-web-element-id'), source.id);
    assert.equal(label.fontName, font);
    assert.equal(label.fontSize, source.text.fontSize);
    assert.equal(label.letterSpacing.value, 0.2);
    assert.equal(label.lineHeight.value, source.text.lineHeight);
    assert.equal(label.textAutoResize, 'WIDTH_AND_HEIGHT');
  }
  return { labels, receipt, root };
}

test('a flex item keeps its trailing padding before it crosses the edge', () => {
  const { labels: [label] } = render([run('score', 'Score', 252, 80)], { Score: 96 });
  assert.equal(350 - label.x - label.width, 18);
});

test('a wider label shares remaining space with the adjacent control and the frame edge', () => {
  const button = { kind: 'frame', id: 'button', path: ['card'], box: { x: 0, y: 4, width: 106, height: 40 } };
  const { labels: [label] } = render([run('info', 'Details', 138, 188), button], { Details: 207 });
  assert.ok(label.x - 106 >= 12 && 350 - label.x - label.width >= 12);
});

test('both native widths constrain same-row placement regardless of paint order', () => {
  const first = run('one', 'One', 16, 120);
  const second = run('two', 'Two', 170, 142);
  for (const order of [[first, second], [second, first]]) {
    const { labels } = render(order, { One: 167, Two: 150 });
    const [a, b] = labels.sort((x, y) => x.x - y.x);
    assert.ok(a.x >= 0 && a.x + a.width < b.x && b.x + b.width <= 350);
  }
});

test('wrapped runs move only complete words and remeasure both native lines', () => {
  const first = run('el-12-1-t1', '내용이 길어지면 다음 줄로', 16, 315);
  const second = run('el-12-1-t2', '넘깁니다.', 16, 120, 33);
  second.text.breakBefore = 'space';
  const { labels, root } = render([first, second], {
    '내용이 길어지면 다음 줄로': 344, '넘깁니다.': 100, '내용이 길어지면 다음': 321,
    '내용이 길어지면': 276, '다음 줄로 넘깁니다.': 198,
  });
  assert.deepEqual(labels.map(n => n.characters), ['내용이 길어지면', '다음 줄로 넘깁니다.']);
  assert.ok(labels.every(n => n.x === 16 && n.x + n.width <= 334));
  assert.equal(labels[1].y - labels[0].y, 21);
  assert.ok(bridge.webSceneMatches(root));
  labels[1].characters = 'manual edit';
  assert.equal(bridge.webSceneMatches(root), false);
});

test('a line that is only slightly wider in Figma keeps the line break of the browser', () => {
  const second = run('el-13-1-t2', 'and more', 16, 60, 33);
  second.text.breakBefore = 'space';
  const { labels } = render([run('el-13-1-t1', 'A full line', 16, 318), second], { 'A full line': 320, 'and more': 61, 'A full': 200, 'line and more': 90 });
  assert.deepEqual(labels.map(n => n.characters), ['A full line', 'and more']);
});

test('an impossible wrap restores both strings and reports a layout problem', () => {
  const second = run('el-1-0-t2', 'Second', 16, 260, 33);
  second.text.breakBefore = 'space';
  const { labels, receipt } = render([run('el-1-0-t1', 'First line', 16, 310), second], { 'First line': 344, First: 190, Second: 286, 'line Second': 380 });
  assert.deepEqual(labels.map(n => n.characters), ['First line', 'Second']);
  assert.ok(receipt.layout_drifts.some(row => row.element_id === 'el-1-0-t1' && row.reason));
});

test('authored text, distinct sources, different styles and intended overflow keep their content', () => {
  for (const [id, next, size] of [['title-t1', 'title-t2', 14], ['el-2-0-t1', 'el-3-0-t2', 14],
    ['el-4-0-t1', 'el-4-0-t2', 16]]) {
    const second = run(next, 'B', 16, 15, 33);
    second.text.fontSize = size;
    second.text.breakBefore = 'space';
    const { labels } = render([run(id, 'Text A', 16, 306), second, run('crop', 'Overflow', -20, 340, 54)],
      { 'Text A': 342, B: 20, Text: 278, 'A B': 90, Overflow: 370 });
    assert.deepEqual(labels.map(n => n.characters), ['Text A', 'B', 'Overflow']);
    assert.equal(labels[2].x, -20);
  }
});

test('a symmetrically padded chip stays centered with a wider native label', () => {
  const chip = { kind: 'frame', id: 'chip', path: ['card'], box: { x: 10, y: 0, width: 72, height: 42 } };
  const label = run('balance', 'Ticket', 22, 48);
  label.path.push('chip');
  const { labels: [node] } = render([chip, label], { Ticket: 54 });
  assert.equal(node.x, 9);
});

test('repeated rows keep one description column when only the longest label needs to move', () => {
  const rows = ['Details', 'Summary', 'Info'].flatMap((value, index) => {
    const id = 'row-' + index;
    const y = 28 * index;
    const row = { kind: 'frame', id, path: ['card'], box: { x: 0, y, width: 350, height: 28 } };
    const control = { kind: 'frame', id: 'button-' + index, path: ['card', id], box: { x: 0, y, width: 106, height: 28 } };
    const label = run('text-' + index, value, 138, [188, 203, 115][index], y + 5);
    label.path.push(id);
    return [row, control, label];
  });
  const { labels } = render(rows, { Details: 207, Summary: 223, Info: 126 });
  assert.equal(new Set(labels.map(n => n.x)).size, 1);
  assert.ok(labels.every(n => n.x - 106 >= 8 && n.x + n.width <= 342));
});

test('a native width change leaves a roomy left-aligned description at its grid origin', () => {
  const { labels: [, description] } = render([run('key', 'Price', 0, 24),
    run('details', 'Description', 102, 180)], { Price: 33, Description: 209 });
  assert.equal(description.x, 102);
});

test('a hard break, a split word or an unknown boundary never gains a space', () => {
  for (const boundary of ['hard', 'none', undefined]) {
    const second = run('el-6-0-t2', '니다.', 16, 50, 33);
    if (boundary) second.text.breakBefore = boundary;
    const { labels, receipt } = render([run('el-6-0-t1', '다음으로 넘어갑', 16, 315), second],
      { '다음으로 넘어갑': 344, '니다.': 56, 다음으로: 202, '넘어갑 니다.': 152 });
    assert.deepEqual(labels.map(n => n.characters), ['다음으로 넘어갑', '니다.']);
    assert.ok(receipt.layout_drifts.some(row => row.element_id === 'el-6-0-t1' && row.reason));
  }
});

test('only text runs may declare a known break type', () => {
  const label = run('el-6-0-t2', 'word', 16, 80);
  const screen = { id: 'WEB-test', layout: { width: 350, height: 89 }, elements: [label] };
  const plan = { web_design: { schema: 'draftmaru-web-design-v1', assets: {}, screens: [screen] } };
  for (const boundary of ['space', 'none', 'hard']) {
    label.text.breakBefore = boundary;
    assert.doesNotThrow(() => bridge.webValidate(plan));
  }
  label.text.breakBefore = 'unknown';
  assert.throws(() => bridge.webValidate(plan), /break/i);
  label.text.breakBefore = 'space';
  label.kind = 'component';
  label.componentKey = 'button';
  assert.throws(() => bridge.webValidate(plan), /break/i);
});

test('extra width in a row of tick labels does not accumulate toward the last label', () => {
  const ticks = Array.from({ length: 6 }, (_, i) => run('tick-' + i, String(i), 12 + i * 60, 18));
  const widths = Object.fromEntries(ticks.map(t => [t.text.characters, 20]));
  for (const order of [ticks, [...ticks].reverse()]) {
    const { labels } = render(order, widths);
    const xs = labels.sort((a, b) => a.x - b.x).map(n => n.x);
    assert.deepEqual(xs, [12, 71, 131, 191, 251, 310], 'tick labels drifted off their original centers');
  }
});

function fractionalRow(properties, siblings = []) {
  const row = { kind: 'frame', id: 'header', path: ['card'], paint: {}, clipsContent: false,
    box: { x: 0, y: 4, width: 100, height: 20.25 }, ...properties };
  const label = run('title', 'Title', 0, 35, 5);
  label.path.push(row.id);
  label.text.lineHeight = 20.26;
  const { root, labels: [node] } = render([row, label, ...siblings], { Title: 36 });
  const [frame] = root.findAll(n => n.getPluginData('draftmaru-web-element-id') === row.id);
  return { frame, node };
}

test('a rounded native line fits a transparent fractional row without shrinking its type', () => {
  const { frame, node } = fractionalRow({});
  assert.equal(frame.height, 21, 'native line escaped a fractional row');
  assert.equal(node.y, 0);
  assert.equal(node.height, 21);
  assert.equal(node.lineHeight.value, 20.26);
});

test('line rounding cannot grow painted, clipped, obstructed or undersized rows', () => {
  const adjacent = { kind: 'frame', id: 'next', path: ['card'], box: { x: 20, y: 24.25, width: 35, height: 12 } };
  for (const [props, siblings] of [[{ paint: { color: '#fff000' } }], [{ clipsContent: true }], [{}, [adjacent]],
    [{ box: { x: 0, y: 4, width: 100, height: 19 } }]]) {
    const { frame, node } = fractionalRow(props, siblings);
    assert.equal(frame.height, props.box?.height ?? 20.25);
    assert.equal(node.height, 21);
  }
});
