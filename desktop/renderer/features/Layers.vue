<script setup lang="ts">
import {ArrowUp,ArrowDown,Trash2,Type,ImagePlus,Image,Copy,Eye,EyeOff,Layers3,Ellipsis,Pencil,ArrowUpToLine,ArrowDownToLine} from '@lucide/vue'
import {computed,nextTick,ref,watch} from 'vue'
import {type Layer,clone} from '../domain/catalog'
import {newLayer} from '../domain/layers'
import {items,current} from '../workspace/materials'
import {layerIndex,stage} from '../workspace/editor'
import {registerLayerMenu} from '../workspace/layerSelection'
import {running} from '../jobs/run'
import ActionMenu from '../shared/ActionMenu.vue'
import LayerProperties from './LayerProperties.vue'
const props=defineProps<{layers:Layer[],documentMode?:boolean}>()
const row=computed(()=>props.layers[layerIndex.value])
// The engine paints from back to front. Show the topmost layer first in the list.
const stack=computed(()=>props.layers.map((l,i)=>({l,i})).reverse())
const list=ref<HTMLElement>()
const menu=ref<InstanceType<typeof ActionMenu>>()
const editing=ref<Layer>()
const revision=ref(0)
function reveal(){
 nextTick(()=>list.value?.querySelector('.selected')?.scrollIntoView({block:'nearest'}))
}
watch(layerIndex,reveal)
function add(type:Layer['type']){
 const l=newLayer(type,props.documentMode)
 let number=props.layers.length+1
 while(props.layers.some(x=>x.name===l.name+' '+number))number++
 l.name+=' '+number
 if(type==='image'){
  const choice=items.value.find(it=>it.id!==current.value?.id)??current.value
  l.asset=choice?.id||''
  l.fileName=choice?.name||''
 }
 props.layers.push(l)
 layerIndex.value=props.layers.length-1
 stage.value='draft'
 reveal()
}
function duplicate(){
 if(!row.value)return
 const layer=clone(row.value)
 layer.name+=' 副本'
 props.layers.splice(layerIndex.value+1,0,layer)
 layerIndex.value++
}
function remove(){
 props.layers.splice(layerIndex.value,1)
 layerIndex.value=Math.max(0,Math.min(layerIndex.value,props.layers.length-1))
 revision.value++
 reveal()
}
function move(target:number){
 if(target<0||target>=props.layers.length||target===layerIndex.value)return
 props.layers.splice(target,0,...props.layers.splice(layerIndex.value,1))
 layerIndex.value=target
}
function rename(){
 if(!row.value||running.value)return
 editing.value=row.value
 nextTick(()=>list.value?.querySelector('input')?.select())
}
function finish(e:Event){
 if(editing.value)editing.value.name=(e.target as HTMLInputElement).value.trim()||editing.value.name
 editing.value=undefined
}
function show(e:MouseEvent|KeyboardEvent,i:number){
 if(running.value||!props.layers[i]||e.target instanceof HTMLInputElement)return
 layerIndex.value=i
 menu.value?.open(e)
}
registerLayerMenu(show)
const actions=computed(()=>[
 {label:'重命名',icon:Pencil,run:rename,hint:'F2'},
 {label:'复制元素',icon:Copy,run:duplicate},
 {label:row.value?.visible?'隐藏元素':'显示元素',icon:row.value?.visible?EyeOff:Eye,run:()=>{if(row.value)row.value.visible=!row.value.visible}},
 {label:'置顶',icon:ArrowUpToLine,divider:true,disabled:layerIndex.value===props.layers.length-1,run:()=>move(props.layers.length-1)},
 {label:'置底',icon:ArrowDownToLine,disabled:!layerIndex.value,run:()=>move(0)},
 {label:'删除元素',icon:Trash2,divider:true,danger:true,run:remove},
])
</script>
<template>
<div class="layer-editor">
 <div class="layer-tools row">
  <h2><Layers3/>{{ $t("叠加元素") }} <small>{{layers.length}}</small></h2>
  <button data-layer-move type="button" @click="add('text')"><Type/>{{ $t("文字") }}</button>
  <button data-layer-move type="button" @click="add('image')"><ImagePlus/>{{ $t("图片") }}</button>
  <span class="flex"/>
  <button type="button" class="icon" @click="move(layerIndex+1)" :disabled="layerIndex>=layers.length-1" :aria-label="$t('上移')" :title="$t('上移')"><ArrowUp/></button>
  <button type="button" class="icon" @click="move(layerIndex-1)" :disabled="!layerIndex" :aria-label="$t('下移')" :title="$t('下移')"><ArrowDown/></button>
  <button type="button" class="icon" :disabled="!row" @click="show($event,layerIndex)" :aria-label="$t('元素操作')" aria-haspopup="menu" :title="$t('更多操作 · 也可右键单击元素')"><Ellipsis/></button>
 </div>
 <div class="layer-split">
  <div ref="list" class="layer-list">
   <div v-for="{l,i} in stack" :key="i" :class="{selected:i===layerIndex,hiddenLayer:!l.visible}" @contextmenu="show($event,i)">
    <input v-if="editing===l" :value="l.name" :aria-label="$t('元素名称')" @blur="finish" @keydown.enter.prevent="finish" @keydown.esc.stop.prevent="editing=undefined">
    <button v-else type="button" :data-layer-move="i===layerIndex?'':undefined" :aria-pressed="i===layerIndex" :title="((l.name||$t('未命名'))+$t(' · 双击改名，右键更多操作'))"
      @click="layerIndex=i" @dblclick="rename" @keydown.f2.prevent="layerIndex=i;rename()" @keydown.shift.f10.prevent="show($event,i)">
     <Type v-if="l.type==='text'"/><Image v-else/><span>{{l.name||$t("未命名")}}</span>
    </button>
    <button class="icon quiet" type="button" :title="(l.visible?$t('隐藏元素'):$t('显示元素'))" :aria-label="((l.visible?$t('隐藏'):$t('显示'))+l.name)" @click="l.visible=!l.visible"><Eye v-if="l.visible"/><EyeOff v-else/></button>
   </div>
   <span v-if="!layers.length" class="muted">{{ $t("暂无元素") }}</span>
  </div>
  <LayerProperties v-if="row" :key="layerIndex+'-'+revision" :layer="row" :doc="!!documentMode"/>
  <div class="empty" v-else><Layers3/><b>{{ $t("添加文字或图片") }}</b><p>{{ $t("选择元素即可编辑，右键查看更多操作。") }}</p></div>
 </div>
 <ActionMenu ref="menu" :items="actions"/>
</div>
</template>
