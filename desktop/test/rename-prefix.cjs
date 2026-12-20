// 两目录交错导入。核对预览、实际副本、旧参数迁移，以及工作流里的同一组设置。
const fs=require('node:fs')
const path=require('node:path')
const assert=require('node:assert/strict')
const {suite,openTool}=require('./support.cjs')
const {home,py,window:launch,done}=suite('rename-prefix')
const samples=[
 ['甲/旅行 北京--海边--正面.png','旅行_001.png','海边_001.png'],
 ['乙/独照.png','独照_001.png',null],
 ['乙/设计_01--山谷--v1.jpg','设计_001.jpg','山谷_001.jpg'],
 ['甲/留白----剪影.png','留白_001.png',null],
 ['乙/旅行--海边--背面.bmp','旅行_002.bmp','海边_002.bmp']
]
const files=samples.map(([name])=>path.join(home,name))
const out=path.join(home,'desktop','PixelFlow_output')
py("import sys,pathlib;from PIL import Image\nfor i,file in enumerate(sys.argv[1:]):\n p=pathlib.Path(file);p.parent.mkdir(exist_ok=True);Image.new('RGB',(96+i,60),(i*40,40,200)).save(p)",...files)
const originals=files.map(file=>fs.readFileSync(file))
const saved='按地点编号'
async function rules(label,separator='',part='1'){
 for(const [key,expected] of Object.entries({
  命名模板:'{prefix}_{n}',重新编号:'prefix',起始序号:'1',补零位数:'3',分隔符:separator,提取位置:part
 }))assert.equal(await label(key).inputValue(),expected,key)
 for(const name of ['分隔符','提取位置']){
  const input=label(name)
  await input.scrollIntoViewIfNeeded()
  assert.ok(await input.isEditable())
  assert.ok(await input.evaluate(el=>{
   const box=el.getBoundingClientRect(),panel=el.closest('aside')
   return panel.scrollWidth<=panel.clientWidth+1&&box.width>30&&box.right<=innerWidth+1&&
    document.elementFromPoint(box.x+box.width/2,box.y+box.height/2)===el
  }),name+'应能完整显示和点击')
 }
}
async function run(){
 await launch(async({app,p,q,button,click,label,wait,dialogs,size})=>{
  await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.setBackgroundThrottling(false))
  await size(1024,675)
  await openTool(p,'高级批量重命名')
  await dialogs(files)
  await click('添加文件')
  await wait(()=>document.querySelector('select[aria-label="处理范围"] option')?.textContent.includes('5'))
  await label('保留目录结构').uncheck()
  const rows=q('.organize-results tbody tr')
  const valid=samples.filter(row=>row[2])
  const preview=async(list,column)=>{
   await click('预览新文件名')
   await rows.first().waitFor()
   assert.deepEqual(await rows.evaluateAll(els=>els.map(tr=>[
    tr.querySelector('td:first-child button').textContent,tr.querySelector('td strong')?.textContent??null
   ])),list.map(row=>[path.basename(row[0]),row[column]]))
  }
  const copy=async(list,column)=>{
   await dialogs(1)
   await click('另存副本')
   await q('.file-actions .summary').getByText('已完成 '+list.length+' 项').waitFor()
   for(const row of list)assert.deepEqual(fs.readFileSync(path.join(out,row[column])),originals[samples.indexOf(row)])
  }
  await click('按前缀分组编号')
  await rules(label)
  await preview(samples,1)
  await copy(samples,1)
  console.log('✓ 快捷规则按空格、短横线和下划线提取首段，跨目录连续计数，5 张副本逐字节相同')

  const selected=name=>wait(n=>document.querySelector('.presets select')?.value===n,name)
  await click('管理预设');await click('恢复默认参数')
  await wait(()=>document.querySelector('[aria-label="命名模板"]')?.value==='{name}_{n}')
  await click('管理预设')
  const old={feature_id:'rename',schema_version:1,options:{template:'{sku}_{n}',group:'sku'}}
  await q('.presets input[type=file]').setInputFiles({name:'旧分组.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(old))})
  await click('确认保存')
  await selected('旧分组')
  await rules(label)
  await label('分隔符').fill('--')
  await label('提取位置').fill('2')
  await label('提取位置').press('Tab')
  await click('保存预设')
  await label('预设名称').fill(saved)
  await click('确认保存')
  await selected(saved)
  await label('功能预设').selectOption('旧分组')
  await wait(()=>document.querySelector('[aria-label="提取位置"]')?.value==='1')
  await rules(label)
  await label('功能预设').selectOption(saved)
  await wait(()=>document.querySelector('[aria-label="提取位置"]')?.value==='2')
  await rules(label,'--','2')
  await preview(samples,2)
  assert.deepEqual(await rows.locator('td.error').allTextContents(),Array(2).fill('未找到指定的文件名片段'))
  assert.ok(await button('另存副本').isDisabled())
  await click('勾选可执行项')
  await rows.first().waitFor({state:'hidden'})
  await preview(valid,2)
  await copy(valid,2)
  assert.deepEqual(fs.readdirSync(out).sort(),[...samples.map(row=>row[1]),...valid.map(row=>row[2])].sort())
  assert.deepEqual(files.map(file=>fs.readFileSync(file)),originals)
  console.log('✓ 旧预设迁移，自定义 -- 第 2 段，缺段与空段逐图拦截，仅复制 3 项，原件全部保留')
 })
 await launch(async({app,p,q,click,label})=>{
  await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.setBackgroundThrottling(false))
  await openTool(p,'高级批量重命名')
  assert.equal(await label('功能预设').inputValue(),saved)
  await rules(label,'--','2')
  await click('工作流')
  await q('.flow-blank').waitFor()
  await q('.library-toggle').click()
  await q('.node-library [data-add-kind=rename]').click()
  await label('载入节点预设').selectOption({label:saved})
  await rules(label,'--','2')
  await click('撤销');await click('撤销')
  await q('.flow-blank').waitFor()
  console.log('✓ 重启保留自定义分隔符和段号，工作流重命名节点载入同一份规则')
 })
 done()
}
run().catch(e=>{console.error(e);process.exitCode=1})
