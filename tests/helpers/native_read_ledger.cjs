const {readNativeSemantics} = require('../../figma-bridge/native_semantic_read.js');

// Runs the native read on a page whose nodes record every property that the read asks for.
async function nativeReadGetterLedger(figma, page, request) {
  const getters = new Set();
  const proxies = new WeakMap();
  const wrap = node => {
    if (!node || typeof node !== 'object') return node;
    if (!proxies.has(node)) proxies.set(node, new Proxy(node, {
      get(target, key, receiver) {
        if (typeof key === 'string' && key !== 'then') getters.add(target.id + '.' + key);
        if (key === 'findAll') return predicate => (target.findAll(predicate) || []).map(wrap);
        if (key === 'children') return (target.children || []).map(wrap);
        if (key === 'parent') return wrap(target.parent);
        const value = Reflect.get(target, key, receiver);
        return typeof value === 'function' ? value.bind(target) : value;
      },
    }));
    return proxies.get(node);
  };
  return {full: await readNativeSemantics(figma, wrap(page), request), getters: [...getters]};
}

module.exports = {nativeReadGetterLedger};
