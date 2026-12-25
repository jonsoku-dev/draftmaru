const assert = require('node:assert/strict');
const { captureWebDesign } = require('../tools/web_design_capture.js');

// Simulate two DOM ranges. Collapsed whitespace has no ink and no measurable width.
function capture(gap, whiteSpace = 'normal', words = ['가','나'], hyphen = false) {
  const text = '가' + gap + '나';
  const start = { x: 5, y: 5, width: 13, height: 16 };
  const end = { ...start, y: 26 };
  let index;
  const body = {
    tagName: 'BODY', nodeType: 1, children: [], childNodes: [{ nodeType: 3, textContent: text }],
    getBoundingClientRect: () => ({ x: 0, y: 0, width: 160, height: 100 }),
    getAttribute: () => null, textContent: text,
  };
  const createRange = () => ({
    selectNodeContents() { index = undefined; }, setStart(node, i) { index = i; }, setEnd() {},
    getClientRects: () => index === undefined ? [start, end] : index === 0 ? [start] : hyphen ? [{ ...start, x: 18, width: 5 }, end] : [end],
    getBoundingClientRect: () => index === 0 ? start : index === text.length - 1 ? end : { ...start, width: 0 },
  });
  const style = { display: 'block', visibility: 'visible', opacity: '1', whiteSpace,
    backgroundColor: 'rgb(255,255,255)', backgroundImage: 'none', borderTopWidth: '0px',
    fontFamily: 'Inter', fontWeight: '400', fontSize: '14px', lineHeight: '21px',
    textAlign: 'left', color: 'rgb(0,0,0)', maskImage: 'none', filter: 'none', boxShadow: 'none' };
  Object.assign(globalThis, { innerWidth: 160, innerHeight: 100, scrollX: 0, scrollY: 0,
    document: { body, createRange, title: 'Text runs', documentElement: { clientWidth: 160, scrollHeight: 100 } },
    location: { origin: 'https://example.test', pathname: '/' }, getComputedStyle: () => style });
  const result = captureWebDesign({screenId:'WEB-words'});
  const runs = result.screen.elements.filter(e => e.kind === 'text').map(e => e.text);
  assert.deepEqual(runs.map(r => r.characters), words);
  assert.equal(runs[0].breakBefore, undefined);
  return runs[1].breakBefore;
}
// The letter after an automatic hyphen reports the hyphen too.
assert.equal(capture('', 'normal', ['가-','나'], true), 'none');
assert.equal(capture(' '), 'space', 'collapsed space evidence missing');
assert.equal(capture('  '), 'space');
assert.equal(capture(''), 'none');
assert.equal(capture('\u00a0'), 'none');
assert.equal(capture('\n'), 'hard');
assert.equal(capture(' ', 'pre-wrap'), 'hard');
assert.equal(capture('\t', 'break-spaces'), 'hard');
