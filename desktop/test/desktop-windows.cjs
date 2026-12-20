// 在独立用户目录中使用实际的辅助窗口和系统托盘。所有测试窗口保持透明，不修改用户剪贴板。
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {suite}=require('./support.cjs')
// 需要真实托盘的 Windows 用例在独立桌面运行，避免与用户的 PixelFlow 相互干扰。
if(process.platform==='win32'&&!process.env.PF_TRAY_DESKTOP){
  require('node:child_process').execFileSync(process.env.PF_PYTHON,[
    '-B','-X','utf8',path.resolve('../tools/acceptance/windows_input.py'),'--panels'
  ],{stdio:'inherit',windowsHide:true})
  process.exit(0)
}
process.env.PF_TEST_PANELS='1'
const {home,py,window:launch,done}=suite('desktop-windows')
const files=['one.png','two.png'].map(name=>path.join(home,name))
const saved=path.join(home,'copied.png')
py("from PIL import Image;import sys;Image.new('RGB',(800,600),'red').save(sys.argv[1]);Image.new('RGBA',(500,750),(0,160,60,190)).save(sys.argv[2])",...files)

async function test({p,app,click,q,wait,dialogs,label,errors}){
  await app.evaluate(({BrowserWindow,Tray,clipboard})=>{
    const main=global.mainWin=BrowserWindow.getAllWindows()[0]
    BrowserWindow.prototype.focus=function(){}
    BrowserWindow.prototype.show=function(){
      this.setOpacity(0)
      this.setIgnoreMouseEvents(true)
      this.showInactive()
    }
    main.show()
    const menu=Tray.prototype.setContextMenu
    Tray.prototype.setContextMenu=function(value){
      global.trayIcon=this
      global.trayMenu=value
      return menu.call(this,value)
    }
    Tray.prototype.displayBalloon=function(data){global.balloon=data}
    clipboard.write=async(items)=>{global.copied=(await items[0].getType('image/png')).size}
  })
  await p.evaluate(()=>window.pixelHost.selectLanguage('zh-CN'))
  const state=()=>app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()
    .filter(win=>win!==global.mainWin).map(win=>({visible:win.isVisible(),pinned:win.isAlwaysOnTop()})))
  const menu=label=>app.evaluate((_,text)=>{
    const item=global.trayMenu.items.find(x=>x.label.startsWith(text))
    if(!item?.enabled)throw Error(text)
    item.click()
  },label)
  const open=async action=>{
    const loaded=app.waitForEvent('window',{timeout:24000})
    await action()
    const page=await loaded
    page.on('pageerror',error=>errors.push(error.message))
    page.setDefaultTimeout(10000)
    await page.waitForURL('**/auxiliary.html')
    assert.equal(await page.evaluate(()=>typeof window.pixelHost),'undefined')
    return page
  }
  try{
    await click('工作区设置')
    assert.equal(await label('关闭窗口时隐藏到系统托盘').isChecked(),true)
    await label('关闭窗口时隐藏到系统托盘').uncheck()
    await wait(()=>localStorage.getItem('pf.desktop.v1.closeToTray')==='false')
    assert.equal(await p.evaluate(()=>window.pixelHost.closeToTray()),false)
    await label('关闭窗口时隐藏到系统托盘').check()
    await wait(()=>localStorage.getItem('pf.desktop.v1.closeToTray')==='true')
    await q('.settings-pages').getByText('抠图模型配置').click()
    await label('查看模型').selectOption('rmbg2')
    const confirm=await open(()=>click('创建 / 修复环境'))
    const question=confirm.getByRole('alertdialog')
    assert.match(await question.innerText(),/rmbg2/i)
    assert.match(await question.innerText(),/目标目录/)
    assert.ok(await confirm.getByRole('button',{name:'创建环境',exact:true}).isVisible())
    await confirm.getByRole('button',{name:'取消',exact:true}).click()
    await p.getByRole('status').filter({hasText:'操作已取消'}).waitFor()
    await click('关闭')
    assert.equal(await app.evaluate(()=>global.testWarnings.length),0)
    console.log('✓ 真实维护确认，目标目录、明确动作、取消未启动')
    await app.evaluate(()=>global.mainWin.close())
    assert.equal(await app.evaluate(()=>global.mainWin.isVisible()),false)
    await app.evaluate(()=>{global.trayIcon.emit('click')})
    assert.equal(await app.evaluate(()=>global.mainWin.isVisible()),true)
    await app.evaluate(({app})=>{global.mainWin.close();app.emit('second-instance')})
    assert.equal(await app.evaluate(()=>global.mainWin.isVisible()),true)
    console.log('✓ 主窗隐藏、托盘恢复、二次启动唤回')
    await dialogs(files)
    await click('添加文件')
    await wait(()=>document.querySelectorAll('.file-row').length===2)
    await p.getByRole('button',{name:/^单图(模式)?$/}).click()
    const first=await open(()=>q('.file-row .tile').first().click())
    const picture=first.locator('.picture')
    await first.waitForFunction(()=>document.querySelector('.picture img')?.naturalWidth===800)
    const move=async(steps=1,direction=1)=>{
      await first.mouse.move(140,115)
      await first.mouse.down()
      await first.mouse.move(140+15*direction,115+12*direction,{steps})
      await first.mouse.up()
    }
    const img=first.locator('.picture img')
    const bounds=()=>img.evaluate(el=>{const r=el.getBoundingClientRect();return [r.x,r.y,r.width]})
    const geometry=()=>first.evaluate(()=>[screenX,screenY,innerWidth,innerHeight,devicePixelRatio])
    async function dragWindow(label,direction=1){
      const origin=await geometry(),width=(await bounds())[2]
      await move(18,direction)
      await first.waitForFunction(([x,y])=>screenX!==x||screenY!==y,origin)
      await first.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))))
      const final=await geometry(),current=(await bounds())[2]
      console.log(label,origin,final,width,current)
      assert.ok(Math.abs(current-width)<.01,'移动窗口时图片缩放发生变化')
      assert.deepEqual(final.slice(2),origin.slice(2),'移动窗口时尺寸发生变化')
    }
    await dragWindow('适应窗口')
    await dragWindow('松手后反向拖动',-1)
    await picture.dispatchEvent('wheel',{deltaY:160,clientX:150,clientY:105})
    await dragWindow('缩小后移动')
    await first.keyboard.press('0')
    const before=await bounds()
    await picture.dispatchEvent('wheel',{deltaY:-180,clientX:150,clientY:105})
    const after=await bounds()
    assert.ok(after[2]>before[2])
    assert.ok(Math.abs((150-before[0])/before[2]-(150-after[0])/after[2])<.001)
    await move()
    assert.notDeepEqual(await bounds(),after)
    assert.equal((await bounds())[2],after[2])
    await first.keyboard.down('Shift')
    try{await dragWindow('放大后移动窗口')}finally{await first.keyboard.up('Shift')}
    await first.keyboard.press('0')
    await first.keyboard.press('ArrowRight')
    await first.waitForFunction(()=>document.querySelector('.picture img')?.naturalHeight===750)
    await first.keyboard.press('ArrowLeft')
    await first.waitForFunction(()=>document.querySelector('.picture img')?.naturalHeight===600)
    await first.keyboard.press('Control+c')
    await first.getByText('已复制预览图').waitFor()
    assert.ok(await app.evaluate(()=>global.copied>100))
    await dialogs(saved)
    await first.keyboard.press('Control+s')
    await first.getByText('已另存原图').waitFor()
    assert.equal(await app.evaluate(()=>global.testSaveDialogs.at(-1).defaultPath),files[0])
    assert.deepEqual(fs.readFileSync(saved),fs.readFileSync(files[0]))
    console.log('✓ 单击独立看图、移动窗口、鼠标锚点缩放与平移、左右翻页、复制和原字节另存')
    await first.keyboard.press('p')
    await first.locator('[aria-pressed=true]').waitFor()
    await dragWindow('钉住后移动')
    const second=await open(()=>q('.file-row .tile').last().click())
    await second.waitForFunction(()=>document.querySelector('.picture img')?.naturalHeight===750)
    await second.keyboard.press('p')
    await second.locator('[aria-pressed=true]').waitFor()
    assert.deepEqual(await state(),Array(2).fill({visible:true,pinned:true}))
    await app.evaluate(()=>global.mainWin.close())
    assert.deepEqual(await state(),Array(2).fill({visible:true,pinned:true}))
    await menu('隐藏全部看图窗口')
    assert.deepEqual(await state(),Array(2).fill({visible:false,pinned:true}))
    await menu('显示全部看图窗口')
    assert.deepEqual(await state(),Array(2).fill({visible:true,pinned:true}))
    await picture.dblclick({position:{x:150,y:140}})
    await wait(()=>!document.querySelector('.file-row'))
    assert.equal(await app.evaluate(()=>global.mainWin.isVisible()),true)
    await menu('关闭全部看图窗口')
    assert.deepEqual(await state(),[])
    console.log('✓ 多张置顶、主窗口隐藏不打断、托盘隐藏恢复、双击回到编辑')
    await p.evaluate(()=>window.pixelHost.dirtyCount(2))
    const exit=await open(()=>menu('退出 '))
    assert.match(await exit.getByRole('alertdialog').innerText(),/2 张图片未保存/)
    const exited=exit.waitForEvent('close')
    await exit.keyboard.down('Escape').catch(error=>{if(!exit.isClosed())throw error})
    await exited
    assert.equal(await app.evaluate(()=>global.mainWin.isDestroyed()),false)
    console.log('✓ 明确退出提示未保存图片，Esc 安全返回')
    await p.evaluate(()=>window.pixelHost.engine['runtime.start']({action:'detect'}))
    await menu('任务完成后退出')
    await menu('取消完成后退出')
    const finished=await open(()=>menu('任务完成后退出'))
    assert.match(await finished.getByRole('alertdialog').innerText(),/2 张图片未保存/)
    assert.notEqual((await p.evaluate(()=>window.pixelHost.engine['runtime.get']({}))).job?.status,'running')
    await finished.getByRole('button',{name:'取消',exact:true}).click()
    await wait(()=>!document.body.innerText.includes('窗口已关闭或请求来源无效'))
    console.log('✓ 环境检测完成后退出、取消安排和确认期间状态查询')
  }finally{
    await p.evaluate(()=>window.pixelHost.dirtyCount(0)).catch(()=>{})
    await app.evaluate(({BrowserWindow})=>{
      for(const win of BrowserWindow.getAllWindows())if(win!==global.mainWin)win.destroy()
    }).catch(()=>{})
  }
}
async function verifyLastEdit(){
  // 延后草稿防抖，验证退出前的最后一笔通过正常卸载保存，不能刚好靠定时器通过。
  const before=fs.readFileSync(files[0])
  const app=await require('playwright-core')._electron.launch({
    executablePath:require('electron'),args:[path.resolve('test/fixture.cjs')],
    env:{...process.env,PF_TEST_HOME:home},timeout:30000,
  })
  let quit=false
  try{
    const page=await app.firstWindow()
    const click=name=>page.getByRole('button',{name,exact:true}).click()
    await page.locator('.mode-switch:enabled').waitFor()
    await app.evaluate((_,file)=>{global.testDialogs.push([file])},files[0])
    await click('添加文件')
    await click('单图模式')
    await page.locator('.file-row .tile').first().dblclick()
    await page.locator('.single-tools').waitFor()
    await page.evaluate(()=>{
      const original=window.setTimeout.bind(window)
      window.setTimeout=(fn,ms,...args)=>original(fn,ms===350?60000:ms,...args)
    })
    await page.locator('[data-shortcut="dpi"] input[type=checkbox]').check()
    await page.waitForFunction(()=>document.querySelector('.history select').value==='-1')
    const waiting=app.waitForEvent('window',{timeout:10000})
    await app.evaluate(({app})=>app.quit())
    const confirm=await waiting
    assert.match(await confirm.getByRole('alertdialog').innerText(),/1 张图片未保存/)
    const ended=app.waitForEvent('close',{timeout:16000})
    await confirm.getByRole('button',{name:'仍然退出',exact:true}).click()
    await ended
    quit=true
  }finally{
    if(!quit)await app.evaluate(({app})=>app.exit(1)).catch(()=>{})
  }
  await launch(async({p,q,click,dialogs,wait})=>{
    await dialogs([files[0]])
    await click('添加文件')
    await click('单图模式')
    await q('.file-row .tile').first().dblclick()
    try{
      await wait(()=>document.querySelector('.history select')?.value==='-1')
      assert.equal(await q('[data-shortcut="dpi"] input[type=checkbox]').isChecked(),true)
      assert.deepEqual(fs.readFileSync(files[0]),before)
      console.log('✓ 未应用的最后一次调整在明确退出并重新导入后恢复，原文件字节未变')
    }finally{await p.evaluate(()=>window.pixelHost.dirtyCount(0))}
  })
}
launch(test).then(verifyLastEdit).then(done).catch(error=>{console.error(error);process.exitCode=1})
