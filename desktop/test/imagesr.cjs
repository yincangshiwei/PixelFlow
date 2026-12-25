// 只在隔离窗口检查配置、预设和节点。安装对话框选择取消，不下载依赖或模型。
const path=require('node:path')
const assert=require('node:assert/strict')
const {suite}=require('./support.cjs')
process.env.PF_TRACE_PREVIEWS='1'
const {home,py,window:launch,done}=suite('imagesr')
const source=path.join(home,'方图.png')
py("from PIL import Image;import sys;Image.new('RGBA',(3000,3000),(45,24,90,125)).save(sys.argv[1])",source)

// 在隔离工作区创建环境状态样本。只检查设备选择、就绪提示和禁用状态，不触发模型推理。
function environment(workspace,cuda){
 assert.ok(workspace.startsWith(home+path.sep))
 py(`
from pathlib import Path
import sys
sys.path.insert(0,str(Path.cwd().parent))
from engine.adapters.imagesr import ImageSR
from engine.adapters.state import atomic_json
model=ImageSR(Path(sys.argv[1]))
for name in [*model.versions(False),*model.versions(True)]:
    file=Path(name)
    file.parent.mkdir(parents=True,exist_ok=True)
    file.touch()
atomic_json(model.env_meta,dict(files=model.versions(False),cpu=True,cuda=sys.argv[2]=='true',torch='UI fixture'))
atomic_json(model.model_meta,model.versions(True))
`,workspace,String(cuda))
}

async function cancellation({app,p,q,click,button}){
 assert.deepEqual(await p.evaluate(()=>window.pixelHost.engine['preview.cancel']({slot:'idle',revision:1})),{cancelling:false})
 // 单独在本次测试窗口模拟长耗时请求，核对取消消息对应的 slot 和 revision。
 await app.evaluate(({ipcMain})=>{
   const pending=new Map()
   global.cancelledSr=[]
   ipcMain.removeHandler('engine:preview.request')
   ipcMain.removeHandler('engine:preview.cancel')
   ipcMain.handle('engine:preview.request',(_,params)=>{
     if(params.purpose!=='draft'||params.options.engine!=='imagesr')return {revision:-1}
     return new Promise(resolve=>pending.set(params.slot+':'+params.revision,resolve))
   })
   ipcMain.handle('engine:preview.cancel',(_,params)=>{
     const key=params.slot+':'+params.revision
     if(!pending.has(key))throw Error('预览版本不匹配')
     pending.get(key)({revision:-1})
     pending.delete(key)
     global.cancelledSr.push(key)
     return {cancelling:true}
   })
 })
 for(const action of ['取消预览并返回','高清放大引擎']){
   await click('单张试调')
   await button('取消预览并返回').waitFor()
   await click(action)
   await button('取消预览并返回').waitFor({state:'hidden'})
 }
 await q('.runtime-panel > fieldset:enabled').waitFor()
 const cancelled=await app.evaluate(()=>global.cancelledSr)
 assert.equal(cancelled.length,2)
 assert.equal(new Set(cancelled).size,2)
 console.log('✓ 长耗时预览在主动取消或打开设置时按版本终止（模拟请求）')
}

async function run(){
 let workspace
 await launch(async context=>{
   const {app,p,q,button,label,click,dialogs,wait,size}=context
   workspace=path.join(await app.evaluate(({app})=>app.getPath('userData')),'workspace')
   await click('高清放大')
   assert.equal(await button('原始素材').getAttribute('aria-pressed'),'true')
   await dialogs([source])
   await click('添加文件')
   await wait(()=>document.querySelector('.scale-dimensions')?.textContent.includes('3000 × 3000'))
   const engine=label('放大引擎'),factor=label('ImageSR 倍率'),creativity=label('创意强度')
   assert.equal(await engine.inputValue(),'dlss5')
   await label('多趟放大').check()
   await engine.selectOption('imagesr')
   assert.equal(await factor.inputValue(),'2')
   assert.equal(await creativity.inputValue(),'2')
   assert.match(await q('.scale-dimensions b').textContent(),/6000 × 6000/)
   assert.equal(await q('.scale-dimensions .error').count(),0)
   assert.match(await q('.sr-resources').innerText(),/图像缓冲约 .*MiB.*可用内存/)
   assert.equal(await label('多趟放大').count(),0)
   for(const mode of ['列表','宫格']){
     await click(mode)
     await wait(()=>document.querySelector('.file-row img.asset')?.naturalWidth)
     await q('.file-row .tile').dblclick()
     await wait(()=>document.querySelector('.half .paper')?.dataset.width==='3000')
     assert.equal(await button('原始素材').getAttribute('aria-pressed'),'true')
     await click('返回总览')
   }
   assert.ok(await app.evaluate(()=>global.previewKinds.length>0&&global.previewKinds.every(k=>k.purpose==='source')))
   await click('单张试调')
   await q('.preview-error').waitFor()
   assert.match(await q('.preview-error').innerText(),/ImageSR/)
   await click('返回总览')
   assert.equal(await button('原始素材').getAttribute('aria-pressed'),'true')
   console.log('✓ ImageSR 宫格、列表和双击只看原图，单张试调才计算放大预览')
   await factor.selectOption('4')
   assert.match(await q('.scale-dimensions .error').textContent(),/12000 × 12000/)
   assert.match(await q('.op-upscale').innerText(),/成品超过 89478485 像素/)
   assert.equal(await q('.sr-resources').count(),0)
   await factor.selectOption('1')
   assert.equal(await q('.scale-dimensions .error').count(),0)
   await creativity.fill('9')
   assert.equal(await creativity.getAttribute('aria-invalid'),'true')
   await creativity.fill('7')
   await creativity.press('Enter')
   await engine.selectOption('dlss5')
   assert.ok(await label('多趟放大').isChecked())
   await engine.selectOption('imagesr')
   assert.equal(await creativity.inputValue(),'7')
   assert.equal(await factor.inputValue(),'1')
   await size(1024,695)
   await wait(()=>innerWidth===1024)
   assert.ok(await q('#parameters').evaluate(el=>el.scrollWidth<=el.clientWidth))
   await size(1536,925)
   await wait(()=>innerWidth===1536)
   console.log('✓ 放大引擎参数独立，方图大尺寸预估与像素限制，强度范围与窄栏布局')

   await click('工作流')
   await click('添加节点')
   await p.getByRole('menuitem',{name:'高清放大'}).click()
   await label('载入节点预设').selectOption('draft')
   await click('编辑完整参数')
   assert.equal(await engine.inputValue(),'imagesr')
   assert.equal(await creativity.inputValue(),'7')
   assert.match(await q('.op-upscale:visible').innerText(),/按每张上游图片的实际尺寸/)
   await factor.selectOption('2')
   await click('应用到节点')
   assert.match(await q('.flow-panel').innerText(),/ImageSR · 2× · 创意 7/)
   await click('高清放大')
   assert.equal(await factor.inputValue(),'1')
   await click('保存预设')
   await label('预设名称').fill('细节')
   await click('确认保存')
   await wait(()=>document.querySelector('select[aria-label="功能预设"]').value==='细节')
   await label('功能预设').selectOption('default')
   await wait(()=>document.querySelector('select[aria-label="放大引擎"]').value==='dlss5')
   await label('功能预设').selectOption('细节')
   await wait(()=>document.querySelector('select[aria-label="放大引擎"]').value==='imagesr')
   assert.equal(await creativity.inputValue(),'7')
   assert.equal(await factor.inputValue(),'1')
   console.log('✓ 工作流节点与工作台设置独立，普通预设保存与回读')

   await click('高清放大引擎')
   await q('.runtime-panel > fieldset:enabled').waitFor({timeout:60000})
   assert.match(await label('ImageSR 配置').innerText(),/2.45 GB.*魔搭 ModelScope/)
   assert.equal(await label('推理设备').inputValue(),'auto')
   assert.match(await label('ImageSR 配置').innerText(),/显存不足.*系统内存分层加载.*CPU/)
   assert.ok(await button('下载模型').isDisabled())
   assert.ok(await button('校验环境与模型').isDisabled())
   if(process.platform==='win32'){
     await label('推理设备').selectOption('cpu')
     await wait(async()=> (await window.pixelHost.engine['runtime.get']({})).settings.device==='cpu')
     assert.match(await label('ImageSR 配置').innerText(),/系统内存.*无需独立显卡/)
     await dialogs(0)
     await click('安装依赖')
     await p.getByRole('status').filter({hasText:'操作已取消'}).waitFor()
     assert.equal(await q('.runtime-banner .error').count(),0)
     assert.equal(await q('.runtime-progress').count(),0)
     const message=await app.evaluate(()=>global.testWarnings.at(-1)?.detail)
     assert.match(message,/imagesr/i)
     assert.match(message,/魔搭/)
     assert.match(message,/上海交大/)
     assert.match(message,/CPU 和系统内存/)
     await q('.settings-pages').getByText('抠图模型配置').click()
     assert.equal(await label('推理设备').inputValue(),'cpu')
     await label('推理设备').selectOption('auto')
     await wait(async()=> (await window.pixelHost.engine['runtime.get']({})).settings.device==='auto')
   }
   await click('关闭')
   console.log('✓ 与抠图共用设备偏好、未就绪状态、模型下载限制、安装确认取消')
   await cancellation(context)
 })
 if(process.platform==='win32')for(const cuda of [true,false]){
   environment(workspace,cuda)
   await launch(async({q,click,label,button,wait})=>{
     await click('工作区设置')
     await q('.settings-pages').getByText('高清放大引擎').click()
     await q('.runtime-panel > fieldset:enabled').waitFor({timeout:60000})
     const status=label('ImageSR 配置').locator('b')
     assert.equal(await label('推理设备').inputValue(),'auto')
     assert.match(await status.innerText(),cuda?/已就绪.*CUDA/:/已就绪.*CPU（系统内存）/)
     // 自动模式与手动 CUDA 可能显示相同的状态。等设置写入且面板恢复交互后再断言。
     async function selectDevice(device){
       await label('推理设备').selectOption(device)
       await wait(async d=>(await window.pixelHost.engine['runtime.get']({})).settings.device===d,device)
       await q('.runtime-panel > fieldset:enabled').waitFor()
     }
     await selectDevice('cuda')
     await status.filter({hasText:cuda?/已就绪.*CUDA/:/CUDA 不可用/}).waitFor()
     assert.equal(await button('下载模型').isDisabled(),!cuda)
     await selectDevice('cpu')
     await status.filter({hasText:/已就绪.*CPU（系统内存）/}).waitFor()
     assert.ok(await button('下载模型').isEnabled())
     await q('.settings-pages').getByText('抠图模型配置').click()
     await selectDevice('auto')
     await q('.settings-pages').getByText('高清放大引擎').click()
     await status.filter({hasText:cuda?/已就绪.*CUDA/:/已就绪.*CPU（系统内存）/}).waitFor()
     console.log('✓ ImageSR '+(cuda?'自动优先 GPU，可切 CPU':'无显卡自动使用 CPU，强制 CUDA 提示切换')+'（环境状态样本）')
   })
 }
 done()
}
run().catch(e=>{console.error(e);process.exitCode=1})
