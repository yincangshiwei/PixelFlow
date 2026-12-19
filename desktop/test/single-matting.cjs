// 可选离线验收。复用本地 BEN3 权重与库，在临时工作区完成真实模型加载、预览和单图处理。
const path=require('node:path')
const fs=require('node:fs')
const assert=require('node:assert/strict')
const {suite,openTool}=require('./support.cjs')
const {home,window:launch,py,done}=suite('single-matting')
const workspace=path.join(home,'appData','PixelFlow Desktop','workspace')
const image=path.join(home,'样本.png'),output=path.join(home,'已确认.png')
Object.assign(process.env,{HF_HUB_OFFLINE:'1',TRANSFORMERS_OFFLINE:'1',PYTHONNOUSERSITE:'1',
  PYTHONDONTWRITEBYTECODE:'1',HF_HOME:path.join(home,'cache','hf'),TORCH_HOME:path.join(home,'cache','torch')})
py("import sys\n"+
 "from pathlib import Path\n"+
 "sys.path.insert(0,str(Path('../tools/acceptance').resolve()))\n"+
 "from matting_session import prepare_model, verify_environment, Client, sample\n"+
 "home=Path(sys.argv[1])\n"+
 "assert (home/'.isolated').is_file()\n"+
 "sample(home)\n"+
 "profile=Path(sys.argv[2]).parent\n"+
 "weights=prepare_model(profile/'workspace','ben3')\n"+
 "client=Client(None,profile)\n"+
 "try:\n"+
 " client.call('runtime.update',patch={'ben3':weights})\n"+
 " verify_environment(client,'ben3')\n"+
 " assert client.call('runtime.update',patch={'model':'ben3'})['models']['ben3']['weight']\n"+
 "finally: client.close()\n",home,workspace)
const original=fs.readFileSync(image)
async function run({p,app,q,dialogs,click,label,wait}){
 const real=await app.evaluate(({app})=>app.getPath('userData'))
 assert.equal(path.join(real,'workspace'),workspace)
 const session=()=>p.evaluate(async()=>(await window.pixelHost.engine['runtime.monitor']({})).session)
 const preview=async()=>{
   await p.waitForFunction(()=>document.querySelector('.half .paper')?.dataset.width==='3000'&&
     document.querySelector('.half img.asset')?.naturalWidth===3000,undefined,{timeout:90000})
   const id=(await q('.half img.asset').getAttribute('src')).split('/').at(-1)
   assert.match(id,/^[a-z0-9_-]+$/i)
   return path.join(workspace,'cache','previews',id+'.png')
 }
 await dialogs([image])
 await click('添加文件')
 await click('单图模式')
 await q('.file-row .tile').dblclick()
 await openTool(p,'AI 抠图')
 assert.equal(await session(),null)
 assert.equal(await label('AI 抠图').isChecked(),false)
 const start=Date.now()
 await label('AI 抠图').check()
 await p.waitForFunction(()=>document.querySelector('.session-state .ok,.session-state .error')||
   document.querySelector('.session-state')?.innerText.includes('待选择或下载权重'),undefined,{timeout:90000})
 assert.match(await q('.session-state').innerText(),/已加载/)
 const current=await session()
 assert.equal(current.model,'ben3')
 const regular=await preview()
 assert.equal(await q('.history select').inputValue(),'-1')
 console.log('✓ BEN3',current.device,'首次加载及单图预览',Date.now()-start,'ms')
 await click('取消调整')
 await wait(()=>document.querySelector('.half .paper')?.dataset.width==='500')
 const next=Date.now()
 await openTool(p,'AI 抠图')
 const auto=await preview()
 assert.equal(await q('.history select').inputValue(),'0')
 assert.ok(fs.readFileSync(regular).equals(fs.readFileSync(auto)))
 assert.deepEqual(await session(),current)
 console.log('✓ 已驻留模型快捷试看与手动抠图预览一致',Date.now()-next,'ms')
 await click('应用')
 await wait(()=>document.querySelector('.history select')?.value==='1')
 await dialogs(output,1)
 await click('另存为')
 await wait(()=>document.body.innerText.includes('已确认.png'))
 const verified=py("import sys\nfrom PIL import Image, ImageChops\n"+
   "a,b=[Image.open(f).convert('RGBA') for f in sys.argv[1:]]\n"+
   "assert b.size==(3000,3000)\n"+
   "assert ImageChops.difference(a,b).getbbox(alpha_only=False) is None\n"+
   "print(b.size)",auto,output)
 assert.ok(fs.readFileSync(image).equals(original))
 await p.evaluate(()=>window.pixelHost.engine['runtime.matting']({action:'release',model:'ben3'}))
 assert.equal(await session(),null)
 console.log('✓ 全尺寸另存并逐像素核对',verified.trim(),'原图未变，已释放模型')
}
launch(run).then(done).catch(error=>{console.error(error);process.exitCode=1})
