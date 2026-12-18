<script setup lang="ts">
import {ref,computed,watch,nextTick,onMounted,onUnmounted} from 'vue'
import {Maximize2,Copy,Download,Trash2,ScrollText,ChevronsDown,History} from '@lucide/vue'
import {popup,copy,download} from '../shared/browser'
import {workflowOpen} from '../workflow/session'
import {areaName,jobs,logNodes,brief,dockFilters,detailFilters,detailRows,levels,locate,line,
  openLogs,openNodeLogs,toggleHistory,selectJob,clearView,allLogs,maintenanceArchive} from './logs'
import Modal from '../shared/Modal.vue'
import LogArchive from './LogArchive.vue'
const compact=ref<HTMLElement>()
const expanded=ref<HTMLElement>()
const lines=computed(()=>detailRows.value.map(line).join('\n'))
const open=computed(()=>popup.value==='logs')
const archive=ref(false)
const pageSize=100
const page=ref(0)
const pages=computed(()=>Math.max(1,Math.ceil(detailRows.value.length/pageSize)))
const visible=computed(()=>detailRows.value.slice(page.value*pageSize,(page.value+1)*pageSize))
watch([open,()=>open.value&&detailRows.value,()=>detailFilters.value.follow,archive],()=>{
 if(!open.value){archive.value=false;maintenanceArchive.value=false}
 else if(maintenanceArchive.value)archive.value=true
 page.value=detailFilters.value.follow?pages.value-1:Math.min(pages.value-1,page.value)
})
function turn(delta:number){
 detailFilters.value.follow=false
 page.value+=delta
 nextTick(()=>expanded.value?.scrollTo(0,0))
}
function scroll(el?:HTMLElement){if(el)el.scrollTop=el.scrollHeight}
function wheel(event:WheelEvent,filters:{follow:boolean}){if(event.deltaY<0)filters.follow=false}
function followDock(){if(dockFilters.follow)nextTick(()=>scroll(compact.value))}
watch([brief,()=>dockFilters.follow],followDock,{immediate:true})
watch([open,()=>open.value&&detailRows.value,()=>detailFilters.value.follow],()=>{
 if(open.value&&detailFilters.value.follow)nextTick(()=>scroll(expanded.value))
})
const resize=new ResizeObserver(followDock)
onMounted(()=>{if(compact.value)resize.observe(compact.value)})
onUnmounted(()=>resize.disconnect())
</script>
<template>
<section class="logs pane">
 <header class="panel-head">
  <h2><ScrollText/>处理日志</h2>
  <div class="row">
   <button v-if="dockFilters.job||dockFilters.search||dockFilters.historyMode" class="link" @click="allLogs()">重置筛选</button>
   <select aria-label="日志级别" v-model="dockFilters.level"><option value="all">全部级别</option><option v-for="(l,k) in levels" :key="k" :value="k">{{l}}</option></select>
   <button class="quiet icon" :aria-pressed="dockFilters.follow" title="跟随最新日志" @click="dockFilters.follow=!dockFilters.follow"><ChevronsDown/></button>
   <button class="quiet open-log" @click="openLogs"><Maximize2/>完整日志</button>
  </div>
 </header>
 <div ref="compact" class="log-scroll" @wheel="wheel($event,dockFilters)">
  <div class="empty-line" v-if="!brief.length">当前没有匹配的日志</div>
  <button v-for="r in brief" :key="r.n" v-memo="[r.n]" class="log-line" :title="line(r)" @click="r.item?locate(r):workflowOpen&&r.node?openNodeLogs(r.node.id,r.job):openLogs()">
   <time>{{r.time}}</time><span :class="r.level">{{levels[r.level]}}</span><span>{{r.text}}</span>
  </button>
 </div>
</section>
<Modal v-if="open" :title="archive?'处理日志 · 历史批次':'处理日志 · 当前会话'">
 <LogArchive v-if="archive" @close="maintenanceArchive=false;archive=false"/>
 <template v-else>
 <div class="log-controls row" :class="{'flow-controls':workflowOpen}">
  <button :aria-pressed="detailFilters.historyMode" @click="toggleHistory"><History/>本次会话</button>
  <select aria-label="批次" :value="detailFilters.job" @change="selectJob(($event.target as HTMLSelectElement).value)">
   <option value="">所有批次</option>
   <option v-if="detailFilters.job&&!jobs.includes(detailFilters.job)" :value="detailFilters.job">{{detailFilters.job}}</option>
   <option v-for="j in jobs" :key="j">{{j}}</option>
  </select>
  <select v-if="workflowOpen" aria-label="日志节点" v-model="detailFilters.node">
   <option value="">所有节点</option>
   <option v-if="detailFilters.node&&!logNodes.has(detailFilters.node)" :value="detailFilters.node">所选节点（暂无日志）</option>
   <option v-for="[id,label] in logNodes" :key="id" :value="id">{{label}}</option>
  </select>
  <select aria-label="筛选级别" v-model="detailFilters.level"><option value="all">全部级别</option><option v-for="(l,k) in levels" :key="k" :value="k">{{l}}</option></select>
  <input type="search" placeholder="文件、路径或错误信息" v-model="detailFilters.search">
  <label><input type="checkbox" v-model="detailFilters.follow">跟随</label>
 </div>
 <div class="log-scroll detail-log" ref="expanded" @wheel="wheel($event,detailFilters)">
  <div v-if="!detailRows.length" class="empty-line">没有匹配记录</div>
  <div v-for="r in visible" :key="r.n" class="record">
   <div class="row"><time>{{r.time}}</time><b :class="r.level">{{levels[r.level]}}</b><small>{{areaName(r.f)}}　{{r.job}}</small>
    <button class="link" v-if="r.item" @click="locate(r)">定位素材</button>
   </div>
   <strong>{{r.text}}</strong><p v-if="r.detail">{{r.detail}}</p>
  </div>
 </div>
 <div class="row spread">
  <button @click="archive=true"><History/>历史批次</button>
  <div class="row" v-if="pages>1">
   <button :disabled="!page" @click="turn(-1)">上一页</button>{{page+1}} / {{pages}}
   <button :disabled="page===pages-1" @click="turn(1)">下一页</button>
  </div>
  <span>共 {{detailRows.length}} 条 · {{detailFilters.historyMode?'含本次会话已清空的记录':detailFilters.node?'所选节点':'当前功能'}}</span>
  <div class="row"><button @click="copy(lines)" :disabled="!lines"><Copy/>复制</button>
  <button @click="download('PixelFlow-log.txt',lines)" :disabled="!lines"><Download/>导出日志</button>
  <button :disabled="detailFilters.historyMode" @click="clearView"><Trash2/>{{workflowOpen?'清空流程视图':'清空当前'}}</button></div>
 </div>
 </template>
</Modal>
</template>
<style scoped>
.flow-controls{display:grid;grid-template-columns:max-content minmax(110px,1fr) minmax(125px,1fr) max-content minmax(150px,1.2fr) max-content}
</style>
