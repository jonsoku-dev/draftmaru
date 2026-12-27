const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '../..');
const BRIDGE_DIR = path.join(ROOT, 'figma-bridge');
const BASE_HELPERS = ['native_style_token_helpers.js', 'native_layer_look.js', 'native_last_read.js'];

function normalizeModuleName(name) {
  return name.endsWith('.js') ? name : `${name}.js`;
}

function readBridgeSource(name) {
  return fs.readFileSync(path.join(BRIDGE_DIR, normalizeModuleName(name)), 'utf8');
}

function combinedBridgeSource(names, { includeHelpers = true } = {}) {
  const ordered = [...(includeHelpers ? BASE_HELPERS.filter(name => !names.map(normalizeModuleName).includes(name)) : []), ...names];
  return ordered.map(readBridgeSource).join('\n');
}

function loadBridgeContext(names, globals = {}, options = {}) {
  const context = vm.isContext(globals) ? globals : vm.createContext({ ...globals });
  const source = combinedBridgeSource(names, options);
  vm.runInContext(source, context);
  return context;
}

module.exports = {
  combinedBridgeSource,
  loadBridgeContext,
  readBridgeSource,
};
