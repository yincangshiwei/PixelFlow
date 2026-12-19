import {existsSync,readFileSync,writeFileSync} from 'node:fs'

// 仅供源码启动和构建使用。外部配置由调用方维护，不在指定路径上创建文件。
export function ensureEditionsFile(root,override){
  if(override)return override
  const local=new URL('editions.local.json',root)
  if(existsSync(local))return local
  try{
    const sample=readFileSync(new URL('editions.example.json',root))
    // 同时启动多个构建时也只能创建新文件，已有内容一律保留。
    writeFileSync(local,sample,{flag:'wx',mode:0o600})
    console.log('已从 editions.example.json 创建 editions.local.json。企业信息请只填写在本地配置中。')
  }catch(error){
    // 标准版只使用 config.py，在只读目录中也可继续使用。
    if(error.code!=='EEXIST')console.warn('无法创建 editions.local.json，请检查 editions.example.json 和项目目录的写入权限。')
  }
  return local
}

// Only the selected public values go into the bundle. Never execute product configuration.
export function readProduct(root, edition='standard', override){
  const file=ensureEditionsFile(root,override)
  const config=readFileSync(new URL('config.py',root),'utf8')
  const read=key=>{
    const found=config.match(new RegExp('^APP_'+key+'\\s*=\\s*"([^"]+)"','m'))
    if(!found)throw Error('缺少应用信息 APP_'+key)
    return found[1]
  }
  // 配置只允许一个版本常量，避免读到表达式的前半段或被后续赋值覆盖。
  const versions=config.match(/^APP_VERSION[ \t]*=.*$/gm)??[]
  const VERSION=versions[0]?.match(/^APP_VERSION[ \t]*=[ \t]*(['"])([^'"]+)\1[ \t]*(?:#.*)?$/)?.[2]
  if(versions.length!==1||!VERSION)throw Error('请在 config.py 中用一行字符串设置唯一的 APP_VERSION')
  if(edition==='standard')return {
    NAME:read('NAME'),TITLE:read('TITLE'),COPYRIGHT:read('COPYRIGHT'),
    COPYRIGHT_URL:read('COPYRIGHT_URL'),VERSION,
  }
  if(!/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}$/.test(edition))throw Error('发行标识无效')
  let profiles
  try{
    profiles=JSON.parse(readFileSync(file,'utf8').replace(/^\uFEFF/,''))
  }catch{
    // JSON.parse 的原始报错可能带出企业信息。
    const source=override?'PF_EDITIONS_FILE 指定的文件':'editions.local.json'
    throw Error(`无法读取私有发行配置，请检查 ${source} 及其 JSON 格式`)
  }
  if(!profiles||Array.isArray(profiles)||!Object.hasOwn(profiles,edition))throw Error('未配置指定的发行标识，请参照 editions.example.json 在本地配置中添加对应条目')
  const data=profiles[edition]
  const keys=['APP_NAME','APP_TITLE','APP_COPYRIGHT','APP_COPYRIGHT_URL']
  if(!data||typeof data!=='object'||Array.isArray(data)||Object.keys(data).some(k=>!keys.includes(k)))
    throw Error('私有发行配置仅支持 '+keys.join('、'))
  function field(key){
    const value=data[key]
    if(typeof value!=='string'||!value.trim()||/[\x00-\x1f]/.test(value))throw Error('请检查私有发行配置 '+key)
    return value.trim()
  }
  const NAME=field('APP_NAME')
  if(!/^[A-Za-z][A-Za-z0-9]{0,38}$/.test(NAME)||/^(con|nul|prn|aux|com[1-9]|lpt[1-9])$/i.test(NAME))
    throw Error('APP_NAME 应为字母开头的 1–39 位英文或数字，不能使用 Windows 保留名')
  const COPYRIGHT_URL=field('APP_COPYRIGHT_URL')
  let url
  try{url=new URL(COPYRIGHT_URL)}catch{}
  if(!url||url.protocol!=='https:'||url.username||url.password||/\s/.test(COPYRIGHT_URL))
    throw Error('APP_COPYRIGHT_URL 应为不含凭据的 HTTPS 网址')
  return {NAME,VERSION,TITLE:Object.hasOwn(data,'APP_TITLE')?field('APP_TITLE'):NAME+' - '+read('DESCRIPTION'),
    COPYRIGHT:field('APP_COPYRIGHT'),COPYRIGHT_URL}
}
