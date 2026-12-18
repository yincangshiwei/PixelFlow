import {positions,type Item} from './catalog.ts'

export const layerCompatibility={naturalText:false,limitHeight:false}
export function newLayer(type:'text'|'image',page=false){
 return {
  ...layerCompatibility,
  type,name:type==='text'?'文字':'图片',visible:true,opacity:100,content:'PixelFlow',source:'fixed',asset:'',fileName:'',
  fontFamily:'Microsoft YaHei',bold:true,color:'#173C38',size:page?24:140,autoWrap:false,autoShrink:true,minSize:8,
  align:'center',vertical:'center',boxWidth:page?12:48,boxHeight:0,boxUnit:page?'cm':'percent',
  width:page?5:600,height:page?3:385,keepRatio:true,fit:true,
  layoutMode:'anchor',anchor:type==='text'?'bottom_center':'top_left',x:0,y:0,offsetX:0,offsetY:0,margin:page?0.5:36,keepInside:true,
  placement:'overlay',excelFile:'',matchColumn:1,dataColumn:2,startRow:2
 }
}
export type Layer=ReturnType<typeof newLayer>
export function legacyLayer(raw:Partial<Layer>,page=false){
 const next={...newLayer(raw.type==='image'?'image':'text',page),...raw}
 if(!raw.layoutMode){
   next.layoutMode='percent'
   if(raw.type==='image'&&raw.size)next.width=page?raw.size/1500*33:raw.size
   if(raw.type==='text'&&page&&raw.size)next.size=Math.round(raw.size*33/1500*72/2.54)
 }
 return next
}
export const rounded=(n:number,decimal=false)=>decimal?Math.round(n*100)/100:Math.round(n)
export const ratioOf=(image?:Item)=>image?.w&&image.h?image.w/image.h:1
export function positionLayer(l:Layer,w:number,h:number,page:boolean,image?:Item,textWidth=0){
 const minimum=page ? .01 : 1
 const margin=l.layoutMode==='anchor'?Math.max(0,Math.min(l.margin,(Math.min(w,h)-minimum)/2)):0
 const spaceW=Math.max(.01,w-2*margin),spaceH=Math.max(.01,h-2*margin)
 let width=l.width,height=l.keepRatio?l.width/ratioOf(image):l.height
 const pt=page?2.54/72:1
 let font=l.size*pt
 if(l.type==='text'&&l.naturalText&&l.layoutMode==='free'){
  width=Math.max(minimum,textWidth*font)
  height=font*1.28
 }else if(l.type==='text'){
  width=l.boxUnit==='percent'?l.boxWidth*w/100:l.boxWidth
  const bound=l.keepInside||l.layoutMode==='anchor'
  if(bound)width=Math.min(width,spaceW)
  const limit=Math.min(l.boxHeight||Infinity,bound?spaceH:Infinity)
  const textHeight=()=>font*1.28*(l.autoWrap?Math.max(1,Math.ceil(textWidth*font/width)):1)
  if(l.autoShrink){
   const min=Math.min(l.size,l.minSize)*pt
   if(!l.autoWrap&&textWidth*font>width)font=Math.max(min,width/textWidth)
   while(font>min&&textHeight()>limit)font=Math.max(min,font-pt)
  }
  height=Math.min(l.boxHeight||textHeight(),limit)
 }else{
  if(l.limitHeight&&l.keepRatio&&height>l.height){width*=l.height/height;height=l.height}
  if(l.fit){
   const k=Math.min(1,spaceW/width,spaceH/height)
   width*=k;height*=k
  }
 }
 const i=Math.max(0,positions.indexOf(l.anchor))
 let left=l.x,top=l.y
 if(l.layoutMode==='anchor'){
  left=margin+(spaceW-width)*(i%3)/2+l.offsetX
  top=margin+(spaceH-height)*Math.floor(i/3)/2+l.offsetY
 }else if(l.layoutMode==='percent'){
  left=w*l.x/100-width/2;top=h*l.y/100-height/2
 }
 if(l.keepInside){
  left=Math.max(margin,Math.min(left,w-width-margin))
  top=Math.max(margin,Math.min(top,h-height-margin))
 }
 return {left,top,width,height,font}
}
