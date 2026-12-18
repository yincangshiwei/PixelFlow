export function encodingSummary(details?:Record<string,unknown>){
  if(!details||typeof details.bytes!=='number')return ''
  const size=(n:number)=>(n/1024).toFixed(1)+' KB'
  const target=details.target_bytes
  return [
    size(details.bytes)+'（'+details.bytes+' 字节）',
    typeof details.quality==='number'?'质量 '+details.quality:'',
    typeof target==='number'?(details.bytes<=target?'已满足':'超过')+'目标 '+size(target):'',
  ].filter(Boolean).join(' · ')
}
