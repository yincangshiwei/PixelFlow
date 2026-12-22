import type {FileToolResult,JobEvent,WorkflowEvent} from '../../contracts/responses.mts'
import {catalog,type Feature} from '../renderer/domain/catalog.ts'
import {t} from './native-i18n.mts'
import type {MessageTone} from '../windows.mts'

/** 只消费引擎实时终态。系统通知只展示工具名和计数，不展示文件路径或错误原文。 */
export function taskCompletions(notify:(message:string,detail:string,tone:MessageTone)=>void){
  const seen=new Set<string>()
  function first(id:string){
    if(seen.has(id))return false
    seen.add(id)
    if(seen.size>50)seen.delete(seen.values().next().value!)
    return true
  }
  function show(name:string,status:unknown,detail:string,partial=false){
    const state=status==='completed'?'已完成':status==='cancelled'?'已取消':partial?'有失败项':'运行失败'
    notify(t('{0} · {1}',[name,t(state)]),detail,status==='completed'?'success':status==='cancelled'?'info':'error')
  }
  function counts(success:number,failed:number,unfinished:number){
    return t('本轮成功 {0}，失败 {1}，未完成 {2}',[success,failed,unfinished])
  }
  return {
    batch(event:JobEvent){
      if(event.type!=='finished'||!first('job:'+event.session_id+':'+event.job_id))return
      const name=catalog[event.feature_id as Feature]?.name??'批次'
      const {success,failed,unfinished}=event.payload.round as Record<string,number>
      show(t(name),event.payload.status,counts(success,failed,unfinished),success>0&&failed>0)
    },
    workflow(event:WorkflowEvent){
      if(event.type!=='finished'||!first('flow:'+event.run_id+':'+event.attempt))return
      show(t('工作流'),event.payload.status,t('已写出 {0} 个文件',[event.payload.count]))
    },
    files(name:string,result?:FileToolResult){
      if(!result){show(name,'failed',t('请在处理日志中查看详情。'));return}
      if(result.output){show(name,'completed',t('已写出 {0} 个文件',[1]));return}
      const success=result.rows.filter(row=>row.done).length
      const failed=result.rows.filter(row=>row.error&&!row.done).length
      const unfinished=result.rows.length-success-failed
      show(name,result.cancelled?'cancelled':failed||unfinished?'failed':'completed',
        counts(success,failed,unfinished),success>0&&failed>0)
    },
  }
}
