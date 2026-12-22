import type {BrowserWindow,NativeImage,Tray} from 'electron'
import type {MessageTone} from '../windows.mts'

type Notice={message:string,detail:string,tone:MessageTone}
type Controls={
  disabled():boolean
  modal():BrowserWindow|undefined
  alert(notice:Notice):()=>void
  show(notice:Notice,signal:AbortSignal):Promise<unknown>
}

/** 等工作台可操作再弹窗。已有的确认框和文件选择器优先。 */
export function taskAttention(win:BrowserWindow,controls:Controls){
  const pending:Notice[]=[]
  let disposed=false,child:BrowserWindow|undefined
  let dismiss:(()=>void)|undefined,showing:AbortController|undefined
  function stop(){
    if(!dismiss)return
    if(!win.isDestroyed())win.flashFrame(false)
    dismiss()
    dismiss=undefined
  }
  function watch(next?:BrowserWindow){
    if(child===next)return
    child?.off('focus',resume)
    child?.off('closed',resume)
    child=next
    child?.on('focus',resume)
    child?.once('closed',resume)
  }
  function clear(){
    pending.length=0
    watch()
    stop()
    showing?.abort()
  }
  function destroy(){
    disposed=true
    win.off('focus',resume)
    win.off('restore',resume)
    win.off('closed',destroy)
    clear()
  }
  // 等待系统完成聚焦和关闭子窗，避免在退出确认的回调之前抢先弹出。
  function resume(){setImmediate(update)}
  function update(){
    if(disposed||win.isDestroyed()||controls.disabled()){clear();return}
    if(showing||!pending.length)return
    watch(controls.modal())
    const visible=win.isVisible()&&!win.isMinimized()
    if(visible&&!child&&!win.isEnabled()){stop();return}
    if(!visible||(!win.isFocused()&&!child?.isFocused())){
      if(!dismiss){
        win.flashFrame(true)
        dismiss=controls.alert(pending[0])
      }
      return
    }
    stop()
    if(child)return
    const notice=pending.shift()!
    showing=new AbortController()
    const done=()=>{showing=undefined;if(pending.length)resume()}
    void controls.show(notice,showing.signal).then(done,done)
  }
  win.on('focus',resume)
  win.on('restore',resume)
  win.once('closed',destroy)
  return {clear,destroy,notify(message:string,detail:string,tone:MessageTone='info'){
    pending.push({message,detail,tone})
    update()
  }}
}

/** 系统可能关闭气泡通知。保持图标提示，直至用户回到工作台。 */
export function signalTray(tray:Tray,title:string,content:string,icons?:[NativeImage,NativeImage]){
  // Windows 资源管理器重启时系统托盘可能短暂不可用，提醒失败不影响任务回执或窗口恢复。
  try{tray.displayBalloon({title,content,noSound:true,respectQuietTime:true})}catch{}
  let dim=false
  const timer:NodeJS.Timeout|undefined=icons&&setInterval(()=>{
    if(tray.isDestroyed()){clearInterval(timer);return}
    try{
      tray.setImage(icons[dim?0:1])
      dim=!dim
    }catch{clearInterval(timer)}
  },700)
  return ()=>{
    clearInterval(timer)
    if(tray.isDestroyed())return
    try{
      if(dim&&icons)tray.setImage(icons[0])
      tray.removeBalloon()
    }catch{}
  }
}
