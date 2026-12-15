'use strict'
const el = id => document.getElementById(id)
const {width:w,height:h,columns,actions,canvas,format} = PetPack
const preview = el('preview').getContext('2d')
const inputs = ['face','run','act']
let current=null, frame=0, version=0, playing=false, animation=0
let origin=0
const reduced=matchMedia('(prefers-reduced-motion:reduce)')
function stop() {
  cancelAnimationFrame(animation)
  playing=false
  el('play').textContent='재생'
}
function render(row,col) {
  const sheet=current.sheets[row<9?0:1]
  preview.clearRect(0,0,w,h)
  preview.drawImage(sheet,col*w,(row%9)*h,w,h,0,0,w,h)
}
function tick(t) {
  const durations=actions[frame][2]
  let clock=(t-origin)%durations.reduce((n,d)=>n+d,0)
  let index=0
  while(index<durations.length-1&&clock>=durations[index])clock-=durations[index++]
  render(frame,index)
  if(playing)animation=requestAnimationFrame(tick)
}
function select(row,play) {
  stop()
  frame=row
  Array.from(el('actions').children).forEach((b,i)=>b.setAttribute('aria-pressed',i===frame))
  if(!play){render(frame,0);return}
  el('play').textContent='멈춤'
  playing=true
  origin=performance.now()
  animation=requestAnimationFrame(tick)
}
function reset() {
  stop()
  current=null
  version++
  for(const key of ['save','review','play','random','name'])el(key).disabled=true
  el('review').checked=false
  el('actions').replaceChildren()
  el('poses').replaceChildren()
  el('name').value=''
  el('caption').textContent='움직임 미리보기'
  el('info').textContent=''
  preview.clearRect(0,0,w,h)
}
function setName() {
  if(!current)return
  const name=el('name').value.trim()
  el('caption').textContent=name||'나의 펫'
  try{localStorage.setItem(current.key,name)}catch{el('info').textContent='이 브라우저에서는 이름이 현재 탭에만 남습니다.'}
}
async function openPet(file,request) {
  const pack=await PetPack.parse(file)
  const sheets=await Promise.all([pack.atlas,pack.extra].map(async src=>{
    const image=new Image()
    image.src=src
    await image.decode()
    return image
  }))
  const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(pack.atlas+pack.extra))
  if(version!==request)return
  current={pack,sheets,key:'flowPet.name.'+Array.from(new Uint8Array(digest)).join('-')}
  try{el('name').value=localStorage.getItem(current.key)||''}catch{}
  if(!el('name').value)el('name').value=PetPack.randomName()
  el('random').disabled=el('name').disabled=false
  setName()
  const frames=new Map()
  for(const [row,[title,poses]] of actions.entries()){
    const b=document.createElement('button')
    b.textContent=title
    b.onclick=()=>select(row,!reduced.matches)
    el('actions').append(b)
    poses.forEach((n,i)=>{if(!frames.has(n))frames.set(n,[row,i])})
  }
  for(let i=0;i<27;i++){
    const [row,col]=frames.get(i)
    const b=document.createElement('button'),thumb=canvas(w,h)
    b.setAttribute('aria-label','포즈 '+(i+1))
    thumb.getContext('2d').drawImage(sheets[row<9?0:1],col*w,(row%9)*h,w,h,0,0,w,h)
    b.append(thumb)
    b.onclick=()=>{select(row,false);render(row,col);el('info').textContent='포즈 '+(i+1)+' / 27'}
    el('poses').append(b)
  }
  el('review').disabled=el('play').disabled=false
  el('info').textContent='포즈 27개와 동작 12개를 불러왔습니다.'
  select(0,!reduced.matches)
}
async function assemble(){
  const files=inputs.map(k=>el(k).files[0])
  if(files.some(f=>!f||f.size>12*1024*1024))throw Error('12MB 이하의 PNG 세 장을 선택하세요.')
  const cells=[]
  for(const [number,file] of files.entries()){
    const img=await PetPack.decode(new Uint8Array(await file.arrayBuffer()))
    const sw=img.width/3,sh=img.height/3
    try{
      for(let i=0;i<9;i++){
        const c=canvas(w,h),ctx=c.getContext('2d')
        const scale=Math.min(w/sw,h/sh)
        const width=Math.round(sw*scale),height=Math.round(sh*scale)
        ctx.drawImage(img,(i%3)*sw,Math.floor(i/3)*sh,sw,sh,Math.floor((w-width)/2),Math.floor((h-height)/2),width,height)
        const pixels=ctx.getImageData(0,0,w,h).data
        let count=0
        for(let j=3;j<pixels.length;j+=4){
          if(pixels[j]<16)continue
          const x=(j>>2)%w,y=Math.floor((j>>2)/w)
          if(x===0||y===0||x===w-1||y===h-1)throw Error('시트 '+(number+1)+'의 '+(i+1)+'번 칸에 투명 여백이 필요합니다.')
          count++
        }
        if(count<96)throw Error('시트 '+(number+1)+'의 '+(i+1)+'번 그림을 확인하세요.')
        cells.push(c)
      }
    }finally{img.close()}
  }
  const sheets=[canvas(w*columns,h*9),canvas(w*columns,h*3)]
  for(const [row,[,poses]] of actions.entries()){
    const ctx=sheets[row<9?0:1].getContext('2d')
    poses.forEach((n,col)=>{
      ctx.save()
      ctx.translate(w*col,h*(row%9))
      if(row===2){ctx.translate(w,0);ctx.scale(-1,1)}
      ctx.drawImage(cells[n],0,0)
      ctx.restore()
    })
  }
  return new Blob([JSON.stringify({format,atlas:sheets[0].toDataURL(),extra:sheets[1].toDataURL()})],{type:'application/json'})
}
async function load(factory){
  reset()
  const request=version
  el('info').textContent='프레임을 확인하고 있어요.'
  try{await openPet(await factory(),request)}
  catch(e){if(version===request){reset();el('info').textContent='불러오기 실패. '+e.message}}
}
for(const key of inputs)el(key).addEventListener('input',reset)
el('open').onchange=()=>{const f=el('open').files[0];if(f)load(()=>f);el('open').value=''}
el('build').onclick=()=>load(assemble)
el('play').onclick=()=>playing?stop():select(frame,true)
el('name').oninput=setName
el('random').onclick=()=>{el('name').value=PetPack.randomName([el('name').value]);setName()}
el('review').onchange=()=>{el('save').disabled=!current||!el('review').checked}
el('save').onclick=()=>{
  if(!current||!el('review').checked)return
  const a=document.createElement('a')
  a.download='pet-'+current.key.split('.').at(-1).split('-').slice(0,4).join('-')+'.zip'
  a.href=URL.createObjectURL(PetPack.zip('pet',current.pack))
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),3000)
}
reduced.addEventListener('change',stop)
reset()
