/* Per-installation storage. File scope prevents a seat declared in one team
   being applied to another team's file when the API cannot identify the team. */
function createWorkspaceProfile(api, policy, runtime) {
  const defaults = { plan: 'unknown', seat: 'unknown' };
  let active = null;
  let pending = Promise.resolve();
  let initialIdentityChecked = false;

  function safely(fn) {
    try { return fn(); } catch (_) { return null; }
  }

  function observe(locale, fields = Object.keys(policy.contextFields)) {
    const readers = {
      user: () => api.currentUser, page: () => api.currentPage, document: () => api.root,
      plugin: () => api, runtime: () => runtime, ui: () => ({locale})
    };
    const sources = new Map();
    const context = {};
    for (const key of fields) {
      const [source, property] = policy.contextFields[key];
      if (!sources.has(source)) sources.set(source, safely(readers[source]));
      const value = safely(() => sources.get(source)[property]);
      context[key] = typeof value === 'string' && value.trim() ? value : null;
    }
    return context;
  }

  function sameScope(left, right) {
    return !!left && left.userId === right.userId && left.fileKey === right.fileKey &&
      left.editorType === right.editorType && left.mode === right.mode;
  }

  function valid(value) {
    return value && typeof value === 'object' && !Array.isArray(value) &&
      policy.options.plans.includes(value.plan) && policy.options.seats.includes(value.seat);
  }

  function projection(state, context) {
    const declared = { ...state.declared };
    return {
      schemaVersion: policy.version, needsSetup: !state.resolved, storage: state.storage,
      context, declared,
      capabilities: evaluateProfileCapabilities(policy, context, declared, state.resolved),
      source: {
        plan: declared.plan === 'unknown' ? 'unknown' : 'user',
        seat: declared.seat === 'unknown' ? 'unknown' : 'user'
      }
    };
  }

  function schedule(operation) {
    const result = pending.then(operation);
    pending = result.catch(() => {});
    return result;
  }

  const scopeFields = ['userId', 'fileKey', 'pageId', 'editorType', 'mode'];

  function assertCurrent(context) {
    const latest = observe(null, scopeFields);
    if (!sameScope(context, latest) || context.pageId !== latest.pageId) throw Error('The Figma profile scope changed.');
  }

  async function resolve(context) {
    assertCurrent(context);
    const previous = sameScope(active?.context, context) ? active : null;
    const state = {
      context, declared: defaults, resolved: false, storage: 'session', observed: previous?.observed,
      localFallback: previous?.localFallback
    };
    const storage = safely(() => api.clientStorage);
    if (storage && context.userId && context.fileKey && context.pageId) {
      const key = 'figma-flow-profile-v' + policy.version + ':' +
        encodeURIComponent(context.userId) + ':' + encodeURIComponent(context.fileKey);
      state.key = key;
      try {
        const saved = await storage.getAsync(key + ':settings');
        assertCurrent(context);
        const hasDeclaration = saved?.version === policy.version && valid(saved);
        if (hasDeclaration) state.declared = {plan: saved.plan, seat: saved.seat};
        const stamp = JSON.stringify(context);
        if (state.observed !== stamp) {
          await storage.setAsync(key + ':context', {
            version: policy.version, observedAt: new Date().toISOString(), context
          });
          state.observed = stamp;
        }
        state.storage = 'local';
        // Only undefined means an absent key in Figma clientStorage. Corrupt data cannot grant access.
        state.resolved = hasDeclaration || (saved === undefined && matchesProfileFact(policy.facts.designSurface, context));
      } catch (_) {
        state.storage = 'session';
      }
    }
    if (state.localFallback) {
      state.storage = 'session';
      state.declared = state.localFallback;
      state.resolved = false;
    }
    assertCurrent(context);
    active = state;
    return state;
  }

  function allowsOperation(operation) {
    const capability = policy.operations[operation];
    if (typeof capability !== 'string') return policy.passthrough.includes(operation);
    const context = observe(null, scopeFields);
    const current = context.pageId && sameScope(active?.context, context) && active.context.pageId === context.pageId ? active : null;
    return !!capability && evaluateProfileCapabilities(policy, context,
      current ? current.declared : defaults, !!current?.resolved)[capability] === true;
  }

  return {
    load(locale) {
      const context = observe(locale);
      return schedule(async () => {
        let current = context;
        // Desktop can expose the file before the current-user getter is ready.
        if (!initialIdentityChecked && !current.userId && typeof setTimeout === 'function') {
          for (const delay of [100, 250, 500]) {
            await new Promise(done => setTimeout(done, delay));
            current = observe(locale);
            if (current.fileKey !== context.fileKey || current.pageId !== context.pageId) {
              throw Error('The Figma profile scope changed.');
            }
            if (current.userId) break;
          }
        }
        initialIdentityChecked = true;
        return projection(await resolve(current), current);
      });
    },
    save(declared, locale, isCurrent = () => true) {
      const context = observe(locale);
      if (!valid(declared)) return Promise.reject(Error('Profile values must be listed in the policy.'));
      if (!active || !sameScope(active.context, context)) {
        return Promise.reject(Error('Profile does not match the current Figma user and file.'));
      }
      const choice = { plan: declared.plan, seat: declared.seat };
      return schedule(async () => {
        const state = await resolve(context);
        assertCurrent(context);
        if (!isCurrent()) {
          throw Error('The Figma settings session changed before saving.');
        }
        const storage = safely(() => api.clientStorage);
        state.localFallback = choice;
        state.storage = 'session';
        if (state.key && storage) {
          try {
            await storage.setAsync(state.key + ':settings', {
              version: policy.version, ...choice, confirmedAt: new Date().toISOString()
            });
            state.storage = 'local';
            state.localFallback = null;
          } catch (_) { /* A session-only preference cannot enable editing. */ }
        }
        assertCurrent(context);
        state.declared = choice;
        state.resolved = state.storage === 'local';
        return projection(state, context);
      });
    },
    allowsOperation,
    async admitOperation(operation) {
      if (profileOperationNeedsAdmission(policy, operation)) {
        const context = observe(active && active.context.locale);
        if (!sameScope(active?.context, context)) return false;
        await schedule(() => resolve(context));
      }
      return allowsOperation(operation);
    }
  };
}
