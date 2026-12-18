<script setup lang="ts">
import {computed,nextTick,onMounted,ref,watch} from 'vue'
import {
  LayoutGrid,Star,Clock3,SlidersHorizontal,Folders,Layers,ScanLine,Files,Workflow,
  Search,X,SearchX,Pin
} from '@lucide/vue'
import {popup} from '../shared/browser'
import {drafts} from './editor'
import {mattingStatus,upscaleStatus,imageSrStatus,system} from './runtimeSettings'
import {navigationOrder,recent,togglePin} from './navigation'
import {batchSettings,groups,pages,tools} from './tools'
import FavoriteTools from './FavoriteTools.vue'
import '../styles/tools.css'

const props=defineProps<{current:string,startInFavorites?:boolean}>()
const emit=defineEmits<{select:[id:string]}>()
const dialog=ref<HTMLDialogElement>()
const search=ref<HTMLInputElement>()
const list=ref<HTMLElement>()
const category=ref(props.startInFavorites?'我的常用':'全部工具')
const query=ref('')
const icons=[SlidersHorizontal,Folders,Layers,ScanLine,Files,Workflow]
const tabs=computed(()=>[
  {name:'全部工具',icon:LayoutGrid,count:tools.length},
  {name:'我的常用',icon:Star,count:navigationOrder.value.length},
  {name:'最近使用',icon:Clock3,count:recent.value.length},
  ...groups.map((name,i)=>({name,icon:icons[i],count:tools.filter(t=>t.group===name).length}))
])
const terms=computed(()=>query.value.trim().toLowerCase().split(/\s+/).filter(Boolean))
const sections=computed(()=>{
  if(terms.value.length){
    const matched=[...tools,batchSettings].filter(t=>{
      const words=[t.name,t.task,t.group,t.description,t.keywords,t.target,...(t.examples??[]),t.layout?'待开发':''].join(' ').toLowerCase()
      return terms.value.every(w=>words.includes(w)||words.replace(/\s/g,'').includes(w))
    })
    return [{name:'搜索结果',items:matched.sort((a,b)=>Number(b.name.includes(query.value.trim()))-Number(a.name.includes(query.value.trim())))}]
  }
  const name=category.value
  if(name==='最近使用'){
    return [{name,items:recent.value.map(id=>pages[id])}]
  }
  return groups.filter(group=>name==='全部工具'||name===group)
    .map(group=>({name:group,items:tools.filter(t=>t.group===group)}))
})
const first=computed(()=>sections.value[0]?.items[0])
function choose(name:string){
  category.value=name
  query.value=''
}
function reset(){
  choose('全部工具')
  search.value?.focus()
}
function open(id:string){
  if(id!==batchSettings.id)return emit('select',id)
  popup.value=''
  nextTick(()=>document.getElementById(id)?.click())
}
function submit(event:KeyboardEvent){
  if(!event.isComposing&&first.value&&terms.value.length)open(first.value.id)
}
const engineState=computed(()=>{
  const matting=mattingStatus(drafts.transparent_image.matting_model)
  const sr=system.value?.imagesr
  const useSR=drafts.upscale.engine==='imagesr'
  return {
    matting:{ready:matting.startsWith('已就绪'),title:matting},
    upscale:{ready:useSR?!!(sr?.ready&&sr.weights):upscaleStatus.value.startsWith('已就绪'),
      title:useSR?imageSrStatus.value:upscaleStatus.value}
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
 <dialog class="tool-library" ref="dialog" aria-label="全部工具" @cancel.prevent="popup=''" @click.self="popup=''">
  <div class="library-frame">
   <header class="library-head">
    <h2><LayoutGrid/>全部工具</h2>
    <div class="tool-search">
     <Search/>
     <input type="search" aria-label="搜索工具" placeholder="搜索工具、用途或清单编号，如改名、压缩、A01" v-model="query" ref="search"
       @keydown.enter.prevent="submit" @keydown.down.prevent="focusFirst" @keydown.esc.prevent="popup=''">
     <button v-if="query" class="icon quiet" aria-label="清空搜索" @click="query='';search?.focus()"><X/></button>
     <kbd v-else>Ctrl / ⌘ K</kbd>
    </div>
    <button class="icon quiet" aria-label="关闭全部工具" @click="popup=''"><X/></button>
   </header>
   <nav class="tool-categories" aria-label="工具分类">
    <button v-for="tab in tabs" :key="tab.name" class="quiet" :aria-label="tab.name"
     :aria-pressed="!terms.length&&category===tab.name" @click="choose(tab.name)">
     <component :is="tab.icon"/>{{tab.name}}<small>{{tab.count}}</small>
    </button>
   </nav>
   <div class="tool-sections" ref="list">
    <FavoriteTools v-if="category==='我的常用'&&!terms.length" :current="current" @select="emit('select',$event)" @browse="reset"/>
    <template v-else>
    <section v-for="section in sections" :key="section.name" :aria-label="section.name">
     <h2>{{section.name}}<small>{{section.items.length}}</small></h2>
     <div class="tool-grid" v-if="section.items.length">
      <div v-for="t in section.items" :key="t.id" class="tool-card" :class="{'is-current':t.id===current}">
       <button class="tool-open" :data-tool="t.id" :data-task="t.task" :aria-label="t.name"
        :title="t.task?t.task+' · 待开发 · '+t.description:t.description" @click="open(t.id)">
        <span class="tool-glyph"><component :is="t.icon"/></span>
        <span class="tool-copy">
         <span class="tool-label"><b>{{t.name}}</b>
          <small v-if="t.layout" class="tool-soon">待开发</small>
          <small v-else-if="t.id==='upscale'||t.id==='matting'" :class="engineState[t.id].ready?'tool-model':'warning'"
           :title="engineState[t.id].title">{{engineState[t.id].ready?'已就绪':'待配置'}}</small>
          <small v-else-if="t.id===current" class="accent-text">当前</small>
         </span>
         <small>{{t.description}}</small>
        </span>
       </button>
       <button v-if="t.id!=='workflow'&&t.id!==batchSettings.id" class="icon quiet pin-tool"
        :aria-label="(navigationOrder.includes(t.id)?'取消固定':'固定')+t.name"
        :title="navigationOrder.includes(t.id)?'取消固定':'固定到顶栏'"
        :aria-pressed="navigationOrder.includes(t.id)" @click="togglePin(t.id)">
        <Star :fill="navigationOrder.includes(t.id)?'currentColor':'none'"/>
       </button>
       <span v-else-if="t.id==='workflow'" class="pin-tool" title="工作流已固定"><Pin/></span>
      </div>
     </div>
     <div class="empty tool-empty" v-else>
      <SearchX/>
      <b>{{terms.length?'未找到匹配的工具':'打开过的工具会显示在这里'}}</b>
      <button @click="reset">{{terms.length?'清空搜索条件':'浏览全部工具'}}</button>
     </div>
    </section>
    </template>
   </div>
   <footer class="library-guide"><Star/> 在「我的常用」中拖动排序、管理分组 <span class="flex"></span><i class="planned-dot"/> 待开发工具仅展示布局示例</footer>
  </div>
 </dialog>
</Teleport>
</template>
