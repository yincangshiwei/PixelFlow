<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {t} from '../i18n'
const props=withDefaults(defineProps<{label:string,min?:number,max?:number,unit?:string,decimal?:boolean,compact?:boolean}>(),{min:0,max:99999,unit:''})
const value=defineModel<number>({required:true})
const field=ref<HTMLInputElement>()
const text=ref(String(value.value))
const invalid=ref(false)
const error=computed(()=>{
  if(!invalid.value)return ''
  const args=[props.label,props.min,props.max]
  return props.decimal?t('{0}需为 {1} 至 {2} 的数值',args):t('{0}需为 {1} 至 {2} 的整数',args)
})
watch(error,message=>field.value?.setCustomValidity(message),{flush:'sync'})
let initial=value.value
let editing=false
function focus(){editing=true;initial=value.value}
function blur(){editing=false;if(!error.value)reset()}
function reset(){
  text.value=String(value.value)
  invalid.value=false
}
watch(value,()=>{ if(!editing)reset() })
function input(event:Event){
  const raw=(event.target as HTMLInputElement).value
  text.value=raw
  const ok=props.decimal?/^-?\d+(\.\d+)?$/.test(raw):/^-?\d+$/.test(raw)
  const n=Number(raw)
  invalid.value=!ok||n<props.min||n>props.max
  if(!invalid.value)value.value=n
}
function cancel(){
  value.value=initial
  text.value=String(initial)
  invalid.value=false
  field.value?.blur()
}
</script>
<template>
  <label class="field" :class="{compact,'short-value':!decimal&&max<1000&&min>-1000,'with-unit':!!unit,'long-value':decimal||max>=100000}">
    <span>{{label}}</span>
    <span class="value-box" :class="{invalid:error}">
      <input ref="field" type="text" :aria-label="label" :inputmode="decimal?'decimal':'numeric'" :value="text"
        autocomplete="off" spellcheck="false" :aria-invalid="!!error"
        @focus="focus" @input="input" @blur="blur"
        @keydown.enter.prevent="field?.blur()" @keydown.esc.stop.prevent="cancel">
      <small v-if="unit">{{unit}}</small>
    </span>
    <small class="invalid-msg" v-if="error">{{error}}</small>
  </label>
</template>
