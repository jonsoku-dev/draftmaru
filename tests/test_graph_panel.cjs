const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const os = require('node:os');
const {execFileSync} = require('node:child_process');

const root = path.resolve(__dirname, '..');
const graphSyncSchema = JSON.parse(execFileSync(process.env.PYTHON || 'python3', ['-B', '-c',
  'import json,sys; sys.path.insert(0, sys.argv[1]); import graph_sync; sys.stdout.write(json.dumps(graph_sync.SCHEMA))',
  path.join(root, 'tools')], {encoding: 'utf8'}));
const {template, translations} = JSON.parse(execFileSync(process.env.PYTHON || 'python3', ['-B', '-c', 'import json,sys;from pathlib import Path;sys.path.insert(0,str(Path(sys.argv[1])/"tools"));from panel_components import render_components;from plugin_panel import panel_messages;print(json.dumps(dict(template=render_components((Path(sys.argv[1])/"figma-bridge/graph-panel.html").read_text(),"graph"), translations=panel_messages("graph"))))', root], {encoding: 'utf8'}));
const components = fs.readFileSync(path.join(root, 'figma-bridge/panel_components.js'), 'utf8');
const translate=(locale,key,params={})=>(translations[key]?.[locale]||key).replace(/\{(\w+)\}/g,(_,name)=>params[name]??'{'+name+'}');
const scripts = [...template.matchAll(/<script([^>]*)>([\s\S]*?)<\/script>/g)]
  .filter(([, attributes]) => !/\btype=["']application\/json["']/.test(attributes))
  .map(([, , source]) => source);
function panel(mode = 'sync', extra = {}, locale='ko') {
  const listeners=new Map();
  const posted = [], downloads = [], urls = new Map(), elements = new Map();
  class Element {
    constructor(tag) {this.tagName = tag; this.children = []; this.textContent = ''; this.dataset = {}; this.style={}; this.disabled = false; this.hidden = false;}
    appendChild(child) {this.children.push(child); return child;}
    replaceChildren(){this.children=[];}
    setAttribute(name, value) {this[name] = value;}
    removeAttribute(name) {delete this[name];}
    addEventListener(name, handler) {this[name] = handler;}
    focus() {this.focused = true;}
    remove() {}
    click() {if (this.disabled) return; if (this.tagName === 'a') downloads.push({name: this.download, blob: urls.get(this.href)}); else this.onclick?.();}
  }
  for (const match of template.matchAll(/<[^>]+\bid="([^"]+)"[^>]*>/g)) {
    const element = new Element(match[0].match(/^<([^\s>]+)/)[1]);
    element.disabled = /\bdisabled\b/.test(match[0]); element.hidden = /\bhidden\b/.test(match[0]);
    elements.set(match[1], element);
  }
  const config = {mode, session: 'test-session', file_key: '</script><unsafe>', page_id: 'page', pages: ['page', 'other'],
    collection_id: 'collection', graph_sha256: 'a'.repeat(64), main_ids: ['main'], instance_ids: ['instance'],
    components: [{id: '<unsafe>', fields: ['fontSize'], mains: 1, instances: 1}], changes: [],
    stats: {tokens: 2, components: 1, mains: 1, instances: 1, updates: 1, creates: 0, bindings: 1}, ...extra};
  elements.get('graph-panel-config').textContent = JSON.stringify(config);
  const parent = {postMessage(message) {posted.push(message.pluginMessage);}};
  const context = {document: {documentElement:{dataset:{}},getElementById: id => elements.get(id), createElement: tag => new Element(tag), body: new Element('body')},
    FlowUI:{get locale(){return locale;},t:(key,params)=>translate(locale,key,params),apply(){}},addEventListener(type,handler){const previous=listeners.get(type);listeners.set(type,previous?(...args)=>{previous(...args);handler(...args);}:handler);},parent, Blob, URL: {createObjectURL(blob) {const key = 'blob:' + urls.size; urls.set(key, blob); return key;}, revokeObjectURL() {}}, setTimeout() {}};
  context.window = context;
  vm.runInNewContext(components, context);
  for (const script of scripts) vm.runInNewContext(script, context);
  return {elements, posted, downloads, locale(code){locale=code;listeners.get('flow:locale')();},key(key){listeners.get('keydown')({key,preventDefault(){}});},receive(message, source = parent) {
    const event = {source, data: {pluginMessage: {session: config.session, ...message}}};
    context.onmessage(event);
    listeners.get('message')(event);
  }};
}

test('sync asks for explicit scope confirmation, then sends one apply and blocks duplicate work', () => {
  const p = panel();
  assert.equal(p.elements.get('evidence-section').hidden, true);
  assert.equal(p.elements.get('status').hidden, true);
  p.elements.get('apply').click(); assert.equal(p.posted.length, 0);
  p.elements.get('review').click(); assert.equal(p.elements.get('confirmation').hidden, false);
  assert.match(p.elements.get('impact-summary').textContent, /값 변경 1개/);
  assert.equal(p.elements.get('impact').children[0].textContent, '<unsafe>: 글자 크기 · 메인 1개 / 인스턴스 1개');
  assert.equal(p.elements.get('review')['aria-expanded'], 'true');
  p.elements.get('cancel').click();
  assert.equal(p.elements.get('confirmation').hidden, true);
  assert.equal(p.elements.get('review').focused, true);
  assert.equal(p.posted.length, 0);
  p.elements.get('review').click();
  p.elements.get('apply').click(); p.elements.get('apply').click(); p.elements.get('read').click();
  assert.equal(JSON.stringify(p.posted), '[{"type":"apply","session":"test-session"}]');
  assert.equal(p.elements.get('status').dataset.state, 'busy');
  assert.equal(p.elements.get('read').disabled, true);
  assert.equal(p.elements.get('status')['aria-busy'], 'true');
});

test('sync shows each change with its targets and applies only the selected changes', () => {
  const changes = [
    {identity: 'a', name: 'color/action', before: '1', after: '2', targets: ['button.fill', 'link.fill']},
    {identity: 'b', name: 'color/quiet', before: '1', after: '2'},
  ];
  const p = panel('sync', {changes, selection_manifest: {plan_sha256: 'b'.repeat(64), changes}});
  const labels = () => p.elements.get('impact').children.filter(row => row.className === 'change-card').map(row => row.children.at(-1).children);
  const count = value => assert.equal(p.elements.get('selection-count').textContent, translate('ko', 'graph.selectionCount', {count: value}));
  assert.deepEqual(labels().map(([, targets]) => targets.textContent),
    ['button.fill, link.fill', 'color/quiet'].map(targets => translate('ko', 'graph.selectionTargets', {targets})));
  count(2);
  p.elements.get('review').click();
  labels()[0][0].onchange(); count(1);
  labels()[1][0].onchange(); count(0);
  assert.equal(p.elements.get('apply').disabled, true);
  p.elements.get('apply').click(); assert.equal(p.posted.length, 0, 'an empty selection applies nothing');
  p.elements.get('select-all').click(); count(2);
  labels()[1][0].onchange();
  p.elements.get('apply').click();
  assert.equal(JSON.stringify(p.posted), JSON.stringify([{type: 'apply', session: 'test-session', protocol: 2, plan_sha256: 'b'.repeat(64), selected_ids: ['a']}]));
});

test('actual readback downloads unchanged, stays available after errors, and reports recovery conflicts', async () => {
  const p = panel();
  p.elements.get('read').click();
  const actual = {schema: 'figma-flow-graph-token-readback-v1', tokens: [{key: 'size', resolved: 19}], components: []};
  p.receive({operation: 'read', readback: actual});
  assert.equal(p.elements.get('status').dataset.state, 'success');
  assert.deepEqual(JSON.parse(await p.downloads[0].blob.text()), actual);
  p.receive({error: 'Read failed'});
  assert.equal(p.elements.get('status').dataset.state, 'error');
  assert.equal(p.elements.get('download').disabled, false);
  p.elements.get('download').click();
  assert.deepEqual(JSON.parse(await p.downloads[1].blob.text()), actual);
  const failure = {schema: actual.schema, status: 'rollback-conflict', error: 'Changed externally', rollback_conflicts: [{kind: 'binding-changed', node_id: 'main'}]};
  p.receive({error: failure.error, readback: failure, rollback_conflicts: failure.rollback_conflicts});
  assert.equal(p.elements.get('status-title').textContent, '복구 확인이 필요합니다');
  assert.deepEqual(JSON.parse(await p.downloads[2].blob.text()), failure);
  assert.match(p.elements.get('report').textContent, /binding-changed/);
});

test('discovery only reads, accepts Figma relay frames and rejects unrelated sessions', () => {
  const p = panel('discovery');
  assert.equal(p.elements.get('review').hidden, true);
  p.elements.get('apply').click(); assert.equal(p.posted.length, 0);
  p.elements.get('read').click(); assert.equal(JSON.stringify(p.posted), '[{"type":"read","session":"test-session"}]');
  p.receive({session: 'unrelated', readback: {nodes: [], variables: []}}, {});
  assert.equal(p.elements.get('status').dataset.state, 'busy');
  p.receive({readback: {schema: 'figma-flow-graph-native-discovery-v1', nodes: [{id: 'actual'}], variables: [{id: 'variable'}]}}, {});
  assert.match(p.elements.get('status-body').textContent, /노드 1개 · 변수 1개/);
  assert.equal(p.downloads[0].name, 'graph-native-discovery.json');
});

test('packaged sync host uses themed HTML and returns downloadable failure evidence on preflight errors', async () => {
  const shown = [], messages = [];
  const figma = {fileKey: 'actual-file', currentPage: {id: 'actual-page'}, showUI(...args) {shown.push(args);}, ui: {postMessage(message) {messages.push(message);}}};
  const context = {figma, GRAPH_PANEL_SESSION: 'host-session', __html__: '<html>packaged panel</html>', GRAPH_SYNC_SCHEMA: graphSyncSchema, GRAPH_SYNC_PLAN: {schema: graphSyncSchema, graph_sha256: 'a'.repeat(64), file_key: 'expected-file', page_id: 'expected-page', collection_id: 'expected-collection'}};
  vm.runInNewContext(fs.readFileSync(path.join(root, 'figma-bridge/graph_token_sync.js'), 'utf8'), context);
  assert.equal(shown[0][0], context.__html__); assert.equal(shown[0][1].themeColors, true); assert.equal(shown[0][1].height, 470);
  const pending = figma.ui.onmessage({type: 'read', session: 'host-session'});
  await figma.ui.onmessage({type: 'read', session: 'host-session'}); await pending;
  assert.equal(messages.length, 2);
  assert.equal(messages[0].state, 'busy');
  assert.equal(messages[1].readback.status, 'failed');
  assert.equal(messages[1].readback.file_key, 'actual-file');
  assert.equal(messages[1].readback.expected_scope.file_key, 'expected-file');
  assert.match(messages[1].readback.error, /wrong file/);
  assert.equal(messages[1].readback.tokens, undefined);
  Object.defineProperty(figma, 'fileKey', {get() {throw Error('fileKey unavailable without private API');}});
  await figma.ui.onmessage({type: 'read', session: 'host-session'});
  assert.equal(messages.at(-1).readback.status, 'failed');
  assert.equal(messages.at(-1).readback.file_key, null);
  assert.match(messages.at(-1).readback.error, /private API/);
  await figma.ui.onmessage({type: 'read', session: 'host-session'});
  assert.equal(messages.length, 6);
  Object.defineProperty(figma, 'fileKey', {get() {return undefined;}});
  await figma.ui.onmessage({type: 'read', session: 'host-session'});
  assert.equal(messages.at(-1).readback.status, 'failed');
  assert.equal(messages.at(-1).readback.file_key, null);
});

test('normal discovery bundle is self-contained and preserves failure evidence from actual scope checks', async () => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'graph-panel-'));
  try {
    const out = path.join(temporary, 'discovery');
    execFileSync('python3', ['tools/graph_sync.py', 'discover', '--file-key', 'expected', '--page-id', 'page', '--out', out], {cwd: root});
    const manifest = JSON.parse(fs.readFileSync(path.join(out, 'manifest.json')));
    const html = fs.readFileSync(path.join(out, manifest.ui), 'utf8');
    const session = JSON.parse(html.match(/<script id="graph-panel-config" type="application\/json">(.*?)<\/script>/s)[1]).session;
    assert.equal(manifest.enablePrivatePluginApi, true);
    assert.match(html, /body class="panel"/); assert.match(html, /Figma Flow/);
    assert.doesNotMatch(html, /FIGMA_FLOW_PANEL_CSS|__GRAPH_PANEL_CONFIG__|<script src=|<link /);
    const shown = [], messages = [];
    const figma = {fileKey: 'actual', currentPage: {id: 'page'}, showUI(...args) {shown.push(args);}, ui: {postMessage(message) {messages.push(message);}}};
    vm.runInNewContext(fs.readFileSync(path.join(out, 'code.js'), 'utf8'), {figma, __html__: html});
    assert.equal(shown[0][0], html); assert.equal(shown[0][1].themeColors, true); assert.equal(shown[0][1].height, 390);
    await figma.ui.onmessage({type: 'read', session});
    assert.equal(messages[1].readback.status, 'failed');
    assert.equal(messages[1].readback.fileKey, 'actual');
    assert.equal(messages[1].readback.expected_scope.file_key, 'expected');
    assert.equal(messages[1].readback.nodes, undefined);
    Object.defineProperty(figma, 'fileKey', {get() {throw Error('fileKey unavailable');}});
    await figma.ui.onmessage({type: 'read', session});
    assert.equal(messages.at(-1).readback.fileKey, null);
    assert.equal(messages.at(-1).readback.status, 'failed');
    assert.match(messages.at(-1).readback.error, /fileKey unavailable/);
  } finally {fs.rmSync(temporary, {recursive: true, force: true});}
});

for(const locale of ['ko','en','ja'])test('localized visual confirmation '+locale,()=>{
  const changes=[{name:'color/primary',before:'{"r":0,"g":0,"b":0}',after:'"#abcdef"'},
    {name:'type/button',before:'14',after:'18'},{name:'space/padding',before:'16',after:'24'}];
  const p=panel('sync',{changes},locale);
  assert.equal(p.elements.get('title').textContent,translations['graph.title'][locale]);
  p.elements.get('review').click();
  const cards=p.elements.get('impact').children.filter(c=>c.className==='change-card');
  assert.equal(cards.length,3);
  assert.equal(cards[0].children[1].children[0].children[1].style.backgroundColor,'rgba(0,0,0,1)');
  assert.ok(cards[0].children[1].children[0].children[1]['aria-label'].includes(changes[0].before));
  assert.equal(cards[1].children[1].children[1].children[1].style.fontSize,'18px');
  assert.equal(cards[2].children[1].children[1].children[1].style.width,'24px');
  assert.equal(cards[2].children[1].children[1].children[2].textContent,'24');
  p.key('Escape');assert.equal(p.elements.get('confirmation').hidden,true);
  p.elements.get('read').click();p.receive({readback:{nodes:[],variables:[]}});
  p.locale(locale==='en'?'ja':'en');
  assert.equal(p.elements.get('download').disabled,false);assert.equal(p.posted.length,1);
});
test('graph diagnostics refresh with the locale and keep the same JSON download', async () => {
  const p = panel('discovery');
  const audit = p.elements.get('audit-text');
  const markdown = p.elements.get('audit-download-md');
  const json = p.elements.get('audit-download-json');
  assert.match(audit.value, /^# Figma Flow 진단 기록$/m);
  json.click();
  const initial = await p.downloads.at(-1).blob.text();

  for (const [locale, title, readHeading, missingRead] of [
    ['en', 'Figma Flow diagnostic record', 'Native read coverage', 'This export contains neither a summary nor a full read.'],
    ['ja', 'Figma Flow 診断記録', 'ネイティブ読み取りの範囲', 'この書き出しには要約読み取りも全体読み取りも含まれていません。'],
  ]) {
    p.locale(locale);
    assert.ok(audit.value.startsWith('# ' + title + '\n'));
    assert.ok(audit.value.includes('## ' + readHeading + '\n'));
    assert.ok(audit.value.includes(missingRead));
    assert.ok(audit.value.includes('```json\n' + initial + '\n```'));
    markdown.click();
    assert.equal(p.downloads.at(-1).name, 'figma-flow-audit.md');
    assert.equal(await p.downloads.at(-1).blob.text(), audit.value);
    json.click();
    assert.equal(p.downloads.at(-1).name, 'figma-flow-audit.json');
    assert.equal(await p.downloads.at(-1).blob.text(), initial);
  }
});

test('live diagnostic outcomes and coverage switch language without changing evidence', async () => {
  const p = panel('discovery', {
    pairing: {state: 'paired', freshness: 'fresh'}, runtime_freshness: 'not-observed',
    input_summary: [{ref: '표지.png', kind: 'image', status: '404'}],
    dependency_freshness: [{label: '원본', freshness: 'stale'}],
    uncertainty: {blocked_write: true, reasons: ['unresolved-native-operation', '직접 입력한 사유']},
  });
  p.receive({operation: 'native-summary', readback: {schema: 'figma-flow-native-read-summary-v1', pageId: 'page',
    coverage: {profile: 'summary', nodeIds: ['1:2'], fields: ['width', 'custom-field'], omitted: ['styles', 'textSegments'], complete: false}}});
  p.receive({operation: 'read', error: '직접 입력한 오류'});
  const markdown = () => p.elements.get('audit-text').value.split('```json\n')[0];
  const download = async id => {p.elements.get(id).click();return p.downloads.at(-1).blob.text();};
  const canonical = await download('audit-download-json');
  const record = JSON.parse(canonical);
  assert.equal(record.lifecycle[0].phase, 'native-summary');
  assert.equal(record.lifecycle[1].status, 'error');
  assert.deepEqual(record.native_read.omitted, ['styles', 'textSegments']);
  assert.deepEqual(record.uncertainty.reasons, ['unresolved-native-operation', '직접 입력한 사유']);
  for (const [locale, expected] of [
    ['en', ['Read width/height summary · Observed', 'Read native values · Error', 'Profile: Summary', 'Width, custom-field', 'Styles, Text segments', 'Image · Missing', '원본: Stale revision', 'An earlier native operation is unresolved.', 'Pairing: Paired']],
    ['ja', ['幅・高さの要約を読み取る · 観測済み', 'ネイティブ値を読み取り · エラー', 'プロファイル: 要約', '幅, custom-field', 'スタイル, テキスト区間', '画像 · 欠落', '원본: 古いリビジョン', '以前のネイティブ操作の結果が確定していません。', 'ペアリング: ペアリング済み']],
  ]) {
    p.locale(locale);
    for (const text of [...expected, '표지.png', '직접 입력한 사유', '직접 입력한 오류']) assert.ok(markdown().includes(text), text);
    assert.equal(await download('audit-download-md'), p.elements.get('audit-text').value);
    assert.equal(await download('audit-download-json'), canonical);
  }
});

test('graph catalogue has all three locales and static labels',()=>{
  for(const [key,values]of Object.entries(translations))for(const locale of ['ko','en','ja'])assert.ok(values[locale],key+' '+locale);
  for(const match of template.matchAll(/data-i18n(?:-[a-z]+)?="([^"]+)"/g))assert.ok(translations[match[1]],match[1]);
  assert.match(template,/data-flow-view="graph"/);
});
