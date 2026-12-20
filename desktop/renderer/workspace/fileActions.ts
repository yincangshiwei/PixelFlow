import {computed,shallowRef,watch} from 'vue'
import {FilePenLine,FolderInput,Files,Trash2,Undo2,TextCursorInput} from '@lucide/vue'
import type {FileRequest,FileReply} from '../../host.mts'
import {full,type Item} from '../domain/catalog'
import {inform,message,popup} from '../shared/browser'
import {t} from '../i18n'
import {running} from '../jobs/run'
import {fileBusy as toolBusy,filePage} from './navigation'
import {importing} from './imports'
import {editingSingle,hasDraft,singleBusy,singleMode} from './mode'
import {applyFileChanges,items,itemFromPath,sourceIds} from './materials'

export const fileTitles={
  rename:'重命名原文件',copy:'复制文件到…',move:'移动原文件到…',trash:'删除原文件',
  properties:'文件属性',output:'指定输出文件名',undo:'撤销上次改名或移动',mkdir:'新建文件夹',
}
export type Operation=keyof typeof fileTitles
export type Request={action:Operation,source:Item[],parent?:string}
export const operation=shallowRef<Request>()
export const fileBusy=computed(()=>toolBusy.value||running.value||singleBusy.value||editingSingle.value||importing.value)
const previous=shallowRef<FileRequest[]>([])
export const undoRows=computed(()=>singleMode.value&&previous.value.length>1?[]:
  previous.value.filter(row=>sourceIds.value.has(row.entry_id)))
export async function showFile(path:string){
  try{await window.pixelHost.reveal(path)}catch(error){inform(message(error))}
}
export function manage(action:Operation,source:Item[]){
  if(fileBusy.value||(!source.length&&action!=='undo'))return
  if(action==='rename'&&source.length===1&&source[0].origin)
    return inform(t('临时素材仅可复制、另存或移出列表'))
  if(action==='undo'){
    const ids=new Set(undoRows.value.map(row=>row.entry_id))
    source=items.value.filter(it=>ids.has(it.id))
    if(!source.length)return inform(t('该素材已移出列表'))
  }
  if(['rename','move','trash','undo'].includes(action)&&source.some(it=>hasDraft(it.id)))
    return inform(t('请先保存或放弃未保存的单图编辑，再修改原文件。'))
  operation.value={action,source}
  popup.value='files'
}
let finishFolder:((path?:string)=>void)|undefined
export function folderCreated(path:string){
  finishFolder?.(path)
  popup.value=''
}
watch(popup,value=>{
  if(value!=='files'){
    finishFolder?.()
    finishFolder=undefined
    operation.value=undefined
  }
},{flush:'sync'})
export async function newFolder(dir:string):Promise<string|undefined>{
  if(!dir||fileBusy.value||popup.value)return
  operation.value={action:'mkdir',source:[],parent:dir}
  popup.value='files'
  return new Promise(resolve=>{finishFolder=resolve})
}
export function fileMenu(source:Item[],batch=false){
  const disabled=fileBusy.value||!source.length
  const temporary=!batch&&!!source[0]?.origin
  const locked=disabled||temporary
  return [
    {label:batch?'批量重命名原文件':fileTitles.rename,icon:FilePenLine,divider:true,disabled:locked,hint:batch?'':'F2',run:()=>manage('rename',source)},
    ...(filePage.value?[]:[{label:fileTitles.output,icon:TextCursorInput,disabled,run:()=>manage('output',source)}]),
    {label:fileTitles.copy,icon:Files,disabled,run:()=>manage('copy',source)},
    {label:fileTitles.move,icon:FolderInput,disabled:locked,run:()=>manage('move',source)},
    ...(undoRows.value.length?[{label:fileTitles.undo,icon:Undo2,disabled:fileBusy.value,run:()=>manage('undo',source)}]:[]),
    {label:fileTitles.trash,icon:Trash2,disabled:locked,danger:true,run:()=>manage('trash',source)},
  ]
}

export function acceptChanges(action:Operation,requests:FileRequest[],reply:FileReply){
  if(!reply.collection)return
  const sources=new Map(items.value.map(it=>[it.id,it]))
  const changes=new Map<string,Item|null>()
  const reverse:FileRequest[]=[]
  for(const {index,done} of reply.rows){
    if(!done||done.warning)continue
    const row=requests[index],id=row.entry_id
    if(action==='trash'){changes.set(id,null);continue}
    const item=sources.get(id)
    if(!item)continue
    const updated={...item,...itemFromPath(id,done.path,done.source_version),
      rel:(done.relative_path??'').split('/').slice(0,-1).join('/')}
    changes.set(id,updated)
    reverse.push({entry_id:id,action:'move',path:done.path,source_version:done.source_version,destination:full(item)})
  }
  if(action==='undo'||action==='trash')previous.value=previous.value.filter(row=>!changes.has(row.entry_id))
  else if(reverse.length)previous.value=reverse.reverse()
  applyFileChanges(reply.collection,changes)
}
