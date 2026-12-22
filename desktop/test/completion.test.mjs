import test from 'node:test'
import assert from 'node:assert/strict'
import {taskCompletions} from '../main/completion.mts'
import {setNativeLanguage} from '../main/native-i18n.mts'
import {builtins} from '../main/locales.mts'

function capture(){
  const notices=[]
  return {notices,...taskCompletions((message,detail)=>notices.push([message,detail]))}
}

test('批次按轮次通知，忽略逐图回执、重复终态和本轮之外的计数',()=>{
  const {batch,notices}=capture()
  const event={feature_id:'upscale',session_id:'s1',job_id:'j1',type:'finished',
    payload:{status:'failed',round:{success:4,failed:1,unfinished:0},reason:'private/file.png'}}
  for(const type of ['started','processing','failed','interrupted','succeeded'])batch({...event,type})
  assert.equal(notices.length,0)
  batch(event)
  batch({...event,job_id:'j2',payload:{status:'completed',round:{success:1,failed:0,unfinished:0},batch:{success:5}}})
  batch(event)
  batch({...event,job_id:'j3',payload:{status:'cancelled',round:{success:0,failed:0,unfinished:1}}})
  assert.deepEqual(notices,[
    ['高清放大 · 有失败项','本轮成功 4，失败 1，未完成 0'],
    ['高清放大 · 已完成','本轮成功 1，失败 0，未完成 0'],
    ['高清放大 · 已取消','本轮成功 0，失败 0，未完成 1'],
  ])
})

test('工作流每次尝试汇总累计成品数，使用当前界面语言',t=>{
  const {workflow,notices}=capture()
  setNativeLanguage(builtins.find(pack=>pack.locale==='en'))
  t.after(()=>setNativeLanguage(undefined))
  const interrupted={type:'finished',run_id:'a1',attempt:1,payload:{status:'failed',count:2,reason:'secret'}}
  workflow({...interrupted,type:'committed'})
  workflow(interrupted)
  workflow(interrupted)
  workflow({...interrupted,attempt:2,payload:{status:'completed',count:3}})
  assert.deepEqual(notices,[['Workflow · Run failed','Files written: 2'],['Workflow · Completed','Files written: 3']])
})

test('文件写出按执行结果汇总，导出和失败都不会在通知中泄露路径',()=>{
  const {files,notices}=capture()
  files('导出 Excel',{rows:[],output:'private/report.xlsx'})
  files('分类归档',{rows:[{done:true},{error:'private/file.png'},{cancelled:true}],cancelled:true})
  files('撤销原地改名',{rows:[{error:'secret'}]})
  files('导出 Excel')
  assert.deepEqual(notices,[
    ['导出 Excel · 已完成','已写出 1 个文件'],
    ['分类归档 · 已取消','本轮成功 1，失败 1，未完成 1'],
    ['撤销原地改名 · 运行失败','本轮成功 0，失败 1，未完成 0'],
    ['导出 Excel · 运行失败','请在处理日志中查看详情。'],
  ])
})
