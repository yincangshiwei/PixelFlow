import type {Component} from 'vue'
import {
  ScanLine,SlidersHorizontal,ScanSearch,LayoutTemplate,Layers,Tags,Workflow,
  FileType,FileDown,Printer,Scissors,Scan,Hash,Crop,Scaling,RotateCw,FileImage,
  Smartphone,Sun,TextCursorInput,CopyCheck,Folders,ClipboardCheck,FileSpreadsheet,
  MapPinOff,GalleryHorizontalEnd,Grid2x2,IdCard,Film,QrCode,Component as Shapes,
  AppWindow,ScanText,ScanFace,Focus,BadgeCheck,FolderSearch,Contact,FileStack,FileSearch,
  ScanBarcode,ScanQrCode,Split,Filter,Group,FolderTree,FolderSync,ChartColumn,Zap,Files,Bot,ScrollText,Cpu
} from '@lucide/vue'
import {catalog,singleFeatures,type Feature} from '../domain/catalog.ts'

export const groups=['基础处理','文件管理','图片制作','智能工具','文档工具','工作流'] as const
type Category=typeof groups[number]
export type Tool={
  id:string, name:string, description:string, group:Category|'顶栏'|'状态栏', icon:Component, keywords?:string,
  task?:string, fileTool?:boolean, feature?:Feature, target?:string, layout?:'files'|'inspect'|'compose'|'image'|'flow', examples?:string[]
}

// 搜索直接打开工作区入口，不新增工具、固定项或工作流节点。
// Names/descriptions remain stable source keys; renderers and search resolve them through JSON language packs.
export const batchSettings:Tool={
  id:'batchAcceleration',name:'批量加速',group:'顶栏',icon:Zap,
  description:'打开顶栏闪电菜单，选择加速档位',keywords:'自动批量加速 标准加速 高级加速 批次 并行 并发 batch CPU 内存 显存'
}
export const workspaceLinks:Tool[]=[
  {id:'deviceInfo',name:'设备信息',group:'状态栏',icon:Cpu,
    description:'查看并复制本机硬件和抠图推理设备',keywords:'处理器 核心 线程 显卡驱动 内存 显存 CPU GPU 硬件配置 hardware'},
  batchSettings,
  {id:'agentSettings',name:'AI Agent',group:'顶栏',icon:Bot,
    description:'打开 AI Agent 设置，复制工作流接入与更新指令',keywords:'D06 MCP CLI HTTP API Skill 自动化 安装 配置 更新 固定入口 版本检查'},
  {id:'diagnosticSettings',name:'诊断与日志',group:'顶栏',icon:ScrollText,
    description:'打开日志目录，切换详细调试或导出诊断包',keywords:'崩溃 错误堆栈 后台日志 调试日志 排查 清理历史备份 debug exception stack trace crash logs ZIP verbose'},
  {id:'singleMode',name:'单图模式',group:'顶栏',icon:FileImage,
    description:'单击看图，双击编辑',keywords:'钉住 置顶 另存为 原名另存 撤销 切换工具 临时预览 预览默认效果 取消调整 放弃调整 应用并切换 single pin viewer save as preview'},
  {id:'batchMode',name:'批量模式',group:'顶栏',icon:Files,
    description:'勾选素材，统一处理',keywords:'原始素材 单张试调 效果预览 刷新预览 移除所选预览 清空预览 恢复全部预览 处理结果 批次 批量操作 清空工作区 处理日志 完成提醒 batch mode try preview results actions clear workspace refresh remove restore previews processing log completion notification'},
  {id:'folderView',name:'按文件夹浏览',group:'文件管理',icon:FolderTree,
    description:'按目录查看素材，右键管理原文件',keywords:'打开目录 选择文件夹 拖入文件夹 文件夹快捷方式 图片快捷方式 .lnk 子目录 素材路径 树 重命名 移动 复制 回收站 folder shortcut rename move trash'}
]
function page(id:Feature,group:Category,icon:Component,description:string,keywords:string):Tool{
  return {id,name:catalog[id].name,feature:id,group,icon,description,keywords}
}
function shortcut(id:string,name:string,icon:Component,description:string,keywords:string,feature:Feature='basic_process'):Tool{
  return {id,name,icon,description,keywords,feature,target:name,group:feature==='basic_process'?'基础处理':'图片制作'}
}
const available:Tool[]=[
  page('basic_process','基础处理',SlidersHorizontal,'旋转、裁剪、尺寸、格式、压缩、DPI 和编号','方向 转换 大小 改名'),
  shortcut('rotate','旋转翻转',RotateCw,'纠正方向、旋转与镜像','A05 拍摄方向 水平 垂直 EXIF'),
  shortcut('crop','图片裁剪',Crop,'固定尺寸、按比例或去黑白边','A03 剪裁 截取 九宫格定位 自动去边'),
  shortcut('resize','尺寸调整',Scaling,'等比缩放并输出多套规格','A03 长短边 分辨率 改大小 像素'),
  shortcut('format','格式转换',FileType,'转为 JPG、PNG、WebP 或 BMP','转格式 JPEG'),
  shortcut('compress','图片压缩',FileDown,'按质量或目标大小压缩','KB MB 体积 压缩率'),
  shortcut('compressPlus','精准压缩',FileImage,'同时检查尺寸和文件大小','A06 KB 报名照 达标 质量下限 超限检查'),
  shortcut('dpi','修改 DPI',Printer,'设置打印分辨率','打印 像素密度'),
  {...shortcut('sequence','批量重命名',Hash,'基础处理中的前缀与编号','序号 补零 改名'),name:'批量编号'},
  page('metadata_edit','文件管理',Tags,'读取、填写或清空图片信息','EXIF 作者 版权 标题'),
  {id:'check',fileTool:true,name:'图片质检',group:'文件管理',icon:ClipboardCheck,description:'按尺寸、比例、格式、体积、透明度及可读性检查',keywords:'B04 检查 异常 坏图 规格'},
  {id:'info',fileTool:true,name:'图片信息导出',group:'文件管理',icon:FileSpreadsheet,description:'整理文件属性并导出 Excel',keywords:'B07 表格 xlsx'},
  {id:'archive',fileTool:true,name:'分类归档',group:'文件管理',icon:Folders,description:'按日期、大小或格式整理图片',keywords:'A07 自动分类 文件夹 整理 尺寸 横竖方向 文件名'},
  {id:'rename',fileTool:true,name:'高级批量重命名',group:'文件管理',icon:TextCursorInput,description:'按规则或 Excel 生成新文件名',keywords:'A01 改名 文件名 正则 撤销 文件名前缀 按前缀分组编号 分隔符 提取位置 重命名'},
  {id:'dedupe',fileTool:true,name:'图片查重',group:'文件管理',icon:CopyCheck,description:'查找重复图片和相似照片',keywords:'A02 去重 重图 连拍 相似图筛选'},
  page('transparent_image','图片制作',ScanLine,'AI 抠图、裁剪透明边缘与画布布局','去背景 裁边 透明 PNG 主体 九宫格 方向键'),
  page('image_overlay','图片制作',Layers,'叠加文字、图片和表格内容','水印 徽标 logo Excel 图层 拖动 方向键 微调'),
  shortcut('matting','AI 抠图',Scissors,'定位主体，分离背景','去背 去背景 BEN3 BEN2 RMBG 智能抠图增强 智能增强 默认开启 主体定位 漏抠 相框 内芯 保留主体内部区域 候选蒙版 遮罩 填孔 加载模型 释放模型 CUDA CPU 抠图超时 本地模型 蒙版保护 连续推理','transparent_image'),
  shortcut('trim','裁剪透明边缘',Scan,'去掉透明素材周围的留白','透明裁边 Alpha 弱边框 贴边发丝','transparent_image'),
  page('upscale','智能工具',ScanSearch,'放大图片并保留透明区域','DLSS ImageSR 超分辨率 大图放大 内存估算 显存估算 本地模型 W4A8 透明通道 透明保护 连续推理'),
  page('img2doc','文档工具',LayoutTemplate,'制作 PDF、PPTX 或 DOCX','图片转PDF 文档 Word PPT 页面元素 方向键 微调'),
  {id:'extract',name:'文档抽图',group:'文档工具',icon:FileSearch,description:'导入 PDF、DOCX 或 HTML 内嵌图',keywords:'提取图片'},
  {id:'workflow',name:'工作流',group:'工作流',icon:Workflow,description:'串联处理步骤与并行输出',keywords:'节点 自动化'}
]

// Planned entries deliberately have no Feature or graph kind. A preview can never become a runnable job.
type Entry=[task:string,id:string,name:string,icon:Component,layout:NonNullable<Tool['layout']>,description:string,examples:string[],keywords?:string]
function planned(group:Category,rows:Entry[]):Tool[]{
  return rows.map(([task,id,name,icon,layout,description,examples,keywords])=>({group,task,id,name,icon,layout,description,examples,keywords}))
}
export const plannedTools:Tool[]=[
  ...planned('基础处理',[
    ['A08','phone','手机照片转换',Smartphone,'image','扩展 HEIC、HEIF 等格式支持',['检查真实格式','校正拍摄方向','转换为常用格式'],'iPhone AVIF 兼容性'],
    ['E02','enhance','图片调色',Sun,'image','调整明暗、色彩与锐度',['亮度与对比度','饱和度与灰度','锐化与反色'],'滤镜 黑白']
  ]),
  ...planned('文件管理',[
    ['E01','privacy','隐私清理',MapPinOff,'files','选择性移除拍摄信息',['GPS 位置','拍摄时间','设备型号'],'元数据 EXIF 定位']
  ]),
  ...planned('图片制作',[
    ['A04','stitch','图片拼接',GalleryHorizontalEnd,'compose','拼长图、宫格或重叠截图',['横竖拼接','宫格布局','识别截图重叠'],'拼图 合并 聊天记录'],
    ['A04','split','图片切割',Grid2x2,'compose','等分、九宫格或长图分页',['按行列等分','固定尺寸切图','按空白分页'],'分割 切片'],
    ['B02','idphoto','证件照制作',IdCard,'compose','按报名或打印规格排版',['证件规格','纯色画布','冲印排版'],'一寸 二寸 报名照'],
    ['B05','gif','GIF 动图',Film,'compose','拆分帧、合成与调整速度',['拆帧与合成','播放速度','压缩与倒放'],'动图处理'],
    ['B06','qr','二维码工具',QrCode,'compose','从表格生成或识别二维码',['批量生成','批量识别','表格导出'],'QR Excel 扫码'],
    ['B08','sprites','透明素材拆分',Shapes,'compose','分离同一张图中的多个元素',['识别独立区域','合并相邻元素','过滤杂点'],'PNG 自动拆图'],
    ['E06','icon','图标制作',AppWindow,'compose','将图片导出为多尺寸图标',['图标尺寸','透明留白','ICO 输出'],'favicon 网站图标']
  ]),
  ...planned('智能工具',[
    ['C01','ocr','OCR 文字识别',ScanText,'inspect','从图片提取文字和表格',['本地文字识别','逐图校对','导出文本或表格'],'截图 TXT Excel 提取文字'],
    ['C02','redact','隐私打码',ScanFace,'inspect','标记人脸、车牌和敏感文字',['选择识别类型','人工复核','遮挡方式'],'马赛克 手机号 脱敏'],
    ['C03','smartcrop','智能裁剪',Focus,'image','围绕人脸或主体自动取景',['人脸定位','主体定位','安全留白'],'居中'],
    ['C04','culling','照片质量筛选',BadgeCheck,'inspect','筛查失焦、闭眼和曝光异常',['清晰度','闭眼与曝光','连拍择优'],'选片 模糊'],
    ['E04','classify','智能分类',FolderSearch,'files','按图片内容建议分类',['内容识别','分类复核','按类别归档'],'风景 人物 动物 截图'],
    ['E05','faces','人脸相册',Contact,'files','按相同人物整理照片',['人脸分组','人工合并','分组归档'],'人物 整理']
  ]),
  ...planned('文档工具',[
    ['B01','pdf','PDF 转图片',FileStack,'compose','将完整页面渲染为图片',['指定页码','输出分辨率','逐页编号'],'整页导出 PDF转图片'],
    ['B03','scan','扫描件处理',ScanBarcode,'image','自动纠偏、去灰底与增强文字',['校正倾斜','净化背景','黑白增强'],'文档 透视'],
    ['E03','edges','文档边缘识别',ScanQrCode,'image','定位纸张边缘并校正透视',['定位四角','手动校准','透视校正'],'扫描']
  ]),
  ...planned('工作流',[
    ['D01','condition','条件判断',Split,'flow','根据图片属性选择处理分支',['判断条件','符合时','不符合时'],'分流'],
    ['D02','filter','图片筛选',Filter,'flow','只传递符合条件的素材',['筛选属性','匹配规则','保留或排除']],
    ['D02','group','图片分组',Group,'flow','按目录、名称或日期分组',['分组依据','组内排序','缺失值处理']],
    ['D03','autoArchive','自动分类归档',FolderTree,'flow','将不同分组保存到对应目录',['分组字段','目录模板','冲突策略']],
    ['D04','watch','文件夹监控',FolderSync,'flow','新图片到达后触发工作流',['监控目录','稳定写入检测','排除输出目录'],'监听 自动执行'],
    ['D05','report','批量处理报告',ChartColumn,'flow','汇总成功、失败与异常项',['批次统计','异常明细','报告导出'],'日志 报表']
  ])
]
export const tools=[...available,...plannedTools]
function directory(entries:Tool[],links:Tool[]){
  // 同页操作保留稳定 ID，供搜索、已固定的快捷项和工作流定位使用。工具箱只列主工具。
  const items=entries.filter(t=>!t.target)
  const pages:Record<string,Tool>=Object.fromEntries(entries.map(t=>[t.id,t]))
  return {items,pages,links,searchable:[...entries,...links]}
}
const batch=directory(tools,workspaceLinks)
// 单图只收录能直接作用于当前图的工具。文档抽图是素材导入操作，只放在总览。
const singleItems=available.filter(t=>t.feature&&singleFeatures.includes(t.feature)&&t.id!=='sequence')
  .map(t=>t.id==='basic_process'?{...t,description:'方向、裁剪、尺寸、格式、压缩和 DPI',keywords:'格式 大小'}:t)
const singleLinks=workspaceLinks.filter(t=>t.id==='folderView'||t.id==='diagnosticSettings'||t.id==='deviceInfo')
const browse=directory([...singleItems,batch.pages.extract],singleLinks)
const edit=directory(singleItems,singleLinks)
export const pages=batch.pages
export function toolDirectory(single:boolean,editing:boolean){
  return !single?batch:editing?edit:browse
}

export const defaultFeature:Feature='basic_process'
// 顺序由当前顶栏提供。跳过文档抽图等一次性命令，启动不弹文件选择框。
export function firstPage(order:readonly string[],scope=batch){
  for(const id of order){
    if(!Object.hasOwn(scope.pages,id))continue
    const tool=scope.pages[id]
    if(tool.feature)return {feature:tool.feature,shortcut:tool.target?id:'',preview:''}
    if(tool.layout||tool.fileTool)return {feature:defaultFeature,shortcut:'',preview:id}
  }
  return {feature:defaultFeature,shortcut:'',preview:''}
}

// 先按当前模式过滤，再将旧记录中的快捷项归到所属页面，保留最近一次的顺序。
export function recentTools(visits:readonly string[],scope=batch){
  const ids=new Set<string>()
  for(const id of visits){
    if(!Object.hasOwn(scope.pages,id))continue
    const tool=scope.pages[id]
    ids.add(tool.feature??id)
  }
  return [...ids]
}

export function searchTools(query:string,translate:(source:string)=>string,scope=batch){
  const text=query.trim().toLowerCase().replace(/\s+/g,' ')
  if(!text)return []
  const terms=text.split(' ')
  const variants=(label:string)=>[label.toLowerCase(),translate(label).toLowerCase()]
  return scope.searchable.flatMap(tool=>{
    // A shortcut can have a different name on the parameter panel (e.g. 批量编号).
    const names=variants(tool.name)
    if(tool.target&&tool.target!==tool.name)names.push(...variants(tool.target))
    const labels=[tool.task,tool.group,tool.description,tool.keywords,...(tool.examples??[]),tool.layout?'待开发':'']
    const words=[tool.id.toLowerCase(),...names,...labels.flatMap(label=>label?variants(label):[])].join(' ')
    const compact=words.replace(/\s/g,'')
    if(!terms.every(word=>words.includes(word)||compact.includes(word)))return []
    const rank=names.includes(text)?2:names.some(name=>name.includes(text))?1:0
    return [{tool,rank}]
  }).sort((a,b)=>b.rank-a.rank).map(match=>match.tool)
}
