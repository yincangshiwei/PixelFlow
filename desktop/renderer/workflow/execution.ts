import {computed,reactive,ref,shallowRef,watch} from 'vue'
import {nodeLabel,parseFlow,collectFlowErrors,formatFlowError,type FlowError} from '../domain/workflow'
import {isHostIssue,wasCancelled,type HostIssue} from '../../host-issue.mts'
import {clone} from '../domain/catalog'
import {epoch,policy,ready} from '../workspace/editor'
import {items,checked,selected,entryScope,acceptWrittenSource} from '../workspace/materials'
import {inform,load,message,rawMessage,persist,popup} from '../shared/browser'
import {log,allLogs,type LogText} from '../jobs/logs'
import {workflowOpen,workflowRunning,nodePanelHidden} from './session'
import {graph,revealNode,selectedId,loadFlow,validFields} from './document'
import {diagnostic,t} from '../i18n'
import {nodeTitle,stepSummary,workflowInput} from '../../engine-text.mts'
import type {WorkflowEvent,WorkflowJob,WorkflowPlan,WorkflowSummary} from '../../../contracts/responses.mts'

const host=window.pixelHost,api=host.engine
export const limits=[1,2,3,4,6,8]
const preference=load('concurrentNodes',3)
export const limit=ref<number>(limits.includes(preference)?preference:3)
watch(limit,n=>persist('concurrentNodes',n))

export const stateNames={idle:'待运行',waiting:'等待中',running:'运行中',done:'已完成',failed:'失败',blocked:'已阻塞',cancelled:'已取消'}
type State=keyof typeof stateNames
type Status={state:State,detail:string,origin?:string,params?:unknown[],display?:'source'|'summary'|'running'|'message'}
export const states=reactive(new Map<string,Status>())
export const stateOf=(id:string)=>states.get(id)?.state??'idle'
const byState=(state:State)=>computed(()=>[...states.keys()].filter(id=>stateOf(id)===state))
export const completed=byState('done'),failed=byState('failed'),active=byState('running'),blocked=byState('blocked')
const result=shallowRef<string|{status:string,count:unknown}|{message:string}>('')
export const outcome=computed(()=>{
 const value=result.value
 if(typeof value==='string')return diagnostic(value)
 return 'message' in value?t(value.message):t('{0} · 已写出 {1} 个文件',[t(value.status),value.count])
})
export const lastJob=ref('')
export const currentRun=shallowRef<WorkflowJob>()
export const receipt=reactive(new Map<string,{version:string,pages:number}>())
export const runs=shallowRef<WorkflowSummary[]>([])
export const canRetry=ref(false)
export const planning=ref(false)
const prepared=shallowRef<WorkflowPlan>()
const errors=shallowRef<(string|FlowError|HostIssue)[]>([])
export const preview=computed(()=>({
 errors:planning.value?[t('正在核对文件、依赖和目标…')]:errors.value.map(error=>
   typeof error==='string'?diagnostic(error):isHostIssue(error)?message(error):formatFlowError(error,t)),
 outputs:prepared.value?.outputs??[],steps:prepared.value?.steps??[],
}))
export const needsPermission=computed(()=>errors.value.some(error=>isHostIssue(error)&&error.pfIssue==='workflowPermission'))
export const canStart=computed(()=>!currentRun.value&&!planning.value&&!!prepared.value&&!errors.value.length)
const labels=computed(()=>new Map(graph.value.nodes.map(n=>[n.id,nodeLabel(graph.value,n)])))
export function locateFailure(id=failed.value[(failed.value.indexOf(selectedId.value)+1)%failed.value.length]){
 if(!id)return
 nodePanelHidden.value=false
 revealNode(id)
}

let revision=0,sequence=0,timer=0
let inFlight:Promise<WorkflowPlan>|undefined
let restoring=false,reviewing=false,launching=false,stopping=false,buffer:WorkflowEvent[]=[]
let previousIssue=''
function report(title:string,err:unknown){
 const reason=message(err)
 log(wasCancelled(err)?'info':'error',()=>t(title)+' · '+message(err),'',undefined,'','workflow')
 inform(reason)
}
const signature=computed(()=>JSON.stringify({
 hasName:!!graph.value.name.trim(),limit:limit.value,desktop:policy.desktop,
 nodes:graph.value.nodes.map(({id,kind,params,output})=>({id,kind,params,output})),
 edges:graph.value.edges,
}))
function clear(){
 sequence=0
 currentRun.value=undefined
 receipt.clear();states.clear()
 result.value='';lastJob.value='';canRetry.value=false
}
export function refreshPlan(){
 if(workflowRunning.value||restoring)return
 clearTimeout(timer)
 const token=++revision
 clear()
 prepared.value=undefined
 planning.value=false
 if(!ready.value||!workflowOpen.value)return
 errors.value=collectFlowErrors(graph.value)
 if(errors.value.length)return
 planning.value=true
 timer=window.setTimeout(async()=>{
  let request:Promise<WorkflowPlan>|undefined
  try{
   // 同时至多一次预检。在途请求完成后只发送最后一次修改。
   if(inFlight)await inFlight.catch(()=>undefined)
   if(token!==revision||!workflowOpen.value)return
   const selection=selected.value===items.value?{selected_all:true}:
     selected.value.length?{selected_ids:selected.value.map(i=>i.id)}:{}
   request=inFlight=api['workflow.plan']({
    flow:clone(graph.value),desktop:policy.desktop,concurrency:limit.value,
    ...entryScope(items.value),...selection,
   })
   const result=await request
   if(token===revision){prepared.value=result;errors.value=[];previousIssue=''}
  }catch(e){
   if(token!==revision)return
   const problem=isHostIssue(e)?e:rawMessage(e)
   const reason=JSON.stringify(problem)
   errors.value=[problem]
   if(previousIssue!==reason)log('error',()=>t('工作流清单核对失败 · ')+message(problem),'',undefined,'','workflow')
   previousIssue=reason
  }
  finally{
   if(inFlight===request)inFlight=undefined
   if(token===revision)planning.value=false
  }
 },280)
}
// 增删素材会替换列表，手动刷新原图会更新 epoch。工作流写回只更新单项版本，
// 不在每张提交后遍历全部素材，也不清除本轮状态。
watch([signature,graph,items,checked],refreshPlan,{flush:'sync'})
watch([workflowOpen,ready,epoch],()=>{
 if(!currentRun.value)refreshPlan()
})
export async function authorize(){
 try{if(await host.allowWorkflow(clone(graph.value)))refreshPlan()}
 catch(e){report('工作流授权失败',e)}
}
export const workflowSource=(source:string)=>workflowInput(source,t)
export function statusDetail(status:Status){
 switch(status.display){
  case 'source':return workflowSource(status.detail)
  case 'summary':return stepSummary(status.detail,t)
  case 'running':return t('运行中 · {0}',[stepSummary(status.detail,t)])
  case 'message':return t(status.detail,status.params)
  default:return diagnostic(status.detail)
 }
}
const jobKey=(job:WorkflowJob)=>'workflow:'+job.run_id+':'+job.attempt
const loggedSequence=new Map<string,number>()
function apply(e:WorkflowEvent,replay=false){
 if(e.run_id!==currentRun.value?.run_id||e.seq<=sequence)return
 sequence=e.seq
 const p=e.payload,id=e.node_id??'',label=labels.value.get(id)??String(p.node_label||id)
 const job=jobKey(e)
 const set=(state:State,detail:string,origin?:string)=>states.set(id,{state,detail,origin})
 const warnings=Array.isArray(p.warnings)?p.warnings:[]
 let title:()=>string,detail:LogText='',level:Parameters<typeof log>[0]='info'
 switch(e.type){
  case 'started':
   lastJob.value=job
   for(const step of preview.value.steps)states.set(step.id,{state:'waiting',detail:'等待上游与执行位置',display:'message'})
   title=()=>t('{0} · 并行上限 {1}',[t(e.attempt===1?'启动':'重试'),p.concurrency])
   break
  case 'running':
   title=()=>t('运行中 · {0}',[stepSummary(String(p.detail),t)]);detail=()=>workflowSource(String(p.source||''))
   states.set(id,{state:'running',detail:String(p.source||p.detail),display:p.source?'source':'running'})
   break
  case 'processing':
   title=()=>t('处理 {0} / {1}',[p.order,p.total]);detail=[p.source,p.path].filter(Boolean).join('\n')
   states.set(id,{state:'running',detail:'处理 {0} / {1}',params:[p.order,p.total],display:'message'});break
  case 'processed':
   title=()=>t('完成 {0} / {1}',[p.order,p.total])+(p.backend?' · '+p.backend:'')
   detail=()=>[p.source,...warnings.map(diagnostic)].filter(Boolean).join('\n')
   if(warnings.length)level='warn'
   break
  case 'committing':return
  case 'committed':
   title=()=>t(p.aux?'透明副本已写出':'文件已写出')
   detail=String(p.path);level='ok'
   if(!replay&&p.version)acceptWrittenSource(detail,String(p.version))
   receipt.set(detail,{version:String(p.version),pages:Number(p.pages)||1});break
  case 'reused':case 'succeeded':
   title=()=>stepSummary(String(p.detail),t);level='ok'
   states.set(id,{state:'done',detail:String(p.detail),display:'summary'});break
  case 'cancelled':case 'failed':case 'blocked':
   const state=stateNames[e.type]
   title=()=>t(state)+' · '+diagnostic(p.reason)
   level=e.type==='failed'?'error':'warn'
   set(e.type,String(p.reason),typeof p.origin==='string'?p.origin:undefined);break
  case 'finished':
   level=p.status==='completed'?'ok':p.status==='failed'?'error':'warn'
   const finished={status:p.status==='completed'?'已完成':p.status==='cancelled'?'已取消':'运行失败',count:p.count}
   result.value=finished
   title=()=>t('{0} · 已写出 {1} 个文件',[t(finished.status),finished.count])
   detail=()=>[diagnostic(p.reason),...warnings.map(diagnostic),p.peak===1?t('最高并行 1 个节点，耗时 {0} ms',[p.elapsed_ms]):
     t('最高并行 {0} 个节点，耗时 {1} ms',[p.peak,p.elapsed_ms])].filter(Boolean).join('\n')
   if(level==='ok'&&warnings.length)level='warn'
   if(!replay){
    canRetry.value=p.status!=='completed'
    workflowRunning.value=false;stopping=false
    for(const [key,s] of states)if(s.state==='running'||s.state==='waiting')
      states.set(key,{state:'cancelled',detail:String(p.reason||'任务已停止'),display:p.reason?undefined:'message'})
   }
   break
  default:return
 }
 if(e.seq>(loggedSequence.get(e.run_id)??0)){
  loggedSequence.set(e.run_id,e.seq)
  if(loggedSequence.size>50)loggedSequence.delete(loggedSequence.keys().next().value!)
  log(level,()=>(label?nodeTitle(label,t)+' · ':'')+title(),detail,undefined,job,'workflow',id?{id,label}:undefined,e.time)
 }
}
async function replay(run_id:string,history:boolean){
 while(currentRun.value?.run_id===run_id){
  const page=await api['workflow.replay']({run_id,after_seq:sequence,limit:300})
  for(const row of page.events)apply(row,history)
  if(!page.more||!page.events.length)break
 }
}
let drain=Promise.resolve()
function incoming(event:WorkflowEvent){
 if(popup.value==='flow-history'&&(event.type==='started'||event.type==='finished'))void recent()
 if(launching){buffer.push(event);return}
 drain=drain.then(async()=>{
  if(event.run_id!==currentRun.value?.run_id||event.attempt!==currentRun.value.attempt)return
  if(event.seq>sequence+1)await replay(event.run_id,false)
  apply(event)
 }).catch(e=>{report('工作流事件回放失败',e);apply(event)})
}
host.onWorkflow(incoming)
host.onFault(reason=>{
 if(workflowRunning.value){
  workflowRunning.value=false
  result.value=reason
  canRetry.value=false
 }
})
export async function stop(){
 if(stopping)return
 stopping=true
 if(!currentRun.value||launching)return
 try{await api['workflow.cancel'](clone(currentRun.value))}
 catch(e){report('未能停止工作流',e);stopping=false}
}
export async function run(retry=false){
 const plan=prepared.value
 if(workflowRunning.value||!plan||!validFields())return
 if(retry?!canRetry.value:!canStart.value)return
 const prior=currentRun.value
 workflowRunning.value=true
 launching=true;stopping=false;buffer=[]
 try{
  const job=retry&&prior?await api['workflow.retry']({...prior,execution_key:plan.execution_key}):
   await api['workflow.start']({plan_id:plan.plan_id,name:graph.value.name.trim()})
  if(!retry)clear()
  allLogs()
  states.clear()
  for(const s of plan.steps)states.set(s.id,{state:'waiting',detail:'等待调度',display:'message'})
  currentRun.value=job
  canRetry.value=false
  lastJob.value=jobKey(job)
  result.value=''
  launching=false
  for(const e of buffer)incoming(e)
  if(stopping){stopping=false;await stop()}
 }catch(e){
  workflowRunning.value=false
  if(!retry)refreshPlan()
  report('工作流未启动',e)
 }finally{launching=false;buffer=[]}
}
export async function recent(){
 try{
  const result=await api['workflow.list']({})
  runs.value=result.runs
  for(const reason of result.problems)log('error',()=>diagnostic(reason),'',undefined,'','workflow')
  if(result.problems.length)inform(diagnostic(result.problems[0]))
 }catch(e){report('读取工作流记录失败',e)}
}
export async function cancelFromHistory({run_id,attempt}:WorkflowJob){
 try{await api['workflow.cancel']({run_id,attempt})}
 catch(e){inform(message(e));await recent()}
}
export async function review(run_id:string){
 if(workflowRunning.value||reviewing)return
 try{
  reviewing=true
  const data=await api['workflow.snapshot']({run_id})
  if(!workflowOpen.value||popup.value!=='flow-history'||workflowRunning.value)return
  const flow=parseFlow(data.flow)
  // 确认期间仍允许原流程预检，真正替换画布时才暂停同步监听。
  if(!await loadFlow(flow,{beforeReplace(){restoring=true}}))return
  clearTimeout(timer);revision++;clear()
  planning.value=false;errors.value=[]
  const {state,plan}=data
  prepared.value=plan
  limit.value=plan.concurrency
  currentRun.value={run_id,attempt:state.attempt}
  // 仅同步装载快照时抑制预检。翻页期间若重新编辑，清空旧记录并停止回放。
  restoring=false
  allLogs()
  await replay(run_id,true)
  if(currentRun.value?.run_id!==run_id)return
  for(const [key,v] of Object.entries(state.nodes)){
   if(v==='success')states.set(key,{state:'done',detail:'已完成',display:'message'})
   else if(state.status==='interrupted'||!states.has(key))
    states.set(key,{state:v,detail:state.reasons[key]||'任务中断',origin:state.origins[key],display:state.reasons[key]?undefined:'message'})
  }
  lastJob.value=jobKey(state)
  if(state.status==='interrupted')result.value={message:'上次运行中断，已载入提交记录'}
  canRetry.value=state.status!=='completed'&&state.status!=='running'
 }catch(e){report('读取工作流详情失败',e)}
 finally{restoring=false;reviewing=false}
}
