<script setup lang="ts">
import {defineAsyncComponent,computed,watch,watchEffect,onMounted,onBeforeUnmount} from 'vue'
import {Moon,Sun,Settings as SettingsIcon,PanelRightClose,PanelRightOpen} from '@lucide/vue'
import Navigation from './workspace/Navigation.vue'
import PlannedWorkspace from './workspace/PlannedWorkspace.vue'
const FileWorkspace=defineAsyncComponent(()=>import('./fileTools/FileWorkspace.vue'))
import {plannedPage,filePage,fileBusy} from './workspace/navigation'
import {fileOutput} from './fileTools/session'
import ImportSurface from './workspace/ImportSurface.vue'
import Settings from './workspace/Settings.vue'
import BatchAcceleration from './workspace/BatchAcceleration.vue'
import {product} from './workspace/product'
import About from './workspace/About.vue'
import AppStatus from './workspace/AppStatus.vue'
import Workflow from './workflow/Workflow.vue'
import {workflowOpen,nodePanelHidden} from './workflow/session'
import {feature,stage,mode,dark,layerIndex,inspectorHidden as toolHidden} from './workspace/editor'
import {selectAll} from './workspace/gallery'
import {useSplit} from './workspace/split'
import {notice,popup,persist} from './shared/browser'
import {running} from './jobs/run'
import ResultInfo from './jobs/ResultInfo.vue'
import OutputPanel from './workspace/OutputPanel.vue'
import Studio from './preview/Studio.vue'
import Inspector from './features/Inspector.vue'
import LogPanel from './jobs/LogPanel.vue'
import Actions from './jobs/Actions.vue'
import SingleActions from './workspace/SingleActions.vue'
import {singleMode,editingSingle,singleBusy} from './workspace/mode'
import ModeSwitch from './workspace/ModeSwitch.vue'
import {importing} from './workspace/imports'
import {ready} from './workspace/editor'
const showOutput=computed(()=>!plannedPage.value&&!singleMode.value&&(!filePage.value||!!fileOutput.value))
const inspectorHidden=computed({
 get:()=>workflowOpen.value?nodePanelHidden.value:toolHidden.value,
 set:v=>{if(workflowOpen.value)nodePanelHidden.value=v;else toolHidden.value=v}
})
const {panes,sizes,drag,reset,resetDock,outputCollapsed}=useSplit()
document.title=product.TITLE
watchEffect(()=>{document.documentElement.dataset.theme=dark.value?'dark':'light'})
watch(dark,v=>persist('dark',v))
watch(feature,()=>{layerIndex.value=0;stage.value='draft'},{flush:'sync'})
function selectShortcut(e:KeyboardEvent){
 if(e.defaultPrevented||e.isComposing||!(e.ctrlKey||e.metaKey)||e.altKey||e.shiftKey||e.key.toLowerCase()!=='a')return
 const target=e.target
 if(!(target instanceof HTMLElement)||target.isContentEditable||target.closest('textarea,input:not([type=checkbox],[type=radio],[type=range]),select[multiple]'))return
 // 全局拦下 Chromium 的整页文字全选，包括会截断冒泡的右键菜单。
 e.preventDefault()
 if(e.repeat||singleMode.value||popup.value||workflowOpen.value||plannedPage.value||fileBusy.value||mode.value==='single'||running.value)return
 if(!target.closest('.studio')&&!(target===document.body&&document.querySelector('.studio:hover')))return
 window.getSelection()?.removeAllRanges()
 selectAll()
}
onMounted(()=>window.addEventListener('keydown',selectShortcut,true))
onBeforeUnmount(()=>window.removeEventListener('keydown',selectShortcut,true))
</script>
<template>
<ImportSurface/>
<header class="topbar">
 <div class="brand">
  <svg width="29" height="29" viewBox="0 0 28 28" aria-hidden="true"><path fill="currentColor" d="M2 2h16.5a8 8 0 1 1 0 16H14l-5 7V12h9.5a2 2 0 0 0 0-4H2Z"/><path fill="currentColor" opacity=".58" d="M2 12h4.8v8.3L2 26Z"/></svg>
  {{product.NAME}}
 </div>
 <ModeSwitch v-if="!workflowOpen" :disabled="!ready||running||singleBusy||importing||fileBusy"/>
 <Navigation/>
 <div class="row toolbar">
  <button v-if="!singleMode||editingSingle" class="icon quiet inspector-toggle" :aria-expanded="!inspectorHidden" :aria-label="(inspectorHidden?$t('展开操作栏'):$t('收起操作栏'))"
    :title="(inspectorHidden?$t('展开操作栏'):$t('收起操作栏'))" @click="inspectorHidden=!inspectorHidden">
   <PanelRightOpen v-if="inspectorHidden"/><PanelRightClose v-else/>
  </button>
  <BatchAcceleration v-if="!singleMode"/>
  <button class="icon quiet" :title="(dark?$t('切换浅色'):$t('切换深色'))" @click="dark=!dark"><Sun v-if="dark"/><Moon v-else/></button>
  <button class="icon quiet settings-trigger" :aria-label="$t('工作区设置')" :title="$t('工作区设置')" @click="popup='settings'"><SettingsIcon/></button>
  <About/>
 </div>
</header>
<Workflow v-if="workflowOpen" @resize="drag($event,'dock')" @reset-dock="resetDock"/>
<template v-else>
<PlannedWorkspace v-if="plannedPage" :key="plannedPage.id" :tool="plannedPage" :collapsed="inspectorHidden" @browse="popup='tools'"/>
<FileWorkspace v-else-if="filePage" :key="filePage.id" :tool="filePage" :collapsed="inspectorHidden"/>
<main v-else :style="singleMode&&!editingSingle?{gridTemplateColumns:'minmax(0,1fr)'}:panes" :class="{'inspector-hidden':inspectorHidden||singleMode&&!editingSingle,'single-workspace':singleMode}">
 <Studio/>
 <div class="gutter right" :title="$t('拖动调整参数栏宽度，双击恢复')" @pointerdown="drag($event,'right')" @dblclick="sizes.right=0"></div>
 <ResultInfo v-if="stage==='results'"/>
 <Inspector v-show="stage!=='results'" :locked="running||singleBusy"/>
</main>
<!-- Keep the settings maintenance log dialog available independently of the output controls. -->
<div v-show="showOutput" class="dock" :class="{folded:outputCollapsed}">
 <div class="dock-resize" :title="$t('拖动调整下方面板高度，双击恢复')" @pointerdown="drag($event,'dock')" @dblclick="resetDock"></div>
 <OutputPanel v-if="showOutput" v-model:collapsed="outputCollapsed"/><LogPanel/>
</div>
<SingleActions v-if="singleMode"/>
<Actions v-else-if="!plannedPage&&!filePage"/>
</template>
<AppStatus/>
<div class="toast" v-if="notice&&!popup" role="status">{{$t(notice)}}</div>
<Settings @reset="reset();nodePanelHidden=false"/>
</template>
