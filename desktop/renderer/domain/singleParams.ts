import {singleDefaults,type Feature,type Drafts} from './catalog.ts'
import {maskDefaults} from './matting.ts'

const base=singleDefaults('')
const differs=<T extends object>(defaults:T,values:T)=>
  (Object.keys(defaults) as (keyof T)[]).some(key=>values[key]!==defaults[key])

// 单图共用批量参数栏。关闭开关时保留输入供下次使用，未启用的值不能触发处理或锁住工具切换。
export function changedSingleParams(f:Feature,params:Drafts):boolean{
  if(f==='basic_process'){
    const p=params.basic_process
    const g=p.geometry
    return p.enable_format||p.enable_compress||p.enable_dpi||!!(g?.enable_crop||g?.enable_resize||
      g?.enable_rotate&&(g.rotate||g.flip_h||g.flip_v))
  }
  if(f==='metadata_edit'){
    const p=params.metadata_edit
    return p.clear_all||p.enable_convert||Object.values(p.fields??{}).some(field=>field?.enabled)
  }
  if(f==='image_overlay'){
    const p=params.image_overlay
    return !!p.elements?.length||p.output_format!==base.image_overlay.output_format
  }
  if(f==='transparent_image'){
    const p=params.transparent_image
    // 未开启抠图时忽略本机模型和候选蒙版。默认 PNG 不使用 JPG 底色。
    if(p.enable_matting||p.output_format!==base.transparent_image.output_format)return true
    return differs(base.transparent_image,{...p,matting_model:'',matting_refine:false,...maskDefaults,jpg_background:''})
  }
  if(f==='upscale'){
    const p=params.upscale
    if(p.engine!==base.upscale.engine||p.output_format!==base.upscale.output_format)return true
    const initial=base.upscale.engines.dlss5
    // 默认单趟放大不读取多趟的目标倍数，也不读取另一引擎的设置。
    return differs(initial,{...p.engines?.dlss5,target_scale:initial.target_scale})
  }
  return false
}
