<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {Check,Zap} from '@lucide/vue'
import {running} from '../jobs/run'
import {workflowRunning} from '../workflow/session'
import ActionMenu from '../shared/ActionMenu.vue'
import {popup} from '../shared/browser'
import {configure,operation,runtime,system} from './runtimeSettings'
import {t} from '../i18n'

const modes={
 off:{label:'关闭',note:'按顺序逐项处理图片和工作流节点。'},
 standard:{label:'标准加速',note:'单独启用任一步骤也能批量处理。组内上一步全部完成后，再进入下一步。'},
 high:{label:'高级加速',note:'处理上一批结果时，可同时为下一批抠图。抠图资源上限不变，其他任务可用更多 CPU 和内存。'}
}
const warning='建议关闭其他软件，处理期间尽量不要操作其他软件。'
type Level=typeof runtime.batchAcceleration
const levels:Level[]=['off','standard','high']
const modeLabel=(level:Level)=>t(modes[level].label,[],level==='off'?'switch':undefined)
const menu=ref<InstanceType<typeof ActionMenu>>()
const saving=ref(false)
const locked=computed(()=>!system.value||saving.value||!!operation.value||running.value||workflowRunning.value)
const title=computed(()=>t('批量加速 · {0}{1}',[modeLabel(runtime.batchAcceleration),
 running.value||workflowRunning.value||operation.value?t('（任务结束后可修改）'):'' ]))
const items=computed(()=>levels.map(level=>({
 label:modeLabel(level),checked:runtime.batchAcceleration===level,
 description:t(modes[level].note)+(level==='high'?t(warning):''),
 run:()=>choose(level)
})))
async function choose(level:Level){
 if(locked.value||level===runtime.batchAcceleration)return
 saving.value=true
 try{
  await configure({batchAcceleration:level},()=>{
   const note=t('批量加速 · {0} · 已保存',[modeLabel(level)])
   return level==='high'?t('{0}。{1}',[note,t(warning)]):note
  })
 }finally{saving.value=false}
}
watch([popup,locked],()=>{
 if(popup.value||locked.value)menu.value?.close(false)
})
</script>

<template>
 <button id="batchAcceleration" type="button" class="icon quiet batch-trigger" :aria-label="$t('批量加速')"
  :data-level="runtime.batchAcceleration" :title="title" :aria-description="title" :disabled="locked"
  aria-haspopup="menu" :aria-expanded="!!menu?.visible" @click="menu?.open($event)" @keydown.down.prevent="menu?.open($event)">
  <Zap :size="18" aria-hidden="true"/>
 </button>
 <ActionMenu ref="menu" :heading="$t('批量加速')" :items="items" translated>
  <template #item="{item,index}">
   <span class="batch-option" :data-level="levels[index]">
    <Zap :size="16" aria-hidden="true"/>
    <span><b>{{item.label}}</b><small>{{$t(modes[levels[index]].note)}}</small></span>
    <Check v-if="item.checked" :size="16" aria-hidden="true"/>
   </span>
  </template>
  <template #footer>
   <p class="batch-warning">{{ $t("使用高级加速时，{0}", [$t(warning)]) }}</p>
  </template>
 </ActionMenu>
</template>

<style scoped>
.batch-trigger,.batch-option{--green:#128058;--amber:#b96506}
[data-theme=dark] .batch-trigger,[data-theme=dark] .batch-option{--green:#55d99d;--amber:#ffc161}
[data-level=off] .lucide-zap{color:var(--muted)}
[data-level=standard] .lucide-zap{color:var(--green);fill:currentColor}
[data-level=high] .lucide-zap{color:var(--amber);fill:currentColor}
button.batch-trigger[data-level=high]{
 background:var(--warn-bg);border-color:color-mix(in srgb,var(--amber) 54%,var(--bg))
}
button.batch-trigger:not(:disabled):is(:hover,[aria-expanded=true]){
 background:var(--hover);border-color:var(--edge)
}
button.batch-trigger[data-level=high]:not(:disabled):is(:hover,[aria-expanded=true]){
 background:var(--warn-bg);border-color:var(--amber)
}
.batch-option{
 display:grid;grid-template-columns:18px 1fr 16px;align-items:start;gap:8px;
 width:min(275px,100vw - 64px);line-height:1.5
}
.batch-option svg{margin-top:2px}
.batch-option small{display:block;line-height:1.55;margin-top:2px;color:var(--secondary)}
.batch-warning{
 margin:4px 2px 2px;border-radius:5px;background:var(--warn-bg);
 color:var(--warn);font-size:12px;padding:7px 9px;width:min(291px,100vw - 48px)
}
</style>
