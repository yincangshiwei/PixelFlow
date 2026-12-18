import {join} from './catalog.ts'
import {nodeLabel,outputOptions,type Flow,type FlowNode} from './workflow.ts'

// A source directory supplies images, never an implicit destination. Walk the
// data edge through pass-through steps, independently of output-directory wires.
function inputNode(flow:Flow,node:FlowNode,directory=false){
  const edge=flow.edges.find(e=>e.to===node.id&&(e.input==='path')===(directory||node.kind==='folder'))
  return edge&&flow.nodes.find(n=>n.id===edge.from)
}
export function outputRoute(flow:Flow,node:FlowNode){
  const options=outputOptions(node.output)
  const linked=inputNode(flow,node,true)
  const direct=inputNode(flow,node)
  let parent=direct
  while(parent&&parent.kind!=='output'&&!parent.output.enabled)parent=inputNode(flow,parent)
  // Never automatically inherit original-file directories, even with a single source.
  if(parent&&!inputNode(flow,parent,true)&&['copy','overwrite'].includes(outputOptions(parent.output).mode))parent=undefined
  const replacing=!linked&&options.routing==='replace'
  const inherit=!linked&&(replacing||!!parent&&options.routing==='auto'&&options.mode==='desktop')
  const original=!linked&&!inherit&&(options.mode==='copy'||options.mode==='overwrite')
  const folder=options.sub&&!original&&!replacing?(options.routing?nodeLabel(flow,node):'PixelFlow_output'):''
  const replaceIssue=linked?'请先断开输出目录连线':
    !parent||direct!==parent?'仅可覆盖直接上游保存的文件':
    flow.edges.some(e=>e.from===parent.id&&e.to!==node.id)?'上游供多个分支使用，不能覆盖':
    node.kind==='img2doc'?'排版会生成新文档，不能覆盖上游图片':''
  return {options,linked,parent,inherit,original,replacing,folder,replaceIssue}
}

export function publicDirectory(node:FlowNode,route:ReturnType<typeof outputRoute>,desktop:string,upstream?:string){
  const root=upstream??(route.options.mode==='custom'?node.output.path:desktop).trim()
  return {root,directory:route.folder&&root?join(root,route.folder):root}
}
