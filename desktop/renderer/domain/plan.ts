import { full,join,stem,suffix,type Item,type Drafts,type Feature } from './catalog.ts'
import {rawExtensions} from './importFormats.ts'

export const modes={desktop:'桌面路径',custom:'自定义路径',copy:'原图目录 · 副本',overwrite:'原图目录 · 覆盖'}
export type Policy={mode:keyof typeof modes, desktop:string, custom:string, sub:boolean, keep:boolean, replace:boolean, matting:boolean, selected:boolean}
export const policyDefaults=():Policy=>({mode:'desktop',desktop:'',custom:'',sub:true,keep:true,replace:false,matting:false,selected:false})
export const atSource=(p:Policy)=>p.mode==='copy'||p.mode==='overwrite'
export const rootPath=(p:Policy)=>p.mode==='custom'?p.custom.trim():p.desktop.trim()
export type FileOutput='info'|'archive'|'rename'
// 不支持的模式只在当前工具内降级显示，保留工作台原来的选择。
export function outputMode(p:Policy,tool?:FileOutput):Policy['mode']{
  if(!tool||!atSource(p))return p.mode
  if(tool==='info')return 'desktop'
  return 'copy'
}
export function planPolicy(p:Policy,tool?:FileOutput){
  const mode=outputMode(p,tool)
  const source=mode==='copy'||mode==='overwrite'
  return {mode,auto_subfolder:p.sub,keep_structure:tool!=='info'&&p.keep,file_overwrite:!tool&&p.replace,
    ...(source?{}:{root_dir:mode==='custom'?p.custom.trim():p.desktop.trim()})}
}
export const isRaw=(it:Item)=>rawExtensions.has(suffix(it))
export const pathKey=(path:string)=>/^(?:[a-z]:|\\\\)/i.test(path)?path.toLowerCase().replaceAll('/','\\'):path
export function fileExt(f:Feature,d:Drafts,it:Item){
  const original=isRaw(it)?'png':suffix(it)
  if(f==='img2doc')return d.img2doc.format.toLowerCase()
  if(f==='basic_process'&&!d.basic_process.enable_format)return original
  if(f==='metadata_edit')return d.metadata_edit.enable_convert?d.metadata_edit.target_format:original
  return d[f].output_format
}
export type ResultFile={
  session_id:string,job_id:string,source_version:string,output_version:string,matting_version?:string,
  width:number,height:number,format:string,pages?:number,warnings:string[],details:Record<string,unknown>
}
export type Target={item:Item,order:number,path:string,extra:string,note:string,conflict:boolean,
  group?:string,result?:ResultFile,inputs?:string[],sources?:string[]}
