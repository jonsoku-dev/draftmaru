export function nonempty(value, fallback = '') {
  return typeof value === 'string' && value.trim() ? value : fallback;
}

export function downloadJson(filename, data) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function copyText(target) {
  const selection = window.getSelection?.();
  if (!target || !selection || !document.createRange) return false;
  const range = document.createRange();
  range.selectNodeContents(target);
  selection.removeAllRanges();
  selection.addRange(range);
  try {
    return Boolean(document.execCommand('copy'));
  } catch {
    return false;
  }
}
