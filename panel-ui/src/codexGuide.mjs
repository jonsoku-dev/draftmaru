// What the pet says in each observed state, and whether a message for the Codex conversation goes with it.
// A reason without a message is fixed by the user in Figma.
const reasons = {
  'missing-control-config': true, 'server-unreachable': true, 'control-auth-rejected': true, 'control-request-rejected': true,
  'context-mismatch': true, 'stale-runtime': true, 'stale-server': true, 'plugin-error': true, 'file-key-unavailable': false,
};
const codes = new Set(['payload-limit-exceeded', 'relay-context-unavailable']);
const profileFailures = new Set(['profile-save-failed', 'profile-storage-unavailable']);

/** The one thing that needs the user now, or null. Connection problems come before the last result. */
export function codexGuide(state) {
  const { diagnostics: diag, lastResult, status } = state;
  if (state.staleSince) {
    const open = status === 'busy' || status === 'uncertain' || lastResult === 'uncertain';
    return open ? { key: 'result-unconfirmed', prompt: true } : { key: 'figma-silent', prompt: false };
  }
  if (codes.has(diag?.code)) return { key: diag.code, prompt: true };
  if (Object.hasOwn(reasons, diag?.reason ?? '')) return { key: diag.reason, prompt: reasons[diag.reason] };
  if (status === 'busy') return null;
  if (lastResult === 'error' && profileFailures.has(state.resultDetail?.code)) return { key: 'profile-not-saved', prompt: true };
  // A partial result without counts cannot say what failed, so it is treated as unconfirmed.
  if (lastResult === 'uncertain' || (lastResult === 'partial' && !state.resultDetail?.total)) return { key: 'result-unconfirmed', prompt: true };
  if (lastResult === 'error') return { key: 'result-error', prompt: true };
  if (lastResult === 'partial') return { key: 'result-partial', prompt: true };
  if (status === 'live' && state.profile?.needsSetup === true) return { key: 'profile-unverified', prompt: true };
  return null;
}

/** Requests that fit a healthy connection right now. */
export function codexSuggestions(state) {
  if (state.status !== 'live' || codexGuide(state)) return [];
  const selection = state.selectionTotal > 1 ? 'selection-many' : state.selectionTotal === 1 ? 'selection-one' : 'selection-none';
  return state.lastResult === 'ok' ? ['work-done', selection] : [selection];
}
