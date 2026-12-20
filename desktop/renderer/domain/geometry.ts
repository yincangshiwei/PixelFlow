export function defaultGeometry(){
  return {
    enable_rotate:false,rotate:0,flip_h:false,flip_v:false,
    enable_crop:false,crop_mode:'ratio',crop_w:1,crop_h:1,crop_anchor:'center',
    adapt_orientation:false,edge_color:'auto',edge_tolerance:12,crop_x:0,crop_y:0,
    enable_resize:false,resize_mode:'long',resize_w:1200,resize_h:1200,no_upscale:true,
  }
}
export type Geometry=ReturnType<typeof defaultGeometry>
export type ResizeSpec=Pick<Geometry,'resize_mode'|'resize_w'|'resize_h'>
export type CropBox={x:number,y:number,w:number,h:number}
export type CropHandle='move'|'draw'|'n'|'s'|'e'|'w'|'ne'|'nw'|'se'|'sw'
type Point={x:number,y:number}
type Bounds={w:number,h:number}

const clamp=(n:number,min:number,max:number)=>Math.max(min,Math.min(max,Math.round(n)))

// 坐标始终以转正、旋转和翻转后的整图为准，右边和下边取开区间。
export function fitCrop(box:CropBox,size:Bounds):CropBox{
  const x=clamp(box.x,0,size.w-1),y=clamp(box.y,0,size.h-1)
  return {x,y,w:clamp(box.w,1,size.w-x),h:clamp(box.h,1,size.h-y)}
}

export function dragCrop(box:CropBox,size:Bounds,handle:CropHandle,from:Point,to:Point):CropBox{
  const dx=to.x-from.x,dy=to.y-from.y
  if(handle==='move'){
    return {...box,x:clamp(box.x+dx,0,size.w-box.w),y:clamp(box.y+dy,0,size.h-box.h)}
  }
  if(handle==='draw'){
    const x=clamp(Math.min(from.x,to.x),0,size.w-1),y=clamp(Math.min(from.y,to.y),0,size.h-1)
    return {x,y,w:clamp(Math.max(from.x,to.x),x+1,size.w)-x,h:clamp(Math.max(from.y,to.y),y+1,size.h)-y}
  }
  const right=box.x+box.w,bottom=box.y+box.h
  const x=handle.includes('w')?clamp(box.x+dx,0,right-1):box.x
  const y=handle.includes('n')?clamp(box.y+dy,0,bottom-1):box.y
  const x2=handle.includes('e')?clamp(right+dx,x+1,size.w):right
  const y2=handle.includes('s')?clamp(bottom+dy,y+1,size.h):bottom
  return {x,y,w:x2-x,h:y2-y}
}
