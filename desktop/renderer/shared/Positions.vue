<script setup lang="ts">
import {positions,placeNames} from '../domain/catalog'
import {direction,gridStep} from '../preview/placement'
const pos=defineModel<string>({required:true})
function move(e:KeyboardEvent,index:number){
 const d=direction(e.key)
 if(!d||e.defaultPrevented||e.altKey||e.metaKey||e.ctrlKey||e.isComposing)return
 e.preventDefault()
 const next=gridStep(index,d)
 pos.value=positions[next]
 const button=e.currentTarget as HTMLButtonElement
 ;(button.parentElement?.children[next] as HTMLButtonElement)?.focus({preventScroll:true})
}
</script>
<template><div class="anchor-pad"><button v-for="(key,i) in positions" :key="key" type="button" :aria-label="$t(placeNames[i])" :title="$t(placeNames[i])" :aria-pressed="pos===key" @click="pos=key" @keydown="move($event,i)"><i/></button></div></template>
