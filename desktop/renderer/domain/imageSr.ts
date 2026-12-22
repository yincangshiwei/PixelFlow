import type {Item} from './catalog.ts'
import type {MemoryUsage,ResourceSnapshot} from '../../../contracts/responses.mts'

type Text=(source:string,params?:unknown[])=>string
const MiB=1024**2
const maxPixels=89478485

// 与 ImageSR 执行前检查保持一致。窄图也至少占一个完整推理块。
export function imageSrPlan(it:Pick<Item,'w'|'h'>,w:number,h:number,format:string){
  const edge=format==='webp'?16383:format==='jpg'?65500:0
  const pixelLimit=w*h>maxPixels
  const sideLimit=Math.max(w,h)>edge?edge:0
  const padded=Math.max(1024,w)*Math.max(1024,h)
  const memory=40*it.w*it.h+64*padded
  const vram=3584*MiB+32*(padded-1024**2)
  return {memory,vram,pixelLimit,sideLimit,padded}
}
type Plan=ReturnType<typeof imageSrPlan>

export function imageSrLimit(plan:Plan,format:string,t:Text){
  if(plan.pixelLimit)return t('ImageSR 成品超过 {0} 像素，请降低倍率或缩小原图',[maxPixels])
  if(plan.sideLimit)return t('ImageSR 的 {0} 单边最多 {1} 像素，请改用 PNG 或降低倍率',
    [format==='webp'?'WebP':'JPG',plan.sideLimit])
  return ''
}

export function imageSrResources(plan:Plan,snapshot:ResourceSnapshot|undefined,gpu:boolean){
  const free=(usage?:MemoryUsage|null)=>usage&&usage.total>0&&usage.used>=0&&usage.used<=usage.total?
    usage.total-usage.used:undefined
  const ram=free(snapshot?.memory),vram=gpu?free(snapshot?.gpu):undefined
  return {ram,vram,unknownLarge:ram===undefined&&plan.padded>maxPixels,
    lowMemory:ram!==undefined&&ram<plan.memory+512*MiB,
    lowVram:vram!==undefined&&vram<plan.vram}
}
