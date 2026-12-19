<script setup lang="ts">
import {onBeforeUnmount,onMounted,ref} from 'vue'
import {useDrafts} from './formContext'
import {metaNames,stem,type MetaKey} from '../domain/catalog'
import {selectFile} from '../workspace/layerAssets'
import {current} from '../workspace/materials'
import {editingSingle,editIds} from '../workspace/mode'
import {inform,message} from '../shared/browser'
import {diagnostic} from '../i18n'
import Group from '../shared/OptionGroup.vue'
import Field from '../shared/ValueField.vue'
const drafts=useDrafts()
const p=drafts.metadata_edit
const existing=ref<Partial<Record<MetaKey,string>>>({})
const status=ref(''),reading=ref(false)
let revision=0
onBeforeUnmount(()=>{revision++})
onMounted(()=>{if(editingSingle.value)void read(true)})
function enableField(key:MetaKey,enabled?:boolean){
 const field=p.fields[key]
 if(editingSingle.value&&enabled&&!field.value&&field.source==='fixed')field.value=existing.value[key]??''
}
async function read(inspect=false){
 const item=current.value
 if(!item?.version)return
 const seq=++revision,version=item.version
 const edit_id=editingSingle.value?editIds.get(item.id):undefined
 const live=()=>revision===seq&&current.value?.id===item.id&&item.version===version&&
  (!editingSingle.value||editIds.get(item.id)===edit_id)
 reading.value=true;status.value=''
 try{
   const data=await window.pixelHost.engine['metadata.read']({entry_id:item.id,source_version:version,...(edit_id?{edit_id}:{})})
   if(!live())return
   if(data._load_ok&&data.fields){
     for(const key of Object.keys(metaNames) as MetaKey[]){
       const field=data.fields[key]
       existing.value[key]=String(field?.value??'')
       if(!inspect&&!p.clear_all&&field)Object.assign(p.fields[key],field)
     }
   }else status.value=diagnostic(data._load_note)
   if(!inspect)inform(data._load_note)
 }catch(error){
   if(live()){
     status.value=message(error)
     if(!inspect)inform(status.value)
   }
 }finally{if(seq===revision)reading.value=false}
}
</script>
<template>
<div class="op-grid op-metadata">
 <div class="meta-actions">
  <label><input type="checkbox" v-model="p.clear_all">{{ $t("清空全部元数据") }}</label>
  <button type="button" :disabled="!current||p.clear_all||reading" @click="read()">{{ $t("读取当前图片元数据") }}</button>
 </div>
 <Group class="meta-convert" :label="$t('转换格式')" v-model="p.enable_convert" :hint="$t('沿用原格式')">
  <label class="row spread">{{ $t("目标格式") }}<select :aria-label="$t('目标格式')" v-model="p.target_format"><option v-for="f in ['jpg','png','webp','bmp','tiff']" :key="f" :value="f">{{f.toUpperCase()}}</option></select></label>
 </Group>
 <small v-if="editingSingle&&!p.clear_all" class="meta-info muted" role="status">{{reading?$t('正在读取当前图片信息…'):status||(Object.values(existing).some(Boolean)?$t('当前值 · 开启字段后可修改'):$t('当前图片没有已填写的字段'))}}</small>
 <div class="meta-head"><span>{{ $t("写入字段") }}</span><span>{{ $t("来源") }}</span><span>{{ $t("内容与匹配规则") }}</span></div>
 <Group v-for="(name,key) in metaNames" :key="key" class="meta-row" :label="$t(name)" v-model="p.fields[key].enabled" @update:model-value="enableField(key,$event)" :locked="(p.clear_all?$t('清空模式'):'')">
  <select :aria-label="$t('{0}来源',[$t(name)])" v-model="p.fields[key].source"><option value="fixed">{{ $t("固定值") }}</option><option value="filename">{{ $t("文件名") }}</option><option value="excel">{{ $t("Excel 数据") }}</option></select>
  <input v-if="editingSingle&&!p.fields[key].enabled&&p.fields[key].source==='fixed'" :value="existing[key]" :title="existing[key]" :aria-label="$t('{0}内容',[$t(name)])" readonly>
  <input v-else-if="p.fields[key].source==='fixed'" v-model="p.fields[key].value" :aria-label="$t('{0}内容',[$t(name)])" :placeholder="key==='keywords'?$t('多个标记用分号分隔'):$t('填写{0}',[$t(name)])">
  <template v-else-if="p.fields[key].source==='excel'">
   <div class="row"><input v-model="p.fields[key].excel_file" :aria-label="$t('{0}表格文件',[$t(name)])" :placeholder="$t('Excel 文件路径')">
    <label class="link">{{ $t("浏览") }}<input hidden type="file" accept=".xlsx,.xlsm" @change="selectFile($event,path=>{p.fields[key].excel_file=path})"></label>
   </div>
   <div class="meta-mapping">
    <Field :label="$t('匹配列')" compact :max="100" :min="1" v-model="p.fields[key].match_column"/>
    <Field :label="$t('数据列')" compact :max="100" :min="1" v-model="p.fields[key].data_column"/>
    <Field :label="$t('起始行')" compact :max="10000" :min="1" v-model="p.fields[key].excel_row_start"/>
   </div>
  </template>
  <span v-else class="meta-value" :title="current?.name">{{current?stem(current):$t("待导入文件")}}</span>
 </Group>
</div>
</template>
