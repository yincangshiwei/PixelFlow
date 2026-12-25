import {contextBridge,ipcRenderer,webUtils} from 'electron'
import {commands,type Host} from '../host.mts'
import {unwrapEngineReply} from '../host-issue.mts'
import type {AuxHost} from '../windows.mts'

const subscribe=<T,>(name:string,callback:(data:T)=>void)=>{
  const handler=(_:unknown,value:T)=>callback(value)
  ipcRenderer.on(name,handler)
  return ()=>{ipcRenderer.removeListener(name,handler)}
}
const pathOf=(file:File)=>webUtils.getPathForFile(file)
let paste:ClipboardEvent|undefined
window.addEventListener('paste',event=>{
  if(!event.isTrusted)return
  if(event.target instanceof HTMLElement&&(event.target.isContentEditable||
     event.target.closest('input:not([type=radio],[type=checkbox]),textarea,dialog')))return
  paste=event
  setTimeout(()=>{if(paste===event)paste=undefined},0)
},true)

const host:Host={
  diagnostics:(action,enabled)=>ipcRenderer.invoke('diagnostics:manage',action,enabled),
  agentSettings:enabled=>ipcRenderer.invoke('agent:settings',enabled),
  onAgentTemplate:listener=>subscribe<import('../agent.mts').AgentRequest>('agent:template',request=>{
    let reply:import('../agent.mts').AgentReply
    try{reply={id:request.id,result:listener(request)}}
    catch(error){reply={id:request.id,error:error instanceof Error?error.message:String(error)}}
    void ipcRenderer.invoke('agent:reply',reply).catch(()=>{})
  }),
  manageFiles:rows=>ipcRenderer.invoke('files:manage',rows),
  fileTool:request=>ipcRenderer.invoke('files:tool',request),
  cancelFileTool:()=>ipcRenderer.invoke('files:cancel'),
  onFileProgress:listener=>subscribe('event:files',listener),
  createFolder:(parent,name)=>ipcRenderer.invoke('files:mkdir',parent,name),
  saveSingle:(item,asCopy,name)=>ipcRenderer.invoke('single:save',item,asCopy,name),
  canReplace:item=>ipcRenderer.invoke('single:canReplace',item),
  dirtyCount:(count,ids,paths)=>ipcRenderer.invoke('workspace:dirty',count,ids,paths),
  closeToTray:enabled=>ipcRenderer.invoke('workspace:tray',enabled),
  confirmAction:(title,detail,button)=>ipcRenderer.invoke('workspace:confirm',title,detail,button),
  openViewer:item=>ipcRenderer.invoke('viewer:open',item),
  onViewer:listener=>subscribe('event:viewer',listener),
  readLanguages:()=>ipcRenderer.invoke('languages:read'),
  openLanguages:()=>ipcRenderer.invoke('languages:open'),
  selectLanguage:locale=>ipcRenderer.invoke('languages:select',locale),
  engine:Object.fromEntries(commands.map(key=>[
    key,(params:unknown)=>ipcRenderer.invoke('engine:'+key,params).then(unwrapEngineReply),
  ])) as Host['engine'],
  onWorkflow:listener=>subscribe('event:workflow',events=>(events as Parameters<typeof listener>[0][]).forEach(event=>listener(event))),
  allowWorkflow:flow=>ipcRenderer.invoke('workflow:allow',flow),
  chooseWorkflowDirectory:()=>ipcRenderer.invoke('path:workflow'),
  onJob:listener=>subscribe('event:job',events=>(events as Parameters<typeof listener>[0][]).forEach(event=>listener(event))),
  onJobs:listener=>subscribe('event:job',listener),
  onFault:listener=>subscribe('event:fault',listener),
  filePath:pathOf,
  importDialog:kind=>ipcRenderer.invoke('import:choose',kind),
  importFiles:files=>ipcRenderer.invoke('import:files',files.map(pathOf).filter(Boolean)),
  pasteFiles:files=>{
    if(!paste||paste.eventPhase===Event.NONE)return Promise.reject(Error('请使用粘贴快捷键'))
    paste=undefined
    return ipcRenderer.invoke('import:paste',files.map(pathOf).filter(Boolean))
  },
  migrate:()=>ipcRenderer.invoke('legacy:import'),
  undoMigration:id=>ipcRenderer.invoke('legacy:undo',id),
  desktop:()=>ipcRenderer.invoke('path:desktop'),
  chooseOutput:()=>ipcRenderer.invoke('path:output'),
  chooseRuntimeDirectory:()=>ipcRenderer.invoke('path:runtime'),
  reveal:path=>ipcRenderer.invoke('path:reveal',path),
  revealFolder:path=>ipcRenderer.invoke('path:revealFolder',path),
  exportHistory:filter=>ipcRenderer.invoke('history:export',filter),
  saveText:(name,text)=>ipcRenderer.invoke('text:save',name,text),
  copy:text=>ipcRenderer.invoke('text:copy',text),
  authorize:(paths,purpose)=>ipcRenderer.invoke('path:authorize',paths,purpose),
}
if(location.pathname.endsWith('/auxiliary.html')){
  const panel:AuxHost={
    watch:listener=>subscribe('panel:data',listener),
    act:(action,revision)=>ipcRenderer.send('panel:action',action,revision),
    move:(dx,dy,start)=>ipcRenderer.send('panel:move',dx,dy,start),
  }
  contextBridge.exposeInMainWorld('pixelPanel',panel)
}else contextBridge.exposeInMainWorld('pixelHost',host)
