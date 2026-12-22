<script setup lang="ts">
import {computed,nextTick,ref} from 'vue'
import {ArrowDown,ArrowUp,ChevronDown,ChevronRight,Folder,FolderInput,FolderMinus,FolderPlus,GripVertical,PanelTop,PenLine,RotateCcw,Star} from '@lucide/vue'
import ActionMenu from '../shared/ActionMenu.vue'
import {confirmAction} from '../shared/browser'
import {t} from '../i18n'
import {keyOf,locate,type Favorite} from '../domain/favorites'
import {favorites,pinGroups,atDefault,navigationOrder,visiblePages as pages,togglePin,movePin,removeGroup,resetOrder,
 groupError,saveGroup,usePinDrag,storageWarning} from './navigation'

defineProps<{current:string}>()
defineEmits<{select:[id:string],browse:[]}>()
const {dragging,target,start,over,drop,clear,mark}=usePinDrag()
// The scroller may move between press and dragstart. Keep the row the user pressed.
let pressed=''
function begin(e:DragEvent,id:string){
 start(e,pressed||id)
 pressed=''
}
function leaveList(e:DragEvent){
 if(!(e.relatedTarget instanceof Node&&(e.currentTarget as HTMLElement).contains(e.relatedTarget)))target.value=undefined
}
const folded=ref(new Set<string>())
const rows=computed(()=>{
 const flat:{item:Favorite,id:string,parent:string,index:number,count:number}[]=[]
 for(const [i,e] of favorites.value.entries()){
  flat.push({item:e,id:keyOf(e),parent:'',index:i,count:favorites.value.length})
  if(typeof e==='string'||folded.value.has(e.id))continue
  e.tools.forEach((id,index)=>flat.push({item:id,id,parent:e.id,index,count:e.tools.length}))
 }
 return flat
})
const tree=ref<HTMLOListElement>()
const nameInput=ref<HTMLInputElement>()
const editor=ref<{id:string,tool:string}>()
const groupName=ref('')
const issue=computed(()=>groupError(groupName.value,editor.value?.id))
const actions=ref<InstanceType<typeof ActionMenu>>()
const moving=ref('')
const destinations=computed(()=>{
 const id=moving.value,parent=locate(favorites.value,id)?.parent
 return [
  {label:'直接显示在顶栏',icon:PanelTop,disabled:!parent,run:()=>move(id,'')},
  ...pinGroups.value.map(g=>({label:g.name,literal:true,icon:Folder,disabled:g.id===parent,run:()=>move(id,g.id)})),
  {label:'新建分组',icon:FolderPlus,divider:true,run:()=>edit('',id)}
 ]
})
function toggle(id:string){
 if(folded.value.has(id))folded.value.delete(id)
 else folded.value.add(id)
}
function moveMenu(e:MouseEvent,id:string){
 moving.value=id
 actions.value?.open(e)
}
function reveal(id:string){
 nextTick(()=>tree.value?.querySelector<HTMLElement>('[data-row="'+id+'"]')?.scrollIntoView({block:'nearest'}))
}
function move(id:string,parent:string,index?:number){
 movePin(id,parent,index)
 folded.value.delete(parent)
 reveal(id)
}
function edit(id='',tool=''){
 editor.value={id,tool}
 groupName.value=pinGroups.value.find(g=>g.id===id)?.name??''
 nextTick(()=>{nameInput.value?.focus();nameInput.value?.select()})
}
function commit(){
 if(!editor.value||issue.value)return
 const id=saveGroup(groupName.value,editor.value.id,editor.value.tool)
 if(!id)return
 editor.value=undefined
 reveal(id)
}
async function dissolve(id:string,name:string){
 const layout=favorites.value
 if(!await confirmAction(t('解散分组'),t('解散分组「{0}」？组内工具将按原顺序直接显示在顶栏。',[name])))return
 if(!tree.value||favorites.value!==layout)return
 removeGroup(id);folded.value.delete(id)
 if(editor.value?.id===id)editor.value=undefined
}
function finish(e:DragEvent,id:string){
 const parent=target.value?.parent
 if(parent)folded.value.delete(parent)
 drop(e,id)
}
function backToTop(e:DragEvent){
 if(!dragging.value||!locate(favorites.value,dragging.value)?.parent)return
 e.preventDefault()
 if(e.dataTransfer)e.dataTransfer.dropEffect='move'
 target.value={key:'root',side:'inside',parent:'',index:favorites.value.length}
 if(e.type==='drop'){move(dragging.value,'');clear()}
}
</script>
<template>
 <section class="favorite-panel" :aria-label="$t('我的常用')">
  <header class="favorite-head">
   <div class="row">
    <h2>{{ $t("我的常用") }} <small>{{ $t("{0} 个工具 · {1} 个分组", [navigationOrder.length, pinGroups.length]) }}</small></h2>
    <span class="flex"/>
    <button class="quiet" :disabled="atDefault||!!editor" @click="resetOrder"><RotateCcw/>{{ $t("恢复默认顺序") }}</button>
    <button class="primary" :disabled="!!editor" @click="edit()"><FolderPlus/>{{ $t("新建分组") }}</button>
   </div>
   <form v-if="editor" class="favorite-edit" @submit.prevent="commit" @keydown.esc.stop.prevent="editor=undefined">
    <label>{{editor.id?$t("重命名分组"):$t("分组名称")}}<input :aria-label="$t('分组名称')" ref="nameInput" :placeholder="$t('例如 商品图片')" v-model="groupName" maxlength="30"></label>
    <small class="warning" v-if="issue&&groupName">{{$t(issue)}}</small>
    <span class="flex"/>
    <button type="button" @click="editor=undefined">{{ $t("取消") }}</button>
    <button class="primary" :disabled="!!issue">{{editor.id?$t("保存修改"):$t("确认创建")}}</button>
   </form>
   <p v-else-if="storageWarning" class="warning" role="status">{{ $t("本地存储不可用，修改仅在当前窗口有效。") }}</p>
   <p v-else>{{ $t("拖动工具或分组调整顶栏顺序。把工具拖到组名上，即可在顶栏下拉菜单中打开。") }}</p>
  </header>
  <ol :aria-label="$t('常用工具排序')" ref="tree" :class="{reordering:!!dragging}" @dragleave="leaveList">
   <li v-for="r in rows" :key="r.id" :data-row="r.id" :data-pin="typeof r.item==='string'?r.id:undefined"
    :data-pin-group="typeof r.item!=='string'?r.item.name:undefined"
    :class="[mark(r.item),{'favorite-group-head':typeof r.item!=='string',nested:r.parent,last:r.parent&&r.index===r.count-1,chosen:current===r.id}]"
    draggable="true" @pointerdown="pressed=r.id" @pointerup="pressed=''" @dragstart="begin($event,r.id)" @dragend="clear" @dragover="over($event,r.id)" @drop="finish($event,r.id)">
    <GripVertical class="grip"/>
    <template v-if="typeof r.item==='string'">
     <button type="button" class="quiet tool-open" :data-tool="r.id" :aria-label="$t(pages[r.id].name)" @click="$emit('select',r.id)">
      <span class="tool-glyph"><component :is="pages[r.id].icon"/></span>
      <b>{{$t(pages[r.id].name)}}</b>
      <small v-if="pages[r.id].layout" class="tool-soon">{{ $t("待开发") }}</small>
      <small v-if="r.id===current" class="accent-text">{{ $t("当前") }}</small>
     </button>
     <small class="favorite-description">{{$t(pages[r.id].description)}}</small>
    </template>
    <template v-else>
     <button class="quiet folder-title" :aria-label="r.item.name" :aria-expanded="!folded.has(r.id)" @click="toggle(r.id)">
      <ChevronRight v-if="folded.has(r.id)"/><ChevronDown v-else/><Folder/>
      <b>{{r.item.name}}</b><small>{{r.item.tools.length}}</small>
     </button>
     <small class="favorite-description">{{r.item.tools.length?$t("顶栏下拉菜单"):$t("拖入工具后显示在顶栏")}}</small>
    </template>
    <span class="flex"/>
    <div class="row favorite-actions">
     <button class="icon quiet" :aria-label="$t('上移{0}',[typeof r.item==='string'?$t(pages[r.id].name):r.item.name])" :title="$t('上移')"
      :disabled="!r.index" @click="move(r.id,r.parent,r.index-1)"><ArrowUp/></button>
     <button class="icon quiet" :aria-label="$t('下移{0}',[typeof r.item==='string'?$t(pages[r.id].name):r.item.name])" :title="$t('下移')"
      :disabled="r.index===r.count-1" @click="move(r.id,r.parent,r.index+1)"><ArrowDown/></button>
     <template v-if="typeof r.item==='string'">
      <button class="icon quiet" :aria-label="$t('移动分组{0}',[$t(pages[r.id].name)])" :title="$t('移动到分组或顶栏')" aria-haspopup="menu" @click="moveMenu($event,r.id)"><FolderInput/></button>
      <button class="icon quiet unpin" :aria-label="$t('取消固定{0}',[$t(pages[r.id].name)])" :title="$t('取消固定')" @click="togglePin(r.id)"><Star fill="currentColor"/></button>
     </template>
     <template v-else>
      <button class="icon quiet" :aria-label="$t('重命名分组{0}',[r.item.name])" :title="$t('重命名分组')" @click="edit(r.id)"><PenLine/></button>
      <button class="icon quiet" :aria-label="$t('解散分组{0}',[r.item.name])" :title="$t('解散分组，保留工具')" @click="dissolve(r.id,r.item.name)"><FolderMinus/></button>
     </template>
    </div>
   </li>
  </ol>
  <div class="root-drop" v-if="pinGroups.length" :class="{inside:target?.key==='root'}" @dragover="backToTop" @drop="backToTop">
   <PanelTop/>{{ $t("拖到这里，直接显示在顶栏") }} </div>
  <div v-if="!navigationOrder.length" class="empty tool-empty">
   <Star/><b>{{ $t("点击工具旁的星标，固定到顶栏") }}</b>
   <button @click="$emit('browse')">{{ $t("浏览工具箱") }}</button>
  </div>
  <ActionMenu ref="actions" :items="destinations"/>
 </section>
</template>
<style scoped>
.favorite-panel{--inset:12px;min-width:0}
.favorite-head{position:sticky;top:-18px;margin:-2px 0 12px;padding:5px 0 13px;background:var(--bg);z-index:1;border-bottom:1px solid var(--border)}
.favorite-head h2{margin:0;font-size:16px}
.favorite-head p{font-size:12px;margin-top:7px;color:var(--muted)}
.favorite-head .warning{color:var(--warn)}
.favorite-edit{display:flex;align-items:center;background:var(--soft);border-radius:8px;gap:10px;margin-top:10px;padding:12px}
.favorite-edit input{width:clamp(150px,20vw,260px)}
.favorite-panel ol{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:minmax(0,1fr);gap:5px}
.favorite-panel li{position:relative;border:1px solid var(--border);border-radius:8px;background:var(--bg);display:flex;align-items:center;gap:12px;min-width:0;padding:5px var(--inset);height:53px;cursor:grab;scroll-margin-top:100px}
.favorite-panel li:hover{border-color:var(--edge);background:var(--soft)}
.favorite-panel li.chosen{border-color:color-mix(in srgb,var(--accent) 38%,var(--border))}
.favorite-panel .grip{color:var(--low)}
.favorite-panel .tool-open,.folder-title{height:100%;justify-content:start;gap:10px;padding:0 4px;min-width:0;color:var(--ink)}
.favorite-panel .tool-glyph{width:29px;height:29px;border-radius:7px}
.favorite-panel .tool-glyph svg.lucide[width]{width:17px;height:17px}
.favorite-description,.folder-title b{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.favorite-panel .tool-soon{font-size:11px;padding:1px 5px;background:var(--wash);border-radius:4px;color:var(--secondary)}
.favorite-actions{gap:3px}
.favorite-actions .quiet{color:var(--muted);background:transparent;border-color:transparent}
.favorite-actions .unpin,.favorite-group-head .folder-title{color:var(--accent)}
.favorite-actions button:enabled:hover{color:var(--accent);background:var(--active)}
.favorite-panel li.favorite-group-head{background:var(--soft);border-color:var(--edge)}
.folder-title{max-width:45%}
.folder-title small{font-weight:500;background:var(--bg);padding:0 6px;border-radius:6px}
.favorite-panel li.nested{margin-left:32px}
.nested::before{content:"";position:absolute;left:-17px;width:12px;height:calc(100% + 7px);top:-7px;border-left:1px solid var(--edge)}
.nested::after{content:"";position:absolute;width:12px;left:-17px;top:50%;border-bottom:1px solid var(--edge)}
.nested.last::before{height:calc(50% + 7px)}
.favorite-panel .reordering li>*{pointer-events:none}
.favorite-panel .dragging{opacity:.48}
.favorite-panel li.before{box-shadow:0 -3px var(--accent)}
.favorite-panel li.after{box-shadow:0 3px var(--accent)}
.root-drop{display:flex;background:var(--bg);justify-content:center;align-items:center;color:var(--muted);gap:8px;margin-top:9px;min-height:41px;border-radius:8px;border:1px dashed var(--edge);font-size:12px}
.favorite-panel li.inside,.root-drop.inside{background:var(--active);border-color:var(--accent);color:var(--accent)}
@media(max-width:1160px){.favorite-head{top:-15px}.favorite-panel li{height:48px;gap:7px}}
@media(max-width:860px){.favorite-description,.favorite-head h2 small{display:none}.favorite-edit{flex-wrap:wrap}.favorite-panel{--inset:6px}}
</style>
