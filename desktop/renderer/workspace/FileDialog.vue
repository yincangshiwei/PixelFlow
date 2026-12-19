<script setup lang="ts">
import {computed,ref,onMounted,nextTick,shallowRef} from 'vue'
import {FolderOpen} from '@lucide/vue'
import {diagnostic,t} from '../i18n'
import type {FileRequest} from '../../host.mts'
import type {Responses} from '../../../contracts/responses.mts'
import {full,stem,join,type Item} from '../domain/catalog'
import {message,popup,inform} from '../shared/browser'
import Modal from '../shared/Modal.vue'
import {fileTitles,acceptChanges,folderCreated,undoRows,manage,showFile,type Request} from './fileActions'
import {recalculate} from './editor'
import {hasDraft,singleMode} from './mode'
import {items} from './materials'

const props=defineProps<{request:Request}>()
const {action,source,parent}=props.request
const batch=source.length>1
const first=source[0]
const output=action==='output'
const renaming=action==='rename'||output
const folder=action==='copy'||action==='move'
const title=computed(()=>t(batch&&action==='rename'?'批量重命名原文件':fileTitles[action]))
const name=ref(action==='mkdir'?t('新建文件夹'):!renaming||batch?'':(output&&first.outputName)||stem(first))
const reset=ref(false)
const start=ref(1),digits=ref(3)
const destination=ref('')
const numbering=ref(action==='copy')
const busy=ref(false),error=ref('')
const input=ref<HTMLInputElement>()
const info=ref<Responses['file.manage']>()
type Report={path:string,detail?:string,error?:string,destination?:string,source:Item}
const report=shallowRef<Report[]>([])
const failures=computed(()=>report.value.filter(row=>row.error))
const undo=[...undoRows.value]
const modeLabel=computed(()=>action==='trash'?t('移至回收站'):action==='mkdir'?t('创建'):output?t('应用'):t('核对并继续'))
const issue=computed(()=>{
 if(folder&&!destination.value)return t('请选择目标位置')
 if(!renaming&&action!=='mkdir'||reset.value)return ''
 if((!batch&&!name.value.trim())||/[\\/:*?"<>|\u0000-\u001f]/.test(name.value)||
   !batch&&(/[ .]$/.test(name.value)||/^(con|nul|aux|prn|com[1-9]|lpt[1-9])(\.|$)/i.test(name.value)))
   return t('请输入有效名称，不含路径、保留名或末尾空格和句点。')
 if(action==='rename'&&!batch&&name.value===stem(first))return t('请输入新名称')
 if(batch&&(!Number.isInteger(start.value)||start.value<0||start.value>999999999||!Number.isInteger(digits.value)||digits.value<1||digits.value>12))
   return t('请检查起始序号和位数')
 return ''
})
function newName(index:number){
 if(reset.value)return ''
 return batch?name.value+String(start.value+index).padStart(digits.value,'0'):name.value
}
function nextPath(item:Item,index:number){
 if(action==='rename')return join(item.dir,newName(index)+item.name.slice(stem(item).length))
 if(output)return newName(index)||t('恢复默认命名')
 if(folder&&destination.value)return join(destination.value,item.name)
 return ''
}
function requestFor(item:Item,index:number):FileRequest{
 const params={path:full(item),entry_id:item.id,source_version:item.version!}
 if(action==='trash'||action==='properties')return {...params,action}
 if(action==='copy'||action==='move'||action==='rename')
   return {...params,action,destination:nextPath(item,index),auto_number:numbering.value}
 throw Error(t('文件操作无效'))
}
const page=ref(0),size=40
const count=computed(()=>report.value.length||(action==='undo'?undo.length:source.length))
const rows=computed<Report[]>(()=>{
 const offset=page.value*size
 if(report.value.length)return report.value.slice(offset,offset+size)
 if(action==='undo')return undo.slice(offset,offset+size).map(row=>({path:row.path,detail:row.destination,source:first}))
 return source.slice(offset,offset+size).map((item,index)=>({path:full(item),detail:nextPath(item,index+offset),source:item}))
})
async function choose(){
 try{destination.value=await window.pixelHost.chooseOutput()||destination.value}
 catch(reason){error.value=message(reason)}
}
async function run(){
 if(busy.value||issue.value||report.value.length)return
 busy.value=true
 error.value=''
 try{
   if(action==='mkdir'){
     const path=await window.pixelHost.createFolder(parent!,name.value)
     if(path)folderCreated(path)
     return
   }
   if(output){
     const names=new Map(source.map((item,index)=>[item.id,newName(index)]))
     items.value=items.value.map(it=>names.has(it.id)?{...it,outputName:names.get(it.id)||undefined}:it)
     popup.value=''
     inform(t('已更新输出文件名，原文件未改动'))
     return
   }
   if(action!=='properties'&&action!=='copy'&&source.some(it=>hasDraft(it.id)))
     throw Error(t('请先保存或放弃未保存的单图编辑，再修改原文件。'))
   const requests=action==='undo'?undo:source.map(requestFor)
   const reply=await window.pixelHost.manageFiles(requests)
   if(!reply)return
   if(action==='properties'){
     info.value=reply.rows[0].done
     error.value=diagnostic(reply.rows[0].error||'')
     return
   }
   acceptChanges(action,requests,reply)
   const before=new Map(source.map(item=>[item.id,item]))
   report.value=reply.rows.map(({index,done,error})=>{
     const row=requests[index]
     return {source:before.get(row.entry_id)!,path:row.path,error:diagnostic(error||done?.warning||''),
       detail:action==='trash'&&done?t('已移至回收站'):done?.path,destination:action==='trash'?undefined:done?.path}
   })
   page.value=0
   if(report.value.length===1&&!failures.value.length&&action!=='copy'){
     popup.value=''
     inform(action==='trash'?t('已移至回收站'):t('文件已更新'))
   }
 }catch(reason){error.value=message(reason)}
 finally{
   busy.value=false
   if(action!=='properties')recalculate()
 }
}
onMounted(async()=>{
 if(action==='properties')await run()
 else{await nextTick();input.value?.focus();input.value?.select()}
})
</script>
<template>
<Modal :title="title" :locked="busy" :small="!batch&&action!=='undo'">
 <form class="file-form stack" @submit.prevent="run">
  <fieldset v-if="!report.length" class="stack" :disabled="busy">
   <template v-if="renaming||action==='mkdir'">
    <p v-if="parent">{{parent}}</p>
    <p v-if="output">{{singleMode?$t('设置另存时建议的文件名，原文件名保持不变。'):$t('只改变处理后保存的文件名。扩展名随输出格式确定，单独指定的名称优先于批量编号。')}}</p>
    <p v-if="action==='rename'">{{$t('直接修改磁盘上的文件名，保留扩展名和图片内容。')}}</p>
    <label>{{batch?$t('名称前缀'):$t('新名称')}}<input class="flex" type="text" ref="input" v-model="name" maxlength="240" :disabled="reset"/>
     <small v-if="action==='rename'&&!batch">{{first.name.slice(stem(first).length)}}</small>
    </label>
    <div class="row" v-if="batch&&!reset">
     <label>{{$t('起始序号')}}<input type="number" v-model.number="start" min="0" max="999999999"/></label>
     <label>{{$t('位数')}}<input type="number" v-model.number="digits" min="1" max="12"/></label>
    </div>
    <label v-if="output"><input type="checkbox" v-model="reset"/>{{$t('恢复默认命名')}}</label>
   </template>
   <template v-if="folder">
    <label>{{$t('目标文件夹')}}<input type="text" class="flex" readonly :value="destination"/>
     <button type="button" @click="choose"><FolderOpen/>{{$t('浏览')}}</button>
    </label>
    <small v-if="action==='copy'">{{$t('按原始文件复制，不应用预览效果。')}}</small>
   </template>
   <label v-if="folder||action==='rename'"><input type="checkbox" v-model="numbering"/>{{$t('遇到重名自动编号，关闭则跳过')}}</label>
   <p class="error" v-if="action==='trash'">{{singleMode?$t('将原文件移至系统回收站。若只想移出工作区，请取消并使用“移出此项”。'):$t('将下列磁盘原文件移至系统回收站。若只想移出工作区，请取消并使用“移出此项”或“移除所选”。')}}</p>
   <p v-if="action==='undo'">{{$t('恢复上次改名或移动前的路径。文件已变动或原路径被占用时将跳过。')}}</p>
  </fieldset>
  <div class="row spread" v-if="count>1">
   <b>{{$t('共 {0} 项',[count])}}</b>
   <span v-if="!report.length&&action!=='undo'" class="muted">{{$t('包括筛选外已勾选的素材')}}</span>
   <div class="row" v-if="count>size">
    <button type="button" :disabled="!page" @click="page--">{{$t('上一页')}}</button>
    <small>{{page+1}} / {{Math.ceil(count/size)}}</small>
    <button type="button" :disabled="(page+1)*size>=count" @click="page++">{{$t('下一页')}}</button>
   </div>
  </div>
  <p role="status" v-if="report.length" :class="failures.length?'warning':'ok'">{{$t('完成 {0} 项 · 未完成 {1} 项',[report.length-failures.length,failures.length])}}</p>
  <div class="file-list" v-if="count">
   <article v-for="row in rows" :key="row.path">
    <p>{{row.path}}</p>
    <p v-if="row.detail" class="row ok"><span class="flex">→ {{row.detail}}</span>
     <button type="button" class="link" v-if="row.destination" @click="showFile(row.destination)">{{$t('显示文件')}}</button>
    </p>
    <p v-if="row.error" class="error">{{row.error}}</p>
   </article>
  </div>
  <template v-if="info">
   <p>{{$t('大小')}}　{{info.size?.toLocaleString()}} B<br/>{{$t('修改时间')}}　{{new Date(info.mtime!*1000).toLocaleString()}}</p>
   <p v-if="info.temporary">{{$t('临时素材仅可复制、另存或移出列表')}}</p>
   <p v-else-if="info.readonly" class="warning">{{$t('文件只读，可复制或另存到有写入权限的目录。')}}</p>
   <p v-else>{{$t('未设置只读属性。实际操作时还会检查目录权限、文件版本和占用情况。')}}</p>
  </template>
  <p v-if="busy" role="status">{{$t('正在处理，请稍候…')}}</p>
  <p v-else-if="error||issue" class="error" role="alert">{{error||issue}}</p>
  <p v-if="failures.length" class="muted">{{$t('请核对权限、占用和目标位置。原件保留时可复制到其他目录。')}}</p>
  <div class="end">
   <button v-if="failures.length&&action!=='copy'&&action!=='undo'" type="button" @click="manage('copy',failures.map(row=>row.source))">{{$t('复制未完成项')}}</button>
   <button type="button" :disabled="busy" @click="popup=''">{{report.length||action==='properties'?$t('关闭'):$t('取消')}}</button>
   <button v-if="!report.length&&action!=='properties'" :class="action==='trash'?'danger':'primary'" :disabled="busy||!!issue" type="submit">{{modeLabel}}</button>
  </div>
 </form>
</Modal>
</template>
<style scoped>
.file-list{max-height:32vh;overflow:auto;border:1px solid var(--border);border-radius:8px;background:var(--soft)}
article{padding:8px 12px}
article+article{border-top:1px solid var(--border)}
.file-form input[type=number]{width:100px;padding:4px 8px;border:1px solid var(--edge);border-radius:6px}
.file-form .end{flex-wrap:wrap}
</style>
