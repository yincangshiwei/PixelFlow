<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {Cpu,Download,ExternalLink,FolderOpen,Maximize2,RefreshCw,ShieldCheck,Sparkles,Wrench} from '@lucide/vue'
import {validPath} from '../domain/workflowParams'
import {runtime,system,configure,startOperation,settingsPage,upscaleStatus,imageSrStatus} from './runtimeSettings'
import RuntimeBrowse from './RuntimeBrowse.vue'
import RuntimeDevice from './RuntimeDevice.vue'
import RuntimeLocation from './RuntimeLocation.vue'

const bundle=computed(()=>system.value?.report.dlss)
const sr=computed(()=>system.value?.imagesr)
const defaultEnginePath=computed(()=>system.value?.default_engine||'')
const active=computed(()=>runtime.enginePath||defaultEnginePath.value)
const path=ref(active.value)
watch(active,value=>path.value=value)
const dirty=computed(()=>path.value.trim()!==active.value)
async function save(value:string){
 if(!validPath(value))return
 if(await configure({enginePath:value===defaultEnginePath.value?'':value})){
  path.value=value
  await startOperation('detect')
 }
}
</script>
<template>
 <div class="runtime-grid">
  <section class="runtime-block full" aria-label="ImageSR 配置">
   <div class="row spread runtime-actions">
    <h2><Sparkles/>Kandinsky ImageSR 2.0 · W4A8</h2>
    <b :class="sr?.ready&&sr.weights?'ok':'warning'">{{imageSrStatus}}</b>
   </div>
   <div class="row runtime-actions">
    <RuntimeDevice/>
    <small>与抠图模型共用此设置，DLSS 5 不受影响。</small>
   </div>
   <p v-if="runtime.device==='auto'">优先使用支持原生 BF16 的 NVIDIA 显卡。显存不足时，GPU 从系统内存分层加载权重。若显存仍不足或 CUDA 不可用，自动切换到通过校验的 CPU 环境。</p>
   <p v-else-if="runtime.device==='cuda'">使用支持原生 BF16 的 NVIDIA 显卡。显存不足时，GPU 从系统内存分层加载权重。如需允许切换到 CPU，请改选自动。</p>
   <p v-else>使用 CPU 和系统内存，无需独立显卡。已安装的 CUDA 版 PyTorch 也可在 CPU 上运行。</p>
   <small v-if="runtime.device==='auto'&&sr?.ready&&!sr.cpu" class="warning">当前 CPU 运算未通过校验。请修复依赖后再使用 CPU。</small>
   <small v-else-if="runtime.device!=='cuda'" :class="{warning:sr?.device==='cpu'}">CPU 使用系统内存，处理小图也可能需要几分钟，大图耗时更长。建议先预览一张。</small>
   <small v-if="runtime.device==='auto'&&sr?.device==='cpu'&&!sr.cuda">当前环境未检测到可用的 CUDA。如需启用 GPU，请检查显卡与驱动后修复依赖。</small>
   <small>需要 Windows 和独立的 Python 3.12 环境。使用 GPU 时建议至少 8 GB 显存。</small>
   <small>首次安装需下载 PyTorch 等依赖。约 2.45 GB 权重优先从<a href="https://modelscope.cn/models/kandinskylab/Kandinsky-ImageSR-2.0-W4A8-ConvRot" target="_blank" rel="noopener noreferrer">魔搭 ModelScope<ExternalLink/></a>下载，连接失败自动换源，下载后校验文件。</small>
   <p v-if="sr" class="muted">隔离环境{{sr.ready?'已通过校验 · '+sr.device.toUpperCase():sr.exists?'待校验':'未创建'}}{{sr.torch?' · PyTorch '+sr.torch:''}} · 模型权重{{sr.weights?'已通过校验':'未下载或待校验'}}</p>
   <div class="row runtime-actions">
    <button :class="{primary:!sr?.exists}" :disabled="!sr||system?.platform!=='win32'" @click="startOperation('install_imagesr')"><Wrench/>{{sr?.exists?'修复依赖':'安装依赖'}}</button>
    <button :class="{primary:sr?.ready&&!sr.weights}" :disabled="!sr?.ready||system?.platform!=='win32'" @click="startOperation('download_imagesr')"><Download/>下载模型</button>
    <button :class="{primary:sr?.exists&&!sr.ready}" :disabled="!sr?.exists||system?.platform!=='win32'" @click="startOperation('verify_imagesr')"><ShieldCheck/>校验环境与模型</button>
    <button class="link" @click="settingsPage='dev'">配置开发环境</button>
   </div>
   <RuntimeLocation v-if="sr" label="查看 ImageSR 环境目录" :path="sr.env_dir"/>
   <RuntimeLocation v-if="sr" label="查看 ImageSR 模型目录" :path="sr.default_dir"/>
  </section>
  <section class="runtime-block full">
   <div class="row spread runtime-actions">
    <h2><Maximize2/>DLSS 5 神经渲染</h2>
    <b :class="upscaleStatus.startsWith('已就绪')?'ok':'warning'">{{upscaleStatus}}</b>
    <button class="quiet" @click="startOperation('detect')"><RefreshCw/>重新检测</button>
   </div>
  </section>
  <section class="runtime-block">
   <h2><Cpu/>硬件与系统检测</h2>
   <p>{{system?.system}} · {{system?.report.gpu||'尚未检测到 NVIDIA 显卡'}}</p>
   <small>需要 Windows 64 位、NVIDIA RTX 40 系或更新架构、可写的 host 目录和完整运行时。</small>
   <p v-for="note in bundle?.reasons" class="warning">{{note}}</p>
   <p v-for="note in bundle?.warnings" class="warning">{{note}}</p>
   <p :class="bundle?.ready?'ok':'warning'">{{bundle?.detail}}</p>
  </section>
  <section class="runtime-block">
   <h2><Wrench/>应急与调试</h2>
   <label><input type="checkbox" v-model="runtime.skipGpu" @change="configure({skipGpu:runtime.skipGpu})">跳过显卡架构校验</label>
   <small>仅用于系统无法识别架构且你已确认显卡为 RTX 40 系及以上的情况。</small>
   <label><input type="checkbox" v-model="runtime.placeholder" @change="configure({placeholder:runtime.placeholder})">开发占位后端（LANCZOS，不加载 DLSS）</label>
   <small :class="{warning:runtime.placeholder}">开启后仅演示普通插值放大，用于检查处理流程。</small>
  </section>
  <section class="runtime-block full">
   <div class="row spread">
    <h2><FolderOpen/>DLSS5 外挂运行时</h2>
    <a href="https://github.com/yincangshiwei/PixelFlow/releases" target="_blank" rel="noopener noreferrer">打开下载页<ExternalLink/></a>
   </div>
   <div class="row runtime-actions">
    <label class="flex">运行时目录<input v-model="path" class="flex" @keydown.enter="save(path.trim())"></label>
    <RuntimeBrowse label="浏览目录" @pick="value=>path=value"/>
    <button :disabled="!validPath(path)" @click="save(path.trim())">保存目录</button>
    <button class="quiet" @click="save(defaultEnginePath)">恢复默认目录</button>
   </div>
   <small v-if="!validPath(path)" class="danger">请填写运行时目录的绝对路径。</small>
   <small v-else-if="dirty" class="warning">请先保存目录。保存后请校验本地文件。</small>
   <small v-else>支持目录下直接包含 host 和 dlss，也支持二者位于 bin/runtime 下的布局。</small>
   <div class="row runtime-actions">
    <button :class="{primary:!bundle?.ready}" :disabled="dirty||!!runtime.enginePath||system?.platform!=='win32'" @click="startOperation('install_dlss')"><Download/>安装到默认目录</button>
    <button :disabled="dirty" @click="startOperation('verify')"><ShieldCheck/>校验文件哈希</button>
    <RuntimeLocation label="查看运行时目录" :path="active"/>
    <button class="link" @click="settingsPage='dev'">调整代理</button>
   </div>
   <details class="runtime-help" :open="bundle?.verified">
    <summary>必需文件与 SHA-256 参考值</summary>
    <div v-for="f in bundle?.files" :key="f.name" class="runtime-file">
     <code>{{f.name}} {{f.version}} · {{!f.exists?'缺失':!bundle?.verified?'待校验':!f.reference?'无参考值':f.match?'匹配':'不匹配'}}</code>
     <code>{{f.reference||f.license}}<br v-if="f.hash">{{f.hash}}</code>
    </div>
   </details>
  </section>
  <p class="full muted">许可与免责　依赖 NVIDIA 专有运行时、ReShade（BSD-3-Clause）和 RenoDX DLSS5 add-on。运行时不随源码或安装包分发。PixelFlow 与以上各方无关联，未获其背书。</p>
 </div>
</template>
