<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,ref} from 'vue'
import {Plus,Minus,Maximize,Copy,Trash2,SlidersHorizontal,LayoutTemplate,Workflow,FileText} from '@lucide/vue'
import ActionMenu from '../shared/ActionMenu.vue'
import {popup} from '../shared/browser'
import {inputs,ports,outputType,connectionError,type FlowNode,type Kind,type Edge} from '../domain/workflow'
import {nodePanelHidden,workflowRunning} from './session'
import {graph,currentNode,selectedId,selectedEdge,select,removeSelection,editingNode,historyStep} from './document'
import {nodeWidth,nodeHeight,nodeIcon,titles,describe,typeName,kinds,isFeature,nodeDragType} from './nodes'
import {lastJob,stateOf,states,preview} from './execution'
import StateBadge from './StateBadge.vue'
import {openNodeLogs} from '../jobs/logs'
import {wire,useCanvas,outputY,inputY} from './view'
import {t} from '../i18n'
const {board,view,fit,local,world,zoom,wheel,insert,drag,arm,track,finish,draft,draftPath}=useCanvas()
const menu=ref<InstanceType<typeof ActionMenu>>()
const addMenu=ref<InstanceType<typeof ActionMenu>>()
let position:{x:number,y:number}|undefined
function openAdd(event:MouseEvent){
 if(workflowRunning.value)return
 draft.value=undefined
 position=event.type==='contextmenu'?world(local(event)):undefined
 addMenu.value?.open(event)
}
function insertFromLibrary(kind:Kind,event?:DragEvent){
 if(workflowRunning.value||popup.value)return
 draft.value=undefined
 const point=event&&world(local(event))
 insert(kind,point&&{x:point.x-nodeWidth/2,y:point.y-nodeHeight/2})
}
function dragOver(e:DragEvent){
 if(workflowRunning.value||!e.dataTransfer?.types.includes(nodeDragType))return
 e.preventDefault()
 e.dataTransfer.dropEffect='copy'
}
function drop(e:DragEvent){
 if(!e.dataTransfer?.types.includes(nodeDragType))return
 e.preventDefault()
 const id=e.dataTransfer.getData(nodeDragType)
 const kind=kinds.find(k=>k===id)
 if(kind)insertFromLibrary(kind,e)
}
defineExpose({openAdd,fit,insertFromLibrary})
function edit(n:FlowNode){
 if(workflowRunning.value)return
 select(n.id)
 if(isFeature(n.kind)){editingNode.value=n;popup.value='flow-node'}
 else nodePanelHidden.value=false
}
function nodeMenu(e:MouseEvent,node:FlowNode){
 if(workflowRunning.value)return
 select(node.id);draft.value=undefined;menu.value?.open(e)
}
const actions=computed(()=>[
 {label:'编辑节点',icon:SlidersHorizontal,run:()=>edit(currentNode.value!)},
 {label:'复制节点',icon:Copy,run:()=>{
  const n=currentNode.value!
  insert(n.kind,{x:n.x,y:n.y+178},n)
 }},
 {label:'删除节点',icon:Trash2,danger:true,divider:true,run:removeSelection,hint:'Del'}
])
const choices=kinds.map((kind:Kind)=>({label:titles[kind],icon:nodeIcon(kind),divider:kind==='transparent_image'||kind==='output',run:()=>insert(kind,position)}))
function pathWire(e:Edge){
 return e.input==='path'||e.port==='saved'||graph.value.nodes.find(n=>n.id===e.from)?.kind==='path'
}
const incomingPaths=computed(()=>new Set(graph.value.edges.filter(pathWire).map(e=>e.to+':'+e.input)))
const paths=computed(()=>new Map(preview.value.steps.filter(s=>s.outputs.length).map(s=>[s.id,s.directory||t('多个原图目录')])))
function lastFolder(path:string){return path.split(/[\\/]/).filter(Boolean).at(-1)||path}
function chooseWire(e:Edge){
 draft.value=undefined;select();selectedEdge.value=e
}
function portReason(to:string,input:string){
 return draft.value?connectionError(graph.value,{from:draft.value.node.id,port:draft.value.port,to,input},t):''
}
function keys(e:KeyboardEvent){
 if(popup.value||workflowRunning.value||(e.target instanceof Element&&e.target.closest('input,textarea,select,[role=menu]')))return
 if(e.key==='Escape'){draft.value=undefined;select()}
 if(e.key==='Delete'||e.key==='Backspace'){e.preventDefault();draft.value=undefined;removeSelection()}
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();historyStep(e.shiftKey)}
}
onMounted(()=>window.addEventListener('keydown',keys))
onBeforeUnmount(()=>window.removeEventListener('keydown',keys))
</script>
<template>
<section ref="board" class="flow-board" :aria-label="$t('工作流画布')" :class="{wiring:draft}"
 :style="{backgroundPosition:view.x+'px '+view.y+'px',backgroundSize:Math.max(8,22*view.k)+'px '+Math.max(8,22*view.k)+'px'}"
 @pointerdown="drag($event)" @pointermove="track" @wheel.prevent="wheel" @contextmenu.prevent="openAdd"
 @dragover="dragOver" @drop="drop">
 <div class="flow-world" :style="{transform:'translate('+view.x+'px,'+view.y+'px) scale('+view.k+')'}">
  <svg class="flow-wires" width="1" height="1">
   <g v-for="e in graph.edges" :key="e.to+':'+e.input">
    <path :d="wire(e)" class="wire" :class="{directoryWire:pathWire(e),focusWire:selectedEdge===e,finishedWire:stateOf(e.from)==='done',failedWire:['failed','blocked'].includes(stateOf(e.from)),runningWire:stateOf(e.from)==='running'}"/>
    <path :d="wire(e)" class="wire-target" @pointerdown.stop="chooseWire(e)" @contextmenu.stop.prevent="chooseWire(e)"/>
   </g>
   <path v-if="draft" :d="draftPath()" class="wire pending-wire"/>
  </svg>
  <article v-for="(n,i) in graph.nodes" :key="n.id" class="flow-node" :data-kind="n.kind" :data-node="n.id"
   :class="[stateOf(n.id),{picked:selectedId===n.id,executing:stateOf(n.id)==='running'}]" :data-state="stateOf(n.id)"
   :style="{left:n.x+'px',top:n.y+'px',width:nodeWidth+'px',height:nodeHeight+'px'}"
   @pointerdown.stop="drag($event,n)" @contextmenu.prevent.stop="nodeMenu($event,n)" @dblclick.stop="edit(n)">
   <div class="node-title row">
    <span class="node-symbol"><component :is="nodeIcon(n.kind)"/></span>
    <b>{{$t(titles[n.kind])}}</b>
    <small>{{String(i+1).padStart(2,'0')}}</small>
   </div>
   <div class="node-detail" :title="describe(n,graph)">{{describe(n,graph)}}</div>
   <button v-for="port in inputs(n)" :key="port.id" class="port in-port" :data-input="port.id" :data-id="n.id"
    :style="{top:inputY(n,port.id)+'px'}"
    :class="{incompatible:portReason(n.id,port.id),pathPort:port.id==='path'||incomingPaths.has(n.id+':'+port.id)}" :title="(portReason(n.id,port.id)||(port.id==='images'?$t('可直接接入原目录、保存目录或图片，自动识别支持的格式'):$t(port.label)))"
    :aria-label="$t('{0} · 输入{1}',[$t(titles[n.kind]),$t(port.label)])" :disabled="workflowRunning"
    @pointerdown.stop @click.stop="finish(n.id,port.id)" @dblclick.stop><i/>{{$t(port.label)}}</button>
   <button v-for="port in ports(n)" :key="port" :data-port="port" class="port out-port"
    :class="{pathPort:outputType(n,port)==='path',armed:draft?.node===n&&draft?.port===port}"
    :style="{top:outputY(n,port)+'px'}" :title="port==='saved'?$t('提交后传递本批保存目录和文件清单'):$t('向一个或多个下游传递{0}',[typeName(outputType(n,port))])"
    :aria-label="$t('{0} · 输出{1}',[$t(titles[n.kind]),port==='saved'?$t('保存目录'):typeName(outputType(n,port))])" :disabled="workflowRunning"
    @pointerdown.stop.prevent="arm(n,port,$event)" @click.stop="!$event.detail&&arm(n,port)" @dblclick.stop>
    {{port==='saved'?$t("保存目录"):typeName(outputType(n,port))}}<i/>
   </button>
   <div class="node-state">
    <StateBadge :id="n.id"/>
    <small v-if="!states.has(n.id)&&paths.has(n.id)" class="node-destination" :title="paths.get(n.id)">{{ $t("存至 {0}", [lastFolder(paths.get(n.id)!)]) }}</small>
    <small v-else-if="!states.has(n.id)&&isFeature(n.kind)&&!n.output.enabled" class="node-destination">{{ $t("仅临时传递") }}</small>
    <button v-if="states.has(n.id)" class="link" :title="$t('查看本次节点日志')" :aria-label="$t('查看节点日志 ')+(i+1)" @pointerdown.stop @dblclick.stop @click.stop="openNodeLogs(n.id,lastJob)"><FileText/>{{ $t("日志") }}</button>
   </div>
  </article>
 </div>
 <div v-if="!graph.nodes.length" class="flow-blank">
  <Workflow :size="46"/><b>{{ $t("创建工作流") }}</b>
  <div class="row" @pointerdown.stop>
   <button class="primary" @click="popup='flow-library'"><LayoutTemplate/>{{ $t("选择模板") }}</button>
   <button @click="openAdd"><Plus/>{{ $t("添加首个节点") }}</button>
  </div>
 </div>
 <div class="board-zoom row" @pointerdown.stop @contextmenu.stop.prevent>
  <button class="icon quiet" :title="$t('缩小画布')" :aria-label="$t('缩小画布')" @click="zoom(view.k/1.2)"><Minus/></button>
  <button class="link" title="100%" @click="zoom(1)">{{Math.round(view.k*100)}}%</button>
  <button class="icon quiet" :title="$t('放大画布')" :aria-label="$t('放大画布')" @click="zoom(view.k*1.2)"><Plus/></button>
  <button class="icon quiet" :title="$t('适应画布')" :aria-label="$t('适应画布')" @click="fit"><Maximize/></button>
 </div>
 <small class="flow-help">{{draft?$t("选择左侧输入口 · Esc 取消"):$t("拖动空白处平移 · 滚轮缩放 · 右键添加节点")}}</small>
 <ActionMenu ref="menu" :items="actions"/><ActionMenu ref="addMenu" :items="choices"/>
</section>
</template>
