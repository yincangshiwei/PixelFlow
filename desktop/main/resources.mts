import {protocol} from 'electron'
import {readFile} from 'node:fs/promises'
import {join} from 'node:path'
import type {Preview} from '../../contracts/responses.mts'

export function registerResources(data:string){
  const resources=new Map<string,number>()
  protocol.handle('pf-preview',async req=>{
    const id=/^pf-preview:\/\/image\/([a-f0-9]{32})$/.exec(req.url)?.[1]
    if(req.method!=='GET'||!id||(resources.get(id)??0)<=Date.now())return new Response(null,{status:410})
    try{
      const bytes=await readFile(join(data,'cache','previews',id+'.png'))
      return new Response(new Uint8Array(bytes),{headers:{
        'Content-Type':'image/png','Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
      }})
    }catch{return new Response(null,{status:410})}
  })
  return (preview:Preview)=>{
    const until=Math.min(Date.now()+300000,preview.expires_at)
    const motion=preview.motion
    const ids=motion?[motion.background,...Object.values(motion.layers),preview.resource_id]:[preview.resource_id]
    for(const id of ids){
      resources.delete(id)
      resources.set(id,until)
    }
    for(const [key,expires] of resources){
      if(expires>Date.now()&&resources.size<=4096)break
      resources.delete(key)
    }
  }
}
