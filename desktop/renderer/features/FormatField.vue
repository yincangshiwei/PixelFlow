<script setup lang="ts">
import {computed} from 'vue'
import type {Feature} from '../domain/catalog'
import {formatLabel,formatOptions,outputFormat,setOutputFormat,type FormatParams} from '../domain/formats'

const props=defineProps<{feature:Feature,params:FormatParams,disabled?:boolean,label?:string}>()
const emit=defineEmits<{'before-change':[],change:[value:string]}>()
const options=computed(()=>formatOptions(props.feature))
const current=computed(()=>outputFormat(props.feature,props.params))
const caption=computed(()=>props.label??(props.feature==='img2doc'?'文档格式':'图片格式'))
function change(event:Event){
 const value=(event.target as HTMLSelectElement).value
 if(props.disabled||value===current.value)return
 emit('before-change')
 setOutputFormat(props.feature,props.params,value)
 emit('change',value)
}
</script>
<template>
 <label class="format">{{$t(caption)}}
  <select v-if="options.length" :value="current" :aria-label="$t(caption)" :disabled="disabled"
          :title="(feature==='img2doc'?$t('切换格式时同步更新页面宽高'):undefined)" @change="change">
   <option v-for="fmt in options" :key="fmt" :value="fmt">{{fmt.toUpperCase()}}</option>
  </select>
  <b v-else>{{$t(formatLabel(feature,params))}}</b>
 </label>
</template>
