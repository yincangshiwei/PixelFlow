<script setup lang="ts">
import {ref} from 'vue'
import {nodeLabel,type FlowNode} from '../domain/workflow'
import {outputRoute} from '../domain/workflowDestination'
import FormatField from '../features/FormatField.vue'
import {checkpoint,graph} from './document'
import {inform,confirmAction} from '../shared/browser'
import {workflowRunning} from './session'
import {enabled,locked} from './outputPolicy'
import {isFeature} from './nodes'
import {t} from '../i18n'
const props=defineProps<{node:FlowNode}>()
const confirming=ref(false)
async function toggle(event:Event){
 const n=props.node
 const input=event.target as HTMLInputElement
 input.checked=n.output.enabled
 if(confirming.value||workflowRunning.value||locked(n))return
 const flow=graph.value
 const outgoing=flow.edges.filter(e=>e.from===n.id&&e.input!=='path')
 const saved=outgoing.filter(e=>e.port==='saved')
 if(n.output.enabled&&saved.length){
  // Switching a saved wire to image data also changes which files count as originals.
  const affected=new Set(saved.map(e=>e.to))
  for(const id of affected){
   for(const e of flow.edges)if(e.from===id&&e.port==='result'&&e.input!=='path')affected.add(e.to)
  }
  const originals=flow.nodes.filter(next=>affected.has(next.id)&&enabled(next)&&outputRoute(flow,next).original)
  if(originals.length){
   const content=JSON.stringify(flow)
   confirming.value=true
   try{
    if(!await confirmAction(t('切换到仅传递'),t('{0} 将改用上游输入的原图目录。“原图目录 · 覆盖”可能写回原素材。确认切换到仅传递？',
      [originals.map(next=>nodeLabel(flow,next,t)).join('、')])))return
   }finally{confirming.value=false}
   if(!input.isConnected||workflowRunning.value||graph.value!==flow||props.node!==n||!flow.nodes.includes(n)||
     JSON.stringify(flow)!==content||saved.some(edge=>!flow.edges.includes(edge)))return
  }
 }
 checkpoint()
 n.output.enabled=!n.output.enabled
 if(n.output.enabled)return
 for(const edge of saved)edge.port='result'
 const resets=flow.nodes.filter(next=>next.output.options?.routing==='replace'&&outgoing.some(e=>e.to===next.id))
 for(const next of resets){
  Object.assign(next.output.options!,{routing:'auto',mode:'desktop',replace:false})
 }
 if(resets.length)inform('上游不再保存，下游已取消覆盖并恢复自动选目录。可撤销。')
 else if(saved.length)inform('已改为直接传递图片，保留原图分组。撤销可恢复保存目录连线。')
}
</script>
<template>
 <div class="row node-controls" v-if="isFeature(node.kind)">
  <label :title="(locked(node)?$t('请先断开输出目录或读取图片目录连线'):$t('关闭后仅临时传递结果，保存目录到图片输入的连线会改为直传图片'))"> {{ $t("独立输出") }}<input type="checkbox" role="switch" :aria-label="$t('独立输出')" :checked="node.output.enabled" :disabled="confirming||workflowRunning||locked(node)" @change="toggle">
  </label>
  <FormatField :feature="node.kind" :params="node.params" :disabled="workflowRunning" @before-change="checkpoint" @change="node.preset=''"/>
 </div>
</template>
