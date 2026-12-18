<script setup lang="ts">
import {ref} from 'vue'
import {useDrafts} from './formContext'
import {placeNames,positions} from '../domain/catalog'
import {ben3Candidates,setMattingModel} from '../domain/matting'
import {marginError,needBackground} from '../domain/layout'
import Group from '../shared/OptionGroup.vue'
import Field from '../shared/ValueField.vue'
import Color from '../shared/ColorField.vue'
import Positions from '../shared/Positions.vue'
import RuntimeLink from '../workspace/RuntimeLink.vue'
import {configure,isModel,mattingProblem,models,operation} from '../workspace/runtimeSettings'
import {workflowOpen} from '../workflow/session'
const drafts=useDrafts()
const p=drafts.transparent_image
const switching=ref(false)
async function chooseModel(event:Event){
 const select=event.target as HTMLSelectElement
 const model=select.value
 if(!isModel(model)||mattingProblem(model)||operation.value||switching.value){
   select.value=p.matting_model
   return
 }
 if(!workflowOpen.value){
   switching.value=true
   try{
     if(!await configure({model})){
       select.value=p.matting_model
       return
     }
   }finally{switching.value=false}
 }
 setMattingModel(p,model)
}
</script>
<template>
<div class="op-grid op-transparent">
 <Group v-model="p.enable_matting" label="AI 抠图" hint="开启后选择模型">
  <div class="model-row" :class="p.matting_model==='ben3'?'pair':'row'">
   <label class="field">
    <span v-if="p.matting_model==='ben3'">抠图模型</span>
    <select aria-label="抠图模型" :value="p.matting_model" :disabled="!!operation||switching" @change="chooseModel">
     <option v-for="(model,id) in models" :key="id" :value="id" :disabled="!!mattingProblem(id)">
      {{model.name}}{{mattingProblem(id)?' · '+mattingProblem(id):''}}
     </option>
    </select>
   </label>
   <label v-if="p.matting_model==='ben3'" class="field">候选蒙版
    <select aria-label="候选蒙版" v-model="p.ben3_hypothesis" :disabled="switching" title="自动按每张图评分选择，指定编号会用于整批图片">
     <option value="auto">自动</option>
     <option v-for="id in ben3Candidates" :key="id" :value="id">候选 {{id}}</option>
    </select>
   </label>
   <label v-else-if="p.matting_model==='ben2'"><input type="checkbox" v-model="p.matting_refine">边缘精炼</label>
   <small v-else>此模型不支持精炼</small>
  </div>
  <div class="matting-option">
   <label><input type="checkbox" v-model="p.matting_smart">智能抠图增强</label>
   <small v-if="p.enable_matting">自动定位主体，修正漏抠区域。</small>
  </div>
  <div class="matting-option">
   <label><input type="checkbox" v-model="p.matting_protect_interior">保留主体内部区域</label>
   <small v-if="p.enable_matting">恢复封闭轮廓内部。需镂空时请关闭。</small>
  </div>
  <template #after><RuntimeLink :model="p.matting_model" :read-only="workflowOpen"/></template>
 </Group>
 <Group label="裁剪透明边缘" v-model="p.enable_trim" hint="开启后调阈值">
  <Field compact label="Alpha 阈值" v-model="p.alpha_threshold" :max="254"/>
 </Group>
 <Group class="canvas-options" label="画布与主体" v-model="p.enable_layout" hint="开启后编辑画布">
   <div class="stack canvas-dimensions">
    <div class="row"><b>画布尺寸</b><span class="accent-text">自定义</span></div>
    <div class="row canvas-size">
     <Field compact label="宽" v-model="p.canvas_w" :min="1" unit="px"/>
     <Field compact label="高" v-model="p.canvas_h" :min="1" unit="px"/>
    </div>
    <div class="row canvas-color"><span>背景</span><Color v-model="p.canvas_color"/></div>
   </div>
   <div class="stack canvas-placement">
    <div class="row"><b>主体位置</b><span class="accent-text">{{placeNames[positions.indexOf(p.subject_position)]}}</span></div>
    <div class="row subject">
     <Positions v-model="p.subject_position"/>
     <div class="stack">
      <Field compact label="主体占比" :min="1" :max="100" v-model="p.subject_percent" unit="%"/>
      <label class="row">细节恢复<select v-model="p.detail_restore"><option value="normal">标准</option><option value="subtle">轻微</option><option value="off">关闭</option></select></label>
     </div>
    </div>
   </div>
  <div class="canvas-margins">
   <b>四边预留 (%)</b>
   <Field compact label="左" :max="99" v-model="p.reserve_left_percent"/>
   <Field compact label="右" :max="99" v-model="p.reserve_right_percent"/>
   <Field compact label="上" :max="99" v-model="p.reserve_top_percent"/>
   <Field compact label="下" :max="99" v-model="p.reserve_bottom_percent"/>
  </div>
 </Group>
 <Group v-if="needBackground(p)" label="JPG 底色">
  <div class="row">
   <button type="button" @click="p.jpg_background='#FFFFFF'">白色</button>
   <button type="button" @click="p.jpg_background='#151515'">深色</button>
   <label>自定义<input type="color" aria-label="JPG 底色" :value="p.jpg_background||'#FFFFFF'" @input="p.jpg_background=($event.target as HTMLInputElement).value.toUpperCase()"></label>
   <span>{{p.jpg_background||'未指定'}}</span>
  </div>
  <small>仅给 JPG 成片铺底，透明副本保留原有透明度。</small>
 </Group>
 <div class="invalid-msg" v-if="marginError(p)">{{marginError(p)}}</div>
</div>
</template>
<style scoped>
.runtime-link{margin-top:7px}
.model-row.pair select{width:100%}
.matting-option small{display:block;margin-top:3px}
</style>
