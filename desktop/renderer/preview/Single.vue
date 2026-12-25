<script setup lang="ts">
import {displayPath} from '../domain/displayPath'
import {diagnostic} from '../i18n'
import {computed,ref,watch,onMounted,onBeforeUnmount,nextTick} from 'vue'
import {ChevronLeft,ChevronRight,Hand,Scan,ImageOff,Ellipsis,ArrowLeft} from '@lucide/vue'
import {active,errors} from '../workspace/materials'
import {visible,results,nameOf,dirOf,label,pathOf,showImage,toggle,previousMode,canSelect,isSelected} from '../workspace/gallery'
import {dim,full,type Item} from '../domain/catalog'
import {mode,feature,stage,compare,drafts} from '../workspace/editor'
import {system} from '../workspace/runtimeSettings'
import {running} from '../jobs/run'
import {editingSingle,singleBusy} from '../workspace/mode'
import {moveEdit,leaveEdit,showingEffect} from '../workspace/single'
import {artifact,pageNumber,imageSrPending} from './request'
import {popup} from '../shared/browser'
import {sizeLabel,metadataSummary,layout} from './composition'
import {wheelScale,zoomAt} from './zoom'
import Scene from './Scene.vue'
import MaterialMenu from './MaterialMenu.vue'
const menu=ref<InstanceType<typeof MaterialMenu>>()
const effect=ref<InstanceType<typeof Scene>>()
const props=defineProps<{current:Item}>()
const zoom=ref(1)
const viewport=ref<HTMLElement>()
const canvas=ref<HTMLElement>()
const pan=ref(false)
const notice=ref('')
const levels=[.25,.5,.75,1,1.5,2,3,4,8,16]
const selectedZoom=computed({
 get:()=>zoom.value,
 set:(ratio:number)=>ratio===1?reset():rescale(ratio)
})
const comparing=computed(()=>compare.value&&stage.value!=='source'&&showImage(props.current))
const showBase=computed(()=>editingSingle.value&&!showingEffect.value)
const index=computed(()=>visible.value.findIndex(x=>x.id===active.value))
function go(by:number){
 if(editingSingle.value)return moveEdit(by)
 const list=visible.value
 if(list.length)active.value=list[(index.value+by+list.length)%list.length].id
}
function keys(e:KeyboardEvent){
 if(e.defaultPrevented||popup.value||e.isComposing||e.ctrlKey||e.altKey||e.metaKey)return
 const target=e.target
 if(!(target instanceof HTMLElement)||target.isContentEditable||target.closest('input,textarea,select,dialog,[role=menu]'))return
 effect.value?.key(e)
 if(e.defaultPrevented)return
 if(e.key==='Escape')editingSingle.value?leaveEdit():mode.value=previousMode.value
 // 只在浏览原图和成片时翻张。编辑器、参数面板和工具按钮各自处理方向键。
 if(editingSingle.value||stage.value==='draft'||e.shiftKey||target!==document.body&&!target.closest('.viewport,.studio:focus'))return
 if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();go(e.key==='ArrowLeft'?-1:1)}
}
onMounted(()=>window.addEventListener('keydown',keys))
onBeforeUnmount(()=>{
 window.removeEventListener('keydown',keys)
 artifact.value='main';pageNumber.value=0
})
function reset(){
 zoom.value=1;pan.value=false
 if(canvas.value)canvas.value.style.translate=''
 viewport.value?.scrollTo(0,0)
}
function rescale(ratio:number,event?:WheelEvent){
 const view=viewport.value
 if(!view||!canvas.value)return
 const paper=event?.target instanceof Element?event.target.closest('.paper'):null
 if(ratio<=1)pan.value=false
 zoomAt(view,paper??canvas.value,zoom,ratio,event,canvas.value)
}
function wheel(event:WheelEvent){
 const ratio=wheelScale(event,zoom.value,levels[0],levels.at(-1)!)
 if(ratio!==undefined)rescale(ratio,event)
}
watch([feature,active,stage],()=>{artifact.value='main';pageNumber.value=0;notice.value=''})
watch([feature,active,stage,compare,artifact],reset)
function actual(){
 const frame=canvas.value,paper=frame?.querySelector<HTMLElement>('.half:last-child .paper')
 if(!frame||!paper?.dataset.width||!paper.dataset.height)return
 const w=Number(paper.dataset.width)/devicePixelRatio,h=Number(paper.dataset.height)/devicePixelRatio
 function fit(){
   if(!frame?.isConnected||!paper?.parentElement)return
   // 内边距、对比间隔和说明文字不随缩放变化，只缩放各自的图像区。
   const box=frame.getBoundingClientRect(),area=paper.parentElement.getBoundingClientRect()
   rescale(Math.max(.01,zoom.value*Math.max(
     1+(w-area.width)*frame.childElementCount/box.width,1+(h-area.height)/box.height,
   )))
 }
 fit()
 nextTick(fit) // 滚动条出现或消失后重新量一次可用空间。
}
let x=0,y=0
function begin(e:PointerEvent){
 if(!viewport.value||zoom.value<=1||e.button>1)return
 // The scene handles dragging subjects and layers. Middle drag or the hand tool
 // can still pan from anywhere, including directly over a layer.
 if(e.button===0&&!pan.value&&e.target instanceof Element&&e.target.closest('.movable,.overlay-item'))return
 e.preventDefault()
 viewport.value.setPointerCapture(e.pointerId)
 x=e.clientX+viewport.value.scrollLeft;y=e.clientY+viewport.value.scrollTop
}
function move(e:PointerEvent){
 if(viewport.value?.hasPointerCapture(e.pointerId))viewport.value.scrollTo(x-e.clientX,y-e.clientY)
}
</script>
<template>
 <div class="viewport" @contextmenu="!editingSingle&&menu?.open($event,current)" ref="viewport" v-if="showImage(current)"
      :class="{panning:zoom>1}" @wheel="wheel" @pointerdown="begin" @pointermove="move">
  <div class="zoom" ref="canvas" :style="{width:zoom*100+'%',height:zoom*100+'%'}">
   <div class="half" v-if="comparing||stage==='source'">
    <Scene :item="current" original/>
    <small v-if="comparing">{{ $t("原图 · {0}", [dim(current.w,current.h)]) }}</small>
   </div>
   <div class="half" v-if="stage!=='source'">
    <Scene ref="effect" :item="current" :base="showBase" :interactive="!pan&&!results&&!singleBusy" @notice="notice=$event"/>
    <small v-if="comparing">{{results?$t("处理结果"):editingSingle?$t("效果预览"):$t("单张试调")}} · {{sizeLabel}}</small>
   </div>
  </div>
 </div>
 <div class="no-preview" v-else @contextmenu="!editingSingle&&menu?.open($event,current)">
  <ImageOff/><b>{{ $t("{0} · 暂无成片", [$t(label(current))]) }}</b><p>{{diagnostic(errors[current.id])}}</p>
  <button @click="stage='source'">{{ $t("查看原图") }}</button>
 </div>
 <div class="preview-note row" v-if="imageSrPending&&stage==='draft'&&feature==='upscale'&&drafts.upscale.engine==='imagesr'">
  <span role="status">{{ $t("正在计算 ImageSR 预览…{0}", [system?.imagesr.device==='cpu'?$t(" CPU 处理可能需要几分钟或更久。"):'']) }}</span>
  <button type="button" class="link" @click="editingSingle?leaveEdit():mode=previousMode">{{ $t("取消预览并返回") }}</button>
 </div>
 <div class="preview-note" v-else-if="current.problem||current.previewWarning||stage!=='source'&&showImage(current)&&(notice||!showBase&&feature==='metadata_edit')">
  {{current.problem||current.previewWarning?diagnostic(current.problem||current.previewWarning):notice||metadataSummary}}
 </div>
 <div class="view-bottom row">
  <button v-if="!editingSingle" class="quiet icon" @click="mode=previousMode" :title="$t('返回总览 (Esc)')" :aria-label="$t('返回总览')"><ArrowLeft/></button>
  <button class="quiet icon" @click="go(-1)" :aria-label="$t('上一张')" :disabled="singleBusy||visible.length<2"><ChevronLeft/></button>
  <span style="white-space:nowrap">{{index+1}} / {{visible.length}}</span>
  <button class="quiet icon" @click="go(1)" :aria-label="$t('下一张')" :disabled="singleBusy||visible.length<2"><ChevronRight/></button>
  <input v-if="!editingSingle" type="checkbox" :aria-label="$t('勾选 ')+full(current)" :checked="isSelected(current.id)" @change="toggle(current.id)" :disabled="running||!canSelect(current.id)">
  <div class="single-caption chosen" @contextmenu="!editingSingle&&menu?.open($event,current)" :title="pathOf(current)">
   <div class="current-name">{{nameOf(current)}}</div><span class="directory">{{displayPath(dirOf(current))}}</span>
  </div>
  <button v-if="!editingSingle" class="quiet icon" :aria-label="$t('素材操作')" aria-haspopup="menu" :title="$t('更多操作 · 也可右键单击图片')" @click="menu?.open($event,current)"><Ellipsis/></button>
  <span class="flex"></span>
  <span class="dims" v-if="showImage(current)&&!current.previewWarning">{{stage==='source'?dim(current.w,current.h)+' px':sizeLabel}}</span>
  <button class="icon quiet" :disabled="zoom<=1" :aria-pressed="pan" :aria-label="$t('拖动画面')"
          :title="$t('手形工具 · 放大后拖动任意位置，也可按住鼠标中键平移')" @click="pan=!pan"><Hand/></button>
  <button class="quiet" :title="$t('一个图像像素对应一个屏幕像素')" @click="actual">1:1</button>
  <select :aria-label="$t('预览缩放')" :title="$t('Ctrl / ⌘ + 滚轮，以指针位置缩放')" :disabled="!showImage(current)" v-model="selectedZoom">
   <option v-if="!levels.includes(zoom)" :value="zoom">{{Math.round(zoom*100)}}%</option>
   <option v-for="ratio in levels" :key="ratio" :value="ratio">{{ratio===1?$t("适应"):ratio*100+'%'}}</option>
  </select>
  <button class="quiet icon" :title="$t('适应画面')" :aria-label="$t('适应画面')" @click="reset"><Scan/></button>
 </div>
 <MaterialMenu ref="menu"/>
</template>
