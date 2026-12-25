<script setup lang="ts">
import {diagnostic} from '../i18n'
import {ref,watch,onBeforeUnmount,shallowReactive} from 'vue'
import {openFloating} from './floating'
import {enterEdit} from '../workspace/single'
import {singleMode,unsaved,savedImages} from '../workspace/mode'
import {t} from '../i18n'
import type {Item} from '../domain/catalog'
import {useVirtualGallery} from './virtualGallery'
import {Check,Ellipsis,AlertCircle,LoaderCircle,Clock3,Pause,ImageOff} from '@lucide/vue'
import MaterialMenu from './MaterialMenu.vue'
import {full,dim} from '../domain/catalog'
import {displayPath} from '../domain/displayPath'
import {mode} from '../workspace/editor'
import {active,statuses,isDupe,errors} from '../workspace/materials'
import {gridZoom,density,results,visible,label,pick,toggle,showImage,nameOf,dirOf,target,pathOf,canSelect,isSelected} from '../workspace/gallery'
import {running} from '../jobs/run'
import {wheelScale,zoomAt} from './zoom'
import Scene from './Scene.vue'
defineProps<{original:boolean}>()
const menu=ref<InstanceType<typeof MaterialMenu>>()
const readErrors=shallowReactive(new Map<string,string>())
function reportError(id:string,text:string){
 if(text)readErrors.set(id,text)
 else readErrors.delete(id)
}
const gallery=ref<HTMLElement>()
const {rows,range,virtual,scroll,reveal,showActive,setAnchor}=useVirtualGallery(gallery)
watch(density,size=>{if(size!=='custom')showActive()},{flush:'post'})
function navigate(index:number){
 const it=visible.value[index]
 if(!it)return
 active.value=it.id
 reveal(index,true)
}
let firstClick:{id:string,undo:()=>void}|undefined
let waiting=0
function clearClick(){clearTimeout(waiting)}
onBeforeUnmount(clearClick)
watch(singleMode,clearClick)
function openItem(it:Item){
 clearClick()
 if(singleMode.value)enterEdit(it)
 else pick(it.id)
}
function clickRow(event:MouseEvent,id:string){
 active.value=id
 if(singleMode.value){
  clearClick()
  if(event.detail<2)waiting=window.setTimeout(()=>{
   const item=visible.value.find(i=>i.id===id)
   if(item&&active.value===id)openFloating(item)
  },280)
  return
 }
 if(event.detail===2&&firstClick?.id===id){
   firstClick.undo()
   firstClick=undefined
   return
 }
 if(document.getSelection()?.type==='Range'&&!event.shiftKey&&event.detail)return
 const undo=toggle(id,event.shiftKey,event.detail===1)
 firstClick=undo&&event.detail===1?{id,undo}:undefined
}
function clickMark(event:MouseEvent,id:string){
 toggle(id,event.shiftKey)
 // Shift 区间与原生 checkbox 预设的翻转方向可能不同。
 const input=event.currentTarget as HTMLInputElement
 input.checked=isSelected(id)
}

// Keep one material as the anchor for a wheel gesture, even when changing the
// number of columns shifts another material underneath the stationary pointer.
let anchor:Element|null=null
let gesture={x:0,y:0,time:-Infinity}
function wheel(event:WheelEvent){
 const view=gallery.value
 if(mode.value!=='grid'||!view)return
 const scale=wheelScale(event,gridZoom.value,.7,5)
 if(scale===undefined||scale===gridZoom.value)return
 const {clientX:x,clientY:y,timeStamp:time}=event
 if(!anchor||!view.contains(anchor)||time-gesture.time>400||Math.hypot(x-gesture.x,y-gesture.y)>5){
  anchor=event.target instanceof Element?event.target.closest('.tile,.item-info,.file-row'):null
 }
 gesture={x,y,time}
 setAnchor(anchor)
 zoomAt(view,anchor,gridZoom,scale,event)
}
</script>
<template>
 <div ref="gallery" @wheel="wheel" @scroll.passive="scroll" :style="{'--grid-zoom':gridZoom}"
      :class="[mode==='grid'?'grid-preview':'path-list',gridZoom<=1.2?'small':gridZoom<1.8?'normal':'large',{virtual,'showing-results':results}]">
  <div class="table-head" v-if="mode==='list'">
   <span></span><span>{{ $t("源文件 / 目录") }}</span><span>{{ $t("原图尺寸") }}</span><span>{{singleMode?$t("输出名"):results?$t("本批输出路径"):$t("预计输出路径")}}</span><span>{{ $t("状态") }}</span><span></span>
  </div>
  <div v-if="range.before" aria-hidden="true" class="spacer" :style="{height:range.before+'px'}"/>
  <article v-for="(it,index) in rows" :key="it.id" class="file-row" :data-index="range.start+index"
           :aria-posinset="range.start+index+1" :aria-setsize="visible.length" @click="clickRow($event,it.id)" @dblclick="openItem(it)"
           @mousedown.left.shift.prevent
           @contextmenu="menu?.open($event,it)" @keydown.shift.f10.prevent="menu?.open($event,it)"
           :class="{chosen:it.id===active,selected:!singleMode&&isSelected(it.id),bad:!singleMode&&statuses[it.id]==='error'}">
   <label v-if="!singleMode" class="mark" @click.stop @dblclick.stop><input type="checkbox" :aria-label="$t('勾选 ')+full(it)" :checked="isSelected(it.id)" @click="clickMark($event,it.id)" :disabled="running||!canSelect(it.id)"></label>
   <span v-else-if="mode==='list'"></span>
   <button class="file-open" :title="singleMode?pathOf(it)+' · '+t('单击看图，双击编辑'):(pathOf(it)+(canSelect(it.id)?$t(' · 单击勾选 · Shift 连选'):'')+$t(' · 双击或按 Enter 单张查看'))" :aria-current="it.id===active"
           @keydown.enter.prevent="openItem(it)" @keydown.left.prevent="navigate(range.start+index-1)" @keydown.right.prevent="navigate(range.start+index+1)"
           @keydown.home.prevent="navigate(0)" @keydown.end.prevent="navigate(visible.length-1)">
    <span class="tile">
     <Scene v-if="showImage(it)" :item="it" :original="original" thumbnail @read-error="reportError(it.id,$event)"/>
     <span v-else class="no-preview"><ImageOff/><span>{{statuses[it.id]==='error'?$t("未生成结果"):$t(label(it))}}</span></span>
    </span>
    <span class="item-info">
     <span class="name"><b>{{mode==='list'?it.name:nameOf(it)}}</b><small v-if="isDupe(it)&&(!results||mode==='list')">{{ $t("同名") }}</small></span>
     <span class="directory" :title="mode==='list'?it.dir:dirOf(it)">{{displayPath(mode==='list'?it.dir:dirOf(it))}}</span>
     <span v-if="errors[it.id]||it.problem" class="error reason-text" :title="diagnostic(errors[it.id]||it.problem)">{{diagnostic(errors[it.id]||it.problem)}}</span>
     <span v-else-if="mode==='list'&&readErrors.has(it.id)" class="error reason-text" :title="readErrors.get(it.id)">{{readErrors.get(it.id)}}</span>
     <span v-else-if="it.previewWarning" class="reason-text">{{diagnostic(it.previewWarning)}}</span>
    </span>
   </button>
   <template v-if="mode==='list'">
    <span class="resolution">{{it.w?dim(it.w,it.h):'—'}}</span>
    <span v-if="singleMode" class="target-path">{{it.outputName||'—'}}</span>
    <span v-else class="target-path" :title="target(it)">{{displayPath(target(it),true)||$t("不在处理范围")}}</span>
   </template>
   <span v-if="singleMode&&(mode==='list'||unsaved.has(it.id)||savedImages.has(it.id))" class="status" :class="unsaved.has(it.id)?'warning':'ok'">
     {{unsaved.has(it.id)?$t('未保存'):savedImages.has(it.id)?$t('已保存'):'—'}}
   </span>
   <span v-else-if="!singleMode&&(mode==='list'||results||statuses[it.id])" class="status" :class="statuses[it.id]">
    <Check v-if="statuses[it.id]==='ok'"/><AlertCircle v-else-if="statuses[it.id]==='error'"/>
    <LoaderCircle class="spin" v-else-if="statuses[it.id]==='busy'"/><Pause v-else-if="statuses[it.id]==='stopped'"/><Clock3 v-else/>
    {{$t(label(it))}}
   </span>
   <button class="icon quiet show-detail" @click.stop="menu?.open($event,it)" @dblclick.stop :title="$t('更多操作 · 也可右键单击图片')" :aria-label="$t('素材操作')" aria-haspopup="menu"><Ellipsis/></button>
  </article>
  <div v-if="range.after" aria-hidden="true" class="spacer" :style="{height:range.after+'px'}"/>
 </div>
 <MaterialMenu ref="menu"/>
</template>
