import {positions,type Layer,type Transparent,type Drafts} from './catalog.ts'
import {documentFormats,imageFormats} from './formats.ts'
import {newLayer} from './layers.ts'
import {imageSrFactors,marginError,scales} from './layout.ts'
import {ben3Candidates} from './matting.ts'
import type {Kind,FlowNode} from './workflow.ts'
import {translate} from '../../locale.mts'
import {separatorError} from '../fileTools/organize.ts'

export type Text=(source:string,params?:unknown[])=>string
export const original:Text=(source,params)=>translate(undefined,source,params)
export type FlowMessage={message:string,port?:string,params?:(string|number|{label:string})[]}
export function formatMessage({message,port,params}:FlowMessage,text:Text=original){
  return text(message,port?[text(port)]:params?.map(p=>typeof p==='object'?text(p.label):p))
}
// Keep Error.message compatible with existing callers while retaining the untranslated fields.
export class FlowReadError extends Error{
  readonly issue:FlowMessage
  constructor(issue:FlowMessage){
    super(formatMessage(issue))
    this.issue=issue
  }
}
export function requireRecord(raw:unknown,keys:string[],label:string|FlowMessage):asserts raw is Record<string,any>{
  if(!raw||typeof raw!=='object'||Array.isArray(raw)||
    ![Object.prototype,null].includes(Object.getPrototypeOf(raw))||
    Object.keys(raw).length!==keys.length||keys.some(k=>!Object.hasOwn(raw,k))){
    throw new FlowReadError(typeof label==='string'?
      {message:'{0}结构无效，请检查字段是否完整且受支持',params:[{label}]}:label)
  }
}

export const choices:Record<string,string[]>={
  group:['all','folder','prefix'],
  crop_mode:['ratio','fixed','auto','manual'],crop_anchor:positions,
  edge_color:['auto','black','white'],resize_mode:['long','short','fit','width','height'],
  format:documentFormats,target_format:[...imageFormats,'bmp','tiff'],
  matting_model:['ben3','ben2','rmbg2'],ben3_hypothesis:['auto',...ben3Candidates],
  subject_position:positions,detail_restore:['normal','subtle','off'],
  prefix_mode:['custom','keep'],compress_mode:['quality','size'],compress_format:['JPEG','WEBP'],
  nr_preset:['Default','Preset #1','Preset #2','Preset #3'],dlss_model_preset:['Default','J','K','L','M'],ai_gpu:['auto'],
  engine:['dlss5','imagesr'],factor:imageSrFactors,scale_mode:Object.keys(scales),nr_style:['Default','Natural','Cinematic'],
  row_align:['left','center','right'],sort_mode:['default','folder_filename','excel_sort'],
  uniform_ratio_mode:['auto','custom','1:1','4:3','3:4','16:9','9:16'],
  uniform_fill_mode:['auto','solid','blur','transparent'],
  type:['text','image'],source:['fixed','filename','excel'],align:['left','center','right'],
  vertical:['flex-start','center','flex-end'],layoutMode:['anchor','free','percent'],
  boxUnit:['px','cm','percent'],anchor:positions,placement:['overlay','reserved']
}
export const ranges:Record<string,[number,number]>={
  start:[0,99999],position:[0,255],delete:[0,255],
  min_quality:[1,95],min_width:[1,99999],min_height:[1,99999],rotate:[0,270],
  crop_x:[0,99999],crop_y:[0,99999],crop_w:[1,99999],crop_h:[1,99999],
  resize_w:[1,99999],resize_h:[1,99999],edge_tolerance:[0,64],
  canvas_w:[1,99999],canvas_h:[1,99999],subject_percent:[1,100],alpha_threshold:[0,254],
  reserve_left_percent:[0,99],reserve_right_percent:[0,99],reserve_top_percent:[0,99],reserve_bottom_percent:[0,99],
  quality:[1,100],target_size_kb:[1,100000],dpi:[1,2400],digits:[1,8],start_index:[0,99999],
  local_structure_strength:[0,2],local_tone_strength:[0,2],skin_structure_strength:[-1,2],warmup_frames:[0,8],
  target_scale:[1,8],nr_intensity:[0,2],creativity:[0,8],count_per_page:[1,100],max_cols:[1,20],
  width_cm:[5,200],height_cm:[5,200],compress_target_kb:[10,102400],
  uniform_ratio_w:[1,10000],uniform_ratio_h:[1,10000],start_row:[1,99999],
  prefix_part:[1,255],match_column:[1,100],data_column:[1,100],excel_row_start:[1,99999],
  matchColumn:[1,100],dataColumn:[1,100],startRow:[1,10000],opacity:[0,100],size:[8,200],minSize:[8,200],
  width:[.01,99999],height:[.01,99999],boxWidth:[.01,99999],boxHeight:[0,99999],margin:[0,99999],
  offsetX:[-99999,99999],offsetY:[-99999,99999],x:[0,99999],y:[0,99999]
}
const decimals=new Set(['local_structure_strength','local_tone_strength','skin_structure_strength','target_scale','nr_intensity','width_cm','height_cm','width','height','boxWidth','boxHeight','margin','offsetX','offsetY','x','y'])

// The defaults define the complete parameter shape, including nested engines, metadata and layers.
// Recursion follows this trusted shape only. Imported values cannot add keys or depth.
export function checkParameters(raw:unknown,shape:object,kind:Kind):number{
  let cost=0
  function visit(value:unknown,expected:unknown,key:string){
    cost+=key.length+8
    // The schema keys are identifiers. Only these two synthetic labels are UI text.
    const params=[key==='节点设置'||key==='叠加元素'?{label:key}:key]
    if(Array.isArray(expected)){
      if(!Array.isArray(value)||value.length>100)throw new FlowReadError({message:'参数「{0}」应为数组，最多支持 100 个元素',params})
      if(key==='sizes'){
        if(value.length>7)throw Error('最多可添加 7 个附加规格')
        for(const item of value)visit(item,{resize_mode:'long',resize_w:1,resize_h:1},key)
        return
      }
      const layer=newLayer('text',kind==='img2doc')
      for(const entry of value)visit(entry,layer,'叠加元素')
      return
    }
    if(expected&&typeof expected==='object'){
      requireRecord(value,Object.keys(expected),{message:'参数「{0}」结构无效，请检查字段是否完整且受支持',params})
      for(const [field,sample] of Object.entries(expected))visit(value[field],sample,field)
      return
    }
    if(typeof value!==typeof expected)throw new FlowReadError({message:'参数「{0}」类型不正确',params})
    if(typeof value==='number'){
      const [min,max]=ranges[key]??[-1e6,1e6]
      if(!Number.isFinite(value)||value<min||value>max||(!decimals.has(key)&&!Number.isInteger(value))||key==='rotate'&&value%90!==0){
        throw new FlowReadError({message:'参数「{0}」超出有效范围或精度不正确',params})
      }
    }
    if(typeof value==='string'){
      if(kind==='rename'&&key==='prefix_separator'){
        const error=separatorError(value)
        if(error)throw Error(error)
      }
      // 旧模板每个前缀字段占五个字符，升级占位符不应挤占原有长度配额。
      const measured=kind==='rename'&&key==='template'?value.replaceAll('{prefix}','{sku}'):value
      const tooLong=kind==='rename'&&key!=='excel_file'?[...measured].length>512:value.length>16384
      if(tooLong||value.includes('\0'))throw new FlowReadError({message:'参数「{0}」过长或含有非法字符',params})
      cost+=value.length
      const choicesForKey=key==='output_format'?
        (kind==='basic_process'?[...imageFormats,'bmp']:imageFormats):choices[key]
      if(choicesForKey&&!choicesForKey.includes(value))throw new FlowReadError({message:'参数「{0}」选项不受支持',params})
      if(['color','canvas_color','uniform_fill_color'].includes(key)&&!/^#[a-f\d]{6}([a-f\d]{2})?$/i.test(value)){
        throw new FlowReadError({message:'参数「{0}」颜色格式不正确',params})
      }
    }
  }
  visit(raw,shape,'节点设置')
  return cost
}

export function validPath(input:string){
  const path=input.trim()
  if(path.split(/[\\/]/).includes('..'))return false
  if(!path||/[\x00-\x1f]/.test(path))return false
  if(path.startsWith('/'))return true
  if(/^[a-z]:[\\/]/i.test(path))return !/[<>:"|?*]/.test(path.slice(2))
  return /^\\\\[^\\/]+[\\/][^\\/]+/.test(path)&&!/[<>:"|?*]/.test(path)
}
const invalidName=/[\\/:*?"<>|\x00-\x1f]/
export function outputNameError(input:string){
  const name=input.trim()
  if(!name||name.length>240||invalidName.test(name)||name.endsWith('.')||
      /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)/i.test(name))return '请填写有效的输出名称'
  if(/\.(png|jpe?g|webp|tiff?|bmp|gif|pdf|pptx?|docx?)$/i.test(name))return '的输出名称请勿包含扩展名'
  return ''
}
function layerError(layers:Layer[]){
  for(const layer of layers){
    if(!layer.visible)continue
    if(layer.type==='image'&&!layer.asset.trim())return '的图片元素缺少来源'
    if(layer.type==='text'&&layer.source==='excel'&&!layer.excelFile.trim())return '的文字元素缺少 Excel 文件'
  }
  return ''
}
// These constraints affect execution only. Incomplete nodes can still be saved as a draft.
export function parameterError({kind,params:p}:FlowNode):string{
  switch(kind){
    case 'rename':
      if(!p.template.trim()||/[{}]/.test(p.template.replace(/\{(name|original|folder|prefix|sku|n|excel)\}/g,'')))return '命名模板为空或包含未知字段'
      if(p.template.includes('{excel}')&&(!validPath(p.excel_file)||!/[.]xls[xm]$/i.test(p.excel_file)))return '请选择本机 .xlsx 或 .xlsm 表格'
      break
    case 'path':
      if(!validPath(p.path))return '需要填写绝对目录路径'
      break
    case 'transparent_image':return marginError(p as Transparent)
    case 'basic_process':
      if(p.enable_compress&&(!p.enable_format||!['jpg','webp'].includes(p.output_format)))return '压缩需要启用 JPG 或 WebP 格式转换'
      if(p.enable_rename&&p.prefix_mode==='custom'&&invalidName.test(p.prefix))return '的文件名前缀包含非法字符'
      break
    case 'img2doc':
      if(p.sort_mode==='excel_sort'&&(!p.excel_path.trim()||!p.col_name.trim()||!p.col_val.trim()))return '请补全 Excel 排序设置'
      return layerError(p.overlay_layers)
    case 'image_overlay':return layerError(p.elements)
    case 'metadata_edit':
      if(!p.clear_all&&Object.values((p as Drafts['metadata_edit']).fields).some(f=>f.enabled&&f.source==='excel'&&!f.excel_file.trim()))return '请为启用的字段指定 Excel 文件'
      break
  }
  return ''
}
