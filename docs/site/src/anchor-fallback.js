const BANNER_ATTR = 'data-anchor-fallback';
const messages = {
  ko: {
    text: (id) => `이 언어 문서에서 해당 절(#${id})을 찾을 수 없어 문서 맨 위를 표시합니다.`,
    dismiss: '알림 닫기',
  },
  ja: {
    text: (id) => `この言語のページには該当するセクション（#${id}）がないため、ページの先頭を表示しています。`,
    dismiss: '通知を閉じる',
  },
};

let pendingFrame = 0;

function removeBanner() {
  const existing = document.querySelector(`[${BANNER_ATTR}]`);
  if (existing) existing.remove();
}

function currentLocale() {
  const lang = (document.documentElement.lang || '').toLowerCase();
  if (lang.startsWith('ja') || window.location.pathname.startsWith('/ja/')) {
    return 'ja';
  }
  return 'ko';
}

function decodeHash() {
  const raw = window.location.hash ? window.location.hash.slice(1) : '';
  if (!raw) return '';
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
}

function renderBanner(id) {
  const container = document.querySelector('article') || document.querySelector('main');
  if (!container) return;
  const copy = messages[currentLocale()] || messages.ko;

  let banner = document.querySelector(`[${BANNER_ATTR}]`);
  if (!banner) {
    banner = document.createElement('div');
    banner.setAttribute(BANNER_ATTR, '');
    banner.setAttribute('role', 'status');
    banner.className = 'anchor-fallback-banner';

    const message = document.createElement('span');
    message.className = 'anchor-fallback-message';

    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'anchor-fallback-dismiss';
    button.textContent = '×';
    button.addEventListener('click', removeBanner);

    banner.append(message, button);
  }

  const message = banner.querySelector('.anchor-fallback-message');
  const button = banner.querySelector('.anchor-fallback-dismiss');
  if (message) message.textContent = copy.text(id);
  if (button) button.setAttribute('aria-label', copy.dismiss);

  if (banner.parentElement !== container || container.firstElementChild !== banner) {
    container.prepend(banner);
  }
}

function evaluateAnchor() {
  pendingFrame = 0;
  const id = decodeHash();
  if (!id || document.getElementById(id)) {
    removeBanner();
    return;
  }
  renderBanner(id);
}

function scheduleCheck() {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  const id = decodeHash();
  if (!id || document.getElementById(id)) {
    if (pendingFrame) {
      window.cancelAnimationFrame(pendingFrame);
      pendingFrame = 0;
    }
    removeBanner();
    return;
  }
  if (pendingFrame) window.cancelAnimationFrame(pendingFrame);
  pendingFrame = window.requestAnimationFrame(evaluateAnchor);
}

if (typeof window !== 'undefined' && typeof document !== 'undefined') {
  window.addEventListener('hashchange', scheduleCheck);
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', scheduleCheck, {once: true});
  } else {
    scheduleCheck();
  }
}

export function onRouteDidUpdate() {
  scheduleCheck();
}
