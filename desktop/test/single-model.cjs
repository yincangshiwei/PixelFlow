// 隔离工作区。真实配置和预设读写配合模拟的抠图常驻会话，验证两种模式共用参数栏时的边界。
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {suite,openTool}=require('./support.cjs')
const {home,py,window:launch,done}=suite('single-model')
const images=['花.png','草.png'].map(name=>path.join(home,name))
py("from PIL import Image;import sys;[Image.new('RGB',(90,60),'orange').save(f) for f in sys.argv[1:]]",...images)

async function setup({app,p}){
 const data=path.join(await app.evaluate(({app})=>app.getPath('userData')),'workspace')
 assert.ok(data.startsWith(home+path.sep))
 function fixture(file,value){
  fs.mkdirSync(path.dirname(file),{recursive:true})
  fs.writeFileSync(file,JSON.stringify(value))
 }
 for(const model of ['ben3','ben2']){
  const dir=path.join(data,'runtime','envs',model)
  fixture(path.join(dir,'env_meta.json'),{ready:true,torch_cuda_available:true,torch_version:'UI sample'})
  fixture(path.join(dir,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python'),{})
  fixture(path.join(data,'models','matting',model,model==='ben3'?'ben3.safetensors':'model.safetensors'),{})
 }
 await p.evaluate(async()=>{
  const host=window.pixelHost.engine,args={feature_id:'transparent_image',schema_version:1}
  await host['preset.save']({...args,name:'单图候选',options:{enable_matting:true,matting_model:'ben2'}})
  await host['preset.load']({...args,name:'default'})
 })
}

async function check({app,p,q,click,label,dialogs,wait}){
 await openTool(p,'透明图处理')
 await click('原始素材')
 // 两张测试图保留了不同草稿。即使断言失败也要能退出这个隔离会话。
 await dialogs(images,1)
 await click('添加文件')
 await wait(()=>document.querySelector('.file-row img.asset')?.naturalWidth)
 const id=(await q('.file-row img.asset').first().getAttribute('src')).split('/').at(-1)
 await app.evaluate(({ipcMain},id)=>{
  for(const key of ['runtime.matting','runtime.monitor','runtime.visibility','preview.request'])ipcMain.removeHandler('engine:'+key)
  let session=null
  global.loadedModels=[]
  ipcMain.handle('engine:runtime.matting',(_,{action,model})=>{
   if(action==='load')global.loadedModels.push(model)
   session=action==='load'?{model,device:'cuda'}:null
   return {session,error:''}
  })
  ipcMain.handle('engine:runtime.monitor',()=>({session,cpu:null,memory:null,gpu:null}))
  ipcMain.handle('engine:runtime.visibility',()=>({session}))
  ipcMain.handle('engine:preview.request',(_,{revision,options})=>{
   if(options.enable_matting)global.lastMatting=options.matting_model
   return {revision,resource_id:id,width:90,height:60,
     pixel_width:90,pixel_height:60,expires_at:Date.now()+60000,details:{}}
  })
 },id)
 const loaded=()=>q('.session-state').filter({hasText:'已加载'}).waitFor()
 const defaults=()=>p.evaluate(async()=>{
  const host=window.pixelHost.engine
  return [(await host['runtime.get']({})).settings.model,
    (await host['preset.list']({feature_id:'transparent_image',schema_version:1})).selected]
 })
 await label('AI 抠图').check()
 await loaded()
 await label('候选蒙版').selectOption('2')
 await click('单图模式')
 assert.deepEqual(await app.evaluate(()=>global.loadedModels),['ben3'])
 await q('.file-row .tile').first().dblclick()
 await app.evaluate(()=>{global.lastMatting=null})
 await openTool(p,'AI 抠图')
 await loaded()
 await wait(()=>document.querySelector('.half .paper')?.dataset.width==='90'&&document.querySelector('.single-actions')?.innerText.includes('临时预览'))
 assert.ok(await label('AI 抠图').isChecked())
 assert.equal(await q('.history select').inputValue(),'0')
 assert.deepEqual(await app.evaluate(()=>[global.loadedModels,global.lastMatting]),[['ben3'],'ben3'])
 await label('候选蒙版').selectOption('2')
 assert.equal(await q('.history select').inputValue(),'-1')
 await label('候选蒙版').selectOption('auto')
 assert.equal(await q('.history select').inputValue(),'0')
 await click('取消预览')
 assert.equal(await label('AI 抠图').isChecked(),false)
 await click('预览抠图效果')
 assert.ok(await label('AI 抠图').isChecked())
 assert.deepEqual(await app.evaluate(()=>global.loadedModels),['ben3'])
 await openTool(p,'基础处理')
 assert.equal(await q('.history select').inputValue(),'0')
 console.log('✓ 已加载模型快捷试看，复原或取消后再预览，不重复加载，不写历史，允许直接切换')
 await openTool(p,'透明图处理')
 assert.equal(await label('AI 抠图').isChecked(),false)
 await label('功能预设').selectOption('单图候选')
 await loaded()
 assert.equal(await label('抠图模型').inputValue(),'ben2')
 assert.deepEqual(await defaults(),['ben3','default'])
 await label('抠图模型').selectOption('ben3')
 await loaded()
 await label('抠图模型').selectOption('ben2')
 await loaded()
 await label('边缘精炼').check()
 assert.deepEqual(await defaults(),['ben3','default'])
 await click('返回预览')
 await click('批量模式')
 await loaded()
 assert.equal(await label('抠图模型').inputValue(),'ben3')
 assert.equal(await label('候选蒙版').inputValue(),'2')
 await click('单图模式')
 await q('.file-row .tile').first().dblclick()
 await loaded()
 assert.equal(await label('抠图模型').inputValue(),'ben2')
 assert.ok(await label('边缘精炼').isChecked())
 await click('返回预览')
 await click('批量模式')
 await loaded()
 // 使批量默认模型的写入应答晚于切入下一张单图，旧回调不能改写新草稿。
 const state=await p.evaluate(()=>window.pixelHost.engine['runtime.get']({}))
 await app.evaluate(({ipcMain},state)=>{
  ipcMain.removeHandler('engine:runtime.update')
  ipcMain.handle('engine:runtime.update',(_,{patch})=>new Promise(resolve=>{
   global.finishUpdate=()=>resolve({...state,settings:{...state.settings,...patch}})
  }))
 },state)
 await label('抠图模型').selectOption('ben2')
 await click('单图模式')
 await q('.file-row .tile').last().dblclick()
 await openTool(p,'透明图处理')
 await app.evaluate(()=>global.finishUpdate())
 await label('AI 抠图').check()
 await loaded()
 assert.equal(await label('抠图模型').inputValue(),'ben3')
 console.log('✓ 单图模型、预设及旧应答隔离')
}
async function run(){
 await launch(setup)
 await launch(check)
 done()
 console.log('抠图模型、预设与草稿保持隔离，切换模式后忽略旧批量模型应答')
}
run().catch(error=>{console.error(error);process.exitCode=1})
