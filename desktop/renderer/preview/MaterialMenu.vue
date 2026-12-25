<script setup lang="ts">
import {computed,ref} from 'vue'
import {CheckSquare,Copy,FolderCheck,Info,Scan,Trash2,Grid2x2,Columns2,Square,FolderOpen,FileSearch,SlidersHorizontal,ListMinus} from '@lucide/vue'
import {resultIndex,hidePreviews} from '../workspace/resultPreviews'
import {fileMenu,fileBusy,manage,showFile} from '../workspace/fileActions'
import {singleMode,editingSingle} from '../workspace/mode'
import {full,type Item} from '../domain/catalog'
import {copy} from '../shared/browser'
import {filePage} from '../workspace/navigation'
import {active} from '../workspace/materials'
import {mode,stage,compare,refreshSource} from '../workspace/editor'
import {pick,inspect,results,focused as current,previousMode,selectVisible,target,completed,toggle,dropEntries,canSelect,isSelected,tryCurrent} from '../workspace/gallery'
import {running} from '../jobs/run'
import ActionMenu from '../shared/ActionMenu.vue'
const menu=ref<InstanceType<typeof ActionMenu>>()
function open(event:MouseEvent|KeyboardEvent,it:Item){
 if(event.target instanceof HTMLInputElement)return
 active.value=it.id
 menu.value?.open(event)
}
defineExpose({open})
const actions=computed(()=>{
 const it=current.value
 if(!it)return []
 const isChecked=isSelected(it.id)
 const single=mode.value==='single'
 const path=target(it)
 const locked=running.value||fileBusy.value
 const comparing=single&&compare.value&&stage.value!=='source'
 return [
  ...(singleMode.value?[]:[
  {label:single?'返回总览':'单张查看',icon:single?Grid2x2:Scan,run:()=>{if(single)mode.value=previousMode.value;else pick(it.id)}},
  ...(filePage.value?[]:stage.value==='source'?[{label:'单张试调',icon:SlidersHorizontal,disabled:locked,run:tryCurrent}]:
  [{label:comparing?'结束对比':'与原图对比',icon:Columns2,disabled:results.value&&!completed(it),run:()=>{
   pick(it.id);compare.value=!comparing
  }}]),
  {label:isChecked?'取消勾选此项':'勾选此项',icon:isChecked?Square:CheckSquare,divider:true,disabled:locked||!canSelect(it.id),run:()=>toggle(it.id)},
  {label:'勾选同目录可见项',icon:FolderCheck,disabled:locked||!canSelect(it.id),run:()=>selectVisible(true,it.dir)},
  ]),
  ...(results.value?[]:[{label:'刷新原图',icon:Scan,disabled:locked,run:()=>refreshSource(it)}]),
  {label:'素材详情',icon:Info,divider:true,run:()=>inspect(it)},
  ...(results.value?[]:[{label:'文件属性',icon:FileSearch,disabled:locked,run:()=>manage('properties',[it])}]),
  {label:it.origin?'在文件夹中显示缓存文件':'在文件夹中显示原图',icon:FolderOpen,run:()=>showFile(full(it))},
  ...(results.value?[{label:'在文件夹中显示成片',icon:FolderOpen,disabled:!path||!completed(it),run:()=>showFile(path)}]:[]),
  {label:'复制源路径',icon:Copy,run:()=>copy(full(it))},
  ...(singleMode.value||filePage.value?[]:[{label:results.value?'复制本批目标路径':'复制预计输出路径',icon:Copy,disabled:!path,run:()=>copy(path)}]),
  ...(results.value?[{label:'移出预览',icon:ListMinus,divider:true,disabled:locked,run:()=>{
   const row=resultIndex.value.get(it.id)
   if(row)return hidePreviews([row.order],'移出预览')
  }}]:editingSingle.value?[]:fileMenu([it])),
  ...(results.value?[]:[{label:'移出此项',icon:Trash2,danger:true,divider:true,disabled:locked,run:()=>dropEntries([it.id])}])
 ]
})
</script>
<template><ActionMenu ref="menu" :items="actions"/></template>
