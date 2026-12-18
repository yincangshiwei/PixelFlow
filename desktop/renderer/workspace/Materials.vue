<script setup lang="ts">
import {ref,computed} from 'vue'
import {ListChecks,ListX,CheckSquare,FilePlus2,Search,FolderPlus,Trash2,Copy,Files,Images,LayoutGrid,List,Scan,Columns2,ClipboardCheck,Eye,RotateCcw} from '@lucide/vue'
import {full,statusText,dim} from '../domain/catalog'
import Asset from '../preview/Asset.vue'
import {items,checked,filter,query,statuses,errors,duplicates} from './materials'
import {importing,choose} from './imports'
import {density,gridZoom,selectable,all,some,selectAll,selectVisible,collection,results,dropEntries,resultRows,focusedRow,completed,focused} from './gallery'
import {mode,stage,compare,currentTarget} from './editor'
import {running,selectFailed,summary} from '../jobs/run'
import {popup,copy} from '../shared/browser'
import ActionMenu from '../shared/ActionMenu.vue'
import Modal from '../shared/Modal.vue'
const current=focused
const batchMenu=ref<InstanceType<typeof ActionMenu>>()
const batchActions=computed(()=>[
 {label:'反选可见项',icon:CheckSquare,disabled:running.value||!selectable.value.length,run:()=>selectVisible('invert')},
 {label:'取消全部勾选',icon:ListX,disabled:running.value||!checked.value.size,run:()=>checked.value=new Set()},
 ...(results.value?[]:[
  {label:'移除所选',icon:Trash2,danger:true,divider:true,disabled:running.value||!checked.value.size,run:()=>dropEntries([...checked.value],true)},
  {label:'清空工作区',icon:Trash2,danger:true,disabled:running.value||!items.value.length,run:()=>dropEntries(items.value.map(i=>i.id),true)}
 ])
])
const folders=computed(()=>new Set(collection.value.map(i=>i.dir)).size)
</script>
<template>
<header class="materials">
 <div class="view-bar row">
  <div class="stage-tabs row" aria-label="查看内容">
   <button :aria-pressed="stage==='source'" aria-label="原始素材" @click="stage='source'"><Files/>原始素材 <small>{{items.length}}</small></button>
   <button :aria-pressed="stage==='draft'" @click="stage='draft'"><Eye/>效果预览</button>
   <button :aria-pressed="results" aria-label="处理结果" @click="stage='results'"><ClipboardCheck/>处理结果 <small>{{summary.done}}</small></button>
  </div>
  <span class="flex"/>
  <fieldset class="row imports" :disabled="running||importing">
   <button title="选择图片、相机 RAW 或 HTML、DOCX、PDF 文档抽图" @click="choose('files')"><FilePlus2/>添加文件</button><button title="递归添加文件夹里的图片和文档内嵌图" @click="choose('folders')"><FolderPlus/>文件夹</button>
  </fieldset>
 </div>
 <div class="list-head row">
  <label title="Ctrl / ⌘ + A 全选或取消勾选当前可见素材"><input type="checkbox" aria-label="全选当前结果" :checked="all" :indeterminate="some" @change="selectAll" :disabled="running||!selectable.length">全选 {{selectable.length}}</label>
  <span class="picked-count">已选 {{checked.size}}</span>
  <div class="search"><Search/><input type="search" placeholder="搜索文件名或目录" v-model="query" aria-label="搜索文件名或目录"></div>
  <select aria-label="素材筛选" v-model="filter"><option value="all">{{results?'全部状态':'全部素材'}}</option><option value="dupe">同名文件</option><option value="selected">已勾选</option><option v-for="(label,s) in statusText" :key="s" :value="s">{{label}}</option></select>
  <span class="flex"/>
  <select v-if="mode==='grid'" v-model="density" aria-label="宫格大小" title="Ctrl / ⌘ + 滚轮连续缩放">
    <option v-if="density==='custom'" value="custom" disabled>自定</option>
    <option value="large">大图</option><option value="normal">中图</option><option value="small">小图</option>
  </select>
  <button v-if="mode==='single'&&stage!=='source'" :aria-pressed="compare" :disabled="!focused||(results&&!completed(focused))" aria-label="对比" title="与原图并排对比" @click="compare=!compare"><Columns2/><span>对比</span></button>
  <div class="segment" aria-label="预览方式">
   <button :aria-pressed="mode==='grid'" title="宫格" aria-label="宫格" @click="mode='grid'"><LayoutGrid/><span>宫格</span></button>
   <button :aria-pressed="mode==='list'" title="列表" aria-label="列表" @click="mode='list'"><List/><span>列表</span></button>
   <button :aria-pressed="mode==='single'" title="单张" aria-label="单张" @click="mode='single'"><Scan/><span>单张</span></button>
  </div>
 </div>
</header>
<div class="list-foot row" v-if="mode!=='single'">
 <span v-if="results" class="muted">处理结果 · 本批 {{resultRows.length}} 张</span>
 <span v-else class="foot-origin"><Images/>{{folders}} 个目录</span>
 <button class="link warning" v-if="duplicates.size&&!results" @click="query='';filter=filter==='dupe'?'all':'dupe'">{{duplicates.size}} 组同名</button>
 <button class="link error" :disabled="running" v-if="summary.failed" @click="selectFailed();query='';filter='error'">选中失败 {{summary.failed}}</button>
 <span class="flex"/>
 <small class="gallery-hint">{{selectable.length?'单击勾选 · Shift 连选 · ':''}}双击预览{{mode==='grid'?' · Ctrl / ⌘ + 滚轮缩放':''}}</small>
 <button v-if="mode==='grid'" class="link grid-scale" aria-label="重置宫格缩放" :disabled="gridZoom===1"
         title="Ctrl / ⌘ + 滚轮缩放，单击恢复小图" @click="density='small'"><RotateCcw/>{{Math.round(gridZoom*100)}}%</button>
 <button class="link" aria-haspopup="menu" @click="batchMenu?.open($event)"><ListChecks/>批量操作</button>
 <ActionMenu ref="batchMenu" :items="batchActions"/>
</div>
<Modal v-if="popup==='details'&&current" title="素材详情" small>
 <div class="row"><div class="thumb"><Asset :item="current"/></div><b>{{current.name}}</b></div>
 <p>{{current.w?dim(current.w,current.h)+' px':current.previewWarning||'无法解码'}} · {{statusText[statuses[current.id]||'waiting']}}</p>
 <div v-if="current.problem||errors[current.id]" class="error">{{current.problem||errors[current.id]}}</div>
 <div><small>来源</small><p>{{full(current)}}</p></div>
 <div v-if="current.rel"><small>相对目录</small><p>{{current.rel}}</p></div>
 <div v-if="results&&focusedRow"><small>本批目标</small><p>{{focusedRow.path}}</p><p>{{focusedRow.extra}}</p></div>
 <div v-else><small>预计输出</small><p>{{currentTarget?.path||'未在当前处理范围内'}}</p><p>{{currentTarget?.extra}}</p></div>
 <div class="row"><button @click="copy(full(current))"><Copy/>复制源路径</button><button v-if="!results" class="danger" :disabled="running" @click="dropEntries([current.id])"><Trash2/>移出列表</button></div>
</Modal>
</template>
