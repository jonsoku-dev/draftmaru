/**
 * Read a rendered page into web-design graph geometry. Call in the page's
 * browser evaluation context. This function reads the DOM. It requests no URLs, except the
 * font file of the page itself for a filled icon, which the browser then has in its cache.
 * Some things need a short-lived element in the page, removed at once: a sprite beside its <use>, the box of ::before or
 * ::after, and the color of a page without a background.
 * The whole document is measured unless the caller asks for `extent: 'viewport'`.
 * `onElement` gets the ID, the element and its box, so that the caller can find what an ID of the result belongs to.
 */
function captureWebDesign({screenId, extent = 'document', maxLayers = 5000, onElement} = {}) {
  if (!/^WEB-[a-zA-Z0-9-]+$/.test(screenId) || !['viewport', 'document'].includes(extent)
      || !Number.isInteger(maxLayers) || maxLayers < 1 || maxLayers > 5000) {
    throw Error('Provide a WEB- screen ID, a supported extent and a 1–5000 layer bound.');
  }
  const MAX_FRAME = 32768;
  // One value above these limits of web_design_validation.py would refuse the whole page.
  const MAX_BORDER = 128, MAX_SHADOW = 1000;
  const width = document.documentElement.clientWidth;
  // An app shell keeps the window still and scrolls one large area. That area counts at its full height, and so does a scrolling box
  // around it. `opened` names the area and all boxes around it: how much taller each one gets, how far it is scrolled when it
  // is such a scrolling box, and which of them it holds.
  const opened = new Map(), outOfFlow = s => ['absolute', 'fixed'].includes(s.position);
  let documentHeight = document.documentElement.scrollHeight;
  // Where the layers belong that are read now: how far they move down, and the box that gets taller beside them.
  let place = {moved: 0, beside: null, loose: true};
  if (extent === 'document') for (const el of document.querySelectorAll?.('body,body *') || []) {
    const {bottom} = el.getBoundingClientRect();
    if (bottom + scrollY > documentHeight && pinned(el) && locksPage(el)) documentHeight = Math.ceil(bottom + scrollY);
  }
  if (extent === 'document' && documentHeight <= innerHeight * 1.5) openScrollArea();
  const pagePlace = place;
  function pinned(el) {
    return [el, el === document.body && document.documentElement].some(one => one && getComputedStyle(one).position === 'fixed');
  }
  // An open pop-up often locks the page: a script fixes the box around the content, or makes it as tall as the window and cuts it off.
  // Text below the window tells it from a page of one screen. A closed panel that waits down there is no such text.
  function locksPage(el) {
    const area = el.getBoundingClientRect(), below = one => one.getBoundingClientRect().top >= innerHeight - 1;
    if (!pinned(el) && !['hidden', 'clip'].includes(getComputedStyle(el).overflowY) || area.left > 1 || area.top > innerHeight / 4 || area.right < width - 1 || area.bottom < innerHeight - 1) return false;
    return [...el.querySelectorAll('*')].some(part => {
      if (part.children.length || !part.textContent.trim() || !below(part) || part.checkVisibility?.({checkOpacity: true, checkVisibilityCSS: true}) === false) return false;
      for (let up = part; up && up !== el; up = up.parentElement) if (outOfFlow(getComputedStyle(up)) && below(up)) return false;
      return true;
    });
  }
  // How much of a scrolling box the browser hides, as drawn. 0 unless a large part of the box is on the screen.
  function hiddenHeight(el, locked = false) {
    if (!(el.scrollHeight > el.clientHeight + 1) || !['auto', 'scroll'].includes(getComputedStyle(el).overflowY) && !(locked && locksPage(el))) return 0;
    // The window scrolls such a body itself, so the document already has its height.
    if (el === document.body && getComputedStyle(document.documentElement).overflowY === 'visible' && !pinned(el)) return 0;
    // The text of a field is never read, and a closed menu waits unseen.
    if (['TEXTAREA', 'SELECT'].includes(el.tagName) || el.checkVisibility?.({checkOpacity: true, checkVisibilityCSS: true}) === false) return 0;
    const area = el.getBoundingClientRect();
    let {left, top, right, bottom} = area, position = 'static';
    for (let up = el; up; up = up.assignedSlot || up.parentElement || up.getRootNode?.().host) {
      const s = getComputedStyle(up);
      if (s.clipPath && s.clipPath !== 'none') return 0;
      if (position === 'fixed' || position === 'absolute' && s.position === 'static') continue;
      position = s.position;
      if (s.overflowY === 'visible' || up === document.body) continue;
      const cut = up.getBoundingClientRect();
      left = Math.max(left, cut.left); top = Math.max(top, cut.top); right = Math.min(right, cut.right); bottom = Math.min(bottom, cut.bottom);
    }
    if (Math.min(right, innerWidth) - Math.max(left, 0) < innerWidth / 2 || Math.min(bottom, innerHeight) - Math.max(top, 0) < innerHeight / 2) return 0;
    return (el.scrollHeight - el.clientHeight) * area.height / (el.offsetHeight || area.height);
  }
  function openScrollArea() {
    let area = null, more = 0;
    for (const el of document.querySelectorAll?.('body,body *') || []) {
      const hides = hiddenHeight(el, true);
      if (hides > more) { area = el; more = hides; }
    }
    if (!area) return;
    const scrolled = el => el.scrollTop * el.getBoundingClientRect().height / (el.offsetHeight || 1);
    opened.set(area, {more, scrolled: scrolled(area), holds: null});
    // `holder` is the last box that got taller. A layer that lies over the page makes no box around it taller.
    for (let child = area, holder = area, up = area; (up = up.assignedSlot || up.parentElement || up.getRootNode?.().host);) {
      const s = getComputedStyle(up), own = getComputedStyle(holder).position;
      if (s.display === 'contents') continue;
      const over = own === 'fixed' || own === 'absolute' && s.position === 'static', hides = over ? 0 : hiddenHeight(up);
      if (!over) {
        const inner = holder.getBoundingClientRect();
        more = hides || up.getBoundingClientRect().bottom >= inner.top + inner.height / 2 ? more + hides : 0;
        holder = up;
      }
      opened.set(up, {more: over ? 0 : more, scrolled: hides ? scrolled(up) : null, holds: child});
      child = up;
    }
    for (const [el, {more: taller}] of opened) documentHeight = Math.max(documentHeight, Math.ceil(el.getBoundingClientRect().bottom + scrollY + taller));
    documentHeight = Math.max(documentHeight, Math.ceil(document.documentElement.scrollHeight + (opened.get(document.documentElement)?.more || 0)));
    place = {moved: 0, beside: besideOf(document.body), loose: true};
  }
  function besideOf(el) {
    const {top, bottom} = el.getBoundingClientRect();
    return {top, bottom, more: opened.get(el).more, over: outOfFlow(getComputedStyle(el))};
  }
  // The place of what an element holds. All of it moves with the element: only what lies below the opened box moves down.
  function placeInside(el, s, r, joins) {
    if (!opened.size || s.display === 'contents') return;
    const {beside, loose} = place, own = opened.get(el), below = loose && joins && beside && r.y >= beside.bottom - 1, moved = place.moved + (below ? beside.more : 0);
    if (own) place = {moved: moved + (own.scrolled || 0), beside: own.holds && besideOf(own.holds), loose: true};
    else if (loose) place = {moved, beside: below || !joins ? null : beside, loose: false};
  }
  let height = extent === 'document' ? Math.min(documentHeight, MAX_FRAME) : innerHeight;
  const dx = extent === 'document' ? scrollX : 0;
  const dy = extent === 'document' ? scrollY : 0;
  const elements = [], unboundImages = [], canvases = [], limitations = new Set();
  // What the page holds but does not show now: the hidden part of scrolling boxes, and text that stays invisible.
  const coverageReasons = new Set(), omissions = [], unshown = [];
  if (extent === 'viewport' && documentHeight > innerHeight + 1) coverageReasons.add('viewport extent requested');
  if (extent === 'document' && documentHeight > MAX_FRAME) coverageReasons.add('document exceeds the 32768 px Figma frame height');
  // Paint order relative to the Figma parent: [bucket, z-index, DOM sequence], one group for each stacking context or
  // positioned element without a frame of its own (CSS 2.1 Appendix E, simplified).
  let sequence = 0;
  const FLOW = {base: [], flow: []};
  function stackingContext(style, parentStyle) {
    const zIndex = Number.parseInt(style.zIndex, 10), numeric = Number.isFinite(zIndex);
    const positioned = !!style.position && style.position !== 'static';
    const flexItem = /(?:^|-)(?:flex|grid)$/.test(parentStyle?.display || '');
    if ((positioned || flexItem) && numeric) return zIndex < 0 ? [0, zIndex] : zIndex > 0 ? [3, zIndex] : [2, 0];
    if (['fixed', 'sticky'].includes(style.position) || numeric1(style.opacity) < 1
        || (style.transform && style.transform !== 'none') || (style.filter && style.filter !== 'none')
        || ['translate', 'scale', 'rotate', 'perspective', 'clipPath', 'maskImage', 'backdropFilter'].some(key => style[key] && style[key] !== 'none')
        || /transform|opacity|filter|translate|scale|rotate|perspective/.test(style.willChange || '') || /paint|layout|strict|content/.test(style.contain || '')
        || style.isolation === 'isolate' || (style.mixBlendMode && style.mixBlendMode !== 'normal')) return [2, 0];
    return null;
  }
  function numeric1(value) { const n = Number.parseFloat(value); return Number.isFinite(n) ? n : 1; }
  // `host` is the frame around these layers, when its box makes no stacking context and cuts nothing off.
  function stackKey(style, parentStyle, {base, flow, host}, top = null) {
    const own = top !== null ? [4, top] : stackingContext(style, parentStyle), positioned = !!style.position && style.position !== 'static';
    if (!own && !positioned) {
      if (!['left', 'right'].includes(style.float)) return {key: [...flow, 1, 0], child: {base, flow, host}};
      // A float lies above the backgrounds of the blocks around it.
      const key = [...flow, 1, 1, ++sequence];
      return {key: [...key, 1, 0], child: {base, flow: key, host}};
    }
    const key = [...base, ...(own || [2, 0]), ++sequence];
    return {key: [...key, 1, 0], child: {base: own ? key : base, flow: key, host: own ? null : host}};
  }
  // An open modal dialog or popover lies above every z-index and is not cut by the boxes around it.
  function inTopLayer(el) {
    return [':modal', ':popover-open'].some(state => { try { return el.matches?.(state) === true; } catch (_) { return false; } });
  }
  // How many others an open dialog or popover covers. No API tells the order of opening, but a click where two of them meet goes to the upper one.
  // A modal dialog blocks what is outside it: a dialog that was there before, or a popover, which showModal() closes, so it was opened later.
  // Those that do not meet keep their DOM order.
  let openLayers=null;
  function topRank(el) {
    const inside=root=>[...root.querySelectorAll?.('*')||[]].flatMap(part=>[...(inTopLayer(part)?[part]:[]),...(part.shadowRoot?inside(part.shadowRoot):[])]);
    openLayers??=inside(document);
    const takesClicks=layer=>getComputedStyle(layer).pointerEvents!=='none', a=el.getBoundingClientRect();
    return openLayers.filter(other=>{
      if(other===el||!document.elementsFromPoint)return false;
      const b=other.getBoundingClientRect(), left=Math.max(a.left,b.left,0), right=Math.min(a.right,b.right,innerWidth), top=Math.max(a.top,b.top,0), bottom=Math.min(a.bottom,b.bottom,innerHeight);
      const root=el.getRootNode();
      if(right<=left||bottom<=top||other.getRootNode()!==root||!takesClicks(el)||!takesClicks(other))return false;
      const hits=root.elementsFromPoint((left+right)/2,(top+bottom)/2), [mine,its]=[el,other].map(layer=>hits.indexOf(layer));
      return mine>=0&&its>=0?mine<its:mine>=0?other.matches(':modal'):!el.matches(':modal')&&(its>=0||other.matches(':modal'));
    }).length;
  }
  // A negative z-index goes behind a box without a stacking context, so the layer leaves the frame of that box.
  function hostBehind(style, parentStyle, context) {
    let out = null;
    if (stackingContext(style, parentStyle)?.[0] === 0) for (let host = context.host; host; host = host.context.host) if (host.painted) out = host;
    return out;
  }
  // Overflow cuts off a positioned box only from its containing block inward. `exits` tells where an absolute and a fixed box
  // go that leave all clipping frames up to there. Such a box would lose the opacity of these frames, so then it stays inside.
  function exitsOf(style, parentStyle, exits, cut) {
    const set = key => style[key] && style[key] !== 'none';
    const holds = ['transform', 'translate', 'scale', 'rotate', 'perspective', 'filter', 'backdropFilter', 'clipPath', 'maskImage'].some(set) || style.transformStyle === 'preserve-3d'
      || /transform|translate|scale|rotate|perspective|filter|contain/.test(style.willChange || '') || /paint|layout|strict|content/.test(style.contain || '') || ['auto', 'hidden'].includes(style.contentVisibility);
    const next = {};
    for (const position of ['absolute', 'fixed']) {
      const exit = exits[position] ? {...exits[position], context: stackKey(style, parentStyle, exits[position].context).child} : cut;
      if (exit && !holds && !(position === 'absolute' && style.position && style.position !== 'static')) next[position] = {...exit, faded: exit.faded || numeric1(style.opacity) < 1};
    }
    return next;
  }
  function leave(exits, position, b) {
    const exit = exits[position];
    if (!exit?.faded) return exit;
    if (b.x < exit.box.x - .5 || b.y < exit.box.y - .5 || b.x + b.width > exit.box.x + exit.box.width + .5 || b.y + b.height > exit.box.y + exit.box.height + .5) limitations.add('positioned content cut off at a translucent box');
    return null;
  }
  const lifts = [];
  // An open menu that hangs out of its frame lies above what follows. Its frame moves up, unless that would cover something else.
  // Then, and when something drawn in between covers the layer inside its frame, the layer leaves the frame.
  function liftHosts(layers) {
    const meet = (a, b) => Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x) > .5 && Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y) > .5;
    const paints = layer => layer.kind !== 'frame' || Object.keys(layer.paint || {}).some(key => /^(?:background|border|shadow)/.test(key));
    for (const {item, id, box: raised, stack, hangs} of lifts) {
      const between = layers.filter(layer => layer !== item && layer.path.at(-1) === item.path.at(-1) && paintOrder(layer.stack, item.stack) > 0 && paintOrder(layer.stack, stack) < 0);
      const over = new Set(between.filter(layer => meet(layer.box, raised)).map(layer => layer.id));
      if (!over.size) continue;
      if (hangs && !between.some(layer => meet(layer.box, item.box))) { item.stack = stack; continue; }
      if (!layers.some(layer => paints(layer) && (over.has(layer.id) || layer.path.some(one => over.has(one))) && meet(layer.box, raised))) continue;
      for (const layer of layers) if (layer.path.includes(id) || layer.id === id || layer.id.startsWith(id + '-')) {
        const from = layer.path.indexOf(item.id), to = layer.path.indexOf(id);
        if (from >= 0) layer.path.splice(from, (to < 0 ? layer.path.length : to) - from);
      }
    }
  }
  const paintOrder = (a, b) => { let i = 0; while (a[i] === b[i] && i < a.length) i++; return a[i] - b[i]; };
  const round = v => Math.round(v * 100) / 100;
  const numeric = (value, fallback = 0) => {
    const n = Number.parseFloat(value);
    return Number.isFinite(n) ? n : fallback;
  };
  let rootStyle = null;
  try { rootStyle = getComputedStyle(document.documentElement); } catch (_) { rootStyle = null; }
  let bodyStyle = null;
  const WEB_TOKEN_DIM_RE = /^(-?\d+(?:\.\d+)?)(px|rem)$/;
  const WEB_TOKEN_ROOT_RE = /(?:^|,)\s*(?::root|html)\s*(?:,|$)/;
  function extractWebTokens() {
    const out = {};
    if (!rootStyle) return out;
    const rootFontSize = numeric(rootStyle.fontSize, 16);
    const seen = new Set();
    let count = 0;
    const recordProp = prop => {
      if (!prop || count >= 128 || !/^--[A-Za-z0-9_-]{1,80}$/.test(prop) || seen.has(prop)) return;
      seen.add(prop);
      const raw = String(rootStyle.getPropertyValue(prop) || '').trim();
      if (!raw) return;
      const own = /currentcolor/i.test(raw), hex = oneColor(raw) && (color(plainNumbers(raw)) || !own && canMeasure() && CSS.supports('color',raw) && color(pageColor(raw)));
      if (hex) { out[prop] = { type: 'color', value: hex }; count++; return; }
      if (oneColor(raw) && own) limitations.add('CSS variable with the color of the text');
      const dim = WEB_TOKEN_DIM_RE.exec(raw);
      if (dim) {
        const px = Number.parseFloat(dim[1]) * (dim[2] === 'rem' ? rootFontSize : 1);
        if (Number.isFinite(px) && px >= 0) { out[prop] = { type: 'dimension', value: round(px) }; count++; }
      }
    };
    try {
      const inlineStyle = document.documentElement.style;
      for (let i = 0; inlineStyle && i < inlineStyle.length; i++) recordProp(inlineStyle[i]);
    } catch (_) {}
    try {
      // The computed value already follows @media, @supports and the order of layers. The rules only give the names.
      // Outer rules come first, so that the many variables of a theme layer leave room for those of the page.
      const groups = Array.from(document.styleSheets || [], sheet => [sheet, false]);
      for (const [group, inRoot] of groups) {
        let rules;
        try { rules = group?.cssRules || group?.styleSheet?.cssRules; } catch (_) { continue; }
        for (const rule of rules || []) {
          const root = rule.selectorText ? WEB_TOKEN_ROOT_RE.test(rule.selectorText) : inRoot;
          for (let i = 0; root && rule.style && i < rule.style.length; i++) recordProp(rule.style[i]);
          groups.push([rule, root]);
        }
      }
    } catch (_) {}
    return out;
  }
  // The color that a name means on this page. "Canvas" and light-dark() depend on its color scheme.
  function pageColor(css) {
    const probe=document.createElement?.('draftmaru-probe');
    if(!probe)return null;
    probe.style.setProperty('background-color',css,'important');
    document.documentElement.append(probe);
    try{return getComputedStyle(probe).backgroundColor;}finally{probe.remove();}
  }
  // A variable can hold 50%, .5turn or calc(). The browser writes such a color as computed styles do, with numbers.
  function plainNumbers(css) {
    if(!css.includes('(')||!canMeasure())return css;
    // currentcolor is a different color in each element.
    if(!CSS.supports('color',css)||/currentcolor/i.test(css))return null;
    // The canvas keeps its old color when it does not know one, such as light-dark().
    const [first,second]=['#000000','#ffffff'].map(old=>{ruler.fillStyle=old;ruler.fillStyle=css;return ruler.fillStyle;});
    return first===second?first:null;
  }
  // Any other color space, such as display-p3: let the browser convert it.
  const paintedColors = new Map();
  function paintedColor(css) {
    if(paintedColors.has(css))return paintedColors.get(css);
    let result=null;
    try{
      const canvas=document.createElement('canvas');canvas.width=canvas.height=1;
      const pen=canvas.getContext('2d');
      if(CSS.supports('color',css)){
        pen.fillStyle=css;pen.fillRect(0,0,1,1);
        result=[...pen.getImageData(0,0,1,1).data].map(value=>value/255);
      }
    }catch(_){}
    paintedColors.set(css,result);
    return result;
  }
  function color(css, includeTransparent = false) {
    if (!css || /^(?:none|currentcolor)$/i.test(css)) return null;
    if (css === 'transparent') return includeTransparent ? '#00000000' : null;
    // A missing channel counts as 0.
    const numbers = css.replace(/\bnone\b/g, '0').match(/-?[\d.]+(?:e[+-]?\d+)?/gi)?.map(Number);
    // Computed styles have numbers, but a CSS variable keeps what the author wrote, such as #fff or white.
    const hexDigits = /^#([\da-f]{3,4}|[\da-f]{6}|[\da-f]{8})$/i.exec(css)?.[1];
    if (!hexDigits && !/^(?:color-mix\(|[a-z]+$)/i.test(css) && (!numbers || numbers.length < 3)) return null;
    let [r,g,b,alpha = 1] = numbers || [];
    if (hexDigits) {
      [r,g,b,alpha = 1] = (hexDigits.length < 5 ? hexDigits.replace(/./g, '$&$&') : hexDigits).match(/../g).map(part => Number.parseInt(part, 16) / 255);
    } else if (/^rgba?\(/.test(css)) {
      [r,g,b] = [r/255,g/255,b/255];
    } else if (/^color\(srgb /.test(css)) {
      // Already expressed in [0,1].
    } else if (/^(?:lab|lch|oklab|oklch)\(/.test(css)) {
      if (css.includes('lch')) {
        const radians = b * Math.PI / 180;
        [g,b] = [g * Math.cos(radians), g * Math.sin(radians)];
      }
      if (css.startsWith('ok')) {
        const l = (r + .3963377774*g + .2158037573*b)**3;
        const m = (r - .1055613458*g - .0638541728*b)**3;
        const s = (r - .0894841775*g - 1.291485548*b)**3;
        [r,g,b] = [4.0767416621*l-3.3077115913*m+.2309699292*s,
          -1.2684380046*l+2.6097574011*m-.3413193965*s,-.0041960863*l-.7034186147*m+1.707614701*s];
      } else {
        const f = (r + 16)/116;
        const inv = k => k > 6/29 ? k**3 : 3*(6/29)**2*(k-4/29);
        const x = .96422*inv(f+g/500), y = inv(f), z = .82521*inv(f-b/200);
        [r,g,b] = [3.1338561*x-1.6168667*y-.4906146*z,-.9787684*x+1.9161415*y+.033454*z,
          .0719453*x-.2289914*y+1.4052427*z];
      }
      [r,g,b] = [r,g,b].map(v=>v<=.0031308 ? 12.92*v : 1.055*v**(1/2.4)-.055);
    } else {
      const painted=paintedColor(css);
      if(!painted){limitations.add('unsupported CSS color space'); return null;}
      [r,g,b,alpha]=painted;
    }
    if (alpha <= 0) return includeTransparent ? '#00000000' : null;
    const hex = v => Math.round(Math.max(0,Math.min(1,v))*255).toString(16).padStart(2,'0');
    return '#'+[r,g,b].map(hex).join('')+(alpha<1 ? hex(alpha) : '');
  }
  function box(r, joins = !place.beside?.over) {
    const {moved, beside, loose} = place;
    let y=r.y+moved, tall=r.height;
    if(beside&&joins){
      if(loose&&r.y>=beside.bottom-1)y+=beside.more;
      // A side bar or a backdrop as tall as the opened box grows with it.
      else if(r.y<=beside.top+1&&r.y+tall>=beside.bottom-1)tall+=beside.more;
    }
    return {x:round(r.x+dx), y:round(y+dy), width:round(r.width), height:round(tall)};
  }
  function intersects(b) {
    return b.width>0 && b.height>0 && b.x<width && b.y<height && b.x+b.width>0 && b.y+b.height>0;
  }
  let currentStack = [1, 0];
  const markers = [], outlines = [];
  function push(layer, list = elements) {
    list.push({...layer,path:[...layer.path],stack:[...currentStack,++sequence]});
  }
  function mediaCandidate(candidate) {
    unboundImages.push({...candidate,stack:[...currentStack,++sequence]});
  }
  function mediaLoaded(url) {
    try { return typeof performance!=='undefined' && performance.getEntriesByName(url).length>0; }
    catch (_) { return false; }
  }
  function firstTextGradient(value) {
    const starts=['linear-gradient(','radial-gradient(','conic-gradient('].map(token=>value.indexOf(token)).filter(index=>index>=0);
    if(!starts.length)return null;
    const start=Math.min(...starts);let depth=0;
    for(let i=start;i<value.length;i++){
      if(value[i]==='(')depth++;else if(value[i]===')'){depth--;if(depth===0)return value.slice(start,i+1);}
    }
    return null;
  }
  function splitCssList(value) {
    const parts=[];let start=0,depth=0;
    for(let i=0;i<value.length;i++){
      if(value[i]==='(')depth++;else if(value[i]===')')depth--;
      else if(value[i]===','&&depth===0){parts.push(value.slice(start,i).trim());start=i+1;}
    }
    parts.push(value.slice(start).trim());return parts;
  }
  // One name, hex value or function. The brackets inside the function go first, however deep they are.
  function oneColor(value) {
    for(let last;last!==value;){last=value;value=value.replace(/(\([^()]*)\([^()]*\)/g,'$1');}
    return /^(?:[a-z-]+\([^()]*\)|[#\w]+)$/i.test(value);
  }
  // The colors of a gradient, each with a place from 0 to 1. `length` is what 100% stands for, or 0 when it is unknown.
  function colorStops(parts, length, space=null) {
    const stops=[];
    for(const part of parts){
      const row=/^(.*?)(?:\s+(?:(-?[\d.]+)(%|px)|calc\((-?[\d.]+)% ([-+]) ([\d.]+)px\)))?$/.exec(part);
      if(!row||(row[3]==='px'||row[4])&&!length)return null;
      const parsed=oneColor(row[1].trim())&&color(row[1].trim(),true);if(!parsed)return null;
      const position=row[4]?Number(row[4])/100+Number(row[5]+row[6])/length:row[2]===undefined?null:Number(row[2])/(row[3]==='px'?length:100);
      // A stop before the one on its left counts as in the same place.
      stops.push({position:position===null?null:Math.max(position,...stops.map(stop=>stop.position??-Infinity)),color:parsed});
    }
    if(stops.length<2||stops.length>16)return null;
    if(stops[0].position===null)stops[0].position=0;
    if(stops.at(-1).position===null)stops.at(-1).position=Math.max(1,...stops.map(stop=>stop.position??0));
    for(let i=1;i<stops.length-1;){
      if(stops[i].position!==null){i++;continue;}
      let end=i+1;while(end<stops.length&&stops[end].position===null)end++;
      const from=i-1,step=(stops[end].position-stops[from].position)/(end-from);
      for(let j=i;j<end;j++)stops[j].position=stops[from].position+step*(j-from);i=end;
    }
    // Figma mixes in sRGB. Any other mix needs steps in between: Tailwind CSS names oklab, and CSS takes it by itself for colors such as oklch().
    space||=parts.every(part=>/^(?:rgba?\(|#|transparent)/.test(part))?'srgb':'oklab';
    const shares=!length||space==='srgb'||stops.length>8?[]:stops.length>4?[.5]:[.25,.5,.75];
    if(shares.length)for(let i=stops.length-1;i>0;i--){
      const from=stops[i-1], to=stops[i], steps=shares.map(share=>({position:from.position+(to.position-from.position)*share,color:color('color-mix(in '+space+', '+from.color+', '+to.color+' '+share*100+'%)',true)}));
      if(to.position>from.position&&steps.every(step=>step.color))stops.splice(i,0,...steps);
    }
    return stops;
  }
  // Figma stops lie from 0 to 1.
  function insideStops(stops) {
    const clear=fadeStops(stops), cut=stops.some(stop=>stop.position<0||stop.position>1)
      ?[{position:0,color:gradientColor(clear.slice(Math.max(0,clear.findLastIndex(stop=>stop.position<=0))),0)},...stops.filter(stop=>stop.position>0&&stop.position<1),{position:1,color:gradientColor(clear,1)}]:stops;
    return cut.length>16?null:cut.map(stop=>({position:stop.position,color:stop.color}));
  }
  // Without bounds only corners and pixels are unknown; they need the size of the box.
  function linearGradient(value, bounds=null) {
    const list=/^linear-gradient\((.*)\)$/.exec(value);if(!list)return null;
    const parts=splitCssList(list[1]), head=/^(?:(-?[\d.]+)deg|to ((?:left|right|top|bottom)(?: (?:left|right|top|bottom))?))?(?: ?in (oklab|lab|srgb|srgb-linear))?$/.exec(parts[0]);
    if(head)parts.shift();
    if(!bounds&&head?.[2]?.includes(' '))return null;
    let turn=head?.[1]===undefined?180:Number(head[1]);
    if(head?.[2]){
      const {width:w,height:h}=bounds||{width:1,height:1}, x=/left/.test(head[2])?-1:/right/.test(head[2])?1:0, y=/top/.test(head[2])?1:/bottom/.test(head[2])?-1:0;
      // Toward a corner, the middle color runs through the other two corners.
      turn=Math.atan2(x*(y?h:1),y*(x?w:1))*180/Math.PI;
    }
    const radians=turn*Math.PI/180, length=bounds?Math.abs(bounds.width*Math.sin(radians))+Math.abs(bounds.height*Math.cos(radians)):0;
    const all=colorStops(parts,length,head?.[3]), stops=all&&insideStops(all);
    return stops&&{angle:(turn%360+360)%360,stops};
  }
  // Figma stops lie inside the box. One outside it gives way to the color that the box shows at its edge.
  function gradientColor(stops, position) {
    const next=stops.findIndex(stop=>stop.position>=position);
    if(next<=0)return stops.at(next).color;
    const from=stops[next-1], to=stops[next], share=(position-from.position)/(to.position-from.position);
    const channels=hex=>hex.slice(1).padEnd(8,'f').match(/../g).map(part=>Number.parseInt(part,16)), end=channels(to.color);
    return '#'+channels(from.color).map((value,i)=>Math.round(value+(end[i]-value)*share).toString(16).padStart(2,'0')).join('').replace(/^(.{6})ff$/,'$1');
  }
  const turned=s=>{
    const [a,b,c,d]=/^matrix\(([^)]*)\)$/.exec(s.transform||'')?.[1].split(',').map(Number)||[1,0,0,1];
    return Math.abs(b)>1e-6||Math.abs(c)>1e-6||a<0||d<0||!['none','',undefined].includes(s.rotate);
  };
  // The value that the last layer of a background has for one property.
  const lastLayer=(style,key)=>{const list=splitCssList(String(style[key]||''));return list[(splitCssList(String(style.backgroundImage)).length-1)%list.length];};
  // False for a gradient that repeats as a pattern or fills only a part of its box.
  const coversBox=style=>/^(?:auto(?: auto)?|cover|contain|100%(?: 100%| auto)?)?$/.test(lastLayer(style,'backgroundSize'))
    &&!/(?:^|\s)-?(?!0px)[\d.]+px/.test(lastLayer(style,'backgroundPosition'))&&!['backgroundOrigin','backgroundClip'].some(key=>lastLayer(style,key)==='content-box');
  // The last background layer, when it is one gradient over the whole box. Then it is a fill of the box itself.
  function ownGradient(style, bounds) {
    const value=splitCssList(String(style.backgroundImage)).at(-1), edge=side=>borderOf(style,side);
    if(!bounds||!value.includes('gradient(')||[style.backgroundClip,style.webkitBackgroundClip].includes('text')||!coversBox(style)
      ||lastLayer(style,'backgroundClip')==='padding-box'&&['Top','Right','Bottom','Left'].some(side=>edge(side)>0))return null;
    return boxGradient(style,value,{width:Math.max(1,bounds.width-edge('Left')-edge('Right')),height:Math.max(1,bounds.height-edge('Top')-edge('Bottom'))});
  }
  function boxGradient(style, value, area) {
    // A box that is turned arrives upright, so the direction of its colors would be wrong.
    const linear=!turned(style)&&linearGradient(value,area), radial=!linear&&radialGradient(value,area);
    return linear?{linearGradient:{angle:Math.round(linear.angle*100)/100,stops:fadeStops(linear.stops)}}
      :radial?{radialGradient:{...radial,stops:fadeStops(radial.stops)}}:null;
  }
  // A line takes one color, so a gradient around a box gives it the middle of its colors.
  function meanColor(value) {
    const area={width:100,height:100}, stops=(linearGradient(value,area)||radialGradient(value,area))?.stops;
    if(!stops)return null;
    const rows=stops.map(({color:hex})=>[1,3,5,7].map(at=>parseInt(hex.slice(at,at+2)||'ff',16))), alpha=rows.reduce((sum,row)=>sum+row[3],0);
    const hex=value=>Math.round(value).toString(16).padStart(2,'0');
    return alpha?'#'+[0,1,2].map(i=>hex(rows.reduce((sum,row)=>sum+row[i]*row[3],0)/alpha)).join('')+(alpha<255*rows.length?hex(alpha/rows.length):''):null;
  }
  // CSS fades to "transparent" without the black that is in it; Figma mixes the colors as written.
  function fadeStops(stops) {
    const clear=hex=>/^#.{6}00$/.test(hex);
    return stops.map(({position,color:hex},index)=>({position:Math.round(position*1e4)/1e4,
      color:clear(hex)?([...stops.slice(0,index).reverse(),...stops.slice(index+1)].find(stop=>!clear(stop.color))?.color||hex).slice(0,7)+'00':hex}));
  }
  // Whether a letter in the same line of text comes right before this place, as in `<b>Hel</b>lo`.
  function midWord(node, at) {
    if(at)return /\p{L}$/u.test(node.textContent.slice(0,at));
    const inline=up=>['inline','contents'].includes(getComputedStyle(up).display);
    let block=node.parentElement;
    while(block&&inline(block)&&block.parentElement)block=block.parentElement;
    if(!block)return false;
    const before=document.createTreeWalker(block,5);before.currentNode=node;
    for(let part=before.previousNode();part&&part!==block;part=before.previousNode()){
      if(part.nodeType===3){
        if(!part.textContent)continue;
        for(let up=part.parentElement;up&&up!==block;up=up.parentElement)if(!inline(up))return false;
        return /\p{L}$/u.test(part.textContent);
      }
      if(part.tagName==='BR'||!inline(part))return false;
    }
    return false;
  }
  function textTransform(style, characters) {
    if (style.textTransform === 'uppercase') return characters.toUpperCase();
    if (style.textTransform === 'lowercase') return characters.toLowerCase();
    if (style.textTransform === 'capitalize') return [...new Intl.Segmenter('en', {granularity: 'word'}).segment(characters)].map(({segment}) => segment.replace(/^_*\p{L}/u, start => start.toUpperCase())).join('');
    return characters;
  }
  // CSS draws a line under or through all words inside the element that sets it, but not inside boxes of their own.
  function textLine(el) {
    const lines=new Set();
    for(let up=el;up;up=up.parentElement){
      const s=getComputedStyle(up);
      if(s.textDecorationLine&&(!s.textDecorationColor||color(s.textDecorationColor)))for(const line of s.textDecorationLine.split(' '))lines.add(line);
      if(['absolute','fixed'].includes(s.position)||['left','right'].includes(s.float)||/^inline-/.test(s.display))break;
    }
    return ['underline','line-through'].find(line=>lines.has(line));
  }
  const textShadow=style=>color(/^[a-z-]+\([^)]*\)/.exec(style.textShadow||'')?.[0]);
  // The color of the letters, or null when nobody sees them. Without a fill, an outline or a shadow can still show the words.
  function ink(style, el) {
    const fill=style.webkitTextFillColor||style.color, seen=color(fill);
    if(seen||color(fill,true)!=='#00000000')return seen||'#000000';
    // The background of any element around the words can shine through them.
    for(let s=style;s;s=el&&getComputedStyle(el),el=el?.parentElement||el?.getRootNode?.().host)if([s.backgroundClip,s.webkitBackgroundClip].includes('text'))return '#000000';
    return numeric(style.webkitTextStrokeWidth)>0&&color(style.webkitTextStrokeColor)||textShadow(style);
  }
  // The element whose background shines through these letters: their own, or one around them.
  function letterGround(style, el) {
    if(color(style.webkitTextFillColor||style.color)?.length===7)return null;
    const clips=s=>[s.backgroundClip,s.webkitBackgroundClip].includes('text');
    if(clips(style))return {s:style,owner:el};
    for(let up=el?.parentElement;up;up=up.parentElement){const s=getComputedStyle(up);if(clips(s))return {s:drawnStyle(s,scaleOf(up).scale),owner:up};}
    return null;
  }
  // The gradient runs over the whole box of that element, and the words show only the part behind them.
  function gradientBehind(css, {s,owner}, words) {
    if(!owner?.getClientRects||!words)return linearGradient(css);
    let ground=box(owner.getBoundingClientRect()), before=0;
    // An inline element that wraps has its lines one after the other in one long box.
    const lines=[...owner.getClientRects()].map(line=>box(line)), middle=words.y+words.height/2;
    if(lines.length>1)for(const line of lines){
      if(middle>=line.y&&middle<=line.y+line.height){ground={...line,x:line.x-before,width:lines.reduce((sum,{width:part})=>sum+part,0)};break;}
      before+=line.width;
    }
    const sides=['Left','Top','Right','Bottom'], origin=splitCssList(s.backgroundOrigin||'')[0], [across='auto',down='auto']=/cover|contain/.test(s.backgroundSize)?[]:splitCssList(s.backgroundSize||'')[0].split(/\s+(?![^()]*\))/).filter(Boolean);
    if(origin!=='border-box')ground=within(ground,...sides.map(side=>borderOf(s,side)+(origin==='content-box'?numeric(s['padding'+side]):0)));
    const tile=placeCssImage({size:[across,down].map(size=>size==='auto'?'100%':size).join(' '),position:splitCssList(s.backgroundPosition||'')[0],repeat:'no-repeat'},'',ground)?.box||ground;
    const whole=linearGradient(css,tile);if(!whole)return null;
    const turn=whole.angle*Math.PI/180, x=Math.sin(turn), y=-Math.cos(turn), reach=area=>Math.abs(area.width*x)+Math.abs(area.height*y), from=reach(tile), to=reach(words);
    const shift=(words.x+words.width/2-tile.x-tile.width/2)*x+(words.y+words.height/2-tile.y-tile.height/2)*y;
    const stops=to>0?insideStops(whole.stops.map(stop=>({...stop,position:Math.round((.5+((stop.position-.5)*from-shift)/to)*1e4)/1e4}))):null;
    return stops&&{angle:Math.round(whole.angle*100)/100,stops:fadeStops(stops)};
  }
  const vertical=style=>/^(?:vertical|sideways)-/.test(style.writingMode||'');
  function typography(style, characters, el, holder=el, words=null, goesOn=false) {
    if(vertical(style))limitations.add('vertical text drawn horizontally');
    characters = goesOn?textTransform(style, 'x'+characters).slice(1):textTransform(style, characters);
    // A solid fill hides the gradient behind the letters.
    const clipped=letterGround(style,el), cssGradient=clipped?firstTextGradient(clipped.s.backgroundImage||''):null;
    const gradient=cssGradient?.startsWith('linear-gradient(')?gradientBehind(cssGradient,clipped,words):null;
    // The block around an inline element places its text. With "plaintext" the first letter decides the direction.
    let block=holder, up;
    while(block&&['inline','contents','ruby'].includes(getComputedStyle(block).display)&&(up=block.assignedSlot||block.parentElement||block.getRootNode?.().host))block=up;
    const around=block?getComputedStyle(block):style;
    const rtl=block&&around.unicodeBidi==='plaintext'?/^\P{L}*(?=\p{L})[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]/u.test(block.textContent):around.direction==='rtl';
    const text={characters, fontFamily:drawnFamily(style.fontFamily),
      fontWeight:numeric(style.fontWeight,400),fontSize:Math.max(1,numeric(style.fontSize,16)),
      lineHeight:numeric(style.lineHeight,numeric(style.fontSize,16)*1.2),
      textAlignHorizontal:({center:'center',right:'right',left:'left',end:rtl?'left':'right'})[around.textAlign?.replace('-webkit-','')]||(rtl?'right':'left'),
      color:gradient?undefined:ink(style)||'#000000'};
    const measuredSpacing=/^(-?(?:\d+\.?\d*|\.\d+))px$/.exec(typeof style.letterSpacing==='string'?style.letterSpacing.trim():'');
    if(measuredSpacing){const value=Number(measuredSpacing[1]);if(Number.isFinite(value))text.letterSpacing=value;}
    if(/^(?:italic|oblique)/.test(style.fontStyle||''))text.italic=true;
    const line=el&&textLine(el);
    if(line)text.textDecoration=line;
    if(gradient)text.linearGradient=gradient;
    else if(clipped){
      // A direction, shape or place can stand before the first color that shows.
      const stop=cssGradient&&splitCssList(cssGradient.slice(cssGradient.indexOf('(')+1,-1)).map(part=>/^(?:[a-z-]+\([^()]*\)|#\w+)/i.exec(part)?.[0]).map(css=>color(css)).find(Boolean);
      const representative=stop||color(style.color)||color(style.backgroundColor);
      if(representative){text.color=representative;text.paintApproximation='first-gradient-stop';}
      limitations.add('text gradient approximated as a solid color');
    }
    return text;
  }
  // A length such as 50%, 8px or calc(100% - 8px) along a side of that size.
  const along=(value,room)=>[...String(value||'0%').matchAll(/([-+]?)\s*(-?[\d.]+)(%|px)/g)]
    .reduce((sum,[,sign,amount,type])=>sum+(sign==='-'?-1:1)*Number(amount)*(type==='%'?room/100:1),0);
  // Center and radii as shares of the box. Without radii, the ellipse goes through the farthest corner, as in CSS.
  function radialGradient(value, bounds=null) {
    const list=/^radial-gradient\((.*)\)$/.exec(value);if(!list)return null;
    const parts=splitCssList(list[1]), {width:w,height:h}=bounds||{width:1,height:1};
    const head=/^(circle|ellipse)?\s*((?:closest|farthest)-(?:side|corner)|[\d.]+(?:%|px)(?: [\d.]+(?:%|px))?)?\s*(circle|ellipse)?\s*(?:at (.+?))?\s*(?:in ([a-z-]+))?$/.exec(parts[0]);
    if(head)parts.shift();
    if(!(w>0&&h>0)||!bounds&&/px/.test(head?.[0]||''))return null;
    const [left='50%',top='50%']=(head?.[4]||'').match(/(?:[^\s()]|\([^)]*\))+/g)||[], cx=along(left,w), cy=along(top,h), size=head?.[2]||'farthest-corner';
    const [near,far]=[Math.min,Math.max].map(pick=>[pick(Math.abs(cx),Math.abs(w-cx)),pick(Math.abs(cy),Math.abs(h-cy))]), side=/^closest/.test(size)?near:far;
    const circle=(head?.[1]||head?.[3])==='circle'||/^[\d.]+(?:%|px)$/.test(size);
    let [rx,ry]=/^\d|^\./.test(size)?(([a,b=a])=>[along(a,w),along(b,h)])(size.split(' '))
      :/corner/.test(size)?circle?[Math.hypot(...side),Math.hypot(...side)]:side.map(length=>length*Math.SQRT2)
      :circle?Array(2).fill(/^closest/.test(size)?Math.min(...side):Math.max(...side)):side;
    rx=Math.max(rx,.01);ry=Math.max(ry,.01);
    let stops=colorStops(parts,bounds?rx:0,head?.[5]);
    if(!stops)return null;
    // Figma ends at the last color, so a color outside the ellipse makes the ellipse larger.
    const reach=Math.max(1,stops.at(-1).position);
    stops=insideStops(stops.map(stop=>({...stop,position:stop.position/reach})));
    const part=number=>Math.round(number*1e4)/1e4, centerX=part(cx/w), centerY=part(cy/h), radii={radiusX:part(rx*reach/w),radiusY:part(ry*reach/h)};
    const usual=[centerX,centerY].every(at=>at>=0&&at<=1)&&Math.abs(radii.radiusX-Math.SQRT2*Math.max(centerX,1-centerX))<.001&&Math.abs(radii.radiusY-Math.SQRT2*Math.max(centerY,1-centerY))<.001;
    return stops&&[centerX,centerY,radii.radiusX,radii.radiusY].every(at=>Math.abs(at)<=100)?{centerX,centerY,...(usual?{}:radii),stops}:null;
  }
  // The import has fading masks that run down or to the right.
  function maskGradient(value,bounds) {
    const linear=linearGradient(value,bounds), radial=!linear&&radialGradient(value,bounds);
    if(radial)return {kind:'radial',...radial};
    const angle=linear&&Math.round(linear.angle*100)/100%360, back=angle===0||angle===270;
    if(!linear||angle%90)return null;
    return {kind:'linear',angle:back?(angle+180)%360:angle,stops:back?linear.stops.map(stop=>({...stop,position:1-stop.position})).reverse():linear.stops};
  }
  function cssFunctions(value) {
    const result=[];let i=0;
    while(i<value.length){
      while(/\s/.test(value[i]||''))i++;
      const head=/^([a-z-]+)\(/i.exec(value.slice(i));if(!head)return null;
      const name=head[1],start=i+head[0].length;let depth=1,end=start;
      for(;end<value.length&&depth;end++){if(value[end]==='(')depth++;else if(value[end]===')')depth--;}
      if(depth)return null;
      result.push([name,value.slice(start,end-1).trim()]);i=end;
    }
    return result;
  }
  function colorFilterChain(tokens) {
    if(!tokens?.length||tokens.length>16)return null;
    const operations=[];
    for(const [name,arg] of tokens||[]){
      const match=/^((?:\d+(?:\.\d*)?|\.\d+))(%)?(deg)?$/.exec(arg);
      if(!match)return null;
      const value=Number(match[1])/(match[2]?100:1),unit=match[3]?'deg':match[2]?'%':'';
      if(!Number.isFinite(value)||Math.abs(value)>1_000_000)return null;
      const allowed={brightness:unit!=='deg'&&value>=0,contrast:unit!=='deg'&&value>=0,saturate:unit!=='deg'&&value>=0,
        grayscale:unit!=='deg'&&value>=0&&value<=1,sepia:unit!=='deg'&&value>=0&&value<=1,
        invert:unit!=='deg'&&value>=0&&value<=1,opacity:unit!=='deg'&&value>=0&&value<=1,
        'hue-rotate':unit==='deg'||(unit===''&&value===0)};
      if(!allowed[name])return null;
      operations.push({name,value});
    }
    return operations.length?operations:null;
  }
  function filterColor(value, operations) {
    const hex=value?.slice(1)||'';if(!/^[\da-f]{6}(?:[\da-f]{2})?$/i.test(hex))return value;
    let c=[0,2,4].map(i=>Number.parseInt(hex.slice(i,i+2),16)/255),a=hex.length===8?Number.parseInt(hex.slice(6,8),16)/255:1;
    const clamp=n=>Math.max(0,Math.min(1,n));
    for(const {name,value:v} of operations){
      if(name==='brightness')c=c.map(x=>x*v);
      else if(name==='contrast')c=c.map(x=>(x-.5)*v+.5);
      else if(name==='saturate'||name==='grayscale'){
        const s=name==='grayscale'?1-v:v,[r,g,b]=c,l=.2126*r+.7152*g+.0722*b;
        c=[l+(r-l)*s,l+(g-l)*s,l+(b-l)*s];
      }else if(name==='sepia'){
        const t=v,[r,g,b]=c;c=[r*(1-.607*t)+g*.769*t+b*.189*t,
          r*.349*t+g*(1-.314*t)+b*.168*t,r*.272*t+g*.534*t+b*(1-.869*t)];
      }else if(name==='invert')c=c.map(x=>x*(1-2*v)+v);
      else if(name==='opacity')a*=v;
      else if(name==='hue-rotate'){
        const t=v*Math.PI/180,cos=Math.cos(t),sin=Math.sin(t),[r,g,b]=c;
        c=[r*(.213+cos*.787-sin*.213)+g*(.715-cos*.715-sin*.715)+b*(.072-cos*.072+sin*.928),
          r*(.213-cos*.213+sin*.143)+g*(.715+cos*.285+sin*.140)+b*(.072-cos*.072-sin*.283),
          r*(.213-cos*.213-sin*.787)+g*(.715-cos*.715+sin*.715)+b*(.072+cos*.928+sin*.072)];
      }
      c=c.map(clamp);a=clamp(a);
    }
    const out=c.map(n=>Math.round(n*255).toString(16).padStart(2,'0')).join('');
    return '#'+out+(a<1?Math.round(a*255).toString(16).padStart(2,'0'):'');
  }
  // Figma has one radius for each corner. The two radii of each corner that is wider than high, or the other way round.
  const ovals=new WeakMap();
  function ovalCorners(style, bounds) {
    const radii=['TopLeft','TopRight','BottomRight','BottomLeft'].map(corner=>{
      const [across,down=across]=String(style['border'+corner+'Radius']||'0').split(' '), length=(css,room)=>numeric(css)*(css.endsWith('%')?room/100:1);
      return [length(across,bounds.width),length(down,bounds.height)];
    });
    const [a,b,c,d]=radii, fit=Math.min(1,...[[a[0]+b[0],bounds.width],[b[1]+c[1],bounds.height],[c[0]+d[0],bounds.width],[d[1]+a[1],bounds.height]].filter(([sum])=>sum>0).map(([sum,room])=>room/sum));
    const drawn=radii.map(corner=>corner.map(length=>length*fit));
    return drawn.some(([across,down])=>Math.abs(across-down)>1)?drawn:null;
  }
  const fullOval=(p, b)=>ovals.get(p)?.every(([across,down])=>Math.abs(across-b.width/2)<.5&&Math.abs(down-b.height/2)<.5);
  // Content inside a full ellipse is cut by a mask with that shape: a radial gradient that ends sharply at the edge.
  function ovalMask(p, b) {
    if(!ovals.has(p))return;
    if(!fullOval(p,b)||p.alphaMask||p.alphaMasks){limitations.add('elliptical corner drawn round');return;}
    delete p.borderRadius;delete p.cornerRadii;
    const edge=Math.SQRT1_2;
    p.alphaMasks=[{kind:'radial',centerX:.5,centerY:.5,stops:[{position:0,color:'#000000'},{position:edge-.002,color:'#000000'},{position:edge+.002,color:'#00000000'},{position:1,color:'#00000000'}]}];
    p.alphaMaskComposite='intersect';
  }
  // What cuts a background picture to the corners of its box.
  function pictureCorners(p, b) {
    const round=rounding(p);
    if(!round||!ovals.has(p))return round;
    ovals.set(round,ovals.get(p));ovalMask(round,b);
    return round;
  }
  // The colors and lines of a box with elliptical corners become a vector behind its content.
  function pushOval(id, path, b, p) {
    const radii=ovals.get(p);
    if(!radii||!['background','linearGradient','radialGradient','borderColor'].some(key=>p[key]))return;
    const line=side=>p.borderWidth||p.borderSides?.[side]||0, [t,r,m,l]=['top','right','bottom','left'].map(line);
    const outline=(x,y,w,h,corners)=>{
      const [a,b,c,d]=corners.map(([across,down])=>[Math.max(0,across),Math.max(0,down)]), arc=([across,down],toX,toY)=>across&&down?`A${unit(across)} ${unit(down)} 0 0 1 ${unit(toX)} ${unit(toY)}`:`L${unit(toX)} ${unit(toY)}`;
      return `M${unit(x+a[0])} ${unit(y)}H${unit(x+w-b[0])}${arc(b,x+w,y+b[1])}V${unit(y+h-c[1])}${arc(c,x+w-c[0],y+h)}H${unit(x+d[0])}${arc(d,x,y+h-d[1])}V${unit(y+a[1])}${arc(a,x+a[0],y)}Z`;
    };
    const box=outline(0,0,b.width,b.height,radii), look=(name,hex)=>{const [solid,alpha]=opaque(hex);return name+'="'+solid+'"'+(alpha<1?' '+name.replace('color','opacity').replace('fill','fill-opacity')+'="'+unit(alpha)+'"':'');};
    const {linearGradient:linear,radialGradient:radial}=p, stops=(linear||radial)?.stops.map(stop=>'<stop offset="'+unit(stop.position)+'" '+look('stop-color',stop.color)+'/>').join('');
    let defs='', body=p.background?`<path d="${box}" ${look('fill',p.background)}/>`:'';
    if(linear){
      const angle=linear.angle*Math.PI/180, x=Math.sin(angle), y=-Math.cos(angle), half=(Math.abs(b.width*x)+Math.abs(b.height*y))/2;
      defs=`<defs><linearGradient id="g" gradientUnits="userSpaceOnUse" x1="${unit(b.width/2-x*half)}" y1="${unit(b.height/2-y*half)}" x2="${unit(b.width/2+x*half)}" y2="${unit(b.height/2+y*half)}">${stops}</linearGradient></defs>`;
    }else if(radial){
      const {centerX:x,centerY:y,radiusX=Math.SQRT2*Math.max(x,1-x),radiusY=Math.SQRT2*Math.max(y,1-y)}=radial;
      defs=`<defs><radialGradient id="g" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1" gradientTransform="matrix(${[radiusX*b.width,0,0,radiusY*b.height,x*b.width,y*b.height].map(unit).join(' ')})">${stops}</radialGradient></defs>`;
    }
    if(defs)body+=`<path d="${box}" fill="url(#g)"/>`;
    if(p.borderColor&&t+r+m+l>0){
      const inner=[[l,t],[r,t],[r,m],[l,m]].map(([across,down],i)=>[radii[i][0]-across,radii[i][1]-down]);
      body+=`<path fill-rule="evenodd" d="${box}${outline(l,t,Math.max(0,b.width-l-r),Math.max(0,b.height-t-m),inner)}" ${look('fill',p.borderColor)}/>`;
    }
    push({id:id+'-shape',path,kind:'vector',box:b,paint:JSON.parse(JSON.stringify({opacity:p.opacity,effects:p.effects,blendMode:p.blendMode})),
      svg:`<svg viewBox="0 0 ${b.width} ${b.height}" width="${b.width}" height="${b.height}" xmlns="http://www.w3.org/2000/svg">${defs}${body}</svg>`});
    for(const key of ['background','linearGradient','radialGradient','borderColor','borderWidth','borderSides','borderSideColors','effects'])delete p[key];
  }
  // One radius for all corners, or four from the top left clockwise. Radii that do not fit shrink together, as in CSS.
  function corners(style, bounds) {
    const size=corner=>{const css=style['border'+corner+'Radius'];return css===undefined?null:bounds&&/^[\d.]+%/.test(css)?numeric(css)*bounds.width/100:numeric(css);};
    const first=size('TopLeft')||0, sizes=[first,...['TopRight','BottomRight','BottomLeft'].map(corner=>size(corner)??first)], [a,b,c,d]=sizes;
    const fit=bounds?Math.min(1,...[[a+b,bounds.width],[b+c,bounds.height],[c+d,bounds.width],[d+a,bounds.height]].filter(([sum])=>sum>0).map(([sum,room])=>room/sum)):1;
    const radii=sizes.map(value=>round(value*fit));
    if(!radii.some(value=>value>0))return {};
    return radii.every(value=>value===radii[0])?{borderRadius:radii[0]}:{cornerRadii:radii};
  }
  const rounding=({borderRadius,cornerRadii})=>borderRadius?{borderRadius}:cornerRadii?{cornerRadii}:null;
  // Chrome draws an unstyled control with a thin round line, whatever its computed border says.
  // These are the backgrounds of a button and of a field, each in the light and in the dark color scheme, and disabled.
  const PLAIN_BUTTONS=['#efefef','#efefef4d','#6b6b6b','#1301014d'], PLAIN_FIELDS=['#ffffff','#3b3b3b','#3b3b3b4d'], controls=new Map();
  function plainControl(style) {
    style=style.unscaled||style;
    const fill=color(style.backgroundColor);
    if(!style.appearance||style.appearance==='none'||numeric(style.borderTopLeftRadius)||![...PLAIN_BUTTONS,...PLAIN_FIELDS].includes(fill))return null;
    const same=key=>['Right','Bottom','Left'].every(side=>style['border'+side+key]===style['borderTop'+key])&&style['borderTop'+key];
    const line=same('Style'), width=numeric(same('Width')), stroke=color(same('Color')||''), button=PLAIN_BUTTONS.includes(fill);
    if(!(width===2&&(line==='outset'&&button||line==='inset')||width===1&&line==='solid')||!['#000000','#767676','#7676764d','#ffffff','#c3c3c34d','#858585'].includes(stroke)
      ||['#000000','#ffffff','#c3c3c34d'].includes(stroke)&&line!=='outset'||setsRadius(controls.get(style)))return null;
    // In the dark color scheme, the line of a button has the color of the button.
    if(['#ffffff','#c3c3c34d'].includes(stroke))return {borderRadius:2};
    return {borderWidth:1,borderColor:stroke==='#000000'?'#767676':stroke,borderRadius:2};
  }
  // A page that sets a radius, also one of 0, gets the border as CSS describes it. The computed style does not tell a set 0 from none.
  function setsRadius(el) {
    const sets=style=>!!style&&!!(style.getPropertyValue('border-radius')||style.getPropertyValue('border-top-left-radius'));
    if(!el)return false;
    if(sets(el.style))return true;
    const root=el.getRootNode(), groups=[...root.styleSheets||[],...root.adoptedStyleSheets||[]];
    for(const group of groups){
      let rules=[];
      try{
        if(group.media?.mediaText&&!matchMedia(group.media.mediaText).matches)continue;
        rules=group.cssRules||group.styleSheet?.cssRules||[];
        if(sets(group.style)&&group.selectorText&&el.matches(group.selectorText))return true;
      }catch(_){}
      groups.push(...rules);
    }
    return false;
  }
  // With border-collapse, neighbors share one line, but each of them reports a border of its own. The wider one wins,
  // then the inner part of the table, then the earlier one, as in CSS. A border that such lines cover is not drawn.
  // The background of a cell hides a line of its row, group or table at the same edge, so there that line covers nothing.
  const collapsedTables=new Map(), coveredSides=new Map();
  function findCoveredSides(el, style) {
    const table=el.closest?.('table');
    if(!table||style.borderCollapse!=='collapse'||!/^table/.test(style.display))return;
    if(!collapsedTables.has(table)){
      const rows=[...table.rows], covered=new Map(), lines=[], fills=[];
      collapsedTables.set(table,covered);
      for(const [rank,parts] of [[table],[table.tHead,...table.tBodies,table.tFoot],rows,rows.flatMap(row=>[...row.cells])].entries())for(const part of parts){
        const s=part&&getComputedStyle(part);
        if(!s||unseen(s))continue;
        // A part that is laid over the table or is transparent hides no other line.
        const chain=[part,part.closest('tr'),part.closest('thead,tbody,tfoot')].filter(up=>up&&table.contains(up)).map(up=>getComputedStyle(up));
        if(chain.some(own=>!/^table/.test(own.display)||Number(own.opacity)===0))continue;
        const {left,right,top,bottom}=part.getBoundingClientRect(), filled=!!color(s.backgroundColor)||s.backgroundImage!=='none';
        for(const [side,at,from,to] of [['Left',left,top,bottom],['Right',right,top,bottom],['Top',top,left,right],['Bottom',bottom,left,right]]){
          const width=borderOf(s,side), stroke=width>0&&color(s['border'+side+'Color']);
          if(stroke&&to>from)lines.push({part,rank,side,across:/^[TB]/.test(side),at,from,to,width,stroke,seen:[{from,to,width}]});
          if(filled)fills.push({rank,side,at,from,to});
        }
      }
      // A table with more lines than layers cannot be imported anyway.
      if(lines.length>4*maxLayers)return;
      for(const line of lines)for(const fill of fills)if(fill.rank>line.rank&&fill.side===line.side&&Math.abs(fill.at-line.at)<=.6)
        line.seen=line.seen.flatMap(({from,to,width})=>[{from,to:Math.min(to,fill.from),width},{from:Math.max(from,fill.to),to,width}]).filter(({from,to})=>to-from>.6);
      const weakest=lines.map((line,order)=>({...line,order})).sort((a,b)=>a.width-b.width||a.rank-b.rank||b.order-a.order);
      for(const [index,line] of weakest.entries()){
        let end=line.from;
        for(const other of weakest.filter((other,place)=>place!==index&&!other.gone&&other.part!==line.part&&other.across===line.across&&Math.abs(other.at-line.at)<=other.width/2+.6
          &&(place>index||other.width===line.width&&other.stroke===line.stroke)).flatMap(other=>other.seen).sort((a,b)=>a.from-b.from))if(other.from<=end+other.width/2+.6)end=Math.max(end,other.to+other.width/2+.6);
        if(end<line.to)continue;
        line.gone=true;
        covered.set(line.part,[...(covered.get(line.part)||[]),line.side]);
      }
    }
    coveredSides.set(style,collapsedTables.get(table).get(el));
  }
  const mixed=(below, above)=>{
    if(!below)return above;
    const [under,over]=[below,above].map(hex=>hex.slice(1).padEnd(8,'f').match(/../g).map(part=>Number.parseInt(part,16)/255)), alpha=over[3]+under[3]*(1-over[3]);
    return '#'+[...[0,1,2].map(i=>(over[i]*over[3]+under[i]*under[3]*(1-over[3]))/alpha),alpha].map(part=>Math.round(part*255).toString(16).padStart(2,'0')).join('').replace(/^(.{6})ff$/,'$1');
  };
  // An inner shadow that leaves no hole in the middle colors the whole box: the stripes of a Bootstrap table, the tick of a checkbox
  // or the shade on a photo. Then it counts as a color over the background.
  function shadowAsFill(style, b) {
    if(!/\binset\b/.test(style.boxShadow||''))return style;
    const w=b.width-borderOf(style,'Left')-borderOf(style,'Right'), h=b.height-borderOf(style,'Top')-borderOf(style,'Bottom'), rest=[];
    let shade=null;
    // The first shadow in CSS lies on top.
    const parts=splitCssList(style.boxShadow);
    for(const part of [...parts].reverse()){
      const [x=0,y=0,blur=0,spread=0]=(part.match(/-?[\d.]+(?:e[+-]?\d+)?px/g)||[]).map(length=>numeric(length)), edge=spread-blur, own=textShadow({textShadow:part});
      if(/\binset\b/.test(part)&&(edge+Math.abs(x)>=w||edge+Math.abs(y)>=h||2*edge>=w||2*edge>=h)){if(own)shade=mixed(shade,own);}
      else rest.unshift(part);
    }
    if(rest.length===parts.length)return style;
    const look={boxShadow:rest.join(', ')||'none'};
    if(!shade)return withLook(style,look);
    if(!style.backgroundImage||style.backgroundImage==='none')look.backgroundColor=mixed(color(style.backgroundColor),shade);
    else for(const [name,value] of Object.entries({Image:`linear-gradient(${shade}, ${shade})`,Size:'auto',Position:'0% 0%',Repeat:'repeat',Origin:'padding-box',Clip:'padding-box'}))look['background'+name]=value+', '+style['background'+name];
    return withLook(style,look);
  }
  const BLEND_MODES={'plus-lighter':'LINEAR_DODGE',...Object.fromEntries(['multiply','screen','overlay','darken','lighten','color-dodge','color-burn','hard-light','soft-light','difference','exclusion','hue','saturation','color','luminosity']
    .map(name=>[name,name.toUpperCase().replace('-','_')]))};
  function paint(style, allowColorFilters=false, bounds=null, captureSvgFilter=false, maskDrawn=false) {
    // Clipped to the letters, a background draws no box. The last layer has the color.
    const letters=splitCssList(String(style.backgroundClip||style.webkitBackgroundClip||'')).at(-1)==='text';
    const p={},bg=letters?null:color(style.backgroundColor);
    if (bg) p.background=bg;
    if (style.backgroundImage !== 'none') {
      // The other layers get frames of their own, see pushCssImages.
      Object.assign(p, ownGradient(style, bounds));
      if(String(style.backgroundAttachment).includes('fixed'))limitations.add('fixed background drawn inside its box');
    }
    if(!maskDrawn&&style.maskImage&&style.maskImage!=='none'){
      const layers=splitCssList(style.maskImage).map(value=>maskGradient(value,bounds));
      const composites=String(style.maskComposite||'add').split(/,\s*/).map(value=>value.trim());
      const compositeSupported=layers.length===1 || composites.length>=layers.length-1
        && composites.slice(0,layers.length-1).every(value=>value==='intersect');
      if(layers.length&&layers.every(Boolean)&&compositeSupported){
        if(layers.length===1&&layers[0].kind==='linear')p.alphaMask={angle:layers[0].angle,stops:layers[0].stops};
        else {p.alphaMasks=layers;p.alphaMaskComposite='intersect';}
      }else{
        // Such a mask often leaves only a thin edge. The whole gradient would cover the content.
        limitations.add('unsupported CSS mask composition or layer');delete p.linearGradient;delete p.radialGradient;
      }
    }
    const sides=['Top','Right','Bottom','Left'].map(side=>{
      const lineStyle=style['border'+side+'Style'];
      const width=['none','hidden'].includes(lineStyle)||coveredSides.get(style)?.includes(side)?0:numeric(style['border'+side+'Width']);
      const stroke=width>0?meanColor(style.borderImageSource)||color(style['border'+side+'Color']):null;
      if(stroke&&width>MAX_BORDER)limitations.add('border wider than '+MAX_BORDER+' px');
      return stroke?{width:Math.min(width,MAX_BORDER),stroke,solid:lineStyle==='solid'}:{width:0,stroke:null,solid:true};
    });
    const native=plainControl(style), painted=native?[]:sides.filter(side=>side.stroke);
    if(painted.some(side=>!side.solid))limitations.add('non-solid CSS border style drawn as solid');
    if(painted.length===4&&painted.every(side=>side.width===painted[0].width&&side.stroke===painted[0].stroke)){p.borderWidth=painted[0].width;p.borderColor=painted[0].stroke;}
    else if(painted.length){
      // Figma strokes carry one paint with per-side weights; unequal solid colors become separate edge fills.
      const widest=painted.reduce((a,b)=>b.width>a.width?b:a);
      const names=['top','right','bottom','left'];
      p.borderColor=widest.stroke;
      p.borderSides=Object.fromEntries(names.map((name,i)=>[name,sides[i].width]));
      if(painted.some(side=>side.stroke!==widest.stroke)){
        if(painted.every(side=>side.solid))p.borderSideColors=Object.fromEntries(names.map((name,i)=>[name,sides[i].stroke]));
        else limitations.add('mixed-color non-solid borders use the widest side color');
      }
    }
    Object.assign(p,native||corners(style,bounds));
    const oval=!native&&bounds&&ovalCorners(style,bounds);
    if(oval){
      // Where Figma can only draw it round, the smaller radius of each corner cuts off nothing that the page shows.
      ovals.set(p,oval);delete p.borderRadius;delete p.cornerRadii;
      const small=oval.map(corner=>round(Math.min(...corner)));
      if(Math.max(...small)>0)Object.assign(p,small.every(size=>size===small[0])?{borderRadius:small[0]}:{cornerRadii:small});
    }
    if(style.mixBlendMode&&style.mixBlendMode!=='normal'){
      if(BLEND_MODES[style.mixBlendMode])p.blendMode=BLEND_MODES[style.mixBlendMode];else limitations.add('CSS blend mode');
    }
    if(p.borderSideColors&&rounding(p))limitations.add('mixed-color border edges are drawn with square corners');
    if(numeric(style.opacity,1)<1)p.opacity=numeric(style.opacity,1);
    const effects=[];
    const splitFunctions=value=>value.match(/(?:\([^)]*\)|[^,])+/g)?.map(x=>x.trim())||[];
    const shadow=(part,type)=>{
      const colorMatch=part.match(/(?:rgba?|hsla?|oklab|oklch|lab|lch|color)\([^)]*\)|#[\da-f]{3,8}|\b(?:black|white|transparent)\b/i);
      const nums=(part.replace(colorMatch?.[0]||'', '').match(/-?(?:\d*\.)?\d+px/g)||[]).map(x=>Number.parseFloat(x));
      // The usual way to color a band from edge to edge: a shadow wider than the page, cut above and below. It only has to reach both edges.
      if(nums[3]>MAX_SHADOW&&/^inset\(/.test(style.clipPath||'')&&bounds?.x<=MAX_SHADOW&&bounds.x+bounds.width+MAX_SHADOW>=width)nums[3]=MAX_SHADOW;
      if(nums.length<2||nums.length>4||nums.some(value=>Math.abs(value)>MAX_SHADOW))return null;
      const c=color(colorMatch?.[0]||'rgba(0,0,0,.25)',true);if(!c)return null;
      return {type,x:nums[0],y:nums[1],blur:nums[2]||0,spread:nums[3]||0,color:c};
    };
    if(style.boxShadow&&style.boxShadow!=='none'){
      const parts=splitFunctions(style.boxShadow);
      if(parts.length<=8){for(const part of parts){const inset=/\binset\b/.test(part);const e=shadow(part,inset?'INNER_SHADOW':'DROP_SHADOW');if(e)effects.push(e);else limitations.add('unsupported CSS shadow');}}
      else limitations.add('unsupported CSS shadow');
    }
    if(style.filter&&style.filter!=='none'){
      const tokens=cssFunctions(style.filter);
      const colorFilters=colorFilterChain(tokens);
      let supported=!!tokens&&tokens.length>0&&!colorFilters;
      const parsed=[];
      for(const [fn,arg] of tokens||[]){
        if(fn==='blur'&&/^\d+(?:\.\d+)?px$/.test(arg))parsed.push({type:'LAYER_BLUR',radius:Number.parseFloat(arg)});
        else if(fn==='drop-shadow'){const e=shadow(arg,'DROP_SHADOW');if(e)parsed.push(e);else supported=false;}
        else supported=false;
      }
      if(colorFilters&&captureSvgFilter){
        p.cssFilter=colorFilters;
        const monochrome=colorFilters.some(operation=>operation.name==='brightness'&&operation.value===0)
          && !colorFilters.some(operation=>operation.name==='opacity')
          ? filterColor('#000000',colorFilters) : null;
        if(monochrome)p.svgSilhouetteColor=monochrome;
        else limitations.add('unsupported CSS filter chain');
      }else if(colorFilters&&allowColorFilters&&style.boxShadow==='none'&&style.backgroundImage==='none'){
        if(p.background)p.background=filterColor(p.background,colorFilters);
        const borderColor=color(style.borderTopColor);
        if(borderColor)p.borderColor=filterColor(borderColor,colorFilters);
      }else if(supported&&effects.length+parsed.length<=8&&parsed.every(effect=>effect.type!=='LAYER_BLUR'||effect.radius<=100))effects.push(...parsed);
      else limitations.add('unsupported CSS filter chain');
    }
    // Figma shows the blur through a translucent fill only.
    const glass=/(?:^|\s)blur\(([\d.]+)px\)/.exec(style.backdropFilter||'');
    if(glass&&p.background?.length===9&&effects.length<8&&Number(glass[1])<=100)effects.push({type:'BACKGROUND_BLUR',radius:Number(glass[1])});
    else if(style.backdropFilter&&style.backdropFilter!=='none')limitations.add('CSS backdrop filter');
    if(effects.length)p.effects=effects;
    return p;
  }
  const unit = value => String(Math.round(value * 1e4) / 1e4);
  const opaque = hex => [hex.slice(0, 7), hex.length === 9 ? Math.round(Number.parseInt(hex.slice(7), 16) / 2.55) / 100 : 1];
  const localRef = value => /^url\(["']?[^#"')]*#([^"')]+)["']?\)$/.exec(value || '')?.[1];
  // The matrix that fits a viewBox into a viewport, as preserveAspectRatio does.
  function fitViewBox(box, ratio, w, h) {
    let sx = w / box.width, sy = h / box.height;
    const rule = String(ratio || '');
    if (!/^\s*none/.test(rule)) sx = sy = /slice/.test(rule) ? Math.max(sx, sy) : Math.min(sx, sy);
    const align = axis => ({Min: 0, Max: 1})[new RegExp(axis + '(Min|Mid|Max)').exec(rule)?.[1]] ?? .5;
    return [sx, 0, 0, sy, (w - box.width * sx) * align('x') - box.x * sx, (h - box.height * sy) * align('Y') - box.y * sy];
  }
  // What an SVG holds besides shapes: its text, its pictures and the HTML in a foreignObject become layers of their own above it.
  let svgContent=[];
  function pushSvgContent(id, path, content, context, style, exits) {
    for(const [index,node] of content.entries()){
      const tag=node.tagName.toLowerCase(), itemId=id+'-'+tag+'-'+(index+1), first=elements.length;
      if(tag==='foreignobject'){for(const child of node.children)visit(child,path,context,style,exits);continue;}
      const b=box(node.getBoundingClientRect());
      if(!intersects(b))continue;
      const matrix=node.getScreenCTM?.(), upright=!matrix||Math.abs(matrix.b)+Math.abs(matrix.c)<1e-6&&matrix.a>0&&matrix.d>0;
      if(tag==='image'){
        let requestTarget;
        try{requestTarget=new URL(node.getAttribute('href')||node.getAttribute('xlink:href'),location.href).href;}catch(_){requestTarget=null;}
        if(!upright)limitations.add('turned picture drawn upright');
        mediaCandidate({id:itemId,path:[...path],box:b,requestTarget,status:'loaded',mediaKind:'image',alt:'',objectFit:'contain',paint:{},position:elements.length});
        continue;
      }
      if(!upright){omit(itemId,'turned text in an SVG');continue;}
      const words=document.createTreeWalker(node,4);
      for(let text=words.nextNode(), part=1;text;text=words.nextNode(), part++){
        const own=getComputedStyle(text.parentElement);
        if(own.display==='none'||unseen(own)||own.fill==='none')continue;
        const look={color:own.fill,webkitTextFillColor:own.fill,backgroundClip:'border-box',webkitBackgroundClip:'border-box'}, scaled=drawnStyle(own,matrix?.a||1);
        textRuns(text,withLook(scaled,look),itemId+'-'+part,path);
        for(const item of elements.slice(first))if(item.text)item.text.textAlignHorizontal={middle:'center',end:'right'}[own.textAnchor]||'left';
      }
    }
  }
  function simpleVector(el, b, skip = null) {
    const geometry={path:['d'],rect:['x','y','width','height','rx','ry'],circle:['cx','cy','r'],ellipse:['cx','cy','rx','ry'],
      line:['x1','y1','x2','y2'],polygon:['points'],polyline:['points']};
    const undrawn=['title','desc','metadata','defs','style','script','symbol','clippath','mask','lineargradient','radialgradient','pattern','filter','marker',
      'animate','animatetransform','animatemotion','set'];
    const defs=[], refs=new Map(), viewport=el.viewBox?.baseVal?.width ? el.viewBox.baseVal : b;
    const rootMatrix=el.getScreenCTM?.();
    let count=0, uses=0;
    svgContent=[];
    const esc=v=>String(v).replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;');
    const matrix=values=>'matrix('+values.map(unit).join(' ')+')';
    const child=(n,name)=>Array.from(n.children).filter(item=>item.tagName.toLowerCase()===name);
    function find(id) {
      if(!id)return null;
      const root=el.getRootNode?.();
      return root?.getElementById?.(id)||document.getElementById?.(id)||null;
    }
    // Lengths such as 50% or 1em reach Figma as the numbers that the browser resolved.
    function length(n,key) {
      const raw=n.getAttribute(key);
      if(['d','points'].includes(key)||/^\s*[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?\s*$/i.test(raw))return raw;
      const value=n[key]?.baseVal?.value;
      return Number.isFinite(value)?unit(value):raw;
    }
    const shape=(n,tag)=>geometry[tag].filter(key=>n.hasAttribute(key)).map(key=>key+'="'+esc(length(n,key))+'"');
    function gradient(node) {
      if(refs.has(node))return refs.get(node);
      const chain=[];
      for(let n=node;n&&chain.length<4;n=find((n.getAttribute('href')||n.getAttribute('xlink:href')||'').slice(1)))chain.push(n);
      const linear=node.tagName.toLowerCase()==='lineargradient', name=linear?'linearGradient':'radialGradient';
      const attrs=[];
      for(const key of [...(linear?['x1','y1','x2','y2']:['cx','cy','r','fx','fy']),'gradientUnits','gradientTransform']){
        let value=chain.map(n=>n.getAttribute(key)).find(item=>item);
        // Drawing tools write a number close to 0 as 1.2e-08.
        if(/^-?[\d.]+e[-+]?\d+%?$/i.test(value))value=unit(Number.parseFloat(value))+(value.endsWith('%')?'%':'');
        if(!value||(key==='gradientUnits'&&!['objectBoundingBox','userSpaceOnUse'].includes(value)))continue;
        if(!key.startsWith('gradient')&&(!/^-?(?:\d+\.?\d*|\.\d+)%?$/.test(value)||Math.abs(Number.parseFloat(value))>MAX_FRAME))throw Error('complex SVG');
        attrs.push(' '+key+'="'+esc(value)+'"');
      }
      const stops=chain.map(n=>child(n,'stop')).find(list=>list.length)||[];
      if(!stops.length||stops.length>32)throw Error('complex SVG');
      const id='g'+refs.size;refs.set(node,id);
      defs.push('<'+name+' id="'+id+'"'+attrs.join('')+'>'+stops.map(stop=>{
        const s=getComputedStyle(stop), [hex,alpha]=opaque(color(s.stopColor,true)||'#000000');
        const raw=stop.getAttribute('offset')||'0', offset=Number.parseFloat(raw)/(raw.includes('%')?100:1)||0;
        return '<stop offset="'+unit(Math.max(0,Math.min(1,offset)))+'" stop-color="'+hex+'" stop-opacity="'+unit(alpha*numeric1(s.stopOpacity))+'"/>';
      }).join('')+'</'+name+'>');
      return id;
    }
    // A clip path, or a mask that only shows or hides whole areas, becomes one native clip path.
    function clip(id) {
      const node=find(id), tag=node?.tagName.toLowerCase();
      if(!['clippath','mask'].includes(tag))throw Error('complex SVG');
      if(refs.has(node))return refs.get(node);
      if(node.getAttribute('clipPathUnits')==='objectBoundingBox'||node.getAttribute('maskContentUnits')==='objectBoundingBox'||node.getAttribute('transform'))throw Error('complex SVG');
      const shapes=Array.from(node.children).filter(n=>!undrawn.includes(n.tagName.toLowerCase())).map(n=>{
        const name=n.tagName.toLowerCase(), s=getComputedStyle(n);
        if(!geometry[name]||name==='line'||localRef(s.clipPath))throw Error('complex SVG');
        const hex=color(s.fill), shows=getComputedStyle(node).maskType==='alpha'?opaque(hex||'#00000000')[1]===1:hex==='#ffffff';
        if(tag==='mask'&&(!shows||numeric1(s.opacity)*numeric1(s.fillOpacity)<1||color(s.stroke)))throw Error('complex SVG');
        const attrs=shape(n,name);
        if(n.getAttribute('transform'))attrs.push('transform="'+esc(n.getAttribute('transform'))+'"');
        if((tag==='mask'?s.fillRule:s.clipRule)==='evenodd')attrs.push('clip-rule="evenodd"');
        return '<'+name+' '+attrs.join(' ')+'/>';
      });
      const name='c'+refs.size;refs.set(node,name);
      defs.push('<clipPath id="'+name+'">'+shapes.join('')+'</clipPath>');
      return name;
    }
    function paints(n,s,tag) {
      const attrs=[];
      for(const prop of ['fill','stroke']){
        if(tag==='line'&&prop==='fill')continue;
        let value='none', alpha=numeric1(s[prop+'Opacity']);
        if(/^url\(/.test(s[prop])){
          const node=find(localRef(s[prop]));
          if(!/^(?:linear|radial)gradient$/i.test(node?.tagName||''))throw Error('SVG paint server');
          value='url(#'+gradient(node)+')';
        }else{
          const hex=color(s[prop]);
          if(hex){const [solid,own]=opaque(hex);value=solid;alpha*=own;}
        }
        attrs.push(prop+'="'+value+'"');
        if(value!=='none'&&alpha<1)attrs.push(prop+'-opacity="'+unit(alpha)+'"');
        if(prop==='stroke'&&value!=='none'&&numeric(s.strokeWidth)>0){
          const scale=s.vectorEffect==='non-scaling-stroke'&&rootMatrix?Math.hypot(rootMatrix.a,rootMatrix.b)||1:1;
          attrs.push('stroke-width="'+unit(numeric(s.strokeWidth)/scale)+'"');
          if(['round','square'].includes(s.strokeLinecap))attrs.push('stroke-linecap="'+s.strokeLinecap+'"');
          if(['round','bevel'].includes(s.strokeLinejoin))attrs.push('stroke-linejoin="'+s.strokeLinejoin+'"');
          if(s.strokeDasharray&&s.strokeDasharray!=='none'){
            // With pathLength the page counts the dashes in parts of the line, as a line that draws itself does.
            const parts=numeric(n.getAttribute('pathLength')), size=parts>0&&n.getTotalLength?n.getTotalLength()/parts:1;
            attrs.push('stroke-dasharray="'+s.strokeDasharray.split(/[\s,]+/).map(part=>unit(numeric(part)*size)).join(' ')+'"');
            if(numeric(s.strokeDashoffset))attrs.push('stroke-dashoffset="'+unit(numeric(s.strokeDashoffset)*size)+'"');
          }
        }
      }
      if(s.fillRule==='evenodd'&&['path','polygon','polyline'].includes(tag))attrs.push('fill-rule="evenodd"');
      return attrs;
    }
    // CSS transforms and nested viewports have no attribute to copy, so ask the browser for the matrix.
    function move(n,s,tag) {
      const own=n.getAttribute('transform');
      if(tag!=='svg'&&(own||!s.transform||s.transform==='none'))return own||'';
      const parent=n.parentNode?.getScreenCTM?.(), mine=n.getScreenCTM?.();
      if(uses||!parent||!mine)throw Error('complex SVG');
      const m=parent.inverse().multiply(mine);
      return matrix([m.a,m.b,m.c,m.d,m.e,m.f]);
    }
    // A sprite inherits color from the place that uses it, and the browser keeps that tree closed. A hidden copy in the same place gets the same styles.
    function useContent(n) {
      const href=n.getAttribute('href')||n.getAttribute('xlink:href')||'';
      if(!href.startsWith('#'))throw Error('external SVG sprite');
      const target=find(href.slice(1));
      if(!target||uses>3)throw Error('complex SVG');
      const at=key=>n[key]?.baseVal?.value||0, tag=target.tagName.toLowerCase();
      const copy=target.cloneNode(true), host=document.createElementNS('http://www.w3.org/2000/svg','g'), s=getComputedStyle(n);
      for(const name of ['color','fill','fillOpacity','fillRule','stroke','strokeOpacity','strokeWidth','strokeLinecap','strokeLinejoin','strokeDasharray','strokeDashoffset','visibility'])host.style[name]=s[name];
      host.style.display='none';
      host.appendChild(copy);n.parentNode.insertBefore(host,n);uses++;
      try{
        let place='translate('+unit(at('x'))+' '+unit(at('y'))+')';
        if(!['symbol','svg'].includes(tag))return '<g transform="'+place+'">'+draw(copy)+'</g>';
        const size=key=>n.hasAttribute(key)?at(key):target.hasAttribute(key)&&!/%/.test(target.getAttribute(key))?target[key]?.baseVal?.value||viewport[key]:viewport[key];
        const view=target.viewBox?.baseVal;
        if(view?.width)place+=' '+matrix(fitViewBox(view,target.getAttribute('preserveAspectRatio'),size('width'),size('height')));
        return '<g transform="'+place+'">'+Array.from(copy.children).map(draw).join('')+'</g>';
      }finally{host.remove();uses--;}
    }
    function draw(n) {
      if(++count>1200)throw Error('complex SVG');
      const tag=n.tagName.toLowerCase();
      if(undrawn.includes(tag)||skip?.has(n))return '';
      const extra=!uses&&['text','image','foreignobject'].includes(tag);
      if(!extra&&!geometry[tag]&&!['g','a','svg','use','switch'].includes(tag))throw Error('complex SVG');
      const s=getComputedStyle(n);
      if(s.display==='none'||Number(s.opacity)===0||(geometry[tag]&&s.visibility==='hidden'))return '';
      if(extra){svgContent.push(n);return '';}
      // Beside a pattern image, a dropped clip, mask or filter would silently change what the rest paints.
      if(skip&&[s.clipPath,s.mask,s.maskImage,s.filter].some(value=>value&&value!=='none'))throw Error('SVG clip, mask or filter beside a pattern image');
      if(s.filter&&s.filter!=='none')limitations.add('unsupported SVG filter');
      if(['path','line','polyline','polygon'].includes(tag)&&[s.markerStart,s.markerMid,s.markerEnd].some(value=>find(localRef(value))))limitations.add('arrowheads of SVG lines');
      const group=[], own=[], look=geometry[tag]?own:group, transform=move(n,s,tag);
      if(transform)look.push('transform="'+esc(transform)+'"');
      for(const value of [s.clipPath,s.maskImage]){
        // The browser ignores a reference to nothing.
        if(!value||value==='none'||(localRef(value)&&!find(localRef(value))))continue;
        if(group.some(item=>item.startsWith('clip-path')))throw Error('complex SVG');
        group.push('clip-path="url(#'+clip(localRef(value))+')"');
      }
      if(numeric1(s.opacity)<1)look.push('opacity="'+unit(numeric1(s.opacity))+'"');
      const body=geometry[tag]?'<'+tag+' '+[...shape(n,tag),...paints(n,s,tag),...own].join(' ')+'></'+tag+'>'
        :tag==='use'?useContent(n):Array.from(n.children).map(draw).join('');
      return !body||!group.length?body:'<g'+group.map(item=>' '+item).join('')+'>'+body+'</g>';
    }
    let body=Array.from(el.children).map(draw).join('');
    let viewBox=el.getAttribute('viewBox');
    if(rootMatrix){
      // Client coordinates of the viewBox, with padding, preserveAspectRatio and CSS transforms already applied.
      const {a,b:skewY,c,d}=rootMatrix, own=el.getBoundingClientRect(), e=rootMatrix.e-own.x, f=rootMatrix.f-own.y;
      if(a>0&&Math.abs(a-d)<1e-3&&Math.abs(skewY)+Math.abs(c)<1e-6)viewBox=[-e/a,-f/a,b.width/a,b.height/a].map(value=>unit(Math.round(value*100)/100+0)).join(' ');
      else{viewBox='0 0 '+b.width+' '+b.height;body='<g transform="'+matrix([a,skewY,c,d,e,f])+'">'+body+'</g>';}
    }
    const svg='<svg'+(viewBox?' viewBox="'+esc(viewBox)+'"':'')+' width="'+b.width+'" height="'+b.height+'" xmlns="http://www.w3.org/2000/svg">'
      +(defs.length?'<defs>'+defs.join('')+'</defs>':'')+body+'</svg>';
    if(svg.length>200000)throw Error('complex SVG');
    return svg;
  }
  // Private-use characters and ligature names mean nothing in a font that Figma does not have, so keep their pixels.
  function iconGlyph(style, text) {
    const word=text.trim();
    return !!word&&(/^\s*(?:[\ue000-\uf8ff\u{f0000}-\u{10fffd}]\s*)+$/u.test(text)
      ||/^["']?(?:material (?:icons|symbols)|[^,]*(?:awesome|glyph))/i.test(style.fontFamily||'')
      ||/^[^,]*icon(?!densed)/i.test(style.fontFamily||'')&&([...word].length===1||/[\ue000-\uf8ff\u{f0000}-\u{10fffd}]/u.test(word)||!drawsLetters(style))||wordIsOneGlyph(style,word));
  }
  // Lexicon is a text font. Its "i" is much narrower than its "m", unlike the letters of an icon font.
  // An icon font without letters takes them from the next font of the list, so this says nothing about a text with an icon.
  function drawsLetters(style) {
    if(!canMeasure())return false;
    ruler.font=canvasFont(style);
    return ruler.measureText('i').width<ruler.measureText('m').width*.6;
  }
  const canvasFont = style => [style.fontStyle,style.fontWeight,numeric(style.fontSize,16)+'px',style.fontFamily].join(' ');
  // An icon font of any name draws "arrow_back" as one picture, so the word is far from as wide as its letters. In text fonts
  // the two differ by a tenth, and by a quarter in a script such as Zapfino.
  let ruler;
  function canMeasure() {
    if(ruler===undefined)ruler=document.createElement?.('canvas')?.getContext?.('2d')||null;
    return !!ruler?.measureText;
  }
  // The first name of a font list is often one that this browser lacks, such as -apple-system in Chrome. Name the font that draws.
  const COMMON_FONTS=['Arial','Helvetica','Times New Roman','Times','Menlo','Courier New','Courier','Apple SD Gothic Neo','AppleMyungjo','Hiragino Sans','Hiragino Mincho ProN',
    'PingFang SC','Songti SC','Segoe UI','Malgun Gothic','Batang','Yu Gothic','Consolas','DejaVu Sans','DejaVu Serif','DejaVu Sans Mono','Liberation Sans','Liberation Serif','Liberation Mono'];
  const drawnFamilies=new Map();
  // A font for a few signs, such as "…" alone, does not draw the text.
  const letterCount=face=>String(face.unicodeRange||'U+0-10FFFF').split(',').reduce((sum,range)=>{
    const [from,to=from]=range.trim().slice(2).split('-');return sum+Number.parseInt(to.replace(/\?/g,'F'),16)-Number.parseInt(from.replace(/\?/g,'0'),16)+1;
  },0);
  function drawnFamily(list) {
    if(drawnFamilies.has(list))return drawnFamilies.get(list);
    const bare=name=>name.trim().replace(/^['"]|['"]$/g,''), names=splitCssList(list);
    let drawn=bare(names[0]);
    if(canMeasure()){
      const width=font=>{ruler.font='40px '+font;return ruler.measureText('mMwWiIlL0123&Qg').width;};
      const faces=[...(document.fonts||[])], has=name=>{
        const own=faces.filter(face=>bare(face.family)===bare(name));
        return own.length?own.some(face=>face.status==='loaded'&&letterCount(face)>=26):['monospace','serif'].some(other=>width(name+','+other)!==width(other));
      };
      const used=names.find(has);
      if(used&&!/^(?:serif|sans-serif|monospace|cursive|fantasy)$/.test(used.trim()))drawn=bare(used);
      else{
        const size=width(used||'"no such font"');
        drawn=COMMON_FONTS.find(name=>has('"'+name+'"')&&width('"'+name+'"')===size)||bare(used||names[0]);
      }
    }
    drawnFamilies.set(list,drawn);
    return drawn;
  }
  function wordIsOneGlyph(style, word) {
    if(!/^[a-z0-9_-]{2,40}$/i.test(word)||!canMeasure())return false;
    ruler.font=canvasFont(style);
    const whole=ruler.measureText(word).width, letters=[...word].reduce((sum,letter)=>sum+ruler.measureText(letter).width,0);
    return Math.min(whole,letters)<Math.max(whole,letters)*.6;
  }
  // A canvas ignores font-variation-settings, so a filled icon of a variable font would come out as an outline. A second
  // copy of the page's font can carry them. This needs the font file, which only a readable style sheet gives.
  const variedFonts=new Map();
  function variedFont(style) {
    const settings=style.fontVariationSettings, family=style.fontFamily.split(',')[0].trim().replace(/^['"]|['"]$/g,''), key=family+'|'+settings+'|'+style.fontWeight+'|'+style.fontStyle;
    if(['normal','',undefined].includes(settings))return null;
    if(variedFonts.has(key))return variedFonts.get(key)?.family||null;
    variedFonts.set(key,null);
    try{
      const rules=[...document.styleSheets].flatMap(sheet=>{try{return [...sheet.cssRules];}catch(_){return [];}})
        .filter(rule=>rule.type===5&&rule.style.getPropertyValue('font-family').trim().replace(/^['"]|['"]$/g,'')===family);
      const src=rules.length===1&&/url\((["']?)([\s\S]*?)\1\)/.exec(rules[0].style.getPropertyValue('src'))?.[2];
      if(src){
        const url=new URL(src,rules[0].parentStyleSheet.href||location.href);let bytes=null;
        if(url.protocol==='data:'&&/;base64,/.test(src))bytes=atob(decodeURIComponent(src.slice(src.indexOf(',')+1)));
        else if(url.origin===location.origin&&mediaLoaded(url.href)){
          const request=new XMLHttpRequest();request.open('GET',url.href,false);request.overrideMimeType('text/plain; charset=x-user-defined');request.send();
          if(request.status===200)bytes=request.responseText;
        }
        const face=bytes&&new FontFace('draftmaru-varied-'+variedFonts.size,Uint8Array.from(bytes,sign=>sign.charCodeAt(0)&255).buffer,{variationSettings:settings,weight:rules[0].style.getPropertyValue('font-weight')||'normal'});
        if(face&&face.status==='loaded'&&face.variationSettings!==undefined){document.fonts.add(face);variedFonts.set(key,face);return face.family;}
      }
    }catch(_){}
    limitations.add('icon font drawn without its variation settings, such as fill');
    return null;
  }
  function measureGlyph(style, text) {
    const canvas=document.createElement('canvas'), pen=canvas.getContext('2d'), varied=variedFont(style);
    const font=varied?[style.fontStyle,style.fontWeight,numeric(style.fontSize,16)+'px','"'+varied+'"'].join(' '):canvasFont(style);
    pen.font=font;
    const m=pen.measureText(text), left=Math.max(0,m.actualBoundingBoxLeft);
    return {canvas,pen,font,left,advance:m.width,width:left+Math.max(m.width,m.actualBoundingBoxRight),ascent:m.fontBoundingBoxAscent,rise:m.actualBoundingBoxAscent,height:m.fontBoundingBoxAscent+m.fontBoundingBoxDescent};
  }
  function pushGlyph(id, path, area, style, text) {
    const {canvas,pen,font,left,advance,width:w,ascent,height:h}=measureGlyph(style,text), ratio=4;
    if(!w||!h||w>1000||h>1000){limitations.add('icon font glyph could not be measured');return;}
    canvas.width=Math.ceil(w*ratio);canvas.height=Math.ceil(h*ratio);
    pen.scale(ratio,ratio);pen.font=font;pen.fillStyle=style.color;pen.fillText(text,left,ascent);
    limitations.add('icon font glyphs captured as images');
    canvases.push({id,path:[...path],box:{x:round(area.x+(area.width-advance)/2-left),y:round(area.y+(area.height-h)/2),width:round(canvas.width/ratio),height:round(canvas.height/ratio)},
      objectFit:'contain',sourceRole:'icon-font',paint:{},stack:[...currentStack,++sequence],
      canvas:{width:canvas.width,height:canvas.height,devicePixelRatio:typeof devicePixelRatio==='number'?devicePixelRatio:1,pixelRatioX:ratio,pixelRatioY:ratio,
        captureMode:'icon-font-glyph',status:'captured',mimeType:'image/png',dataUrl:canvas.toDataURL('image/png')}});
  }
  // An inline element ignores a transform, unless it is a picture.
  const keepsShape=(s, node)=>s.display==='contents'||s.display==='inline'&&!/^(?:img|svg|video|canvas|object|embed|iframe)$/i.test(node?.tagName);
  // With transform-style:preserve-3d the turn of the parent counts too. Overflow, opacity and other effects switch that off.
  const sharesDepth=s=>s.transformStyle==='preserve-3d'&&s.overflowX==='visible'&&numeric1(s.opacity)===1&&s.isolation!=='isolate'&&['','normal',undefined].includes(s.mixBlendMode)
    &&!/opacity|filter/.test(s.willChange||'')&&['filter','backdropFilter','clipPath','maskImage'].every(key=>!s[key]||s[key]==='none');
  function ownTurn(s, node) {
    if(keepsShape(s,node))return new DOMMatrix();
    const [angle,...axis]=/\S/.test(s.rotate||'')&&s.rotate!=='none'?s.rotate.split(' ').reverse():[], scale=/^[-\d.]/.test(s.scale||'')?s.scale.split(' '):[1];
    const [x,y,z]=axis.length===1?['x','y','z'].map(name=>name===axis[0]?1:0):axis.length?axis.reverse():[0,0,1];
    return new DOMMatrix((angle?`rotate3d(${x},${y},${z},${angle}) `:'')+`scale3d(${scale[0]},${scale[1]??scale[0]},${scale[2]??1}) `+(!s.transform||s.transform==='none'?'':s.transform));
  }
  // The back of a flip card with backface-visibility:hidden. `node` is missing for ::before and ::after.
  // It leaves perspective out, which matters only for a side that is seen almost edge-on: the browser does not tell where the eye is.
  function facesAway(style, node, up) {
    // An element with display:contents has no box, so it neither has a back nor stands between a card and its sides.
    if(style.backfaceVisibility!=='hidden'||style.display==='contents')return false;
    let turn=ownTurn(style,node);
    for(;up;up=up.assignedSlot||up.parentElement||up.getRootNode?.().host){
      const s=getComputedStyle(up);
      if(s.display==='contents')continue;
      if(!sharesDepth(s))break;
      turn=ownTurn(s,up).multiply(turn);
    }
    return turn.m33<-1e-6;
  }
  // How an element lies on the page after its own turn and those of all elements around it, or null when it lies upright.
  // The browser tells only the upright box around it. Both have the same center.
  function pageTurn(el, b) {
    let turn=null;
    for(let up=el;up;up=up.assignedSlot||up.parentElement||up.getRootNode?.().host){
      const s=getComputedStyle(up);
      if(turned(s)||turn)turn=ownTurn(s,up).multiply(turn||new DOMMatrix());
      if(inTopLayer(up))break;
    }
    const w=el.offsetWidth, h=el.offsetHeight;
    if(!turn||Math.abs(turn.m14)+Math.abs(turn.m24)>1e-9||!(w>0&&h>0)||Math.abs(turn.b)<1e-6&&Math.abs(turn.c)<1e-6&&turn.a>0&&turn.d>0)return null;
    // A zoom around it changes the box, but no transform.
    const zoom=b.width/(Math.abs(turn.a)*w+Math.abs(turn.c)*h);
    return {matrix:[turn.a*zoom,turn.b*zoom,turn.c*zoom,turn.d*zoom,0,0],pivot:[b.x+b.width/2,b.y+b.height/2],box:{x:round(b.x+(b.width-w)/2),y:round(b.y+(b.height-h)/2),width:w,height:h}};
  }
  // transform, scale and zoom change the measured boxes, but not the lengths of a computed style. How much larger the browser draws them.
  const transformScales=new Map();
  function scaleOf(el) {
    const own=node=>{
      if(!node)return [1,1];
      if(!transformScales.has(node)){
        const s=getComputedStyle(node), [,deep,list='']=/^matrix(3d)?\(([^)]*)\)$/.exec(s.transform||'')||[], m=list.split(',').map(Number);
        const [x,y=x]=/^[-\d.]/.test(s.scale||'')?s.scale.split(' ').map(Number):[1];
        const mine=keepsShape(s,node)?[1,1]:[Math.abs(x),Math.abs(y)].map((size,axis)=>size*(list?Math.hypot(...m.slice(axis*(deep?4:2),axis*(deep?4:2)+(deep?3:2))):1));
        const around=inTopLayer(node)?[1,1]:own(node.assignedSlot||node.parentElement||node.getRootNode?.().host);
        transformScales.set(node,[mine[0]*around[0],mine[1]*around[1]]);
      }
      return transformScales.get(node);
    };
    const [across,down]=own(el).map(size=>size*(el.currentCSSZoom||1));
    return {scale:Math.abs(down-1)<.001?1:down,uneven:Math.abs(across-down)>.01*down};
  }
  const SCALED=/^(?:fontSize|lineHeight|letterSpacing|border\w+(?:Width|Radius)|padding\w+|gap|rowGap|columnGap|minWidth|maxWidth|boxShadow|textShadow|filter|(?:background|mask)(?:Size|Position|Image))$/;
  // The same style with the lengths that the browser draws.
  const withLook=(style, look)=>new Proxy(style,{get:(target,key)=>look[key]??(typeof target[key]==='function'?target[key].bind(target):target[key])});
  const drawnStyle=(style, scale)=>scale===1?style:new Proxy(style,{get(target,key){
    if(key==='unscaled')return target;
    if(key==='drawnScale')return scale;
    const value=target[key];
    return typeof value==='string'&&SCALED.test(key)&&!value.includes('url(')?value.replace(/-?[\d.]+(?:e[+-]?\d+)?px/g,length=>unit(numeric(length)*scale)+'px'):value;
  }});
  const borderOf = (s, side) => ['none','hidden',undefined].includes(s['border'+side+'Style'])?0:numeric(s['border'+side+'Width']);
  // The url() layers of a background or mask, with the size, position and repeat that belong to each.
  function cssImages(s, kind) {
    const value=s[kind+'Image'];
    if(!value||!value.includes('url('))return [];
    const at=(name,index)=>{const list=splitCssList(String(s[kind+name]||''));return list[index%list.length];};
    return splitCssList(value).flatMap((layer,index)=>{
      const match=/^url\((["']?)([\s\S]*)\1\)$/.exec(layer)||/^(?:-webkit-)?image-set\(\s*url\((["']?)([\s\S]*?)\1\)/.exec(layer);
      return match&&at('Clip',index)!=='text'?[{index,src:match[2].replace(/\\(.)/g,'$1'),size:at('Size',index),position:at('Position',index),repeat:at('Repeat',index)}]:[];
    });
  }
  // The same for the gradients that are no fill of the box itself: those over a picture, over another gradient or over a part of the box.
  function gradientLayers(s, b) {
    if(!String(s.backgroundImage).includes('gradient('))return [];
    const layers=splitCssList(s.backgroundImage), own=ownGradient(s,b);
    const at=(name,index)=>{const list=splitCssList(String(s['background'+name]||''));return list[index%list.length];};
    return layers.flatMap((value,index)=>value.includes('gradient(')&&!(own&&index===layers.length-1)&&at('Clip',index)!=='text'
      ?[{index,value,size:at('Size',index),position:at('Position',index),repeat:at('Repeat',index),clip:at('Clip',index),origin:at('Origin',index)}]:[]);
  }
  const layered=(s, b)=>cssImages(s,'background').length+gradientLayers(s,b).length>0;
  const SVG_FILE=/^data:image\/svg|\.svg(?:[?#]|$)/i, RASTER_FILE=/^data:|\.(?:png|jpe?g|gif|webp|avif|bmp|ico)(?:[?#]|$)/i;
  // Chrome does not tell the type of a file from another site that hides it. The answer is then undefined.
  const isSvg=url=>{
    if(SVG_FILE.test(url))return true;
    const type=performance.getEntriesByName(url).map(entry=>entry.contentType).find(Boolean);
    return type?/^image\/svg/i.test(type):RASTER_FILE.test(url)?false:undefined;
  };
  // Only a picture that the page already loaded answers at once, so this adds no request.
  // For an SVG without width and height Chrome answers 150 x 150 or 300 x 150, which is not its size. The binding step has the file.
  function naturalSize(url) {
    if(isSvg(url)||typeof Image!=='function'||!(url.startsWith('data:')||mediaLoaded(url)))return null;
    const image=new Image();image.src=url;
    return image.complete&&image.naturalWidth?{width:image.naturalWidth,height:image.naturalHeight}:null;
  }
  function placeCssImage(layer, url, area, scale=1) {
    const size=layer.size||'auto', file=naturalSize(url), repeats=/^(?:repeat|repeat-x|repeat-y|round|space)/.test(layer.repeat||''), natural=file&&{width:file.width*scale,height:file.height*scale}, full={box:area,objectFit:size==='contain'?'contain':'cover',...(size==='cover'?{svgFit:'cover'}:{})};
    const [across,down=across]=({'repeat-x':'repeat no-repeat','repeat-y':'no-repeat repeat'}[layer.repeat]||layer.repeat||'').split(' ').map(word=>word==='repeat');
    // The binding step has the file of an SVG. It draws the copies.
    const repeat=across||down?{repeat:{area,across,down}}:{};
    const words=String(layer.position||'').split(/\s+(?![^()]*\))/), sides={left:'0%',top:'0%',right:'100%',bottom:'100%',center:'50%'};
    // "right 8px top 50%" counts from the named side; two plain values count from the top left.
    const [px,py='50%']=words.length===4?[0,2].map(i=>/right|bottom/.test(words[i])?'100% - '+words[i+1]:words[i+1]):words.map(word=>sides[word]||word);
    let w, h;
    if(size==='cover'||size==='contain'){
      if(px==='50%'&&py==='50%'&&!(repeats&&size==='contain'))return full;
      if(!natural)return {...full,cssPlacement:{width:null,height:null,fit:size,position:[px,py]},...repeat};
      const scale=Math[size==='cover'?'max':'min'](area.width/natural.width,area.height/natural.height);
      w=natural.width*scale;h=natural.height*scale;
    }else{
      const [first='auto',second='auto']=size.split(/\s+(?![^()]*\))/);
      w=first==='auto'?null:along(first,area.width);h=second==='auto'?null:along(second,area.height);
      // The binding step has the file and finishes the placement.
      if((w===null||h===null)&&!natural)return {...full,cssPlacement:{width:w,height:h,position:[px,py]},...repeat};
      if(w===null&&h===null){w=natural.width;h=natural.height;}
      else if(w===null)w=h*natural.width/natural.height;
      else if(h===null)h=w*natural.height/natural.width;
    }
    if(!(w>0&&h>0))return null;
    const at={x:along(px,area.width-w),y:along(py,area.height-h),width:w,height:h};
    if(repeats&&(at.x>1||at.y>1||at.x+w<area.width-1||at.y+h<area.height-1)){
      const spread=(start,step,room)=>{const first=start-Math.ceil(start/step)*step;return [first,room-first];};
      if(repeat.repeat)repeat.repeat.tile={x:round(area.x+at.x),y:round(area.y+at.y),width:round(w),height:round(h)};
      if(repeat.repeat&&!file)return {box:repeat.repeat.tile,objectFit:'cover',...repeat};
      if(file&&Math.abs(w/file.width-h/file.height)<.01*w/file.width&&(across||down)){
        if(across)[at.x,at.width]=spread(at.x,w,area.width);
        if(down)[at.y,at.height]=spread(at.y,h,area.height);
        return {box:{x:round(area.x+at.x),y:round(area.y+at.y),width:round(at.width),height:round(at.height)},objectFit:'tile',tileScale:w/file.width,...repeat};
      }
      limitations.add('repeated CSS background drawn once');
    }
    return {box:{x:round(area.x+at.x),y:round(area.y+at.y),width:round(w),height:round(h)},objectFit:'cover'};
  }
  // An icon mask shows its background color through the picture: the same result as a one-color picture.
  const maskIcon = s => cssImages(s,'mask').length===1&&splitCssList(s.maskImage).length===1&&!cssImages(s,'background').length&&!!color(s.backgroundColor);
  function pushGradient(id, path, s, b, padded, layer, rounded) {
    const boxes={'border-box':b,'padding-box':padded,'content-box':within(padded,...['Left','Top','Right','Bottom'].map(side=>numeric(s['padding'+side])))};
    const origin=boxes[layer.origin]||padded, clip=boxes[layer.clip]||b, [across='auto',down='auto']=/^(?:cover|contain)$/.test(layer.size||'')?[]:(layer.size||'').split(/\s+(?![^()]*\))/).filter(Boolean);
    const tile=placeCssImage({...layer,size:[across,down].map(size=>size==='auto'?'100%':size).join(' '),repeat:'no-repeat'},'',origin);
    if(tile&&(tile.box.x>=clip.x+clip.width||tile.box.y>=clip.y+clip.height||tile.box.x+tile.box.width<=clip.x||tile.box.y+tile.box.height<=clip.y)&&layer.repeat==='no-repeat')return;
    const whole=tile&&['x','y','width','height'].every(key=>Math.abs(tile.box[key]-origin[key])<.5), at=whole?clip:tile?.box;
    const [rowRepeat,columnRepeat=rowRepeat]=({'repeat-x':'repeat no-repeat','repeat-y':'no-repeat repeat'}[layer.repeat]||layer.repeat||'repeat').split(' ');
    const pattern=!whole&&at&&(rowRepeat!=='no-repeat'&&(at.x>clip.x+1||at.x+at.width<clip.x+clip.width-1)||columnRepeat!=='no-repeat'&&(at.y>clip.y+1||at.y+at.height<clip.y+clip.height-1));
    const fill=at&&!pattern&&boxGradient(s,layer.value,at);
    if(!fill){if(tile)limitations.add('background image or unsupported gradient');return;}
    if(at.x<clip.x-.5||at.y<clip.y-.5||at.x+at.width>clip.x+clip.width+.5||at.y+at.height>clip.y+clip.height+.5){
      push({id:id+'-clip',path,kind:'frame',name:'background',clipsContent:true,box:clip,paint:{}});path=[...path,id+'-clip'];
    }
    const inset=Math.max(clip.x-b.x,clip.y-b.y), smaller=size=>round(Math.max(0,size-inset));
    push({id,path,kind:'frame',name:'background',clipsContent:false,box:at,paint:{...fill,...(!whole||!rounded?{}:rounded.borderRadius?{borderRadius:smaller(rounded.borderRadius)}:rounded.cornerRadii?{cornerRadii:rounded.cornerRadii.map(smaller)}:rounded)}});
  }
  // `turn` is the CSS matrix of a turned box and the page point it turns around; `b` is then the box before the turn.
  function pushCssImages(id, path, s, b, rounded, turn=null) {
    const mask=maskIcon(s), kind=mask?'mask':'background';
    const edge=side=>borderOf(s,side);
    const area=mask?b:{x:round(b.x+edge('Left')),y:round(b.y+edge('Top')),width:round(b.width-edge('Left')-edge('Right')),height:round(b.height-edge('Top')-edge('Bottom'))};
    for(const layer of [...cssImages(s,kind),...(mask||turn?[]:gradientLayers(s,b))].sort((one,other)=>other.index-one.index)){
      if(layer.value){pushGradient(`${id}-background-${layer.index+1}`,path,s,b,area,layer,rounded);continue;}
      let url;
      try{url=new URL(layer.src,location.href).href;}catch(_){limitations.add('invalid CSS background media URL');continue;}
      const placed=placeCssImage(layer,url,area,s.drawnScale), itemId=`${id}-${kind}-${layer.index+1}`;
      if(!placed)continue;
      const {box:at,objectFit,cssPlacement,svgFit,tileScale,repeat}=placed;
      let owner=path;
      // A sprite sheet is larger than the box that shows one picture of it.
      if(cssPlacement||at.x<area.x-.5||at.y<area.y-.5||at.x+at.width>area.x+area.width+.5||at.y+at.height>area.y+area.height+.5){
        push({id:itemId+'-clip',path,kind:'frame',name:kind,clipsContent:true,box:turn?turnedBox(area,turn):area,paint:rounded||{}});
        owner=[...path,itemId+'-clip'];
      }
      let look=rounded&&['x','y','width','height'].every(key=>Math.abs(at[key]-area[key])<.5)?rounded:{};
      if(mask){
        const [solid,alpha]=opaque(color(s.backgroundColor));
        look={cssFilter:[{name:'brightness',value:0}],svgSilhouetteColor:solid,...(alpha<1?{opacity:alpha}:{})};
      }
      if(turn&&numeric1(s.opacity)<1)look={...look,opacity:(look.opacity??1)*numeric1(s.opacity)};
      mediaCandidate({id:itemId,path:[...owner],box:at,requestTarget:url,status:url.startsWith('data:')||mediaLoaded(url)?'loaded':'unloaded',mediaKind:kind,alt:'',objectFit,...(tileScale?{tileScale}:{}),...(cssPlacement?{cssPlacement}:{}),...(repeat?{repeat}:{}),...(svgFit?{svgFit}:{}),...(turn?{turn}:{}),paint:look,position:elements.length});
    }
  }
  const unseen=style=>['hidden','collapse'].includes(style.visibility);
  // The computed style of ::before or ::after, when it draws something.
  function pseudoStyle(el, which) {
    let ps;
    try{ps=getComputedStyle(el,which);}catch(_){return null;}
    if(!ps?.content||['none','normal'].includes(ps.content)||ps.display==='none'||unseen(ps)||Number(ps.opacity)===0)return null;
    const sum=(...sides)=>sides.reduce((total,side)=>total+borderOf(ps,side)+numeric(ps['padding'+side]),0);
    // Hover effects often wait with no width, no height or a scale of zero.
    const flat=!pseudoText(ps)&&(/^0(?:px)?$/.test(ps.width)&&!sum('Left','Right')||/^0(?:px)?$/.test(ps.height)&&!sum('Top','Bottom'));
    const [a,b,c,d]=/^matrix\(([^)]*)\)$/.exec(ps.transform||'')?.[1].split(',').map(Number)||[1,0,0,1];
    if(flat||Math.abs(a*d-b*c)<1e-6||/(?:^|\s)0(?:\s|$)/.test(ps.scale||''))return null;
    const border=['Top','Right','Bottom','Left'].some(side=>borderOf(ps,side)>0&&color(ps['border'+side+'Color']));
    return pseudoText(ps).trim()||/(?:^|\s)(?:url|counters?|attr)\(/.test(ps.content)||ps.quotes!=='none'&&/(?:^|\s)(?:open|close)-quote/.test(ps.content)||border||color(ps.backgroundColor)||cssImages(ps,'background').length||/gradient\(/.test(ps.backgroundImage||'')
      // The usual tick of a checkbox is only an inner shadow.
      ||el.tagName==='INPUT'&&splitCssList(ps.boxShadow||'').some(shadow=>textShadow({textShadow:shadow}))?ps:null;
  }
  const pseudoText = ps => [...(/^(?:"(?:[^"\\]|\\.)*"\s*)+/.exec(ps.content)?.[0]||'').matchAll(/"((?:[^"\\]|\\.)*)"/g)].map(match=>match[1]).join('').replace(/\\([0-9a-f]{1,6}) ?|\\(.)/gi,(_,code,plain)=>code?String.fromCodePoint(Number.parseInt(code,16)):plain);
  // The words of ::before or ::after with their counters and quotation marks, or null when they hold something else.
  function generatedText(ps, el, which) {
    const parts=ps.content.split(/ \/ (?=(?:"|attr\())/)[0].match(/"(?:[^"\\]|\\.)*"|counters?\((?:"(?:[^"\\]|\\.)*"|[^")])*\)|[\w-]+|\S/g)||[];
    let text='', depth=/-quote/.test(ps.content)?counted('').get(el)?.[which]||0:0;
    for(const part of parts){
      const counter=/^counter(s?)\(([\w-]+)(?:, ("(?:[^"\\]|\\.)*"))?(?:, ([\w-]+))?\)$/.exec(part), quote=/^(?:no-)?(open|close)-quote$/.exec(part);
      if(part[0]==='"')text+=pseudoText({content:part});
      else if(counter){
        const values=(counted(counter[2]).get(el)?.[which]||[0]).slice(counter[1]?0:-1).map(value=>counterText(counter[4]||'decimal',value));
        if(counter[2]==='list-item'||values.includes(null))return null;
        text+=values.join(counter[3]?pseudoText({content:counter[3]}):'');
      }else if(quote){
        if(quote[1]==='close')depth=Math.max(0,depth-1);
        const own=[...String(ps.quotes).matchAll(/"(?:[^"\\]|\\.)*"/g)].map(([mark])=>pseudoText({content:mark}));
        const marks=ps.quotes==='none'?['','']:own.length?own:[...({de:'„“‚‘',fr:'«»«»'}[el.parentElement?.closest('[lang]')?.lang.slice(0,2)]||'“”‘’')];
        if(!part.startsWith('no-'))text+=marks[Math.min(depth*2,marks.length-2)+(quote[1]==='open'?0:1)];
        if(quote[1]==='open')depth++;
      }else return null;
    }
    return text;
  }
  // The browser does not tell the value of a counter, so count as it does: in the order of the page, with a new count inside each reset.
  // Without a name, count the quotation marks that are open.
  const counts=new Map();
  function counted(name) {
    if(counts.has(name))return counts.get(name);
    let quotes=0;
    const values=new Map(), open=[], amount=(s,key)=>[...String(s[key]||'').matchAll(/([\w-]+) (-?\d+)/g)].findLast(row=>row[1]===name)?.[2];
    const step=(el,which,parent)=>{
      const s=getComputedStyle(el,which||undefined), reset=amount(s,'counterReset'), add=amount(s,'counterIncrement'), set=amount(s,'counterSet');
      if(s.display==='none'||which&&['none','normal'].includes(s.content))return false;
      if(reset){if(open.at(-1)?.parent===parent)open.pop();open.push({parent,value:Number(reset)});}
      if((add||set)&&!open.length)open.push({parent,value:0});
      if(add)open.at(-1).value+=Number(add);
      if(set)open.at(-1).value=Number(set);
      if(which)values.set(el,{...values.get(el),[which]:name?open.map(count=>count.value):quotes});
      if(which&&!name)for(const [,kind] of s.content.matchAll(/(open|close)-quote/g))quotes=Math.max(0,quotes+(kind==='open'?1:-1));
      return true;
    };
    const walk=(el,parent)=>{
      if(!step(el,'',parent))return;
      step(el,'::before',el);
      for(const child of el.children)walk(child,el);
      step(el,'::after',el);
      while(open.at(-1)?.parent===el)open.pop();
    };
    walk(document.documentElement,null);
    counts.set(name,values);
    return values;
  }
  // The page styles that switch off the real ::before and ::after while a copy stands in for one of them.
  const probeSheets = new Map(), PROBE = 'data-draftmaru-probe';
  function probeSheet(root) {
    if(probeSheets.has(root))return;
    const sheet=new CSSStyleSheet();
    sheet.replaceSync(['before','after'].map(side=>'['+PROBE+'="'+side+'"]:not(#\\#):not(#\\#)::'+side+'{content:none!important}').join('')
      // Without its opening mark, the marks inside a quotation would be those of the level above.
      +'['+PROBE+'="open-quote"]:not(#\\#):not(#\\#)::before{all:unset!important;content:no-open-quote!important}['+PROBE+'="control"]:not(#\\#):not(#\\#){display:none!important}');
    root.adoptedStyleSheets=[...root.adoptedStyleSheets,sheet];
    probeSheets.set(root,sheet);
  }
  // The browser tells the style of ::before and ::after, not their place. An element with the same style in the same spot gets the
  // same box in any layout, so measure that one and take it away at once. If the page moves meanwhile, the answer is worth nothing.
  function pushPseudo(el, which, s, id, path, context, exits) {
    const ps=pseudoStyle(el,which);
    if(!ps||facesAway(ps,null,el))return;
    const before=which==='::before', itemId=id+(before?'-before':'-after');
    const picture=/^url\(/.test(ps.content)?cssImages({backgroundImage:ps.content},'background')[0]:null;
    const text=picture?'':generatedText(ps,el,which);
    if(text===null){omit(itemId,'unsupported ::before or ::after content');return;}
    const saved=currentStack, probe=document.createElement('draftmaru-probe'), {scale}=scaleOf(el);
    // An input holds no other element, so meanwhile a box with its style stands in its place.
    const stand=el.tagName==='INPUT'?document.createElement('draftmaru-probe'):null;
    try{
      const turn=[ps.rotate,ps.scale].every(value=>!value||value==='none')?new DOMMatrix(ps.transform==='none'?'':ps.transform)
        :new DOMMatrix((ps.rotate==='none'?'':'rotate('+ps.rotate+') ')+(ps.scale==='none'?'':'scale('+ps.scale.split(' ').join(',')+') ')+(ps.transform==='none'?'':ps.transform));
      turn.e*=scale;turn.f*=scale;
      const matrix=[turn.a,turn.b,turn.c,turn.d,turn.e,turn.f], origin=ps.transformOrigin.split(' ').map(length=>numeric(length)*scale+'px').join(' ');
      if(stand){
        const own=getComputedStyle(el);
        for(const name of own)stand.style.setProperty(name,own.getPropertyValue(name),'important');
        for(const [name,value] of [['transition','none'],['animation','none'],...(own.display==='inline'?[['display','inline-block']]:[])])stand.style.setProperty(name,value,'important');
      }
      for(const name of ps)probe.style.setProperty(name,ps.getPropertyValue(name),'important');
      for(const [name,value] of [['transition','none'],['animation','none'],['transform','none'],['rotate','none'],['scale','none'],...(picture?[]:[['content','normal']])])
        probe.style.setProperty(name,value,'important');
      if(text)probe.textContent=text;
      const root=stand||el.shadowRoot||el, near=before?root.firstElementChild:root.lastElementChild;
      const place=()=>[el,near].flatMap(item=>{const r=item?.getBoundingClientRect();return r?[r.x,r.y,r.width,r.height]:[];}).concat(near?['Top','Right','Bottom','Left'].map(side=>numeric(getComputedStyle(near)['margin'+side])):[]), was=place();
      const moved=()=>place().some((value,index)=>Math.abs(value-was[index])>.5);
      probeSheet(el.getRootNode());
      if(stand)el.before(stand);
      el.setAttribute(PROBE,stand?'control':before&&/(?:^|\s)open-quote/.test(ps.content)?'open-quote':which.slice(2));
      root[before?'prepend':'append'](probe);
      const now=stand?.getBoundingClientRect(), shift=stand?[was[0]-now.x,was[1]-now.y]:[0,0];
      if(stand&&Math.abs(now.width-was[2])+Math.abs(now.height-was[3])>.5){omit(itemId,'::before or ::after position is unknown');return;}
      // A rule for the first or last child can react to the copy. A box out of the flow has the same place at the other end.
      if(!stand&&['absolute','fixed'].includes(ps.position)&&moved())root[before?'append':'prepend'](probe);
      const r=probe.getBoundingClientRect(), b=box(r), style=shadowAsFill(drawnStyle(getComputedStyle(probe),scale),b);
      b.x=round(b.x+shift[0]);b.y=round(b.y+shift[1]);
      if(!stand&&moved()){omit(itemId,'::before or ::after position is unknown');return;}
      if(!(b.width>0&&b.height>0)){
        // These show their own ::before, but no child element.
        if(['select','textarea','img','video','progress','meter'].includes(el.tagName.toLowerCase()))omit(itemId,'::before or ::after position is unknown');
        return;
      }
      ({path,context}=leave(exits,style.position,b)||{path,context});
      const behind=hostBehind(style,s,context);
      if(behind)({item:{path},context}=behind);
      currentStack=stackKey(style,s,context).key;
      const shape=!picture&&!text.trim()&&polygonShape(style,b);
      // One pixel or less is text for screen readers.
      if(b.width>1&&b.height>1&&intersects({...b,x:b.x+turn.e,y:b.y+turn.f}))nameEffects(style,text,text,!!shape);
      if(turn.is2D&&!turn.isIdentity&&(turn.b||turn.c||turn.a!==1||turn.d!==1)||cssTriangle(style,b)){
        pushTurnedBox(itemId,path,picture?{backgroundImage:style.content,backgroundSize:'100% 100%',opacity:style.opacity}:style,b.x,b.y,b.width,b.height,matrix,origin,!!text.trim());return;
      }
      b.x=round(b.x+turn.e);b.y=round(b.y+turn.f);
      if(!intersects(b))return;
      if(shape){push({id:itemId,path,kind:'vector',box:b,...(numeric1(style.opacity)<1?{paint:{opacity:numeric1(style.opacity)}}:{}),svg:shape});return;}
      const icon=maskIcon(style), p=paint(style,false,b,false,icon);
      if(icon)delete p.background;
      let inner=path;
      const cuts=style.display!=='inline'&&[style.overflowX,style.overflowY].every(value=>['hidden','clip','auto','scroll'].includes(value))&&!!(picture||text.trim());
      pushOval(itemId,path,b,p);
      if(cuts)ovalMask(p,b);
      if(cuts||Object.keys(p).length){push({id:itemId,path,kind:'frame',name:which.slice(2),clipsContent:cuts,box:b,paint:p});inner=[...path,itemId];}
      if(layered(style,b)||icon)pushCssImages(itemId,inner,style,b,pictureCorners(p,b));
      if(picture)pushCssImages(itemId,inner,{backgroundImage:style.content,backgroundSize:'100% 100%'},b,null);
      if(text.trim()){
        const first=elements.length, firstCanvas=canvases.length;
        textRuns(probe.firstChild,style,itemId,inner);
        for(const item of [...elements.slice(first),...canvases.slice(firstCanvas)]){item.box.x=round(item.box.x+turn.e+shift[0]);item.box.y=round(item.box.y+turn.f+shift[1]);}
      }
    }catch(error){
      omit(itemId,'::before or ::after position is unknown');
    }finally{
      probe.remove();stand?.remove();el.removeAttribute(PROBE);currentStack=saved;
    }
  }
  // A plain box that clip-path:polygon() cuts, such as the tick of a checkbox, is one shape.
  function polygonShape(s, b) {
    const points=/^polygon\((?:(evenodd|nonzero), ?)?(.*)\)$/.exec(s.clipPath||''), fill=color(s.backgroundColor);
    if(!points||!fill||s.backgroundImage!=='none')return null;
    const [solid,alpha]=opaque(fill), at=splitCssList(points[2]).map(point=>(([x,y])=>unit(along(x,b.width))+','+unit(along(y,b.height)))(point.match(/(?:[^\s()]|\([^)]*\))+/g))).join(' ');
    return '<svg viewBox="0 0 '+b.width+' '+b.height+'" width="'+b.width+'" height="'+b.height+'" xmlns="http://www.w3.org/2000/svg"><polygon points="'+at+'" fill="'+solid+'"'+(alpha<1?' fill-opacity="'+unit(alpha)+'"':'')+(points[1]==='evenodd'?' fill-rule="evenodd"':'')+'/></svg>';
  }
  // The number of a list item, or null when the page counts in a way of its own.
  function ordinal(li) {
    const list=li.parentElement, tag=list?.tagName, own=getComputedStyle(li), item=/(?:^|\s)list-item\b/;
    if(!['OL','UL','MENU'].includes(tag)||[own.counterIncrement,own.counterSet,own.counterReset,getComputedStyle(list).counterReset].some(value=>item.test(value||'')&&value!=='list-item 0'))return null;
    const items=[...list.children].filter(child=>/\blist-item$/.test(getComputedStyle(child).display)), step=tag==='OL'&&list.reversed?-1:1;
    let value=(tag!=='OL'?1:list.hasAttribute('start')?list.start:step<0?items.length:1)-step;
    for(const child of items){
      const set=child.tagName==='LI'&&child.hasAttribute('value')?Number.parseInt(child.getAttribute('value'),10):NaN;
      value=Number.isNaN(set)?value+step:set;
      if(child===li)return value;
    }
  }
  function counterText(type, value) {
    const letters=first=>{let text='';for(let left=value;left>0;left=Math.floor((left-1)/26))text=String.fromCharCode(first+(left-1)%26)+text;return text;};
    const roman=()=>{let text='',left=value;for(const [size,sign] of [[1000,'m'],[900,'cm'],[500,'d'],[400,'cd'],[100,'c'],[90,'xc'],[50,'l'],[40,'xl'],[10,'x'],[9,'ix'],[5,'v'],[4,'iv'],[1,'i']])for(;left>=size;left-=size)text+=sign;return text;};
    if(type==='decimal')return String(value);
    if(type==='decimal-leading-zero')return (value<0?'-':'')+String(Math.abs(value)).padStart(2,'0');
    if(value<1||value>3999)return /^(?:lower|upper)-(?:alpha|latin|roman)$/.test(type)?String(value):null;
    return ({'lower-alpha':()=>letters(97),'lower-latin':()=>letters(97),'upper-alpha':()=>letters(65),'upper-latin':()=>letters(65),'lower-roman':roman,'upper-roman':()=>roman().toUpperCase()})[type]?.()??null;
  }
  // No API tells where the bullet, number or triangle of a list item is. These are the rules of Chromium's list marker layout.
  function pushMarker(el, s, id, path, b) {
    const type=s.listStyleType, {scale}=scaleOf(el), ms=drawnStyle(getComputedStyle(el,'::marker'),scale), content=ms.content||'normal', inside=s.listStylePosition==='inside';
    const image=!['none','',undefined].includes(s.listStyleImage), written=/^(?:"(?:[^"\\]|\\.)*"\s*)+$/.test(content);
    if(content==='none'||content==='normal'&&!image&&['none','',undefined].includes(type)||written&&!pseudoText(ms))return;
    const unknown=()=>{limitations.add('list bullets and numbers');};
    if(s.display.startsWith('inline')||content!=='normal'&&!written||numeric(ms.letterSpacing)||Math.abs(b.width-(el.offsetWidth??b.width/scale)*scale)>1)return unknown();
    const outOfFlow=item=>{for(;item&&item!==el;item=item.parentElement){const own=getComputedStyle(item);if(['absolute','fixed'].includes(own.position)||!['none','',undefined].includes(own.float))return true;}return false;};
    const walker=document.createTreeWalker?.(el,4);let node=walker?.nextNode();
    while(node&&!(node.textContent.trim()&&node.parentElement.checkVisibility?.()!==false&&!outOfFlow(node.parentElement)))node=walker.nextNode();
    if(!node||image||s.direction==='rtl'||(s.writingMode||'horizontal-tb')!=='horizontal-tb'||inside&&!['start','left'].includes(s.textAlign)||!ruler&&!(ruler=document.createElement('canvas').getContext?.('2d')))return unknown();
    const range=document.createRange();range.selectNodeContents(node);
    const line=[...range.getClientRects()].find(rect=>rect.width>0&&rect.height>0), rise=style=>{ruler.font=canvasFont(style);return ruler.measureText('x').fontBoundingBoxAscent;};
    const at=line&&box(line), left=b.x+(inside?borderOf(s,'Left')+numeric(s.paddingLeft):0), top=b.y+borderOf(s,'Top')+numeric(s.paddingTop);
    if(!at||at.y-top>numeric(s.lineHeight,numeric(s.fontSize,16)*1.2)*1.5)return unknown();
    const baseline=at.y+rise(drawnStyle(getComputedStyle(node.parentElement),scaleOf(node.parentElement).scale)), ascent=Math.round(rise(ms)), size=numeric(ms.fontSize,16), ink=color(ms.color), third=Math.trunc(ascent*2/3);
    if(!ink)return;
    const itemId=id+'-marker', triangle={'disclosure-closed':'0,0 .86,.5 0,1','disclosure-open':'0,.07 .5,.93 1,.07'}[type];
    if(!written&&triangle){
      const side=round(size*.66);
      if(!inside||at.x<left+side)return unknown();
      const [solid,alpha]=opaque(ink), points=triangle.split(' ').map(point=>point.split(',').map(value=>round(value*side)).join(',')).join(' ');
      const place={x:round(left),y:round(baseline-side),width:side,height:side};
      if(intersects(place))push({id:itemId,path,kind:'vector',box:place,...(alpha<1?{paint:{opacity:alpha}}:{}),svg:'<svg viewBox="0 0 '+side+' '+side+'" width="'+side+'" height="'+side+'" xmlns="http://www.w3.org/2000/svg"><polygon points="'+points+'" fill="'+solid+'"/></svg>'},markers);
      return;
    }
    if(!written&&['disc','circle','square'].includes(type)){
      const side=Math.trunc((third+1)/2), place={x:round(inside?left:left-third-7),y:round(baseline-ascent+Math.trunc(3*(ascent-third)/2)),width:side,height:side};
      if(inside&&at.x<left+side)return unknown();
      if(type==='circle'){place.x-=.5;place.y-=.5;place.width++;place.height++;}
      if(intersects(place))push({id:itemId,path,kind:'frame',name:'marker',clipsContent:false,box:place,paint:type==='circle'?{borderColor:ink,borderWidth:1,borderRadius:round(place.width/2)}:{background:ink,...(type==='disc'?{borderRadius:round(side/2)}:{})}},markers);
      return;
    }
    const value=written?null:ordinal(el), count=value===null?null:counterText(type,value), text=written?pseudoText(ms):/^"/.test(type)?pseudoText({content:type}):count===null?null:count+'. ';
    if(inside||!text)return unknown();
    ruler.font=canvasFont(ms);
    const place={x:round(left-ruler.measureText(text).width),y:round(baseline-rise(ms)),width:round(ruler.measureText(text.trimEnd()).width),height:0};
    const measured=ruler.measureText(text);place.height=round(measured.fontBoundingBoxAscent+measured.fontBoundingBoxDescent);
    if(text.trim()&&place.width>0&&intersects(place))push({id:itemId,path,kind:'text',box:place,text:{...typography(ms,text.trimEnd()),textAlignHorizontal:'left'}},markers);
  }
  // An empty box whose borders meet in the middle: the usual way to draw a small triangle.
  function cssTriangle(s, b) {
    const sides=['Top','Right','Bottom','Left'].map(side=>borderOf(s,side)), [t,r,m,l]=sides;
    return sides.filter(size=>size>0).length>1&&!numeric(s.borderTopLeftRadius)&&(b.width-l-r<=.5||b.height-t-m<=.5)
      &&['Top','Right','Bottom','Left'].some((side,index)=>sides[index]>0&&!color(s['border'+side+'Color']));
  }
  function turnedBox(area, {matrix:[a,b,c,d,e,f],pivot:[ox,oy]}) {
    const xs=[], ys=[];
    for(const px of [area.x-ox,area.x+area.width-ox])for(const py of [area.y-oy,area.y+area.height-oy]){xs.push(a*px+c*py+e+ox);ys.push(b*px+d*py+f+oy);}
    const x=Math.min(...xs), y=Math.min(...ys);
    return {x:round(x),y:round(y),width:round(Math.max(...xs)-x),height:round(Math.max(...ys)-y)};
  }
  // Arrows, ticks and menu bars drawn with a turned box and its borders have no upright box to measure: draw them as one vector.
  function pushTurnedBox(id, path, ps, x, y, w, h, [a,b,c,d,e,f], origin, hasText) {
    const [ox,oy]=String(origin||'').split(' ').map(value=>numeric(value)), icon=maskIcon(ps);
    if(hasText||icon||cssImages(ps,'background').length){
      const area={x,y,width:w,height:h}, turn={matrix:[a,b,c,d,e,f],pivot:[x+ox,y+oy]};
      if(hasText||!icon&&color(ps.backgroundColor)||['Top','Right','Bottom','Left'].some(side=>borderOf(ps,side)>0&&color(ps['border'+side+'Color'])))omit(id,'transformed ::before or ::after content');
      else if(intersects(turnedBox(area,turn)))pushCssImages(id,path,ps,area,null,turn);
      return;
    }
    const point=(px,py)=>[a*(px-ox)+c*(py-oy)+e+ox,b*(px-ox)+d*(py-oy)+f+oy];
    const corners=[point(0,0),point(w,0),point(0,h),point(w,h)], left=Math.min(...corners.map(p=>p[0])), top=Math.min(...corners.map(p=>p[1]));
    const at={x:round(x+left),y:round(y+top),width:round(Math.max(...corners.map(p=>p[0]))-left),height:round(Math.max(...corners.map(p=>p[1]))-top)};
    if(!intersects(at))return;
    const [t,r,l,m]=['Top','Right','Left','Bottom'].map(side=>borderOf(ps,side)), rect=(css,px,py,pw,ph)=>{
      const hex=color(css);
      if(!hex||!(pw>0&&ph>0))return '';
      const [solid,alpha]=opaque(hex);
      return '<rect x="'+unit(px)+'" y="'+unit(py)+'" width="'+unit(pw)+'" height="'+unit(ph)+'" fill="'+solid+'"'+(alpha<1?' fill-opacity="'+unit(alpha)+'"':'')+'/>';
    };
    // Borders of different colors meet at a slant, which is what turns an empty box into a triangle.
    const side=(css,...points)=>{
      const hex=color(css);
      if(!hex)return '';
      const [solid,alpha]=opaque(hex);
      return '<polygon points="'+points.map(point=>point.map(unit).join(',')).join(' ')+'" fill="'+solid+'"'+(alpha<1?' fill-opacity="'+unit(alpha)+'"':'')+'/>';
    };
    const drawn=[[t,ps.borderTopColor],[r,ps.borderRightColor],[m,ps.borderBottomColor],[l,ps.borderLeftColor]].filter(([size])=>size>0).map(([,css])=>color(css));
    const borders=new Set(drawn).size>1
      ?(t>0?side(ps.borderTopColor,[0,0],[w,0],[w-r,t],[l,t]):'')+(r>0?side(ps.borderRightColor,[w,0],[w,h],[w-r,h-m],[w-r,t]):'')
        +(m>0?side(ps.borderBottomColor,[0,h],[w,h],[w-r,h-m],[l,h-m]):'')+(l>0?side(ps.borderLeftColor,[0,0],[0,h],[l,h-m],[l,t]):'')
      :rect(ps.borderTopColor,0,0,w,t)+rect(ps.borderRightColor,w-r,0,r,h)+rect(ps.borderBottomColor,0,h-m,w,m)+rect(ps.borderLeftColor,0,0,l,h);
    const body=rect(ps.backgroundColor,0,0,w,h)+borders;
    if(!body){if(/gradient\(/.test(ps.backgroundImage||''))omit(id,'transformed ::before or ::after content');return;}
    const [mx,my]=point(0,0);
    push({id,path,kind:'vector',box:at,...(numeric1(ps.opacity)<1?{paint:{opacity:numeric1(ps.opacity)}}:{}),svg:'<svg viewBox="0 0 '+at.width+' '+at.height+'" width="'+at.width+'" height="'+at.height
      +'" xmlns="http://www.w3.org/2000/svg"><g transform="matrix('+[a,b,c,d,mx-left,my-top].map(unit).join(' ')+')">'+body+'</g></svg>'});
  }
  // A real empty element turned with CSS, or a triangle made of borders. The browser tells only the upright box around it.
  function turnedLeaf(el, s, id, path, b) {
    const w=el.offsetWidth, h=el.offsetHeight, turn=pageTurn(el,b), pictures=cssImages(s,'background').length||maskIcon(s);
    if(!(w>0&&h>0)||(!turn?pictures||!cssTriangle(s,{width:w,height:h}):!pictures&&(numeric(s.borderTopLeftRadius)>0||s.backgroundImage!=='none')||s.boxShadow!=='none'))return false;
    if(pictures&&(!maskIcon(s)&&color(s.backgroundColor)||['Top','Right','Bottom','Left'].some(side=>borderOf(s,side)>0&&color(s['border'+side+'Color']))))return false;
    // A scaled parent changes the box but not these numbers.
    pushTurnedBox(id,path,s,b.x+(b.width-w)/2,b.y+(b.height-h)/2,w,h,turn?.matrix||[b.width/w,0,0,b.width/w,0,0],w/2+'px '+h/2+'px',false);
    return true;
  }
  // A WebGL canvas gives an empty picture once the browser has shown its frame.
  function emptyWebGl(canvas, picture) {
    const empty=document.createElement?.('canvas');
    if(!empty)return false;
    empty.width=canvas.width;empty.height=canvas.height;
    return empty.toDataURL('image/png')===picture&&!canvas.getContext('2d');
  }
  function drawsIcon(el) {
    const own=node=>{
      const s=getComputedStyle(node);
      return !!(node.shadowRoot||maskIcon(s)||layered(s,box(node.getBoundingClientRect()))||pseudoStyle(node,'::before')||pseudoStyle(node,'::after')
        ||(!node.children.length&&iconGlyph(s,node.textContent)));
    };
    return [el,...(el.querySelectorAll?.('*')||[])].some(own);
  }
  // Where the browser cuts text off with "…": lines that are too long, or all lines below the last one of a line clamp.
  const cutTexts=new Map();
  function cutText(el) {
    let block=el;
    while(block&&['inline','contents'].includes(getComputedStyle(block).display))block=block.parentElement;
    if(!block||cutTexts.has(block))return cutTexts.get(block)||null;
    const s=getComputedStyle(block), clamp=Number(s.webkitLineClamp)>0&&s.overflowY!=='visible'&&block.scrollHeight>block.clientHeight+1;
    let cut=null;
    if(clamp||s.textOverflow==='ellipsis'&&s.overflowX!=='visible'&&block.scrollWidth>block.clientWidth){
      if(s.direction==='rtl')limitations.add('text cut off with an ellipsis');
      else{
        const own=drawnStyle(s,scaleOf(block).scale), b=box(block.getBoundingClientRect()), range=document.createRange();range.selectNodeContents(block);
        const right=b.x+b.width-borderOf(own,'Right')-numeric(own.paddingRight), bottom=b.y+b.height-borderOf(own,'Bottom')-numeric(own.paddingBottom);
        cut={clamp,right,bottom,lines:clamp?[]:[...range.getClientRects()].map(box).filter(line=>line.x+line.width>right+.5)};
      }
    }
    cutTexts.set(block,cut);
    return cut;
  }
  function textRuns(node, style, id, path) {
    const text=node.textContent;
    if(!text.trim()||!ink(style,node.parentElement))return;
    const range=document.createRange(); range.selectNodeContents(node);
    const runs=Array.from(range.getClientRects()).filter(r=>r.width>0&&r.height>0);
    if(!runs.some(r=>intersects(box(r))))return;
    if(iconGlyph(style,text)&&runs.every(r=>Math.abs(r.y-runs[0].y)<1)){pushGlyph(id+'-glyph',path,box(runs[0]),style,text.trim());return;}
    // Browser line boxes supply the wrap positions. Group adjacent characters on
    // the same baseline so inline links, weights and wrapped runs stay editable.
    let segment, serial=0, lastEnd;
    const preserved=/^(pre|pre-wrap|break-spaces)$/.test(style.whiteSpace)
      || /^(preserve|break-spaces)$/.test(style.whiteSpaceCollapse);
    // Figma has tab stops of its own, so a tab becomes as many spaces as it is wide.
    const spaces=tab=>{if(canMeasure())ruler.font=canvasFont(style);return ' '.repeat(Math.max(1,Math.round(canMeasure()?tab.width/(ruler.measureText(' ').width+numeric(style.letterSpacing)):numeric(style.tabSize,8))));};
    function finish(){
      if(!segment)return;
      const value=preserved?segment.characters.replace(/[\r\n]+/g,'').replace(/\u00a0/g,' '):segment.characters.replace(/\s+/g,' ');
      if(value.trim() && intersects(segment.box)){
        const run=typography(style,value,node.parentElement,node.assignedSlot||node.parentElement,segment.box,style.textTransform==='capitalize'&&midWord(node,segment.start??Math.max(0,text.indexOf(segment.characters))));
        // Range rects have no width for a collapsed wrap separator. Record only the
        // boundary, never the hidden text, so native layout need not guess at CJK breaks.
        if(lastEnd!==undefined){
          const gap=text.slice(lastEnd,segment.start);
          run.breakBefore=preserved || /[\r\n]/.test(gap) ? 'hard'
            : /^[ \t]+$/.test(gap) ? 'space' : 'none';
        }
        push({id:id+'-t'+(++serial),path,kind:'text',box:segment.box,text:run});
        lastEnd=segment.end;
      }
      segment=null;
    }
    // Turned letters read as one line. Upright ones, as in Japanese, stand in columns that only single letters can keep.
    const upright=style.textOrientation==='upright'||/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u.test(text);
    const whole=vertical(style)&&!upright&&box(range.getBoundingClientRect());
    const cut=!vertical(style)&&node.parentElement&&!node.parentElement.ownerSVGElement?cutText(node.parentElement):null;
    if(cut&&canMeasure())ruler.font=canvasFont(style);
    const dots=cut&&canMeasure()?ruler.measureText('…').width:0;
    // Takes the last letters away until "…" fits.
    const cutOff=()=>{
      while(segment.ends.length&&segment.ends.at(-1).right>cut.right-dots+.5)segment.characters=segment.characters.slice(0,segment.ends.pop().from);
      segment.characters=segment.characters.trimEnd()+'…';
      segment.box.width=round(Math.max(0,(segment.ends.at(-1)?.right??segment.box.x)-segment.box.x)+dots);
      finish();
    };
    if(whole||!cut&&runs.length===1&&!(preserved&&text.includes('\t'))){
      // The browser gives no width to the spaces around the text of a block. In Figma they would push the text and carry its underline.
      const drawn=(from,to)=>{range.setStart(node,from);range.setEnd(node,to);return [...range.getClientRects()].some(r=>r.width>0);};
      const lead=text.length-text.trimStart().length, tail=text.trimEnd().length;
      segment={characters:text.slice(lead&&!drawn(0,lead)?lead:0,tail<text.length&&!drawn(tail,text.length)?tail:text.length),box:whole||box(runs[0])}; finish(); return;
    }
    for(let i=0;i<text.length;){
      const len=text.codePointAt(i)>65535?2:1;
      range.setStart(node,i); range.setEnd(node,i+len);
      // The letter after an automatic hyphen also has the rectangle of that hyphen, on the line before.
      const rects=[...range.getClientRects()].filter(rect=>rect.width>0&&rect.height>0), split=rects.length===2&&rects[1].y-rects[0].y>1;
      if(split&&segment)segment.characters=segment.characters.replace(/\u00ad$/,'')+'-';
      const r=box(split?rects[1]:range.getBoundingClientRect()); i+=len;
      if(!r.width||!r.height)continue;
      const ch=preserved&&text[i-1]==='\t'?spaces(r):text.slice(i-len,i), middle=r.y+r.height/2;
      if(cut?.clamp&&middle>cut.bottom){if(segment)cutOff();return;}
      if(cut&&r.x+r.width>cut.right-dots+.5&&cut.lines.some(line=>middle>line.y&&middle<line.y+line.height)){
        if(!segment&&r.x<=cut.right-dots+.5)segment={characters:'',box:{...r,width:0},start:i-len,end:i,ends:[]};
        if(segment)cutOff();
        continue;
      }
      if(!segment||Math.abs(r.y-segment.box.y)>1||r.x>segment.box.x+segment.box.width+1){
        finish();segment={characters:ch,box:r,start:i-len,end:i,ends:[{from:0,right:r.x+r.width}]};
      }else{
        segment.ends.push({from:segment.characters.length,right:r.x+r.width});
        segment.characters+=ch; segment.end=i;
        const end=Math.max(segment.box.x+segment.box.width,r.x+r.width);
        segment.box.x=Math.min(segment.box.x,r.x); segment.box.width=round(end-segment.box.x);
      }
    }
    finish();
  }
  function patternImages(el, id, path) {
    // Only an exact single-tile PNG fill (the Figma SVG export form) maps one-to-one onto a native image fill.
    const shapes=Array.from(el.querySelectorAll?.('circle,rect,ellipse,path,polygon,polyline')||[])
      .filter(shape=>/^url\(/.test(getComputedStyle(shape).fill||''));
    if(!shapes.length)return null;
    const fail=reason=>({reason});
    const attr=(node,name)=>node.getAttribute(name);
    const near=(a,c,tolerance=.001)=>Math.abs(a-c)<=tolerance;
    if(numeric1(getComputedStyle(el).opacity)<1)return fail('SVG with a pattern image has partial opacity');
    const drawables=Array.from(el.querySelectorAll('circle,rect,ellipse,path,polygon,polyline,line,text,image,use,foreignObject'))
      .filter(node=>!node.closest?.('defs,pattern,clipPath,mask,symbol,marker'));
    const images=[];
    for(const [index,shape] of shapes.entries()){
      const cs=getComputedStyle(shape),tag=shape.tagName.toLowerCase();
      if(!['rect','circle','ellipse'].includes(tag))return fail('SVG pattern shape is not a rectangle or circle');
      const ref=/^url\(["']?#([^"')]+)["']?\)$/.exec(cs.fill)?.[1];
      const pattern=ref&&document.getElementById?.(ref);
      if(!pattern||pattern.tagName.toLowerCase()!=='pattern'||pattern.children.length!==1)return fail('SVG paint server is not an embedded PNG pattern');
      // The single tile must coincide with the shape's bounding box: unit tile in bounding-box units, or the exact box in user space.
      const units=attr(pattern,'patternUnits')||'objectBoundingBox',contentUnits=attr(pattern,'patternContentUnits')||'userSpaceOnUse';
      const tile=['x','y','width','height'].map(name=>numeric(attr(pattern,name)));
      const bb=shape.getBBox?.();
      const exactTile=units==='objectBoundingBox'?tile.every((value,i)=>value===[0,0,1,1][i])
        :units==='userSpaceOnUse'&&!!bb&&tile.every((value,i)=>near(value,[bb.x,bb.y,bb.width,bb.height][i],.5));
      if(!exactTile||!['objectBoundingBox','userSpaceOnUse'].includes(contentUnits)
          ||attr(pattern,'patternTransform')||attr(pattern,'viewBox')||attr(pattern,'href')||attr(pattern,'xlink:href'))
        return fail('SVG pattern does not fill its shape once (tiled or offset)');
      const target=contentUnits==='objectBoundingBox'?[1,1]:units==='objectBoundingBox'?[bb?.width,bb?.height]:[tile[2],tile[3]];
      if(cs.stroke&&cs.stroke!=='none'&&numeric(cs.strokeWidth)>0)return fail('SVG pattern shape has a stroke');
      for(let node=shape;node&&node!==el;node=node.parentNode){
        const ns=getComputedStyle(node);
        if(attr(node,'transform')||(ns.transform&&ns.transform!=='none'))return fail('SVG pattern shape is transformed');
        if(numeric1(ns.opacity)<1||numeric1(ns.fillOpacity)<1)return fail('SVG pattern shape has partial opacity');
        if([ns.clipPath,ns.mask,ns.maskImage,ns.filter].some(value=>value&&value!=='none'))return fail('SVG pattern shape is clipped, masked or filtered');
      }
      let image=pattern.children[0],sx=1,sy=1;
      const href=node=>attr(node,'href')||attr(node,'xlink:href')||'';
      if(image.tagName.toLowerCase()==='use'){
        const scale=/^\s*scale\(\s*([\d.eE+-]+)(?:[\s,]+([\d.eE+-]+))?\s*\)\s*$/.exec(attr(image,'transform')||'scale(1)');
        if(!scale||numeric(attr(image,'x'))!==0||numeric(attr(image,'y'))!==0)return fail('SVG pattern image does not fill its tile once');
        [sx,sy]=[Number(scale[1]),Number(scale[2]??scale[1])];
        const target=href(image);image=target.startsWith('#')?document.getElementById(target.slice(1)):null;
      }
      if(!image||image.tagName.toLowerCase()!=='image')return fail('SVG paint server is not an embedded PNG pattern');
      if(attr(image,'transform')||numeric(attr(image,'x'))!==0||numeric(attr(image,'y'))!==0
          ||!near(numeric(attr(image,'width'))*sx,target[0],.001*target[0])||!near(numeric(attr(image,'height'))*sy,target[1],.001*target[1]))
        return fail('SVG pattern image does not fill its tile once');
      const data=href(image),prefix='data:image/png;base64,';
      if(!data.startsWith(prefix))return fail('SVG pattern image is not an embedded PNG');
      if(data.length-prefix.length>4*Math.ceil(8_000_000/3))return fail('SVG pattern PNG exceeds the 8 MB asset limit');
      let header;
      try{header=atob(data.slice(prefix.length,prefix.length+44));}catch(_){return fail('SVG pattern image is not an embedded PNG');}
      if(!header.startsWith('\x89PNG\r\n\x1a\n')||header.slice(12,16)!=='IHDR')return fail('SVG pattern image is not an embedded PNG');
      const dimension=offset=>[0,1,2,3].reduce((value,i)=>value*256+header.charCodeAt(offset+i),0);
      const pixels={width:dimension(16),height:dimension(20)};
      const shapeBox=box(shape.getBoundingClientRect());
      // Pattern content stretches to the shape; a native fill matches only when both aspects agree.
      const aspect=pixels.width/pixels.height;
      if(!pixels.width||!pixels.height||!near(shapeBox.width/shapeBox.height,aspect,.01*aspect)
          ||(attr(image,'preserveAspectRatio')!=='none'&&!near(numeric(attr(image,'width'))/numeric(attr(image,'height')),aspect,.01*aspect)))
        return fail('SVG pattern image aspect differs from its shape');
      let radius=0;
      if(tag==='rect'){
        const user=shape.getBBox?.().width,scale=user?shapeBox.width/user:1;
        const rx=numeric(cs.rx),ry=cs.ry==='auto'?rx:numeric(cs.ry);
        if(!near(rx,ry,.01))return fail('SVG pattern shape has elliptical corners');
        radius=rx*scale;
      }else{
        if(!near(shapeBox.width,shapeBox.height,.5))return fail('SVG pattern shape is not a rectangle or circle');
        radius=shapeBox.width/2;
      }
      images.push({shape,candidate:{id:id+'-pattern-'+(index+1),path:[...path],box:shapeBox,objectFit:'cover',sourceRole:'svg-pattern-image',
        paint:radius>0?{borderRadius:round(Math.min(radius,shapeBox.width/2,shapeBox.height/2))}:{},
        canvas:{...pixels,devicePixelRatio:typeof devicePixelRatio==='number'?devicePixelRatio:1,
          pixelRatioX:shapeBox.width?pixels.width/shapeBox.width:null,pixelRatioY:shapeBox.height?pixels.height/shapeBox.height:null,
          captureMode:'svg-pattern-image',status:'captured',mimeType:'image/png',dataUrl:data}}});
    }
    // The rest of the SVG becomes one vector below the images, so nothing may paint after a pattern shape.
    if(drawables.slice(drawables.indexOf(shapes[0])).some(node=>!shapes.includes(node)))return fail('SVG content paints after the pattern image');
    return {images};
  }
  const within=(b,left,top,right,bottom)=>({x:round(b.x+left),y:round(b.y+top),width:round(b.width-left-right),height:round(b.height-top-bottom)});
  // CSS draws a shadow around the box. Figma gives an empty frame's shadow to the icons and text inside it.
  // A shadow without blur is a line or an outline, so it becomes the border of an empty frame of its own.
  function pushShadows(id, path, b, p) {
    if(!p.effects||p.background||p.radialGradient||p.linearGradient)return;
    const kept=[];let line=0;
    // The first shadow in CSS lies on top.
    for(const effect of [...p.effects].reverse()){
      if(!effect.type.endsWith('_SHADOW')){kept.push(effect);continue;}
      if(/^#.{6}00$/.test(effect.color))continue;
      const inset=effect.type==='INNER_SHADOW', way=inset?1:-1, side=offset=>round(Math.max(0,effect.spread+offset));
      const sides={top:side(way*effect.y),right:side(-way*effect.x),bottom:side(-way*effect.y),left:side(way*effect.x)}, sizes=Object.values(sides);
      if(effect.blur||Math.max(...sizes)>32){limitations.add('shadow of a transparent box');continue;}
      if(!Math.max(...sizes))continue;
      const lineOn=name=>p.borderWidth||p.borderSides?.[name]||0;
      const place=inset?within(b,lineOn('left'),lineOn('top'),lineOn('right'),lineOn('bottom')):{x:round(b.x-sides.left),y:round(b.y-sides.top),width:round(b.width+sides.left+sides.right),height:round(b.height+sides.top+sides.bottom)};
      const grow=inset?-Math.max(...['top','right','bottom','left'].map(lineOn)):Math.max(0,effect.spread), around=size=>size?round(Math.max(0,size+grow)):0;
      if(intersects(place))push({id:id+'-shadow-'+(++line),path,kind:'frame',name:'shadow',clipsContent:false,box:place,
        paint:{borderColor:effect.color,...(sizes.every(size=>size===sizes[0])?{borderWidth:sizes[0]}:{borderSides:sides}),...(p.borderRadius?{borderRadius:around(p.borderRadius)}:p.cornerRadii?{cornerRadii:p.cornerRadii.map(around)}:{}),...(p.opacity===undefined?{}:{opacity:p.opacity})}},outlines);
    }
    if(kept.length)p.effects=kept.reverse();else delete p.effects;
  }
  // The native picture takes the place of the fill, so a gradient behind it cannot be drawn.
  function mediaPaint(s, b, svgFilter=false) {
    const p=paint(s,false,b,svgFilter);
    delete p.linearGradient;delete p.radialGradient;
    if(s.backgroundImage!=='none')limitations.add('background image or unsupported gradient');
    ovalMask(p,b);
    return p;
  }
  // One text layer has one look. A badge, a colored word or a hidden number inside a link needs layers of its own.
  function plainLabel(node, s) {
    if(node.tagName==='BR')return false;
    const b=box(node.getBoundingClientRect()), own=shadowAsFill(drawnStyle(getComputedStyle(node),scaleOf(node).scale),b), {borderRadius,cornerRadii,...look}=paint(own,false,b);
    if(Object.keys(look).length||String(own.backgroundImage).includes('gradient('))return false;
    if(node.textContent.trim()&&textLine(node)!==textLine(node.parentElement))return false;
    // MUI and Ant Design put an empty box for the click effect into each button.
    return !node.textContent.trim()||own.display!=='none'&&!unseen(own)&&!['absolute','fixed'].includes(own.position)
      &&['color','webkitTextFillColor','fontFamily','fontSize','fontStyle','fontWeight','letterSpacing','textTransform'].every(key=>own[key]===s[key]);
  }
  function omit(id, reason) {
    if(omissions.length<64)omissions.push({elementId:id,reason});
  }
  // Content without a native form keeps its place. The import marks it there, and a cut from a screenshot can fill it later.
  function omitBox(id, path, b, reason, sourceRole) {
    omit(id,reason);
    canvases.push({id,path:[...path],box:b,objectFit:'contain',sourceRole,paint:{},stack:[...currentStack,++sequence],
      canvas:{width:Math.round(b.width),height:Math.round(b.height),status:'unavailable',reason}});
  }
  function omitSvg(id, path, b, reason) {
    limitations.add('complex SVG');omitBox(id,path,b,reason,'svg');
  }
  const hasLine=(s, name)=>!['none','hidden',undefined].includes(s[name+'Style'])&&numeric(s[name+'Width'])>0;
  // The part of a box that "clip-path: inset()" or the older "clip: rect()" leaves, or null.
  function insetBox(s, b) {
    const old=['absolute','fixed'].includes(s.position)&&/^rect\((.*)\)$/.exec(s.clip||'');
    if(old){
      const [t,r,m,l]=old[1].split(/,?\s+/).map((edge,i)=>edge==='auto'?[0,b.width,b.height,0][i]:numeric(edge));
      return {box:{x:round(b.x+l),y:round(b.y+t),width:round(r-l),height:round(m-t)},paint:{}};
    }
    const [,edges,curve]=/^inset\((.*?)(?: round (.*))?\)$/.exec(s.clipPath||'')||[];
    if(!edges||!curve&&/^0(?:px|%)?$/.test(edges))return null;
    const [t,r=t,m=t,l=r]=edges.match(/(?:[^\s()]|\([^)]*\))+/g), left=along(l,b.width), top=along(t,b.height);
    const area={x:round(b.x+left),y:round(b.y+top),width:round(b.width-left-along(r,b.width)),height:round(b.height-top-along(m,b.height))};
    const [across='0px']=(curve||'').split(' / '), [a,c=a,d=a,e=c]=across.split(' ');
    return {box:area,paint:corners({borderTopLeftRadius:a,borderTopRightRadius:c,borderBottomRightRadius:d,borderBottomLeftRadius:e},area)};
  }
  // The effects that the import leaves out. `own` is the text that the box itself writes, `all` also that of the boxes inside.
  function nameEffects(s, own, all, shaped=false) {
    const on=key=>!['none','normal','',undefined].includes(s[key]), lines=(s.textDecorationLine||'').split(' ');
    if(!shaped&&on('clipPath')&&!/^inset\(0(?:px|%)?\)$/.test(s.clipPath))limitations.add('CSS clip-path');
    if(hasLine(s,'outline')&&color(s.outlineColor))limitations.add('CSS outline');
    if(on('borderImageSource')&&['Top','Right','Bottom','Left'].some(side=>hasLine(s,'border'+side)))limitations.add('CSS border image');
    if(own.trim()){
      if(textShadow(s))limitations.add('CSS text shadow');
      if(numeric(s.webkitTextStrokeWidth)>0&&color(s.webkitTextStrokeColor))limitations.add('CSS text stroke');
      if(on('fontVariantCaps')&&/\p{L}/u.test(own))limitations.add('CSS small caps');
      if(on('textEmphasisStyle')&&color(s.textEmphasisColor))limitations.add('CSS text emphasis');
    }
    if(all.trim()&&color(s.textDecorationColor)){
      if(lines.includes('overline'))limitations.add('CSS overline');
      // Figma gets the line in the color of the text, at its usual place and thickness.
      if(['underline','line-through'].some(line=>lines.includes(line))&&(on('textDecorationStyle')&&s.textDecorationStyle!=='solid'||color(s.textDecorationColor)!==color(s.webkitTextFillColor||s.color)
        ||![undefined,'','auto','from-font'].includes(s.textDecorationThickness)||lines.includes('underline')&&![undefined,'','auto','0px'].includes(s.textUnderlineOffset)))limitations.add('CSS underline style');
    }
  }
  // Many pages fade their text in while the visitor scrolls. A slide that waits behind another one, or a closed menu, is not meant here.
  function noteInvisible(el, s) {
    const b=box(el.getBoundingClientRect()), meets=other=>{const {x,y,width,height}=box(other.getBoundingClientRect());return x<b.x+b.width-1&&x+width>b.x+1&&y<b.y+b.height-1&&y+height>b.y+1;};
    if(extent!=='document'||outOfFlow(s)||b.y<innerHeight/2||b.height<10||!intersects(b)||!el.innerText?.trim()||el.checkVisibility?.({checkVisibilityCSS:true})===false)return;
    if([...(el.parentElement?.children||[])].some(other=>other!==el&&Number(getComputedStyle(other).opacity)>0&&meets(other)))return;
    unshown.push({kind:'invisible',box:b});
  }
  let serial=0;
  // The background of the root element, or else of the body, fills the whole page.
  const drawsImage=style=>!['none','',undefined].includes(style?.backgroundImage);
  const pageBackground=drawsImage(rootStyle)?document.documentElement:color(rootStyle?.backgroundColor)||!document.body||!drawsImage(getComputedStyle(document.body))?null:document.body;
  function pushPageBackground() {
    if(!pageBackground)return;
    const s=withLook(getComputedStyle(pageBackground),{borderTopWidth:'0px',borderRightWidth:'0px',borderBottomWidth:'0px',borderLeftWidth:'0px'}), b={x:0,y:0,width,height}, fill=ownGradient(s,b);
    currentStack=[-Infinity];
    if(fill)push({id:'page-background',path:[],kind:'frame',name:'background',clipsContent:false,box:b,paint:fill});
    pushCssImages('page',[],s,b,null);
  }
  function visit(el, path, context = FLOW, parentStyle = null, exits = {}) {
    const tag=el.tagName.toLowerCase();
    if(['script','style','noscript','template','head'].includes(tag))return;
    const {scale,uneven}=scaleOf(el), drawn=drawnStyle(tag === 'html' && rootStyle ? rootStyle : getComputedStyle(el),scale);
    if(/^(?:button|input|select|textarea)$/.test(tag))controls.set(drawn.unscaled||drawn,el);
    let s=el===pageBackground?withLook(drawn,{backgroundImage:'none'}):drawn;
    if (tag === 'body') bodyStyle = s;
    if(s.display==='none')return;
    if(Number(s.opacity)===0){noteInvisible(el,s);return;}
    const away=!inTopLayer(el)&&facesAway(s,el,el.assignedSlot||el.parentElement||el.getRootNode?.().host);
    if(away&&!sharesDepth(s)){
      // A dialog or popover that was opened from this side stays visible.
      const openIn=root=>[...root.querySelectorAll('*')].flatMap(part=>inTopLayer(part)?part:part.shadowRoot?openIn(part.shadowRoot):[]);
      const open=[...openIn(el),...(el.shadowRoot?openIn(el.shadowRoot):[])];
      for(const layer of open)if(!open.some(other=>other!==layer&&other.contains(layer)))visit(layer,[]);
      return;
    }
    // A part inside can be visible again.
    const hidden=unseen(s)||away;
    // The closed part of <details> still has a measured place, although the browser does not draw it.
    if(s.display!=='contents'&&el.checkVisibility?.()===false)return;
    const top=inTopLayer(el);
    if(top){path=[];context=FLOW;exits={};if(!opened.has(el))place=pagePlace;}
    // What only lies over the page has no part in the flow of the boxes below it.
    const joins=!place.beside?.over||outOfFlow(s), measured=el.getBoundingClientRect(), b=box(measured,joins), shadeBox=top&&box({x:0,y:0,width,height:innerHeight},true), exit=leave(exits,s.position,b);
    if(exit){({path,context}=exit);exits=exits.fixed?.path===path?{}:{fixed:exits.fixed};}
    const behind=hostBehind(s,parentStyle,context);
    if(behind)return visit(el,behind.item.path,behind.context,parentStyle,exits);
    placeInside(el,s,measured,joins);
    s=shadowAsFill(s,b);
    const id='el-'+(++serial), grown=b.height-measured.height;
    onElement?.(id,el,b);
    let cut=null;
    const legend=tag==='fieldset'&&[...el.children].find(child=>child.tagName==='LEGEND'&&(own=>own.display!=='none'&&own.float==='none'&&!['absolute','fixed'].includes(own.position))(getComputedStyle(child)))?.getBoundingClientRect();
    // A fieldset draws its line and its background from the middle of its legend.
    // With content to cut off, the frame keeps the whole box, because it would cut off the upper half of the legend too.
    const legendRise=legend&&!(s.overflowY!=='visible'&&el.children.length>1)?round(Math.max(0,(box(legend).y+legend.height-b.y-borderOf(s,'Top'))/2)):0;
    b.y=round(b.y+legendRise);b.height=round(b.height-legendRise);
    const {key:stack,child:childContext}=stackKey(s,parentStyle,context,top?topRank(el):null), level=stack.slice(context.base.length,-2);
    if(!hidden&&level[0]>=2)for(let host=context.host;host;host=host.context.host){
      const edge=host.item.box, hangs=b.x<edge.x-.5||b.y<edge.y-.5||b.x+b.width>edge.x+edge.width+.5||b.y+b.height>edge.y+edge.height+.5;
      if(hangs||level[0]>2)lifts.push({item:host.item,id,box:b,hangs,stack:[...host.context.base,...level,1,0]});
    }
    currentStack=stack;
    // The window takes over the overflow of the body, unless the root has one of its own or something contains the body.
    const windowClips=tag==='body'&&['visible',undefined,''].includes(rootStyle?.overflowY)&&[s,rootStyle].every(one=>['none','',undefined].includes(one?.contain));
    if(!hidden&&intersects(b)&&!windowClips&&!['textarea','select'].includes(tag)){
      const more=(axis,kind)=>['auto','scroll'].includes(s['overflow'+axis])?(el['scroll'+kind]-el['client'+kind])*(measured[kind.toLowerCase()]/(el['offset'+kind]||measured[kind.toLowerCase()])):0;
      // A box beside the opened area gets as tall as that area, and may then hold everything.
      const down=Number.isFinite(opened.get(el)?.scrolled)?0:more('Y','Height')-grown, across=more('X','Width');
      if(down>1){coverageReasons.add('internal scroll container content is clipped');unshown.push({kind:'down',missing:Math.round(down),box:{...b}});}
      if(across>1)unshown.push({kind:'across',missing:Math.round(across),box:{...b}});
    }
    // Text for screen readers only: one clipped pixel that shows nothing.
    if(b.width<=1&&b.height<=1&&(s.overflowX==='hidden'&&['absolute','fixed'].includes(s.position)||/rect\(0(?:px)?,\s*0(?:px)?,\s*0(?:px)?,\s*0(?:px)?\)/.test(s.clip||'')))return;
    if(['absolute','fixed'].includes(s.position)&&/^rect\(0px, 0px, 0px, 0px\)$/.test(s.clip||'')||/^inset\((?:50|100)%\)$/.test(s.clipPath||''))return;
    // A clip-path that is a plain box cuts like a frame.
    const cutBox=insetBox(s,b);
    if(cutBox){
      if(!(cutBox.box.width>0&&cutBox.box.height>0))return;
      push({id:id+'-cut',path,kind:'frame',name:'clip-path',clipsContent:true,box:cutBox.box,paint:cutBox.paint});
      path=[...path,id+'-cut'];exits={};
    }
    const inside=intersects(b), visible=inside&&!hidden;
    if(tag==='iframe'){if(visible&&b.width>1&&b.height>1)omitBox(id,path,b,'embedded page (iframe)','iframe');return;}
    // An <object> that the browser cannot show draws its children instead.
    if(tag==='audio'||tag==='embed'&&el.src||tag==='object'&&el.data&&!el.innerText.trim()&&![...el.children].some(child=>child.getClientRects().length)){
      if(visible&&b.width>1&&b.height>1)omitBox(id,path,b,tag==='audio'?'audio player':'embedded file, such as a PDF',tag);
      return;
    }
    if((!inside||hidden&&!(b.width&&b.height)) && ['hidden','clip','scroll','auto'].includes(s.overflowY)&&!windowClips||!visible&&tag==='svg')return;
    let childrenPath=path, host=null;
    const backdrop=top&&!hidden&&getComputedStyle(el,'::backdrop');
    if(backdrop&&backdrop.display!=='none'&&!unseen(backdrop)&&Number(backdrop.opacity)!==0){
      const area=shadeBox, shade=paint(backdrop,false,area);
      currentStack=[...stack.slice(0,-2),-1];
      if(Object.keys(shade).length)push({id:id+'-backdrop',path,kind:'frame',name:'backdrop',clipsContent:false,box:area,paint:shade});
      currentStack=stack;
    }
    if(visible){
      findCoveredSides(el,s);
      const shape=!el.children.length&&!el.textContent.trim()&&polygonShape(s,b);
      nameEffects(s,[...(el.childNodes||[])].map(node=>node.nodeType===3?node.textContent:'').join(''),el.textContent,!!shape||!!cutBox);
      if(legend?.width>1&&hasLine(s,'borderTop')&&color(s.borderTopColor))limitations.add('line behind a legend');
      if(hasLine(s,'columnRule')&&color(s.columnRuleColor)&&(s.columnCount!=='auto'||s.columnWidth!=='auto'))limitations.add('CSS column rule');
      if(s.display!=='inline'&&el.textContent.trim()&&['::first-letter','::first-line'].some(part=>{
        const look=getComputedStyle(el,part), own=s.unscaled||s;return ['fontSize','color','fontWeight','fontFamily','fontStyle'].some(key=>look?.[key]!==own[key]);
      }))limitations.add('CSS first letter or line style');
      if(tag==='svg'){
        if(s.maskImage&&s.maskImage!=='none')limitations.add('unsupported CSS mask on SVG');
        if(s.filter&&s.filter!=='none')limitations.add('unsupported CSS filter on SVG');
        if(s.boxShadow&&s.boxShadow!=='none')limitations.add('unsupported CSS shadow on SVG');
        try{
          const svg=simpleVector(el,b), content=svgContent, opacity=numeric1(s.opacity), {background,borderColor,borderWidth,borderSides,borderRadius,cornerRadii}=color(s.backgroundColor)||numeric(s.borderTopWidth)?paint(s,false,b,false,true):{};
          const plate=JSON.parse(JSON.stringify({background,borderColor,borderWidth,borderSides,borderRadius,cornerRadii}));
          if(background||borderWidth||borderSides){
            push({id:id+'-box',path,kind:'frame',name:'svg',clipsContent:false,box:b,paint:{...plate,...(opacity<1?{opacity}:{})}});
            push({id,path:[...path,id+'-box'],kind:'vector',box:b,svg});
          }else{
            const blendMode=BLEND_MODES[s.mixBlendMode];
            push({id,path,kind:'vector',box:b,...(opacity<1||blendMode?{paint:{...(opacity<1?{opacity}:{}),...(blendMode?{blendMode}:{})}}:{}),svg});
          }
          pushSvgContent(id,path,content,childContext,s,exits);
        }
        catch(error){
          if(String(error).includes('external SVG sprite')){omitSvg(id,path,b,'external SVG sprite');return;}
          const result=patternImages(el,id,path);
          if(result?.reason){omitSvg(id,path,b,result.reason);return;}
          const images=result?.images;
          if(images){
            let rest=null, content=[];
            try{rest=simpleVector(el,b,new Set(images.map(image=>image.shape)));content=svgContent;}catch(_){}
            if(rest===null){omitSvg(id,path,b,'SVG beside the pattern image is too complex');return;}
            if(/<\w/.test(rest.replace(/^<svg[^>]*>/,'')))push({id,path,kind:'vector',box:b,svg:rest});
            for(const {candidate} of images)canvases.push({...candidate,stack:[...currentStack,++sequence]});
            pushSvgContent(id,path,content,childContext,s,exits);
            return;
          }
          omitSvg(id,path,b,String(error).includes('paint server')?'SVG paint server is not an embedded PNG pattern':'complex SVG');
        }
        return;
      }
      if(tag==='img'||tag==='input'&&el.type==='image'){
        const src=el.currentSrc||el.src;
        if(src){
          let requestTarget;
          try{requestTarget=new URL(src,location.href).href;}catch(_){requestTarget=null;}
          const loaded=tag==='img'?!!(el.complete&&el.naturalWidth>0):/^data:/.test(src)||mediaLoaded(requestTarget);
          const objectFit=s.objectFit==='contain'?'contain':'cover';
          const ratio=el.naturalWidth/el.naturalHeight-b.width/b.height;
          // Only one axis has room to move in.
          const moved=loaded&&(['none','scale-down'].includes(s.objectFit)||Math.abs(ratio)>.02&&['contain','cover'].includes(s.objectFit)&&s.objectPosition&&s.objectPosition.split(' ')[(ratio>0)===(objectFit==='cover')?0:1]!=='50%');
          if(loaded&&!moved&&Math.abs(ratio)>.02&&objectFit!==s.objectFit)limitations.add('approximated image fit');
          const unmoved=()=>{if(moved)limitations.add('image position other than the center');};
          let place=b, inside=path, look=mediaPaint(s,b,true);
          if(ovals.has(look)&&(look.background||look.borderColor)){
            pushOval(id,path,b,look);unmoved();
            const line=within(b,...['Left','Top','Right','Bottom'].map(side=>borderOf(s,side)));
            mediaCandidate({id,path:[...path],box:line,requestTarget,status:loaded?'loaded':'unloaded',mediaKind:'image',alt:el.alt||'',objectFit,...(s.objectFit==='cover'?{svgFit:'cover'}:{}),paint:look,position:elements.length});
            return;
          }
          const turn=pageTurn(el,b);
          if(turn&&!Object.keys(look).some(key=>key!=='opacity'&&key!=='borderRadius')){
            unmoved();
            mediaCandidate({id,path:[...path],box:turn.box,turn:{matrix:turn.matrix,pivot:turn.pivot},requestTarget,status:loaded?'loaded':'unloaded',mediaKind:'image',alt:el.alt||'',objectFit,...(s.objectFit==='cover'?{svgFit:'cover'}:{}),paint:look,position:elements.length});
            return;
          }
          if(turn)limitations.add('turned picture drawn upright');
          // The picture lies inside the border and the padding. A native vector has none of them, so an SVG file always gets a frame around it.
          const svg=isSvg(requestTarget||src), vector=svg===true, edges=['Left','Top','Right','Bottom'].map(side=>borderOf(s,side)+numeric(s['padding'+side])), content=within(b,...edges);
          if((svg===false?Math.max(...edges)>2:look.background||Math.max(...edges)>0)&&content.width>0&&content.height>0){
            const {cssFilter,svgSilhouetteColor,...plate}=look, [left,top,right,bottom]=edges;
            if(vector)pushShadows(id,path,b,plate);
            push({id:id+'-box',path,kind:'frame',name:'img',clipsContent:false,box:b,paint:plate});
            place=content;inside=[...path,id+'-box'];currentStack=[1,0];
            const outer=plate.cornerRadii||Array(4).fill(plate.borderRadius||0), inner=[[left,top],[right,top],[right,bottom],[left,bottom]].map((sides,i)=>round(Math.max(0,outer[i]-Math.max(...sides))));
            const round4=!Math.max(...inner)?{}:inner.every(size=>size===inner[0])?{borderRadius:inner[0]}:{cornerRadii:inner};
            if(vector&&rounding(round4)){push({id:id+'-clip',path:inside,kind:'frame',name:'img',clipsContent:true,box:place,paint:round4});inside=[...inside,id+'-clip'];}
            look=JSON.parse(JSON.stringify({cssFilter,...(vector?{svgSilhouetteColor}:round4)}));
          }
          if(vector)unmoved();
          else if(moved){
            // The frame shows the part of the picture that lies in its box.
            const size=[el.naturalWidth,el.naturalHeight], fit=Math[objectFit==='cover'?'max':'min'](place.width/size[0],place.height/size[1]), scale=s.objectFit==='none'?1:s.objectFit==='scale-down'?Math.min(1,place.width/size[0],place.height/size[1]):fit;
            const [px='50%',py='50%']=String(s.objectPosition||'').split(/\s+(?![^()]*\))/), [width,height]=size.map(side=>side*scale), {cssFilter,...plate}=look;
            push({id:id+'-clip',path:inside,kind:'frame',name:'img',clipsContent:true,box:place,paint:plate});
            inside=[...inside,id+'-clip'];currentStack=[1,0];look=cssFilter?{cssFilter}:{};
            place={x:round(place.x+along(px,place.width-width)),y:round(place.y+along(py,place.height-height)),width:round(width),height:round(height)};
          }
          mediaCandidate({id,path:[...inside],box:place,requestTarget,status:loaded?'loaded':'unloaded',mediaKind:'image',alt:el.alt||'',objectFit,...(s.objectFit==='cover'?{svgFit:'cover'}:{}),paint:look,position:elements.length});
          if(!loaded&&extent==='document')coverageReasons.add('lazy or unloaded media');
        }else limitations.add('image without a request URL');
        return;
      }
      if(tag==='video'){
        const source=el.currentSrc||el.querySelector('source')?.src||'';
        let requestTarget=null,fallbackRequestTarget=null;
        try{if(source)requestTarget=new URL(source,location.href).href;if(el.poster)fallbackRequestTarget=new URL(el.poster,location.href).href;}catch(_){limitations.add('invalid video media URL');}
        if(!requestTarget)limitations.add('video without a source');
        const loaded=!!(el.readyState>0)||(requestTarget&&mediaLoaded(requestTarget));
        mediaCandidate({id,path:[...path],box:b,requestTarget,status:requestTarget&&loaded?'loaded':'unloaded',mediaKind:'video',
          ...(fallbackRequestTarget?{fallbackRequestTarget}:{}),alt:'',objectFit:'cover',paint:mediaPaint(s,b),position:elements.length});
        return;
      }
      if(tag==='canvas'){
        const candidate={id,path:[...path],box:b,paint:mediaPaint(s,b),stack:[...currentStack,++sequence],
          canvas:{width:el.width,height:el.height,devicePixelRatio:typeof devicePixelRatio==='number'?devicePixelRatio:1,
            pixelRatioX:b.width?el.width/b.width:null,pixelRatioY:b.height?el.height/b.height:null,
            captureMode:'canvas.toDataURL',status:'unavailable'}};
        if(el.width>0&&el.height>0){
          try{
            const dataUrl=el.toDataURL('image/png');
            if(emptyWebGl(el,dataUrl))candidate.canvas.reason='canvas drawn with WebGL';
            else if(typeof dataUrl==='string'&&dataUrl.startsWith('data:image/png;base64,')){
              const bytes=(dataUrl.length-'data:image/png;base64,'.length)*.75;
              if(bytes>8_000_000)candidate.canvas.reason='canvas PNG exceeds the 8 MB asset limit';
              else{candidate.canvas.status='captured';candidate.canvas.mimeType='image/png';candidate.canvas.dataUrl=dataUrl;}
            }else candidate.canvas.reason='browser returned a non-PNG canvas data URL';
          }catch(error){candidate.canvas.reason=error?.name==='SecurityError'?'canvas is not origin-clean':'canvas pixel export failed';}
        }else candidate.canvas.reason='canvas has zero intrinsic width or height';
        canvases.push(candidate);
        if(candidate.canvas.status!=='captured')limitations.add('canvas pixels unavailable');
        return;
      }
      const colorOnlyLeaf=el.children.length===0&&!el.textContent.trim();
      if(shape&&!pageTurn(el,b)&&tag!=='input'){push({id,path,kind:'vector',box:b,...(numeric1(s.opacity)<1?{paint:{opacity:numeric1(s.opacity)}}:{}),svg:shape});return;}
      if(colorOnlyLeaf&&turnedLeaf(el,s.unscaled||s,id,path,b))return;
      const icon=maskIcon(s), p=paint(s,colorOnlyLeaf,b,false,icon);
      if(icon)delete p.background;
      // An SVG icon inside brings its own turn.
      if(turned(s)&&(el.innerText?.trim()||Object.keys(p).length))limitations.add('turned box drawn upright');
      if(uneven&&(el.innerText?.trim()||p.borderWidth||p.borderSides||rounding(p)))limitations.add('unevenly scaled text, borders and corners');
      const label=el.textContent.trim().replace(/\s+/g,' ');
      const isControl=(tag==='a'||tag==='button'||el.getAttribute('role')==='button');
      const isDisclosure=(isControl && (typeof el.hasAttribute==='function'?el.hasAttribute('aria-expanded'):el.getAttribute('aria-expanded')!==null))||tag==='summary';
      const canLabelButton=isControl && !isDisclosure && label && label.length<=90;
      const mediaChild=canLabelButton ? el.querySelector('svg,img,picture,input,select,textarea,video,button') : null;
      const ownIcon=canLabelButton && !mediaChild && drawsIcon(el);
      let labelBox=null;
      if(canLabelButton && ink(s,el) && el.getClientRects().length===1 && !mediaChild && !ownIcon && el.children.length<=1
        && [...(el.querySelectorAll?.('*')||[])].every(node=>plainLabel(node,s))){
        // An empty box for the click effect fills the button. It is no part of the label.
        const words=[...(el.childNodes||[])].filter(node=>node.textContent?.trim()), labelRange=document.createRange();
        if(words.length&&words.length<el.childNodes.length){labelRange.setStartBefore(words[0]);labelRange.setEndAfter(words.at(-1));}
        else labelRange.selectNodeContents(el);
        const measured=box(labelRange.getBoundingClientRect());
        labelBox={x:round(measured.x-b.x),y:round(measured.y-b.y),width:measured.width,height:measured.height};
        // In <a><code>…</code></a> the label can be taller than the link. That is text with its own box, not a control.
        if(labelBox.x<0||labelBox.y<0||labelBox.x+labelBox.width>b.width+1||labelBox.y+labelBox.height>b.height+1)labelBox=null;
        // A control has one line. A label that the browser wraps is text, so it keeps its lines.
        const rows=[...(labelRange.getClientRects?.()||[])].filter(r=>r.width>0&&r.height>0);
        if(rows.some(r=>r.y>=rows[0].y+rows[0].height-1))labelBox=null;
      }
      if(labelBox){
        // Reuse visually equivalent controls only. Identity also contains geometry
        // when its height and visual treatment match a prior control.
        pushOval(id,path,b,p);pushShadows(id,path,b,p);
        const text=typography(s,label,el,el,{...labelBox,x:b.x+labelBox.x,y:b.y+labelBox.y});const roleToken=tag==='a'?'link':'button';
        push({id,kind:'component',path,box:b,paint:p,text,componentKey:'control-'+roleToken,props:{label,labelBox}});return;
      }
      const clips = ['hidden','clip','auto','scroll'].includes(s.overflowX)
        && ['hidden','clip','auto','scroll'].includes(s.overflowY)&&!windowClips
        // The upper half of the legend lies above the line.
        && !legendRise;
      pushOval(id,path,b,p);
      if(clips&&el.childNodes?.length)ovalMask(p,b);
      const isIconButton = ownIcon || Boolean(mediaChild && (['svg','img'].includes(mediaChild.tagName.toLowerCase()) || el.querySelector('svg,img')));
      const emitFrame = Object.keys(p).length || clips || isDisclosure || isIconButton || ['main','section','article','nav','header','footer','aside','form'].includes(tag);
      // The background of words that wrap follows each line. One box around all lines would cover the text before them.
      const lines=s.display==='inline'&&Object.keys(p).length&&p.opacity===undefined?[...el.getClientRects()].filter(line=>line.width>0&&line.height>0):[];
      if(lines.length>1)lines.forEach((line,index)=>push({id:id+'-line-'+(index+1),path,kind:'frame',name:tag,clipsContent:false,box:box(line),paint:p}));
      else if(emitFrame){
        // A picture or a colored child over the whole box casts the shadow itself, and drop-shadow() belongs to the content.
        const filled=/drop-shadow\(/.test(s.filter||'')||cssImages(s,'background').length&&/cover|100%/.test(s.backgroundSize)
          ||p.effects&&[...(el.children||[])].some(child=>child.offsetWidth>=el.clientWidth-1&&child.offsetHeight>=el.clientHeight-1
            &&(['IMG','VIDEO','PICTURE'].includes(child.tagName)||color(getComputedStyle(child).backgroundColor)));
        if(!filled)pushShadows(id,path,b,p);
        let layoutHints = null;
        if(['flex','inline-flex'].includes(s.display)){
          const direction = String(s.flexDirection||'').startsWith('column') ? 'VERTICAL' : 'HORIZONTAL';
          const gapRaw = direction==='VERTICAL' ? (s.rowGap&&s.rowGap!=='normal'?s.rowGap:s.gap) : (s.columnGap&&s.columnGap!=='normal'?s.columnGap:s.gap);
          layoutHints = {
            mode:'FLEX',
            direction,
            wrap: s.flexWrap==='wrap'||s.flexWrap==='wrap-reverse',
            gap: Math.max(0, round(numeric(gapRaw, 0))),
            padding: [
              round(Math.max(0, numeric(s.paddingTop, 0)) + borderOf(s, 'Top')),
              round(Math.max(0, numeric(s.paddingRight, 0)) + borderOf(s, 'Right')),
              round(Math.max(0, numeric(s.paddingBottom, 0)) + borderOf(s, 'Bottom')),
              round(Math.max(0, numeric(s.paddingLeft, 0)) + borderOf(s, 'Left')),
            ],
          };
          const reversed=/reverse$/.test(s.flexDirection||''), sides={center:'CENTER','space-between':'SPACE_BETWEEN','flex-end':reversed?'MIN':'MAX',end:'MAX',right:'MAX'};
          const main=sides[s.justifyContent]||(reversed?'MAX':'MIN'), cross={center:'CENTER','flex-end':'MAX',end:'MAX'}[s.alignItems];
          if(main!=='MIN')layoutHints.primaryAxisAlignItems=main;
          if(cross)layoutHints.counterAxisAlignItems=cross;
          if(layoutHints.wrap){
            layoutHints.counterGap = Math.max(0, round(numeric(s.rowGap&&s.rowGap!=='normal'?s.rowGap:s.gap, 0)));
          }
        }else if(['grid','inline-grid'].includes(s.display)){
          const tpl = String(s.gridTemplateColumns||'').trim();
          const cols = tpl && tpl!=='none' ? tpl.split(/\s+(?![^()]*\))/).length : 1;
          // With more columns than a graph may name, the children keep their measured places.
          if(cols<=64)layoutHints = {
            mode:'GRID',
            direction:'GRID',
            gridColumns: Math.max(1, cols),
            columnGap: Math.max(0, round(numeric(s.columnGap&&s.columnGap!=='normal'?s.columnGap:s.gap, 0))),
            rowGap: Math.max(0, round(numeric(s.rowGap&&s.rowGap!=='normal'?s.rowGap:s.gap, 0))),
            padding: [
              round(Math.max(0, numeric(s.paddingTop, 0)) + borderOf(s, 'Top')),
              round(Math.max(0, numeric(s.paddingRight, 0)) + borderOf(s, 'Right')),
              round(Math.max(0, numeric(s.paddingBottom, 0)) + borderOf(s, 'Bottom')),
              round(Math.max(0, numeric(s.paddingLeft, 0)) + borderOf(s, 'Left')),
            ],
          };
        }
        if(layoutHints){
          // A percentage follows the parent and has no size of its own. The measured width lies between both limits, also where CSS lets min-width win.
          const [minW,maxW] = [s.minWidth,s.maxWidth].map(value => /px$/.test(value) ? numeric(value) : 0);
          if(minW>0 && minW<MAX_FRAME) layoutHints.minWidth = Math.min(round(minW), b.width);
          if(maxW>0 && maxW<MAX_FRAME) layoutHints.maxWidth = Math.max(round(maxW), b.width);
        }
        push({id,path,kind:'frame',name:[...el.getAttribute('aria-label')||tag].slice(0,100).join(''),clipsContent:clips,box:b,paint:p,...(layoutHints?{layoutHints}:{})});childrenPath=[...path,id];
        // The color of the body belongs to the page, so nothing goes behind it.
        if(!clips&&tag!=='body'&&!stackingContext(s,parentStyle))host={item:elements.at(-1),context,painted:Object.keys(p).length>0||layered(s,b)};
        if(clips)cut={path,context:childContext,box:b};
      }
      if(icon||layered(s,b)){
        // Inside its own frame a background lies below everything, also below a negative z-index.
        if(childrenPath!==path)currentStack=[-1,0];
        pushCssImages(id,childrenPath,s,b,pictureCorners(p,b));
        currentStack=stack;
      }
      // The value attribute of a button is its label in the page's own markup, not something that a person entered.
      const caption=tag==='input'&&['submit','button','reset'].includes(el.type)?(el.getAttribute('value')||'').trim():'';
      if((tag==='input'&&['range','color','checkbox','radio'].includes(el.type)||['progress','meter','select'].includes(tag))&&![undefined,'none'].includes(s.appearance))omitBox(id+'-control',childrenPath,b,'form control drawn by the browser','form-control');
      else if(caption){
        const line=numeric(s.lineHeight,numeric(s.fontSize)*1.2),left=numeric(s.paddingLeft)+numeric(s.borderLeftWidth),right=numeric(s.paddingRight)+numeric(s.borderRightWidth);
        if(childrenPath!==path)currentStack=[1,0];
        if(ink(s,el))push({id:id+'-label',path:childrenPath,kind:'text',box:{x:round(b.x+left),y:round(b.y+(b.height-line)/2),width:round(Math.max(1,b.width-left-right)),height:round(line)},text:typography(s,caption,el)});
      }
      else if(tag==='select'||tag==='input'&&['submit','button','reset','file','date','datetime-local','month','week','time'].includes(el.type))omit(id,'text of a form control is not read');
      if(tag==='input'||tag==='textarea'){
        // Never inspect the value of a form control. The placeholder has its own pseudo-element style.
        let ps=s;
        try{ps=drawnStyle(getComputedStyle(el,'::placeholder')||s.unscaled||s,scale);}catch(_){}
        const lineHeight=numeric(ps.lineHeight,numeric(ps.fontSize)*1.2);
        if(childrenPath!==path)currentStack=[1,0];
        // :placeholder-shown reports whether the browser renders it, without reading the control's value.
        let shown=true;
        try{if(typeof el.matches==='function')shown=el.matches(':placeholder-shown');}catch(_){}
        // Without a placeholder of its own, a copy of the field with one tells whether something is in it.
        if(!shown&&(tag==='textarea'||['text','search','url','tel','email','password','number'].includes(el.type))){
          const probe=el.cloneNode?.();
          if(probe)probe.placeholder=' ';
          if(!probe?.matches(':placeholder-shown'))omit(id,'text of a form control is not read');
        }
        const hint=typography(ps,el.placeholder||''), fade=numeric1(ps.opacity);
        if(fade<1&&hint.color){const [solid,alpha]=opaque(hint.color);hint.color=solid+Math.round(alpha*fade*255).toString(16).padStart(2,'0');}
        if(el.placeholder&&shown&&ink(ps))push({id:id+'-placeholder',path:childrenPath,kind:'text',box:{...b,x:b.x+numeric(s.paddingLeft)+numeric(s.borderLeftWidth),y:tag==='textarea'?b.y+borderOf(s,'Top')+numeric(s.paddingTop):b.y+(b.height-lineHeight)/2,height:lineHeight*(tag==='textarea'?el.placeholder.split('\n').length:1),width:Math.max(1,b.width-numeric(s.paddingLeft)-numeric(s.paddingRight)-numeric(s.borderLeftWidth)-numeric(s.borderRightWidth))},text:hint});
        // Chrome draws ::before and ::after in these fields only.
        if(!['checkbox','radio','range','color','file','date','datetime-local','month','week','time'].includes(el.type))return;
      }
    }
    // A new Figma frame starts a fresh paint order for its children.
    const inner=childrenPath===path?childContext:{...FLOW,host};
    const textStack=childrenPath===path?stack:[1,0], inwardExits=exitsOf(s,parentStyle,exits,cut);
    let index=0;
    // An open shadow root replaces the element's own children, and a slot shows the nodes assigned to it.
    const assigned=tag==='slot'?el.assignedNodes?.({flatten:true}):null;
    // A box without a size of its own can still show ::before and ::after.
    const shows=inside||!b.width||!b.height;
    const held=place;
    if(shows)pushPseudo(el,'::before',s,id,childrenPath,inner,inwardExits);
    if(visible&&/\blist-item$/.test(s.display)){currentStack=textStack;pushMarker(el,s,id,childrenPath,b);}
    for(const child of el.shadowRoot?.childNodes||(assigned?.length?assigned:el.childNodes)){
      if(child.nodeType===1){visit(child,childrenPath,inner,s,inwardExits);place=held;}
      if(child.nodeType===3&&!hidden&&s.contentVisibility!=='hidden'&&!(tag==='details'&&el.open===false)){currentStack=textStack;textRuns(child,s,id+'-'+index,childrenPath);}
      index++;
    }
    if(shows)pushPseudo(el,'::after',s,id,childrenPath,inner,inwardExits);
  }
  try{pushPageBackground();visit(document.body,[]);}
  finally{for(const face of variedFonts.values())if(face)document.fonts.delete(face);for(const [root,sheet] of probeSheets)root.adoptedStyleSheets=root.adoptedStyleSheets.filter(item=>item!==sheet);}
  elements.push(...markers,...outlines);
  const captured=[...elements,...unboundImages,...canvases];
  if(captured.length>maxLayers){
    // The upper part of the page arrives whole, up to the line where the layers run out.
    const line=round(captured.map(item=>item.box.y).sort((a,b)=>a-b)[maxLayers]), kept=new Set();
    if(!(line>0))throw Error('Screen exceeds the approved layer budget. Choose a smaller viewport or section.');
    for(const item of captured)if(item.box.y<line&&item.path.every(id=>kept.has(id)))kept.add(item.id);
    for(const list of [elements,unboundImages,canvases])list.splice(0,Infinity,...list.filter(item=>kept.has(item.id)));
    height=Math.min(height,line);
    coverageReasons.add('more than '+maxLayers+' layers: the page below '+Math.round(line)+' px is left out');
  }
  // Emit each Figma parent's children in CSS paint order, keeping every frame before its subtree.
  liftHosts([...elements,...unboundImages,...canvases]);
  const groups=new Map();
  for(const item of [...elements,...unboundImages,...canvases]){
    const parent=item.path.at(-1)||'';
    if(!groups.has(parent))groups.set(parent,[]);
    groups.get(parent).push(item);
  }
  const ordered=[];
  (function emit(parent){
    const children=(groups.get(parent)||[]).sort((a,b)=>paintOrder(a.stack,b.stack));
    for(const item of children){ordered.push(item);if(item.kind==='frame')emit(item.id);}
  })('');
  const media=new Set([...unboundImages,...canvases]);
  let placed=0,mediaOrder=0;
  for(const item of ordered){
    // Media sharing one insertion position keep their paint order through graph binding.
    if(media.has(item)){item.position=placed;item.paintOrder=mediaOrder++;}else placed++;
    delete item.stack;
  }
  const paintOrdered=ordered.filter(item=>!media.has(item));
  const lastText=paintOrdered.filter(item=>item.kind==='text'||(item.kind==='component'&&item.text))
    .reduce((last,item)=>!last||item.box.y+item.box.height>last.box.y+last.box.height?item:last,null);
  if(omissions.length)coverageReasons.add('unsupported content omitted');
  const reasons=[...coverageReasons].sort();
  const coverage={requestedExtent:extent,extent,width,height,documentHeight,complete:!reasons.length,reasons,
    lastText:lastText?{elementId:lastText.id,bottom:round(lastText.box.y+lastText.box.height)}:null,
    ...(omissions.length?{omissions}:{})};
  // Most CSS variables are no color, and that is no limitation.
  const spaces=limitations.has('unsupported CSS color space'), webTokens = extractWebTokens();
  if(!spaces)limitations.delete('unsupported CSS color space');
  const resolvedBodyStyle = bodyStyle || (document.body ? getComputedStyle(document.body) : null);
  return {screen:{id:screenId,type:'screen',title:document.title.trim()||location.pathname||screenId,status:'observed',
      layout:{width,height,background:color(rootStyle?.backgroundColor)||color(resolvedBodyStyle?.backgroundColor)||color(pageColor('Canvas'))||'#ffffff'},elements:paintOrdered},
    images:unboundImages,canvases,...(unshown.length?{unshown}:{}),limitations:[...limitations].sort(),origin:location.origin,pathname:location.pathname,
    extent,coverage,viewport:{width:innerWidth,height:innerHeight},scrollPosition:{x:scrollX,y:scrollY},observedAt:new Date().toISOString(),
    ...(Object.keys(webTokens).length ? {web_tokens: webTokens} : {})};
}
if(typeof module!=='undefined')module.exports={captureWebDesign};
