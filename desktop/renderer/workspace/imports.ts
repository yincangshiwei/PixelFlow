import {ref} from 'vue'
import type {ImportResult,Pick} from '../../host.mts'
import {append,duplicates} from './materials'
import {running} from '../jobs/run'
import {workflowRunning} from '../workflow/session'
import {log} from '../jobs/logs'
import {inform,message,popup} from '../shared/browser'
import {stage,recalculate} from './editor'
import {plannedPage,fileBusy,filePage} from './navigation'
import {importOrigin} from '../../engine-text.mts'
import {diagnostic,t} from '../i18n'
import {editingSingle,singleBusy} from './mode'

export const importing=ref(false)
export const importLocked=()=>!!(editingSingle.value||singleBusy.value||running.value||workflowRunning.value||importing.value||popup.value||plannedPage.value||fileBusy.value)
async function receive(get:()=>Promise<ImportResult>){
  if(importLocked())return
  importing.value=true
  try{
    const {entries,skipped,collection}=await get()
    append(entries,collection)
    // 引擎在导入开始时作废旧计划，即便所有输入都重复或被跳过。
    if(!entries.length&&skipped.length)recalculate()
    if(filePage.value)stage.value='source'
    else if(entries.length&&stage.value==='results')stage.value='draft'
    if(entries.length||skipped.length){
      const added=entries.length,ignored=skipped.length
      const summary=()=>ignored?t('添加 {0} 张素材 · 跳过 {1} 项',[added,ignored]):t('添加 {0} 张素材',[added])
      const origins=entries.flatMap(({origin,path})=>origin?[{origin,path}]:[])
      log(ignored?'warn':'info',summary,()=>[...origins.map(e=>importOrigin(e.origin,t)+' → '+e.path),...skipped.map(s=>
        importOrigin(s.path,t)+' · '+(s.reason==='已导入'?t(s.reason,[],'duplicate'):diagnostic(s.reason)))].join('\n'))
      if(duplicates.value.size)log('warn',()=>t('存在同名图片，请核对清单'),[...duplicates.value].join('、'))
      inform(summary())
    }
  }catch(error){recalculate();inform(message(error));log('error',()=>t('素材导入失败'),()=>message(error))}
  finally{importing.value=false}
}
export function choose(kind:Pick){return receive(()=>window.pixelHost.importDialog(kind))}
export function picked(e:Event){
  const el=e.target as HTMLInputElement
  const files=Array.from(el.files??[])
  el.value=''
  if(files.length)return receive(()=>window.pixelHost.importFiles(files))
}
export function receiveTransfer(data:DataTransfer,paste=false){
  const files=Array.from(data.files).filter(f=>window.pixelHost.filePath(f))
  return receive(()=>paste?window.pixelHost.pasteFiles(files):window.pixelHost.importFiles(files))
}
