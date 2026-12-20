<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {FolderOutput,ListChecks,TriangleAlert,ChevronDown,ChevronUp} from '@lucide/vue'
import {atSource,modes,planPolicy} from '../domain/plan'
import {fileOutput} from '../fileTools/session'
import {fileBusy} from './navigation'
import {full,join} from '../domain/catalog'
import {formatLabel} from '../domain/formats'
import FormatField from '../features/FormatField.vue'
import PathFields from './PathFields.vue'
import SourceList from '../shared/SourceList.vue'
import {current,items,reveal} from './materials'
import {drafts,feature,policy,targets,issue,planning,permissionNeeded,currentTarget,authorizeOutput,authorizeAssets,recalculate,refreshSource,stage} from './editor'
import {diagnostic,t as translate} from '../i18n'
import {running,start} from '../jobs/run'
import {popup} from '../shared/browser'
import Modal from '../shared/Modal.vue'
const changed=computed(()=>{
 const error=planning.value
 if(typeof error!=='string'||!error.includes('原图已修改'))return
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
const fileFolder=computed(()=>{
  if(!fileOutput.value)return ''
  const settings=planPolicy(policy,fileOutput.value)
  if(settings.mode==='copy')return translate(modes.copy)
  if(!settings.root_dir)return ''
  return settings.auto_subfolder?join(settings.root_dir,'PixelFlow_output'):settings.root_dir
})
const source=computed(()=>atSource(policy))
const overwrite=computed(()=>policy.mode==='overwrite'||(!source.value&&policy.replace))
const destination=computed(()=>policy.mode==='custom'?policy.custom.trim():translate(modes[policy.mode]))
async function browse(){
  const dir=await window.pixelHost.chooseOutput()
  if(dir){policy.custom=dir;recalculate()}
}
</script>
<template>
<section class="output pane">
 <header class="panel-head">
  <h2><button class="output-toggle quiet" :aria-expanded="!collapsed" :aria-controls="fileOutput?'output-fields output-target':'output-options output-fields output-target'"
    :aria-label="(collapsed?$t('展开输出设置'):$t('收起输出设置'))" @click="collapsed=!collapsed">
    <FolderOutput/>{{ $t("输出设置") }} <span><ChevronUp v-if="collapsed"/><ChevronDown v-else/>{{collapsed?$t("展开"):$t("收起")}}</span>
  </button></h2>
  <div v-if="collapsed&&fileOutput" class="output-summary">
   <span class="summary-dir" :title="fileFolder">{{fileFolder||$t('请填写输出目录')}}</span>
  </div>
  <div v-else-if="collapsed" class="output-summary" :title="issue||currentTarget?.path||destination">
   <b>{{$t(formatLabel(feature,drafts[feature]))}}</b>
   <span v-if="overwrite" class="warning">{{policy.mode==='overwrite'?$t("覆盖原图"):$t("覆盖同名")}}</span>
   <span v-if="issue" class="summary-issue error" role="status"><TriangleAlert/>{{issue}}</span>
   <span v-else-if="policy.mode!=='overwrite'" class="summary-dir">{{destination}}</span>
  </div>
  <div v-if="!fileOutput" id="output-options" v-show="!collapsed" class="row">
   <FormatField :label="$t('格式')" :feature="feature" :params="drafts[feature]" :disabled="running"/>
   <button class="quiet" @click="popup='plan'"><ListChecks/>{{ $t("输出清单") }}</button>
  </div>
 </header>
 <PathFields v-show="!collapsed" :policy="policy" :file="fileOutput" :disabled="running||fileBusy"
             :matting="!fileOutput&&feature==='transparent_image'&&drafts.transparent_image.enable_matting" @browse="browse"/>
 <div v-if="fileOutput" id="output-target" v-show="!collapsed" class="destination" :class="{danger:!fileFolder}" :title="fileFolder">
   <template v-if="fileFolder"><small>{{ $t('预计') }}</small>{{fileFolder}}</template>
   <span v-else>{{ $t('请填写输出目录') }}</span>
 </div>
 <div v-else id="output-target" v-show="!collapsed" class="destination" :class="{danger:issue}" :title="issue||currentTarget?.path">
   <span v-if="issue">{{issue}}
    <button v-if="permissionNeeded==='output'" class="link" @click="authorizeOutput">{{ $t("确认路径") }}</button>
    <button v-if="permissionNeeded==='assets'" class="link" @click="authorizeAssets">{{ $t("确认引用") }}</button>
    <button v-if="changed" class="link" :disabled="running" @click="refreshChanged">{{ $t("定位并刷新原图") }}</button>
   </span>
   <template v-else><small>{{ $t("预计") }}</small> {{currentTarget?.path||(current?$t("当前素材不在处理范围"):'—')}} <strong class="warning" v-if="currentTarget?.note">{{diagnostic(currentTarget.note)}}</strong></template>
 </div>
</section>
<Modal v-if="popup==='plan'||popup==='overwrite'" :title="(popup==='overwrite'?$t('覆盖前核对清单'):$t('输出清单 · ')+targets.length+$t(' 项'))">
 <p class="warning row" v-if="popup==='overwrite'||issue"><TriangleAlert/>{{issue||$t("已启用覆盖。请核对每一项的目标位置。")}}</p>
 <p>{{ $t("本批按顺序预留文件名。提交前将再次核对原图和目标文件。") }}</p>
 <div class="row" v-if="pages>1">
  <button :disabled="!page" @click="page--">{{ $t("上一页") }}</button> {{ $t("{0} / {1} 页 · 共 {2} 项", [page+1, pages, targets.length]) }} <button :disabled="page>=pages-1" @click="page++">{{ $t("下一页") }}</button>
 </div>
 <div ref="list" class="table-wrap">
  <table><thead><tr><th>#</th><th>{{ $t("源文件") }}</th><th>{{ $t("预计输出") }}</th><th>{{ $t("处理策略") }}</th></tr></thead>
   <tbody><tr v-for="t in pageRows" :key="t.item.id" :class="{conflict:t.conflict}">
    <td>{{t.order}}</td><td><SourceList v-if="t.sources" :names="t.sources"/><span v-else>{{full(t.item)}}</span></td><td>{{t.path}}<br v-if="t.extra">{{t.extra}}</td><td>{{diagnostic(t.note)||$t("正常")}}</td>
   </tr></tbody>
  </table>
 </div>
 <div class="end"><button @click="popup=''">{{ $t("返回工作区") }}</button><button v-if="popup==='overwrite'" @click="popup='';start(true)" class="primary">{{ $t("继续") }}</button></div>
</Modal>
</template>
