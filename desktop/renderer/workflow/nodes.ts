import {FolderOpen,FolderOutput,Images,FolderInput} from '@lucide/vue'
import {features,catalog,type Feature,type Transparent} from '../domain/catalog'
import {mattingSummary} from '../domain/matting'
import {pageIcon} from '../workspace/navigation'
import {items,selected} from '../workspace/materials'
import {usesBatchNames,type Flow,type Kind,type FlowNode} from '../domain/workflow'
import {t} from '../i18n'

export const nodeIcon=(kind:Kind)=>isFeature(kind)||kind==='rename'?pageIcon(kind):({source:Images,path:FolderOpen,folder:FolderInput,output:FolderOutput})[kind]
export const titles:Record<Kind,string>={rename:'高级批量重命名',source:'当前素材',path:'目录路径',folder:'读取图片目录',output:'输出保存',
 ...Object.fromEntries(features.map(f=>[f,catalog[f].name]))} as Record<Kind,string>
export const kinds:Kind[]=['source','path','folder',...features,'rename','output']
export const nodeDragType='application/x-pixelflow-node'
export const isFeature=(kind:Kind):kind is Feature=>Object.hasOwn(catalog,kind)
export const typeName=(type:string)=>t(type==='images'?'图片':type==='path'?'路径':type)
export const nodeWidth=192
export const nodeHeight=142
export function describe(node:FlowNode,flow:Flow){
 const p=node.params
 switch(node.kind){
  case 'source':return p.selected?t('已勾选 · {0} 张',[selected.value.length]):t('全部素材 · {0} 张',[items.value.length])
  case 'path':return p.path||t('请设置绝对路径')
  case 'rename':return p.template
  case 'folder':return t('读取指定目录的图片')
  case 'output':return p.name||t('请填写文件名')
  case 'transparent_image':return [p.enable_matting?t('抠图 {0}',[mattingSummary(p as Transparent,t)]):t(p.enable_trim?'裁边':'原图'),p.enable_layout?p.canvas_w+' × '+p.canvas_h:t('原尺寸')].join(' · ')
  case 'basic_process':return [p.geometry?.enable_rotate?t('旋转翻转'):'',p.geometry?.enable_crop?t('图片裁剪'):'',
    p.geometry?.enable_resize?t('尺寸调整')+' × '+(p.sizes.length+1):'',
    p.enable_format?p.output_format.toUpperCase():t('原格式'),p.enable_compress?t('压缩'):'',usesBatchNames(flow,node)?t('重命名'):'',p.enable_dpi?p.dpi+' DPI':''].filter(Boolean).join(' · ')
  case 'upscale':return p.engine==='imagesr'?t('ImageSR · {0}× · 创意 {1}',[p.engines.imagesr.factor,p.engines.imagesr.creativity]):
    'DLSS 5 · '+(p.engines.dlss5.use_multi_pass?p.engines.dlss5.target_scale+'×':p.engines.dlss5.scale_mode)
  case 'img2doc':return t('{0} · 每页 {1} 张',[p.format,p.count_per_page])
  case 'image_overlay':return t('{0} 个可见元素',[p.elements.filter((l:{visible:boolean})=>l.visible).length])
  case 'metadata_edit':return t(p.clear_all?'清空元数据':'编辑元数据')
 }
}
