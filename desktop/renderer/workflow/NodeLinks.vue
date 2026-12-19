<script setup lang="ts">
import {computed} from 'vue'
import {Workflow,Unlink,ArrowRight,ArrowLeft} from '@lucide/vue'
import {inputs,outputType,type FlowNode,type Edge} from '../domain/workflow'
import {graph,disconnect,revealNode} from './document'
import {preview,workflowSource} from './execution'
import {titles,typeName} from './nodes'
import {t} from '../i18n'
const props=defineProps<{node:FlowNode,readonly?:boolean}>()
const links=computed(()=>graph.value.edges.filter(e=>e.from===props.node.id||e.to===props.node.id))
const source=computed(()=>preview.value.steps.find(s=>s.id===props.node.id)?.source)
const next=computed(()=>new Set(links.value.filter(e=>e.from===props.node.id).map(e=>e.to)).size)
const find=(id:string)=>graph.value.nodes.find(n=>n.id===id)!
const other=(link:Edge)=>link.to===props.node.id?link.from:link.to
function title(link:Edge){
 const n=find(other(link))
 return '#'+(graph.value.nodes.indexOf(n)+1)+' '+t(titles[n.kind])
}
</script>
<template>
 <section class="stack node-links">
  <div class="row spread"><h2><Workflow/>{{ $t("工作流") }}</h2>
   <small>{{next>1?$t("分发至 ")+next+$t(" 个下游"):links.length?$t("依赖就绪后执行"):$t("尚未接线")}}</small>
  </div>
  <div v-for="link in links" :key="link.to+':'+link.input" class="row flow-link">
   <component :is="link.to===node.id?ArrowLeft:ArrowRight" aria-hidden="true"/>
   <span v-if="readonly">{{title(link)}}</span>
   <button v-else class="link" type="button" :title="$t('定位 {0}',[title(link)])" @click="revealNode(other(link))">{{title(link)}}</button>
   <span class="flex"/>
   <small>{{link.port==='saved'?$t("保存目录"):typeName(outputType(find(link.from),link.port))}}</small>
   <button v-if="!readonly" class="icon quiet" type="button" :title="$t('断开与 {0} 的连接',[title(link)])" :aria-label="$t('断开连接')" @click="disconnect(link)"><Unlink/></button>
  </div>
  <small v-if="source" class="input-origin">{{workflowSource(source)}}</small>
  <small v-for="p in inputs(node).filter(p=>!p.optional&&!links.some(e=>e.to===node.id&&e.input===p.id))" :key="p.id" class="warning">{{ $t("待连接 · {0}", [$t(p.label)]) }}</small>
  <small v-if="outputType(node)&&!node.output.enabled&&!next" class="warning">{{ $t("待连接 · 输出{0}", [typeName(outputType(node))]) }}</small>
 </section>
</template>
