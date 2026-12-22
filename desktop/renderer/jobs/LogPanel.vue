<script setup lang="ts">
import {ref,computed,watch,nextTick,onMounted,onUnmounted,defineAsyncComponent} from 'vue'
import {Maximize2,Copy,Download,Trash2,ScrollText,ChevronDown,ChevronUp,History} from '@lucide/vue'
import {popup,copy,download} from '../shared/browser'
import {workflowOpen,workflowRunning} from '../workflow/session'
import {running} from './run'
import {fileBusy} from '../workspace/navigation'
import {importing} from '../workspace/imports'
import {operation} from '../workspace/runtimeSettings'
import {areaName,jobs,jobName,entryText,entryDetail,logNodes,brief,dockFilters,detailFilters,detailRows,levels,locate,line,
  openLogs,openNodeLogs,toggleHistory,selectJob,clearView,allLogs,maintenanceArchive,logsCollapsed} from './logs'
import Modal from '../shared/Modal.vue'
import {language,languages} from '../i18n'
const LogArchive=defineAsyncComponent(()=>import('./LogArchive.vue'))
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
// 完整日志可以单独暂停跟随。底栏每次展开、追加记录或改变高度后都定位到末尾。
function followDock(){if(!logsCollapsed.value)nextTick(()=>scroll(compact.value))}
watch([brief,logsCollapsed],followDock,{immediate:true})
const busy=computed(()=>running.value||workflowRunning.value||fileBusy.value||importing.value||!!operation.value)
const recent=ref(false)
let timer=0
watch([logsCollapsed,busy,()=>brief.value.at(-1)?.n],([collapsed,active,n],[wasCollapsed,wasBusy,previous])=>{
 clearTimeout(timer)
 // 在两条进度记录间持续提示。独立的日志更新只短暂闪动，结束事件立即熄灭。
 recent.value=collapsed&&wasCollapsed&&!active&&!wasBusy&&!!n&&n>(previous??0)
 if(recent.value)timer=window.setTimeout(()=>recent.value=false,1800)
})
watch([open,()=>open.value&&detailRows.value,()=>detailFilters.value.follow],()=>{
 if(open.value&&detailFilters.value.follow)nextTick(()=>scroll(expanded.value))
})
const resize=new ResizeObserver(followDock)
onMounted(()=>{if(compact.value)resize.observe(compact.value)})
onUnmounted(()=>{resize.disconnect();clearTimeout(timer)})
</script>
<template>
<section class="logs pane" :class="{collapsed:logsCollapsed}">
 <header class="panel-head">
  <h2><ScrollText/>{{ $t("处理日志") }}
   <span v-if="logsCollapsed&&(busy||recent)" class="log-activity" role="img"
     :aria-label="busy?$t('任务运行中'):$t('日志已更新')" :title="busy?$t('任务运行中'):$t('日志已更新')"/>
  </h2>
  <div class="row">
   <template v-if="!logsCollapsed">
    <button v-if="dockFilters.job||dockFilters.search||dockFilters.historyMode" class="link" @click="allLogs()">{{ $t("重置筛选") }}</button>
    <select :aria-label="$t('日志级别')" v-model="dockFilters.level"><option value="all">{{ $t("全部级别") }}</option><option v-for="(l,k) in levels" :key="k" :value="k">{{$t(l)}}</option></select>
   </template>
   <button class="quiet icon" :aria-expanded="!logsCollapsed" aria-controls="dock-log-lines"
     :aria-label="logsCollapsed?$t('展开日志'):$t('收起日志')" :title="logsCollapsed?$t('展开日志'):$t('收起日志')"
     @click="logsCollapsed=!logsCollapsed"><ChevronUp v-if="logsCollapsed"/><ChevronDown v-else/></button>
   <button class="quiet icon open-log" :aria-label="$t('完整日志')" :title="$t('完整日志')" @click="openLogs"><Maximize2/></button>
  </div>
 </header>
 <div v-show="!logsCollapsed" ref="compact" id="dock-log-lines" class="log-scroll">
  <div class="empty-line" v-if="!brief.length">{{ $t("当前没有匹配的日志") }}</div>
  <button v-for="r in brief" :key="r.n" v-memo="[r.n,language,languages]" class="log-line" :title="line(r)" @click="r.item?locate(r):workflowOpen&&r.node?openNodeLogs(r.node.id,r.job):openLogs()">
   <time>{{r.time}}</time><span :class="r.level">{{$t(levels[r.level])}}</span><span>{{entryText(r)}}</span>
  </button>
 </div>
</section>
<Modal v-if="open" :title="(archive?$t('处理日志 · 历史批次'):$t('处理日志 · 当前会话'))">
 <LogArchive v-if="archive" @close="maintenanceArchive=false;archive=false"/>
 <template v-else>
 <div class="log-controls row" :class="{'flow-controls':workflowOpen}">
  <button :aria-pressed="detailFilters.historyMode" @click="toggleHistory"><History/>{{ $t("本次会话") }}</button>
  <select :aria-label="$t('批次')" :value="detailFilters.job" @change="selectJob(($event.target as HTMLSelectElement).value)">
   <option value="">{{ $t("所有批次") }}</option>
   <option v-if="detailFilters.job&&!jobs.includes(detailFilters.job)" :value="detailFilters.job">{{jobName(detailFilters.job)}}</option>
   <option v-for="j in jobs" :key="j" :value="j">{{jobName(j)}}</option>
  </select>
  <select v-if="workflowOpen" :aria-label="$t('日志节点')" v-model="detailFilters.node">
   <option value="">{{ $t("所有节点") }}</option>
   <option v-if="detailFilters.node&&!logNodes.has(detailFilters.node)" :value="detailFilters.node">{{ $t("所选节点（暂无日志）") }}</option>
   <option v-for="[id,label] in logNodes" :key="id" :value="id">{{label}}</option>
  </select>
  <select :aria-label="$t('筛选级别')" v-model="detailFilters.level"><option value="all">{{ $t("全部级别") }}</option><option v-for="(l,k) in levels" :key="k" :value="k">{{$t(l)}}</option></select>
  <input type="search" :placeholder="$t('文件、路径或错误信息')" v-model="detailFilters.search">
  <label><input type="checkbox" v-model="detailFilters.follow">{{ $t("跟随") }}</label>
 </div>
 <div class="log-scroll detail-log" ref="expanded" @wheel="wheel($event,detailFilters)">
  <div v-if="!detailRows.length" class="empty-line">{{ $t("没有匹配记录") }}</div>
  <div v-for="r in visible" :key="r.n" class="record">
   <div class="row"><time>{{r.time}}</time><b :class="r.level">{{$t(levels[r.level])}}</b><small>{{$t(areaName(r.f))}}　{{jobName(r.job)}}</small>
    <button class="link" v-if="r.item" @click="locate(r)">{{ $t("定位素材") }}</button>
   </div>
   <strong>{{entryText(r)}}</strong><p v-if="r.detail">{{entryDetail(r)}}</p>
  </div>
 </div>
 <div class="row spread">
  <button @click="archive=true"><History/>{{ $t("历史批次") }}</button>
  <div class="row" v-if="pages>1">
   <button :disabled="!page" @click="turn(-1)">{{ $t("上一页") }}</button>{{page+1}} / {{pages}}
   <button :disabled="page===pages-1" @click="turn(1)">{{ $t("下一页") }}</button>
  </div>
  <span>{{ $t("共 {0} 条 · {1}", [detailRows.length, detailFilters.historyMode?$t("含本次会话已清空的记录"):detailFilters.node?$t("所选节点"):$t("当前功能")]) }}</span>
  <div class="row"><button @click="copy(lines)" :disabled="!lines"><Copy/>{{ $t("复制") }}</button>
  <button @click="download('PixelFlow-log.txt',lines)" :disabled="!lines"><Download/>{{ $t("导出日志") }}</button>
  <button :disabled="detailFilters.historyMode" @click="clearView"><Trash2/>{{workflowOpen?$t("清空流程视图"):$t("清空当前")}}</button></div>
 </div>
 </template>
</Modal>
</template>
<style scoped>
.flow-controls{display:grid;grid-template-columns:max-content minmax(110px,1fr) minmax(125px,1fr) max-content minmax(150px,1.2fr) max-content}
</style>
