import type {Transparent} from './catalog.ts'

export const maskDefaults={ben3_hypothesis:'auto',matting_smart:true,matting_protect_interior:false}
// 旧版保存的节点和单图草稿可能早于智能增强，缺字段时沿用当时的蒙版。
export const legacyMaskDefaults={...maskDefaults,matting_smart:false}
export const ben3Candidates=['0','1','2']

export function setMattingModel(p:Transparent,model:string){
  p.matting_model=model
  if(model!=='ben2')p.matting_refine=false
  if(model!=='ben3')p.ben3_hypothesis='auto'
}

export function mattingSummary(p:Transparent,text=(source:string,params:unknown[]=[])=>source.replace(/\{(\d+)\}/g,(match,index)=>
  Number(index)<params.length?String(params[Number(index)]):match)){
  if(!p.enable_matting)return ''
  return [
    p.matting_model.toUpperCase(),
    p.matting_model==='ben3'&&p.ben3_hypothesis!=='auto'?text('候选 {0}',[p.ben3_hypothesis]):'',
    p.matting_model==='ben2'&&p.matting_refine?text('精炼'):'',
    p.matting_smart?text('智能增强'):'',
    p.matting_protect_interior?text('保留内部'):''
  ].filter(Boolean).join(' ')
}

export function smartMattingNote(details?:Record<string,unknown>){
  const note=details?.matting_smart_note
  return typeof note==='string'?note.trim():''
}
