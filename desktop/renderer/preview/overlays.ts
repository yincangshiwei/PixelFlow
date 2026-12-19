import type {Item,Layer} from '../domain/catalog'
import type {Preview} from '../../../contracts/responses.mts'
import {stem} from '../domain/catalog'
import {positionLayer} from '../domain/layers'
import {assetFor} from '../workspace/layerAssets'
import {placement} from './placement'
const context=document.createElement('canvas').getContext('2d')
export function layerBox(l:Layer,item:Item,w:number,h:number,doc:boolean){
 const content=l.source==='filename'?stem(item):l.source==='excel'?(l.content||'Excel'):l.content
 const image=l.type==='image'?assetFor(l):undefined
 if(context)context.font=(l.bold?'bold ':'')+'100px "'+l.fontFamily+'"'
 const em=(context?.measureText(content).width||0)/100
 return {content,image,...positionLayer(l,w,h,doc,image,em)}
}
// 绘制由引擎完成。选区仅投影本次实际出现的图层，避免根据输入顺序猜测页首图和文字宽度。
export function buildOverlays(ls:Layer[],preview:Preview|undefined,pageWidth:number){
 const boxes=preview?.details.layer_boxes
 if(!preview||!Array.isArray(boxes))return []
 const {width:w,height:h}=preview
 const details=preview.details.overlays
 const offsets=new Map<number,number[]>()
 if(Array.isArray(details))for(const layer of details){
  if(Array.isArray(layer?.ink_offset))offsets.set(layer.index,layer.ink_offset)
 }
 return boxes.flatMap(box=>{
  if(!Array.isArray(box)||box.length!==5||!box.every(Number.isFinite))return []
  const [i,left,top,width,height]=box
  if(!ls[i]?.visible||width<=0||height<=0)return []
  const [inkX,inkY]=offsets.get(i)??[0,0]
  const rect={left,top,width,height,inkX,inkY}
  return [{i,rect,layer:ls[i],position:placement(ls[i],rect,preview,pageWidth),image:preview.motion?.layers[i],style:{
   left:left/w*100+'%',top:top/h*100+'%',width:width/w*100+'%',height:height/h*100+'%'
  }}]
 })
}
