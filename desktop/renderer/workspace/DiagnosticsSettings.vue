<script setup lang="ts">
import {ref,shallowRef} from 'vue'
import {FileArchive,FolderOpen,RefreshCw,Trash2} from '@lucide/vue'
import type {DiagnosticAction,DiagnosticStatus} from '../../host.mts'
import {message} from '../shared/browser'
import {t} from '../i18n'

const status=shallowRef<DiagnosticStatus>()
const pending=ref<DiagnosticAction>()
const requested=ref<boolean>()
const error=ref('')
const result=ref('')
function size(bytes:number){
 if(bytes<1024)return bytes+' B'
 if(bytes<1024**2)return (bytes/1024).toFixed(1)+' KiB'
 return (bytes/1024**2).toFixed(1)+' MiB'
}
async function run(action:DiagnosticAction,enabled?:boolean){
 if(pending.value)return
 pending.value=action
 requested.value=enabled
 result.value=error.value=''
 try{
  const next=await window.pixelHost.diagnostics(action,enabled)
  status.value=next
  if(action==='export')result.value=next.exported?t('文件已保存到 {0}',[next.exported]):t('操作已取消')
  if(action==='clear')result.value=next.cleared===undefined?t('操作已取消'):t('已清理 {0} 份历史备份',[next.cleared])
 }catch(reason){error.value=message(reason)}
 finally{requested.value=undefined;pending.value=undefined}
}
void run('status')
</script>

<template>
 <section class="diagnostics-settings stack" :aria-busy="!!pending">
  <section class="stack">
   <div class="row spread">
    <h2>{{ $t('本机诊断日志') }}</h2>
    <div class="row">
     <button type="button" :disabled="!status||!!pending" @click="run('open')"><FolderOpen/>{{ $t('打开日志目录') }}</button>
     <button type="button" class="quiet icon" :disabled="!!pending" :title="$t('刷新状态')" :aria-label="$t('刷新状态')" @click="run('status')"><RefreshCw/></button>
    </div>
   </div>
   <div v-if="status" class="log-files">
    <p class="directory">{{status.directory}}</p>
    <p class="muted">{{ $t('桌面 desktop.log · 界面 renderer.log · 引擎 debug.log · 模型 models.log · 崩溃 crash.log') }}</p>
   </div>
   <p v-else-if="pending" role="status">{{ $t('读取本机状态…') }}</p>
   <label>
    <input type="checkbox" role="switch" :checked="requested??status?.verbose" :disabled="!status||!!pending"
     @change="run('verbose',($event.target as HTMLInputElement).checked)">
    <b>{{ $t('详细调试') }}</b>
   </label>
   <p class="muted">{{ $t('抠图时自动记录硬件、资源占用和模型阶段。开启详细调试后还会记录引擎请求、耗时和标准错误输出。设置随重启保留，排查后建议关闭。') }}</p>
  </section>
  <section class="row spread">
   <div class="stack">
    <h2>{{ $t('本地诊断包') }}</h2>
    <p>{{ $t('请选择新的 ZIP 文件名。诊断包只含日志和环境摘要，超出容量时仅保留近期日志，范围见 summary.json。') }}</p>
    <p class="muted">{{ $t('不包含任务清单，也不会自动上传。程序会遮盖常见敏感值，分享前请检查文件名和本机路径。') }}</p>
   </div>
   <button type="button" class="primary" :disabled="!status||!!pending" @click="run('export')"><FileArchive/>{{pending==='export'?$t('正在导出…'):$t('导出诊断包')}}</button>
  </section>
  <section class="row spread">
   <div class="stack">
    <h2>{{ $t('历史日志备份') }}<small v-if="status">{{ $t('{0} 份 · {1}',[status.archives,size(status.archiveBytes)]) }}</small></h2>
    <p class="muted">{{ $t('只清理自动轮转的备份，保留当前日志、运行历史、任务和续跑记录。') }}</p>
   </div>
   <button type="button" :disabled="!status?.archives||!!pending" @click="run('clear')"><Trash2/>{{ $t('清理历史备份') }}</button>
  </section>
  <p v-if="error" class="error" role="alert">{{error}}</p>
  <p v-else-if="result" role="status">{{result}}</p>
 </section>
</template>

<style scoped>
.diagnostics-settings .row,.diagnostics-settings h2{flex-wrap:wrap;white-space:normal}
.diagnostics-settings section+section{border-top:1px solid var(--border);padding-top:12px;gap:12px}
.diagnostics-settings .row>.stack{flex:1 1 320px;gap:4px}
.diagnostics-settings .log-files{padding:8px 12px;border-radius:6px;background:var(--soft)}
.diagnostics-settings .directory{font:12px/1.6 Consolas,monospace}
.diagnostics-settings .error{white-space:pre-wrap}
</style>
