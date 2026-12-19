<script setup lang="ts">
import {computed,ref,onMounted,onBeforeUnmount} from 'vue'
import {Plus,Play,Square,Save,FileUp,Download,FolderOpen,FilePlus2,Undo2,Redo2,Network,Workflow,CheckCircle2,TriangleAlert} from '@lucide/vue'
import Modal from '../shared/Modal.vue'
import LogPanel from '../jobs/LogPanel.vue'
import {popup} from '../shared/browser'
import {runtime} from '../workspace/runtimeSettings'
import ResourceMeters from '../workspace/ResourceMeters.vue'
import {nodeLabel} from '../domain/workflow'
import {History,FolderSync,RefreshCw,PanelLeft} from '@lucide/vue'
import Remap from './Remap.vue'
import WorkflowResults from './WorkflowResults.vue'
import Canvas from './Canvas.vue'
import NodeLibrary from './NodeLibrary.vue'
import NodeEditor from './NodeEditor.vue'
import FlowOutput from './FlowOutput.vue'
import {outputFolded as folded} from './outputPolicy'
import NodePanel from './NodePanel.vue'
import {nodePanelHidden,workflowRunning} from './session'
import {graph,openSave,importFlow,exportFlow,dirty,fresh,
 undoStack,redoStack,historyStep,arrange} from './document'
import {completed,receipt,preview,authorize,needsPermission,currentRun,canRetry,canStart,planning,refreshPlan,runs,recent,review,run,outcome,stop,cancelFromHistory,stateOf,stateNames,limit,limits,active,failed,blocked,locateFailure} from './execution'
import WorkflowTemplates from './WorkflowTemplates.vue'
import {diagnostic,logDate,t} from '../i18n'
const targets=computed(()=>{
 const steps=preview.value.steps.filter(s=>s.outputs.length)
 // Keep every write in the run log. The manifest lists each final destination once.
 const last=new Map<string,string>()
 for(const s of steps)for(const path of s.outputs)last.set(path,s.id)
 return steps.map(s=>{
  const outputs=s.outputs.filter(path=>last.get(path)===s.id)
  return {...s,outputs,replaced:s.outputs.length-outputs.length}
 })
})
const nameOf=(id:string)=>{
 const n=graph.value.nodes.find(n=>n.id===id)
 return n?nodeLabel(graph.value,n,t):''
}
const runningSummary=computed(()=>active.value.length>1?t('并行 {0} 项 · {1}',[active.value.length,active.value.map(nameOf).join('、')]):t('运行中 · {0}',[active.value.map(nameOf).join('、')]))
import './workflow.css'
import './status.css'
const canvas=ref<InstanceType<typeof Canvas>>()
const showLibrary=ref(false)
const libraryToggle=ref<HTMLButtonElement>()
function closeLibrary(){
 showLibrary.value=false
 libraryToggle.value?.focus()
}
const file=ref<HTMLInputElement>()
const emit=defineEmits<{resize:[e:PointerEvent],resetDock:[]}>()
function history(){
 popup.value='flow-history'
 void recent()
}
async function picked(e:Event){
 const input=e.target as HTMLInputElement
 if(input.files?.length)await importFlow(input.files[0])
 input.value=''
}
function keys(e:KeyboardEvent){
 if(popup.value||!(e.ctrlKey||e.metaKey)||e.key.toLowerCase()!=='s')return
 e.preventDefault()
 if(!workflowRunning.value)openSave()
}
onMounted(()=>window.addEventListener('keydown',keys))
onBeforeUnmount(()=>window.removeEventListener('keydown',keys))
</script>
<template>
<main class="flow-root" :class="{wide:nodePanelHidden,'with-library':showLibrary}">
 <fieldset class="flow-bar row" :disabled="workflowRunning">
  <button ref="libraryToggle" class="library-toggle" :aria-expanded="showLibrary" aria-controls="node-library"
   :title="(showLibrary?$t('收起节点库'):$t('展开节点库'))" @click="showLibrary=!showLibrary"><PanelLeft/>{{ $t("节点库") }}</button>
  <h2><Workflow/><span>{{graph.name}}{{dirty?' *':''}}</span></h2>
  <button class="icon quiet" :aria-label="$t('新建流程')" :title="$t('新建空白流程')" @click="fresh"><FilePlus2/></button>
  <button @click="popup='flow-library'"><FolderOpen/>{{ $t("模板库") }}</button>
  <button @click="openSave" :disabled="!graph.nodes.length" :title="$t('保存为我的模板 (Ctrl+S)')"><Save/>{{ $t("保存模板") }}</button>
  <button class="quiet" :aria-label="$t('导入流程')" :title="$t('导入 JSON')" @click="file?.click()"><FileUp/><span>{{ $t("导入") }}</span></button>
  <button class="quiet" :aria-label="$t('导出流程')" :title="$t('导出 JSON，包含参数及目录路径')" @click="exportFlow"><Download/><span>{{ $t("导出") }}</span></button>
  <button class="icon quiet" :aria-label="$t('批量替换根目录')" :title="$t('批量替换根目录')" @click="popup='flow-remap'"><FolderSync/></button>
  <button class="icon quiet" :aria-label="$t('运行历史')" :title="$t('运行历史')" @click="history"><History/></button>
  <input type="file" hidden accept=".json" ref="file" @change="picked">
  <span class="flex"/>
  <label class="concurrency" :title="(runtime.batchAcceleration!=='off'?$t('按依赖调度，设为 1 时逐个处理'):$t('已关闭批量加速，可点击顶栏闪电图标开启'))">{{ $t("并行上限") }} <select v-if="runtime.batchAcceleration!=='off'" v-model="limit" :aria-label="$t('并行上限')"><option v-for="n in limits" :key="n" :value="n">{{n}}</option></select>
   <select v-else disabled :aria-label="$t('并行上限')"><option>1</option></select>
  </label>
  <button class="icon quiet" :disabled="!undoStack.length" @click="historyStep()" :aria-label="$t('撤销')" :title="$t('撤销')"><Undo2/></button>
  <button class="icon quiet" :disabled="!redoStack.length" @click="historyStep(true)" :aria-label="$t('重做')" :title="$t('重做')"><Redo2/></button>
  <button :disabled="!graph.nodes.length" @click="arrange"><Network/>{{ $t("自动排列") }}</button>
  <button class="primary" @click="canvas?.openAdd($event)" aria-haspopup="menu"><Plus/>{{ $t("添加节点") }}</button>
 </fieldset>
 <NodeLibrary v-if="showLibrary" @close="closeLibrary" @add="canvas?.insertFromLibrary($event)"/>
 <Canvas ref="canvas"/><NodePanel v-if="!nodePanelHidden"/>
</main>
<div class="dock flow-dock" :class="{folded}">
 <div class="dock-resize" :title="$t('拖动调整下方面板高度，双击恢复')" @pointerdown="emit('resize',$event)" @dblclick="emit('resetDock')"></div>
 <FlowOutput/>
 <LogPanel/>
</div>
<footer class="actions">
 <b v-if="!graph.nodes.length" class="muted">{{ $t("空白画布") }}</b>
 <button v-else-if="failed.length" class="link failure-link" @click="locateFailure()"><TriangleAlert/>{{ $t("失败 {0} · 阻塞 {1} · 定位", [failed.length, blocked.length]) }}</button>
 <b v-else class="row" :class="preview.errors.length?'warning':'ok'">
  <TriangleAlert v-if="preview.errors.length"/><CheckCircle2 v-else/>
  {{preview.errors.length?$t("待调整 {0} 项",[preview.errors.length]):$t("连接有效")}}
 </b>
 <span>{{ $t("{0} 个节点　{1} 条连线", [graph.nodes.length, graph.edges.length]) }}</span>
 <div class="progress">
  <div class="row spread"><span>{{(workflowRunning?runningSummary:outcome||$t("就绪"))}}</span><span>{{completed.length}} / {{graph.nodes.length}}</span></div>
  <progress :max="graph.nodes.length||1" :value="completed.length"/>
 </div>
 <button v-if="needsPermission&&!workflowRunning" @click="authorize">{{ $t("授权路径") }}</button>
 <button v-if="!workflowRunning" class="quiet icon" :title="$t('刷新清单')" :aria-label="$t('刷新清单')" :disabled="planning||!graph.nodes.length" @click="refreshPlan"><RefreshCw/></button>
 <button v-if="!workflowRunning&&canRetry" class="retry-branch" @click="run(true)">{{failed.length?$t("重试失败分支"):$t("继续未完成")}}</button>
 <ResourceMeters/>
 <button class="cancel" v-if="workflowRunning" @click="stop"><Square/>{{ $t("取消运行") }}</button>
 <button v-if="!workflowRunning" class="primary run" @click="currentRun?refreshPlan():run()" :title="(!graph.nodes.length?$t('请先选择模板或添加节点'):preview.errors[0]||$t('使用当前清单处理文件'))" :disabled="!graph.nodes.length||(!currentRun&&!canStart)"><Play/>{{currentRun?$t("重新规划"):$t("运行流程")}}</button>
</footer>
<Remap v-if="popup==='flow-remap'"/>
<Modal v-if="popup==='flow-history'" :title="$t('工作流运行历史')">
 <div class="stack">
  <p>{{ $t("载入原始清单、提交记录和节点日志。未完成任务可按原参数继续。") }}</p>
  <small v-if="!runs.length">{{ $t("暂无运行记录") }}</small>
  <template v-for="r in runs" :key="r.run_id">
  <div v-if="r.status==='running'" class="row spread">
   <b>{{r.name}}</b><small>{{ $t("运行中") }}</small>
   <button class="cancel" @click="cancelFromHistory(r)"><Square/>{{ $t("取消运行") }}</button>
  </div>
  <button v-else class="row spread" @click="review(r.run_id)">
   <b>{{r.name}}</b> <small>{{ $t("{0} · {1} · 第 {2} 轮", [logDate(r.time), r.run_id.slice(0,8), r.attempt]) }}</small>
   <span>{{({running:$t("运行中"),completed:$t("已完成"),failed:$t("失败"),interrupted:$t("中断"),cancelled:$t("已取消")})[r.status]}}</span>
  </button>
  </template>
 </div>
</Modal>
<NodeEditor v-if="popup==='flow-node'"/>
<WorkflowTemplates v-if="popup==='flow-library'||popup==='flow-save'"/>
<Modal v-if="popup==='flow-output'" :title="$t('流程输出清单')">
 <div class="flow-dest stack">
  <p v-for="msg in preview.errors" :key="msg" class="warning">{{msg}}</p>
  <p v-if="!preview.errors.length">{{ $t("预计输出 {0} 个文件 · 成功提交 {1} 个。", [preview.outputs.length, receipt.size]) }}</p>
  <section v-for="s in targets" :key="s.id" class="stack">
   <b>{{nameOf(s.id)}} · {{$t(stateNames[stateOf(s.id)])}}<span v-if="s.outputs.length"> {{ $t("· {0} 个文件", [s.outputs.length]) }}</span>
    <span v-if="s.replaced" class="warning"> {{ $t("· {0} 个文件计划由下游覆盖", [s.replaced]) }}</span>
   </b>
   <small v-for="w in s.warnings" class="warning">{{diagnostic(w)}}</small>
   <WorkflowResults :paths="s.outputs"/>
  </section>
 </div>
</Modal>
</template>
