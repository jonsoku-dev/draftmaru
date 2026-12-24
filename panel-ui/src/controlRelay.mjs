// The plugin's own fetch stops working after about 8,800 replies (see figma-bridge/workspace_transport.js).
// The panel is an ordinary page without that limit, so it sends the requests to the local control server.
const controlAddress = /^http:\/\/(?:localhost|127\.0\.0\.1):\d{1,5}\/control\/[a-z-]+$/;

async function answer({ id, url, options, timeoutMs, maxBytes }, request) {
  const reply = { type: 'workspace-control-response', id };
  try {
    if (!controlAddress.test(url)) throw new Error('Not a local control address');
    const response = await request(url, { ...options, signal: AbortSignal.timeout(timeoutMs) });
    if (Number(response.headers.get('Content-Length')) > maxBytes) return { ...reply, status: response.status, oversize: true };
    return { ...reply, status: response.status, text: await response.text() };
  } catch (error) {
    return { ...reply, error: String(error).slice(0, 240) };
  }
}

/** Answers each request of the plugin with the status and text of the reply, or with an error when no whole reply came back. */
export function relayControlRequests(send, panel = window, request = fetch) {
  const receive = async (event) => {
    const message = event.data?.pluginMessage;
    if (message?.type === 'workspace-control-request') send(await answer(message, request));
  };
  panel.addEventListener('message', receive);
  return () => panel.removeEventListener('message', receive);
}
