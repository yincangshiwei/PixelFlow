export type Transform={scale:number,x:number,y:number}

export function fitImage(width:number,height:number,w:number,h:number):Transform{
  const scale=Math.min(w/width,h/height)
  return {scale,x:(w-width*scale)/2,y:(h-height*scale)/2}
}

export function zoomAt(view:Transform,fit:number,x:number,y:number,factor:number):Transform{
  const scale=Math.min(Math.max(16,fit*8),Math.max(fit/4,view.scale*factor))
  const ratio=scale/view.scale
  return {scale,x:x-(x-view.x)*ratio,y:y-(y-view.y)*ratio}
}

export function clampPosition(view:Transform,width:number,height:number,w:number,h:number):Transform{
  const overlap=Math.min(24,view.scale*width/2,view.scale*height/2)
  return {scale:view.scale,
    x:Math.max(overlap-width*view.scale,Math.min(w-overlap,view.x)),
    y:Math.max(overlap-height*view.scale,Math.min(h-overlap,view.y))}
}
