<script setup lang="ts">
import {selectFile} from '../workspace/layerAssets'
import {nextTick} from 'vue'
import {editingPageLayers as editingLayers} from '../workspace/layerSelection'
import {Layers as LayersIcon,LayoutTemplate} from '@lucide/vue'
import {useDrafts} from './formContext'
import Group from '../shared/OptionGroup.vue'
import Field from '../shared/ValueField.vue'
import Layers from './Layers.vue'
const drafts=useDrafts()
const p=drafts.img2doc
editingLayers.value=false

function showInvalid(event:Event){
 const field=event.target as HTMLInputElement
 if(field.getClientRects().length)return
 // Native validation cannot focus a field in a hidden pane.
 event.preventDefault()
 if(field!==field.form?.querySelector('input:invalid,select:invalid,textarea:invalid'))return
 editingLayers.value=!!field.closest('.document-layers')
 nextTick(()=>field.focus())
}
</script>
<template>
<div class="document-editor" :class="{'editing-layers':editingLayers}" @invalid.capture="showInvalid">
 <div class="document-tabs" role="group" aria-label="排版设置">
  <button type="button" :aria-pressed="!editingLayers" aria-controls="page-settings" @click="editingLayers=false">
   <LayoutTemplate/>页面排版
  </button>
  <button type="button" :aria-pressed="editingLayers" aria-controls="page-layers" @click="editingLayers=true">
   <LayersIcon/>叠加元素 <span class="count" aria-hidden="true">{{p.overlay_layers.length}}</span>
  </button>
 </div>
 <div id="page-settings" v-show="!editingLayers" class="document-settings">
  <Group label="页面设置" class="doc-size">
   <Field compact label="页面宽" :min="5" :max="200" decimal unit="cm" v-model="p.width_cm"/>
   <Field compact label="页面高" :min="5" :max="200" decimal unit="cm" v-model="p.height_cm"/>
   <Field compact label="每页张数" :min="1" :max="100" v-model="p.count_per_page"/>
   <Field compact label="最大列数" :min="1" :max="20" v-model="p.max_cols"/>
   <label><input type="checkbox" v-model="p.keep_ratio">保持比例</label>
   <label class="doc-line">行对齐<select v-model="p.row_align"><option value="left">左对齐</option><option value="center">居中</option><option value="right">右对齐</option></select></label>
  </Group>
  <Group label="统一比例排版" v-model="p.uniform_ratio_enabled">
   <label class="doc-line">目标比例<select v-model="p.uniform_ratio_mode"><option value="auto">自动</option><option value="custom">自定义</option><option v-for="r in ['1:1','4:3','3:4','16:9','9:16']" :key="r">{{r}}</option></select></label>
   <template v-if="p.uniform_ratio_mode==='custom'">
    <Field compact label="比例宽" :min="1" :max="10000" v-model="p.uniform_ratio_w"/>
    <Field compact label="比例高" :min="1" :max="10000" v-model="p.uniform_ratio_h"/>
   </template>
   <div class="row">
    <label class="doc-line">填充<select v-model="p.uniform_fill_mode"><option value="auto">自动</option><option value="solid">纯色</option><option value="blur">模糊</option><option value="transparent">透明</option></select></label>
    <input type="color" v-if="p.uniform_fill_mode==='solid'" v-model="p.uniform_fill_color" aria-label="填充色">
   </div>
  </Group>
  <Group label="排序与分组">
   <label class="doc-line">排序<select v-model="p.sort_mode"><option value="default">文件名</option><option value="folder_filename">目录与文件名</option><option value="excel_sort">Excel 指定列</option></select></label>
   <label class="doc-grouping"><input type="checkbox" v-model="p.group_by_folder">按目录分组导出</label>
   <template v-if="p.sort_mode==='excel_sort'">
    <div class="row"><input class="doc-path" v-model="p.excel_path" aria-label="排序文件" placeholder="Excel 文件路径">
     <label class="link">浏览<input hidden type="file" accept=".xlsx,.xlsm" @change="selectFile($event,path=>{p.excel_path=path})"></label></div>
    <div class="doc-columns">
     <label class="field compact short-value">文件名列<input v-model="p.col_name"></label>
     <label class="field compact short-value">排序列<input v-model="p.col_val"></label>
     <Field compact label="起始行" :min="1" v-model="p.start_row"/>
    </div>
   </template>
  </Group>
  <Group label="图片压缩" v-model="p.compress_enabled">
   <label class="doc-line">编码格式<select v-model="p.compress_format"><option>JPEG</option><option>WEBP</option></select></label>
   <Field compact label="目标大小" :min="10" :max="102400" unit="KB" v-model="p.compress_target_kb"/>
  </Group>
 </div>
 <div id="page-layers" v-show="editingLayers" class="document-layers">
  <Layers :layers="p.overlay_layers" document-mode/>
 </div>
</div>
</template>
