import {app,BrowserWindow,dialog,ipcMain,protocol,screen,session,shell,clipboard,Menu,type IpcMainInvokeEvent} from 'electron'
import {delimiter,join,resolve,isAbsolute,parse} from 'node:path'
import {existsSync,mkdirSync,openSync,closeSync,unlinkSync} from 'node:fs'
import {randomUUID} from 'node:crypto'
import {agentGuidance,agentVersion,skillVersion,type AgentReply} from '../agent.mts'
import {agentEntry} from './agent-entry.mts'
import {AgentServer} from './agent-server.mts'
import {AgentWorkflows} from './agent-workflows.mts'
import {describeError,errorStack,safeText} from '../diagnostics.mts'
import {DiagnosticStore} from './diagnostic-store.mts'
import {diagnosticActions,observeDesktop} from './diagnostic-events.mts'
import {applicationRoot} from './storage.mts'
import {t,setNativeLanguage,HostIssueError} from './native-i18n.mts'
import {chooseLocale} from '../locale.mts'
import {readLanguages} from './locales.mts'
import {verifyInstallation,type ReleaseTrust} from './release.mts'
import {pathToFileURL} from 'node:url'
import {EngineClient} from './engine-client.mts'
import {readImport,readPlan,readSnapshot} from './pages.mts'
import {eventBatch} from './event-batch.mts'
import {commands,type ImportResult} from '../host.mts'
import {exportHistory} from './history.mts'
import {registerResources} from './resources.mts'
import {activeDialog,ask,showMessage} from './confirm.mts'
import {workspaceTray} from './tray.mts'
import {taskCompletions} from './completion.mts'
import {shutdownReply,stopEngine} from './shutdown.mts'
import {createViewers} from './viewer.mts'
import {choose,paste,resolveDroppedShortcuts,saveText} from './inputs.mts'
import {manageFiles,createFolder} from './source-files.mts'
import {fileTools} from './file-tools.mts'
import {Grants,externalFiles,pathKey,workflowPaths} from './permissions.mts'
import type {Job,Responses,WorkflowJob,WorkflowPlan} from '../../contracts/responses.mts'
import type {Requests} from '../../contracts/requests.mts'

declare const __PF_PRODUCT__:{NAME:string,TITLE:string,COPYRIGHT_URL:string,VERSION:string}
declare const __PF_TRUST__:ReleaseTrust
const product=__PF_PRODUCT__
const page=resolve(import.meta.dirname,'renderer/index.html')
const allowedLinks=new Set([
  product.COPYRIGHT_URL,'https://www.python.org/downloads/','https://git-scm.com/downloads/win',
  'https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist',
  'https://www.modelscope.cn/models/PramaLLC/BEN3','https://huggingface.co/PramaLLC/BEN3',
  'https://modelscope.cn/models/kandinskylab/Kandinsky-ImageSR-2.0-W4A8-ConvRot',
  'https://www.modelscope.cn/models/PramaLLC/BEN2','https://www.modelscope.cn/models/briaai/RMBG-2.0',
  'https://www.nvidia.com/Download/index.aspx','https://github.com/yincangshiwei/PixelFlow/releases',
].map(link=>new URL(link).href))

function executable(){
  const win=process.platform==='win32'
  if(app.isPackaged)return join(process.resourcesPath,'engine',win?'pixelflow-engine.exe':'pixelflow-engine')
  const local=resolve(import.meta.dirname,'../../.venv',win?'Scripts/python.exe':'bin/python')
  const found=[process.env.PF_PYTHON,local,...(process.env.PATH||'').split(delimiter)
    .filter(Boolean).map(dir=>join(dir,win?'python.exe':'python3'))].find(file=>file&&existsSync(file))
  if(!found)throw Error(t('未找到开发解释器，请设置 PF_PYTHON 为项目 Python 的绝对路径'))
  return found
}

protocol.registerSchemesAsPrivileged([{scheme:'pf-preview',privileges:{standard:true,secure:true}}])
app.setName(product.NAME+' Desktop')
const supplied=app.commandLine.getSwitchValue('user-data-dir')
// 明确的独立启动目录优先。Windows 日常使用把模型与环境留在程序所在位置。
const localRoot=process.platform==='win32'&&!isAbsolute(supplied)&&!(process.env.PF_TEST_HOME&&!app.isPackaged)
  ?applicationRoot(process.execPath,app.isPackaged?undefined:import.meta.dirname):undefined
const profile=isAbsolute(supplied)?supplied:localRoot?join(localRoot,'workspace',product.NAME,'profile')
  :join(app.getPath('appData'),product.NAME+' Desktop')
function writable(directory:string){
  mkdirSync(directory,{recursive:true})
  // Windows 的 access(W_OK) 不检查目录 ACL。只写入并清理本次独占创建的空文件。
  const probe=join(directory,'.pf-access-'+randomUUID())
  const handle=openSync(probe,'wx')
  closeSync(handle)
  unlinkSync(probe)
}
try{
  writable(profile)
  if(localRoot){
  const temp=join(localRoot,'runtime','temp')
  writable(temp)
  app.setPath('sessionData',profile)
  app.setPath('temp',temp)
  app.setPath('crashDumps',join(profile,'Crashpad'))
  const cache=join(localRoot,'runtime','cache')
  Object.assign(process.env,{TEMP:temp,TMP:temp,UV_CACHE_DIR:join(cache,'uv'),
    UV_PYTHON_INSTALL_DIR:join(localRoot,'runtime','python'),UV_PYTHON_BIN_DIR:join(localRoot,'runtime','bin'),
    HF_HOME:join(cache,'huggingface'),MODELSCOPE_HOME:join(cache,'modelscope'),
    MODELSCOPE_CACHE:join(cache,'modelscope','hub'),CUDA_CACHE_PATH:join(cache,'cuda'),
    TORCH_HOME:join(cache,'torch'),PIP_CACHE_DIR:join(cache,'pip')})
  }
  app.setPath('userData',profile)
}catch(error){
  dialog.showErrorBox(t('{0} 启动失败',[product.NAME]),t('无法准备工作区或临时目录。请将程序放在当前账号可读写的目录，检查磁盘空间后再启动。')+'\n'+describeError(error,profile))
  app.exit(1)
}
// Windows 托盘通知可能直接显示应用标识，使用与托盘一致的产品名。
if(process.platform==='win32')app.setAppUserModelId(product.NAME)
let startupLog:DiagnosticStore|undefined
if(!app.requestSingleInstanceLock())app.quit()
else app.whenReady().then(open).catch(error=>{
  startupLog?.write('desktop','ERROR','startup '+errorStack(error))
  dialog.showErrorBox(t('{0} 启动失败',[product.NAME]),describeError(error,localRoot||profile))
  app.quit()
})

async function open(){
  if(app.isPackaged){
    try{
      verifyInstallation(process.resourcesPath,__PF_TRUST__,product)
    }catch(error){
      const reason=t('发行文件缺失或已更改，已停止启动。请从可信来源重新获取完整程序。')+'\n'+describeError(error)
      if(app.commandLine.hasSwitch('no-startup-window'))console.error(reason)
      else dialog.showErrorBox(t('{0} 文件校验失败',[product.NAME]),reason)
      app.exit(1)
      return
    }
  }
  const data=localRoot?join(localRoot,'workspace',product.NAME):join(app.getPath('userData'),'workspace')
  const log=startupLog=new DiagnosticStore(data)
  observeDesktop(log,product)
  const languageDirectory=join(data,'locales')
  const systemLanguage=()=>app.getPreferredSystemLanguages()[0]||app.getSystemLocale()||'zh-CN'
  let languageCatalog=await readLanguages(languageDirectory,systemLanguage())
  let nativeLocale=chooseLocale(languageCatalog.packs.map(pack=>pack.locale),undefined,languageCatalog.systemLocale)
  setNativeLanguage(languageCatalog.packs.find(pack=>pack.locale===nativeLocale))
  const enginePath=executable()
  const engine=await EngineClient.connect(enginePath,data,app.isPackaged,localRoot,log)
  const resources=registerResources(data)
  const grants=new Grants()
  grants.grant(app.getPath('desktop'),'output')
  const area=screen.getPrimaryDisplay().workAreaSize
  const win=new BrowserWindow({
    icon:resolve(import.meta.dirname,'renderer/app.ico'),
    title:product.TITLE,width:Math.min(1536,area.width),height:Math.min(960,area.height),
    minWidth:Math.min(780,area.width),minHeight:Math.min(455,area.height),
    backgroundColor:'#f7f8fa',autoHideMenuBar:true,show:false,
    webPreferences:{preload:resolve(import.meta.dirname,'preload.cjs'),sandbox:true,
      contextIsolation:true,nodeIntegration:false,webSecurity:true,webviewTag:false},
  })
  if(process.platform==='darwin'){
    Menu.setApplicationMenu(Menu.buildFromTemplate([{role:'appMenu'},{role:'editMenu'},{role:'windowMenu'}]))
  }else win.setMenu(null)
  if(!app.commandLine.hasSwitch('no-startup-window'))win.once('ready-to-show',()=>win.show())
  const web=win.webContents
  const diagnostics=diagnosticActions(win,log,product)
  // 高 DPI 的笔记本可用桌面可能小于工作台布局。按内容区域适配，预览 1:1
  // 仍通过渲染进程的 devicePixelRatio 对齐屏幕物理像素。
  function fitWorkspace(){
    if(win.isDestroyed()||web.isDestroyed()||win.isMinimized())return
    const [width,height]=win.getContentSize()
    if(!width||!height)return
    const factor=Math.min(1,width/1000,height/640)
    if(Math.abs(web.getZoomFactor()-factor)>.0001)web.setZoomFactor(factor)
  }
  web.on('did-finish-load',fitWorkspace)
  win.on('resize',fitWorkspace)
  session.defaultSession.setPermissionRequestHandler((_web,_perm,callback)=>callback(false))
  web.on('will-navigate',event=>event.preventDefault())
  web.on('will-attach-webview',event=>event.preventDefault())
  web.setWindowOpenHandler(({url})=>{
    if(allowedLinks.has(url))void shell.openExternal(url).catch(()=>showMessage(win,t('无法打开系统浏览器'),url,'error'))
    return {action:'deny'}
  })
  let confirmingExit=false,closing=false,closed=false
  let active:Job|undefined, pendingPlan:Responses['output.plan']|undefined
  let planEpoch=0
  function expirePlan(){pendingPlan=undefined;return ++planEpoch}
  let workflow:WorkflowJob|undefined,prepared:WorkflowPlan|undefined
  let maintenance:Responses['runtime.start']|undefined
  let launching=false,importing=false
  const send=(name:string,event:unknown)=>{if(!web.isDestroyed())web.send(name,event)}
  let dirty=0
  let tray:ReturnType<typeof workspaceTray>
  const viewers=createViewers(data,engine,grants,resources,event=>{
    if(event.action==='edit')tray.restore()
    send('event:viewer',event)
  },()=>tray.refresh(),()=>tray.available())
  const busy=()=>!!(launching||active||workflow||maintenance||importing)
  tray=workspaceTray(win,product.NAME,{...viewers,exit:close,busy,closing:()=>closing||closed,settled:async()=>{
    if(maintenance){
      const record=await engine.request('runtime.get',{}).catch(()=>undefined)
      if(record&&record.job?.status!=='running')maintenance=undefined
    }
    return !busy()
  }})
  const completed=taskCompletions(tray.notify)
  const jobs=eventBatch(events=>send('event:job',events))
  const flows=eventBatch(events=>send('event:workflow',events))
  engine.onJobEvent(event=>{
    const failed=event.type==='failed'||event.type==='interrupted'
    if(failed||event.type==='started'||event.type==='finished')
      log.write('desktop',failed?'WARN':'INFO','batch '+event.type+' session_id='+event.session_id+
        ' job_id='+event.job_id+' feature='+event.feature_id+' entry_id='+event.entry_id)
    if(event.type==='started')active={session_id:event.session_id,job_id:event.job_id}
    if(event.type==='finished'&&event.job_id===active?.job_id)active=undefined
    if(event.type==='started'||event.type==='finished')tray.refresh()
    if(event.type==='succeeded'){
      for(const path of [event.payload.path,event.payload.matting_path])
        if(typeof path==='string')grants.revealable.add(pathKey(path))
    }
    jobs.push(event)
    completed.batch(event)
  })
  engine.onWorkflow(event=>{
    const failed=event.type==='failed'||event.type==='blocked'
    if(failed||event.type==='started'||event.type==='finished')
      log.write('desktop',failed?'WARN':'INFO','workflow '+event.type+' run_id='+event.run_id+
        ' attempt='+event.attempt+' node_id='+event.node_id)
    if(event.type==='started')workflow={run_id:event.run_id,attempt:event.attempt}
    if(event.type==='finished'&&workflow?.run_id===event.run_id&&workflow.attempt===event.attempt)workflow=undefined
    if(event.type==='started'||event.type==='finished')tray.refresh()
    if(event.type==='committed'&&typeof event.payload.path==='string')grants.revealable.add(pathKey(event.payload.path))
    flows.push(event)
    completed.workflow(event)
  })
  void engine.ended.then(()=>{
    jobs.flush();flows.flush()
    if(closing||closed)return
    active=undefined;workflow=undefined;maintenance=undefined;tray.refresh()
    send('event:fault',t('本机引擎已退出。重新打开工作台后核对中断的任务和输出文件。')+'\n'+engine.problem)
  })
  async function confirm(message:string,detail:string,button:string){
    // 调用处翻译模板，避免把已插入的文件路径、来源或完整译文再次拿去查表。
    return ask(win,message,detail,t(button))
  }
  async function checkMaintenance(timeout:number){
    if(!maintenance)return
    const job=maintenance
    const state=await shutdownReply(engine.request('runtime.get',{}),timeout)
    if(state&&maintenance===job)maintenance=state.job?.status==='running'?state.job:undefined
  }
  async function close(){
    if(closed||win.isDestroyed())return
    if(confirmingExit||closing||activeDialog(win)){tray.restore();return}
    // 模态确认期间继续接收任务、预览与状态查询，拒绝退出时不会误报窗口已关闭。
    confirmingExit=true
    try{
      if(dirty&&!await confirm(t('还有 {0} 张图片未保存',[dirty]),t('尚未保存的编辑不会写入原文件。建议先返回工作台保存或另存。'),'仍然退出'))return
      if(maintenance)await checkMaintenance(1500)
      const writing=maintenance&&!['detect','check_env','diagnose','verify','verify_imagesr'].includes(maintenance.action)
      if(launching||active||workflow||writing||importing){
        const detail=writing?'将停止环境维护，等待安装进程退出并还原备份。':'将停止继续处理，已经写出的文件会保留。'
        if(!await confirm(t('任务尚未结束'),t(detail),'取消任务并退出'))return
      }
      closing=true
      // 取消请求和收尾共用五秒。没有收到确认时保留任务状态，允许用户返回工作台。
      const deadline=Date.now()+5000
      const requests=[]
      if(launching)requests.push(files.cancel())
      if(workflow)requests.push(engine.request('workflow.cancel',workflow))
      if(active)requests.push(engine.request('batch.cancel',active))
      if(maintenance)requests.push(engine.request('runtime.cancel',{id:maintenance.id}))
      if(requests.length)await shutdownReply(Promise.allSettled(requests),deadline-Date.now())
      while(busy()&&Date.now()<deadline){
        await new Promise(done=>setTimeout(done,100))
        if(maintenance)await checkMaintenance(deadline-Date.now())
      }
      if(busy()&&!await confirm(t('任务还在收尾'),t('留在窗口可等待安全退出。强制退出后需核对中断记录。'),'强制退出'))return
      await diagnostics.settle()
      await stopEngine(engine)
      closed=true
      tray.destroy()
      viewers.close()
      // 正常卸载让单图工作台同步写回最后一笔草稿。直接销毁会跳过 beforeunload。
      app.quit()
    }finally{confirmingExit=false;closing=false}
  }
  app.on('before-quit',event=>{if(!closed){event.preventDefault();void close()}})
  win.on('close',event=>{
    if(closed)return
    event.preventDefault()
    if(confirmingExit||closing||activeDialog(win)){tray.restore();return}
    if(!tray.hide())void close()
  })
  function bind<T extends unknown[]>(key:string,handler:(...args:T)=>unknown){
    ipcMain.handle(key,async(event:IpcMainInvokeEvent,...args:unknown[])=>{
      if(closing||event.sender!==web||event.senderFrame!==web.mainFrame
        ||event.senderFrame.url!==pathToFileURL(page).href)throw Error(t('窗口已关闭或请求来源无效'))
      try{return await handler(...args as T)}
      catch(error){
        if(error instanceof HostIssueError&&key.startsWith('engine:'))return error.issue
        // 切换模型或设置时丢弃旧预览是正常操作，保留取消类型，避免 Electron 记录为处理器异常。
        if(key==='engine:preview.request'&&error instanceof Error&&'code' in error&&error.code==='cancelled')
          return {pfIssue:'cancelled',action:'preview'}
        log.write('desktop','ERROR','ipc '+key+' '+errorStack(error))
        throw Error(describeError(error))
      }
    })
  }
  bind('diagnostics:manage',diagnostics.run)
  let draftIds=new Set<string>(),draftPaths=new Set<string>()
  function protectDrafts(paths:string[]){
    if(!draftPaths.size)return
    const conflict=paths.find(path=>draftPaths.has(pathKey(path)))
    if(conflict)throw Error(t('此原图有未保存的单图编辑，请先保存或选择其他输出位置')+' · '+conflict)
  }
  // 安装目录可能由多个系统账号共用。连接凭据按当前账号和工作台资料隔离。
  const entry=agentEntry(app.getPath('appData'),profile,enginePath,
    app.isPackaged?undefined:resolve(import.meta.dirname,'../../engine/agent.py'))
  const agentFlows=new AgentWorkflows({
    engine,desktop:()=>app.getPath('desktop'),send:request=>send('agent:template',request),
    confirm,busy,available:()=>!closing&&!closed&&!confirmingExit&&!web.isDestroyed(),
    launching:value=>{launching=value;tray.refresh()},protect:protectDrafts
  })
  const agent=new AgentServer(entry.directory,agentFlows.handle.bind(agentFlows),entry.activate)
  app.once('will-quit',()=>{
    agentFlows.clear()
    try{agent.stop()}catch(error){log.write('desktop','ERROR','agent stop '+errorStack(error));console.error(describeError(error))}
  })
  bind('agent:reply',(reply:AgentReply)=>agentFlows.reply(reply))
  bind('agent:settings',async(enabled?:boolean)=>{
    if(enabled!==undefined){
      if(typeof enabled!=='boolean')throw Error(t('参数无效'))
      await agent.configure(enabled)
      if(!enabled)agentFlows.clear()
    }
    const {stable,command,args}=entry.client(agent.config)
    return {enabled:agent.enabled,version:agentVersion,skillVersion,stable,endpoint:agent.endpoint,config:agent.config,command,args,
      ...agentGuidance(command,args,nativeLocale.startsWith('en'),stable)}
  })
  bind('workspace:dirty',(count:number,ids?:string[],paths?:string[])=>{
    if(!Number.isSafeInteger(count)||count<0)return
    dirty=count
    draftIds=new Set(Array.isArray(ids)&&ids.length===count?ids:[])
    draftPaths=new Set(Array.isArray(paths)?paths.map(pathKey):[])
  })
  bind('workspace:tray',tray.preference)
  // 只返回本次界面操作的选择。文件写入、授权等仍由主进程按实际目标独立确认。
  bind('workspace:confirm',(title:string,detail:string,button:string)=>{
    if(confirmingExit||closed||![title,detail,button].every(s=>typeof s==='string'&&s.trim())
        ||title.length>256||button.length>128||detail.length>65536)return false
    return ask(win,title,detail,button)
  })
  bind('viewer:open',viewers.open)
  const files=fileTools(win,engine,grants,id=>draftIds.has(id),()=>closing||closed,event=>send('event:files',event),completed.files)
  bind('files:cancel',files.cancel)
  bind('files:tool',async(request:import('../host.mts').FileToolRequest)=>{
    if(busy())throw Error(t('请等待当前任务完成'))
    launching=importing=true
    try{
      if(request.action!=='analyze'){expirePlan();prepared=undefined}
      return await files.run(request)
    }finally{launching=importing=false;tray.refresh()}
  })
  bind('files:mkdir',(parent:string,name:string)=>createFolder(win,engine,grants,parent,name))
  bind('files:manage',async(rows:import('../host.mts').FileRequest[])=>{
    if(launching||active||workflow||importing)throw Error(t('请等待当前任务完成'))
    launching=importing=true
    try{
      if(['rename','move','trash'].includes(rows?.[0]?.action)){
        if(rows.some(row=>draftIds.has(row.entry_id)))
          throw Error(t('请先保存或放弃未保存的单图编辑，再修改原文件。'))
        expirePlan()
        prepared=undefined
      }
      const reply=await manageFiles(win,engine,grants,rows,()=>closing||closed,id=>draftIds.has(id))
      if(reply&&rows[0].action==='trash')files.forget(reply.rows.filter(row=>row.done).map(row=>rows[row.index].entry_id))
      return reply
    }finally{launching=importing=false}
  })
  bind('languages:read',async()=>{
    languageCatalog=await readLanguages(languageDirectory,systemLanguage())
    nativeLocale=chooseLocale(languageCatalog.packs.map(pack=>pack.locale),nativeLocale,languageCatalog.systemLocale)
    setNativeLanguage(languageCatalog.packs.find(pack=>pack.locale===nativeLocale))
    return languageCatalog
  })
  bind('languages:select',(locale:unknown)=>{
    const pack=typeof locale==='string'?languageCatalog.packs.find(pack=>pack.locale===locale):undefined
    if(!pack)throw Error(t('不支持的界面语言'))
    nativeLocale=pack.locale
    setNativeLanguage(pack)
    tray.refresh()
    viewers.refresh()
  })
  bind('languages:open',async()=>{
    mkdirSync(languageDirectory,{recursive:true})
    const error=await shell.openPath(languageDirectory)
    if(error)throw Error(error)
  })
  async function importPaths(paths:string[],source:'file'|'paste'|'drop'='file'):Promise<ImportResult>{
    if(!paths.length)return {entries:[],skipped:[]}
    if(importing)throw Error(t('请等待当前素材导入完成'))
    importing=true
    try{return await collectImport(paths,source)}
    finally{importing=false}
  }
  async function collectImport(paths:string[],source:'file'|'paste'|'drop'):Promise<ImportResult>{
    const input=source==='drop'&&process.platform==='win32'
      ?await resolveDroppedShortcuts(paths):{paths,skipped:[]}
    if(!input.paths.length)return {entries:[],skipped:input.skipped}
    expirePlan()
    const result=await readImport(engine,{paths:input.paths,source})
    if(input.skipped.length)result.skipped=result.skipped.concat(input.skipped)
    const refs=result.references??[]
    for(const kind of ['local','remote'] as const){
      const subset=refs.filter(ref=>ref.kind===kind)
      for(let index=0;index<subset.length;index+=8){
        const batch=subset.slice(index,index+8)
        const remote=kind==='remote'
        if(await confirm(t(remote?'允许下载网页引用的图片？':'允许读取文档引用的本地图片？'),
          t(remote?'网络请求会向图片站点暴露本机网络地址。只下载列出的文件。':'这些图片保存在文档以外。')+'\n'+
          batch.map(r=>safeText(r.location)).join('\n'),remote?'下载图片':'读取图片')){
          expirePlan()
          const extra=await readImport(engine,{ids:batch.map(x=>x.id)})
          result.entries.push(...extra.entries)
          result.collection=extra.collection
          result.skipped.push(...extra.skipped)
        }else result.skipped.push(...batch.map(r=>({path:r.location,reason:'已跳过外部引用'})))
      }
    }
    delete result.references
    for(const entry of result.entries){
      grants.grant(entry.path,'assets')
      grants.revealable.add(pathKey(entry.path))
      if(!entry.origin)grants.registerSource(entry.path,entry.relative_path)
    }
    return result
  }
  bind('import:choose',async (kind:import('../host.mts').Pick)=>importPaths(await choose(win,kind)))
  bind('import:files',(paths:string[])=>importPaths(paths,'drop'))
  bind('import:paste',async(files:string[])=>{
    const result:ImportResult={entries:[],skipped:[]}
    for await(const paths of paste(data,files)){
      const next=await importPaths(paths,'paste')
      result.skipped.push(...next.skipped)
      if(next.entries.length||next.skipped.some(r=>r.reason==='已导入'||r.reason==='内容重复')){
        result.entries=next.entries
        result.collection=next.collection
        break
      }
    }
    if(!result.entries.length&&!result.skipped.length)throw Error(t('请复制本机图片、文件、网页或路径后粘贴'))
    return result
  })
  bind('path:desktop',()=>app.getPath('desktop'))
  for(const purpose of ['output','runtime','workflow'] as const){
    bind('path:'+purpose,async()=>{
      const reply=await dialog.showOpenDialog(win,{title:t(purpose==='output'?'选择输出目录':purpose==='workflow'?'选择工作流素材目录':'选择运行时或模型目录'),
        properties:purpose==='workflow'?['openDirectory']:['openDirectory','createDirectory'],defaultPath:app.getPath('desktop')})
      const path=reply.filePaths[0]
      if(reply.canceled||!path)return null
      grants.grant(path,purpose)
      return path
    })
  }
  async function checkWorkflow(flow:Record<string,unknown>,ask=false){
    const paths=workflowPaths(flow)
    for(const use of ['workflow','output','assets'] as const){
      const missing=paths[use].filter(path=>!grants.has(path,use))
      if(!missing.length)continue
      if(!ask)throw new HostIssueError({pfIssue:'workflowPermission',path:missing[0]})
      if(!await grants.authorize(win,missing,use))return false
    }
    return true
  }
  bind('workflow:allow',(flow:Record<string,unknown>)=>checkWorkflow(flow,true))
  bind('path:authorize',(paths:string[],purpose:import('./permissions.mts').Purpose)=>grants.authorize(win,paths,purpose))
  bind('path:revealFolder',async(path:string)=>shell.showItemInFolder(await grants.requireFolder(path)))
  bind('path:reveal',(path:string)=>{
    if(!grants.revealable.has(pathKey(path)))throw Error(t('未登记的文件'))
    shell.showItemInFolder(path)
  })
  bind('legacy:import',async()=>{
    const pick=await dialog.showOpenDialog(win,{title:t('选择旧版根目录（包含 presets）'),defaultPath:app.getPath('desktop'),properties:['openDirectory']})
    const root=pick.filePaths[0]
    if(pick.canceled||!root)return null
    if(!await confirm(t('导入旧版预设？'),root+'\n'+t('先备份旧预设与选择记录，再合并到当前预设库。同名项会跳过，旧版目录原样保留。'),'备份并导入'))return null
    expirePlan()
    const result=await engine.request('migration.import',{root})
    grants.revealable.add(pathKey(result.backup))
    return result
  })
  bind('legacy:undo',async(id:string)=>{
    if(!await confirm(t('撤销本次迁移？'),t('只还原迁移涉及的新版预设库。迁移后有修改的预设库会阻止回退。'),'撤销迁移'))return null
    expirePlan()
    return engine.request('migration.undo',{migration_id:id})
  })
  bind('history:export',(query:Requests['history.query'])=>exportHistory(win,engine,query))
  bind('text:save',(name:string,text:string)=>saveText(win,name,text))
  bind('single:canReplace',async(item:import('../host.mts').PickSingle)=>{
    const {entry_id,source_version,edit_id}=item
    const info=await engine.request('single.info',{entry_id,source_version,...(edit_id?{edit_id}:{})})
    return info.allow_overwrite
  })
  bind('single:save',async(item:import('../host.mts').PickSingle,asCopy:boolean,name:string)=>{
    if(launching||active||workflow||importing)throw Error(t('请等待当前任务完成'))
    launching=true
    try{
      const request={entry_id:item.entry_id,source_version:item.source_version,...(item.edit_id?{edit_id:item.edit_id}:{})}
      const info=await engine.request('single.info',request)
      grants.require(info.source,'assets')
      let target=info.source
      if(asCopy||!info.allow_overwrite||!item.edit_id){
        const {dir,name:stem,ext}=parse(info.source)
        const base=name&&!/[\\/:*?"<>|]/.test(name)?name:stem
        // 引擎会将 JPEG、TIF 规范化。格式没有改变时保留原扩展名的写法。
        const formats=info.format==='jpg'?['jpg','jpeg']:info.format==='tiff'?['tiff','tif']:[info.format]
        const original=ext.slice(1).toLowerCase()
        const suffix=formats.includes(original)?ext.slice(1):info.format
        const extensions=[suffix,...formats.filter(f=>f!==suffix.toLowerCase())]
        const pick=await dialog.showSaveDialog(win,{title:t('另存为'),
          defaultPath:join(dir,base+'.'+suffix),
          filters:[{name:info.format.toUpperCase(),extensions}]})
        if(!pick.filePath||pick.canceled)return null
        target=pick.filePath
        if(pathKey(target)===pathKey(info.source))throw Error(t('请选择其他文件夹或修改文件名，保留原图'))
      }
      const {target_version}=await engine.request('single.info',{...request,target})
      if(target_version&&!await confirm(t('确认覆盖现有文件？'),target+'\n'+t('替换后无法通过编辑历史恢复原文件。'),'确认覆盖'))return null
      if(closing||closed)throw Error(t('工作台正在退出'))
      const result=await engine.request('single.save',{...request,target,...(target_version?{target_version}:{})})
      grants.revealable.add(pathKey(result.path))
      expirePlan()
      return result
    }finally{launching=false}
  })
  bind('text:copy',(text:string)=>{if(typeof text==='string')return clipboard.writeText(text)})
  async function begin(params:Requests['batch.start']){
    const plan=pendingPlan
    if(!plan||plan.plan_id!==params.plan_id)throw Error(t('清单已过期，请重新核对'))
    const paths=plan.targets.flatMap(t=>t.extra?[t.path,t.extra]:[t.path])
    protectDrafts(paths)
    if(plan.confirm_required&&!await confirm(t('已启用覆盖，确认写入 {0} 个目标？',[paths.length]),
      t('已存在的同名文件会被替换，操作无法撤销。')+'\n'+paths.slice(0,8).join('\n')+(paths.length>8?'\n…':''),'确认覆盖'))throw new HostIssueError({pfIssue:'cancelled',action:'overwrite'})
    if(closing||pendingPlan!==plan)throw Error(t('计划已变更'))
    expirePlan()
    return engine.request('batch.start',{...params,confirm_overwrite:plan.confirm_required})
  }
  for(const method of commands)bind('engine:'+method,async(params:Requests[typeof method])=>{
    if(method==='single.apply'){
      if(launching||active||workflow||importing)throw Error(t('请等待当前任务完成'))
      const edit=params as Requests['single.apply']
      for(const path of externalFiles(edit.options))grants.require(path,'assets')
      launching=true
      try{return await engine.request('single.apply',edit)}finally{launching=false}
    }
    if(method==='session.snapshot')return readSnapshot(engine,params as Job)
    // 分页期间不能让另一项集合变更使未读游标失效。
    if(importing&&method.startsWith('import.'))throw Error(t('请等待当前素材导入完成'))
    if(['import.remove','import.clear','import.refresh','preset.load'].includes(method))expirePlan()
    if(method==='workflow.plan'){
      const p=params as Requests['workflow.plan']
      prepared=undefined
      await checkWorkflow(p.flow)
      return prepared=await engine.request('workflow.plan',{...p,desktop:app.getPath('desktop')})
    }
    if(method==='workflow.start'||method==='workflow.retry'){
      if(launching||active||workflow)throw Error(t('请等待当前任务完成'))
      launching=true
      try{
        const p=params as Requests['workflow.retry']
        let plan=prepared
        if(method==='workflow.retry'){
          const snapshot=await engine.request('workflow.snapshot',{run_id:p.run_id})
          if(!await checkWorkflow(snapshot.flow,true))throw new HostIssueError({pfIssue:'cancelled',action:'workflow'})
          plan=snapshot.plan
        }else if(!plan||plan.plan_id!==(params as Requests['workflow.start']).plan_id)throw Error(t('工作流清单已过期'))
        const paths=plan.overwrites
        protectDrafts(paths)
        if(paths.length&&!await confirm(t('工作流将覆盖 {0} 个目标，确认继续？',[paths.length]),
             t('请核对原图、上游文件与重名目标，已替换的文件无法撤销。')+'\n'+paths.slice(0,10).join('\n')+(paths.length>10?'\n…':''),'确认覆盖'))throw new HostIssueError({pfIssue:'cancelled',action:'overwrite'})
        if(closing||method==='workflow.start'&&plan!==prepared)throw Error(t('工作流清单已变更'))
        prepared=undefined
        const confirmed=!!paths.length
        return method==='workflow.start'?await engine.request('workflow.start',{plan_id:plan.plan_id,
          name:(params as Requests['workflow.start']).name,confirm_overwrite:confirmed}):
          await engine.request('workflow.retry',{...p,confirm_overwrite:confirmed})
      }finally{launching=false}
    }
    if(method==='batch.start'||method==='batch.resume'){
      if(launching||active||workflow)throw Error(t('请等待当前任务完成'))
      launching=true
      try{
        if(method==='batch.start')return await begin(params as Requests['batch.start'])
        const p=params as Requests['batch.resume']
        // 覆盖标志绑定整个批次，恢复执行时只需读取首项及其批次元数据。
        const snapshot=draftPaths.size?await readSnapshot(engine,p):
          await engine.request('session.snapshot',{session_id:p.session_id,job_id:p.job_id,limit:1})
        if(draftPaths.size)protectDrafts(snapshot.targets.filter(row=>snapshot.states[row.entry_id]!=='success')
          .flatMap(row=>row.extra?[row.path,row.extra]:[row.path]))
        if(snapshot.confirm_required&&!await confirm(t('继续执行覆盖任务？'),t('仅处理本轮待执行的条目，沿用原输出清单。'),'确认继续'))throw new HostIssueError({pfIssue:'cancelled',action:'overwrite'})
        return await engine.request('batch.resume',p)
      }finally{launching=false}
    }
    if(method==='runtime.update'){
      const {patch}=params as Requests['runtime.update']
      for(const key of ['enginePath','ben3','ben2','rmbg2']){
        const path=patch[key]
        if(typeof path==='string'&&path&&(!grants.has(path,'runtime')&&!await grants.authorize(win,[path],'runtime')))
          throw new HostIssueError({pfIssue:'cancelled',action:'path'})
      }
      if((patch.skipGpu||patch.placeholder)&&!await confirm(t('开启开发或兼容选项？'),
        t('开发占位只使用 LANCZOS。跳过架构检查只应在了解硬件情况时启用。'),'确认开启'))throw new HostIssueError({pfIssue:'cancelled',action:'settings'})
    }
    if(method==='runtime.start'){
      const {action}=params as Requests['runtime.start']
      let {model}=params as Requests['runtime.start']
      if(!['detect','verify','diagnose','check_env','verify_imagesr'].includes(action)){
        const state=await engine.request('runtime.get',{})
        model??=state.settings.model
        const descriptions:Record<string,string>={
          install_imagesr:t('创建或修复 ImageSR 的独立 Python 环境，首次需要下载 PyTorch 等依赖'),
          download_imagesr:t('下载 ImageSR W4A8 和 VAE（约 2.45 GB），已有目录会备份'),
          install_uv:t('安装或修复 uv 工具'),repair:t('创建或修复 {0} 的 Python 依赖',[model]),rebuild:t('备份并重建 {0} 的隔离环境',[model]),
          download:t('下载 {0} 模型权重，已有默认目录会备份',[model]),install_dlss:t('下载并安装 DLSS 5 运行时，已有默认目录会备份')}
        const env=state.models[model]
        const target=action==='install_imagesr'?state.imagesr.env_dir:action==='download_imagesr'?state.imagesr.default_dir:
          action==='download'?env.default_dir:action==='install_dlss'?state.default_engine:
          action==='install_uv'?join(state.root,'uv'):env.env_dir
        const note=(action==='repair'&&env.exists)||(action==='install_imagesr'&&state.imagesr.exists)
          ?t('修复会临时备份现有环境，请预留一份环境所需的空间。')+'\n':''
        const mirror=state.settings.mirror||t('uv 默认源')
        const github=state.settings.proxy?t('GitHub 加速站 {0}',[state.settings.proxy]):t('GitHub 直连')
        let source=t('普通依赖使用 {0}。托管 Python 优先南京大学镜像，PyTorch 优先上海交大镜像。',[mirror])
        if(action==='download_imagesr'||action==='download'&&model==='ben3'){
          source=t('优先从魔搭 ModelScope 下载。连接异常时依次尝试 HF 镜像和 Hugging Face，校验通过后启用。')
        }else if(action==='download')source=t('从魔搭 ModelScope 下载。')
        else if(action==='install_uv')source=t('优先使用 {0}，备用来源为 PyPI 和 GitHub。安装前校验 SHA-256。',[mirror])
        else if(action==='install_dlss')source=t('{0}，按已验证清单检查运行时文件。',[github])
        else if(action==='install_imagesr'){
          const device={
            auto:t('优先使用 GPU，显存不足时借助系统内存分层加载权重。仍无法使用 GPU 时改用 CPU。'),
            cuda:t('仅使用支持原生 BF16 的 NVIDIA 显卡，显存不足时借助系统内存分层加载权重。'),
            cpu:t('使用 CPU 和系统内存，无需独立显卡。')
          }[state.settings.device]
          source=device+'\n'+source+t('ImageSR 安装包优先从魔搭下载。')
        }
        else if(model!=='rmbg2')source+=t('模型代码使用 {0}。',[github])
        const buttons:Record<string,string>={
          install_imagesr:state.imagesr.exists?t('修复环境'):t('创建环境'),download_imagesr:t('下载模型'),
          install_uv:t('安装或修复 uv'),repair:env.exists?t('修复环境'):t('创建环境'),rebuild:t('备份并重建'),
          download:t('下载权重'),install_dlss:t('下载并安装'),
        }
        if(!await ask(win,descriptions[action]||t('环境维护'),t('目标目录 · {0}',[target])+'\n'+note+source+'\n'+
          t('请确认下载来源、许可与目标位置。'),buttons[action]||t('继续')))throw new HostIssueError({pfIssue:'cancelled',action:'maintenance'})
      }
      if(closing||closed)throw Error(t('工作台正在退出'))
      maintenance=await engine.request('runtime.start',{action,model})
      tray.refresh()
      return maintenance
    }
    if(method==='asset.info')grants.require((params as Requests['asset.info']).path,'assets')
    if(method==='preview.request'||method==='output.plan'){
      const p=params as Requests['output.plan']
      for(const path of externalFiles(p.options))grants.require(path,'assets')
      if(method==='output.plan'){
        const epoch=expirePlan()
        if(p.policy.mode==='custom'||p.policy.mode==='desktop')grants.require(p.policy.root_dir||'','output')
        const plan=await readPlan(engine,p)
        if(epoch!==planEpoch||closing)throw Error(t('输出计划已变更，请重新核对'))
        return pendingPlan=plan
      }
    }
    const result=await engine.request(method,params as Requests[typeof method])
    if(method==='import.remove')files.forget((params as Requests['import.remove']).entry_ids)
    if(method==='import.clear')files.forget()
    if(method==='runtime.get'&&maintenance&&(result as Responses['runtime.get']).job?.status!=='running'){
      maintenance=undefined
      tray.refresh()
    }
    if(method==='migration.latest'){
      const report=(result as Responses['migration.latest']).report
      if(report)grants.revealable.add(pathKey(report.backup))
    }
    if('resource_id' in result)resources(result as Responses['preview.request'])
    if(method==='workflow.replay')for(const e of (result as Responses['workflow.replay']).events){
      if(e.type==='committed'&&typeof e.payload.path==='string')grants.revealable.add(pathKey(e.payload.path))
    }
    if(method==='job.replay')for(const e of (result as Responses['job.replay']).events){
      if(e.type==='succeeded')for(const path of [e.payload.path,e.payload.matting_path])
        if(typeof path==='string')grants.revealable.add(pathKey(path))
    }
    return result
  })
  await win.loadFile(page)
  try{await agent.restore()}catch(error){log.write('desktop','ERROR','agent restore '+errorStack(error));console.error('PixelFlow Agent',describeError(error))}
}
