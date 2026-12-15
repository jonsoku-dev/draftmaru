const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.resolve(__dirname, '..');
const json = (file) => JSON.parse(fs.readFileSync(path.join(root, file), 'utf8'));
const context = vm.createContext({
  setTimeout, clearTimeout,
  WORKSPACE_PANEL_CONTRACTS: json('library/panel-design/contracts.json'),
  WORKSPACE_READ_LIMITS: json('library/figma-profile/read-limits.json'),
  FLOW_CHAT_COPY: {
    defaultPrompt: {ko:'확인해 주세요.', en:'Please check the selection.', ja:'選択を確認してください。'},
    redactedEmail: {ko:'[생략]', en:'[omitted]', ja:'[省略]'},
  },
});
vm.runInContext(fs.readFileSync(path.join(root, 'figma-bridge/workspace_chat.js'), 'utf8') +
  '\nthis.chat = WorkspaceChat;', context);

async function run() {
  const requestId = '12345678-1234-4234-8234-123456789abc';
  const selection = [{id:'1:3', type:'TEXT', name:'Title sample@example.test', characters:'Author copy',
    x:0, y:0, width:40, height:20}];
  const app = {fileKey:'file', currentPage:{id:'0:1', name:'Page', selection}};
  const task = {key:'review', title:'Review', threadId:requestId, revision:'r1', fileKey:'file', pageId:'0:1'};
  const notices = [], requests = [];
  const handler = context.chat.open(app, task, {
    isCurrent: () => true,
    uiHtml:'',
    showUI(){},
    postMessage: value => notices.push(value),
    relay:{url:'http://localhost:4337', token:'a'.repeat(64)},
    async fetch(url, input) {requests.push(input); return {ok:true, json:async () => ({status:'queued'})};},
  });
  await handler.handle({type:'chat:prepare', requestId, locale:'ja', message:'', includeSelection:true});
  const preview = notices.at(-1).text;
  assert(preview?.startsWith('選択を確認してください。'), 'selection-only chat preview must use the selected language');
  assert.match(preview, /Title \[省略\]/);
  await handler.handle({type:'chat:queue', requestId, locale:'en'});
  assert.equal(JSON.parse(requests[0].body).text, preview);
  await handler.handle({type:'chat:queue', requestId});
  assert.equal(requests.length, 1);
  assert.equal(notices.at(-1).code, 'duplicate');
  assert.equal(notices.at(-1).message, undefined);
  handler.close();
}
run().catch(error => {console.error(error); process.exitCode = 1;});
