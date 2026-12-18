<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {FolderOutput,ListChecks,TriangleAlert,ChevronDown,ChevronUp} from '@lucide/vue'
import {atSource,modes} from '../domain/plan'
import {full} from '../domain/catalog'
import {formatLabel} from '../domain/formats'
import FormatField from '../features/FormatField.vue'
import PathFields from './PathFields.vue'
import SourceList from '../shared/SourceList.vue'
import {current,items,reveal} from './materials'
import {drafts,feature,policy,targets,issue,currentTarget,authorizeOutput,authorizeAssets,recalculate,refreshSource,stage} from './editor'
import {running,start} from '../jobs/run'
import {popup} from '../shared/browser'
import Modal from '../shared/Modal.vue'
const changed=computed(()=>{
 const error=issue.value
 if(!error.includes('原图已修改'))return
 return items.value.find(item=>error.endsWith(' '+full(item)))
})
async function refreshChanged(){
 const item=changed.value
 if(!item||running.value)return
 stage.value='source'
 reveal(item.id)
 await refreshSource(item)
}
const collapsed=defineModel<boolean>('collapsed',{required:true})
const page=ref(0), list=ref<HTMLDivElement>()
const pageSize=100
const pages=computed(()=>Math.ceil(targets.value.length/pageSize))
const pageRows=computed(()=>targets.value.slice(page.value*pageSize,(page.value+1)*pageSize))
watch([popup,targets],()=>{page.value=0})
watch(page,()=>list.value?.scrollTo(0,0))
const source=computed(()=>atSource(policy))
const overwrite=computed(()=>policy.mode==='overwrite'||(!source.value&&policy.replace))
const destination=computed(()=>policy.mode==='custom'?policy.custom.trim():modes[policy.mode])
async function browse(){
  const dir=await window.pixelHost.chooseOutput()
  if(dir){policy.custom=dir;recalculate()}
}
</script>
<template>
<section class="output pane">
 <header class="panel-head">
  <h2><button class="output-toggle quiet" :aria-expanded="!collapsed" aria-controls="output-options output-fields output-target"
    :aria-label="collapsed?'展开输出设置':'收起输出设置'" @click="collapsed=!collapsed">
    <FolderOutput/>输出设置
    <span><ChevronUp v-if="collapsed"/><ChevronDown v-else/>{{collapsed?'展开':'收起'}}</span>
  </button></h2>
  <div v-if="collapsed" class="output-summary" :title="issue||currentTarget?.path||destination">
   <b>{{formatLabel(feature,drafts[feature])}}</b>
   <span v-if="overwrite" class="warning">{{policy.mode==='overwrite'?'覆盖原图':'覆盖同名'}}</span>
   <span v-if="issue" class="summary-issue error" role="status"><TriangleAlert/>{{issue}}</span>
   <span v-else-if="policy.mode!=='overwrite'" class="summary-dir">{{destination}}</span>
  </div>
  <div id="output-options" v-show="!collapsed" class="row">
   <FormatField label="格式" :feature="feature" :params="drafts[feature]" :disabled="running"/>
   <button class="quiet" @click="popup='plan'"><ListChecks/>输出清单</button>
  </div>
 </header>
 <PathFields v-show="!collapsed" :policy="policy" :disabled="running"
             :matting="feature==='transparent_image'&&drafts.transparent_image.enable_matting" @browse="browse"/>
 <div id="output-target" v-show="!collapsed" class="destination" :class="{danger:issue}" :title="issue||currentTarget?.path">
   <span v-if="issue">{{issue}} <button v-if="issue.includes('授权写入')" class="link" @click="authorizeOutput">确认路径</button><button v-if="issue.includes('授权读取')" class="link" @click="authorizeAssets">确认引用</button><button v-if="changed" class="link" :disabled="running" @click="refreshChanged">定位并刷新原图</button></span><template v-else><small>预计</small> {{currentTarget?.path||(current?'当前素材不在处理范围':'—')}} <strong class="warning" v-if="currentTarget?.note">{{currentTarget.note}}</strong></template>
 </div>
</section>
<Modal v-if="popup==='plan'||popup==='overwrite'" :title="popup==='overwrite'?'覆盖前核对清单':'输出清单 · '+targets.length+' 项'">
 <p class="warning row" v-if="popup==='overwrite'||issue"><TriangleAlert/>{{issue||'已启用覆盖。请核对每一项的目标位置。'}}</p>
 <p>本批按顺序预留文件名。提交前将再次核对原图和目标文件。</p>
 <div class="row" v-if="pages>1">
  <button :disabled="!page" @click="page--">上一页</button>
  {{page+1}} / {{pages}} 页 · 共 {{targets.length}} 项
  <button :disabled="page>=pages-1" @click="page++">下一页</button>
 </div>
 <div ref="list" class="table-wrap">
  <table><thead><tr><th>#</th><th>源文件</th><th>预计输出</th><th>处理策略</th></tr></thead>
   <tbody><tr v-for="t in pageRows" :key="t.item.id" :class="{conflict:t.conflict}">
    <td>{{t.order}}</td><td><SourceList v-if="t.sources" :names="t.sources"/><span v-else>{{full(t.item)}}</span></td><td>{{t.path}}<br v-if="t.extra">{{t.extra}}</td><td>{{t.note||'正常'}}</td>
   </tr></tbody>
  </table>
 </div>
 <div class="end"><button @click="popup=''">返回工作区</button><button v-if="popup==='overwrite'" @click="popup='';start(true)" class="primary">继续</button></div>
</Modal>
</template>
