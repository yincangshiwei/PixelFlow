import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch,type Ref} from 'vue'
import {mode} from '../workspace/editor'
import {active} from '../workspace/materials'
import {gridZoom,visible} from '../workspace/gallery'
import {rowWindow} from '../domain/virtualRows'

// 小批保留按内容自动撑高的卡片。大批只创建可视区和上下两行的预览与观察器。
export function useVirtualGallery(view:Ref<HTMLElement|undefined>){
 const virtual=computed(()=>visible.value.length>64)
 const metrics=ref({columns:1,stride:90,gap:0,height:540,top:0})
 const range=computed(()=>{
   const {columns,stride,gap,height,top}=metrics.value
   return virtual.value?rowWindow(visible.value.length,columns,stride,gap,top,height):
     {start:0,end:visible.value.length,before:0,after:0}
 })
 const rows=computed(()=>visible.value.slice(range.value.start,range.value.end))
 function scroll(){
   const el=view.value
   if(!el||!virtual.value)return
   const top=el.scrollTop
   const {stride,columns,gap,height}=metrics.value
   const {start,end}=rowWindow(visible.value.length,columns,stride,gap,top,height)
   if(start!==range.value.start||end!==range.value.end)metrics.value.top=top
 }
 function measure(keepIndex?:number){
   const el=view.value
   if(!el||!virtual.value)return
   const grid=mode.value==='grid'
   const css=getComputedStyle(el)
   const columns=grid?Math.max(1,css.gridTemplateColumns.split(' ').length):1
   const gap=parseFloat(css.rowGap)||0
   const row=el.querySelector<HTMLElement>('.file-row')
   if(!row)return
   const stride=row.getBoundingClientRect().height+gap
   if(!stride)return
   const top=keepIndex===undefined?el.scrollTop:Math.floor(keepIndex/columns)*stride
   metrics.value={top,columns,stride,gap,height:el.clientHeight}
   if(keepIndex!==undefined)nextTick(()=>{el.scrollTop=top;scroll()})
 }
 function reveal(index:number,focus=false){
   const el=view.value
   if(!el||index<0)return
   if(virtual.value){
     const {stride,columns,height}=metrics.value
     const top=Math.floor(index/columns)*stride
     const header=el.querySelector('.table-head')?.clientHeight??0
     if(top<el.scrollTop||top+stride>el.scrollTop+height-header){
       el.scrollTop=top
       scroll()
     }
   }
   nextTick(()=>{
     const button=el.querySelector<HTMLButtonElement>('.chosen .file-open')
     if(!button)return
     const area=el.getBoundingClientRect(),box=button.getBoundingClientRect()
     if(box.top>=area.bottom||box.bottom<=area.top+(el.querySelector('.table-head')?.clientHeight??0))
       button.scrollIntoView({block:'nearest'})
     if(focus)button.focus({preventScroll:true})
   })
 }
 const showActive=()=>reveal(visible.value.findIndex(it=>it.id===active.value))
 const observer=new ResizeObserver(()=>{
   const {stride,columns}=metrics.value
   const first=Math.floor((view.value?.scrollTop??0)/stride)*columns
   measure()
   if(columns!==metrics.value.columns||stride!==metrics.value.stride)measure(first)
 })
 onMounted(()=>{
   if(view.value)observer.observe(view.value)
   measure()
   nextTick(showActive)
 })
 onBeforeUnmount(()=>observer.disconnect())
 watch([mode,virtual],()=>{measure();nextTick(showActive)},{flush:'post'})
 watch(active,showActive,{flush:'post'})
 watch(()=>visible.value.length,()=>{measure();scroll()},{flush:'post'})
 // 缩放时保留光标锚点所在行，随后由 zoomAt 校正像素偏移。
 let anchor=-1
 function setAnchor(item:Element|null){
   anchor=Number(item?.closest<HTMLElement>('.file-row')?.dataset.index??-1)
 }
 watch(gridZoom,()=>{
   if(!virtual.value)return
   const rect=view.value?.querySelector<HTMLElement>('[data-index="'+anchor+'"]')
   const {columns,stride}=metrics.value
   const offset=(view.value?.scrollTop??0)-Math.floor(anchor/columns)*stride
   measure()
   if(anchor>=0&&rect&&view.value){
     const m=metrics.value
     m.top=Math.max(0,Math.floor(anchor/m.columns)*m.stride+offset)
     view.value.scrollTop=m.top
     nextTick(()=>{if(view.value)view.value.scrollTop=m.top})
   }else nextTick(showActive)
   anchor=-1
 },{flush:'post'})
 return {rows,range,virtual,scroll,reveal,showActive,setAnchor}
}
