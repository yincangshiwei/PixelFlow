import {ref,shallowRef,triggerRef,reactive,computed,watch} from 'vue'
import {feature,mode,stage,compare} from '../workspace/editor'
import {items,reveal,duplicates} from '../workspace/materials'
import type {Feature} from '../domain/catalog'
import type {FileTool} from '../fileTools/session'
import {pages} from '../workspace/tools'
import {confirmAction,popup,inform} from '../shared/browser'
import {workflowOpen,workflowRunning} from '../workflow/session'
import {previewKey,filePage} from '../workspace/navigation'
import {safeText} from '../../diagnostics.mts'
import {nodeTitle} from '../../engine-text.mts'
import {logSearch} from '../../history-text.mts'
import {t} from '../i18n'

export const levels={info:'信息',ok:'成功',warn:'警告',error:'错误'}
type Level=keyof typeof levels
type Area=Feature|FileTool|'workflow'
type LogNode={id:string,label:string}
export type LogText=string|(()=>string)
export type Entry={n:number,time:string,level:Level,text:LogText,item?:string,detail:LogText,job:string,f:Area,node?:LogNode}
const area=computed<Area>(()=>workflowOpen.value?'workflow':(filePage.value?.id as FileTool|undefined)??feature.value)
export const areaName=(f:Area)=>f==='workflow'?'工作流':pages[f].name
const history=shallowRef<Entry[]>([])
const timestamp=new Intl.DateTimeFormat('zh-CN',{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})
export const maintenanceArchive=ref(false)
export const logsCollapsed=ref(false)
const defaults=()=>({level:'all',search:'',follow:true,historyMode:false,job:'',node:''})
type Filters=ReturnType<typeof defaults>
export const dockFilters=reactive(defaults())
// Only the workflow dialog has its own filters. Ordinary tools keep the shared view.
const workflowFilters=reactive(defaults())
export const detailFilters=computed(()=>workflowOpen.value?workflowFilters:dockFilters)
const cleared=ref<Partial<Record<Area,number>>>({})
let seq=0
export function log(level:Level,text:LogText,detail:LogText='',item?:string,job='',f:Area=area.value,node?:LogNode,time?:string){
  // 完整任务记录在磁盘，窗口只保留最近的会话行。
  if(history.value.length>=5000)history.value.splice(0,500)
  history.value.push({n:++seq,time:timestamp.format(new Date(time??Date.now())),
    level,text:typeof text==='string'?safeText(text):text,detail:typeof detail==='string'?safeText(detail):detail,item,job:safeText(job),f,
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
    if(r.f==='workflow'&&r.node&&(!job||r.job===job))choices.set(r.node.id,nodeTitle(r.node.label,t))
  }
  return choices
})
export function selectJob(job:string){
  const filters=detailFilters.value
  filters.job=job
  if(filters.node&&!logNodes.value.has(filters.node))filters.node=''
}
function predicate({search,job,node,level}:Filters){
  const match=logSearch(search)
  return (row:Entry)=>{
    if(job&&row.job!==job)return false
    if(node&&(row.f!=='workflow'||row.node?.id!==node))return false
    if(level!=='all'&&row.level!==level)return false
    return !match||match(line(row))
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
// Keep the filter value stable across language changes. Only presentation shortens IDs.
export function jobName(key:string){
  const [kind,id,part]=key.split(':')
  if(kind==='workflow'&&id&&part)return t('流程 {0} · 第 {1} 轮',[id.slice(0,8),part])
  if(kind==='batch'&&id&&part)return t('批次 {0} / {1}',[id.slice(0,8),part.slice(0,8)])
  if(kind==='runtime'&&id)return t('配置-')+id.slice(0,8)
  return key
}
export const entryText=(r:Entry)=>typeof r.text==='string'?r.text:safeText(r.text())
export const entryDetail=(r:Entry)=>typeof r.detail==='string'?r.detail:safeText(r.detail())
export const line=(r:Entry)=>[r.time,t(areaName(r.f)),jobName(r.job),t(levels[r.level]),entryText(r),entryDetail(r)].filter(Boolean).join('  ')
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
export async function clearView(){
  const origin=area.value,until=seq
  const action=origin==='workflow'?t('清空流程视图'):t('清空当前')
  if(!await confirmAction(t('处理日志'),t('清空当前功能日志视图？本次会话的历史记录仍可查看。'),action))return
  if(origin!==area.value||popup.value!=='logs')return
  cleared.value[origin]=until
  allLogs()
}
log('info',()=>t('工作区已就绪'))
watch(area,f=>{
  allLogs()
  log('info',()=>f==='workflow'?t('已进入工作流'):t('切换至{0} · 已恢复本功能参数',[t(pages[f].name)]))
})
