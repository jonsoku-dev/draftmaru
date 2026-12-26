// tools/import_page_capture.mjs runs these functions inside the page that it reads. As a file of their own, tools/coverage_check.py can count their lines.

function readState() {
  return JSON.stringify([document.readyState, performance.getEntriesByType('resource').length, document.getElementsByTagName('*').length,
    document.documentElement.scrollHeight, [...document.images].filter(image => image.loading !== 'lazy' && !image.complete).length,
    document.getAnimations().filter(item => item.playState === 'running' && item.effect?.getComputedTiming().iterations !== Infinity).length]);
}

function readPage() {
  const shown = el => el.getClientRects().length > 0 && getComputedStyle(el).visibility === 'visible';
  const count = selector => [...document.querySelectorAll(selector)].filter(shown).length;
  const text = document.body?.innerText?.trim() || '';
  const floating = el => ['fixed', 'sticky'].includes(getComputedStyle(el).position) || el.matches('dialog,[role=dialog],[aria-modal=true]');
  const cookies = /cookie|consent|gdpr|쿠키|クッキー/i;
  const asksForCookies = el => cookies.test(el.innerText || '') && [...el.querySelectorAll('button,a,[role=button]')].some(shown);
  // Many sites take the question from another one, as an embedded page.
  const embedsQuestion = frame => shown(frame) && frame.offsetWidth > 200 && frame.offsetHeight > 60 && cookies.test([frame.title, frame.name, frame.id, frame.src].join(' '));
  return {
    href: location.href, title: document.title, contentType: document.contentType, textLength: text.length, start: text.slice(0, 3000),
    status: performance.getEntriesByType('navigation')[0]?.responseStatus || 0,
    password: count('input[type=password]') > 0, account: count('input[type=email],input[autocomplete*=username],input[name*=user i],input[name*=email i],input[name*=login i],input[name=identifier]') > 0,
    fields: count('input:not([type=hidden],[type=submit],[type=button],[type=image]),select,textarea'), content: count('h1,h2,h3,img,video,canvas'),
    check: Boolean(document.querySelector('#challenge-form,#px-captcha')),
    // The small badge at the edge of a page is no question.
    captcha: [...document.querySelectorAll('iframe[src*="challenges.cloudflare.com"],iframe[src*="captcha"]')].some(frame => !frame.closest('.grecaptcha-badge')),
    cookies: [...document.querySelectorAll('iframe')].some(embedsQuestion) || [...document.querySelectorAll('body *')].some(el => floating(el) && shown(el) && asksForCookies(el)),
  };
}

/** Scroll through the page once, so that it loads and shows everything, and keep what it shows only while it is on the screen. */
async function scrollThrough() {
  const wait = ms => new Promise(done => setTimeout(done, ms));
  let area = null, tall = document.documentElement.scrollHeight;
  // In an app, or behind an open box, another element than the window holds the content.
  if (tall <= innerHeight * 1.5) for (const el of document.querySelectorAll('body,body *')) {
    if (el.scrollHeight > tall && el.clientWidth >= innerWidth / 2 && el.clientHeight >= innerHeight / 2 && getComputedStyle(el).overflowY !== 'visible') { area = el; tall = el.scrollHeight; }
  }
  const go = top => (area || window).scrollTo({ top, behavior: 'instant' }), start = area?.scrollTop || 0;
  const faded = el => { const style = getComputedStyle(el); return Number(style.opacity) < .1 || style.visibility === 'hidden'; };
  const hidden = new Set(), seen = new Map(), all = () => document.querySelectorAll('body *');
  const settle = () => { for (const item of document.getAnimations()) if (item.timeline === document.timeline) try { item.finish(); } catch {} }; // One without an end stays.
  for (const el of all()) if (faded(el)) hidden.add(el);
  for (let y = 0; y < Math.min(tall, 32768); y += innerHeight * .8) {
    go(y);
    await wait(120);
    settle();
    for (const el of all()) {
      if (faded(el)) { hidden.add(el); continue; }
      const { top, bottom } = hidden.has(el) ? el.getBoundingClientRect() : {};
      if (bottom > 0 && top < innerHeight) {
        const { opacity, transform, translate, scale, filter, clipPath } = getComputedStyle(el);
        if (Number(opacity) >= Number(seen.get(el)?.opacity || 0)) seen.set(el, { opacity, transform, translate, scale, filter, 'clip-path': clipPath });
      }
    }
  }
  go(start);
  await wait(200);
  settle();
  // A section can follow the scroll position from its first to its last pixel on the screen. The whole way in is what a reader sees.
  const moved = [];
  for (const item of document.getAnimations()) {
    const { timeline, effect } = item, target = effect?.target;
    if (typeof ViewTimeline !== 'function' || !(timeline instanceof ViewTimeline) || !target || !['block', 'y'].includes(timeline.axis)) continue;
    const { top } = target.getBoundingClientRect(), opacity = () => Number(getComputedStyle(target, effect.pseudoElement).opacity), before = opacity();
    if (top < innerHeight / 2 && before >= .5) continue; // The first screen stays as it is.
    item.pause();
    const looks = [100, 75, 50, 25, 0].map(share => { item.currentTime = CSS.percent(share); return [opacity(), share]; }), best = Math.max(...looks.map(([value]) => value));
    // Without a change of the opacity it is a movement around the place that the element has in the middle of the window.
    item.currentTime = CSS.percent(looks.every(([value]) => value === before) && item.rangeStart === 'normal' ? 50 : looks.find(([value]) => value === best)[1]);
    moved.push(item);
  }
  // As plain styles, because the browser can start such an animation again when it takes a picture of the page.
  const fixed = moved.filter(item => { try { item.commitStyles(); return true; } catch { return false; } }); // Not ::before and ::after.
  for (const item of fixed) item.effect.target.style.setProperty('animation', 'none', 'important');
  // A button that floats over the page comes and goes with the scroll position, and the slides of a carousel take turns.
  const floats = el => { for (let up = el; up; up = up.parentElement) if (['fixed', 'sticky'].includes(getComputedStyle(up).position)) return true; return false; };
  const covered = el => {
    const own = el.getBoundingClientRect();
    return [...el.parentElement.children].some(other => {
      const box = other.getBoundingClientRect();
      return other !== el && !faded(other) && Math.min(own.right, box.right) - Math.max(own.left, box.left) > 1 && Math.min(own.bottom, box.bottom) - Math.max(own.top, box.top) > 1;
    });
  };
  for (const [el, look] of seen) {
    if (!el.isConnected || !faded(el) || el.getBoundingClientRect().top < innerHeight / 2 || floats(el) || covered(el)) continue;
    for (const [name, value] of Object.entries({ ...look, visibility: 'visible', transition: 'none' })) el.style.setProperty(name, value, 'important');
  }
  // The fonts never count as ready while the page waits for a file that does not come.
  await Promise.race([document.fonts.ready, wait(3000)]);
}

/** Let the window scroll a page that an open box has locked. True when the whole page can be seen then. */
function unlock(height) {
  const boxes = [document.documentElement, document.body], old = boxes.map(box => box.style.cssText);
  for (const { style } of boxes) { style.setProperty('position', 'static', 'important'); style.setProperty('overflow', 'visible', 'important'); }
  if (document.documentElement.scrollHeight >= height - 1) return true;
  boxes.forEach((box, index) => { box.style.cssText = old[index]; });
  return false;
}

function picturesReady() {
  const loading = [...document.images].filter(image => !image.complete && image.loading !== 'lazy');
  return Promise.race([Promise.all(loading.map(image => image.decode().catch(() => {}))), new Promise(done => setTimeout(done, 1500))]).then(() => {});
}

/** Show only the element behind this layer, so that nothing over it or under it gets into its picture. Returns where the layer lies now, or null. */
async function isolate(id, box) {
  // A picture behind an element has layers of its own for the text and the children in front of it. Parts of ::before have no element.
  const [, owner, part] = /^(el-\d+)(-control|-(?:background|mask)-\d+)?$/.exec(id) || [], { el, own } = window.draftmaruLayers.get(owner) || {};
  if (!el || el.tagName === 'IMG' && !el.naturalWidth || el.tagName === 'VIDEO' && el.readyState < 2 && !el.poster) return null;
  if (!window.draftmaruShown) {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(`*:not([data-draftmaru-shown],[data-draftmaru-shown] *),[data-draftmaru-shown=behind] *,[data-draftmaru-shown=behind]::before,[data-draftmaru-shown=behind]::after{visibility:hidden!important}
      [data-draftmaru-shown=behind]{-webkit-text-fill-color:transparent!important;text-shadow:none!important}html,body{background:none!important}
      :has([data-draftmaru-shown]),[data-draftmaru-shown=behind]{opacity:1!important;filter:none!important;transition:none!important}`); // The frames around the picture have these.
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
  }
  window.draftmaruShown?.removeAttribute('data-draftmaru-shown');
  window.draftmaruShown?.style.removeProperty('visibility');
  window.draftmaruShown = el;
  el.setAttribute('data-draftmaru-shown', part && part !== '-control' ? 'behind' : '');
  el.style.setProperty('visibility', 'visible', 'important');
  el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  await new Promise(done => setTimeout(done, 200));
  const now = el.getBoundingClientRect();
  if (Math.abs(now.width - own.width) > 1 || Math.abs(now.height - own.height) > 1) return null;
  return { x: now.x + scrollX + box.x - own.x, y: now.y + scrollY + box.y - own.y, embedded: /^(?:IFRAME|OBJECT|EMBED)$/.test(el.tagName) };
}
