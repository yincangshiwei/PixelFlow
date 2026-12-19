import {shallowRef} from 'vue'
import {parseFlow} from '../domain/workflow'
import {packTemplate,templateDescription,ungrouped,type UserTemplate} from '../domain/workflowTemplate'
import {inform} from '../shared/browser'

type Library={groups:string[],entries:UserTemplate[]}
const storageKey='pf.desktop.v1.workflowTemplates.v1'
const legacyKey='pf.desktop.v1.flows.v1'
const groupName=(s:unknown)=>typeof s==='string'&&s.trim()&&s.length<=60?s.trim():ungrouped

// 保留原始字符串用于并发检查和无损备份，区分未创建、无法读取和损坏的库。
function snapshot(){
 try{
  const raw=localStorage.getItem(storageKey)
  return raw===null?{legacy:true,raw:localStorage.getItem(legacyKey)}:{legacy:false,raw}
 }catch{return undefined}
}

// 同一工作台的模板弹窗和 Agent 共用一个响应式快照，写入成功后一起更新。
let current:ReturnType<typeof createLibrary>|undefined
export function useLibrary(desktop:string){
 if(!current||current.desktop!==desktop)current=createLibrary(desktop)
 current.refresh()
 return current
}
// 打开模板库时系统桌面已初始化。旧流程只读迁移，保留原始记录供旧版本使用。
function readLibrary(desktop:string,source:ReturnType<typeof snapshot>){
 const groups=new Set<string>([ungrouped])
 const entries:UserTemplate[]=[]
 let skipped=0,damaged=false
 let raw:unknown=[]
 if(source&&source.raw!==null){
  try{
   const saved=JSON.parse(source.raw)
   raw=source.legacy?saved:saved?.entries
   if(!source.legacy){
    if(Array.isArray(saved?.groups))for(const g of saved.groups)groups.add(groupName(g))
    else damaged=true
   }
  }catch{raw=null}
 }
 if(!Array.isArray(raw))skipped++
 else for(const item of raw){
  try{
   let description=''
   if(!source?.legacy)try{description=templateDescription(item.description)}catch{damaged=true}
   const entry:UserTemplate=source?.legacy?packTemplate(parseFlow(item),ungrouped,desktop):
    {group:groupName(item.group),description,flow:parseFlow(item.flow),folders:item.folders}
   if(!Array.isArray(entry.folders)||entry.folders.some(f=>typeof f!=='string'))throw Error()
   if(!entry.flow.name.trim()||entries.some(e=>e.flow.name===entry.flow.name))throw Error()
   entries.push(entry)
   groups.add(entry.group)
  }catch{skipped++}
 }
 return {library:{entries,groups:[...groups]},skipped,backup:!source?.legacy&&(damaged||skipped>0)}
}
function createLibrary(desktop:string){
 const data=shallowRef<Library>({entries:[],groups:[]}),skipped=shallowRef(0)
 let source:ReturnType<typeof snapshot>,needsBackup=false,backupKey=''
 function refresh(){
  const latest=snapshot()
  if(source&&latest&&source.legacy===latest.legacy&&source.raw===latest.raw)return false
  const decoded=readLibrary(desktop,latest)
  source=latest
  needsBackup=decoded.backup
  backupKey=''
  skipped.value=decoded.skipped
  data.value=decoded.library
  return true
 }
 function commit(next:Library){
  try{
   if(refresh()){
    inform(source?'此模板已更新。请重新打开后再保存，或另存为新模板。':'模板保存失败，请检查本地存储。')
    return false
   }
   if(needsBackup&&source&&source.raw!==null){
    // 备份必须能原样读回。空间不足或写入失败时，原库保持不变。
    if(!backupKey){
     backupKey=storageKey+'.backup.'+crypto.randomUUID()
     if(localStorage.getItem(backupKey)!==null)throw Error()
    }
    if(localStorage.getItem(backupKey)===null)localStorage.setItem(backupKey,source.raw)
    if(localStorage.getItem(backupKey)!==source.raw||refresh())throw Error()
   }
   const raw=JSON.stringify(next)
   localStorage.setItem(storageKey,raw)
   source={raw,legacy:false}
   needsBackup=false
   skipped.value=0
   data.value=next
   return true
  }catch{inform('模板保存失败，请检查本地存储。');return false}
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
 return {desktop,refresh,data,upsert,remove,setGroup,skipped}
}
