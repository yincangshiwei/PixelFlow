// 用 tools/acceptance/windows_input.py --tray 在独立 Windows 桌面验证真实窗口可见性。
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const {_electron}=require('playwright-core')
const {suite,openTool}=require('./support.cjs')
const {NAME}=require('../dist/product.json')
assert.match(process.env.PF_TRAY_DESKTOP||'',/^PFTray_[a-f0-9]{32}$/)
const {home,py,done}=suite('tray-exit')
const file=path.join(home,'sample.png')
py("from PIL import Image;import sys;Image.new('RGB',(360,200),'orange').save(sys.argv[1])",file)
const bytes=fs.readFileSync(file)

async function scenario(adjust){
 const sample=adjust?path.join(home,'edited.png'):file
 if(adjust)fs.copyFileSync(file,sample)
 const app=await _electron.launch({executablePath:require('electron'),args:[path.resolve('test/fixture.cjs')],
   env:{...process.env,PF_TEST_HOME:home,PF_TEST_PANELS:'1'},timeout:30000})
 let ended=false
 try{
  const p=await app.firstWindow()
  p.setDefaultTimeout(10000)
  const errors=[]
  p.on('pageerror',error=>errors.push(error.message))
  const click=name=>p.getByRole('button',{name,exact:true}).click()
  await p.locator('.mode-switch:enabled').waitFor()
  await app.evaluate(({BrowserWindow,Tray},file)=>{
    if(!global.trayDesktop)throw Error('Test desktop required')
    global.balloons=[]
    Tray.prototype.displayBalloon=function(data){global.balloons.push(data)}
    global.main=BrowserWindow.getAllWindows()[0]
    const set=Tray.prototype.setContextMenu
    Tray.prototype.setContextMenu=function(menu){
      global.icon=this
      global.trayMenu=menu
      return set.call(this,menu)
    }
    global.testDialogs.push([file])
  },sample)
  assert.equal(await app.evaluate(()=>global.testAppId),NAME)
  await p.evaluate(locale=>window.pixelHost.selectLanguage(locale),adjust?'zh-CN':'en')
  const command=action=>app.evaluate(({app},name)=>{
    if(name==='hide')global.main.close()
    else if(['click','double-click','balloon-click'].includes(name))global.icon.emit(name)
    else if(name==='second')app.emit('second-instance')
    else if(name==='hide-dialog')global.main.getChildWindows()[0].hide()
    else global.trayMenu.items.find(item=>item.label.startsWith(name)).click()
  },action)
  const read=()=>app.evaluate(()=>[global.main,...global.main.getChildWindows()].map(win=>
    ({visible:win.isVisible(),enabled:win.isEnabled(),minimized:win.isMinimized(),focused:win.isFocused()})))
  const waitVisible=async index=>{
    const deadline=Date.now()+4000
    let states
    do{
      states=await read()
      if(states[index]?.visible&&states[index]?.enabled&&!states[index]?.minimized&&states[index]?.focused)return
      await new Promise(done=>setTimeout(done,60))
    }while(Date.now()<deadline)
    assert.fail('窗口未恢复 '+index+' '+JSON.stringify(states))
  }
  await waitVisible(0)
  await click('添加文件')
  await click('单图模式')
  await p.locator('.file-row .tile').first().dblclick()
  await p.locator('.single-tools').waitFor()
  if(adjust)await p.locator('[data-shortcut=dpi] input[type=checkbox]').check()
  else{
    await openTool(p,'透明图处理')
    await openTool(p,'高清放大')
  }
  assert.equal(await p.locator('.history select').inputValue(),adjust?'-1':'0')
  for(const action of ['click','double-click','balloon-click','打开 ','second']){
    await command('hide')
    assert.equal((await read())[0].visible,false)
    if(action==='click'){
      assert.deepEqual(await app.evaluate(()=>global.balloons),[{
        title:adjust?'已在后台运行':'Running in the background',
        content:adjust?'点击托盘图标恢复窗口，右键可退出。':'Click the tray icon to return or right-click to quit.',
        noSound:true
      }])
      await p.evaluate(()=>window.pixelHost.selectLanguage('zh-CN'))
    }
    await command(action)
    await waitVisible(0)
  }
  assert.equal(await app.evaluate(()=>global.balloons.length),1)
  console.log('✓ 后台提示来源',NAME,adjust?'中文':'英文','仅首次隐藏时提示')
  console.log('✓ 单击、双击、通知、菜单和再次启动均能找回主窗并聚焦')
  await command('hide')
  const quit=app.waitForEvent('close',{timeout:32000}).then(()=>true,()=>false)
  if(adjust){
    const waiting=app.waitForEvent('window',{timeout:8000})
    await command('退出 ')
    const confirm=await waiting
    assert.match(await confirm.getByRole('alertdialog').innerText(),/1 张图片未保存/)
    await waitVisible(1)
    assert.equal((await read())[0].enabled,false)
    for(const action of ['click','double-click','打开 ','second','退出 ','hide']){
      await command('hide-dialog')
      await command(action)
      await waitVisible(1)
      assert.equal((await read()).length,2)
      assert.equal((await read())[0].enabled,false)
    }
    const cancelled=confirm.waitForEvent('close')
    await confirm.getByRole('button',{name:'取消',exact:true}).click()
    await cancelled
    await waitVisible(0)
    assert.equal(await p.locator('.history select').inputValue(),'-1')
    // 模拟确认框未能加载。拦截原生备用确认并取消，随后还可以重试退出。
    await app.evaluate(({BrowserWindow})=>{
      const load=BrowserWindow.prototype.loadFile
      BrowserWindow.prototype.loadFile=function(...args){
        BrowserWindow.prototype.loadFile=load
        return Promise.reject(Error('模拟加载失败'))
      }
    })
    await command('hide')
    await command('退出 ')
    await waitVisible(0)
    const fallback=await app.evaluate(()=>global.testWarnings.at(-1))
    assert.match(fallback.message,/1 张图片未保存/)
    assert.equal(fallback.defaultId,0)
    assert.equal(fallback.cancelId,0)
    assert.equal(await p.locator('.history select').inputValue(),'-1')
    console.log('✓ 确认窗加载失败时原生备用确认默认取消，继续保留修改')
    await command('hide')
    const again=app.waitForEvent('window',{timeout:8000})
    await command('退出 ')
    const dialog=await again
    await dialog.getByRole('button',{name:'仍然退出',exact:true}).click()
  }else{
    const surprise=app.waitForEvent('window',{timeout:10000}).then(()=>true,()=>false)
    await command('退出 ')
    assert.equal(await Promise.race([surprise,quit.then(()=>false)]),false,'只切换工具时不应弹出退出确认')
  }
  ended=await quit
  assert.ok(ended,'托盘退出超时')
  assert.deepEqual(errors,[])
  assert.deepEqual(fs.readFileSync(sample),bytes)
  console.log('✓ '+(adjust?'未保存时可找回退出确认、取消后继续操作并重新退出':'未调整时直接退出'))
 }finally{
   if(!ended)await app.evaluate(({app})=>app.exit(1)).catch(()=>{})
 }
}
async function run(){
 const failures=[]
 for(const dirty of [false,true]){
  try{await scenario(dirty)}catch(error){failures.push(error);console.error(error)}
 }
 if(failures.length)process.exitCode=1
 else done()
}
run().catch(error=>{console.error(error);process.exitCode=1})
