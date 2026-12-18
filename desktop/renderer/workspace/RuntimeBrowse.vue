<script setup lang="ts">
import {ref} from 'vue'
import {FolderOpen} from '@lucide/vue'
import {inform} from '../shared/browser'

const props=defineProps<{label:string,accept?:string}>()
const emit=defineEmits<{pick:[path:string]}>()
const picker=ref<HTMLInputElement>()
async function browse(){
 if(props.accept){picker.value?.click();return}
 try{
  const path=await window.pixelHost.chooseRuntimeDirectory()
  if(path)emit('pick',path)
 }catch{inform('无法选择目录，请直接填写绝对路径')}
}
function selected(){
 const input=picker.value
 const file=input?.files?.[0]
 if(!input||!file)return
 const path=window.pixelHost.filePath(file)
 if(path)emit('pick',path)
 else inform('请选择本机文件')
 input.value=''
}
</script>
<template>
 <input ref="picker" hidden type="file" :accept="accept" :webkitdirectory="accept?undefined:''" @change="selected">
 <button :title="label" @click="browse"><FolderOpen/>{{label}}</button>
</template>
