import test from 'node:test'
import assert from 'node:assert/strict'
import {EventEmitter} from 'node:events'
import {setImmediate as nextTurn} from 'node:timers/promises'
import {signalTray,taskAttention} from '../main/attention.mts'

function workspace(){
  const flashes=[],alerts=[],dialogs=[]
  const win=Object.assign(new EventEmitter(),{
    visible:true,focused:true,minimized:false,enabled:true,disabled:false,destroyed:false,
    isVisible(){return this.visible},isFocused(){return this.focused},isMinimized(){return this.minimized},
    isEnabled(){return this.enabled},isDestroyed(){return this.destroyed},flashFrame:on=>flashes.push(on),
  })
  const tasks=taskAttention(win,{
    disabled:()=>win.disabled,modal:()=>win.child,
    alert(notice){alerts.push(notice);return ()=>alerts.push('stop')},
    show(notice,signal){return new Promise(resolve=>dialogs.push({...notice,signal,resolve}))},
  })
  return {tasks,win,flashes,alerts,dialogs}
}

test('前台逐次显示完成消息，重复聚焦不重复提示',async()=>{
  const {tasks,win,flashes,alerts,dialogs}=workspace()
  tasks.notify('第一批','完成 2 张')
  tasks.notify('第二批','完成 3 张')
  assert.equal(dialogs.length,1)
  assert.equal(dialogs[0].detail,'完成 2 张')
  dialogs[0].resolve()
  win.emit('focus')
  await nextTurn()
  assert.equal(dialogs[1].message,'第二批')
  dialogs[1].resolve()
  win.emit('focus')
  await nextTurn()
  assert.equal(dialogs.length,2)
  assert.deepEqual([flashes,alerts],[[],[]])
})

test('失焦、隐藏或最小化时不切换窗口，恢复到前台后只显示一次',async()=>{
  for(const flags of [{focused:false},{visible:false},{minimized:true}]){
    const {tasks,win,flashes,alerts,dialogs}=workspace()
    Object.assign(win,flags)
    tasks.notify('完成','1 张')
    assert.deepEqual(flashes,[true])
    assert.deepEqual(alerts,[{message:'完成',detail:'1 张',tone:'info'}])
    assert.equal(dialogs.length,0)
    Object.assign(win,{focused:true,visible:true,minimized:false})
    win.emit('restore')
    win.emit('focus')
    await nextTurn()
    assert.deepEqual(flashes,[true,false])
    assert.equal(alerts.at(-1),'stop')
    assert.equal(dialogs.length,1)
  }
})

test('确认框优先，回到子窗停止闪烁，待父窗可操作再显示',async()=>{
  const {tasks,win,flashes,dialogs}=workspace()
  win.child=Object.assign(new EventEmitter(),{focused:false,isFocused(){return this.focused}})
  win.enabled=win.focused=false
  tasks.notify('完成','')
  win.child.focused=true
  win.child.emit('focus')
  await nextTurn()
  assert.deepEqual(flashes,[true,false])
  assert.equal(dialogs.length,0)
  win.child.emit('closed')
  win.child=undefined
  win.focused=true
  await nextTurn()
  assert.equal(dialogs.length,0)
  win.enabled=true
  win.emit('focus')
  await nextTurn()
  assert.equal(dialogs.length,1)
})

test('系统文件选择器打开时不抢占，关闭时如已开始退出则不弹窗',async()=>{
  const {tasks,win,flashes,alerts,dialogs}=workspace()
  win.enabled=win.focused=false
  tasks.notify('完成','')
  win.enabled=win.focused=true
  win.emit('focus')
  win.disabled=true
  await nextTurn()
  win.disabled=false
  win.emit('focus')
  await nextTurn()
  assert.deepEqual([flashes,alerts,dialogs],[[],[],[]])
})

test('完成后退出不弹窗，清理会取消闪烁和未读消息，销毁后不再响应',async()=>{
  const {tasks,win,flashes,dialogs}=workspace()
  win.disabled=true
  tasks.notify('准备退出','')
  win.disabled=false
  win.focused=false
  tasks.notify('后台完成','')
  tasks.clear()
  win.focused=true
  win.emit('focus')
  await nextTurn()
  assert.deepEqual(flashes,[true,false])
  assert.equal(dialogs.length,0)
  tasks.notify('前台完成','')
  win.destroyed=true
  win.emit('closed')
  assert.equal(dialogs[0].signal.aborted,true)
  tasks.destroy()
  tasks.notify('已退出','')
  assert.equal(win.listenerCount('focus'),0)
  assert.equal(dialogs.length,1)
})

test('托盘使用原图和暗图交替，停止时恢复原图，减少动画时只发气泡',t=>{
  t.mock.timers.enable({apis:['setInterval']})
  const events=[]
  const tray={isDestroyed:()=>false,setImage:image=>events.push(image),
    displayBalloon:options=>events.push(options),removeBalloon:()=>events.push('clear')}
  const balloon={title:'PixelFlow',content:'完成',noSound:true,respectQuietTime:true}
  const stop=signalTray(tray,'PixelFlow','完成',['normal','dim'])
  t.mock.timers.tick(2100)
  stop()
  t.mock.timers.tick(2100)
  assert.deepEqual(events,[balloon,'dim','normal','dim','normal','clear'])
  events.length=0
  const quiet=signalTray(tray,'PixelFlow','完成')
  t.mock.timers.tick(2100)
  quiet()
  assert.deepEqual(events,[balloon,'clear'])
})

test('托盘异常不会中断任务收尾或持续重试',t=>{
  t.mock.timers.enable({apis:['setInterval']})
  const fail=t.mock.fn(()=>{throw Error('tray unavailable')})
  const tray={isDestroyed:()=>false,setImage:fail,displayBalloon:fail,removeBalloon:fail}
  const stop=signalTray(tray,'PixelFlow','完成',['normal','dim'])
  t.mock.timers.tick(3500)
  stop()
  assert.equal(fail.mock.callCount(),3)
})
