import {translate} from '../../locale.mts'
export function encodingSummary(details?:Record<string,unknown>,localize:(source:string,params?:unknown[])=>string=(source,params)=>translate(undefined,source,params)){
  if(!details||typeof details.bytes!=='number')return ''
  const size=(n:number)=>(n/1024).toFixed(1)+' KB'
  const target=details.target_bytes
  const dimensions=details.compression_size
  return [
    localize('{0}（{1} 字节）',[size(details.bytes),details.bytes]),
    details.original_encoding?localize('原样保留'):'',
    typeof details.quality==='number'?localize('质量 {0}',[details.quality]):'',
    details.shrunk&&Array.isArray(dimensions)?localize('已缩小至 {0} × {1} px',dimensions):'',
    typeof target==='number'?localize(details.bytes<=target?'已满足目标 {0}':'超过目标 {0}',[size(target)]):'',
  ].filter(Boolean).join(' · ')
}
