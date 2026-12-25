import {app,clipboard,dialog,shell,type BrowserWindow} from 'electron'
import {mkdir,stat,writeFile} from 'node:fs/promises'
import {join,isAbsolute,normalize,extname} from 'node:path'
import {fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'
import {containerFormats,imageFormats} from '../renderer/domain/importFormats.ts'
import type {ImportResult,Pick} from '../host.mts'
import {t} from './native-i18n.mts'

export async function choose(win:BrowserWindow,kind:Pick){
  const dir=kind==='folders'
  const reply=await dialog.showOpenDialog(win,{
    title:t(dir?'递归添加文件夹':'添加图片、相机 RAW 或文档'),
    defaultPath:app.getPath('desktop'),
    properties:[dir?'openDirectory':'openFile','multiSelections'],
    filters:dir?[]:[{name:t('图片和文档'),extensions:[...imageFormats,...containerFormats]},{name:t('全部文件'),extensions:['*']}],
  })
  return reply.canceled?[]:reply.filePaths
}

const drivePath=(path:string)=>/^[a-z]:[\\/]/i.test(path)&&!path.slice(2).includes(':')

// 只读取直接拖入的快捷方式，不启动目标或执行参数。目录内的条目仍由引擎扫描。
export async function resolveDroppedShortcuts(dropped:string[]){
  const paths:string[]=[]
  const skipped:ImportResult['skipped']=[]
  for(const path of dropped){
    if(extname(path).toLowerCase()!=='.lnk'){
      paths.push(path)
      continue
    }
    let target:string
    try{
      if((await stat(path)).isDirectory()){
        paths.push(path)
        continue
      }
      target=shell.readShortcutLink(path).target
    }catch{
      skipped.push({path,reason:'无法读取快捷方式'})
      continue
    }
    if(!drivePath(target)){
      skipped.push({path,reason:'快捷方式目标须为带盘符的绝对路径'})
      continue
    }
    const info=await stat(target).catch(()=>null)
    if(!info)skipped.push({path,reason:'快捷方式目标不存在或无法访问'})
    else if(info.isDirectory()||(info.isFile()&&imageFormats.has(extname(target).slice(1).toLowerCase())))paths.push(target)
    else skipped.push({path,reason:'快捷方式目标须为文件夹或支持的图片'})
  }
  return {paths,skipped}
}

export function pastedPaths(text:string){
  const paths=new Set<string>()
  if(text.length>1024*1024)return []
  for(let line of text.split(/[\r\n]/)){
    line=line.trim().replace(/^(['"])(.*)\1$/,'$2')
    if(/^file:/i.test(line)){
      try{line=fileURLToPath(line)}catch{continue}
    }
    if(!line||line.includes('\0')||/^[\\/]{2}/.test(line)||!isAbsolute(line))continue
    if(process.platform==='win32'&&!drivePath(line))continue
    paths.add(normalize(line))
  }
  return [...paths]
}

export async function* paste(data:string,files:string[]){
  // 优先使用可信粘贴事件带来的文件。前一项没有可用素材才读下一种类型。
  if(files.length)yield files
  const items=await clipboard.read().catch(()=>[])
  for(const type of ['text/uri-list','image/png','text/html'] as const){
    for(const item of items){
      if(!item.types.includes(type))continue
      const content=await item.getType(type).catch(()=>null)
      if(!content||!content.size||content.size>64*1024*1024)continue
      if(type==='text/uri-list'){
        const paths=pastedPaths(await content.text())
        if(paths.length)yield paths
        continue
      }
      const bytes=Buffer.from(await content.arrayBuffer())
      const dir=join(data,'cache','clipboard')
      await mkdir(dir,{recursive:true})
      const file=join(dir,createHash('sha256').update(bytes).digest('hex')+(type==='image/png'?'.png':'.html'))
      try{await writeFile(file,bytes,{flag:'wx'})}catch(e){if((e as NodeJS.ErrnoException).code!=='EEXIST')continue}
      yield [file]
    }
  }
  const paths=pastedPaths(await clipboard.readText().catch(()=>''))
  if(paths.length)yield paths
}

export async function saveText(win:BrowserWindow,name:string,text:string){
  const ext=extname(name).toLowerCase()
  if(!['.json','.txt','.log','.md'].includes(ext)||/[\\/:\0]/.test(name)
      ||typeof text!=='string'||Buffer.byteLength(text)>32*1024*1024)throw Error(t('导出名称或内容不支持'))
  const dest=await dialog.showSaveDialog(win,{title:t('另存为'),defaultPath:join(app.getPath('desktop'),name),
    filters:[{name:t('导出文件'),extensions:[ext.slice(1)]}]})
  if(dest.canceled||!dest.filePath)return false
  if(extname(dest.filePath).toLowerCase()!==ext)throw Error(t('请保留扩展名 {0}',[ext]))
  await writeFile(dest.filePath,text,'utf8')
  return true
}
