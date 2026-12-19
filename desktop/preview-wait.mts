// 窗口和引擎共享同一预览队列。只等待预览请求，取消与状态查询始终可以直接提交。
export async function waitForPreviews(pending:ReadonlySet<Promise<unknown>>, timeout=30_000){
  if(!pending.size)return
  let timer:ReturnType<typeof setTimeout>|undefined
  const limit=new Promise<never>((_,reject)=>{
    timer=setTimeout(()=>reject(Error('预览仍在计算，请在完成后再修改运行环境')),timeout)
  })
  try{
    while(pending.size)await Promise.race([Promise.allSettled(pending),limit])
  }finally{clearTimeout(timer)}
}
