// 磁盘和引擎保持逐项回执。窗口在同一帧消费一组有序事件，终态立即送达。
export function eventBatch<T extends {type:string}>(send:(events:T[])=>void, delay=40){
 let timer:ReturnType<typeof setTimeout>|undefined
 let entries:T[]=[]
 function flush(){
   clearTimeout(timer)
   timer=undefined
   const events=entries
   entries=[]
   if(events.length)send(events)
 }
 function push(event:T){
   entries.push(event)
   if(event.type==='finished'||event.type==='started'||entries.length>=100)flush()
   else timer??=setTimeout(flush,delay)
 }
 return {push,flush}
}
