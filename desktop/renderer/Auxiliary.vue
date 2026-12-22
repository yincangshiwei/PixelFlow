<script setup lang="ts">
import {computed,ref,shallowRef,onBeforeUnmount,nextTick} from 'vue'
import {ChevronLeft,ChevronRight,Copy,Download,Expand,Pin,PinOff,X,Minus,TriangleAlert,CircleCheck,CircleX,Info} from '@lucide/vue'
import type {AuxData,DialogData,ViewerAction} from '../windows.mts'
import {fitImage,zoomAt,clampPosition} from './preview/viewTransform.mts'

const bridge=window.pixelPanel
const confirmation=shallowRef<DialogData>()
const statusIcons={success:CircleCheck,error:CircleX,info:Info}
const image=shallowRef<Extract<AuxData,{kind:'viewer'}>>()
const cancel=ref<HTMLButtonElement>(),accept=ref<HTMLButtonElement>()
const notice=ref(''),controls=ref(true),loaded=ref(false),failed=ref(false)
const position=ref({scale:1,x:0,y:0})
const size=computed(()=>[image.value?.width||1,image.value?.height||1] as const)
const style=computed(()=>({
  width:size.value[0]+'px',height:size.value[1]+'px',
  transform:'translate('+position.value.x+'px,'+position.value.y+'px) scale('+position.value.scale+')',
}))
let fade=0,clear=0
function show(){
  controls.value=true
  clearTimeout(fade)
  fade=window.setTimeout(()=>controls.value=false,1750)
}
function note(text:string){
  notice.value=text
  clearTimeout(clear)
  clear=window.setTimeout(()=>notice.value='',2300)
}
const fit=()=>fitImage(...size.value,innerWidth,innerHeight)
let fitted=true,viewWidth=innerWidth,viewHeight=innerHeight
function reset(){
  fitted=true
  viewWidth=innerWidth;viewHeight=innerHeight
  position.value=fit()
}
function resize(){
  if(innerWidth===viewWidth&&innerHeight===viewHeight)return
  if(fitted&&!drag)return reset()
  const {x,y,scale}=position.value
  position.value=clampPosition({scale,x:x+(innerWidth-viewWidth)/2,y:y+(innerHeight-viewHeight)/2},
    ...size.value,innerWidth,innerHeight)
  viewWidth=innerWidth;viewHeight=innerHeight
}
const unsubscribe=bridge.watch(data=>{
  if(data.kind==='confirm'||data.kind==='message'){
    confirmation.value=data
    void nextTick(()=>{
      const initial=data.kind==='confirm'?cancel.value:accept.value
      if(!initial)return
      bridge.act('ready')
      initial.focus()
    })
  }else if(data.kind==='notice')note(data.text)
  else{
    const changed=image.value?.url!==data.url||image.value?.revision!==data.revision
    image.value=data
    if(changed){
      loaded.value=failed.value=false
      note('')
      reset()
    }
    show()
  }
})
function act(action:ViewerAction|'accept'){
  bridge.act(action,image.value?.revision)
}
function key(event:KeyboardEvent){
  if(event.key==='Escape')return act('close')
  if(!image.value)return
  show()
  if(event.ctrlKey||event.metaKey){
    if(event.key.toLowerCase()==='c')act('copy')
    else if(event.key.toLowerCase()==='s')act('save')
    else return
    event.preventDefault()
  }else if(event.key==='ArrowLeft')act('previous')
  else if(event.key==='ArrowRight')act('next')
  else if(event.key==='0')reset()
  else if(event.key.toLowerCase()==='p')act('pin')
}
function wheel(e:WheelEvent){
  if(!loaded.value||drag||!e.deltaY)return
  fitted=false
  const next=zoomAt(position.value,fit().scale,e.clientX,e.clientY,
    Math.exp(-Math.max(-220,Math.min(220,e.deltaY*(e.deltaMode?18:1)))*.0017))
  position.value=clampPosition(next,...size.value,innerWidth,innerHeight)
  show()
}
let drag:{id:number,x:number,y:number,moving:boolean,offsetX:number,offsetY:number}|undefined
function start(e:PointerEvent){
  if(e.button!==0||!e.isPrimary)return
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  const moving=e.shiftKey||position.value.scale<=fit().scale+.000001
  if(moving)bridge.move(0,0,true)
  drag={id:e.pointerId,x:moving?e.screenX:e.clientX,y:moving?e.screenY:e.clientY,moving,
    offsetX:position.value.x,offsetY:position.value.y}
}
function move(e:PointerEvent){
  show()
  if(!drag||drag.id!==e.pointerId||!(e.buttons&1))return
  if(drag.moving)return bridge.move(Math.round(e.screenX-drag.x),Math.round(e.screenY-drag.y))
  const x=drag.offsetX+e.clientX-drag.x,y=drag.offsetY+e.clientY-drag.y
  position.value=clampPosition({...position.value,x,y},...size.value,innerWidth,innerHeight)
}
window.addEventListener('keydown',key)
window.addEventListener('resize',resize)
onBeforeUnmount(()=>{
  unsubscribe()
  window.removeEventListener('keydown',key)
  window.removeEventListener('resize',resize)
  clearTimeout(fade);clearTimeout(clear)
})
</script>
<template>
<section v-if="confirmation" class="confirmation" role="alertdialog" aria-modal="true" aria-labelledby="question" aria-describedby="detail">
  <header>
    <TriangleAlert v-if="confirmation.kind==='confirm'"/>
    <component v-else :is="statusIcons[confirmation.tone]" :class="confirmation.tone"/>
    <strong id="question">{{confirmation.message}}</strong>
  </header>
  <p id="detail" tabindex="0">{{confirmation.detail}}</p>
  <footer class="end"><button v-if="confirmation.kind==='confirm'" ref="cancel" @click="act('close')">{{confirmation.cancel}}</button>
    <button ref="accept" class="primary" @click="act('accept')">{{confirmation.button}}</button></footer>
</section>
<main v-else-if="image" :class="{visible:controls}" @pointermove="show" @wheel.prevent="wheel">
  <div class="picture" @pointerdown="start" @pointermove="move" @pointerup="drag=undefined" @pointercancel="drag=undefined" @lostpointercapture="drag=undefined"
    @dblclick="act('edit')">
    <img v-if="image.url" :key="image.revision" :src="image.url" :alt="image.name" :style="style" draggable="false"
      @load="loaded=true" @error="failed=true">
    <div v-if="!loaded" class="error-text" role="status">{{image.error||(failed?image.labels.failed:image.labels.loading)}}</div>
  </div>
  <div class="bar top">
    <span :title="image.name">{{image.name}}</span>
    <button :title="image.pinned?image.labels.unpin:image.labels.pin" :aria-pressed="image.pinned" @click="act('pin')"><PinOff v-if="image.pinned"/><Pin v-else/></button>
    <button :title="image.labels.hide" @click="act('hide')"><Minus/></button>
    <button :title="image.labels.close" @click="act('close')"><X/></button>
  </div>
  <div class="bar bottom">
    <template v-if="!image.pinned&&image.count>1">
      <button :title="image.labels.previous" :disabled="!image.index" @click="act('previous')"><ChevronLeft/></button>
      <small>{{image.index+1}} / {{image.count}}</small>
      <button :title="image.labels.next" :disabled="image.index>=image.count-1" @click="act('next')"><ChevronRight/></button>
    </template>
    <button :title="image.labels.fit" @click="reset"><Expand/>{{Math.round(position.scale*100)}}%</button>
    <button :title="image.labels.copy" :disabled="!loaded" @click="act('copy')"><Copy/></button>
    <button :title="image.labels.save" :disabled="!loaded" @click="act('save')"><Download/></button>
  </div>
  <output v-if="notice">{{notice}}</output>
  <div v-if="loaded&&!notice&&!image.pinned" class="hint">{{image.labels.hint}}</div>
</main>
</template>
<style scoped>
.confirmation{height:100vh;border:1px solid var(--border);display:flex;flex-direction:column;padding:22px 24px;gap:18px;font-size:13px}
header{display:flex;align-items:center;gap:12px;font-size:15px;app-region:drag;overflow-wrap:anywhere}
header svg.lucide[width]{width:22px;height:22px;color:var(--warn)}
header svg.lucide[width]:is(.success,.info){color:var(--accent)}
header svg.lucide[width].error{color:var(--danger)}
#detail{overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;user-select:text;background:var(--soft);border:1px solid var(--border);padding:12px 14px;border-radius:8px}
footer{margin-top:auto}footer button{min-width:84px;padding-inline:15px;height:32px}
main,.picture{position:fixed;inset:0;overflow:hidden;background:#13171b;color:#fff}
.picture{cursor:grab;display:grid;place-items:center;touch-action:none;user-select:none}.picture:active{cursor:grabbing}
.picture img{position:absolute;left:0;top:0;transform-origin:0 0;pointer-events:none;background:repeating-conic-gradient(#e2e5e7 0 25%,#fff 0 50%) 0 0/24px 24px}
.error-text{max-width:88%;overflow-wrap:anywhere;max-height:60vh;overflow:auto}
.bar,.hint,output{position:absolute;background:#141a21db;color:white;backdrop-filter:blur(9px);border:1px solid #ffffff21;
  border-radius:10px;display:flex;align-items:center;padding:3px;gap:1px;box-shadow:0 1px 6px #0003}
.bar,.hint{opacity:0;transition:opacity .18s;pointer-events:none}
.visible .bar,.bar:has(:focus-visible),.bar:hover{opacity:1;pointer-events:auto}
.top{top:9px;left:9px;right:9px;app-region:drag}.top span{margin:0 9px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bottom,.hint,output{bottom:10px;left:50%;transform:translateX(-50%);max-width:calc(100% - 14px)}
.bar button{app-region:no-drag;background:transparent;border:0;color:#fff;padding:0 7px}
.bar button:not(:disabled):hover{background:#ffffff2e;color:#fff}.bar button:disabled{opacity:.38}
.bar button[aria-pressed=true]{background:#097d6d}.bar small{color:#eff3f5;white-space:nowrap}
.hint,output{bottom:55px;max-width:90%;padding:4px 10px;text-align:center;overflow-wrap:anywhere}
.visible .hint{opacity:1}.hint{white-space:nowrap}
@media(max-width:470px){.hint{display:none}.bar button{padding:0 5px}}
</style>
