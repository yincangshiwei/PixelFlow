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
 <div class="document-tabs" role="group" :aria-label="$t('排版设置')">
  <button type="button" :aria-pressed="!editingLayers" aria-controls="page-settings" @click="editingLayers=false">
   <LayoutTemplate/>{{ $t("页面排版") }} </button>
  <button type="button" :aria-pressed="editingLayers" aria-controls="page-layers" @click="editingLayers=true">
   <LayersIcon/>{{ $t("叠加元素") }} <span class="count" aria-hidden="true">{{p.overlay_layers.length}}</span>
  </button>
 </div>
 <div id="page-settings" v-show="!editingLayers" class="document-settings">
  <Group :label="$t('页面设置')" class="doc-size">
   <Field compact :label="$t('页面宽')" :min="5" :max="200" decimal unit="cm" v-model="p.width_cm"/>
   <Field compact :label="$t('页面高')" :min="5" :max="200" decimal unit="cm" v-model="p.height_cm"/>
   <Field compact :label="$t('每页张数')" :min="1" :max="100" v-model="p.count_per_page"/>
   <Field compact :label="$t('最大列数')" :min="1" :max="20" v-model="p.max_cols"/>
   <label><input type="checkbox" v-model="p.keep_ratio">{{ $t("保持比例") }}</label>
   <label class="doc-line">{{ $t("行对齐") }}<select v-model="p.row_align"><option value="left">{{ $t("左对齐") }}</option><option value="center">{{ $t("居中") }}</option><option value="right">{{ $t("右对齐") }}</option></select></label>
  </Group>
  <Group :label="$t('统一比例排版')" v-model="p.uniform_ratio_enabled">
   <label class="doc-line">{{ $t("目标比例") }}<select v-model="p.uniform_ratio_mode"><option value="auto">{{ $t("自动") }}</option><option value="custom">{{ $t("自定义") }}</option><option v-for="r in ['1:1','4:3','3:4','16:9','9:16']" :key="r" :value="r">{{$t(r)}}</option></select></label>
   <template v-if="p.uniform_ratio_mode==='custom'">
    <Field compact :label="$t('比例宽')" :min="1" :max="10000" v-model="p.uniform_ratio_w"/>
    <Field compact :label="$t('比例高')" :min="1" :max="10000" v-model="p.uniform_ratio_h"/>
   </template>
   <div class="row">
    <label class="doc-line">{{ $t("填充") }}<select v-model="p.uniform_fill_mode"><option value="auto">{{ $t("自动") }}</option><option value="solid">{{ $t("纯色") }}</option><option value="blur">{{ $t("模糊") }}</option><option value="transparent">{{ $t("透明") }}</option></select></label>
    <input type="color" v-if="p.uniform_fill_mode==='solid'" v-model="p.uniform_fill_color" :aria-label="$t('填充色')">
   </div>
  </Group>
  <Group :label="$t('排序与分组')">
   <label class="doc-line">{{ $t("排序") }}<select v-model="p.sort_mode"><option value="default">{{ $t("文件名") }}</option><option value="folder_filename">{{ $t("目录与文件名") }}</option><option value="excel_sort">{{ $t("Excel 指定列") }}</option></select></label>
   <label class="doc-grouping"><input type="checkbox" v-model="p.group_by_folder">{{ $t("按目录分组导出") }}</label>
   <template v-if="p.sort_mode==='excel_sort'">
    <div class="row"><input class="doc-path" v-model="p.excel_path" :aria-label="$t('排序文件')" :placeholder="$t('Excel 文件路径')">
     <label class="link">{{ $t("浏览") }}<input hidden type="file" accept=".xlsx,.xlsm" @change="selectFile($event,path=>{p.excel_path=path})"></label></div>
    <div class="doc-columns">
     <label class="field compact short-value">{{ $t("文件名列") }}<input v-model="p.col_name"></label>
     <label class="field compact short-value">{{ $t("排序列") }}<input v-model="p.col_val"></label>
     <Field compact :label="$t('起始行')" :min="1" v-model="p.start_row"/>
    </div>
   </template>
  </Group>
  <Group :label="$t('图片压缩')" v-model="p.compress_enabled">
   <label class="doc-line">{{ $t("编码格式") }}<select v-model="p.compress_format"><option>JPEG</option><option>WEBP</option></select></label>
   <Field compact :label="$t('目标大小')" :min="10" :max="102400" unit="KB" v-model="p.compress_target_kb"/>
  </Group>
 </div>
 <div id="page-layers" v-show="editingLayers" class="document-layers">
  <Layers :layers="p.overlay_layers" document-mode/>
 </div>
</div>
</template>
