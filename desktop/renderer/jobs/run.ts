import {computed,ref,watch,reactive} from 'vue'
import {catalog,features,clone,full,dim,defaults,type Feature,type Drafts,type Status} from '../domain/catalog'
import {type Target, modes,type ResultFile} from '../domain/plan'
import {upscale} from '../domain/layout'
import {feature,drafts,issue,policy,targets,formOK,planId,confirmRequired,recalculate,fault,toRows,planning} from '../workspace/editor'
import {statuses,errors,items,checked,acceptWrittenSource} from '../workspace/materials'
import {log,allLogs} from './logs'
import {inform,popup,message} from '../shared/browser'
import type {Job,JobEvent} from '../../../contracts/responses.mts'

type Batch=Job & {feature:Feature,options:Drafts,rows:Target[],id:string,round:number,policy:string,
  states:Record<string,Status>,problems:Record<string,string>,uncertain:string[],ok:number,failed:number}
const saved=reactive<Partial<Record<Feature,Batch>>>({})
export const lastBatch=computed(()=>saved[feature.value])
const host=window.pixelHost
export const running=ref(false)
export const stopping=ref(false)
export const progressText=ref('')
export const summary=computed(()=>{
 const b=lastBatch.value
 const ok=b?.ok??0,failed=b?.failed??0,total=b?.rows.length??0
 const uncertain=b?.uncertain.length??0
 return {total,ok,failed,done:ok+failed,left:Math.max(0,total-ok-failed-uncertain),uncertain}
})
export const canResume=computed(()=>!!lastBatch.value&&catalog[feature.value].resume&&!running.value)
function project(){
 for(const obj of [statuses,errors])for(const key in obj)delete obj[key]
 const b=lastBatch.value
 if(b){Object.assign(statuses,b.states);Object.assign(errors,b.problems)}
}
watch(feature,()=>{project();progressText.value=''},{flush:'sync'})
let previousIssue=''
watch(planning,reason=>{
 if(!reason)return
 const key=feature.value+'\n'+reason
 if(key!==previousIssue)log('error','输出清单核对失败 · '+reason,'',undefined,'',feature.value)
 previousIssue=key
})
watch(planId,id=>{if(id)previousIssue=''})
export function selectFailed(){
 checked.value=new Set(items.value.filter(it=>statuses[it.id]==='error').map(it=>it.id))
}
export function detail(b:Batch,t:Target){
 const d=b.options, it=t.item
 switch(b.feature){
  case 'transparent_image':{
   const p=d.transparent_image
   return [p.enable_matting?p.matting_model.toUpperCase()+(p.matting_model==='ben2'&&p.matting_refine?' 精炼':''):'',
     p.enable_trim?'裁边 α > '+p.alpha_threshold:'',
     p.enable_layout?'画布 '+dim(p.canvas_w,p.canvas_h)+' · 主体 '+p.subject_percent+'%':'原始尺寸',
     t.extra?'透明副本 '+t.extra:''].filter(Boolean).join(' · ')
  }
  case 'basic_process':{
   const p=d.basic_process
   return [p.enable_dpi?p.dpi+' DPI':'',p.enable_compress&&/\.(jpe?g|webp)$/i.test(t.path)?p.compress_mode==='quality'?'质量 '+p.quality:p.target_size_kb+' KB':'',p.enable_rename?'重命名':''].filter(Boolean).join(' · ')
  }
  case 'upscale':{
   if(d.upscale.engine==='imagesr'){
     const {factor,creativity}=d.upscale.engines.imagesr
     const device=t.result?.details?.device
     return 'Kandinsky ImageSR 2.0 · '+factor+'× · 创意强度 '+creativity+(device?' · '+device:'')
   }
   const u=upscale(it,d.upscale)
   return 'DLSS 5 尺寸上限 '+dim(u.w,u.h)
  }
  case 'img2doc':return d.img2doc.format+' · 每页 '+d.img2doc.count_per_page+' 张'
  case 'image_overlay':return d.image_overlay.elements.length+' 个元素'
  case 'metadata_edit':return d.metadata_edit.clear_all?'清空元数据':Object.values(d.metadata_edit.fields).filter(f=>f.enabled).length+' 个字段'
 }
}

const sequence=new Map<string,number>()
const batches=new Map<string,Map<string,Target>>()
function put(b:Omit<Batch,'ok'|'failed'>){
 const old=saved[b.feature]
 if(old){batches.delete(old.session_id);sequence.delete(old.job_id)}
 saved[b.feature]={...b,ok:0,failed:0}
 const batch=saved[b.feature]!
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
 const job='批次 '+event.session_id.slice(0,8)+' / '+event.job_id.slice(0,8)
 const p=event.payload
 const key=event.entry_id??''
 const write=(level:Parameters<typeof log>[0],text:string,detail='')=>
   log(level,text,detail,key||undefined,job,f,undefined,event.time)
 const b=saved[f]
 if(!b||b.session_id!==event.session_id||(!replay&&b.job_id!==event.job_id)){
   write('info','历史任务 · '+event.type,JSON.stringify(p));return
 }
 if(event.type==='started'){
   const action=p.mode==='start'?'开始处理':p.mode==='resume'?'续跑未完成':'重试失败'
   write('info',action+' · '+catalog[f].name+' · '+p.count+' 项 · '+b.policy,JSON.stringify(p))
 }else if(event.type==='finished'){
   const text=({completed:'已完成',failed:'有失败项',cancelled:'已取消'} as Record<string,string>)[String(p.status)]||'已结束'
   const n=p.round as Record<string,number>
   write(p.status==='completed'?'ok':p.status==='failed'?'error':'warn',text+' · 本轮成功 '+n.success+'，失败 '+n.failed+'，未完成 '+n.unfinished+' · '+p.elapsed_ms+' ms',JSON.stringify(p))
   if(!replay){
     running.value=stopping.value=false
     progressText.value=text
     recalculate()
   }
 }else{
   const t=batches.get(b.session_id)?.get(key)
   if(!t)return
   if(t.inputs){
     const state=({processing:'busy',interrupted:'stopped',succeeded:'ok',failed:'error'} as const)[event.type]
     for(const id of t.inputs){
       if(id===key)continue
       if(feature.value===f)statuses[id]=state
       b.states[id]=state
     }
   }
   const prefix='['+t.order+'/'+b.rows.length+'] '+t.item.name
   const path=full(t.item)+' → '+t.path
   if(event.type==='processing'){
     update(b,key,'busy')
     if(!replay)progressText.value=prefix
     write('info',prefix+' · 读取源图',path)
   }else if(event.type==='succeeded'){
     t.result={...p,job_id:event.job_id,session_id:b.session_id} as ResultFile
     t.path=String(p.path);t.extra=String(p.matting_path||'')
     t.item.resultSize=[Number(p.width),Number(p.height)]
     update(b,key,'ok')
     write('ok',prefix+' → '+t.path.split(/[\\/]/).at(-1)+' · '+p.elapsed_ms+' ms',
       [path,t.extra,detail(b,t),t.note,JSON.stringify(p.details)].filter(Boolean).join('\n'))
     for(const warning of t.result.warnings??[])write('warn',String(warning),path)
     if(!replay&&p.source===p.path&&typeof p.output_version==='string')acceptWrittenSource(t.path,p.output_version)
   }else if(event.type==='failed'){
     update(b,key,'error',String(p.reason))
     write('error',prefix+' · '+p.reason,path)
   }else if(event.type==='interrupted'){
     update(b,key,'stopped');write('warn',prefix+' · 已中断',path)
   }
 }
 if(p.log_error)write('error','日志写入失败 · '+p.log_error)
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
       catch(error){log('error','事件回放失败',message(error))}
     }
     try{apply(event)}
     catch(error){log('error','任务事件处理失败',message(error))}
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
 host.onFault(reason=>{fault.value=reason;running.value=stopping.value=false;inform(reason);log('error',reason)})
 try{
   const {sessions,problems}=await host.engine['session.list']({})
   for(const reason of problems)log('error',reason)
   for(const row of sessions){
     const f=row.feature_id as Feature
     if(!features.includes(f))continue
     const {session_id,job_id}=row
     try{
       const plan=await host.engine['session.snapshot']({session_id,job_id})
       const options=defaults()
       Object.assign(options[f],plan.options)
       const b=put({session_id,job_id,round:row.jobs.length,id:session_id.slice(0,8),feature:f,
         rows:toRows(plan,[]),states:{},problems:{},policy:modes[plan.policy.mode],options,uncertain:row.uncertain})
       for(const job of row.jobs){
         await readEvents(f,job,true)
         if(job!==job_id)sequence.delete(job)
       }
       for(const [key,state] of Object.entries(plan.states)){
         if(state==='cancelled')update(b,key,'stopped')
         if(state==='uncertain')update(b,key,'stopped','提交状态待核对，已跳过自动续跑')
       }
       if(row.interrupted)log('warn','上次任务中断，请核对文件后续跑',row.uncertain.join('\n'),undefined,job_id,f)
       if(row.running)running.value=true
     }catch(error){
       batches.delete(session_id)
       delete saved[f]
       if(feature.value===f)project()
       log('error',catalog[f].name+'历史批次恢复失败，原记录已保留',message(error),'',job_id,f)
       inform(catalog[f].name+'批次恢复失败，请查看日志')
     }
   }
 }catch(error){
   log('error','无法载入历史批次，原记录已保留',message(error))
   inform('历史批次暂不可用，请查看日志')
 }finally{drain()}
}

async function launch(action:()=>Promise<void>){
 if(running.value)return
 buffered=[]
 running.value=true
 stopping.value=false
 allLogs()
 try{await action()}
 catch(error){running.value=false;inform(message(error));log('error','任务未启动',message(error));recalculate()}
 finally{drain()}
}
export async function start(confirmed=false){
 if(running.value||!formOK())return
 if(issue.value||!planId.value)return inform(issue.value)
 if(!confirmed&&confirmRequired.value){popup.value='overwrite';return}
 const replace=!!(summary.value.failed||summary.value.left||summary.value.uncertain)
 if(replace&&!confirm('新任务将替换当前功能的续跑记录，仍要开始？'))return
 popup.value=''
 const plan_id=planId.value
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
 progressText.value='正在取消…'
 try{await host.engine['batch.cancel']({session_id:b.session_id,job_id:b.job_id})}
 catch(error){stopping.value=false;inform(message(error));log('error','未能停止任务 · '+message(error))}
}
