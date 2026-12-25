import {ref} from 'vue'
import type {ImportResult,Pick} from '../../host.mts'
import {append,duplicates} from './materials'
import {running} from '../jobs/run'
import {workflowRunning} from '../workflow/session'
import {log} from '../jobs/logs'
import {inform,message,popup} from '../shared/browser'
import {stage,recalculate} from './editor'
import {plannedPage,fileBusy} from './navigation'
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
    if(entries.length)stage.value='source'
    append(entries,collection)
    // 引擎在导入开始时作废旧计划，即便所有输入都重复或被跳过。
    if(!entries.length&&skipped.length)recalculate()
    if(entries.length||skipped.length){
      const added=entries.length,ignored=skipped.length
      const summary=()=>ignored?t('添加 {0} 张素材 · 跳过 {1} 项',[added,ignored]):t('添加 {0} 张素材',[added])
      const origins=entries.flatMap(({origin,path})=>origin?[{origin,path}]:[])
      const reason=(value:string)=>value==='已导入'?t(value,[],'duplicate'):diagnostic(value)
      log(ignored?'warn':'info',summary,()=>[...origins.map(e=>importOrigin(e.origin,t)+' → '+e.path),...skipped.map(s=>
        (s.path?importOrigin(s.path,t)+' · ':'')+reason(s.reason))].join('\n'))
      if(duplicates.value.size)log('warn',()=>t('存在同名图片，请核对清单'),[...duplicates.value].join('、'))
      const failedShortcut=!added&&ignored===1&&/\.lnk$/i.test(skipped[0].path)
      inform(failedShortcut?summary()+' · '+reason(skipped[0].reason):summary())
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
  if(paste)return receive(()=>window.pixelHost.pasteFiles(Array.from(data.files).filter(file=>window.pixelHost.filePath(file))))
  return receive(async()=>{
    // drop 结束后 DataTransfer 会失效。先从两种列表取出本机文件和目录，
    // 再将目录本身交给引擎，保留导入根目录、相对路径和链接目标检查。
    const items=Array.from(data.items).filter(item=>item.kind==='file').map(item=>item.getAsFile())
    const unreadable='无法读取拖入的本机路径，请使用“添加文件”或“文件夹”'
    const files=new Map<string,File>()
    const skipped:ImportResult['skipped']=[]
    for(const file of [...items,...data.files]){
      const path=file&&window.pixelHost.filePath(file)
      if(path&&file)files.set(path,file)
      else skipped.push({path:file?.name||'',reason:unreadable})
    }
    if(!files.size)throw Error(unreadable)
    // 同一条目常同时出现于 items 和 files，也可能只有其中一个列表能提供路径。
    const missing=Math.max(0,Math.max(items.length,data.files.length)-files.size)
    const result=await window.pixelHost.importFiles([...files.values()])
    return missing?{...result,skipped:[...result.skipped,...skipped.slice(0,missing)]}:result
  })
}
