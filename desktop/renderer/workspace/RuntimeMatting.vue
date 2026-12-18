<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {Boxes,Copy,Cpu,Download,ExternalLink,HardDrive,RefreshCw,ScanLine,Sparkles} from '@lucide/vue'
import {copy} from '../shared/browser'
import {validPath} from '../domain/workflowParams'
import {inferenceDevice,mattingStatus,mattingProblem,models,runtime,system,configure,startOperation,settingsPage,viewedModel as id} from './runtimeSettings'
import RuntimeBrowse from './RuntimeBrowse.vue'
import RuntimeDevice from './RuntimeDevice.vue'
import RuntimeLocation from './RuntimeLocation.vue'
import {product} from './product'

const model=computed(()=>models[id.value])
const state=computed(()=>system.value!.models[id.value])
const report=computed(()=>system.value?.report)
const envDir=computed(()=>state.value.env_dir)
const localPath=ref(runtime[id.value])
const pathError=computed(()=>localPath.value.trim()&&!validPath(localPath.value))
const weightDir=computed(()=>state.value.weight||runtime[id.value]||state.value.default_dir)
const gitRequired=computed(()=>model.value.git&&report.value?.git?.found===false)
const device=computed(()=>inferenceDevice(id.value))
const plan=computed(()=>report.value?.torch_plan)
const recommendation=computed(()=>{
 if(runtime.device==='cpu')return '新建使用 CPU 版'
 if(!plan.value)return '请重新检测显卡与驱动'
 if(plan.value.blocked)return plan.value.display
 if(runtime.device==='cuda'&&plan.value.index.endsWith('/cpu'))return '未检测到可用显卡，请检查驱动或改用 CPU'
 return '新建使用 '+plan.value.display
})
const request=computed(()=>[
 '请协助我在 '+product.NAME+' 中配置 '+model.value.name+'。请先复核以下机器信息和项目路径，重建前先向我确认。',
 system.value?.system+' · '+(plan.value?.gpu||report.value?.gpu||'尚未检测 GPU')+'，首选设备 '+runtime.device+'。'+recommendation.value+'。',
 '使用 uv 管理模型环境，目标解释器 '+state.value.python+'，优先使用 '+(runtime.python||'uv 托管 Python 3.12')+'，不要修改系统环境。',
 '安装规格（每项分别传参） '+state.value.install_specs.join(' · '),
 '其他依赖镜像 '+(runtime.mirror||'默认')+'，GitHub 代理 '+(runtime.proxy||'直连')+'。',
 '检查 '+model.value.source+' '+model.value.repo+' 的 '+model.value.weight+' 和本地路径 '+weightDir.value+'。',
 system.value?.torch_guide
].join('\n'))
watch([id,()=>runtime[id.value]],()=>{localPath.value=runtime[id.value]})
async function savePath(path:string){
 const modelId=id.value
 if(await configure({[modelId]:path.trim()})&&modelId===id.value)localPath.value=runtime[modelId]
}
</script>
<template>
 <section v-if="report?.uv?.found===false" class="runtime-block">
  <h2><Boxes/>请先完成开发环境配置</h2>
  <p>缺少 uv。安装后即可为每个模型创建独立环境，未安装系统 Python 时由 uv 托管 Python 3.12。</p>
  <div class="row"><button class="primary" @click="settingsPage='dev'">前往开发环境配置</button></div>
 </section>
 <div v-if="system" class="runtime-grid">
  <section class="runtime-block full">
   <div class="row spread runtime-actions">
    <h2><ScanLine/>抠图模型配置</h2>
    <label>查看模型
     <select v-model="id" aria-label="查看模型">
      <option v-for="(m,key) in models" :key="key" :value="key">{{m.name}}</option>
     </select>
    </label>
    <RuntimeDevice/>
    <button class="quiet" @click="startOperation('check_env')"><RefreshCw/>刷新状态</button>
   </div>
   <small>抠图模型和 ImageSR 共用推理设备设置。自动模式会分别选择各模型可用的设备。</small>
   <div class="row runtime-actions">
    <b>{{model.name}}</b>
    <span :class="mattingStatus(id).startsWith('已就绪')?'ok':'warning'">{{mattingStatus(id)}}</span>
    <span class="muted flex">{{model.about}}</span>
    <a :href="model.url+model.repo" target="_blank" rel="noopener noreferrer">{{model.source}}<ExternalLink/></a>
    <a v-if="id==='ben3'" href="https://huggingface.co/PramaLLC/BEN3" target="_blank" rel="noopener noreferrer">备用主页<ExternalLink/></a>
   </div>
   <div v-if="runtime.model!==id" class="row">
    <span>默认模型为 {{models[runtime.model].name}}。{{mattingProblem(id)?'请先完成当前模型配置。':''}}</span>
    <button class="link" :disabled="!!mattingProblem(id)" @click="configure({model:id})">设为默认模型</button>
    <button class="link" @click="id=runtime.model">查看默认模型</button>
   </div>
  </section>
  <section class="runtime-block">
   <div class="row spread">
    <h2><Boxes/>模型隔离环境（uv）</h2>
    <b :class="state.ready?'ok':'warning'">{{state.ready?'已就绪':state.exists?'请验证环境':'未创建'}}</b>
   </div>
   <p>{{state.detail}} · {{state.torch?'PyTorch '+state.torch:''}} {{state.cuda?'CUDA':''}}</p>
   <small>{{state.packages.join(' · ')}}</small>
   <small>{{recommendation}}。修复优先复用可运行版本，下载前预解析，失败时停止。</small>
   <small v-if="report?.vc?.applicable&&!report.vc.ok" class="warning">缺少 VC++ x64，PyTorch 可能无法加载。</small>
   <RuntimeLocation label="查看环境目录" :path="envDir"/>
   <div class="row runtime-actions">
    <button :class="{primary:!state.ready}" :disabled="gitRequired" @click="startOperation('repair')">创建 / 修复环境</button>
    <button class="quiet" :disabled="gitRequired||!state.exists" @click="startOperation('rebuild')">强制重建环境</button>
   </div>
   <div v-if="gitRequired" class="row warning">安装 {{model.name}} 需要 Git。<button class="link" @click="settingsPage='dev'">前往开发环境配置</button></div>
   <details class="runtime-help">
    <summary><Sparkles/>AI 帮装</summary>
    <pre>{{request}}</pre>
    <div class="row"><button @click="copy(request)"><Copy/>复制全部指令</button><small>手动交给 AI 助手，请先检查其中的本机路径。</small></div>
   </details>
  </section>
  <section class="runtime-block">
   <div class="row spread">
    <h2><HardDrive/>本地模型权重</h2>
    <b :class="state.weight?'ok':'warning'">{{state.weight?'已就绪':'未下载'}}</b>
   </div>
   <p>{{model.weight}} · 约 {{model.size}} MB</p>
   <RuntimeLocation label="查看权重目录" :path="weightDir"/>
   <label>本地路径<input class="flex" v-model="localPath" :placeholder="state.default_dir" @keydown.enter="!pathError&&savePath(localPath)"></label>
   <small v-if="pathError" class="danger">请填写权重文件或目录的绝对路径。</small>
   <div class="row runtime-actions">
    <RuntimeBrowse label="浏览文件" accept=".safetensors,.bin,.pt,.pth,.ckpt" @pick="path=>localPath=path"/>
    <RuntimeBrowse label="浏览目录" @pick="path=>localPath=path"/>
    <button :disabled="!!pathError" @click="savePath(localPath)">保存路径</button>
    <button class="link" @click="savePath('')">恢复默认</button>
   </div>
   <div class="row">
    <button :disabled="!state.ready||!!runtime[id]" :class="{primary:state.ready&&!state.weight}" @click="startOperation('download')"><Download/>下载权重</button>
    <small>{{runtime[id]?'下载前请恢复默认路径。':!state.ready?'请先创建模型环境。':id==='ben3'?'优先从魔搭下载，连接失败自动换源。':'从魔搭下载到默认目录。'}}</small>
   </div>
  </section>
  <section class="runtime-block full">
   <div class="row spread">
    <h2><Cpu/>电脑配置检测</h2>
    <div class="row">
     <a href="https://www.nvidia.com/Download/index.aspx" target="_blank" rel="noopener noreferrer">NVIDIA 驱动页<ExternalLink/></a>
     <button class="quiet" @click="startOperation('detect')"><RefreshCw/>重新检测</button>
    </div>
   </div>
   <p>{{system.system}} · {{report?.gpu||'未检测到 NVIDIA 显卡'}}　<b :class="device==='CUDA 不可用'?'warning':'ok'">{{device}}</b></p>
   <small>内存至少 8 GB，建议 16 GB。{{model.name}} 建议显存 {{model.vram}} GB 以上。CUDA 版也支持 CPU。仅安装 CPU 版后，如需使用 GPU，请选择自动或 CUDA 并修复环境。</small>
   <p v-if="device==='CUDA 不可用'" class="warning">需要可用的 NVIDIA 显卡和 CUDA 环境。请选择自动或 CPU，或检查显卡后修复环境。</p>
  </section>
 </div>
</template>
