// 同一份隔离用户资料，三次启动分别验证空画布、旧流程迁移和重定向桌面。
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {suite}=require('./support.cjs')
const {home,py,window:launch,done}=suite('templates')
const desktop=path.join(home,'desktop')
const redirected=path.join(home,'重定向桌面')
const images=['输入甲.png','输入乙.png'].map(name=>path.join(home,name))
py("import sys;from PIL import Image;[Image.new('RGB',(90+i,70),(i,90,10)).save(f) for i,f in enumerate(sys.argv[1:])]",...images)
const originals=images.map(file=>fs.readFileSync(file))
const legacy=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../docs/examples/白底产品图排版.pixelflow.json'),'utf8'))
legacy.name='旧版自定义排版'
const official='JPG 批量压缩',custom='客户小图',folder='交付文件'
const description='适用透明素材\n交付前转成 JPG',revised='首批图册预览，质量 85%'

function library({p,click}){
 const dialog=p.getByRole('dialog',{name:'工作流模板'})
 const button=name=>dialog.getByRole('button',{name,exact:true})
 const load=async name=>{
  await button('加载模板'+name).click()
  await dialog.waitFor({state:'hidden'})
 }
 const open=async(tab,entry='模板库')=>{
  await click(entry)
  await button(tab).click()
 }
 const group=name=>button(name).click()
 return {button,open,group,load}
}

async function blank({click,q,button}){
 await click('工作流')
 await q('.flow-blank').waitFor()
 assert.equal(await q('.flow-node').count(),0)
 assert.equal(await q('.flow-wires .wire').count(),0)
 assert.equal(await q('.flow-errors').count(),0)
 for(const name of ['保存模板','刷新清单','查看清单','运行流程'])assert.ok(await button(name).isDisabled(),name)
 for(const name of ['选择模板','添加首个节点'])assert.ok(await button(name).isEnabled(),name)
}

async function initial(t){
 await blank(t)
 await t.p.evaluate(flow=>{
  localStorage.setItem('pf.desktop.v1.flows.v1',JSON.stringify([flow]))
  localStorage.setItem('pf.desktop.v1.lastFlow',JSON.stringify(flow.name))
 },legacy)
}

async function start(t,files,expected){
 assert.equal(await t.p.evaluate(()=>window.pixelHost.desktop()),expected)
 await t.dialogs(files)
 await t.click('添加文件')
 await t.q('.file-row').nth(files.length-1).waitFor()
 await blank(t)
}

async function targets({q,click,wait},root){
 await wait(()=>!!document.querySelector('.actions .run:enabled'))
 await click('查看清单')
 const paths=(await q('dialog .entry span.flex').allTextContents()).map(text=>text.replace(/^\d+\s+/,''))
 assert.ok(paths.length>0)
 for(const file of paths)assert.ok(path.resolve(file).startsWith(root+path.sep),file)
 await click('关闭')
 return paths
}

async function runJpg({click,q},paths,count){
 assert.equal(paths.length,count)
 assert.ok(paths.every(file=>path.extname(file)==='.jpg'&&!fs.existsSync(file)))
 await click('运行流程')
 await q('.actions').getByText('已完成 · 已写出 '+count+' 个文件',{exact:true}).waitFor()
 py(`
from PIL import Image
import sys
for filename in sys.argv[1:]:
    with Image.open(filename) as image:
        assert image.format=='JPEG'
        image.load()
`,...paths)
}

async function create(t){
 const {p,q,click,label,dialogs,wait}=t
 const {open,load,button,group}=library(t)
 await start(t,images,desktop)
 await open('我的模板','选择模板')
 await click('编辑说明'+legacy.name)
 assert.equal(await label('模板说明').inputValue(),'')
 await label('模板说明').fill('旧模板补充说明')
 await click('保存修改')
 await p.getByText('旧模板补充说明',{exact:true}).waitFor()
 await load(legacy.name)
 assert.deepEqual(await q('.flow-node').evaluateAll(els=>els.map(el=>el.dataset.kind)),legacy.nodes.map(n=>n.kind))
 assert.equal(await q('.flow-wires .wire').count(),legacy.edges.length)
 assert.equal((await targets(t,desktop)).length,1)
 await click('新建流程')
 await q('.flow-blank').waitFor()
 await open('官方模板')
 assert.equal(await button('编辑模板'+official).count(),0)
 await load(official)
 assert.equal(await q('.flow-node[data-kind="path"]').count(),0)
 assert.match(await q('.flow-node[data-kind="source"] .node-detail').innerText(),/全部素材 · 2 张/)
 await runJpg(t,await targets(t,desktop),2)
 console.log('✓ 旧流程可手动加载，官方模板使用当前素材并在隔离桌面写出两张 JPG')

 const subdir=path.join(desktop,folder)
 fs.mkdirSync(subdir)
 await q('.flow-node[data-kind="basic_process"]').click()
 await q('#flow-output-fields input[value="custom"]').check()
 await dialogs([subdir])
 await q('#flow-output-fields').getByRole('button',{name:'浏览'}).click()
 await wait(value=>document.querySelector('[aria-label="输出目录"]')?.value===value,subdir)
 await targets(t,subdir)
 await p.keyboard.press('Control+s')
 assert.equal(await label('模板说明').inputValue(),'将当前素材转为质量 85% 的 JPG 副本。')
 await label('模板名称').fill(custom)
 await label('模板分组').fill('待整理')
 await label('模板说明').fill(description)
 await click('确认保存')
 await label('模板名称').waitFor({state:'hidden'})
 await open('我的模板')
 const search=label('搜索模板、说明或分组')
 await search.fill('交付前')
 assert.equal(await button('加载模板'+custom).count(),1)
 assert.equal(await button('加载模板'+legacy.name).count(),0)
 await search.fill('')
 await click('新建分组')
 await label('分组名称').fill('小图')
 await click('确认创建')
 await group('待整理')
 await click('编辑模板'+custom)
 assert.equal(await label('模板分组').inputValue(),'待整理')
 assert.equal(await label('模板说明').inputValue(),description)
 await label('模板分组').fill('小图')
 await label('模板说明').fill('待核对的图册')
 await click('保存修改')
 await group('小图')
 await button('加载模板'+custom).waitFor()
 const saved=()=>p.evaluate(name=>JSON.parse(localStorage.getItem('pf.desktop.v1.workflowTemplates.v1')).entries.find(e=>e.flow.name===name),custom)
 const before=await saved()
 await click('编辑说明'+custom)
 assert.equal(await label('模板名称').count(),0)
 assert.equal(await label('模板说明').inputValue(),'待核对的图册')
 await label('模板说明').fill(revised)
 await click('保存修改')
 await p.getByText(revised,{exact:true}).waitFor()
 assert.deepEqual(await saved(),{...before,description:revised})
 await click('重命名分组')
 await label('分组名称').fill('交付组')
 await click('确认修改')
 await group('交付组')
 await button('加载模板'+custom).waitFor()
 console.log('✓ 另存自定义模板、创建分组、移入已有组、重命名并保留成员')
}

async function reopened(t){
 const {app,p,click,q,label,dialogs}=t
 const {open,load,group,button}=library(t)
 await start(t,images.slice(1),redirected)
 await open('我的模板')
 await group('交付组')
 await p.getByText(revised,{exact:true}).waitFor()
 await load(custom)
 await click('保存模板')
 assert.equal(await label('模板说明').inputValue(),revised)
 await click('取消')
 const destination=path.join(redirected,folder)
 assert.equal(await label('输出目录').inputValue(),destination)
 // 迁移位置后按新路径重新授权，不能沿用此前桌面的权限。
 await dialogs(1)
 await click('授权路径')
 const moved=await targets(t,destination)
 assert.equal(await app.evaluate(()=>global.testWarnings.at(-1).detail),destination)
 await runJpg(t,moved,1)
 assert.deepEqual(fs.readdirSync(path.join(desktop,folder)),[])
 await label('独立输出').click()
 await open('官方模板')
 await dialogs(0,1)
 await button('加载模板'+official).click()
 assert.equal(await app.evaluate(()=>global.testWarnings.at(-1).message),'放弃改动')
 assert.ok(await button('加载模板'+official).isVisible())
 assert.ok((await q('.flow-bar h2').innerText()).includes(custom+' *'))
 await load(official)
 assert.ok(await q('#flow-output-fields input[value="desktop"]').isChecked())
 const paths=await targets(t,redirected)
 assert.equal(paths.length,1)
 assert.ok(!paths[0].startsWith(destination+path.sep))
 assert.deepEqual(images.map(file=>fs.readFileSync(file)),originals)
 console.log('✓ 再次启动仍为空画布，模板适配新素材和重定向桌面，官方模板与自定义模板相互独立')

 await open('我的模板')
 await group('交付组')
 await dialogs(0,1)
 await click('删除分组')
 assert.match(await app.evaluate(()=>global.testWarnings.at(-1).detail),/交付组/)
 assert.equal(await button('交付组').getAttribute('aria-pressed'),'true')
 await click('删除分组')
 await button('交付组').waitFor({state:'hidden'})
 await group('未分组')
 await button('加载模板'+custom).waitFor()
 assert.equal(await button('加载模板'+legacy.name).count(),1)
 await click('编辑说明'+custom)
 await label('模板说明').fill('')
 await click('保存修改')
 await button('加载模板'+custom).waitFor()
 await label('搜索模板、说明或分组').fill('图册')
 assert.equal(await button('加载模板'+custom).count(),0)
 console.log('✓ 删除自定义分组保留模板，旧流程只迁移一次')
 await button('关闭').click()
 await damagedLibrary(t)
}

async function damagedLibrary(t){
 const {p,label,click}=t
 const {open,button}=library(t)
 const key='pf.desktop.v1.workflowTemplates.v1'
 const stored=()=>p.evaluate(key=>localStorage.getItem(key),key)
 const original=await p.evaluate(({key,custom})=>{
  const data=JSON.parse(localStorage.getItem(key))
  const entry=data.entries.find(e=>e.flow.name===custom)
  entry.description={unknown:'旧版异常说明'}
  data.entries.push({...entry,description:'同名旧记录'},{flow:{version:999}})
  const raw=JSON.stringify(data,null,2)
  localStorage.setItem(key,raw)
  return raw
 },{key,custom})
 await open('我的模板')
 await p.getByText('2 个旧流程无法读取，原始记录仍保留。',{exact:true}).waitFor()
 await click('编辑说明'+custom)
 assert.equal(await label('模板说明').inputValue(),'')
 await label('模板说明').fill('补录说明')
 // 只拦截隔离工作台的备份写入，验证失败时既不丢原始记录，也不关闭编辑框。
 await p.evaluate(key=>{
  const write=Storage.prototype.setItem
  window.restoreStorage=()=>{Storage.prototype.setItem=write;delete window.restoreStorage}
  Storage.prototype.setItem=function(k,v){
   if(k.startsWith(key+'.backup.'))throw new DOMException('Storage full','QuotaExceededError')
   return write.call(this,k,v)
  }
 },key)
 try{
  await click('保存修改')
  await p.getByText('模板保存失败，请检查本地存储。',{exact:true}).waitFor()
  assert.equal(await stored(),original)
  assert.equal(await label('模板说明').inputValue(),'补录说明')
 }finally{await p.evaluate(()=>window.restoreStorage())}
 await click('保存修改')
 await p.getByText('补录说明',{exact:true}).waitFor()
 assert.deepEqual(await p.evaluate(key=>Object.keys(localStorage)
  .filter(k=>k.startsWith(key+'.backup.')).map(k=>localStorage.getItem(k)),key),[original])
 assert.equal(JSON.parse(await stored()).entries.length,2)

 await click('编辑说明'+custom)
 await label('模板说明').fill('过期的改动')
 const newer=await p.evaluate(({key,custom})=>{
  const data=JSON.parse(localStorage.getItem(key))
  data.entries.find(e=>e.flow.name===custom).description='其他窗口刚保存的说明'
  const raw=JSON.stringify(data)
  localStorage.setItem(key,raw)
  return raw
 },{key,custom})
 await click('保存修改')
 assert.equal(await stored(),newer)
 await click('取消')
 await p.getByText('其他窗口刚保存的说明',{exact:true}).waitFor()
 console.log('✓ 损坏和重复条目原样备份，异常说明可补录，备份失败与过期写入均保留原库')

 const canvas=await t.q('.flow-bar h2').innerText()
 await t.dialogs(0,1)
 await click('删除模板'+custom)
 assert.ok((await t.app.evaluate(()=>global.testWarnings.at(-1).detail)).includes(custom))
 assert.equal(await stored(),newer)
 await click('删除模板'+custom)
 await button('加载模板'+custom).waitFor({state:'hidden'})
 assert.deepEqual(JSON.parse(await stored()).entries.map(e=>e.flow.name),[legacy.name])
 assert.equal(await t.q('.flow-bar h2').innerText(),canvas)
 console.log('✓ 取消删除保留模板，确认后仅移除所选模板并保留当前画布')
}

async function run(){
 await launch(initial)
 await launch(create)
 fs.writeFileSync(path.join(home,'.redirect-desktop'),'')
 await launch(reopened)
 done()
}
run().catch(error=>{console.error(error);process.exitCode=1})
