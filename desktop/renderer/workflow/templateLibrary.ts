import {shallowRef} from 'vue'
import {parseFlow} from '../domain/workflow'
import {packTemplate,ungrouped,type UserTemplate} from '../domain/workflowTemplate'
import {load,persist} from '../shared/browser'

type Library={groups:string[],entries:UserTemplate[]}
const storageKey='workflowTemplates.v1'
const groupName=(s:unknown)=>typeof s==='string'&&s.trim()&&s.length<=60?s.trim():ungrouped

// 打开模板库时系统桌面已初始化。旧流程只读迁移，保留原始记录供旧版本使用。
export function useLibrary(desktop:string){
 const saved=load<Library|null>(storageKey,null)
 const raw=saved===null?load<unknown>('flows.v1',[]):saved.entries
 const groups=new Set<string>([ungrouped])
 if(Array.isArray(saved?.groups))for(const g of saved.groups)groups.add(groupName(g))
 const entries:UserTemplate[]=[]
 let skipped=0
 if(Array.isArray(raw))for(const item of raw){
  try{
   const entry:UserTemplate=saved===null?packTemplate(parseFlow(item),ungrouped,desktop):
    {group:groupName(item.group),flow:parseFlow(item.flow),folders:item.folders}
   if(!Array.isArray(entry.folders)||entry.folders.some(f=>typeof f!=='string'))throw Error()
   if(!entry.flow.name.trim()||entries.some(e=>e.flow.name===entry.flow.name))throw Error()
   entries.push(entry)
   groups.add(entry.group)
  }catch{skipped++}
 }
 const data=shallowRef<Library>({entries,groups:[...groups]})
 function commit(next:Library){
  if(!persist(storageKey,next))return false
  data.value=next
  return true
 }
 function upsert(entry:UserTemplate,previous:string){
  const remaining=data.value.entries.filter(e=>e.flow.name!==previous)
  return commit({entries:[entry,...remaining],groups:[...new Set([...data.value.groups,entry.group])]})
 }
 function remove(name:string){
  return commit({...data.value,entries:data.value.entries.filter(e=>e.flow.name!==name)})
 }
 function setGroup(before:string,after:string){
  if(before===ungrouped)return false
  const groups=data.value.groups.filter(g=>g!==before)
  if(after&&!groups.includes(after))groups.push(after)
  const entries=data.value.entries.map(e=>e.group===before?{...e,group:after||ungrouped}:e)
  return commit({groups,entries})
 }
 return {data,upsert,remove,setGroup,skipped}
}
