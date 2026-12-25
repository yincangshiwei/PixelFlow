import {computed,ref,watch,reactive} from 'vue'
import {catalog,features,clone,full,dim,defaults,type Feature,type Drafts,type Status} from '../domain/catalog'
import {type Target, modes,type ResultFile} from '../domain/plan'
import {upscale} from '../domain/layout'
import {mattingSummary} from '../domain/matting'
import {feature,drafts,issue,policy,targets,formOK,planId,confirmRequired,recalculate,fault,toRows,planning,stage} from '../workspace/editor'
import {statuses,errors,items,checked,acceptWrittenSource,overLimit,filter,query} from '../workspace/materials'
import {directory} from '../workspace/mode'
import {log,allLogs,type LogText} from './logs'
import {confirmAction,inform,popup,message} from '../shared/browser'
import type {Job,JobEvent} from '../../../contracts/responses.mts'
import {diagnostic,t} from '../i18n'
import {elapsedSuffix,eventFields,resultFields} from '../../engine-text.mts'
import {eventName} from '../../history-text.mts'
import {wasCancelled} from '../../host-issue.mts'

type Batch=Job & {feature:Feature,options:Drafts,rows:Target[],id:string,round:number,policy:string,
  states:Record<string,Status>,problems:Record<string,string>,uncertain:string[],ok:number,failed:number}
const saved=reactive<Partial<Record<Feature,Batch>>>({})
export const lastBatch=computed(()=>saved[feature.value])
const host=window.pixelHost
export const running=ref(false)
export const stopping=ref(false)
const currentProgress=ref<LogText>('')
export const progressText=computed(()=>typeof currentProgress.value==='string'?currentProgress.value:currentProgress.value())
export const summary=computed(()=>{
 const b=lastBatch.value
 const ok=b?.ok??0,failed=b?.failed??0,total=b?.rows.length??0
 const uncertain=b?.uncertain.length??0
 return {total,ok,failed,done:ok+failed,left:Math.max(0,total-ok-failed-uncertain),uncertain}
})
export const canResume=computed(()=>!!lastBatch.value&&catalog[feature.value].resume&&!running.value)
function trackLimit(row:Target){
 const d=row.result?.details
 if(typeof d?.bytes==='number'&&typeof d.target_bytes==='number'&&d.bytes>d.target_bytes){
   overLimit.add(row.item.id)
   if(row.inputs?.length===1)overLimit.add(row.inputs[0])
 }
}
function project(){
 overLimit.clear()
 if(filter.value==='overLimit')filter.value='all'
 for(const obj of [statuses,errors])for(const key in obj)delete obj[key]
 const b=lastBatch.value
 if(b){Object.assign(statuses,b.states);Object.assign(errors,b.problems);b.rows.forEach(trackLimit)}
}
export function selectOverLimit(){
 const ids=new Set(items.value.filter(it=>overLimit.has(it.id)).map(it=>it.id))
 if(!ids.size)return inform(t('本批原图已移出，请重新添加'))
 checked.value=ids
 query.value=''
 directory.value=''
 filter.value='overLimit'
 policy.selected=true
 stage.value='source'
}
watch(feature,()=>{project();currentProgress.value=''},{flush:'sync'})
let previousIssue=''
watch(planning,problem=>{
 if(!problem)return
 const key=feature.value+'\n'+JSON.stringify(problem)
 if(key!==previousIssue)log('error',()=>t('输出清单核对失败 · ')+message(problem),'',undefined,'',feature.value)
 previousIssue=key
})
watch(planId,id=>{if(id)previousIssue=''})
export function selectFailed(){
 checked.value=new Set(items.value.filter(it=>statuses[it.id]==='error').map(it=>it.id))
}
export function detail(b:Pick<Batch,'feature'|'options'>,target:Pick<Target,'item'|'path'|'extra'|'result'>,
 text:typeof t=t){
 const d=b.options, it=target.item
 switch(b.feature){
  case 'transparent_image':{
   const p=d.transparent_image
   return [mattingSummary(p,text),
     p.enable_trim?text('裁边 α > {0}',[p.alpha_threshold]):'',
     p.enable_layout?text('画布 {0} · 主体 {1}%',[dim(p.canvas_w,p.canvas_h),p.subject_percent]):text('原始尺寸'),
     target.extra?text('透明副本 {0}',[target.extra]):''].filter(Boolean).join(' · ')
  }
  case 'basic_process':{
   const p=d.basic_process
   const g=p.geometry
   return [g.enable_rotate?text('旋转翻转'):'',g.enable_crop?text('图片裁剪'):'',
     g.enable_resize?text('尺寸调整')+' × '+(1+p.sizes.length):'',
     p.enable_dpi?p.dpi+' DPI':'',p.enable_compress&&/\.(jpe?g|webp)$/i.test(target.path)?p.compress_mode==='quality'?text('质量 {0}',[p.quality]):p.target_size_kb+' KB':'',p.enable_rename?text('重命名'):''].filter(Boolean).join(' · ')
  }
  case 'upscale':{
   if(d.upscale.engine==='imagesr'){
     const {factor,creativity}=d.upscale.engines.imagesr
     const device=target.result?.details?.device
     return text('Kandinsky ImageSR 2.0 · {0}× · 创意强度 {1}',[factor,creativity])+(device?' · '+device:'')
   }
   const u=upscale(it,d.upscale)
   return text('DLSS 5 尺寸上限 {0}',[dim(u.w,u.h)])
  }
  case 'img2doc':return text('{0} · 每页 {1} 张',[d.img2doc.format,d.img2doc.count_per_page])
  case 'image_overlay':return text('{0} 个元素',[d.image_overlay.elements.length])
  case 'metadata_edit':return d.metadata_edit.clear_all?text('清空元数据'):text('{0} 个字段',[Object.values(d.metadata_edit.fields).filter(f=>f.enabled).length])
 }
}

// Snapshot only the fields used by the summary. A log row must not keep the entire batch alive.
function savedDetail(batch:Batch,target:Target,route:string){
 const {feature,options}=batch
 const {path,extra,result,note}=target
 const row={path,extra,result,item:{...target.item}}
 return ()=>[route,extra,detail({feature,options},row,t),diagnostic(note),
   result?.details&&JSON.stringify(resultFields(result.details,t))].filter(Boolean).join('\n')
}

const sequence=new Map<string,number>()
const batches=new Map<string,Map<string,Target>>()
const variants=new WeakMap<Batch,Map<string,string[]>>()
function put(b:Omit<Batch,'ok'|'failed'>){
 const old=saved[b.feature]
 if(old){batches.delete(old.session_id);sequence.delete(old.job_id)}
 saved[b.feature]={...b,ok:0,failed:0}
 const batch=saved[b.feature]!
 if(b.feature==='basic_process'&&b.options.basic_process.sizes.length){
   const index=new Map<string,string[]>()
   for(const row of batch.rows){
     const source=row.inputs?.[0]
     if(!source)continue
     if(!index.has(source))index.set(source,[])
     index.get(source)!.push(row.item.id)
   }
   variants.set(batch,index)
 }
 batches.set(b.session_id,new Map(batch.rows.map(row=>[row.item.id,row])))
 if(feature.value===b.feature)project()
 return batch
}
function update(b:Batch,key:string,state:Status,error=''){
 const previous=b.states[key]
 if(previous!==state){
   b.ok+=Number(state==='ok')-Number(previous==='ok')
   b.failed+=Number(state==='error')-Number(previous==='error')
 }
 b.states[key]=state
 const parent=batches.get(b.session_id)?.get(key)?.inputs?.[0]
 const group=parent&&variants.get(b)?.get(parent)
 if(parent&&group){
   const list=group.map(id=>b.states[id]??'waiting')
   const status=list.includes('error')?'error':list.includes('busy')?'busy':
     list.includes('stopped')?'stopped':list.includes('waiting')?'waiting':'ok'
   b.states[parent]=status
   if(b.feature===feature.value)statuses[parent]=status
 }
 if(error)b.problems[key]=error
 else delete b.problems[key]
 if(b.feature===feature.value){
   statuses[key]=state
   if(error)errors[key]=error
   else delete errors[key]
 }
}

function apply(event:JobEvent,replay=false){
 const f=event.feature_id as Feature
 if(!features.includes(f)||(sequence.get(event.job_id)??0)>=event.seq)return
 sequence.set(event.job_id,event.seq)
 const job='batch:'+event.session_id+':'+event.job_id
 const p=event.payload
 const key=event.entry_id??''
 const source=f==='basic_process'?batches.get(event.session_id)?.get(key)?.inputs?.[0]:undefined
 const write=(level:Parameters<typeof log>[0],text:LogText,detail:LogText='')=>
   log(level,text,detail,source||key||undefined,job,f,undefined,event.time)
 const b=saved[f]
 if(!b||b.session_id!==event.session_id||(!replay&&b.job_id!==event.job_id)){
   write('info',()=>t('历史任务 · {0}',[eventName(event.type,t)])+elapsedSuffix(p),()=>JSON.stringify(eventFields(p,t)));return
 }
 if(event.type==='started'){
   const action=p.mode==='start'?'开始处理':p.mode==='resume'?'续跑未完成':'重试失败'
   const policy=b.policy,count=p.count
   write('info',()=>count===1?t('{0} · {1} · 1 项 · {2}',[t(action),t(catalog[f].name),t(policy)]):
     t('{0} · {1} · {2} 项 · {3}',[t(action),t(catalog[f].name),count,t(policy)]),JSON.stringify(p))
 }else if(event.type==='finished'){
   const text=({completed:'已完成',failed:'有失败项',cancelled:'已取消'} as Record<string,string>)[String(p.status)]||'已结束'
   const n=p.round as Record<string,number>
   write(p.status==='completed'?'ok':p.status==='failed'?'error':'warn',
     ()=>t('{0} · 本轮成功 {1}，失败 {2}，未完成 {3}',[t(text),n.success,n.failed,n.unfinished])+elapsedSuffix(p),
     ()=>JSON.stringify(eventFields(p,t)))
   if(!replay){
     running.value=stopping.value=false
     currentProgress.value=()=>t(text)
     recalculate()
   }
 }else{
   const target=batches.get(b.session_id)?.get(key)
   if(!target)return
   if(target.inputs&&f!=='basic_process'){
     const state=({processing:'busy',interrupted:'stopped',succeeded:'ok',failed:'error'} as const)[event.type]
     for(const id of target.inputs){
       if(id===key)continue
       if(feature.value===f)statuses[id]=state
       b.states[id]=state
     }
   }
   const prefix='['+target.order+'/'+b.rows.length+'] '+target.item.name
   const path=full(target.item)+' → '+target.path
   if(event.type==='processing'){
     update(b,key,'busy')
     if(!replay)currentProgress.value=prefix
     write('info',()=>t('{0} · 读取源图',[prefix]),path)
   }else if(event.type==='succeeded'){
     target.result={...p,job_id:event.job_id,session_id:b.session_id} as ResultFile
     if(feature.value===f)trackLimit(target)
     target.path=String(p.path);target.extra=String(p.matting_path||'')
     target.item.resultSize=[Number(p.width),Number(p.height)]
     update(b,key,'ok')
     write('ok',prefix+' → '+target.path.split(/[\\/]/).at(-1)+elapsedSuffix(p),
       savedDetail(b,target,path))
     for(const warning of target.result.warnings??[])write('warn',()=>diagnostic(warning),path)
     if(!replay&&p.source===p.path&&typeof p.output_version==='string')acceptWrittenSource(target.path,p.output_version)
   }else if(event.type==='failed'){
     update(b,key,'error',String(p.reason))
     write('error',()=>prefix+' · '+diagnostic(p.reason)+elapsedSuffix(p),path)
   }else if(event.type==='interrupted'){
     update(b,key,'stopped');write('warn',()=>t('{0} · 已中断',[prefix]),path)
   }
 }
 if(p.log_error)write('error',()=>t('日志写入失败 · ')+diagnostic(p.log_error))
}
async function readEvents(feature_id:string,job_id:string,restore=false){
 let more=true
 while(more){
   const page=await host.engine['job.replay']({feature_id,job_id,after:sequence.get(job_id)??0})
   for(const event of page.events)apply(event,restore)
   more=page.more&&!!page.events.length
 }
}

let buffered:JobEvent[]|undefined
let queue=Promise.resolve()
function eventArrived(events:JobEvent[]){
 if(buffered){buffered.push(...events);return}
 queue=queue.then(async()=>{
   for(const event of events){
     if(event.seq>(sequence.get(event.job_id)??0)+1){
       try{await readEvents(event.feature_id,event.job_id)}
       catch(error){log('error',()=>t('事件回放失败'),()=>message(error))}
     }
     try{apply(event)}
     catch(error){log('error',()=>t('任务事件处理失败'),()=>message(error))}
   }
 })
}
function drain(){
 const events=buffered||[]
 buffered=undefined
 if(events.length)eventArrived(events)
}
export async function restoreBatches(){
 buffered=[]
 host.onJobs(eventArrived)
 host.onFault(reason=>{fault.value=reason;running.value=stopping.value=false;inform(diagnostic(reason));log('error',()=>diagnostic(reason))})
 try{
   const {sessions,problems}=await host.engine['session.list']({})
   for(const reason of problems)log('error',()=>diagnostic(reason))
   for(const row of sessions){
     const f=row.feature_id as Feature
     if(!features.includes(f))continue
     const {session_id,job_id}=row
     try{
       const plan=await host.engine['session.snapshot']({session_id,job_id})
       const options=defaults()
       Object.assign(options[f],plan.options)
       const b=put({session_id,job_id,round:row.jobs.length,id:session_id.slice(0,8),feature:f,
         rows:toRows(plan,[],f),states:{},problems:{},policy:modes[plan.policy.mode],options,uncertain:row.uncertain})
       for(const job of row.jobs){
         await readEvents(f,job,true)
         if(job!==job_id)sequence.delete(job)
       }
       for(const [key,state] of Object.entries(plan.states)){
         if(state==='cancelled')update(b,key,'stopped')
         if(state==='uncertain')update(b,key,'stopped','提交状态待核对，已跳过自动续跑')
       }
       if(row.interrupted)log('warn',()=>t('上次任务中断，请核对文件后续跑'),row.uncertain.join('\n'),undefined,'batch:'+session_id+':'+job_id,f)
       if(row.running)running.value=true
     }catch(error){
       batches.delete(session_id)
       delete saved[f]
       if(feature.value===f)project()
       log('error',()=>t(catalog[f].name)+' · '+t('历史批次恢复失败，原记录已保留'),()=>message(error),'','batch:'+session_id+':'+job_id,f)
       inform(t(catalog[f].name)+' · '+t('批次恢复失败，请查看日志'))
     }
   }
 }catch(error){
   log('error',()=>t('无法载入历史批次，原记录已保留'),()=>message(error))
   inform('历史批次暂不可用，请查看日志')
 }finally{drain()}
}

async function launch(action:()=>Promise<void>){
 if(running.value)return
 buffered=[]
 running.value=true
 stopping.value=false
 allLogs()
 try{
   await action()
   // 只有引擎确认启动后才展示本批。恢复历史、取消确认和启动失败保留原视图。
   query.value=''
   filter.value='all'
   stage.value='results'
 }
 catch(error){
   running.value=false
   const reason=message(error)
   inform(reason)
   log(wasCancelled(error)?'info':'error',()=>t('任务未启动'),()=>message(error))
   recalculate()
 }
 finally{drain()}
}
export async function start(confirmed=false){
 if(running.value||!formOK())return
 if(issue.value||!planId.value)return inform(issue.value)
 if(!confirmed&&confirmRequired.value){popup.value='overwrite';return}
 const replace=!!(summary.value.failed||summary.value.left||summary.value.uncertain)
 const plan_id=planId.value
 if(replace){
   if(!await confirmAction(t('开始处理'),t('新任务将替换当前功能的续跑记录，仍要开始？')))return
   if(running.value||plan_id!==planId.value||issue.value)return
 }
 popup.value=''
 const f=feature.value,rows=clone(targets.value),options=clone(drafts),destination=modes[policy.mode]
 await launch(async()=>{
   const job=await host.engine['batch.start']({plan_id,replace_unfinished:replace})
   put({...job,feature:f,id:job.session_id.slice(0,8),round:1,policy:destination,options,rows,states:{},problems:{},uncertain:[]})
 })
}
export async function execute(mode:'retry'|'resume'){
 const b=lastBatch.value
 if(!b||!canResume.value)return
 await launch(async()=>{
   const {session_id,job_id}=b
   const next=await host.engine['batch.resume']({session_id,job_id,mode})
   sequence.delete(job_id)
   b.job_id=next.job_id;b.round++
 })
}
export async function cancel(){
 if(!running.value||stopping.value)return
 const b=lastBatch.value
 if(!b||buffered)return
 stopping.value=true
 try{await host.engine['batch.cancel']({session_id:b.session_id,job_id:b.job_id})}
 catch(error){stopping.value=false;inform(message(error));log('error',()=>t('未能停止任务 · ')+message(error))}
}
