import {ref,reactive,computed,nextTick,watch,shallowRef} from 'vue'
import {defaults,type Feature,clone,full,type Item} from '../domain/catalog'
import {policyDefaults,atSource,rootPath,type Target} from '../domain/plan'
import {marginError} from '../domain/layout'
import {current,items,selected,itemFromPath,refresh,entryScope} from './materials'
import {folderOnly,singleMode,unsaved} from './mode'
import {folderScope} from './folders'
import {layersFor,layerIssue,assetFor,fonts,resources} from './layerAssets'
import {load,inform,message,rawMessage} from '../shared/browser'
import {isHostIssue,type HostIssue} from '../../host-issue.mts'
import {diagnostic,t} from '../i18n'
import {mattingBlocked} from './mattingSession'
import {cropOverrides,sizePreview} from './cropOverrides'
import {startupFeature} from './navigation'

import type {Requests,Policy} from '../../../contracts/requests.mts'
import type {Responses} from '../../../contracts/responses.mts'

export const feature=ref<Feature>(startupFeature)
export const drafts=reactive(defaults())
export const policy=reactive(policyDefaults())
export const ready=ref(false)
export const fault=ref('')
export const available=reactive<Partial<Record<Feature,string>>>({})
export async function initialize(){
  policy.desktop=await window.pixelHost.desktop()
  fonts.value=(await window.pixelHost.engine['font.list']({})).families
  const list=await window.pixelHost.engine['feature.list']({})
  for(const f of list.features)available[f.feature_id as Feature]=f.available?'':f.reason
}
// 保留输入顺序供相同排序键使用。预览、输出清单和工作流统一由引擎排版。
export const scope=computed(()=>singleMode.value?(current.value?[current.value]:[]):policy.selected?selected.value:folderOnly.value?folderScope.value:items.value)
export const scopeParams=computed(()=>entryScope(scope.value))

type Plan=Responses['output.plan']
const result=shallowRef<Plan>()
export const planning=shallowRef<string|HostIssue>('')
export const permissionNeeded=computed(()=>{
  const problem=planning.value
  return typeof problem!=='string'&&problem.pfIssue==='permission'?problem.purpose:undefined
})
export const epoch=ref(0)
export const recalculate=()=>epoch.value++
export async function refreshSource(item:Item){
  // import.refresh 会使引擎中的清单失效。排版预览也可能用到同页的其他素材。
  await refresh(item)
  recalculate()
}
export const planId=computed(()=>result.value?.plan_id)
export const confirmRequired=computed(()=>result.value?.confirm_required)
export function outputPolicy():Policy{
  return {mode:policy.mode,auto_subfolder:policy.sub,keep_structure:policy.keep,file_overwrite:policy.replace,
    ...(atSource(policy)?{}:{root_dir:rootPath(policy)})}
}
export function optionsFor(f:Feature){
  const values:Record<string,unknown>=clone(drafts[f])
  if(f==='basic_process'&&singleMode.value)values.sizes=[]
  if(f==='transparent_image')values.keep_matting=!!values.enable_matting&&policy.matting
  if(f==='img2doc'||f==='image_overlay'){
    values[f==='img2doc'?'overlay_layers':'elements']=layersFor(f,drafts).map(l=>{
      const source=assetFor(l)
      return l.type==='image'&&source?{...clone(l),asset:full(source)}:clone(l)
    })
  }
  return values
}
export const options=computed(()=>optionsFor(feature.value))
// 单张修正仅交给对应素材的预览和本批清单。预设、节点均只接收规则。
export function previewOptions(item:Item){
  if(feature.value!=='basic_process'||singleMode.value)return options.value
  const {geometry,sizes}=drafts.basic_process
  const spec=geometry.enable_resize?sizes[sizePreview.value-1]:undefined
  const b=geometry.enable_crop?cropOverrides.get(item.id):undefined
  const crop=b&&b.version===item.version?{crop_mode:'manual',crop_x:b.x,crop_y:b.y,crop_w:b.w,crop_h:b.h}:undefined
  return spec||crop?{...options.value,geometry:{...geometry,...spec,...crop}}:options.value
}
const planOptions=computed(()=>{
  if(feature.value!=='basic_process'||singleMode.value||!drafts.basic_process.geometry.enable_crop||!cropOverrides.size)
    return options.value
  const boxes=scope.value.flatMap(it=>{
    const b=cropOverrides.get(it.id)
    return b&&b.version===it.version?[[it.id,{...b}]]:[]
  })
  return {...options.value,crop_overrides:Object.fromEntries(boxes)}
})
export function toRows(plan:Plan,sources:Item[],f=feature.value):Target[]{
  const byId=new Map(sources.map(item=>[item.id,item]))
  return plan.targets.map(t=>{
    const item=byId.get(t.entry_id)??itemFromPath(t.entry_id,t.source)
    const parent=f==='basic_process'&&t.inputs?.length===1?byId.get(t.inputs[0]):undefined
    if(parent)Object.assign(item,{origin:parent.origin,rel:parent.rel,w:parent.w,h:parent.h})
    return {item,order:t.order,path:t.path,extra:t.extra??'',note:t.warnings.join(' · '),
      conflict:false,inputs:t.inputs,sources:t.sources}
  })
}
export const targets=computed(()=>result.value?toRows(result.value,scope.value):[])
export const planned=computed(()=>{
  const index=new Map<string,Target>()
  const variants=feature.value==='basic_process'&&drafts.basic_process.geometry.enable_resize?
    drafts.basic_process.sizes.length+1:1
  for(const target of targets.value){
    index.set(target.item.id,target)
    if(variants===1||(target.order-1)%variants===sizePreview.value)
      for(const id of target.inputs??[])index.set(id,target)
  }
  return index
})
export const currentTarget=computed(()=>planned.value.get(current.value?.id??''))
export const parameterIssue=computed(()=>{
  if(feature.value==='transparent_image')return marginError(drafts.transparent_image)
  if(feature.value==='basic_process'){
    const p=drafts.basic_process
    if(p.enable_rename&&p.prefix_mode==='custom'&&/[\\/:*?"<>|]/.test(p.prefix))return '文件名前缀中包含路径符号'
  }
  return layerIssue(layersFor(feature.value,drafts))
})
const blocked=computed(()=>fault.value||(!ready.value?'正在载入本机服务…':available[feature.value])||parameterIssue.value||
  (!scope.value.length?(policy.selected?'请先勾选需要处理的素材':'请先添加素材'):
    !atSource(policy)&&!rootPath(policy)?'请填写输出目录':''))
export const issue=computed(()=>{
  if(blocked.value)return diagnostic(blocked.value)
  if(feature.value==='transparent_image'&&drafts.transparent_image.enable_matting){
    const reason=mattingBlocked(drafts.transparent_image.matting_model)
    if(reason)return reason
  }
  const problem=planning.value
  if(problem)return message(problem)
  if(unsaved.size&&result.value?.targets.some(row=>unsaved.has(row.entry_id)&&row.path===row.source))
    return t('此原图有未保存的单图编辑，请先保存或选择其他输出位置')
  return !result.value?t('正在核对清单…'):''
})
const outputNames=computed(()=>Object.fromEntries(scope.value.filter(it=>it.outputName).map(it=>[it.id,it.outputName])))
export const planArgs=computed<Requests['output.plan']>(()=>({
  feature_id:feature.value,schema_version:1,...scopeParams.value,
  ...(feature.value==='img2doc'?{}:{output_names:outputNames.value}),
  policy:outputPolicy(),options:planOptions.value,
}))
// 大批清单可能仍在分页读取。等待时只保留最新的一次改动。
let inFlight:Promise<Plan>|undefined
watch([planArgs,blocked,epoch],([args,error],_,cleanup)=>{
  result.value=undefined;planning.value=''
  if(error||singleMode.value)return
  let current=true
  const timer=window.setTimeout(async()=>{
    try{
      if(inFlight)await inFlight.catch(()=>{})
      if(!current)return
      inFlight=window.pixelHost.engine['output.plan'](clone(args))
      const reply=await inFlight.finally(()=>{inFlight=undefined})
      if(current)result.value=reply
    }catch(error){if(current)planning.value=isHostIssue(error)?error:rawMessage(error)}
  },120)
  cleanup(()=>{current=false;clearTimeout(timer)})
},{immediate:true,flush:'sync'})
export async function authorizeAssets(){
  try{
    if(await window.pixelHost.authorize(resources(feature.value,drafts),'assets'))recalculate()
  }catch(error){inform(message(error))}
}
export async function authorizeOutput(){
  try{
    if(await window.pixelHost.authorize([rootPath(policy)],'output'))recalculate()
  }catch(error){inform(message(error))}
}
export const dark=ref(load('dark',false))
export const mode=ref<'single'|'grid'|'list'>('grid')
export const stage=ref<'source'|'draft'|'results'>('draft')
export const compare=ref(false)
export const inspectorHidden=ref(false)
export function formOK(){
  if(parameterIssue.value){inform(parameterIssue.value);return false}
  const form=document.getElementById('parameters') as HTMLFormElement|null
  if((stage.value==='results'||inspectorHidden.value)&&form&&!form.checkValidity()){
    inspectorHidden.value=false
    stage.value='draft'
    nextTick(()=>form.reportValidity())
    return false
  }
  return form?.reportValidity()??true
}
export const layerIndex=ref(0)
