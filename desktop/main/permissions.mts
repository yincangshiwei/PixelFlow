import type {BrowserWindow} from 'electron'
import {dirname,isAbsolute,normalize} from 'node:path'
import {lstat,realpath} from 'node:fs/promises'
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
  private readonly folders=new Map<string,string>()
  registerFolder(path:string){
    this.folders.set(pathKey(path).replace(/[\\/]$/,''),normalize(path))
  }
  registerSource(path:string,relative?:string|null){
    // 引擎返回的相对路径包含文件名。单独导入只登记所在目录，不开放上级目录。
    let dir=dirname(path)
    this.registerFolder(dir)
    if(!relative)return
    for(const part of relative.split('/').slice(0,-1).reverse()){
      const parent=dirname(dir)
      if(!part||parent===dir||dir.slice(parent.length).replace(/^[\\/]/,'')!==part)break
      this.registerFolder(parent)
      dir=parent
    }
  }
  async requireFolder(path:string){
    const key=pathKey(path).replace(/[\\/]$/,'')
    const known=this.folders.get(key)
    if(!known)throw Error(t('未登记的文件'))
    // 从登记到点击之间，用户可能在外部移动了目录或用目录联接替换了某一级。
    const stat=await lstat(known)
    if(!stat.isDirectory()||stat.isSymbolicLink()||pathKey(await realpath(known)).replace(/[\\/]$/,'')!==key)
      throw Error(t('目录不可用或已重定向 {0}',[known]))
    return known
  }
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
    const {ask}=await import('./confirm.mts')
    for(let i=0;i<missing.length;i+=10){
      if(!await ask(win,t('允许 PixelFlow 在本次会话中{0}？',[t(titles[purpose])]),
        missing.slice(i,i+10).join('\n'),t('允许')))return false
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
    if(n.kind==='rename'&&String(n.params.template).includes('{excel}')&&n.params.excel_file)
      assets.add(n.params.excel_file)
    for(const path of externalFiles(n.params))assets.add(path)
  }
  return {workflow:[...directories],assets:[...assets],output:[...output]}
}
