(function () {
  const appId = document.body.dataset.app;
  const mount = document.body.dataset.mount;
  const primary = document.body.dataset.primary;
  const rules = globalThis.RegressionApps[appId];

  function appPath(pathname) {
    if (pathname === mount) return '/';
    if (pathname.indexOf(mount + '/') === 0) return pathname.slice(mount.length) || '/';
    return pathname || '/';
  }

  function inputsFrom(params) {
    const initial = { html: primary === 'html', url: primary === 'url', designSystem: primary === 'design-system' };
    if (params.get('inputs') != null) {
      const selected = new Set(params.get('inputs').split(',').filter(Boolean));
      initial.html = selected.has('html');
      initial.url = selected.has('url');
      initial.designSystem = selected.has('design-system');
    }
    (params.get('omit') || '').split(',').filter(Boolean).forEach(function (name) {
      if (name === 'html') initial.html = false;
      if (name === 'url') initial.url = false;
      if (name === 'design-system') initial.designSystem = false;
    });
    return initial;
  }

  function fields(scope) {
    const values = {};
    scope.querySelectorAll('[data-field]').forEach(function (node) {
      if (node.id) values[node.id] = node.value;
    });
    return values;
  }

  function draw(state) {
    const current = rules.view(state);
    globalThis.RegressionPaint.paint(document, current);
    globalThis.RegressionPaint.focus(document, current);
  }

  async function remoteAgrees(button, payload) {
    if (!button.dataset.remote) return true;
    const response = await fetch(button.dataset.remote, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const body = await response.json();
    const decision = rules.decideFor(button.dataset.action, payload);
    return response.status === decision.status && JSON.stringify(body) === JSON.stringify(decision.body);
  }

  fetch('/catalog.json').then(function (response) {
    if (!response.ok) throw new Error('catalog');
    return response.json();
  }).then(function (catalog) {
    const params = new URLSearchParams(location.search);
    const faults = {};
    const faultNames = { 'save-task': 'saveTask', stock: 'stock', price: 'price', return: 'return', autosave: 'autosave', publish: 'publish', load: 'load' };
    const faultName = params.get('fault');
    if (faultNames[faultName]) faults[faultNames[faultName]] = true;
    let state = rules.createState(catalog.apps[appId], {
      seed: catalog.seed,
      designSystem: catalog.designSystem,
      longTextCopy: catalog.longText,
      inputs: inputsFrom(params),
      faults: faults,
      path: appPath(location.pathname),
      signedIn: params.get('signed') === '1' || appId !== 'atlas',
      workspaceId: params.get('workspace') || (appId === 'atlas' && params.get('signed') === '1' ? 'northwind' : null),
      subject: params.get('subject') || undefined,
      role: params.get('role') || undefined,
      taskCount: Number(params.get('tasks') || 24),
      productCount: Number(params.get('products') || 12),
      articleCount: Number(params.get('articles') || 4),
      longText: params.has('long'),
    });
    const storageKey = 'draftmaru-regression-' + appId;
    try {
      const raw = sessionStorage.getItem(storageKey);
      if (raw) state = rules.hydrate(state, JSON.parse(raw));
    } catch (error) { /* a blocked or old session falls back to the fresh fixture */ }
    const override = {};
    if (params.get('signed') === '1') override.signedIn = true;
    if (params.get('workspace')) override.workspaceId = params.get('workspace');
    if (params.get('role')) override.role = params.get('role');
    if (params.get('subject')) override.subject = params.get('subject');
    state = rules.withPath(state, appPath(location.pathname), override);
    function persist(mode) {
      try { sessionStorage.setItem(storageKey, JSON.stringify(rules.snapshot(state))); } catch (error) { /* quota or private mode */ }
      const url = mount + (state.path || '/') + location.search;
      if (mode === 'push') history.pushState({ list: state.list }, '', url);
      else history.replaceState({ list: state.list }, '', url);
    }
    window.addEventListener('popstate', function (event) {
      if (!event.state) return;
      // Back changes what is shown, not the orders, drafts and other data that were stored since.
      state = rules.withPath(state, appPath(location.pathname), { list: event.state.list, notice: null, dialog: null, focus: null });
      draw(state);
    });
    document.getElementById('app').addEventListener('click', async function (event) {
      const link = event.target.closest('a[href]');
      if (link) {
        const next = new URL(link.href, location.origin);
        if (next.origin === location.origin && next.pathname.indexOf(mount) === 0) {
          event.preventDefault();
          state = rules.dispatch(state, 'navigate', { path: appPath(next.pathname) });
          persist('push');
          draw(state);
        }
        return;
      }
      const button = event.target.closest('[data-action]');
      if (!button) return;
      event.preventDefault();
      const payload = fields(document);
      const app = event.currentTarget;
      const path = state.path;
      if (button.dataset.remote) {
        const decisionPayload = rules.payloadFor(state, button.dataset.action, payload);
        let failed = null;
        // Until the answer comes, a second click could reach the next page, and more text would be lost.
        app.inert = true;
        try {
          if (!await remoteAgrees(button, decisionPayload)) failed = rules.markMismatch(state);
        } catch (error) {
          failed = rules.withPath(state, state.path, { notice: { kind: 'error', text: '저장하지 못했습니다. 모의 서버를 다시 실행해 주세요. 입력은 그대로입니다.' } });
        } finally {
          app.inert = false;
        }
        if (failed) {
          state = failed;
          const typed = fields(document);
          draw(state);
          Object.keys(typed).forEach(function (id) { document.getElementById(id).value = typed[id]; });
          return;
        }
      }
      // The browser's Back still works during a request: the result belongs to PATH, and the page stays.
      const shown = state.path;
      state = rules.dispatch(rules.withPath(state, path), button.dataset.action, payload);
      if (shown !== path) state = rules.withPath(state, shown);
      persist(shown === path ? 'push' : 'replace');
      draw(state);
    });
    document.getElementById('app').addEventListener('input', function (event) {
      if (event.target.id !== 'list-filter') return;
      state = rules.dispatch(state, 'set-filter', { filter: event.target.value });
      persist('replace');
      // Keep the field itself, because a new one would break off the composition of a Korean syllable.
      const toolbar = event.target.parentNode;
      const next = document.implementation.createHTMLDocument();
      next.body.dataset.app = appId;
      next.body.innerHTML = '<div id="app"></div>';
      globalThis.RegressionPaint.paint(next, rules.view(state));
      const children = Array.from(next.querySelector('main').children);
      const place = children.findIndex(function (child) { return child.className === toolbar.className; });
      Array.from(toolbar.parentNode.children).forEach(function (child) { if (child !== toolbar) child.remove(); });
      toolbar.before(...children.slice(0, place));
      toolbar.after(...children.slice(place + 1));
    });
    persist('replace');
    draw(state);
  }).catch(function () {
    document.title = '목록을 불러오지 못했습니다';
    document.getElementById('app').textContent = '목록을 불러오지 못했습니다. 모의 서버를 다시 실행해 주세요.';
  });
})();
