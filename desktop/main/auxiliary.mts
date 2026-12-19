import {BrowserWindow,type BrowserWindowConstructorOptions} from 'electron'
import {resolve} from 'node:path'
import {pathToFileURL} from 'node:url'
import type {AuxData} from '../windows.mts'

const page=resolve(import.meta.dirname,'renderer/auxiliary.html')

// 独立窗口不共享工作台桥。每个窗口只接受自己的受限响应，不接受路径或命令。
export function panel(options:BrowserWindowConstructorOptions,act:(action:string,revision?:number)=>void){
  const win=new BrowserWindow({
    icon:resolve(import.meta.dirname,'renderer/app.ico'),
    frame:false,show:false,autoHideMenuBar:true,...options,
    webPreferences:{preload:resolve(import.meta.dirname,'preload.cjs'),sandbox:true,
      nodeIntegration:false,contextIsolation:true,webSecurity:true,webviewTag:false},
  })
  win.setMenu(null)
  const web=win.webContents
  web.on('will-navigate',event=>event.preventDefault())
  web.on('will-attach-webview',event=>event.preventDefault())
  web.setWindowOpenHandler(()=>({action:'deny'}))
  web.once('render-process-gone',()=>{if(!win.isDestroyed())win.destroy()})
  web.ipc.on('panel:action',(event,action,revision)=>{
    if(event.sender===web&&event.senderFrame===web.mainFrame&&event.senderFrame.url===pathToFileURL(page).href)
      act(action,revision)
  })
  const ready=win.loadFile(page)
  return {win,ready,send(data:AuxData){if(!web.isDestroyed())web.send('panel:data',data)}}
}
