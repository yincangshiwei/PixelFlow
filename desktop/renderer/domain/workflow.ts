import {defaults as fileDefaults,upgradeRename} from '../fileTools/organize.ts'
import {advancedUpscale,catalog,clone,defaults,features,imageSrDefaults,type Feature} from './catalog.ts'
import {setOutputFormat} from './formats.ts'
import {modes,policyDefaults,type Policy} from './plan.ts'
import {orderedIds} from './scheduler.ts'
import {checkParameters,parameterError,requireRecord,outputNameError,validPath,
  FlowReadError,formatMessage,original,type FlowMessage,type Text} from './workflowParams.ts'
import {layerCompatibility} from './layers.ts'
import {legacyMaskDefaults} from './matting.ts'
import {inputs,portError,portIssue} from './workflowPorts.ts'
export {inputs,ports,outputType,type InputPort} from './workflowPorts.ts'

export type Kind=Feature|'rename'|'source'|'folder'|'path'|'output'
export type OutputOptions=Pick<Policy,'mode'|'sub'|'keep'|'replace'|'matting'>&{routing?:'auto'|'local'|'replace'}
export type NodeOutput={enabled:boolean,path:string,name:string,options?:OutputOptions}
export type FlowNode={id:string,kind:Kind,x:number,y:number,params:Record<string,any>,preset:string,output:NodeOutput}
export type Port='result'|'saved'
export type Edge={from:string,port:Port,to:string,input:string}
export type Flow={version:2,name:string,nodes:FlowNode[],edges:Edge[]}

const extraNames={rename:'高级批量重命名',source:'当前素材',folder:'读取图片目录',path:'目录路径',output:'输出保存'}
const kinds=new Set<string>([...features,...Object.keys(extraNames)])
const nodeLimit=128
function title(kind:Kind){
  return Object.hasOwn(extraNames,kind)?extraNames[kind as keyof typeof extraNames]:catalog[kind as Feature].name
}
export function nodeLabel(flow:Flow,node:FlowNode,text=(source:string)=>source){
  return '#'+(flow.nodes.findIndex(n=>n.id===node.id)+1)+' '+text(title(node.kind))
}
// Earlier flows without options used a flat, custom destination. Preserve their
// targets (including v1 output nodes) until the user changes the path scheme.
export function outputOptions(output:NodeOutput):OutputOptions{
  return output.options??{mode:'custom',sub:false,keep:false,replace:false,matting:false}
}
export function keepsInputName(flow:Flow,node:FlowNode){
  const {mode,routing}=outputOptions(node.output)
  return (routing==='replace'||mode==='overwrite')&&!flow.edges.some(e=>e.to===node.id&&e.input==='path')
}
export function renameLock(flow:Flow,node:FlowNode){
  if(!node.output.enabled)return '仅传递时不生成文件'
  if(keepsInputName(flow,node))return '覆盖时沿用输入文件名'
  return ''
}
export function usesBatchNames(flow:Flow,node:FlowNode){
  return node.kind==='rename'||node.kind==='basic_process'&&!!node.params.enable_rename&&!renameLock(flow,node)
}
export function nodeParameterError(flow:Flow,node:FlowNode){
  if(node.kind==='rename'&&renameOverwrite(outputOptions(node.output)))
    return '重命名节点仅支持另存副本'
  if(node.kind==='basic_process'&&node.output.enabled&&keepsInputName(flow,node)
      &&node.params.geometry?.enable_resize&&node.params.sizes?.length)
    return '多规格输出不能覆盖原图，请选择另存位置'
  if(node.kind==='basic_process'&&renameLock(flow,node)){
    return parameterError({...node,params:{...node.params,enable_rename:false}})
  }
  return parameterError(node)
}
function defaultOutput(kind:Kind,legacy=false):NodeOutput{
  const enabled=kind==='rename'||Object.hasOwn(catalog,kind)
  if(legacy||(!enabled&&kind!=='output'))return {enabled:false,path:'',name:title(kind)}
  const {mode,sub,keep,replace,matting}=policyDefaults()
  return {enabled,path:'',name:title(kind),options:{mode,sub,keep,replace,matting,routing:'auto'}}
}
function initial(kind:Kind):FlowNode['params']{
  switch(kind){
    case 'rename':return fileDefaults('rename')
    case 'source':return {selected:false}
    case 'folder':return {}
    case 'path':return {path:''}
    case 'output':return {name:'处理结果'}
    case 'transparent_image':return {...defaults()[kind],enable_matting:true}
    case 'img2doc':{
      const p=defaults()[kind]
      setOutputFormat(kind,p,'PDF')
      return p
    }
    default:return defaults()[kind]
  }
}
export function createNode(kind:Kind,x:number,y:number):FlowNode{
  return {id:crypto.randomUUID(),kind,x,y,params:initial(kind),preset:'',output:defaultOutput(kind)}
}

// Use the exact same dependencies for linking, arranging and scheduling.
export function orderedNodes(flow:Flow):FlowNode[]{
  const nodes=new Map(flow.nodes.map(n=>[n.id,n]))
  return orderedIds(flow.nodes.map(n=>n.id),flow.edges).map(id=>nodes.get(id)!)
}
export function connectionError(flow:Flow,edge:Edge,text:Text=original):string{
  const error=portError(flow,edge,text)
  if(error)return error
  try{orderedNodes({...flow,edges:[...flow.edges,edge]})}
  catch(e){return text((e as Error).message)}
  return ''
}

const shapes=Object.fromEntries([...kinds].map(k=>[k,initial(k as Kind)]))
const nodeFields=['id','kind','x','y','params','preset']
const edgeFields=['from','to','input']
const outputFields=['enabled','path','name']
const outputFlags=['sub','keep','replace','matting']
function renameOverwrite(options:OutputOptions){
  return options.mode==='overwrite'||options.replace||options.routing==='replace'
}
function checkOutput(raw:unknown,kind:Kind){
  const configured=raw!==null&&typeof raw==='object'&&Object.hasOwn(raw,'options')
  requireRecord(raw,configured?[...outputFields,'options']:outputFields,'节点输出')
  if(configured){
    const {options}=raw
    const routed=options!=null&&Object.hasOwn(options,'routing')
    requireRecord(options,['mode',...outputFlags,...(routed?['routing']:[])],'输出选项')
    if(typeof options.mode!=='string'||!Object.hasOwn(modes,options.mode)||
        (routed&&!['auto','local','replace'].includes(options.routing))||
        outputFlags.some(flag=>typeof options[flag]!=='boolean'))throw Error('输出选项无效')
  }
  const {enabled,path,name}=raw
  if(typeof enabled!=='boolean'||typeof path!=='string'||typeof name!=='string'||
      path.length>16384||name.length>240||path.includes('\0')||name.includes('\0'))throw Error('节点输出配置无效')
  if(kind==='rename'&&!enabled)throw Error('重命名节点需要独立输出')
  if(kind==='rename'&&configured&&renameOverwrite(raw.options))throw Error('重命名节点仅支持另存副本')
  if(enabled&&kind!=='rename'&&!Object.hasOwn(catalog,kind))throw Error('仅处理功能节点支持独立输出')
  return path.length+name.length
}

// v1 had one implicit result port and no per-feature saving. Require its exact
// shape first, so a malformed v2 file cannot silently lose its output settings.
function readFlow(raw:unknown):Flow{
  requireRecord(raw,['version','name','nodes','edges'],'工作流')
  if(raw.version!==1&&raw.version!==2)throw Error('不支持的工作流版本')
  if(typeof raw.name!=='string'||raw.name.length>240)throw Error('工作流名称格式错误')
  if(!Array.isArray(raw.nodes)||!Array.isArray(raw.edges))throw Error('节点和连线必须为数组')
  if(raw.nodes.length>nodeLimit||raw.edges.length>nodeLimit*2)
    throw new FlowReadError({message:'工作流规模过大，最多支持 {0} 个节点',params:[nodeLimit]})
  const old=raw.version===1
  const flow:Flow={version:2,name:raw.name,nodes:[],edges:[]}
  let remaining=1024*1024
  const ids=new Set<string>()
  for(const entry of raw.nodes){
    requireRecord(entry,old?nodeFields:[...nodeFields,'output'],'节点')
    const {id,kind,x,y,preset,params}=entry
    if(typeof id!=='string'||!/^[\p{L}\p{N}_-]{1,128}$/u.test(id)||Object.hasOwn(Object.prototype,id))throw Error('节点 ID 非法')
    if(ids.has(id))throw Error('节点 ID 重复')
    ids.add(id)
    if(typeof kind!=='string'||!kinds.has(kind))throw Error('未知节点类型')
    if(![x,y].every(v=>Number.isFinite(v)&&Math.abs(v)<=1e6))throw Error('节点坐标无效')
    if(typeof preset!=='string'||preset.length>240)throw Error('预设名称格式错误')
    const node:Record<string,any>=old?{...entry,output:defaultOutput(kind as Kind,true)}:{...entry}
    if(kind==='rename'&&params&&typeof params==='object'&&!Array.isArray(params))
      node.params=upgradeRename(params)
    if(kind==='transparent_image'&&params&&typeof params==='object'&&!Array.isArray(params))
      node.params={jpg_background:'',...legacyMaskDefaults,...params}
    if(kind==='basic_process'&&params&&typeof params==='object'&&!Array.isArray(params)){
      // 升级旧节点时只补本次增加的三组字段，不能掩盖原参数缺失。
      const {geometry,sizes,precision}=defaults().basic_process
      node.params={geometry,sizes,precision,...params}
    }
    if(kind==='upscale'&&params?.engines?.dlss5&&typeof params.engines.dlss5==='object'&&!Array.isArray(params.engines.dlss5)){
      // 旧 DLSS 工作流没有 ImageSR 配置。选择 ImageSR 的新流程必须给出完整参数。
      const fallback=params.engine==='dlss5'?{imagesr:{...imageSrDefaults}}:{}
      node.params={...params,engines:{...fallback,...params.engines,dlss5:{...advancedUpscale,...params.engines.dlss5}}}
    }
    const field=kind==='image_overlay'?'elements':kind==='img2doc'?'overlay_layers':''
    if(field&&Array.isArray(params?.[field])&&params[field].length<=100){
      node.params={...params,[field]:params[field].map((l:unknown)=>
        l&&typeof l==='object'&&!Array.isArray(l)?{...layerCompatibility,...l}:l)}
    }
    remaining-=checkParameters(node.params,shapes[kind],kind as Kind)
    remaining-=checkOutput(node.output,kind as Kind)
    if(remaining<0)throw Error('工作流参数总量过大')
    flow.nodes.push(node as FlowNode)
  }
  for(const entry of raw.edges){
    requireRecord(entry,old?edgeFields:[...edgeFields,'port'],'连线')
    const edge=(old?{...entry,port:'result'}:entry) as Edge
    const issue=portIssue(flow,edge)
    if(issue)throw new FlowReadError(issue)
    flow.edges.push(edge)
  }
  orderedNodes(flow)
  return flow
}

// A draft may have empty paths, incomplete branches or no nodes yet.
function readIssue(error:unknown):FlowMessage{
  return error instanceof FlowReadError?error.issue:{message:(error as Error).message}
}
export function parseFlow(raw:unknown,text?:Text):Flow{
  try{return clone(readFlow(raw))}
  catch(error){
    if(!text)throw error
    throw Error(formatMessage(readIssue(error),text))
  }
}
// Preserve the source fields so an existing validation result can be displayed
// in a new language without scheduling another plan or changing the graph.
export type FlowError=FlowMessage&{node?:{index:number,title:string}}
export function formatFlowError(error:FlowError,text:Text=original):string{
  const {node}=error
  const reason=formatMessage(error,text)
  return node?text('第 {0} 个节点「{1}」{2}',[node.index,text(node.title),reason]):reason
}
export function validateFlow(graph:Flow):string[]{
  return collectFlowErrors(graph).map(error=>formatFlowError(error))
}
export function collectFlowErrors(graph:Flow):FlowError[]{
  let flow:Flow
  try{flow=readFlow(graph)}catch(e){return [readIssue(e)]}
  const errors:FlowError[]=[]
  if(!flow.name.trim())errors.push({message:'请填写工作流名称'})
  if(!flow.nodes.some(n=>n.kind==='output'||n.output.enabled))errors.push({message:'请启用节点独立输出或添加输出保存节点'})
  flow.nodes.forEach((node,i)=>{
    const at={index:i+1,title:title(node.kind)}
    const error=nodeParameterError(flow,node)
    if(error)errors.push({node:at,message:error})
    const connected=(port:string)=>flow.edges.some(e=>e.to===node.id&&e.input===port)
    for(const port of inputs(node)){
      if(!port.optional&&!connected(port.id))errors.push({node:at,message:'缺少输入「{0}」',port:port.label})
    }
    if(node.output.enabled||node.kind==='output'){
      const {mode,routing}=outputOptions(node.output)
      if(!keepsInputName(flow,node)&&!usesBatchNames(flow,node)){
        const issue=outputNameError(node.kind==='output'?node.params.name:node.output.name)
        if(issue)errors.push({node:at,message:issue})
      }
      if(!connected('path')&&mode==='custom'&&routing!=='replace'&&!validPath(node.output.path))
        errors.push({node:at,message:'请填写绝对目录路径或连接输出目录'})
    }else if(!flow.edges.some(e=>e.from===node.id))errors.push({node:at,message:'的输出未连接'})
  })
  return errors
}
