// 在真实虚拟列表中遍历整批，核对引擎请求和图片节点，避免只验证 URL 相等。
const assert=require('node:assert/strict')
const path=require('node:path')
const {suite,openTool}=require('./support.cjs')
process.env.PF_TRACE_PREVIEWS='1'
const {home,py,window:launch,done}=suite('thumbnail-scroll')
const input=path.join(home,'input')
py(`import pathlib, sys
from PIL import Image
d=pathlib.Path(sys.argv[1])
d.mkdir()
for i in range(100):
    Image.new('RGB',(512,256),(i,200-i,40)).save(d/f'{i:03}.png')`,input)

async function run(){
 await launch(async({p,q,app,dialogs,click,wait})=>{
   await openTool(p,'基础处理')
   await dialogs([input])
   await click('文件夹')
   await wait(()=>document.querySelector('.file-row')?.getAttribute('aria-setsize')==='100')
   const first='.file-row[data-index="0"]'
   for(const [selector,edge] of [['.grid-preview',440],['.path-list',112]]){
     if(edge===112)await click('列表')
     const view=q(selector+'.virtual')
     await wait(edge=>document.querySelector('.file-row[data-index="0"] img.asset')?.naturalWidth===edge,edge)
     const original=await q(first+' img.asset').elementHandle()
     const requests=()=>app.evaluate((_,edge)=>global.thumbnailRequests.filter(r=>r.edge===edge).map(r=>r.id),edge)
     const {end,step}=await view.evaluate(el=>({end:el.scrollHeight-el.clientHeight,step:Math.floor(el.clientHeight*.6)}))
     assert.ok(end>step&&step>0)
     const seen=new Set()
     async function scroll(top){
       // 等待 scroll 事件和 Vue 的虚拟行更新，避免把上一屏的边缘行当成整屏。
       await view.evaluate((el,y)=>new Promise(resolve=>{
         el.scrollTop=y
         requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))
       }),top)
       const indices=await wait(({selector,edge})=>{
         const el=document.querySelector(selector)
         const bounds=el.getBoundingClientRect()
         const rows=[...el.querySelectorAll('.file-row')].filter(row=>{
           const box=row.querySelector('.tile').getBoundingClientRect()
           const y=(box.top+box.bottom)/2
           return y>=bounds.top&&y<=bounds.bottom
         })
         if(!rows.length||rows.some(row=>row.querySelector('img.asset')?.naturalWidth!==edge))return
         return rows.map(row=>row.dataset.index)
       },{selector,edge})
       for(const index of await indices.jsonValue())seen.add(index)
       await indices.dispose()
     }
     for(let y=0;y<end;y+=step)await scroll(y)
     await scroll(end)
     assert.deepEqual(Array.from({length:100},(_,i)=>i).filter(i=>!seen.has(String(i))),[],'每张缩略图都应在滚动时可见')
     assert.equal(await q(first).count(),0,'首行应已由虚拟列表卸载')
     const before=await requests()
     assert.equal(new Set(before).size,100)
     assert.equal(before.length,100)
     await scroll(0)
     await scroll(end)
     await scroll(0)
     assert.equal(await original.evaluate(el=>el===document.querySelector('.file-row[data-index="0"] img.asset')),true)
     await original.dispose()
     assert.deepEqual(await requests(),before)
     console.log('✓',selector,'100 张图请求 100 次，往返滚动新增 0 次，复用首张图片节点')
   }
   const name=await q(first+' .name b').innerText()
   assert.match(name,/^\d{3}\.png$/)
   py("from PIL import Image; import sys; Image.new('RGB',(77,33),'orange').save(sys.argv[1])",path.join(input,name))
   await q(first+' .tile').click({button:'right'})
   await p.getByRole('menuitem',{name:'刷新原图',exact:true}).click()
   const refreshed=selector=>wait(selector=>{
     const paper=document.querySelector(selector+' .file-row[data-index="0"] .paper')
     return paper?.dataset.width==='77'&&paper.querySelector('img.asset')?.naturalHeight===33
   },selector)
   await refreshed('.path-list')
   await click('宫格')
   await refreshed('.grid-preview')
   console.log('✓ 更换原图后手动刷新，列表和宫格均已更新')
 })
 done()
}
run().catch(e=>{console.error(e);process.exitCode=1})
