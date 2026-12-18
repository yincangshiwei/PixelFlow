import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createNode,parseFlow,renameLock,usesBatchNames,validateFlow} from '../renderer/domain/workflow.ts'

function sample(){
 const source=createNode('source',0,0),basic=createNode('basic_process',250,0)
 const flow={version:2,name:'商品图',nodes:[source,basic],
  edges:[{from:source.id,to:basic.id,port:'result',input:'images'}]}
 return {flow,basic}
}

test('独立输出的批量重命名优先，关闭后恢复节点文件名校验',()=>{
 const {flow,basic}=sample()
 basic.output.name=''
 assert.ok(validateFlow(flow).some(e=>e.includes('输出名称')))
 Object.assign(basic.params,{enable_rename:true,prefix:'SKU',start_index:27,digits:4})
 assert.equal(usesBatchNames(flow,basic),true)
 assert.deepEqual(validateFlow(flow),[])
 assert.deepEqual(parseFlow(flow).nodes[1].params,basic.params)
 basic.params.prefix='../bad'
 assert.ok(validateFlow(flow).some(e=>e.includes('前缀')))
 basic.params.enable_rename=false
 assert.equal(usesBatchNames(flow,basic),false)
 assert.ok(validateFlow(flow).some(e=>e.includes('输出名称')))
})

test('覆盖和仅传递模式停用重命名，保留原有参数供切回后使用',()=>{
 const {flow,basic}=sample()
 Object.assign(basic.params,{enable_rename:true,prefix:'../bad'})
 basic.output.options.mode='overwrite'
 assert.match(renameLock(flow,basic),/覆盖/)
 assert.equal(usesBatchNames(flow,basic),false)
 assert.deepEqual(validateFlow(flow),[])
 basic.output.enabled=false
 assert.match(renameLock(flow,basic),/仅传递/)
 assert.equal(usesBatchNames(flow,basic),false)
 basic.output.enabled=true
 basic.output.options.mode='desktop'
 basic.output.options.routing='replace'
 assert.equal(usesBatchNames(flow,basic),false)
 basic.output.options.routing='auto'
 assert.equal(usesBatchNames(flow,basic),true)
 assert.equal(basic.params.prefix,'../bad')
})
