<script setup lang="ts">
import SourceList from '../shared/SourceList.vue'
import {computed} from 'vue'
import {ClipboardCheck,Copy,SlidersHorizontal,Columns2,FolderOutput} from '@lucide/vue'
import {catalog,full} from '../domain/catalog'
import {encodingSummary} from '../domain/encoding'
import {smartMattingNote} from '../domain/matting'
import {lastBatch,summary,running,detail,selectOverLimit} from './run'
import {stage,feature,mode,compare} from '../workspace/editor'
import {focused,focusedRow,completed,label,viewDirectory as directory} from '../workspace/gallery'
import {errors,overLimit,filter,query} from '../workspace/materials'
import {artifact,pageNumber} from '../preview/request'
import {refreshVersion} from '../workspace/resultPreviews'
import {copy,inform,message} from '../shared/browser'
import {diagnostic,t} from '../i18n'
async function reveal(path:string){
 try{await window.pixelHost.reveal(path)}catch(error){inform(message(error))}
}
const info=computed(()=>focused.value&&lastBatch.value&&focusedRow.value?detail(lastBatch.value,focusedRow.value,t):'')
const mattingNote=computed(()=>smartMattingNote(focusedRow.value?.result?.details))
const oversized=computed(()=>lastBatch.value?.rows.filter(row=>overLimit.has(row.item.id)).length??0)
</script>
<template>
 <aside class="inspector pane result-info">
  <header class="panel-head"><h2><ClipboardCheck/>{{ $t("处理结果") }}</h2><button @click="stage='source'"><SlidersHorizontal/>{{ $t("返回调参") }}</button></header>
  <div v-if="lastBatch&&summary.total" class="batch-notes">
   <section>
    <h2>{{ $t("批次 {0} · {1}", [lastBatch.id, $t(catalog[feature].name)]) }}</h2>
    <p>{{ $t("第 {0} 轮 · {1} · {2}", [lastBatch.round, running?$t("处理中"):$t("本批共 {0} 项",[summary.total]), $t(lastBatch.policy)]) }}</p>
    <div class="row stats"><span class="ok">{{ $t("成功 {0}", [summary.ok]) }}</span><span :class="{error:summary.failed}">{{ $t("失败 {0}", [summary.failed]) }}</span><span>{{ $t("未完成 {0}", [summary.left]) }}</span></div>
    <div v-if="overLimit.size" class="row wrap">
     <button class="warning" :aria-pressed="filter==='overLimit'" @click="query='';directory='';filter=filter==='overLimit'?'all':'overLimit'">{{ $t("压缩超限 {0}",[oversized]) }}</button>
     <button :disabled="running" @click="selectOverLimit">{{ $t("选中超限原图并调参") }}</button>
    </div>
   </section>
   <section v-if="focused&&focusedRow">
    <div class="row spread"><h2><FolderOutput/>{{ $t("第 {0} 项", [focusedRow.order]) }}</h2><b :class="completed(focused)?'ok':'warning'">{{$t(label(focused))}}</b></div>
    <p>{{ $t("来源") }}</p>
    <SourceList v-if="focusedRow.sources" :names="focusedRow.sources" ordered/>
    <div v-else>{{full(focused)}}</div>
    <p>{{completed(focused)?$t("已提交文件"):$t("计划路径")}}</p><div>{{focusedRow.path}}</div>
    <div v-if="focusedRow.result">
     <p>{{focusedRow.result.format.toUpperCase()}} · {{focusedRow.result.width}} × {{focusedRow.result.height}}</p>
     <p v-if="focusedRow.result.details?.bytes">{{encodingSummary(focusedRow.result.details,$t)}}</p>
     <p v-if="mattingNote">{{diagnostic(mattingNote)}}</p>
     <div class="row"><button @click="reveal(focusedRow.path)">{{ $t("显示文件") }}</button><button @click="refreshVersion++">{{ $t("刷新结果") }}</button></div>
     <div v-if="focusedRow.result.matting_version"><p>{{focusedRow.extra}}</p>
      <button @click="mode='single';artifact=artifact==='main'?'matting':'main'">{{artifact==='main'?$t("查看透明副本"):$t("查看成片")}}</button>
     </div>
     <div v-if="focusedRow.result.pages" class="row">
       <button :disabled="pageNumber===0" @click="mode='single';pageNumber--">{{ $t("上页") }}</button>
       {{pageNumber+1}} / {{focusedRow.result.pages}}
       <button :disabled="pageNumber>=focusedRow.result.pages-1" @click="mode='single';pageNumber++">{{ $t("下页") }}</button>
     </div>
     <p class="warning" v-for="text in focusedRow.result.warnings" :key="text">{{diagnostic(text)}}</p>
    </div>
    <span class="error" v-if="errors[focused.id]">{{diagnostic(errors[focused.id])}}</span>
    <div class="row"><button @click="copy(focusedRow.path)"><Copy/>{{ $t("复制路径") }}</button>
     <button v-if="!compare" :disabled="!completed(focused)" @click="mode='single';compare=true"><Columns2/>{{ $t("与原图对比") }}</button></div>
   </section>
   <section v-if="info"><h2>{{ $t("本批参数") }}</h2><div>{{info}}</div></section>
   <section><p>{{ $t("从磁盘读取本功能最近一批已提交的文件。修改参数或移出素材后，仍可在这里核对原批次。") }}</p></section>
  </div>
  <p class="empty" v-else>{{ $t("处理后可在此核对路径和批次参数") }}</p>
 </aside>
</template>
