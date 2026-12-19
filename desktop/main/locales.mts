import fs from 'node:fs/promises'
import {join} from 'node:path'
import {validatePack,type LanguagePack,type LanguageCatalog} from '../locale.mts'
import chinese from '../locales/zh-CN.json' with {type:'json'}
import english from '../locales/en.json' with {type:'json'}

export const builtins=[chinese,english] as LanguagePack[]
const utf8=new TextDecoder('utf-8',{fatal:true})
export async function readLanguages(directory:string,systemLocale:string):Promise<LanguageCatalog>{
  const packs=new Map(builtins.map(pack=>[pack.locale,pack]))
  const problems:string[]=[]
  try{
    await fs.mkdir(directory,{recursive:true})
    // Seed editable templates once. Never overwrite user translations, including on upgrade.
    for(const pack of builtins){
      const name=pack.locale+'.json'
      try{await fs.writeFile(join(directory,name),JSON.stringify(pack,null,2)+'\n',{encoding:'utf8',flag:'wx'})}
      catch(error){
        if((error as NodeJS.ErrnoException).code!=='EEXIST')
          problems.push(name+': '+(error instanceof Error?error.message:String(error)))
      }
    }
    for(const name of (await fs.readdir(directory)).filter(name=>name.endsWith('.json')).sort()){
      try{
        const path=join(directory,name),stat=await fs.lstat(path)
        if(!stat.isFile()||stat.isSymbolicLink()||stat.size>2*1024*1024)throw Error('expected a regular JSON file smaller than 2 MiB')
        const pack=validatePack(JSON.parse(utf8.decode(await fs.readFile(path))),name)
        const base=packs.get(pack.locale)
        packs.set(pack.locale,{...pack,messages:{...base?.messages,...pack.messages}})
      }catch(error){problems.push(name+': '+(error instanceof Error?error.message:String(error)))}
    }
  }catch(error){problems.push(error instanceof Error?error.message:String(error))}
  return {packs:[...packs.values()],problems,directory,systemLocale}
}
