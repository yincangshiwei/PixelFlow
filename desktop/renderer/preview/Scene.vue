<script setup lang="ts">
import {computed,ref,onMounted,onBeforeUnmount,watch} from 'vue'
import {positions,type Item} from '../domain/catalog'
import {feature,layerIndex,drafts} from '../workspace/editor'
import {pickLayer} from '../workspace/layerSelection'
import {rounded} from '../domain/layers'
import {buildOverlays} from './overlays'
import {running} from '../jobs/run'
import {results} from '../workspace/gallery'
import {layout,layers,page,frame} from './composition'
import {message} from '../shared/browser'
import {usePreview} from './request'
import {encodingSummary} from '../domain/encoding'
import {smartMattingNote} from '../domain/matting'
import {diagnostic,t,language,languages} from '../i18n'
const props=defineProps<{item:Item,original?:boolean,interactive?:boolean}>()
const emit=defineEmits<{notice:[string]}>()
const paper=ref<HTMLElement>()
const {url,error,info,tile,inspect,reload}=usePreview(props,paper)
const ratio=computed(()=>info.value?info.value.width/info.value.height:scene.value.w/scene.value.h||1)
let view:Element|null
let timer=0
function update(){
 clearTimeout(timer)
 timer=window.setTimeout(()=>{if(paper.value)void inspect(paper.value)},120)
}
const resize=new ResizeObserver(update)
onMounted(()=>{
 view=paper.value?.closest('.viewport')??null
 if(!view)return
 view.addEventListener('scroll',update)
 if(paper.value)resize.observe(paper.value)
})
watch(info,update)
watch([info,language,languages],([value])=>{
 if(props.original)return
 const details=value?.details
 const notes=Array.isArray(details?.warnings)?details.warnings:[details?.warning]
 const notice=notes.filter(note=>typeof note==='string'&&note).map(diagnostic).join(' · ')
 const device=feature.value==='upscale'&&drafts.upscale.engine==='imagesr'&&details?.device
 const encoded=feature.value==='basic_process'&&encodingSummary(details,t)
 const matting=feature.value==='transparent_image'&&diagnostic(smartMattingNote(details))
 emit('notice',[encoded?t('试压 · {0}',[encoded]):'',matting,notice||(device?t('ImageSR 预览 · {0}',[device]):'')].filter(Boolean).join(' · '))
})
onBeforeUnmount(()=>{view?.removeEventListener('scroll',update);resize.disconnect();clearTimeout(timer)})
const scene=computed(()=>frame(props.item,props.original))
const isDoc=computed(()=>!props.original&&feature.value==='img2doc')
const canMove=computed(()=>props.interactive&&!props.original&&!running.value&&!results.value)
const canPlace=computed(()=>canMove.value&&feature.value==='transparent_image'&&layout.value.enable_layout)
const word=computed(()=>isDoc.value&&page.value.format==='DOCX')
const overlays=computed(()=>buildOverlays(layers.value,info.value))
let start={cx:0,cy:0,x:0,y:0}
const moving=ref<number>()
function begin(e:PointerEvent,i=-1){
 if(!canMove.value||e.button!==0||(i<0&&!canPlace.value))return
 moving.value=i
 if(i>=0){
  pickLayer(i)
  if(word.value){moving.value=undefined;return}
  const l=layers.value[i],anchor=l.layoutMode==='anchor'
  start={cx:e.clientX,cy:e.clientY,x:anchor?l.offsetX:l.x,y:anchor?l.offsetY:l.y}
 }
 paper.value?.setPointerCapture(e.pointerId)
}
function move(e:PointerEvent){
 const i=moving.value
 if(i===undefined||!paper.value||!canMove.value)return
 const rect=paper.value.getBoundingClientRect()
 const pct=(v:number)=>Math.min(100,Math.max(0,Math.round(v*100)))
 const x=pct((e.clientX-rect.left)/rect.width),y=pct((e.clientY-rect.top)/rect.height)
 if(i<0)layout.value.subject_position=positions[Math.min(2,Math.floor(y*0.03))*3+Math.min(2,Math.floor(x*0.03))]
 else if(layers.value[i]){
   const l=layers.value[i],relative=l.layoutMode==='percent'
   const dx=(e.clientX-start.cx)/rect.width*(relative?100:scene.value.w)
   const dy=(e.clientY-start.cy)/rect.height*(relative?100:scene.value.h)
   const nx=rounded(start.x+dx,isDoc.value),ny=rounded(start.y+dy,isDoc.value)
   if(l.layoutMode==='anchor'){l.offsetX=nx;l.offsetY=ny}
   else{l.x=Math.max(0,relative?Math.min(100,nx):nx);l.y=Math.max(0,relative?Math.min(100,ny):ny)}
 }
}
</script>
<template>
<div class="scene">
 <div ref="paper" class="paper checked-bg" :style="{'--ratio':ratio}" :data-width="info?.width" :data-height="info?.height"
   @pointermove="move" @lostpointercapture="moving=undefined">
  <div class="picture" :class="{movable:canPlace}" :title="(canPlace?$t('拖动主体调整九宫格位置'):'')" @pointerdown="begin($event)">
   <img v-if="url&&!error" class="asset" :src="url" :style="{clipPath:tile?.loaded?tile.clip:undefined}"
    :alt="item.name" draggable="false" @error="error='预览已过期'">
   <img v-if="tile&&!error" :key="tile.url" class="native-tile" :src="tile.url" :style="tile.style" alt="" draggable="false"
    @load="tile.loaded=true" @error="error='局部预览已过期'">
   <span v-if="error" class="preview-error" :title="message(error)" @pointerdown.stop @click.stop="reload">{{ $t("{0} · 刷新", [message(error)]) }}</span>
   <span v-else-if="!url" class="preview-loading">{{ $t("处理中…") }}</span>
  </div>
  <template v-if="canMove&&url">
    <div v-for="{i,style} in overlays" :key="i" class="overlay-item"
     :class="{movable:!word,editing:layerIndex===i}"
     :style="style" @pointerdown="begin($event,i)" @contextmenu="pickLayer(i,$event)"/>
  </template>
  <div v-if="moving===-1" class="snap-grid"><span v-for="p in positions" :key="p" :class="{here:layout.subject_position===p}"/></div>
 </div>
</div>
</template>

<style scoped>
.picture{inset:0}
.native-tile{position:absolute;pointer-events:none;image-rendering:pixelated}
.preview-error,.preview-loading{overflow:hidden;max-height:100%;max-width:100%;overflow-wrap:anywhere;font-size:12px;line-height:1.6;padding:6px 10px;background:var(--bg);color:var(--muted)}
.preview-error{cursor:pointer;color:var(--danger)}
</style>
