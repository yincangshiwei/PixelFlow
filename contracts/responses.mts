type Options = Record<string, unknown>
export type Job = {session_id: string, job_id: string}
export type JobEvent = Job & {
  feature_id: string
  seq: number
  time: string
  type: 'started' | 'processing' | 'interrupted' | 'failed' | 'succeeded' | 'finished'
  entry_id: string | null
  payload: Options
}

export type Target = {
  entry_id: string, source: string, order: number, path: string,
  inputs?: string[], sources?: string[], extra: string | null, format: string, overwrite: boolean, warnings: string[]
}
export type Feature = {
  feature_id: string, schema_version: number, name: string, input_kind: string,
  supports_resume: boolean, available: boolean, reason: string, defaults: Options | null
}
export type Entry = {
  source_version: string, origin?: string,
  entry_id: string, path: string, relative_path: string | null, source: string,
  display_name: string, content_hash: string
}
type Preset = {name: string, options: Options}
export type Collection = {id: string, count: number}
export type FileToolRow = {
  entry_id:string, path:string, report_path?:string, source?:string, error?:string, done?:boolean, cancelled?:boolean,
  change?:{path:string,source_version:string,relative_path?:string|null,collection:Collection}
}
export type FileToolResult = {
  rows:FileToolRow[], plan_id?:string, undo_id?:string, output?:string, cancelled?:boolean, next_offset?:number
}


export type Preview = {
  resource_id: string, expires_at: number, revision: number, width: number, height: number,
  motion?: {background:string, layers:Record<string,string>},
  pixel_width: number, pixel_height: number, format: string, details: Options, version: string
}
export type SessionInfo = Job & {
  feature_id: string, jobs: string[], interrupted: boolean, uncertain: string[],
  running: boolean, overwrite: boolean, counts: {total: number, success: number, failed: number, unfinished: number}
}



type MaintenanceRow={id:string,action:string,model:string,stage:string,seq:number,message:string,percent:number,status:'running'|'completed'|'cancelled'|'failed'}
export type Maintenance=MaintenanceRow & {events?:(MaintenanceRow & {time:string})[],log_error?:string}
export type RuntimeOptions={python:string,mirror:string,proxy:string,model:'ben3'|'ben2'|'rmbg2',device:'auto'|'cuda'|'cpu',ben3:string,ben2:string,rmbg2:string,enginePath:string,placeholder:boolean,skipGpu:boolean,batchAcceleration:'off'|'standard'|'high',mattingIdle:'10'|'30'|'hidden'|'off'}
export type ResidentModel={model:RuntimeOptions['model'],device:string}
export type HardwareSnapshot={
  cpu_name:string|null,cpu_physical_cores:number|null,cpu_logical_cores:number|null,
  memory_total_mib:number|null,os_name:string|null,os_version:string|null,
  gpus:Array<{name:string,driver_version:string|null,vram_mib:number|null}>
}
export type MemoryUsage={used:number,total:number}
export type ResourceSnapshot={cpu:number|null,memory:MemoryUsage|null,gpu:(MemoryUsage & {name:string})|null,session:ResidentModel|null}
export type ModelEnvironment={exists:boolean,ready:boolean,env_dir:string,python:string,default_dir:string,weight:string,torch:string,cuda:boolean,detail:string,packages:string[],install_specs:string[]}
export type RuntimeState={
  imagesr:{env_dir:string,default_dir:string,exists:boolean,ready:boolean,weights:boolean,detail:string,
           device:'cpu'|'cuda'|'',cuda:boolean,cpu:boolean,torch:string},
  settings:RuntimeOptions,root:string,platform:string,system:string,default_engine:string,torch_guide:string,
  models:Record<RuntimeOptions['model'],ModelEnvironment>,job:Maintenance|null,
  report:{
    torch_plan?:{display:string,gpu:string,index:string,blocked:boolean},
    pythons?:{path:string,version:string,is_64bit:boolean,major:number,minor:number}[],
    uv?:{path:string,version:string,found:boolean},git?:{path:string,version:string,found:boolean},
    vc?:{ok:boolean,display:string,applicable:boolean},gpu?:string,unknown_gpu?:boolean,diagnostics?:string,
    dlss?:{usable:boolean,ready:boolean,verified:boolean,detail:string,reasons:string[],warnings:string[],problems:string[],
      files:{name:string,label:string,license:string,exists:boolean,hash:string,reference:string,match:boolean|null,version:string}[]}
  }
}


export type MigrationReport={
 migration_id:string,root:string,backup:string,status:'completed'|'rolled_back'|'interrupted',time:string,
 entries:{file:string,feature_id:string,status:'imported'|'skipped'|'failed'|'saved',reason:string,name:string}[]
}


export type WorkflowJob={run_id:string,attempt:number}
export type WorkflowSummary=WorkflowJob&{name:string,time:string,status:'running'|'interrupted'|'failed'|'completed'|'cancelled',seq:number,concurrency:number}
export type WorkflowState=WorkflowSummary&{nodes:Record<string,'waiting'|'running'|'success'|'failed'|'cancelled'|'blocked'>,reasons:Record<string,string>,origins:Record<string,string>,peak:number}
export type WorkflowStep={id:string,label:string,detail:string,source:string,directory:string,outputs:string[],warnings:string[]}
export type WorkflowPlan={plan_id:string,concurrency:number,execution_key:string,steps:WorkflowStep[],outputs:string[],overwrites:string[]}
export type WorkflowEvent=WorkflowJob&{seq:number,node_id:string|null,time:string,type:'started'|'running'|'processing'|'processed'|'committing'|'committed'|'succeeded'|'failed'|'blocked'|'cancelled'|'finished'|'reused',payload:Record<string,unknown>}
export type HistoryRecord = {
  id:string, batch:string, time:string, level:'info'|'ok'|'warn'|'error', seq:number,
  job:string, text:string, detail:string, item:string|null, node:string|null
}
export interface Responses {
  'single.apply': {edit_id:string,format:string,width:number,height:number,warnings:string[]}
  'single.info': {source:string,format:string,allow_overwrite:boolean,target_version:string}
  'single.discard': {removed:number}
  'single.save': {path:string,version:string,overwritten:boolean}
  'file.manage': {path:string, source_version:string, relative_path?:string|null, size?:number, mtime?:number, readonly?:boolean, temporary?:boolean, warning?:string, collection?:Collection}
  'files.analyze': {job_id:string}
  'files.execute': {job_id:string}
  'files.undo': {job_id:string}
  'files.cancel': {cancelling:boolean}
  'files.status': {running:true,done:number,total:number}|({running:false}&FileToolResult)
  'file.mkdir': {path:string}
  'history.list': {batches:{id:string,time:string,label:string}[],more:boolean}
  'history.query': {rows:HistoryRecord[],cursor:string|null}
  'workflow.plan': WorkflowPlan
  'workflow.agentPlan': WorkflowPlan & {input_count:number, skipped:{path:string,reason:string}[], ignored_references:number}
  'workflow.agentStart': WorkflowJob
  'workflow.start': WorkflowJob
  'workflow.cancel': {cancelling:boolean}
  'workflow.retry': WorkflowJob
  'workflow.replay': {events:WorkflowEvent[],more:boolean}
  'workflow.snapshot': {flow:Record<string,unknown>,plan:WorkflowPlan,state:WorkflowState}
  'workflow.list': {runs:WorkflowSummary[],problems:string[]}
  'workflow.open': Preview
  'import.references': Responses['import.add']
  'import.page': Responses['import.add']
  'output.page': Responses['output.plan']
  'preset.peek': Preset
  'preset.validate': {options:Options}
  'preset.rename': {selected:string}
  'migration.import': MigrationReport
  'migration.latest': {report:MigrationReport|null}
  'migration.undo': MigrationReport
  'runtime.get': RuntimeState
  'runtime.matting': {session:ResidentModel|null,error:string}
  'runtime.monitor': ResourceSnapshot
  'runtime.visibility': {session:ResidentModel|null,hardware:HardwareSnapshot|null}
  'runtime.update': RuntimeState
  'runtime.start': Maintenance
  'runtime.cancel': {cancelling:boolean}
  'font.list': {families:string[]}
  'asset.info': {width:number,height:number,version:string}
  'metadata.read': {_load_note:string, _load_ok:boolean, fields?:Record<string,Record<string,unknown>>}
  'import.remove': {collection: Collection}
  'import.refresh': {versions: Record<string, string>}
  'preview.request': Preview
  'preview.cancel': {cancelling:boolean}
  'result.open': Preview
  'session.list': {sessions: SessionInfo[], problems: string[]}
  'session.snapshot': Omit<Responses['output.plan'],'cursor'> & {policy: import('./requests.mts').Policy, options: Options, states: Record<string,string>, next_offset?: number}
  'hello': {protocol_version: number, max_bytes: number}
  'feature.list': {features: Feature[]}
  'import.add': {entries: Entry[], skipped: {path: string, reason: string}[],collection?: Collection,references?:{id:string,origin:string,kind:'remote'|'local',location:string}[],cursor?: string}
  'import.clear': Record<string, never>
  'preset.list': {names: string[], selected: string}
  'preset.load': Preset
  'preset.save': Preset
  'preset.delete': {selected: string}
  'output.plan': {plan_id: string, confirm_required: boolean, targets: Target[], cursor?: string}
  'batch.start': Job
  'batch.resume': Job
  'batch.cancel': {cancelling: boolean}
  'job.replay': {events: JobEvent[], more: boolean}
}
