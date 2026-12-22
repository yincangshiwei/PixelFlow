<script setup lang="ts">
import {useDrafts} from './formContext'
import {current as source} from '../workspace/materials'
import {workingImage} from '../workspace/single'
import {computed} from 'vue'
import {dim} from '../domain/catalog'
import {imageSrFactors,scales,upscale} from '../domain/layout'
import {imageSrLimit,imageSrResources} from '../domain/imageSr'
import {resourceSnapshot,system} from '../workspace/runtimeSettings'
import {t} from '../i18n'
import Group from '../shared/OptionGroup.vue'
import Field from '../shared/ValueField.vue'
import RuntimeLink from '../workspace/RuntimeLink.vue'
import {workflowOpen} from '../workflow/session'
const drafts=useDrafts()
const current=computed(()=>source.value&&workingImage(source.value))
const p=drafts.upscale.engines.dlss5
const sr=drafts.upscale.engines.imagesr
const imageSr=computed(()=>drafts.upscale.engine==='imagesr')
const result=computed(()=>!workflowOpen.value&&current.value?.w?upscale(current.value,drafts.upscale):undefined)
const plan=computed(()=>result.value?.sr)
const limit=computed(()=>plan.value&&imageSrLimit(plan.value,drafts.upscale.output_format,t))
const gpu=computed(()=>system.value?.imagesr.device==='cuda')
const resources=computed(()=>plan.value&&imageSrResources(plan.value,resourceSnapshot.value,gpu.value))
const needed=(bytes:number)=>Math.ceil(bytes/2**20)+' MiB'
const free=(bytes?:number)=>bytes===undefined?'—':Math.floor(bytes/2**20)+' MiB'
</script>
<template>
<div class="op-grid op-upscale">
 <div class="engine-info row">
  <label><b>{{ $t("放大引擎") }}</b>
   <select :aria-label="$t('放大引擎')" v-model="drafts.upscale.engine">
    <option value="dlss5">DLSS 5</option>
    <option value="imagesr">Kandinsky ImageSR 2.0 · W4A8</option>
   </select>
  </label>
  <RuntimeLink :engine="drafts.upscale.engine" :read-only="workflowOpen"/>
 </div>
 <Group :label="$t('放大倍率')">
  <div v-if="imageSr" class="row">
   <label>{{ $t("倍率") }}<select :aria-label="$t('ImageSR 倍率')" v-model="sr.factor">
    <option v-for="n in imageSrFactors" :key="n" :value="n">{{n}}×{{n==='1'?$t(" · 原尺寸"):''}}</option>
   </select></label>
   <Field v-if="drafts.upscale.output_format!=='png'" compact :label="$t('编码质量')" :min="1" :max="100" unit="%" v-model="drafts.upscale.quality"/>
  </div>
  <div v-else class="row scale-controls">
   <label><input type="checkbox" v-model="p.use_multi_pass">{{ $t("多趟放大") }}</label>
   <Field v-if="p.use_multi_pass" compact :label="$t('目标倍数')" :min="1" :max="8" decimal unit="×" v-model="p.target_scale"/>
   <label v-else class="row spread">{{ $t("单趟档位") }}<select v-model="p.scale_mode"><option v-for="(n,k) in scales" :value="k" :key="k">{{n}}× · {{k}}</option></select></label>
  </div>
  <div v-if="current&&result" class="row scale-dimensions">
   <div class="row spread"><span>{{ $t("输入尺寸") }}</span><span>{{dim(current.w,current.h)}} px</span></div>
   <div class="row spread"><span>{{imageSr?$t("输出尺寸"):$t("预计上限")}}</span><b :class="{error:result.overLimit}">{{dim(result.w,result.h)}} px</b></div>
  </div>
  <small class="error" v-if="limit">{{limit}}</small>
  <template v-else-if="plan&&resources">
   <div class="row sr-resources">
    <small :class="{warning:resources.lowMemory}">{{ $t("图像缓冲约 {0}（不含模型），可用内存 {1}",[needed(plan.memory),free(resources.ram)]) }}</small>
    <small v-if="gpu" :class="{warning:resources.lowVram}">{{ $t("常规推理含模型约 {0}，当前空闲显存 {1}",[needed(plan.vram),free(resources.vram)]) }}</small>
   </div>
   <small v-if="resources.unknownLarge" class="warning">{{ $t("无法读取可用内存，ImageSR 补齐后的图像过大，请降低倍率或缩小原图") }}</small>
   <small v-else-if="resources.lowMemory" class="warning">{{ $t("需另留 512 MiB，当前内存不足。请释放内存、降低倍率或缩小原图。") }}</small>
   <small v-else-if="resources.lowVram" class="warning">{{ $t("运行时会复用本进程已占显存，仍不足时尝试分层加载。") }}</small>
  </template>
  <small v-else-if="imageSr&&workflowOpen">{{ $t("运行时按每张上游图片的实际尺寸检查输出和可用内存。") }}</small>
  <small class="warning" v-else-if="result&&result.requested>result.achieved">{{ $t("超过 7680 × 4320，正式尺寸按可用档位计算。") }}</small>
 </Group>
 <Group v-if="imageSr" :label="$t('生成细节')">
  <div class="row">
   <Field compact :label="$t('创意强度')" :min="0" :max="8" v-model="sr.creativity"/>
   <small>{{ $t("0–8，默认 2") }}</small>
  </div>
  <small>{{ $t("模型会生成新细节。请对照原图检查文字、标志和纹理。") }}</small>
  <small :class="{warning:drafts.upscale.output_format==='jpg'}">{{ $t("处理时自动保留透明通道。导出透明图请选择 PNG 或 WebP。") }}</small>
 </Group>
 <Group v-else :label="$t('神经渲染')">
  <div class="row render-controls">
   <label class="row spread">{{ $t("风格") }}<select v-model="p.nr_style"><option>Default</option><option>Natural</option><option>Cinematic</option></select></label>
   <Field compact :label="$t('渲染强度')" decimal :max="2" v-model="p.nr_intensity"/>
   <Field v-if="drafts.upscale.output_format!=='png'" compact :label="$t('编码质量')" :min="1" :max="100" unit="%" v-model="drafts.upscale.quality"/>
  </div>
  <div class="row mask-options">
   <label><input type="checkbox" v-model="p.automatic_mask">{{ $t("自动蒙版") }}</label>
   <label><input type="checkbox" v-model="p.protect_alpha">{{ $t("保护透明区域") }}</label>
  </div>
 </Group>
 <Group v-if="!imageSr" :label="$t('高级设置')">
  <div class="row render-controls">
   <label class="row spread">{{ $t("渲染预设") }}<select v-model="p.nr_preset"><option v-for="mode in ['Default','Preset #1','Preset #2','Preset #3']">{{mode}}</option></select></label>
   <label class="row spread">{{ $t("模型预设") }}<select v-model="p.dlss_model_preset"><option v-for="mode in ['Default','J','K','L','M']">{{mode}}</option></select></label>
   <Field compact :label="$t('预热帧数')" :max="8" v-model="p.warmup_frames"/>
   <Field compact :label="$t('局部结构')" decimal :max="2" v-model="p.local_structure_strength"/>
   <Field compact :label="$t('局部色调')" decimal :max="2" v-model="p.local_tone_strength"/>
   <Field compact :label="$t('皮肤结构')" decimal :min="-1" :max="2" v-model="p.skin_structure_strength"/>
  </div>
  <small>{{ $t("显卡自动匹配。皮肤结构设为 -1 时跟随引擎默认值。") }}</small>
 </Group>
</div>
</template>
