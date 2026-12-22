// 仅通过 tools/acceptance/windows_input.py --completion 启动，夹具会复核实际桌面。
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {setTimeout:delay}=require('node:timers/promises')
const {suite,openTool}=require('./support.cjs')
assert.equal(process.platform,'win32')
assert.match(process.env.PF_TRAY_DESKTOP||'',/^PFTray_[a-f0-9]{32}$/)
process.env.PF_TEST_PANELS='1'
process.env.PF_TEST_LOCALE='zh-CN'
const {home,py,window:launch,done}=suite('completion')
const input=path.join(home,'样图.png')
py("from PIL import Image;import sys;Image.new('RGB',(96,60),'orange').save(sys.argv[1])",input)
const original=fs.readFileSync(input)
const expected={message:'基础处理 · 已完成',detail:'本轮成功 1，失败 0，未完成 0',buttons:['确定']}
const clear={message:'清空工作区',detail:'从工作区移出 1 张素材？不会删除本地文件。',buttons:['取消','清空工作区']}

launch(async({app,p,q,click,dialogs,wait})=>{
 await app.evaluate(({app,BrowserWindow,Tray,systemPreferences})=>{
   if(!global.trayDesktop)throw Error('仅允许在独立桌面测试')
   const win=global.main=BrowserWindow.getAllWindows()[0]
   const trace=global.trace={balloons:[],flash:[],images:[],outputs:[],finished:[],shown:[],
     reduced:systemPreferences.getAnimationSettings().prefersReducedMotion}
   app.on('browser-window-created',(_,view)=>view.once('show',()=>{
     if(view.isModal()&&view.getParentWindow()?.id===win.id)trace.shown.push(view.id)
   }))
   const flash=win.flashFrame.bind(win)
   win.flashFrame=flag=>{trace.flash.push(flag);flash(flag)}
   Tray.prototype.displayBalloon=function({content}){global.icon=this;trace.balloons.push(content)}
   const setImage=Tray.prototype.setImage
   Tray.prototype.setImage=function(image){
     const bytes=image.toBitmap()
     let alpha=0
     for(let i=3;i<bytes.length;i+=4)alpha+=bytes[i]
     trace.images.push(alpha)
     return setImage.call(this,image)
   }
   // started 单独投递，在其同步回调内隐藏，即使小图同一轮就完成也能测试后台路径。
   const send=win.webContents.send.bind(win.webContents)
   win.webContents.send=(channel,...args)=>{
     if(channel==='event:job')for(const event of args[0]){
       if(event.type==='started'&&global.hideOnStart){global.hideOnStart=false;win.hide()}
       if(event.type==='succeeded')trace.outputs.push(event.payload.path)
       if(event.type==='finished')trace.finished.push({job:event.job_id,status:event.payload.status})
     }
     return send(channel,...args)
   }
   win.focus()
 })
 const read=()=>app.evaluate(()=>({...global.trace,visible:global.main.isVisible(),focused:global.main.isFocused(),
   enabled:global.main.isEnabled(),native:global.testWarnings.length,
   children:global.main.getChildWindows().map(w=>({id:w.id,visible:w.isVisible(),modal:w.isModal(),focused:w.isFocused()}))}))
 async function until(predicate,label){
   const deadline=Date.now()+12000
   let state
   do{
     state=await read()
     assert.equal(state.native,0,'不应回退到原生消息框')
     if(predicate(state))return state
     await delay(60)
   }while(Date.now()<deadline)
   assert.fail(label+' '+JSON.stringify(state))
 }
 async function panel(trigger,count,content=expected){
   // 先监听新窗口。很小的批次可能在触发操作的同一轮内完成。
   const [view]=await Promise.all([app.waitForEvent('window',{timeout:12000}),trigger()])
   view.setDefaultTimeout(10000)
   await view.waitForURL('**/auxiliary.html')
   const dialog=view.getByRole('alertdialog',{name:content.message,exact:true})
   await dialog.waitFor()
   assert.equal(await dialog.locator('#detail').innerText(),content.detail)
   assert.deepEqual(await dialog.getByRole('button').allInnerTexts(),content.buttons)
   await view.waitForFunction(label=>document.activeElement?.tagName==='BUTTON'&&
     document.activeElement.textContent.trim()===label,content.buttons[0])
   const state=await until(s=>s.visible&&s.children.some(w=>w.focused&&w.modal&&w.visible),'定制弹窗未聚焦')
   assert.equal(state.shown.length,count)
   assert.equal(state.children.length,1)
   assert.equal(state.children[0].id,state.shown.at(-1))
   const theme=await q('html').getAttribute('data-theme')
   assert.equal(await view.locator('html').getAttribute('data-theme'),theme)
   assert.equal(await dialog.locator(content===expected?'header svg.success':'header svg.lucide-triangle-alert').count(),1)
   if(count===1||content===clear){
     const filename=(content===clear?'clear':'completion')+'-'+theme+'.png'
     await view.screenshot({path:path.resolve('test-results/dialogs',filename)})
   }
   return {view,state}
 }
 async function dismiss({view},button){
   const closed=view.waitForEvent('close')
   const action=button?view.getByRole('button',{name:button,exact:true}).click():view.keyboard.press('Escape')
   await Promise.all([closed,action.catch(error=>{if(!view.isClosed())throw error})])
   await until(s=>s.visible&&s.enabled&&s.focused&&!s.children.length,'关闭弹窗后工作台未恢复')
 }
 try{
   await until(s=>s.visible&&s.focused,'工作台未聚焦')
   await openTool(p,'基础处理')
   await dialogs([input])
   await click('添加文件')
   const run=q('.actions .run:enabled')
   const first=await panel(()=>run.click(),1)
   assert.equal(first.state.finished.length,1)
   assert.deepEqual(first.state.balloons,[])
   assert.deepEqual(first.state.flash,[])
   await dismiss(first)
   await wait(()=>document.querySelector('.actions .ok')?.textContent==='成功 1')
   await run.waitFor()
   console.log('✓ 前台批次仅显示一次单按钮定制完成窗，焦点在确定按钮，Escape 关闭')

   await app.evaluate(()=>{global.hideOnStart=true})
   await run.evaluate(el=>el.click())
   const hidden=await until(s=>s.finished.length===2&&s.balloons.length&&(s.reduced||s.images.length>=2),
     '未收到后台批次的托盘提醒')
   assert.equal(hidden.visible,false)
   assert.equal(hidden.shown.length,1)
   assert.deepEqual(hidden.children,[])
   assert.deepEqual(hidden.balloons,[expected.message+'\n'+expected.detail])
   assert.deepEqual(hidden.flash,[true])
   if(hidden.reduced)assert.deepEqual(hidden.images,[])
   else assert.ok(hidden.images[0]<hidden.images[1],'托盘图标应明暗交替')
   assert.deepEqual(hidden.finished.map(row=>row.status),['completed','completed'])
   assert.notEqual(hidden.finished[0].job,hidden.finished[1].job)
   assert.equal(new Set(hidden.outputs).size,2)
   for(const file of hidden.outputs)assert.ok(file.startsWith(home+path.sep)&&fs.statSync(file).size>0)

   const second=await panel(()=>app.evaluate(()=>{global.icon.emit('balloon-click')}),2)
   const restored=second.state
   assert.deepEqual(restored.flash,[true,false])
   if(!hidden.reduced)assert.equal(restored.images.at(-1),hidden.images[1])
   await dismiss(second,'确定')
   // 再次唤起并跨过一轮图标切换，确认已停闪且不重复通知。
   await app.evaluate(()=>{global.icon.emit('click')})
   await delay(900)
   const final=await read()
   assert.equal(final.native,0)
   assert.equal(final.shown.length,2)
   assert.deepEqual(final.children,[])
   assert.deepEqual(final.images,restored.images)
   assert.deepEqual(final.flash,restored.flash)
   assert.deepEqual(final.balloons,hidden.balloons)
   console.log('✓ 隐藏完成触发气泡和任务栏提醒，回焦停止闪烁并仅补弹一次',
     hidden.reduced?'（系统偏好减少动态效果）':'（托盘明暗帧已核对）')

   // 主窗留在屏幕上，焦点移至另一个窗口。程序只发提醒，不应自动激活工作台。
   await run.waitFor()
   await Promise.all([app.waitForEvent('window',{timeout:12000}),app.evaluate(async({BrowserWindow})=>{
     global.other=new BrowserWindow({width:280,height:140,show:false})
     await global.other.loadURL('about:blank')
     global.other.show()
     global.other.focus()
   })])
   try{
     await until(s=>s.visible&&!s.focused,'主窗口没有失焦')
     await run.evaluate(el=>el.click())
     const away=await until(s=>s.finished.length===3&&s.balloons.length===2,'切换窗口后未发出后台提醒')
     assert.equal(away.shown.length,2)
     assert.deepEqual(away.children,[])
     assert.deepEqual(away.flash,[true,false,true])
     assert.ok(away.visible&&!away.focused&&await app.evaluate(()=>global.other.isFocused()))
     const third=await panel(()=>app.evaluate(()=>global.main.focus()),3)
     assert.deepEqual(third.state.flash,[true,false,true,false])
     await dismiss(third,'确定')
     console.log('✓ 切换到另一个窗口后任务结束不抢焦点，主动返回时显示一次结果')
   }finally{await app.evaluate(()=>global.other.destroy())}

   await click('原始素材')
   await q('.file-row').first().waitFor()
   const clearButton=p.getByRole('button',{name:clear.message,exact:true})
   const askClear=count=>panel(()=>clearButton.click(),count,clear)
   await dismiss(await askClear(4))
   await q('.clear-workspace:enabled').waitFor()
   assert.equal(await q('.file-row').count(),1)
   assert.deepEqual(fs.readFileSync(input),original)
   await q('button[title="切换深色"],button[title="切换浅色"]').click()
   await dismiss(await askClear(5),clear.message)
   await wait(()=>document.querySelector('.stage-tabs button small')?.textContent==='0'&&
     !document.querySelector('.file-row'))
   assert.ok(await clearButton.isDisabled())
   assert.deepEqual(fs.readFileSync(input),original)
   const end=await read()
   assert.equal(end.native,0)
   assert.equal(end.shown.length,5)
   assert.deepEqual(end.children,[])
   console.log('✓ 清空工作区定制窗默认聚焦取消，Escape 保留素材，确认后移出列表且本地文件字节不变')

   await dialogs([input])
   await click('添加文件')
   await q('.file-row').first().waitFor()
   await click('单图模式')
   await q('.file-row .tile').first().dblclick()
   await q('.single-tools').waitFor()
   await q('[data-shortcut="dpi"] input[type=checkbox]').check()
   await click('返回预览')
   const draft=q('.file-row').getByText('未保存',{exact:true})
   await draft.waitFor()
   await click('批量模式')
   const warning={...clear,detail:'所选素材包含未保存的单图编辑，仍要移出列表？\n'+clear.detail}
   await dismiss(await panel(()=>clearButton.click(),6,warning),'取消')
   await click('单图模式')
   await draft.waitFor()
   await q('.file-row .tile').first().dblclick()
   await click('取消调整')
   await click('返回预览')
   await draft.waitFor({state:'hidden'})
   assert.deepEqual(fs.readFileSync(input),original)
   console.log('✓ 清空确认同时列出未保存编辑与素材数量，取消后保留单图草稿')
 }finally{
   // 断言失败也要释放模态子窗，否则会阻止套件正常退出。
   await app.evaluate(()=>{
     for(const child of global.main.getChildWindows())if(!child.isDestroyed())child.destroy()
     if(global.other&&!global.other.isDestroyed())global.other.destroy()
   }).catch(()=>{})
 }
}).then(done).catch(error=>{console.error(error);process.exitCode=1})
