<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {Boxes,Copy,Cpu,Download,ExternalLink,HardDrive,RefreshCw,ScanLine,Sparkles} from '@lucide/vue'
import {copy} from '../shared/browser'
import {diagnostic,t} from '../i18n'
import {validPath} from '../domain/workflowParams'
import {inferenceDevice,mattingStatus,mattingProblem,models,runtime,system,configure,startOperation,settingsPage,viewedModel as id,changeSession} from './runtimeSettings'
import RuntimeBrowse from './RuntimeBrowse.vue'
import RuntimeDevice from './RuntimeDevice.vue'
import {resident} from './mattingSession'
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
 if(runtime.device==='cpu')return t('新建使用 CPU 版')
 if(!plan.value)return t('请重新检测显卡与驱动')
 if(plan.value.blocked)return diagnostic(plan.value.display)
 if(runtime.device==='cuda'&&plan.value.index.endsWith('/cpu'))return t('未检测到可用显卡，请检查驱动或改用 CPU')
 return t('新建使用 {0}',[diagnostic(plan.value.display)])
})
const request=computed(()=>[
 t('请协助我在 {0} 中配置 {1}。请先复核以下机器信息和项目路径，重建前先向我确认。',[product.NAME,model.value.name]),
 t('{0} · {1}，首选设备 {2}。{3}。',[system.value?.system,diagnostic(plan.value?.gpu||report.value?.gpu||'尚未检测 GPU'),runtime.device,recommendation.value]),
 t('使用 uv 管理模型环境，目标解释器 {0}，优先使用 {1}，不要修改系统环境。',[state.value.python,runtime.python||t('uv 托管 Python 3.12')]),
 t('安装规格（每项分别传参） {0}',[state.value.install_specs.join(' · ')]),
 t('其他依赖镜像 {0}，GitHub 代理 {1}。',[runtime.mirror||t('默认'),runtime.proxy||t('直连')]),
 t('检查 {0} {1} 的 {2} 和本地路径 {3}。',[model.value.source,model.value.repo,model.value.weight,weightDir.value]),
 diagnostic(system.value?.torch_guide)
].join('\n'))
watch([id,()=>runtime[id.value]],()=>{localPath.value=runtime[id.value]})
async function savePath(path:string){
 const modelId=id.value
 if(await configure({[modelId]:path.trim()})&&modelId===id.value)localPath.value=runtime[modelId]
}
</script>
<template>
 <section v-if="report?.uv?.found===false" class="runtime-block">
  <h2><Boxes/>{{ $t("请先完成开发环境配置") }}</h2>
  <p>{{ $t("缺少 uv。安装后即可为每个模型创建独立环境，未安装系统 Python 时由 uv 托管 Python 3.12。") }}</p>
  <div class="row"><button class="primary" @click="settingsPage='dev'">{{ $t("前往开发环境配置") }}</button></div>
 </section>
 <div v-if="system" class="runtime-grid">
  <section class="runtime-block full">
   <div class="row spread runtime-actions">
    <h2><ScanLine/>{{ $t("抠图模型配置") }}</h2>
    <label>{{ $t("查看模型") }} <select v-model="id" :aria-label="$t('查看模型')">
      <option v-for="(m,key) in models" :key="key" :value="key">{{m.name}}</option>
     </select>
    </label>
    <RuntimeDevice/>
    <button class="quiet" @click="startOperation('check_env')"><RefreshCw/>{{ $t("刷新状态") }}</button>
   </div>
   <small>{{ $t("抠图模型和 ImageSR 共用推理设备设置。自动模式会分别选择各模型可用的设备。") }}</small>
   <div class="row runtime-actions">
    <label>{{ $t("自动释放抠图模型") }}
     <select v-model="runtime.mattingIdle" :aria-label="$t('自动释放抠图模型')" @change="configure({mattingIdle:runtime.mattingIdle})">
      <option value="10">{{ $t("空闲 10 分钟") }}</option>
      <option value="30">{{ $t("空闲 30 分钟") }}</option>
      <option value="hidden">{{ $t("隐藏窗口且任务结束后") }}</option>
      <option value="off">{{ $t("不自动释放") }}</option>
     </select>
    </label>
    <button v-if="resident" class="link" @click="changeSession(resident.model,'release')">{{ $t("释放 {0}",[models[resident.model].name]) }}</button>
   </div>
   <div class="row runtime-actions">
    <b>{{model.name}}</b>
    <span :class="mattingStatus(id).startsWith('已就绪')?'ok':'warning'">{{mattingStatus(id,$t)}}</span>
    <span class="muted flex">{{$t(model.about)}}</span>
    <a :href="model.url+model.repo" target="_blank" rel="noopener noreferrer">{{model.source}}<ExternalLink/></a>
    <a v-if="id==='ben3'" href="https://huggingface.co/PramaLLC/BEN3" target="_blank" rel="noopener noreferrer">{{ $t("备用主页") }}<ExternalLink/></a>
   </div>
   <div v-if="runtime.model!==id" class="row">
    <span>{{ $t("默认模型为 {0}。{1}", [models[runtime.model].name, mattingProblem(id)?$t("请先完成当前模型配置。"):'']) }}</span>
    <button class="link" :disabled="!!mattingProblem(id)" @click="configure({model:id})">{{ $t("设为默认模型") }}</button>
    <button class="link" @click="id=runtime.model">{{ $t("查看默认模型") }}</button>
   </div>
  </section>
  <section class="runtime-block">
   <div class="row spread">
    <h2><Boxes/>{{ $t("模型隔离环境（uv）") }}</h2>
    <b :class="state.ready?'ok':'warning'">{{state.ready?$t("已就绪"):state.exists?$t("请验证环境"):$t("未创建")}}</b>
   </div>
   <p>{{diagnostic(state.detail)}} · {{state.torch?'PyTorch '+state.torch:''}} {{state.cuda?'CUDA':''}}</p>
   <small>{{state.packages.join(' · ')}}</small>
   <small>{{ $t("{0}。修复优先复用可运行版本，下载前预解析，失败时停止。", [recommendation]) }}</small>
   <small v-if="report?.vc?.applicable&&!report.vc.ok" class="warning">{{ $t("缺少 VC++ x64，PyTorch 可能无法加载。") }}</small>
   <RuntimeLocation :label="$t('查看环境目录')" :path="envDir"/>
   <div class="row runtime-actions">
    <button :class="{primary:!state.ready}" :disabled="gitRequired" @click="startOperation('repair')">{{ $t("创建 / 修复环境") }}</button>
    <button class="quiet" :disabled="gitRequired||!state.exists" @click="startOperation('rebuild')">{{ $t("强制重建环境") }}</button>
   </div>
   <div v-if="gitRequired" class="row warning">{{ $t("安装 {0} 需要 Git。", [model.name]) }}<button class="link" @click="settingsPage='dev'">{{ $t("前往开发环境配置") }}</button></div>
   <details class="runtime-help">
    <summary><Sparkles/>{{ $t("AI 帮装") }}</summary>
    <pre>{{request}}</pre>
    <div class="row"><button @click="copy(request)"><Copy/>{{ $t("复制全部指令") }}</button><small>{{ $t("手动交给 AI 助手，请先检查其中的本机路径。") }}</small></div>
   </details>
  </section>
  <section class="runtime-block">
   <div class="row spread">
    <h2><HardDrive/>{{ $t("本地模型权重") }}</h2>
    <b :class="state.weight?'ok':'warning'">{{state.weight?$t("已就绪"):$t("未下载")}}</b>
   </div>
   <p>{{ $t("{0} · 约 {1} MB", [model.weight, model.size]) }}</p>
   <RuntimeLocation :label="$t('查看权重目录')" :path="weightDir"/>
   <label>{{ $t("本地路径") }}<input class="flex" v-model="localPath" :placeholder="state.default_dir" @keydown.enter="!pathError&&savePath(localPath)"></label>
   <small v-if="pathError" class="danger">{{ $t("请填写权重文件或目录的绝对路径。") }}</small>
   <div class="row runtime-actions">
    <RuntimeBrowse :label="$t('浏览文件')" accept=".safetensors,.bin,.pt,.pth,.ckpt" @pick="path=>localPath=path"/>
    <RuntimeBrowse :label="$t('浏览目录')" @pick="path=>localPath=path"/>
    <button :disabled="!!pathError" @click="savePath(localPath)">{{ $t("保存路径") }}</button>
    <button class="link" @click="savePath('')">{{ $t("恢复默认") }}</button>
   </div>
   <div class="row">
    <button :disabled="!state.ready||!!runtime[id]" :class="{primary:state.ready&&!state.weight}" @click="startOperation('download')"><Download/>{{ $t("下载权重") }}</button>
    <small>{{runtime[id]?$t("下载前请恢复默认路径。"):!state.ready?$t("请先创建模型环境。"):id==='ben3'?$t("优先从魔搭下载，连接失败自动换源。"):$t("从魔搭下载到默认目录。")}}</small>
   </div>
  </section>
  <section class="runtime-block full">
   <div class="row spread">
    <h2><Cpu/>{{ $t("电脑配置检测") }}</h2>
    <div class="row">
     <a href="https://www.nvidia.com/Download/index.aspx" target="_blank" rel="noopener noreferrer">{{ $t("NVIDIA 驱动页") }}<ExternalLink/></a>
     <button class="quiet" @click="startOperation('detect')"><RefreshCw/>{{ $t("重新检测") }}</button>
    </div>
   </div>
   <p>{{system.system}} · {{diagnostic(report?.gpu)||$t("未检测到 NVIDIA 显卡")}}　<b :class="device==='CUDA 不可用'?'warning':'ok'">{{$t(device)}}</b></p>
   <small>{{ $t("内存至少 8 GB，建议 16 GB。{0} 建议显存 {1} GB 以上。CUDA 版也支持 CPU。仅安装 CPU 版后，如需使用 GPU，请选择自动或 CUDA 并修复环境。", [model.name, model.vram]) }}</small>
   <p v-if="device==='CUDA 不可用'" class="warning">{{ $t("需要可用的 NVIDIA 显卡和 CUDA 环境。请选择自动或 CPU，或检查显卡后修复环境。") }}</p>
  </section>
 </div>
</template>
