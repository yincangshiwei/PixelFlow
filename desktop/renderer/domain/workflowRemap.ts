import type {Flow} from './workflow.ts'
import {validPath} from './workflowParams.ts'
import {clone} from './catalog.ts'

import {pathFields} from './workflowPathFields.ts'
function slots(flow:Flow){return pathFields(flow).filter(({row,key})=>validPath(row[key]))}
export function locations(flow:Flow){
 return [...new Set(slots(flow).map(({row,key,folder})=>{
   const value=row[key] as string
   if(folder)return value
   const cut=Math.max(value.lastIndexOf('/'),value.lastIndexOf('\\'))
   return value.slice(0,cut===0||cut===2&&value[1]===':'?cut+1:cut)
 }))]
}
const slash=(p:string)=>p.trim().replaceAll('\\','/').replace(/\/+$/,'')
export function remap(flow:Flow,from:string,to:string){
 if(!validPath(from)||!validPath(to))throw Error('需要两个绝对目录，不能使用上级跳转')
 const root=slash(from),base=slash(to),copy=clone(flow)
 const comparable=(s:string)=>/^(?:[A-Za-z]:|\/\/)/.test(root)?s.toLowerCase():s
 const changes:{before:string,after:string}[]=[]
 for(const {row,key} of slots(copy)){
   const before=String(row[key]),path=slash(before)
   if(!root&&path.startsWith('//'))continue
   if(comparable(path)!==comparable(root)&&!comparable(path).startsWith(comparable(root)+'/'))continue
   const replaced=base+path.slice(root.length)
   const after=/^(?:[a-z]:|\\\\)/i.test(to)?replaced.replaceAll('/','\\'):replaced
   row[key]=comparable(path)===comparable(root)?to.trim():after
   if(!validPath(row[key]))throw Error('替换后的路径无效，请修改根目录')
   if(before!==row[key])changes.push({before,after:row[key]})
 }
 return {flow:copy,changes}
}
