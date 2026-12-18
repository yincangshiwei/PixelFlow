<script setup lang="ts">
import {computed} from 'vue'
import {ChevronDown,ChevronUp,FolderOutput,ListChecks} from '@lucide/vue'
import {currentNode,graph,revealNode} from './document'
import {popup} from '../shared/browser'
import {isFeature} from './nodes'
import {nodeLabel} from '../domain/workflow'
import {outputFolded as folded,enabled,overwrite} from './outputPolicy'
import {preview,stateNames,stateOf} from './execution'
import WorkflowPaths from './WorkflowPaths.vue'
import OutputControls from './OutputControls.vue'
const node=computed(()=>currentNode.value&&(isFeature(currentNode.value.kind)||currentNode.value.kind==='output')?currentNode.value:undefined)
const eligible=computed(()=>graph.value.nodes.filter(n=>n.kind==='output'||isFeature(n.kind)))
const step=computed(()=>preview.value.steps.find(s=>s.id===node.value?.id))
const issue=computed(()=>graph.value.nodes.length?preview.value.errors[0]:undefined)
const tip=computed(()=>{
 if(!graph.value.nodes.length)return '添加处理节点后，可在这里设置输出目录。'
 if(!node.value)return '请从列表或画布选择要设置的输出节点'
 if(!enabled(node.value))return '开启“独立输出”可保留本步文件'
 return step.value?.outputs[0]??'待补全输入和输出设置'
})
</script>
<template>
 <section class="output pane flow-output">
  <header class="panel-head">
   <h2><button class="quiet output-toggle" :aria-expanded="!folded" :aria-label="folded?'展开输出设置':'收起输出设置'" @click="folded=!folded">
    <FolderOutput/>输出设置<span><ChevronUp v-if="folded"/><ChevronDown v-else/>{{folded?'展开':'收起'}}</span>
   </button></h2>
   <template v-if="!folded">
    <select :disabled="!eligible.length" aria-label="输出节点" :value="node?.id??''" @change="revealNode(($event.target as HTMLSelectElement).value)">
     <option value="" disabled>选择输出节点</option>
     <option v-for="n in eligible" :key="n.id" :value="n.id">{{nodeLabel(graph,n)}}</option>
    </select>
    <OutputControls v-if="node" :node="node"/>
   </template>
   <div v-else class="output-summary"><span v-if="node&&overwrite(node)" class="warning">覆盖需确认</span><span class="summary-dir" :title="issue||tip">{{issue||tip}}</span></div>
   <button class="quiet check-dest" :disabled="!graph.nodes.length" aria-label="查看清单" title="查看全部节点输出清单" @click="popup='flow-output'"><ListChecks/>清单 {{preview.outputs.length}}</button>
  </header>
  <template v-if="!folded">
   <WorkflowPaths v-if="node" :key="node.id" :node="node"/>
   <div v-else class="flow-choices row">
    <button v-for="n in eligible" :key="n.id" @click="revealNode(n.id)">{{nodeLabel(graph,n)}} · {{enabled(n)?stateNames[stateOf(n.id)]:'仅传递'}}</button>
   </div>
   <div class="destination flow-dest" :class="{danger:issue||node&&overwrite(node)}" :title="issue?preview.errors.join('\n'):tip">
    <small v-if="!issue&&node&&enabled(node)">{{overwrite(node)?'覆盖需确认':stateOf(node.id)==='idle'?'预计':stateNames[stateOf(node.id)]}} · {{step?.outputs.length||0}} 个</small>{{issue||tip}}
   </div>
  </template>
 </section>
</template>
