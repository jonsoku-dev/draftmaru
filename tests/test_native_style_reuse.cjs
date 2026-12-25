#!/usr/bin/env node
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const helpers = require('../figma-bridge/native_style_token_helpers.js');
const { host, packet } = require('./helpers/finalize_native_build_reads.cjs');

// Returns saved styles as Figma does: 32-bit numbers, other key order, and defaults filled in.
function savedStyles() {
  const text = [], effect = [], grid = [];
  const round = value => typeof value === 'number' ? Math.fround(value)
    : Array.isArray(value) ? value.map(round)
      : value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).map(([key, item]) => [key, round(item)])) : value;
  const style = (list, field, fill) => {
    const own = { id: `S:${list.length}`, name: '' };
    let saved;
    Object.defineProperty(own, field, { get: () => saved, set: value => { saved = round(value).map(fill); } });
    list.push(own);
    return own;
  };
  const textStyle = () => {
    const own = { id: `T:${text.length}`, name: '', fontName: null, textCase: 'ORIGINAL', textDecoration: 'NONE', paragraphSpacing: 0,
      paragraphIndent: 0, listSpacing: 0, leadingTrim: 'NONE', hangingPunctuation: false, hangingList: false, boundVariables: {},
      setBoundVariable(field, variable) { this.boundVariables[field] = { type: 'VARIABLE_ALIAS', id: variable.id }; } };
    for (const [field, start] of [['fontSize', 12], ['lineHeight', { unit: 'AUTO' }], ['letterSpacing', { unit: 'PERCENT', value: 0 }]]) {
      let saved = start;
      Object.defineProperty(own, field, { get: () => saved, set: value => { saved = round(value); } });
    }
    text.push(own);
    return own;
  };
  const figma = {
    createTextStyle: textStyle,
    createEffectStyle: () => style(effect, 'effects', ({ type, visible = true, radius, ...rest }) => ({ type, visible, radius, boundVariables: {},
      ...(/BLUR/.test(type) ? { blurType: 'NORMAL' } : { color: rest.color, offset: rest.offset, spread: 0, blendMode: 'NORMAL' }),
      ...(type === 'DROP_SHADOW' ? { showShadowBehindNode: true } : {}), ...rest })),
    createGridStyle: () => style(grid, 'layoutGrids', ({ pattern, visible = true, ...rest }) => ({ pattern, visible,
      color: { r: 1, g: 0, b: 0, a: Math.fround(0.1) }, ...rest, boundVariables: {} })),
    getLocalTextStylesAsync: async () => text,
    getLocalEffectStylesAsync: async () => effect,
    getLocalGridStylesAsync: async () => grid,
  };
  return { figma, text, effect, grid };
}

const BODY = { name: 'Web/Typography/Arial/Regular/13.33', namePrefix: 'Web/Typography/', fontName: { family: 'Arial', style: 'Regular' }, fontSize: 13.3333 };
const SHADOW = { type: 'DROP_SHADOW', offset: { x: 0, y: 1.1 }, radius: 2, spread: 0, color: { r: 0.1, g: 0, b: 0, a: 0.15 }, blendMode: 'NORMAL', visible: true };

test('a second import uses the saved text, effect and grid styles again', async () => {
  const saved = savedStyles(), { figma } = saved;
  const texts = [BODY, { ...BODY, name: 'Web/Typography/b', lineHeight: { unit: 'PIXELS', value: 25.6 }, letterSpacing: { unit: 'PIXELS', value: -0.33 } },
    { ...BODY, name: 'Web/Typography/c', textDecoration: 'UNDERLINE', fontSizeVar: { id: 'v:size' } }];
  const effects = [[SHADOW], [{ ...SHADOW, type: 'INNER_SHADOW' }, SHADOW], [{ type: 'LAYER_BLUR', blurType: 'NORMAL', radius: 4.3, visible: true }],
    [{ type: 'BACKGROUND_BLUR', radius: 6, visible: true }]];
  const grids = [1280, 768, 390].flatMap(width => [true, false].map(includeVisibility => helpers.nativeDefaultLayoutGrids(width, { includeVisibility })));
  const run = async () => {
    const reused = [], caches = [new Map(), new Map(), new Map()];
    for (const spec of texts) reused.push((await helpers.nativeApplyLocalTextStyle(figma, spec, caches[0])).reused);
    for (const [index, value] of effects.entries()) reused.push((await helpers.nativeApplyLocalEffectStyle(figma, { effectStyleId: '' }, value, `Web/Effect/${index}`, caches[1])).reused);
    for (const [index, value] of grids.entries()) reused.push((await helpers.nativeApplyLocalGridStyle(figma, { gridStyleId: '' }, value, `Web/Grid/${index}`, caches[2])).reused);
    return reused;
  };
  assert.ok((await run()).every(reused => !reused));
  assert.deepEqual(await run(), Array(texts.length + effects.length + grids.length).fill(true));
  assert.deepEqual([saved.text.length, saved.effect.length, saved.grid.length], [texts.length, effects.length, grids.length]);
});

test('a style that looks different is not used', async () => {
  const change = async (field, value) => {
    const { figma, text } = savedStyles();
    await helpers.nativeApplyLocalTextStyle(figma, BODY, new Map());
    text[0][field] = value;
    return (await helpers.nativeApplyLocalTextStyle(figma, BODY, new Map())).reused;
  };
  for (const [field, value] of [['fontSize', 14], ['letterSpacing', { unit: 'PERCENT', value: 2 }], ['lineHeight', { unit: 'PIXELS', value: 20 }],
    ['textDecoration', 'UNDERLINE'], ['textCase', 'UPPER'], ['paragraphSpacing', 8], ['paragraphIndent', 8], ['listSpacing', 4], ['leadingTrim', 'CAP_HEIGHT'],
    ['textWrapStyle', 'BALANCE'], ['hangingPunctuation', true], ['hangingList', true], ['fontName', { family: 'Arial', style: 'Bold' }], ['boundVariables', { lineHeight: { id: 'v:1' } }],
    ['boundVariables', { fontSize: { id: 'v:1' } }]]) assert.equal(await change(field, value), false, field);
  assert.equal(await change('description', 'my note'), true);

  const { figma, text } = savedStyles(), variable = { ...BODY, fontName: { family: 'Inter', style: 'Regular', variationSettings: { slnt: 0, wght: 400 } } };
  await helpers.nativeApplyLocalTextStyle(figma, variable, new Map());
  assert.equal((await helpers.nativeApplyLocalTextStyle(figma, variable, new Map())).reused, true);
  assert.equal((await helpers.nativeApplyLocalTextStyle(figma, { ...variable, fontName: { ...variable.fontName, variationSettings: { wght: 400 } } }, new Map())).reused, true);
  text[0].fontName = { ...variable.fontName, variationSettings: { slnt: 0, wght: 450 } };
  assert.equal((await helpers.nativeApplyLocalTextStyle(figma, variable, new Map())).reused, false);

  for (const other of [{ ...SHADOW, visible: false }, { ...SHADOW, showShadowBehindNode: false }, { ...SHADOW, blendMode: 'MULTIPLY' }, { ...SHADOW, spread: 1 },
    { ...SHADOW, color: { ...SHADOW.color, a: 0.2 } }, { ...SHADOW, boundVariables: { color: { id: 'v:1' } } }]) {
    const { figma } = savedStyles();
    await helpers.nativeApplyLocalEffectStyle(figma, { effectStyleId: '' }, [other], 'Web/Effect/a', new Map());
    assert.equal((await helpers.nativeApplyLocalEffectStyle(figma, { effectStyleId: '' }, [SHADOW], 'Web/Effect/a', new Map())).reused, false, JSON.stringify(other));
  }
});

test('a draft that was cut off can run again beside the text styles it left behind', async () => {
  const h = host(packet(2)), { figma } = h, made = [], create = figma.createTextStyle.bind(figma);
  figma.createTextStyle = () => { const style = create(); made.push(style); return style; };
  figma.getLocalTextStylesAsync = async () => made;
  const read = figma.variables.getLocalVariableCollectionsAsync;
  await new Promise(resolve => {
    figma.variables.getLocalVariableCollectionsAsync = () => { resolve(); return new Promise(() => {}); };
    h.context.makeDraft();
  });
  const left = made.length;
  assert.ok(left > 0);
  for (const page of figma.root.children.filter(item => item !== h.initialPage)) page.remove();
  figma.variables.getLocalVariableCollectionsAsync = read;
  figma.currentPage = h.initialPage;
  const page = await h.context.makeDraft();
  assert.deepEqual(JSON.parse(page.getPluginData('draftTextStyles')), made.slice(left).map(style => style.id));
});
