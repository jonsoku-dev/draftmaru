'use strict';

/* Stands in for the open panel: answers the plugin's control requests with the panel's own code and env.fetch.
 * env is the global object of the script that holds workspace_transport.js. It loses its fetch, because the plugin must not use it. */
const relay = import('../../panel-ui/src/controlRelay.mjs');
module.exports = env => {
  const {fetch} = env, ui = (env.figma ||= {}).ui ||= {}, post = ui.postMessage;
  delete env.fetch;
  const request = async (url, init) => {
    const response = await fetch(url, init);
    return {status: response.status ?? (response.ok === false ? 500 : 200),
      headers: {get: name => response.headers?.get?.(name) ?? null},
      text: async () => typeof response.text === 'function' ? response.text() : JSON.stringify(await response.json())};
  };
  const panel = new EventTarget();
  const open = relay.then(({relayControlRequests}) => relayControlRequests(
    // With the host script the reply takes the same way as in Figma.
    reply => env.figma.ui.onmessage ? env.figma.ui.onmessage(reply) : env.controlPanelReply(reply), panel, request));
  ui.postMessage = message => {
    if (message?.type !== 'workspace-control-request') return post?.call(ui, message);
    open.then(() => panel.dispatchEvent(Object.assign(new Event('message'), {data:{pluginMessage:message}})));
  };
  return env;
};
module.exports.ready = relay;
