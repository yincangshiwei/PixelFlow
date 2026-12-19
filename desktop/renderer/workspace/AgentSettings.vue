<script setup lang="ts">
import {ref,shallowRef} from 'vue'
import {Copy,RefreshCw} from '@lucide/vue'
import {copy,message} from '../shared/browser'
import {product} from './product'
import type {AgentSettings} from '../../agent.mts'

const modes={
 mcp:'安装或更新 MCP 服务与 Skill',
 cli:'通过命令行使用工作流',
 http:'通过本机 HTTP 接口使用工作流'
}
const mode=ref<keyof typeof modes>('mcp')
const service=shallowRef<AgentSettings>()
const pending=ref(false)
const requested=ref<boolean>()
const error=ref('')
async function read(enabled?:boolean){
 if(pending.value)return
 pending.value=true
 requested.value=enabled
 error.value=''
 try{service.value=await window.pixelHost.agentSettings(enabled)}
 catch(reason){error.value=message(reason)}
 finally{requested.value=undefined;pending.value=false}
}
void read()
</script>

<template>
 <section class="agent-settings stack" :aria-busy="pending">
  <div class="agent-service row spread">
   <label>
    <input type="checkbox" role="switch" :checked="requested??service?.enabled" :disabled="!service||pending"
     @change="read(($event.target as HTMLInputElement).checked)">
    <b>{{ $t('允许本机 AI Agent 接入') }}</b>
   </label>
   <div class="row">
    <small v-if="service" role="status">
     <b :class="{'accent-text':service.enabled}">{{service.enabled?$t('运行中'):$t('未启用')}}</b>
     · {{$t('接口版本 {0}',[service.version])}}
     · {{$t('内置 Skill {0}',[service.skillVersion])}}
    </small>
    <small v-else-if="pending" role="status">{{ $t('读取本机状态…') }}</small>
    <button type="button" class="quiet icon" :disabled="pending" :title="$t('刷新状态')" :aria-label="$t('刷新状态')" @click="read()"><RefreshCw/></button>
   </div>
  </div>
  <p v-if="error" role="alert" class="error">{{error}}</p>
  <p>{{ $t('接入时请保持 {0} 运行。Agent 只通过工作流处理素材，可在模板库保存流程、填写说明和分组。',[product.NAME]) }}</p>
  <p class="muted">{{ $t('启用后，本机助手可读取模板内容。保存模板、读取素材和运行均需确认。关闭接入后，已启动的任务可在工作流运行历史中取消。') }}</p>
  <section v-if="service" class="agent-guide stack">
   <div class="row spread">
    <div role="group" :aria-label="$t('接入方式')" class="segment">
     <button v-for="(_,key) in modes" :key="key" type="button" :aria-pressed="mode===key" @click="mode=key">{{key.toUpperCase()}}</button>
    </div>
    <button type="button" class="primary" @click="copy(service.instructions[mode])"><Copy/>{{$t('复制 {0} 指令',[mode.toUpperCase()])}}</button>
   </div>
   <h2>{{$t(modes[mode])}}</h2>
   <p v-if="!service.enabled">{{ $t('首次默认关闭，之后会记住你的选择。启用后再复制指令给可信的 AI 助手。') }}</p>
   <p v-else-if="service.stable">{{ $t('已使用固定启动路径。旧配置若直接指向安装目录，请重新复制一次指令。') }}</p>
   <p v-else role="alert">{{ $t('此位置不支持固定入口，正在使用程序实际路径。安装位置变化后，请重新复制指令。') }}</p>
   <p v-if="mode==='mcp'">{{ $t('每次连接 MCP 都会核对本机 Skill 版本。收到更新提示后，可把指令重新发给助手。检查不会改写文件。') }}</p>
   <pre :key="mode" tabindex="0" :aria-label="$t(modes[mode])">{{service.instructions[mode]}}</pre>
   <details v-if="mode==='mcp'">
    <summary>{{ $t('手动配置 MCP') }}</summary>
    <pre tabindex="0">{{service.mcpConfig}}</pre>
    <button type="button" @click="copy(service.mcpConfig)"><Copy/>{{ $t('复制 MCP 配置') }}</button>
   </details>
   <p v-if="mode==='http'&&service.enabled" class="muted">{{$t('本机地址 {0}',[service.endpoint])}}</p>
  </section>
 </section>
</template>

<style scoped>
.agent-settings .row{flex-wrap:wrap}
.agent-service label{gap:10px}
.agent-guide{border-top:1px solid var(--border);padding-top:12px;margin-top:3px}
.agent-guide h2{white-space:normal}
.agent-guide p{color:var(--muted);font-size:12px}
.agent-guide pre{
 margin:0;padding:12px 14px;border-radius:8px;background:var(--soft);font:12.5px/1.65 Consolas,monospace;
 white-space:pre-wrap;overflow-wrap:anywhere;overflow:auto;user-select:text;max-height:clamp(128px,30dvh,300px)
}
.agent-guide summary{cursor:pointer;color:var(--accent);width:fit-content}
.agent-guide details[open]>*+*{margin-top:8px}
@media(max-height:600px){
 .agent-settings,.agent-guide{gap:6px}
 .agent-guide{padding-top:8px}
}
</style>
