<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {ChevronLeft,ChevronRight} from '@lucide/vue'
import {t,diagnostic} from '../i18n'
import {dim,full} from '../domain/catalog'
import {itemById} from '../workspace/materials'
import Asset from '../preview/Asset.vue'
import Field from '../shared/ValueField.vue'
import {comparisons,type Match} from './dedupe'

const props=defineProps<{tool:string,panel:'settings'|'results',options:Record<string,any>,rows:Match[],busy:boolean}>()
const emit=defineEmits<{select:[ids:string[]],focus:[id:string]}>()
const groups=computed(()=>comparisons(props.rows))
const errors=computed(()=>props.rows.filter(r=>r.error))
const bytesOnly=computed(()=>props.rows.filter(r=>r.bytes_only).length)
const groupIndex=ref(0),pairIndex=ref(0),errorLimit=ref(30)
const group=computed(()=>groups.value[groupIndex.value])
const pair=computed(()=>group.value?.pairs[pairIndex.value]?.map(row=>({row,item:itemById(row.entry_id)})))
const kept=ref(new Set<string>())
const groupCount=computed(()=>group.value?.members.filter(r=>kept.value.has(r.entry_id)).length)
watch(()=>props.rows,rows=>{
  if(props.panel!=='results')return
  kept.value=new Set(rows.filter(r=>r.keep).map(r=>r.entry_id))
  groupIndex.value=pairIndex.value=0
  errorLimit.value=30
},{immediate:true})
watch(groupIndex,()=>{pairIndex.value=0})
function only(id:string){
  for(const row of group.value.members)kept.value.delete(row.entry_id)
  kept.value.add(id)
}
function keepGroup(){
  for(const row of group.value.members)kept.value.add(row.entry_id)
}
function apply(){
  emit('select',props.rows.filter(row=>kept.value.has(row.entry_id)).map(row=>row.entry_id))
}
function label(row:Match){
  if(row.match==='file')return t('完全相同')
  if(row.match==='pixels')return t('画面相同')
  if(row.match==='similar')return t('近似图 · {0}%',[row.similarity])
  return t('推荐保留')
}
function path(id:string){
  const item=itemById(id)
  return item?full(item):id
}
</script>

<template>
 <fieldset v-if="panel==='settings'" class="stack" :disabled="busy">
  <b>{{ $t('文件与画面') }}</b>
  <p>{{ $t('跨目录查找完全相同的文件，以及画面相同的不同文件。') }}</p>
  <label class="spread"><b>{{ $t('查找近似图') }}</b><input v-model="options.similar" type="checkbox" role="switch"></label>
  <template v-if="options.similar">
   <Field :label="$t('相似度阈值')" v-model="options.threshold" :min="85" :max="99" unit="%"/>
   <small>{{ $t('阈值越高，候选越少。近似图默认都保留，请核对文字和局部差异。') }}</small>
  </template>
  <p>{{ $t('应用后仅更改本批勾选，磁盘原图不变。') }}</p>
 </fieldset>
 <div v-else class="dedupe stack">
  <div class="row spread">
   <b>{{ $t('共 {0} 组 · 保留 {1}/{2} 张',[groups.length,kept.size,rows.length]) }}</b>
   <button type="button" class="primary apply-keep" :disabled="busy||!kept.size" @click="apply">{{ $t('应用保留选择') }}</button>
  </div>
  <small v-if="bytesOnly">{{ $t('{0} 张多帧、RAW 等特殊图片仅按文件内容查重。',[bytesOnly]) }}</small>
  <details v-if="errors.length" class="warning">
   <summary>{{ $t('无法比较 {0} 张，已保留',[errors.length]) }}</summary>
   <div v-for="row of errors.slice(0,errorLimit)" :key="row.entry_id" class="problem">
    <b>{{ path(row.entry_id) }}</b>
    <div>{{ diagnostic(row.error) }}</div>
   </div>
   <button v-if="errors.length>errorLimit" type="button" @click="errorLimit+=30">{{ $t('显示更多') }}</button>
  </details>
  <template v-if="group&&pair">
   <div class="row spread">
    <div class="row">
     <button type="button" class="icon" :aria-label="$t('上一组')" :disabled="!groupIndex" @click="groupIndex--"><ChevronLeft/></button>
     <b>{{ $t('第 {0}/{1} 组',[groupIndex+1,groups.length]) }}</b>
     <button type="button" class="icon" :aria-label="$t('下一组')" :disabled="groupIndex===groups.length-1" @click="groupIndex++"><ChevronRight/></button>
    </div>
    <div v-if="group.pairs.length>1" class="row">
     <button type="button" class="icon" :aria-label="$t('上一对')" :disabled="!pairIndex" @click="pairIndex--"><ChevronLeft/></button>
     <span>{{ $t('第 {0}/{1} 对',[pairIndex+1,group.pairs.length]) }}</span>
     <button type="button" class="icon" :aria-label="$t('下一对')" :disabled="pairIndex===group.pairs.length-1" @click="pairIndex++"><ChevronRight/></button>
    </div>
   </div>
   <div class="pair">
    <article v-for="{row,item} in pair" :key="row.entry_id" class="stack" :class="{keeping:kept.has(row.entry_id)}">
     <div class="row spread">
      <b :class="row.match==='similar'?'warn':'accent-text'">{{ label(row) }}</b>
      <label><input type="checkbox" v-model="kept" :value="row.entry_id" :aria-label="$t('保留 {0}',[path(row.entry_id)])"
        :disabled="busy||groupCount===1&&kept.has(row.entry_id)">{{ $t('保留') }}</label>
     </div>
     <div class="sample"><Asset v-if="item" :item="item"/></div>
     <div class="identity" :title="path(row.entry_id)">
      <b>{{ item?.name }}</b>
      <small>{{ item?.dir }}</small>
     </div>
     <div class="row">
      <span>{{ dim(row.width,row.height) }}</span>
      <small v-if="!row.bytes_only">{{ $t('清晰度 {0}',[row.clarity]) }}</small>
     </div>
     <small v-if="row.reason">{{ row.reason==='quality'?$t('分辨率与清晰度综合得分最高'):$t('同一画面，优先保留先导入的图片') }}</small>
     <div class="row spread actions">
      <button type="button" class="link" @click="emit('focus',row.entry_id)">{{ $t('查看原图') }}</button>
      <button type="button" class="keep-only" :disabled="busy" @click="only(row.entry_id)">{{ $t('本组只留这张') }}</button>
     </div>
    </article>
   </div>
   <div class="row spread">
    <small>{{ $t('本组保留 {0}/{1} 张，至少保留一张。',[groupCount,group.members.length]) }}</small>
    <button type="button" class="quiet" :disabled="busy" @click="keepGroup">{{ $t('保留整组') }}</button>
   </div>
  </template>
  <p v-else>{{ $t('没有找到可比较的重复组。') }}</p>
 </div>
</template>

<style scoped>
.dedupe{container-type:inline-size;padding:var(--pad);min-width:0;height:100%;overflow:auto}
.dedupe>*{flex-shrink:0}
.dedupe .row{flex-wrap:wrap}
.dedupe article{padding:10px;border:1px solid var(--edge);border-radius:9px;background:var(--bg)}
.dedupe .keeping{border-color:var(--accent)}
.sample{display:flex;background:var(--stage);height:clamp(128px,min(35cqw,32vh),340px);border-radius:6px;overflow:hidden}
.identity{user-select:text}
.identity>*{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.actions{margin-top:auto}
.problem{overflow-wrap:anywhere;user-select:text;padding:6px 0}
.dedupe summary{cursor:pointer}
.dedupe button:not(.icon){white-space:normal;height:auto;min-height:var(--control)}
</style>
