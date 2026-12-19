import {randomUUID} from 'node:crypto'
import {isAbsolute,relative,sep} from 'node:path'
import type {EngineClient} from './engine-client.mts'
import type {Flow} from '../renderer/domain/workflow.ts'
import type {AgentAction} from './agent-server.mts'
import {agentVersion,skillVersion,skillStatus,type AgentReply,type AgentRequest} from '../agent.mts'
import {t} from './native-i18n.mts'
import {pathKey,workflowPaths} from './permissions.mts'

type Host={
  engine:EngineClient, desktop:()=>string, send:(request:AgentRequest)=>void,
  confirm:(message:string,detail:string,button:string)=>Promise<boolean>,
  available:()=>boolean, busy:()=>boolean, launching:(value:boolean)=>void,
  protect:(paths:string[])=>void
}
type Args=Record<string,unknown>
type Prepared={name:string,outputs:string[],root:string,expires:number}
type Run={seq:number,status:string,committed:string[],issues:string[],nodes:Record<string,string>,
  warning_count:number,warnings:{node:string,source:string,message:string}[]}
const text=(value:unknown,max=240)=>{
  if(typeof value!=='string'||!value.trim()||value.length>max||/[\x00-\x1f\u202a-\u202e\u2066-\u2069]/.test(value))
    throw Error(t('参数无效'))
  return value.trim()
}
function local(value:unknown){
  const path=text(value,16384)
  pathKey(path)
  if(path!==value||/^[\\/]{2}/.test(path)||process.platform==='win32'&&!/^[a-z]:[\\/]/i.test(path))
    throw Error(t('请指定有效绝对路径'))
  return path
}
function inside(root:string,path:string){
  const rel=relative(root,path)
  if(isAbsolute(rel)||rel==='..'||rel.startsWith('..'+sep))throw Error(t('所有成品必须另存到指定输出目录内。'))
}

export class AgentWorkflows {
  private requests=new Map<string,(response:AgentReply)=>void>()
  private plans=new Map<string,Prepared>()
  private runs=new Map<string,Run>()
  private pending=false
  constructor(private host:Host){}
  reply(response:AgentReply){this.requests.get(response.id)?.(response)}
  clear(){
    this.plans.clear()
    this.runs.clear()
    for(const [id,resolve] of this.requests)resolve({id,error:'Agent disconnected'})
  }
  // 模板库由工作台维护，主进程只分发固定动作。每个回复仅能消费本次请求。
  private template(action:string,args:Args){
    return new Promise<Args>((resolve,reject)=>{
      const id=randomUUID()
      const timer=setTimeout(()=>{this.requests.delete(id);reject(Error('Template request timed out'))},15000)
      this.requests.set(id,reply=>{
        this.requests.delete(id)
        clearTimeout(timer)
        if(reply.error||!reply.result||typeof reply.result!=='object')reject(Error(reply.error||'Invalid template'))
        else resolve(reply.result as Args)
      })
      this.host.send({id,action,args,desktop:this.host.desktop()})
    })
  }
  async handle(action:AgentAction,args:Args,live:()=>void){
    const {engine,busy,protect,launching}=this.host
    const check=()=>{
      live()
      if(!this.host.available())throw Error(t('工作台正在退出'))
    }
    const approve=async(message:string,detail:string,button:string)=>{
      check()
      if(!await this.host.confirm(t(message),detail,button))throw Error(t('用户已取消'))
      check()
    }
    check()
    if(action==='capabilities'){
      if(args.skill_version!==undefined)text(args.skill_version,64)
      return {
        version:agentVersion,skill_version:skillVersion,workflow_version:2,workflow_only:true,
        ...(args.skill_version===undefined?{}:{skill_status:skillStatus(args.skill_version)}),
        ...await this.template(action,args)
      }
    }
    if(action==='list_templates'||action==='get_template')return this.template(action,args)
    if(this.pending)throw Error(t('请等待当前任务完成'))
    this.pending=true
    try{
      if(action==='save_template'){
        const name=text(args.name)
        if(args.group!==undefined&&args.group!=='')text(args.group,60)
        if(args.description!==undefined&&(typeof args.description!=='string'||args.description.length>1000||args.description.includes('\0')))
          throw Error(t('模板说明最多 1000 个字符，不能包含空字符。'))
        if(args.overwrite!==undefined&&typeof args.overwrite!=='boolean')throw Error(t('参数无效'))
        if(!args.flow||typeof args.flow!=='object'||Array.isArray(args.flow))throw Error(t('参数无效'))
        const {flow}=await this.template('prepare_workflow',{flow:{...args.flow,name}})
        const label=args.overwrite?'允许 Agent 保存或替换同名个人模板？':'允许 Agent 保存工作流模板？'
        await approve(label,[name,args.group,(flow as Flow).nodes.map(n=>n.kind).join(' · '),args.description].filter(Boolean).join('\n'),'保存模板')
        return this.template(action,{...args,flow})
      }
      if(action==='job_status'||action==='cancel_workflow'){
        const run_id=text(args.run_id)
        const run=this.runs.get(run_id)
        if(!run)throw Error(t('未找到本次接入的 Agent 任务。'))
        if(action==='cancel_workflow')return engine.request('workflow.cancel',{run_id,attempt:1})
        // 只报告引擎已经提交的成品。开始回执与首个事件可能在同一缓冲区内到达。
        while(run.status==='running'){
          const page=await engine.request('workflow.replay',{run_id,after_seq:run.seq,limit:300})
          for(const event of page.events){
            run.seq=event.seq
            if(event.attempt!==1)continue
            if(event.node_id&&['running','succeeded','failed','blocked','cancelled'].includes(event.type))
              run.nodes[event.node_id]=event.type
            if(event.type==='committed')run.committed.push(String(event.payload.path))
            if(event.payload.reason)run.issues.push(String(event.payload.reason))
            if(Array.isArray(event.payload.warnings)){
              run.warning_count+=event.payload.warnings.length
              for(const warning of event.payload.warnings){
                if(run.warnings.length>=100)break
                run.warnings.push({node:event.node_id??'',source:String(event.payload.source??'').slice(0,1024),
                  message:String(warning).slice(0,2048)})
              }
            }
            if(event.type==='finished')run.status=String(event.payload.status)
          }
          if(!page.more||!page.events.length)break
          check()
        }
        return {run_id,...run}
      }
      if(busy())throw Error(t('请等待当前任务完成'))
      if(action==='plan_workflow'){
        const root=local(args.output_dir)
        const flow=(await this.template('prepare_workflow',{flow:args.flow})).flow as Flow
        const hasSource=flow.nodes.some(n=>n.kind==='source')
        if(hasSource?(!Array.isArray(args.inputs)||!args.inputs.length):args.inputs!==undefined)
          throw Error(t('当前素材节点须提供非空 inputs，纯路径流程请省略 inputs。'))
        const inputs=Array.isArray(args.inputs)?args.inputs.map(local):undefined
        const paths=workflowPaths(flow)
        const read=[...new Set([...(inputs??[]),...paths.workflow.map(local),...paths.assets.map(local)])]
        if(!read.length)throw Error(t('请指定处理范围'))
        for(const path of paths.output)inside(root,local(path))
        for(const n of flow.nodes){
          if(!n.output.enabled&&n.kind!=='output')continue
          const o=n.output.options
          if(o&&(o.replace||o.routing==='replace'||o.mode==='copy'||o.mode==='overwrite'))
            throw Error(t('所有成品必须另存到指定输出目录内。'))
        }
        await approve('允许 Agent 为工作流读取以下素材和资源？',
          [text(flow.name),...read,t('输出目录')+' · '+root].join('\n'),'允许')
        if(busy())throw Error(t('请等待当前任务完成'))
        const result=await engine.request('workflow.agentPlan',{flow,inputs,output_dir:root})
        check()
        for(const path of result.outputs)inside(root,path)
        this.plans.set(result.plan_id,{name:flow.name,outputs:result.outputs,root,expires:Date.now()+600000})
        if(this.plans.size>4)this.plans.delete(this.plans.keys().next().value!)
        return result
      }
      if(action!=='run_workflow')throw Error('Unknown workflow action')
      const plan_id=text(args.plan_id)
      const plan=this.plans.get(plan_id)
      if(!plan||plan.expires<Date.now())throw Error(t('工作流清单已过期'))
      this.plans.delete(plan_id)
      await approve('允许 Agent 运行工作流并另存成品？',
        [plan.name,plan.root,t('共 {0} 个文件',[plan.outputs.length]),...plan.outputs.slice(0,10),
          ...(plan.outputs.length>10?['…']:[])].join('\n'),'运行流程')
      if(busy())throw Error(t('请等待当前任务完成'))
      protect(plan.outputs)
      launching(true)
      try{
        const job=await engine.request('workflow.agentStart',{plan_id})
        this.runs.set(job.run_id,{seq:0,status:'running',committed:[],issues:[],nodes:{},warning_count:0,warnings:[]})
        if(this.runs.size>50)this.runs.delete(this.runs.keys().next().value!)
        return job
      }finally{launching(false)}
    }finally{this.pending=false}
  }
}
