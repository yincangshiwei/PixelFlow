/** Language packs are data only. Source messages are stable keys; {0}, {1}, … are parameters. */
export type LanguagePack={schemaVersion:1,locale:string,name:string,messages:Record<string,string>}
export type LanguageCatalog={packs:LanguagePack[],problems:string[],directory:string,systemLocale:string}
export const localeCode=/^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$/
const record=(value:unknown):value is Record<string,unknown>=>!!value&&typeof value==='object'&&!Array.isArray(value)
export function placeholders(text:string){return [...new Set(text.match(/\{\d+\}/g)??[])].sort().join(',')}
export function validatePack(value:unknown,filename:string):LanguagePack{
  if(!record(value)||value.schemaVersion!==1)throw Error('schemaVersion must be 1')
  if(typeof value.locale!=='string'||!localeCode.test(value.locale)||filename!==value.locale+'.json')
    throw Error('locale must be a valid language code matching the filename')
  if(typeof value.name!=='string'||!value.name.trim()||value.name.length>80||/[\u0000-\u001f]/.test(value.name))
    throw Error('name must be a non-empty language name (maximum 80 characters)')
  if(!record(value.messages))throw Error('messages must be an object of strings')
  const messages:Record<string,string>=Object.create(null)
  for(const [key,text] of Object.entries(value.messages)){
    if(!key||['__proto__','constructor','prototype'].includes(key)||typeof text!=='string'||!text.trim())
      throw Error('messages must contain non-empty string keys and values')
    if(key.length>16000||text.length>16000||placeholders(key)!==placeholders(text))
      throw Error('invalid message length or placeholders: '+key.slice(0,80))
    messages[key]=text
  }
  return {schemaVersion:1,locale:value.locale,name:value.name.trim(),messages}
}
export function chooseLocale(codes:string[],saved:string|undefined,system:string){
  // A saved but removed language falls back to Chinese, rather than silently following the OS again.
  if(saved)return codes.includes(saved)?saved:'zh-CN'
  const wanted=system.replaceAll('_','-').toLowerCase()
  return codes.find(code=>code.toLowerCase()===wanted)
    ??codes.find(code=>code.toLowerCase()===wanted.split('-')[0])
    ??codes.find(code=>code.split('-')[0].toLowerCase()===wanted.split('-')[0])??'zh-CN'
}
export function translate(pack:LanguagePack|undefined,source:unknown,params:unknown[]=[],context?:string):string{
  const key=source==null?'':String(source)
  const contextual=context?key+' ['+context+']':key
  const text=pack&&Object.hasOwn(pack.messages,contextual)?pack.messages[contextual]
    :pack&&Object.hasOwn(pack.messages,key)?pack.messages[key]:key
  return text.replace(/\{(\d+)\}/g,(match,index)=>Number(index)<params.length?String(params[Number(index)]):match)
}
