import type {Preview} from '../../../contracts/responses.mts'
import type {Item} from '../domain/catalog'
import type {Target} from '../domain/plan'

export function thumbnailKey(item:Item,edge:number,row?:Target){
 const file=row?.result
 return file?'result:'+JSON.stringify([file.session_id,file.job_id,item.id,row.path,file.output_version,edge]):
   'source:'+JSON.stringify([item.id,item.dir,item.name,item.version,edge])
}

type Thumbnail={data:Preview,image:HTMLImageElement}
const pixels=({data}:Thumbnail)=>data.pixel_width*data.pixel_height

export async function decodeThumbnail(data:Preview,name:string):Promise<Thumbnail>{
 const image=new Image()
 image.className='asset'
 image.alt=name
 image.draggable=false
 image.src='pf-preview://image/'+data.resource_id
 try{await image.decode()}catch{throw Error('预览已过期')}
 return {data,image}
}

// pf-preview 禁止浏览器持久缓存。只保留总览的已解码图片，不保留卡片或单张预览。
// 24 Mi 像素约可容纳 130 张 440 方图；小图另限数量，避免积累过多 DOM 节点。
export function createThumbnailCache(limit=256,budget=24*1024*1024){
 const ready=new Map<string,Thumbnail>()
 const pending=new Map<string,Promise<Thumbnail|undefined>>()
 let size=0
 function discard(key:string){
   const old=ready.get(key)
   if(old){size-=pixels(old);ready.delete(key)}
 }
 function find(key:string){
   const hit=ready.get(key)
   if(!hit)return
   if(hit.data.expires_at<=Date.now()+5000){discard(key);return}
   ready.delete(key)
   ready.set(key,hit)
   return hit
 }
 function load(key:string,read:()=>Promise<Thumbnail|undefined>){
   const hit=find(key)
   if(hit)return Promise.resolve(hit)
   const waiting=pending.get(key)
   if(waiting)return waiting
   const task=read().then(value=>{
     // 刷新前发出的旧请求不得填回新缓存，也不能清掉同键的新请求。
     if(pending.get(key)!==task||!value)return
     ready.set(key,value)
     size+=pixels(value)
     while(ready.size&&(ready.size>limit||size>budget))discard(ready.keys().next().value!)
     return value
   }).finally(()=>{if(pending.get(key)===task)pending.delete(key)})
   pending.set(key,task)
   return task
 }
 function clear(kind?:'source'|'result'){
   const prefix=kind?kind+':':''
   for(const key of ready.keys())if(key.startsWith(prefix))discard(key)
   for(const key of pending.keys())if(key.startsWith(prefix))pending.delete(key)
 }
 return {find,load,clear}
}
