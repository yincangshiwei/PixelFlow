<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {Cpu} from '@lucide/vue'
import {deviceLabels} from '../domain/deviceInfo'
import {t} from '../i18n'
import {popup} from '../shared/browser'
import {hardware} from './runtimeSettings'
import DevicePanel from './DevicePanel.vue'

const space=ref<HTMLElement>()
const probe=ref<HTMLElement>()
const root=ref<HTMLElement>()
const trigger=ref<HTMLButtonElement>()
const labels=computed(()=>deviceLabels(hardware.value,t))
const shown=ref('')
const open=ref(false)
const pinned=ref(false)

// 版权、版本、语言和缩放都会影响可用空间。按文字实际宽度整段取舍。
function fit(){
 if(!space.value||!probe.value)return
 const available=space.value.getBoundingClientRect().width
 const match=Array.from(probe.value.children).find(el=>el.getBoundingClientRect().width<=available)
 shown.value=match?.textContent??''
}
const observer=new ResizeObserver(fit)
onMounted(()=>{
 observer.observe(space.value!)
 for(const label of probe.value!.children)observer.observe(label)
 fit()
})
watch(labels,fit,{flush:'post'})
onBeforeUnmount(()=>observer.disconnect())

function show(){
 if(open.value||popup.value)return
 open.value=true
}
function close(){
 open.value=false
 pinned.value=false
}
function toggle(){
 if(pinned.value)return close()
 show()
 pinned.value=open.value
 trigger.value?.focus({preventScroll:true})
}
function dismiss(){
 close()
 trigger.value?.focus({preventScroll:true})
}
function outside(e:Event){
 if(!root.value?.contains(e.target as Node))close()
}
function escape(e:KeyboardEvent){
 if(e.key!=='Escape')return
 e.preventDefault()
 e.stopPropagation()
 if(pinned.value)dismiss()
 else close()
}
watch(popup,close)
watch(open,(visible,_,cleanup)=>{
 if(!visible)return
 document.addEventListener('pointerdown',outside,true)
 document.addEventListener('focusin',outside,true)
 document.addEventListener('keydown',escape,true)
 cleanup(()=>{
   document.removeEventListener('pointerdown',outside,true)
   document.removeEventListener('focusin',outside,true)
   document.removeEventListener('keydown',escape,true)
 })
})
</script>

<template>
 <div ref="space" class="device-space">
  <div class="probe" ref="probe" aria-hidden="true">
   <span v-for="(label,i) in labels" :key="i" class="trigger"><Cpu :size="14"/>{{label}}</span>
  </div>
  <div class="device-info" ref="root" @mouseenter="show" @mouseleave="!pinned&&close()">
   <button id="deviceInfo" ref="trigger" type="button" class="quiet trigger" :aria-label="$t('设备信息')"
    :aria-description="labels[0]" :aria-expanded="open" :aria-controls="open?'device-panel':undefined" @click="toggle">
    <Cpu :size="14" aria-hidden="true"/>{{shown}}
   </button>
   <DevicePanel v-if="open" @dismiss="dismiss" @pin="pinned=true"/>
  </div>
 </div>
</template>

<style scoped>
.device-space{position:relative;display:flex;justify-content:flex-end;min-width:26px;flex:1}
.device-info{position:relative}
.probe{position:absolute;inset:0;height:0;overflow:hidden;visibility:hidden;pointer-events:none}
.trigger{display:flex;align-items:center;width:max-content;height:21px;border:1px solid transparent;
 padding:0 5px;gap:6px;font-weight:500;color:var(--secondary)}
.trigger[aria-expanded=true]{color:var(--accent);background:var(--active)}
</style>
