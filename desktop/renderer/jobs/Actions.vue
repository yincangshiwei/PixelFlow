<script setup lang="ts">
import {Play,Square,RotateCcw,StepForward} from '@lucide/vue'
import {computed} from 'vue'
import {scope,policy,issue} from '../workspace/editor'
import {items,checked,filter,query} from '../workspace/materials'
import {start,running,summary,progressText,cancel,canResume,execute,stopping} from './run'
const scopeHint=computed(()=>{
 if(running.value||!items.value.length)return ''
 if(query.value.trim()||filter.value!=='all')return policy.selected?'包含筛选外已勾选的素材':'按全部素材处理，包含筛选外的图片'
 return !policy.selected&&checked.value.size&&checked.value.size<items.value.length?'已勾选 '+checked.value.size+' 张，当前仍处理全部素材':''
})
</script>
<template>
<footer class="actions">
 <fieldset class="row range" :disabled="running">
  <b>处理范围</b>
  <label><input type="radio" name="scope" :value="false" v-model="policy.selected">全部 {{items.length}}</label>
  <label><input type="radio" name="scope" :value="true" v-model="policy.selected">仅选中 {{checked.size}}</label>
 </fieldset>
 <div class="progress">
  <div class="row spread"><span :class="{warning:scopeHint}" :title="scopeHint||progressText">{{scopeHint|| (running?progressText:summary.total?'上次任务':'待处理 '+scope.length+' 张')}}</span>
   <span v-if="summary.total">{{summary.done}} / {{summary.total}}　<span class="ok">成功 {{summary.ok}}</span>　<span :class="{error:summary.failed}">失败 {{summary.failed}}</span>　<span v-if="summary.uncertain" class="warn">待核对 {{summary.uncertain}}</span></span>
   <span v-else>0%</span>
  </div>
  <progress :value="summary.done" :max="summary.total||1" aria-label="本批处理进度"/>
 </div>
 <button v-if="running" class="cancel" :disabled="stopping" @click="cancel"><Square/>{{stopping?'取消中':'取消处理'}}</button>
 <div v-else class="row">
  <button v-if="canResume&&summary.left" @click="execute('resume')" title="按原参数和原输出路径继续"><StepForward/>续跑 {{summary.left}}</button>
  <button v-if="canResume&&summary.failed" @click="execute('retry')" title="按原参数和原输出路径重试"><RotateCcw/>重试失败 {{summary.failed}}</button>
  <button class="primary run" @click="start()" :disabled="!!issue" :title="issue||'按当前清单开始处理'"><Play :size="17" fill="currentColor"/>开始处理 · {{scope.length}}</button>
 </div>
</footer>
</template>
