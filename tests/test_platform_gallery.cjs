const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {pathToFileURL} = require('node:url');
const {tmpdir} = require('node:os');

test('mobile browser uses the requested viewport and stacks each platform',()=>{
  execFileSync('python3',['-B',path.resolve(__dirname,'reproduce_gallery.py')]);
});

if (process.env.FLOW_REVIEW_GALLERY) test('retained app evidence at mobile and desktop widths',async()=>{
  const {chromiumBinary,withChromiumPage,until}=await import('../tools/chromium_pipe.mjs');
  const root=path.resolve(process.env.FLOW_REVIEW_GALLERY);
  const output=process.env.FLOW_REVIEW_RENDER_DIR||fs.mkdtempSync(path.join(tmpdir(),'flow-review-'));
  const measurements=[];
  await withChromiumPage(chromiumBinary(),async({command,evaluate,product})=>{
    await command('Page.enable');
    for (const [width,height,mobile] of [[390,844,true],[1280,960,false]]) {
      await command('Emulation.setDeviceMetricsOverride',{width,height,mobile,deviceScaleFactor:1});
      for(const name of ['none','price','clip','restore']){
        const url=pathToFileURL(path.join(root,name+'.html')).href;
        await command('Page.navigate',{url});
        await until(()=>evaluate('location.href === '+JSON.stringify(url)+' && document.readyState === "complete"'),Date.now()+7000,'report load');
        const observed=await evaluate(`(async()=>{
          await Promise.all([...document.images].map(n=>n.decode()));
          const rows=[...document.querySelectorAll('article')].map(a=>[...a.querySelectorAll('section')].map(s=>({
            result:s.dataset.result, badge:s.querySelector('b').innerText, color:getComputedStyle(s.querySelector('b')).color,
            amount:s.querySelector('strong').textContent, cause:s.querySelector('small').innerText,
            height:s.querySelector('img').naturalHeight, x:s.offsetLeft, y:s.offsetTop
          })));
          document.querySelectorAll('h2')[6].scrollIntoView();
          return {width:innerWidth,scroll:document.documentElement.scrollWidth,rows,
            expected:[...document.querySelectorAll('.expected')].map(n=>n.innerText),
            title:document.querySelector('h1').innerText, textSize:getComputedStyle(document.body).fontSize};
        })()`);
        assert.equal(observed.width,width);
        assert.equal(observed.scroll,width);
        assert.equal(observed.textSize,'16px');
        assert.equal(observed.rows.length,7);
        assert.equal(observed.title,{none:'정상 동작',restore:'복구 후 재검사',price:'1박 금액 오류',clip:'총액 잘림'}[name]);
        for(const [i,rows] of observed.rows.entries()){
          assert.equal(rows.length,3);
          assert.equal(rows[1].y>rows[0].y,mobile);
          assert.equal(rows[1].x>rows[0].x,!mobile);
          const oneNight=[2,3,4,6].includes(i);
          const expected=oneNight?'160,000원':'300,000원';
          assert.ok(observed.expected[i].includes(expected));
          const price=name==='price'&&oneNight;
          const failed=price||name==='clip';
          for(const cell of rows){
            assert.ok(cell.height>400);
            assert.equal(cell.amount,price?'140,000원':expected);
            assert.equal(cell.badge,failed?'실패':'통과');
            assert.equal(cell.cause,price?'금액 오류':name==='clip'?'총액 잘림':'');
            assert.equal(cell.result,failed?'failed':'passed');
          }
        }
        if(name==='price')assert.notEqual(observed.rows[0][0].color,observed.rows[2][0].color);
        const {data}=await command('Page.captureScreenshot',{format:'png'});
        fs.writeFileSync(path.join(output,name+'-'+width+'.png'),Buffer.from(data,'base64'),{flag:'wx'});
        measurements.push({product,width,name,observed});
      }
    }
  });
  fs.writeFileSync(path.join(output,'measurements.json'),JSON.stringify(measurements,null,2),{flag:'wx'});
});
