const assert = require('node:assert/strict')
const { test } = require('node:test')
const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const vm = require('node:vm')

const read = file => readFileSync(join(__dirname, '../skills/draftmaru-pet', file), 'utf8')
const source = readFileSync(join(__dirname,'../library/panel-design/petPack.js'),'utf8')
const pack = vm.runInNewContext(source + '\nPetPack', { atob, Blob, TextEncoder, TextDecoder, DecompressionStream })

test('pet creation is explicit and the offline studio has no relay or network dependency', () => {
  assert.match(read('agents/openai.yaml'), /allow_implicit_invocation: false/)
  const html = read('assets/studio.html')
  assert.match(html, /default-src 'none'/)
  assert.doesNotMatch(html + source + read('assets/studio.js'), /\b(?:fetch|WebSocket|XMLHttpRequest|postMessage|figma)\s*[.(]|https?:\/\//)
})

test('three pose sheets cover the complete action set and the left gait mirrors the right', () => {
  const keys = new Set()
  assert.equal(pack.actions.length, 12)
  for (const [, frames, times] of pack.actions) {
    assert.ok(frames.length > 0 && frames.length <= pack.columns)
    assert.equal(times.length, frames.length)
    assert.ok(times.every(ms => Number.isInteger(ms) && ms > 0))
    frames.forEach(id => keys.add(id))
  }
  assert.deepEqual([...keys].sort((a,b)=>a-b), Array.from({length:27}, (_, i)=>i))
  assert.deepEqual(pack.actions[1][1],pack.actions[2][1])
  assert.ok(pack.actions[8][1].includes(23))
})

test('initial names stay distinct even when the random pool is exhausted', () => {
  const names = new Set()
  for (let i=0;i<40;i++) names.add(pack.randomName(names))
  assert.equal(names.size,40)
  assert.ok([...names].every(name => name.length>0))
})

test('oversized files, external references, unexpected keys and malformed PNGs fail before decode', async () => {
  const data = {format:pack.format,atlas:'data:image/png;base64,AAAA',extra:''}
  const parse = value => pack.parse(new Blob([JSON.stringify(value)]))
  await assert.rejects(pack.parse({size:8*1024*1024+1}),/8MB/)
  await assert.rejects(parse({...data,atlas:'https://example.invalid/p.png'}),/내장 PNG/)
  await assert.rejects(parse({...data,name:'hidden'}),/파일 형식/)
  await assert.rejects(parse({...data,format:'unsupported'}),/파일 형식/)
  await assert.rejects(parse(data),/PNG 형식/)
  const png=Buffer.alloc(33)
  png.set([137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82])
  png.writeUInt32BE(4097,16)
  png.writeUInt32BE(1,20)
  await assert.rejects(parse({...data,atlas:'data:image/png;base64,'+png.toString('base64')}),/이미지 크기/)
})

test('a single offline pet, room or skin can be exchanged as a ZIP', async () => {
  for(const kind of ['pet','skin','room']){
    const payload={format:'figma-flow-'+kind+'/1',value:'sample'}
    const archive=pack.zip(kind,payload)
    assert.equal(JSON.stringify(await pack.unpack(archive)),JSON.stringify(payload))
    const bytes=new Uint8Array(await archive.arrayBuffer())
    const reject=async f=>{
      const changed=bytes.slice()
      f(changed,new DataView(changed.buffer))
      await assert.rejects(pack.unpack(new Blob([changed])),/ZIP/)
    }
    await reject((_,v)=>v.setUint16(bytes.length-12,2,true))
    await reject((_,v)=>v.setUint32(22,9*1024*1024,true))
    await reject(a=>a.set([46,46,47],30))
    await reject(a=>{a[49]^=1})
    await reject((_,v)=>v.setUint16(6,1,true))
    await assert.rejects(pack.unpack(archive.slice(0,-1)))
  }
})

test('built-ins are integrity pinned and the personal slot is empty', () => {
  const root=join(__dirname,'../library/panel-design/pets')
  const {first,second,backgrounds,files}=JSON.parse(readFileSync(join(root,'catalog.json')))
  assert.deepEqual(first,['bronze','honey'])
  assert.deepEqual(second,['snow','persian','brown'])
  assert.equal(new Set(backgrounds).size,6)
  const {createHash}=require('node:crypto')
  const {readdirSync}=require('node:fs')
  assert.deepEqual(readdirSync(root).filter(f=>!f.startsWith('.')).sort(),[...Object.keys(files),'catalog.json'].sort())
  for (const [file,digest] of Object.entries(files)){
    const raw=readFileSync(join(root,file))
    assert.equal(createHash('sha256').update(raw).digest('hex'),digest)
    const size=[raw.readUInt32BE(16),raw.readUInt32BE(20)]
    if(/-(face|run|act)\.png$/.test(file))assert.deepEqual(size,[432,468])
    if(backgrounds.includes(file.slice(0,-4)))assert.deepEqual(size,[200,150])
  }
})

test('personalization requires a live scoped request and never writes document state', async () => {
  const src=readFileSync(join(__dirname,'../figma-bridge/workspace_host.js'),'utf8')
  const packets=[],store=new Map()
  const state={
    workspaceHomeSession:'home',workspaceScope:{session:'home',fileKey:'design'},
    workspaceRelayRequestId:'req',workspaceActive:null,
    WORKSPACE_PET_LIMITS:require('../library/panel-design/pets/catalog.json').limits,
    figma:{fileKey:'design',ui:{postMessage:m=>packets.push(m)},clientStorage:{
      getAsync:async k=>store.get(k),setAsync:async(k,v)=>store.set(k,v),deleteAsync:async k=>store.delete(k)
    }}
  }
  const request=vm.runInNewContext(src.slice(src.indexOf('let workspacePetQueue'),src.indexOf('async function workspaceOnMessage'))+'\nworkspacePetRequest',state)
  const base={workspaceSession:'home',requestId:'req',fileKey:'design',operation:'preferences',
    value:{active:'bronze',names:{bronze:'A'},speech:false,motion:true,scene:'moon'}}
  for(const fields of [{requestId:'other'},{workspaceSession:'stale'},{fileKey:'other'},{operation:'anything'}])await request({...base,...fields})
  assert.equal(store.size,0)
  assert.equal(packets.length,0)
  await request({...base,operation:'import',value:{format:pack.format,atlas:'bad',extra:'bad'}})
  assert.equal(packets.at(-1).ok,false)
  await request(base)
  await request({...base,operation:'read'})
  assert.equal(packets.at(-1).prefs.names.bronze,'A')
  assert.equal(packets.at(-1).prefs.scene,'moon')
  assert.deepEqual([...store.keys()],['figma-flow.pet.1'],'pets that users saved with 2.x are under this key')
  assert.equal(store.size,1)
  state.figma.fileKey='changed'
  await request({...base,value:{...base.value,scene:'coast'}})
  assert.equal([...store.values()][0].scene,'moon')
})
