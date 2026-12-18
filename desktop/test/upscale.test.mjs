import {test} from 'node:test'
import assert from 'node:assert/strict'
import {defaults} from '../renderer/domain/catalog.ts'
import {upscale} from '../renderer/domain/layout.ts'
import {createNode,parseFlow} from '../renderer/domain/workflow.ts'

test('旧版 DLSS 数据保留原引擎和参数，ImageSR 需要有效的独立设置',()=>{
 for(const version of [1,2]){
   const node=createNode('upscale',0,0)
   if(version===1)delete node.output
   const data={version,name:'放大',nodes:[node],edges:[]}
   const {engines}=node.params
   delete engines.imagesr
   delete engines.dlss5.warmup_frames
   engines.dlss5.protect_alpha=true
   const loaded=parseFlow(data)
   const params=loaded.nodes[0].params
   assert.equal(params.engine,'dlss5')
   assert.equal(params.engines.dlss5.protect_alpha,true)
   assert.equal(params.engines.dlss5.warmup_frames,0)
   assert.deepEqual(params.engines.imagesr,{factor:'2',creativity:2})
   assert.equal(engines.imagesr,undefined)
   node.params.engine='imagesr'
   assert.throws(()=>parseFlow(data),/结构无效/)
   for(const choice of [{factor:'3'},{factor:2},{creativity:9},{creativity:-1},{creativity:1.5},{unknown:true}]){
     engines.imagesr={factor:'4',creativity:8,...choice}
     assert.throws(()=>parseFlow(data))
   }
   for(const factor of ['1','2','4']){
     engines.imagesr={factor,creativity:0}
     assert.deepEqual(parseFlow(data).nodes[0].params.engines.imagesr,engines.imagesr)
   }
 }
})

test('ImageSR 以长短边检查上限，超限保留请求尺寸，DLSS 仍按档位计算',()=>{
 const settings=defaults().upscale
 assert.equal(settings.engine,'dlss5')
 assert.equal(upscale({w:320,h:200},settings).w,640)
 settings.engine='imagesr'
 for(const factor of [1,2,4]){
   settings.engines.imagesr.factor=String(factor)
   for(const [w,h,over] of [[4320,7680,false],[7680,4320,false],[7684,128,true],[720,7684,true],[4324,4324,true]]){
     const result=upscale({w:w/factor,h:h/factor},settings)
     assert.deepEqual([result.w,result.h,result.overLimit],[w,h,over])
   }
 }
})
