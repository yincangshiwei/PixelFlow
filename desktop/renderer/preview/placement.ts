import {positions,type Layer} from '../domain/catalog.ts'

export type Box={left:number,top:number,width:number,height:number,inkX:number,inkY:number}
export type Point={x:number,y:number}
type Size={width:number,height:number}

const clamp=(n:number,lo:number,hi:number)=>Math.max(lo,Math.min(n,hi))
// Python 的 round 在半像素处取偶数。奇数宽度的居中框也应和导出对齐。
function pixel(n:number){
 const i=Math.floor(n)
 return n-i===.5&&i%2===0?i:Math.round(n)
}
export function direction(key:string){
 switch(key){
  case 'ArrowLeft':return {x:-1,y:0}
  case 'ArrowRight':return {x:1,y:0}
  case 'ArrowUp':return {x:0,y:-1}
  case 'ArrowDown':return {x:0,y:1}
 }
}
export function gridStep(index:number,d:Point){
 return clamp(Math.floor(index/3)+d.y,0,2)*3+clamp(index%3+d.x,0,2)
}

// 单图以当前工作副本的像素计，页面两个方向都用同一厘米比例。
// 以可见位置为起点，避免越界后向反方向拖动或微调时出现一段空行程。
export function placement(l:Layer,box:Box,canvas:Size,pageWidth=0){
 const anchor=l.layoutMode==='anchor',percent=l.layoutMode==='percent'
 const unit=pageWidth?canvas.width/pageWidth:1
 const margin=anchor?Math.min(pixel(l.margin*unit),Math.floor((Math.min(canvas.width,canvas.height)-1)/2)):0
 const index=Math.max(0,positions.indexOf(l.anchor))
 function axis(length:number,size:number,align:number,ink:number){
  const scale=percent?length/100:unit
  const origin=anchor?pixel(margin+(length-2*margin-size)*align/2):percent?-size/2:ink
  const bound=(v:number)=>l.keepInside?clamp(v,margin,length-size-margin):v
  const project=(v:number)=>pixel(bound(origin+v*scale))
  function shift(v:number,delta:number,live:boolean){
   if(!delta)return v
   // 旧版按中心百分比定位，奇数宽的框可能恰好落在半像素处。
   const initial=percent?project(v):bound(origin+v*scale)
   const target=bound(initial+delta)
   if(target===initial)return v
   const precision=percent?1e6:pageWidth?100:1
   const raw=(target-origin)/scale
   const value=live?raw:Math.round(raw*precision)/precision
   return value===0?0:clamp(value,anchor?-99999:0,percent?100:99999)
  }
  const follow=(v:number,delta:number)=>delta?bound(origin+shift(v,delta,true)*scale):project(v)
  return {project,shift,follow}
 }
 const horizontal=axis(canvas.width,box.width,index%3,box.inkX)
 const vertical=axis(canvas.height,box.height,Math.floor(index/3),box.inkY)
 const start=anchor?{x:l.offsetX,y:l.offsetY}:{x:l.x,y:l.y}
 return {
  step:pageWidth?unit/100:1,
  project:()=>({left:horizontal.project(start.x),top:vertical.project(start.y)}),
  // 大倍率下指针可移动不足一个原图像素。松手前先按屏幕上的连续位移显示。
  follow:(dx:number,dy:number)=>({left:horizontal.follow(start.x,dx),top:vertical.follow(start.y,dy)}),
  move:(dx:number,dy:number)=>({x:horizontal.shift(start.x,dx,false),y:vertical.shift(start.y,dy,false)}),
  apply:({x,y}:Point)=>{
   if(anchor){l.offsetX=x;l.offsetY=y}
   else{l.x=x;l.y=y}
  }
 }
}

export function subjectShift(details:Record<string,unknown>,position:string){
 const {available_box:area,layout_display_size:size,paste_pos:at}=details
 const i=positions.indexOf(position)
 if(i<0||!Array.isArray(area)||!Array.isArray(size)||!Array.isArray(at))return
 const x=area[0]+Math.floor((area[2]-area[0]-size[0])*(i%3)/2)-at[0]
 const y=area[1]+Math.floor((area[3]-area[1]-size[1])*Math.floor(i/3)/2)-at[1]
 if(x||y)return {x,y}
}
