import {randomUUID} from 'node:crypto'
import {readFileSync,renameSync,rmSync,writeFileSync} from 'node:fs'
import {fileURLToPath} from 'node:url'

// 与发行包共用主版本.次版本.修订号和可选预发布标识。只更新项目自身的三处版本。
export function syncDesktopVersion(root,version){
  const match=/^(\d+)\.(\d+)\.(\d+)(?:-([a-z0-9]+(?:\.[a-z0-9]+)*))?$/.exec(version)
  const leadingZero=part=>/^0\d+$/.test(part)
  if(!match||match.slice(1,4).some(leadingZero)||match[4]?.split('.').some(leadingZero))
    throw Error('config.py 的 APP_VERSION 无效，请使用 2.0.0 或 2.0.0-rc.2 这样的版本号')

  // 两份文件都解析、校验完成后才落盘，依赖版本、缩进和换行风格保持不变。
  const changes=[]
  for(const name of ['package.json','package-lock.json']){
    const file=fileURLToPath(new URL('desktop/'+name,root))
    const source=readFileSync(file,'utf8')
    const data=JSON.parse(source)
    const entries=name==='package.json'?[data]:[data,data?.packages?.['']]
    if(entries.some(entry=>typeof entry?.version!=='string'))
      throw Error('请检查 desktop/'+name+' 的项目版本字段')
    if(entries.every(entry=>entry.version===version))continue
    for(const entry of entries)entry.version=version
    const indent=source.match(/\n([ \t]+)"/)?.[1]??''
    const newline=source.includes('\r\n')?'\r\n':'\n'
    const content=JSON.stringify(data,null,indent).replaceAll('\n',newline)+(source.endsWith('\n')?newline:'')
    changes.push({file,content,source})
  }
  if(!changes.length)return
  const pending=[]
  const written=[]
  try{
    for(const change of changes){
      const temp=change.file+'.'+randomUUID()+'.tmp'
      writeFileSync(temp,change.content,{flag:'wx'})
      pending.push({...change,temp})
    }
    for(const item of pending){
      renameSync(item.temp,item.file)
      written.push(item)
    }
  }catch(error){
    for(const item of written)writeFileSync(item.file,item.source)
    throw error
  }finally{
    for(const item of pending)rmSync(item.temp,{force:true})
  }
  console.log('已按 config.py 同步桌面项目版本 '+version)
}
