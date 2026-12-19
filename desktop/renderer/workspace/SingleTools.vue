<script setup lang="ts">
import {ArrowLeft,Undo2,Redo2,Columns2,History} from '@lucide/vue'
import {catalog} from '../domain/catalog'
import {singleBusy} from './mode'
import {compare} from './editor'
import {canRedo,canUndo,undoEdit,redoEdit,leaveEdit,editHistory,historyIndex,historyTo,pendingEdit} from './single'
</script>
<template>
 <fieldset class="row single-tools" :disabled="singleBusy">
  <button class="quiet" @click="leaveEdit"><ArrowLeft/>{{$t('返回预览')}}</button>
  <button class="icon quiet" :title="$t('撤销')" :aria-label="$t('撤销')" @click="undoEdit" :disabled="!canUndo"><Undo2/></button>
  <button class="icon quiet" :title="$t('重做')" :aria-label="$t('重做')" @click="redoEdit" :disabled="!canRedo"><Redo2/></button>
  <label class="row history"><History/><select :value="pendingEdit?-1:historyIndex" :aria-label="$t('编辑历史')" @change="historyTo(Number(($event.target as HTMLSelectElement).value))">
    <option v-if="pendingEdit" :value="-1" disabled>{{$t('当前调整')}}</option>
    <option :value="0">{{$t('原图')}}</option>
    <option v-for="(step,i) in editHistory" :value="i+1" :key="step.edit_id">{{i+1}} · {{$t(catalog[step.tool].name)}} · {{step.width}} × {{step.height}}</option>
  </select></label>
  <button :aria-pressed="compare" @click="compare=!compare"><Columns2/>{{$t('对比')}}</button>
 </fieldset>
</template>
<style scoped>
.single-tools{padding:8px 12px;border-bottom:1px solid var(--border);flex:none;gap:5px}
.history{flex:1;min-width:0;gap:5px}
.history select{min-width:0;max-width:240px;flex:1;text-overflow:ellipsis}
@container(max-width:495px){.single-tools{padding:6px;gap:1px}.history svg{display:none}.single-tools button{padding-inline:6px}}
</style>
