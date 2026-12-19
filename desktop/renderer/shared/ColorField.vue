<script setup lang="ts">
import {ref,watch} from 'vue'
import {Pipette} from '@lucide/vue'
const color=defineModel<string>({required:true})
const hex=ref(color.value)
const field=ref<HTMLInputElement>()
watch(color,v=>{hex.value=v;field.value?.setCustomValidity('')})
function setHex(e:Event){
  const input=e.target as HTMLInputElement
  hex.value=input.value
  if(/^#[0-9a-f]{6}([0-9a-f]{2})?$/i.test(input.value)){
    color.value=input.value;input.setCustomValidity('')
  }else input.setCustomValidity('请填写 #RRGGBB 或 #RRGGBBAA')
}
</script>
<template>
 <div class="row color-control">
   <label class="color-chip" :style="{backgroundColor:color}" :title="$t('自定义颜色')">
    <Pipette/>
    <input type="color" :aria-label="$t('自定义颜色')" :value="color.slice(0,7)" @input="color=($event.target as HTMLInputElement).value.toUpperCase()">
   </label>
   <input ref="field" type="text" :aria-label="$t('背景色值')" class="hex" :value="hex" @input="setHex">
   <button type="button" class="white-swatch" :class="{picked:color.toUpperCase()==='#FFFFFF'}" :aria-label="$t('白色')" :title="$t('白色')" @click="color='#FFFFFF'"></button>
   <button type="button" class="checked-bg" :class="{picked:color.endsWith('00')&&color.length===9}" :aria-label="$t('透明')" :title="$t('透明')" @click="color='#FFFFFF00'"></button>
 </div>
</template>
