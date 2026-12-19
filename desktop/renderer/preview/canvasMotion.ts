import {computed,onBeforeUnmount,shallowReactive,shallowRef,watch,type Ref} from 'vue'
import type {Preview} from '../../../contracts/responses.mts'
import {positions,type Layer} from '../domain/catalog'
import {feature,layerIndex} from '../workspace/editor'
import {canvasOrigin,pickLayer} from '../workspace/layerSelection'
import {layers,layout,page} from './composition'
import {buildOverlays} from './overlays'
import {direction,gridStep,subjectShift,type Point} from './placement'

type Overlay=ReturnType<typeof buildOverlays>[number]
type Drag={id:number,start:Point,rect:DOMRect,overlay?:Overlay}
export function useCanvasMotion(paper:Ref<HTMLElement|undefined>,info:Ref<Preview|undefined>,enabled:Ref<boolean>){
 const doc=computed(()=>feature.value==='img2doc')
 const word=computed(()=>doc.value&&page.value.format==='DOCX')
 const canPlace=computed(()=>enabled.value&&feature.value==='transparent_image'&&layout.value.enable_layout)
 const drag=shallowRef<Drag>()
 const target=shallowRef<{left:number,top:number}>()
 const grid=shallowRef<string>()
 const loaded=shallowReactive(new Set<string>())
 const shown=shallowRef<Layer[]>([])
 // 调序、删除、换图时，旧帧的索引不能命中新图层。
 watch(info,data=>{
  shown.value=data?.details.layer_boxes?layers.value.slice():[]
  const ids=data?.motion?[data.motion.background,...Object.values(data.motion.layers)]:[]
  for(const id of loaded)if(!ids.includes(id))loaded.delete(id)
  if(!data)cancel()
 })
 const boxes=computed(()=>buildOverlays(shown.value,info.value,doc.value?page.value.width_cm:0))
 const overlays=computed(()=>boxes.value.map(box=>{
  const {i,rect,position,layer}=box
  const point=drag.value?.overlay?.layer===layer?target.value:undefined
  const {left,top}=word.value?rect:point??position.project()
  const dx=left-rect.left,dy=top-rect.top
  const transform=dx||dy?'translate('+dx*100/rect.width+'%,'+dy*100/rect.height+'%)':''
  return {i,image:box.image,valid:layer===layers.value[i],style:{...box.style,transform}}
 }))
 const split=computed(()=>!!info.value?.motion&&loaded.has(info.value.motion.background)&&
  overlays.value.some(o=>o.style.transform)&&overlays.value.every(o=>o.valid&&o.image&&loaded.has(o.image)))
 const position=computed(()=>grid.value??layout.value.subject_position)
 // 透明图只有纯色底。平移已合成的图像，只填充露出的边缘，避免半透明底色叠加两次。
 const subject=computed(()=>{
  const data=info.value
  if(!canPlace.value||!data)return
  const delta=subjectShift(data.details,position.value)
  if(!delta)return
  const x=delta.x*100/data.width,y=delta.y*100/data.height
  const color=layout.value.canvas_color
  const background=data.format==='jpg'?`linear-gradient(${color},${color}) ${layout.value.jpg_background||'#fff'}`:color
  const clipPath=`polygon(evenodd,0 0,100% 0,100% 100%,0 100%,0 0,${x}% ${y}%,${x+100}% ${y}%,${x+100}% ${y+100}%,${x}% ${y+100}%,${x}% ${y}%)`
  return {translate:`${x}% ${y}%`,fill:{background,clipPath}}
 })
 const focusable=computed(()=>canPlace.value||enabled.value&&!word.value&&overlays.value.length>0)
 watch(focusable,(active,_,cleanup)=>{
  if(!active)return
  canvasOrigin.value=layer=>{
   const box=boxes.value.find(o=>o.layer===layer)
   if(!box||!info.value)return
   const {left,top}=box.position.project()
   const unit=doc.value?info.value.width/page.value.width_cm:1
   return {left:left/unit,top:top/unit}
  }
  cleanup(()=>{canvasOrigin.value=undefined})
 })
 function selected(i:number){
  return boxes.value.find(o=>o.i===i&&layers.value[i]===o.layer)
 }
 function begin(e:PointerEvent,i=-1){
  const el=paper.value
  if(!enabled.value||!el||e.button!==0||drag.value)return
  const overlay=selected(i)
  if(overlay)pickLayer(i)
  if(!focusable.value||i>=0&&!overlay)return
  e.preventDefault()
  el.focus({preventScroll:true})
  if(!overlay&&!canPlace.value)return
  el.setPointerCapture(e.pointerId)
  drag.value={id:e.pointerId,start:{x:e.clientX,y:e.clientY},rect:el.getBoundingClientRect(),overlay}
 }
 let frame=0,latest:PointerEvent
 function track(e:PointerEvent,commit=false){
  const d=drag.value,data=info.value
  if(!d||!data||!enabled.value)return
  const {rect,start,overlay}=d
  if(!rect.width||!rect.height)return
  if(overlay){
   const dx=(e.clientX-start.x)*data.width/rect.width,dy=(e.clientY-start.y)*data.height/rect.height
   if(overlay.layer!==layers.value[overlay.i])return
   if(commit)overlay.position.apply(overlay.position.move(dx,dy))
   else target.value=overlay.position.follow(dx,dy)
  }else if(grid.value||Math.hypot(e.clientX-start.x,e.clientY-start.y)>=3){
   const cell=(v:number)=>Math.max(0,Math.min(2,Math.floor(v*3)))
   grid.value=positions[cell((e.clientY-rect.top)/rect.height)*3+cell((e.clientX-rect.left)/rect.width)]
  }
 }
 function move(e:PointerEvent){
  if(drag.value?.id!==e.pointerId)return
  latest=e
  if(!frame)frame=requestAnimationFrame(()=>{frame=0;track(latest)})
 }
 function cancel(e?:PointerEvent){
  const id=drag.value?.id
  if(id===undefined||e&&id!==e.pointerId)return false
  cancelAnimationFrame(frame);frame=0
  drag.value=undefined;target.value=undefined;grid.value=undefined
  if(paper.value?.hasPointerCapture(id))paper.value.releasePointerCapture(id)
  return true
 }
 function finish(e:PointerEvent){
  const d=drag.value
  if(!d||d.id!==e.pointerId)return
  track(e,true)
  if(grid.value&&canPlace.value)layout.value.subject_position=grid.value
  cancel(e)
 }
 watch(enabled,ok=>{if(!ok)cancel()})
 onBeforeUnmount(()=>cancel())
 function key(e:KeyboardEvent){
  if(e.key==='Escape'&&cancel()){e.preventDefault();return}
  const d=direction(e.key)
  if(!d||!focusable.value||!info.value)return
  const onPaper=e.target===paper.value
  if(!onPaper&&!(e.target instanceof HTMLElement&&e.target.closest('[data-layer-move]')))return
  if(drag.value){e.preventDefault();return}
  if(onPaper&&canPlace.value){
   e.preventDefault()
   layout.value.subject_position=positions[gridStep(positions.indexOf(position.value),d)]
  }else{
   const box=selected(layerIndex.value)
   if(!box||word.value)return
   e.preventDefault()
   const step=box.position.step*(e.shiftKey?10:1)
   box.position.apply(box.position.move(d.x*step,d.y*step))
  }
 }
 return {word,canPlace,focusable,overlays,loaded,split,subject,position,drag,begin,move,finish,cancel,key}
}
