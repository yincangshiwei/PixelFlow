import {ref,shallowRef,triggerRef,reactive,computed,watch} from 'vue'
import {feature,mode,stage,compare} from '../workspace/editor'
import {items,reveal,duplicates} from '../workspace/materials'
import {catalog,type Feature} from '../domain/catalog'
import {popup,inform} from '../shared/browser'
import {workflowOpen,workflowRunning} from '../workflow/session'
import {previewKey} from '../workspace/navigation'
import {safeText} from '../../diagnostics.mts'

export const levels={info:'信息',ok:'成功',warn:'警告',error:'错误'}
type Level=keyof typeof levels
type Area=Feature|'workflow'
type LogNode={id:string,label:string}
export type Entry={n:number,time:string,level:Level,text:string,item?:string,detail:string,job:string,f:Area,node?:LogNode}
const area=computed<Area>(()=>workflowOpen.value?'workflow':feature.value)
export const areaName=(f:Area)=>f==='workflow'?'工作流':catalog[f].name
const history=shallowRef<Entry[]>([])
const timestamp=new Intl.DateTimeFormat('zh-CN',{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})
export const maintenanceArchive=ref(false)
const defaults=()=>({level:'all',search:'',follow:true,historyMode:false,job:'',node:''})
type Filters=ReturnType<typeof defaults>
export const dockFilters=reactive(defaults())
// Only the workflow dialog has its own filters. Ordinary tools keep the shared view.
const workflowFilters=reactive(defaults())
export const detailFilters=computed(()=>workflowOpen.value?workflowFilters:dockFilters)
const cleared=ref<Partial<Record<Area,number>>>({})
let seq=0
export function log(level:Level,text:string,detail='',item?:string,job='',f:Area=area.value,node?:LogNode,time?:string){
  // 完整任务记录在磁盘，窗口只保留最近的会话行。
  if(history.value.length>=5000)history.value.splice(0,500)
  history.value.push({n:++seq,time:timestamp.format(new Date(time??Date.now())),
    level,text:safeText(text),detail:safeText(detail),item,job:safeText(job),f,
    node:node&&{...node,label:safeText(node.label)}})
  triggerRef(history)
}
export function allLogs(){
  Object.assign(dockFilters,defaults())
  Object.assign(workflowFilters,defaults())
}
export function openLogs(){
  if(workflowOpen.value)Object.assign(workflowFilters,dockFilters)
  popup.value='logs'
}
export function openMaintenanceLogs(){
  maintenanceArchive.value=true
  openLogs()
}
export function openNodeLogs(id:string,job=''){
  Object.assign(workflowFilters,defaults(),{node:id,job})
  popup.value='logs'
}
export function toggleHistory(){
  const filters=detailFilters.value
  Object.assign(filters,defaults(),{historyMode:!filters.historyMode})
}
const currentRows=computed(()=>history.value.filter(r=>r.f===area.value&&r.n>(cleared.value[r.f]||0)))
const scope=(filters:Filters)=>filters.historyMode?history.value.slice():currentRows.value
const detailScope=computed(()=>scope(detailFilters.value))
export const jobs=computed(()=>[...new Set(detailScope.value.map(x=>x.job).filter(Boolean))].reverse())
export const logNodes=computed(()=>{
  const choices=new Map<string,string>()
  const {job}=workflowFilters
  for(const r of detailScope.value){
    if(r.f==='workflow'&&r.node&&(!job||r.job===job))choices.set(r.node.id,r.node.label)
  }
  return choices
})
export function selectJob(job:string){
  const filters=detailFilters.value
  filters.job=job
  if(filters.node&&!logNodes.value.has(filters.node))filters.node=''
}
function predicate({search,job,node,level}:Filters){
  const term=search.trim().toLowerCase()
  return (row:Entry)=>{
    if(job&&row.job!==job)return false
    if(node&&(row.f!=='workflow'||row.node?.id!==node))return false
    if(level!=='all'&&row.level!==level)return false
    return !term||line(row).toLowerCase().includes(term)
  }
}
// 常驻区从尾部取数，打开完整日志时才对整个会话过滤、分页。
export const brief=computed(()=>{
  const match=predicate(dockFilters),rows=history.value,tail:Entry[]=[]
  const current=area.value,cutoff=cleared.value[current]??0,all=dockFilters.historyMode
  for(let i=rows.length-1;i>=0&&tail.length<180;i--){
    const row=rows[i]
    if(!all&&row.n<=cutoff)break
    if((all||row.f===current)&&match(row))tail.push(row)
  }
  return tail.reverse()
})
export const detailRows=computed(()=>detailScope.value.filter(predicate(detailFilters.value)))
export const line=(r:Entry)=>[r.time,areaName(r.f),r.job,levels[r.level],r.text,r.detail].filter(Boolean).join('  ')
export function locate(r:Pick<Entry,'item'>){
  if(!r.item)return
  if(workflowRunning.value)return inform('等待流程完成后再定位素材')
  workflowOpen.value=false
  if(!items.value.some(x=>x.id===r.item))return inform('该素材已移出本次列表')
  previewKey.value=''
  // A historical log can belong to a different feature or an earlier batch.
  stage.value='source';compare.value=false
  reveal(r.item)
  mode.value='single'
  popup.value=''
}
export function clearView(){
  if(!confirm('清空当前功能日志视图？本次会话的历史记录仍可查看。'))return
  cleared.value[area.value]=seq
  allLogs()
}
log('info','工作区已就绪')
watch(area,f=>{allLogs();log('info',f==='workflow'?'已进入工作流':'切换至'+catalog[f].name+' · 已恢复本功能参数')})
