<script setup lang="ts">
import {computed,ref} from 'vue'
import {FolderOpen} from '@lucide/vue'
import Modal from '../shared/Modal.vue'
import {message,popup,inform} from '../shared/browser'
import {locations,remap} from '../domain/workflowRemap'
import {graph,checkpoint} from './document'
import {refreshPlan} from './execution'
const paths=locations(graph.value)
const from=ref(paths[0]||''),to=ref('')
const result=computed(()=>{
 try{return remap(graph.value,from.value,to.value)}
 catch{return undefined}
})
async function choose(){
 try{
  const selected=await window.pixelHost.chooseWorkflowDirectory()
  if(selected)to.value=selected
 }catch(e){inform(message(e))}
}
function apply(){
 const data=result.value
 if(!data?.changes.length)return
 checkpoint()
 graph.value=data.flow
 popup.value=''
 refreshPlan()
 inform('已替换 '+data.changes.length+' 处路径，可以撤销')
}
</script>
<template>
 <Modal title="批量替换根目录">
  <div class="stack">
   <p>替换节点、输出和外部素材的公共根目录，保留相对层级。可在 Windows、macOS 和 Linux 间转换。</p>
   <label class="field">原根目录<input list="remap-paths" v-model="from" aria-label="原根目录"></label>
   <datalist id="remap-paths"><option v-for="p in paths" :value="p" :key="p"/></datalist>
   <div class="row"><label class="field flex">本机根目录<input v-model="to" aria-label="本机根目录"></label>
    <button @click="choose"><FolderOpen/>选择目录</button></div>
   <small v-if="!result?.changes.length">请填写要替换的公共根目录和本机目录。</small>
   <div class="changes"><div v-for="(row,i) of result?.changes" :key="i">{{row.before}} → {{row.after}}</div></div>
   <div class="end"><button @click="popup=''">取消</button>
    <button class="primary" :disabled="!result?.changes.length" @click="apply">应用 {{result?.changes.length||0}} 处修改</button></div>
  </div>
 </Modal>
</template>
<style scoped>
.changes{max-height:230px;overflow:auto;overflow-wrap:anywhere;user-select:text}
.changes div{padding:5px 0;border-bottom:1px solid var(--border)}
</style>
