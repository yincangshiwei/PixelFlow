import type {BrowserWindow} from 'electron'
import type {Requests} from '../../contracts/requests.mts'
import type {FileToolResult,FileToolRow} from '../../contracts/responses.mts'
import type {FileToolRequest} from '../host.mts'
import type {EngineClient} from './engine-client.mts'
import {ask} from './confirm.mts'
import {t} from './native-i18n.mts'
import {pathKey,type Grants} from './permissions.mts'

type Plan={id:string,tool:Requests['files.analyze']['tool'],rows:FileToolRow[],policy?:Requests['files.analyze']['policy'],inPlace:boolean}
const actions={rename:'高级批量重命名',archive:'分类归档',info:'导出 Excel',dedupe:'图片查重',check:'图片质检'}

export function fileTools(win:BrowserWindow,engine:EngineClient,grants:Grants,
                          blocked:(id:string)=>boolean,closing:()=>boolean,progress:(data:unknown)=>void,
                          completed:(title:string,result?:FileToolResult)=>void){
  let job:string|undefined,plan:Plan|undefined,undo:Plan|undefined
  let stopping=false
  async function cancel(){
    stopping=true
    if(job)await engine.request('files.cancel',{job_id:job})
  }
  async function read(receipt:{job_id:string},analyzing=false):Promise<FileToolResult>{
    job=receipt.job_id
    if(stopping||closing())await cancel()
    const rows:FileToolRow[]=[]
    let offset=0
    for(;;){
      const page=await engine.request('files.status',{job_id:job,offset})
      if(page.running){
        progress({done:page.done,total:page.total})
        await new Promise(resolve=>setTimeout(resolve,100))
        continue
      }
      if(analyzing&&(stopping||closing()))return {rows:[],cancelled:true}
      rows.push(...page.rows)
      if(!page.next_offset)return {...page,rows}
      offset=page.next_offset
    }
  }
  async function analyze({action,...p}:Extract<FileToolRequest,{action:'analyze'}>){
    plan=undefined
    const {excel_file,in_place}=p.options
    const inPlace=p.tool==='rename'&&in_place===true
    const writes=!inPlace&&['rename','archive','info'].includes(p.tool)
    const policy=p.policy
    if('destination' in p.options||'in_place' in p.options&&!inPlace||writes!==!!policy)
      throw Error(t('输出设置选项无效'))
    if(policy){
      if(policy.file_overwrite||policy.mode==='overwrite'||policy.mode==='copy'&&(p.tool==='info'||policy.root_dir))
        throw Error(t('输出设置选项无效'))
      if(policy.mode!=='copy'){
        if(!policy.root_dir)throw Error(t('请填写输出目录'))
        if(!await grants.authorize(win,[policy.root_dir],'output'))return null
      }
    }
    if(p.tool==='rename'&&typeof excel_file==='string'&&excel_file&&String(p.options.template).includes('{excel}')
        &&!await grants.authorize(win,[excel_file],'assets'))return null
    if(closing()||stopping)return null
    const result=await read(await engine.request('files.analyze',p),true)
    if(result.plan_id)plan={id:result.plan_id,tool:p.tool,rows:result.rows,inPlace,policy}
    return result
  }
  async function run(request:FileToolRequest){
    stopping=false
    try{
      if(request.action==='analyze')return await analyze(request)
      const reverting=request.action==='undo'
      const task=reverting?undo:plan
      if(!task||task.id!==(reverting?request.undo_id:request.plan_id))throw Error(t('清单已过期，请重新核对'))
      const rows=task.rows
      if(task.tool!=='info'&&rows.some(row=>row.error))throw Error(t('请先处理预览中的错误'))
      if(!rows.length)throw Error(t('没有可写入的项目'))
      const sourceCopy=task.policy?.mode==='copy'
      if(task.inPlace||sourceCopy){
        for(const row of rows){
          grants.require((reverting?row.path:row.source)!,'assets')
          if(task.inPlace&&blocked(row.entry_id))throw Error(t('请先保存或放弃未保存的单图编辑，再修改原文件。'))
        }
      }else grants.require(task.policy!.root_dir!,'output')
      const title=t(reverting?'撤销原地改名':task.inPlace?'重命名原文件':actions[task.tool])
      const sample=rows.slice(0,8).map(row=>reverting?row.path+' → '+row.source:
        task.tool==='info'?row.path:row.source+' → '+row.path)
      const note=task.inPlace?t('将直接修改磁盘上的文件名。'):sourceCopy?t('原图目录 · 副本'):rows[0].report_path??task.policy?.root_dir
      if(!await ask(win,t('{0} · {1} 项',[title,rows.length]),[note,...sample,...(rows.length>8?['…']:[])].join('\n'),title)
          ||closing()||stopping)return null
      plan=undefined
      let result:FileToolResult
      try{
        result=await read(reverting?await engine.request('files.undo',{undo_id:task.id}):
          await engine.request('files.execute',{plan_id:task.id}))
      }catch(error){
        completed(title)
        throw error
      }
      if(result.output)grants.revealable.add(pathKey(result.output))
      const changed=result.rows.filter(row=>row.change)
      if(changed.length||reverting){
        const pending=new Set(result.rows.filter(r=>!r.change).map(r=>r.entry_id))
        undo=result.undo_id?{...task,id:result.undo_id,rows:reverting?rows.filter(r=>pending.has(r.entry_id)):changed}:undefined
      }
      for(const {path,change,done} of result.rows){
        if(done)grants.revealable.add(pathKey(path))
        if(change){
          grants.grant(change.path,'assets')
          grants.registerSource(change.path,change.relative_path)
        }
      }
      completed(title,result)
      return result
    }finally{job=undefined}
  }
  function forget(ids?:string[]){
    plan=undefined
    if(!ids){undo=undefined;return}
    if(!undo)return
    const removed=new Set(ids)
    undo.rows=undo.rows.filter(r=>!removed.has(r.entry_id))
    if(!undo.rows.length)undo=undefined
  }
  return {run,cancel,forget}
}
