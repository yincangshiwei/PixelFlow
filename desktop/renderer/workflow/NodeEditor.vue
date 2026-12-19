<script setup lang="ts">
import {onBeforeUnmount,provide,reactive} from 'vue'
import {defaults,clone,type Feature} from '../domain/catalog'
import {formDrafts,nodeRenameLock} from '../features/formContext'
import FeatureFields from '../features/FeatureFields.vue'
import FormatField from '../features/FormatField.vue'
import {assetFor} from '../workspace/layerAssets'
import {full} from '../domain/catalog'
import {layerIndex,stage} from '../workspace/editor'
import {popup,inform} from '../shared/browser'
import Modal from '../shared/Modal.vue'
import {checkpoint,editingNode,graph} from './document'
import {titles} from './nodes'
import NodeLinks from './NodeLinks.vue'
import {nodeParameterError,renameLock} from '../domain/workflow'
import {t} from '../i18n'
const node=editingNode.value!
const feature=node.kind as Feature
const draft=reactive(defaults())
Object.assign(draft[feature],clone(node.params))
provide(formDrafts,draft)
provide(nodeRenameLock,renameLock(graph.value,node))
const working={...node,params:draft[feature]}
const previousIndex=layerIndex.value,previousStage=stage.value
layerIndex.value=0
onBeforeUnmount(()=>{layerIndex.value=previousIndex;stage.value=previousStage;editingNode.value=undefined})
function apply(){
 const error=nodeParameterError(graph.value,working)
 if(error)return inform(t('{0} · {1}',[t(titles[feature]),t(error)]))
 checkpoint()
 node.params=clone(working.params);node.preset=''
 for(const l of node.params.elements??node.params.overlay_layers??[]){
   const image=assetFor(l)
   if(l.type==='image'&&image)l.asset=full(image)
 }
 popup.value=''
}
</script>
<template>
<Modal :title="$t('节点参数 · ')+$t(titles[feature])">
 <div class="node-layout">
 <div class="inspector pane node-inspector">
  <form id="parameters" :class="feature" @submit.prevent="apply">
   <fieldset><FeatureFields :feature="feature"/></fieldset>
  </form>
 </div>
 <aside class="node-side">
  <FormatField :feature="feature" :params="working.params"/>
  <NodeLinks :node="working" readonly/>
 </aside>
 </div>
 <div class="row">
  <small>{{ $t("修改仅应用于此节点") }}</small><span class="flex"/>
  <button @click="popup=''">{{ $t("取消") }}</button><button class="primary" form="parameters" type="submit">{{ $t("应用到节点") }}</button>
 </div>
</Modal>
</template>
