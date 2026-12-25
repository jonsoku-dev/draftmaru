'use strict'
const byId = key => document.getElementById(key)
let background, accessory, request=0
function draw() {
  if (background) byId('bg').src=background
  else byId('bg').removeAttribute('src')
  if (accessory) byId('hat').src=accessory
  else byId('hat').removeAttribute('src')
  byId('save').disabled=!background
  byId('save').textContent=accessory?'스킨 ZIP 저장':'배경 ZIP 저장'
  byId('status').textContent=!background?'배경을 선택하세요.':accessory?'이벤트 스킨을 저장할 수 있어요.':'배경만 저장할 수 있어요.'
}
function pending(flag){
  for(const id of ['room','cap','reset','open','save'])byId(id).disabled=flag
}
async function load(id,file){
  if(!file)return
  const n=++request
  pending(true)
  try{
    const data=id==='open'?await PetPack.scene(file):await PetPack.artwork(file,id==='cap')
    if(n!==request)return
    if(id==='room')background=data
    if(id==='cap')accessory=data
    if(id==='open'){
      background=data.background
      accessory=data.accessory
      byId('cap').value=byId('room').value=''
    }
    pending(false)
    draw()
  }catch(e){
    pending(false)
    byId(id).value=''
    byId('save').disabled=true
    byId('status').textContent=e.tooLarge?'파일이 너무 커요. 8MB, 4000×3000 이하로 줄여 주세요.':'파일 형식, 투명도와 비율을 확인하고 다시 열어 주세요.'
  }
}
for(const key of ['room','cap','open'])byId(key).onchange=()=>load(key,byId(key).files[0])
byId('reset').onclick=()=>{accessory=null;byId('cap').value='';draw()}
byId('marks').onchange=e=>byId('scene').classList.toggle('clean',!e.target.checked)
byId('save').onclick=()=>{
  if(!background)return
  const type=accessory?'skin':'room'
  const record={format:'draftmaru-'+type+'/1',background}
  if(accessory)record.accessory=accessory
  const link=document.createElement('a')
  link.href=URL.createObjectURL(PetPack.zip(type,record))
  link.download='Draftmaru-'+type+'.zip'
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),3000)
}
