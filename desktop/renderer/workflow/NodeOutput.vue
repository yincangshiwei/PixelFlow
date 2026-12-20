<script setup lang="ts">
import {FolderOutput,ArrowDown} from '@lucide/vue'
import {nodeLabel,keepsInputName,usesBatchNames,type FlowNode} from '../domain/workflow'
import {modes} from '../domain/plan'
import {checkpoint,graph,revealNode} from './document'
import {isFeature} from './nodes'
import {enabled,locked,outputFolded,useOutputPolicy} from './outputPolicy'
const props=defineProps<{node:FlowNode}>()
const {route,upstream,destination,change}=useOutputPolicy(()=>props.node)
function go(){
 outputFolded.value=false
 requestAnimationFrame(()=>document.querySelector<HTMLElement>('.flow-output .path-modes :checked:enabled,.flow-output .node-controls [role=switch]:enabled')?.focus())
}
</script>
<template>
 <section class="node-output stack" v-if="isFeature(node.kind)||['rename','output'].includes(node.kind)">
  <div class="row spread">
   <h2><FolderOutput/>{{ $t("输出设置") }}</h2>
   <button type="button" class="link" @click="go">{{ $t("底部设置") }}<ArrowDown/></button>
  </div>
  <div v-if="route.parent" class="path-brief">
   <div class="row"><small>{{ $t("上游") }}</small><button class="link" @click="revealNode(route.parent.id)">{{nodeLabel(graph,route.parent,$t)}}</button></div>
   <span>{{upstream}}</span>
  </div>
  <template v-if="enabled(node)">
   <div class="path-brief current">
    <small>{{route.replacing?$t("覆盖上游文件"):route.original?$t(modes[route.options.mode]):$t("本节点目录")}}</small>
    <span>{{destination||(route.original?$t("按每项输入目录保存"):$t("待补全输入和输出设置"))}}</span>
   </div>
   <small v-if="node.kind!=='rename'&&usesBatchNames(graph,node)">{{ $t("按批量重命名规则输出。在「编辑完整参数」关闭后可使用节点文件名。") }}</small>
   <label v-else-if="isFeature(node.kind)&&!keepsInputName(graph,node)">{{ $t("文件名") }}<input class="flex" :aria-label="$t('节点输出名称')" v-model="node.output.name" maxlength="240" @focus="checkpoint" :placeholder="$t('多文件自动编号')"></label>
   <small v-if="isFeature(node.kind)&&locked(node)">{{ $t("切换到仅传递前，请先断开输出目录或读取图片目录连线。") }}</small>
   <button v-if="!route.options.routing" class="link" @click="checkpoint();change({mode:'desktop',routing:'auto',sub:true,keep:true,replace:false})">{{ $t("旧版路径 · 改用默认节点目录") }}</button>
  </template>
  <small v-else>{{ $t("仅临时传递，不单独保存文件。") }}</small>
 </section>
</template>
