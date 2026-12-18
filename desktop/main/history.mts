import {app,dialog,type BrowserWindow} from 'electron'
import {randomUUID} from 'node:crypto'
import {dirname,extname,join} from 'node:path'
import {open,rename,unlink,lstat} from 'node:fs/promises'
import type {EngineClient} from './engine-client.mts'
import type {Requests} from '../../contracts/requests.mts'

async function version(path:string){
 try{
  const file=await lstat(path,{bigint:true})
  if(!file.isFile())throw Error('请另选一个普通文件')
  return [file.dev,file.ino,file.size,file.mtimeNs,file.ctimeNs].join('-')
 }catch(error){
  if((error as NodeJS.ErrnoException).code==='ENOENT')return null
  throw error
 }
}

// 逐页写入，渲染进程只持有当前可见页。保存对话框负责选择目标。
export async function exportHistory(win:BrowserWindow,client:EngineClient,query:Requests['history.query']){
 const {canceled,filePath}=await dialog.showSaveDialog(win,{title:'导出筛选结果',
   defaultPath:join(app.getPath('desktop'),'PixelFlow-history.txt'),filters:[{name:'日志文本',extensions:['txt']}]})
 if(canceled||!filePath)return null
 if(extname(filePath).toLowerCase()!=='.txt')throw Error('请保留 .txt 后缀')
 const before=await version(filePath)
 const tmp=join(dirname(filePath),'.pf-log-'+randomUUID()+'.tmp')
 const handle=await open(tmp,'wx')
 try{
   let cursor:string|null=null, count=0
   do{
     const result:import('../../contracts/responses.mts').Responses['history.query']=await client.request(
        'history.query',{...query,cursor:cursor??undefined,limit:100})
     if(result.rows.length)await handle.writeFile(result.rows.map(row=>[
       row.time,row.job,row.text,'\n'+row.detail+'\n\n'].join(' ')).join(''),'utf-8')
     count+=result.rows.length
     if(cursor&&cursor===result.cursor)throw Error('日志分页异常，请稍后重试')
     cursor=result.cursor
   }while(cursor)
   if(!count)throw Error('当前筛选没有日志')
   await handle.sync()
   await handle.close()
   if(await version(filePath)!==before)throw Error('目标已修改，请重新选择导出文件')
   await rename(tmp,filePath)
   return count
 }finally{
   await handle.close().catch(()=>{})
   await unlink(tmp).catch(()=>{})
 }
}
