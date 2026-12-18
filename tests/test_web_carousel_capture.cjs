const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const MODULE_URL = pathToFileURL(path.join(__dirname, '..', 'tools', 'web_carousel_capture.mjs')).href;

test('hasFreshStartWindow reuses a settled card-0 window when sufficient gesture margin remains', async () => {
  const { FRESH_START_GESTURE_BUDGET_MS, hasFreshStartWindow } = await import(MODULE_URL);
  assert.equal(FRESH_START_GESTURE_BUDGET_MS, 1800);
  const start = 10_000;
  assert.equal(hasFreshStartWindow({ index: 0, offset: 0 }, start, start + 350, 4000), true);
  assert.equal(hasFreshStartWindow({ index: 0, offset: -1.9 }, start, start + 2199, 4000), true);
});

test('hasFreshStartWindow falls back to waitCycle when card, alignment, timestamps, or budget are unsafe', async () => {
  const { FRESH_START_GESTURE_BUDGET_MS, hasFreshStartWindow } = await import(MODULE_URL);
  const start = 10_000;
  // Exact budget boundary and over-budget
  assert.equal(hasFreshStartWindow({ index: 0, offset: 0 }, start, start + 4000 - FRESH_START_GESTURE_BUDGET_MS, 4000), false);
  assert.equal(hasFreshStartWindow({ index: 0, offset: 0 }, start, start + 2500, 4000), false);
  // Short interval cannot leave full gesture budget
  assert.equal(hasFreshStartWindow({ index: 0, offset: 0 }, start, start + 50, 1000), false);
  // Wrong card or unsettled offset
  assert.equal(hasFreshStartWindow({ index: 1, offset: 0 }, start, start + 100, 4000), false);
  assert.equal(hasFreshStartWindow({ index: 0, offset: 2 }, start, start + 100, 4000), false);
  assert.equal(hasFreshStartWindow({ index: 0, offset: -2 }, start, start + 100, 4000), false);
  // Missing state, clock skew, or non-finite values
  assert.equal(hasFreshStartWindow(null, start, start + 100, 4000), false);
  assert.equal(hasFreshStartWindow({ index: 0, offset: 0 }, start, start - 1, 4000), false);
  assert.equal(hasFreshStartWindow({ index: 0, offset: 0 }, undefined, start + 100, 4000), false);
  assert.equal(hasFreshStartWindow({ index: 0, offset: 0 }, start, Number.NaN, 4000), false);
});
