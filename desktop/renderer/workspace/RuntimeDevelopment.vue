<script setup lang="ts">
import {computed,ref} from 'vue'
import {ClipboardList,CodeXml,Copy,ExternalLink,Package,RefreshCw} from '@lucide/vue'
import {copy} from '../shared/browser'
import {configure,runtime,system,startOperation} from './runtimeSettings'
import RuntimeLocation from './RuntimeLocation.vue'
import RuntimeSource from './RuntimeSource.vue'

const python=ref(runtime.python)
const report=computed(()=>system.value?.report)
const options=computed(()=>report.value?.pythons?.map(p=>({...p,supported:p.major===3&&p.minor>=10&&p.minor<=12&&p.is_64bit}))||[])
const invalid=computed(()=>!!python.value&&!options.value.some(p=>p.path===python.value&&p.supported))
function savePython(){
 if(!invalid.value)void configure({python:python.value})
}
function ready(key:'uv'|'git'|'vc'){
 const r=report.value
 return key==='vc'?r?.vc?.ok:r?.[key]?.found
}
const components=[
 {key:'uv',name:'包管理工具 uv',detail:'用于创建模型隔离环境和安装 Python 依赖。'},
 {key:'git',name:'Git 客户端',detail:'安装 BEN3 或 BEN2 代码包时需要 Git。'},
 {key:'vc',name:'VC++ 运行库（Windows）',detail:'PyTorch 在 Windows 需要 x64 运行库。'}
] as const
const diagnostics=computed(()=>report.value?.diagnostics||[system.value?.system,report.value?.gpu,system.value?.root].filter(Boolean).join('\n'))
</script>
<template>
 <div class="runtime-grid">
  <section class="runtime-block full">
   <div class="row spread">
    <h2><CodeXml/>系统 Python</h2>
    <a href="https://www.python.org/downloads/" target="_blank" rel="noopener noreferrer">Python 下载页<ExternalLink/></a>
   </div>
   <div class="row runtime-actions">
    <label class="flex">解释器
     <select class="flex" v-model="python">
      <option v-for="p in options" :key="p.path" :value="p.path" :disabled="!p.supported">{{p.version}} · {{p.path}}{{p.supported?'':'（不兼容）'}}</option>
      <option value="">由 uv 托管 Python 3.12</option>
     </select>
    </label>
    <button :disabled="!!invalid" @click="savePython">设为默认</button>
    <button class="quiet" @click="startOperation('detect')"><RefreshCw/>重新检测 Python</button>
   </div>
   <small v-if="invalid" class="danger">请选择有效的 Python 解释器，需从检测结果中选择。</small>
   <small v-else>当前默认为 {{runtime.python||'uv 托管 Python 3.12'}}。支持 Python 3.10–3.12（64 位），无系统 Python 时可使用 uv 托管版。</small>
  </section>
  <section class="runtime-block full">
   <h2><Package/>环境依赖</h2>
   <div v-for="row in components.filter(c=>c.key!=='vc'||system?.platform==='win32')" :key="row.key" class="runtime-dependency">
    <div>
     <div class="row"><b>{{row.name}}</b><span :class="ready(row.key)?'ok':'warning'">{{ready(row.key)?'已就绪':'未检测到'}} · {{row.key==='vc'?report?.vc?.display:report?.[row.key]?.version}}</span></div>
     <small>{{row.detail}}</small>
    </div>
    <div class="row runtime-actions">
     <template v-if="row.key==='uv'">
      <RuntimeLocation label="查看 runtime 目录" :path="system?.root||''"/>
      <button @click="startOperation('install_uv')">安装 / 修复 uv</button>
     </template>
     <a v-else-if="row.key==='git'" href="https://git-scm.com/downloads/win" target="_blank" rel="noopener noreferrer">Git 下载页<ExternalLink/></a>
     <template v-else>
      <a href="https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist" target="_blank" rel="noopener noreferrer">官方说明<ExternalLink/></a>
      <button @click="copy('https://aka.ms/vs/17/release/vc_redist.x64.exe')"><Copy/>复制 VC++ x64 下载地址</button>
     </template>
     <button class="quiet" @click="startOperation('detect')"><RefreshCw/>重新检测 {{row.name}}</button>
    </div>
   </div>
  </section>
  <RuntimeSource kind="mirror"/>
  <RuntimeSource kind="proxy"/>
  <section class="runtime-block full">
   <div class="row spread">
    <h2><ClipboardList/>环境诊断报告</h2>
    <button @click="startOperation('diagnose')"><RefreshCw/>生成诊断报告</button>
    <button :disabled="!report?.diagnostics" @click="copy(diagnostics)"><Copy/>复制诊断报告</button>
   </div>
   <pre>{{diagnostics}}</pre>
   <small>报告包含本机路径与版本信息，分享前请检查。</small>
  </section>
 </div>
</template>
