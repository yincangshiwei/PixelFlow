<script setup lang="ts">
import {computed,ref,watch} from 'vue'
const props=defineProps<{names:string[],ordered?:boolean}>()
const open=ref(false),page=ref(0)
const size=100
const pages=computed(()=>Math.ceil(props.names.length/size))
const rows=computed(()=>props.names.slice(page.value*size,(page.value+1)*size))
watch(()=>props.names,()=>{page.value=0})
function toggle(event:Event){
 open.value=(event.currentTarget as HTMLDetailsElement).open
}
</script>
<template>
 <details @toggle="toggle">
  <summary>{{ $t("{0} 张输入{1}", [names.length, ordered?$t(" · 按页面顺序"):'']) }}</summary>
  <template v-if="open">
   <div v-if="pages>1" class="row">
    <button type="button" :disabled="!page" @click="page--">{{ $t("上一组") }}</button>
    {{page+1}} / {{pages}}
    <button type="button" :disabled="page>=pages-1" @click="page++">{{ $t("下一组") }}</button>
   </div>
   <div v-for="(name,index) in rows" :key="index">{{name}}</div>
  </template>
 </details>
</template>
