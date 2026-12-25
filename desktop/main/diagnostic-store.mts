// 只操作工作区 logs 顶层的诊断文件。任务历史、恢复记录和维护事件另行管理。
import {randomUUID} from 'node:crypto'
import {closeSync,constants,fstatSync,fsyncSync,lstatSync,mkdirSync,openSync,realpathSync,renameSync,
  unlinkSync,writeFileSync,type Stats} from 'node:fs'
import {copyFile,link,open,unlink,type FileHandle} from 'node:fs/promises'
import {dirname,extname,isAbsolute,join,parse,relative} from 'node:path'
import {setImmediate} from 'node:timers/promises'
import {promisify} from 'node:util'
import {crc32,deflateRaw} from 'node:zlib'
import {safeText} from '../diagnostics.mts'

type Channel='desktop'|'renderer'|'crash'
type Level='INFO'|'WARN'|'ERROR'|'DEBUG'
const MiB=1024*1024
const backups={desktop:2,renderer:2,crash:2,app:4,debug:2,models:2,'maintenance-debug':4,'maintenance-trace':2}
const current=Object.keys(backups).map(channel=>channel+'.log')
// 先导出全部当前日志，再从新到旧处理各进程的轮转备份。
const archives=Array.from({length:Math.max(...Object.values(backups))},(_,i)=>
  Object.entries(backups).filter(([,n])=>i<n).map(([channel])=>channel+'.log.'+(i+1))).flat()
const regular=(s:Stats)=>s.isFile()&&s.nlink===1
const same=(a:Stats,b:Stats)=>regular(b)&&a.dev===b.dev&&a.ino===b.ino
const stat=(path:string)=>lstatSync(path,{throwIfNoEntry:false})
const badPath=()=>Error('Invalid diagnostic directory or file')
const fields=['product','version','platform','arch','osRelease','electron','node','chrome','packaged']
function versions(metadata:Record<string,string>){
  const result:Record<string,string>={}
  for(const key of fields){
    const value=metadata[key]
    if(typeof value==='string'&&value.length<=128&&!/[\\/:=\r\n]/.test(value))result[key]=safeText(value)
  }
  return result
}
function requireDirectory(directory:string){
  if(!isAbsolute(directory)||!stat(directory)?.isDirectory()||
    relative(directory,realpathSync.native(directory)))throw badPath()
}

// ZIP32，文件名全为固定的 ASCII 常量。逐个异步压缩和写入，内存中只保留目录与当前文件。
const compress=promisify(deflateRaw)
class Bundle{
  private offset=0
  private readonly directory:Buffer[]=[]
  async add(handle:FileHandle,name:string,data:Buffer){
    const compressed=await compress(data)
    const local=Buffer.alloc(30+name.length)
    local.writeUInt32LE(0x04034b50)
    local.writeUInt16LE(20,4)
    local.writeUInt16LE(8,8)
    const now=new Date()
    local.writeUInt16LE(now.getHours()<<11|now.getMinutes()<<5|now.getSeconds()>>1,10)
    local.writeUInt16LE((now.getFullYear()-1980)<<9|(now.getMonth()+1)<<5|now.getDate(),12)
    local.writeUInt32LE(crc32(data),14)
    local.writeUInt32LE(compressed.length,18)
    local.writeUInt32LE(data.length,22)
    local.writeUInt16LE(name.length,26)
    local.write(name,30,'ascii')
    const central=Buffer.alloc(46+name.length)
    central.writeUInt32LE(0x02014b50)
    central.writeUInt16LE(20,4)
    local.copy(central,6,4,30)
    central.writeUInt32LE(this.offset,42)
    central.write(name,46,'ascii')
    this.directory.push(central)
    await handle.writeFile(local)
    await handle.writeFile(compressed)
    this.offset+=local.length+compressed.length
  }
  async finish(handle:FileHandle){
    const entries=Buffer.concat(this.directory)
    const end=Buffer.alloc(22)
    end.writeUInt32LE(0x06054b50)
    end.writeUInt16LE(this.directory.length,8)
    end.writeUInt16LE(this.directory.length,10)
    end.writeUInt32LE(entries.length,12)
    end.writeUInt32LE(this.offset,16)
    await handle.writeFile(Buffer.concat([entries,end]))
  }
}

// 防止旧版本的日志带入凭据。按整行脱敏，分段让出主进程，过长的单行直接省略。
async function sanitize(input:Buffer,partial:boolean,limit:number){
  const pieces:Buffer[]=[]
  let from=partial?input.indexOf(10)+1:0
  if(partial&&!from)return {data:Buffer.alloc(0),partial}
  while(from<input.length){
    // 优先在 64 KiB 内的最后一个换行切块，避免超长单行连带丢弃相邻的正常记录。
    const chunk=input.subarray(from,from+64*1024)
    let to=from+chunk.length
    if(to<input.length){
      const newline=chunk.lastIndexOf(10)
      const cut=newline<0?input.indexOf(10,to):from+newline
      to=cut<0?input.length:cut+1
    }
    if(to-from>256*1024){
      partial=true
      pieces.push(Buffer.from('[oversized line omitted]\n'))
    }else pieces.push(Buffer.from(safeText(input.toString('utf8',from,to))))
    from=to
    await setImmediate()
  }
  // 编码纠错或凭据遮盖可能增加字节数，导出前再次限制体积。
  const data=Buffer.concat(pieces)
  if(data.length<=limit)return {data,partial}
  const cut=data.indexOf(10,data.length-limit-1)
  return {data:cut<0?Buffer.alloc(0):data.subarray(cut+1),partial:true}
}

export class DiagnosticStore{
  private readonly directory:string
  private readonly preference:string
  private detailed=false
  constructor(dataDir:string){
    this.directory=join(dataDir,'logs')
    this.preference=join(this.directory,'.verbose')
    try{
      this.check()
      const flag=stat(this.preference)
      this.detailed=!!flag&&regular(flag)&&flag.size===0
    }catch{/* 诊断目录异常不妨碍启动。 */}
  }
  private check(){
    if(!isAbsolute(this.directory))throw badPath()
    if(!stat(this.directory)){
      // 在创建目录前检查最近的已有祖先，避免在重定向目录中创建任何文件。
      let parent=dirname(this.directory)
      while(!stat(parent)&&parent!==dirname(parent))parent=dirname(parent)
      requireDirectory(parent)
      mkdirSync(this.directory,{recursive:true,mode:0o700})
    }
    requireDirectory(this.directory)
  }
  get verbose(){return this.detailed}
  setVerbose(value:boolean){
    if(typeof value!=='boolean')throw TypeError('Invalid diagnostic preference')
    this.check()
    const flag=stat(this.preference)
    if(flag&&(!regular(flag)||flag.size!==0))throw badPath()
    if(value&&!flag)writeFileSync(this.preference,'',{flag:'wx',mode:0o600})
    if(!value&&flag)unlinkSync(this.preference)
    this.detailed=value
  }
  write(file:Channel,level:Level,text:string){
    if(level==='DEBUG'&&!this.verbose)return
    if(file!=='desktop'&&file!=='renderer'&&file!=='crash')return
    try{
      this.check()
      const path=join(this.directory,file+'.log')
      const clean=text.length>256*1024?'[oversized diagnostic omitted]':safeText(text)
      const message=clean.length>65536?clean.slice(0,32768)+'\n[…]\n'+clean.slice(-32768):clean
      const line=Buffer.from(new Date().toISOString()+' '+level+' '+message+'\n')
      let previous=stat(path)
      if(previous&&!regular(previous))return
      if(previous&&previous.size+line.length>4*MiB){
        const first=stat(path+'.1'),last=stat(path+'.2')
        if(first&&!regular(first)||last&&!regular(last))return
        if(first)renameSync(path+'.1',path+'.2')
        renameSync(path,path+'.1')
        previous=undefined
      }
      const fd=openSync(path,previous?'a':'ax',0o600)
      try{
        const opened=fstatSync(fd)
        if(!regular(opened)||previous&&!same(previous,opened))return
        writeFileSync(fd,line)
        if(file==='crash')fsyncSync(fd)
      }finally{closeSync(fd)}
    }catch{/* 不递归记录日志系统自身的故障。 */}
  }
  archiveSnapshot(){
    this.check()
    const files=new Map<string,Stats>()
    for(const name of archives){
      const file=stat(join(this.directory,name))
      if(file&&regular(file))files.set(name,file)
    }
    return files
  }
  status(){
    const files=this.archiveSnapshot()
    let archiveBytes=0
    for(const file of files.values())archiveBytes+=file.size
    return {directory:this.directory,verbose:this.verbose,archives:files.size,archiveBytes}
  }
  clearArchives(confirmed=this.archiveSnapshot()){
    this.check()
    let count=0
    for(const name of archives){
      const before=confirmed.get(name)
      if(!before)continue
      const path=join(this.directory,name)
      const file=stat(path)
      // 等待用户确认时可能发生轮转，跳过新出现或已经替换的文件。
      if(file&&same(before,file)&&before.birthtimeMs===file.birthtimeMs&&before.mtimeMs===file.mtimeMs){
        unlinkSync(path)
        count++
      }
    }
    return count
  }
  async exportZip(destination:string,metadata:Record<string,string>){
    this.check()
    if(!isAbsolute(destination)||extname(destination).toLowerCase()!=='.zip')throw badPath()
    if(process.platform==='win32'&&destination.slice(parse(destination).root.length).includes(':'))throw badPath()
    requireDirectory(dirname(destination))
    if(stat(destination))throw Object.assign(Error('Destination exists'),{code:'EEXIST'})
    const temporary=join(dirname(destination),'.pf-diagnostics-'+randomUUID()+'.tmp')
    const output=await open(temporary,'wx',0o600)
    try{
      const bundle=new Bundle()
      const included:string[]=[],omitted:string[]=[],partial:string[]=[]
      let remaining=32*MiB
      for(const name of [...current,...archives]){
        this.check()
        const path=join(this.directory,name)
        const file=stat(path)
        if(!file)continue
        if(!regular(file)||!remaining){omitted.push(name);continue}
        const limit=Math.min(8*MiB,remaining)
        const size=Math.min(file.size,limit)
        const source=await open(path,'r').catch((e:NodeJS.ErrnoException)=>{
          if(e.code!=='ENOENT')throw e
        })
        if(!source){omitted.push(name);continue}
        const data=Buffer.alloc(size)
        try{
          if(!same(file,await source.stat())){omitted.push(name);continue}
          let read=0
          while(read<size){
            const {bytesRead}=await source.read(data,read,size-read,file.size-size+read)
            if(!bytesRead)break
            read+=bytesRead
          }
          if(read!==size){omitted.push(name);continue}
        }finally{await source.close()}
        const clean=await sanitize(data,size<file.size,limit)
        remaining-=Math.max(size,clean.data.length)
        if(clean.partial)partial.push(name)
        await bundle.add(output,name,clean.data)
        included.push(name)
      }
      const report={metadata:versions(metadata),createdAt:new Date().toISOString(),verbose:this.verbose,included,partial,omitted}
      await bundle.add(output,'summary.json',Buffer.from(JSON.stringify(report,null,2)))
      await bundle.finish(output)
      await output.sync()
      await output.close()
      // 发布时仍拒绝覆盖。对不支持硬链接的文件系统使用独占复制。
      try{await link(temporary,destination)}
      catch(error){
        if(!['EPERM','ENOTSUP','ENOSYS','EINVAL','EXDEV'].includes((error as NodeJS.ErrnoException).code||''))throw error
        await copyFile(temporary,destination,constants.COPYFILE_EXCL)
      }
      return included.length
    }finally{
      await output.close().catch(()=>{})
      await unlink(temporary).catch(()=>{})
    }
  }
}
