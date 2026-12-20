<script setup lang="ts">
import {computed,defineAsyncComponent,inject,watch,watchEffect} from 'vue'
import {Crop,Plus,X} from '@lucide/vue'
import {formDrafts,useDrafts} from './formContext'
import {current,itemById} from '../workspace/materials'
import {singleMode} from '../workspace/mode'
import {cropOverrides,sizePreview} from '../workspace/cropOverrides'
import {placeNames,positions} from '../domain/catalog'
import type {CropBox,ResizeSpec} from '../domain/geometry'
import {inform,message,popup} from '../shared/browser'
import {t} from '../i18n'
import Group from '../shared/OptionGroup.vue'
import Field from '../shared/ValueField.vue'
import Positions from '../shared/Positions.vue'

const CropEditor=defineAsyncComponent({
  loader:()=>import('./CropEditor.vue'),
  errorComponent:()=>null,
  onError(error,_retry,fail){
    if(popup.value==='crop-box'){
      popup.value=''
      inform(t('无法载入预览')+' · '+message(error))
    }
    fail()
  }
})

const p=useDrafts().basic_process
const g=computed(()=>p.geometry)
const node=!!inject(formDrafts,null)
const many=computed(()=>node||!singleMode.value)
const override=computed(()=>{
  const item=current.value
  if(!item?.version||node||singleMode.value)return
  const box=cropOverrides.get(item.id)
  return box?.version===item.version?box:undefined
})
if(!node){
  watchEffect(()=>{
    for(const [id,box] of cropOverrides)if(itemById(id)?.version!==box.version)cropOverrides.delete(id)
  })
  // 裁框记录的是转向后的坐标，只有用户真正改变画面方向时才使手工修正失效。
  watch([g,()=>g.value.enable_rotate?[g.value.rotate,g.value.flip_h,g.value.flip_v].join('/'):'0/false/false'],([value],[old])=>{
    // 预设、单图历史和批量工作区还原时会整体替换参数，保留它们各自的裁框。
    if(value!==old)return
    if(singleMode.value){
      if(value.crop_mode==='manual'){
        Object.assign(value,{enable_crop:false,crop_mode:'ratio',crop_x:0,crop_y:0,crop_w:1,crop_h:1})
        inform(t('方向已改变，请重新选择裁框'))
      }
      return
    }
    if(!cropOverrides.size)return
    cropOverrides.clear()
    inform(t('方向已改变，已重置逐图裁框'))
  },{flush:'sync'})
  watch([()=>p.sizes,()=>p.sizes.length,()=>g.value.enable_resize,singleMode],([sizes,count,enabled,single],[old,previous=0])=>{
    if(!enabled||single||(old&&sizes!==old)||count<previous||sizePreview.value>count)sizePreview.value=0
  },{immediate:true,flush:'sync'})
}

// 比例与像素使用同一对参数，切换单位时保留各自上次填写的值。
const dimensions=new Map<string,number[]>()
function applyBox(box:CropBox){
  const item=current.value
  if(!item?.version)return
  if(singleMode.value){
    if(g.value.crop_mode==='ratio')dimensions.set('ratio',[g.value.crop_w,g.value.crop_h])
    Object.assign(g.value,{crop_mode:'manual',crop_x:box.x,crop_y:box.y,crop_w:box.w,crop_h:box.h})
  }else cropOverrides.set(item.id,{version:item.version,...box})
  popup.value=''
}
function changeMode(event:Event){
  const mode=(event.target as HTMLSelectElement).value
  const value=g.value
  const unit=(m:string)=>m==='ratio'?'ratio':'pixels'
  if(value.crop_mode!=='auto')dimensions.set(unit(value.crop_mode),[value.crop_w,value.crop_h])
  if(mode!=='auto'){
    const [w,h]=dimensions.get(unit(mode))??(mode==='ratio'?[1,1]:[value.resize_w,value.resize_h])
    value.crop_w=w;value.crop_h=h
  }
  value.crop_mode=mode
}
const specs=computed(()=>many.value?[g.value,...p.sizes]:[g.value])
function addSize(){
  if(!many.value||p.sizes.length>=7)return
  const last=specs.value.at(-1)!
  p.sizes.push({resize_mode:last.resize_mode,resize_w:Math.max(1,Math.round(last.resize_w/2)),
    resize_h:Math.max(1,Math.round(last.resize_h/2))})
}
function dimensionLabel(spec:ResizeSpec){
  if(spec.resize_mode==='long')return t('长边')
  if(spec.resize_mode==='short')return t('短边')
  return t('宽')
}
</script>

<template>
<div class="op-grid geometry-tools">
  <Group class="turn-options" data-shortcut="rotate" :label="$t('旋转翻转')" v-model="g.enable_rotate">
    <template v-if="g.enable_rotate">
      <label>{{ $t('顺时针旋转') }}
        <select v-model="g.rotate" :aria-label="$t('顺时针旋转')">
          <option v-for="angle in [0,90,180,270]" :key="angle" :value="angle">{{angle}}°</option>
        </select>
      </label>
      <div class="row">
        <label><input type="checkbox" v-model="g.flip_h">{{ $t('水平翻转') }}</label>
        <label><input type="checkbox" v-model="g.flip_v">{{ $t('垂直翻转') }}</label>
      </div>
      <small>{{ $t('先按拍摄方向转正，再旋转、翻转。') }}</small>
    </template>
  </Group>
  <Group class="crop-options" data-shortcut="crop" :label="$t('图片裁剪')" v-model="g.enable_crop">
    <template v-if="g.enable_crop">
      <label>{{ $t('裁剪方式') }}
        <select :value="g.crop_mode" :aria-label="$t('裁剪方式')" @change="changeMode">
          <option value="ratio">{{ $t('按比例') }}</option>
          <option value="fixed">{{ $t('固定尺寸') }}</option>
          <option value="auto">{{ $t('自动去黑白边') }}</option>
          <option value="manual">{{ $t('指定坐标') }}</option>
        </select>
      </label>
      <template v-if="g.crop_mode==='auto'">
        <label>{{ $t('边缘颜色') }}
          <select v-model="g.edge_color">
            <option value="auto">{{ $t('自动') }}</option>
            <option value="black">{{ $t('黑色') }}</option>
            <option value="white">{{ $t('白色') }}</option>
          </select>
        </label>
        <Field compact :label="$t('颜色容差')" :max="64" v-model="g.edge_tolerance"/>
        <small>{{ $t('边界不明确时保留原画面，请复核。') }}</small>
      </template>
      <template v-else>
        <div v-if="g.crop_mode==='manual'" class="row">
          <Field compact label="X" unit="px" v-model="g.crop_x"/>
          <Field compact label="Y" unit="px" v-model="g.crop_y"/>
        </div>
        <div class="row" :key="g.crop_mode">
          <Field compact :label="$t('宽')" :unit="g.crop_mode==='ratio'?'':'px'" :min="1" v-model="g.crop_w"/>
          <Field compact :label="$t('高')" :unit="g.crop_mode==='ratio'?'':'px'" :min="1" v-model="g.crop_h"/>
        </div>
        <template v-if="g.crop_mode!=='manual'">
          <div class="row">
            <Positions v-model="g.crop_anchor"/>
            <div class="stack">
              <span>{{ $t('定位') }} · {{ $t(placeNames[positions.indexOf(g.crop_anchor)]) }}</span>
              <label><input type="checkbox" v-model="g.adapt_orientation">{{ $t('跟随横竖方向') }}</label>
            </div>
          </div>
        </template>
      </template>
      <template v-if="!node">
        <div class="row">
          <button type="button" :disabled="!current?.version" @click="popup='crop-box'">
            <Crop/>{{ $t('调整当前裁框') }}
          </button>
          <button v-if="current&&override" type="button" class="link" @click="cropOverrides.delete(current.id)">{{ $t('恢复批量规则') }}</button>
        </div>
        <small v-if="override" class="accent-text">{{ $t('当前图片已单独修正') }} · {{override.w}} × {{override.h}} px</small>
        <div v-if="!singleMode&&cropOverrides.size" class="row">
          <small>{{ $t('已单独修正 {0} 张',[cropOverrides.size]) }}</small>
          <button type="button" class="link" @click="cropOverrides.clear()">{{ $t('清除全部修正') }}</button>
        </div>
      </template>
    </template>
  </Group>
  <Group class="resize-options" data-shortcut="resize" :label="$t('尺寸调整')" v-model="g.enable_resize">
    <template v-if="g.enable_resize">
      <div v-for="(spec,i) in specs" :key="i" class="resize-spec">
        <div class="row">
          <label>{{ many?$t('规格 {0}',[i+1]):$t('等比缩放') }}
            <select v-model="spec.resize_mode" :aria-label="$t('规格 {0}',[i+1])">
              <option value="long">{{ $t('按长边') }}</option>
              <option value="short">{{ $t('按短边') }}</option>
              <option value="fit">{{ $t('限定宽高') }}</option>
              <option value="width">{{ $t('按宽度') }}</option>
              <option value="height">{{ $t('按高度') }}</option>
            </select>
          </label>
          <button v-if="i" class="icon quiet" type="button" :aria-label="$t('移除规格 {0}',[i+1])" @click="p.sizes.splice(i-1,1)"><X/></button>
        </div>
        <div class="row">
          <Field v-if="spec.resize_mode!=='height'" compact :label="dimensionLabel(spec)" unit="px" :min="1" v-model="spec.resize_w"/>
          <Field v-if="spec.resize_mode==='fit'||spec.resize_mode==='height'" compact :label="$t('高')" unit="px" :min="1" v-model="spec.resize_h"/>
        </div>
      </div>
      <label><input type="checkbox" v-model="g.no_upscale">{{ $t('不放大小图') }}</label>
      <button v-if="many" type="button" class="link add-size" :disabled="p.sizes.length>=7" @click="addSize">
        <Plus/>{{ $t('添加规格') }} · {{specs.length}} / 8
      </button>
      <label v-if="!node&&many&&p.sizes.length">{{ $t('预览规格') }}
        <select v-model="sizePreview" :aria-label="$t('预览规格')">
          <option v-for="(_,i) in specs" :key="i" :value="i">{{ $t('规格 {0}',[i+1]) }}</option>
        </select>
      </label>
    </template>
  </Group>
  <CropEditor v-if="!node&&popup==='crop-box'&&current?.version" :item="current" :geometry="g" :override="override" @apply="applyBox"/>
</div>
</template>

<style scoped>
.geometry-tools{grid-column:1/-1;grid-template-columns:repeat(3,minmax(0,1fr))}
.geometry-tools :deep(.group-head){justify-content:flex-start;flex-wrap:wrap}
.geometry-tools :deep(.group-head b){margin-right:0}
.geometry-tools :deep(.reason){order:1;margin-right:0}
.geometry-tools :deep(.fields:empty){display:none}
.geometry-tools :deep(.fields){align-items:flex-start}
.geometry-tools :deep(.field.with-unit){--field-size:80px}
.geometry-tools :deep(.field.compact>span:first-child){white-space:normal}
.geometry-tools .row{flex-wrap:wrap;gap:var(--op-gap)}
.geometry-tools label{flex-wrap:wrap}
.geometry-tools select{max-width:100%}
.turn-options,.crop-options{border-right:1px solid var(--border)}
.resize-spec{display:grid;gap:var(--op-gap);width:100%}
.resize-spec+.resize-spec{padding-top:var(--op-gap);border-top:1px solid var(--border)}
.add-size{align-self:flex-start}
@container inspector (max-width:775px){
  .geometry-tools{grid-template-columns:repeat(2,minmax(0,1fr))}
  .turn-options{grid-column:1/-1;border-right:0}
  .turn-options :deep(.fields){flex-direction:row;flex-wrap:wrap;align-items:center}
}
/* 只调整尺寸时让两组关闭的开关单占一行，附加规格在下方横向排列。 */
@container inspector (min-width:475px){
  .geometry-tools:has(>.turn-options.off + .crop-options.off + .resize-options:not(.off)){
    grid-template-columns:repeat(2,minmax(0,1fr));
    .turn-options{grid-column:auto;border-right:1px solid var(--border)}
    .crop-options{border-right:0}
    .resize-options{grid-column:1/-1}
    .resize-options :deep(.fields){flex-flow:row wrap;align-items:center;column-gap:16px}
    .resize-spec{display:flex;align-items:center;flex-wrap:wrap;width:auto;padding:0 12px 0 0;border:0;border-right:1px solid var(--border)}
    .add-size{align-self:center}
  }
}
@container inspector (max-width:474px){
  .geometry-tools{grid-template-columns:minmax(0,1fr)}
  .crop-options{border-right:0}
}
</style>
