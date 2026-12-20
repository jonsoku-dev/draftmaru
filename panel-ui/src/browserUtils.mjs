export function nonempty(value, fallback = '') {
  return typeof value === 'string' && value.trim() ? value : fallback;
}

export function downloadJson(filename, dataOrText) {
  const text = typeof dataOrText === 'string' ? dataOrText : JSON.stringify(dataOrText, null, 2);
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function copySelectionCommand(targetEl, rangeSelect = false) {
  if (!targetEl) return false;
  if (rangeSelect) {
    const selection = window.getSelection?.();
    if (!selection || !document.createRange) return false;
    const range = document.createRange();
    range.selectNodeContents(targetEl);
    selection.removeAllRanges();
    selection.addRange(range);
  } else {
    targetEl.focus?.();
    targetEl.select?.();
  }
  try {
    return Boolean(document.execCommand('copy'));
  } catch {
    return false;
  }
}
