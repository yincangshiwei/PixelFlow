import {app,Tray,Menu,nativeImage,systemPreferences,type BrowserWindow,type NativeImage} from 'electron'
import {resolve} from 'node:path'
import {t} from './native-i18n.mts'
import {activeDialog,restoreWorkspace,showMessage} from './confirm.mts'
import {signalTray,taskAttention} from './attention.mts'

type Controls={
  exit():Promise<void>
  closing?():boolean
  busy():boolean
  settled():Promise<boolean>
  count():number
  show():void
  hide():void
  close():void
}

const icon=resolve(import.meta.dirname,'renderer/app.ico')
function trayImages():[NativeImage,NativeImage]|undefined{
  const normal=nativeImage.createFromPath(icon)
  if(normal.isEmpty())return
  const size=normal.getSize(1),pixels=normal.toBitmap()
  if(pixels.length!==size.width*size.height*4)return
  // Windows 的位图采用预乘 Alpha，同步降低颜色和不透明度，保留原图轮廓。
  for(let i=0;i<pixels.length;i++)pixels[i]>>=2
  return [normal,nativeImage.createFromBitmap(pixels,size)]
}

/** 工作台关闭与真正退出分开，隐藏时不操作任务、渲染进程或引擎。 */
export function workspaceTray(win:BrowserWindow,name:string,controls:Controls){
  let tray:Tray|undefined,enabled=true,explained=false,waiting=false
  let timer:NodeJS.Timeout|undefined
  const headless=app.commandLine.hasSwitch('no-startup-window')
  let images:ReturnType<typeof trayImages>
  const attention=taskAttention(win,{
    disabled:()=>headless||waiting||!!controls.closing?.(),
    modal:()=>activeDialog(win),
    alert({message,detail}){
      if(process.platform!=='win32'||!tray||tray.isDestroyed())return ()=>{}
      let frames:ReturnType<typeof trayImages>
      try{
        if(!systemPreferences.getAnimationSettings().prefersReducedMotion)frames=images??=trayImages()
      }catch{/* 无法读取动画偏好或图标时仍保留系统通知。 */}
      return signalTray(tray,name,[message,detail].filter(Boolean).join('\n'),frames)
    },
    show:({message,detail,tone},signal)=>showMessage(win,message,detail,tone,signal),
  })
  const available=()=>!!tray&&!tray.isDestroyed()
  const restore=()=>restoreWorkspace(win)
  function cancelWaiting(){
    waiting=false
    clearTimeout(timer)
  }
  async function wait(){
    if(!waiting)return
    const done=await controls.settled()
    if(!waiting)return
    if(!done){timer=setTimeout(wait,700);return}
    cancelWaiting()
    refresh()
    await controls.exit()
  }
  function refresh(){
    if(!tray||tray.isDestroyed())return
    const count=controls.count()
    tray.setToolTip(waiting?t('{0} · 任务完成后退出',[name]):name)
    tray.setContextMenu(Menu.buildFromTemplate([
      {label:t('打开 {0}',[name]),click:restore},
      {label:t('显示全部看图窗口（{0}）',[count]),enabled:!!count,click:controls.show},
      {label:t('隐藏全部看图窗口'),enabled:!!count,click:controls.hide},
      {label:t('关闭全部看图窗口'),enabled:!!count,click:controls.close},
      {type:'separator'},
      {label:waiting?t('取消完成后退出'):t('任务完成后退出'),enabled:waiting||controls.busy(),click:()=>{
        if(waiting)cancelWaiting()
        else if(controls.busy()){waiting=true;attention.clear();timer=setTimeout(wait,350)}
        refresh()
      }},
      {label:t('退出 {0}',[name]),click:()=>{
        if(waiting){cancelWaiting();setImmediate(refresh)}
        attention.clear()
        void controls.exit()
      }},
    ]))
  }
  if(!headless){
    try{
      tray=new Tray(icon)
      tray.on('click',restore)
      tray.on('double-click',restore)
      tray.on('balloon-click',restore)
      refresh()
    }catch{tray?.destroy();tray=undefined}
  }
  app.on('second-instance',restore)
  app.on('activate',restore)
  function hide(){
    if(!enabled||headless)return false
    if(!tray||tray.isDestroyed()){win.minimize();return true}
    win.hide()
    if(!explained&&process.platform==='win32'){
      explained=true
      tray.displayBalloon({title:t('已在后台运行'),content:t('点击托盘图标恢复窗口，右键可退出。'),noSound:true})
    }
    return true
  }
  return {available,restore,refresh,hide,notify:attention.notify,
    preference(value?:boolean){if(typeof value==='boolean')enabled=value;return enabled},
    destroy(){
      cancelWaiting()
      attention.destroy()
      app.off('second-instance',restore)
      app.off('activate',restore)
      tray?.destroy()
      tray=undefined
    },
  }
}
