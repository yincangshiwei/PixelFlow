<script setup lang="ts">
import SourceList from '../shared/SourceList.vue'
import {computed} from 'vue'
import {ClipboardCheck,Copy,SlidersHorizontal,Columns2,FolderOutput} from '@lucide/vue'
import {catalog,full} from '../domain/catalog'
import {encodingSummary} from '../domain/encoding'
import {smartMattingNote} from '../domain/matting'
import {lastBatch,summary,running,detail} from './run'
import {stage,feature,mode,compare} from '../workspace/editor'
import {focused,focusedRow,completed,label} from '../workspace/gallery'
import {errors} from '../workspace/materials'
import {artifact,pageNumber,refreshVersion} from '../preview/request'
import {copy,inform,message} from '../shared/browser'
async function reveal(path:string){
 try{await window.pixelHost.reveal(path)}catch(error){inform(message(error))}
}
const info=computed(()=>focused.value&&lastBatch.value&&focusedRow.value?detail(lastBatch.value,focusedRow.value):'')
const mattingNote=computed(()=>smartMattingNote(focusedRow.value?.result?.details))
</script>
<template>
 <aside class="inspector pane result-info">
  <header class="panel-head"><h2><ClipboardCheck/>处理结果</h2><button @click="stage='draft'"><SlidersHorizontal/>返回调参</button></header>
  <div v-if="lastBatch&&summary.total" class="batch-notes">
   <section>
    <h2>批次 {{lastBatch.id}} · {{catalog[feature].name}}</h2>
    <p>第 {{lastBatch.round}} 轮 · {{running?'处理中':'本批共 '+summary.total+' 项'}} · {{lastBatch.policy}}</p>
    <div class="row stats"><span class="ok">成功 {{summary.ok}}</span><span :class="{error:summary.failed}">失败 {{summary.failed}}</span><span>未完成 {{summary.left}}</span></div>
   </section>
   <section v-if="focused&&focusedRow">
    <div class="row spread"><h2><FolderOutput/>第 {{focusedRow.order}} 项</h2><b :class="completed(focused)?'ok':'warning'">{{label(focused)}}</b></div>
    <p>来源</p>
    <SourceList v-if="focusedRow.sources" :names="focusedRow.sources" ordered/>
    <div v-else>{{full(focused)}}</div>
    <p>{{completed(focused)?'已提交文件':'计划路径'}}</p><div>{{focusedRow.path}}</div>
    <div v-if="focusedRow.result">
     <p>{{focusedRow.result.format.toUpperCase()}} · {{focusedRow.result.width}} × {{focusedRow.result.height}}</p>
     <p v-if="focusedRow.result.details?.bytes">{{encodingSummary(focusedRow.result.details)}}</p>
     <p v-if="mattingNote">{{mattingNote}}</p>
     <div class="row"><button @click="reveal(focusedRow.path)">显示文件</button><button @click="refreshVersion++">刷新结果</button></div>
     <div v-if="focusedRow.result.matting_version"><p>{{focusedRow.extra}}</p>
      <button @click="mode='single';artifact=artifact==='main'?'matting':'main'">{{artifact==='main'?'查看透明副本':'查看成片'}}</button>
     </div>
     <div v-if="focusedRow.result.pages" class="row">
       <button :disabled="pageNumber===0" @click="mode='single';pageNumber--">上页</button>
       {{pageNumber+1}} / {{focusedRow.result.pages}}
       <button :disabled="pageNumber>=focusedRow.result.pages-1" @click="mode='single';pageNumber++">下页</button>
     </div>
     <p class="warning" v-for="text in focusedRow.result.warnings" :key="text">{{text}}</p>
    </div>
    <span class="error" v-if="errors[focused.id]">{{errors[focused.id]}}</span>
    <div class="row"><button @click="copy(focusedRow.path)"><Copy/>复制路径</button>
     <button v-if="!compare" :disabled="!completed(focused)" @click="mode='single';compare=true"><Columns2/>与原图对比</button></div>
   </section>
   <section v-if="info"><h2>本批参数</h2><div>{{info}}</div></section>
   <section><p>从磁盘读取本功能最近一批已提交的文件。修改参数或移出素材后，仍可在这里核对原批次。</p></section>
  </div>
  <p class="empty" v-else>处理后可在此核对路径和批次参数</p>
 </aside>
</template>
