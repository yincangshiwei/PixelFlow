<script setup lang="ts">
import {computed,watch} from 'vue'
import {PanelsTopLeft,Terminal,ScanLine,Maximize2,RotateCcw} from '@lucide/vue'
import Modal from '../shared/Modal.vue'
import {notice,popup,copy} from '../shared/browser'
import {openMaintenanceLogs} from '../jobs/logs'
import {running} from '../jobs/run'
import {imageSrPending} from '../preview/request'
import {workflowRunning} from '../workflow/session'
import {dark,drafts} from './editor'
import Migration from './Migration.vue'
import RuntimeDevelopment from './RuntimeDevelopment.vue'
import RuntimeMatting from './RuntimeMatting.vue'
import RuntimeUpscale from './RuntimeUpscale.vue'
import {cancelOperation,system,operation,runtime,settingsPage,viewedModel,operationError,taskTitle,startOperation} from './runtimeSettings'
import './runtimeSettings.css'

const emit=defineEmits<{reset:[]}>()
const sections={
 workspace:{name:'工作区',icon:PanelsTopLeft},
 dev:{name:'开发环境',icon:Terminal},
 matting:{name:'抠图模型配置',icon:ScanLine},
 upscale:{name:'高清放大引擎',icon:Maximize2}
}
const processing=computed(()=>running.value||workflowRunning.value)
watch(()=>runtime.model,id=>{
  drafts.transparent_image.matting_model=id
  if(id!=='ben2')drafts.transparent_image.matting_refine=false
})
watch([settingsPage,popup,imageSrPending],([tab,dialog,pending])=>{
 if(dialog==='settings'&&tab!=='workspace'&&!pending&&!system.value?.report.uv&&!operation.value)
   void startOperation('detect')
})
watch(popup,()=>{
 if(popup.value!=='settings'){
  settingsPage.value='workspace'
  viewedModel.value=runtime.model
 }
})
watch(settingsPage,()=>{if(popup.value==='settings')notice.value=''})
</script>
<template>
 <Modal v-if="popup==='settings'" title="工作区设置">
  <nav class="settings-pages" aria-label="设置分类">
   <button v-for="(section,key) in sections" :key="key" class="quiet" :aria-pressed="settingsPage===key"
    @click="settingsPage=key"><component :is="section.icon"/>{{section.name}}</button>
  </nav>
  <template v-if="settingsPage==='workspace'">
  <div class="workspace-settings">
   <section>
    <h2>外观与布局</h2>
    <label class="row spread">深色外观<input type="checkbox" role="switch" v-model="dark"></label>
    <p>拖动预览区右侧或下方的分隔线调整大小，双击可单独还原。</p>
    <button type="button" @click="emit('reset');popup=''"><RotateCcw/>还原面板尺寸</button>
   </section>
   <Migration :disabled="processing"/>
  </div>
  <p class="settings-note">工作区设置保存在本机，预设与任务日志按功能独立保存。</p>
  </template>
  <template v-else>
   <div class="row spread runtime-banner">
    <p><b>本机环境</b>　{{system?.system}} · {{system?.report.gpu??'尚未检测 GPU'}}</p>
    <button type="button" class="link" @click="openMaintenanceLogs">环境维护日志</button>
    <div role="alert" class="runtime-problem row" v-if="operationError">
     <p class="error">{{operationError}}</p>
     <button type="button" class="link" @click="copy(operationError)">复制详情</button>
    </div>
   </div>
   <small v-if="processing" class="warning">任务运行中，结束后可以修改配置。</small>
   <small v-else-if="imageSrPending" class="warning">正在取消 ImageSR 预览，结束后可以修改配置。</small>
   <div :key="settingsPage" class="runtime-panel">
    <fieldset :disabled="processing||!!operation||imageSrPending">
     <RuntimeDevelopment v-if="settingsPage==='dev'"/>
     <RuntimeMatting v-else-if="settingsPage==='matting'"/>
     <RuntimeUpscale v-else/>
    </fieldset>
   </div>
  </template>
  <div v-if="operation" class="row runtime-progress">
   <span role="status" :title="operation.message">{{taskTitle}} · {{operation.message}}</span>
   <progress class="flex" :max="100" :value="operation.percent<0?undefined:operation.percent" aria-label="配置进度"/>
   <button @click="cancelOperation">取消操作</button>
  </div>
 </Modal>
</template>
