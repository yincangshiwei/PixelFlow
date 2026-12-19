<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount} from 'vue'
import {Pencil,Save,Check,LoaderCircle} from '@lucide/vue'
import {feature,drafts,authorizeAssets} from './editor'
import {focused} from './gallery'
import {unsaved,singleBusy,editingSingle,singleTrial} from './mode'
import {enterEdit,applySingle,cancelEffect,showingEffect,previewingDefaults,canUseDefaults,useDefaultEffect,
 singleKey,singleError,editProblem,saveCopyOnly,saveRequest,chooseSaveVersion} from './single'
import {t} from '../i18n'
import {popup} from '../shared/browser'
import {catalog} from '../domain/catalog'
import Modal from '../shared/Modal.vue'
import FormatField from '../features/FormatField.vue'
import ResourceMeters from './ResourceMeters.vue'
import {resources} from './layerAssets'
const copyRequest=computed(()=>saveRequest.value==='copy'||saveCopyOnly.value)
const trialName=computed(()=>t(singleTrial.value==='matting'?'AI 抠图':catalog[feature.value].name))
const summary=computed(()=>{
 if(singleError.value||editProblem.value)return singleError.value||editProblem.value
 const dirty=focused.value&&unsaved.has(focused.value.id)
 if(previewingDefaults.value)return dirty?t('临时预览')+' · '+t('已应用的步骤尚未保存'):t('临时预览 · 可直接切换工具')
 if(singleTrial.value==='matting-off'&&!canUseDefaults.value&&!dirty)return t('开启 AI 抠图后加载模型并预览')
 if(saveCopyOnly.value)return t('原图受保护或格式不同，请另存为')
 return dirty?t('未保存'):focused.value?.name
})
onMounted(()=>window.addEventListener('keydown',singleKey))
onBeforeUnmount(()=>window.removeEventListener('keydown',singleKey))
</script>
<template>
 <footer class="actions single-actions">
  <template v-if="editingSingle">
   <FormatField :label="$t('格式')" :feature="feature" :params="drafts[feature]" :disabled="singleBusy"/>
   <div v-if="showingEffect" class="row controls">
    <button :disabled="!!editProblem" @click="applySingle('apply')"><LoaderCircle v-if="singleBusy" class="spin"/><Check v-else/>{{$t('应用')}}</button>
    <button class="quiet" :disabled="singleBusy" @click="cancelEffect">{{previewingDefaults?$t('取消预览'):$t('取消调整')}}</button>
   </div>
   <button v-else-if="canUseDefaults" :disabled="!!editProblem" @click="useDefaultEffect">{{singleTrial==='matting-off'?$t('预览抠图效果'):$t('预览默认效果')}}</button>
   <span class="summary" role="status" :class="{error:singleError||editProblem}" :title="summary">{{summary}}</span>
   <button v-if="resources(feature,drafts).length" class="link" @click="authorizeAssets">{{$t('确认引用')}}</button>
   <ResourceMeters/>
   <fieldset class="row controls" :disabled="!!editProblem">
    <button :class="{primary:saveCopyOnly}" @click="applySingle('copy')" title="Ctrl+Shift+S">{{$t('另存为')}}</button>
    <button v-if="!saveCopyOnly" class="primary" @click="applySingle('save')" title="Ctrl+S"><Save/>{{$t('保存')}}</button>
    <button @click="applySingle('next')" title="Ctrl+Enter">{{saveCopyOnly?$t('另存并下一张'):$t('保存并下一张')}}</button>
   </fieldset>
  </template>
  <template v-else>
   <span class="summary">{{focused?.name}}　<span class="muted">{{$t('单击看图，双击编辑')}} · {{$t('右键管理文件')}}</span></span>
   <ResourceMeters/>
   <button class="primary" @click="focused&&enterEdit(focused)" :disabled="!focused"><Pencil/>{{$t('编辑图片')}}</button>
  </template>
 </footer>
 <Modal v-if="popup==='single-save'" small :title="copyRequest?$t('另存哪个版本？'):$t('保存哪个版本？')">
  <p>{{$t('正在试看「{0}」的默认效果。当前图片只包含已应用的步骤。',[trialName])}}</p>
  <p v-if="saveRequest==='next'" class="muted">{{$t('保存成功后将打开下一张图片。')}}</p>
  <div class="end save-choice">
   <button autofocus class="quiet" @click="popup=''">{{$t('取消')}}</button>
   <button @click="chooseSaveVersion(false)">{{copyRequest?$t('另存当前图片'):$t('保存当前图片')}}</button>
   <button class="primary" :disabled="!!editProblem" @click="chooseSaveVersion(true)">{{copyRequest?$t('应用预览并另存'):$t('应用预览并保存')}}</button>
  </div>
 </Modal>
</template>
<style scoped>
.single-actions{grid-row:4;gap:14px;border-top:1px solid var(--border)}
.summary{flex:1;white-space:nowrap;min-width:0;overflow:hidden;text-overflow:ellipsis}
.controls{gap:6px}
.save-choice{flex-wrap:wrap}.save-choice .quiet{margin-right:auto}
@media(max-width:1150px){.single-actions{gap:7px;padding-inline:9px}.controls button{padding-inline:7px}}
</style>
