// 仅限独立自动化测试窗口。每个套件有独立的用户数据、工作台和桌面。
const {_electron}=require('playwright-core')
const fs=require('node:fs')
const path=require('node:path')
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')

// 窄窗口或用户取消固定后，从工具箱进入。分类按钮与部分工具同名。
async function openTool(p,name){
 const nav=p.getByRole('navigation',{name:'图像处理'})
 const pinned=nav.getByRole('button',{name,exact:true})
 if(await pinned.isVisible())return pinned.click()
 await nav.getByRole('button',{name:'工具箱',exact:true}).click()
 const library=p.getByRole('dialog',{name:'工具箱'})
 const target=library.locator('.tool-sections').getByRole('button',{name,exact:true})
 if(!await target.count())await library.getByRole('searchbox').fill(name)
 await target.click()
 await library.waitFor({state:'hidden'})
}

function suite(name){
 const parent=path.resolve('test-results')
 fs.mkdirSync(parent,{recursive:true})
 const home=fs.mkdtempSync(path.join(parent,'pf-'+name+'-'))
 fs.writeFileSync(path.join(home,'.isolated'),'')
 console.log('测试目录',home)
 function py(script,...args){
  return execFileSync(process.env.PF_PYTHON,['-X','utf8','-c',script,...args],{encoding:'utf8',windowsHide:true})
 }
 async function window(test){
  const app=await _electron.launch({executablePath:require('electron'),args:[path.resolve('test/fixture.cjs')],
     env:{...process.env,PF_TEST_HOME:home},timeout:30000})
  const child=app.process()
  let p
  try{
   p=await app.firstWindow({timeout:22000})
   const errors=[]
   p.on('pageerror',e=>{errors.push(e.message);console.log('UI',e.message)})
   p.on('console',m=>{if(m.type()==='error'){errors.push(m.text());console.log('Console',m.text())}})
   p.setDefaultTimeout(15000)
   const q=s=>p.locator(s),button=name=>p.getByRole('button',{name,exact:true})
   const click=name=>button(name).click()
   const dialogs=(...args)=>app.evaluate((_,args)=>global.testDialogs.push(...args),args)
   const label=name=>p.getByLabel(name,{exact:true})
   const size=(w,h)=>app.evaluate(({BrowserWindow},size)=>BrowserWindow.getAllWindows()[0].setContentSize(...size),[w,h])
   const wait=(fn,arg)=>p.waitForFunction(fn,arg,{polling:120,timeout:24000})
   // 首页随常用排序变化，也可能是只读预览。初始化完成后才允许切换工作模式。
   await q('.feature-nav').waitFor()
   await size(1536,925)
   await q('.mode-switch:enabled').waitFor({timeout:24000})
   await test({app,p,errors,q,button,click,dialogs,label,size,wait})
   assert.deepEqual(errors,[])
  }catch(e){
   if(p){
    console.log((await p.locator('body').innerText()).slice(-1700))
    await p.screenshot({path:path.join(home,'failure.png')}).catch(()=>{})
   }
   throw e
  }finally{
   // 断言中止时可能还留着脏草稿，夹具默认取消确认。只回收本套件启动的隔离实例。
   // Playwright 开始关闭后可能已经断开调试通道，须提前在测试主进程安排兜底。
   await app.evaluate(({app})=>{
    setTimeout(()=>app.exit(91),15000).unref()
   }).catch(()=>{})
   await app.close()
   if(child.exitCode===91)throw Error('测试实例未能正常退出')
  }
 }
 function done(){
  const actual=fs.realpathSync(home)
  assert.equal(path.dirname(actual),fs.realpathSync(parent))
  assert.ok(fs.existsSync(path.join(actual,'.isolated')))
  fs.rmSync(actual,{recursive:true,force:true,maxRetries:3})
 }
 return {home,py,window,done}
}
module.exports={suite,openTool}
