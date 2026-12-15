/* Read the component identity referenced by the exported instance itself. */
function assetRestInstanceIdentity(response, nodeId) {
  const nativeId = value => typeof value === 'string' && value.length <= 200 && /^I?\d+:\d+(?:;\d+:\d+)*$/.test(value);
  const nativeKey = value => typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value) ? value : null;
  const lookup = (entries, id) => entries && Object.prototype.hasOwnProperty.call(entries, id) ? entries[id] : undefined;
  const document = response?.document;
  if (document?.id !== nodeId || document.type !== 'INSTANCE' || !nativeId(document.componentId)) return null;

  const id = document.componentId;
  const entry = lookup(response.components, id);
  const key = nativeKey(entry?.key);
  if (!key) return null;
  const name = entry.name;
  const component = {id, key, name: undefined, source: 'json_rest_v1'};
  if (typeof name === 'string' && name.length <= 512 && !/[\x00-\x1f\x7f]/.test(name)) component.name = name;
  if (typeof entry.remote === 'boolean') component.remote = entry.remote;
  const setId = entry.componentSetId;
  if (nativeId(setId)) {
    const setKey = nativeKey(lookup(response.componentSets, setId)?.key);
    if (setKey) component.variant_set = {id: setId, key: setKey};
  }
  return component;
}

// A remote definition may not resolve while the desktop editor is offline.
async function assetBoundedRead(read, milliseconds) {
  let timer;
  try {
    return await Promise.race([read(), new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error('Native read timed out')), milliseconds);
    })]);
  } finally {
    clearTimeout(timer);
  }
}

if (typeof module !== 'undefined') module.exports = {assetRestInstanceIdentity, assetBoundedRead};
