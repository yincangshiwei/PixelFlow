import type {Requests} from '../contracts/requests.mts'
import type {JobEvent,WorkflowEvent,Responses} from '../contracts/responses.mts'

// 显式选择可调用的命令。导入路径、剪贴板以及写文件的确认始终在宿主处理。
export const commands = [
  'single.apply','single.discard',
  'workflow.plan','workflow.start','workflow.cancel','workflow.retry','workflow.snapshot','workflow.list','workflow.replay','workflow.open',
  'runtime.get','runtime.update','runtime.start','runtime.cancel',
  'runtime.matting','runtime.monitor','runtime.visibility',
  'font.list','asset.info','metadata.read','feature.list','import.remove','import.clear','import.refresh',
  'preset.peek','preset.rename','preset.validate','preset.list','preset.save','preset.load','preset.delete',
  'output.plan','batch.start','batch.cancel','batch.resume','job.replay',
  'history.list','history.query','migration.latest','session.list','session.snapshot','preview.request','preview.cancel','result.open',
] as const satisfies readonly (keyof Requests)[]
export type Command = typeof commands[number]
type Api = {[K in Command]:(params:Requests[K])=>Promise<Responses[K]>}
export type Pick = 'files'|'folders'
export type DiagnosticAction='status'|'open'|'verbose'|'export'|'clear'
export type DiagnosticStatus={
  directory:string,verbose:boolean,archives:number,archiveBytes:number,exported?:string,cleared?:number
}
export type ImportResult = Responses['import.add']
export type FileRequest=Requests['file.manage']
export type FileResult={index:number,done?:Responses['file.manage'],error?:string}
export type FileReply={rows:FileResult[],collection?:import('../contracts/responses.mts').Collection}
export type FileToolRequest=({action:'analyze'}&Requests['files.analyze'])|
  ({action:'execute'}&Requests['files.execute'])|({action:'undo'}&Requests['files.undo'])
export type Host = {
  diagnostics(action:DiagnosticAction,enabled?:boolean):Promise<DiagnosticStatus>
  fileTool(request:FileToolRequest):Promise<import('../contracts/responses.mts').FileToolResult|null>
  cancelFileTool():Promise<void>
  onFileProgress(listener:(progress:{done:number,total:number})=>void):()=>void
  agentSettings(enabled?:boolean):Promise<import('./agent.mts').AgentSettings>
  onAgentTemplate(listener:(request:import('./agent.mts').AgentRequest)=>unknown):()=>void
  manageFiles(rows:FileRequest[]):Promise<FileReply|null>
  createFolder(parent:string,name:string):Promise<string|null>
  saveSingle(item:PickSingle,asCopy:boolean,name:string):Promise<Responses['single.save']|null>
  canReplace(item:PickSingle):Promise<boolean>
  dirtyCount(count:number,ids?:string[],paths?:string[]):Promise<void>
  closeToTray(enabled?:boolean):Promise<boolean>
  confirmAction(title:string,detail:string,button:string):Promise<boolean>
  openViewer(item:import('./windows.mts').ViewerItem):Promise<void>
  onViewer(listener:(event:import('./windows.mts').ViewerEvent)=>void):()=>void
  readLanguages():Promise<import('./locale.mts').LanguageCatalog>
  openLanguages():Promise<void>
  selectLanguage(locale:string):Promise<void>
  engine: Api
  onWorkflow(listener:(event:WorkflowEvent)=>void):()=>void
  chooseWorkflowDirectory():Promise<string|null>
  allowWorkflow(flow:Record<string,unknown>):Promise<boolean>
  onJob(listener:(event:JobEvent)=>void):()=>void
  onJobs(listener:(events:JobEvent[])=>void):()=>void
  onFault(listener:(message:string)=>void):()=>void
  filePath(file:File):string
  importDialog(kind:Pick):Promise<ImportResult>
  importFiles(files:File[]):Promise<ImportResult>
  pasteFiles(files:File[]):Promise<ImportResult>
  migrate():Promise<Responses['migration.import']|null>
  undoMigration(id:string):Promise<Responses['migration.undo']|null>
  desktop():Promise<string>
  chooseOutput():Promise<string|null>
  chooseRuntimeDirectory():Promise<string|null>
  reveal(path:string):Promise<void>
  revealFolder(path:string):Promise<void>
  exportHistory(filter:Requests['history.query']):Promise<number|null>
  saveText(name:string,text:string):Promise<boolean>
  copy(text:string):Promise<void>
  authorize(paths:string[],purpose:'output'|'assets'|'workflow'):Promise<boolean>
}
export type PickSingle=Omit<Requests['single.info'],'target'>
