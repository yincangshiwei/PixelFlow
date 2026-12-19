<script setup lang="ts">
import {ref} from 'vue'
import {Info,History,RefreshCw,ExternalLink,ChevronDown,Monitor} from '@lucide/vue'
import ActionMenu from '../shared/ActionMenu.vue'
import {popup} from '../shared/browser'
import Modal from '../shared/Modal.vue'
import {license,product,releaseId} from './product'
import Changelog from './Changelog.vue'
const menu=ref<InstanceType<typeof ActionMenu>>()
const entries=[
 {label:'版本信息',icon:Info,hint:'v'+product.VERSION,run:()=>popup.value='about'},
 {label:'版本日志',icon:History,run:()=>popup.value='changelog'},
 {label:'系统更新',icon:RefreshCw,divider:true,run:()=>popup.value='updates'}
]
</script>
<template>
 <button class="quiet about-trigger" :aria-label="$t('关于')" aria-haspopup="menu" @click="menu?.open($event)" @keydown.down.prevent="menu?.open($event)">{{ $t("关于") }}<ChevronDown/></button>
 <ActionMenu ref="menu" :items="entries"/>
 <Modal v-if="popup==='about'" :title="$t('关于 ')+product.NAME" small>
  <div class="product-info">
   <div class="row identity"><Monitor/><strong>{{product.TITLE}}</strong></div>
   <dl>
    <dt>{{ $t("版本") }}</dt><dd>v{{product.VERSION}} <small>{{ $t("· 桌面版") }}</small></dd>
    <dt>{{ $t("软件版权") }}</dt><dd>{{product.COPYRIGHT}}</dd>
    <dt>{{ $t("发行标识") }}</dt><dd>{{releaseId || $t("本地构建（无作者签名）")}}</dd>
    <dt>{{ $t("主页") }}</dt><dd><a target="_blank" rel="noopener noreferrer" :href="product.COPYRIGHT_URL">{{product.COPYRIGHT_URL}} <ExternalLink/></a></dd>
   </dl>
   <details>
    <summary>{{ $t("软件许可协议") }}</summary>
    <p tabindex="0">{{license}}</p>
   </details>
   <div class="row">
    <button @click="popup='changelog'"><History/>{{ $t("版本日志") }}</button>
    <button @click="popup='updates'"><RefreshCw/>{{ $t("系统更新") }}</button>
   </div>
  </div>
 </Modal>
 <Modal v-if="popup==='updates'" :title="$t('系统更新')" small>
  <h2><RefreshCw/>{{product.NAME}} v{{product.VERSION}}</h2>
  <p>{{ $t("自动更新功能开发中。可在版本日志中查看各次更新内容。") }}</p>
  <div class="end"><button class="primary" @click="popup='changelog'">{{ $t("查看版本日志") }}</button></div>
 </Modal>
 <Changelog v-if="popup==='changelog'"/>
</template>
<style scoped>
.about-trigger{gap:3px;padding-inline:6px}
.about-trigger svg.lucide{width:14px}
.identity{color:var(--accent);gap:10px;font-size:17px}
.identity svg.lucide{width:24px;height:24px}
dl{margin:17px 0;display:grid;grid-template-columns:auto 1fr;gap:11px 16px;border-block:1px solid var(--border);padding-block:14px;user-select:text}
dt{color:var(--muted)}
dd{margin:0;overflow-wrap:anywhere}
details{margin-bottom:16px}
summary{cursor:pointer;color:var(--accent)}
details p{max-height:32vh;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.7;user-select:text;margin:10px 0 0;padding:12px;background:var(--soft);border-radius:6px}
a{color:var(--accent);text-underline-offset:3px}
a svg.lucide{vertical-align:text-bottom;width:14px;height:14px}
</style>
