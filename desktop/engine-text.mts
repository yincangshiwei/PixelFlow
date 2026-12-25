import {diagnosticTemplates,nestedParameters} from './engine-templates.mts'

export type Text=(key:string,params?:unknown[],context?:string)=>string

// Match existing engine messages without interpreting a translation, file name or URL as a pattern.
// Prefer the most literal text (e.g. a fixed page count precedes a variable count).
const formats=new Map<string,{key:string,parts:string[]}[]>()
for(const key of diagnosticTemplates){
  const parts=key.split(/\{\d+\}/g)
  const first=parts[0].charAt(0)
  if(!formats.has(first))formats.set(first,[])
  formats.get(first)!.push({key,parts})
}
const literalSize=({parts}:{parts:string[]})=>parts.reduce((size,part)=>size+part.length,0)
for(const group of formats.values())group.sort((a,b)=>literalSize(b)-literalSize(a))
function parameters(source:string,parts:string[]){
  if(!source.startsWith(parts[0])||!source.endsWith(parts.at(-1)!))return
  const args:string[]=[]
  let start=parts[0].length
  for(let i=1;i<parts.length;i++){
    const end=i===parts.length-1?source.length-parts[i].length:source.indexOf(parts[i],start)
    if(end<=start)return
    args.push(source.slice(start,end))
    start=end+parts[i].length
  }
  return args
}

export function nodeTitle(label:string,t:Text){
  const node=/^(#\d+ )(.+)$/.exec(label)
  return node?node[1]+t(node[2]):label
}

export function importOrigin(source:string,t:Text){
  if(source==='剪贴板截图'||source==='剪贴板网页')return t(source)
  if(source.startsWith('剪贴板网页 · '))return t('剪贴板网页')+source.slice('剪贴板网页'.length)
  const page=/^(.+\.pdf) · 第 (\d+) 页$/i.exec(source)
  return page?t('{0} · 第 {1} 页',page.slice(1)):source
}

export function workflowInput(source:string,t:Text){
  if(source==='全部素材'||source==='勾选素材')return t(source)
  const main=/^(#\d+ [^·]+) · 主结果$/.exec(source)
  if(main)return t('{0} · 主结果',[nodeTitle(main[1],t)])
  const folder=/^(本批已保存目录|原目录) · (.*) · 匹配 (\d+) 张（([^）]*)） · 跳过 (\d+) 项$/.exec(source)
  if(!folder)return source
  const [,type,path,count,formats,skipped]=folder
  const directory=path==='多个原图目录'?t(path):path
  if(count==='1'||skipped==='1')
    return [t(type),directory,t('匹配 {0} 张（{1}） · 跳过 {2} 项',[count,formats,skipped])].join(' · ')
  return t('{0} · {1} · 匹配 {2} 张（{3}） · 跳过 {4} 项',[t(type),directory,count,formats,skipped])
}
export function stepSummary(value:string,t:Text){
  if(value==='沿用上次成功结果')return t(value)
  const sizes=/^(\d+) 张图片 → (\d+) 张图片(?: · (覆盖同名))?$/.exec(value)
  if(sizes)return t('{0} 张图片 → {1} 张图片',sizes.slice(1,3))+(sizes[3]?' · '+t(sizes[3]):'')
  const match=/^(\d+) (张图片|个文件)(?: → (\d+) 份 (PDF|PPTX|DOCX) · (\d+) 页)?(?: · (覆盖上游文件|覆盖原图，RAW 另存|覆盖同名))?$/.exec(value)
  if(!match)return value
  const [,count,unit,docs,format,pages,mode]=match
  const inputs=unit==='张图片'?(count==='1'?t('1 张图片'):t('{0} 张图片',[count])):
    count==='1'?t('1 个文件'):t('{0} 个文件',[count])
  const size=docs==='1'?t('{0} → 1 份 {1} · {2}',[inputs,format,pages==='1'?t('1 页'):t('{0} 页',[pages])]):
    docs?t('{0} 张图片 → {1} 份 {2} · {3} 页',[count,docs,format,pages]):inputs
  return mode?size+' · '+t(mode):size
}

const rawPath=/^(?:[A-Za-z]:[\\/]|[\\/]|[a-z][a-z0-9+.-]*:\/\/)/i
const recovery=['，原目录仍在','，已恢复备份','，未启用未完成的安装','，请重新检测','，准备重试']
function diagnosticLine(source:string,t:Text,depth=0):string{
  if(depth>8||!/\p{Script=Han}/u.test(source)||rawPath.test(source))return source
  const exact=t(source)
  if(exact!==source)return exact
  const nested=(value:string)=>diagnosticLine(value,t,depth+1)
  if(source!==source.trim()){
    const value=source.trim()
    return source.slice(0,source.length-source.trimStart().length)+nested(value)+source.slice(source.trimEnd().length)
  }
  if(/^[✓✗!·] /.test(source))return source.slice(0,2)+nested(source.slice(2))
  if(/^\d+\. .* \[推荐\]$/.test(source))return source.slice(0,-' [推荐]'.length)+t(' [推荐]')
  if((source.startsWith('安装 CUDA 版 PyTorch（')||source.startsWith('匹配: '))&&source.includes('。')){
    const i=source.indexOf('。')
    return t('{0}。{1}',[nested(source.slice(0,i)),nested(source.slice(i+1))])
  }
  if(source.startsWith('无法识别显卡架构（')){
    for(const suffix of ['（已开启「跳过显卡架构校验」，将尝试运行）',' 若确认显卡符合要求，可在配置页开启「跳过显卡架构校验」。']){
      if(source.endsWith(suffix)){
        const note=t(suffix.trim())
        return nested(source.slice(0,-suffix.length))+(note===suffix.trim()?suffix:' '+note)
      }
    }
  }
  if(source.startsWith('依赖已安装但无法加载（DLL/运行库问题）；受影响: ')){
    const i=source.indexOf('；')
    return nested(source.slice(0,i))+nested(source.slice(i))
  }
  if(source.startsWith('下载 ')&&source.includes(' 失败，请检查网络。')){
    const i=source.indexOf(' 失败，请检查网络。')+' 失败，请检查网络。'.length
    if(i<source.length)return nested(source.slice(0,i))+' '+source.slice(i).split('。').map(nested).join(' · ')
  }
  if(source.startsWith('下载 DLSS 运行时失败。'))return t('下载 DLSS 运行时失败。')+' '+source.slice('下载 DLSS 运行时失败。'.length).split('。').map(nested).join(' · ')
  for(const suffix of recovery)if(source.endsWith(suffix)&&source!==suffix)
    return nested(source.slice(0,-suffix.length))+t(suffix)
  const empty=/^(.+)，没有可处理的图片$/.exec(source)
  if(empty)return t('{0}，没有可处理的图片',[workflowInput(empty[1],t)])
  const cycle=/^工作流有环路，请检查 (.+)$/.exec(source)
  if(cycle)return t('工作流有环路，请检查 {0}',[nodeTitle(cycle[1],t)])
  const invalid=/^(输出设置|输出|工作流|连线|#\d+ .+)字段不完整或不受支持$/.exec(source)
  if(invalid)return t('{0}字段不完整或不受支持',[t(nodeTitle(invalid[1],t))])
  const blocked=/^(#\d+ .+?) 执行失败$/.exec(source)
  if(blocked)return t('{0} 执行失败',[nodeTitle(blocked[1],t)])
  const review=/^([^，]+)，沿用常规抠图，请复核$/.exec(source)
  if(review)return t('{0}，沿用常规抠图，请复核',[t(review[1])])
  const node=/^(#\d+ [^ ，·]+)(，| · | )(.+)$/.exec(source)
  if(node){
    const title=nodeTitle(node[1],t),reason=nested(node[3])
    return node[2]==='，'?t('{0}，{1}',[title,reason]):title+node[2]+reason
  }
  // A font fallback, a missing-glyph list and a layer warning may share one field.
  if(source.startsWith('缺少 ')||source.startsWith('图层「')||source.includes(' 可能缺字 ')){
    const clauses=source.split(/，(?=图层「|缺少 |[^，]{1,240} 可能缺字 )/)
    if(clauses.length>1){
      const messages=clauses.map(nested)
      return messages.some((value,i)=>value!==clauses[i])?messages.join(' · '):source
    }
  }
  for(const first of [source[0],'']){
    const group=formats.get(first)
    if(!group)continue
    for(const {key,parts} of group){
      const args=parameters(source,parts)
      if(!args)continue
      for(const index of nestedParameters[key]??[])args[index]=nested(args[index])
      return t(key,args)
    }
  }
  // Progress messages and per-image notes are composed of known labels, separated from paths.
  if(source.includes(' · ')){
    const parts=source.split(' · ')
    const path=parts.findIndex(part=>rawPath.test(part.trimStart()))
    if(path>=0)return [...parts.slice(0,path).map(nested),...parts.slice(path)].join(' · ')
    return parts.map(nested).join(' · ')
  }
  return source
}

// Only call for diagnostic fields. Never translate whole entries, asset names or user-supplied text.
export function engineText(value:unknown,t:Text):string{
  const source=String(value??'')
  return source.split(/\r?\n/).map(line=>diagnosticLine(line,t)).join('\n')
}

type Fields=Record<string,unknown>
export const isFields=(value:unknown):value is Fields=>!!value&&typeof value==='object'&&!Array.isArray(value)

// 仅转换日志的展示副本。旧记录可能缺少耗时，不能当成 0 秒。
function elapsedSeconds({elapsed_ms:ms}:Fields){
  return typeof ms==='number'&&Number.isSafeInteger(ms)&&ms>=0?ms/1000:undefined
}
export function elapsedSuffix(payload:Fields){
  const seconds=elapsedSeconds(payload)
  return seconds===undefined?'':' · '+seconds+' s'
}

export function resultFields(data:Fields,t:Text):Fields{
  const out={...data}
  for(const field of ['warning','color_conversion','matting_keep_error','matting_smart_note','mode_converted',
    'output_format','format_note','skip_reason','exif_orientation','icc_converted','icc_error','summary','gpu']){
    if(typeof data[field]==='string')out[field]=engineText(data[field],t)
  }
  if(Array.isArray(data.warnings))out.warnings=data.warnings.map(s=>engineText(s,t))
  if(Array.isArray(data.passes))out.passes=data.passes.map(s=>typeof s==='string'?engineText(s,t):s)
  if(typeof data.pass_detail==='string')out.pass_detail=data.pass_detail.split(' | ').map(s=>engineText(s,t)).join(' | ')
  if(Array.isArray(data.overlays))out.overlays=data.overlays.map(layer=>{
    if(!isFields(layer))return layer
    const item={...layer}
    for(const key of ['warning','reason','error'])if(typeof layer[key]==='string')item[key]=engineText(layer[key],t)
    return item
  })
  if(Array.isArray(data.fields_written))out.fields_written=data.fields_written.map(s=>{
    if(s==='(已清除全部元数据)')return t(s)
    const pair=typeof s==='string'&&/^(标题|描述|作者|版权|标记)=([\s\S]*)$/.exec(s)
    return pair?t(pair[1])+'='+(pair[2]==='(清空)'?t(pair[2]):pair[2]):s
  })
  if(Array.isArray(data.fields_dropped))out.fields_dropped=data.fields_dropped.map(s=>typeof s==='string'?t(s):s)
  return out
}

export function eventFields(payload:Fields,t:Text):Fields{
  const out={...payload}
  const seconds=elapsedSeconds(payload)
  if(seconds!==undefined){
    delete out.elapsed_ms
    out.elapsed_s=seconds
  }
  for(const field of ['reason','log_error','message'])if(typeof payload[field]==='string')out[field]=engineText(payload[field],t)
  if(typeof payload.node_label==='string')out.node_label=nodeTitle(payload.node_label,t)
  if(typeof payload.detail==='string')out.detail=stepSummary(payload.detail,t)
  if(typeof payload.source==='string')out.source=workflowInput(payload.source,t)
  if(isFields(payload.details))out.details=resultFields(payload.details,t)
  if(Array.isArray(payload.warnings))out.warnings=payload.warnings.map(s=>engineText(s,t))
  return out
}
