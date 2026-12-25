<script setup lang="ts">
import {computed,ref} from 'vue'
import {Folder,FolderOpen,FolderPlus,ChevronRight,ChevronDown,Files,FolderSearch} from '@lucide/vue'
import {tree,created,leaf,within,folderCounts as counts,type Folder as Node} from './folders'
import {folderOnly,recursive,singleMode} from './mode'
import {viewDirectory as directory,results} from './gallery'
import {items,checked} from './materials'
import {running} from '../jobs/run'
import {policy} from './editor'
import {newFolder} from './fileActions'
import {inform,message,load,persist} from '../shared/browser'
const folded=ref(new Set<string>())
const width=ref(load('directoryWidth',184))
const roots=computed(()=>{
 const result:{node:Node,depth:number}[]=[]
 function walk(nodes:Node[],depth:number){
  for(const node of nodes){
   result.push({node,depth})
   if(!folded.value.has(node.path))walk(node.children,depth+1)
  }
 }
 walk(tree.value.roots,0)
 return result
})
function visit(path:string){
 directory.value=path
 if(!results.value&&!running.value&&!singleMode.value&&!policy.selected)folderOnly.value=!!path
}
function check(path:string,yes:boolean){
 if(running.value||singleMode.value)return
 const next=new Set(checked.value)
 for(const item of items.value)if(within(item,path,true))yes?next.add(item.id):next.delete(item.id)
 checked.value=next
}
async function add(){
 const path=await newFolder(directory.value)
 if(path){created.value.push(path);folded.value.delete(directory.value);visit(path)}
}
async function reveal(path:string){
 if(!path||path.startsWith('@'))return
 try{await window.pixelHost.revealFolder(path)}
 catch(error){inform(message(error))}
}
function drag(e:PointerEvent){
 const el=e.currentTarget as HTMLElement,base=width.value
 el.setPointerCapture(e.pointerId)
 el.onpointermove=ev=>width.value=Math.max(128,Math.min(350,base+ev.clientX-e.clientX))
 el.onlostpointercapture=()=>{el.onpointermove=null;persist('directoryWidth',width.value)}
}
</script>
<template>
 <aside class="folder-pane" :style="{width:width+'px'}" :aria-label="$t('素材目录')">
  <div class="row spread">
   <button class="quiet dir" :aria-pressed="!directory" @click="visit('')"><Files/>{{$t("全部素材")}} {{items.length}}</button>
   <button class="quiet icon" :disabled="running||!directory||directory.startsWith('@')" @click="add" :title="$t('新建文件夹')"><FolderPlus/></button>
  </div>
  <div class="branches">
   <div v-for="{node,depth} in roots" :key="node.path" class="branch row" :class="{here:directory===node.path}" :style="{paddingLeft:Math.min(depth*12,42)+'px'}" @contextmenu.prevent="reveal(node.path)">
    <button class="icon quiet fold" :style="{visibility:node.children.length?'visible':'hidden'}" :aria-expanded="!folded.has(node.path)" :title="$t('展开或折叠')" @click="folded.has(node.path)?folded.delete(node.path):folded.add(node.path)">
      <ChevronRight v-if="folded.has(node.path)"/><ChevronDown v-else/>
    </button>
    <input v-if="!singleMode" type="checkbox" :disabled="running||!node.count" :aria-label="$t('勾选整个目录')+leaf(node.path)" :checked="node.count>0&&counts.get(node.path)===node.count" :indeterminate="!!counts.get(node.path)&&counts.get(node.path)!==node.count" @change="check(node.path,($event.target as HTMLInputElement).checked)">
    <button class="quiet dir" :title="node.path" @click="visit(node.path)">
     <FolderOpen v-if="directory===node.path"/><Folder v-else/>
     <span>{{node.path.startsWith('@')?$t(leaf(node.path)):leaf(node.path)}}</span><small>{{node.count}}</small>
    </button>
   </div>
  </div>
  <div class="row spread bottom">
   <label><input type="checkbox" v-model="recursive" :disabled="running">{{$t("包含子目录")}}</label>
   <button class="icon quiet" v-if="directory&&!directory.startsWith('@')" :title="$t('在文件夹中显示')" @click="reveal(directory)"><FolderSearch/></button>
  </div>
  <div class="resize" @pointerdown="drag"></div>
 </aside>
</template>
<style scoped>
.folder-pane{flex:none;max-width:42%;position:relative;display:flex;flex-direction:column;gap:5px;padding:7px;border-right:1px solid var(--border);background:var(--bg)}
.branches{overflow:auto;flex:1}
.branch{gap:3px;border-radius:6px}
.branch.here,.branch.here button,.dir[aria-pressed=true]{color:var(--accent);background:var(--active)}
.dir{flex:1;min-width:0;justify-content:flex-start;gap:5px;padding-inline:4px;font-size:12px}
.dir span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dir small{margin-left:auto}
.fold.icon{width:17px;padding:0}
.folder-pane svg.lucide{width:14px;height:14px;flex:none}
.bottom{font-size:12px;border-top:1px solid var(--border);padding-top:7px}
.resize{position:absolute;right:-3px;top:0;bottom:0;cursor:col-resize;width:6px;z-index:2}
.resize:hover{background:var(--active)}
</style>
