<script setup lang="ts">
import {computed,onUnmounted,ref,watch} from 'vue'
import {ChevronLeft,ChevronRight,Copy,Download,RefreshCw} from '@lucide/vue'
import {areaName,levels,locate,maintenanceArchive,type Entry} from './logs'
import {feature} from '../workspace/editor'
import {features} from '../domain/catalog'
import {workflowOpen} from '../workflow/session'
import {copy,inform,message} from '../shared/browser'
import {t,language,languages,logDate} from '../i18n'
import {historyLabel,readHistoryPage,type HistoryPosition,type HistoryRow} from '../../history-text.mts'
import type {Requests} from '../../../contracts/requests.mts'
import type {Responses,HistoryRecord} from '../../../contracts/responses.mts'

type Query=Requests['history.query']
const area=ref<Entry['f']|'runtime'>(maintenanceArchive.value?'runtime':workflowOpen.value?'workflow':feature.value)
const batch=ref(''),term=ref(''),node=ref(''),level=ref<Query['level']>()
const rows=ref<HistoryRow[]>([])
const batches=ref<Responses['history.list']['batches']>([])
const more=ref(false),loading=ref(false),exporting=ref(false),problem=ref('')
const listProblem=ref('')
const page=ref<HTMLElement>()
const start={cursor:'',skip:0}
const back=ref<HistoryPosition[]>([]),position=ref(start),next=ref<HistoryPosition|null>(null)
const host=window.pixelHost
let revision=0,listRevision=0,timer=0
const filters=computed<Query>(()=>({area:area.value,batch:batch.value||undefined,
  level:level.value,term:term.value.trim()||undefined,node:node.value.trim()||undefined}))
const plain=(r:HistoryRecord)=>[logDate(r.time),r.job,r.text,r.detail].join('  ')
function jump(r:HistoryRecord){
 if(r.item)locate({item:r.item})
}
async function list(offset=0){
 const id=++listRevision
 listProblem.value=''
 try{
  const data=await host.engine['history.list']({area:area.value,offset})
  if(id!==listRevision)return
  batches.value=offset?[...batches.value,...data.batches]:data.batches
  more.value=data.more
 }catch(e){if(id===listRevision)listProblem.value=message(e)}
}
async function read(from=start){
 const current=++revision
 loading.value=true
 problem.value=''
 try{
  const {term,...query}=filters.value
  const data=await readHistoryPage(async cursor=>{
    const raw=await host.engine['history.query']({...query,cursor:cursor||undefined})
    return current===revision?raw:undefined
  },from,term,t)
  if(!data||current!==revision)return
  rows.value=data.rows
  position.value=from
  next.value=data.next
  page.value?.scrollTo(0,0)
 }catch(e){if(current===revision){rows.value=[];next.value=null;problem.value=message(e)}}
 finally{if(current===revision)loading.value=false}
}
function reset(){
 back.value=[]
 rows.value=[]
 next.value=null
 clearTimeout(timer)
 revision++
 loading.value=true
 timer=window.setTimeout(()=>void read(),160)
}
watch(area,()=>{batch.value='';node.value='';batches.value=[];void list()},{immediate:true})
watch([filters,language,languages],reset,{immediate:true})
onUnmounted(()=>{revision++;listRevision++;clearTimeout(timer)})
function change(nextPage:boolean){
 if(nextPage&&next.value){back.value.push(position.value);void read(next.value)}
 else if(!nextPage&&back.value.length)void read(back.value.pop())
}
async function save(){
 exporting.value=true
 try{
  const total=await host.exportHistory(filters.value)
  if(total)inform(t('已导出 {0} 条日志',[total]))
 }catch(e){problem.value=message(e);inform('导出失败，请检查保存位置')}
 finally{exporting.value=false}
}
</script>
<template>
 <div class="row archive">
  <button @click="$emit('close')">{{ $t("返回实时日志") }}</button>
  <select :aria-label="$t('历史功能')" v-model="area">
   <option v-for="f in [...features,'workflow'] as const" :value="f" :key="f">{{$t(areaName(f))}}</option>
   <option value="runtime">{{ $t("环境维护") }}</option>
  </select>
  <select class="choose-batch" :aria-label="$t('历史批次')" v-model="batch">
   <option value="">{{area==='runtime'?$t("所有日期"):$t("所有批次")}}</option>
   <option v-for="b in batches" :value="b.id" :key="b.id">{{logDate(b.time)}} · {{historyLabel(b.label,t,true)}}</option>
  </select>
  <button v-if="more" @click="list(batches.length)">{{ $t("更多批次") }}</button>
  <select :aria-label="$t('历史级别')" v-model="level">
   <option :value="undefined">{{ $t("全部级别") }}</option>
   <option v-for="(v,k) in levels" :key="k" :value="k">{{$t(v)}}</option>
  </select>
  <input type="search" :aria-label="$t('搜索磁盘日志')" :placeholder="$t('文件、节点或错误信息')" v-model="term">
  <button class="icon" :aria-label="$t('刷新历史')" @click="list();reset()"><RefreshCw/></button>
 </div>
 <div v-if="node" class="row">{{ $t("已限定节点 {0}", [node]) }} <button class="link" @click="node=''">{{ $t("显示所有节点") }}</button></div>
 <div class="log-scroll detail-log" ref="page" aria-live="polite">
  <div v-if="problem||listProblem" role="alert" class="error">{{$t(problem||listProblem)}}</div>
  <div v-else-if="loading" class="empty-line">{{ $t("正在读取历史日志…") }}</div>
  <div v-else-if="!rows.length" class="empty-line">{{ $t("没有匹配记录") }}</div>
  <div v-for="r in rows" :key="r.id" class="record">
   <div class="row"><time>{{logDate(r.time)}}</time><b :class="r.level">{{$t(levels[r.level])}}</b>
    <small>{{r.job}} · {{r.seq}}</small>
    <button v-if="r.node&&!node" class="link" @click="node=r.node;batch=r.batch">{{ $t("只看该节点") }}</button>
    <button v-if="r.item" class="link" @click="jump(r)">{{ $t("定位素材") }}</button>
   </div>
   <strong>{{r.text}}</strong>
   <details><summary>{{r.original?$t("记录详情"):$t("原始记录")}}</summary><p>{{r.detail}}</p>
    <details v-if="r.original"><summary>{{ $t("原始记录") }}</summary><p>{{r.original}}</p></details>
   </details>
  </div>
 </div>
 <div class="row spread">
   <div class="row">
    <button class="icon" :aria-label="$t('上一页')" :disabled="loading||!back.length" @click="change(false)"><ChevronLeft/></button> {{ $t("第 {0} 页 · 本页 {1} 条", [back.length+1, rows.length]) }} <button class="icon" :aria-label="$t('下一页')" :disabled="loading||!next" @click="change(true)"><ChevronRight/></button>
   </div>
   <div class="row"><button @click="copy(rows.map(plain).join('\n'))" :disabled="loading||!rows.length"><Copy/>{{ $t("复制本页") }}</button>
    <button :disabled="exporting||loading||!rows.length" @click="save"><Download/>{{exporting?$t("正在导出…"):$t("导出全部匹配项")}}</button></div>
 </div>
</template>
<style scoped>
.archive{flex-wrap:wrap}
.choose-batch{flex:1;min-width:160px;max-width:380px}
.archive input{flex:1;min-width:170px}
.record{overflow-wrap:anywhere}
.record summary{color:var(--muted);cursor:pointer;margin-top:4px}
</style>
