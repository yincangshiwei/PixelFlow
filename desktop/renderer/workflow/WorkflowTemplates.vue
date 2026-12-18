<script setup lang="ts">
import {computed,ref,shallowRef} from 'vue'
import {LayoutGrid,Folder,FolderPlus,FolderOpen,PenLine,Trash2,Search,ArrowRight,Layers,FileText,Package,Workflow,Check} from '@lucide/vue'
import Modal from '../shared/Modal.vue'
import {popup,inform} from '../shared/browser'
import {policy} from '../workspace/editor'
import {items} from '../workspace/materials'
import {runtime} from '../workspace/runtimeSettings'
import {validPath} from '../domain/workflowParams'
import {packTemplate,unpackTemplate,outputFolder,ungrouped,type UserTemplate} from '../domain/workflowTemplate'
import {graph,select,activeTemplate,loadFlow,markSaved,renameTemplate} from './document'
import {officialTemplates} from './official'
import {useLibrary} from './templateLibrary'
import {titles} from './nodes'

const {data,upsert,remove,setGroup,skipped}=useLibrary(policy.desktop)
const saving=popup.value==='flow-save'
const mine=ref(false),filter=ref(''),search=ref('')
const edit=shallowRef<UserTemplate>()
const binding=shallowRef<UserTemplate>(),paths=ref<string[]>([])
const groupAction=ref<''|'new'|'rename'>(''),groupText=ref('')
const name=ref(graph.value.name),group=ref(data.value.entries.find(e=>e.flow.name===activeTemplate.value)?.group??'')
const conflict=computed(()=>data.value.entries.find(e=>e.flow.name===name.value.trim()&&e!==edit.value))
const newGroup=computed(()=>groupText.value.trim())
const duplicate=computed(()=>data.value.groups.includes(newGroup.value))
const icons:Record<string,typeof Layers>={'压缩转换':Layers,'商品图片':Package,'文档排版':FileText}
const entries=computed(()=>mine.value?
 data.value.entries.map(user=>({name:user.flow.name,group:user.group,user,
  description:user.flow.nodes.length?user.flow.nodes.length+' 个节点 · '+[...new Set(user.flow.nodes.map(n=>titles[n.kind]))].join('、'):'空白流程'})):
 officialTemplates.map(t=>({...t,user:undefined})))
const groups=computed(()=>mine.value?data.value.groups:[...new Set(officialTemplates.map(t=>t.group))])
const visible=computed(()=>entries.value.filter(e=>(!filter.value||filter.value===e.group)&&
 [e.name,e.group,e.description].join(' ').toLowerCase().includes(search.value.trim().toLowerCase())))
const pickable=!!window.pixelHost
function tab(value:boolean){
 mine.value=value;filter.value='';search.value=''
}
function openGroup(rename=false){
 groupText.value=rename?filter.value:''
 groupAction.value=rename?'rename':'new'
}
function finishGroup(){
 if(!newGroup.value||duplicate.value)return
 if(!setGroup(groupAction.value==='new'?'':filter.value,newGroup.value))return
 filter.value=newGroup.value;groupAction.value='';search.value=''
}
function deleteGroup(){
 if(!confirm('删除分组「'+filter.value+'」？组内模板将保留在「未分组」。'))return
 if(setGroup(filter.value,'')){filter.value=ungrouped;search.value=''}
}
function editEntry(entry:UserTemplate){
 name.value=entry.flow.name;group.value=entry.group;edit.value=entry
}
function deleteEntry(entry:UserTemplate){
 const key=entry.flow.name
 if(confirm('删除我的模板「'+key+'」？当前画布将保留。')&&remove(key))renameTemplate(key,'')
}
function save(){
 const title=name.value.trim(),destination=group.value.trim()||ungrouped
 const original=edit.value
 if(!title||original&&conflict.value)return
 try{
  const entry=original?{...original,group:destination,flow:{...original.flow,name:title}}:
    packTemplate({...graph.value,name:title},destination,policy.desktop)
  if(!upsert(entry,original?.flow.name??title))return
  if(original){
   renameTemplate(original.flow.name,title)
   edit.value=undefined;filter.value=destination;search.value=''
  }else{
   markSaved(title);popup.value=''
   inform('已保存到我的模板 · '+destination)
  }
 }catch(e){inform((e as Error).message)}
}
function useEntry(entry:typeof entries.value[number]){
 if(!entry.user){
  const flow=entry.create(runtime.model)
  if(loadFlow(flow)&&!items.value.length)select(flow.nodes.find(n=>n.kind==='source')?.id)
  return
 }
 paths.value=entry.user.folders.map(()=>'')
 if(paths.value.length)binding.value=entry.user
 else apply(entry.user)
}
function apply(entry:UserTemplate){
 try{
  const flow=unpackTemplate(entry,policy.desktop,paths.value)
  if(loadFlow(flow)){
   activeTemplate.value=entry.flow.name
   const source=flow.nodes.find(n=>n.kind==='source')
   if(!items.value.length&&source)select(source.id)
  }
 }catch(e){inform((e as Error).message)}
}
async function browse(i:number){
 try{
  if(!binding.value)return
  const dir=await (outputFolder(binding.value,i)?window.pixelHost.chooseOutput():window.pixelHost.chooseWorkflowDirectory())
  if(dir)paths.value[i]=dir
 }catch{inform('无法选择目录，请手动填写。')}
}
</script>
<template>
 <Modal :title="saving?'保存模板':'工作流模板'" :small="saving||!!edit||!!groupAction">
  <form v-if="saving||edit" class="stack" @submit.prevent="save">
   <h2 v-if="edit">编辑模板</h2>
   <label class="field">模板名称<input aria-label="模板名称" v-model="name" maxlength="240" autofocus @focus="($event.target as HTMLInputElement).select()"></label>
   <label class="field">模板分组<input aria-label="模板分组" list="flow-groups" v-model="group" maxlength="60" placeholder="未分组，可选择或输入新分组" @focus="($event.target as HTMLInputElement).select()"></label>
   <datalist id="flow-groups"><option v-for="g in data.groups" :key="g" :value="g"/></datalist>
   <small>可以输入新分组名称。留空则放入「未分组」。</small>
   <p v-if="conflict" class="warning">「{{conflict.group}}」已有同名模板。{{edit?'请换个名称。':'确认覆盖会替换该模板并使用本次分组。'}}</p>
   <p v-if="saving">保存节点、参数和连线，不包含图片文件。桌面目录随系统适配，其他目录在加载时指定。</p>
   <div class="end"><button type="button" @click="edit?edit=undefined:popup=''">取消</button>
    <button class="primary" :disabled="!name.trim()||!!(edit&&conflict)">{{edit?'保存修改':conflict?'确认覆盖':'确认保存'}}</button></div>
  </form>
  <form v-else-if="groupAction" class="stack" @submit.prevent="finishGroup">
   <h2>{{groupAction==='new'?'新建分组':'重命名分组'}}</h2>
   <label class="field">分组名称<input aria-label="分组名称" v-model="groupText" maxlength="60" autofocus @focus="($event.target as HTMLInputElement).select()"></label>
   <small v-if="duplicate&&(groupAction==='new'||newGroup!==filter)" class="warning">已有同名分组</small>
   <div class="end"><button type="button" @click="groupAction=''">取消</button>
    <button class="primary" :disabled="!newGroup||duplicate">{{groupAction==='new'?'确认创建':'确认修改'}}</button></div>
  </form>
  <form v-else-if="binding" class="stack" @submit.prevent="apply(binding)">
   <h2>设置本机目录</h2>
   <p>「{{binding.flow.name}}」使用了桌面以外的目录。请为以下节点指定本机目录，外部文件会沿用原文件名。</p>
   <div class="stack binding-list">
    <div v-for="(hint,i) in binding.folders" :key="i" class="stack">
     <b>{{hint}}</b>
     <div class="row"><input class="flex" v-model="paths[i]" :aria-label="'本机目录 '+(i+1)" placeholder="填写绝对目录路径">
      <button v-if="pickable" type="button" @click="browse(i)"><FolderOpen/>选择目录</button>
     </div>
     <small v-if="paths[i]&&!validPath(paths[i])" class="warning">请填写绝对路径，不能使用上级跳转。</small>
    </div>
   </div>
   <div class="end">
    <button type="button" @click="binding=undefined">返回模板库</button>
    <button class="primary" :disabled="!paths.every(validPath)">应用并加载</button>
   </div>
  </form>
  <div v-else class="template-library">
   <div class="row template-top">
    <button :aria-pressed="!mine" @click="tab(false)">官方模板</button>
    <button :aria-pressed="mine" @click="tab(true)">我的模板</button>
    <span class="flex"/>
    <label class="template-search"><Search/><input type="search" v-model="search" placeholder="搜索模板或分组" aria-label="搜索模板或分组"></label>
   </div>
   <div class="template-main">
    <aside>
     <button v-for="g in ['',...groups]" :key="g" class="quiet" :aria-pressed="filter===g" :aria-label="g||'全部分组'" @click="filter=g">
      <Folder v-if="g"/><LayoutGrid v-else/><span>{{g||'全部分组'}}</span>
      <small>{{g?entries.filter(e=>e.group===g).length:entries.length}}</small>
     </button>
     <button v-if="mine" class="link" @click="openGroup()"><FolderPlus/>新建分组</button>
    </aside>
    <section>
     <div class="row group-actions">
      <b>{{filter||'全部分组'}}</b><small>{{visible.length}} 个模板</small><span class="flex"/>
      <template v-if="mine&&filter&&filter!==ungrouped">
       <button class="quiet" @click="openGroup(true)"><PenLine/>重命名分组</button>
       <button class="quiet" @click="deleteGroup"><Trash2/>删除分组</button>
      </template>
     </div>
     <p v-if="mine&&skipped" class="warning">{{skipped}} 个旧流程无法读取，原始记录仍保留。</p>
     <div v-if="visible.length" class="template-grid">
      <article v-for="entry in visible" :key="entry.name">
       <div class="row">
        <span class="template-icon"><component :is="entry.user?Workflow:icons[entry.group]"/></span>
        <b>{{entry.name}}</b>
       </div>
       <p :title="entry.description">{{entry.description}}</p>
       <div class="row">
        <small class="flex" :title="entry.group">{{entry.group}}</small>
        <template v-if="entry.user">
         <button class="icon quiet" :aria-label="'编辑模板'+entry.name" title="重命名或移动分组" @click="editEntry(entry.user)"><PenLine/></button>
         <button class="icon quiet" :aria-label="'删除模板'+entry.name" title="删除模板" @click="deleteEntry(entry.user)"><Trash2/></button>
        </template>
        <button class="link" :aria-label="'加载模板'+entry.name" @click="useEntry(entry)">加载模板<ArrowRight/></button>
       </div>
      </article>
     </div>
     <div v-else class="template-empty">
      <Search v-if="search"/><Workflow v-else/>
      <b>{{search?'没有匹配的模板':'此分组还没有模板'}}</b>
      <button v-if="search" class="link" @click="search=''">清空搜索</button>
      <p v-else>在画布中配置节点后，点击「保存模板」或按 Ctrl+S。</p>
     </div>
    </section>
   </div>
   <div class="row template-note"><Check/>{{mine?'加载副本后可编辑。桌面路径自动适配，其他目录需重新指定。':'使用当前素材，默认另存至本机桌面。加载后可调整参数，再手动运行。'}}</div>
  </div>
 </Modal>
</template>
<style scoped>
.template-library{display:grid;gap:16px}
.template-top button{padding-inline:17px}
.template-search{position:relative;width:min(300px,44%);color:var(--muted)}
.template-search svg{position:absolute;left:10px;pointer-events:none}
.template-search input[type=search]{padding-left:33px;color:var(--ink)}
.template-main{display:grid;grid-template-columns:176px minmax(0,1fr);gap:20px;height:clamp(230px,calc(85vh - 205px),525px)}
.template-main aside,.template-main section,.binding-list{overflow:auto;min-width:0}
.template-main aside{border-right:1px solid var(--border);padding-right:14px}
.template-main aside button{justify-content:start;width:100%;height:36px;margin-bottom:5px;gap:9px}
.template-main aside button[aria-pressed=true]{border-color:transparent;font-weight:600}
.template-main aside .link{border-top:1px solid var(--border);border-radius:0;padding:19px 9px;margin-top:12px}
.template-main aside span{flex:1;text-align:left}
.template-main aside span,.template-grid small,.group-actions b{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.group-actions{min-height:31px;gap:10px;margin-bottom:9px}
.group-actions small{white-space:nowrap}
.group-actions button{font-size:12px;padding-inline:5px}
.template-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;padding:1px 7px 2px 0}
.template-grid article{display:flex;flex-direction:column;gap:8px;border:1px solid var(--border);border-radius:10px;padding:14px 16px 10px;box-shadow:var(--shadow)}
.template-grid article:hover{border-color:color-mix(in srgb,var(--accent) 50%,var(--border))}
.template-grid article b{font-size:14px;line-height:1.4}
.template-icon{display:grid;place-items:center;flex:none;width:30px;height:30px;border-radius:8px;background:var(--active);color:var(--accent)}
.template-grid article p{font-size:12.5px;line-height:1.6;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.template-grid article>.row:last-child{margin-top:auto;min-height:28px}
.template-grid article .link{font-weight:600;font-size:12.5px;height:28px;padding:0 6px}
.template-grid article .icon{width:26px;height:26px}
.template-empty{display:grid;place-content:center;justify-items:center;gap:10px;height:calc(100% - 50px);color:var(--muted)}
.template-note{color:var(--muted);font-size:12px;border-top:1px solid var(--border);padding-top:12px}
.template-note svg{color:var(--accent)}
.binding-list{max-height:49vh}
@media(max-width:940px){
 .template-main{grid-template-columns:146px minmax(0,1fr);gap:12px}
 .template-grid{grid-template-columns:minmax(0,1fr)}
}
@media(max-height:750px){
 .template-main{height:calc(88vh - 177px)}
 .template-library{gap:10px}
 .template-grid{gap:8px}
 .template-grid article{padding:10px 12px 8px;gap:5px}
 .template-note{padding-top:8px}
}
</style>
