import {computed,ref} from 'vue'
import {features} from '../domain/catalog'
import {dissolve,flatten,folderList,keyOf,locate,moveFavorite,readFavorites,restoreHiddenFavorites,visibleFavorites,without,type Favorite} from '../domain/favorites'
import {confirmAction,load,persist,popup} from '../shared/browser'
import {defaultFeature,firstPage,pages,recentTools,toolDirectory} from './tools'
import {editingSingle,singleMode} from './mode'
import {t} from '../i18n'

export const pageIcon=(id:string)=>pages[id].icon
const defaultOrder:readonly string[]=[defaultFeature,...features.filter(id=>id!==defaultFeature)]
const layoutKey='favoriteLayout.v1'
function known(value:unknown):string[]{
  if(!Array.isArray(value))return []
  return [...new Set(value.filter(id=>typeof id==='string'&&Object.hasOwn(pages,id)))]
}
// Preserve explicit empty pin lists. Only the original navigation order omitted unlisted features.
function initialLayout(){
 const old=known(load('navigationOrder',[])).filter(id=>defaultOrder.includes(id))
 const legacy=load<unknown>('pinnedTools',null)
 const fallback=Array.isArray(legacy)?known(legacy).filter(id=>id!=='workflow'):[...new Set([...old,...defaultOrder])]
 return readFavorites(load(layoutKey,null),Object.keys(pages),fallback)
}
export const currentTools=computed(()=>toolDirectory(singleMode.value,editingSingle.value))
export const visiblePages=computed(()=>currentTools.value.pages)
const visible=(id:string)=>Object.hasOwn(visiblePages.value,id)
const storedFavorites=ref<Favorite[]>(initialLayout())
const storedGroups=computed(()=>folderList(storedFavorites.value))
export const favorites=computed(()=>singleMode.value?visibleFavorites(storedFavorites.value,visible):storedFavorites.value)
export const pinGroups=computed(()=>folderList(favorites.value))
export const navigationOrder=computed(()=>flatten(favorites.value))
// 仅在创建工作区时取一次。编辑中拖动、固定或恢复默认不应切走当前页面。
const startup=firstPage(navigationOrder.value,currentTools.value)
export const startupFeature=startup.feature
export const activeShortcut=ref(startup.shortcut)
export const previewKey=ref(startup.preview)
export const plannedPage=computed(()=>pages[previewKey.value]?.layout?pages[previewKey.value]:undefined)
export const filePage=computed(()=>pages[previewKey.value]?.fileTool?pages[previewKey.value]:undefined)
export const fileBusy=ref(false)
const defaults=computed(()=>defaultOrder.filter(visible))
export const atDefault=computed(()=>favorites.value.length===defaults.value.length&&favorites.value.every((e,i)=>e===defaults.value[i]))
const visits=ref(known(load('recentTools',[])).slice(0,12))
export const recent=computed(()=>recentTools(visits.value,currentTools.value))
export const storageWarning=ref(false)
export function recordVisit(id:string){
  if(!visible(id))return
  visits.value=recentTools([id,...visits.value]).slice(0,12)
  persist('recentTools',visits.value)
}
function save(updated:Favorite[]){
 if(updated===favorites.value)return
 const layout=singleMode.value?restoreHiddenFavorites(storedFavorites.value,updated,visible):updated
 storedFavorites.value=layout
 storageWarning.value=!persist(layoutKey,layout)
 if(!storageWarning.value)persist('pinnedTools',flatten(layout))
}
export function togglePin(id:string){
 if(id==='workflow'||!visible(id))return
 save(navigationOrder.value.includes(id)?without(favorites.value,id):[...favorites.value,id])
}
export function movePin(key:string,parent:string,index=Number.MAX_SAFE_INTEGER){
 save(moveFavorite(favorites.value,key,parent,index))
}
export function groupError(name:string,except=''){
 const text=name.trim()
 if(!text)return '请输入分组名称'
 if(text.length>30)return '分组名称最多 30 个字符'
 if(storedGroups.value.some(g=>g.id!==except&&g.name===text))return '已有同名分组'
 if(['工具箱','工作流','管理常用','直接显示在顶栏','新建分组'].includes(text))return '请换一个分组名称'
 return ''
}
export function saveGroup(name:string,editing='',tool=''){
 if(groupError(name,editing))return
 const layout=favorites.value
 let id=editing
 if(editing)save(layout.map(e=>typeof e!=='string'&&e.id===editing?{...e,name:name.trim()}:e))
 else{
  let n=1
  while(storedGroups.value.some(g=>g.id==='folder-'+n))n++
  id='folder-'+n
  const next=[...layout,{id,name:name.trim(),tools:[]}]
  save(tool?moveFavorite(next,tool,id,0):next)
 }
 return id
}
export function removeGroup(id:string){save(dissolve(favorites.value,id))}
export async function resetOrder(){
 if(pinGroups.value.length){
  const layout=favorites.value
  const question=singleMode.value?t('将恢复单图工具的默认顺序和分组，隐藏的工具保持原位。确定继续？'):
    t('恢复默认顺序将解散全部常用分组，并恢复最初固定的六个工具。确定继续？')
  if(!await confirmAction(t('恢复默认顺序'),question))return
  if(popup.value!=='tools'||favorites.value!==layout)return
 }
 save(defaults.value.slice())
}

// The same drag rules apply to the horizontal menu and the vertical favorites list.
export function usePinDrag(horizontal=false){
 const dragging=ref('')
 const target=ref<{key:string,side:'before'|'after'|'inside',parent:string,index:number}>()
 function start(e:DragEvent,key:string){
  if(!e.dataTransfer||!locate(favorites.value,key)){e.preventDefault();return}
  e.dataTransfer.effectAllowed='move'
  e.dataTransfer.setData('application/x-pixelflow-favorite',key)
  dragging.value=key
 }
 function clear(){dragging.value='';target.value=undefined}
 function over(e:DragEvent,key:string){
  const layout=favorites.value,src=locate(layout,dragging.value),dst=locate(layout,key)
  if(!src||!dst||!e.dataTransfer)return
  e.preventDefault()
  target.value=undefined
  if(key===dragging.value||dst.parent&&typeof src.entry!=='string'){
   e.dataTransfer.dropEffect='none';return
  }
  e.dataTransfer.dropEffect='move'
  const rect=(e.currentTarget as HTMLElement).getBoundingClientRect()
  const fraction=horizontal?(e.clientX-rect.left)/rect.width:(e.clientY-rect.top)/rect.height
  const center=fraction>=.24&&fraction<=.76
  if(typeof dst.entry!=='string'&&typeof src.entry==='string'&&center){
   target.value={key,side:'inside',parent:key,index:dst.entry.tools.length}
   return
  }
  const same=dst.parent===src.parent
  const after=same&&center?src.index<dst.index:fraction>.5
  const index=dst.index+Number(after)-Number(same&&src.index<dst.index)
  target.value={key,side:after?'after':'before',parent:dst.parent,index}
 }
 function drop(e:DragEvent,key:string){
  if(!dragging.value)return
  over(e,key)
  if(target.value?.key===key)movePin(dragging.value,target.value.parent,target.value.index)
  clear()
 }
 function mark(entry:Favorite){
  const key=keyOf(entry)
  return {dragging:dragging.value===key,[target.value?.side??'']:target.value?.key===key}
 }
 return {dragging,target,start,over,drop,clear,mark}
}

// Reserve space for the current page even when it isn't pinned.
export function overflowPages(order:string[],selected:string,widths:number[],available:number,gap:number){
  const index=order.indexOf(selected)
  let remaining=available-(index<0?0:widths[index]+gap)
  return order.filter((key,i)=>{
    if(key===selected)return false
    remaining-=widths[i]+gap
    return remaining < -gap
  })
}
