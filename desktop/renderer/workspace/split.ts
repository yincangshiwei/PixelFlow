import {computed,reactive,ref,onMounted,onUnmounted,watch} from 'vue'
import {workflowOpen} from '../workflow/session'
import {outputFolded} from '../workflow/outputPolicy'
import {persist,load} from '../shared/browser'
import {inspectorHidden} from './editor'
import {logsCollapsed} from '../jobs/logs'

export function useSplit(){
 const sizes=reactive({logs:0,...load('split',{right:0,dock:0})})
 if(sizes.right<480)sizes.right=0
 // Each fresh workspace starts with its output policy visible for review.
 const outputCollapsed=ref(false)
 const folded=computed(()=>workflowOpen.value?outputFolded.value:outputCollapsed.value)
 const dockKey=computed(()=>folded.value?'logs':'dock')
 const width=ref(window.innerWidth)
 const height=ref(window.innerHeight)
 const resize=()=>{width.value=window.innerWidth;height.value=window.innerHeight}
 onMounted(()=>window.addEventListener('resize',resize))
 onUnmounted(()=>window.removeEventListener('resize',resize))
 const panes=computed(()=>{
   const preferred=sizes.right?sizes.right+'px':'min(1000px,54%)'
   const right=inspectorHidden.value?'0px':'clamp(480px,'+preferred+',100% - 416px)'
   return {gridTemplateColumns:'minmax(0,1fr) '+right}
 })
 watch(()=>[height.value,dockKey.value,sizes[dockKey.value]],()=>{
   const css=document.documentElement.style
   const chosen=sizes[dockKey.value]
   if(!chosen&&!folded.value){css.removeProperty('--dock-height');return}
   const min=folded.value?108:height.value>845?191:height.value>715?174:161
   const fallback=height.value>845?137:height.value>715?124:116
   css.setProperty('--dock-height',Math.min(Math.max(chosen||fallback,min),height.value*0.46)+'px')
 },{immediate:true})
 function drag(e:PointerEvent,key:'right'|'dock'){
   if(e.button!==0)return
   const el=e.currentTarget as HTMLElement
   const column=key==='dock'?el.parentElement:el.nextElementSibling
   const rect=column!.getBoundingClientRect()
   el.setPointerCapture(e.pointerId)
   el.onpointermove=(ev)=>{
     if(key==='dock'){
       sizes[dockKey.value]=Math.max(1,rect.height+e.clientY-ev.clientY)
       return
     }
     const desired=rect.width-(ev.clientX-e.clientX)
     sizes[key]=Math.min(width.value-416,Math.max(480,desired))
   }
   el.onlostpointercapture=()=>{el.onpointermove=null}
 }
 watch(sizes,()=>persist('split',sizes))
 function resetDock(){sizes[dockKey.value]=0}
 function reset(){sizes.right=sizes.dock=sizes.logs=0;inspectorHidden.value=logsCollapsed.value=false}
 return {panes,sizes,drag,reset,resetDock,outputCollapsed}
}
