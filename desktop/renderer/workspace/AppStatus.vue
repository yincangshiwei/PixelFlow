<script setup lang="ts">
import {defineAsyncComponent} from 'vue'
import {CircleHelp,History} from '@lucide/vue'
import Modal from '../shared/Modal.vue'
import {popup} from '../shared/browser'
import {containerFormats,rawFormats,standardFormats,extraFormats} from '../domain/importFormats'
import {product} from './product'
import {plannedPage} from './navigation'
const DeviceInfo=defineAsyncComponent(()=>import('./DeviceInfo.vue'))
const paste=/Mac/i.test(navigator.platform)?'⌘V':'Ctrl+V'
const formats=[
 ['常用图片',standardFormats],['相机 RAW',rawFormats],['含图文档',containerFormats],['其他图片',extraFormats]
] as const
</script>
<template>
 <div class="app-status">
  <button class="quiet" :aria-label="$t('导入说明')" :title="$t('查看添加方式与支持的文件格式')" @click="popup='import-help'"><CircleHelp/><span class="accent-text">{{ $t("导入说明") }}</span><span class="hint">{{plannedPage?$t("请先切换至可用工具再导入素材"):$t("拖入文件或文件夹 · ")+paste+$t(" 粘贴")}}</span></button>
  <span>{{ $t("软件版权归") }} <a :href="product.COPYRIGHT_URL" target="_blank" rel="noopener noreferrer">@{{product.COPYRIGHT}}</a> {{ $t("所有") }}</span>
  <div class="row"><DeviceInfo/><span>Desktop · v{{product.VERSION}}</span><button class="quiet" @click="popup='changelog'"><History/>{{ $t("版本日志") }}</button></div>
 </div>
 <Modal :title="$t('导入说明')" v-if="popup==='import-help'">
  <div class="guide">
   <section>
    <h2>{{ $t("添加到素材列表") }}</h2>
    <p>{{ $t("点击“添加文件”多选，或选择文件夹。也可将文件、文件夹直接拖入工作台，子目录会一起读取。") }}</p>
    <p>{{ $t("可直接拖入 Windows 图片或文件夹快捷方式（.lnk）。只读取目标，不跟随目录内的快捷方式。") }}</p>
    <p>{{ $t("复制文件、截图或带图的网页内容，在工作台按") }} <kbd>{{paste}}</kbd> {{ $t("粘贴。光标在输入框内时保留普通文本粘贴。") }}</p>
    <p>{{ $t("也可以每行粘贴一个本机绝对路径或 file: 地址，支持文件夹。") }}</p>
   </section>
   <section>
    <h2>{{ $t("支持的文件格式") }}</h2>
    <dl>
     <template v-for="[name,list] in formats" :key="name"><dt>{{$t(name)}}</dt><dd>{{list.join(' · ').toUpperCase()}}</dd></template>
    </dl>
   </section>
   <div class="scope">
    <b>{{ $t("本机解码") }}</b>
    <p>{{ $t("预览和正式输出均使用本机引擎。相机 RAW 另存为可写格式，保留源文件。") }}</p>
    <p>{{ $t("文档抽图按内容去重。网页引用本地图片或外链时先列出地址，经确认后读取。加密文档和解码失败的条目会在日志中说明。截图和抽图缓存保留至少 7 天，仍被任务和预设引用的内容继续保留。") }}</p>
   </div>
  </div>
 </Modal>
</template>
<style scoped>
.app-status{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);gap:12px;align-items:center;background:var(--soft);border-top:1px solid var(--border);padding:0 12px;color:var(--muted);font-size:12px;white-space:nowrap}
.app-status>button{justify-self:start;max-width:100%}
.hint{overflow:hidden;text-overflow:ellipsis}
.app-status>.row{justify-content:flex-end}
.app-status button{height:21px;color:var(--secondary);gap:5px;padding-inline:5px;font-size:inherit}
.app-status svg.lucide{width:14px;height:14px}
.app-status a{color:var(--accent);text-decoration:none;font-weight:600}
.app-status a:hover{text-decoration:underline}
.guide{display:grid;gap:17px;user-select:text}
section{display:grid;gap:8px}
dl{display:grid;grid-template-columns:85px 1fr;margin:0;gap:8px 12px;line-height:1.75}
dt{color:var(--muted)}
dd{margin:0;color:var(--secondary)}
kbd{display:inline-block;line-height:1.4;border:1px solid var(--edge);padding:1px 5px;border-radius:4px;background:var(--soft)}
.scope{background:var(--soft);border-radius:8px;padding:12px 16px}
.scope p{margin-top:4px}
</style>
