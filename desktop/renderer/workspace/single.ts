import {computed,ref,watch} from 'vue'
import {clone,singleDefaults,singleFeatures,features,full,type Drafts,type Item,type Feature} from '../domain/catalog'
import {active,items,current,query,filter,itemById,acceptWrittenSource} from './materials'
import {stage,mode,feature,drafts,ready,formOK,parameterIssue,optionsFor,recalculate,inspectorHidden,compare} from './editor'
import {previousMode,visible,gridZoom} from './gallery'
import {editIds,singleMode,editingSingle,singleBusy,singleTrial,unsaved,savedImages,directory,folderView,folderOnly,recursive} from './mode'
import {runtime,operation,mattingProblem} from './runtimeSettings'
import {mattingBlocked} from './mattingSession'
import {activeShortcut,currentTools,navigationOrder,previewKey,fileBusy} from './navigation'
import {defaultFeature,firstPage} from './tools'
import {renderKey,chosen} from './presets'
import {changedSingleParams} from '../domain/singleParams'
import {legacyMaskDefaults} from '../domain/matting'
import {resources} from './layerAssets'
import {load,persist,inform,message,popup} from '../shared/browser'
import {diagnostic,t} from '../i18n'
import {running} from '../jobs/run'
import {workflowOpen,workflowRunning} from '../workflow/session'
import {outputFormat} from '../domain/formats'
import type {Responses} from '../../../contracts/responses.mts'
export {hasDraft} from './mode'

type Step=Responses['single.apply']&{tool:Feature}
type State={steps:Step[],at:number,saved:string,tool:Feature,params:Drafts,pending:boolean}
type SaveAction='save'|'copy'|'next'
const key='singleDrafts.v1'
const stored=load<[string,State][]>(key,[])
const disk=new Map<string,State>(Array.isArray(stored)?stored.filter(row=>Array.isArray(row)&&typeof row[0]==='string'):[])
const state=ref<State>()
const recents=new Map<string,string>()
const notebook=new Map<string,State>()
const fileKey=(it:Item)=>JSON.stringify([full(it),it.version])
const working=ref('')
let changing=false
export const singleError=ref('')
export const editHistory=computed(()=>state.value?.steps??[])
export const historyIndex=computed(()=>state.value?.at??0)
// 原图元数据保留给总览和对比。后续工具应以最近一次已应用的副本为输入。
export function workingImage(item:Item){
 const step=editingSingle.value&&working.value===item.id&&editHistory.value[historyIndex.value-1]
 return step?{...item,w:step.width,h:step.height}:item
}
export const pendingEdit=computed(()=>!!state.value?.pending)
// 临时试看只属于当前面板，不写入单图草稿、历史或原文件保护名单。
export const previewingDefaults=computed(()=>editingSingle.value&&!pendingEdit.value&&
 (singleTrial.value==='default'||singleTrial.value==='matting'))
export const showingEffect=computed(()=>pendingEdit.value||previewingDefaults.value)
const canTrialMatting=computed(()=>{
 const model=drafts.transparent_image.matting_model
 return !operation.value&&!mattingProblem(model)&&!mattingBlocked(model)
})
export const canUseDefaults=computed(()=>!showingEffect.value&&
 (singleTrial.value==='matting-off'?canTrialMatting.value:feature.value==='transparent_image'||feature.value==='upscale'))
let mattingStart=''
function endTrial(){
 mattingStart=''
 if(singleTrial.value==='matting'){
  changing=true
  drafts.transparent_image.enable_matting=false
  changing=false
 }
 singleTrial.value=''
}
export const saveRequest=ref<SaveAction>('save')
const replaceAllowed=ref(true)
const normalizeExt=(ext:string)=>ext.toLowerCase().replace(/^jpeg$/,'jpg').replace(/^tif$/,'tiff')
export const saveCopyOnly=computed(()=>{
 const ext=current.value?.name.split('.').at(-1)??''
 const fmt=pendingEdit.value?outputFormat(feature.value,drafts[feature.value]):''
 return !replaceAllowed.value||!!fmt&&normalizeExt(ext)!==normalizeExt(fmt)
})
watch(()=>editingSingle.value&&current.value?.version?
 {entry_id:current.value.id,source_version:current.value.version,edit_id:editIds.get(current.value.id)}:null,(input,_,cleanup)=>{
 if(!input)return
 let live=true
 cleanup(()=>{live=false})
 replaceAllowed.value=true
 void window.pixelHost.canReplace(input).then(allowed=>{if(live)replaceAllowed.value=allowed})
   .catch(error=>{if(live){replaceAllowed.value=false;singleError.value=message(error)}})
})
export const canUndo=computed(()=>!!state.value&&(state.value.pending||state.value.at>0))
export const canRedo=computed(()=>!!state.value&&!state.value.pending&&state.value.at<state.value.steps.length)
const allowed=(tool:Feature)=>singleFeatures.includes(tool)
const fresh=()=>singleDefaults(runtime.model)
function initial(tool:Feature=defaultFeature):State{return {steps:[],at:0,saved:'',tool,params:fresh(),pending:false}}
function snapshot(){
 return {params:clone(drafts),tool:feature.value,mode:mode.value,previous:previousMode.value,stage:stage.value,
  compare:compare.value,hidden:inspectorHidden.value,active:active.value,query:query.value,filter:filter.value,
  folder:directory.value,tree:folderView.value,only:folderOnly.value,recursive:recursive.value,zoom:gridZoom.value,
  profiles:clone(chosen),planned:previewKey.value,shortcut:activeShortcut.value}
}
let batch:ReturnType<typeof snapshot>|undefined
function mark(id:string,s:State){
 const token=s.steps[s.at-1]?.edit_id||''
 if(token)editIds.set(id,token);else editIds.delete(id)
 if(s.pending||token&&token!==s.saved)unsaved.add(id);else unsaved.delete(id)
 if(s.saved)savedImages.add(id);else savedImages.delete(id)
}
let timer=0
function flush(){
 clearTimeout(timer)
 const id=working.value,s=state.value
 if(id&&s){
  s.params=clone(drafts);s.tool=feature.value
  if(singleTrial.value==='matting')s.params.transparent_image.enable_matting=false
  const k=recents.get(id)
  if(k){
   if(s.pending||s.steps.length)disk.set(k,clone(s));else disk.delete(k)
  }
 }
 return persist(key,[...disk])
}
function forget(entry_id:string,source_version:string,steps:Step[]){
 if(!steps.length)return
 void window.pixelHost.engine['single.discard']({entry_id,source_version,edit_ids:steps.map(s=>s.edit_id)})
   .catch(error=>inform(message(error)))
}
window.addEventListener('beforeunload',()=>{if(working.value)flush()})
watch(()=>[...unsaved],ids=>{
 const paths=ids.flatMap(id=>{
  const item=itemById(id)
  return item?[full(item)]:[]
 })
 void window.pixelHost.dirtyCount(ids.length,ids,paths).catch(e=>inform(message(e)))
},{flush:'pre'})
watch(()=>items.value.map(it=>[it.id,fileKey(it)] as const),pairs=>{
 const valid=new Map(pairs)
 let migrated=false
 for(const [id,k] of recents)if(valid.get(id)!==k){
  if(working.value===id)leaveEdit()
  notebook.delete(id);editIds.delete(id);unsaved.delete(id);savedImages.delete(id);recents.delete(id)
 }
 for(const [id,k] of pairs)if(!recents.has(id)){
  recents.set(id,k)
  const old=disk.get(k)
  if(old&&allowed(old.tool)&&Array.isArray(old.steps)&&Number.isInteger(old.at)&&old.at>=0&&old.at<=old.steps.length&&
     old.steps.every(step=>step&&allowed(step.tool)&&typeof step.edit_id==='string')&&old.params&&features.every(f=>old.params[f])){
   // 旧版仅进入透明图处理、高清放大就标记待应用。只清理无改动的标记，保留历史和真实参数。
   if('useDefaults' in old){delete old.useDefaults;migrated=true}
   old.params.basic_process={...fresh().basic_process,...old.params.basic_process,sizes:[]}
   old.params.transparent_image={...legacyMaskDefaults,...old.params.transparent_image}
   if(old.pending&&!changedSingleParams(old.tool,old.params)){
    old.pending=false
    if(!old.steps.length)disk.delete(k)
    migrated=true
   }
   notebook.set(id,old);mark(id,old)
  }
 }
 if(migrated)persist(key,[...disk])
},{flush:'pre'})
function assign(params:Drafts,tool:Feature){
 changing=true
 for(const f of features){
  if(editingSingle.value)chosen[f]='default'
  Object.assign(drafts[f],clone(params[f]))
 }
 feature.value=tool
 renderKey.value++
 changing=false
}
watch(()=>drafts[feature.value],()=>{
 const s=state.value
 if(!s||changing||!editingSingle.value||singleBusy.value)return
 if(mattingStart){
  // 抠图快捷入口会临时打开开关。还原所有参数时仍属试看，手动关闭后再次开启则是新调整。
  const p=drafts.transparent_image
  if(!p.enable_matting)mattingStart=''
  singleTrial.value=!p.enable_matting?'matting-off':JSON.stringify(p)===mattingStart?'matting':''
 }else if(singleTrial.value==='matting-off'&&drafts.transparent_image.enable_matting)singleTrial.value=''
 s.pending=singleTrial.value!=='matting'&&changedSingleParams(feature.value,drafts);singleError.value=''
 mark(working.value,s)
 clearTimeout(timer);timer=window.setTimeout(flush,350)
},{deep:true,flush:'sync'})

export function switchMode(single:boolean){
 if(fileBusy.value||single===singleMode.value||!ready.value||singleBusy.value||running.value||workflowRunning.value||workflowOpen.value||popup.value)return
 if(single){
  batch=snapshot()
  singleMode.value=true;previewKey.value='';activeShortcut.value=''
  if(filter.value!=='dupe')filter.value='all'
  mode.value=mode.value==='single'?previousMode.value:mode.value
  stage.value='source';compare.value=false
 }else if(batch){
  leaveEdit()
  const b=batch
  assign(b.params,b.tool)
  for(const f of features)chosen[f]=b.profiles[f]
  inspectorHidden.value=b.hidden;previousMode.value=b.previous;mode.value=b.mode
  query.value=b.query;filter.value=b.filter
  // 切回批量时不能自动重启离开前的试调，尤其是已经换过素材时。
  stage.value=b.stage==='results'?'results':'source';compare.value=b.stage==='results'&&b.compare
  folderView.value=b.tree;directory.value=b.folder;folderOnly.value=b.only;recursive.value=b.recursive;gridZoom.value=b.zoom
  active.value=items.value.find(i=>i.id===b.active)?.id||items.value[0]?.id||''
  previewKey.value=b.planned;activeShortcut.value=b.shortcut
  singleMode.value=false;batch=undefined;recalculate()
 }
}
export function enterEdit(item:Item){
 if(!singleMode.value||singleBusy.value||popup.value||!visible.value.some(i=>i.id===item.id))return
 if(working.value)flush()
 endTrial()
 active.value=item.id;working.value=item.id
 const previous=notebook.get(item.id)
 // 新素材使用单图顶栏的首项。已有编辑记录以该图原来的工具和参数为准。
 const start=previous?undefined:firstPage(navigationOrder.value,currentTools.value)
 const s=previous??initial(start?.feature)
 activeShortcut.value=start?.shortcut??''
 notebook.set(item.id,s);state.value=s
 editingSingle.value=true;mode.value='single';stage.value='draft';compare.value=false;singleError.value=''
 inspectorHidden.value=false
 assign(s.params,s.tool);mark(item.id,s)
}
export function leaveEdit(){
 if(singleBusy.value||!editingSingle.value)return
 endTrial();flush();working.value='';state.value=undefined;activeShortcut.value=''
 editingSingle.value=false;mode.value=previousMode.value;stage.value='source';singleError.value=''
}
export function moveEdit(delta:number){
 const i=visible.value.findIndex(r=>r.id===working.value)
 const next=visible.value[(i+delta+visible.value.length)%visible.value.length]
 if(next)enterEdit(next)
}
export function selectSingleTool(f:Feature,mattingShortcut=false){
 if(!allowed(f)||singleBusy.value)return
 if(!editingSingle.value&&current.value)enterEdit(current.value)
 if(!state.value)return
 const s=state.value
 if(f!==feature.value&&s.pending)return
 if(!s.pending){
  endTrial()
  if(f==='transparent_image'&&mattingShortcut){
   const p=drafts.transparent_image
   // 直接选抠图时只试用已驻留的同一模型。缺环境或权重时保留画面，由用户决定是否加载。
   if(canTrialMatting.value){
    singleTrial.value='matting'
    changing=true;p.enable_matting=true;changing=false
    mattingStart=JSON.stringify(p)
   }else singleTrial.value='matting-off'
  }else if(f==='transparent_image')singleTrial.value='default'
 }
 if(f!==feature.value){
  changing=true;feature.value=f;renderKey.value++;changing=false
 }
 s.tool=f;stage.value='draft';inspectorHidden.value=false
 singleError.value=''
}
export function useDefaultEffect(){
 if(!state.value||singleBusy.value||!canUseDefaults.value)return
 if(singleTrial.value==='matting-off')return selectSingleTool('transparent_image',true)
 singleTrial.value='default';stage.value='draft';singleError.value=''
}
export function cancelEffect(){
 if(singleBusy.value)return
 if(pendingEdit.value)historyTo(historyIndex.value)
 else{
  const matting=singleTrial.value==='matting'
  endTrial()
  if(matting)singleTrial.value='matting-off'
  singleError.value=''
 }
}
export function historyTo(index:number){
 const s=state.value
 if(!s||singleBusy.value||index<0||index>s.steps.length)return
 endTrial()
 s.at=index;s.pending=false;s.tool='basic_process';s.params=fresh()
 assign(s.params,s.tool);mark(working.value,s);singleError.value='';flush()
}
export function undoEdit(){historyTo(historyIndex.value-(pendingEdit.value?0:1))}
export function redoEdit(){if(canRedo.value)historyTo(historyIndex.value+1)}
export const editProblem=computed(()=>{
 if(singleBusy.value)return t('正在处理当前图片…')
 if(operation.value)return t('请先等待维护任务结束')
 if(!current.value?.version)return t('请先添加素材')
 if(parameterIssue.value)return diagnostic(parameterIssue.value)
 if(feature.value==='transparent_image'&&drafts.transparent_image.enable_matting)
  return mattingBlocked(drafts.transparent_image.matting_model)
 return ''
})
export async function applySingle(action:'apply'|SaveAction,includeTrial?:boolean){
 const item=current.value,s=state.value
 if(!s||!item?.version||working.value!==item.id||singleBusy.value)return
 if(action!=='apply'&&previewingDefaults.value&&includeTrial===undefined){
  saveRequest.value=action;popup.value='single-save'
  return
 }
 if(action==='apply'&&!showingEffect.value||!formOK()||editProblem.value)return
 const id=item.id,version=item.version
 const base=()=>({entry_id:id,source_version:item.version!,...(editIds.has(id)?{edit_id:editIds.get(id)}:{})})
 singleBusy.value=true;singleError.value=''
 let advance=false
 try{
  if(showingEffect.value&&includeTrial!==false){
   const f=feature.value
   const files=resources(f,drafts)
   if(files.length&&!await window.pixelHost.authorize(files,'assets'))return
   const result=await window.pixelHost.engine['single.apply']({...base(),feature_id:f,options:clone(optionsFor(f))})
   if(s.steps.slice(s.at).some(row=>row.edit_id===s.saved))s.saved='discarded'
   const discarded=s.steps.splice(s.at,s.steps.length,{...result,tool:f});s.at++
   endTrial();s.pending=false;s.params=fresh();s.tool='basic_process'
   assign(s.params,s.tool);mark(id,s)
   if(flush())forget(id,version,discarded)
   inform(result.warnings.length?diagnostic(result.warnings.join(' · ')):t('已应用到当前图片'))
  }
  if(action==='apply')return true
  const reply=await window.pixelHost.saveSingle(base(),action==='copy'||saveCopyOnly.value,item.outputName||'')
  if(!reply)return
  const previous=s.steps
  if(includeTrial===false)endTrial()
  if(reply.overwritten){
   disk.delete(fileKey(item))
   acceptWrittenSource(reply.path,reply.version)
   recents.set(id,fileKey(item))
   Object.assign(s,initial());assign(s.params,s.tool)
  }else s.saved=editIds.get(id)||''
  mark(id,s);savedImages.add(id)
  if(flush()&&reply.overwritten)forget(id,version,previous)
  recalculate()
  inform(t('已保存 {0}',[reply.path]));advance=action==='next'
 }catch(e){singleError.value=message(e);inform(singleError.value)}
 finally{singleBusy.value=false;if(advance)moveEdit(1)}
}
export function chooseSaveVersion(includeTrial:boolean){
 if(popup.value!=='single-save'||singleBusy.value)return
 popup.value=''
 void applySingle(saveRequest.value,includeTrial)
}
export function singleKey(e:KeyboardEvent){
 if(!editingSingle.value||e.defaultPrevented||popup.value||e.isComposing||e.altKey)return
 const ctrl=e.ctrlKey||e.metaKey
 if(ctrl&&(e.key.toLowerCase()==='s'||e.key==='Enter')){
  e.preventDefault()
  if(!e.repeat)void applySingle(e.key==='Enter'?'next':e.shiftKey?'copy':'save')
 }else if(ctrl&&!((e.target as HTMLElement)?.closest?.('input,textarea,select,[contenteditable]'))){
  if(e.key.toLowerCase()==='z'){e.preventDefault();e.shiftKey?redoEdit():undoEdit()}
  if(e.key.toLowerCase()==='y'){e.preventDefault();redoEdit()}
 }
}
