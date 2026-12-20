<script setup lang="ts">
import {computed,onMounted,ref,type Component} from 'vue'
import {ChevronDown,GripVertical,Search,PanelLeftClose} from '@lucide/vue'
import type {Kind} from '../domain/workflow'
import {tools,plannedTools,pages} from '../workspace/tools'
import {kinds,titles,nodeIcon,isFeature,nodeDragType} from './nodes'
import {workflowRunning} from './session'
import {t} from '../i18n'

const emit=defineEmits<{add:[kind:Kind],close:[]}>()
const search=ref<HTMLInputElement>()
const query=ref('')
onMounted(()=>search.value?.focus())
type Entry={id:string,name:string,description:string,keywords?:Array<string|undefined>,icon:Component,kind?:Kind}
const ioHints={source:'读取工作台全部或勾选的图片',path:'指定素材目录或输出路径',folder:'从目录读取图片',output:'保存图片或文档'}
const groups=new Map<string,Entry[]>([['输入输出',[]],['图片处理',[]],['工作流',[]]])
for(const kind of kinds){
 const description=isFeature(kind)||kind==='rename'?pages[kind].description:ioHints[kind]
 const keywords=tools.filter(t=>t.feature===kind||t.id===kind).flatMap(t=>[t.name,t.description,t.keywords])
 groups.get(isFeature(kind)||kind==='rename'?'图片处理':'输入输出')!.push({id:kind,name:titles[kind],description,keywords,icon:nodeIcon(kind),kind})
}
// Only registered workflow kinds can become graph nodes, even when a tool shares their name.
for(const {id,task,name,description,keywords,icon,group} of plannedTools){
 if(!groups.has(group))groups.set(group,[])
 groups.get(group)!.push({id,name,description,keywords:[task,keywords],icon})
}
const matches=computed(()=>{
 const text=query.value.trim().toLowerCase()
 return Array.from(groups,([group,items])=>({
  group,items:items.filter(entry=>{
   const labels=[group,entry.name,entry.description,...(entry.keywords??[])]
   return [entry.id,entry.kind,...labels,...labels.map(label=>t(label))].join(' ').toLowerCase().includes(text)
  })
 })).filter(g=>g.items.length)
})
function start(e:DragEvent,kind?:Kind){
 if(!kind||workflowRunning.value||!e.dataTransfer)return e.preventDefault()
 e.dataTransfer.effectAllowed='copy'
 e.dataTransfer.setData(nodeDragType,kind)
}
</script>
<template>
<aside id="node-library" class="node-library" :aria-label="$t('节点库')" @keydown.esc.stop.prevent="query?query='':emit('close')">
 <header class="row spread">
  <small>{{workflowRunning?$t("运行中，暂停添加"):$t("点击添加或拖入画布")}}</small>
  <button class="icon quiet" :title="$t('收起节点库')" :aria-label="$t('收起节点库')" @click="emit('close')"><PanelLeftClose/></button>
 </header>
 <label class="library-search"><Search/><input ref="search" v-model="query" type="search" :placeholder="$t('搜索节点')" :aria-label="$t('搜索节点')"></label>
 <div class="library-list">
  <div v-if="!matches.length" class="empty"><span>{{ $t("没有匹配的节点") }}</span><button class="link" @click="query='';search?.focus()">{{ $t("清空搜索") }}</button></div>
  <details v-for="{group,items} in matches" :key="group+query" :open="!!query||!!items[0].kind||group==='工作流'">
   <summary><ChevronDown/>{{$t(group)}}<small>{{items.length}}</small></summary>
   <button v-for="entry in items" :key="entry.id" class="quiet library-item" :data-add-kind="entry.kind"
    :title="$t(entry.description)" :aria-label="entry.kind?$t('添加节点 · ')+$t(entry.name):$t(entry.name)+$t(' · 待开发')"
    :disabled="!entry.kind||workflowRunning" :draggable="!!entry.kind&&!workflowRunning"
    @dragstart="start($event,entry.kind)" @click="entry.kind&&emit('add',entry.kind)">
    <component :is="entry.icon"/><span>{{$t(entry.name)}}</span>
    <GripVertical v-if="entry.kind" class="handle"/><small v-else>{{ $t("待开发") }}</small>
   </button>
  </details>
 </div>
</aside>
</template>
<style scoped>
.node-library{display:flex;flex-direction:column;min-height:0;min-width:0;border-right:1px solid var(--border);background:var(--bg)}
header{padding:4px 7px 2px 13px}
.library-search{margin:0 11px 10px;position:relative}
.library-search svg{position:absolute;left:8px;color:var(--muted)}
.library-search input{width:100%;padding-left:30px;background:var(--soft)}
.library-list{overflow:auto;overscroll-behavior:contain;border-top:1px solid var(--border)}
details{padding:3px 7px 6px}
details+details{border-top:1px solid var(--border)}
summary{cursor:pointer;display:flex;align-items:center;gap:5px;font-size:12px;font-weight:600;padding:6px 5px}
summary small{margin-left:auto;font-weight:400}
summary svg{color:var(--muted)}
details:not([open]) summary svg{transform:rotate(-90deg)}
.library-item{justify-content:flex-start;gap:9px;text-align:left;min-height:32px;height:auto;width:100%;padding:5px 6px 5px 9px}
.library-item span{white-space:normal;overflow-wrap:anywhere}
.library-item:enabled{cursor:grab;color:var(--ink)}
.library-item:enabled:active{cursor:grabbing}
.library-item:enabled svg:first-child{color:var(--accent)}
.library-item:disabled{opacity:1;color:var(--muted);font-weight:400}
.library-item .handle{margin-left:auto;color:var(--low)}
.library-item small{margin-left:auto;font-size:11px;background:var(--soft);border-radius:4px;padding:1px 4px}
</style>
