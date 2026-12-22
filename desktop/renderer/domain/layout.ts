import {positions, type Transparent, type Item,type Drafts} from './catalog.ts'
import {imageSrPlan} from './imageSr.ts'
export const needBackground=(t:Transparent)=>t.output_format==='jpg'&&(!t.enable_layout||
  (t.canvas_color.length===9&&!/ff$/i.test(t.canvas_color)))
export function marginError(t:Transparent){
  if(needBackground(t)&&!/^#[a-f\d]{6}$/i.test(t.jpg_background||''))return '请选择不透明的 JPG 底色，或切换为 PNG'
  if(t.enable_layout&&(t.reserve_left_percent+t.reserve_right_percent>=100||t.reserve_top_percent+t.reserve_bottom_percent>=100))
    return '左右或上下预留之和须小于 100%'
  return ''
}
export function geometry(t:Transparent,w:number,h:number){
  if(!t.enable_layout)return {w,h,x:0,y:0,px:100,py:100}
  const cw=t.canvas_w,ch=t.canvas_h
  const roomW=Math.max(1,100-t.reserve_left_percent-t.reserve_right_percent)
  const roomH=Math.max(1,100-t.reserve_top_percent-t.reserve_bottom_percent)
  const k=Math.min(cw*roomW/w,ch*roomH/h)*t.subject_percent/100
  const px=w*k/cw,py=h*k/ch
  const i=Math.max(0,positions.indexOf(t.subject_position))
  return {w:cw,h:ch,px,py,x:t.reserve_left_percent+(roomW-px)*(i%3)/2,
    y:t.reserve_top_percent+(roomH-py)*Math.floor(i/3)/2}
}
export const scales={dlaa:1,quality:1.5,balanced:1.724,performance:2,ultra_performance:3}
export const imageSrFactors=['1','2','4']
export function upscale(it:Item,options:Drafts['upscale']){
  if(options.engine==='imagesr'){
    const requested=Number(options.engines.imagesr.factor)
    const w=it.w*requested,h=it.h*requested
    const sr=imageSrPlan(it,w,h,options.output_format)
    return {requested,achieved:requested,w,h,overLimit:sr.pixelLimit||!!sr.sideLimit,sr}
  }
  const d=options.engines.dlss5
  const requested=d.use_multi_pass?d.target_scale:scales[d.scale_mode as keyof typeof scales]||2
  const achieved=Math.min(requested,7680/it.w,4320/it.h)
  return {requested,achieved,w:Math.floor(it.w*achieved),h:Math.floor(it.h*achieved)}
}
