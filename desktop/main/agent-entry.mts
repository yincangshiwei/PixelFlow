import {createHash,randomUUID} from 'node:crypto'
import {existsSync,lstatSync,mkdirSync,readFileSync,readlinkSync,renameSync,statSync,symlinkSync,unlinkSync,writeFileSync} from 'node:fs'
import {dirname,isAbsolute,join,relative,resolve,toNamespacedPath} from 'node:path'

const key=(s:string)=>createHash('sha256').update(s).digest('hex').slice(0,24)
const same=(a:string,b:string)=>relative(toNamespacedPath(a),toNamespacedPath(b))===''

function read(file:string){
  const stat=lstatSync(file,{throwIfNoEntry:false})
  if(!stat)return ''
  if(!stat.isFile()||stat.size>65536)throw Error('Invalid Agent entry record')
  return readFileSync(file,'utf8')
}
function store(file:string,value:string){
  const temp=file+'.'+randomUUID()
  writeFileSync(temp,value,{flag:'wx',mode:0o600})
  try{renameSync(temp,file)}catch(e){unlinkSync(temp);throw e}
}

// 首次启用沿用原连接文件位置。工作区只带走不含凭据的标识，是否启用由当前系统账号决定。
function location(appData:string,profile:string){
  const base=join(appData,'PixelFlow','agent')
  const marker=join(profile,'.pixelflow-agent-'+key(appData))
  const legacy=key(profile)
  const locationFor=(id:string)=>({directory:join(base,id),marker,id})
  try{
    const saved=read(marker)
    if(/^[a-f0-9]{24}$/.test(saved)){
      // 已分离、尚未启用的副本仍使用同一个新标识。
      if(!lstatSync(join(base,saved),{throwIfNoEntry:false}))return locationFor(saved)
      const previous=read(join(base,saved,'workspace'))
      if(isAbsolute(previous)&&(same(previous,profile)||!lstatSync(previous,{throwIfNoEntry:false})))
        return locationFor(saved)
      // 副本即使从未开启接入也要分离标识，避免原件以后被移走时误恢复授权。
      if(previous){
        const id=key(randomUUID())
        store(marker,id)
        return locationFor(id)
      }
    }
    // 无归属记录的是旧版配置。已登记过而标识不匹配时，视为原路径上新建的工作区。
    return locationFor(lstatSync(join(base,legacy,'workspace'),{throwIfNoEntry:false})?key(randomUUID()):legacy)
  }catch{
    // 无法核实归属时不恢复任何授权，也不影响工作台启动。
    return locationFor(key(randomUUID()))
  }
}

// Windows 的目录联接不要求创建文件符号链接的特权。仅替换已登记且指向未被改动的别名。
function point(alias:string,target:string){
  const record=alias+'.target'
  const previous=read(record)
  const old=lstatSync(alias,{throwIfNoEntry:false})
  if(old){
    if(!old.isSymbolicLink()||!isAbsolute(previous)||!same(readlinkSync(alias),previous))
      throw Error('Agent entry is occupied')
    if(same(previous,target))return
  }
  const pending=alias+'.'+randomUUID()
  symlinkSync(target,pending,process.platform==='win32'?'junction':'dir')
  try{
    // Windows 不允许用 rename 直接替换目录联接。先移动旧入口，失败时原样还原。
    const backup=pending+'.old'
    if(old)renameSync(alias,backup)
    try{
      renameSync(pending,alias)
      try{store(record,target)}catch(e){unlinkSync(alias);throw e}
    }catch(e){if(old)renameSync(backup,alias);throw e}
    if(old)unlinkSync(backup)
  }finally{
    if(lstatSync(pending,{throwIfNoEntry:false})?.isSymbolicLink())unlinkSync(pending)
  }
}

export function agentEntry(appData:string,profile:string,command:string,source?:string){
  const {directory,marker,id}=location(appData,profile)
  const aliases=new Map<string,string>()
  function alias(name:string,folder:string,file:string){
    const dir=join(directory,name)
    aliases.set(dir,resolve(folder))
    return join(dir,relative(folder,file))
  }
  const bin=dirname(command)
  const env=existsSync(join(bin,'..','pyvenv.cfg'))?dirname(bin):bin
  const stableCommand=source?alias('python',env,command):alias('engine',bin,command)
  const stableArg=source?alias('source',dirname(source),source):'--agent'
  let stable=true
  return {
    directory,
    // 从已通过桌面启动检查的程序路径建立别名，不执行记录文件中的任何命令。
    activate(){
      mkdirSync(directory,{recursive:true,mode:0o700})
      if(lstatSync(directory).isSymbolicLink())throw Error('Invalid Agent connection directory')
      const owner=join(directory,'workspace')
      if(read(marker)!==id)store(marker,id)
      if(read(owner)!==profile)store(owner,profile)
      try{
        for(const [name,target] of aliases)point(name,target)
        stable=statSync(stableCommand).isFile()&&(!source||statSync(stableArg).isFile())
      }catch{
        // 不支持目录联接的文件系统仍可运行直连客户端，设置页提示重新复制配置。
        stable=false
      }
    },
    client(config:string){
      const args=[stable?stableArg:source??'--agent','--config',config]
      return {stable,command:stable?stableCommand:command,args}
    }
  }
}
