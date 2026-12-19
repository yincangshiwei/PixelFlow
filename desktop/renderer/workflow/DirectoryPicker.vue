<script setup lang="ts">
import {FolderInput} from '@lucide/vue'
import type {FlowNode} from '../domain/workflow'
import {inform,message} from '../shared/browser'
import {checkpoint,graph} from './document'
import {workflowRunning} from './session'
import {refreshPlan} from './execution'
const props=defineProps<{node:FlowNode}>()
async function choose(){
 if(workflowRunning.value)return
 const node=props.node
 try{
  const path=await window.pixelHost.chooseWorkflowDirectory()
  if(!path||workflowRunning.value||node!==props.node||!graph.value.nodes.includes(node))return
  if(path!==node.params.path){checkpoint();node.params.path=path}
  else refreshPlan()
 }catch(e){inform(message(e))}
}
</script>
<template>
 <button type="button" :disabled="workflowRunning" @click="choose"><FolderInput/>{{ $t("选取素材目录") }}</button>
 <small>{{ $t("运行前递归核对文件和解码能力，模板不保存图片。") }}</small>
</template>
