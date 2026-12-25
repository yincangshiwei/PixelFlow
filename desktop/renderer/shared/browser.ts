import {ref} from 'vue'
import {safeText} from '../../diagnostics.mts'
import {isHostIssue,issueText} from '../../host-issue.mts'
import {diagnostic,t} from '../i18n'
export const notice=ref('')
let timer=0
export function inform(message:string) {
  notice.value=message
  clearTimeout(timer)
  timer=window.setTimeout(()=>notice.value='',3300)
}
export function rawMessage(error:unknown){
  return safeText(String(error instanceof Error?error.message:error).replace(/^Error invoking remote method '[^']+': (?:Error: )?/,''))
}
export function message(error:unknown){
  return safeText(isHostIssue(error)?issueText(error,t):diagnostic(rawMessage(error)))
}
export async function confirmAction(title:string,detail:string,button=title){
  try{return await window.pixelHost.confirmAction(title,detail,button)}
  catch(error){inform(message(error));return false}
}
export function download(name:string,text:string){
  void window.pixelHost.saveText(name,text).then(saved=>{if(saved)inform(t('已保存 ')+name)}).catch(e=>inform(message(e)))
}
export async function copy(text:string) {
  try{await window.pixelHost.copy(text);inform(t('已复制'))}catch(e){inform(message(e))}
}
export function load<T>(name:string,fallback:T):T {
  try{return JSON.parse(localStorage.getItem('pf.desktop.v1.'+name)||'null')??fallback}
  catch{return fallback}
}
export function persist(key:string,data:unknown) {
  try{localStorage.setItem('pf.desktop.v1.'+key,JSON.stringify(data));return true}
  catch{inform('本地存储不可用，修改仅在当前窗口有效');return false}
}
export const popup=ref<''|'tools'|'plan'|'logs'|'settings'|'presets'|'save'|'details'|'overwrite'|'folders'|'flow-save'|'flow-node'|'flow-library'|'flow-output'|'flow-remap'|'flow-history'|'about'|'updates'|'changelog'|'import-help'|'files'|'single-switch'|'single-save'|'crop-box'>('')
