const test=require('node:test')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const root=path.join(__dirname,'..')
const catalogue=JSON.parse(fs.readFileSync(path.join(root,'figma-bridge/locales/relay.json'),'utf8'))
const live={status:'live',selection:[],selectionTotal:0,lastResult:null,resultDetail:null,diagnostics:null,profile:{needsSetup:false}}
const states=[
  [{status:'offline',diagnostics:{reason:'missing-control-config'}},'missing-control-config',true],
  [{status:'offline',diagnostics:{reason:'server-unreachable'}},'server-unreachable',true],
  [{status:'offline',diagnostics:{reason:'control-auth-rejected'}},'control-auth-rejected',true],
  [{status:'offline',diagnostics:{reason:'control-request-rejected'}},'control-request-rejected',true],
  [{status:'offline',diagnostics:{reason:'control-request-rejected',code:'payload-limit-exceeded'}},'payload-limit-exceeded',true],
  [{status:'offline',diagnostics:{reason:'',code:'relay-context-unavailable'}},'relay-context-unavailable',true],
  [{status:'uncertain',diagnostics:{reason:'context-mismatch'}},'context-mismatch',true],
  [{status:'uncertain',diagnostics:{reason:'stale-runtime'}},'stale-runtime',true],
  [{status:'uncertain',diagnostics:{reason:'stale-server'}},'stale-server',true],
  [{status:'offline',diagnostics:{reason:'plugin-error'}},'plugin-error',true],
  [{status:'offline',diagnostics:{reason:'file-key-unavailable'}},'file-key-unavailable',false],
  [{staleSince:1},'figma-silent',false],
  [{staleSince:1,status:'busy'},'result-unconfirmed',true],
  [{lastResult:'uncertain'},'result-unconfirmed',true],
  [{lastResult:'error'},'result-error',true],
  [{lastResult:'error',resultDetail:{code:'profile-save-failed'}},'profile-not-saved',true],
  [{lastResult:'partial',resultDetail:{failed:1,total:3}},'result-partial',true],
  [{lastResult:'partial'},'result-unconfirmed',true],
  [{profile:{needsSetup:true}},'profile-unverified',true],
]

test('each observed problem has one guide, and a lost connection comes before an old result',async()=>{
  const {codexGuide}=await import('../panel-ui/src/codexGuide.mjs')
  for(const [change,key,prompt] of states)assert.deepEqual(codexGuide({...live,...change}),{key,prompt},JSON.stringify(change))
  assert.equal(codexGuide({...live,status:'offline',lastResult:'error',diagnostics:{reason:'server-unreachable'}}).key,'server-unreachable')
  for(const change of [{},{status:'busy',lastResult:'error'},{status:'offline'},{diagnostics:{reason:'toString'}}])assert.equal(codexGuide({...live,...change}),null,JSON.stringify(change))
})

test('a message about a broken connection says to check an interrupted task before running it again',()=>{
  for(const reason of ['server-unreachable','control-auth-rejected','control-request-rejected','plugin-error'])
    for(const [locale,words] of [['ko',/다시 실행하지 (말고|마세요)/],['en',/before running it again|Do not run the same task again/],['ja',/再実行(せずに|しないで)/]])
      assert.match(catalogue['relay.prompt.'+reason][locale],words,reason+' '+locale)
})

test('suggestions follow the selection and appear only on a healthy connection',async()=>{
  const {codexSuggestions}=await import('../panel-ui/src/codexGuide.mjs')
  assert.deepEqual(codexSuggestions(live),['selection-none'])
  assert.deepEqual(codexSuggestions({...live,selectionTotal:1}),['selection-one'])
  assert.deepEqual(codexSuggestions({...live,selectionTotal:4,lastResult:'ok'}),['work-done','selection-many'])
  for(const change of [{status:'offline'},{status:'busy'},{lastResult:'error'},{staleSince:1}])assert.deepEqual(codexSuggestions({...live,...change}),[])
})

test('every guide, message and suggestion is written, and none is left unused',()=>{
  const expected=new Set(['relay.prompt.copy','relay.prompt.copied','relay.prompt.manual','relay.suggest.title',
    ...['selection-none','selection-one','selection-many','work-done'].map(key=>'relay.suggest.'+key),
    ...states.flatMap(([,key,prompt])=>['relay.guide.'+key,...(prompt?['relay.prompt.'+key]:[])])])
  assert.deepEqual(Object.keys(catalogue).filter(key=>/^relay\.(guide|prompt|suggest)\./.test(key)).sort(),[...expected].sort())
  for(const key of expected)for(const locale of ['ko','en','ja'])assert.ok(catalogue[key][locale],key+' '+locale)
  for(const key of expected)if(/^relay\.prompt\.(?!cop|manual)/.test(key))assert.match(catalogue[key].ko,/\{pluginId\}/,key)
})
