import {computed,reactive,ref,shallowRef,watch,onMounted,onBeforeUnmount} from 'vue'
import {inform,message,popup} from '../shared/browser'
import {wasCancelled} from '../../host-issue.mts'
import {diagnostic,t} from '../i18n'
import {log} from '../jobs/logs'
import {workflowOpen} from '../workflow/session'
import {drafts,feature,recalculate,ready} from './editor'
import {singleMode,editingSingle,singleTrial} from './mode'
import {plannedPage,filePage} from './navigation'
import {changingRuntime,background,drainPreviews,previewPaused} from '../preview/pending'
import {resident,mattingBusy,mattingFailure,mattingPhase} from './mattingSession'
export {mattingBlocked} from './mattingSession'
import type {RuntimeOptions,RuntimeState,Maintenance,ResidentModel,ResourceSnapshot,HardwareSnapshot} from '../../../contracts/responses.mts'
import type {Requests} from '../../../contracts/requests.mts'
const modelScope={source:'ModelScope',url:'https://www.modelscope.cn/models/',weight:'model.safetensors'}
export const models={
 ben3:{...modelScope,name:'BEN3',size:464,vram:4,repo:'PramaLLC/BEN3',git:true,weight:'ben3.safetensors',
       about:'公开版，默认逐图选择蒙版，也可在 AI 抠图中指定三个候选之一。不含商业融合网络。'},
 ben2:{...modelScope,name:'BEN2',size:364,vram:4,repo:'PramaLLC/BEN2',git:true,about:'适合发丝和复杂边缘，支持边缘精炼。'},
 rmbg2:{...modelScope,name:'RMBG 2.0',size:900,vram:6,repo:'briaai/RMBG-2.0',git:false,about:'适合电商和广告素材，不支持边缘精炼。商用前请核对 BRIA 许可。'}
} satisfies Record<RuntimeOptions['model'],object>
export type ModelId=keyof typeof models
export const isModel=(id?:string):id is ModelId=>!!id&&Object.hasOwn(models,id)
export const mirrors=[
 ['清华大学','https://pypi.tuna.tsinghua.edu.cn/simple'],['阿里云','https://mirrors.aliyun.com/pypi/simple'],
 ['中科大','https://pypi.mirrors.ustc.edu.cn/simple'],['豆瓣','https://pypi.douban.com/simple'],
 ['官方 PyPI','https://pypi.org/simple'],['使用 pip 默认配置','']
]
export const proxies=[
 ['ghproxy.net','https://ghproxy.net/'],['ghfast','https://ghfast.top/'],['gitclone','https://gitclone.com/'],['直连 GitHub','']
]

type Action=Requests['runtime.start']['action']
type Page='dev'|'matting'|'upscale'
export const runtime=reactive<RuntimeOptions>({
 mattingIdle:'10',
 python:'',mirror:mirrors[0][1],proxy:proxies[0][1],model:'ben3',device:'auto',enginePath:'',placeholder:false,skipGpu:false,batchAcceleration:'standard',ben3:'',ben2:'',rmbg2:'',
})
export const system=shallowRef<RuntimeState>()
export const resourceSnapshot=shallowRef<ResourceSnapshot>()
export const hardware=shallowRef<HardwareSnapshot|null>()
export const settingsPage=ref<'workspace'|'agent'|'diagnostics'|Page>('workspace')
export const viewedModel=ref<ModelId>('ben3')
export const operation=ref<Maintenance>()
const failure=shallowRef<()=>string>()
export const operationError=computed(()=>failure.value?.()??'')
const api=window.pixelHost.engine
const reloadModel=ref(0)
let sessionRevision=0
function invalidateSession(reload=true){
 sessionRevision++
 resident.value=null
 if(reload){
   mattingFailure.value=''
   reloadModel.value++
 }
}
export async function readResources(){
 const seq=sessionRevision
 const snapshot=await api['runtime.monitor']({})
 observeSession(snapshot.session,seq)
 return snapshot
}
function observeSession(session:ResidentModel|null,seq:number){
 if(seq!==sessionRevision||mattingBusy.value||operation.value)return
 if(session?.model!==resident.value?.model||session?.device!==resident.value?.device)
   resident.value=session
}
export async function changeSession(model:ModelId,action:'load'|'release'){
 if(mattingBusy.value||operation.value)return
 sessionRevision++
 mattingFailure.value=''
 mattingPhase.value=action==='load'?'loading':'releasing'
 try{
   await drainPreviews()
   const reply=await api['runtime.matting']({model,action})
   resident.value=reply.session
   if(reply.error)throw Error(reply.error)
   if(action==='load'&&reply.session?.model!==model)throw Error(t('模型未能进入就绪状态'))
   const text=action==='load'?t('{0} 已加载 · {1}',[models[model].name,reply.session!.device.toUpperCase()]):t('已释放抠图模型')
   log('info',text)
 }catch(error){
   mattingFailure.value=message(error)
   log('error',action==='load'?t('抠图模型加载失败'):t('释放模型失败'),mattingFailure.value)
 }finally{sessionRevision++;mattingPhase.value=''}
}
// 只在进入工具、启用抠图、更换模型或配置变更时主动加载。观察到空闲释放不会重新唤醒模型。
export function useMattingSession(processing:{value:boolean}){
 const activeModel=computed(()=>{
   const p=drafts.transparent_image
   return ready.value&&!workflowOpen.value&&!plannedPage.value&&!filePage.value&&(!singleMode.value||editingSingle.value)
     &&feature.value==='transparent_image'&&p.enable_matting&&isModel(p.matting_model)?p.matting_model:undefined
 })
 const requested=ref(false)
 watch([activeModel,reloadModel,()=>activeModel.value&&runtime[activeModel.value],
   ()=>activeModel.value&&mattingProblem(activeModel.value)],([id])=>{
   mattingFailure.value=''
   requested.value=!!id
 },{immediate:true})
 watch(()=>requested.value&&activeModel.value&&!mattingBusy.value&&!operation.value
   &&!processing.value&&!previewPaused.value?activeModel.value:undefined,id=>{
   if(!id)return
   requested.value=false
   if(singleTrial.value==='matting'&&resident.value?.model===id)return
   if(!mattingProblem(id))void changeSession(id,'load')
 },{immediate:true})
 async function visibility(){
   const hidden=document.hidden
   background.value=true
   const seq=sessionRevision
   try{
     const data=await api['runtime.visibility']({hidden})
     hardware.value=data.hardware??null
     observeSession(data.session,seq)
   }catch(error){
     hardware.value??=null
     log('warn',t('读取模型状态失败'),message(error))
   }
   finally{background.value=document.hidden}
 }
 onMounted(()=>{
   document.addEventListener('visibilitychange',visibility)
   void visibility()
 })
 onBeforeUnmount(()=>document.removeEventListener('visibilitychange',visibility))
}
function reportProblem(title:()=>string,error:unknown){
 const reason=message(error)
 const cancelled=wasCancelled(error)
 failure.value=cancelled?undefined:()=>title()+'\n'+message(error)
 log(cancelled?'info':'error',()=>title()+' · '+message(error))
 inform(cancelled?reason:title()+t('，请查看配置详情或处理日志'))
}

export function openRuntimeSettings(page:Page,model?:string){
 viewedModel.value=isModel(model)?model:runtime.model
 settingsPage.value=page
 popup.value='settings'
}
export function inferenceDevice(id:ModelId){
 const cuda=system.value?.models[id].cuda
 if(runtime.device==='cuda'&&!cuda)return 'CUDA 不可用'
 return runtime.device!=='cpu'&&cuda?'CUDA':'CPU'
}
export function mattingProblem(model:string){
 if(!isModel(model))return '未知模型'
 const state=system.value?.models[model]
 if(!state)return '读取本机状态…'
 if(!state.exists)return system.value?.report.uv?.found===false?'缺少 uv':'待创建环境'
 if(!state.ready)return '请校验模型环境'
 if(!state.weight)return '待选择或下载权重'
 return inferenceDevice(model)==='CUDA 不可用'?'CUDA 不可用':''
}
export function mattingStatus(model:string,translate:(source:string)=>string=source=>source){
 const problem=mattingProblem(model)
 return problem?translate(problem):translate('已就绪')+' · '+translate(inferenceDevice(model as ModelId))
}
export const upscaleStatus=computed(()=>{
 if(runtime.placeholder)return '开发占位 · LANCZOS'
 if(system.value&&system.value.platform!=='win32')return 'DLSS 5 仅支持 Windows'
 const state=system.value?.report.dlss
 if(!state)return '请检查高清放大引擎'
 if(!state.usable)return state.reasons[0]||state.detail||'设备不可用'
 if(state.files.some(f=>f.match===false))return '运行时文件校验失败'
 if(!state.verified)return '请校验运行时文件'
 return '已就绪 · DLSS 5'
})
export const imageSrStatus=computed(()=>system.value?.imagesr?.detail||'正在读取 ImageSR 状态…')

function load(data:RuntimeState){
 system.value=data
 Object.assign(runtime,data.settings)
 if(popup.value!=='settings')viewedModel.value=runtime.model
}
export async function readRuntime(){
 const data=await api['runtime.get']({})
 load(data)
 if(data.job)void track(data.job)
}
export async function configure(patch:Partial<RuntimeOptions>,note:string|(()=>string)='本机设置已保存'){
 const reset=Object.keys(patch).some(k=>k!=='batchAcceleration'&&k!=='mattingIdle')
 if(reset&&mattingBusy.value)return false
 if(reset)changingRuntime.value=true
 try{
   failure.value=undefined
   if(reset)await drainPreviews()
   // 表单的 v-model 可能已更新，用引擎上次确认的值判断哪些设置真的变了。
   const previous=system.value?.settings
   const data=await api['runtime.update']({patch})
   load(data)
   if(reset){
     const next=data.settings,id=resident.value?.model
     if(!previous||previous.python!==next.python||previous.model!==next.model||previous.device!==next.device)
       invalidateSession()
     // 权重变化由上方当前工具的监听器按需加载，其他工具无需跟着重试。
     else if(id&&previous[id]!==next[id])invalidateSession(false)
     recalculate()
   }
   const format=typeof note==='function'?note:()=>t(note)
   if(note){log('info',format);inform(format())}
   return true
 }catch(error){
   if(system.value)Object.assign(runtime,system.value.settings)
   reportProblem(()=>t('本机配置未保存'),error)
   return false
 }finally{if(reset)changingRuntime.value=false}
}
const titles:Record<Action,string>={
 detect:'检测本机配置',diagnose:'生成诊断报告',verify:'校验运行时',install_uv:'安装或修复 uv',
 repair:'创建或修复环境',rebuild:'重建隔离环境',check_env:'验证模型环境',download:'下载权重',install_dlss:'安装 DLSS 5',
 install_imagesr:'安装 ImageSR 依赖',download_imagesr:'下载 ImageSR 模型',verify_imagesr:'校验 ImageSR 环境与模型',
}
export const taskTitle=computed(()=>operation.value?titles[operation.value.action as Action]:'')
export async function startOperation(action:Action,model:ModelId=viewedModel.value){
 if(operation.value||mattingBusy.value)return
 changingRuntime.value=true
 try{
   failure.value=undefined
   await drainPreviews()
   const job=await api['runtime.start'](action.endsWith('_imagesr')?{action}:{action,model})
   if(!['diagnose','detect','check_env','verify','verify_imagesr'].includes(action))invalidateSession()
   await track(job)
 }catch(error){reportProblem(()=>t('{0}未启动',[t(titles[action])]),error)}
 finally{changingRuntime.value=false}
}
async function track(job:Maintenance){
 operation.value=job
 const area=workflowOpen.value?'workflow':feature.value
 const title=job.stage==='recovery'?'恢复环境':titles[job.action as Action]
 const label='runtime:'+job.id
 let seq=0,logProblem=''
 try{
   while(operation.value?.id===job.id){
     const data=await api['runtime.get']({})
     const row=data.job
     if(!row||row.id!==job.id)break
     operation.value=row
     for(const event of row.events?.length?row.events:[{...row,time:undefined}]){
       if(event.seq<=seq)continue
       if(event.seq>seq+1)
         log('warn',()=>t('部分进度已移出实时缓存，请查看环境维护日志'),'',undefined,label,area)
       seq=event.seq
       log(event.status==='failed'||event.stage==='error'?'error':event.status==='completed'?'ok':event.status==='cancelled'?'warn':'info',
         ()=>t(title)+' · '+diagnostic(event.message),'',undefined,label,area,undefined,event.time)
     }
     if(row.log_error&&row.log_error!==logProblem){
       const problem=logProblem=row.log_error
       log('error',()=>diagnostic(problem),'',undefined,label,area)
       failure.value=()=>diagnostic(problem)
     }
     if(row.status!=='running'){
       load(data)
       const action=t(title)
       failure.value=()=>[row.status==='failed'?t('{0}失败',[t(title)])+'\n'+diagnostic(row.message):'',diagnostic(logProblem)].filter(Boolean).join('\n')
       inform(row.status==='failed'?t('{0}失败',[action])+t('，请查看配置详情或处理日志'):
         row.status==='cancelled'?t('已取消{0}',[action]):t('{0}完成',[action])+(logProblem?t('，日志写入失败'):''))
       break
     }
     await new Promise(resolve=>setTimeout(resolve,320))
   }
 }catch(error){
   reportProblem(()=>t('{0}状态读取失败',[t(title)]),error)
 }finally{operation.value=undefined;recalculate()}
}
export async function cancelOperation(){
 try{
  if(operation.value)await api['runtime.cancel']({id:operation.value.id})
 }catch(error){reportProblem(()=>t('未能取消维护'),error)}
}
