// 从 windows_input.py --motion 启动。隐藏测试窗口的动画帧会被系统节流，
// 使用独立桌面可测量交互更新。帧回调间隔并非显示器上的实际呈现帧率。
const {suite,openTool}=require('./support.cjs')
const path=require('node:path')
const assert=require('node:assert/strict')
process.env.PF_TRACE_PREVIEWS='1'
const {home,py,window:launch,done}=suite('motion-sampling')
const file=path.join(home,'4096.png')
py("import sys;from PIL import Image;Image.linear_gradient('L').resize((4096,2304)).convert('RGBA').save(sys.argv[1])",file)
launch(async({p,app,dialogs,click,q,wait})=>{
 await dialogs([file])
 await click('添加文件')
 await wait(()=>document.querySelector('.file-row img.asset')?.naturalWidth)
 assert.ok(await app.evaluate(()=>global.previewKinds.length>0&&global.previewKinds.every(k=>k.purpose==='source')))
 await click('单图模式')
 await q('.file-row .tile').first().dblclick()
 await openTool(p,'图片叠加')
 await click('文字')
 await wait(()=>document.querySelector('.motion-background')?.naturalWidth&&document.querySelector('.overlay-item img')?.naturalWidth)
 const text=q('.overlay-item')
 const b=await text.boundingBox()
 const x=b.x+b.width/2,y=b.y+b.height/2
 const count=()=>app.evaluate(()=>global.previewKinds.filter(k=>k.purpose==='draft'&&k.feature==='image_overlay').length)
 const before=await count()
 await text.evaluate(el=>el.addEventListener('pointerdown',e=>el.dataset.pointer=String(e.pointerId),{once:true}))
 await p.mouse.move(x,y)
 await p.mouse.down()
 const result=await text.evaluate(async(el,[x,y])=>{
  const paper=el.parentElement,initial=el.getBoundingClientRect()
  const tick=()=>new Promise(resolve=>requestAnimationFrame(resolve))
  const samples=[],times=[]
  let prev=await tick()
  for(let i=1;i<=60;i++){
   for(let sub=0;sub<4;sub++){
    const d=i-(3-sub)/4
    paper.dispatchEvent(new PointerEvent('pointermove',{pointerId:Number(el.dataset.pointer),clientX:x+d,clientY:y-d,buttons:1,bubbles:true}))
   }
   const now=await tick()
   const rect=el.getBoundingClientRect()
   samples.push([rect.left-initial.left,rect.top-initial.top,getComputedStyle(el.querySelector('img')).visibility])
   times.push(now-prev)
   prev=now
  }
  return {distinct:new Set(samples.map(r=>r[0])).size,visible:samples.filter(row=>row[2]==='visible').length,last:samples.at(-1),
      ms:Math.round(times.reduce((a,b)=>a+b,0)),median:times.sort((a,b)=>a-b)[30],p95:times[56],dpr:devicePixelRatio}
 },[x,y])
 result.requests=await count()-before
 console.log('4096 × 2304 · 60 次动画帧回调，每帧 4 次模拟移动',result)
 await p.mouse.move(x+60,y-60)
 await p.mouse.up()
 assert.equal(result.requests,0)
 assert.ok(result.distinct>=59&&result.visible>=59)
 assert.ok(Math.abs(result.last[0]-60)<1&&Math.abs(result.last[1]+60)<1)
 await wait(()=>document.querySelector('.picture[aria-busy=false] img.asset')?.naturalWidth&&!document.querySelector('.overlay-item').style.transform)
 await click('取消调整')
}).then(done).catch(e=>{console.error(e);process.exitCode=1})
