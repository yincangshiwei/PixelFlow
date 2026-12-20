import {collectFlowErrors,createNode,formatFlowError,inputs,outputType,parseFlow,ports} from '../domain/workflow'
import {newLayer} from '../domain/layers'
import {imageFormats} from '../domain/formats'
import {choices,ranges,validPath} from '../domain/workflowParams'
import {packTemplate,templateDescription,ungrouped,unpackTemplate,type UserTemplate} from '../domain/workflowTemplate'
import {runtime} from '../workspace/runtimeSettings'
import {kinds,titles} from './nodes'
import {officialTemplates} from './official'
import {useLibrary} from './templateLibrary'
import {t} from '../i18n'

function capabilities(){
 const nodes=kinds.map(kind=>{
  const node=createNode(kind,0,0)
  node.id=kind
  if(kind==='transparent_image')node.params.matting_model=runtime.model
  return node
 })
 // 节点样例可直接放入 flow.nodes。说明和接口信息分开，避免混入工作流字段。
 return {
  example:parseFlow(officialTemplates[0].create(runtime.model)),nodes,
  ports:Object.fromEntries(nodes.map(node=>[node.kind,{
   name:titles[node.kind],inputs:inputs(node),
   outputs:Object.fromEntries(ports(node).map(port=>[port,outputType(node,port)]))
  }])),
  layer:newLayer('text'),choices,ranges,
  rename:{template_fields:['{name}','{original}','{folder}','{prefix}','{n}','{excel}'],
    prefix_separator:{max_length:32,literal:true,empty_splits_on:['whitespace','-','_']},
    prefix_part_base:1,copy_only:true,overwrite:false,excel_file_required_for:'{excel}'},
  basic_process:{rotate_degrees:[0,90,180,270],max_extra_sizes:7,
    extra_size:{resize_mode:'long',resize_w:640,resize_h:640},
    size_units:'px',size_limit_units:'KiB',multi_size_overwrite_original:false},
  output_formats:{basic_process:[...imageFormats,'bmp'],other_images:imageFormats}
 }
}
function summary(entry:UserTemplate){
 return {name:entry.flow.name,group:entry.group,description:entry.description,folders:[...entry.folders],official:false}
}
function mappings(value:unknown=[],hints:string[]){
 if(!Array.isArray(value)||value.length!==hints.length||value.some(path=>typeof path!=='string'||!validPath(path)))
  throw Error(t('请在 folders 中按顺序提供 {0} 个本机绝对目录。',[hints.length])+hints.join('\n'))
 return value as string[]
}
function prepareFlow(raw:unknown,name?:string){
 const flow=parseFlow(raw,t)
 if(name!==undefined)flow.name=name
 const issues=collectFlowErrors(flow)
 if(issues.length)throw Error(issues.map(issue=>formatFlowError(issue,t)).join('\n'))
 return flow
}

// 模板操作仅限工作台内的数据。目录映射不授予读写权限，运行仍由宿主单独预检。
export function handleAgentTemplate(action:string,args:Record<string,unknown>,desktop:string):unknown{
 if(action==='capabilities')return capabilities()
 if(action==='prepare_workflow')return {flow:prepareFlow(args.flow)}
 const {data,upsert}=useLibrary(desktop)
 if(action==='list_templates'){
  const official=officialTemplates.map(({name,group,description})=>({name,group,description,official:true,folders:[]}))
  return {groups:[...new Set([...data.value.groups,...official.map(item=>item.group)])],
   templates:[...data.value.entries.map(summary),...official]}
 }
 if(action!=='get_template'&&action!=='save_template')throw Error(t('不支持的模板操作。'))
 if(typeof args.name!=='string'||!args.name.trim()||args.name.length>240||/[\x00-\x1f]/.test(args.name))
  throw Error(t('请填写有效的模板名称，最多 240 个字符。'))
 const name=args.name.trim()
 const existing=data.value.entries.find(item=>item.flow.name===name)
 if(action==='get_template'){
  if(args.official!==undefined&&typeof args.official!=='boolean')throw Error(t('official 必须为布尔值。'))
  if(args.official!==true&&existing){
   const folders=mappings(args.folders,existing.folders)
   return {...summary(existing),flow:unpackTemplate(existing,desktop,folders)}
  }
  const official=officialTemplates.find(item=>item.name===name)
  if(args.official===false||!official)throw Error(t('未找到模板「{0}」。',[name]))
  mappings(args.folders,[])
  return {name,group:official.group,description:official.description,official:true,folders:[],
   flow:parseFlow(official.create(runtime.model),t)}
 }
 if(args.overwrite!==undefined&&typeof args.overwrite!=='boolean')throw Error(t('overwrite 必须为布尔值。'))
 if(existing&&!args.overwrite)throw Error(t('模板「{0}」已存在，请更名或确认覆盖。',[name]))
 const group=args.group===undefined?existing?.group??ungrouped:args.group
 if(typeof group!=='string'||group.length>60||/[\x00-\x1f]/.test(group))
  throw Error(t('请填写有效的模板分组，最多 60 个字符。'))
 const description=templateDescription(args.description===undefined?existing?.description:args.description)
 const flow=prepareFlow(args.flow,name)
 const entry=packTemplate(flow,group.trim()||ungrouped,desktop,description)
 if(!upsert(entry,name))throw Error(t('模板保存失败，请检查本地存储。'))
 return {...summary(entry),overwritten:!!existing}
}
