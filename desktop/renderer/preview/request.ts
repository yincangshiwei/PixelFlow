import {computed,ref,shallowRef,shallowReactive,onMounted,onBeforeUnmount,watch,type Ref} from 'vue'
import {clone,type Item} from '../domain/catalog'
import {feature,mode,options,scope,scopeParams,ready,epoch,refreshSource} from '../workspace/editor'
import {resultIndex,results} from '../workspace/gallery'
import {message,popup,inform} from '../shared/browser'
import {t} from '../i18n'
import type {Preview} from '../../../contracts/responses.mts'
import type {Viewport} from '../../../contracts/requests.mts'

export const artifact=ref<'main'|'matting'>('main')
export const pageNumber=ref(0)
export const refreshVersion=ref(0)

// 等到引擎释放预览锁再允许修改设备。图块可能与主图共用同一版请求。
const imageSrRequests=shallowReactive(new Set<{slot:string,revision:number}>())
export const imageSrPending=computed(()=>imageSrRequests.size>0)
const settingsOpen=computed(()=>popup.value==='settings')

let inFlight=0
const waiting:{slot:string,grant:(granted:boolean)=>void}[]=[]
function dequeue(slot:string){
 const index=waiting.findIndex(row=>row.slot===slot)
 if(index>=0)waiting.splice(index,1)[0].grant(false)
}
async function bounded<T>(slot:string,run:()=>Promise<T>,priority:boolean){
 if(inFlight>=4){
   const granted=await new Promise<boolean>(grant=>priority?waiting.unshift({slot,grant}):waiting.push({slot,grant}))
   if(!granted)return
 }
 else inFlight++
 try{return await run()}
 finally{
   const next=waiting.shift()
   if(next)next.grant(true)
   else inFlight--
 }
}
const host=window.pixelHost.engine
const indices=computed(()=>new Map(scope.value.map((item,index)=>[item.id,index+1])))
export function usePreview(props:{item:Item,original?:boolean},element:Ref<HTMLElement|undefined>){
 const slot=crypto.randomUUID()
 const visible=ref(false),url=ref(''),error=shallowRef<unknown>(),info=ref<Preview>()
 const retry=ref(0)
 const args=computed(()=>{
   if(!ready.value||!visible.value)return
   const item=props.item
   const single=mode.value==='single'
   const f=feature.value
   const original=!!props.original
   const preview={entry_id:item.id,feature_id:f,slot,page:single?pageNumber.value:0}
   if(results.value){
     const file=resultIndex.value.get(item.id)?.result
     if(!file)return
     const extra=single&&artifact.value==='matting'&&!!file.matting_version
     const which=original?'source':extra?'matting':'main'
     const version=original?file.source_version:extra?file.matting_version:file.output_version
     return async (revision:number,viewport:Viewport)=>host['result.open']({...preview,viewport,revision,
       session_id:file.session_id,job_id:file.job_id,output_version:version||'missing',artifact:which})
   }
   const source_version=item.version||'missing'
   const values=original?{}:options.value
   const imageSr=!original&&f==='upscale'&&values.engine==='imagesr'
   if(imageSr&&settingsOpen.value)return
   const members=f==='img2doc'&&!original?scopeParams.value:{}
   const order=original?1:indices.value.get(item.id)??1
   return async (revision:number,viewport:Viewport)=>{
     const job={slot,revision}
     if(imageSr)imageSrRequests.add(job)
     try{
       return await host['preview.request']({...preview,source_version,
         schema_version:1,viewport:f==='basic_process'&&!original?{...viewport,encoding_preview:single}:viewport,
         revision,options:clone(values),purpose:original?'source':'draft',...members,order})
     }finally{if(imageSr)imageSrRequests.delete(job)}
   }
 })
 let revision=0,tileSeq=0
 const observer=new IntersectionObserver(entries=>{visible.value=entries[0].isIntersecting},{rootMargin:'90px'})
 onMounted(()=>{if(element.value)observer.observe(element.value)})
 onBeforeUnmount(()=>{observer.disconnect();revision++;tileSeq++})
 watch([args,retry,refreshVersion,epoch],([request],_,cleanup)=>{
   const seq=++revision
   const single=mode.value==='single'
   const viewport={max_size:single?3072:mode.value==='list'?112:440}
   url.value='';error.value='';info.value=undefined
   if(!request)return
   let expiry=0
   const timer=window.setTimeout(async()=>{
     try{
       const data=await bounded(slot,async()=>seq===revision?request(seq,viewport):undefined,single)
       if(!data||seq!==revision||data.revision!==seq)return
       const sourceSize=data.details.source_size as number[]|undefined
       if(sourceSize||props.original){
         props.item.w=sourceSize?.[0]??data.width
         props.item.h=sourceSize?.[1]??data.height
       }
       if(!props.original)props.item.resultSize=[data.width,data.height]
       info.value=data
       url.value='pf-preview://image/'+data.resource_id
       expiry=window.setTimeout(()=>{retry.value++},Math.max(1000,data.expires_at-Date.now()-5000))
     }catch(e){if(seq===revision)error.value=e}
   },single?60:130)
   cleanup(()=>{
     clearTimeout(timer);clearTimeout(expiry);dequeue(slot)
     if([...imageSrRequests].some(job=>job.slot===slot&&job.revision===seq))
       void host['preview.cancel']({slot,revision:seq}).catch(error=>inform(t('取消预览失败 · ')+message(error)))
   })
 },{immediate:true})
 const tile=ref<{url:string,style:Record<string,string>,clip:string,loaded:boolean}>()
 async function inspect(paper:HTMLElement){
   const request=args.value, data=info.value, seq=++tileSeq
   tile.value=undefined
   if(!request||!data||mode.value!=='single'||(data.pixel_width===data.width&&data.pixel_height===data.height))return
   dequeue(slot)
   const rect=paper.getBoundingClientRect()
   const view=paper.closest('.viewport')?.getBoundingClientRect()
   if(!view||!rect.width||!rect.height||Math.max(rect.width,rect.height)*devicePixelRatio<Math.max(data.pixel_width,data.pixel_height))return
   const sx=data.width/rect.width,sy=data.height/rect.height
   const x=Math.max(0,Math.floor((view.left-rect.left)*sx))
   const y=Math.max(0,Math.floor((view.top-rect.top)*sy))
   const width=Math.min(4096,data.width-x,Math.ceil(view.width*sx)+1)
   const height=Math.min(4096,data.height-y,Math.ceil(view.height*sy)+1)
   if(width<=0||height<=0)return
   const region={x,y,width,height}
   try{
     const result=await bounded(slot,async()=>data===info.value&&tileSeq===seq?
       request(revision,{max_size:4096,tile:region}):undefined,true)
     if(!result||data!==info.value||tileSeq!==seq)return
     const left=x*100/data.width+'%',top=y*100/data.height+'%'
     const right=(x+width)*100/data.width+'%',bottom=(y+height)*100/data.height+'%'
     // 图块加载后从缩图中挖去对应区域，避免半透明像素合成两次。
     const clip='polygon(evenodd,0 0,100% 0,100% 100%,0 100%,0 0,'+
       [left+' '+top,right+' '+top,right+' '+bottom,left+' '+bottom,left+' '+top].join(',')+')'
     tile.value={url:'pf-preview://image/'+result.resource_id,clip,loaded:false,
       style:{left,top,width:width*100/data.width+'%',height:height*100/data.height+'%'}}
   }catch(e){if(data===info.value&&tileSeq===seq)error.value=e}
 }
 watch(info,()=>{tile.value=undefined})
 function reload(){
   // 结果对比必须沿用批次里的版本，不能把已覆盖的源文件当作当时的原图。
   if(results.value)retry.value++
   else void refreshSource(props.item)
 }
 return {url,error,info,tile,inspect,reload}
}
