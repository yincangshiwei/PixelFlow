<script setup lang="ts">
import {computed} from 'vue'
import {mattingStatus,openRuntimeSettings,upscaleStatus,imageSrStatus} from './runtimeSettings'
import {diagnostic,t} from '../i18n'
const props=defineProps<{model?:string,engine?:string,readOnly?:boolean,hideStatus?:boolean}>()
const status=computed(()=>props.model?mattingStatus(props.model):props.engine==='imagesr'?imageSrStatus.value:upscaleStatus.value)
const caption=computed(()=>props.model?mattingStatus(props.model,t):diagnostic(status.value))
</script>
<template>
 <div class="row runtime-link">
  <small v-if="!hideStatus" :class="{warning:!status.startsWith('已就绪')}" :title="caption">{{caption}}</small>
  <button v-if="!readOnly" type="button" class="link" @click="openRuntimeSettings(model?'matting':'upscale',model)">{{model?$t("抠图模型配置"):$t("高清放大引擎")}}</button>
 </div>
</template>
<style scoped>
.runtime-link{flex-wrap:wrap;gap:4px 10px;font-size:12px}
.runtime-link small{margin:0}
</style>
