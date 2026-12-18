<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {ChevronDown,Folder,LayoutGrid,Star,Workflow} from '@lucide/vue'
import {running} from '../jobs/run'
import {workflowOpen,workflowRunning} from '../workflow/session'
import {popup} from '../shared/browser'
import {feature,inspectorHidden,stage} from './editor'
import {choose,importing} from './imports'
import ActionMenu from '../shared/ActionMenu.vue'
import {keyOf,type FavoriteGroup} from '../domain/favorites'
import {favorites,navigationOrder,overflowPages,pages,pinGroups,previewKey,recordVisit,usePinDrag} from './navigation'
import ToolLibrary from './ToolLibrary.vue'

const nav=ref<HTMLElement>()
const strip=ref<HTMLElement>()
const hidden=ref<string[]>([])
const shortcut=ref('')
const current=computed(()=>workflowOpen.value?'workflow':previewKey.value||
 (shortcut.value&&navigationOrder.value.includes(shortcut.value)&&pages[shortcut.value].feature===feature.value?shortcut.value:feature.value))
const locked=computed(()=>running.value||workflowRunning.value||importing.value)
const startInFavorites=ref(false)
const selected=computed(()=>pinGroups.value.find(g=>g.tools.includes(current.value))?.id??current.value)
const order=computed(()=>{
 const pins=favorites.value.filter(entry=>typeof entry==='string'||entry.tools.length)
 return current.value==='workflow'||navigationOrder.value.includes(current.value)?pins:[...pins,current.value]
})
const menu=ref<InstanceType<typeof ActionMenu>>()
const opened=ref('')
const menuItems=computed(()=>{
 const group=pinGroups.value.find(g=>g.id===opened.value)
 if(!group)return []
 return [
  ...group.tools.map(id=>({label:pages[id].name,icon:pages[id].icon,run:()=>select(id),
    hint:current.value===id?'当前':pages[id].layout?'待开发':''})),
  {label:'管理常用',icon:Star,divider:true,run:()=>browse(true)}
 ]
})
function openGroup(e:MouseEvent|KeyboardEvent,group:FavoriteGroup){
 if(locked.value)return
 opened.value=group.id
 menu.value?.open(e)
}
const {dragging,start,over,drop,clear,mark}=usePinDrag(true)
function startDrag(e:DragEvent,key:string){
 if(locked.value){e.preventDefault();return}
 menu.value?.close(false)
 start(e,key)
}
watch([locked,popup],()=>{
 if(locked.value||popup.value){menu.value?.close(false);clear()}
 if(!popup.value)startInFavorites.value=false
})

async function select(id:string){
  if(locked.value)return
  const tool=pages[id]
  shortcut.value=tool.target?id:''
  popup.value=''
  recordVisit(id)
  workflowOpen.value=id==='workflow'
  previewKey.value=tool.layout?id:''
  if(tool.feature)feature.value=tool.feature
  if(tool.target){
    inspectorHidden.value=false
    stage.value='draft'
  }
  await nextTick()
  if(id==='extract'){
    await choose('files')
    return
  }
  // The shortcuts only reveal controls. Choosing a tool must not edit an existing draft.
  if(tool.target){
    const target=document.querySelector<HTMLInputElement>('#parameters input[role=switch][aria-label="'+tool.target+'"]')
    const group=target?.closest<HTMLElement>('.option-group')
    if(group){
      group.scrollIntoView({block:'nearest'})
      group.tabIndex=-1
      group.focus({preventScroll:true})
      return
    }
  }
  nav.value?.querySelector<HTMLButtonElement>('[aria-current]')?.focus({preventScroll:true})
}

function browse(mine=false){
  if(locked.value||popup.value)return
  startInFavorites.value=mine
  popup.value='tools'
}
function keys(event:KeyboardEvent){
  if(!(event.ctrlKey||event.metaKey)||event.key.toLowerCase()!=='k'||event.altKey||event.isComposing)return
  if(popup.value&&popup.value!=='tools')return
  event.preventDefault()
  if(popup.value==='tools')popup.value=''
  else browse()
}
function measure(){
  const el=strip.value
  if(!el)return
  const widths=Array.from(el.querySelectorAll('.feature-link'),item=>item.getBoundingClientRect().width)
  const gap=parseFloat(getComputedStyle(el).columnGap)||0
  hidden.value=overflowPages(order.value.map(keyOf),selected.value,widths,el.getBoundingClientRect().width,gap)
}
let observer:ResizeObserver
function observe(){
  observer.disconnect()
  if(!strip.value)return
  observer.observe(strip.value)
  strip.value.querySelectorAll('button').forEach(item=>observer.observe(item))
  measure()
}
onMounted(()=>{
  observer=new ResizeObserver(measure)
  observe()
  window.addEventListener('keydown',keys)
})
watch([order,current],observe,{flush:'post'})
onBeforeUnmount(()=>{
  observer?.disconnect()
  window.removeEventListener('keydown',keys)
})
</script>
<template>
 <nav ref="nav" class="feature-nav" aria-label="图像处理">
  <button class="tool-launch" :disabled="locked" aria-haspopup="dialog" :aria-expanded="popup==='tools'"
   title="查找工具与管理常用功能 (Ctrl / ⌘ + K)" @click="browse()" @keydown.down.prevent="browse()">
   <LayoutGrid/>全部工具<ChevronDown :size="13"/>
  </button>
  <div class="tool-strip" ref="strip" :class="{reordering:dragging}">
   <button v-for="entry in order" :key="keyOf(entry)" type="button" class="feature-link"
    :class="[mark(entry),{measuring:hidden.includes(keyOf(entry)),folder:typeof entry!=='string'}]"
    :aria-current="selected===keyOf(entry)?'page':undefined"
    :aria-label="typeof entry==='string'?pages[entry].name:entry.name"
    :aria-haspopup="typeof entry==='string'?undefined:'menu'"
    :aria-expanded="typeof entry==='string'?undefined:opened===entry.id&&!!menu?.visible"
    :disabled="locked&&(typeof entry!=='string'||current!==entry)"
    :title="locked?'处理期间不能切换功能':typeof entry==='string'?pages[entry].name+(pages[entry].layout?' · 待开发':''):entry.name+' · '+entry.tools.length+' 个工具'"
    :draggable="!locked&&(typeof entry!=='string'||navigationOrder.includes(entry))"
    @dragstart="startDrag($event,keyOf(entry))" @dragend="clear"
    @dragover="over($event,keyOf(entry))" @drop="drop($event,keyOf(entry))"
    @click="typeof entry==='string'?select(entry):openGroup($event,entry)"
    @keydown.down="typeof entry!=='string'&&openGroup($event,entry)">
    <template v-if="typeof entry==='string'">
     <component :is="pages[entry].icon"/>{{pages[entry].name}}<i v-if="pages[entry].layout" class="planned-dot" aria-hidden="true"/>
    </template>
    <template v-else>
     <Folder/><span class="folder-label">{{entry.name}}</span>
     <span v-if="selected===entry.id" class="selected-child">{{pages[current].name}}</span>
     <ChevronDown :size="13"/>
    </template>
   </button>
  </div>
  <button type="button" class="feature-link workflow-link" :aria-current="workflowOpen?'page':undefined"
   :disabled="locked&&!workflowOpen" @click="select('workflow')"><Workflow/>工作流</button>
 </nav>
 <ActionMenu ref="menu" :items="menuItems"/>
 <ToolLibrary v-if="popup==='tools'" :start-in-favorites="startInFavorites" :current="current" @select="select"/>
</template>

<style scoped>
.folder-label,.selected-child{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:clamp(76px,10vw,154px)}
.selected-child{padding-left:8px;border-left:1px solid color-mix(in srgb,var(--accent) 35%,transparent);font-size:.92em}
.feature-nav .folder[aria-expanded=true],.feature-nav .inside{background:var(--active);color:var(--accent)}
.feature-nav .folder svg:last-child{width:13px;height:13px}
.feature-link.dragging{opacity:.48}
.feature-link.before{box-shadow:inset 3px 0 var(--accent)}
.feature-link.after{box-shadow:inset -3px 0 var(--accent)}
.tool-strip.reordering .feature-link>*{pointer-events:none}
@media(max-width:930px){.selected-child{display:none}}
</style>
