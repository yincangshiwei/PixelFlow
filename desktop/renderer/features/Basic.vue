<script setup lang="ts">
import {nodeRenameLock,useDrafts} from './formContext'
import {inject,watch} from 'vue'
import {singleMode} from '../workspace/mode'
import Geometry from './Geometry.vue'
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
<Geometry/>
<div class="op-grid op-basic">
 <Group data-shortcut="format" :label="$t('格式转换')" v-model="p.enable_format" :hint="$t('沿用原格式')" :required-by="(p.enable_compress?$t('压缩时必须开启'):'')">
  <label class="row spread basic-select">{{ $t("目标格式") }}<select v-model="p.output_format"><option v-for="fmt in p.enable_compress?compressed:['png','jpg','bmp','webp']" :key="fmt" :value="fmt">{{fmt.toUpperCase()}}</option></select></label>
  <small v-if="p.enable_compress">{{ $t("压缩仅支持 JPG 或 WebP。") }}</small>
 </Group>
 <Group data-shortcut="compress" class="compression" :label="$t('图片压缩')" v-model="p.enable_compress" :hint="$t('启用 JPG / WebP')">
  <label class="row spread basic-select">{{ $t("压缩方式") }}<select v-model="p.compress_mode"><option value="quality">{{ $t("按质量") }}</option><option value="size">{{ $t("按大小") }}</option></select></label>
  <Field v-if="p.compress_mode==='quality'" compact :label="$t('质量')" unit="%" :min="1" :max="100" v-model="p.quality"/>
  <Field v-else compact class="size-limit" :label="$t('目标大小')" unit="KB" :min="1" :max="100000" v-model="p.target_size_kb"/>
  <template #after>
   <details data-shortcut="compressPlus" class="precision" :open="p.enable_compress&&p.compress_mode==='size'"
            @focus="($event.currentTarget as HTMLDetailsElement).open=true">
    <summary>{{ $t("精准压缩") }}</summary>
    <template v-if="!p.enable_compress||p.compress_mode!=='size'">
     <small>{{ $t("开启图片压缩并选择「按大小」。") }}</small>
     <button type="button" class="link" @click="p.enable_compress=true;p.compress_mode='size'">{{ $t('启用按大小压缩') }}</button>
    </template>
    <div v-else class="precision-options">
     <Field compact :label="$t('最低质量')" unit="%" :min="1" :max="95" v-model="p.precision.min_quality"/>
     <label><input type="checkbox" v-model="p.precision.allow_shrink">{{ $t("允许缩小超限图片") }}</label>
     <template v-if="p.precision.allow_shrink">
      <Field compact :label="$t('最小宽度')" unit="px" :min="1" :max="99999" v-model="p.precision.min_width"/>
      <Field compact :label="$t('最小高度')" unit="px" :min="1" :max="99999" v-model="p.precision.min_height"/>
     </template>
     <label><input type="checkbox" v-model="p.precision.keep_smaller">{{ $t("已达标时保留原文件内容") }}</label>
     <small v-if="p.precision.keep_smaller">{{ $t("仅限同格式且未修改画面或 DPI。会保留原文件的全部元数据。") }}</small>
    </div>
   </details>
  </template>
 </Group>
 <Group data-shortcut="dpi" :label="$t('修改 DPI')" v-model="p.enable_dpi">
  <Field compact :label="$t('打印分辨率')" unit="dpi" :min="1" :max="2400" v-model="p.dpi"/>
  <small v-if="p.enable_dpi">{{ $t("只修改打印分辨率，像素尺寸不变。") }}</small>
 </Group>
 <Group v-if="!singleMode" data-shortcut="sequence" class="rename" :label="$t('批量重命名')" v-model="p.enable_rename" :locked="$t(renameLock)">
  <div class="pair prefix-row">
   <select :aria-label="$t('前缀方式')" v-model="p.prefix_mode"><option value="custom">{{ $t("自定义前缀") }}</option><option value="keep">{{ $t("保留原名") }}</option></select>
   <input v-if="p.prefix_mode==='custom'" :aria-label="$t('文件名前缀')" v-model="p.prefix" :placeholder="$t('留空仅用序号')">
  </div>
  <div class="pair sequence-row">
   <Field compact :label="$t('起始序号')" v-model="p.start_index"/>
   <Field compact :label="$t('序号位数')" :min="1" :max="8" v-model="p.digits"/>
  </div>
  <template #after v-if="renameLock===''">
   <small>{{p.enable_rename?$t("本节点独立输出按此规则命名。关闭后恢复节点文件名。"):$t("独立输出使用节点文件名。开启后按前缀与序号命名。")}}</small>
  </template>
 </Group>
</div>
</template>

<style scoped>
.precision{margin-top:var(--op-gap);color:var(--secondary)}
.precision:focus{outline:2px solid var(--accent);outline-offset:3px;border-radius:3px}
.precision summary{cursor:pointer;color:var(--accent);font-weight:550}
.precision-options{display:flex;flex-direction:column;gap:var(--op-gap);margin-top:var(--op-gap)}
.precision-options label:not(.field){display:flex;align-items:flex-start;gap:6px;line-height:1.45}
.precision-options input{margin-top:2px;flex:none}
.precision small{display:block;line-height:1.5}
.precision>small{margin-top:5px}
.compression .precision .field.compact{grid-template-columns:auto var(--field-size)}
</style>
