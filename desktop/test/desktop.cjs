const {_electron}=require('playwright-core')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const os=require('node:os')
const {execFileSync}=require('node:child_process')

const results=path.resolve('test-results')
fs.mkdirSync(results,{recursive:true})
const tmp=fs.mkdtempSync(path.join(results,'pf-electron-'))
console.log('隔离测试目录',tmp)
fs.writeFileSync(path.join(tmp,'.isolated'),'')
const python=process.env.PF_PYTHON
const fixture=path.join(tmp,'输入')
const output=path.join(tmp,'desktop','PixelFlow_output')
function py(script,...args){
 return execFileSync(python,['-X','utf8','-c',script,...args],{encoding:'utf8',windowsHide:true})
}
py("from PIL import Image; import sys,pathlib; d=pathlib.Path(sys.argv[1]); [(p.mkdir(parents=True),Image.new('RGBA',(87,50),(50+i,90,10,190)).save(p/'同名.png')) for i,p in enumerate([d/'甲',d/'乙'])]",fixture)

async function smoke(restart){
 const app=await _electron.launch({executablePath:require('electron'),args:[path.resolve('test/fixture.cjs')],
   env:{...process.env,PF_TEST_HOME:tmp},timeout:25000})
 let p
 try{
   p=await app.firstWindow({timeout:18000})
   await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].webContents.setBackgroundThrottling(false))
   console.log('窗口已启动',restart?'重启':'首次')
   const errors=[]
   p.on('pageerror',e=>{errors.push(e.message);console.log('UI',e.message)})
   p.on('console',m=>{if(m.type()==='error'){errors.push(m.text());console.log('Console',m.text())}})
   p.setDefaultTimeout(8500)
   const q=s=>p.locator(s),button=name=>p.getByRole('button',{name,exact:true})
   const click=async name=>button(name).click()
   const dialogs=(...args)=>app.evaluate((_,args)=>global.testDialogs.push(...args),args)
   const label=name=>p.getByLabel(name,{exact:true})
   const rendered=()=>p.waitForFunction(()=>Array.from(document.querySelectorAll('.paper img.asset')).some(e=>e.naturalWidth))
   const clear=button('清空工作区')
   const fitsToolbar=()=>q('.list-foot').evaluate(bar=>{
     const icon=bar.querySelector('.clear-workspace')
     const menu=bar.querySelector('[aria-haspopup=menu]')
     const bounds=menu.getBoundingClientRect()
     return icon.nextElementSibling===menu&&icon.querySelector('svg').getBoundingClientRect().width>0&&
       icon.getBoundingClientRect().right<=bounds.left&&bounds.right<=bar.getBoundingClientRect().right+1&&
       bar.scrollWidth<=bar.clientWidth+1
   })
   await q('.tool-strip [aria-current="page"]').waitFor()
   await p.waitForFunction(()=>{
     const title=document.querySelector('.actions .run')?.title
     return title&&!title.includes('正在载入本机服务')
   })
   const first=q('.tool-strip .feature-link').first()
   assert.equal(await first.getAttribute('aria-current'),'page')
   assert.equal(await first.getAttribute('aria-label'),'基础处理')
   assert.equal(await button('原始素材').getAttribute('aria-pressed'),'true')
   assert.ok(await button('单张试调').isDisabled())
   await q('#parameters .op-basic').waitFor()
   assert.deepEqual(await p.evaluate(()=>[typeof process,typeof window.pixelHost?.filePath,typeof window.pixelHost.engine['import.add']]),['undefined','function','undefined'])
   assert.equal(await q('.file-row').count(),0)
   assert.equal(await clear.isDisabled(),true)
   assert.equal(await clear.innerText(),'')
   // 画布尺寸和历史结果都属于透明图处理，首次和重启均显式回到该工具。
   await q('.tool-strip').getByRole('button',{name:'透明图处理',exact:true}).click()
   await label('宽').waitFor()
   if(restart){
     assert.equal(await button('原始素材').getAttribute('aria-pressed'),'true')
     await click('效果预览')
     await rendered()
     assert.equal(await q('.file-row').count(),1)
     assert.match(await q('.result-info').innerText(),/已提交文件/)
     console.log('✓ 重启后读回结果，源集合独立')
   }else{
     for(const [w,h] of [[940,455],[800,600]]){
       await app.evaluate(({BrowserWindow},size)=>BrowserWindow.getAllWindows()[0].setContentSize(...size),[w,h])
       await p.waitForFunction(([w,h])=>{
         const scale=Math.min(1,w/1000,h/640)
         return Math.abs(innerWidth*scale-w)<2&&Math.abs(innerHeight*scale-h)<2
       },[w,h])
       const fits=await p.evaluate(()=>{
         const html=document.documentElement
         const rect=document.querySelector('.actions .run').getBoundingClientRect()
         return html.scrollWidth<=innerWidth&&html.scrollHeight<=innerHeight&&
           rect.right<=innerWidth&&rect.bottom<=innerHeight&&rect.width>0
       })
       assert.ok(fits,'小屏幕必须可见开始处理按钮和底栏')
       assert.ok(await fitsToolbar(),'小屏幕应显示清空图标，紧邻批量操作左侧')
     }
     console.log('✓ 小屏窗口完整显示底部操作区，恢复大窗口时还原正常比例')
     for(const [w,h] of [[1440,900],[1024,695],[1280,760]]){
       await app.evaluate(({BrowserWindow},size)=>BrowserWindow.getAllWindows()[0].setContentSize(...size),[w,h])
       await p.waitForFunction(n=>innerWidth===n,w)
       assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth),0)
       assert.ok(await fitsToolbar(),'素材工具栏在不同窗口宽度下均应完整可见')
     }
     await dialogs([fixture])
     await click('文件夹')
     await q('.file-row').nth(1).waitFor()
     console.log('已导入两张同名图片')
     await rendered()
     assert.equal(await q('.file-row').count(),2)
     assert.ok(await button('效果预览').isDisabled())
     const originals=['甲','乙'].map(dir=>path.join(fixture,dir,'同名.png'))
     const sourceBytes=originals.map(file=>fs.readFileSync(file))
     assert.equal(await clear.isEnabled(),true)
     await label('搜索文件名或目录').fill('甲')
     await p.waitForFunction(()=>document.querySelectorAll('.file-row').length===1)
     await dialogs(0)
     await clear.click()
     await q('.clear-workspace:enabled').waitFor()
     const prompt=await app.evaluate(()=>global.testWarnings.at(-1))
     assert.equal(prompt.message,'清空工作区')
     assert.equal(prompt.detail,'从工作区移出 2 张素材？不会删除本地文件。')
     assert.deepEqual(prompt.buttons,['取消','清空工作区'])
     assert.equal(await label('搜索文件名或目录').inputValue(),'甲')
     await label('搜索文件名或目录').fill('')
     await q('.file-row').nth(1).waitFor()
     console.log('✓ 筛选期间清空仍明确提示素材总数，取消保留列表和搜索')
     await click('输出清单')
     await q('tbody tr').nth(1).waitFor()
     assert.match(await q('tbody').innerText(),/甲[\\/]同名.png/)
     assert.match(await q('tbody').innerText(),/乙[\\/]同名.png/)
     await click('返回工作区')
     await q('.file-row .mark input').first().check()
     await p.getByText(/仅选中 1/).click()
     await q('.actions .run:enabled').waitFor()
     for(const name of ['收起操作栏','保存预设','完整日志','开始处理 · 1']){
       const control=button(name)
       assert.equal(await control.innerText(),'')
       assert.equal(await control.getAttribute('title'),name)
       assert.equal(await control.locator('svg').count(),1)
       assert.ok((await control.boundingBox()).width<=56)
     }
     await button('收起操作栏').press('Enter')
     assert.equal(await button('展开操作栏').getAttribute('aria-expanded'),'false')
     assert.equal(await q('.inspector').isVisible(),false)
     await click('展开操作栏')
     await q('.inspector').waitFor()
     for(const [name,value] of [['宽','300'],['高','150']]){
       const field=label(name);await field.fill(value);await field.press('Enter')
     }
     assert.equal(await button('原始素材').getAttribute('aria-pressed'),'true')
     assert.equal(await q('.paper').first().getAttribute('data-width'),'87')
     await label('素材筛选').selectOption('waiting')
     // 当前目录和仅选中范围不同，成片必须可见，返回原图仍保留浏览位置。
     await click('按文件夹浏览')
     await q('.folder-pane .branch input:not(:checked):not(:indeterminate) + .dir').click()
     assert.equal(await q('.file-row').count(),1)
     assert.equal(await q('.file-row .mark input').isChecked(),false)
     await p.getByRole('button',{name:/开始处理 · 1/}).click()
     await p.waitForFunction(()=>document.querySelector('.actions .ok')?.textContent.includes('成功 1'))
     const files=fs.readdirSync(output,{recursive:true}).filter(f=>f.endsWith('.png'))
     assert.equal(files.length,1)
     const file=path.join(output,files[0])
     assert.equal(py("from PIL import Image;import sys;print(Image.open(sys.argv[1]).size)",file).trim(),'(300, 150)')
     assert.equal(await button('效果预览').getAttribute('aria-pressed'),'true')
     assert.equal(await label('素材筛选').inputValue(),'all')
     await rendered()
     assert.equal(await q('.paper').first().getAttribute('data-width'),'300')
     await click('返回调参')
     assert.equal(await q('.file-row').count(),1)
     assert.equal(await q('.file-row .mark input').isChecked(),false)
     await click('效果预览')
     console.log('已提交并回读 PNG')
     await q('.file-row').first().dblclick()
     assert.equal(await q('.view-bottom input[type=checkbox]').isChecked(),true)
     await click('与原图对比')
     await p.waitForFunction(()=>document.querySelectorAll('.half img.asset').length===2)
     assert.deepEqual(await q('.paper').evaluateAll(els=>els.map(e=>e.dataset.width)),['87','300'])
     const outputBytes=fs.readFileSync(file)
     await p.keyboard.press('Escape')
     await q('.file-row').first().waitFor()
     assert.ok(await fitsToolbar())
     assert.match(await clear.getAttribute('title'),/原始素材 2/)
     await dialogs(1)
     await clear.click()
     await p.waitForFunction(()=>document.querySelector('.stage-tabs button small')?.textContent==='0')
     assert.equal(await clear.isDisabled(),true)
     assert.equal(await button('效果预览').getAttribute('aria-pressed'),'true')
     await rendered()
     assert.deepEqual(originals.map(source=>fs.readFileSync(source)),sourceBytes)
     assert.deepEqual(fs.readFileSync(file),outputBytes)
     assert.equal(await q('.file-row').count(),1)
     console.log('✓ 从批量操作左侧清空工作区，保留当前成片和磁盘原件')
     await dialogs([fixture])
     await click('文件夹')
     await q('.file-row').nth(1).waitFor()
     assert.equal(await button('原始素材').getAttribute('aria-pressed'),'true')
     await dialogs(1)
     await click('批量操作')
     await p.getByRole('menuitem',{name:'清空工作区'}).click()
     await p.waitForFunction(()=>document.querySelectorAll('.file-row').length===0)
     await click('效果预览')
     await rendered()
     assert.equal(await q('.file-row').count(),1)
     console.log('✓ 沙箱与尺寸、多目录同名、仅选中、真实 PNG、对比、清空素材保留成片')
   }
   assert.deepEqual(errors,[])
 }catch(error){
   console.error('测试目录',tmp)
   if(p){console.error((await p.locator('body').innerText()).slice(0,1400));await p.screenshot({path:path.join(tmp,'failure.png')})}
   throw error
 }finally{await app.close()}
}
smoke(false).then(()=>smoke(true)).then(()=>fs.rmSync(tmp,{recursive:true,force:true})).catch(error=>{console.error(error);process.exitCode=1})
