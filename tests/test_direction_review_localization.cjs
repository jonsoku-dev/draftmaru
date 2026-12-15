const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const {host, packet} = require('./helpers/finalize_native_build_reads.cjs');

const root = path.join(__dirname, '..');

function start(draft, readable = false) {
  const {figma, initialPage} = host(draft);
  const messages = [];
  figma.ui.postMessage = message => messages.push(message);
  const code = execFileSync(process.env.PYTHON || 'python3', ['-B', '-c', `
import json, pathlib, sys
sys.path[:0] = ['tools', 'tests']
from figma_draft import HELPERS, review_plugin_code
from specification_contract import derive_specifications
from test_specification_contract import fixture
packet = json.load(sys.stdin)
if sys.argv[1] == 'readable':
    for candidate in packet['candidates']:
        source = fixture()
        source['specification_locale'] = candidate['graph']['specification_locale']
        screen, action = derive_specifications(source)
        specs = {note['id']: dict(screen, id=note['id']) for note in candidate['notes']}
        for note in candidate['action_notes'].values():
            note['id'] = note['action']
            specs[note['id']] = dict(action, id=note['id'])
        candidate['specifications'] = specs
bridge = pathlib.Path('figma-bridge')
print(review_plugin_code(json.dumps(packet), '\\n'.join((bridge / name).read_text() for name in HELPERS), (bridge / 'direction_review.js').read_text()))
`, readable ? 'readable' : 'legacy'], {input: JSON.stringify(draft), cwd: root, encoding: 'utf8'});
  vm.runInNewContext(code, {figma, __html__: ''});
  return {figma, initialPage, messages};
}

const expectations = {
  ko: {heading: '주석 읽기', purpose: '목적', link: '화면·조작으로 이동', palette: '의미 있는 컴포넌트 팔레트',
       label: '문구', clicked: '검토 시작', documentation: '동작: open\n상태: ready\n용도: Open the next screen', draft: 'DRAFT'},
  en: {heading: 'Design notes', purpose: 'Purpose', link: 'Go to screen or control', palette: 'Component palette',
       label: 'Label', clicked: 'Start review', documentation: 'Action: open\nState: ready\nUse: Open the next screen', draft: 'DRAFT'},
  ja: {heading: 'デザイン注釈', purpose: '目的', link: '画面・操作に移動', palette: 'コンポーネントパレット',
       label: 'ラベル', clicked: 'レビューを開始', documentation: '操作: open\n状態: ready\n用途: Open the next screen', draft: '下書き'},
};

for (const [locale, expected] of Object.entries(expectations)) {
  test(`compiled direction review authors ${locale} canvas copy independently of the panel locale`, async () => {
    const draft = packet(2);
    const [candidate] = draft.candidates;
    if (locale !== 'ko') candidate.graph.specification_locale = locale;
    candidate.title = '사용자 {title} · Candidate';
    const {figma, messages} = start(draft);
    await figma.ui.onmessage({type: 'draft-review', locale: 'en'});
    const createStatus = messages.find(message => message.messageKey === 'review.native.creating');
    assert.equal(createStatus.message, 'Creating review frames, text, annotations and palettes…');
    const result = messages.find(message => message.type === 'readback')?.data;
    assert.ok(result, messages.at(-1)?.message);

    const page = figma.currentPage;
    const find = key => page.findOne(node => node.data.semanticKey === key);
    const screen = find('app.desktop.s0');
    const board = find('review.notes.app');
    const entry = find('review.notes.app:desktop|s0|screen0');
    const set = find('app.desktop.component-set');
    const palette = figma.root.findOne(node => node.id === result.palettes.app.libraryId);

    assert.equal(page.name, `${expected.draft} · ${candidate.title} · aaaaaaaa`);
    assert.equal(board.name, `${expected.heading} · ${candidate.title}`);
    assert.match(entry.characters, new RegExp(expected.purpose + ': Review Screen 0'));
    assert.ok(entry.characters.endsWith(expected.link));
    assert.equal(entry.getRangeHyperlink(0, entry.characters.length).value, screen.id);
    assert.ok(screen.annotations[0].label.includes(expected.purpose + ': Review Screen 0'));
    assert.equal(find('app.desktop.s0.title').characters, 'Title');
    assert.equal(find('app.desktop.s0.open').children[0].characters, 'Open');
    assert.ok(Object.keys(set.componentPropertyDefinitions)[0].startsWith(expected.label + '#'));
    assert.equal(palette.name, `${candidate.title} · ${expected.palette}`);
    assert.ok(palette.findOne(node => node.characters === expected.documentation));
    assert.ok(page.flowStartingPoints[0].name.endsWith(expected.clicked));
    assert.equal(result.page_owner, draft.instance_sha256);
    assert.equal(result.packet_sha256, draft.packet_sha256);
    assert.equal(result.noteFrames.app.entries[0].targetId, screen.id);
    assert.equal(result.noteFrames.app.entries[0].textNodeId, entry.id);
  });
}

test('readable Japanese board preserves the compiled specification and connected binding', async () => {
  const draft = packet(2);
  draft.candidates[0].graph.specification_locale = 'ja';
  const {figma, messages} = start(draft, true);
  await figma.ui.onmessage({type: 'draft-review', locale: 'ko'});
  const result = messages.find(message => message.type === 'readback')?.data;
  assert.ok(result, messages.at(-1)?.message);
  const page = figma.currentPage;
  const board = page.findOne(node => node.data.semanticKey === 'review.notes.app');
  const heading = board.findOne(node => node.data.semanticKey === 'review.notes.app:title');
  const control = page.findOne(node => node.data.semanticKey === 'app.desktop.s0.open');
  assert.equal(heading.characters, 'デザイン注釈 · Build read oracle');
  const row = result.nodes.find(node => node.id === control.id);
  assert.equal(row.specification_status, 'observed');
  assert.equal(row.specification.specification.locale, 'ja');
  assert.ok(control.annotations[0].labelMarkdown.includes('선택한 목적지의 답장 화면을 연다.'));
  assert.ok(control.annotations[0].labelMarkdown.includes('仕様の詳細を見る'));
});

test('wrong-file review and receipt use the panel locale without writing to the document', async () => {
  const {figma, initialPage, messages} = start(packet(2));
  figma.fileKey = 'wrong';
  await figma.ui.onmessage({type: 'draft-review', locale: 'ja'});
  assert.equal(figma.currentPage, initialPage);
  assert.equal(figma.root.children.length, 1);
  assert.match(messages.at(-1).message, /指定されたFigmaファイルで実行/);
  await figma.ui.onmessage({type: 'receipt', passed: false, locale: 'en'});
  assert.equal(messages.at(-1).messageKey, 'review.native.rejected');
  assert.equal(messages.at(-1).message, 'Review verification failed. Check the result JSON.');
});

test('selected production localizes its page and status while retaining scope and source pins', async () => {
  const draft = packet(2);
  draft.candidates[0].graph.specification_locale = 'ja';
  draft.schema = 'figma-flow-native-selected-production-v1';
  draft.scope = 'selected-production';
  draft.production_admitted = true;
  draft.sourceSelection = {candidate_id: 'app', sha256: 'e'.repeat(64), candidate_sha256: 'd'.repeat(64), review_layout_sha256: 'c'.repeat(64)};
  draft.candidate_pins.app = draft.sourceSelection.candidate_sha256;
  draft.change_request = {sha256: 'f'.repeat(64)};
  draft.production_graph = {sha256: 'a'.repeat(64)};
  const {figma, messages} = start(draft, true);
  await figma.ui.onmessage({type: 'draft-review', locale: 'en'});
  const result = messages.find(message => message.type === 'readback')?.data;
  assert.ok(result, messages.at(-1)?.message);
  assert.equal(figma.currentPage.name, '本制作 · Build read oracle · aaaaaaaa');
  assert.ok(figma.currentPage.flowStartingPoints[0].name.endsWith('プロトタイプを開始'));
  assert.equal(result.scope, 'selected-production');
  assert.equal(result.production_admitted, true);
  assert.deepEqual(JSON.parse(JSON.stringify(result.sourceSelection)), draft.sourceSelection);
  assert.equal(messages.at(-1).messageKey, 'review.native.productionCreated');
});
