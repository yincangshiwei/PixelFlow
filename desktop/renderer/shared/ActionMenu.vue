<script lang="ts">
// 不同区域的菜单共用一个活动位置，切换时不把焦点抢回旧触发器。
let dismissActive:(()=>void)|undefined
</script>
<script setup lang="ts">
import {nextTick,onBeforeUnmount,ref,type Component} from 'vue'

type Action={
 label:string
 icon?:Component
 disabled?:boolean
 run:()=>void
 danger?:boolean
 divider?:boolean
 hint?:string
 checked?:boolean
 description?:string
 literal?:boolean
}
defineProps<{items:Action[],heading?:string,translated?:boolean}>()

const panel=ref<HTMLElement>()
const host=ref<HTMLElement>(document.body)
const visible=ref(false)
let opener:HTMLElement|null=null
let trigger:HTMLElement|null=null
let listeners:AbortController|undefined

function close(restore=true){
 if(!visible.value)return
 visible.value=false
 listeners?.abort()
 if(dismissActive===dismiss)dismissActive=undefined
 if(restore&&opener?.isConnected)opener.focus({preventScroll:true})
 opener=trigger=null
}
function dismiss(){close(false)}
function outside(event:Event){
 const target=event.target
 if(target instanceof Node&&(panel.value?.contains(target)||trigger?.contains(target)))return
 dismiss()
}
function enabled(){
 return Array.from(panel.value?.querySelectorAll<HTMLButtonElement>('button:enabled')??[])
}
async function open(event:MouseEvent|KeyboardEvent){
 const target=event.target instanceof Element?event.target:null
 if(target?.closest('input,textarea,select,[contenteditable]:not([contenteditable="false"])'))return
 const anchor=event.currentTarget instanceof HTMLElement?event.currentTarget:target?.closest<HTMLElement>('button,[tabindex]')
 if(!anchor)return
 host.value=anchor.closest('dialog')??document.body
 event.preventDefault()
 event.stopPropagation()
 const context=event.type==='contextmenu'&&event instanceof MouseEvent
 if(!context&&trigger===anchor){close();return}
 dismissActive?.()
 dismissActive=dismiss
 trigger=context?null:anchor
 opener=target?.closest<HTMLElement>('button,[tabindex],a[href]')??anchor.closest<HTMLElement>('button,[tabindex],a[href]')??(document.activeElement instanceof HTMLElement?document.activeElement:null)
 const rect=anchor.getBoundingClientRect()
 const x=context?event.clientX:rect.left
 const y=context?event.clientY:rect.bottom+4
 const controller=listeners=new AbortController()
 const options={capture:true,signal:controller.signal}
 document.addEventListener('pointerdown',outside,options)
 document.addEventListener('click',outside,options)
 // Selecting an item can scroll it into view. Dismiss on user input only.
 document.addEventListener('wheel',outside,options)
 window.addEventListener('resize',dismiss,options)
 window.addEventListener('blur',dismiss,{signal:controller.signal})
 visible.value=true
 await nextTick()
 const el=panel.value
 if(!el||controller.signal.aborted)return
 const gap=6
 const right=document.documentElement.clientWidth-el.offsetWidth-gap
 const bottom=document.documentElement.clientHeight-el.offsetHeight-gap
 const above=(context?y:rect.top-4)-el.offsetHeight
 el.style.left=Math.max(gap,Math.min(x,right))+'px'
 el.style.top=Math.max(gap,y<=bottom?y:above>=gap?above:bottom)+'px'
 el.scrollTop=0
 const selected=el.querySelector<HTMLButtonElement>('button:enabled[aria-checked=true]')
 ;(selected??enabled()[0]??el).focus({preventScroll:true})
}
function keys(event:KeyboardEvent){
 const {key}=event
 if(key==='Tab'){close();return}
 if(key==='Escape'){event.preventDefault();close();return}
 if(!['ArrowDown','ArrowUp','Home','End'].includes(key))return
 event.preventDefault()
 const buttons=enabled()
 const n=buttons.length
 if(!n)return
 const i=buttons.findIndex(b=>b===document.activeElement)
 const next=key==='Home'?0:key==='End'?n-1:key==='ArrowDown'?(i+1)%n:i<=0?n-1:i-1
 buttons[next].focus()
}
function choose(item:Action){
 if(item.disabled)return
 close()
 item.run()
}
onBeforeUnmount(dismiss)
defineExpose({open,close,visible})
</script>
<template>
 <Teleport :to="host">
  <div v-if="visible" ref="panel" role="menu" :aria-label="(heading||$t('快捷操作'))" class="action-menu" tabindex="-1"
       @keydown.stop="keys" @contextmenu.prevent.stop>
   <div v-if="heading" class="menu-title" aria-hidden="true">{{heading}}</div>
   <template v-for="(item,index) in items" :key="item.label">
    <div v-if="index&&item.divider" role="separator"/>
    <button type="button" :role="item.checked===undefined?'menuitem':'menuitemradio'" :aria-checked="item.checked"
            tabindex="-1" :aria-label="translated||item.literal?item.label:$t(item.label)" :aria-description="translated||item.literal?item.description:$t(item.description)" :disabled="item.disabled"
            :class="{danger:item.danger}" @click.stop="choose(item)">
     <slot name="item" :item="item" :index="index">
      <span aria-hidden="true" class="symbol"><component v-if="item.icon" :is="item.icon"/></span>
      <span class="caption">{{translated||item.literal?item.label:$t(item.label)}}</span>
      <small v-if="item.hint">{{translated||item.literal?item.hint:$t(item.hint)}}</small>
     </slot>
    </button>
   </template>
   <slot name="footer"/>
  </div>
 </Teleport>
</template>
<style scoped>
.action-menu{
 position:fixed;z-index:30;left:0;top:0;padding:4px;outline:none;
 width:max-content;min-width:min(172px,100vw - 12px);max-width:calc(100vw - 12px);
 max-height:calc(100vh - 12px);overflow:auto;overscroll-behavior:contain;
 background:var(--bg);border:1px solid var(--edge);border-radius:8px;
 box-shadow:var(--shadow),0 8px 26px #10243121
}
.action-menu [role=separator]{height:1px;background:var(--border);margin:4px}
.menu-title{font-size:12px;color:var(--muted);font-weight:600;margin:5px 9px 6px}
.action-menu button{
 width:100%;height:var(--control);justify-content:flex-start;gap:8px;padding-inline:8px;
 font-weight:400;border:none;border-radius:4px;background:transparent
}
.symbol{display:grid;place-items:center;width:16px;flex:none}
.caption,small{overflow:hidden;text-overflow:ellipsis}
small{margin-left:auto;padding-left:12px}
.action-menu button:enabled:is(:hover,:focus-visible){outline:none;background:var(--active);color:var(--accent)}
.action-menu button[role=menuitemradio]{height:auto;padding:8px 10px;white-space:normal;text-align:left}
.action-menu button[aria-checked=true]{background:var(--active);color:var(--accent)}
.action-menu button[role=menuitemradio]:focus-visible{outline:1px solid var(--accent);outline-offset:-1px}
.action-menu button.danger:enabled:is(:hover,:focus-visible){background:var(--danger-bg);color:var(--danger)}
.action-menu button:disabled{background:none;color:var(--off);opacity:.75}
</style>
