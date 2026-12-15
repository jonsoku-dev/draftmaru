const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function openProfile() {
  const read = name => fs.readFileSync(path.resolve(__dirname, '..', name), 'utf8');
  const policy = JSON.parse(read('library/figma-profile/policy.json'));
  const env = vm.createContext({});
  vm.runInContext(read('figma-bridge/profile_policy.js') + '\n' + read('figma-bridge/workspace_profile.js'), env);
  const store = new Map();
  const api = {
    editorType: 'figma', mode: 'default', currentUser: {id: 'member'}, fileKey: 'file',
    currentPage: {id: '1:2'}, root: {name: 'Test'},
    clientStorage: {
      getAsync: async key => store.get(key),
      setAsync: async (key, value) => { store.set(key, value); }
    }
  };
  return {api, store, profile: env.createWorkspaceProfile(api, policy, {})};
}

test('Design opens without profile input and never manufactures a saved declaration', async () => {
  const {profile, store} = openProfile();
  const result = await profile.load('ko');
  assert.equal(result.needsSetup, false, 'scoped Design must not require manual profile setup');
  assert.equal(result.declared.plan, 'unknown');
  assert.equal(result.declared.seat, 'unknown');
  assert.equal(result.source.plan, 'unknown');
  assert.equal(result.source.seat, 'unknown');
  assert.equal(result.capabilities.devHandoff, false);
  assert.equal(result.capabilities.devInspect, false);
  assert.equal(result.capabilities.designEdit, true);
  assert.equal(await profile.admitOperation('apply'), true);
  assert.equal(await profile.admitOperation('unlisted'), false);
  assert.equal([...store.keys()].some(key => key.endsWith(':settings')), false);
  assert.equal(JSON.stringify([...store.values()]).includes('confirmedAt'), false);
});

test('a storage failure invalidates a previously writable profile at dispatch', async () => {
  const {api, profile, store} = openProfile();
  store.set('figma-flow-profile-v1:member:file:settings', {version: 1, plan: 'professional', seat: 'full'});
  assert.equal((await profile.load('en')).capabilities.designEdit, true);
  api.clientStorage.getAsync = async () => { throw Error('storage inaccessible'); };
  assert.equal(await profile.admitOperation('apply'), false, 'failed lookup must invalidate cached edit access');
  assert.equal(await profile.admitOperation('read'), true);
});

test('saved restrictions and invalid records cannot be replaced by automatic defaults', async () => {
  const {profile, store} = openProfile();
  const key = 'figma-flow-profile-v1:member:file:settings';
  for (const value of [null, false, {}, {version: 2, plan: 'starter', seat: 'full'},
    ...['view', 'collab', 'dev', 'invalid'].map(seat => ({version: 1, plan: 'professional', seat}))]) {
    store.set(key, value);
    const result = await profile.load('ja');
    assert.equal(result.capabilities.designEdit, false);
    assert.equal(await profile.admitOperation('create'), false);
    assert.equal(await profile.admitOperation('read'), true);
    assert.equal(store.get(key), value);
  }
});

test('missing scope and changes after observation prevent authoring', async () => {
  for (const mutation of [
    {currentUser: null}, {fileKey: undefined}, {currentPage: null}, {mode: 'textreview'},
    {editorType: 'dev', mode: 'inspect'}, {clientStorage: undefined}
  ]) {
    const {api, profile} = openProfile();
    Object.assign(api, mutation);
    assert.equal((await profile.load('en')).capabilities.designEdit, false);
    assert.equal(await profile.admitOperation('apply'), false);
  }
  for (const change of [{currentUser: {id: 'other'}}, {fileKey: 'other'}, {mode: 'textreview'}]) {
    const {api, profile} = openProfile();
    await profile.load('en');
    Object.assign(api, change);
    assert.equal(await profile.admitOperation('apply'), false);
  }
});
