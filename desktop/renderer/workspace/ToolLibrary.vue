<script setup lang="ts">
import {computed,nextTick,onMounted,ref,watch} from 'vue'
import {
  LayoutGrid,Star,Clock3,SlidersHorizontal,Folders,Layers,ScanLine,Files,Workflow,
  Search,X,SearchX,Pin
} from '@lucide/vue'
import {popup} from '../shared/browser'
import {drafts} from './editor'
import {mattingStatus,upscaleStatus,imageSrStatus,system,settingsPage} from './runtimeSettings'
import {currentTools,previewKey,navigationOrder,recent,togglePin} from './navigation'
import {folderView,editingSingle,singleMode} from './mode'
import {leaveEdit} from './single'
import {workflowOpen} from '../workflow/session'
import {groups,searchTools,type Tool} from './tools'
import FavoriteTools from './FavoriteTools.vue'
import '../styles/tools.css'
import {diagnostic,t as translate} from '../i18n'

const props=defineProps<{current:string,startInFavorites?:boolean}>()
const emit=defineEmits<{select:[id:string]}>()
const dialog=ref<HTMLDialogElement>()
const search=ref<HTMLInputElement>()
const list=ref<HTMLElement>()
const category=ref(props.startInFavorites?'我的常用':'工具箱')
const query=ref('')
const icons=[SlidersHorizontal,Folders,Layers,ScanLine,Files,Workflow]
const categories=computed(()=>groups.map((name,i)=>({
  name,icon:icons[i],items:currentTools.value.items.filter(t=>t.group===name)
})).filter(group=>group.items.length))
const tabs=computed(()=>[
  {name:'工具箱',icon:LayoutGrid,count:currentTools.value.items.length},
  {name:'我的常用',icon:Star,count:navigationOrder.value.length},
  {name:'最近使用',icon:Clock3,count:recent.value.length},
  ...categories.value.map(({name,icon,items})=>({name,icon,count:items.length}))
])
const searching=computed(()=>!!query.value.trim())
const sections=computed(()=>{
  if(searching.value)return [{name:'搜索结果',items:searchTools(query.value,translate,currentTools.value)}]
  const name=category.value
  if(name==='最近使用'){
    return [{name,items:recent.value.map(id=>currentTools.value.pages[id])}]
  }
  if(singleMode.value&&name==='工具箱')return [{name:'单图模式',items:currentTools.value.items}]
  return categories.value.filter(group=>name==='工具箱'||name===group.name)
})
const first=computed(()=>sections.value[0]?.items[0])
function toolHint(tool:Tool){
  const description=translate(tool.description)
  if(tool.task)return translate(tool.task)+translate(' · 待开发 · ')+description
  if(tool.target&&tool.feature)return translate(currentTools.value.pages[tool.feature].name)+' · '+description
  return description
}
function choose(name:string){
  category.value=name
  query.value=''
}
function reset(){
  choose('工具箱')
  search.value?.focus()
}
function open(id:string){
  if(!currentTools.value.links.some(tool=>tool.id===id))return emit('select',id)
  if(id==='agentSettings'||id==='diagnosticSettings'){
    settingsPage.value=id==='agentSettings'?'agent':'diagnostics'
    popup.value='settings'
    return
  }
  popup.value=''
  if(id!=='batchAcceleration'&&id!=='deviceInfo')workflowOpen.value=false
  if(id==='folderView'){
    if(editingSingle.value)leaveEdit()
    previewKey.value=''
    folderView.value=true
    return
  }
  nextTick(()=>document.getElementById(id)?.click())
}
function submit(event:KeyboardEvent){
  if(!event.isComposing&&first.value&&searching.value)open(first.value.id)
}
const engineState=computed(()=>{
  const matting=mattingStatus(drafts.transparent_image.matting_model)
  const sr=system.value?.imagesr
  const useSR=drafts.upscale.engine==='imagesr'
  return {
    matting:{ready:matting.startsWith('已就绪'),title:mattingStatus(drafts.transparent_image.matting_model,translate)},
    upscale:{ready:useSR?!!(sr?.ready&&sr.weights):upscaleStatus.value.startsWith('已就绪'),
      title:diagnostic(useSR?imageSrStatus.value:upscaleStatus.value)}
  }
})
function focusFirst(){list.value?.querySelector<HTMLButtonElement>('.tool-open')?.focus()}
watch([query,category],()=>nextTick(()=>list.value?.scrollTo(0,0)))
onMounted(()=>{
  dialog.value?.showModal()
  search.value?.focus()
})
</script>
<template>
<Teleport to="#modals">
 <dialog class="tool-library" :class="{'single-catalog':singleMode}" ref="dialog" :aria-label="$t('工具箱')" @cancel.prevent="popup=''" @click.self="popup=''">
  <div class="library-frame">
   <header class="library-head">
    <h2><LayoutGrid/>{{ $t("工具箱") }}</h2>
    <div class="tool-search">
     <Search/>
     <input type="search" :aria-label="$t('搜索工具')" :placeholder="singleMode?$t('搜索工具或用途，如抠图、压缩、DPI'):$t('搜索工具、用途或清单编号，如改名、压缩、A01')" v-model="query" ref="search"
       @keydown.enter.prevent="submit" @keydown.down.prevent="focusFirst" @keydown.esc.prevent="popup=''">
     <button v-if="query" class="icon quiet" :aria-label="$t('清空搜索')" @click="query='';search?.focus()"><X/></button>
     <kbd v-else>Ctrl / ⌘ K</kbd>
    </div>
    <button class="icon quiet library-close" :aria-label="$t('关闭工具箱')" @click="popup=''"><X/></button>
   </header>
   <nav class="tool-categories" :aria-label="$t('工具分类')">
    <button v-for="tab in tabs" :key="tab.name" class="quiet" :aria-label="$t(tab.name)"
      :aria-pressed="!searching&&category===tab.name" @click="choose(tab.name)">
     <component :is="tab.icon"/>{{$t(tab.name)}}<small>{{tab.count}}</small>
    </button>
   </nav>
   <div class="tool-sections" ref="list">
    <FavoriteTools v-if="category==='我的常用'&&!searching" :current="current" @select="emit('select',$event)" @browse="reset"/>
    <template v-else>
    <section v-for="section in sections" :key="section.name" :aria-label="$t(section.name)">
     <h2>{{$t(section.name)}}<small>{{section.items.length}}</small></h2>
     <div class="tool-grid" v-if="section.items.length">
      <div v-for="t in section.items" :key="t.id" class="tool-card" :class="{'is-current':t.id===current}">
       <button class="tool-open" :data-tool="t.id" :data-task="t.task" :aria-label="$t(t.name)"
        :title="toolHint(t)" @click="open(t.id)">
        <span class="tool-glyph"><component :is="t.icon"/></span>
        <span class="tool-copy">
         <span class="tool-label"><b>{{$t(t.name)}}</b>
          <small v-if="t.layout" class="tool-soon">{{ $t("待开发") }}</small>
          <small v-else-if="t.id==='upscale'||t.id==='matting'" :class="engineState[t.id].ready?'tool-model':'warning'"
           :title="engineState[t.id].title">{{engineState[t.id].ready?$t("已就绪"):$t("待配置")}}</small>
          <small v-else-if="t.id===current" class="accent-text">{{ $t("当前") }}</small>
         </span>
         <small>{{$t(t.description)}}</small>
        </span>
       </button>
       <button v-if="t.id!=='workflow'&&!currentTools.links.some(tool=>tool.id===t.id)" class="icon quiet pin-tool"
        :aria-label="(navigationOrder.includes(t.id)?$t('取消固定'):$t('固定'))+$t(t.name)"
        :title="(navigationOrder.includes(t.id)?$t('取消固定'):$t('固定到顶栏'))"
        :aria-pressed="navigationOrder.includes(t.id)" @click="togglePin(t.id)">
        <Star :fill="navigationOrder.includes(t.id)?'currentColor':'none'"/>
       </button>
       <span v-else-if="t.id==='workflow'" class="pin-tool" :title="$t('工作流已固定')"><Pin/></span>
      </div>
     </div>
     <div class="empty tool-empty" v-else>
      <SearchX/>
      <b>{{searching?$t("未找到匹配的工具"):$t("打开过的工具会显示在这里")}}</b>
      <button @click="reset">{{searching?$t("清空搜索条件"):$t("浏览工具箱")}}</button>
     </div>
    </section>
    </template>
   </div>
   <footer class="library-guide"><Star/> {{ $t("在「我的常用」中拖动排序、管理分组") }}
    <template v-if="!singleMode"><span class="flex"></span><i class="planned-dot"/> {{ $t("待开发工具仅展示布局示例") }}</template>
   </footer>
  </div>
 </dialog>
</Teleport>
</template>
