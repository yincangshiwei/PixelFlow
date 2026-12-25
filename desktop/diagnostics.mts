// 仅用于展示与日志。凭据不得跟随错误进入对话框、剪贴板或导出的记录。
const secret=/(\b(?:[a-z0-9_-]{0,96}?(?:token|password|passwd|api[_-]?key|secret|credential|signature)|sig|key|auth|auth_key|access_key_id|awsaccesskeyid|ossaccesskeyid|authorization|proxy-authorization|cookie|set-cookie)["']?[ \t]*[:=][ \t]*)(?:"(?:\\[^\r\n]|[^"\\\r\n])*"?|'(?:\\[^\r\n]|[^'\\\r\n])*'?|(?:(?:basic|bearer)[ \t]+)?[^\s&"'<>;,}\]]+)/gi
export function safeText(value:string){
  return value
    .replace(/data:[\w.+/-]+(?:;[\w.=-]+)*;base64,[a-z0-9+/=_-]+/gi,'[inline data omitted]')
    .replace(/(\b[a-z][a-z0-9+.-]{0,31}:\/\/)[^/\s?#]+@/gi,'$1***@')
    .replace(/(\b(?:set-)?cookie[ \t]*:[ \t]*)[^\r\n]+/gi,'$1***')
    .replace(secret,(match:string,prefix:string)=>{
      const first=match[prefix.length]
      const quote=first==='"'||first==="'"?first:''
      return prefix+quote+'***'+quote
    })
    .replace(/\b(Bearer\s+)[\w.~+/=-]+/gi,'$1***')
    .replace(/\b(?:hf_|gh[pousr]_|github_pat_)[a-zA-Z0-9_]{12,}/g,'***')
}

export function errorStack(error:unknown){
  try{return error instanceof Error&&error.stack?error.stack:String(error)}
  catch{return '[unavailable error]'}
}

export function describeError(error:unknown,location=''){
  const e=error as NodeJS.ErrnoException|undefined
  const text=safeText(String(e?.message??error))
  const path=e?.path||location
  const code=e?.code||''
  let hint=''
  if(code==='EACCES'||code==='EPERM'||code==='EROFS'||/\bWinError (5|19|1314)\b|\bErrno (1|13|30)\b/.test(text))
    hint='访问被拒绝。请检查当前账号的读写权限和目录保护设置，或改用有权限的目录。'
  else if(code==='EBUSY'||/\bWinError (32|33)\b/.test(text))
    hint='文件正在被占用。请关闭打开该文件的程序或其他安装进程，再重试。'
  else if(code==='ENOSPC'||/\bWinError (112|39)\b|\bErrno 28\b/.test(text))
    hint='磁盘空间不足。请清理目标盘和临时目录所在磁盘的空间，再重试。'
  else if(code==='ENAMETOOLONG'||/\bWinError 206\b/.test(text))
    hint='路径过长。请缩短文件名或使用层级较少的目录，再重试。'
  else if(code==='ENOENT'||/\bWinError (2|3)\b|\bErrno 2\b/.test(text))hint='文件或目录不存在。请确认路径正确，文件未被移动或删除。'
  return [hint&&!text.includes(hint)?hint:'',path&&!text.includes(path)?'路径 '+safeText(path):'',
    /^[A-Z]+$/.test(code)&&!text.includes(code)?code:'',text].filter(Boolean).join('\n')
}
