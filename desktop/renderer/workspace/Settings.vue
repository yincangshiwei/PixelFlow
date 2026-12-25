<script setup lang="ts">
import {computed,defineAsyncComponent,watch,ref} from 'vue'
import {PanelsTopLeft,Terminal,ScanLine,Maximize2,RotateCcw,Bot,ScrollText} from '@lucide/vue'
import Modal from '../shared/Modal.vue'
import {notice,popup,copy,load,persist,inform,message} from '../shared/browser'
import {openMaintenanceLogs} from '../jobs/logs'
import {running} from '../jobs/run'
import {imageSrPending} from '../preview/request'
import {previewPending} from '../preview/pending'
import {mattingBusy,mattingPhase} from './mattingSession'
import {singleMode,singleBusy} from './mode'
import {workflowRunning} from '../workflow/session'
import {dark,drafts} from './editor'
import {setMattingModel} from '../domain/matting'
import Migration from './Migration.vue'
import AgentSettings from './AgentSettings.vue'
import RuntimeDevelopment from './RuntimeDevelopment.vue'
import RuntimeMatting from './RuntimeMatting.vue'
import RuntimeUpscale from './RuntimeUpscale.vue'
import {cancelOperation,system,operation,runtime,settingsPage,viewedModel,operationError,taskTitle,startOperation,useMattingSession} from './runtimeSettings'
import './runtimeSettings.css'
import {diagnostic,language,languages,languageProblem,selectLanguage,reloadLanguages,openLanguages} from '../i18n'

const DiagnosticsSettings=defineAsyncComponent(()=>import('./DiagnosticsSettings.vue'))
const emit=defineEmits<{reset:[]}>()
const closeToTray=ref(load<boolean>('closeToTray',true)!==false)
async function setTray(enabled:boolean){
 try{
  closeToTray.value=await window.pixelHost.closeToTray(enabled)
  if(enabled!==load('closeToTray',true))persist('closeToTray',enabled)
 }catch(error){inform(message(error))}
}
void setTray(closeToTray.value)
const sections={
 workspace:{name:'工作区',icon:PanelsTopLeft},
 dev:{name:'开发环境',icon:Terminal},
 matting:{name:'抠图模型配置',icon:ScanLine},
 upscale:{name:'高清放大引擎',icon:Maximize2},
 agent:{name:'AI Agent',icon:Bot},
 diagnostics:{name:'诊断与日志',icon:ScrollText}
}
const processing=computed(()=>running.value||workflowRunning.value||singleBusy.value)
useMattingSession(processing)
watch(()=>runtime.model,id=>{if(!singleMode.value)setMattingModel(drafts.transparent_image,id)})
watch([settingsPage,popup,previewPending,mattingPhase],([tab,dialog,pending])=>{
 if(dialog==='settings'&&['dev','matting','upscale'].includes(tab)&&!pending&&!mattingBusy.value&&!processing.value&&!system.value?.report.uv&&!operation.value)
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
 <Modal v-if="popup==='settings'" :title="$t('工作区设置')">
  <nav class="settings-pages" :aria-label="$t('设置分类')">
   <button v-for="(section,key) in sections" :key="key" class="quiet" :aria-pressed="settingsPage===key"
    @click="settingsPage=key"><component :is="section.icon"/>{{$t(section.name)}}</button>
  </nav>
  <template v-if="settingsPage==='workspace'">
  <div class="workspace-settings">
   <section class="language-settings">
    <h2>{{ $t("界面语言") }}</h2>
    <label class="row spread">{{ $t("语言 / Language") }} <select :aria-label="$t('语言 / Language')" :value="language" @change="selectLanguage(($event.target as HTMLSelectElement).value)">
      <option v-for="pack in languages.packs" :key="pack.locale" :value="pack.locale">{{pack.name}}</option>
     </select>
    </label>
    <p>{{ $t("首次启动匹配系统语言，没有匹配时使用中文。手动选择后保存在本机。") }}</p>
    <div class="row wrap"><button @click="openLanguages">{{ $t("打开语言目录") }}</button><button @click="reloadLanguages(false)">{{ $t("重新加载语言") }}</button></div>
    <p>{{ $t("修改或添加 JSON 语言包后，点击重新加载。缺少的翻译使用内置回退。") }}</p>
    <small class="muted" style="overflow-wrap:anywhere">{{languages.directory}}</small>
    <p v-if="languageProblem" class="error" role="alert" style="white-space:pre-wrap">{{languageProblem}}</p>
   </section>
   <section>
    <h2>{{ $t("外观与布局") }}</h2>
    <label class="row spread">{{ $t("深色外观") }}<input type="checkbox" role="switch" v-model="dark"></label>
    <label class="row spread">{{ $t("关闭窗口时隐藏到系统托盘") }}<input type="checkbox" role="switch" :checked="closeToTray" @change="setTray(($event.target as HTMLInputElement).checked)"></label>
    <p>{{ $t("从托盘恢复窗口或退出。托盘不可用时将最小化。") }}</p>
    <p>{{ $t("拖动预览区右侧或下方的分隔线调整大小，双击可单独还原。") }}</p>
    <button type="button" @click="emit('reset');popup=''"><RotateCcw/>{{ $t("还原面板尺寸") }}</button>
   </section>
   <Migration :disabled="processing"/>
  </div>
  <p class="settings-note">{{ $t("工作区设置保存在本机，预设与任务日志按功能独立保存。") }}</p>
  </template>
  <AgentSettings v-else-if="settingsPage==='agent'"/>
  <DiagnosticsSettings v-else-if="settingsPage==='diagnostics'"/>
  <template v-else>
   <div class="row spread runtime-banner">
    <p><b>{{ $t("本机环境") }}</b>　{{system?.system}} · {{diagnostic(system?.report.gpu)||$t("尚未检测 GPU")}}</p>
    <button type="button" class="link" @click="openMaintenanceLogs">{{ $t("环境维护日志") }}</button>
    <div role="alert" class="runtime-problem row" v-if="operationError">
     <p class="error">{{operationError}}</p>
     <button type="button" class="link" @click="copy(operationError)">{{ $t("复制详情") }}</button>
    </div>
   </div>
   <small v-if="processing" class="warning">{{ $t("任务运行中，结束后可以修改配置。") }}</small>
   <small v-else-if="imageSrPending" class="warning">{{ $t("正在取消 ImageSR 预览，结束后可以修改配置。") }}</small>
   <small v-else-if="previewPending" class="warning">{{ $t("正在结束预览，完成后可以修改配置。") }}</small>
   <small v-else-if="mattingPhase" class="warning">{{ $t("模型准备中，完成后可以修改配置。") }}</small>
   <div :key="settingsPage" class="runtime-panel">
    <fieldset :disabled="processing||!!operation||previewPending||mattingBusy">
     <RuntimeDevelopment v-if="settingsPage==='dev'"/>
     <RuntimeMatting v-else-if="settingsPage==='matting'"/>
     <RuntimeUpscale v-else/>
    </fieldset>
   </div>
  </template>
  <div v-if="operation" class="row runtime-progress">
   <span role="status" :title="diagnostic(operation.message)">{{$t(taskTitle)}} · {{diagnostic(operation.message)}}</span>
   <progress class="flex" :max="100" :value="operation.percent<0?undefined:operation.percent" :aria-label="$t('配置进度')"/>
   <button @click="cancelOperation">{{ $t("取消操作") }}</button>
  </div>
 </Modal>
</template>
