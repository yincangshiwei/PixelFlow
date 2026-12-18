import type {Requests} from '../../contracts/requests.mts'
import type {Job} from '../../contracts/responses.mts'
import type {EngineClient} from './engine-client.mts'

// 主进程负责跨协议帧拼接。缺页、换批或过期一律失败，不能按部分清单发起确认。
const pageSize=1024
type Client=Pick<EngineClient,'request'>

export async function readImport(engine:Client, params:Requests['import.add']|Requests['import.references']){
  const result='paths' in params
    ?await engine.request('import.add',{...params,page_size:pageSize})
    :await engine.request('import.references',{...params,page_size:pageSize})
  let cursor=result.cursor
  delete result.cursor
  while(cursor){
    const page=await engine.request('import.page',{cursor})
    if(!result.collection||page.collection?.id!==result.collection.id||
        page.collection.count!==result.collection.count||cursor===page.cursor)
      throw Error('素材集合已变化，请重新导入')
    result.entries.push(...page.entries)
    result.skipped.push(...page.skipped)
    if(page.references)(result.references??=[]).push(...page.references)
    cursor=page.cursor
  }
  return result
}

export async function readPlan(engine:Client, params:Requests['output.plan']){
  const plan=await engine.request('output.plan',{...params,page_size:pageSize})
  let cursor=plan.cursor
  delete plan.cursor
  while(cursor){
    const page=await engine.request('output.page',{cursor})
    if(page.plan_id!==plan.plan_id||page.confirm_required!==plan.confirm_required||
        !page.targets.length||page.cursor===cursor)throw Error('输出计划已变更，请重新核对')
    plan.targets.push(...page.targets)
    cursor=page.cursor
  }
  return plan
}

export async function readSnapshot(engine:Client,{session_id,job_id}:Job){
  const params={session_id,job_id,limit:pageSize}
  const plan=await engine.request('session.snapshot',params)
  let offset=plan.next_offset
  delete plan.next_offset
  while(offset!==undefined){
    if(offset!==plan.targets.length||!offset)throw Error('批次快照分页不连续')
    const page=await engine.request('session.snapshot',{...params,offset})
    if(page.plan_id!==plan.plan_id||page.confirm_required!==plan.confirm_required||!page.targets.length)
      throw Error('批次快照已变化，请重新读取')
    plan.targets.push(...page.targets)
    Object.assign(plan.states,page.states)
    offset=page.next_offset
  }
  return plan
}
