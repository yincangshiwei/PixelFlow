<script setup lang="ts">
import {computed,ref} from 'vue'
import {Globe,Network,RotateCcw} from '@lucide/vue'
import {mirrors,proxies,runtime,configure} from './runtimeSettings'

const props=defineProps<{kind:'mirror'|'proxy'}>()
const proxy=props.kind==='proxy'
const presets=proxy?proxies:mirrors
const value=ref(runtime[props.kind])
const selected=ref(presets.findIndex(([,url])=>url===value.value))
const error=computed(()=>{
 const text=value.value.trim()
 if(!text)return ''
 try{
  const url=new URL(text)
  if(/^https?:\/\//i.test(text)&&!url.username&&!url.password&&!url.search&&!url.hash&&!/\s/.test(text))return ''
 }catch{}
 return '请填写不含账号、密码和查询参数的 HTTP(S) 地址，或留空。'
})
function save(reset=false){
 if(reset){selected.value=0;value.value=presets[0][1]}
 if(error.value)return
 const text=value.value.trim().replace(/\/+$/,'')
 value.value=text&&proxy?text+'/':text
 selected.value=presets.findIndex(([,url])=>url===value.value)
 const note=proxy?(reset?'GitHub 代理已恢复默认':'GitHub 代理已保存'):(reset?'依赖安装镜像已恢复默认':'依赖安装镜像已保存')
 void configure({[props.kind]:value.value},note)
}
</script>
<template>
 <section class="runtime-block">
  <h2><component :is="proxy?Network:Globe"/>{{proxy?$t("GitHub 访问代理"):$t("依赖安装镜像源")}}</h2>
  <label>{{ $t("快捷选择") }} <select class="flex" :aria-label="proxy?$t('代理快捷选择'):$t('镜像快捷选择')" v-model="selected" @change="value=presets[selected]?.[1]??value">
    <option v-for="([name],index) of presets" :key="index" :value="index">{{$t(name)}}</option>
    <option :value="-1">{{ $t("自定义") }}</option>
   </select>
  </label>
  <label>{{proxy?$t("代理前缀"):$t("索引 URL")}}
   <input class="flex" v-model="value" :placeholder="(proxy?$t('留空直连 GitHub'):$t('留空使用 pip 默认配置'))" @input="selected=-1" @keydown.enter="save()">
  </label>
  <small v-if="error" class="danger">{{$t(error)}}</small>
  <small v-else-if="proxy">{{ $t("用于 GitHub 上的模型代码、uv 备用下载和 DLSS 5 运行时。模型权重优先从魔搭下载。") }}</small>
  <small v-else>{{ $t("普通依赖使用所选镜像。内置国内镜像缺包或网络异常时自动换源，自定义地址按原设置使用。托管 Python 优先南京大学镜像，PyTorch 优先上海交大镜像。") }}</small>
  <div class="row">
   <button :disabled="!!error" @click="save()">{{proxy?$t("保存代理"):$t("保存镜像")}}</button>
   <button class="quiet" :aria-label="proxy?$t('恢复默认代理'):$t('恢复默认镜像')" @click="save(true)"><RotateCcw/>{{ $t("恢复默认") }}</button>
  </div>
 </section>
</template>
