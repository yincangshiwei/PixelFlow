<script setup lang="ts">
import {computed,ref,onMounted,onBeforeUnmount,watch,watchEffect,watchPostEffect} from 'vue'
import {positions,type Item} from '../domain/catalog'
import {feature,layerIndex,drafts} from '../workspace/editor'
import {pickLayer} from '../workspace/layerSelection'
import {useCanvasMotion} from './canvasMotion'
import {running} from '../jobs/run'
import {results} from '../workspace/gallery'
import {frame} from './composition'
import {message} from '../shared/browser'
import {usePreview} from './request'
import {encodingSummary} from '../domain/encoding'
import {smartMattingNote} from '../domain/matting'
import {diagnostic,t,language,languages} from '../i18n'
const props=defineProps<{item:Item,original?:boolean,base?:boolean,interactive?:boolean,thumbnail?:boolean}>()
const emit=defineEmits<{notice:[string],readError:[string]}>()
const paper=ref<HTMLElement>()
const {url,error,info,tile,inspect,reload,modelHint,updating,thumbnailImage}=usePreview(props,paper)
const holder=ref<HTMLElement>()
// 列表的缩略图很小，同时在文件名下方给出完整的读取错误。
watchEffect(cleanup=>{
 if(!props.thumbnail||!error.value)return
 emit('readError',message(error.value))
 cleanup(()=>emit('readError',''))
})
watchPostEffect(cleanup=>{
 const box=holder.value,image=thumbnailImage.value
 if(!box||!image)return
 box.replaceChildren(image)
 // 虚拟行卸载时断开父节点，缓存只引用缩略图本身。
 cleanup(()=>{if(image.parentNode===box)image.remove()})
})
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
const scene=computed(()=>frame(props.item,props.original||props.base))
const canMove=computed(()=>!!props.interactive&&!props.original&&!props.base&&!running.value&&!results.value&&!error.value&&!!url.value)
const {word,canPlace,focusable,overlays,loaded,split,subject,position,drag,begin,move,finish,cancel,key}=useCanvasMotion(paper,info,canMove)
defineExpose({key})
</script>
<template>
<div class="scene">
 <div ref="paper" class="paper checked-bg" :style="{'--ratio':ratio}" :data-width="info?.width" :data-height="info?.height"
   :tabindex="focusable?0:undefined" @pointermove="move" @pointerup="finish" @pointercancel="cancel" @lostpointercapture="cancel">
  <div class="picture" :aria-busy="updating" :class="{movable:canPlace}" :title="canPlace?$t('拖动主体或用方向键调整九宫格位置'):''" @pointerdown="begin($event)">
   <div v-if="subject" class="scene-bg" :style="subject.fill"/>
   <span v-if="thumbnailImage" ref="holder" style="display:contents"/>
   <img v-else-if="url&&!error" class="asset" :src="url" :class="{concealed:split&&canMove}"
    :style="{clipPath:tile?.loaded&&!subject?tile.clip:undefined,translate:subject?.translate}"
    :alt="item.name" draggable="false" @error="error='预览已过期'">
   <img v-if="tile&&!error" :key="tile.url" class="native-tile" :class="{concealed:subject||split&&canMove}" :src="tile.url" :style="tile.style" alt="" draggable="false"
    @load="tile.loaded=true" @error="error='局部预览已过期'">
   <img v-if="info?.motion&&!error" class="motion-background" :class="{concealed:!split||!canMove,white:info.format==='jpg'}"
    :src="'pf-preview://image/'+info.motion.background" alt="" draggable="false" @load="loaded.add(info!.motion!.background)">
   <span v-if="error" class="preview-error" :title="message(error)" @pointerdown.stop @click.stop="reload">{{ $t("{0} · 刷新", [message(error)]) }}</span>
   <span v-else-if="!url" class="preview-loading">{{ original||base?$t("加载图片中…"):results?$t("正在读取成片…"):modelHint||$t("正在生成预览…") }}</span>
   <span v-else-if="updating" class="preview-loading updating" role="status">{{ $t('预览更新中…') }}</span>
  </div>
  <template v-if="canMove">
    <div v-for="{i,style,image,valid} in overlays" :key="i" class="overlay-item"
     :class="{movable:!word&&valid,editing:layerIndex===i&&valid}"
     :style="style" @pointerdown="begin($event,i)" @contextmenu="valid&&pickLayer(i,$event)">
     <img v-if="image" :class="{concealed:!split}" :src="'pf-preview://image/'+image" alt="" draggable="false" @load="loaded.add(image)">
    </div>
  </template>
  <div v-if="drag&&canPlace" class="snap-grid"><span v-for="p in positions" :key="p" :class="{here:position===p}"/></div>
 </div>
</div>
</template>

<style scoped>
.picture{inset:0}
.motion-background,.overlay-item img{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.motion-background.white{background:white}
.concealed{visibility:hidden}
.native-tile{position:absolute;pointer-events:none;image-rendering:pixelated}
.preview-error,.preview-loading{overflow:hidden;max-height:100%;max-width:100%;overflow-wrap:anywhere;font-size:12px;line-height:1.6;padding:6px 10px;background:var(--bg);color:var(--muted)}
.preview-error{cursor:pointer;color:var(--danger)}
.updating{position:absolute;right:8px;bottom:8px;border:1px solid var(--border);border-radius:7px;pointer-events:none;animation:show-update .1s .15s both}
@keyframes show-update{from{opacity:0}to{opacity:1}}
</style>
