import {app,dialog,shell,type BrowserWindow} from 'electron'
import {release} from 'node:os'
import {extname,join} from 'node:path'
import {errorStack} from '../diagnostics.mts'
import type {DiagnosticAction,DiagnosticStatus} from '../host.mts'
import {ask} from './confirm.mts'
import {t} from './native-i18n.mts'
import type {DiagnosticStore} from './diagnostic-store.mts'

type Product={NAME:string,VERSION:string}

export function observeDesktop(log:DiagnosticStore,product:Product){
  log.write('desktop','INFO','start '+product.NAME+' '+product.VERSION+' electron='+process.versions.electron+
    ' platform='+process.platform+' '+release()+' '+process.arch+' packaged='+app.isPackaged)
  app.once('will-quit',()=>log.write('desktop','INFO','will-quit'))
  // 只观察异常，保留 Electron 自己的异常处理和退出行为。
  process.on('uncaughtExceptionMonitor',(error,origin)=>log.write('crash','ERROR',origin+' '+errorStack(error)))
  process.on('warning',warning=>log.write('desktop','WARN',errorStack(warning)))
  app.on('render-process-gone',(_,web,{reason,exitCode})=>{
    if(reason!=='clean-exit')log.write('crash','ERROR','renderer='+web.id+' reason='+reason+' exitCode='+exitCode)
  })
  app.on('child-process-gone',(_,{type,reason,exitCode})=>{
    if(reason!=='clean-exit')log.write('crash','ERROR','process='+type+' reason='+reason+' exitCode='+exitCode)
  })
  app.on('web-contents-created',(_,web)=>{
    const prefix='renderer='+web.id+' '
    web.on('preload-error',(_,_path,error)=>log.write('renderer','ERROR',prefix+'preload '+errorStack(error)))
    web.on('did-fail-load',(_,code,description,_url,main)=>{
      if(main&&code!==-3)log.write('renderer','ERROR',prefix+'load '+code+' '+description)
    })
    // 主窗口和独立看图窗共用 Electron 的错误通道，避免向页面开放写日志或指定路径的接口。
    let since=0,count=0
    web.on('console-message',({level,message,sourceId,lineNumber})=>{
      if(level!=='error')return
      const now=Date.now()
      if(now-since>=10000){since=now;count=0}
      if(++count===41)log.write('renderer','WARN',prefix+'console errors throttled')
      if(count>40)return
      const source=sourceId.startsWith('file:')?sourceId.split(/[?#]/,1)[0].split('/').pop():''
      log.write('renderer','ERROR',prefix+source+':'+lineNumber+' '+message)
    })
  })
}

export function diagnosticActions(win:BrowserWindow,log:DiagnosticStore,product:Product){
  let managing=false
  let exporting:Promise<DiagnosticStatus>|undefined
  async function manage(action:DiagnosticAction,enabled?:boolean):Promise<DiagnosticStatus>{
    if(action==='verbose'?typeof enabled!=='boolean':enabled!==undefined)throw Error(t('参数无效'))
    if(action==='status')return log.status()
    if(managing)throw Error(t('请等待当前任务完成'))
    managing=true
    try{
      const state=log.status()
      switch(action){
        case 'open': {
          const reason=await shell.openPath(state.directory)
          if(reason)throw Error(reason)
          return state
        }
        case 'verbose':
          log.setVerbose(enabled===true)
          log.write('desktop','INFO','verbose='+log.verbose)
          return log.status()
        case 'clear': {
          const backups=log.archiveSnapshot()
          if(!backups.size||!await ask(win,t('清理历史备份'),
            t('将删除 {0} 份旧日志备份。保留当前日志、任务历史和续跑记录。',[backups.size]),t('清理历史备份')))return log.status()
          const cleared=log.clearArchives(backups)
          log.write('desktop','INFO','cleared archives='+cleared)
          return {...log.status(),cleared}
        }
        case 'export': {
          const file=product.NAME+'-'+product.VERSION+'-diagnostics-'+new Date().toISOString().replace(/[:.]/g,'-')+'.zip'
          const {canceled,filePath}=await dialog.showSaveDialog(win,{title:t('导出诊断包'),
            defaultPath:join(app.getPath('desktop'),file),filters:[{name:'ZIP',extensions:['zip']}]})
          if(canceled||!filePath)return log.status()
          const conflict=()=>Error(t('请选择新的 ZIP 文件名，已有文件不会被覆盖。'))
          if(extname(filePath).toLowerCase()!=='.zip')throw conflict()
          const {electron,node,chrome}=process.versions
          try{
            const count=await log.exportZip(filePath,{product:product.NAME,version:product.VERSION,
              platform:process.platform,arch:process.arch,osRelease:release(),electron,node,chrome,packaged:String(app.isPackaged)})
            log.write('desktop','INFO','exported logs='+count)
          }catch(error){
            if((error as NodeJS.ErrnoException).code==='EEXIST')throw conflict()
            throw error
          }
          return {...log.status(),exported:filePath}
        }
        default:throw Error(t('参数无效'))
      }
    }finally{managing=false}
  }
  return {
    run(action:DiagnosticAction,enabled?:boolean){
      const pending=manage(action,enabled)
      if(action==='export'&&!exporting){
        exporting=pending
        const reset=()=>{exporting=undefined}
        void pending.then(reset,reset)
      }
      return pending
    },
    settle:()=>exporting?.catch(()=>{})
  }
}
