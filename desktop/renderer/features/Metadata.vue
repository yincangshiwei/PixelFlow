<script setup lang="ts">
import {useDrafts} from './formContext'
import {metaNames,stem} from '../domain/catalog'
import {selectFile} from '../workspace/layerAssets'
import {current} from '../workspace/materials'
import {inform,message} from '../shared/browser'
import Group from '../shared/OptionGroup.vue'
import Field from '../shared/ValueField.vue'
const drafts=useDrafts()
const p=drafts.metadata_edit
async function read(){
 const item=current.value
 if(!item?.version)return
 try{
   const data=await window.pixelHost.engine['metadata.read']({entry_id:item.id,source_version:item.version})
   if(current.value?.id!==item.id||p.clear_all)return
   if(data._load_ok&&data.fields){
     for(const key of Object.keys(metaNames) as (keyof typeof metaNames)[])Object.assign(p.fields[key],data.fields[key])
   }
   inform(data._load_note)
 }catch(error){inform(message(error))}
}
</script>
<template>
<div class="op-grid op-metadata">
 <div class="meta-actions">
  <label><input type="checkbox" v-model="p.clear_all">清空全部元数据</label>
  <button type="button" :disabled="!current||p.clear_all" @click="read">读取当前图片元数据</button>
 </div>
 <Group class="meta-convert" label="转换格式" v-model="p.enable_convert" hint="沿用原格式">
  <label class="row spread">目标格式<select aria-label="目标格式" v-model="p.target_format"><option v-for="f in ['jpg','png','webp','bmp','tiff']" :key="f" :value="f">{{f.toUpperCase()}}</option></select></label>
 </Group>
 <div class="meta-head"><span>写入字段</span><span>来源</span><span>内容与匹配规则</span></div>
 <Group v-for="(name,key) in metaNames" :key="key" class="meta-row" :label="name" v-model="p.fields[key].enabled" :locked="p.clear_all?'清空模式':''">
  <select :aria-label="name+'来源'" v-model="p.fields[key].source"><option value="fixed">固定值</option><option value="filename">文件名</option><option value="excel">Excel 数据</option></select>
  <input v-if="p.fields[key].source==='fixed'" v-model="p.fields[key].value" :aria-label="name+'内容'" :placeholder="key==='keywords'?'多个标记用分号分隔':'填写'+name">
  <template v-else-if="p.fields[key].source==='excel'">
   <div class="row"><input v-model="p.fields[key].excel_file" :aria-label="name+'表格文件'" placeholder="Excel 文件路径">
    <label class="link">浏览<input hidden type="file" accept=".xlsx,.xlsm" @change="selectFile($event,path=>{p.fields[key].excel_file=path})"></label>
   </div>
   <div class="meta-mapping">
    <Field label="匹配列" compact :max="100" :min="1" v-model="p.fields[key].match_column"/>
    <Field label="数据列" compact :max="100" :min="1" v-model="p.fields[key].data_column"/>
    <Field label="起始行" compact :max="10000" :min="1" v-model="p.fields[key].excel_row_start"/>
   </div>
  </template>
  <span v-else class="meta-value" :title="current?.name">{{current?stem(current):'待导入文件'}}</span>
 </Group>
</div>
</template>
