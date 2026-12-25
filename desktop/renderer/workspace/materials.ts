import {ref,computed,reactive,shallowRef} from 'vue'
import {full,type Item,type Status} from '../domain/catalog'
import {pathKey} from '../domain/plan'
import {directory} from './mode'
import {inform,message} from '../shared/browser'
import type {Collection,Entry} from '../../../contracts/responses.mts'

export const items=ref<Item[]>([])
export const active=ref('')
const byId=computed(()=>new Map(items.value.map(item=>[item.id,item])))
export const itemById=(id:string)=>byId.value.get(id)
const byPath=computed(()=>new Map(items.value.map(item=>[pathKey(full(item)),item])))
export const current=computed(()=>byId.value.get(active.value))
export function acceptWrittenSource(path:string,version:string){
  const item=byPath.value.get(pathKey(path))
  if(!item||!version||item.version===version)return
  item.version=version
  item.w=item.h=0
  item.problem=item.previewWarning=''
  item.resultSize=undefined
}
// 批量变更一次提交，避免每勾一张都同步重算输出计划和工作流。
export const checked=shallowRef<ReadonlySet<string>>(new Set())
export const sourceIds=computed<ReadonlySet<string>>(()=>new Set(items.value.map(x=>x.id)))
export const selected=computed(()=>{
  const ids=checked.value
  if(!ids.size)return []
  if(ids.size===items.value.length)return items.value
  return items.value.filter(x=>ids.has(x.id))
})
let snapshot:Collection|undefined
export function applyFileChanges(collection:Collection,changes:Map<string,Item|null>){
  snapshot=collection
  const keep=(id:string)=>changes.get(id)!==null
  items.value=items.value.filter(it=>keep(it.id)).map(it=>changes.get(it.id)??it)
  checked.value=new Set([...checked.value].filter(keep))
  if(!keep(active.value))active.value=items.value[0]?.id||''
}
export function entryScope(rows:Item[]){
  if(!rows.length)return {}
  if(rows===items.value&&snapshot?.count===rows.length)return {all_entries:snapshot.id}
  return {entry_ids:rows.map(x=>x.id)}
}
export const query=ref('')
export const filter=ref('all')
export const statuses=reactive<Record<string,Status>>({})
export const errors=reactive<Record<string,string>>({})
export const overLimit=reactive(new Set<string>())
export const duplicates=computed(()=>{
  const seen=new Set<string>(), dupe=new Set<string>()
  items.value.forEach(x=>{const key=x.name.toLowerCase();if(seen.has(key))dupe.add(key);seen.add(key)})
  return dupe
})
export const isDupe=(it:Item)=>duplicates.value.has(it.name.toLowerCase())
export const matches=(x:Item,extra='',selectionId=x.id,selection=checked.value)=>(full(x)+' '+(x.origin||'')+' '+extra).toLowerCase().includes(query.value.trim().toLowerCase())&&(
  filter.value==='all'||(filter.value==='overLimit'?overLimit.has(x.id):filter.value==='dupe'?isDupe(x):filter.value==='selected'?selection.has(selectionId):(statuses[x.id]||'waiting')===filter.value)
)
export function reveal(id:string){
  directory.value=''
  if(!items.value.some(x=>x.id===id))return inform('该素材已移出列表')
  if(!items.value.some(x=>x.id===id&&matches(x))){query.value='';filter.value='all'}
  active.value=id
}
export async function remove(ids:string[]){
  const drop=new Set(ids)
  try{snapshot=(await window.pixelHost.engine['import.remove']({entry_ids:ids})).collection}
  catch(error){inform(message(error));return false}
  checked.value=new Set([...checked.value].filter(id=>!drop.has(id)))
  items.value=items.value.filter(it=>!drop.has(it.id))
  if(drop.has(active.value))active.value=items.value[0]?.id||''
  filter.value='all';query.value=''
  return true
}

export function itemFromPath(id:string,path:string,version?:string):Item{
  const index=Math.max(path.lastIndexOf('/'),path.lastIndexOf('\\'))
  const dir=path.slice(0,index===0||index===2&&path[1]===':'?index+1:index)
  return {id,dir,name:path.slice(index+1),version,w:0,h:0,rel:''}
}

export function append(entries:Entry[],collection?:Collection){
  if(!entries.length)return
  directory.value=''
  const imported=entries.map(entry=>({
    ...itemFromPath(entry.entry_id,entry.path,entry.source_version),
    rel:(entry.relative_path??'').split('/').slice(0,-1).join('/'),
    origin:entry.origin,
  }))
  snapshot=collection
  items.value=[...items.value,...imported]
  query.value='';filter.value='all';active.value=imported[0].id
}
export async function refresh(item:Item){
  try{
    const {versions}=await window.pixelHost.engine['import.refresh']({entry_ids:[item.id]})
    item.version=versions[item.id];item.problem='';item.w=item.h=0;item.resultSize=undefined
  }catch(error){inform(message(error))}
}
