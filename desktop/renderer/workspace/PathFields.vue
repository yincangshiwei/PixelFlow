<script setup lang="ts">
import {computed} from 'vue'
import {FolderOpen} from '@lucide/vue'
import {modes,outputMode,type FileOutput,type Policy} from '../domain/plan'

const props=defineProps<{policy:Policy,file?:FileOutput,matting?:boolean,disabled?:boolean,linked?:string,group?:string,
 upstream?:string,inherit?:boolean,replacing?:boolean,subfolder?:string,destination?:string}>()
const emit=defineEmits<{browse:[],inherit:[],'before-change':[]}>()
// A connected directory takes precedence without overwriting the local settings.
const connected=computed(()=>props.linked!==undefined)
const mode=computed(()=>connected.value?'custom':props.inherit?'upstream':outputMode(props.policy,props.file))
const source=computed(()=>mode.value==='copy'||mode.value==='overwrite')
const visibleModes=computed(()=>(Object.keys(modes) as (keyof typeof modes)[]).filter(key=>
  !(props.file&&key==='overwrite'||props.file==='info'&&key==='copy')))
const folder=computed(()=>props.destination||(props.inherit?props.upstream:connected.value?props.linked:props.policy.desktop))
</script>
<template>
 <fieldset :id="group?group+'-output-fields':'output-fields'" :disabled="disabled" class="output-fields">
  <div class="row path-modes" @change.capture="emit('before-change')">
    <label v-if="upstream!==undefined&&!connected" :title="upstream">
      <input type="radio" value="upstream" :name="group+'-mode'" :checked="inherit" @change="emit('inherit')">{{ $t("上游目录") }} </label>
    <label v-for="key in visibleModes" :key="key" :class="{danger:key==='overwrite'&&mode===key}">
      <input type="radio" :value="key" :checked="mode===key" @change="policy.mode=key" :name="group?group+'-mode':'mode'" :disabled="connected">{{$t(modes[key])}}
    </label>
  </div>
  <div class="row path" v-if="!source">
   <div v-if="connected||inherit||mode==='desktop'" class="desktop-path linked-directory" :title="folder">
    <span>{{folder||$t("等待上游提供目录")}}</span>
    <small>{{connected?$t("目录连线"):replacing?$t("沿用上游文件名"):inherit?$t("跟随上游"):$t("系统桌面")}}</small>
   </div>
   <template v-else>
    <input type="text" v-model="policy.custom" :aria-label="$t('输出目录')" :placeholder="$t('输入自定义输出目录')"
           :class="{invalid:!policy.custom.trim()}" @focus="emit('before-change')">
    <small v-if="subfolder&&policy.sub" class="accent-text" :title="destination">＋ {{subfolder}}</small>
    <button type="button" @click="emit('browse')"><FolderOpen/>{{ $t("浏览") }}</button>
   </template>
  </div>
  <div class="source-hint" :class="{warning:mode==='overwrite'}" v-else>
   {{mode==='overwrite'?$t("同路径将覆盖原图，RAW 另存。"):file==='rename'?$t('另存副本，保留原文件和扩展名。'):$t("在每项源文件目录另存，自动避让同名。")}}
  </div>
  <div class="row output-flags" @change.capture="emit('before-change')">
   <template v-if="!source&&!replacing">
    <label :title="$t('在输出目录下建立 ')+(subfolder||'PixelFlow_output')+$t(' 文件夹')"><input type="checkbox" v-model="policy.sub">{{ $t("自动建子目录") }}</label>
    <label v-if="file!=='info'" :title="$t('按导入文件夹的相对路径重建子目录')"><input type="checkbox" v-model="policy.keep">{{ $t("保留目录结构") }}</label>
    <label v-if="!file"><input type="checkbox" v-model="policy.replace">{{ $t("覆盖同名") }}</label>
   </template>
   <label v-if="matting"><input type="checkbox" v-model="policy.matting">{{ $t("保留抠图结果") }}</label>
   <slot/>
  </div>
 </fieldset>
</template>
<style scoped>
.linked-directory{min-width:0}
.linked-directory span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
</style>
