import {FolderOpen,FolderOutput,Images,FolderInput} from '@lucide/vue'
import {features,catalog,type Feature,type Transparent} from '../domain/catalog'
import {mattingSummary} from '../domain/matting'
import {pageIcon} from '../workspace/navigation'
import {items,selected} from '../workspace/materials'
import {usesBatchNames,type Flow,type Kind,type FlowNode} from '../domain/workflow'

export const nodeIcon=(kind:Kind)=>isFeature(kind)?pageIcon(kind):({source:Images,path:FolderOpen,folder:FolderInput,output:FolderOutput})[kind]
export const titles:Record<Kind,string>={source:'当前素材',path:'目录路径',folder:'读取图片目录',output:'输出保存',
 ...Object.fromEntries(features.map(f=>[f,catalog[f].name]))} as Record<Kind,string>
export const kinds:Kind[]=['source','path','folder',...features,'output']
export const nodeDragType='application/x-pixelflow-node'
export const isFeature=(kind:Kind):kind is Feature=>Object.hasOwn(catalog,kind)
export const typeName=(type:string)=>type==='images'?'图片':type==='path'?'路径':type
export const nodeWidth=192
export const nodeHeight=142
export function describe(node:FlowNode,flow:Flow){
 const p=node.params
 switch(node.kind){
  case 'source':return p.selected?'已勾选 · '+selected.value.length+' 张':'全部素材 · '+items.value.length+' 张'
  case 'path':return p.path||'请设置绝对路径'
  case 'folder':return '读取指定目录的图片'
  case 'output':return p.name||'请填写文件名'
  case 'transparent_image':return [p.enable_matting?'抠图 '+mattingSummary(p as Transparent):p.enable_trim?'裁边':'原图',p.enable_layout?p.canvas_w+' × '+p.canvas_h:'原尺寸'].join(' · ')
  case 'basic_process':return [p.enable_format?p.output_format.toUpperCase():'原格式',p.enable_compress?'压缩':'',usesBatchNames(flow,node)?'重命名':'',p.enable_dpi?p.dpi+' DPI':''].filter(Boolean).join(' · ')
  case 'upscale':return p.engine==='imagesr'?'ImageSR · '+p.engines.imagesr.factor+'× · 创意 '+p.engines.imagesr.creativity:
    'DLSS 5 · '+(p.engines.dlss5.use_multi_pass?p.engines.dlss5.target_scale+'×':p.engines.dlss5.scale_mode)
  case 'img2doc':return p.format+' · 每页 '+p.count_per_page+' 张'
  case 'image_overlay':return p.elements.filter((l:{visible:boolean})=>l.visible).length+' 个可见元素'
  case 'metadata_edit':return p.clear_all?'清空元数据':'编辑元数据'
 }
}
