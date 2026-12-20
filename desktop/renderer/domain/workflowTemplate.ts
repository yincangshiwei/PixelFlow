import {nodeLabel,outputOptions,parseFlow,type Flow} from './workflow.ts'
import {validPath} from './workflowParams.ts'
import {pathFields} from './workflowPathFields.ts'

export type UserTemplate={group:string,description:string,flow:Flow,folders:string[]}
export const ungrouped='未分组'
export const descriptionLimit=1000
// 说明属于模板库条目。工作流文件、节点参数和运行指纹不随说明变化。
export function templateDescription(value:unknown=''){
 if(typeof value!=='string'||value.length>descriptionLimit||value.includes('\0'))
  throw Error('模板说明最多 1000 个字符，不能包含空字符。')
 return value.trim()
}
const prefix='pf-template://'
const slash=(p:string)=>p.trim().replaceAll('\\','/').replace(/\/+$/,'')
const keyOf=(s:string)=>/^(?:[A-Za-z]:|\/\/)/.test(s)?s.toLowerCase():s
const roles:Record<string,string>={excel_path:'排序表',excel_file:'元数据表',excelFile:'文字表',fontFamily:'字体',asset:'图片素材'}

// 仅在模板库内部保存占位符。工作画布、引擎和原有 JSON 协议使用具体路径。
export function packTemplate(source:Flow,group:string,desktop:string,description=''):UserTemplate{
 const flow=parseFlow(source),root=slash(desktop),dirs:string[]=[],folders:string[]=[]
 for(const {row,key,node,folder} of pathFields(flow)){
  const value:string=row[key]
  if(row===node.output&&outputOptions(node.output).mode!=='custom'){row[key]='';continue}
  if(!validPath(value)){
   if(folder||value.startsWith(prefix)||/^(?:[a-z]:|[\\/])/i.test(value))throw Error(nodeLabel(flow,node)+' 的路径无效，请填写绝对路径或清空。')
   continue
  }
  const path=slash(value)
  if(root&&(keyOf(path)===keyOf(root)||keyOf(path).startsWith(keyOf(root)+'/'))){
   row[key]=prefix+'desktop'+path.slice(root.length)
   continue
  }
  const split=folder?path.length:path.lastIndexOf('/')
  const dir=path.slice(0,split),suffix=path.slice(split)
  let index=dirs.indexOf(keyOf(dir))
  if(index<0){
   index=dirs.push(keyOf(dir))-1
   const role=folder?(row===node.output?'输出目录':'目录路径'):node.kind==='rename'?'重命名表':roles[key]
   const hint=dir.split('/').at(-1)||'根目录'
   folders.push(nodeLabel(flow,node)+' · '+role+' · '+hint+suffix)
  }
  row[key]=prefix+index+suffix
 }
 return {flow:parseFlow(flow),group,folders,description:templateDescription(description)}
}

// 为模板选取素材时只申请读取权限，输出目录沿用原有写入授权流程。
export function outputFolder(entry:UserTemplate,index:number){
 return pathFields(entry.flow).some(({row,key,node})=>{
  if(row[key]!==prefix+index)return false
  if(row===node.output)return true
  return node.kind==='path'&&entry.flow.edges.some(edge=>edge.from===node.id&&edge.input==='path'
   &&entry.flow.nodes.some(target=>target.id===edge.to&&target.kind!=='folder'))
 })
}

export function unpackTemplate(entry:UserTemplate,desktop:string,local:string[]):Flow{
 const flow=parseFlow(entry.flow)
 for(const {row,key} of pathFields(flow)){
  const value:string=row[key]
  if(!value.startsWith(prefix)){
   if(validPath(value))throw Error('模板包含未适配的本机路径，请重新保存。')
   continue
  }
  const [id,...rest]=value.slice(prefix.length).split('/')
  const root=id==='desktop'?desktop:/^\d+$/.test(id)?local[Number(id)]:undefined
  if(!root||!validPath(root)||rest.some(s=>s==='..'||s.includes('\\')))throw Error('请设置有效的本机目录。')
  const separator=/^(?:[a-z]:|\\\\)/i.test(root)?'\\':'/'
  const full=rest.length?[slash(root),...rest].join('/').replaceAll('/',separator):root.trim()
  if(!validPath(full))throw Error('本机目录与模板路径不兼容，请检查目录。')
  row[key]=full
 }
 return parseFlow(flow)
}
