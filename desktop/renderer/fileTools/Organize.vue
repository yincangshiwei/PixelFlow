<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {ChevronLeft,ChevronRight} from '@lucide/vue'
import {diagnostic,t} from '../i18n'
import {showFile} from '../workspace/fileActions'
import type {FileToolRow} from '../../../contracts/responses.mts'
import RenameRules from './RenameRules.vue'

type Row=FileToolRow & {source:string,warning?:string,reverting?:boolean,attempted?:boolean}
const props=defineProps<{tool:string,panel:'settings'|'results',options:Record<string,any>,rows:Row[],busy:boolean}>()
const emit=defineEmits<{select:[ids:string[]],focus:[id:string]}>()
const rules={date:'拍摄日期',format:'实际格式',size:'像素尺寸',orientation:'横竖方向',filename:'文件名规则'}
const issuesOnly=ref(false)
const issues=computed(()=>props.rows.filter(r=>r.error||r.warning||r.cancelled))
const attempted=computed(()=>props.rows.some(r=>r.attempted||r.done||r.cancelled))
const unfinished=computed(()=>props.rows.filter(r=>!r.done))
const valid=computed(()=>props.rows.filter(r=>!r.error))
const visible=computed(()=>issuesOnly.value?issues.value:props.rows)
const page=ref(0)
const count=100
const list=ref<HTMLElement>()
const current=computed(()=>visible.value.slice(page.value*count,(page.value+1)*count))
watch(()=>props.rows,()=>{issuesOnly.value=false})
watch(visible,()=>{page.value=0})
watch(current,()=>list.value?.scrollTo(0,0))
function filename(path:string){return path.split(/[\\/]/).at(-1)}
function status(r:Row){
  if(r.error)return diagnostic(r.error)
  if(r.cancelled)return t('已取消')
  return [r.done?t('已完成'):t('待执行'),r.warning?diagnostic(r.warning):''].filter(Boolean).join(' · ')
}
</script>

<template>
<fieldset v-if="panel==='settings'" :disabled="busy" class="stack">
  <template v-if="tool==='rename'">
    <label><input type="checkbox" v-model="options.in_place">{{ $t('原地改名') }}</label>
    <small :class="{warning:options.in_place}">{{ options.in_place
      ?$t('将修改原文件名。撤销前请保留本批素材，不要移动文件或占用旧名。')
      :$t('另存副本，保留原文件和扩展名。') }}</small>
    <RenameRules :options="options"/>
  </template>
  <template v-else>
    <label class="spread">{{ $t('一级目录') }}
      <select :aria-label="$t('一级目录')" v-model="options.rule" @change="options.rule===options.secondary&&(options.secondary='')">
        <option v-for="(name,key) in rules" :key="key" :value="key">{{ $t(name) }}</option>
      </select>
    </label>
    <label class="spread">{{ $t('二级目录') }}
      <select :aria-label="$t('二级目录')" v-model="options.secondary">
        <option value="">{{ $t('不创建') }}</option>
        <option v-for="(name,key) in rules" :key="key" :value="key" :disabled="key===options.rule">{{ $t(name) }}</option>
      </select>
    </label>
    <template v-if="[options.rule,options.secondary].includes('filename')">
      <label class="field">{{ $t('文件名正则') }}<input v-model="options.pattern" required spellcheck="false"></label>
      <small>{{ $t('匹配不含扩展名的原主名。优先取第一组，没有分组时取匹配内容。') }}</small>
    </template>
    <small>{{ $t('按拍摄日期归档时读取 EXIF，尺寸和方向以转正后为准。缺少字段时归入「待整理」。') }}</small>
    <small>{{ $t('复制原文件，遇同名自动加序号。') }}</small>
  </template>
</fieldset>
<div v-else-if="rows.length" class="organize-results">
  <div class="row toolbar">
    <label><input type="checkbox" v-model="issuesOnly" :disabled="!issues.length">{{ $t('仅看需复核项') }} · {{ issues.length }}</label>
    <span v-if="rows[0].reverting&&unfinished.length" class="warn">{{ $t('解决冲突后，请再次点击「撤销原地改名」。') }}</span>
    <template v-else-if="attempted">
      <button type="button" v-if="unfinished.length" :disabled="busy" @click="emit('select',unfinished.map(r=>r.entry_id))">{{ $t('勾选未完成项') }}</button>
    </template>
    <template v-else-if="issues.length">
      <button type="button" :disabled="busy" @click="emit('select',issues.map(r=>r.entry_id))">{{ $t('勾选需复核项') }}</button>
      <button type="button" v-if="valid.length&&valid.length<rows.length" :disabled="busy" @click="emit('select',valid.map(r=>r.entry_id))">{{ $t('勾选可执行项') }}</button>
    </template>
    <span class="flex"/>
    <template v-if="visible.length>count">
      <button type="button" class="icon" :aria-label="$t('上一页')" @click="page--" :disabled="!page"><ChevronLeft/></button>
      <span>{{ page+1 }} / {{ Math.ceil(visible.length/count) }}</span>
      <button type="button" class="icon" :aria-label="$t('下一页')" @click="page++" :disabled="(page+1)*count>=visible.length"><ChevronRight/></button>
    </template>
  </div>
  <div ref="list" class="paths">
    <table>
      <thead><tr>
        <th>{{ $t('原文件') }}</th>
        <th>{{ tool==='archive'?$t('归档位置'):$t('新文件名') }}</th>
        <th>{{ $t('状态') }}</th>
      </tr></thead>
      <tbody>
        <tr v-for="row in current" :key="row.entry_id">
          <td><button class="link" type="button" @click="emit('focus',row.entry_id)">{{ filename(row.source) }}</button><small>{{ row.source }}</small></td>
          <td v-if="row.path">
            <button v-if="row.done" type="button" class="link" :title="$t('打开所在文件夹')" @click="showFile(row.path)">{{ filename(row.path) }}</button>
            <strong v-else>{{ filename(row.path) }}</strong>
            <small>{{ row.path }}</small>
          </td>
          <td v-else>—</td>
          <td :class="{error:row.error,warn:!row.error&&row.warning,ok:row.done&&!row.warning}">{{ status(row) }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</div>
</template>

<style scoped>
.organize-results{height:100%;min-height:0;display:flex;flex-direction:column}
.toolbar{padding:10px var(--pad);flex-wrap:wrap}
.paths{overflow:auto;flex:1}
table{width:100%;table-layout:fixed;border-spacing:0}
th,td{overflow-wrap:anywhere;vertical-align:top;text-align:left;padding:10px var(--pad);border-bottom:1px solid var(--border)}
th{position:sticky;top:0;background:var(--soft)}
th:first-child{width:36%}
th:last-child{width:25%}
td small{display:block;margin-top:4px}
td .link{white-space:normal;text-align:left;overflow-wrap:anywhere;max-width:100%}
tbody tr:hover{background:var(--hover)}
</style>
