import {computed,ref,shallowRef,shallowReactive,onMounted,onBeforeUnmount,watch,type Ref} from 'vue'
import {clone,type Item} from '../domain/catalog'
import {editingSingle,editIds} from '../workspace/mode'
import {feature,mode,options,scope,scopeParams,ready,epoch,refreshSource,previewOptions} from '../workspace/editor'
import {resultIndex,results} from '../workspace/gallery'
import {refreshVersion} from '../workspace/resultPreviews'
import {items} from '../workspace/materials'
import {message,inform} from '../shared/browser'
import {trackPreview,previewPaused} from './pending'
import {createThumbnailCache,decodeThumbnail,thumbnailKey} from './thumbnails'
import {mattingBlocked} from '../workspace/mattingSession'
import {t} from '../i18n'
import type {Preview} from '../../../contracts/responses.mts'
import type {Viewport} from '../../../contracts/requests.mts'

export const artifact=ref<'main'|'matting'>('main')
export const pageNumber=ref(0)

const thumbnails=createThumbnailCache()
// 重新进入效果预览或刷新时，由引擎重新检查实际文件是否仍与批次一致。
watch([results,refreshVersion],()=>thumbnails.clear('result'),{flush:'sync'})
watch(epoch,()=>thumbnails.clear(),{flush:'sync'})
watch(items,list=>{if(!list.length)thumbnails.clear('source')})

// 等到引擎释放预览锁再允许修改设备。图块可能与主图共用同一版请求。
const requests=shallowReactive(new Set<{slot:string,revision:number,imageSr:boolean}>())
export const imageSrPending=computed(()=>[...requests].some(job=>job.imageSr))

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
export function usePreview(props:{item:Item,original?:boolean,base?:boolean,thumbnail?:boolean},element:Ref<HTMLElement|undefined>){
 const slot=crypto.randomUUID()
 const visible=ref(false),url=ref(''),error=shallowRef<unknown>(),info=ref<Preview>()
 const thumbnailImage=shallowRef<HTMLImageElement>()
 const retry=ref(0)
 const modelHint=computed(()=>!results.value&&!props.original&&!props.base&&feature.value==='transparent_image'&&options.value.enable_matting?
   mattingBlocked(String(options.value.matting_model)):'')
 const args=computed(()=>{
   if(!ready.value||(!visible.value&&!props.thumbnail)||previewPaused.value||modelHint.value)return
   const item=props.item
   const single=mode.value==='single'
   // 对比左侧始终读取最初的原图。右侧只有在试看或调整时才计算工具效果。
   const original=!!props.original
   const f=props.base||editingSingle.value&&original?'basic_process':feature.value
   const sourceOnly=original||!!props.base
   const preview={entry_id:item.id,feature_id:f,slot,page:single?pageNumber.value:0}
   if(results.value){
     const file=resultIndex.value.get(item.id)?.result
     if(!file)return
     const extra=single&&artifact.value==='matting'&&!!file.matting_version
     const which=original?'source':extra?'matting':'main'
     const version=original?file.source_version:extra?file.matting_version:file.output_version
     return async (revision:number,viewport:Viewport)=>trackPreview(host['result.open']({...preview,viewport,revision,
       session_id:file.session_id,job_id:file.job_id,output_version:version||'missing',artifact:which}))
   }
   const source_version=item.version||'missing'
   const edit_id=editingSingle.value&&!original?editIds.get(item.id):undefined
   const values:Record<string,unknown>=sourceOnly?{}:previewOptions(item)
   const imageSr=!sourceOnly&&f==='upscale'&&values.engine==='imagesr'
   const members=f==='img2doc'&&!sourceOnly?scopeParams.value:{}
   const order=sourceOnly?1:indices.value.get(item.id)??1
   const interactive=single&&!sourceOnly&&(f==='image_overlay'||f==='img2doc'&&values.format!=='DOCX')
   return async (revision:number,viewport:Viewport)=>{
     const job={slot,revision,imageSr}
     requests.add(job)
     try{
       return await trackPreview(host['preview.request']({...preview,source_version,...(edit_id?{edit_id}:{}),
         schema_version:1,viewport:f==='basic_process'&&!sourceOnly?{...viewport,encoding_preview:single}:
           interactive&&!viewport.tile?{...viewport,interactive:true}:viewport,
         revision,options:clone(values),purpose:sourceOnly?'source':'draft',...members,order}))
     }finally{requests.delete(job)}
   }
 })
 let revision=0,tileSeq=0
 const tile=ref<{url:string,style:Record<string,string>,clip:string,loaded:boolean}>()
 const updating=ref(false)
 let displayed=''
 const observer=new IntersectionObserver(entries=>{visible.value=entries[0].isIntersecting},{rootMargin:'90px'})
 onMounted(()=>{if(element.value)observer.observe(element.value)})
 onBeforeUnmount(()=>{observer.disconnect();revision++;tileSeq++})
 watch([args,retry,refreshVersion,epoch],([request],_,cleanup)=>{
   const seq=++revision
   const single=mode.value==='single'
   const viewport={max_size:single?3072:mode.value==='list'?112:440}
   // 连续调节同一效果时保留上一帧。换图、换工具和历史回退不能沿用旧结果。
   const item=props.item
   const key=single&&!results.value&&!props.original&&!props.base?
     JSON.stringify([item.id,item.version,editIds.get(item.id),feature.value,pageNumber.value,editingSingle.value]):''
   updating.value=!!(request&&key&&key===displayed&&url.value&&!error.value)
   if(!updating.value){url.value='';info.value=undefined;displayed='';thumbnailImage.value=undefined}
   tileSeq++;tile.value=undefined;error.value=''
   if(!request)return
   let expiry=0,timer=0
   const cacheKey=props.thumbnail&&!single?
     thumbnailKey(item,viewport.max_size,results.value?resultIndex.value.get(item.id):undefined):''
   function show(data:Preview,image?:HTMLImageElement){
     const sourceSize=data.details.source_size as number[]|undefined
     if((sourceSize||props.original)&&(!editingSingle.value||props.original||!editIds.has(props.item.id))){
       props.item.w=sourceSize?.[0]??data.width
       props.item.h=sourceSize?.[1]??data.height
     }
     if(!props.original)props.item.resultSize=[data.width,data.height]
     displayed=key
     info.value=data
     url.value='pf-preview://image/'+data.resource_id
     thumbnailImage.value=image
     expiry=window.setTimeout(()=>{retry.value++},Math.max(1000,data.expires_at-Date.now()-5000))
   }
   // 虚拟行重新挂载时可直接显示缓存。未命中时仍只为可见项发请求。
   const hit=cacheKey&&thumbnails.find(cacheKey)
   if(hit)show(hit.data,hit.image)
   else if(visible.value)timer=window.setTimeout(async()=>{
     try{
       const read=async()=>{
         const data=await request(seq,viewport)
         return data?.revision===seq?data:undefined
       }
       if(cacheKey){
         const load=async()=>{
           const data=await read()
           if(data)return decodeThumbnail(data,item.name)
         }
         const thumb=await bounded(slot,async()=>seq===revision?thumbnails.load(cacheKey,load):undefined,false)
         if(thumb&&seq===revision)show(thumb.data,thumb.image)
         return
       }
       const data=await bounded(slot,async()=>seq===revision?read():undefined,single)
       if(!data||seq!==revision)return
       const next='pf-preview://image/'+data.resource_id
       if(updating.value&&next!==url.value){
         // 新合成图解码完再撤掉本地拖动帧，避免在交接时闪回旧坐标。
         const image=new Image()
         image.src=next
         await image.decode().catch(()=>{})
         if(seq!==revision)return
       }
       show(data)
     }catch(e){if(seq===revision)error.value=e}
     finally{if(seq===revision)updating.value=false}
   },single?60:130)
   cleanup(()=>{
     clearTimeout(timer);clearTimeout(expiry);dequeue(slot)
     if([...requests].some(job=>job.slot===slot&&job.revision===seq&&(key||job.imageSr||previewPaused.value||!!modelHint.value)))
       void host['preview.cancel']({slot,revision:seq}).catch(error=>inform(t('取消预览失败 · ')+message(error)))
   })
 },{immediate:true})
 async function inspect(paper:HTMLElement){
   const request=args.value, data=info.value, seq=++tileSeq
   tile.value=undefined
   if(!request||!data||updating.value||mode.value!=='single'||(data.pixel_width===data.width&&data.pixel_height===data.height))return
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
     if(!result||data!==info.value||tileSeq!==seq||updating.value)return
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
 return {url,error,info,tile,inspect,reload,modelHint,updating,thumbnailImage}
}
