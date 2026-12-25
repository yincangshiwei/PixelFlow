<script setup lang="ts">
import {computed} from 'vue'
import {Copy,Cpu,X} from '@lucide/vue'
import {deviceRows,deviceText} from '../domain/deviceInfo'
import {t} from '../i18n'
import {copy} from '../shared/browser'
import {hardware,readResources,resourceSnapshot} from './runtimeSettings'
import {resident,mattingPhase} from './mattingSession'
import {product} from './product'

const emit=defineEmits<{dismiss:[],pin:[]}>()
const rows=computed(()=>deviceRows(hardware.value,resident.value,t,mattingPhase.value))
// 文件工具等页面没有资源圆环，查看时再确认一次会话是否已自动释放。
if(!resourceSnapshot.value)void readResources().catch(()=>{})
function copyInfo(){
 emit('pin')
 void copy(deviceText(rows.value,product.NAME+' v'+product.VERSION))
}
</script>

<template>
 <section class="device-panel" id="device-panel" :aria-label="$t('设备信息')">
  <header class="row spread">
   <h2><Cpu :size="17"/>{{$t('设备信息')}}</h2>
   <button class="quiet icon" type="button" :aria-label="$t('关闭')" @click="emit('dismiss')"><X :size="15"/></button>
  </header>
  <p v-if="hardware===undefined" class="muted">{{$t('读取本机状态…')}}</p>
  <dl v-else>
   <template v-for="(row,i) in rows" :key="i">
    <dt>{{row.label}}</dt>
    <dd>{{row.value}}<small v-if="row.detail">{{row.detail}}</small></dd>
   </template>
  </dl>
  <footer class="row spread">
   <span>Desktop · v{{product.VERSION}}</span>
   <button type="button" class="copy-device link" :disabled="hardware===undefined" @click="copyInfo">
    <Copy :size="14"/>{{$t('复制设备信息')}}
   </button>
  </footer>
 </section>
</template>

<style scoped>
.device-panel{position:absolute;z-index:18;bottom:100%;right:0;width:min(408px,100vw - 40px);
 max-height:calc(100vh - 48px);overflow:auto;white-space:normal;overflow-wrap:anywhere;
 color:var(--ink);background:var(--bg);border:1px solid var(--border);border-radius:10px;
 box-shadow:0 6px 24px #11263022,0 1px 4px #11263014;font-size:13px}
header{padding:8px 10px 0 16px}
dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:11px 16px;margin:0;user-select:text}
dl,p{padding:10px 16px 14px}
dt,footer{color:var(--muted)}
dd{margin:0;font-weight:500}
dd small{display:block;font-weight:400;margin-top:2px}
footer{padding:9px 16px;background:var(--soft);border-top:1px solid var(--border);font-size:12px}
</style>
