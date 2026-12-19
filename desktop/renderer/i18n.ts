import {computed,ref,shallowRef,watchEffect} from 'vue'
import {chooseLocale,translate,type LanguageCatalog} from '../locale.mts'
import {engineText} from '../engine-text.mts'

const storageKey='pf.desktop.v1.language'
export const language=ref('zh-CN')
export const languages=shallowRef<LanguageCatalog>({packs:[],problems:[],directory:'',systemLocale:''})
export const languageProblem=ref('')
const dateTime=computed(()=>{
 const options:Intl.DateTimeFormatOptions={dateStyle:'short',timeStyle:'medium',hour12:false}
 try{return new Intl.DateTimeFormat(language.value,options)}
 catch{return new Intl.DateTimeFormat('zh-CN',options)}
})
export function logDate(time:string){
 const stamp=Date.parse(time)
 return Number.isFinite(stamp)?dateTime.value.format(stamp):t('未知时间')
}
function savedLanguage():string|undefined{
  try{const value=JSON.parse(localStorage.getItem(storageKey)??'null');return typeof value==='string'?value:undefined}
  catch{return undefined}
}
export function t(source:unknown,params:unknown[]=[],context?:string){
  return translate(languages.value.packs.find(pack=>pack.locale===language.value),source,params,context)
}
export function diagnostic(value:unknown){return engineText(value,t)}
export async function reloadLanguages(initial=false){
  try{
    const catalog=await window.pixelHost.readLanguages()
    const choice=initial?savedLanguage():language.value
    languages.value=catalog
    language.value=chooseLocale(catalog.packs.map(pack=>pack.locale),choice,catalog.systemLocale)
    await window.pixelHost.selectLanguage(language.value)
    languageProblem.value=catalog.problems.join('\n')
  }catch(error){languageProblem.value=String(error)}
}
export function selectLanguage(code:string){
  if(!languages.value.packs.some(pack=>pack.locale===code))return
  language.value=code
  void window.pixelHost.selectLanguage(code).catch(error=>{languageProblem.value=String(error)})
  try{localStorage.setItem(storageKey,JSON.stringify(code))}
  catch{languageProblem.value=t('本地存储不可用，修改仅在当前窗口有效')}
}
export async function openLanguages(){
  try{await window.pixelHost.openLanguages()}
  catch(error){languageProblem.value=String(error)}
}
watchEffect(()=>{if(typeof document!=='undefined')document.documentElement.lang=language.value})
declare module 'vue'{interface ComponentCustomProperties{$t:typeof t}}
