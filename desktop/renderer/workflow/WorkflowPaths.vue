<script setup lang="ts">
import PathFields from '../workspace/PathFields.vue'
import type {FlowNode} from '../domain/workflow'
import {workflowRunning} from './session'
import {checkpoint} from './document'
import {enabled,useOutputPolicy} from './outputPolicy'
const props=defineProps<{node:FlowNode}>()
const {policy,route,label,linked,upstream,destination,change}=useOutputPolicy(()=>props.node)
async function browse(){
 const node=props.node
 const dir=await window.pixelHost.chooseOutput()
 if(dir&&node===props.node&&enabled(node)&&!workflowRunning.value){checkpoint();policy.custom=dir}
}
</script>
<template>
 <PathFields v-if="enabled(node)" group="flow" :file="node.kind==='rename'?'rename':undefined" :policy="policy" :linked="linked" @browse="browse" @before-change="checkpoint"
  :upstream="upstream" :inherit="route.inherit" :replacing="route.replacing" :subfolder="route.options.routing?label:undefined" :destination="destination"
  @inherit="change({routing:'auto',mode:'desktop'})" :disabled="workflowRunning"
  :matting="node.kind==='transparent_image'&&node.params.enable_matting">
  <label v-if="route.inherit&&node.kind!=='rename'" :class="{danger:route.replacing}" :title="$t(route.replaceIssue||'逐个替换直接上游的同格式文件，沿用其路径和文件名')">
   <input type="checkbox" :checked="route.replacing" :disabled="!!route.replaceIssue&&!route.replacing"
    @change="change({routing:route.replacing?'auto':'replace'})">{{ $t("覆盖上游文件") }} </label>
  <small v-if="route.replacing" class="danger">{{ $t("运行前需确认，原上游版本将被替换") }}</small>
 </PathFields>
 <div v-else class="pass-through stack">
  <b>{{ $t("仅临时传递") }}</b>
  <span>{{ $t("下游直接使用处理结果，跳过本节点的保存目录。") }}</span>
 </div>
</template>
