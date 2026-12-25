// 隔离目录、实际 Electron/IPC 和 JPEG 写出。可传多个规模，默认仅快速回归。
const {suite}=require('./support.cjs')
const fs=require('node:fs')
const path=require('node:path')
const assert=require('node:assert/strict')

async function benchmark(count){
 assert.ok(Number.isInteger(count)&&count>=100&&count<=10000)
 const {home,py,window:launch,done}=suite('scale')
 const input=path.join(home,'input'),output=path.join(home,'desktop','PixelFlow_output')
 py("import sys,pathlib; from PIL import Image; d=pathlib.Path(sys.argv[1]); d.mkdir(); [Image.new('RGBA',(100+i%20,64),(20,(40+12*i)%256,110,200)).save(d/('sku-%05d.png'%i)) for i in range(int(sys.argv[2]))]",input,String(count))
 const stats={count}
 let committed
 const files=()=>fs.readdirSync(output).filter(f=>f.endsWith('.jpg'))
 await launch(async({p,q,app,size,wait,label,click,dialogs})=>{
   await size(1366,740)
   await click('基础处理')
   await label('图片压缩').check()
   await click('原始素材')
   await dialogs([input])
   const start=Date.now()
   await click('文件夹')
   await p.waitForFunction(n=>document.querySelector('.file-row')?.getAttribute('aria-setsize')===String(n),count,{timeout:90000,polling:100})
   stats.importMs=Date.now()-start
   await wait(()=>document.querySelector('.file-row img.asset')?.naturalWidth)
   stats.mounted=await q('.file-row').count()
   stats.dom=await q('*').count()
   assert.ok(stats.mounted>0&&stats.mounted<64)
   // 跨列数缩放时，指针所在的图片应留在同一纵向位置。
   await q('.grid-preview').evaluate(e=>{e.scrollTop=e.scrollHeight/2})
   await wait(()=>Number(document.querySelector('.file-row')?.dataset.index)>0)
   const error=await q('.grid-preview').evaluate(async e=>{
     const area=e.getBoundingClientRect()
     const tile=[...e.querySelectorAll('.tile')].find(t=>{
       const r=t.getBoundingClientRect()
       return r.top>=area.top&&r.bottom<=area.bottom
     })
     const rect=tile.getBoundingClientRect()
     const y=rect.top+rect.height/2
     tile.dispatchEvent(new WheelEvent('wheel',{clientX:rect.left+rect.width/2,clientY:y,
       bubbles:true,cancelable:true,ctrlKey:true,deltaY:-240}))
     await new Promise(resolve=>setTimeout(resolve,150))
     const after=tile.getBoundingClientRect()
     return Math.abs(after.top+after.height/2-y)
   })
   assert.ok(error<2,'缩放锚点纵向偏差 '+error)
   for(const selector of ['.grid-preview','.path-list']){
     if(selector==='.path-list')await click('列表')
     await q(selector).evaluate(e=>{e.scrollTop=e.scrollHeight})
     await wait(n=>document.querySelector('.file-row:last-of-type')?.dataset.index===String(n-1),count)
     const last=q('.file-row').last()
     assert.ok(await last.evaluate(e=>{
       const r=e.getBoundingClientRect(),v=e.parentElement.getBoundingClientRect()
       return r.bottom>v.top&&r.top<v.bottom
     }))
     await last.locator('.mark input').check()
     await last.locator('.file-open').press('Home')
     await wait(()=>document.querySelector('.file-row')?.dataset.index==='0')
     if(selector==='.path-list'){
       await q('.file-row').first().locator('.file-open').press('End')
       await wait(n=>document.activeElement?.closest('.file-row')?.dataset.index===String(n-1),count)
       await q('.file-row').last().locator('.file-open').press('Home')
       await wait(()=>document.activeElement?.closest('.file-row')?.dataset.index==='0')
     }
     if(selector==='.grid-preview')await click('批量操作').then(()=>p.getByRole('menuitem',{name:'取消全部勾选'}).click())
   }
   await click('宫格')
   const search=label('搜索文件名或目录')
   await search.fill('sku-00003.png')
   await wait(()=>document.querySelectorAll('.file-row').length===1)
   stats.clearFilterMs=await search.evaluate(async el=>{
     const before=performance.now()
     el.value=''
     el.dispatchEvent(new Event('input',{bubbles:true}))
     await Promise.resolve()
     void document.body.offsetHeight
     return Math.round(performance.now()-before)
   })
   await wait(()=>!!document.querySelector('.actions .run:not(:disabled)'))
   assert.match(await q('.actions .run').getAttribute('aria-label'),new RegExp('· '+count+'$'))
   await click('输出清单')
   assert.equal(await q('tbody tr').count(),100)
   if(count>100){
     await click('下一页')
     assert.equal(await q('tbody tr td').first().innerText(),'101')
   }
   await click('返回工作区')
   console.log('规模和筛选',stats)
   await p.evaluate(n=>{
     const t=performance.now()
     window.measure={events:0,packets:0}
     const m=window.measure
     const off=window.pixelHost.onJobs(events=>{
       m.packets++
       for(const event of events){
         if(event.seq!==++m.events)m.gap=true
         if(event.type==='finished'){
           m.workerMs=event.payload.elapsed_ms
           m.endMs=Math.round(performance.now()-t)
           m.status=event.payload.status
           if(m.cancel!=null)m.cancelMs=m.endMs-m.cancel
           off()
         }
       }
       if(n>=5000&&m.cancel==null&&m.events>12&&document.querySelector('.actions .cancel')){
         m.cancel=Math.round(performance.now()-t)
         document.querySelector('.actions .cancel').click()
       }
     })
     document.querySelector('.actions .run').click()
   },count)
   await p.waitForFunction(()=>window.measure.status&&document.querySelector('.actions .run'),null,{polling:100,timeout:120000})
   Object.assign(stats,await p.evaluate(()=>window.measure))
   stats.peakRendererMiB=await app.evaluate(({app})=>Math.round(Math.max(...app.getAppMetrics().filter(m=>m.type==='Tab').map(m=>m.memory.peakWorkingSetSize||m.memory.workingSetSize))/1024))
   committed=files().length
   stats.committed=committed
   console.log('执行',JSON.stringify(stats))
   assert.equal(stats.gap,undefined)
   assert.equal(stats.status,count>=5000?'cancelled':'completed')
   assert.equal(await q('.actions .ok').innerText(),'成功 '+committed)
   assert.ok(count>=5000?committed>0&&committed<count:committed===count)
   assert.ok(stats.packets<stats.events)
   const image=path.join(output,files()[0])
   assert.equal(py('from PIL import Image; import sys; im=Image.open(sys.argv[1]); im.load(); print(im.format)',image).trim(),'JPEG')
 })
 const restart=Date.now()
 await launch(async({app,p,q,click})=>{
   await click('基础处理')
   await p.waitForFunction(n=>document.querySelector('.actions .ok')?.textContent==='成功 '+n,committed,{timeout:90000,polling:100})
   stats.restartMs=Date.now()-restart
   if(committed<count)assert.equal(await q('.actions button').filter({hasText:'续跑 '+(count-committed)}).count(),1)
   await click('效果预览')
   await q('.result-info').getByText('已提交文件').first().waitFor()
   await p.waitForFunction(()=>document.querySelector('.file-row img.asset')?.naturalWidth,null,{polling:100,timeout:30000})
   assert.equal(files().length,committed)
   if(committed<count&&process.env.PF_SCALE_RESUME==='1'){
     const stamps=files().map(name=>[name,fs.statSync(path.join(output,name)).mtimeMs])
     const t=Date.now()
     await click('续跑 '+(count-committed))
     await p.waitForFunction(n=>document.querySelector('.actions .ok')?.textContent==='成功 '+n&&
       document.querySelector('.actions .run'),count,{polling:250,timeout:480000})
     stats.resumeMs=Date.now()-t
     stats.resumePeakRendererMiB=await app.evaluate(({app})=>Math.round(Math.max(...app.getAppMetrics().filter(m=>m.type==='Tab').map(m=>m.memory.peakWorkingSetSize||m.memory.workingSetSize))/1024))
     assert.equal(files().length,count)
     for(const [name,stamp] of stamps)assert.equal(fs.statSync(path.join(output,name)).mtimeMs,stamp)
     py("from PIL import Image; import pathlib,sys; d=pathlib.Path(sys.argv[1]); n=int(sys.argv[2]);\nfor i in range(n):\n with Image.open(d/('sku-%05d.jpg'%i)) as im:\n  im.load(); assert im.format=='JPEG' and im.size==(100+i%20,64)",output,String(count))
     stats.verified=count
   }
 })
 if(stats.verified){
   // 续跑完再次启动，验证两轮完整事件的回放与末项成片的随机读取。
   const t=Date.now()
   await launch(async({p,q,click})=>{
     await click('基础处理')
     await p.waitForFunction(n=>document.querySelector('.actions .ok')?.textContent==='成功 '+n,count,{polling:100,timeout:90000})
     stats.fullRestartMs=Date.now()-t
     await click('效果预览')
     await q('.file-row').first().locator('.file-open').press('End')
     await p.waitForFunction(n=>{
       const last=document.querySelector('.file-row.chosen')
       return last?.dataset.index===String(n-1)&&last.querySelector('img.asset')?.naturalWidth
     },count,{timeout:30000,polling:100})
     assert.equal(files().length,count)
   })
 }
 console.log('规模回归通过',JSON.stringify(stats))
 done()
}
;(async()=>{
 for(const n of process.argv.length>2?process.argv.slice(2).map(Number):[100])await benchmark(n)
})().catch(e=>{console.error(e);process.exitCode=1})
