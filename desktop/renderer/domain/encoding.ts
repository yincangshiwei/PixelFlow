import {translate} from '../../locale.mts'
export function encodingSummary(details?:Record<string,unknown>,localize:(source:string,params?:unknown[])=>string=(source,params)=>translate(undefined,source,params)){
  if(!details||typeof details.bytes!=='number')return ''
  const size=(n:number)=>(n/1024).toFixed(1)+' KB'
  const target=details.target_bytes
  return [
    localize('{0}（{1} 字节）',[size(details.bytes),details.bytes]),
    typeof details.quality==='number'?localize('质量 {0}',[details.quality]):'',
    typeof target==='number'?localize(details.bytes<=target?'已满足目标 {0}':'超过目标 {0}',[size(target)]):'',
  ].filter(Boolean).join(' · ')
}
