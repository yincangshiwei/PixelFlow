import test from 'node:test'
import assert from 'node:assert/strict'
import {shutdownReply,stopEngine} from '../main/shutdown.mts'

test('退出查询超时或失败时返回未知状态，已结束的反馈可直接使用',async()=>{
  const state={job:{status:'finished'}}
  assert.equal(await shutdownReply(Promise.resolve(state),5000),state)
  assert.equal(await shutdownReply(Promise.reject(Error('引擎中断')),5000),undefined)
  let reply
  const request=new Promise(resolve=>{reply=resolve})
  assert.equal(await shutdownReply(request,15),undefined)
  reply(state)
  assert.equal(await request,state)
})

test('已确认退出后正常结束无需强停，管道不关闭也能完成退出',async()=>{
  const calls=[]
  const engine={
    close:async()=>{calls.push('close')},
    terminate:()=>{calls.push('terminate')},
  }
  await stopEngine(engine)
  assert.deepEqual(calls,['close'])
  engine.close=()=>{calls.push('close');return new Promise(()=>{})}
  await stopEngine(engine,15)
  assert.deepEqual(calls,['close','close','terminate'])
})
