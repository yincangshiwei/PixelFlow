// Electron 丢弃抛出的 Error 的自定义字段。只把需要界面处理的状态作为普通对象传递。
export const permissionTitles={
  output:'写入输出目录',assets:'读取外部素材',workflow:'访问流程的输入和输出',runtime:'使用本地运行环境',
}
const cancellations={
  preview:'已取消预览',
  overwrite:'已取消覆盖',settings:'已取消设置',path:'已取消更换路径',maintenance:'操作已取消',workflow:'未授权工作流路径',
}
export type HostIssue=
  | {pfIssue:'permission',purpose:keyof typeof permissionTitles}
  | {pfIssue:'workflowPermission',path:string}
  | {pfIssue:'cancelled',action:keyof typeof cancellations}

export function isHostIssue(value:unknown):value is HostIssue{
  if(!value||typeof value!=='object'||!('pfIssue' in value))return false
  switch(value.pfIssue){
    case 'permission':return 'purpose' in value&&typeof value.purpose==='string'&&Object.hasOwn(permissionTitles,value.purpose)
    case 'workflowPermission':return 'path' in value&&typeof value.path==='string'
    case 'cancelled':return 'action' in value&&typeof value.action==='string'&&Object.hasOwn(cancellations,value.action)
    default:return false
  }
}
export function wasCancelled(value:unknown){
  return isHostIssue(value)&&value.pfIssue==='cancelled'
}
export function issueText(issue:HostIssue,t:(key:string,params?:unknown[])=>string){
  switch(issue.pfIssue){
    case 'permission':return t('需先授权{0}，请浏览选择或确认路径',[t(permissionTitles[issue.purpose])])
    case 'workflowPermission':return t('需要确认工作流路径，请点击“授权路径”或重新选取 · {0}',[issue.path])
    case 'cancelled':return t(cancellations[issue.action])
  }
}
export function unwrapEngineReply<T>(reply:T|HostIssue):T{
  if(isHostIssue(reply))throw reply
  return reply
}
