<script setup lang="ts">
import {defineAsyncComponent,onMounted,onBeforeUnmount} from 'vue'
import {fileBusy,manage,operation} from './fileActions'
import {popup} from '../shared/browser'
import {focused,results,visible} from './gallery'
const FileDialog=defineAsyncComponent(()=>import('./FileDialog.vue'))

function shortcut(event:KeyboardEvent){
 if(event.defaultPrevented||event.isComposing||event.repeat||event.ctrlKey||event.altKey||event.metaKey||event.shiftKey||
    event.key!=='F2'||fileBusy.value||results.value||popup.value)return
 const target=event.target
 if(!(target instanceof HTMLElement)||target.isContentEditable||target.closest('input:not([type=checkbox]),textarea,select,[role=menu]'))return
 if(target!==document.body&&!target.closest('.studio'))return
 const index=target.closest<HTMLElement>('.file-row')?.dataset.index
 const item=index===undefined?focused.value:visible.value[Number(index)]
 if(!item)return
 event.preventDefault()
 manage('rename',[item])
}
onMounted(()=>window.addEventListener('keydown',shortcut))
onBeforeUnmount(()=>window.removeEventListener('keydown',shortcut))
</script>
<template>
 <FileDialog v-if="popup==='files'&&operation" :key="operation.action" :request="operation"/>
</template>
