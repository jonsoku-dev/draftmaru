import React, { useRef, useState } from 'react';
import { copySelectionCommand } from './browserUtils.mjs';

/** One sentence for the Codex conversation. The panel only copies it; it never sends or runs anything. */
export default function CodexPrompt({ prompt, t, hidden = false, onBlocked }) {
  const words = useRef(null);
  const [copy, setCopy] = useState({ prompt: '', status: '' });
  const status = copy.prompt === prompt ? copy.status : '';
  function copyPrompt() {
    const copied = copySelectionCommand(words.current, true);
    setCopy({ prompt, status: copied ? 'copied' : 'manual' });
    if (!copied) onBlocked?.();
  }
  return (
    <div className="codex-prompt">
      <p ref={words} className={hidden ? 'codex-prompt-hidden' : 'codex-prompt-text'} aria-hidden={hidden || undefined}>{prompt}</p>
      <button type="button" className="codex-prompt-copy" onClick={copyPrompt}>{t(status === 'copied' ? 'relay.prompt.copied' : 'relay.prompt.copy')}</button>
      <span className={status === 'manual' && !hidden ? '' : 'codex-prompt-hidden'} role="status">{status && t(`relay.prompt.${status}`)}</span>
    </div>
  );
}
