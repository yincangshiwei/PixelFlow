import {app,dialog,BrowserWindow} from 'electron'
import {panel} from './auxiliary.mts'
import {t} from './native-i18n.mts'
import type {DialogData,MessageTone} from '../windows.mts'

const loading=new WeakSet<BrowserWindow>()
export function activeDialog(win:BrowserWindow){
  return win.getChildWindows().find(child=>!child.isDestroyed()&&child.isModal())
}

// 模态窗没有自己的任务栏入口。只恢复被它禁用的父窗会让工作台看起来无响应。
export function restoreWorkspace(win:BrowserWindow){
  if(win.isDestroyed())return
  if(win.isMinimized())win.restore()
  if(!win.isVisible())win.show()
  const child=activeDialog(win)
  const target=child&&!loading.has(child)?child:win
  if(target.isMinimized())target.restore()
  if(!target.isVisible())target.show()
  target.moveTop()
  target.focus()
}

export function ask(win:BrowserWindow,message:string,detail:string,button:string){
  return showDialog(win,{kind:'confirm',message,detail,button,cancel:t('取消')})
}

export function showMessage(win:BrowserWindow,message:string,detail:string,tone:MessageTone,signal?:AbortSignal){
  return showDialog(win,{kind:'message',message,detail,button:t('确定'),tone},signal)
}

async function showDialog(win:BrowserWindow,data:DialogData,signal?:AbortSignal):Promise<boolean>{
  if(win.isDestroyed()||signal?.aborted)return false
  const {message,detail,button}=data
  async function native(){
    if(win.isDestroyed()||signal?.aborted)return false
    const reply=await dialog.showMessageBox(win,{
      type:data.kind==='confirm'?'warning':data.tone==='error'?'error':'info',
      message,detail,buttons:data.kind==='confirm'?[data.cancel,button]:[button],defaultId:0,cancelId:0,signal,
    })
    return data.kind==='confirm'&&reply.response===1
  }
  // 自动化夹具拦截原生对话框。无界面验收模式也保留真实确认，不自动许可。
  if((!app.isPackaged&&process.env.PF_TEST_HOME&&!process.env.PF_TEST_PANELS)||app.commandLine.hasSwitch('no-startup-window'))return native()
  if(data.kind==='confirm')restoreWorkspace(win)
  if(activeDialog(win))return false
  const height=Math.min(440,198+detail.split('\n').reduce((n,line)=>n+Math.ceil(Math.max(line.length,1)/38)*22,0))
  const answer=await new Promise<boolean|undefined>(resolve=>{
    let accepted:boolean|undefined=false
    // 避免正在置顶的参考图挡住确认按钮。
    const abovePins=BrowserWindow.getAllWindows().some(other=>other.isVisible()&&other.isAlwaysOnTop())
    const view=panel({parent:win,modal:true,width:520,height,resizable:false,maximizable:false,alwaysOnTop:abovePins,
      minimizable:false,skipTaskbar:true,title:message},action=>{
      if(action==='ready'){
        if(loading.delete(view.win)){
          clearTimeout(timer)
          restoreWorkspace(win)
        }
        return
      }
      if(action!=='accept'&&action!=='close')return
      accepted=data.kind==='confirm'&&action==='accept'&&!loading.has(view.win)
      view.win.destroy()
    })
    loading.add(view.win)
    // loadFile 成功也可能没渲染出按钮。只限制启动时间，用户阅读确认的时间不受限。
    function failed(){
      if(view.win.isDestroyed())return
      accepted=undefined
      view.win.destroy()
    }
    const timer=setTimeout(failed,10000)
    const abort=()=>{if(!view.win.isDestroyed())view.win.destroy()}
    signal?.addEventListener('abort',abort,{once:true})
    view.win.once('closed',()=>{
      clearTimeout(timer)
      signal?.removeEventListener('abort',abort)
      if(!accepted&&!signal?.aborted)restoreWorkspace(win)
      resolve(accepted)
    })
    void view.ready.then(()=>{
      if(view.win.isDestroyed())return
      view.send(data)
    }).catch(failed)
  }).catch(()=>undefined)
  if(answer!==undefined)return answer
  return native().catch(()=>false)
}
