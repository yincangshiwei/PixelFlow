import {documentFormats} from './formats.ts'
import type {Edge,Flow,FlowNode,Port} from './workflow.ts'
import {formatMessage,type FlowMessage,type Text} from './workflowParams.ts'

export type InputPort={id:string,label:string,optional?:boolean}

// A saved port carries a directory plus the manifest of THIS batch. The result
// port keeps its ordinary data type even when saving is enabled.
export function outputType(node:FlowNode,port:Port='result'):string{
  if(port==='saved')return node.kind==='output'||node.output.enabled?'path':''
  if(port!=='result')return ''
  switch(node.kind){
    case 'output':return ''
    case 'path':return 'path'
    case 'img2doc':return documentFormats.includes(node.params.format)?node.params.format:''
    default:return 'images'
  }
}
export function ports(node:FlowNode):Port[]{
  const result:Port[]=[]
  if(outputType(node))result.push('result')
  if(outputType(node,'saved'))result.push('saved')
  return result
}
export function inputs(node:FlowNode):InputPort[]{
  const directory={id:'path',label:'输出目录',optional:true}
  switch(node.kind){
    case 'source':case 'path':return []
    case 'folder':return [{id:'path',label:'图片目录'}]
    case 'output':return [{id:'data',label:'图片或文档'},directory]
    default:{
      const fields:InputPort[]=[{id:'images',label:'图片 / 目录'}]
      if(node.output.enabled)fields.push(directory)
      return fields
    }
  }
}

// The same saved directory can supply input images or just an output location.
function readsImages(flow:Flow,edge:Edge){
  return edge.input==='images'||flow.nodes.some(n=>n.id===edge.to&&n.kind==='folder')
}
// Validate both connection orders. A save node may already feed an image
// reader or feature before its data input is attached.
function wouldReadDocuments(flow:Flow,edge:Edge,from:FlowNode,to:FlowNode){
  if(edge.port==='saved'&&readsImages(flow,edge)){
    if(from.kind!=='output')return from.kind==='img2doc'
    const data=flow.edges.find(e=>e.to===from.id&&e.input==='data')
    return flow.nodes.some(n=>n.id===data?.from&&n.kind==='img2doc')
  }
  if(from.kind==='img2doc'&&to.kind==='output'&&edge.input==='data'){
    return flow.edges.some(e=>e.from===to.id&&e.port==='saved'&&readsImages(flow,e))
  }
  return false
}
export function portError(flow:Flow,edge:Edge,text?:Text):string{
  const issue=portIssue(flow,edge)
  return issue?formatMessage(issue,text):''
}
export function portIssue(flow:Flow,edge:Edge):FlowMessage|undefined{
  const from=flow.nodes.find(n=>n.id===edge.from),to=flow.nodes.find(n=>n.id===edge.to)
  if(!from||!to)return {message:'连线的端点不存在'}
  if(from===to)return {message:'不能连接节点自身'}
  if(!ports(from).includes(edge.port))return {message:'来源节点没有这个输出端口'}
  const type=outputType(from,edge.port)
  const port=inputs(to).find(p=>p.id===edge.input)
  if(!port)return {message:'目标节点没有这个输入端口'}
  const compatible=port.id==='data'?type==='images'||documentFormats.includes(type):
    port.id==='images'?type==='images'||type==='path':type===port.id
  if(!compatible)return {message:'类型不匹配，此端口需要{0}',port:port.label}
  if(wouldReadDocuments(flow,edge,from,to))return {message:'类型不匹配，保存的是文档，无法作为图片目录读取'}
  const used=flow.edges.find(e=>e.to===to.id&&e.input===port.id)
  if(used)return {message:used.from===from.id&&used.port===edge.port?'不能重复连线':'该输入端口已有连线，请先断开'}
}
