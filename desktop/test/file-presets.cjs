// 使用同一个隔离数据目录重开应用，核对五个工具的同名预设互不串用。
const fs=require('node:fs')
const path=require('node:path')
const assert=require('node:assert/strict')
const {suite,openTool}=require('./support.cjs')
const {home,py,window:launch,done}=suite('file-presets')
const cases=[
 ['图片质检','input[aria-label="最小宽度"]','0','120'],
 ['图片信息导出','.inspection-settings input.flex','PixelFlow','网店目录'],
 ['图片查重','input[aria-label="相似度阈值"]','98','91'],
 ['分类归档','select[aria-label="一级目录"]','date','orientation'],
 ['高级批量重命名','input[aria-label="命名模板"]','{name}_{n}','IMG_{n}']
]
const saved='常用参数',manifest=path.join(home,'外部规则.json')
const source=path.join(home,'样图.png')
py("from PIL import Image;import sys;Image.new('RGB',(96,60),'red').save(sys.argv[1])",source)
async function run(){
 for(const restart of [false,true])await launch(async({app,p,q,button,click,label,wait,dialogs})=>{
  await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.setBackgroundThrottling(false))
  const panel='main.file-tools aside ',bar=panel+'.presets select[aria-label="功能预设"]'
  const value=(selector,expected)=>wait(([s,v])=>document.querySelector(s)?.value===v,[selector,expected])
  const save=async name=>{
   await label('预设名称').fill(name)
   await click('确认保存')
   await value(bar,name)
  }
  const upload=async file=>{
   await click('管理预设')
   await q(panel+'.presets input[type=file]').setInputFiles(file)
  }
  const custom=path.join(home,restart?'新输出':'共用输出')
  fs.mkdirSync(custom)
  const fields=q('.dock #output-fields')
  const shared=async()=>{
   assert.ok(await fields.locator('input[value=custom]').isChecked())
   assert.equal(await fields.getByLabel('输出目录').inputValue(),custom)
   assert.equal(await label('自动建子目录').isChecked(),false)
  }
  await openTool(p,'基础处理')
  await fields.locator('input[value=custom]').check()
  await dialogs([custom])
  await fields.getByRole('button',{name:'浏览'}).click()
  await value('#output-fields input[type=text]',custom)
  await label('自动建子目录').uncheck()
  if(!restart){
   await dialogs([source])
   await click('添加文件')
   await q('.file-row').first().waitFor()
  }
  const inplace=label('原地改名')
  for(const [name,control,initial,edited] of cases){
   await openTool(p,name)
   const selector=panel+control,field=q(selector),rename=name==='高级批量重命名'
   if(!restart){
    assert.equal(await field.inputValue(),initial)
    if(control.startsWith('select'))await field.selectOption(edited)
    else{await field.fill(edited);await field.press('Tab')}
    if(rename)await inplace.check()
    await click('保存预设')
    await save(saved)
    if(rename){
     assert.ok(await inplace.isChecked(),'保存不应更改这一次的手工选择')
     await dialogs(manifest)
     await click('管理预设');await click('导出当前参数')
     await q('.toast').filter({hasText:'.json'}).waitFor()
     const profile=JSON.parse(fs.readFileSync(manifest,'utf8'))
     assert.equal(profile.feature_id,'rename')
     assert.equal(profile.options.template,edited)
     assert.equal(profile.options.in_place,undefined)
     assert.equal(profile.options.destination,undefined)
     assert.equal(profile.policy,undefined)
    }
    await click('管理预设');await click('恢复默认参数')
    await value(bar,'default')
    await value(selector,initial)
    if(rename){
     assert.equal(await inplace.isChecked(),false)
     await click('预览新文件名')
     await q('.file-tools .report').waitFor()
     assert.ok(await button('另存副本').isEnabled())
    }
    await q(bar).selectOption(saved)
   }else if(name==='分类归档'){
    await upload(manifest)
    await q('.toast').filter({hasText:'请切换到匹配的功能'}).waitFor()
   }
   await value(bar,saved)
   await value(selector,edited)
   if(rename){
    assert.equal(await inplace.isChecked(),false)
    await q('.file-tools .report').waitFor({state:'hidden'})
    assert.ok(await button('另存副本').isDisabled())
   }
   if(rename||name==='图片信息导出'||name==='分类归档')await shared()
  }
  if(!restart)return console.log('✓ 五项预设保存、恢复默认和重新选择，原地改名与预览失效')
  console.log('✓ 重启后五个同名预设分别生效')
  await click('管理预设');await click('重命名');await save('交付规则')
  assert.equal(await q(bar+' option').count(),2)
  await dialogs(0)
  await click('管理预设');await click('删除预设')
  const warning=await app.evaluate(()=>global.testWarnings.at(-1))
  assert.equal(warning.message,'删除预设')
  assert.deepEqual(warning.buttons,['取消','删除预设'])
  assert.match(warning.detail,/交付规则/)
  assert.equal(await q(bar).inputValue(),'交付规则')
  assert.equal(await label('命名模板').inputValue(),'IMG_{n}')
  await dialogs(1)
  await click('删除预设')
  await value(bar,'default')
  assert.equal(await q(bar+' option').count(),1)
  assert.equal(await label('命名模板').inputValue(),'{name}_{n}')
  await inplace.check()
  await upload({name:'异常.json',mimeType:'application/json',buffer:Buffer.from('{"schema_version":9}')})
  await q('.toast').filter({hasText:'不支持此预设版本'}).waitFor()
  assert.ok(await inplace.isChecked())
  await upload(manifest)
  await save('导入规则')
  assert.equal(await label('命名模板').inputValue(),'IMG_{n}')
  assert.equal(await inplace.isChecked(),false)
  await shared()
  await openTool(p,'基础处理')
  await shared()
  console.log('✓ 改名、删除、JSON 导入与拒绝，保留共用路径且不自动开启原地改名')
  await click('工作流')
  await q('.flow-blank').waitFor()
  await q('.library-toggle').click()
  await q('.node-library [data-add-kind="rename"]').click()
  assert.equal(await label('命名模板').inputValue(),'{name}_{n}')
  await label('载入节点预设').selectOption({label:'导入规则'})
  assert.equal(await label('命名模板').inputValue(),'IMG_{n}')
  assert.equal(await q('#flow-output-fields input[value=overwrite]').count(),0)
  assert.ok(await q('#flow-output-fields input[value=copy]').isVisible())
  await click('撤销')
  assert.equal(await label('命名模板').inputValue(),'{name}_{n}')
  await click('撤销')
  await q('.flow-blank').waitFor()
  console.log('✓ 工作流重命名节点调用导入预设，禁止覆盖且可撤销')
 })
 assert.ok(fs.existsSync(source))
 done()
}
run().catch(e=>{console.error(e);process.exitCode=1})
