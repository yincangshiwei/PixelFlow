import type {Flow,FlowNode} from './workflow.ts'

// 只访问工作流中明确的路径字段。保留普通文案、字体名称和文件名模板。
export function pathFields(flow:Flow){
 const result:{row:Record<string,any>,key:string,folder:boolean,node:FlowNode}[]=[]
 for(const node of flow.nodes){
  const visit=(row:Record<string,any>,key:string,folder=false)=>{
   if(typeof row[key]==='string'&&row[key])result.push({row,key,folder,node})
  }
  const p=node.params
  if(node.kind==='path')visit(p,'path',true)
  visit(node.output,'path',true)
  if(node.kind==='rename')visit(p,'excel_file')
  if(node.kind==='img2doc')visit(p,'excel_path')
  if(node.kind==='metadata_edit')for(const conf of Object.values(p.fields))visit(conf as Record<string,any>,'excel_file')
  for(const layer of p.elements??p.overlay_layers??[]){
   visit(layer,'excelFile');visit(layer,'fontFamily');visit(layer,'asset')
  }
 }
 return result
}
