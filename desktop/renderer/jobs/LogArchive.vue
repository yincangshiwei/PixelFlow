<script setup lang="ts">
import {computed,onUnmounted,ref,watch} from 'vue'
import {ChevronLeft,ChevronRight,Copy,Download,RefreshCw} from '@lucide/vue'
import {areaName,levels,locate,maintenanceArchive,type Entry} from './logs'
import {feature} from '../workspace/editor'
import {features} from '../domain/catalog'
import {workflowOpen} from '../workflow/session'
import {copy,inform,message} from '../shared/browser'
import type {Requests} from '../../../contracts/requests.mts'
import type {Responses,HistoryRecord} from '../../../contracts/responses.mts'

type Query=Requests['history.query']
const area=ref<Entry['f']|'runtime'>(maintenanceArchive.value?'runtime':workflowOpen.value?'workflow':feature.value)
const batch=ref(''),term=ref(''),node=ref(''),level=ref<Query['level']>()
const rows=ref<HistoryRecord[]>([])
const batches=ref<Responses['history.list']['batches']>([])
const more=ref(false),loading=ref(false),exporting=ref(false),problem=ref('')
const listProblem=ref('')
const page=ref<HTMLElement>()
const back=ref<string[]>([]),position=ref(''),next=ref<string|null>(null)
const host=window.pixelHost
let revision=0,listRevision=0,timer=0
const filters=computed<Query>(()=>({area:area.value,batch:batch.value||undefined,
  level:level.value,term:term.value.trim()||undefined,node:node.value.trim()||undefined}))
const date=(time:string)=>time?new Date(time).toLocaleString('zh-CN',{hour12:false}):'未知时间'
const plain=(r:HistoryRecord)=>[date(r.time),r.job,r.text,r.detail].join('  ')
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
async function read(cursor=''){
 const current=++revision
 loading.value=true
 problem.value=''
 try{
  let token=cursor
  while(true){
   const data=await host.engine['history.query']({...filters.value,cursor:token||undefined})
   if(current!==revision)return
   if(data.rows.length||!data.cursor){
    rows.value=data.rows
    position.value=cursor
    next.value=data.cursor
    page.value?.scrollTo(0,0)
    break
   }
   if(data.cursor===token)throw Error('日志分页异常')
   token=data.cursor
  }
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
watch(filters,reset,{immediate:true})
onUnmounted(()=>{revision++;listRevision++;clearTimeout(timer)})
function change(nextPage:boolean){
 if(nextPage&&next.value){back.value.push(position.value);void read(next.value)}
 else if(!nextPage&&back.value.length)void read(back.value.pop())
}
async function save(){
 exporting.value=true
 try{
  const total=await host.exportHistory(filters.value)
  if(total)inform('已导出 '+total+' 条日志')
 }catch(e){problem.value=message(e);inform('导出失败，请检查保存位置')}
 finally{exporting.value=false}
}
</script>
<template>
 <div class="row archive">
  <button @click="$emit('close')">返回实时日志</button>
  <select aria-label="历史功能" v-model="area">
   <option v-for="f in [...features,'workflow'] as const" :value="f" :key="f">{{areaName(f)}}</option>
   <option value="runtime">环境维护</option>
  </select>
  <select class="choose-batch" aria-label="历史批次" v-model="batch">
   <option value="">{{area==='runtime'?'所有日期':'所有批次'}}</option>
   <option v-for="b in batches" :value="b.id" :key="b.id">{{date(b.time)}} · {{b.label}}</option>
  </select>
  <button v-if="more" @click="list(batches.length)">更多批次</button>
  <select aria-label="历史级别" v-model="level">
   <option :value="undefined">全部级别</option>
   <option v-for="(v,k) in levels" :key="k" :value="k">{{v}}</option>
  </select>
  <input type="search" aria-label="搜索磁盘日志" placeholder="文件、节点或错误信息" v-model="term">
  <button class="icon" aria-label="刷新历史" @click="list();reset()"><RefreshCw/></button>
 </div>
 <div v-if="node" class="row">已限定节点 {{node}} <button class="link" @click="node=''">显示所有节点</button></div>
 <div class="log-scroll detail-log" ref="page" aria-live="polite">
  <div v-if="problem||listProblem" role="alert" class="error">{{problem||listProblem}}</div>
  <div v-else-if="loading" class="empty-line">正在读取历史日志…</div>
  <div v-else-if="!rows.length" class="empty-line">没有匹配记录</div>
  <div v-for="r in rows" :key="r.id" class="record">
   <div class="row"><time>{{date(r.time)}}</time><b :class="r.level">{{levels[r.level]}}</b>
    <small>{{r.job}} · {{r.seq}}</small>
    <button v-if="r.node&&!node" class="link" @click="node=r.node;batch=r.batch">只看该节点</button>
    <button v-if="r.item" class="link" @click="jump(r)">定位素材</button>
   </div>
   <strong>{{r.text}}</strong>
   <details><summary>原始记录</summary><p>{{r.detail}}</p></details>
  </div>
 </div>
 <div class="row spread">
   <div class="row">
    <button class="icon" aria-label="上一页" :disabled="loading||!back.length" @click="change(false)"><ChevronLeft/></button>
    第 {{back.length+1}} 页 · 本页 {{rows.length}} 条
    <button class="icon" aria-label="下一页" :disabled="loading||!next" @click="change(true)"><ChevronRight/></button>
   </div>
   <div class="row"><button @click="copy(rows.map(plain).join('\n'))" :disabled="loading||!rows.length"><Copy/>复制本页</button>
    <button :disabled="exporting||loading||!rows.length" @click="save"><Download/>{{exporting?'正在导出…':'导出全部匹配项'}}</button></div>
 </div>
</template>
<style scoped>
.archive{flex-wrap:wrap}
.choose-batch{flex:1;min-width:160px;max-width:380px}
.archive input{flex:1;min-width:170px}
.record{overflow-wrap:anywhere}
.record summary{color:var(--muted);cursor:pointer;margin-top:4px}
</style>
