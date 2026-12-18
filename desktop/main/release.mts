import {constants,createHash,verify} from 'node:crypto'
import {closeSync,openSync,readFileSync,readSync,statSync} from 'node:fs'
import {join} from 'node:path'

export type ReleaseTrust={
  id:string
  publicKey:string
  files:Record<string,string>
}

const prefix='PixelFlow-Release-v1\n'
const proof='release.origin'

function readLimited(path:string,limit:number){
  const entry=statSync(path)
  if(!entry.isFile()||entry.size>limit)throw Error('发行凭据大小异常')
  return readFileSync(path)
}

function checkFiles(root:string,files:Record<string,string>){
  const buffer=Buffer.allocUnsafe(1024*1024)
  for(const [name,expected] of Object.entries(files)){
    if(name.split('/').some(s=>!s||s==='.'||s==='..'||/[\\:]/.test(s)))throw Error('无效的发行文件名')
    const hash=createHash('sha256')
    const fd=openSync(join(root,name),'r')
    try{
      let count
      while((count=readSync(fd,buffer,0,buffer.length,null))>0)hash.update(buffer.subarray(0,count))
    }finally{closeSync(fd)}
    if(hash.digest('hex')!==expected)throw Error('发行文件校验失败 '+name)
  }
}

/** 编译时固定是否要求签名。删除签名不能把官方包切换成本地构建。 */
export function verifyInstallation(resources:string,trust:ReleaseTrust,product:{NAME:string,VERSION:string}){
  if(!trust.id){
    checkFiles(join(resources,'app'),trust.files)
    return
  }
  const root=join(resources,'..')
  const data=readLimited(join(root,proof),16*1024*1024)
  const signature=readLimited(join(root,proof+'.sig'),384)
  if(!verify('sha256',data,{key:trust.publicKey,padding:constants.RSA_PKCS1_PSS_PADDING,saltLength:32},signature))
    throw Error('作者签名无效')
  const text=data.toString('utf8')
  if(!text.startsWith(prefix))throw Error('无法识别发行凭据')
  const record=JSON.parse(text.slice(prefix.length))
  if(record.kind!=='application'||record.releaseId!==trust.id||
     record.product!==product.NAME||record.version!==product.VERSION)
    throw Error('发行编号、产品或版本不匹配')
  const required=[product.NAME+'.exe','resources/engine/pixelflow-engine.exe',
    'resources/app/package.json','resources/app/dist/main.mjs',
    ...Object.keys(trust.files).map(name=>'resources/app/'+name)]
  if(!required.every(name=>Object.hasOwn(record.files,name)))throw Error('发行清单不完整')
  checkFiles(root,record.files)
}
