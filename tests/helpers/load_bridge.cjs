const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '../..');
const BRIDGE_DIR = path.join(ROOT, 'figma-bridge');
const BASE_HELPER = 'native_style_token_helpers.js';

function normalizeModuleName(name) {
  return name.endsWith('.js') ? name : `${name}.js`;
}

function readBridgeSource(name) {
  return fs.readFileSync(path.join(BRIDGE_DIR, normalizeModuleName(name)), 'utf8');
}

function combinedBridgeSource(names, { includeHelpers = true } = {}) {
  const ordered = includeHelpers && !names.map(normalizeModuleName).includes(BASE_HELPER)
    ? [BASE_HELPER, ...names]
    : [...names];
  return ordered.map(readBridgeSource).join('\n');
}

function loadBridgeContext(names, globals = {}, options = {}) {
  const context = vm.isContext(globals) ? globals : vm.createContext({ ...globals });
  const source = combinedBridgeSource(names, options);
  vm.runInContext(source, context);
  return context;
}

module.exports = {
  BRIDGE_DIR,
  combinedBridgeSource,
  loadBridgeContext,
  readBridgeSource,
};
