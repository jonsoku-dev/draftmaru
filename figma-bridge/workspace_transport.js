/* Pure control transport. Domain checks stay in workspace_control.js. */
function controlPayloadSize(value, limit) {
  if (value.length > limit) throw Object.assign(Error('Local command payload exceeds its limit'), {code: 'payload-limit-exceeded'});
  let bytes = 0;
  for (let index = 0; index < value.length; index++) {
    const code = value.charCodeAt(index);
    if (code < 128) bytes++;
    else if (code < 0x800) bytes += 2;
    else if (code >= 0xd800 && code <= 0xdbff && index + 1 < value.length && value.charCodeAt(index + 1) >= 0xdc00 && value.charCodeAt(index + 1) <= 0xdfff) {index++; bytes += 4;}
    else bytes += 3;
    if (bytes > limit) throw Object.assign(Error('Local command payload exceeds its limit'), {code: 'payload-limit-exceeded'});
  }
  return bytes;
}
/* Figma gives every reply of the plugin's own fetch three 16-bit numbers and never frees them. After about 8,800 replies the numbers
 * run out, and reading a reply fails or calls another Figma function until the plugin is reopened. The panel has no such limit,
 * so it sends the requests (panel-ui/src/controlRelay.mjs). */
let controlPanelSequence = 0;
const controlPanelWaiting = new Map();
function controlPanelRequest(request) {
  const id = ++controlPanelSequence;
  return new Promise((resolve, reject) => {
    controlPanelWaiting.set(id, {resolve, reject});
    figma.ui.postMessage({type:'workspace-control-request', id, ...request});
  });
}
function controlPanelReply(message) {
  const waiting = controlPanelWaiting.get(message.id);
  controlPanelWaiting.delete(message.id);
  if (Number.isInteger(message.status)) waiting?.resolve(message);
  else waiting?.reject(Object.assign(Error('No reply from the local control server'), {code: 'server-unreachable'}));
}
async function controlRequest(route, body, readResult = false) {
  const config = WORKSPACE_CONTROL_CONFIG;
  const origin = config && typeof config.url === 'string' && config.url.match(/^http:\/\/(?:localhost|127\.0\.0\.1):([0-9]{1,5})$/);
  if (!origin || Number(origin[1]) < 1 || Number(origin[1]) > 65535 || typeof config.token !== 'string' || !config.token ||
      !['poll', 'poll-wake', 'result', 'readiness', 'native-started'].includes(route) || !body || typeof body !== 'object' || Array.isArray(body))
    throw Error('Invalid local command endpoint or envelope');
  const limits = WORKSPACE_PROFILE_POLICY.controlTransport;
  const allowLargeRead = readResult && route === 'result' && body.status === 'ok' && typeof body.readback_json === 'string';
  const budget = allowLargeRead ? limits.largeRead : limits.normal;
  const responseLimit = limits.replyBytes;
  if (![budget.bodyBytes, budget.readbackBytes, responseLimit].every(n => Number.isSafeInteger(n) && n > 0)) {
    throw Error('Invalid local transport budget');
  }
  let readbackBytes = 0;
  if (typeof body.readback_json === 'string') {
    readbackBytes = controlPayloadSize(body.readback_json, budget.readbackBytes);
  }
  const encoded = JSON.stringify(body);
  const bodyBytes = controlPayloadSize(encoded, budget.bodyBytes);
  if (allowLargeRead && (readbackBytes > limits.normal.readbackBytes || bodyBytes > limits.normal.bodyBytes)) route = 'result-large';
  const timeoutMs = WORKSPACE_PROFILE_POLICY.controlEndpoint.timeoutsMs.pluginRequest;
  let timer;
  try {
    const reply = await Promise.race([
      controlPanelRequest({url: config.url + '/control/' + route, timeoutMs, maxBytes: responseLimit, repeatWhileBusy: route === 'native-started', options: {
        method: 'POST', headers: {'Authorization': 'Bearer ' + config.token, 'Content-Type':'application/json'}, body: encoded
      }}),
      new Promise((_, reject) => {timer = setTimeout(() => reject(Object.assign(Error('Local command request timed out'), {code: 'request-timeout'})), timeoutMs);})
    ]);
    if (reply.status < 200 || reply.status > 299) {
      let reason;
      try {reason = JSON.parse(reply.text)?.reason;} catch (_) {}
      throw Object.assign(Error('Local command receipt rejected (' + reply.status + ')'), {
        status: reply.status,
        ...(typeof reason === 'string' && /^[a-z0-9-]{1,80}$/.test(reason) ? {reason} : {})
      });
    }
    if (reply.oversize) throw Object.assign(Error('Local command payload exceeds its limit'), {code: 'payload-limit-exceeded'});
    controlPayloadSize(reply.text, responseLimit);
    return JSON.parse(reply.text);
  } finally {clearTimeout(timer);}
}
