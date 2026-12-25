const assert = require('node:assert/strict')
const { _electron }=require('playwright-core')
const fs=require('node:fs'),path=require('node:path')
const {suite,openTool}=require('./support.cjs')
const {home,py,done}=suite('package')
const executablePath=fs.realpathSync(path.resolve(process.argv[2]))
const resources=path.resolve(path.dirname(executablePath),process.platform==='darwin'?'../Resources':'resources')
const product=JSON.parse(fs.readFileSync(path.join(resources,'app/dist/product.json'),'utf8'))
// 独立比较包内公开信息和指定发行版的项目配置，不能只检查界面与包内数据一致。
async function verifyProduct(){
 const edition=process.argv[3]
 if(!edition)return
 process.env.PF_EDITION=edition
 const expected=(await import('../vite.config.mjs')).product
 assert.deepEqual(product,expected)
 assert.deepEqual(fs.readFileSync(path.join(resources,'app/dist/renderer/app.ico')),
                  fs.readFileSync(path.resolve(__dirname,'../../resources/app.ico')))
 assert.deepEqual(fs.readFileSync(path.join(resources,'CHANGELOG.md')),
                  fs.readFileSync(path.resolve(__dirname,'../../resources/CHANGELOG.md')))
 assert.deepEqual(fs.readFileSync(path.join(resources,'app/LICENSE')),
                  fs.readFileSync(path.resolve(__dirname,'../../LICENSE')))
 assert.equal(JSON.parse(fs.readFileSync(path.join(resources,'app/package.json'),'utf8')).license,'SEE LICENSE IN LICENSE')
 console.log('✓ 发行版配置、许可协议和随包日志一致',edition)
}
const profile=path.join(home,'隔离用户')
const fixture=path.join(home,'原图')
const dest=path.join(home,'工作台')
const model=process.argv.some(arg=>['--ben3','--ben2'].includes(arg))?require('./packaged-ben2.cjs'):
  process.argv.includes('--dlss')?require('./packaged-dlss.cjs'):null
for(const dir of [profile,fixture,dest])fs.mkdirSync(dir)
const output=path.join(dest,'PixelFlow_output','例.png')
const env={...process.env}
for(const key of ['PF_PYTHON','PYTHONPATH','PYTHONHOME','VIRTUAL_ENV','PF_TEST_HOME','ELECTRON_RUN_AS_NODE'])delete env[key]
if(model)model.prepare(py,profile,fixture,env)
else py("from PIL import Image;import sys;Image.new('RGBA',(207,149),(173,34,105,85)).save(sys.argv[1])",path.join(fixture,'例.png'))
async function verify(reopen){
 const t=Date.now()
 const args=['--user-data-dir='+profile,'--no-startup-window','--disable-background-timer-throttling',
             '--disable-renderer-backgrounding','--disable-backgrounding-occluded-windows','--disable-gpu']
 const app=await _electron.launch({executablePath,args,env,timeout:60000,cwd:home})
 const connected=Date.now()
 let page
 try{
   page=await app.firstWindow({timeout:55000})
   const windowFound=Date.now()
   const errors=[]
   page.on('pageerror',e=>errors.push(e.message))
   page.setDefaultTimeout(20000)
   const click=name=>page.getByRole('button',{name,exact:true}).click()
   const wait=fn=>page.waitForFunction(fn,null,{timeout:model?120000:25000})
   const state=await app.evaluate(({app,BrowserWindow,dialog},args)=>{
     const [win]=BrowserWindow.getAllWindows()
     win.webContents.setBackgroundThrottling(false)
     const paths=[...args]
     dialog.showOpenDialog=async()=>({filePaths:[paths.shift()],canceled:false})
     dialog.showMessageBox=async()=>({response:0})
     return [app.isPackaged,app.getPath('userData'),win.isVisible(),win.webContents.getLastWebPreferences().sandbox,app.getVersion()]
   },[dest,fixture])
   assert.deepEqual(state,[true,profile,false,true,product.VERSION])
   await wait(()=>!!document.querySelector('.mode-switch:enabled'))
   const ready=Date.now()
   const renderer=await page.evaluate(()=>({
     navigationStart:Math.round(performance.timeOrigin),now:Math.round(performance.now()),
     domReady:Math.round(performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd)
   }))
   console.log('成包窗口就绪',reopen?'重开':'首开',ready-t,'ms',product.VERSION,
     {launchAndConnect:connected-t,firstWindow:windowFound-t,navigation:renderer.navigationStart-t,
       domAfterNavigation:renderer.domReady,readyAfterNavigation:renderer.now})
   assert.equal(await page.evaluate(()=>typeof window.require),'undefined')
   const diagnostics=await page.evaluate(()=>window.pixelHost.diagnostics('status'))
   assert.equal(diagnostics.directory,path.join(profile,'workspace','logs'))
   assert.equal(diagnostics.verbose,false)
   const startup=fs.readFileSync(path.join(diagnostics.directory,'desktop.log'),'utf8')
   assert.ok(startup.includes('start '+product.NAME+' '+product.VERSION+' '))
   assert.ok(startup.includes('packaged=true'))
   if(!reopen&&!model){
     const bundle=path.join(home,'成包诊断.zip')
     await app.evaluate(({dialog},filePath)=>{dialog.showSaveDialog=async()=>({canceled:false,filePath})},bundle)
     const exported=await page.evaluate(()=>window.pixelHost.diagnostics('export'))
     assert.equal(exported.exported,bundle)
     py("import json,sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); assert z.testzip() is None; m=json.loads(z.read('summary.json'))['metadata']; assert m['version']==sys.argv[2] and m['packaged']=='true' and b'packaged=true' in z.read('desktop.log')",bundle,product.VERSION)
     console.log('✓ 成包日志目录及诊断包回读')
   }
   assert.equal(await page.locator('.app-status a').getAttribute('href'),product.COPYRIGHT_URL)
   assert.equal(await page.locator('.app-status a').innerText(),'@'+product.COPYRIGHT)
   if(!model){
     const tools=page.getByRole('dialog',{name:'工具箱'})
     const group=page.getByRole('navigation',{name:'图像处理'}).getByRole('button',{name:'常用交付',exact:true})
     if(!reopen){
       await click('工具箱')
       await click('我的常用')
       await click('新建分组')
       await page.getByLabel('分组名称',{exact:true}).fill('常用交付')
       await click('确认创建')
       const header=tools.locator('[data-pin-group="常用交付"]')
       await tools.locator('[data-pin="basic_process"]').dragTo(header)
       await header.dragTo(tools.locator('[data-pin="transparent_image"]'))
       await click('关闭工具箱')
     }
     await group.click()
     await page.getByRole('menuitem',{name:'基础处理',exact:true}).waitFor()
     await page.keyboard.press('Escape')
     await page.getByRole('menuitem',{name:'基础处理',exact:true}).waitFor({state:'hidden'})
     console.log('✓ 成包常用分组'+(reopen?'重开保留':'拖入与顶栏下拉'))
     if(!reopen){
       await page.keyboard.press('Control+k')
       const library=page.locator('dialog.tool-library')
       await library.getByRole('searchbox').fill('A01')
       await library.locator('[data-tool="rename"]').click()
       await page.getByRole('button',{name:'预览新文件名',exact:true}).waitFor()
       assert.ok(await page.getByRole('button',{name:'另存副本',exact:true}).isDisabled())
       assert.equal(await page.locator('.actions .run').count(),0)
     }
     await openTool(page,'透明图处理')
     assert.equal(await page.getByLabel('宽',{exact:true}).inputValue(),'3000')
     assert.equal(await page.getByLabel('高',{exact:true}).inputValue(),'3000')
   }
   if(model)await model.configure(app,page,reopen)
   if(reopen){
     await click('效果预览')
     await wait(()=>document.querySelector('.paper img.asset')?.naturalWidth)
     assert.match(await page.locator('.result-info').innerText(),/已提交文件/)
   }else{
     await click('关于')
     await page.getByRole('menuitem',{name:/版本信息/}).click()
     assert.ok((await page.locator('.product-info').innerText()).includes(product.VERSION))
     const proof=path.join(resources,'../release.origin')
     const id=fs.existsSync(proof)?JSON.parse(fs.readFileSync(proof,'utf8').split('\n')[1]).releaseId:'本地构建（无作者签名）'
     assert.ok((await page.locator('.product-info').innerText()).includes(id))
     await page.getByText('软件许可协议',{exact:true}).click()
     const license=page.locator('.product-info details p')
     await license.waitFor()
     assert.equal(await license.textContent(),fs.readFileSync(path.join(resources,'app/LICENSE'),'utf8').replaceAll('\r\n','\n').trim())
     await click('系统更新')
     await page.getByText(/自动更新功能开发中/).waitFor()
     await click('查看版本日志')
     await page.getByLabel('搜索版本日志').fill('串联与并行处理')
     await page.getByText(/串联与并行处理/).first().waitFor()
     await page.getByRole('dialog',{name:'版本日志'}).getByRole('button',{name:'关闭'}).click()
     await page.locator('#output-fields input[value=custom]').check()
     await page.locator('#output-fields').getByRole('button',{name:'浏览'}).click()
     assert.equal(await page.getByLabel('输出目录',{exact:true}).inputValue(),dest)
     await click('文件夹')
     await page.locator('.file-row').waitFor()
     await wait(()=>document.querySelector('.paper img.asset')?.naturalWidth)
     await page.getByRole('button',{name:/开始处理 · 1/}).click()
     await wait(()=>document.querySelector('.actions .ok')?.textContent.includes('成功 1'))
     assert.ok(fs.existsSync(output))
     if(model)model.verify(py,profile,output)
     else assert.equal(py("from PIL import Image;import sys; im=Image.open(sys.argv[1]);im.load(); print(im.size)",output).trim(),'(3000, 3000)')
     await click('效果预览')
     await wait(()=>document.querySelector('.paper img.asset')?.naturalWidth)
   }
   if(!model){
     await click('工作流')
     await page.locator('.flow-blank').waitFor()
     assert.equal(await page.locator('.flow-node').count(),0)
     await click(reopen?'模板库':'选择模板')
     const templates=page.getByRole('dialog',{name:'工作流模板'})
     const select=name=>templates.getByRole('button',{name,exact:true}).click()
     if(reopen){
       await select('我的模板')
       await select('交付')
       await select('加载模板成包验证')
     }else{
       await select('官方模板')
       await select('加载模板JPG 批量压缩')
     }
     await templates.waitFor({state:'hidden'})
     assert.deepEqual(await page.locator('.flow-node').evaluateAll(rows=>rows.map(n=>n.dataset.kind)),['source','basic_process'])
     // 安装包使用系统桌面。只查预览和目录策略，不执行写盘。
     await page.locator('.flow-node[data-kind="basic_process"]').click()
     const desktop=await app.evaluate(({app})=>app.getPath('desktop'))
     const dir=await page.locator('#flow-output-fields .desktop-path').getAttribute('title')
     assert.ok(path.resolve(dir).startsWith(desktop+path.sep),dir)
     if(!reopen){
       await wait(()=>!!document.querySelector('.actions .run:enabled'))
       await click('保存模板')
       await page.getByLabel('模板名称',{exact:true}).fill('成包验证')
       await page.getByLabel('模板分组',{exact:true}).fill('交付')
       await click('确认保存')
       await page.getByLabel('模板名称',{exact:true}).waitFor({state:'hidden'})
     }
     console.log('✓ 成包空白画布、桌面路径与'+(reopen?'手动加载自定义分组模板':'加载官方模板后另存'))
   }
   assert.deepEqual(errors,[])
 }catch(error){
   if(page){
     console.error((await page.locator('body').innerText()).slice(-520))
     await page.screenshot({path:path.join(home,'failure.png')}).catch(()=>{})
   }
   throw error
 }finally{await app.close()}
}
verifyProduct().then(()=>verify(false)).then(()=>verify(true)).then(()=>{done();console.log('✓ 成包启动、版本、权限、独立写出和重开回读')})
 .catch(e=>{console.error(e);process.exitCode=1})
