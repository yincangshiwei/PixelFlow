<script setup lang="ts">
import {nodeRenameLock,useDrafts} from './formContext'
import {inject,watch} from 'vue'
import Group from '../shared/OptionGroup.vue'
import Field from '../shared/ValueField.vue'
const drafts=useDrafts()
const p=drafts.basic_process
const renameLock=inject(nodeRenameLock)
const compressed=['jpg','webp']
watch(()=>p.enable_compress,enabled=>{
 if(enabled){
  p.enable_format=true
  if(!compressed.includes(p.output_format))p.output_format='jpg'
 }
},{immediate:true})
</script>
<template>
<div class="op-grid op-basic">
 <Group label="格式转换" v-model="p.enable_format" hint="沿用原格式" :required-by="p.enable_compress?'压缩时必须开启':''">
  <label class="row spread basic-select">目标格式<select v-model="p.output_format"><option v-for="fmt in p.enable_compress?compressed:['png','jpg','bmp','webp']" :key="fmt" :value="fmt">{{fmt.toUpperCase()}}</option></select></label>
  <small v-if="p.enable_compress">压缩仅支持 JPG 或 WebP。</small>
 </Group>
 <Group class="compression" label="图片压缩" v-model="p.enable_compress" hint="启用 JPG / WebP">
  <label class="row spread basic-select">压缩方式<select v-model="p.compress_mode"><option value="quality">按质量</option><option value="size">按大小</option></select></label>
  <Field v-if="p.compress_mode==='quality'" compact label="质量" unit="%" :min="1" :max="100" v-model="p.quality"/>
  <Field v-else compact class="size-limit" label="目标大小" unit="KB" :min="1" :max="100000" v-model="p.target_size_kb"/>
 </Group>
 <Group label="修改 DPI" v-model="p.enable_dpi">
  <Field compact label="打印分辨率" unit="dpi" :min="1" :max="2400" v-model="p.dpi"/>
  <small v-if="p.enable_dpi">只修改打印分辨率，像素尺寸不变。</small>
 </Group>
 <Group class="rename" label="批量重命名" v-model="p.enable_rename" :locked="renameLock">
  <div class="pair prefix-row">
   <select aria-label="前缀方式" v-model="p.prefix_mode"><option value="custom">自定义前缀</option><option value="keep">保留原名</option></select>
   <input v-if="p.prefix_mode==='custom'" aria-label="文件名前缀" v-model="p.prefix" placeholder="留空仅用序号">
  </div>
  <div class="pair sequence-row">
   <Field compact label="起始序号" v-model="p.start_index"/>
   <Field compact label="序号位数" :min="1" :max="8" v-model="p.digits"/>
  </div>
  <template #after v-if="renameLock===''">
   <small>{{p.enable_rename?'本节点独立输出按此规则命名。关闭后恢复节点文件名。':'独立输出使用节点文件名。开启后按前缀与序号命名。'}}</small>
  </template>
 </Group>
</div>
</template>
