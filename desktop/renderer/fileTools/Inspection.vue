<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {ChevronLeft,ChevronRight} from '@lucide/vue'
import {diagnostic,t} from '../i18n'
import Field from '../shared/ValueField.vue'
import {columns} from './inspection'

const props=defineProps<{tool:string,panel:'settings'|'results',options:Record<string,any>,rows:any[],busy:boolean}>()
const emit=defineEmits<{select:[ids:string[]],focus:[id:string]}>()
const formats=['jpg','png','webp','bmp','tiff','gif','avif','ico','raw','mpo','heic','heif']
const alpha:Record<string,string>={opaque:'全不透明',transparent:'含透明像素',empty:'整图全透明'}
const errorsOnly=ref(false),page=ref(0)
const count=100
const list=ref<HTMLElement>()
const issues=computed(()=>props.rows.filter(row=>row.error||row.issues?.length))
const visible=computed(()=>errorsOnly.value?issues.value:props.rows)
const current=computed(()=>visible.value.slice(page.value*count,(page.value+1)*count))
const check=computed(()=>props.tool==='check')
const selected=computed<string[]>(()=>props.options.columns??[])
const reportPath=computed<string>(()=>props.rows[0]?.report_path??'')
const reportName=computed(()=>reportPath.value.split(/[\\/]/).at(-1)!)
const badBounds=computed(()=>['width','height','kb'].some(k=>{
  const upper=props.options['max_'+k]
  return upper&&upper<props.options['min_'+k]
}))
watch(()=>props.rows,()=>{errorsOnly.value=false})
watch(visible,()=>{page.value=0})
watch(current,()=>list.value?.scrollTo(0,0))
function problems(row:any){
  return [row.error?diagnostic(row.error):'',...(row.issues??[]).map((v:string)=>t(v))].filter(Boolean).join(' · ')
}
function sortColumns(){
  props.options.columns=Object.keys(columns).filter(k=>selected.value.includes(k))
}
</script>

<template>
<fieldset v-if="panel==='settings'" class="stack inspection-settings" :disabled="busy">
  <template v-if="check">
    <b>{{ $t('尺寸与体积') }}</b>
    <small>{{ $t('始终检查可读性。数值为 0 时不限，按转正后的首帧核对。') }}</small>
    <div class="pair">
      <Field v-model="options.min_width" :label="$t('最小宽度')" unit="px" :max="999999"/>
      <Field v-model="options.max_width" :label="$t('最大宽度')" unit="px" :max="999999"/>
      <Field v-model="options.min_height" :label="$t('最小高度')" unit="px" :max="999999"/>
      <Field v-model="options.max_height" :label="$t('最大高度')" unit="px" :max="999999"/>
      <Field v-model="options.min_kb" :label="$t('最小体积')" unit="KiB" :max="99999999"/>
      <Field v-model="options.max_kb" :label="$t('最大体积')" unit="KiB" :max="99999999"/>
    </div>
    <small v-if="badBounds" class="error">{{ $t('质检上限不能小于下限') }}</small>
    <b>{{ $t('宽高比') }}</b>
    <div class="ratios">
      <Field v-model="options.ratio_w" :label="$t('比例宽')"/>
      <Field v-model="options.ratio_h" :label="$t('比例高')"/>
      <Field v-model="options.tolerance" :label="$t('允许偏差')" :max="100" unit="%"/>
    </div>
    <small v-if="!!options.ratio_w!==!!options.ratio_h" class="error">{{ $t('比例宽高须同时填写或均为零') }}</small>
    <label class="field">{{ $t('透明度要求') }}
      <select v-model="options.alpha">
        <option value="any">{{ $t('不限') }}</option>
        <option value="opaque">{{ $t('必须全不透明') }}</option>
        <option value="transparent">{{ $t('必须含透明像素和可见内容') }}</option>
        <option value="visible">{{ $t('不能整图全透明') }}</option>
      </select>
    </label>
    <b>{{ $t('允许的格式') }}</b>
    <small>{{ $t('不勾选时不限格式，按实际解码格式检查。') }}</small>
    <div class="formats">
      <label v-for="key in formats" :key="key"><input type="checkbox" v-model="options.formats" :value="key">{{ key.toUpperCase() }}</label>
    </div>
  </template>
  <template v-else>
    <label class="field">{{ $t('表格文件名') }}
      <span class="row"><input class="flex" v-model="options.basename" required maxlength="250" spellcheck="false"><small>.xlsx</small></span>
    </label>
    <small>{{ $t('遇同名自动加序号，保留已有表格。') }}</small>
    <div class="row spread">
      <b>{{ $t('导出列') }}</b>
      <button type="button" class="link" @click="options.columns=Object.keys(columns)">{{ $t('全选') }}</button>
    </div>
    <div class="pair">
      <label v-for="(name,key) in columns" :key="key">
        <input type="checkbox" v-model="options.columns" :value="key" @change="sortColumns">{{ $t(name) }}
      </label>
    </div>
    <small v-if="!selected.includes('name')&&!selected.includes('path')" class="error">{{ $t('请检查导出列，至少保留文件名或完整路径') }}</small>
    <small>{{ $t('同名图片需保留完整路径。缺失字段留空，宽高和 DPI 按转正后的首帧导出。') }}</small>
  </template>
</fieldset>

<div v-else-if="rows.length" class="inspection-results">
  <div v-if="!check&&reportPath" class="row report-path" :title="reportPath">
    <b>{{ reportName }}</b>
    <small class="trace"><bdi>{{ reportPath.slice(0,-reportName.length) }}</bdi></small>
  </div>
  <div class="row inspection-toolbar">
    <label><input type="checkbox" v-model="errorsOnly" :disabled="!issues.length">{{ $t('仅看异常') }} · {{ issues.length }} / {{ rows.length }}</label>
    <button v-if="issues.length" type="button" :disabled="busy" @click="emit('select',issues.map(r=>r.entry_id))">{{ $t('仅勾选异常') }}</button>
    <span class="flex"/>
    <template v-if="visible.length>count">
      <button type="button" class="icon" :aria-label="$t('上一页')" :disabled="!page" @click="page--"><ChevronLeft/></button>
      <span>{{ page+1 }} / {{ Math.ceil(visible.length/count) }}</span>
      <button type="button" class="icon" :aria-label="$t('下一页')" :disabled="(page+1)*count>=visible.length" @click="page++"><ChevronRight/></button>
    </template>
  </div>
  <div ref="list" class="inspection-scroll">
    <table v-if="check">
      <thead><tr>
        <th>{{ $t('文件名') }}</th><th>{{ $t('检查结果') }}</th><th>{{ $t('格式') }}</th>
        <th>{{ $t('像素尺寸') }}</th><th>{{ $t('体积 (B)') }}</th><th>{{ $t('透明度') }}</th>
      </tr></thead>
      <tbody><tr v-for="r in current" :key="r.entry_id">
        <td><button class="link" type="button" :title="r.path" @click="emit('focus',r.entry_id)">{{ r.name }}</button>
          <small class="trace" :title="r.path"><bdi>{{ r.path }}</bdi></small>
        </td>
        <td :class="r.error||r.issues.length?'error':'ok'">{{ problems(r)||$t('通过') }}</td>
        <td>{{ r.format }}</td>
        <td><span v-if="r.width">{{ r.width }} × {{ r.height }}</span></td>
        <td>{{ r.bytes }}</td><td>{{ r.alpha?$t(alpha[r.alpha]):'' }}</td>
      </tr></tbody>
    </table>
    <table v-else>
      <thead><tr>
        <th v-for="key in selected" :key="key">{{ $t(columns[key]) }}</th>
      </tr></thead>
      <tbody><tr v-for="r in current" :key="r.entry_id">
        <td v-for="key in selected" :key="key" :class="{textual:['title','description','keywords','copyright','author','error'].includes(key)}">
          <template v-if="key===selected[0]">
            <button class="link" type="button" :class="{error:r.error}" :title="r.path" @click="emit('focus',r.entry_id)">{{ r[key] }}</button>
            <small v-if="r.error&&!selected.includes('error')" class="error">{{ diagnostic(r.error) }}</small>
          </template>
          <span v-else-if="key==='path'" class="trace" :title="r.path"><bdi>{{ r.path }}</bdi></span>
          <span v-else-if="key==='error'" class="error">{{ diagnostic(r.error) }}</span>
          <span v-else>{{ r[key] }}</span>
        </td>
      </tr></tbody>
    </table>
  </div>
</div>
</template>

<style scoped>
.inspection-settings :deep(.value-box){max-width:none}
.inspection-settings b:not(:first-child){padding-top:4px}
.ratios,.formats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.inspection-results{min-height:0;height:100%;display:flex;flex-direction:column}
.report-path{flex:none;min-width:0;padding:8px 14px 0;user-select:text}
.report-path b{flex:none;max-width:65%;text-overflow:ellipsis;overflow:hidden;white-space:nowrap}
.trace{display:block;direction:rtl;text-align:left;text-overflow:ellipsis;overflow:hidden;white-space:nowrap}
td .trace{max-width:clamp(166px,20vw,260px)}
.inspection-toolbar{flex-wrap:wrap;padding:9px 14px;gap:10px;border-bottom:1px solid var(--border)}
.inspection-scroll{min-height:0;overflow:auto}
table{table-layout:auto;border-collapse:separate;border-spacing:0}
th,td{width:auto;vertical-align:top}
th{white-space:nowrap;z-index:1}
td{max-width:310px;white-space:pre-wrap;overflow-wrap:anywhere}
td.textual{min-width:118px}
td.textual span{display:block;max-height:10rem;overflow:auto}
th:first-child,td:first-child{position:sticky;left:0;max-width:clamp(160px,20vw,260px);min-width:152px;border-right:1px solid var(--border)}
th:first-child{z-index:2;width:auto}
td:first-child{background:var(--bg)}
th:last-child{width:auto}
td:nth-child(2){min-width:148px}
tr:hover td{background:var(--hover)}
td button.link{height:auto;max-width:100%;white-space:normal;overflow-wrap:anywhere;text-align:left}
td small{display:block;margin-top:3px}
</style>
