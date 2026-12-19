import {shell,type BrowserWindow} from 'electron'
import {basename,join} from 'node:path'
import type {FileRequest,FileReply} from '../host.mts'
import type {EngineClient} from './engine-client.mts'
import {ask} from './confirm.mts'
import {t} from './native-i18n.mts'
import {pathKey,type Grants} from './permissions.mts'
import {describeError} from '../diagnostics.mts'

const headings={
  properties:'文件属性',copy:'复制文件',rename:'重命名原文件',move:'移动原文件',trash:'将原文件移至回收站',
}

/** 只允许操作当前导入的普通文件。请求中的原路径和版本由引擎按条目 ID 再次匹配。 */
export async function manageFiles(win:BrowserWindow,engine:EngineClient,grants:Grants,
                                  rows:FileRequest[],closing:()=>boolean,hasDraft:(id:string)=>boolean):Promise<FileReply|null>{
  const action=rows?.[0]?.action
  if(!Array.isArray(rows)||!Object.hasOwn(headings,action)||rows.some(row=>row.action!==action))
    throw Error(t('文件操作无效'))
  const names=rows.map(row=>{
    grants.require(row.path,'assets')
    if(!grants.revealable.has(pathKey(row.path)))throw Error(t('未登记的文件'))
    if(action==='trash'||action==='properties')return row.path
    if(!row.destination)throw Error(t('请选择目标位置'))
    pathKey(row.destination)
    return row.path+' → '+row.destination
  })
  if(action!=='properties'){
    const note=action==='trash'?t('仅删除清单中的原文件。回收失败会保留文件。'):
      t('将直接操作磁盘文件。重名时按清单设置避让或跳过，已有文件不会被替换。')
    const detail=note+'\n'+names.slice(0,12).join('\n')+(names.length>12?'\n'+t('另有 {0} 项',[names.length-12]):'')
    if(!await ask(win,t('{0} · {1} 项',[t(headings[action]),rows.length]),detail,t(headings[action])))return null
  }
  const reply:FileReply={rows:[]}
  const removed:string[]=[]
  for(const [index,row] of rows.entries()){
    try{
      if(closing())throw Error(t('工作台正在退出'))
      if(action!=='copy'&&action!=='properties'&&hasDraft(row.entry_id))
        throw Error(t('请先保存或放弃未保存的单图编辑，再修改原文件。'))
      const done=await engine.request('file.manage',row)
      if(action==='trash'){
        // 不使用 unlink 作为回退。只将系统已成功回收的条目移出集合。
        await shell.trashItem(done.path)
        removed.push(row.entry_id)
      }else if(action!=='properties'){
        grants.revealable.add(pathKey(done.path))
        if(action!=='copy'&&!done.warning){
          grants.grant(done.path,'assets')
          grants.registerSource(done.path,done.relative_path)
        }
        if(done.collection)reply.collection=done.collection
      }
      reply.rows.push({index,done})
    }catch(error){reply.rows.push({index,error:describeError(error,row.path)})}
  }
  if(removed.length)reply.collection=(await engine.request('import.remove',{entry_ids:removed})).collection
  return reply
}

export async function createFolder(win:BrowserWindow,engine:EngineClient,grants:Grants,parent:string,name:string){
  parent=await grants.requireFolder(parent)
  if(typeof name!=='string'||!name.trim()||basename(name)!==name||name==='.'||name==='..')
    throw Error(t('文件夹名称无效'))
  if(!await ask(win,t('新建文件夹'),join(parent,name),t('创建')))return null
  const {path}=await engine.request('file.mkdir',{parent,name})
  grants.grant(path,'output')
  grants.registerFolder(path)
  return path
}
