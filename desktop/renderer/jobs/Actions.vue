<script setup lang="ts">
import {Play,Square,LoaderCircle,RotateCcw,StepForward} from '@lucide/vue'
import {computed} from 'vue'
import {scope,policy,issue} from '../workspace/editor'
import ResourceMeters from '../workspace/ResourceMeters.vue'
import {mattingBusy} from '../workspace/mattingSession'
import {directory,folderOnly} from '../workspace/mode'
import {folderScope} from '../workspace/folders'
import {items,checked,filter,query} from '../workspace/materials'
import {start,running,summary,progressText,cancel,canResume,execute,stopping} from './run'
import {t} from '../i18n'
const scopeHint=computed(()=>{
 if(running.value||!items.value.length)return ''
 if(directory.value&&!policy.selected)return folderOnly.value?(query.value.trim()||filter.value!=='all'?t('包含本目录筛选外的素材'):''):t('全部素材包含其他目录')
 if(query.value.trim()||filter.value!=='all')return t(policy.selected?'包含筛选外已勾选的素材':'按全部素材处理，包含筛选外的图片')
 return !policy.selected&&checked.value.size&&checked.value.size<items.value.length?t('已勾选 {0} 张，当前仍处理全部素材',[checked.value.size]):''
})
const progress=computed(()=>stopping.value?t('正在取消…'):scopeHint.value||progressText.value)
const startLabel=computed(()=>t('开始处理 · {0}',[scope.value.length]))
const cancelLabel=computed(()=>t(stopping.value?'取消中':'取消处理'))
</script>
<template>
<footer class="actions">
 <fieldset class="row range" :disabled="running">
  <b>{{ $t("处理范围") }}</b>
  <label><input type="radio" name="scope" :checked="!policy.selected&&!folderOnly" @change="policy.selected=false;folderOnly=false">{{ $t("全部 {0}", [items.length]) }}</label>
  <label v-if="directory"><input type="radio" name="scope" :checked="!policy.selected&&folderOnly" @change="policy.selected=false;folderOnly=true">{{ $t("当前目录 {0}", [folderScope.length]) }}</label>
  <label><input type="radio" name="scope" :checked="policy.selected" @change="policy.selected=true;folderOnly=false">{{ $t("仅选中 {0}", [checked.size]) }}</label>
 </fieldset>
 <div class="progress">
  <div class="row spread"><span :class="{warning:scopeHint}" :title="progress">{{running||scopeHint?progress:summary.total?$t("上次任务"):$t("待处理 ")+scope.length+$t(" 张")}}</span>
   <span v-if="summary.total">{{summary.done}} / {{summary.total}}　<span class="ok">{{ $t("成功 {0}", [summary.ok]) }}</span>　<span :class="{error:summary.failed}">{{ $t("失败 {0}", [summary.failed]) }}</span>　<span v-if="summary.uncertain" class="warn">{{ $t("待核对 {0}", [summary.uncertain]) }}</span></span>
   <span v-else>0%</span>
  </div>
  <progress :value="summary.done" :max="summary.total||1" :aria-label="$t('本批处理进度')"/>
 </div>
 <div class="row run-controls">
  <button v-if="canResume&&summary.left" :disabled="mattingBusy" @click="execute('resume')" :title="$t('按原参数和原输出路径继续')"><StepForward/>{{ $t("续跑 {0}", [summary.left]) }}</button>
  <button v-if="canResume&&summary.failed" :disabled="mattingBusy" @click="execute('retry')" :title="$t('按原参数和原输出路径重试')"><RotateCcw/>{{ $t("重试失败 {0}", [summary.failed]) }}</button>
  <ResourceMeters/>
  <button v-if="running" class="icon cancel" :disabled="stopping" @click="cancel" :aria-label="cancelLabel" :title="cancelLabel">
   <LoaderCircle v-if="stopping" class="spin"/><Square v-else fill="currentColor"/>
  </button>
  <button v-else class="icon primary run" @click="start()" :disabled="!!issue" :aria-label="startLabel" :title="issue||startLabel">
   <Play :size="18" fill="currentColor"/>
  </button>
 </div>
</footer>
</template>
<style scoped>
.progress{min-width:0;max-width:540px}
.progress .row>span:last-child{overflow:hidden;text-overflow:ellipsis}
.run-controls{gap:14px}
.run-controls button.icon{width:52px;min-width:0;padding:0}
@media(max-width:1250px){
 .run-controls{gap:8px}
 .range{font-size:12px;gap:8px}
}
</style>
