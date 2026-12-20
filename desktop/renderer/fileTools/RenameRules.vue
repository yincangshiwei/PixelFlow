<script setup lang="ts">
import {computed,nextTick,ref,watchEffect} from 'vue'
import {separatorError} from './organize'
import {t} from '../i18n'
import Field from '../shared/ValueField.vue'
import {selectFile} from '../workspace/layerAssets'

const {options:p}=defineProps<{options:Record<string,any>}>()
const templateInput=ref<HTMLInputElement>()
const tokens={name:'处理后主名',original:'原主名',folder:'所在目录',prefix:'文件名前缀',n:'序号',excel:'Excel 数据'}
const useNumbers=computed(()=>p.template.includes('{n}'))
const separator=ref<HTMLInputElement>()
const invalidSeparator=computed(()=>separatorError(p.prefix_separator))
watchEffect(()=>separator.value?.setCustomValidity(invalidSeparator.value?t(invalidSeparator.value):''))
const usePrefix=computed(()=>p.template.includes('{prefix}')||p.template.includes('{sku}')||useNumbers.value&&p.group==='prefix')
const useExcel=computed(()=>p.template.includes('{excel}'))

async function insertField(name:string){
  const field=templateInput.value
  if(!field)return
  const token='{'+name+'}'
  const index=field.selectionStart??p.template.length
  p.template=p.template.slice(0,index)+token+p.template.slice(field.selectionEnd??index)
  await nextTick()
  field.focus()
  field.setSelectionRange(index+token.length,index+token.length)
}
</script>

<template>
<div class="rename-rules stack">
  <label class="field"><b>{{ $t('命名模板') }}</b>
    <input ref="templateInput" v-model="p.template" :aria-label="$t('命名模板')" required spellcheck="false">
  </label>
  <div class="row tokens">
    <button v-for="(label,key) in tokens" :key="key" type="button"
      :title="'{'+key+'}'" @click="insertField(key)">{{ $t(label) }}</button>
  </div>
  <div class="row examples">
    <button type="button" class="link" @click="p.template='{name}'">{{ $t('仅编辑主名') }}</button>
    <button type="button" class="link" @click="p.template='{prefix}_{n}';p.group='prefix'">{{ $t('按前缀分组编号') }}</button>
    <button type="button" class="link" @click="p.template='{excel}'">{{ $t('按表格改名') }}</button>
  </div>
  <small>{{ $t('无需填写扩展名。') }}</small>
  <template v-if="usePrefix||invalidSeparator">
    <b>{{ $t('提取文件名前缀') }}</b>
    <div class="pair">
      <label class="field">{{ $t('分隔符') }}
        <input ref="separator" type="text" :aria-invalid="!!invalidSeparator" :aria-label="$t('分隔符')" :placeholder="$t('自动')" v-model="p.prefix_separator" spellcheck="false">
      </label>
      <Field :label="$t('提取位置')" :min="1" :max="255" v-model="p.prefix_part"/>
    </div>
    <small v-if="invalidSeparator" class="error">{{ $t(invalidSeparator) }}</small>
    <small v-else>{{ $t('分隔符留空时按空白、短横线或下划线分段。提取位置从 1 开始，空段也计数。') }}</small>
  </template>
  <template v-if="useExcel">
    <b>{{ $t('Excel 映射') }}</b>
    <div class="row">
      <input class="flex" v-model="p.excel_file" :aria-label="$t('Excel 文件路径')" :placeholder="$t('Excel 文件路径')" required>
      <input ref="picker" type="file" hidden accept=".xlsx,.xlsm" @change="selectFile($event,path=>{p.excel_file=path})">
      <button type="button" @click="($refs.picker as HTMLInputElement).click()">{{ $t('浏览') }}</button>
    </div>
    <div class="excel-columns">
      <Field :label="$t('匹配列')" :min="1" :max="100" v-model="p.match_column"/>
      <Field :label="$t('数据列')" :min="1" :max="100" v-model="p.data_column"/>
      <Field :label="$t('起始行')" :min="1" :max="99999" v-model="p.excel_row_start"/>
    </div>
    <small>{{ $t('按原路径、文件名或主名匹配。跨目录同名请填完整路径，数据列填新主名。') }}</small>
  </template>
  <template v-if="useNumbers">
    <label class="spread">{{ $t('重新编号') }}
      <select :aria-label="$t('重新编号')" v-model="p.group">
        <option value="all">{{ $t('整批连续') }}</option>
        <option value="folder">{{ $t('按目录') }}</option>
        <option value="prefix">{{ $t('按文件名前缀') }}</option>
      </select>
    </label>
    <div class="pair">
      <Field :label="$t('起始序号')" v-model="p.start"/>
      <Field :label="$t('补零位数')" :min="1" :max="8" v-model="p.digits"/>
    </div>
  </template>
  <template v-if="p.template.includes('{name}')">
    <b>{{ $t('编辑主名') }}</b>
    <div class="pair">
      <Field :label="$t('起始位置')" :max="255" v-model="p.position"/>
      <Field :label="$t('删除字符数')" :max="255" v-model="p.delete"/>
    </div>
    <label>{{ $t('插入文字') }}<input class="flex" v-model="p.insert" :placeholder="$t('可留空')"></label>
    <small>{{ $t('从 0 开始，先删除再插入，超出长度时插在末尾。') }}</small>
    <label>{{ $t('正则查找') }}<input class="flex" v-model="p.pattern" :placeholder="$t('可留空')" spellcheck="false"></label>
    <label v-if="p.pattern">{{ $t('替换为') }}<input class="flex" v-model="p.replacement" :placeholder="$t('留空即删除匹配内容')" spellcheck="false"></label>
  </template>
</div>
</template>

<style scoped>
.rename-rules{min-width:0;max-width:100%}
.rename-rules>b{padding-top:var(--gap);border-top:1px solid var(--border)}
.tokens,.examples{flex-wrap:wrap;gap:6px}
.tokens button{height:26px;font-size:12px}
.examples button{font-size:12px}
.excel-columns{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
</style>
