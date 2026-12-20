<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {BoxSelect,RotateCcw} from '@lucide/vue'
import {clone,defaults,dim,full,type Item} from '../domain/catalog'
import {dragCrop,fitCrop,type Geometry,type CropBox,type CropHandle} from '../domain/geometry'
import {current} from '../workspace/materials'
import {singleBusy,editingSingle,editIds} from '../workspace/mode'
import {running} from '../jobs/run'
import {trackPreview} from '../preview/pending'
import {message,popup} from '../shared/browser'
import {diagnostic,t} from '../i18n'
import Modal from '../shared/Modal.vue'
import Field from '../shared/ValueField.vue'

const props=defineProps<{item:Item,geometry:Geometry,override?:CropBox}>()
const emit=defineEmits<{apply:[CropBox]}>()
const entry_id=props.item.id,source_version=props.item.version!
const edit_id=editingSingle.value?editIds.get(entry_id):undefined
const valid=computed(()=>!running.value&&!singleBusy.value&&current.value?.id===entry_id&&
  current.value.version===source_version&&(!editingSingle.value||editIds.get(entry_id)===edit_id))
watch(valid,ok=>{if(!ok)popup.value=''})

const picture=ref(''),failure=ref(''),note=ref('')
const size=ref({w:1,h:1})
const initial=ref<CropBox>({x:0,y:0,w:1,h:1}),box=ref({...initial.value})
const slots=[crypto.randomUUID(),crypto.randomUUID()]
let revision=0
const pending=new Set<string>()
async function preview(crop:boolean,seq:number){
  const slot=slots[Number(crop)]
  const options=defaults().basic_process
  options.geometry={...clone(props.geometry),enable_crop:crop,enable_resize:false}
  pending.add(slot)
  try{
    return await trackPreview(window.pixelHost.engine['preview.request']({
      entry_id,source_version,...(edit_id?{edit_id}:{}),slot,revision:seq,
      feature_id:'basic_process',schema_version:1,purpose:'draft',options,
      viewport:{max_size:crop?160:2048,encoding_preview:false},
    }))
  }finally{pending.delete(slot)}
}
async function load(){
  const seq=++revision
  failure.value=picture.value=note.value=''
  try{
    // 画布只转向。由同一个引擎计算批量规则的裁框，避免预览缩略图和输出舍入不同。
    const source=await preview(false,seq)
    if(seq!==revision||!valid.value)return
    const bounds={w:source.width,h:source.height}
    const all={x:0,y:0,...bounds}
    let selected=all
    if(props.override)selected=fitCrop(props.override,bounds)
    else{
      try{
        const rule=await preview(true,seq)
        if(seq!==revision||!valid.value)return
        const rect=rule.details.geometry_box as number[]
        if(!Array.isArray(rect)||rect.length!==4||!rect.every(Number.isInteger))throw Error(t('无法读取裁框'))
        const [x,y,w,h]=rect
        selected=fitCrop({x,y,w,h},bounds)
        if(rule.details.warning)note.value=diagnostic(rule.details.warning)
      }catch(error){
        // 例如绝对坐标在小图之外，仍允许在原画面上重新选择。
        if(seq!==revision||!valid.value)return
        note.value=message(error)
      }
    }
    size.value=bounds
    initial.value=selected
    box.value={...selected}
    picture.value='pf-preview://image/'+source.resource_id
  }catch(error){if(seq===revision)failure.value=message(error)}
}
onMounted(load)
onBeforeUnmount(()=>{
  for(const slot of pending)void window.pixelHost.engine['preview.cancel']({slot,revision}).catch(()=>{})
  revision++
  if(popup.value==='crop-box')popup.value=''
})

const paper=ref<HTMLElement>()
const drawing=ref(false)
const fields=ref(0)
const handles=['nw','n','ne','e','se','s','sw','w'] as const
const frame=computed(()=>{
  const {x,y,w,h}=box.value
  const {w:width,h:height}=size.value
  return {left:x*100/width+'%',top:y*100/height+'%',width:w*100/width+'%',height:h*100/height+'%'}
})
const tooLarge=computed(()=>Object.values(box.value).some(n=>n>99999))
function reset(next:CropBox){
  box.value={...next}
  fields.value++
  drawing.value=false
}
function adjust(key:keyof CropBox,n:number){
  box.value=fitCrop({...box.value,[key]:n},size.value)
}
function drag(e:PointerEvent){
  const surface=paper.value
  if(!surface||!e.isPrimary||e.button!==0||!valid.value)return
  const area=surface.getBoundingClientRect()
  if(!area.width||!area.height)return
  const target=(e.target as HTMLElement).closest<HTMLElement>('[data-handle]')
  const handle=drawing.value?'draw':(target?.dataset.handle??'draw') as CropHandle
  const point=(ev:PointerEvent)=>({x:(ev.clientX-area.left)*size.value.w/area.width,
    y:(ev.clientY-area.top)*size.value.h/area.height})
  const start=point(e),before={...box.value}
  surface.focus({preventScroll:true})
  surface.setPointerCapture(e.pointerId)
  surface.onpointermove=ev=>{
    if(ev.pointerId===e.pointerId)box.value=dragCrop(before,size.value,handle,start,point(ev))
  }
  surface.onpointercancel=()=>{box.value=before}
  surface.onlostpointercapture=()=>{
    drawing.value=false
    fields.value++
    surface.onpointermove=surface.onpointercancel=surface.onlostpointercapture=null
  }
}
function move(e:KeyboardEvent){
  const step=e.shiftKey?10:1
  const x=e.key==='ArrowLeft'?-step:e.key==='ArrowRight'?step:0
  const y=e.key==='ArrowUp'?-step:e.key==='ArrowDown'?step:0
  if(!x&&!y)return
  e.preventDefault()
  box.value=dragCrop(box.value,size.value,'move',{x:0,y:0},{x,y})
}
function apply(){
  if(valid.value&&picture.value&&!failure.value&&!tooLarge.value)emit('apply',{...box.value})
}
</script>

<template>
<Modal :title="$t('调整当前裁框')">
  <div v-if="failure" class="row">
    <p class="error" role="alert">{{failure}}</p>
    <button type="button" @click="load">{{ $t('重试') }}</button>
  </div>
  <p v-else-if="!picture" role="status">{{ $t('正在读取图片…') }}</p>
  <form v-else class="stack crop-editor" @submit.prevent="apply">
    <div class="row">
      <b class="crop-name" :title="full(item)">{{item.name}}</b>
      <small>{{dim(size.w,size.h)}} px</small>
      <span class="flex"/>
      <button type="button" :aria-pressed="drawing" @click="drawing=!drawing"><BoxSelect/>{{ $t('重新画框') }}</button>
      <button type="button" @click="reset({x:0,y:0,...size})">{{ $t('保留整图') }}</button>
      <button type="button" @click="reset(initial)"><RotateCcw/>{{ $t('重置') }}</button>
    </div>
    <div class="crop-stage">
      <div class="crop-paper checked-bg" ref="paper" :class="{drawing}" :style="{'--ratio':size.w/size.h}"
        @pointerdown.prevent="drag" tabindex="0" :aria-label="$t('方向键移动裁框，按住 Shift 每次移动 10 像素')" @keydown.stop="move">
        <img :src="picture" :alt="item.name" draggable="false" @error="failure=$t('无法载入预览')">
        <div class="crop-shade"><div :style="frame"/></div>
        <div class="crop-box" :style="frame" data-handle="move">
          <i v-for="pos in handles" :key="pos" :data-handle="pos"
            :style="{left:pos.includes('w')?'0':pos.includes('e')?'100%':'50%',
              top:pos.includes('n')?'0':pos.includes('s')?'100%':'50%',cursor:pos+'-resize'}"/>
        </div>
      </div>
    </div>
    <small class="warning" role="status" v-if="note">{{note}}</small>
    <div class="row crop-numbers" :key="fields">
      <Field compact label="X" unit="px" :max="Math.min(99999,size.w-1)" :model-value="box.x" @update:model-value="adjust('x',$event)"/>
      <Field compact label="Y" unit="px" :max="Math.min(99999,size.h-1)" :model-value="box.y" @update:model-value="adjust('y',$event)"/>
      <Field compact :label="$t('宽')" unit="px" :min="1" :max="Math.min(99999,size.w-box.x)" :model-value="box.w" @update:model-value="adjust('w',$event)"/>
      <Field compact :label="$t('高')" unit="px" :min="1" :max="Math.min(99999,size.h-box.y)" :model-value="box.h" @update:model-value="adjust('h',$event)"/>
      <small v-if="tooLarge" class="error">{{ $t('裁框坐标和尺寸不能超过 99999') }}</small>
    </div>
    <div class="row">
      <small class="flex">{{ drawing?$t('拖动鼠标画出新裁框。'):$t('拖动框内移动，拖动边角缩放。仅修改当前图片。') }}</small>
      <button type="button" @click="popup=''">{{ $t('取消') }}</button>
      <button type="submit" class="primary" :disabled="!valid||tooLarge">{{ $t('应用裁框') }}</button>
    </div>
  </form>
</Modal>
</template>

<style scoped>
.crop-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:45%}
.crop-numbers{flex-wrap:wrap;gap:8px 16px}
.crop-stage{display:grid;place-items:center;container-type:size;height:clamp(130px,calc(90vh - 277px),650px);padding:12px;
  background:var(--stage);border-radius:7px;overflow:hidden}
.crop-paper{position:relative;width:min(100cqw,calc(100cqh * var(--ratio)));aspect-ratio:var(--ratio);
  touch-action:none;cursor:crosshair;outline-offset:6px}
.crop-paper img,.crop-shade{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.crop-shade{overflow:hidden}
.crop-shade div{position:absolute;box-shadow:0 0 0 100vmax #0b142799}
.crop-box{position:absolute;outline:1px solid white;box-shadow:inset 0 0 0 1px #163444aa;cursor:move;
  background-image:linear-gradient(to right,transparent calc(100% - 1px),#fff8 0),
    linear-gradient(to bottom,transparent calc(100% - 1px),#fff8 0);background-size:calc(100% / 3) calc(100% / 3)}
.crop-box i{position:absolute;transform:translate(-50%,-50%);height:11px;width:11px;
  background:white;border:1px solid #087869;border-radius:2px;box-shadow:0 0 2px #162738aa}
.crop-paper.drawing .crop-box{pointer-events:none}
</style>
