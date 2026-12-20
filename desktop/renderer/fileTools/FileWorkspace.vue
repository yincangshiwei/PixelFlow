<script setup lang="ts">
import {computed,ref,shallowRef,watch} from 'vue'
import {Files,FolderOpen,ScanSearch,Undo2,ClipboardList,ArrowRight,Check} from '@lucide/vue'
import type {FileToolRequest} from '../../host.mts'
import type {FileToolRow} from '../../../contracts/responses.mts'
import {clone,full,type Item} from '../domain/catalog'
import {t} from '../i18n'
import {message,inform} from '../shared/browser'
import {log} from '../jobs/logs'
import {formOK,policy,ready,stage,recalculate} from '../workspace/editor'
import {items,itemById,itemFromPath,applyFileChanges,entryScope,checked,selected} from '../workspace/materials'
import {fileBusy as busy} from '../workspace/navigation'
import {importing} from '../workspace/imports'
import type {Tool} from '../workspace/tools'
import {openFloating} from '../preview/floating'
import Studio from '../preview/Studio.vue'
import {drafts,fileOutput,fileParameters,undo,type FileTool} from './session'
import {planPolicy} from '../domain/plan'
import PresetBar from '../workspace/PresetBar.vue'
import {loadingPreset,renderKey} from '../workspace/presets'
import Inspection from './Inspection.vue'
import Organize from './Organize.vue'
import Dedupe from './Dedupe.vue'

const props=defineProps<{tool:Tool,collapsed:boolean}>()
const id=props.tool.id as FileTool
const panel={check:Inspection,info:Inspection,dedupe:Dedupe,rename:Organize,archive:Organize}[id]
const options=drafts[id]
const writes=id==='info'||id==='rename'||id==='archive'
const inPlace=computed(()=>id==='rename'&&!!options.in_place)
const outputSettings=computed(()=>fileOutput.value?planPolicy(policy,fileOutput.value):undefined)
const checkTitle={check:'开始质检',info:'预览表格',dedupe:'开始查重',rename:'预览新文件名',archive:'预览归档'}[id]
const executeTitle=computed(()=>id==='info'?'导出 Excel':id==='archive'?'复制归档':inPlace.value?'重命名原文件':'另存副本')
const only=ref(checked.value.size>0)
const explicitScope=ref(false)
const scope=computed(()=>only.value?selected.value:items.value)
const rows=shallowRef<FileToolRow[]>([])
const report=ref(false)
const plan=ref('')
const output=ref('')
const progress=ref({done:0,total:0})
const stopping=ref(false)
const problem=ref('')
const status=ref('')
const errors=computed(()=>rows.value.filter(row=>row.error).length)
const locked=computed(()=>busy.value||loadingPreset.value||importing.value||!ready.value)
const undoId=computed(()=>undo.value?.entries.some(itemById)?undo.value.id:'')
stage.value='source'
let revision=0
function reset(){
  revision++
  plan.value=output.value=problem.value=status.value=''
  report.value=false
  rows.value=[]
}
// 清单只对应当前批次和参数。读图回填宽高、切换页签、查看大图不应使它失效。
watch([options,outputSettings,renderKey,()=>items.value.map(it=>[it.id,it.version,full(it)])],reset,{flush:'sync'})
let applyingSelection=false
watch(checked,(ids,previous)=>{
  if(!explicitScope.value&&ids.size)only.value=true
  if(!only.value||applyingSelection&&!writes)return
  if(ids.size!==previous.size||[...ids].some(key=>!previous.has(key)))reset()
},{flush:'sync'})

function select(ids:string[]){
  if(locked.value||!formOK())return
  only.value=true
  applyingSelection=true
  try{checked.value=new Set(ids.filter(itemById))}
  finally{applyingSelection=false}
  policy.selected=true
  inform(t('已勾选 {0} 张，后续处理使用勾选范围',[checked.value.size]))
}
function focus(key:string){
  const item=itemById(key)
  if(item)openFloating(item)
}
function relocate(result:FileToolRow[]){
  const changes=new Map<string,Item>()
  let collection
  for(const {entry_id:key,change} of result){
    if(!change)continue
    collection=change.collection
    changes.set(key,{...itemById(key),...itemFromPath(key,change.path,change.source_version),
      rel:(change.relative_path??'').split('/').slice(0,-1).join('/')})
  }
  if(collection)applyFileChanges(collection,changes)
}
async function run(action:FileToolRequest['action']){
  if(locked.value||action!=='undo'&&!formOK())return
  const request:FileToolRequest=action==='undo'?{action,undo_id:undoId.value}:
    action==='execute'?{action,plan_id:plan.value}:
    {action,tool:id,...entryScope(scope.value),options:clone(inPlace.value?options:fileParameters(id)),
      ...(outputSettings.value?{policy:outputSettings.value}:{})}
  const unsubscribe=window.pixelHost.onFileProgress(value=>progress.value=value)
  busy.value=true
  stopping.value=false
  progress.value={done:0,total:0}
  problem.value=status.value=''
  if(action==='analyze')reset()
  const previewRevision=revision
  try{
    const result=await window.pixelHost.fileTool(request)
    // 设置或范围已切换时丢弃旧预览。实际写盘和撤销的回执始终要处理。
    if(!result||action==='analyze'&&previewRevision!==revision)return
    relocate(result.rows)
    plan.value=result.plan_id??''
    if(action==='undo'||result.rows.some(row=>row.change)){
      undo.value=result.undo_id?{id:result.undo_id,entries:result.rows
        .filter(row=>action==='undo'?!row.change:!!row.change).map(row=>row.entry_id)}:undefined
    }
    output.value=result.output??''
    if(!result.output)rows.value=result.rows
    report.value=!!rows.value.length
    if(action!=='analyze'){
      const done=result.rows.filter(row=>row.done).length
      status.value=result.output?t('已导出 {0} 行',[rows.value.length]):t('已完成 {0} 项，共 {1} 项',[done,result.rows.length])
      log(result.cancelled||errors.value?'warn':'ok',t(props.tool.name)+' · '+status.value,
        result.output||result.rows.map(row=>row.error||row.path).join('\n'))
    }
    if(result.cancelled)status.value=t('已取消')+' '+status.value
  }catch(e){
    if(action==='analyze'&&previewRevision!==revision)return
    plan.value=''
    problem.value=message(e)
    log('error',t(props.tool.name),problem.value)
  }finally{
    unsubscribe()
    busy.value=false
    if(action!=='analyze')recalculate()
  }
}
async function stop(){
  stopping.value=true
  try{await window.pixelHost.cancelFileTool()}catch(e){problem.value=message(e);stopping.value=false}
}
async function reveal(){
  try{await window.pixelHost.reveal(output.value)}catch(e){inform(message(e))}
}
</script>

<template>
<main class="file-tools" :aria-label="$t(tool.name)" :class="{collapsed,'no-output':!fileOutput}">
  <section class="review">
    <div class="panel-head">
      <h2><component :is="tool.icon"/>{{ $t(tool.name) }}</h2>
      <div class="segment">
        <button type="button" :aria-pressed="!report" @click="report=false"><Files/>{{ $t('素材') }} {{items.length}}</button>
        <button type="button" :disabled="!rows.length" :aria-pressed="report" @click="report=true"><ClipboardList/>{{ $t('核对清单') }} {{rows.length}}</button>
      </div>
    </div>
    <div v-if="rows.length" v-show="report" class="report" :inert="locked">
      <component :is="panel" :tool="id" panel="results" :options="options" :rows="rows" :busy="busy" @select="select" @focus="focus"/>
    </div>
    <div v-if="!report" class="sources" :inert="busy"><Studio/></div>
  </section>
  <aside v-show="!collapsed">
    <PresetBar :locked="locked"/>
    <form id="parameters" :key="renderKey" @submit.prevent>
      <fieldset class="stack" :disabled="locked">
        <label class="spread">{{ $t('处理范围') }}
          <select v-model="only" @change="explicitScope=true;reset()" :aria-label="$t('处理范围')">
            <option :value="false">{{ $t('全部素材 {0} 张',[items.length]) }}</option>
            <option :value="true">{{ $t('仅勾选 {0} 张',[selected.length]) }}</option>
          </select>
        </label>
        <component :is="panel" :tool="id" panel="settings" :options="options" :rows="rows" :busy="busy"/>
      </fieldset>
    </form>
  </aside>
</main>
  <footer class="file-actions row" :class="{'no-output':!fileOutput}">
    <template v-if="busy">
      <progress :value="progress.total?progress.done:undefined" :max="progress.total||1"/>
      <span>{{progress.total?progress.done+' / '+progress.total:$t('正在处理…')}}</span>
      <span class="flex"/>
      <button :disabled="stopping" @click="stop">{{ $t('取消') }}</button>
    </template>
    <template v-else>
      <div class="summary flex" role="status">
        <span class="error" v-if="problem" :title="problem">{{problem}}</span>
        <button class="link" v-else-if="output" :title="output" @click="reveal"><Check/>{{status}} · {{ $t('打开所在文件夹') }}</button>
        <span v-else-if="status">{{status}}</span>
        <span class="warning" v-else-if="plan&&errors&&id!=='info'">{{ $t('请先处理 {0} 项错误，再重新预览',[errors]) }}</span>
        <span v-else-if="!scope.length">{{only?$t('请先勾选需要处理的素材'):$t('请先添加素材')}}</span>
        <span v-else>{{ $t('本次处理 {0} 张',[scope.length]) }}</span>
      </div>
      <button v-if="id==='rename'&&undoId" :disabled="locked" @click="run('undo')"><Undo2/>{{ $t('撤销原地改名') }}</button>
      <button :class="{primary:!plan}" :disabled="locked||!scope.length" @click="run('analyze')"><ScanSearch/>{{ $t(checkTitle) }}</button>
      <button v-if="writes" :class="{primary:!!plan}" :disabled="locked||!plan||!!errors&&id!=='info'" @click="run('execute')">
        {{ $t(executeTitle) }}<ArrowRight/>
      </button>
    </template>
  </footer>
</template>

<style scoped>
.file-tools{grid-row:2;grid-template-columns:minmax(0,1fr) clamp(330px,30vw,440px);grid-template-rows:minmax(0,1fr)}
.file-tools.no-output{grid-row:2/4}
.file-tools.collapsed{grid-template-columns:minmax(0,1fr)}
.review,aside{display:grid;min-width:0;min-height:0;grid-template-rows:auto minmax(0,1fr)}
.panel-head{border-bottom:1px solid var(--border)}
.report,.sources{overflow:hidden;min-height:0;min-width:0}
.sources{display:grid;grid-template: minmax(0,1fr) / minmax(0,1fr)}
aside{border-left:1px solid var(--border)}
form{padding:var(--pad);overflow:auto}
form>.stack{gap:16px}
footer{grid-row:4;padding-inline:var(--pad);gap:10px;min-height:0}
footer.no-output{border-top:1px solid var(--border)}
.summary{min-width:0;color:var(--secondary);max-height:100%;overflow:auto;overflow-wrap:anywhere;user-select:text}
progress{accent-color:var(--accent)}
</style>
