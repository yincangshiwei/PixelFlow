<script setup lang="ts">
import {computed} from 'vue'
import {mattingStatus,openRuntimeSettings,upscaleStatus,imageSrStatus} from './runtimeSettings'
const props=defineProps<{model?:string,engine?:string,readOnly?:boolean}>()
const status=computed(()=>props.model?mattingStatus(props.model):props.engine==='imagesr'?imageSrStatus.value:upscaleStatus.value)
</script>
<template>
 <div class="row runtime-link">
  <small :class="{warning:!status.startsWith('已就绪')}" :title="status">{{status}}</small>
  <button v-if="!readOnly" type="button" class="link" @click="openRuntimeSettings(model?'matting':'upscale',model)">{{model?'抠图模型配置':'高清放大引擎'}}</button>
 </div>
</template>
<style scoped>
.runtime-link{flex-wrap:wrap;gap:4px 10px;font-size:12px}
.runtime-link small{margin:0}
</style>
