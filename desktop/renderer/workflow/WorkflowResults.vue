<script setup lang="ts">
import {computed,ref,shallowRef,watch,onBeforeUnmount} from 'vue'
import {Eye,FolderOpen,ChevronLeft,ChevronRight} from '@lucide/vue'
import {message} from '../shared/browser'
import {receipt,currentRun} from './execution'
import {trackPreview} from '../preview/pending'
const props=defineProps<{paths:string[]}>()
const path=ref(''),page=ref(0),url=ref(''),error=shallowRef<unknown>()
const offset=ref(0),chunk=100
const visible=computed(()=>props.paths.slice(offset.value,offset.value+chunk))
function move(next:number){
 offset.value=next
 path.value=''
 page.value=0
}
watch(()=>props.paths,()=>move(0))
const record=computed(()=>receipt.get(path.value))
const windowHost=window.pixelHost
let revision=0
onBeforeUnmount(()=>revision++)
watch([path,page,record],async()=>{
 const key=++revision,run=currentRun.value,selected=record.value
 url.value='';error.value=''
 if(!selected||!run)return
 try{
  const view=await trackPreview(window.pixelHost.engine['workflow.open']({run_id:run.run_id,path:path.value,
    output_version:selected.version,revision:key,viewport:{max_size:1280},page:page.value}))
  if(key===revision)url.value='pf-preview://image/'+view.resource_id
 }catch(e){if(key===revision)error.value=e}
})
</script>
<template>
 <div v-if="paths.length>chunk" class="row">
  <button class="quiet" :disabled="!offset" @click="move(offset-chunk)"><ChevronLeft/>{{ $t("上一组") }}</button>
  <span>{{offset+1}}–{{offset+visible.length}} / {{paths.length}}</span>
  <button class="quiet" :disabled="offset+chunk>=paths.length" @click="move(offset+chunk)">{{ $t("下一组") }}<ChevronRight/></button>
 </div>
 <div v-for="(file,i) in visible" :key="file" class="entry">
  <div class="row">
   <span class="flex">{{offset+i+1}}　{{file}}</span>
   <template v-if="receipt.has(file)">
    <button class="link" @click="path=path===file?'':file;page=0"><Eye/>{{path===file?$t("收起"):$t("回看")}}</button>
    <button class="link" @click="windowHost.reveal(file)"><FolderOpen/>{{ $t("定位") }}</button>
   </template>
  </div>
  <template v-if="path===file">
   <div v-if="record&&record.pages>1" class="row">
    <button class="quiet" :disabled="!page" @click="page--"><ChevronLeft/>{{ $t("上一页") }}</button>
    <span>{{page+1}} / {{record.pages}}</span>
    <button class="quiet" :disabled="page+1>=record.pages" @click="page++">{{ $t("下一页") }}<ChevronRight/></button>
   </div>
   <small v-if="error" class="warning">{{message(error)}}</small>
   <img v-else-if="url" :src="url" :alt="$t('工作流已提交文件')" @error="error='预览已过期，请重新打开'">
   <small v-else>{{ $t("正在读取磁盘文件…") }}</small>
  </template>
 </div>
</template>
<style scoped>
.entry span{overflow-wrap:anywhere;user-select:text}
.entry img{display:block;max-width:100%;max-height:42vh;margin:6px auto}
</style>
