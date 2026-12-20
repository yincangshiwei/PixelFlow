<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {ChevronDown,Folder,LayoutGrid,Star,Workflow} from '@lucide/vue'
import {running} from '../jobs/run'
import {workflowOpen,workflowRunning} from '../workflow/session'
import {popup,inform} from '../shared/browser'
import {singleMode,singleBusy,editingSingle} from './mode'
import {selectSingleTool,pendingEdit,applySingle,cancelEffect,editProblem} from './single'
import {catalog} from '../domain/catalog'
import Modal from '../shared/Modal.vue'
import {t} from '../i18n'
import {feature,inspectorHidden,ready,stage} from './editor'
import {choose,importing} from './imports'
import ActionMenu from '../shared/ActionMenu.vue'
import {keyOf,type FavoriteGroup} from '../domain/favorites'
import {activeShortcut as shortcut,favorites,navigationOrder,overflowPages,visiblePages as pages,pinGroups,previewKey,fileBusy,recordVisit,usePinDrag} from './navigation'
import ToolLibrary from './ToolLibrary.vue'

const nav=ref<HTMLElement>()
const strip=ref<HTMLElement>()
const hidden=ref<string[]>([])
const current=computed(()=>{
 if(singleMode.value&&!editingSingle.value)return ''
 if(workflowOpen.value)return 'workflow'
 if(previewKey.value&&pages.value[previewKey.value])return previewKey.value
 if(shortcut.value&&navigationOrder.value.includes(shortcut.value)&&pages.value[shortcut.value]?.feature===feature.value)return shortcut.value
 return pages.value[feature.value]?feature.value:''
})
const locked=computed(()=>fileBusy.value||running.value||workflowRunning.value||importing.value||singleBusy.value)
const startInFavorites=ref(false)
const selected=computed(()=>pinGroups.value.find(g=>g.tools.includes(current.value))?.id??current.value)
const order=computed(()=>{
 const pins=favorites.value.filter(entry=>typeof entry==='string'||entry.tools.length)
 return !current.value||current.value==='workflow'||navigationOrder.value.includes(current.value)?pins:[...pins,current.value]
})
const menu=ref<InstanceType<typeof ActionMenu>>()
const opened=ref('')
const menuItems=computed(()=>{
 const group=pinGroups.value.find(g=>g.id===opened.value)
 if(!group)return []
 return [
  ...group.tools.map(id=>({label:pages.value[id].name,icon:pages.value[id].icon,run:()=>select(id),
    hint:current.value===id?'当前':pages.value[id].layout?'待开发':''})),
  {label:'管理常用',icon:Star,divider:true,run:()=>browse(true)}
 ]
})
function openGroup(e:MouseEvent|KeyboardEvent,group:FavoriteGroup){
 if(locked.value)return
 opened.value=group.id
 menu.value?.open(e)
}
const {dragging,start,over,drop,clear,mark}=usePinDrag(true)
watch([singleMode,editingSingle],()=>{
 menu.value?.close(false)
 clear()
},{flush:'sync'})
function startDrag(e:DragEvent,key:string){
 if(locked.value){e.preventDefault();return}
 menu.value?.close(false)
 start(e,key)
}
watch([locked,popup],()=>{
 if(locked.value||popup.value){menu.value?.close(false);clear()}
 if(!popup.value)startInFavorites.value=false
})

const requestedTool=ref('')
function focusShortcut(id:string){
  const group=document.querySelector<HTMLElement>('#parameters [data-shortcut="'+id+'"]')
  if(!group)return false
  if(document.activeElement===group)return true
  group.scrollIntoView({block:'nearest'})
  group.tabIndex=-1
  group.focus({preventScroll:true})
  return true
}
// 预设加载会重新创建参数面板。等面板就绪再定位，不模拟点击或写最近使用。
watch([ready,shortcut],([loaded,id])=>{
  if(loaded&&id&&current.value===id&&!popup.value)focusShortcut(id)
},{flush:'post'})
async function finishSwitch(apply:boolean){
  if(singleBusy.value||popup.value!=='single-switch')return
  const id=requestedTool.value
  if(apply){
    if(!await applySingle('apply'))return
  }else cancelEffect()
  popup.value=''
  await select(id)
}
async function select(id:string){
  if(locked.value||!Object.hasOwn(pages.value,id))return
  const tool=pages.value[id]
  if(singleMode.value){
    popup.value=''
    if(id==='extract'){recordVisit(id);await choose('files');return}
    if(!tool.feature)return
    if(pendingEdit.value&&tool.feature!==feature.value){
      requestedTool.value=id
      popup.value='single-switch'
      return
    }
    selectSingleTool(tool.feature,id==='matting')
    if(!editingSingle.value)return inform(t('请先添加素材'))
    if(feature.value!==tool.feature)return
  }
  shortcut.value=tool.target?id:''
  popup.value=''
  recordVisit(id)
  workflowOpen.value=id==='workflow'
  previewKey.value=tool.layout||tool.fileTool?id:''
  if(tool.fileTool){inspectorHidden.value=false;stage.value='source'}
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
  // 定位到对应控件，快捷入口不改写已有草稿。
  if(tool.target&&focusShortcut(tool.id))return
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
 <nav ref="nav" class="feature-nav" :aria-label="$t('图像处理')">
  <button class="tool-launch" :disabled="locked" aria-haspopup="dialog" :aria-expanded="popup==='tools'"
   :title="$t('查找工具与管理常用功能 (Ctrl / ⌘ + K)')" @click="browse()" @keydown.down.prevent="browse()">
   <LayoutGrid/>{{ $t("工具箱") }}<ChevronDown :size="13"/>
  </button>
  <div class="tool-strip" ref="strip" :class="{reordering:dragging}">
   <button v-for="entry in order" :key="keyOf(entry)" type="button" class="feature-link"
    :class="[mark(entry),{measuring:hidden.includes(keyOf(entry)),folder:typeof entry!=='string'}]"
    :aria-current="selected===keyOf(entry)?'page':undefined"
    :aria-label="typeof entry==='string'?$t(pages[entry].name):entry.name"
    :aria-haspopup="typeof entry==='string'?undefined:'menu'"
    :aria-expanded="typeof entry==='string'?undefined:opened===entry.id&&!!menu?.visible"
    :disabled="locked&&(typeof entry!=='string'||current!==entry)"
    :title="locked?$t('处理期间不能切换功能'):typeof entry==='string'?$t(pages[entry].name)+(pages[entry].layout?$t(' · 待开发'):''):entry.name+' · '+entry.tools.length+$t(' 个工具')"
    :draggable="!locked&&(typeof entry!=='string'||navigationOrder.includes(entry))"
    @dragstart="startDrag($event,keyOf(entry))" @dragend="clear"
    @dragover="over($event,keyOf(entry))" @drop="drop($event,keyOf(entry))"
    @click="typeof entry==='string'?select(entry):openGroup($event,entry)"
    @keydown.down="typeof entry!=='string'&&openGroup($event,entry)">
    <template v-if="typeof entry==='string'">
     <component :is="pages[entry].icon"/>{{$t(pages[entry].name)}}<i v-if="pages[entry].layout" class="planned-dot" aria-hidden="true"/>
    </template>
    <template v-else>
     <Folder/><span class="folder-label">{{entry.name}}</span>
     <span v-if="selected===entry.id" class="selected-child">{{$t(pages[current].name)}}</span>
     <ChevronDown :size="13"/>
    </template>
   </button>
  </div>
  <button v-if="!singleMode" type="button" class="feature-link workflow-link" :aria-current="workflowOpen?'page':undefined"
   :disabled="locked&&!workflowOpen" @click="select('workflow')"><Workflow/>{{ $t("工作流") }}</button>
 </nav>
 <ActionMenu ref="menu" :items="menuItems"/>
 <ToolLibrary v-if="popup==='tools'" :start-in-favorites="startInFavorites" :current="current" @select="select"/>
 <Modal v-if="popup==='single-switch'" small :locked="singleBusy" :title="$t('切换到「{0}」？',[$t(pages[requestedTool].name)])">
  <p>{{$t('「{0}」有尚未应用的调整。应用后可以撤销，原文件保持不变。',[$t(catalog[feature].name)])}}</p>
  <p v-if="editProblem" class="warning" role="status">{{editProblem}}</p>
  <div class="end switch-choice">
   <button :disabled="singleBusy" class="quiet danger" @click="finishSwitch(false)">{{$t('放弃调整')}}</button>
   <button :disabled="singleBusy" autofocus @click="popup=''">{{$t('继续编辑')}}</button>
   <button class="primary" :disabled="!!editProblem" @click="finishSwitch(true)">{{$t('应用并切换')}}</button>
  </div>
 </Modal>
</template>

<style scoped>
.switch-choice{flex-wrap:wrap}.switch-choice .danger{margin-right:auto}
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
