import {computed,ref,watch} from 'vue'
import {type Item,statusText,full} from '../domain/catalog'
import {running,lastBatch} from '../jobs/run'
import {active,items,itemById,matches,statuses,checked,remove,query,filter,sourceIds} from './materials'
import {mode,stage,compare,planned} from './editor'
import {log} from '../jobs/logs'
import {confirmAction,load,persist,popup} from '../shared/browser'
import {t} from '../i18n'
import {singleMode,hasDraft,directory,folderView,singleBusy} from './mode'
import {within} from './folders'

export const results=computed(()=>stage.value==='results')
export const resultRows=computed(()=>lastBatch.value?.rows??[])
export const resultIndex=computed(()=>new Map(resultRows.value.map(row=>[row.item.id,row])))
export const collection=computed(()=>results.value?resultRows.value.map(row=>row.item):items.value)
// 原图目录还决定下一次运行的范围。看成片时独立筛选，避免隐藏跨目录勾选和合并文档。
const resultDirectory=ref('')
export const viewDirectory=computed({
 get:()=>results.value?resultDirectory.value:directory.value,
 set:path=>{if(results.value)resultDirectory.value=path;else directory.value=path}
})
watch([folderView,items,()=>results.value&&lastBatch.value?.job_id],()=>{resultDirectory.value=''})
// 只将基础处理的多份成片映射回原图。文档即使只含一张图，也不能据此操作原图。
function sourceOf(id:string){
 if(lastBatch.value?.feature!=='basic_process')return id
 const inputs=resultIndex.value.get(id)?.inputs
 return inputs?.length===1?inputs[0]:id
}
const selectionId=(id:string)=>results.value?sourceOf(id):id
export const canSelect=(id:string)=>sourceIds.value.has(selectionId(id))
export const isSelected=(id:string)=>checked.value.has(selectionId(id))
// “已勾选”视图里暂留刚取消的行，防止双击的第二下落到下一张图。
const heldRow=ref('')
export const visible=computed(()=>!viewDirectory.value&&filter.value==='all'&&!query.value.trim()?collection.value:
 collection.value.filter(it=>{
   if(!within(it,viewDirectory.value))return false
   const id=selectionId(it.id)
   return id===heldRow.value||matches(it,results.value?output(it):'',id)
 }))
// 历史结果或合并后的文档可能没有对应的当前源图，仍可双击查看。
export const selectable=computed(()=>{
 if(!results.value)return visible.value
 // 按首次出现的次序去重，反选和 Shift 连选都只处理每张原图一次。
 const sources=new Map<string,Item>()
 for(const row of visible.value){
   const id=sourceOf(row.id)
   if(sources.has(id))continue
   const item=itemById(id)
   if(item)sources.set(id,item)
 }
 return [...sources.values()]
})
export const all=computed(()=>!!selectable.value.length&&(checked.value.size===items.value.length||
 selectable.value.every(x=>checked.value.has(x.id))))
export const some=computed(()=>!!checked.value.size&&!all.value&&selectable.value.some(x=>checked.value.has(x.id)))
export const focused=computed(()=>visible.value.find(x=>x.id===active.value))
export const focusedRow=computed(()=>resultIndex.value.get(active.value))
export const previousMode=ref<'grid'|'list'>('grid')
const sizes={small:1,normal:1.4,large:2}
type GridSize=keyof typeof sizes
export const gridZoom=ref(sizes[load<GridSize>('gallerySize','small')]??sizes.small)
export const density=computed<GridSize|'custom'>({
 get:()=>(Object.keys(sizes) as GridSize[]).find(size=>sizes[size]===gridZoom.value)??'custom',
 set:size=>{
  if(size==='custom')return
  gridZoom.value=sizes[size]
  persist('gallerySize',size)
 }
})

export const output=(it:Item)=>resultIndex.value.get(it.id)?.path||''
export const target=(it:Item)=>results.value?output(it):planned.value.get(it.id)?.path||''
export const completed=(it:Item)=>statuses[it.id]==='ok'
export const label=(it:Item)=>statusText[statuses[it.id]||'waiting']
export const showImage=(it:Item)=>!results.value||completed(it)
export const nameOf=(it:Item)=>results.value&&completed(it)?output(it).split(/[\\/]/).at(-1)!:it.name
export const dirOf=(it:Item)=>results.value&&completed(it)?output(it).replace(/[\\/][^\\/]*$/,''):it.dir
export const pathOf=(it:Item)=>results.value&&completed(it)?output(it):full(it)
export function pick(id:string){
 active.value=id
 mode.value='single'
}
export function tryCurrent(){
 if(singleMode.value||running.value||results.value||!focused.value)return
 mode.value='single'
 stage.value='draft'
}
export function inspect(it:Item){active.value=it.id;popup.value='details'}
let anchor=''
let holdTimer=0
function releaseRow(){
 clearTimeout(holdTimer)
 heldRow.value=''
}
watch([query,filter,stage,mode,items,checked],releaseRow,{flush:'sync'})
watch([query,filter,stage,items],()=>{anchor=''})
function setRows(rows:Item[],value:boolean|'invert'){
 const next=new Set(checked.value)
 for(const {id} of rows){
   if(value==='invert'?!next.has(id):value)next.add(id)
   else next.delete(id)
 }
 checked.value=next
}
export function selectAll(){
 if(singleMode.value||running.value||!selectable.value.length)return
 anchor=''
 if(selectable.value.length===items.value.length)checked.value=all.value?new Set():sourceIds.value
 else setRows(selectable.value,!all.value)
}
export function selectVisible(value:boolean|'invert',directory?:string){
 if(running.value)return
 anchor=''
 setRows(selectable.value.filter(it=>directory===undefined||it.dir===directory),value)
}
export function toggle(rowId:string,shift=false,photo=false){
 const id=selectionId(rowId)
 if(singleMode.value||running.value||!sourceIds.value.has(id))return
 const previous=checked.value,priorAnchor=anchor
 const rows=selectable.value
 const start=shift&&anchor?rows.findIndex(it=>it.id===anchor):-1
 const end=rows.findIndex(it=>it.id===id)
 if(end<0)return
 if(start>=0){
   setRows(rows.slice(Math.min(start,end),Math.max(start,end)+1),previous.has(anchor))
 }else{
   anchor=id
   setRows([rows[end]],!previous.has(id))
 }
 if(photo&&filter.value==='selected'&&!checked.value.has(id)){
   heldRow.value=id
   holdTimer=window.setTimeout(releaseRow,500)
 }
 const applied=checked.value
 // 浏览器在 dblclick 前会先分发两个 click。只撤销本次首击，不覆盖后来的操作。
 return ()=>{
   if(!running.value&&checked.value===applied){checked.value=previous;anchor=priorAnchor}
 }
}
export function clearFilter(){query.value='';filter.value='all'}
export async function dropEntries(ids:string[],action?:'移除所选'|'清空工作区'){
 if(running.value||singleBusy.value||!ids.length)return
 const drafts=ids.some(hasDraft)
 if(action||drafts){
   const detail=[drafts?t('所选素材包含未保存的单图编辑，仍要移出列表？'):'',
     action?t('从工作区移出 {0} 张素材？不会删除本地文件。',[ids.length]):''].filter(Boolean).join('\n')
   if(!await confirmAction(t(action||'移出列表'),detail))return
   if(running.value||singleBusy.value||ids.some(id=>!itemById(id)||!drafts&&hasDraft(id)))return
 }
 if(!await remove(ids))return
 const count=ids.length
 log('info',()=>t('已移出 {0} 张素材',[count]));popup.value=''
}
watch(mode,m=>{
 if(m==='single')return
 previousMode.value=m
 compare.value=false
 if(stage.value==='draft')stage.value='source'
},{flush:'sync'})
watch(stage,(s,previous)=>{
 compare.value=false
 if(previous==='results')active.value=sourceOf(active.value)
},{flush:'sync'})
watch(visible,list=>{
 if(!list.length&&!singleMode.value&&stage.value==='draft')stage.value='source'
 if(list.length&&!list.some(x=>x.id===active.value)){
   const source=selectionId(active.value)
   active.value=(results.value&&list.find(row=>sourceOf(row.id)===source)||list[0]).id
 }
})
