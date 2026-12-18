<script setup lang="ts">
import {ref,watch} from 'vue'
const props=withDefaults(defineProps<{label:string,min?:number,max?:number,unit?:string,decimal?:boolean,compact?:boolean}>(),{min:0,max:99999,unit:''})
const value=defineModel<number>({required:true})
const field=ref<HTMLInputElement>()
const text=ref(String(value.value))
const error=ref('')
let initial=value.value
let editing=false
function focus(){editing=true;initial=value.value}
function blur(){editing=false;if(!error.value)reset()}
function setError(message=''){
  error.value=message
  field.value?.setCustomValidity(message)
}
function reset(){
  text.value=String(value.value)
  setError()
}
watch(value,()=>{ if(!editing)reset() })
function input(event:Event){
  const raw=(event.target as HTMLInputElement).value
  text.value=raw
  const ok=props.decimal?/^-?\d+(\.\d+)?$/.test(raw):/^-?\d+$/.test(raw)
  const n=Number(raw)
  if(!ok||n<props.min||n>props.max){
    setError(`${props.label}需为 ${props.min} 至 ${props.max} 的${props.decimal?'数值':'整数'}`)
    return
  }
  setError()
  value.value=n
}
function cancel(){
  value.value=initial
  text.value=String(initial)
  setError()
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
