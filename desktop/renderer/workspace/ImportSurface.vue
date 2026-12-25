<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount} from 'vue'
import {FolderInput} from '@lucide/vue'
import {importLocked,importing,receiveTransfer} from './imports'
const hovering=ref(false)
function hasFiles(data:DataTransfer|null):data is DataTransfer{
 return !!data&&(data.types.includes('Files')||data.files.length>0||Array.from(data.items).some(item=>item.kind==='file'))
}
function paste(e:ClipboardEvent){
 if(importLocked()||!e.clipboardData||e.defaultPrevented)return
 if(e.target instanceof HTMLElement&&(e.target.isContentEditable||e.target.closest('input:not([type=radio],[type=checkbox]),textarea,dialog')))return
 e.preventDefault()
 receiveTransfer(e.clipboardData,true)
}
function drag(e:DragEvent){
 if(!hasFiles(e.dataTransfer))return
 e.preventDefault()
 hovering.value=!importLocked()
 // 有些拖放来源只允许引用。导入不能向来源端报告已移动文件。
 const allowed=e.dataTransfer.effectAllowed
 e.dataTransfer.dropEffect=!hovering.value?'none':allowed==='link'||allowed==='linkMove'?'link':'copy'
}
function leave(e:DragEvent){
 if(!e.relatedTarget)hovering.value=false
}
function drop(e:DragEvent){
 hovering.value=false
 if(!hasFiles(e.dataTransfer))return
 e.preventDefault()
 if(!importLocked())receiveTransfer(e.dataTransfer)
}
onMounted(()=>{
 window.addEventListener('paste',paste)
 window.addEventListener('dragenter',drag)
 window.addEventListener('dragover',drag)
 window.addEventListener('dragleave',leave)
 window.addEventListener('drop',drop)
})
onBeforeUnmount(()=>{
 window.removeEventListener('paste',paste)
 window.removeEventListener('dragenter',drag)
 window.removeEventListener('dragover',drag)
 window.removeEventListener('dragleave',leave)
 window.removeEventListener('drop',drop)
})
</script>
<template>
 <div v-if="hovering" class="drop-target"><div><FolderInput/>{{ $t("松开以添加到素材列表") }}<small>{{ $t("支持图片、文件夹及其快捷方式，也可从文档抽图") }}</small></div></div>
 <div v-if="importing" class="toast" role="status">{{ $t("正在读取素材和内嵌图片…") }}</div>
</template>
<style scoped>
.drop-target{position:fixed;inset:8px;z-index:15;border:2px dashed var(--accent);background:color-mix(in srgb,var(--active) 70%,transparent);display:grid;place-items:center;pointer-events:none;border-radius:12px}
.drop-target>div{display:grid;justify-items:center;gap:7px;padding:20px 32px;border-radius:12px;background:var(--bg);color:var(--accent);box-shadow:var(--shadow);font-size:16px;font-weight:600}
.drop-target svg.lucide{width:28px;height:28px}
.drop-target small{font-weight:400}
</style>
