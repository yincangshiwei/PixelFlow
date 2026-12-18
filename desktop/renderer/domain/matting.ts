import type {Transparent} from './catalog.ts'

export const maskDefaults={ben3_hypothesis:'auto',matting_smart:false,matting_protect_interior:false}
export const ben3Candidates=['0','1','2']

export function setMattingModel(p:Transparent,model:string){
  p.matting_model=model
  if(model!=='ben2')p.matting_refine=false
  if(model!=='ben3')p.ben3_hypothesis='auto'
}

export function mattingSummary(p:Transparent){
  if(!p.enable_matting)return ''
  return [
    p.matting_model.toUpperCase(),
    p.matting_model==='ben3'&&p.ben3_hypothesis!=='auto'?'候选 '+p.ben3_hypothesis:'',
    p.matting_model==='ben2'&&p.matting_refine?'精炼':'',
    p.matting_smart?'智能增强':'',
    p.matting_protect_interior?'保留内部':''
  ].filter(Boolean).join(' ')
}

export function smartMattingNote(details?:Record<string,unknown>){
  const note=details?.matting_smart_note
  return typeof note==='string'?note.trim():''
}
