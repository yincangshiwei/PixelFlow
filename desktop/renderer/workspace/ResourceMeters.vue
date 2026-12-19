<script setup lang="ts">
import {computed,shallowRef,watch} from 'vue'
import {t} from '../i18n'
import {readResources} from './runtimeSettings'
import {background} from '../preview/pending'
import type {MemoryUsage,ResourceSnapshot} from '../../../contracts/responses.mts'

const snapshot=shallowRef<ResourceSnapshot>()
watch(background,(hidden,_,cleanup)=>{
 let stopped=false,timer=0
 cleanup(()=>{stopped=true;clearTimeout(timer)})
 if(hidden)return
 async function sample(){
   try{
     const current=await readResources()
     if(!stopped)snapshot.value=current
   }catch{snapshot.value=undefined}
   if(!stopped)timer=window.setTimeout(sample,2000)
 }
 void sample()
},{immediate:true})
function memory(label:string,value?:MemoryUsage|null,name?:string){
 const amount=(n:number)=>(n/2**30).toFixed(1)
 return {label,percent:value?Math.round(value.used*100/value.total):null,
   detail:value?[name,amount(value.used)+' / '+amount(value.total)+' GiB'].filter(Boolean).join(' · '):''}
}
const meters=computed(()=>{
 const data=snapshot.value
 return [
  {label:'CPU',percent:data?.cpu??null,detail:t('整机 CPU 使用率')},
  memory(t('内存'),data?.memory),
  memory(t('显存'),data?.gpu,data?.gpu?.name),
 ].map(item=>{
  const shown=item.percent===null?'—':item.percent+'%'
  return {...item,shown,title:item.label+' '+shown+' · '+(item.percent===null?t('暂无可用读数'):item.detail)}
 })
})
</script>
<template>
 <div class="resource-meters" role="group" :aria-label="$t('整机资源占用')">
  <span v-for="item in meters" :key="item.label" class="meter" :title="item.title" :aria-label="item.title" role="img">
   <span class="ring" :class="{high:(item.percent||0)>=90}" :style="{'--value':(item.percent||0)+'%'}">
    <span>{{item.shown}}</span>
   </span>
   <span>{{ item.label }}</span>
  </span>
 </div>
</template>
<style scoped>
.resource-meters{display:flex;align-items:center;gap:14px;flex-shrink:0;line-height:1;color:var(--muted);font-size:12px}
.meter{display:flex;align-items:center;gap:5px;white-space:nowrap}
.ring{display:grid;place-items:center;width:38px;aspect-ratio:1;border-radius:50%;font-size:11px;font-weight:600;color:var(--ink);
 background:conic-gradient(var(--accent) var(--value), var(--border) 0)}
.high{background:conic-gradient(var(--warn) var(--value), var(--border) 0)}
.ring>span{width:calc(100% - 5px);aspect-ratio:1;display:grid;place-items:center;border-radius:50%;background:var(--bg)}
@media(max-width:1250px){
 .resource-meters{gap:8px;font-size:10px}
 .meter{flex-direction:column;gap:2px}
 .ring{width:33px;font-size:10px}
}
</style>
