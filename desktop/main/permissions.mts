import type {BrowserWindow} from 'electron'
import {isAbsolute,normalize} from 'node:path'
import {HostIssueError,t} from './native-i18n.mts'
import {permissionTitles as titles} from '../host-issue.mts'

export type Purpose=keyof typeof titles

export function pathKey(path:string){
  if(typeof path!=='string'||!isAbsolute(path)||path.includes('\0')||path.split(/[\\/]/).includes('..'))
    throw Error(t('请指定有效绝对路径'))
  const name=normalize(path)
  return process.platform==='win32'?name.toLowerCase():name
}

export class Grants {
  readonly revealable = new Set<string>()
  private paths = new Map<Purpose, Set<string>>()
  grant(path:string,purpose:Purpose){
    const set=this.paths.get(purpose)??new Set()
    set.add(pathKey(path))
    this.paths.set(purpose,set)
  }
  has(path:string,purpose:Purpose){
    return this.paths.get(purpose)?.has(pathKey(path))??false
  }
  require(path:string,purpose:Purpose){
    if(!this.has(path,purpose))throw new HostIssueError({pfIssue:'permission',purpose})
  }
  async authorize(win:BrowserWindow,paths:string[],purpose:Purpose){
    if(!Object.hasOwn(titles,purpose)||!Array.isArray(paths)||!paths.length||paths.length>1024)throw Error(t('路径无效'))
    const missing=[...new Set(paths.filter(path=>!this.has(path,purpose)))]
    if(!missing.length)return true
    const {dialog}=await import('electron')
    for(let i=0;i<missing.length;i+=10){
      const {response}=await dialog.showMessageBox(win,{
        type:'question',message:t('允许 PixelFlow 在本次会话中{0}？',[t(titles[purpose])]),
        detail:missing.slice(i,i+10).join('\n'),buttons:[t('取消'),t('允许')],cancelId:0,defaultId:0,
      })
      if(response!==1)return false
    }
    missing.forEach(path=>this.grant(path,purpose))
    return true
  }
}

export function externalFiles(options:unknown):string[]{
  const paths=new Set<string>()
  function visit(value:unknown){
    if(value===null||typeof value!=='object')return
    const object=value as Record<string,unknown>
    if(object.visible===false||object.enabled===false)return
    for(const [key,item] of Object.entries(value)){
      // 草稿保留上次选择的文件，只有引擎本次实际会读取的资源才需要授权。
      if(key==='excel_path'&&object.sort_mode!=='excel_sort')continue
      if((key==='excelFile'||key==='excel_file')&&(object.source!=='excel'||object.type==='image'))continue
      if(key==='fields'&&object.clear_all===true)continue
      if(key==='asset'&&object.type==='text'||key==='fontFamily'&&object.type==='image')continue
      if(['fontFamily','asset'].includes(key)&&typeof item==='string'&&isAbsolute(item))paths.add(item)
      if(['asset_path','excelFile','excel_file','excel_path','font_path','fontPath','image_path'].includes(key)&&typeof item==='string'&&item)paths.add(item)
      else visit(item)
    }
  }
  visit(options)
  return [...paths]
}

/** 导入流程文件只读取 JSON。解析目录或外部素材之前分别取得授权。 */
export function workflowPaths(flow:Record<string,unknown>){
  const directories=new Set<string>(),assets=new Set<string>(),output=new Set<string>()
  if(!Array.isArray(flow.nodes)||!Array.isArray(flow.edges))throw Error(t('流程结构异常'))
  for(const n of flow.nodes){
    if(n.kind==='path'){
      const root=String(n.params.path).trim()
      const read=flow.edges.some(e=>e.from===n.id&&(e.input==='images'||e.input==='path'&&(flow.nodes as any[]).some(v=>v.id===e.to&&v.kind==='folder')))
      const write=flow.edges.some(e=>e.from===n.id&&e.input==='path'&&(flow.nodes as any[]).some(v=>v.id===e.to&&v.kind!=='folder'))
      if(read)directories.add(root)
      if(write)output.add(root)
    }else if((n.kind==='output'||n.output.enabled)&&!flow.edges.some(e=>e.to===n.id&&e.input==='path')
      &&(!n.output.options||n.output.options.mode==='custom'&&n.output.options.routing!=='replace')){
      output.add(String(n.output.path).trim())
    }
    for(const path of externalFiles(n.params))assets.add(path)
  }
  return {workflow:[...directories],assets:[...assets],output:[...output]}
}
