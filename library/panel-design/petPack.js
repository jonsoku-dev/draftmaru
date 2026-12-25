'use strict'
// Shared by the offline studio and the prototype. Only decoded PNGs cross the boundary.
const PetPack = (() => {
  const width = 144, height = 156, columns = 8
  const format = 'draftmaru-pet/1'
  const limit = 8*1024*1024
  // Callers tell a file that is too large from one that is damaged.
  const tooLarge = message => Object.assign(Error(message),{tooLarge:true})
  const actions = [
    ['대기', [0,0,1,2,1,0], [1850,1150,65,104,64,720]],
    ['오른쪽', [9,10,11,12,13,14,15,16], [87,76,84,76,80,89,91,76]],
    ['왼쪽', [9,10,11,12,13,14,15,16], [87,76,84,76,80,89,91,76]],
    ['인사', [7,8,8,7], [150,170,400,200]],
    ['점프', [17,18,19,20,17], [147,94,142,110,146]],
    ['걱정', [0,1,4,4,4,4,4,0], [150,80,300,330,320,355,350,180]],
    ['기다리기', [0,3,5,5,5,0], [220,180,410,430,510,240]],
    ['집중', [21,21,21,22,22,21], [360,105,195,320,145,165]],
    ['돋보기', [7,23,23,23,23,7], [280,420,240,260,230,310]],
    ['낮잠', [24,25,26,26,26,26], [200,320,1550,1450,1480,1480]],
    ['쓰다듬기', [1,2,6,6,6,3], [95,147,360,290,365,230]],
    ['실놀이', [15,9,10,11,12,13,14], [110,75,70,80,76,72,105]]
  ]
  function randomName(taken = []) {
    const names = ['마루','소금','노을','두부','오트','단추','토리','치즈','호두','밤비','봄이','모찌','도담','보리','미루','후추','초코','뭉치','나루','여름','라떼','별이','모카','구름']
    const used = new Set(taken)
    const options = names.filter(n=>!used.has(n))
    if (options.length) return options[Math.floor(Math.random()*options.length)]
    let i=1
    while(used.has('콩'+i))i++
    return '콩'+i
  }
  function inspect(bytes) {
    const signature = [137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82]
    if (bytes.length < 33 || signature.some((v,i) => v !== bytes[i])) throw Error('PNG 형식을 확인하세요.')
    const header = new DataView(bytes.buffer, bytes.byteOffset, bytes.length)
    const w = header.getUint32(16), h = header.getUint32(20)
    if (w > 4096 || h > 4096 || w*h > 12000000) throw tooLarge('이미지 크기를 확인하세요.')
    if (!w || !h) throw Error('이미지 크기를 확인하세요.')
    return [w,h]
  }
  async function decode(bytes) {
    const [w,h] = inspect(bytes)
    const bmp = await createImageBitmap(new Blob([bytes], {type:'image/png'}))
    if (bmp.width !== w || bmp.height !== h) {
      bmp.close()
      throw Error('PNG 크기가 일치하지 않습니다.')
    }
    return bmp
  }
  function canvas(w,h) {
    const c = document.createElement('canvas')
    c.width=w
    c.height=h
    return c
  }
  function crc(bytes) {
    let n=0xffffffff
    for(const b of bytes){
      n^=b
      for(let i=0;i<8;i++)n=(n>>>1)^((n&1)?0xedb88320:0)
    }
    return (n^0xffffffff)>>>0
  }
  // Only a single named JSON entry is read. Never extract paths or execute pack content.
  async function unpack(file) {
    if(!file || file.size>limit)throw tooLarge('8MB 이하의 펫 파일을 선택하세요.')
    const bytes=new Uint8Array(await file.arrayBuffer())
    const text=new TextDecoder('utf-8',{fatal:true})
    const view=new DataView(bytes.buffer)
    const u16=i=>view.getUint16(i,true),u32=i=>view.getUint32(i,true)
    if(bytes[0]!==80||bytes[1]!==75)return JSON.parse(text.decode(bytes))
    const end=bytes.length-22
    if(end<76 || u32(0)!==0x04034b50 || u32(end)!==0x06054b50 || u16(end+20) ||
        u32(end+4) || u16(end+8)!==1 || u16(end+10)!==1)throw Error('ZIP directory')
    const dir=u32(end+16),method=u16(8),size=u32(18),length=u32(22),nameLen=u16(26)
    const start=30+nameLen+u16(28)
    if(dir!==start+size || length>limit || !length || (u16(6)&~2048) || ![0,8].includes(method) ||
        dir+u32(end+12)!==end || u32(dir)!==0x02014b50 || u32(dir+42) || u16(dir+34) ||
        u16(dir+8)!==u16(6) || u16(dir+10)!==method || u32(dir+16)!==u32(14) ||
        u32(dir+20)!==size || u32(dir+24)!==length || u16(dir+28)!==nameLen ||
        dir+46+nameLen+u16(dir+30)+u16(dir+32)!==end)throw Error('ZIP header')
    const name=text.decode(bytes.subarray(30,30+nameLen))
    if(!/^[\p{L}\p{N} _-]+\.flow(pet|room|skin)\.json$/u.test(name)||
        text.decode(bytes.subarray(dir+46,dir+46+nameLen))!==name)throw Error('ZIP entry')
    let data=bytes.subarray(start,dir)
    if(method===8){
      const reader=new Blob([data]).stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader()
      data=new Uint8Array(length)
      let cursor=0
      for(;;){
        const {done,value}=await reader.read()
        if(done)break
        if(cursor+value.length>length){await reader.cancel();throw Error('ZIP limit')}
        data.set(value,cursor)
        cursor+=value.length
      }
      if(cursor!==length)throw Error('ZIP length')
    }
    if(data.length!==length || crc(data)!==u32(14))throw Error('ZIP checksum')
    const parsed=JSON.parse(text.decode(data))
    if(parsed?.format!=='draftmaru-'+name.split('.')[1].slice(4)+'/1')throw Error('ZIP type')
    return parsed
  }
  function zip(type,record) {
    if(!['skin','pet','room'].includes(type)||record.format!=='draftmaru-'+type+'/1')throw Error('Pack type')
    const encoder=new TextEncoder(),name=encoder.encode('asset.flow'+type+'.json'),data=encoder.encode(JSON.stringify(record))
    const offset=30+name.length+data.length, end=offset+46+name.length
    const out=new Uint8Array(end+22),v=new DataView(out.buffer)
    const put=(i,n)=>v.setUint16(i,n,true),word=(i,n)=>v.setUint32(i,n,true)
    word(0,0x04034b50);put(4,20);put(12,33);word(14,crc(data));word(18,data.length);word(22,data.length);put(26,name.length)
    out.set(name,30);out.set(data,30+name.length)
    word(offset,0x02014b50);put(offset+4,20);out.set(out.subarray(4,30),offset+6);out.set(name,offset+46)
    word(end,0x06054b50);put(end+8,1);put(end+10,1);word(end+12,end-offset);word(end+16,offset)
    return new Blob([out],{type:'application/zip'})
  }
  async function parse(file) {
    const pack=await unpack(file)
    if (!pack || pack.format !== format || !['atlas,extra,format','atlas,extra,format,species'].includes(Object.keys(pack).sort().join())) throw Error('펫 파일 형식을 확인하세요.')
    delete pack.species
    for (const [key,rows,start] of [['atlas',9,0],['extra',3,9]]) {
      const url = pack[key]
      if (typeof url !== 'string' || !/^data:image\/png;base64,[A-Za-z0-9+/]+={0,2}$/.test(url)) throw Error('내장 PNG만 사용할 수 있습니다.')
      const bytes = Uint8Array.from(atob(url.slice(22)), ch=>ch.charCodeAt(0))
      const [w,h] = inspect(bytes)
      if (w !== width*columns || h !== height*rows) throw Error('프레임 크기가 다릅니다.')
      const bmp = await decode(bytes)
      const c = canvas(w,h), ctx = c.getContext('2d',{willReadFrequently:true})
      ctx.drawImage(bmp,0,0)
      bmp.close()
      for (let r=0;r<rows;r++) {
        for (let col=0;col<columns;col++) {
          const rgba=ctx.getImageData(col*width,r*height,width,height).data
          let n=0
          for(let i=3;i<rgba.length;i+=4) {
            if(rgba[i]<16)continue
            const index=i>>2, x=index%width, y=Math.floor(index/width)
            if(!x||x===width-1||!y||y===height-1)throw Error('칸 가장자리에 닿는 그림이 있습니다.')
            n++
          }
          const used = col<actions[start+r][1].length
          if(used ? n<96 : n>0)throw Error('빠지거나 잘못 배치된 프레임이 있습니다.')
        }
      }
      pack[key] = c.toDataURL()
    }
    return pack
  }
  async function artwork(input, accessory=false) {
    const raw=typeof input==='string'
    if(raw && !/^data:image\/png;base64,[A-Za-z0-9+/]+={0,2}$/.test(input))throw Error('PNG data')
    if(!raw && (!input || input.size>limit))throw tooLarge('PNG limit')
    const image=await decode(raw?Uint8Array.from(atob(input.slice(22)),c=>c.charCodeAt(0)):new Uint8Array(await input.arrayBuffer()))
    try{
      const w=accessory?64:400,h=accessory?40:300
      if(image.width*h!==image.height*w)throw Error('PNG ratio')
      const c=canvas(w,h),ctx=c.getContext('2d')
      ctx.imageSmoothingEnabled=image.width>w
      ctx.drawImage(image,0,0,w,h)
      const rgba=ctx.getImageData(0,0,w,h).data
      let opaque=0
      for(let i=3;i<rgba.length;i+=4)if(rgba[i]>=250)opaque++
      if(accessory ? opaque<20 || opaque>w*h*.85 : opaque!==w*h)throw Error('PNG transparency')
      return c.toDataURL()
    }finally{image.close()}
  }
  async function scene(file) {
    if(!file || file.size>limit)throw tooLarge('Scene limit')
    const head=new Uint8Array(await file.slice(0,4).arrayBuffer())
    if(head[0]===137)return {format:'draftmaru-room/1',background:await artwork(file)}
    const record=await unpack(file)
    const skin=record?.format==='draftmaru-skin/1'
    if((!skin&&record?.format!=='draftmaru-room/1') ||
       Object.keys(record).sort().join()!==(skin?'accessory,background,format':'background,format'))throw Error('Scene format')
    const background=await artwork(record.background)
    return skin?{format:record.format,background,accessory:await artwork(record.accessory,true)}:{format:record.format,background}
  }
  return {width,height,columns,format,actions,randomName,decode,canvas,parse,zip,unpack,artwork,scene}
})()
if (typeof module !== 'undefined') module.exports=PetPack
