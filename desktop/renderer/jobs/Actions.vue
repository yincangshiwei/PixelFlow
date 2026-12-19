<script setup lang="ts">
import {Play,Square,RotateCcw,StepForward} from '@lucide/vue'
import {computed} from 'vue'
import {scope,policy,issue} from '../workspace/editor'
import {items,checked,filter,query} from '../workspace/materials'
import {start,running,summary,progressText,cancel,canResume,execute,stopping} from './run'
import {t} from '../i18n'
const scopeHint=computed(()=>{
 if(running.value||!items.value.length)return ''
 if(query.value.trim()||filter.value!=='all')return t(policy.selected?'包含筛选外已勾选的素材':'按全部素材处理，包含筛选外的图片')
 return !policy.selected&&checked.value.size&&checked.value.size<items.value.length?t('已勾选 {0} 张，当前仍处理全部素材',[checked.value.size]):''
})
const progress=computed(()=>stopping.value?t('正在取消…'):scopeHint.value||progressText.value)
</script>
<template>
<footer class="actions">
 <fieldset class="row range" :disabled="running">
  <b>{{ $t("处理范围") }}</b>
  <label><input type="radio" name="scope" :value="false" v-model="policy.selected">{{ $t("全部 {0}", [items.length]) }}</label>
  <label><input type="radio" name="scope" :value="true" v-model="policy.selected">{{ $t("仅选中 {0}", [checked.size]) }}</label>
 </fieldset>
 <div class="progress">
  <div class="row spread"><span :class="{warning:scopeHint}" :title="progress">{{running||scopeHint?progress:summary.total?$t("上次任务"):$t("待处理 ")+scope.length+$t(" 张")}}</span>
   <span v-if="summary.total">{{summary.done}} / {{summary.total}}　<span class="ok">{{ $t("成功 {0}", [summary.ok]) }}</span>　<span :class="{error:summary.failed}">{{ $t("失败 {0}", [summary.failed]) }}</span>　<span v-if="summary.uncertain" class="warn">{{ $t("待核对 {0}", [summary.uncertain]) }}</span></span>
   <span v-else>0%</span>
  </div>
  <progress :value="summary.done" :max="summary.total||1" :aria-label="$t('本批处理进度')"/>
 </div>
 <button v-if="running" class="cancel" :disabled="stopping" @click="cancel"><Square/>{{stopping?$t("取消中"):$t("取消处理")}}</button>
 <div v-else class="row">
  <button v-if="canResume&&summary.left" @click="execute('resume')" :title="$t('按原参数和原输出路径继续')"><StepForward/>{{ $t("续跑 {0}", [summary.left]) }}</button>
  <button v-if="canResume&&summary.failed" @click="execute('retry')" :title="$t('按原参数和原输出路径重试')"><RotateCcw/>{{ $t("重试失败 {0}", [summary.failed]) }}</button>
  <button class="primary run" @click="start()" :disabled="!!issue" :title="(issue||$t('按当前清单开始处理'))"><Play :size="17" fill="currentColor"/>{{ $t("开始处理 · {0}", [scope.length]) }}</button>
 </div>
</footer>
</template>
