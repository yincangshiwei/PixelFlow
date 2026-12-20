export const catalog = {
  transparent_image: {name:'透明图处理', resume:true},
  basic_process: {name:'基础处理', resume:true},
  upscale: {name:'高清放大', resume:true},
  img2doc: {name:'排版导出', resume:false},
  image_overlay: {name:'图片叠加', resume:true},
  metadata_edit: {name:'元数据编辑', resume:false}
}
export type Feature = keyof typeof catalog
export const features=Object.keys(catalog) as Feature[]
// 与引擎 single.apply 支持的处理器保持一致。新工具须先具备单图处理能力。
export const singleFeatures:readonly Feature[]=['basic_process','transparent_image','image_overlay','metadata_edit','upscale']
export const positions=['top_left','top_center','top_right','middle_left','center','middle_right','bottom_left','bottom_center','bottom_right']
export const placeNames=['左上','居上','右上','靠左','居中','靠右','左下','居下','右下']

import type {Layer} from './layers.ts'
import {maskDefaults} from './matting.ts'
import {defaultGeometry,type ResizeSpec} from './geometry.ts'
export type {Layer} from './layers.ts'
export const metaNames={title:'标题',description:'描述',author:'作者',copyright:'版权',keywords:'标记'}
export type MetaKey = keyof typeof metaNames
function metaField(data_column:number){
  return {enabled:false,source:'fixed',value:'',excel_file:'',match_column:1,data_column,excel_row_start:2}
}
export const advancedUpscale={
  nr_preset:'Default',local_structure_strength:1,local_tone_strength:1,skin_structure_strength:-1,
  dlss_model_preset:'Default',warmup_frames:0,ai_gpu:'auto'
}
export const imageSrDefaults={factor:'2',creativity:2}
export function defaults(){
  return {
    transparent_image:{
      enable_matting:false, matting_model:'ben3',matting_refine:false,...maskDefaults,
      enable_trim:true,alpha_threshold:0,enable_layout:true,canvas_w:3000,canvas_h:3000,
      canvas_color:'#FFFFFF',subject_position:'center',subject_percent:80,
      reserve_left_percent:0,reserve_right_percent:0,reserve_top_percent:0,reserve_bottom_percent:0,
      detail_restore:'normal',output_format:'png',jpg_background:''
    },
    basic_process:{
      geometry:defaultGeometry(),sizes:[] as ResizeSpec[],
      precision:{min_quality:10,allow_shrink:false,min_width:1,min_height:1,keep_smaller:false},
      enable_format:false,output_format:'png',enable_compress:false,compress_mode:'quality',
      quality:85,target_size_kb:500,enable_dpi:false,dpi:300,enable_rename:false,
      prefix_mode:'custom',prefix:'',start_index:1,digits:3
    },
    upscale:{engine:'dlss5',output_format:'png',quality:95,engines:{dlss5:{
      scale_mode:'performance',use_multi_pass:false,target_scale:4,nr_style:'Default',
      nr_intensity:1,automatic_mask:false,protect_alpha:false,
      ...advancedUpscale
    },imagesr:{...imageSrDefaults}}},
    img2doc:{
      format:'PPTX',width_cm:33,height_cm:19,count_per_page:1,max_cols:4,keep_ratio:true,
      row_align:'left',sort_mode:'default',group_by_folder:false,compress_enabled:false,
      excel_path:'',col_name:'A',col_val:'B',start_row:2,
      compress_target_kb:500,compress_format:'JPEG',uniform_ratio_enabled:false,
      uniform_ratio_mode:'auto',uniform_ratio_w:16,uniform_ratio_h:9,uniform_fill_mode:'auto',
      uniform_fill_color:'#FFFFFF',overlay_layers:[] as Layer[]
    },
    image_overlay:{output_format:'png',elements:[] as Layer[]},
    metadata_edit:{
      clear_all:false,enable_convert:true,target_format:'jpg',
      fields:{title:metaField(2),description:metaField(3),author:metaField(4),copyright:metaField(5),keywords:metaField(6)}
    }
  }
}
export type Drafts=ReturnType<typeof defaults>
export function singleDefaults(model:string){
  const params=defaults()
  params.transparent_image.matting_model=model
  params.metadata_edit.enable_convert=false
  return params
}
export type Transparent=Drafts['transparent_image']
export const clone=<T>(x:T):T=>JSON.parse(JSON.stringify(x))

export type Item={
  outputName?:string,
  id:string, name:string, dir:string, rel:string, w:number, h:number, version?:string, resultSize?:number[], origin?:string,
  url?:string, previewWarning?:string, problem?:string, 
}
export type Status='waiting'|'busy'|'ok'|'error'|'stopped'
export const statusText={waiting:'待处理',busy:'处理中',ok:'成功',error:'失败',stopped:'未完成'}
export const suffix=(item:Item)=>item.name.split('.').at(-1)!.toLowerCase()
export const stem=(item:Item)=>item.name.replace(/\.[^.]+$/,'')
export const join=(dir:string,...names:string[])=>{
  const sep=dir.includes('\\')?'\\':'/'
  return [dir.replace(/[\\/]$/,''),...names.filter(Boolean).map(n=>n.replace(/[\\/]/g,sep))].join(sep)
}
export const full=(it:Item)=>join(it.dir,it.name)
export const dim=(w:number,h:number)=>Math.round(w)+' × '+Math.round(h)
