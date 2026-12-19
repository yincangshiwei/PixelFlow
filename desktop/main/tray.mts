import {app,Tray,Menu,type BrowserWindow} from 'electron'
import {resolve} from 'node:path'
import {t} from './native-i18n.mts'
import {restoreWorkspace} from './confirm.mts'

type Controls={
  exit():Promise<void>
  busy():boolean
  settled():Promise<boolean>
  count():number
  show():void
  hide():void
  close():void
}

/** 工作台关闭与真正退出分开，隐藏时不操作任务、渲染进程或引擎。 */
export function workspaceTray(win:BrowserWindow,name:string,controls:Controls){
  let tray:Tray|undefined,enabled=true,explained=false,waiting=false
  let timer:NodeJS.Timeout|undefined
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
        else if(controls.busy()){waiting=true;timer=setTimeout(wait,350)}
        refresh()
      }},
      {label:t('退出 {0}',[name]),click:()=>{
        if(waiting){cancelWaiting();setImmediate(refresh)}
        void controls.exit()
      }},
    ]))
  }
  const headless=app.commandLine.hasSwitch('no-startup-window')
  if(!headless){
    try{
      tray=new Tray(resolve(import.meta.dirname,'renderer/app.ico'))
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
  return {available,restore,refresh,hide,
    preference(value?:boolean){if(typeof value==='boolean')enabled=value;return enabled},
    destroy(){cancelWaiting();tray?.destroy();tray=undefined},
  }
}
