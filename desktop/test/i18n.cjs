// 真实 Electron 窗口与 Python 引擎；系统语言和文件选择仅由隔离夹具提供。
const {_electron}=require('playwright-core')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')

const results=path.resolve('test-results')
fs.mkdirSync(results,{recursive:true})
const home=fs.mkdtempSync(path.join(results,'pf-i18n-'))
fs.writeFileSync(path.join(home,'.isolated'),'')
const screenshots=path.join(results,'i18n-evidence')
fs.mkdirSync(screenshots,{recursive:true})
const english=JSON.parse(fs.readFileSync(path.resolve('locales/en.json'),'utf8')).messages
const en=key=>english[key]??key
const sample=path.join(home,'保存.png')
const python=process.env.PF_PYTHON
if(!python)throw Error('请设置 PF_PYTHON 为可运行 PixelFlow 引擎的 Python 路径')
execFileSync(python,['-X','utf8','-c',
 'from PIL import Image;import sys;Image.new("RGBA",(87,50),(35,90,120,190)).save(sys.argv[1])',sample
],{windowsHide:true})
console.log('国际化隔离测试目录',home)

async function capture(app,p,name){
 // 隐藏窗口的第一次采集可能返回上一帧。先请求重绘，再等待页面完成一次绘制。
 try{
  const frame=async()=>{
   await app.evaluate(async({BrowserWindow})=>{
    const web=BrowserWindow.getAllWindows()[0].webContents
    web.invalidate()
    await web.capturePage()
   })
   await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))))
   return app.evaluate(async({BrowserWindow})=>{
    const image=await BrowserWindow.getAllWindows()[0].webContents.capturePage()
    if(image.isEmpty())throw Error('窗口尚未绘制')
    return image.toPNG().toString('base64')
   })
  }
  const data=await Promise.race([frame(),new Promise((_,reject)=>{
   setTimeout(()=>reject(Error('等待窗口绘制超时')),10000).unref()
  })])
  fs.writeFileSync(path.join(screenshots,name),Buffer.from(data,'base64'))
 }
 catch(error){console.warn('截图采集未完成，继续功能验收：',name,error.message.split('\n')[0])}
}

async function launch(systemLocale,test,base=home){
 const app=await _electron.launch({executablePath:require('electron'),args:[path.resolve('test/fixture.cjs')],
   env:{...process.env,PF_TEST_HOME:base,PF_TEST_LOCALE:systemLocale},timeout:30000})
 let p
 try{
  p=await app.firstWindow({timeout:22000})
  await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.setBackgroundThrottling(false))
  const errors=[]
  p.on('pageerror',error=>errors.push(error.message))
  p.on('console',message=>{if(message.type()==='error')errors.push(message.text())})
  p.setDefaultTimeout(18000)
  await p.locator('.tool-strip [aria-current="page"]').waitFor()
  await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setContentSize(1536,925))
  const wait=(fn,arg)=>p.waitForFunction(fn,arg,{timeout:30000})
  await wait(()=>!!document.querySelector('.feature-nav'))
  // 表单先挂载，随后 boot 会载入默认预设。等待 ready 的呈现结果再编辑草稿。
  await wait(loading=>{
   const run=document.querySelector('.actions .run')
   return !!run?.title&&!loading.includes(run.title)
  },['正在载入本机服务…',en('正在载入本机服务…')])
  const firstTool=p.locator('.tool-strip .feature-link').first()
  const lang=await p.locator('html').getAttribute('lang')
  assert.equal(await firstTool.getAttribute('aria-current'),'page')
  assert.equal(await firstTool.getAttribute('aria-label'),lang==='en'?en('基础处理'):'基础处理')
  await p.locator('#parameters .op-basic').waitFor()
  const language=()=>p.locator('.language-settings select')
  async function settings(){
   await p.locator('.settings-trigger').click()
   await language().waitFor()
  }
  async function closeSettings(){
   await p.locator('dialog[open] .dialog-inner > header button').click()
   await p.locator('.language-settings').waitFor({state:'hidden'})
  }
  async function choose(code){
   await language().selectOption(code)
   await wait(code=>document.documentElement.lang===code,code)
   assert.equal(await language().inputValue(),code)
  }
  const reload=async()=>{
   await p.locator('.language-settings .row.wrap button').nth(1).click()
  }
  const dialogs=(...values)=>app.evaluate((_,values)=>global.testDialogs.push(...values),values)
  const latestOpen=()=>app.evaluate(()=>global.testOpenDialogs.at(-1))
  const width=()=>p.locator('.canvas-size input').first()
  await test({app,p,wait,settings,closeSettings,language,choose,reload,dialogs,latestOpen,width})
  assert.deepEqual(errors,[])
 }catch(error){
  if(p){
   console.error((await p.locator('body').innerText()).slice(0,3000))
   await capture(app,p,'failure.png')
  }
  throw error
 }finally{await app.close()}
}

async function first(ctx){
 const {app,p,wait,settings,closeSettings,language,choose,dialogs,latestOpen,width}=ctx
 assert.equal(await app.evaluate(({app})=>app.getLocale()),'en-US')
 assert.equal(await p.locator('html').getAttribute('lang'),'en')
 assert.equal(await p.locator('.settings-trigger').getAttribute('title'),en('工作区设置'))
 assert.equal(await p.locator('.about-trigger').getAttribute('title'),en('关于'))
 assert.deepEqual(await p.locator('.mode-switch button').allTextContents(),[en('批量'),en('单图')])
 assert.match(en('工作区设置'),/[A-Za-z]/)
 await p.locator('.tool-strip').getByRole('button',{name:en('透明图处理'),exact:true}).click()
 await width().waitFor()
 await width().fill('934')
 await width().press('Enter')
 assert.equal(await width().inputValue(),'934')
 await dialogs([sample])
 await p.locator('.imports button').first().click()
 await p.locator('.file-row').first().waitFor()
 assert.equal(await p.locator('.file-row').count(),1)
 assert.ok((await p.locator('.file-row').innerText()).includes('保存.png'))
 const picked=await latestOpen()
 assert.equal(picked.title,en('添加图片、相机 RAW 或文档'))
 assert.equal(picked.filters[0].name,en('图片和文档'))
 assert.equal(picked.filters[1].name,en('全部文件'))
 await wait(info=>document.querySelector('.logs .log-line .info')?.textContent===info,en('信息'))
 await wait(label=>document.querySelector('.logs')?.textContent.includes(label),en('添加 {0} 张素材').replace('{0}','1'))
 await capture(app,p,'english-workspace.png')

 await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setContentSize(940,480))
 await wait(()=>{
  const run=document.querySelector('.actions .run')?.getBoundingClientRect()
  return run&&run.right<=innerWidth+1&&run.bottom<=innerHeight+1
 })
 assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'英文窄窗不应横向溢出')
 const clear=p.getByRole('button',{name:en('清空工作区'),exact:true})
 assert.ok(await clear.evaluate(button=>{
   const menu=button.nextElementSibling
   return menu?.matches('[aria-haspopup=menu]')&&button.getBoundingClientRect().right<=menu.getBoundingClientRect().left&&
     menu.getBoundingClientRect().right<=button.parentElement.getBoundingClientRect().right+1
 }),'英文窄窗清空图标应在批量操作左侧')
 await p.getByRole('button',{name:en('收起日志'),exact:true}).click()
 await p.getByRole('button',{name:en('收起输出设置'),exact:true}).click()
 assert.ok(await p.locator('.dock').evaluate(el=>el.scrollWidth<=el.clientWidth+1&&
   el.querySelector('.open-log').getBoundingClientRect().right<=innerWidth+1))
 await p.getByRole('button',{name:en('展开日志'),exact:true}).click()
 await p.getByRole('button',{name:en('展开输出设置'),exact:true}).click()
 await settings()
 assert.equal(await language().inputValue(),'en')
 assert.deepEqual(await language().locator('option').allTextContents(),['中文','English'])
 assert.ok(await p.evaluate(()=>{
  const rect=document.querySelector('dialog[open]').getBoundingClientRect()
  return rect.left>=0&&rect.top>=0&&rect.right<=innerWidth+1&&rect.bottom<=innerHeight+1
 }),'英文设置对话框应在窄窗范围内')
 await capture(app,p,'english-settings-narrow.png')
 await choose('zh-CN')
 await wait(()=>document.querySelector('.logs .log-line .info')?.textContent==='信息')
 await wait(()=>document.querySelector('.logs')?.textContent.includes('添加 1 张素材'))
 assert.equal(await width().inputValue(),'934')
 assert.equal(await p.locator('.file-row').count(),1)
 assert.ok((await p.locator('.file-row').innerText()).includes('保存.png'))
 await closeSettings()
 assert.equal(await p.locator('.settings-trigger').getAttribute('title'),'工作区设置')
 assert.equal(await p.locator('.about-trigger').getAttribute('title'),'关于')
 assert.deepEqual(await p.locator('.mode-switch button').allTextContents(),['批量','单图'])
 await dialogs([])
 await p.locator('.imports button').first().click()
 assert.equal((await latestOpen()).title,'添加图片、相机 RAW 或文档')
 console.log('✓ 首次英文系统自动匹配、即时切换、素材与宽度草稿保留、原生文件选择框同步、窄窗')

 await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setContentSize(1536,925))
 await settings()
 await choose('en')
 await wait(info=>document.querySelector('.logs .log-line .info')?.textContent===info,en('信息'))
 await closeSettings()
 await p.locator('.feature-nav .tool-launch').click()
 await p.locator('.tool-search input').fill('compress')
 const compress=p.locator('.tool-open[data-tool="compress"]')
 await compress.waitFor()
 assert.equal(await compress.locator('b').innerText(),en('图片压缩'))
 await p.keyboard.press('Escape')
 await p.locator('.tool-library').waitFor({state:'hidden'})
 assert.equal(await width().inputValue(),'934')

 await p.locator('.feature-nav .workflow-link').click()
 if(!await p.locator('#node-library').isVisible())await p.locator('.flow-bar .library-toggle').click()
 await p.locator('#node-library input[type="search"]').fill('cutout')
 const cutout=p.locator('#node-library [data-add-kind="transparent_image"]')
 await cutout.waitFor()
 assert.equal(await cutout.locator('span').innerText(),en('透明图处理'))
 await p.locator('.flow-bar').getByRole('button',{name:en('模板库'),exact:true}).click()
 await p.locator('.template-main aside').getByRole('button',{name:en('压缩转换'),exact:true}).waitFor()
 await p.locator('.template-search input').fill('JPG')
 await p.locator('.template-grid').getByText(en('JPG 批量压缩'),{exact:true}).waitFor()
 await p.getByRole('button',{name:en('关闭'),exact:true}).click()
 await p.locator('.template-library').waitFor({state:'hidden'})
 await p.locator('.tool-strip').getByRole('button',{name:en('透明图处理'),exact:true}).click()
 assert.equal(await width().inputValue(),'934')
 console.log('✓ 工作流英文节点搜索与官方模板分组/名称显示，返回工具保留草稿')

 await regressions(ctx)
 await settings()
 await choose('zh-CN')
 await closeSettings()
 assert.equal(await p.evaluate(()=>JSON.parse(localStorage.getItem('pf.desktop.v1.language'))),'zh-CN')
 console.log('✓ 英文工具搜索可找到图片压缩，最终手动选择中文并保存')
}

async function regressions({app,p,wait,settings,closeSettings,choose,reload,dialogs}){
 const q=selector=>p.locator(selector)
 const run=q('.actions .run')
 const ready=()=>wait(()=>document.querySelector('.actions .run')?.disabled===false)
 const button=key=>p.getByRole('button',{name:en(key),exact:true})
 const tool=async id=>{
  await q('.tool-launch').click()
  assert.equal(await q('.tool-library').getAttribute('aria-label'),'Toolbox')
  await q('.tool-search input').fill(id)
  await q('.tool-open[data-tool="'+id+'"]').click()
  await q('.tool-library').waitFor({state:'hidden'})
 }
 const localeDir=path.join(await app.evaluate(({app})=>app.getPath('userData')),'workspace','locales')
 const englishPath=path.join(localeDir,'en.json')
 const original=fs.readFileSync(englishPath,'utf8')
 const pack=JSON.parse(original)
 // Keep the code unchanged. The cached log rows must update on reload, and
 // translated option labels must never become engine parameters.
 Object.assign(pack.messages,{'信息':'Info (edited)','1:1':'Square',
   '需先授权{0}，请浏览选择或确认路径':'Allow {0}',
   '需要确认工作流路径，请点击“授权路径”或重新选取 · {0}':'Access needed · {0}'})
 fs.writeFileSync(englishPath,JSON.stringify(pack))
 const info=q('.logs .log-line .info').first()
 assert.equal(await info.textContent(),en('信息'))
 await settings()
 await reload()
 await wait(()=>document.querySelector('.logs .log-line .info')?.textContent==='Info (edited)')
 await closeSettings()
 await ready()
 if(await q('.output-toggle').getAttribute('aria-expanded')==='false')await q('.output-toggle').click()
 const output=path.join(home,'custom')
 fs.mkdirSync(output)
 await q('#output-fields input[value=custom]').check()
 await q('#output-fields input[type=text]').fill(output)
 await button('确认路径').waitFor()
 assert.ok(await run.isDisabled())
 assert.match(await run.getAttribute('title'),/^Allow /)
 await settings()
 await choose('zh-CN')
 await wait(()=>document.querySelector('#output-target button')?.textContent==='确认路径')
 await choose('en')
 await closeSettings()
 await dialogs(1)
 await button('确认路径').click()
 await ready()
 assert.equal(await app.evaluate(()=>global.testWarnings.at(-1).detail),output)
 await q('#output-fields input[value=desktop]').check()
 await ready()
 console.log('✓ 同语言重载已有日志，输出授权在中英文及自定义提示下可用')

 for(const id of ['rotate','crop','resize','format','compress','compressPlus','dpi','sequence','matting','trim']){
  await tool(id)
  assert.equal(await p.evaluate(()=>document.activeElement.dataset.shortcut),id)
 }
 await q('.tool-launch').click()
 await q('.tool-search input').fill(en('裁剪透明边缘'))
 await q('.tool-search input').press('Enter')
 await q('.tool-library').waitFor({state:'hidden'})
 assert.equal(await p.evaluate(()=>document.activeElement.dataset.shortcut),'trim')
 await tool('img2doc')
 await q('#page-settings input[role=switch]').first().check()
 const ratio=q('#page-settings select').filter({has:q('option').filter({hasText:'Square'})})
 assert.deepEqual(await ratio.selectOption({label:'Square'}),['1:1'])
 await ready()
 await tool('metadata_edit')
 const row=q('.meta-row').first()
 assert.equal(await row.locator('input[placeholder]').getAttribute('placeholder'),'Enter Title')
 assert.equal(await row.locator('select').getAttribute('aria-label'),'Title source')
 await row.locator('input[role=switch]').check()
 await row.locator('select').selectOption('excel')
 const sheet=path.join(home,'assets.xlsx')
 execFileSync(python,['-c','from openpyxl import Workbook;import sys;b=Workbook();b.active.append(["Name","Title"]);b.active.append(["保存.png","Example"]);b.save(sys.argv[1])',sheet],{windowsHide:true})
 await row.locator('input[placeholder]').fill(sheet)
 await button('确认引用').waitFor()
 assert.ok(await run.isDisabled())
 await dialogs(1)
 await button('确认引用').click()
 await ready()
 assert.equal(await app.evaluate(()=>global.testWarnings.at(-1).detail),sheet)
 console.log('✓ 十个快捷入口、英文整名回车、比例枚举、元数据译文及 Excel 引用授权')

 await settings()
 await q('.settings-pages button').nth(3).click()
 const skip=p.getByRole('checkbox',{name:en('跳过显卡架构校验')})
 await dialogs(0)
 await skip.click()
 await wait(reason=>Array.from(document.querySelectorAll('.logs .log-line')).some(line=>
   line.querySelector('.info')&&line.textContent.includes(reason)),en('已取消设置'))
 assert.equal(await skip.isChecked(),false)
 assert.equal(await q('.runtime-problem').count(),0)
 await closeSettings()

 const src=path.join(home,'workflow-input')
 fs.mkdirSync(src)
 fs.copyFileSync(sample,path.join(src,'sample.png'))
 const flow=JSON.parse(fs.readFileSync(path.resolve('../docs/examples/抠图留档与并行压缩.pixelflow.json'),'utf8'))
 flow.nodes.find(n=>n.kind==='path').params.path=src
 flow.nodes.find(n=>n.kind==='transparent_image').params.enable_matting=false
 const file=path.join(home,'review.pixelflow.json')
 fs.writeFileSync(file,JSON.stringify(flow))
 await q('.feature-nav .workflow-link').click()
 await q('.flow-bar input[type=file]').setInputFiles(file)
 await button('授权路径').waitFor()
 assert.equal(await run.getAttribute('title'),'Access needed · '+src)
 assert.ok(await run.isDisabled())
 await dialogs(1)
 await button('授权路径').click()
 await ready()
 assert.equal(await app.evaluate(()=>global.testWarnings.at(-1).detail),src)
 fs.writeFileSync(englishPath,original)
 console.log('✓ 主动取消设置回滚且无错误告警，英文工作流授权通过预检')
}

async function custom({app,p,wait,settings,closeSettings,language,choose,reload}){
 assert.equal(await p.locator('html').getAttribute('lang'),'zh-CN','英文系统重启后仍采用手动选择的中文')
 const localeDir=path.join(await app.evaluate(({app})=>app.getPath('userData')),'workspace','locales')
 const french=path.join(localeDir,'fr.json')
 const html='<img src=x onerror="window.__localeExecuted=true">'
 fs.writeFileSync(french,JSON.stringify({schemaVersion:1,locale:'fr',name:'Français',messages:{
  界面语言:'Langue de l’interface',外观与布局:html
 }}),'utf8')
 await p.evaluate(()=>{window.__localeExecuted=false})
 await settings()
 await reload()
 await language().locator('option[value="fr"]').waitFor({state:'attached'})
 assert.equal(await language().locator('option[value="fr"]').textContent(),'Français')
 await choose('fr')
 assert.equal(await p.locator('.language-settings h2').textContent(),'Langue de l’interface')
 assert.ok((await p.locator('.workspace-settings').innerText()).includes('深色外观'),'法语缺项回退中文')
 assert.ok((await p.locator('.workspace-settings').innerText()).includes(html),'HTML 译文按原文展示')
 assert.equal(await p.locator('.workspace-settings h2 img').count(),0)
 assert.equal(await p.evaluate(()=>window.__localeExecuted),false)
 await capture(app,p,'custom-language.png')

 fs.writeFileSync(path.join(localeDir,'de.json'),'{ invalid JSON','utf8')
 await reload()
 await p.locator('.language-settings [role="alert"]').waitFor()
 assert.ok((await p.locator('.language-settings [role="alert"]').innerText()).includes('de.json:'))
 assert.equal(await language().inputValue(),'fr')
 await choose('en')
 assert.equal(await p.locator('.settings-trigger').getAttribute('title'),en('工作区设置'))
 await choose('fr')
 fs.rmSync(french)
 await reload()
 await wait(()=>document.documentElement.lang==='zh-CN')
 assert.equal(await language().inputValue(),'zh-CN')
 assert.equal(await language().locator('option[value="fr"]').count(),0)
 assert.equal(await language().locator('option[value="en"]').count(),1)
 assert.ok((await p.locator('.language-settings [role="alert"]').innerText()).includes('de.json:'))
 await closeSettings()
 console.log('✓ 重启保留手动选择、第三语言发现/缺项回退/HTML 纯文本、坏文件隔离、移除当前语言回退中文')
}

async function run(){
 await launch('en-US',first)
 await launch('en-US',custom)
 const unmatched=path.join(home,'unmatched-system')
 fs.mkdirSync(unmatched)
 fs.writeFileSync(path.join(unmatched,'.isolated'),'')
 await launch('de-DE',async({p})=>{
  assert.equal(await p.locator('html').getAttribute('lang'),'zh-CN')
  assert.equal(await p.locator('.settings-trigger').getAttribute('title'),'工作区设置')
  console.log('✓ 无语言包匹配的电脑首次启动默认中文')
 },unmatched)
 const actual=fs.realpathSync(home)
 assert.equal(path.dirname(actual),fs.realpathSync(results))
 assert.ok(fs.existsSync(path.join(actual,'.isolated')))
 fs.rmSync(actual,{recursive:true,force:true,maxRetries:3})
 console.log('国际化截图保留于',screenshots)
}
run().catch(error=>{console.error(error);process.exitCode=1})
