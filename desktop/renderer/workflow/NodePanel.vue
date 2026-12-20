<script setup lang="ts">
import {computed,ref,watch,nextTick} from 'vue'
import {SlidersHorizontal,Unlink,Trash2,FolderOpen,Images,FilePlus2,Workflow} from '@lucide/vue'
import {clone,defaults} from '../domain/catalog'
import {outputType,keepsInputName,type FlowNode} from '../domain/workflow'
import {optionsFor} from '../workspace/editor'
import {profilesFor} from '../workspace/presets'
import {popup} from '../shared/browser'
import {items,selected} from '../workspace/materials'
import {importing,choose} from '../workspace/imports'
import {graph,focusRequest,selectedEdge,currentNode as node,editingNode,checkpoint,removeSelection} from './document'
import {nodeIcon,titles,typeName,isFeature,describe} from './nodes'
import {workflowRunning} from './session'
import {preview} from './execution'
import NodeLinks from './NodeLinks.vue'
import RenameRules from '../fileTools/RenameRules.vue'
import {fileParameters} from '../fileTools/session'
import {defaults as organizeDefaults} from '../fileTools/organize'
import NodeOutput from './NodeOutput.vue'
import DirectoryPicker from './DirectoryPicker.vue'
import NodeStatus from './NodeStatus.vue'
import RuntimeLink from '../workspace/RuntimeLink.vue'
const panel=ref<HTMLElement>()
watch([()=>node.value?.id,focusRequest],()=>nextTick(()=>panel.value?.scrollTo(0,0)))
const folders=computed(()=>[...new Set(items.value.map(it=>it.dir))].filter(s=>/^(?:[a-z]:|[\\/])/i.test(s)))
function find(id:string){return graph.value.nodes.find(n=>n.id===id)!}
async function browse(n:FlowNode){
 const path=await window.pixelHost?.chooseOutput()
 if(path&&!workflowRunning.value){checkpoint();n.params.path=path}
}
const profiles=computed(()=>node.value&&(isFeature(node.value.kind)||node.value.kind==='rename')?profilesFor(node.value.kind):[])
function loadParams(n:FlowNode,event:Event){
 if(!isFeature(n.kind)&&n.kind!=='rename')return
 const control=event.target as HTMLSelectElement
 const value=control.value
 control.value=''
 if(!value)return
 const profile=profiles.value[Number(value)]
 const data=value==='draft'?(n.kind==='rename'?fileParameters('rename'):optionsFor(n.kind)):
   value==='default'?(n.kind==='rename'?organizeDefaults('rename'):defaults()[n.kind]):profile.data
 checkpoint()
 n.params=clone(data)
 delete n.params.keep_matting
 n.preset=profile?.name??(value==='draft'?'功能草稿':'默认预设')
}
function change(n:FlowNode,key:string,value:string|boolean){
 if(n.params[key]===value)return
 checkpoint()
 n.params[key]=value
 n.preset=''
}
</script>
<template>
<aside ref="panel" class="flow-panel">
 <header class="row"><h2><SlidersHorizontal/>{{selectedEdge?$t("连线属性"):$t("节点属性")}}</h2>
  <span class="flex"/><button v-if="node||selectedEdge" :disabled="workflowRunning" class="quiet icon" :aria-label="(selectedEdge?$t('删除连线'):$t('删除节点'))" :title="$t('删除选中项 (Del)')" @click="removeSelection"><Trash2/></button>
 </header>
 <NodeStatus v-if="node" :id="node.id"/>
 <fieldset :disabled="workflowRunning" class="flow-settings" v-if="node" :key="node.id">
  <section class="stack">
   <h2><component :is="nodeIcon(node.kind)"/>{{$t(titles[node.kind])}}<small> #{{graph.nodes.indexOf(node)+1}}</small></h2>
   <template v-if="node.kind==='source'">
    <label class="row"><input type="radio" name="flow-source" :checked="!node.params.selected" @change="change(node,'selected',false)">{{ $t("全部素材 {0} 张", [items.length]) }}</label>
    <label class="row"><input type="radio" name="flow-source" :checked="node.params.selected" @change="change(node,'selected',true)">{{ $t("仅勾选 {0} 张", [selected.length]) }}</label>
    <div class="row"><button :disabled="importing" :title="$t('选择图片、相机 RAW 或 HTML、DOCX、PDF 文档抽图')" @click="choose('files')"><FilePlus2/>{{ $t("添加文件") }}</button><button :disabled="importing" @click="choose('folders')"><FolderOpen/>{{ $t("文件夹") }}</button></div>
    <small>{{ $t("和预览区共用素材及勾选。保存模板只记录使用范围。") }}</small>
   </template>
   <template v-else-if="node.kind==='path'">
    <label class="field">{{ $t("绝对目录路径") }}<input list="flow-dirs" type="text" :aria-label="$t('绝对目录路径')" :value="node.params.path" :placeholder="$t('填写或选择目录')" @focus="checkpoint" @input="node.params.path=($event.target as HTMLInputElement).value"></label>
    <datalist id="flow-dirs"><option v-for="dir in folders" :key="dir" :value="dir"/></datalist>
    <DirectoryPicker :node="node"/>
    <button @click="browse(node)"><FolderOpen/>{{ $t("仅选择输出路径") }}</button>
    <small>{{ $t("目录可直接连到多个功能的“图片 / 目录”输入。导出的 JSON 会包含路径。") }}</small>
   </template>
   <p v-else-if="node.kind==='folder'">{{ $t("原目录递归读取可用图片。上游的保存目录只读取本批成功写出的图片。") }}</p>
   <template v-else-if="node.kind==='output'">
    <small v-if="keepsInputName(graph,node)">{{ $t("覆盖时沿用输入文件名和格式。") }}</small>
    <template v-else>
     <label class="field">{{ $t("输出名称") }}<input :aria-label="$t('输出名称')" :value="node.params.name" @focus="checkpoint" @input="node.params.name=($event.target as HTMLInputElement).value" maxlength="240"></label>
     <small>{{ $t("连接图片或文档，底部配置输出目录。自动沿用上游格式，多文件追加序号。") }}</small>
    </template>
   </template>
   <template v-else>
    <div class="row"><select :aria-label="$t('载入节点预设')" class="flex" value="" @change="loadParams(node,$event)">
     <option value="" disabled>{{node.preset||$t("载入预设或功能草稿")}}</option>
     <option value="default">{{ $t("默认预设") }}</option><option value="draft">{{ $t("复制当前功能草稿") }}</option>
     <option v-for="(p,i) in profiles" :key="p.name" :value="i">{{p.name}}</option>
    </select></div>
    <div v-if="node.kind==='rename'" class="stack" @focusin="checkpoint" @input="node.preset=''" @change="node.preset=''">
     <small>{{ $t('只另存副本，后续表格匹配沿用原始文件名。') }}</small>
     <RenameRules :options="node.params"/>
    </div>
    <div v-else class="row spread"><p>{{describe(node,graph)}}</p><button @click="editingNode=node;popup='flow-node'"><SlidersHorizontal/>{{ $t("编辑完整参数") }}</button></div>
    <RuntimeLink v-if="node.kind==='transparent_image'" :model="node.params.matting_model"/>
    <RuntimeLink v-else-if="node.kind==='upscale'" :engine="node.params.engine"/>
   </template>
  </section>
  <NodeLinks :node="node"/>
  <NodeOutput :node="node"/>
 </fieldset>
 <section v-else-if="selectedEdge" class="stack">
  <b>{{$t(titles[find(selectedEdge.from).kind])}} → {{$t(titles[find(selectedEdge.to).kind])}}</b>
  <small>{{ $t("传递{0}", [selectedEdge.port==='saved'?$t("本批保存目录"):typeName(outputType(find(selectedEdge.from)))]) }}</small>
  <button :disabled="workflowRunning" @click="removeSelection"><Unlink/>{{ $t("断开连线") }}</button>
 </section>
 <section v-else-if="!graph.nodes.length" class="stack">
  <h2><Workflow/>{{ $t("从哪里开始") }}</h2>
  <p>{{ $t("有现成素材时，选择官方模板就能带入当前素材。也可以从节点库拖入「当前素材」或「目录路径」。") }}</p>
  <small>{{ $t("选中节点后可在这里调整参数。常用的流程可以保存到「我的模板」。") }}</small>
 </section>
 <section v-else class="stack">
  <h2><Workflow/>{{graph.name}}</h2>
  <p>{{ $t("选中节点查看参数，双击功能节点直接编辑。选中连线后按 Delete 断开。") }}</p>
  <small>{{ $t("图片与目录都能直连功能输入。用保存目录串联时，下游只识别上一步本批生成的图片。") }}</small>
 </section>
 <section v-if="graph.nodes.length&&preview.errors.length" class="flow-errors stack"><b>{{ $t("待处理 {0} 项", [preview.errors.length]) }}</b><p v-for="(msg,i) in preview.errors" :key="i">{{msg}}</p></section>
</aside>
</template>
