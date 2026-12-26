const BANNER_ATTR = 'data-anchor-fallback';
let pendingFrame = 0;
let dismissed = ''; // One change of the address can ask for the check twice, also after the click.

function removeBanner() {
  const existing = document.querySelector(`[${BANNER_ATTR}]`);
  if (existing) existing.remove();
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
    button.setAttribute('aria-label', 'Dismiss');
    button.addEventListener('click', () => {
      dismissed = window.location.href;
      removeBanner();
    });

    banner.append(message, button);
  }

  const message = banner.querySelector('.anchor-fallback-message');
  if (message) message.textContent = `This page has no section #${id}. Showing the top of the page.`;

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
  if (dismissed !== window.location.href) renderBanner(id);
}

function scheduleCheck() {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  const id = decodeHash();
  if (!id || document.getElementById(id)) {
    if (pendingFrame) {
      window.cancelAnimationFrame(pendingFrame);
      pendingFrame = 0;
    }
    dismissed = '';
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
