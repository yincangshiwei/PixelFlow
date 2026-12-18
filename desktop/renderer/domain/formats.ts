import type {Drafts,Feature} from './catalog.ts'

// Both the workbench draft and a node's parameter snapshot expose these fields.
export type FormatParams=Partial<
  Pick<Drafts['img2doc'],'format'|'width_cm'|'height_cm'> &
  Pick<Drafts['basic_process'],'enable_format'|'output_format'> &
  Pick<Drafts['metadata_edit'],'enable_convert'|'target_format'>
>
export const documentFormats=['PPTX','PDF','DOCX']
export const imageFormats=['png','jpg','webp']

// Basic processing and metadata editing own their conversion controls.
export function formatOptions(feature:Feature):string[]{
  if(feature==='basic_process'||feature==='metadata_edit')return []
  return feature==='img2doc'?documentFormats:imageFormats
}

// An empty value requests the original format for each item in the batch.
export function outputFormat(feature:Feature,p:FormatParams):string{
  if(feature==='img2doc')return p.format??''
  if(feature==='basic_process'&&!p.enable_format)return ''
  if(feature==='metadata_edit')return p.enable_convert?p.target_format??'':''
  return p.output_format??''
}
export function formatLabel(feature:Feature,p:FormatParams){
  return outputFormat(feature,p).toUpperCase()||'原格式'
}

export function setOutputFormat(feature:Feature,p:FormatParams,value:string){
  if(value===outputFormat(feature,p)||!formatOptions(feature).includes(value))return
  if(feature==='img2doc'){
    const [width_cm,height_cm]=value==='PPTX'?[33,19]:[21,30]
    Object.assign(p,{format:value,width_cm,height_cm})
  }else p.output_format=value
}
