import {computed,reactive,ref} from 'vue'
import {clone,defaults,singleDefaults,features,type Feature} from '../domain/catalog'
import {drafts as fileDrafts,fileDefaults,fileParameters,type FileTool} from '../fileTools/session'
import {filePage} from './navigation'
import {pages} from './tools'
import {changedSingleParams} from '../domain/singleParams'
import {feature,drafts,layerIndex,formOK,optionsFor,recalculate} from './editor'
import {confirmAction,inform,message,popup,download} from '../shared/browser'
import {log} from '../jobs/logs'
import {runtime} from './runtimeSettings'
import {singleMode,editingSingle,singleTrial} from './mode'
import {t} from '../i18n'
import {cropOverrides,sizePreview} from './cropOverrides'

type PresetFeature=Feature|FileTool
type Profile={name:string,data:Record<string,unknown>}
const records=reactive<Partial<Record<PresetFeature,Profile[]>>>({})
export const chosen=reactive<Partial<Record<PresetFeature,string>>>({})
const base=reactive({...defaults(),...fileDefaults()})
const isFileTool=(f:PresetFeature):f is FileTool=>Object.hasOwn(fileDrafts,f)
export const presetFeature=computed<PresetFeature>(()=>(filePage.value?.id as FileTool|undefined)??feature.value)
export const presetTitle=computed(()=>pages[presetFeature.value].name)
const api=window.pixelHost.engine
const args=(f:PresetFeature)=>({feature_id:f,schema_version:1 as const})
export const nameInput=ref('')
export const editMode=ref<'save'|'import'|'rename'>('save')
export const renderKey=ref(0)
export const profilesFor=(f:PresetFeature)=>records[f]||[]
export const profiles=computed(()=>profilesFor(presetFeature.value))
export const selectedName=computed(()=>chosen[presetFeature.value]||'default')
const signature=(data:unknown)=>JSON.stringify(data,(_,item)=>item&&typeof item==='object'&&!Array.isArray(item)?
  Object.fromEntries(Object.entries(item).sort(([a],[b])=>a.localeCompare(b))):item)
export const modified=computed(()=>{
  const f=presetFeature.value
  const saved=profiles.value.find(x=>x.name===selectedName.value)
  if(isFileTool(f))return signature(fileParameters(f))!==signature(saved?.data??base[f])
  if(singleTrial.value==='matting')return false
  if(editingSingle.value&&!saved)return changedSingleParams(f,drafts)
  return signature(drafts[f])!==signature(saved?.data??base[f])
})
const imported=ref<Record<string,unknown>>({})
function dataFor(f:PresetFeature,options:Record<string,unknown>){
 if(isFileTool(f))return {...fileDefaults()[f],...clone(options)}
 const copy=clone(options)
 delete copy.keep_matting
 if(f==='upscale'&&copy.engines&&typeof copy.engines==='object')
   copy.engines={...defaults().upscale.engines,...copy.engines}
 return Object.assign(defaults()[f],copy)
}
function snapshot(f:PresetFeature){
 if(isFileTool(f))return clone(fileParameters(f))
 const options=optionsFor(f)
 delete options.keep_matting
 return options
}
function apply(f:PresetFeature,name:string,savingCurrent=false){
 const profile=records[f]?.find(x=>x.name===name)
 if(isFileTool(f)){
   // 改名的原地开关只属于本次操作，不从预设、导入文件或上次启动中恢复。
   if(f==='rename'&&!savingCurrent)delete fileDrafts.rename.in_place
   Object.assign(fileDrafts[f],clone(profile?.data??base[f]))
   chosen[f]=profile?.name??'default'
   renderKey.value++
   return
 }
 if(name==='default'&&f==='transparent_image'){
   base.transparent_image.matting_model=runtime.model
   base.transparent_image.matting_refine=false
 }
 Object.assign(drafts[f],clone(profile?.data??(editingSingle.value?singleDefaults(runtime.model)[f]:base[f])))
 if(f==='basic_process'){
   if(editingSingle.value)drafts.basic_process.sizes=[]
   else if(!savingCurrent){cropOverrides.clear();sizePreview.value=0}
 }
 chosen[f]=profile?.name??'default'
 renderKey.value++
 layerIndex.value=0
 recalculate()
}
export async function readPresets(refresh=false){
 const initial=await api['feature.list']({})
 for(const f of [...features,...Object.keys(fileDrafts) as FileTool[]]){
  try{
   const data=initial.features.find(x=>x.feature_id===f)?.defaults
   if(data)Object.assign(base[f],dataFor(f,data))
   const list=await api['preset.list'](args(f))
   const all:Profile[]=[]
   for(const name of list.names){
    if(name==='default')continue
    try{
     const preset=await api['preset.peek']({...args(f),name})
     all.push({name,data:dataFor(f,preset.options)})
    }catch(e){log('warn',()=>t('预设不可用 · ')+name,()=>message(e),undefined,'',f)}
   }
   records[f]=all
   if(refresh)chosen[f]=list.selected
   else apply(f,list.selected)
  }catch(e){log('error',()=>t('预设库读取失败，已保留原件'),()=>message(e),undefined,'',f)}
 }
 recalculate()
}
let presetRequest=0
export const loadingPreset=ref(false)
export async function selectPreset(name:string){
 const f=presetFeature.value,version=renderKey.value,seq=++presetRequest
 const single=singleMode.value,editing=editingSingle.value
 loadingPreset.value=true
 try{
  // 单图草稿只读预设内容，保留批量工作台下次启动时的选择。
  const loaded=await api[single?'preset.peek':'preset.load']({...args(f),name})
  if(seq!==presetRequest||version!==renderKey.value||single!==singleMode.value||editing!==editingSingle.value||
     (single||isFileTool(f))&&presetFeature.value!==f)return
  const record=records[f]?.find(row=>row.name===name)
  if(record)record.data=dataFor(f,loaded.options)
  apply(f,name)
 }catch(e){inform(message(e))}
 finally{if(seq===presetRequest)loadingPreset.value=false}
}
export function openSave(mode:'save'|'rename'='save'){
 if(mode==='save'&&!formOK())return
 nameInput.value=selectedName.value==='default'?'':selectedName.value
 editMode.value=mode
 popup.value='save'
}
export const collision=computed(()=>profiles.value.some(x=>x.name===nameInput.value.trim()))
export const nameError=computed(()=>{
 const name=nameInput.value.trim()
 if(!name)return '请输入预设名称'
 if(/^(default|默认|默认预设)$/i.test(name)||/[\\/:*?"<>|]/.test(name))return '请更换名称，默认预设和路径符号不可用'
 if(editMode.value==='rename'&&collision.value)return '已存在同名预设'
 return ''
})
const saving=ref(false)
export async function save(){
 if(nameError.value||saving.value)return
 const f=presetFeature.value,name=nameInput.value.trim(),old=selectedName.value
 const list=records[f]??(records[f]=[])
 saving.value=true
 try{
  if(editMode.value==='rename'){
    const state=await api['preset.rename']({...args(f),name:old,new_name:name})
    const record=list.find(x=>x.name===old)
    if(record)record.name=name
    chosen[f]=state.selected
  }else{
    const options=editMode.value==='import'?clone(imported.value):snapshot(f)
    const result=await api['preset.save']({...args(f),name,options,overwrite:collision.value})
    records[f]=[...list.filter(x=>x.name!==name),{name,data:dataFor(f,result.options)}]
    apply(f,name,editMode.value==='save')
  }
  popup.value=''
  inform(t('{0} · 已保存「{1}」',[t(pages[f].name),name]))
 }catch(e){inform(message(e))}
 finally{saving.value=false}
}
export async function removePreset(){
 const f=presetFeature.value,name=selectedName.value,version=renderKey.value
 if(name==='default'||saving.value||loadingPreset.value)return
 const current=()=>presetFeature.value===f&&selectedName.value===name&&version===renderKey.value
 saving.value=true
 try{
  if(!await confirmAction(t('删除预设'),t('删除「{0}」并恢复默认参数？',[name])))return
  if(popup.value!=='presets'||!current()||loadingPreset.value)return
  await api['preset.delete']({...args(f),name})
  records[f]=profilesFor(f).filter(x=>x.name!==name)
  if(!current())return
  apply(f,'default')
  if(popup.value==='presets')popup.value=''
 }catch(e){inform(message(e))}
 finally{saving.value=false}
}
export function exportPreset(){
 popup.value=''
 if(!formOK())return
 const f=presetFeature.value
 download((selectedName.value==='default'?pages[f].name:selectedName.value)+'.json',
   JSON.stringify({...args(f),options:snapshot(f)},null,2))
}
export async function importPreset(file:File){
 const f=presetFeature.value
 try{
  if(file.size>3*1024*1024)throw Error('预设文件超过 3 MB')
  const data=JSON.parse((await file.text()).replace(/^\uFEFF/,''))
  if(data.feature_id&&data.feature_id!==f)throw Error('请切换到匹配的功能再导入此预设')
  if((data.schema_version??data.version??1)!==1)throw Error('不支持此预设版本')
  const options=data.options??data
  if(typeof options!=='object'||!options||!Object.keys(options).length)throw Error('未找到当前功能的有效参数')
  const result=await api['preset.validate']({...args(f),options,legacy:!data.feature_id})
  if(f!==presetFeature.value)return
  imported.value=result.options
  delete imported.value.keep_matting
  nameInput.value=file.name.replace(/\.json$/i,'')
  editMode.value='import';popup.value='save'
 }catch(e){popup.value='';inform(message(e))}
}
