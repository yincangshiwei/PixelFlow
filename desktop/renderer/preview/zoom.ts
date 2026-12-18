import {nextTick,type Ref} from 'vue'

// Normalize mouse wheels and high-resolution trackpads without rounding intermediate steps.
export function wheelScale(event:WheelEvent,current:number,min:number,max:number){
 if(!(event.ctrlKey||event.metaKey)||!event.deltaY)return
 if(event.target instanceof Element&&event.target.closest('.value-box,input:not([type=checkbox]),textarea,select,[contenteditable]'))return
 event.preventDefault()
 const unit=event.deltaMode===1?16:event.deltaMode===2?window.innerHeight:1
 const delta=Math.max(-300,Math.min(300,event.deltaY*unit))
 return Math.min(max,Math.max(min,current*Math.exp(-delta*.0016)))
}

// Re-measure the same element after Vue lays it out. A grid reflow can change both
// its dimensions and its row, so scaling the previous scroll offset is insufficient.
export function zoomAt(view:HTMLElement,anchor:Element|null,scale:Ref<number>,next:number,point?:MouseEvent,canvas?:HTMLElement){
 if(scale.value===next)return
 const area=view.getBoundingClientRect()
 const x=point?.clientX??area.left+view.clientWidth/2
 const y=point?.clientY??area.top+view.clientHeight/2
 const rect=anchor?.getBoundingClientRect()
 const u=rect?.width?(x-rect.left)/rect.width:0
 const v=rect?.height?(y-rect.top)/rect.height:(view.scrollTop+y-area.top)/view.scrollHeight
 scale.value=next
 nextTick(async()=>{
  // 宫格在布局后根据新列数修正占位高度和滚动位置，再对齐指针。
  if(!canvas)await nextTick()
  if(!view.isConnected||scale.value!==next||anchor&&!view.contains(anchor))return
  if(canvas)canvas.style.translate=''
  const after=anchor?.getBoundingClientRect()
  if(!after){view.scrollTop=v*view.scrollHeight-(y-area.top);return}
  const dx=x-after.left-u*after.width,dy=y-after.top-v*after.height
  if(canvas&&point&&next<1){
   // Below fit there are no scrollbars. Shift within the available margins and
   // use percentages so the whole image stays visible when the pane is resized.
   const limit=(1-next)/(2*next)
   const offset=(distance:number,length:number)=>100*Math.max(-limit,Math.min(limit,distance/length))+'%'
   const bounds=canvas.getBoundingClientRect()
   canvas.style.translate=offset(dx,bounds.width)+' '+offset(dy,bounds.height)
  }else view.scrollBy(-dx,-dy)
 })
}
