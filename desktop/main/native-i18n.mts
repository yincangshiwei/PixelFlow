import {translate,type LanguagePack} from '../locale.mts'
import {issueText,type HostIssue} from '../host-issue.mts'

let language:LanguagePack|undefined

/** Dialog and log presentation only. Keep paths, saved data and engine payloads unchanged. */
export function setNativeLanguage(pack:LanguagePack|undefined){language=pack}
export function t(source:unknown,params:unknown[]=[]){return translate(language,source,params)}
// A long export must not switch languages between pages.
export function nativeTranslator(){
  const pack=language
  return (source:string,params:unknown[]=[],context?:string)=>translate(pack,source,params,context)
}

export class HostIssueError extends Error{
  readonly issue:HostIssue
  constructor(issue:HostIssue){
    super(issueText(issue,t))
    this.issue=issue
  }
}
