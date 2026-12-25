<script setup lang="ts">
import {filePage} from './navigation'
import {diagnostic} from '../i18n'
import {Eraser,FolderTree,RefreshCw,ListMinus,Undo2} from '@lucide/vue'
import {displayPath} from '../domain/displayPath'
import {singleMode,editingSingle,folderView,directory} from './mode'
import {ref,computed} from 'vue'
import {ListChecks,ListX,CheckSquare,FilePlus2,Search,FolderPlus,Trash2,Copy,Files,Images,LayoutGrid,List,Scan,Columns2,SlidersHorizontal,Eye,RotateCcw} from '@lucide/vue'
import {full,statusText,dim} from '../domain/catalog'
import Asset from '../preview/Asset.vue'
import {items,checked,filter,query,statuses,errors,duplicates,overLimit,selected} from './materials'
import {importing,importLocked,choose} from './imports'
import {density,gridZoom,selectable,all,some,selectAll,selectVisible,collection,results,dropEntries,resultRows,focusedRow,completed,focused,tryCurrent,selectedPreviews,selectedCount,uncheckAll,showAllPreviews} from './gallery'
import {confirmingPreview,hiddenCount,hidePreviews,previewCount,refreshVersion} from './resultPreviews'
import {mode,stage,compare,currentTarget} from './editor'
import {running,selectFailed,summary} from '../jobs/run'
import {popup,copy} from '../shared/browser'
import ActionMenu from '../shared/ActionMenu.vue'
import Modal from '../shared/Modal.vue'
import FileActions from './FileActions.vue'
import {fileMenu} from './fileActions'
const current=focused
const batchMenu=ref<InstanceType<typeof ActionMenu>>()
const clearing=ref(false)
const clearDisabled=computed(()=>!items.value.length||clearing.value||importLocked())
async function clearWorkspace(){
 if(clearDisabled.value)return
 // 筛选只改变当前视图。始终移出完整素材列表，保留本批成片。
 clearing.value=true
 try{await dropEntries(items.value.map(item=>item.id),'清空工作区')}
 finally{clearing.value=false}
}
const previewLocked=computed(()=>confirmingPreview.value||importLocked())
const clearPreviews=()=>hidePreviews(resultRows.value.map(row=>row.order),'清空预览')
const removeSelected=()=>hidePreviews(selectedPreviews.value.map(row=>row.order),'移除所选预览')
const batchActions=computed(()=>[
 {label:'反选可见项',icon:CheckSquare,disabled:running.value||!selectable.value.length,run:()=>selectVisible('invert')},
 {label:'取消全部勾选',icon:ListX,disabled:running.value||!selectedCount.value,run:uncheckAll},
 ...(results.value?[
  {label:'移除所选预览',icon:ListMinus,divider:true,disabled:previewLocked.value||!selectedCount.value,run:removeSelected},
  {label:'清空预览',icon:Eraser,disabled:previewLocked.value||!resultRows.value.length,run:clearPreviews},
  {label:'恢复全部预览',icon:Undo2,disabled:previewLocked.value||!hiddenCount.value,run:showAllPreviews}
 ]:[
  ...fileMenu(selected.value,true),
  {label:'移除所选',icon:Trash2,danger:true,divider:true,disabled:running.value||!checked.value.size,run:()=>dropEntries([...checked.value],'移除所选')},
  {label:'清空工作区',icon:Eraser,danger:true,disabled:clearDisabled.value,run:clearWorkspace}
 ])
])
const folders=computed(()=>new Set(collection.value.map(i=>i.dir)).size)
</script>
<template>
<header v-show="!editingSingle" class="materials">
 <div class="view-bar row">
  <div v-if="singleMode||filePage" class="row"><Images/><b>{{$t("素材预览")}}</b><span class="count">{{items.length}}</span></div>
  <div v-else class="stage-tabs row" :aria-label="$t('查看内容')">
   <button :aria-pressed="stage==='source'" :aria-label="$t('原始素材')" @click="stage='source'"><Files/>{{ $t("原始素材") }} <small>{{items.length}}</small></button>
   <button :aria-pressed="results" :aria-label="$t('效果预览')" :disabled="!summary.total"
     :title="summary.total?$t('查看最近一批的成片和处理状态'):$t('运行后可查看成片')" @click="stage='results'">
     <Eye/>{{ $t("效果预览") }} <small>{{previewCount}}</small>
   </button>
  </div>
  <button v-if="!singleMode&&!filePage&&!results" class="trial" :aria-pressed="stage==='draft'" :disabled="running||!focused"
    :title="stage==='draft'?$t('查看原图'):$t('用当前参数试调这张图，不写出文件')" @click="stage==='draft'?stage='source':tryCurrent()">
    <SlidersHorizontal/>{{ $t('单张试调') }}
  </button>
  <span class="flex"/>
  <div v-if="results" class="row preview-actions">
   <button :aria-label="$t('刷新预览')" :title="$t('刷新预览')" :disabled="previewLocked||!resultRows.length" @click="refreshVersion++"><RefreshCw/><span>{{ $t("刷新预览") }}</span></button>
   <button :aria-label="$t('移除所选预览')" :title="$t('移除所选预览')" :disabled="previewLocked||!selectedCount" @click="removeSelected"><ListMinus/><span>{{ $t("移除所选预览") }}</span></button>
   <button :aria-label="$t('清空预览')" :title="$t('清空预览')" :disabled="previewLocked||!resultRows.length" @click="clearPreviews"><Eraser/><span>{{ $t("清空预览") }}</span></button>
  </div>
  <span v-if="results" class="flex"/>
  <fieldset class="row imports" :disabled="running||importing||clearing">
   <button :title="$t('选择图片、相机 RAW 或 HTML、DOCX、PDF 文档抽图')" @click="choose('files')"><FilePlus2/>{{ $t("添加文件") }}</button><button :title="$t('递归添加文件夹里的图片和文档内嵌图')" @click="choose('folders')"><FolderPlus/>{{ $t("文件夹") }}</button>
  </fieldset>
 </div>
 <div class="list-head row">
  <button class="quiet icon" :aria-pressed="folderView" :title="$t('按文件夹浏览')" :aria-label="$t('按文件夹浏览')" @click="folderView=!folderView"><FolderTree/></button>
  <label v-if="!singleMode" :title="$t('Ctrl / ⌘ + A 全选或取消勾选当前可见素材')"><input type="checkbox" :aria-label="$t('全选当前结果')" :checked="all" :indeterminate="some" @change="selectAll" :disabled="running||!selectable.length">{{ $t("全选 {0}", [selectable.length]) }}</label>
  <span v-if="!singleMode" class="picked-count">{{ $t("已选 {0}", [selectedCount]) }}</span>
  <div class="search"><Search/><input type="search" :placeholder="$t('搜索文件名或目录')" v-model="query" :aria-label="$t('搜索文件名或目录')"></div>
  <select :aria-label="$t('素材筛选')" v-model="filter"><option value="all">{{results?$t("全部状态"):$t("全部素材")}}</option><option value="dupe">{{ $t("同名文件") }}</option><template v-if="!singleMode"><option value="selected">{{ $t("已勾选") }}</option><option v-if="overLimit.size" value="overLimit">{{ $t("压缩超限") }}</option><option v-for="(label,s) in statusText" :key="s" :value="s">{{$t(label)}}</option></template></select>
  <span class="flex"/>
  <select v-if="mode==='grid'" class="grid-density" v-model="density" :aria-label="$t('宫格大小')" :title="$t('Ctrl / ⌘ + 滚轮连续缩放')">
    <option v-if="density==='custom'" value="custom" disabled>{{ $t("自定") }}</option>
    <option value="large">{{ $t("大图") }}</option><option value="normal">{{ $t("中图") }}</option><option value="small">{{ $t("小图") }}</option>
  </select>
  <button v-if="mode==='single'&&stage!=='source'" class="compare-toggle" :aria-pressed="compare" :disabled="!focused||(results&&!completed(focused))" :aria-label="$t('对比')" :title="$t('与原图并排对比')" @click="compare=!compare"><Columns2/><span>{{ $t("对比") }}</span></button>
  <div class="segment" :aria-label="$t('预览方式')">
   <button :aria-pressed="mode==='grid'" :title="$t('宫格')" :aria-label="$t('宫格')" @click="mode='grid'"><LayoutGrid/><span>{{ $t("宫格") }}</span></button>
   <button :aria-pressed="mode==='list'" :title="$t('列表')" :aria-label="$t('列表')" @click="mode='list'"><List/><span>{{ $t("列表") }}</span></button>
   <button v-if="!singleMode" :aria-pressed="mode==='single'" :title="$t('单张')" :aria-label="$t('单张')" @click="mode='single'"><Scan/><span>{{ $t("单张") }}</span></button>
  </div>
 </div>
</header>
<div class="list-foot row" v-if="mode!=='single'&&!singleMode">
 <span v-if="results" class="muted">{{ $t("效果预览 · {0} 项", [resultRows.length]) }}</span>
 <span v-else class="foot-origin" :title="directory"><Images/>{{directory&&!directory.startsWith('@')?displayPath(directory):$t("{0} 个目录", [folders])}}</span>
 <button v-if="results&&hiddenCount&&resultRows.length" class="link" :disabled="previewLocked" @click="showAllPreviews"><Undo2/>{{ $t("恢复全部预览") }}</button>
 <button class="link warning" v-if="duplicates.size&&!results" @click="query='';filter=filter==='dupe'?'all':'dupe'">{{ $t("{0} 组同名", [duplicates.size]) }}</button>
 <button class="link error" :disabled="running" v-if="summary.failed" @click="selectFailed();query='';filter='error'">{{ $t("选中失败 {0}", [summary.failed]) }}</button>
 <span class="flex"/>
 <small class="gallery-hint">{{ $t("{0}双击预览{1}", [selectable.length?$t("单击勾选 · Shift 连选 · "):'', mode==='grid'?$t(" · Ctrl / ⌘ + 滚轮缩放"):'']) }}</small>
 <button v-if="mode==='grid'" class="link grid-scale" :aria-label="$t('重置宫格缩放')" :disabled="gridZoom===1"
         :title="$t('Ctrl / ⌘ + 滚轮缩放，单击恢复小图')" @click="density='small'"><RotateCcw/>{{Math.round(gridZoom*100)}}%</button>
 <button v-if="!results" class="quiet icon clear-workspace" :aria-label="$t('清空工作区')" :disabled="clearDisabled"
   :title="$t('清空工作区')+' · '+$t('原始素材')+' '+items.length" @click="clearWorkspace"><Eraser/></button>
 <button class="link" aria-haspopup="menu" @click="batchMenu?.open($event)"><ListChecks/>{{ $t("批量操作") }}</button>
 <ActionMenu ref="batchMenu" :items="batchActions"/>
</div>
<FileActions/>
<Modal v-if="popup==='details'&&current" :title="$t('素材详情')" small>
 <div class="row"><div class="thumb"><Asset :item="current"/></div><b>{{current.name}}</b></div>
 <p>{{current.w?dim(current.w,current.h)+' px':diagnostic(current.previewWarning)||$t("无法解码")}} · {{$t(statusText[statuses[current.id]||'waiting'])}}</p>
 <div v-if="current.problem||errors[current.id]" class="error">{{diagnostic(current.problem||errors[current.id])}}</div>
 <div><small>{{ $t("来源") }}</small><p>{{full(current)}}</p></div>
 <div v-if="current.rel"><small>{{ $t("相对目录") }}</small><p>{{current.rel}}</p></div>
 <div v-if="results&&focusedRow"><small>{{ $t("本批目标") }}</small><p>{{focusedRow.path}}</p><p>{{focusedRow.extra}}</p></div>
 <div v-else-if="!filePage"><small>{{ $t("预计输出") }}</small><p>{{currentTarget?.path||$t("未在当前处理范围内")}}</p><p>{{currentTarget?.extra}}</p></div>
 <div class="row"><button @click="copy(full(current))"><Copy/>{{ $t("复制源路径") }}</button><button v-if="!results" class="danger" :disabled="running" @click="dropEntries([current.id])"><Trash2/>{{ $t("移出列表") }}</button></div>
</Modal>
</template>
