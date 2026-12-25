// Shared by the archive UI, clipboard and streaming export. The journal remains read-only.
import type {HistoryRecord,Responses} from '../contracts/responses.mts'
import {elapsedSuffix,engineText,eventFields,isFields,nodeTitle,stepSummary,workflowInput,type Text} from './engine-text.mts'
import {safeText} from './diagnostics.mts'

export type HistoryRow=HistoryRecord & {original?:string}
const levels={info:'信息',ok:'成功',warn:'警告',error:'错误'}
const events={
  started:'开始执行',processing:'处理中',running:'节点开始',processed:'处理完成',
  committing:'正在提交',committed:'已写出',succeeded:'已完成',failed:'处理失败',
  interrupted:'已中断',blocked:'下游阻塞',cancelled:'已取消',reused:'沿用已有结果',finished:'本轮结束',
}
export function eventName(type:string,t:Text){
  return Object.hasOwn(events,type)?t(events[type as keyof typeof events]):type
}

// These are the fixed headers emitted by History.list and History.query.
// The text after the workflow ID in the batch picker belongs to the user.
export function historyLabel(label:string,t:Text,listing=false){
  let match=/^批次 ([a-f0-9]{8}) \/ ([a-f0-9]{8})$/.exec(label)
  if(match)return t('批次 {0} / {1}',match.slice(1))
  match=/^流程 ([a-f0-9]{8}) · (.+)$/.exec(label)
  if(match){
    const round=!listing&&/^第 (\d+) 轮$/.exec(match[2])
    return round?t('流程 {0} · 第 {1} 轮',[match[1],round[1]]):t('流程 {0} · {1}',match.slice(1))
  }
  match=/^环境维护 · (\d{4}-\d{2}-\d{2})$/.exec(label)
  if(match)return t('环境维护 · {0}',[match[1]])
  match=/^配置-([a-f0-9]{8}) · ([^·]+?)( · .+)?$/.exec(label)
  if(match)return t('配置-{0} · {1}',[match[1],t(match[2])+(match[3]??'')])
  match=/^([a-f0-9-]+) · 首行不可用 · ([\s\S]+)$/.exec(label)
  if(match)return t('{0} · 首行不可用 · {1}',[match[1],engineText(match[2],t)])
  return label
}

function eventTitle(type:string,p:Record<string,unknown>,original:string,t:Text){
  const label=typeof p.node_label==='string'?p.node_label:''
  const title=(label?nodeTitle(label,t)+' · ':'')+eventName(type,t)
  const warnings=Array.isArray(p.warnings)?p.warnings.filter(Boolean).map(String):[]
  let hint=''
  if(p.log_error||p.reason||p.message){
    // Keep extra OS advice added by the history reader, without translating an embedded path twice.
    const prefix=(label?label+' · ':'')+events[type as keyof typeof events]+' · '
    const suffix=warnings.length?'；'+warnings.join('；'):''
    const raw=original.startsWith(prefix)?original.slice(prefix.length):String(p.log_error||p.reason||p.message)
    hint=engineText(suffix&&raw.endsWith(suffix)?raw.slice(0,-suffix.length):raw,t)
  }else if(p.detail)hint=stepSummary(String(p.detail),t)
  else if(p.name||p.path||p.target)hint=String(p.name||p.path||p.target)
  else if(p.source)hint=type==='running'?workflowInput(String(p.source),t):String(p.source)
  else if(!warnings.length&&p.status){
    const status=String(p.status)
    hint=status==='completed'?t('已完成'):status==='cancelled'?t('已取消'):status==='failed'?t('失败'):status
  }
  return [title,hint,...warnings.map(w=>engineText(w,t))].filter(Boolean).join(' · ')+elapsedSuffix(p)
}

export function historyRow(row:HistoryRecord,t:Text):HistoryRow{
  const job=historyLabel(row.job,t)
  let text=row.text,detail=row.detail
  try{
    // This is the engine's already redacted JSON, including events from older versions.
    const data:unknown=JSON.parse(row.detail)
    if(isFields(data)){
      let translated:Record<string,unknown>|undefined
      if(isFields(data.payload)&&typeof data.type==='string'&&Object.hasOwn(events,data.type)){
        text=eventTitle(data.type,data.payload,row.text,t)
        translated={...data,payload:eventFields(data.payload,t)}
      }else if(typeof data.message==='string'){
        text=engineText(row.text,t)
        translated={...data,message:engineText(data.message,t)}
      }
      if(translated&&JSON.stringify(data)!==JSON.stringify(translated)){
        detail=JSON.stringify(translated,null,2)
      }
    }
  }catch{
    // An unreadable journal line is represented by a localized notice and a byte offset.
    text=engineText(row.text,t)
    detail=engineText(row.detail,t)
  }
  return {...row,job:safeText(job),text:safeText(text),detail:safeText(detail),
    ...(detail===row.detail?{}:{original:safeText(row.detail)})}
}

// The same path may occur as a title, or only as an escaped value inside JSON.
export function logSearch(term?:string){
  const value=term?.trim().toLowerCase()
  if(!value)return
  const escaped=JSON.stringify(value).slice(1,-1)
  return (field:string)=>{
    const haystack=field.toLowerCase()
    return haystack.includes(value)||(escaped!==value&&haystack.includes(escaped))
  }
}

// The engine filters area, batch, node and level and advances a bounded byte cursor.
// Apply free text to BOTH versions of each page so English and custom translations are searchable.
export function historyPage(page:Responses['history.query'],term:string|undefined,t:Text){
  const match=logSearch(term)
  const rows:HistoryRow[]=[]
  for(const raw of page.rows){
    const row=historyRow(raw,t)
    if(!match||[raw.job,raw.text,raw.detail,row.job,row.text,row.detail,levels[row.level],t(levels[row.level])].some(match))rows.push(row)
  }
  return {rows,cursor:page.cursor}
}

// A localized search can match only some rows in each engine page. Save the start
// cursor and offset into that page so Back and Next never skip a match or reread it twice.
export type HistoryPosition={cursor:string,skip:number}
type ReadPage=(cursor:string)=>Promise<Responses['history.query']|undefined>
export async function readHistoryPage(read:ReadPage,start:HistoryPosition,term:string|undefined,t:Text){
  let {cursor,skip}=start
  const rows:HistoryRow[]=[]
  let chars=0
  while(true){
    const raw=await read(cursor)
    if(!raw)return // superseded by a filter or language change
    if(raw.cursor===cursor)throw Error(t('日志分页异常'))
    const page=historyPage(raw,term,t)
    for(let i=skip;i<page.rows.length;i++){
      const row=page.rows[i]
      // Keep a bounded page even for a search through many large engine records.
      const size=row.text.length+row.detail.length+(row.original?.length??0)
      if(rows.length&&(rows.length>=100||chars+size>2_200_000))
        return {rows,next:{cursor,skip:i}}
      rows.push(row)
      chars+=size
    }
    const next=page.cursor?{cursor:page.cursor,skip:0}:null
    // An exact page of hits can be followed by any number of nonmatching pages.
    // Offer Next for a search only after finding one more match.
    if(!next||(!term&&rows.length))return {rows,next}
    cursor=next.cursor
    skip=0
  }
}
