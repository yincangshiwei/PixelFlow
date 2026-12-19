import type {EngineClient} from './engine-client.mts'

// 退出时引擎可能停在预览、硬件检测或子进程收尾。未知状态由调用者保留，不能当成任务完成。
export async function shutdownReply<T>(request:Promise<T>,milliseconds:number){
  let timer:ReturnType<typeof setTimeout>|undefined
  try{
    return await Promise.race([request,new Promise<undefined>(done=>{
      timer=setTimeout(()=>done(undefined),Math.max(0,milliseconds))
    })])
  }catch{return undefined}
  finally{clearTimeout(timer)}
}

// 已经完成退出确认。子进程结束后其后代仍可能持有管道，不能无限等待 close 事件。
export async function stopEngine(engine:Pick<EngineClient,'close'|'terminate'>,milliseconds=5000){
  const exited=engine.close().then(()=>true)
  if(!await shutdownReply(exited,milliseconds))engine.terminate()
}
