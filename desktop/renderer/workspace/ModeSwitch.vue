<script setup lang="ts">
import {ref} from 'vue'
import {singleMode} from './mode'
import {switchMode} from './single'

const props=defineProps<{disabled:boolean}>()
const progress=ref<number>()
let drag:{id:number,start:number,center:number,step:number}|undefined

function start(e:PointerEvent){
 if(props.disabled||e.button!==0||!e.isPrimary||drag)return
 const track=e.currentTarget as HTMLFieldSetElement
 const {left,width}=track.getBoundingClientRect()
 const target=e.target as HTMLElement
 const step=track.querySelector('button')!.getBoundingClientRect().width
 drag={id:e.pointerId,start:e.clientX,center:left+width/2,step}
 // 轻点时按钮保留原生 click，开始滑动后由轨道接收松手事件。
 target.setPointerCapture(e.pointerId)
}
function move(e:PointerEvent){
 if(drag?.id!==e.pointerId)return
 if(progress.value===undefined){
  if(Math.abs(e.clientX-drag.start)<4)return
  const track=e.currentTarget as HTMLFieldSetElement
  track.setPointerCapture(e.pointerId)
 }
 progress.value=Math.max(0,Math.min(1,.5+(e.clientX-drag.center)/drag.step))
}
function finish(e:PointerEvent){
 if(drag?.id!==e.pointerId)return
 const track=e.currentTarget as HTMLFieldSetElement
 if(e.type==='lostpointercapture'&&track.hasPointerCapture(e.pointerId))return
 if(e.type==='pointerup'&&progress.value!==undefined&&!props.disabled){
  switchMode(e.clientX>=drag.center)
  track.querySelector<HTMLButtonElement>(singleMode.value?'#singleMode':'#batchMode')?.focus({preventScroll:true})
 }
 progress.value=undefined
 drag=undefined
}
</script>
<template>
 <fieldset class="mode-switch" :aria-label="$t('工作模式')" :disabled="disabled"
   @pointerdown="start" @pointermove="move" @pointerup="finish" @pointercancel="finish" @lostpointercapture="finish">
  <span class="mode-thumb" aria-hidden="true" :class="{sliding:progress!==undefined}"
    :style="{transform:'translateX('+100*(progress??(singleMode?1:0))+'%)'}"/>
  <button id="batchMode" :aria-label="$t('批量模式')" :title="$t('批量模式')" :aria-pressed="!singleMode" @click="switchMode(false)">{{$t('批量')}}</button>
  <button id="singleMode" :aria-label="$t('单图模式')" :title="$t('单图模式')" :aria-pressed="singleMode" @click="switchMode(true)">{{$t('单图')}}</button>
 </fieldset>
</template>
<style scoped>
.mode-switch{position:relative;display:grid;grid-template-columns:repeat(2,1fr);flex:none;background:var(--wash);border-radius:99px;padding:2px;touch-action:none}
.mode-thumb{position:absolute;inset:2px auto 2px 2px;width:calc(50% - 2px);border-radius:inherit;background:var(--bg);box-shadow:0 1px 3px #152c3d30;pointer-events:none}
@media(prefers-reduced-motion:no-preference){.mode-thumb:not(.sliding){transition:transform .16s ease-out}}
.mode-switch button{position:relative;min-width:42px;height:26px;padding:0 8px;border:0;border-radius:inherit;font-size:12.5px;color:var(--secondary);background:transparent}
.mode-switch button:not(:disabled):hover{background:transparent;color:var(--ink)}
.mode-switch button[aria-pressed=true]:not(:disabled){background:transparent;color:var(--accent);font-weight:650}
.mode-switch button:focus-visible{outline-offset:-1px}
.mode-switch:has(.sliding) button{cursor:grabbing}
</style>
